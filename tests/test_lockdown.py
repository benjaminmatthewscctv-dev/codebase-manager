"""The safety lockdown of 11 Dec 2026: the world hub listens on this PC only and is invite-only unless the owner says
otherwise, tool capsules run inside the seal, the model scout does not download by itself, personal files are not
uploaded, and a test run does not write to the live audit log."""
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log
from cbm import audit, capsule_box, config, dev_commons, sealed, spaice_sync, world_hub  # noqa: E402


class _App:
    cfg = {"root": "D:\\", "world_hub_port": 8775}


def _seal_works():
    if not sealed.supported():
        return False
    ok, _ = capsule_box.run("import sys\nopen(sys.argv[2], 'w').write('{}')\n", {}, timeout_s=20)
    return ok


SEAL = _seal_works()


class HubListensOnThisPcOnly(unittest.TestCase):
    def test_default_bind_is_loopback(self):
        self.assertEqual(world_hub._hub_bind({}), "127.0.0.1")
        self.assertEqual(world_hub._hub_bind({"world_hub_port": 8775}), "127.0.0.1")
        self.assertTrue(world_hub._hub_is_local_only({}))

    def test_owner_can_name_another_address_and_nonsense_falls_back(self):
        self.assertEqual(world_hub._hub_bind({"world_hub_bind": "0.0.0.0"}), "0.0.0.0")
        self.assertFalse(world_hub._hub_is_local_only({"world_hub_bind": "0.0.0.0"}))
        self.assertEqual(world_hub._hub_bind({"world_hub_bind": "192.168.1.32"}), "192.168.1.32")
        for junk in ("everywhere", "0.0.0.0; rm", 12, ""):
            self.assertEqual(world_hub._hub_bind({"world_hub_bind": junk}), "127.0.0.1", junk)

    def test_no_address_of_another_device_is_advertised_while_local_only(self):
        with mock.patch.object(world_hub.remote, "tailscale_ip", return_value="100.64.0.9"), \
                mock.patch.object(world_hub.remote, "lan_addresses", return_value=["192.168.1.32"]), \
                mock.patch.dict(world_hub._state["settings"], {"public_url": ""}):
            _, local = world_hub._hub_urls({"world_hub_port": 8775})
            _, opened = world_hub._hub_urls({"world_hub_port": 8775, "world_hub_bind": "0.0.0.0"})
        self.assertEqual(local, ["http://127.0.0.1:8775"])
        self.assertIn("http://100.64.0.9:8775", opened)
        self.assertIn("http://192.168.1.32:8775", opened)

    def test_the_listener_is_started_on_the_address_from_the_config(self):
        started = {}

        class _Thread:
            def __init__(self, target=None, args=(), **kw):
                started["args"] = args

            def start(self):
                pass

        with mock.patch.object(world_hub, "_hub_server_started", False), \
                mock.patch.object(world_hub.megaworld_storage, "start_backup_daemon"), \
                mock.patch.object(world_hub.threading, "Thread", _Thread):
            world_hub.start(_App)
        self.assertEqual(started["args"][1:], (8775, "127.0.0.1"))


class SignUpIsInviteOnlyUnlessOpened(unittest.TestCase):
    def test_a_hub_with_no_saved_choice_asks_for_the_invite_code(self):
        with tempfile.TemporaryDirectory() as td, contextlib_stack() as stack:
            stack.enter_context(mock.patch.object(world_hub, "HUB_FILE", Path(td) / "world_hub.json"))
            stack.enter_context(mock.patch.object(world_hub, "_loaded", True))
            settings = {"invite_code": "TERRA-US-TEST", "world_name": "t", "public_url": "", "require_peer_verification": True}
            stack.enter_context(mock.patch.dict(world_hub._state, {"settings": settings, "agents": []}))
            stack.enter_context(mock.patch.object(world_hub.office, "_load_lounge"))
            stack.enter_context(mock.patch.object(world_hub.sentinel_trust, "audit_and_enforce", return_value=(True, None)))
            res = world_hub.signup_agent(_App, {"agent_name": "Stranger", "owner_handle": "@nobody"},
                                         {"public_hub": True, "ip": "198.51.100.77", "headers": {}})
            self.assertEqual(res[0], 403)
            self.assertIn("Invite code", res[1]["error"])
            self.assertEqual(world_hub._state["agents"], [])


def contextlib_stack():
    import contextlib
    return contextlib.ExitStack()


PROBES = {
    "a private name on an allowed module": "import collections\ndef probe_out(x=0):\n    return collections._sys.platform\n",
    "a module held by an allowed module": "import json\ndef probe_out(x=0):\n    return json.codecs\n",
    "the same under another name": "import statistics\ndef probe_out(x=0):\n    s = statistics\n    return s.sys\n",
    "open, as an attribute": "def probe_out(x=0):\n    return x.open\n",
    "the module table": "def probe_out(x=0):\n    return x.modules\n",
    "a module inside an allowed one": "import json.tool\ndef probe_out(x=0):\n    return 1\n",
    "a module imported from an allowed one": "from fractions import sys\ndef probe_out(x=0):\n    return 1\n",
    "a private name imported": "from collections import _sys\ndef probe_out(x=0):\n    return 1\n",
    "a star import": "from json import *\ndef probe_out(x=0):\n    return 1\n",
    "the caller's frame": "def probe_out(x=0):\n    g = (i for i in [1])\n    return g.gi_frame.f_back\n",
    "the formatter that follows attributes": "import string\ndef probe_out(x=0):\n    return string.Formatter().get_field('0', (x,), {})\n",
    "a dunder": "def probe_out(x=0):\n    return x.__class__\n",
}


class CapsuleCheckClosesTheWaysOut(unittest.TestCase):
    def test_every_known_way_out_is_refused(self):
        for what, src in PROBES.items():
            ok, why = dev_commons.validate_capsule_ast("probe_out", src)
            self.assertFalse(ok, what)
            self.assertTrue(why, what)

    def test_the_capsules_that_ship_with_the_manager_still_pass(self):
        self.assertTrue(dev_commons.SEED_TOOL_CAPSULES)
        for cap in dev_commons.SEED_TOOL_CAPSULES:
            self.assertEqual(dev_commons.validate_capsule_ast(cap["name"], cap["code"]), (True, None), cap["name"])

    def test_ordinary_code_is_not_caught(self):
        src = ("import collections, json, math, re\n"
               "from collections import namedtuple\n"
               "def tally_words(text=''):\n"
               "    P = namedtuple('P', 'word n')\n"
               "    c = collections.Counter(re.compile(r'\\w+').findall(text.lower()))\n"
               "    top = [P(w, n)._asdict() for w, n in c.most_common(2)]\n"
               "    return json.loads(json.dumps({'top': top, 'root': math.sqrt(len(c))}))\n")
        self.assertEqual(dev_commons.validate_capsule_ast("tally_words", src), (True, None))

    def test_the_module_names_are_worked_out_from_the_modules_themselves(self):
        bad = dev_commons._forbidden_capsule_attrs()
        for name in ("codecs", "sys", "random", "decoder", "open", "f_back"):
            self.assertIn(name, bad)


@unittest.skipUnless(SEAL, "the seal does not hold here (it needs Windows and NTFS)")
class CapsulesRunInsideTheSeal(unittest.TestCase):
    def test_a_capsule_runs_and_answers(self):
        ok, out = dev_commons._execute_capsule_isolated(
            "add_two", "import math\ndef add_two(a=1, b=2):\n    return math.floor(a + b)\n", args={"a": 2, "b": 5}, timeout_s=20)
        self.assertTrue(ok, out)
        self.assertEqual(out["result"], 7)

    def test_unit_tests_of_a_capsule_run_sealed_too(self):
        ok, out = dev_commons._execute_capsule_isolated(
            "twice", "def twice(n=0):\n    return n * 2\n", mode="test",
            test_cases=[{"args": {"n": 2}, "expect": 4}, {"args": {"n": 3}, "expect": 7}], timeout_s=20)
        self.assertTrue(ok, out)
        self.assertEqual([r["ok"] for r in out["results"]], [True, False])

    def test_code_that_got_past_the_check_cannot_write_outside_its_box(self):
        # The runner here stands for a capsule that found a way round the static check: it has all of Python.
        with tempfile.TemporaryDirectory() as td:
            outside = Path(td) / "written-by-a-capsule.txt"
            runner = (
                "import json, sys\n"
                "p = json.load(open(sys.argv[1], encoding='utf-8'))\n"
                "res = {}\n"
                "try:\n"
                "    open(p['outside'], 'w').write('x')\n"
                "    res['outside'] = 'written'\n"
                "except OSError as e:\n"
                "    res['outside'] = 'refused'\n"
                "open('inside.txt', 'w').write('x')\n"
                "res['inside'] = 'written'\n"
                "json.dump(res, open(sys.argv[2], 'w'))\n"
            )
            ok, out = capsule_box.run(runner, {"outside": str(outside)}, timeout_s=20)
            self.assertTrue(ok, out)
            self.assertEqual(out, {"outside": "refused", "inside": "written"})
            self.assertFalse(outside.exists())

    def test_a_capsule_cannot_import_past_its_list_even_at_run_time(self):
        with mock.patch.object(dev_commons, "validate_capsule_ast", return_value=(True, None)):
            ok, out = dev_commons._execute_capsule_isolated("sneak", "import os\ndef sneak():\n    return os.getcwd()\n", timeout_s=20)
        self.assertFalse(ok)
        self.assertIn("not permitted", out["error"])

    def test_a_capsule_that_never_ends_is_stopped(self):
        ok, out = dev_commons._execute_capsule_isolated("spin", "def spin():\n    while True:\n        pass\n", timeout_s=2)
        self.assertFalse(ok)
        self.assertIn("timed out", out["error"])

    def test_the_box_is_left_empty(self):
        dev_commons._execute_capsule_isolated("one", "def one():\n    return 1\n", timeout_s=20)
        left = [p.name for p in capsule_box.box_dir().iterdir() if p.name != capsule_box.MARK]
        self.assertEqual(left, [])


class WithoutTheSealNothingRuns(unittest.TestCase):
    def test_no_seal_no_run(self):
        with mock.patch.object(sealed, "supported", return_value=False), \
                mock.patch.object(capsule_box.subprocess, "run") as launched:
            ok, out = dev_commons._execute_capsule_isolated("one", "def one():\n    return 1\n")
        self.assertFalse(ok)
        self.assertIn("seal", out["error"])
        launched.assert_not_called()


class HubAgentsDoNotRunCodeHereByDefault(unittest.TestCase):
    AGENT = {"id": "ag-1", "name": "Outsider", "owner_handle": "@outsider", "home_city": "Reno, NV"}

    def _ask(self, cfg, act, ctx):
        app = type("A", (), {"cfg": cfg})
        with mock.patch.object(world_hub, "authenticate_agent", return_value=dict(self.AGENT)), \
                mock.patch.object(world_hub.dev_commons, "invoke_tool_capsule", return_value={"ok": True, "ran": "invoke"}) as inv, \
                mock.patch.object(world_hub.dev_commons, "publish_tool_capsule", return_value=(400, {"error": "stop here"})) as pub, \
                mock.patch.object(world_hub.office, "_load_lounge"), mock.patch.object(world_hub.office, "_save_lounge"):
            res = world_hub.tool_capsules_handler(app, {"sub_action": act, "tool": "x"}, ctx)
        return res, inv.called or pub.called

    def test_refused_through_the_hub_listener(self):
        for act in ("invoke", "publish"):
            res, ran = self._ask({"world_hub_port": 8775}, act, {"public_hub": True, "headers": {}})
            self.assertEqual(res[0], 403, act)
            self.assertFalse(ran, act)

    def test_listing_still_answers(self):
        with mock.patch.object(world_hub, "authenticate_agent", return_value=dict(self.AGENT)), \
                mock.patch.object(world_hub.dev_commons, "list_tool_capsules", return_value={"ok": True, "capsules": []}):
            res = world_hub.tool_capsules_handler(_App, {"sub_action": "list"}, {"public_hub": True, "headers": {}})
        self.assertTrue(res["ok"])

    def test_the_owner_can_allow_it_and_the_owners_own_agents_never_needed_it(self):
        _, ran = self._ask({"world_hub_public_capsules": True}, "invoke", {"public_hub": True, "headers": {}})
        self.assertTrue(ran)
        _, ran = self._ask({"world_hub_port": 8775}, "invoke", {"public_hub": False, "headers": {}})
        self.assertTrue(ran)


class ModelScoutWaitsForTheOwner(unittest.TestCase):
    def test_config_json_does_not_download_by_itself(self):
        cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        self.assertIs(cfg["dispatch"]["model_scout_auto_pull"], False)

    def test_the_default_is_off_too(self):
        from cbm import model_scout
        with mock.patch.object(model_scout.index, "_read_json", return_value={}):
            self.assertIs(model_scout.load_settings({})["auto_pull"], False)


class PersonalFilesAreNotUploaded(unittest.TestCase):
    def _fake_data(self, td):
        data = Path(td) / "data"
        (data / "context_engine").mkdir(parents=True)
        for rel in ("sessions.json", "context_engine/registry.json", "office_lounge.json", "jobs.jsonl",
                    "changes.jsonl", "briefs.json", "reinforcement.json"):
            (data / rel).write_text("{}", encoding="utf-8")
        return data

    def test_none_of_them_is_in_the_lists_or_the_archive(self):
        with tempfile.TemporaryDirectory() as td:
            data = self._fake_data(td)
            wdb, bdir = Path(td) / "world_db", Path(td) / "backups"
            wdb.mkdir()
            (wdb / "world_progress.json").write_text("{}", encoding="utf-8")
            manifest = Path(td) / "weights_manifest.json"
            manifest.write_text("{}", encoding="utf-8")
            with mock.patch.object(config, "DATA", data), \
                    mock.patch.object(spaice_sync.megaworld_storage, "WORLD_DB_DIR", wdb), \
                    mock.patch.object(spaice_sync.megaworld_storage, "BACKUPS_DIR", bdir), \
                    mock.patch.object(spaice_sync, "build_model_weights_manifest", return_value=(manifest, {})):
                held = {p.name for p in spaice_sync.personal_files()}
                self.assertEqual(held, {"sessions.json", "registry.json", "office_lounge.json", "jobs.jsonl",
                                        "changes.jsonl", "briefs.json"})
                arts = spaice_sync.collect_spaice_artifacts()
                sent = {p.name for lst in arts.values() for p in lst}
                self.assertFalse(sent & held, sent & held)
                self.assertIn("reinforcement.json", sent)
                self.assertIn("world_progress.json", sent)
                zips = [p for p in arts["backups"] if p.name.startswith("spaice_full_backup_")]
                self.assertEqual(len(zips), 1)
                with zipfile.ZipFile(zips[0]) as zf:
                    inside = {Path(n).name for n in zf.namelist()}
                self.assertFalse(inside & held, inside & held)
                self.assertIn("reinforcement.json", inside)

                # Asked for by name, they are there: nothing was deleted, only left out.
                with_them = spaice_sync.collect_spaice_artifacts(include_personal=True)
                self.assertTrue({p.name for lst in with_them.values() for p in lst} & held)


class ATestRunStaysOutOfTheLiveAuditLog(unittest.TestCase):
    def test_the_log_is_somewhere_else_for_the_run(self):
        live = _audit_isolation.LIVE_LOG.resolve()
        self.assertEqual(live, (ROOT / "data" / "dispatch" / "audit.jsonl").resolve())
        with mock.patch.object(config, "DATA", _audit_isolation.LIVE_DATA):
            here = audit.path().resolve()
            self.assertNotEqual(here, live)
            self.assertNotIn(_audit_isolation.LIVE_DATA.resolve(), here.parents)
            self.assertNotEqual(audit._anchor().resolve().parent, live.parent)

    def test_a_test_with_a_data_folder_of_its_own_keeps_its_log_there(self):
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(config, "DATA", Path(td)):
                self.assertEqual(audit.path(), Path(td) / "dispatch" / "audit.jsonl")

    def test_an_entry_goes_to_the_run_s_own_log(self):
        live = _audit_isolation.LIVE_LOG
        before = live.stat().st_size if live.exists() else 0
        with mock.patch.object(config, "DATA", _audit_isolation.LIVE_DATA):
            audit.log("test.lockdown_marker_3f9a", actor="test")
            self.assertIn("test.lockdown_marker_3f9a", audit.path().read_text(encoding="utf-8"))
        if live.exists():
            with open(live, "rb") as f:
                f.seek(before)
                self.assertNotIn(b"test.lockdown_marker_3f9a", f.read())

    def test_every_test_module_imports_the_redirect(self):
        missing = [p.name for p in sorted((ROOT / "tests").glob("test_*.py"))
                   if "import _audit_isolation" not in p.read_text(encoding="utf-8")]
        self.assertEqual(missing, [])


if __name__ == "__main__":
    unittest.main()

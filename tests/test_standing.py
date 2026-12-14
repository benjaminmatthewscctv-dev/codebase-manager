"""Standing approvals: the record of what the owner approved, the rules made from it, and the gate that asks them.

Run from the codebase-manager folder:  python -m unittest discover -s tests -v
Everything is written to a temporary folder. No agent is started: a job that is let through is only noted.
"""
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log
from cbm import capacity, config, crew, dispatch, standing  # noqa: E402

GB = capacity.GB
_real = (config.DATA, dispatch.elevate.get, dispatch._http, capacity.probe, dispatch.get)
_tmp = None
INFO = [{"name": "plain:14b", "size": 8 * GB, "params": "14.8B", "caps": ["completion", "tools"]}]
PC = {"actor": "local", "route": "local"}
PHONE = {"actor": "device:phone", "route": "tailscale", "remote": True}


class _Elevation:
    listeners = []

    def ready(self):
        return False, "not in this test"


def _probe(cfg, fresh=False):
    return {"threads": 16, "card": "test card",
            "memory": {"ram_total": 64 * GB, "ram_free": 32 * GB, "commit_limit": 84 * GB, "commit_free": 20 * GB},
            "vram": {"total": 16 * GB, "known": True, "used": 5 * GB, "ours": 0, "servers": 0, "others": 5 * GB,
                     "spilled": 0, "holders": []},
            "ollama": {"parallel": 4, "source": "test", "runners": []}}


def setUpModule():
    global _tmp
    _tmp = Path(tempfile.mkdtemp(prefix="cbm-test-"))
    config.DATA = _tmp
    dispatch.elevate.get = lambda cfg: _Elevation()
    dispatch._http = lambda url, *a, **k: {"models": []}
    capacity.probe = _probe


def tearDownModule():
    config.DATA, dispatch.elevate.get, dispatch._http, capacity.probe, dispatch.get = _real
    shutil.rmtree(_tmp, ignore_errors=True)


def new_dispatcher():
    d = dispatch.Dispatcher({"roots": [str(_tmp)], "containers": [], "dispatch": {}})
    d.settings.update(pc_control="ask", level=1, remote_max_scope="machine", executor="auto", web=True,
                      rules="auto", rule_after=3)
    d.availability = lambda: {"claude": {"available": True, "why": ""}, "gemini": {"available": True, "why": ""},
                              "local": {"available": True, "why": "", "models": ["plain:14b"],
                                        "tools": ["plain:14b"], "info": INFO}}
    d.projects = lambda: {}
    d._hub_consider = lambda kind: None
    d._route = lambda task: ({"scope": task["_req"].get("scope") or "read", "prompt": task["text"],
                              "reason": "the router's reason"}, "test router")
    return d


def wait_for(cond, seconds=5.0):
    end = time.time() + seconds
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.01)
    return cond()


def task(text="Restart the speech service", actor="local", **req):
    return {"id": "t-1", "text": text, "actor": actor, "_req": req}


def plan(scope, project=None, executor="claude", **more):
    return {"scope": scope, "project": project, "executor": executor, "target": project or "this PC", **more}


class Functions(unittest.TestCase):
    def key(self, t, p):
        return (standing.what(t, p) or {}).get("key")

    def test_the_workroom_and_an_overwrite_are_one_function_for_each_project(self):
        a, b = standing.what(task("fix the bug"), plan("workroom", "gauge")), standing.what(task("add a test"),
                                                                                           plan("workroom", "gauge"))
        self.assertEqual(a["key"], b["key"])
        self.assertEqual((a["scope"], a["label"]), ("workroom", "Work on a workroom copy of gauge"))
        self.assertNotEqual(a["key"], self.key(task(), plan("workroom", "studio")))
        self.assertNotEqual(a["key"], self.key(task(), plan("overwrite", "gauge")))
        self.assertEqual(standing.what(task(), plan("workroom"))["label"], "Work in a scratch room")
        self.assertIn("Overwrite gauge", standing.what(task(), plan("overwrite", "gauge"))["label"])

    def test_control_of_the_pc_is_one_function_for_each_request_word_for_word_and_each_agent(self):
        a = self.key(task("Restart the speech service"), plan("machine"))
        self.assertEqual(a, self.key(task("  restart the   SPEECH service. "), plan("machine")))
        self.assertNotEqual(a, self.key(task("Restart the speech service and delete its log"), plan("machine")))
        self.assertNotEqual(a, self.key(task("Restart the speech service"), plan("machine", executor="local")))
        self.assertNotEqual(a, self.key(task("Restart the speech service"), plan("machine", "gauge")))
        label = standing.what(task("Restart the speech service"), plan("machine"))["label"]
        self.assertEqual(label, 'On this PC, by Claude Code: "Restart the speech service"')

    def test_a_download_a_named_step_and_a_raised_job_are_their_own(self):
        pull = standing.what(task("Download the model x"), plan("machine", executor="manager", kind="pull"))
        self.assertEqual(pull["key"], "machine|pull")
        step = standing.what(task("a long brief", func=crew.DRAFT_FUNC), plan("machine"))
        other = standing.what(task("another brief altogether", func=crew.DRAFT_FUNC), plan("machine"))
        self.assertEqual(step["key"], other["key"])
        self.assertIn("Video workflow: the drafting agent, with control of this PC", step["label"])
        raised = standing.what(task("a long brief", func=crew.DRAFT_FUNC, raised={"from": "t-0"}), plan("machine"))
        self.assertNotEqual(raised["key"], step["key"])
        self.assertIn("asks for more access", raised["label"])
        self.assertIsNone(standing.func({"key": "Not a key!", "label": "x"}))
        self.assertIsNone(standing.func("video.draft"))

    def test_reading_an_administrator_command_and_a_job_nobody_asked_for_are_never_recorded(self):
        self.assertIsNone(standing.what(task(), plan("read")))
        self.assertIsNone(standing.what(task(), plan("admin")))
        self.assertIsNone(standing.what(task(actor="dispatcher"), plan("machine", executor="manager", kind="pull")))


class Record(unittest.TestCase):
    def setUp(self):
        self.path = _tmp / "book" / "rules.json"
        shutil.rmtree(self.path.parent, ignore_errors=True)
        self.book = standing.Book(self.path)
        self.fn = standing.what(task(), plan("machine"))
        self.key = self.fn["key"]

    def answer(self, *answers, mode="auto", after=3):
        out = None
        for i, a in enumerate(answers):
            self.book.asked(self.fn, f"t-{i}")
            out = self.book.decided(self.key, a, f"t-{i}", mode, after)
        return out

    def test_three_in_a_row_make_a_rule_and_it_is_still_there_after_a_restart(self):
        self.assertIsNone(self.answer(True, True))
        self.assertIsNone(self.book.rule(self.key))
        self.assertEqual(self.book.view(3)["record"][0]["left"], 1)
        what, item = self.answer(True)
        self.assertEqual((what, item["rule"]["state"], item["rule"]["by"], item["rule"]["after"], item["approved"]),
                         ("made", "on", "your approvals", 3, 3))
        self.assertEqual(self.book.rule(self.key)["label"], self.fn["label"])
        self.book.used(self.key, "t-9")
        again = standing.Book(self.path)
        self.assertEqual((again.rule(self.key)["rule"]["used"], again.rule(self.key)["rule"]["last_task"]), (1, "t-9"))
        self.assertEqual((len(again.view()["rules"]), again.view()["record"]), (1, []))

    def test_a_no_starts_the_count_again_and_a_narrower_yes_is_not_a_yes(self):
        self.assertIsNone(self.answer(True, True, False, True, True))
        self.assertIsNone(self.answer(None, True, True))
        it = self.book.view()["record"][0]
        self.assertEqual((it["asked"], it["approved"], it["denied"], it["streak"]), (8, 6, 1, 2))
        self.assertEqual(self.answer(True)[0], "made")

    def test_offered_rules_approve_nothing_and_off_makes_none(self):
        self.assertIsNone(self.answer(True, True, True, True, mode="off"))
        what, item = self.answer(True, mode="offer")
        self.assertEqual((what, item["rule"]["state"]), ("offered", "offered"))
        self.assertIsNone(self.book.rule(self.key))
        self.assertIsNone(self.answer(False, mode="offer"))             # a no takes the offer away again
        self.assertEqual(self.book.view()["rules"], [])

    def test_a_no_to_what_a_rule_covers_pauses_the_rule(self):
        self.answer(True, True, True)
        what, item = self.answer(False)
        self.assertEqual((what, item["rule"]["state"], item["rule"]["why"]), ("paused", "paused", "you said no to it"))
        self.assertIsNone(self.book.rule(self.key))
        self.assertIsNone(self.answer(True, True, True, True))          # paused stays paused until it is switched on
        self.assertEqual(self.book.change(self.key, "on")["rule"]["state"], "on")

    def test_a_rule_the_owner_removed_is_not_made_again_by_itself(self):
        self.answer(True, True, True)
        gone = self.book.change(self.key, "remove")
        self.assertEqual((gone["rule"], gone["quiet"], gone["streak"]), (None, True, 0))
        self.assertIsNone(self.answer(True, True, True, True, True))
        self.assertIsNone(self.book.view()["record"][0]["left"])
        made = self.book.change(self.key, "on", "local")                # by hand it can be
        self.assertEqual((made["rule"]["state"], made["rule"]["by"], made["quiet"]), ("on", "you (local)", False))

    def test_pause_remove_and_forget(self):
        self.assertIsNone(self.book.change(self.key, "on"))             # nothing is known by that name yet
        self.book.asked(self.fn, "t-0")
        self.assertIsNone(self.book.change(self.key, "pause"))          # there is no rule to pause
        self.assertIsNone(self.book.change(self.key, "explode"))
        self.book.change(self.key, "on")
        self.assertEqual(self.book.change(self.key, "pause", "device:phone")["rule"]["state"], "paused")
        self.assertIsNone(self.book.rule(self.key))
        self.book.change(self.key, "forget")
        self.assertEqual(self.book.view(), {"rules": [], "record": []})
        self.assertIsNone(self.book.decided(self.key, True, "t-1"))

    def test_the_record_is_bounded_and_rules_outlive_it(self):
        self.answer(True, True, True)
        for i in range(standing.KEEP + 20):
            self.book.asked({"key": f"workroom|p{i}", "label": f"p{i}", "scope": "workroom"}, "t-x")
        view = self.book.view()
        self.assertEqual(len(view["rules"]) + len(view["record"]), standing.KEEP)
        self.assertEqual(view["rules"][0]["key"], self.key)
        self.assertEqual(view["record"][0]["key"], f"workroom|p{standing.KEEP + 19}")


class Gate(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(_tmp / "dispatch", ignore_errors=True)
        self.d = new_dispatcher()
        self.ran = []
        self.d._run = lambda t: self.ran.append(t["id"])

    def job(self, text="Restart the speech service", scope="machine", **kw):
        t = self.d.submit(text, scope=scope, **kw)
        self.assertTrue(wait_for(lambda: t["plan"] is not None or t["state"] == "failed"), t["state"])
        return t

    def asks(self, t):
        return wait_for(lambda: t["state"] == "needs_approval", 2.0)

    def yes(self, n, ctx=PC, **kw):
        last = None
        for _ in range(n):
            last = self.job(**kw)
            self.assertTrue(self.asks(last), last["state"])
            self.d.approve(last["id"], None, None, ctx)
            self.assertTrue(wait_for(lambda: last["id"] in self.ran))
        return last

    def test_what_was_approved_three_times_in_a_row_is_approved_from_then_on(self):
        third = self.yes(3)
        self.assertTrue(any("3 times in a row" in e["text"] and "by rule r-" in e["text"] for e in third["events"]))
        view = self.d.rules_view()
        self.assertEqual((view["mode"], view["after"], len(view["rules"]), view["record"]), ("auto", 3, 1, []))
        rule = view["rules"][0]["rule"]
        fourth = self.job()
        self.assertTrue(wait_for(lambda: fourth["id"] in self.ran), fourth["state"])
        self.assertEqual((fourth["grant"]["by"], fourth["grant"]["rule"], fourth["grant"]["auto"]),
                         (f"your rule {rule['id']}", rule["id"], True))
        self.assertTrue(any(f"Approved by your rule {rule['id']}" in e["text"] for e in fourth["events"]))
        used = self.d.rules_view()["rules"][0]["rule"]
        self.assertEqual((used["used"], used["last_task"]), (1, fourth["id"]))
        other = self.job("Restart the speech service and wipe the disk")     # other words: asked as ever
        self.assertTrue(self.asks(other))
        gemini = self.job(executor="gemini")                                  # another agent: asked as ever
        self.assertTrue(self.asks(gemini))
        self.assertNotIn(other["id"], self.ran)

    def test_a_restart_keeps_the_rules(self):
        self.yes(3)
        self.d = new_dispatcher()
        self.d._run = lambda t: self.ran.append(t["id"])
        t = self.job()
        self.assertTrue(wait_for(lambda: t["id"] in self.ran), t["state"])

    def test_a_no_in_between_starts_the_count_again(self):
        self.yes(2)
        no = self.job()
        self.assertTrue(self.asks(no))
        self.d.deny(no["id"], PC)
        self.yes(2)
        self.assertEqual(self.d.rules_view()["rules"], [])
        self.assertEqual(self.d.rules_view()["record"][0]["left"], 1)
        self.yes(1)
        self.assertEqual(len(self.d.rules_view()["rules"]), 1)

    def test_a_rule_gives_no_more_than_could_be_given_by_hand(self):
        self.yes(3)
        self.d.settings["remote_max_scope"] = "workroom"            # a phone may not approve control of the PC
        phone = self.job(actor="device:phone", route="tailscale")
        self.assertTrue(self.asks(phone))
        self.d.settings["remote_max_scope"] = "machine"
        lan = self.job(actor="device:phone", route="lan")           # not a route such a job is taken on
        self.assertEqual(lan["state"], "failed")
        self.d.settings["pc_control"] = "off"
        off = self.job()
        self.assertEqual(off["state"], "failed")
        self.d.settings["pc_control"] = "ask"
        self.d.set_settings({"rules": "off"}, PC)                   # the rule is still there and approves nothing
        quiet = self.job()
        self.assertTrue(self.asks(quiet))
        self.assertEqual(len(self.d.rules_view()["rules"]), 1)
        self.d.set_settings({"rules": "auto"}, PC)
        again = self.job()                                          # one job, and it is waited for: a job is
        self.assertTrue(wait_for(lambda: again["id"] in self.ran), again["state"])  # planned before it is run
        self.assertEqual([i for i in (phone["id"], lan["id"], off["id"], quiet["id"]) if i in self.ran], [])

    def test_a_job_raised_by_its_agent_is_another_function_and_needs_its_own_approvals(self):
        self.d.settings.update(level=3, pc_control="auto")
        more = "NEEDS MORE ACCESS: machine - the setting is in the registry"
        for n in range(3):
            first = self.job(scope="read")
            new = self.d._more(first, "read", more)
            self.assertTrue(self.asks(new), (n, new["state"]))      # the level never approves this one
            self.d.approve(new["id"], None, None, PC)
        first = self.job(scope="read")
        new = self.d._more(first, "read", more)
        self.assertTrue(wait_for(lambda: new["id"] in self.ran), new["state"])
        self.assertIn("your rule r-", new["grant"]["by"])
        self.assertIn("asks for more access", self.d.rules_view()["rules"][0]["label"])

    def test_offered_rules_wait_for_the_pc_and_the_workroom_is_learned_like_the_rest(self):
        self.d.settings.update(level=0, rules="offer", rule_after=2)
        last = self.yes(2, text="Tidy the notes", scope="workroom")
        self.assertTrue(any("offered on the Agents page" in e["text"] for e in last["events"]))
        t = self.job("Write the notes down", scope="workroom")
        self.assertTrue(self.asks(t))
        key = self.d.rules_view()["rules"][0]["key"]
        with self.assertRaises(dispatch.Refused) as e:
            self.d.rule_change({"key": key, "action": "on"}, PHONE)
        self.assertEqual(e.exception.status, 403)
        self.d.rule_change({"key": key, "action": "on"}, PC)
        t = self.job("Something else in a scratch room", scope="workroom")
        self.assertTrue(wait_for(lambda: t["id"] in self.ran), t["state"])
        view = self.d.rule_change({"key": key, "action": "pause"}, PHONE)       # a phone may always ask for more
        self.assertEqual(view["rules"][0]["rule"]["state"], "paused")
        self.assertTrue(self.asks(self.job("And again", scope="workroom")))

    def test_what_changes_a_rule_is_checked_and_written_down(self):
        for body, status in (({"key": "nothing", "action": "pause"}, 404), ({"key": "x", "action": "explode"}, 400),
                             ({"action": "remove"}, 404)):
            with self.assertRaises(dispatch.Refused) as e:
                self.d.rule_change(body, PC)
            self.assertEqual(e.exception.status, status, body)
        for body in ({"rules": "always"}, {"rule_after": 1}, {"rule_after": 11}, {"rule_after": True},
                     {"rule_after": "3"}):
            with self.assertRaises(dispatch.Refused):
                self.d.set_settings(body, PC)
        with self.assertRaises(dispatch.Refused):
            self.d.set_settings({"rules": "auto", "rule_after": 2}, PHONE)
        self.assertEqual(self.d.set_settings({"rule_after": 5}, PC)["rule_after"], 5)
        self.assertEqual(                                           # and it is still 5 after a restart
dispatch.Dispatcher({"roots": [str(_tmp)], "containers": [], "dispatch": {}})
                         .settings["rule_after"], 5)

    def test_the_owner_is_told_in_plain_words_what_the_rules_are(self):
        lines = "\n".join(self.d.access_lines())
        self.assertIn("approved the same thing 3 times in a row", lines)
        self.d.settings["rules"] = "off"
        self.assertIn("Standing approvals are switched off", "\n".join(self.d.access_lines()))


class _App:
    def __init__(self, d):
        self.cfg = d.cfg


class Page(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(_tmp / "dispatch", ignore_errors=True)
        self.d = new_dispatcher()
        self.d._run = lambda t: None
        self.app = _App(self.d)
        dispatch.get = lambda cfg: self.d

    def call(self, method, path, body=None, route="tailscale"):
        ctx = {"actor": "local" if route == "local" else "device:phone", "remote": route != "local", "route": route}
        out = crew.routes(self.app)[(method, path)](self.app, body or {}, ctx)
        return out if isinstance(out, tuple) else (200, out)

    def test_the_overview_carries_the_rules_and_only_the_pc_sets_how_they_are_made(self):
        o = self.call("GET", "/api/crew")[1]["rules"]
        self.assertEqual((o["mode"], o["after"], o["rules"], o["record"], o["can_change"]), ("auto", 3, [], [], False))
        self.assertTrue(self.call("GET", "/api/crew", route="local")[1]["rules"]["can_change"])
        for route in ("tailscale", "lan", "web"):
            self.assertEqual(self.call("POST", "/api/crew/rules", {"mode": "off"}, route=route)[0], 403)
        self.assertEqual(self.d.settings["rules"], "auto")
        self.assertEqual(self.call("POST", "/api/crew/rules", {"mode": "sometimes"}, route="local")[0], 400)
        code, o = self.call("POST", "/api/crew/rules", {"mode": "offer", "after": 4}, route="local")
        self.assertEqual((code, o["mode"], o["after"]), (200, "offer", 4))

    def test_a_line_of_the_record_becomes_a_rule_at_the_pc_and_is_removed_from_anywhere(self):
        t = self.d.submit("Restart the speech service", scope="machine")
        self.assertTrue(wait_for(lambda: t["state"] == "needs_approval"))
        key = self.call("GET", "/api/crew")[1]["rules"]["record"][0]["key"]
        self.assertEqual(self.call("POST", "/api/crew/rules", {"key": key, "action": "on"})[0], 403)
        code, o = self.call("POST", "/api/crew/rules", {"key": key, "action": "on"}, route="local")
        self.assertEqual((code, o["rules"][0]["rule"]["state"], o["record"]), (200, "on", []))
        code, o = self.call("POST", "/api/crew/rules", {"key": key, "action": "remove"}, route="lan")
        self.assertEqual((code, o["rules"], o["record"][0]["quiet"]), (200, [], True))
        self.assertEqual(self.call("POST", "/api/crew/rules", {"key": "nothing", "action": "pause"})[0], 404)
        self.d.deny(t["id"], PC)

    def test_the_drafting_step_is_known_by_its_name_not_by_its_brief(self):
        a = self.d.submit("Draft the package for episode one. A long brief.", scope="machine", executor="claude",
                          direct=True, func=crew.DRAFT_FUNC)
        b = self.d.submit("Draft the package for episode two. Other words.", scope="machine", executor="claude",
                          direct=True, func=crew.DRAFT_FUNC)
        c = self.d.submit("Draft the package for episode two. Other words.", scope="machine", executor="claude",
                          func=crew.DRAFT_FUNC)                              # not the manager's own brief: no name
        self.assertTrue(wait_for(lambda: all(t["state"] == "needs_approval" for t in (a, b, c))))
        record = self.d.rules_view()["record"]
        self.assertEqual(sorted(i["asked"] for i in record), [1, 2])
        self.assertTrue(any(i["key"] == "machine|claude|func:video.draft" and i["asked"] == 2 for i in record))
        for t in (a, b, c):
            self.d.deny(t["id"], PC)


if __name__ == "__main__":
    unittest.main()

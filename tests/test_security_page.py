"""The Security tab's routes: who may see and manage the security log, the link to Harbor's Sentry through a
shared folder, and the two switches that are asked for as admin requests.

Run from the codebase-manager folder:  python -m unittest discover -s tests -v
Everything is written to a temporary folder; the manager's own data, Harbor and the firewall are not touched.
"""
import json
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log
from cbm import config, elevate, security  # noqa: E402
from cbm.workroom import Refused  # noqa: E402

_real_data, _real_get, _tmp = config.DATA, elevate.get, None


class _Helper:
    """Stands in for the elevation helper's client: records what would be asked, runs nothing."""
    ok = True
    asked = []

    def ready(self):
        return (True, "") if self.ok else (False, "no fingerprint key is enrolled yet")

    def request(self, command, cwd="", reason="", task=None, actor="local", timeout=None):
        if not self.ok:
            raise Refused("an admin command cannot be approved right now", 409)
        self.asked.append({"command": command, "reason": reason, "actor": actor})
        return {"id": "a-test1234", "exp": 1234}


class _App:
    cfg = {}


def setUpModule():
    global _tmp
    _tmp = Path(tempfile.mkdtemp(prefix="cbm-test-"))
    config.DATA = _tmp
    elevate.get = lambda cfg: _Helper()


def tearDownModule():
    config.DATA = _real_data
    elevate.get = _real_get
    shutil.rmtree(_tmp, ignore_errors=True)


def ctx(route):
    return {"actor": "local" if route == "local" else "device:phone", "remote": route != "local", "route": route}


def call(method, path, body=None, route="tailscale"):
    out = security.routes(_App())[(method, path)](_App(), body or {}, ctx(route))
    return out if isinstance(out, tuple) else (200, out)


class WhoMayManage(unittest.TestCase):
    def test_the_pc_and_tailscale_are_answered(self):
        for route in ("local", "tailscale"):
            code, body = call("GET", "/api/security", route=route)
            self.assertEqual((code, body["route"]), (200, route))

    def test_the_home_network_and_the_website_are_not(self):
        routes = security.routes(_App())
        for route in ("lan", "web", None, "something-new"):
            for method, path in routes:
                code, body = call(method, path, {"address": "8.8.8.8", "do": "unban", "ip": "8.8.8.8", "switch": "blocking",
                                                 "on": True, "name": "attacks"}, route=route)
                self.assertEqual(code, 403, (route, method, path))
                self.assertIn("Tailscale", body["error"])
        self.assertEqual(_Helper.asked, [])
        self.assertFalse((security.harbor_dir() / "commands.jsonl").exists())

    def test_the_state_every_page_polls_carries_counts_only(self):
        self.assertEqual(set(security.state(_App())), {"refused", "alerts", "since", "blocked"})


class BlockingHere(unittest.TestCase):
    def test_block_for_as_long_as_asked_then_unblock(self):
        code, body = call("POST", "/api/security/ban", {"address": "45.134.26.7", "hours": 2})
        self.assertEqual(code, 200)
        self.assertAlmostEqual(body["until"], time.time() + 7200, delta=10)
        self.assertTrue(security.banned("45.134.26.7"))
        code, body = call("POST", "/api/security/ban", {"address": "45.134.26.7", "hours": 1})     # shorter again: exact
        self.assertAlmostEqual(body["until"], time.time() + 3600, delta=10)
        self.assertEqual(call("POST", "/api/security/unban", {"address": "45.134.26.7"}), (200, {"ok": True}))
        self.assertFalse(security.banned("45.134.26.7"))
        rows = call("GET", "/api/security/log", {"name": "events", "hours": 1})[1]["rows"]
        mine = [e for e in rows if e.get("address") == "45.134.26.7"]
        self.assertEqual([e["kind"] for e in mine], ["unban", "ban", "ban"])                       # newest first
        self.assertTrue(all(e["level"] == "notice" for e in mine))                                 # your own change, no alert
        self.assertIn("device:phone", mine[-1]["reason"])

    def test_this_pc_the_home_and_the_tailnet_are_never_blocked(self):
        for address in ("127.0.0.1", "192.168.1.20", "100.101.188.108", "not an address", ""):
            self.assertEqual(call("POST", "/api/security/ban", {"address": address})[0], 400, address)

    def test_only_the_three_logs_can_be_read(self):
        for name in ("bans.json", "known.json", "../config.json", ""):
            self.assertEqual(call("GET", "/api/security/log", {"name": name})[0], 400, name)


class HarborLink(unittest.TestCase):
    def test_not_linked_until_harbor_writes(self):
        shutil.rmtree(security.harbor_dir(), ignore_errors=True)
        code, body = call("GET", "/api/security/harbor")
        self.assertEqual((code, body["linked"]), (200, False))
        self.assertIn("RUN-13", body["run"])
        self.assertIsNone(body["switches"]["blocking"]["on"])

    def test_state_is_read_and_its_age_told(self):
        security.harbor_dir().mkdir(parents=True, exist_ok=True)
        state = {"t": time.time() - 5, "status": {"enforcing": True, "port_scan_watch": {"reading": True}}, "bans": []}
        (security.harbor_dir() / "state.json").write_text(json.dumps(state), encoding="utf-8")
        body = call("GET", "/api/security/harbor")[1]
        self.assertTrue(body["linked"] and body["alive"] and body["switches"]["blocking"]["on"])
        state["t"] = time.time() - 600
        (security.harbor_dir() / "state.json").write_text(json.dumps(state), encoding="utf-8")
        self.assertFalse(call("GET", "/api/security/harbor")[1]["alive"])
        (security.harbor_dir() / "state.json").write_text("{half a file", encoding="utf-8")
        self.assertFalse(call("GET", "/api/security/harbor")[1]["linked"])

    def test_a_command_is_one_line_with_who_asked(self):
        path = security.harbor_dir() / "commands.jsonl"
        before = path.read_text(encoding="utf-8").count("\n") if path.exists() else 0
        code, body = call("POST", "/api/security/harbor", {"do": "ban", "ip": " 45.134.26.7 ", "hours": 3, "note": "x" * 500})
        self.assertEqual(code, 200)
        lines = path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), before + 1)
        cmd = json.loads(lines[-1])
        self.assertEqual((cmd["id"], cmd["do"], cmd["ip"], cmd["hours"], cmd["by"]),
                         (body["id"], "ban", "45.134.26.7", 3.0, "device:phone"))
        self.assertLess(len(cmd["note"]), 130)                # cut short, with a mark that it was
        self.assertAlmostEqual(cmd["t"], time.time(), delta=5)

    def test_nothing_else_is_passed_on(self):
        path = security.harbor_dir() / "commands.jsonl"
        before = path.read_text(encoding="utf-8") if path.exists() else ""
        for do in ("format-the-disk", "", None, "clear-firewall", "BAN"):
            self.assertEqual(call("POST", "/api/security/harbor", {"do": do, "ip": "8.8.8.8"})[0], 400, do)
        self.assertEqual(path.read_text(encoding="utf-8") if path.exists() else "", before)


class Switches(unittest.TestCase):
    def setUp(self):
        _Helper.ok, _Helper.asked = True, []

    def test_a_switch_is_a_fixed_command_asked_for_not_run(self):
        code, body = call("POST", "/api/security/switch", {"switch": "portscan", "on": True})
        self.assertEqual((code, body["request"]), (200, "a-test1234"))
        self.assertEqual(_Helper.asked[-1]["command"], f"& '{security.SWITCH_SCRIPT}' -PortScan on")
        self.assertEqual(_Helper.asked[-1]["actor"], "device:phone")
        call("POST", "/api/security/switch", {"switch": "blocking", "on": False})
        self.assertEqual(_Helper.asked[-1]["command"], f"& '{security.SWITCH_SCRIPT}' -Blocking off")
        call("POST", "/api/security/switch", {"switch": "link", "on": False})                  # no on or off to it
        self.assertEqual(_Helper.asked[-1]["command"],
                         f"& '{security.SWITCH_SCRIPT}' -Link -PortScan on")

    def test_nothing_the_caller_sends_reaches_the_command(self):
        code, _ = call("POST", "/api/security/switch", {"switch": "portscan; Remove-Item C:\\ -Recurse", "on": True})
        self.assertEqual((code, _Helper.asked), (400, []))
        call("POST", "/api/security/switch", {"switch": "blocking", "on": "'; evil"})
        self.assertTrue(_Helper.asked[-1]["command"].endswith("-Blocking on"))

    def test_without_the_fingerprint_helper_it_is_refused_with_the_reason(self):
        _Helper.ok = False
        code, body = call("POST", "/api/security/switch", {"switch": "blocking", "on": True})
        self.assertEqual((code, _Helper.asked), (409, []))
        self.assertTrue(body["error"])
        sw = security.switches({}, {"linked": True, "status": {}})
        self.assertFalse(sw["can"])
        self.assertIn("fingerprint", sw["why"])


if __name__ == "__main__":
    unittest.main()

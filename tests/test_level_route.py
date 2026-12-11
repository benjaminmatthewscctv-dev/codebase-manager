"""The control level is changed at the PC, and from a paired phone over Tailscale: nothing else from a phone, and
over no other route.

Run from the codebase-manager folder:  python -m unittest discover -s tests -v
Everything is written to a temporary folder. Nothing is started.
"""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log
from cbm import audit, capacity, config, dispatch  # noqa: E402

_real = (config.DATA, dispatch.elevate.get, dispatch._http, capacity.probe)
_tmp = None
PC = {"actor": "local", "route": "local"}


def phone(route):
    return {"actor": "device:fold", "remote": True, **({"route": route} if route else {})}


class _Elevation:
    listeners = []

    def ready(self):
        return False, "not in this test"


def setUpModule():
    global _tmp
    _tmp = Path(tempfile.mkdtemp(prefix="cbm-test-"))
    config.DATA = _tmp
    dispatch.elevate.get = lambda cfg: _Elevation()
    dispatch._http = lambda url, *a, **k: {"models": []}


def tearDownModule():
    config.DATA, dispatch.elevate.get, dispatch._http, capacity.probe = _real
    shutil.rmtree(_tmp, ignore_errors=True)


def entries(kind):
    return [e for e in audit.read(None, 0, 400) if e.get("type") == kind]


class Level(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(_tmp / "dispatch", ignore_errors=True)
        self.d = dispatch.Dispatcher({"roots": [str(_tmp)], "containers": [], "dispatch": {}})
        self.d.settings.update(level=1, pc_control="ask", remote_max_scope="machine")

    def refused(self, body, ctx):
        with self.assertRaises(dispatch.Refused) as e:
            self.d.set_settings(body, ctx)
        self.assertEqual(e.exception.status, 403, body)
        return str(e.exception)

    def test_a_phone_on_tailscale_moves_the_level_up_and_down_and_it_is_written_down(self):
        out = self.d.set_settings({"level": 2}, phone("tailscale"))
        self.assertEqual((out["level"], out["level_can_change"], out["route"]), (2, True, "tailscale"))
        self.assertTrue(out["auto"]["overwrite"])
        self.assertEqual(self.d.set_settings({"level": 3}, phone("tailscale"))["level"], 3)
        self.assertEqual(self.d.set_settings({"level": 0}, phone("tailscale"))["level"], 0)
        last = entries("settings.changed")[-1]
        self.assertEqual((last["actor"], last["data"]["route"], last["data"]["changed"]),
                         ("device:fold", "tailscale", {"level": {"from": 3, "to": 0}}))
        again = dispatch.Dispatcher({"roots": [str(_tmp)], "containers": [], "dispatch": {}})
        self.assertEqual(again.settings["level"], 0)                    # it is saved like a change made at the PC

    def test_no_other_route_changes_it_and_the_attempt_is_logged(self):
        for route, name in (("lan", "the home network"), ("web", "the website address"), (None, "the website address"),
                            ("something-new", "the website address")):
            why = self.refused({"level": 3}, phone(route))
            self.assertIn("Tailscale", why)
            self.assertIn(name, why)
        self.assertEqual(self.d.settings["level"], 1)
        tried = entries("settings.refused")
        self.assertEqual(len(tried), 4)
        self.assertEqual((tried[0]["actor"], tried[0]["data"]["route"], tried[0]["data"]["asked"]),
                         ("device:fold", "lan", {"level": 3}))

    def test_a_phone_changes_the_level_and_nothing_else(self):
        for body in ({"pc_control": "auto"}, {"level": 3, "pc_control": "auto"}, {"web": False}, {"rules": "off"},
                     {"remote_max_scope": "machine"}, {"level": 2, "speak": True}, {"executor": "local"}, {}):
            self.assertIn("only the control level", self.refused(body, phone("tailscale")))
        self.assertEqual((self.d.settings["level"], self.d.settings["pc_control"]), (1, "ask"))
        for bad in (4, -1, "3", True, None, 2.0):
            with self.assertRaises(dispatch.Refused) as e:
                self.d.set_settings({"level": bad}, phone("tailscale"))
            self.assertEqual(e.exception.status, 400, bad)

    def test_a_phone_at_level_3_never_brings_automatic_pc_control_with_it(self):
        self.d.set_settings({"level": 3, "pc_control": "auto"}, PC)
        self.assertEqual(self.d._pc(), "auto")
        self.d.set_settings({"level": 2}, phone("tailscale"))           # stepping down takes automatic away
        self.assertEqual((self.d.settings["pc_control"], self.d._pc()), ("ask", "ask"))
        out = self.d.set_settings({"level": 3}, phone("tailscale"))     # and stepping up again does not bring it back
        self.assertEqual((out["level"], out["pc_control"], self.d._auto("machine", "local")), (3, "ask", False))
        self.d.settings.update(level=1, pc_control="auto")              # a file from somewhere else that says so
        self.assertEqual(self.d.set_settings({"level": 3}, phone("tailscale"))["pc_control"], "ask")

    def test_the_page_is_told_whether_this_route_may_change_it(self):
        self.assertEqual([self.d.control(ctx)["level_can_change"] for ctx in
                          (PC, {"actor": "local"}, phone("tailscale"), phone("lan"), phone("web"), phone(None))],
                         [True, True, True, False, False, False])
        self.assertEqual(self.d.control(phone("lan"))["route"], "lan")
        self.assertNotIn("level_can_change", self.d.control())
        self.assertEqual(self.d.set_settings({"level": 2, "pc_control": "off", "web": True}, PC)["level"], 2)
        self.d.availability = lambda: {e: {"available": True, "why": "", "tools": []} for e in dispatch.EXECUTORS}
        self.assertIn("connected over Tailscale", "\n".join(self.d.access_lines()))


if __name__ == "__main__":
    unittest.main()

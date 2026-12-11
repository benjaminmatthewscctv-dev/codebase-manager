"""The owner's real desktop for an agent, by fingerprint only (cbm/desktop.py, and the grant in cbm/elevate.py).

Run from the codebase-manager folder:  python -m unittest discover -s tests -v
No window is touched and no key of the owner's is used: the screen, the mouse and the keyboard are stand-ins, and the
"phone" is a key made here. What is tested: that nothing is given without a signature from a key in the store only
administrators can write, that a grant never reaches the elevation helper, and what a job may do while it holds
the desktop.
"""
import base64
import hashlib
import json
import secrets
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log
from cbm import config, desktop, elevate, p256, workroom  # noqa: E402

_real = (config.DATA, desktop.audit.log)
_tmp = None
PC, TAIL, LAN, WEB = ({"actor": "local"}, {"actor": "phone", "route": "tailscale", "remote": True},
                      {"actor": "phone", "route": "lan", "remote": True}, {"actor": "phone", "remote": True})


class App:
    cfg = {"port": 8765}


def setUpModule():
    global _tmp
    _tmp = Path(tempfile.mkdtemp(prefix="cbm-test-"))
    config.DATA = _tmp / "data"
    desktop.audit.log = lambda *a, **k: None


def tearDownModule():
    config.DATA, desktop.audit.log = _real
    shutil.rmtree(_tmp, ignore_errors=True)


class Phone:
    """A fingerprint key as a phone holds one: it signs a text, and the PC knows only its public half."""

    def __init__(self, name="phone"):
        self.d = secrets.randbelow(p256.N - 1) + 1
        x, y = p256._mul(self.d, p256.G)
        spki = base64.b64encode(p256.SPKI_HEAD + b"\x04" + x.to_bytes(32, "big") + y.to_bytes(32, "big")).decode()
        self.key = {"spki": spki, "code": p256.code(spki), "name": name}

    def sign(self, text):
        z = int.from_bytes(hashlib.sha256(text.encode("utf-8")).digest(), "big")
        while True:
            k = secrets.randbelow(p256.N - 1) + 1
            r = p256._mul(k, p256.G)[0] % p256.N
            s = pow(k, -1, p256.N) * (z + r * self.d) % p256.N
            if r and s:
                break

        def integer(n):
            b = n.to_bytes(32, "big").lstrip(b"\0") or b"\0"
            return b"\x02" + bytes([len(b) + (b[0] >> 7)]) + (b"\0" if b[0] >> 7 else b"") + b
        body = integer(r) + integer(s)
        return base64.b64encode(b"\x30" + bytes([len(body)]) + body).decode()


def an_elevation(helper_keys=(), ran=None):
    """The fingerprint store, with a stand-in for the elevated helper that notes what it was handed."""
    el = elevate.Elevation({})
    el.helper = lambda fresh=False: {"up": True, "elevated": True, "keys": list(helper_keys) or [Phone("other").key]}
    return el


WINDOWS = [
    {"hwnd": 11, "title": "notes.txt - Notepad", "program": "notepad.exe", "pid": 100, "rect": (100, 100, 800, 600),
     "small": False, "front": True},
    {"hwnd": 12, "title": "Codebase Manager - Google Chrome", "program": "chrome.exe", "pid": 101,
     "rect": (0, 0, 1200, 900), "small": False, "front": False},
    {"hwnd": 13, "title": "Database - KeePass", "program": "KeePass.exe", "pid": 102, "rect": (0, 0, 500, 400),
     "small": True, "front": False},
    {"hwnd": 14, "title": "Device Manager", "program": "mmc.exe", "pid": 103, "rect": (50, 50, 600, 500),
     "small": False, "front": False},
]
THINGS = [
    {"t": "Edit", "n": "Text editor", "x": 110, "y": 160, "w": 780, "h": 500, "on": True, "pw": False, "v": "hello", "f": True},
    {"t": "Button", "n": "Save", "x": 120, "y": 120, "w": 60, "h": 24, "on": True, "pw": False, "v": "", "f": False},
    {"t": "Edit", "n": "", "x": 300, "y": 120, "w": 100, "h": 24, "on": True, "pw": True, "v": "", "f": False},
]


class Screen:
    """A desktop store whose screen, mouse and keyboard are lists."""

    def __init__(self, on=True, keys=None):
        self.phone = Phone()
        self.d = desktop._Desktop()
        self.d.settings.update(on=on, minutes=10)
        self.d._save = lambda: None
        self.d.keys = lambda: (([self.phone.key] if keys is None else keys), "" if keys is None or keys else "no key")
        self.wins = [dict(w) for w in WINDOWS]
        self.things = [dict(t) for t in THINGS]
        self.sent, self.mouse, self.front_ok, self.cover = [], (5, 5), True, None
        d = self.d
        d.windows = lambda: [dict(w) for w in self.wins]
        d.elements = lambda hwnd: [dict(t) for t in self.things]
        d.bring = self._bring
        d.click = lambda x, y, button="left", twice=False: self._do("click", x, y, button, twice)
        d.scroll = lambda x, y, n: self._do("scroll", x, y, n)
        d.type_text = lambda text: self.sent.append(("type", text))
        d.press = lambda vks: self.sent.append(("press", tuple(vks)))
        d.cursor = lambda: self.mouse
        d.owner_of_point = lambda x, y: self.cover or next(w["hwnd"] for w in self.wins if w["front"])
        d.admin_window = lambda pid: pid == 103
        d.control = staticmethod(lambda app: "ask")
        self.el = an_elevation()
        self.el.kinds[desktop.KIND] = {"keys": lambda: d.keys()[0], "what": "desktop control"}
        self.events, self.alive, self.pc = [], True, "ask"
        self.host = {"pc": lambda: self.pc, "elevate": lambda: self.el, "event": self.events.append,
                     "alive": lambda: self.alive, "extend": lambda s: None}

    def _bring(self, hwnd):
        if self.front_ok:
            for w in self.wins:
                w["front"] = w["hwnd"] == hwnd
        return self.front_ok

    def _do(self, what, x, y, *more):
        self.sent.append((what, x, y) + more)
        self.mouse = (x, y)

    def offer(self, task="t-1", scope="workroom"):
        return self.d.offer({"id": task, "actor": "local", "model": "m"}, scope, self.host)

    def hold(self, task="t-1", minutes=10):
        self.d.begin(task, minutes, "a-1", self.phone.key["code"], "to press Save")
        return self.offer(task)

    def ask_and(self, answer, offer=None, minutes=None):
        """The agent asks; the 'owner' answers with `answer(request)` as soon as the request is waiting."""
        offer = offer or self.offer()
        out = {}
        t = threading.Thread(target=lambda: out.update(r=offer.call("desktop_request", {
            "reason": "to press Save in Notepad", **({"minutes": minutes} if minutes else {})})))
        t.start()
        for _ in range(300):
            waiting = [r for r in self.el.requests.values() if r["state"] == "waiting"]
            if waiting or not t.is_alive():
                break
            time.sleep(0.01)
        if waiting:
            time.sleep(0.1)         # a phone is never this quick: let the request be written down first
            answer(waiting[0])
        t.join(10)
        return out.get("r"), (waiting[0] if waiting else None)


class OnlyByFingerprint(unittest.TestCase):
    def test_a_signature_from_the_enrolled_key_gives_it_for_the_time_signed(self):
        s = Screen()
        got, r = s.ask_and(lambda r: s.el.approve(r["id"], s.phone.sign(r["signed"]), "device:phone"), minutes=3)
        self.assertEqual(got[1], False)
        self.assertIn("3 minutes", got[0])
        self.assertEqual(s.d.holder(), "t-1")
        self.assertAlmostEqual(s.d.session["until"] - s.d.session["started"], 180, delta=1)
        # what was signed says what it is, names the job, and is no command
        signed = json.loads(r["signed"])
        self.assertTrue(signed["command"].startswith("# DESKTOP CONTROL, NOT A COMMAND"))
        self.assertIn("t-1", signed["command"])
        self.assertIn("3 minutes", signed["command"])
        self.assertNotIn("\n", signed["command"])
        self.assertIn("to press Save in Notepad", signed["reason"])
        self.assertTrue(any("fingerprint" in e for e in s.events))

    def test_no_signature_no_desktop(self):
        s = Screen()
        got, _ = s.ask_and(lambda r: s.el.deny(r["id"], "device:phone"))
        self.assertTrue(got[1])
        self.assertIsNone(s.d.holder())
        for name, args in (("desktop_look", {}), ("desktop_act", {"action": "type", "text": "x"})):
            text, refused = s.offer().call(name, args)
            self.assertTrue(refused)
            self.assertIn("desktop_request", text)
        self.assertEqual(s.sent, [])

    def test_a_key_that_is_not_in_the_administrators_store_gives_nothing(self):
        # Whatever answers on the helper's port may name any key it likes: a grant is not checked against that.
        s, stranger = Screen(), Phone("stranger")
        s.el.helper = lambda fresh=False: {"up": True, "elevated": True, "keys": [stranger.key]}

        def forged(r):
            with self.assertRaises(workroom.Refused) as e:
                s.el.approve(r["id"], stranger.sign(r["signed"]), "local")
            self.assertEqual(e.exception.status, 403)
            with self.assertRaises(workroom.Refused):       # the right key over another text
                s.el.approve(r["id"], s.phone.sign(r["signed"] + " "), "local")
            s.el.deny(r["id"], "manager")
        got, _ = s.ask_and(forged)
        self.assertTrue(got[1])
        self.assertIsNone(s.d.holder())

    def test_a_grant_never_reaches_the_helper_and_a_command_still_does(self):
        s, handed = Screen(), []
        with mock.patch.object(elevate, "helper_call", lambda cfg, msg, timeout=6.0: handed.append(msg) or
                               {"ok": True, "exit": 0, "output": "", "seconds": 0, "elevated": True}):
            s.ask_and(lambda r: s.el.approve(r["id"], s.phone.sign(r["signed"]), "device:phone"))
            self.assertEqual(handed, [])
            s.el.helper = lambda fresh=False: {"up": True, "elevated": True, "keys": [s.phone.key]}
            r = s.el.request("Restart-Service Spooler", "", "why")
            s.el.approve(r["id"], s.phone.sign(r["signed"]), "device:phone")
            for _ in range(200):
                if handed:
                    break
                time.sleep(0.01)
            self.assertEqual([m["op"] for m in handed], ["run"])

    def test_a_grant_is_one_comment_line(self):
        s = Screen()
        for bad in ("Remove-Item C:\\x", "# ok\nRemove-Item C:\\x", "#requires -RunAsAdministrator"):
            with self.assertRaises(workroom.Refused):
                s.el.request(bad, "", "", kind=desktop.KIND)
        with self.assertRaises(workroom.Refused):
            s.el.request("# x", "", "", kind="something else")

    def test_when_it_cannot_be_given_at_all(self):
        s = Screen(keys=[])
        self.assertTrue(s.offer().call("desktop_request", {"reason": "x"})[1])
        s = Screen()
        s.pc = "off"
        self.assertTrue(s.offer().call("desktop_request", {"reason": "x"})[1])
        s = Screen()
        s.hold("t-other")
        text, refused = s.offer("t-1").call("desktop_request", {"reason": "x"})
        self.assertTrue(refused and "Another job" in text)
        self.assertEqual([r for r in s.el.requests.values() if r["state"] == "waiting"], [])
        self.assertIsNone(Screen(on=False).offer())
        self.assertIsNone(Screen().offer(scope="read"))
        self.assertIsNone(Screen().d.offer({"id": "t"}, "workroom", {}, practice=True))
        self.assertFalse(desktop._Desktop().settings["on"])

    def test_the_owners_longest_time_is_the_limit(self):
        s = Screen()
        s.d.settings["minutes"] = 2
        got, r = s.ask_and(lambda r: s.el.approve(r["id"], s.phone.sign(r["signed"]), "device:phone"), minutes=30)
        self.assertIn("2 minutes", json.loads(r["signed"])["command"])
        self.assertAlmostEqual(s.d.session["until"] - s.d.session["started"], 120, delta=1)

    def test_a_key_store_anyone_can_write_proves_nothing(self):
        home = _tmp / "store"
        home.mkdir(exist_ok=True)
        (home / "keys.json").write_text(json.dumps([Phone().key]))
        with mock.patch.object(desktop, "keystore", lambda: home):
            keys, why = desktop.trusted_keys()
        self.assertEqual(keys, [])
        self.assertIn("without administrator rights", why)
        with mock.patch.object(desktop, "keystore", lambda: _tmp / "nowhere"):
            self.assertEqual(desktop.trusted_keys()[0], [])


class WhileItIsHeld(unittest.TestCase):
    def test_looking_shows_text_and_never_a_password(self):
        s = Screen()
        s.things[2].update(n="hunter2-label", v="hunter2")
        text, refused = s.hold().call("desktop_look", {})
        self.assertFalse(refused)
        self.assertIn('1* "notes.txt - Notepad" (notepad.exe)', text)
        self.assertIn('[2] Button "Save"', text)
        self.assertIn("[3] password field", text)
        self.assertNotIn("hunter2", text)
        self.assertIn("[closed to you]", text.splitlines()[2])      # the manager's own page
        self.assertIn("[closed to you]", text.splitlines()[3])      # the password manager

    def test_clicking_typing_and_keys_go_to_the_window_looked_at(self):
        s = Screen()
        o = s.hold()
        o.call("desktop_look", {})
        text, refused = o.call("desktop_act", {"action": "click", "n": 2})
        self.assertFalse(refused)
        self.assertEqual(s.sent[-1], ("click", 150, 132, "left", False))
        o.call("desktop_act", {"action": "type", "text": "hello"})
        o.call("desktop_act", {"action": "keys", "keys": "ctrl+s enter"})
        self.assertEqual(s.sent[-3:], [("type", "hello"), ("press", (0x11, ord("S"))), ("press", (0x0D,))])
        self.assertEqual(s.d.session["actions"], 4)
        self.assertEqual(len(s.d.recent), 4)

    def test_what_is_refused(self):
        s = Screen()
        o = s.hold()
        self.assertTrue(o.call("desktop_act", {"action": "type", "text": "x"})[1])       # no look yet
        o.call("desktop_look", {})
        for args, word in (({"action": "click", "x": 5, "y": 5}, "outside the window"),
                           ({"action": "click", "n": 9}, "no thing number"),
                           ({"action": "keys", "keys": "ctrl+nonsense"}, "not a key"),
                           ({"action": "type", "text": "x" * 3000}, "too long"),
                           ({"action": "focus", "window": 2}, "closed to you"),
                           ({"action": "focus", "window": 3}, "closed to you"),
                           ({"action": "dance"}, "action must be")):
            text, refused = o.call("desktop_act", args)
            self.assertTrue(refused, args)
            self.assertIn(word, text, args)
        s.cover = 12                                # another window lies over the point
        self.assertIn("covers", o.call("desktop_act", {"action": "click", "n": 2})[0])
        s.cover = None
        s.front_ok = False                          # another window took the front
        self.assertIn("came to the front", o.call("desktop_act", {"action": "type", "text": "x"})[0])
        self.assertEqual(s.sent, [])

    def test_the_managers_page_and_administrator_windows_are_closed(self):
        s = Screen()
        o = s.hold()
        text, _ = o.call("desktop_look", {"window": 2})
        self.assertIn("is closed to you", text)
        self.assertTrue(o.call("desktop_act", {"action": "click", "x": 10, "y": 10})[1])
        text, _ = o.call("desktop_look", {"window": 4})
        self.assertIn("running as administrator", text)
        text, refused = o.call("desktop_act", {"action": "click", "x": 100, "y": 100})
        self.assertTrue(refused and "administrator" in text)
        self.assertEqual(s.sent, [])

    def test_a_password_field_is_never_typed_into(self):
        s = Screen()
        o = s.hold()
        o.call("desktop_look", {})
        self.assertFalse(o.call("desktop_act", {"action": "click", "n": 3})[1])       # it may be clicked past...
        for args in ({"action": "type", "text": "secret"}, {"action": "keys", "keys": "a b c"}):
            text, refused = o.call("desktop_act", args)                               # ...and never filled
            self.assertTrue(refused and "password field" in text)
        self.assertFalse(o.call("desktop_act", {"action": "keys", "keys": "tab"})[1])
        s.things[2]["f"], s.things[0]["f"] = True, False      # the keyboard is found in one at the next look
        o.call("desktop_look", {})
        self.assertTrue(o.call("desktop_act", {"action": "type", "text": "x"})[1])
        self.assertNotIn(("type", "secret"), s.sent)

    def test_it_ends_with_the_time_the_job_the_owner_or_the_mouse(self):
        s = Screen()
        o = s.hold()
        s.d.session["until"] = time.time() - 1
        text, refused = o.call("desktop_look", {})
        self.assertTrue(refused and "run out" in text)
        self.assertIsNone(s.d.holder())

        s = Screen()
        o = s.hold()
        o.call("desktop_look", {})
        o.call("desktop_act", {"action": "click", "n": 2})
        s.mouse = (900, 700)                        # the owner's hand
        text, refused = o.call("desktop_act", {"action": "type", "text": "x"})
        self.assertTrue(refused and "took the mouse back" in text)
        self.assertIsNone(s.d.holder())
        self.assertIn("no longer hold", o.call("desktop_look", {})[0])

        s = Screen()
        s.hold().done()
        self.assertIsNone(s.d.holder())
        s = Screen()
        s.hold().stop()
        self.assertIsNone(s.d.holder())

    def test_the_held_flag_and_what_this_pcs_page_may_still_do(self):
        s = Screen()
        with mock.patch.object(desktop, "_d", s.d):
            self.assertFalse(desktop.held())
            s.hold()
            self.assertTrue(desktop.held())
            self.assertIn("/api/crew/desktop/stop", desktop.OPEN_WHILE_HELD)
            self.assertNotIn("/api/dispatch/approve", desktop.OPEN_WHILE_HELD)
            self.assertNotIn("/api/dispatch/settings", desktop.OPEN_WHILE_HELD)


class TheOwnersSide(unittest.TestCase):
    def test_stop_works_from_anywhere_and_the_switch_only_at_the_pc_or_tailscale(self):
        for ctx in (PC, TAIL, LAN, WEB):
            s = Screen()
            s.hold()
            view = s.d.stop(App, {}, ctx)
            self.assertIsNone(view["session"])
            self.assertEqual(view["last"]["why"], "you stopped it")
        for ctx in (LAN, WEB):
            s = Screen(on=False)
            for body in ({"on": True}, {"minutes": 30}):
                with self.assertRaises(workroom.Refused) as e:
                    s.d.set(App, body, ctx)
                self.assertEqual(e.exception.status, 403)
            self.assertFalse(s.d.settings["on"])
            self.assertFalse(s.d.view(App, ctx)["can_set"])
        s = Screen(on=False)
        self.assertTrue(s.d.set(App, {"on": True, "minutes": 5}, TAIL)["on"])
        s.hold()
        self.assertIsNone(s.d.set(App, {"on": False}, PC)["session"])       # switching it off takes it back
        for bad in (0, 31, True, "5"):
            with self.assertRaises(workroom.Refused):
                s.d.set(App, {"minutes": bad}, PC)

    def test_keys(self):
        self.assertEqual(desktop.parse_keys("ctrl+s"), [[0x11, ord("S")]])
        self.assertEqual(desktop.parse_keys("alt+f4 enter"), [[0x12, 0x73], [0x0D]])
        for bad in ("", "ctrl+", "hello", "a " * 30):
            with self.assertRaises(workroom.Refused):
                desktop.parse_keys(bad)


if __name__ == "__main__":
    unittest.main()

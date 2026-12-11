"""The desk: the agents' own machine (cbm/desk.py).

Run from the codebase-manager folder:  python -m unittest discover -s tests -v
No machine is started and WSL is never called: the line to the helper, the checks and wsl.exe itself are stand-ins.
What is tested here is the manager's side: who is given the desk, that an unchecked machine is handed to nobody,
that only the owner changes anything, and that files pass between the PC and the desk only as the owner allowed.
"""
import io
import json
import os
import shutil
import sys
import tarfile
import tempfile
import time
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log
from cbm import config, desk, localagent, workroom  # noqa: E402

_real = (config.DATA, desk.subprocess.Popen, desk.audit.log, desk._mark_downloaded)
_tmp = None
PC, TAIL, LAN, WEB = ({"actor": "local"}, {"actor": "phone", "route": "tailscale", "remote": True},
                      {"actor": "phone", "route": "lan", "remote": True}, {"actor": "phone", "remote": True})
GOOD = [{"key": k, "ok": True, "text": k} for k in ("boot", "user", "root", "drives", "programs", "screen", "private",
                                                    "public", "rules")]


class App:
    cfg = {"port": 8765}


class FakeLink:
    """The helper inside the machine, as a script."""

    def __init__(self):
        self.asked, self.up, self.sent, self.sent_kw = [], False, [], []

    def start(self):
        self.up = True

    def alive(self):
        return self.up

    def stop(self):
        self.up = False

    def send(self, op, **kw):
        self.sent.append(op)
        self.sent_kw.append((op, kw))

    def ask(self, op, wait=60, **kw):
        self.asked.append((op, kw))
        if op == "hello":
            return {"ok": True, "disk_free": 50 * 1024 ** 3}
        if op == "run":
            return {"ok": True, "exit": 0, "out": "hello from the desk\n"}
        if op == "write":
            return {"ok": True, "path": "/home/agent/work/a.txt", "bytes": len(kw.get("content") or "")}
        if op == "read":
            return {"ok": True, "path": "/home/agent/notes/a.md", "text": "a note", "start": 0, "total": 6}
        if op == "browser":
            return {"ok": True, "title": "A page", "url": kw.get("url") or "https://example.org/", "text": "Words.",
                    "total": 6, "els": [{"n": 1, "kind": "link", "label": "More", "href": "https://example.org/more"}]}
        if op == "input":
            return {"ok": True, "did": ["clicked at 5,6"]}
        if op == "screen":
            return {"ok": True, "fmt": "jpg", "picture": "AAAA", "size": [1280, 800],
                    "windows": [{"title": "Chromium", "x": 0, "y": 0, "w": 1280, "h": 800, "front": True}]}
        raise desk.DeskError("no such thing")


class _In(io.BytesIO):
    def close(self):
        self.data = self.getvalue()
        super().close()


class FakeProc:
    """wsl.exe running tar: what is piped in is kept, what comes out is what the test put there."""
    out, rc, last = b"", 0, None

    def __init__(self, args, **kw):
        self.args, self.stdin, self.stdout, self.stderr = args, _In(), io.BytesIO(FakeProc.out), io.BytesIO(b"")
        self.returncode = FakeProc.rc
        FakeProc.last = self

    def wait(self, timeout=None):
        return self.returncode

    def poll(self):
        return self.returncode

    def kill(self):
        pass


def tar_of(entries):
    """A tar stream as the desk would send it: [(name, bytes | None for a folder | ("link", target))]."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for name, data in entries:
            ti = tarfile.TarInfo(name)
            if data is None:
                ti.type = tarfile.DIRTYPE
                tar.addfile(ti)
            elif isinstance(data, tuple):
                ti.type, ti.linkname = tarfile.SYMTYPE, data[1]
                tar.addfile(ti)
            else:
                ti.size = len(data)
                tar.addfile(ti, io.BytesIO(data))
    return buf.getvalue()


def setUpModule():
    global _tmp
    _tmp = Path(tempfile.mkdtemp(prefix="cbm-test-"))
    config.DATA = _tmp / "data"
    desk.subprocess.Popen = FakeProc
    desk.audit.log = lambda *a, **k: None


def tearDownModule():
    config.DATA, desk.subprocess.Popen, desk.audit.log, desk._mark_downloaded = _real
    shutil.rmtree(_tmp, ignore_errors=True)


def a_desk(on=True, checks=None, shares=()):
    """A desk whose machine is a stand-in. -> (the desk, the links it made)"""
    d, links = desk._Desk(), []
    cfg = {"port": 8765, "roots": [str(_tmp)], "dispatch": {"desk_dir": str(_tmp / "machine"), "workroom": str(_tmp / "rooms")}}

    def make():
        links.append(FakeLink())
        return links[-1]

    shutil.rmtree(config.DATA / "desk", ignore_errors=True)
    d.load(cfg)
    d.make_link = make
    d.check = lambda port, web: ([dict(r) for r in (checks or GOOD)], {"mode": "on" if web else "off",
                                                                      "disk": {"used": 5, "total": 100}})
    d.sh = lambda *a, **k: (0, "ALREADY\n", "")
    d.sync = lambda *a, **k: False
    d._web = lambda app: True
    d.settings["on"] = on
    d.settings["shares"] = [dict(s) for s in shares]
    return d, links


def a_share(name="Papers", write=True):
    folder = _tmp / f"share-{name}-{time.time_ns()}"
    (folder / "sub").mkdir(parents=True)
    (folder / "report.txt").write_text("numbers\n", "utf-8")
    (folder / "sub" / "data.csv").write_text("a,b\n", "utf-8")
    (folder / "my-passwords.txt").write_text("not for agents\n", "utf-8")
    for extra in ("api-token.txt", "server.env", "deploy.key", "tokenizer.py"):
        (folder / extra).write_text("x", "utf-8")
    (folder / ".ssh").mkdir()
    (folder / ".ssh" / "config").write_text("x", "utf-8")
    (folder / "node_modules").mkdir()
    (folder / "node_modules" / "big.js").write_text("x", "utf-8")
    return {"id": "s-1", "name": name, "path": str(folder), "write": write}, folder


class WhoIsGivenIt(unittest.TestCase):
    def test_off_means_no_offer(self):
        d, _ = a_desk(on=False)
        self.assertIsNone(d.offer("t-1", True))

    def test_no_machine_means_no_offer(self):
        d, _ = a_desk()
        d._known, d._known_at = False, time.time()
        self.assertIsNone(d.offer("t-1", True))

    def test_a_practice_attempt_is_never_given_it(self):
        d, _ = a_desk()
        old, desk._desk = desk._desk, d
        try:
            self.assertIsNone(desk.offer({}, "t-1", True, practice=True))
            self.assertIsNotNone(desk.offer({}, "t-1", True))
        finally:
            desk._desk = old

    def test_the_tools_follow_the_switches(self):
        d, _ = a_desk()
        o = d.offer("t-1", True)
        self.assertIn("desk_browser", [s["function"]["name"] for s in o.specs])
        self.assertNotIn("desk_transfer", o.names)                      # nothing is shared
        o = d.offer("t-1", False)                                       # the internet is off
        self.assertNotIn("desk_browser", [s["function"]["name"] for s in o.specs])
        self.assertTrue(any("switched off" in r for r in o.rules))
        share, _ = a_share()
        d.settings["shares"] = [share]
        o = d.offer("t-1", True)
        self.assertIn("desk_transfer", o.names)
        self.assertIn(json.dumps(share["path"])[1:-1], json.dumps(o.specs))

    def test_the_browser_is_refused_without_the_internet(self):
        d, links = a_desk()
        text, _ = d.call("t-1", False, "desk_browser", {"action": "open", "url": "https://example.org"})
        self.assertIn("internet is switched off", text)
        self.assertFalse(any(op == "browser" for op, _ in links[0].asked))

    def test_a_local_agents_toolbox_carries_them(self):
        d, links = a_desk()
        o = d.offer("t-9", True)
        g = {"secret": workroom.SECRET_NAMES, "work": str(_tmp), "room": None}
        box = localagent.Toolbox("read", _tmp, g, time.time() + 60, web=True, desk=o)
        self.assertIn("desk_run", box.names)
        text, refused = box.call("desk_run", {"command": "echo hello"})
        self.assertFalse(refused)
        self.assertIn("hello from the desk", text)
        self.assertEqual(d.holder["task"], "t-9")
        box.stop()
        self.assertEqual(links[0].sent, ["cancel"])
        self.assertNotIn("desk_run", localagent.Toolbox("read", _tmp, g, time.time() + 60, web=True).names)


class NeverUnchecked(unittest.TestCase):
    def test_a_machine_that_is_not_closed_off_is_handed_to_nobody(self):
        rows = [dict(r) for r in GOOD]
        rows[3] = {"key": "drives", "ok": False, "text": "A Windows drive is mounted"}
        d, links = a_desk(checks=rows)
        text, refused = d.call("t-1", True, "desk_run", {"command": "ls /mnt/c"})
        self.assertTrue(refused)
        self.assertIn("handed to nobody", text)
        self.assertIn("A Windows drive is mounted", text)
        self.assertEqual(links, [])                                     # the helper was never started
        self.assertIsNone(d.link)

    def test_the_wrong_network_mode_is_refused(self):
        d, links = a_desk()
        d.check = lambda port, web: ([dict(r) for r in GOOD], {"mode": "on", "disk": None})
        with self.assertRaises(desk.DeskError):
            d.ensure(False)                                             # wanted closed, found open
        self.assertEqual(links, [])

    def test_changing_the_internet_switch_starts_it_again_checked(self):
        d, links = a_desk()
        seen = []
        d.check = lambda port, web: (seen.append(web), ([dict(r) for r in GOOD], {"mode": "on" if web else "off"}))[1]
        d.ensure(True)
        d.ensure(True)
        self.assertEqual((len(links), seen), (1, [True]))
        d.ensure(False)
        self.assertEqual((len(links), seen), (2, [True, False]))
        self.assertFalse(links[0].up)

    def test_one_job_at_a_time(self):
        d, _ = a_desk()
        d.settings["slots"] = 1                                          # one virtual desktop: one job
        d.call("t-1", True, "desk_run", {"command": "true"})
        text, refused = d.call("t-2", True, "desk_run", {"command": "true"})
        self.assertTrue(refused)
        self.assertIn("in use by another job (t-1)", text)
        d.release("t-1")
        self.assertFalse(d.call("t-2", True, "desk_run", {"command": "true"})[1])
        d.holder["at"] -= desk.HOLD_S + 1                               # t-2 went quiet
        self.assertFalse(d.call("t-3", True, "desk_run", {"command": "true"})[1])

    def test_cancel_only_ends_ones_own_command(self):
        d, links = a_desk()
        d.call("t-1", True, "desk_run", {"command": "sleep 100"})
        d.cancel("t-2")
        self.assertEqual(links[0].sent, [])
        d.cancel("t-1")
        self.assertEqual(links[0].sent, ["cancel"])


class ManyDesktops(unittest.TestCase):
    """Several local agents at once, each on its own virtual desktop (:1..:N) with its own folder and browser."""

    def test_each_job_gets_its_own_desktop_until_they_are_all_taken(self):
        d, links = a_desk()
        self.assertEqual(d.settings["slots"], desk.DEFAULT_SLOTS)
        for i in range(1, desk.DEFAULT_SLOTS + 1):
            self.assertFalse(d.call(f"t-{i}", True, "desk_run", {"command": "true"})[1])
        self.assertEqual(sorted(d.sessions), list(range(1, desk.DEFAULT_SLOTS + 1)))
        runs = [kw for op, kw in links[0].asked if op == "run"]
        self.assertNotIn("slot", runs[0])                               # :1 is the primary desktop
        self.assertEqual([kw.get("slot") for kw in runs[1:]], list(range(2, desk.DEFAULT_SLOTS + 1)))
        self.assertTrue(all(kw.get("workspace", "").startswith("job-") for kw in runs[1:]))
        text, refused = d.call("t-x", True, "desk_run", {"command": "true"})
        self.assertTrue(refused)
        self.assertIn("virtual desktops", text)

    def test_cancel_and_release_touch_only_that_jobs_desktop(self):
        d, links = a_desk()
        d.call("t-1", True, "desk_run", {"command": "true"})
        d.call("t-2", True, "desk_run", {"command": "sleep 100"})
        d.cancel("t-2")
        self.assertEqual(links[0].sent_kw, [("cancel", {"slot": 2})])
        d.release("t-2")
        self.assertEqual(links[0].sent_kw[-1], ("close_slot", {"slot": 2}))
        self.assertEqual(sorted(d.sessions), [1])
        d.release("t-1")                                                # :1 stays up for the owner's sign-ins
        self.assertEqual(len(links[0].sent_kw), 2)

    def test_a_named_workspace_prefers_a_spare_desktop(self):
        d, links = a_desk()
        d.call("a-1", True, "desk_run", {"command": "ls"}, workspace="assign-a-1")
        run = [kw for op, kw in links[0].asked if op == "run"][-1]
        self.assertEqual((run.get("slot"), run.get("workspace")), (2, "assign-a-1"))

    def test_a_quiet_job_gives_its_desktop_back(self):
        d, links = a_desk()
        d.settings["slots"] = 2
        d.call("t-1", True, "desk_run", {"command": "true"})
        d.call("t-2", True, "desk_run", {"command": "true"})
        d.sessions[2]["at"] -= desk.HOLD_S + 1
        self.assertFalse(d.call("t-3", True, "desk_run", {"command": "true"})[1])
        self.assertEqual(d.sessions[2]["task"], "t-3")
        self.assertIn(("close_slot", {"slot": 2}), links[0].sent_kw)

    def test_the_owner_sets_how_many(self):
        d, _ = a_desk()
        self.assertEqual(d.set(App, {"slots": 6}, PC)["slots"], 6)
        for bad in (0, 9, "3", True):
            with self.assertRaises(workroom.Refused):
                d.set(App, {"slots": bad}, PC)
        with self.assertRaises(workroom.Refused):
            d.set(App, {"slots": 2}, LAN)


class ScreenAndBrowserControls(unittest.TestCase):
    def test_screen_actions_are_passed_on(self):
        d, links = a_desk()
        d.call("t-1", True, "desk_screen", {"click_n": 3})
        d.call("t-1", True, "desk_screen", {"click_x": 1, "click_y": 2, "to_x": 30, "to_y": 40})
        d.call("t-1", True, "desk_screen", {"click_x": 5, "click_y": 6, "button": 3, "double": True})
        d.call("t-1", True, "desk_screen", {"scroll": -4, "focus_window": 2})
        inputs = [kw for op, kw in links[0].asked if op == "input"]
        self.assertEqual(inputs[0], {"click_n": 3})
        self.assertEqual(inputs[1], {"drag": [1, 2, 30, 40]})
        self.assertEqual(inputs[2], {"click": [5, 6], "button": 3, "double": True})
        self.assertEqual(inputs[3], {"scroll": -4, "focus_window": 2})

    def test_vision_stays_on_this_pc(self):
        d, links = a_desk()
        asked = []
        d.vision = lambda cfg, pic, q, model_hint=None: (asked.append((pic, q, model_hint)), "A dialog says Saved.")[1]
        text, _ = d.call("t-1", True, "desk_screen", {"vision_prompt": "what does the dialog say?"}, model="qwen3:14b")
        self.assertEqual(asked, [("AAAA", "what does the dialog say?", "qwen3:14b")])
        self.assertIn("A dialog says Saved.", text)
        shot = [kw for op, kw in links[0].asked if op == "screen"][-1]
        self.assertTrue(shot["picture"])

    def test_new_browser_actions(self):
        d, links = a_desk()
        for args in ({"action": "scroll", "amount": 3}, {"action": "press", "keys": "Enter"}, {"action": "tabs"},
                     {"action": "read", "els_start": 40}):
            self.assertFalse(d.call("t-1", True, "desk_browser", args)[1])
        got = [kw for op, kw in links[0].asked if op == "browser"]
        self.assertEqual([g["action"] for g in got], ["scroll", "press", "tabs", "read"])
        self.assertEqual((got[0]["amount"], got[1]["keys"], got[3]["els_start"]), (3, "Enter", 40))
        text, _ = d.call("t-1", True, "desk_browser", {"action": "jump"})
        self.assertIn("action is one of", text)

    def test_a_local_server_is_reachable_with_the_internet_off(self):
        d, links = a_desk()
        d.call("t-1", False, "desk_browser", {"action": "open", "url": "http://127.0.0.1:5173/"})
        self.assertTrue(any(op == "browser" for op, _ in links[-1].asked))

    def test_the_live_picture_streams(self):
        d, links = a_desk()
        d.ensure(True)
        links[0].ask = lambda op, wait=60, **kw: {"ok": True, "fmt": "jpg", "picture": "/9j/AA==", "size": [1, 1],
                                                  "windows": []}
        s = d.stream(App, {"slot": "2"}, PC)
        frame = next(iter(s.chunks))
        self.assertTrue(frame.startswith(b"--deskframe\r\nContent-Type: image/jpeg"))
        s.close()
        with self.assertRaises(workroom.Refused):
            d.stream(App, {}, LAN)

    def test_the_machine_is_capped(self):
        self.assertIn("memory.max", desk.BOOT)
        self.assertIn("pids.max", desk.BOOT)
        self.assertIn("prlimit", desk.ENTER)


class TheOwnerOnly(unittest.TestCase):
    def test_changes_are_refused_off_the_pc_and_tailscale(self):
        share, folder = a_share()
        for ctx in (LAN, WEB):
            d, _ = a_desk(on=False)
            for fn, body in ((d.set, {"on": True}), (d.power, {"start": True}), (d.touch, {"text": "x"}),
                             (d.share, {"path": str(folder)}), (d.app, {"package": "ffmpeg", "allow": True})):
                with self.assertRaises(workroom.Refused) as e:
                    fn(App, body, ctx)
                self.assertEqual(e.exception.status, 403)
            with self.assertRaises(workroom.Refused):
                d.screen(App, ctx)
            self.assertFalse(d.settings["on"])
            self.assertEqual((d.settings["shares"], d.settings["allowed"]), ([], []))
            self.assertFalse(d.view(App, ctx)["can_change"])

    def test_the_pc_and_tailscale_may(self):
        for ctx in (PC, TAIL):
            d, _ = a_desk(on=False)
            v = d.set(App, {"on": True}, ctx)
            self.assertTrue(v["on"] and v["can_change"])
            self.assertTrue(json.loads((config.DATA / "desk" / "settings.json").read_text("utf-8"))["on"])

    def test_switching_off_stops_the_machine(self):
        d, links = a_desk()
        d.power(App, {"start": True}, PC)
        self.assertTrue(d.view(App, PC)["running"])
        self.assertEqual(d.screen(App, PC)["picture"], "AAAA")
        d.set(App, {"on": False}, PC)
        self.assertFalse(links[0].up)
        self.assertEqual(d.screen(App, PC), {"running": False})
        with self.assertRaises(workroom.Refused):
            d.touch(App, {"text": "x"}, PC)

    def test_the_owners_typing_reaches_the_screen(self):
        d, links = a_desk()
        d.power(App, {"start": True}, PC)
        d.touch(App, {"click": [5, 6]}, PC)
        d.touch(App, {"url": "https://example.org"}, PC)
        self.assertEqual([op for op, _ in links[0].asked][-2:], ["input", "browser"])

    def test_what_is_kept_on_disk_is_read_with_care(self):
        d, _ = a_desk()
        (config.DATA / "desk").mkdir(parents=True, exist_ok=True)
        (config.DATA / "desk" / "settings.json").write_text(json.dumps({
            "on": "yes", "shares": [{"name": "x"}, "junk", {"name": "ok", "path": "D:\\p", "write": "true"}],
            "allowed": ["ffmpeg", "rm -rf /", 7], "asked": [{"package": "$(id)"}, {"package": "jq", "reason": "r"}]}), "utf-8")
        d.load({})
        self.assertFalse(d.settings["on"])
        self.assertEqual(d.settings["shares"], [{"id": "", "name": "ok", "path": "D:\\p", "write": False}])
        self.assertEqual(d.settings["allowed"], ["ffmpeg"])
        self.assertEqual([a["package"] for a in d.settings["asked"]], ["jq"])


class SharedFolders(unittest.TestCase):
    def setUp(self):                    # the test folder lies in the real AppData, which is rightly never shared
        self.home = _tmp / "home"
        for sub in ("AppData", ".ssh", "Documents/work"):
            (self.home / sub).mkdir(parents=True, exist_ok=True)
        self.env = mock.patch.dict(os.environ, {"USERPROFILE": str(self.home)})
        self.env.start()

    def tearDown(self):
        self.env.stop()

    def test_what_cannot_be_shared(self):
        cfg = {"roots": [str(_tmp)], "dispatch": {"desk_dir": str(_tmp / "machine"), "workroom": str(_tmp / "rooms")}}
        home = os.path.expanduser("~")
        self.assertEqual(os.path.realpath(home), os.path.realpath(str(self.home)))
        drive = os.path.splitdrive(os.path.realpath(str(_tmp)))[0] + "\\"
        secret = _tmp / "my-credentials"
        secret.mkdir(exist_ok=True)
        for path in ("", "notes", str(_tmp / "not-there"), drive, os.environ.get("SystemRoot", "C:\\Windows"),
                     home, os.path.join(home, "AppData"), os.path.join(home, ".ssh"), str(secret), str(config.DATA),
                     str(_tmp / "machine"), str(Path(__file__).resolve().parent.parent)):
            if path and os.path.isabs(path) and not os.path.isdir(path) and "not-there" not in path:
                continue
            self.assertIsNotNone(desk.share_refused(cfg, path), path)
        ok = _tmp / "plain-folder"
        ok.mkdir(exist_ok=True)
        self.assertIsNone(desk.share_refused(cfg, str(ok)))
        self.assertIsNone(desk.share_refused(cfg, str(self.home / "Documents" / "work")))

    def test_the_folder_that_holds_the_manager_is_refused(self):
        cfg = {"roots": [str(_tmp)], "dispatch": {"desk_dir": str(_tmp / "machine"), "workroom": str(_tmp / "rooms")}}
        self.assertIn("not shared", desk.share_refused(cfg, str(Path(config.DATA).parent)))    # it holds the data

    def test_sharing_and_unsharing(self):
        d, _ = a_desk()
        _, folder = a_share()
        v = d.share(App, {"path": str(folder), "name": "Papers", "write": False}, PC)
        self.assertEqual([(s["name"], s["write"]) for s in v["shares"]], [("Papers", False)])
        v = d.share(App, {"path": str(folder), "name": "Papers", "write": True}, PC)      # the same folder: changed
        self.assertEqual([(s["name"], s["write"]) for s in v["shares"]], [("Papers", True)])
        _, other = a_share("Other")
        with self.assertRaises(workroom.Refused):
            d.share(App, {"path": str(other), "name": "papers"}, PC)                        # the name is taken
        v = d.share(App, {"remove": v["shares"][0]["id"]}, PC)
        self.assertEqual(v["shares"], [])


class CopiesIn(unittest.TestCase):
    def test_a_copy_in_leaves_credentials_and_vendor_folders(self):
        share, folder = a_share()
        d, _ = a_desk(shares=[share])
        text, refused = d.call("t-1", True, "desk_transfer", {"direction": "in", "path": str(folder)})
        self.assertFalse(refused, text)
        self.assertIn("Copied 3 file(s)", text)
        self.assertIn("4 credential file(s) were left behind", text)
        with tarfile.open(fileobj=io.BytesIO(FakeProc.last.stdin.data)) as tar:
            self.assertEqual(sorted(tar.getnames()), ["Papers/report.txt", "Papers/sub/data.csv", "Papers/tokenizer.py"])
        self.assertEqual(FakeProc.last.args[-5:], ["-u", "root", "--", desk.DOOR, "untar"])     # root's door, no shell

    def test_nothing_outside_a_shared_folder(self):
        share, folder = a_share()
        d, links = a_desk(shares=[share])
        outside = _tmp / "outside.txt"
        outside.write_text("mine", "utf-8")
        FakeProc.last = None
        for path in (str(outside), str(folder / ".." / "outside.txt"), os.environ.get("SystemRoot", "C:\\Windows")):
            text, refused = d.call("t-1", True, "desk_transfer", {"direction": "in", "path": path})
            self.assertTrue(refused, path)
            self.assertIn("not inside a folder the owner shared", text)
        self.assertIsNone(FakeProc.last)
        self.assertEqual(links, [])

    def test_a_single_credential_file_is_not_copied(self):
        share, folder = a_share()
        d, _ = a_desk(shares=[share])
        FakeProc.last = None
        text, _ = d.call("t-1", True, "desk_transfer", {"direction": "in", "path": str(folder / "my-passwords.txt")})
        self.assertIn("Nothing was copied", text)
        self.assertIsNone(FakeProc.last)

    def test_too_much_is_refused(self):
        share, folder = a_share()
        d, _ = a_desk(shares=[share])
        old, desk.TAKE_FILES = desk.TAKE_FILES, 1
        try:
            text, refused = d.call("t-1", True, "desk_transfer", {"direction": "in", "path": str(folder)})
        finally:
            desk.TAKE_FILES = old
        self.assertTrue(refused)
        self.assertIn("too much for one copy", text)


class CopiesOut(unittest.TestCase):
    def setUp(self):
        self.marked = []
        desk._mark_downloaded = lambda p: self.marked.append(str(p))
        FakeProc.rc = 0

    def tearDown(self):
        desk._mark_downloaded = _real[3]
        FakeProc.out, FakeProc.rc = b"", 0

    def give(self, d, path="~/work/out", to="Papers"):
        return d.call("t-7", True, "desk_transfer", {"direction": "out", "path": path, "to": to})

    def test_results_arrive_in_a_new_folder_and_change_nothing(self):
        share, folder = a_share()
        (folder / "result.txt").write_text("the owner's own", "utf-8")
        d, _ = a_desk(shares=[share])
        FakeProc.out = tar_of([("out", None), ("out/result.txt", b"made in the desk"), ("out/deep/a:b?.txt", b"x"),
                               ("out/CON.txt", b"y"), ("out/link", ("link", "/etc/passwd")),
                               ("out/../../escape.txt", b"z"), ("/abs.txt", b"w")])
        text, refused = self.give(d)
        self.assertFalse(refused, text)
        made = [p for p in (folder / desk.OUT_FOLDER).iterdir()]
        self.assertEqual(len(made), 1)
        self.assertTrue(made[0].name.endswith(" t-7"))
        got = sorted(str(p.relative_to(made[0])).replace("\\", "/") for p in made[0].rglob("*") if p.is_file())
        self.assertEqual(got, ["abs.txt", "out/_CON.txt", "out/deep/a_b_.txt", "out/result.txt"])
        self.assertEqual((folder / "result.txt").read_text("utf-8"), "the owner's own")
        self.assertFalse((_tmp / "escape.txt").exists() or (folder / "escape.txt").exists())
        self.assertIn("2 link(s) or special file(s) were left", text)
        self.assertEqual(len(self.marked), 4)                            # each file is marked as from the internet
        self.assertEqual(FakeProc.last.args[-2:], [desk.DOOR, "sh"])     # the path went in on standard input
        self.assertIn(b"base64 -d", FakeProc.last.stdin.data)
        self.assertNotIn(b"work/out", FakeProc.last.stdin.data)

    def test_a_second_delivery_gets_its_own_folder(self):
        share, folder = a_share()
        d, _ = a_desk(shares=[share])
        FakeProc.out = tar_of([("r.txt", b"1")])
        self.give(d, "~/work/r.txt")
        self.give(d, "~/work/r.txt")
        self.assertEqual(len(list((folder / desk.OUT_FOLDER).iterdir())), 2)

    def test_only_into_a_folder_marked_for_it(self):
        share, folder = a_share(write=False)
        d, _ = a_desk(shares=[share])
        FakeProc.out, FakeProc.last = tar_of([("r.txt", b"1")]), None
        for to in ("Papers", "Nowhere", ""):
            text, refused = self.give(d, to=to)
            self.assertTrue(refused)
        self.assertIsNone(FakeProc.last)
        self.assertFalse((folder / desk.OUT_FOLDER).exists())

    def test_only_from_the_agents_home(self):
        share, folder = a_share()
        d, _ = a_desk(shares=[share])
        FakeProc.last = None
        for path in ("/etc/passwd", "~/../../etc/shadow", "~", "/home/agent", "../../root/x"):
            text, refused = self.give(d, path)
            self.assertTrue(refused, path)
        self.assertIsNone(FakeProc.last)

    def test_a_missing_file_leaves_nothing_behind(self):
        share, folder = a_share()
        d, _ = a_desk(shares=[share])
        FakeProc.out, FakeProc.rc = b"", 3
        text, refused = self.give(d)
        self.assertIn("Nothing was copied out", text)
        self.assertFalse((folder / desk.OUT_FOLDER).exists())

    def test_too_much_is_taken_away_again(self):
        share, folder = a_share()
        d, _ = a_desk(shares=[share])
        FakeProc.out = tar_of([("a.txt", b"1"), ("b.txt", b"2"), ("c.txt", b"3")])
        old, desk.TAKE_FILES = desk.TAKE_FILES, 2
        try:
            text, _ = self.give(d)
        finally:
            desk.TAKE_FILES = old
        self.assertIn("more than one copy may hold", text)
        self.assertEqual(list((folder / desk.OUT_FOLDER).iterdir()), [])


class Programs(unittest.TestCase):
    def test_a_program_the_owner_did_not_allow_is_put_to_them(self):
        d, _ = a_desk()
        ran = []
        d.sh = lambda *a, **k: (ran.append(a), (0, "INSTALLED\n", ""))[1]
        text, refused = d.call("t-1", True, "desk_install", {"package": "ffmpeg", "reason": "to cut a clip"})
        self.assertTrue(refused)
        self.assertIn("not one of the programs the owner allowed", text)
        self.assertEqual(ran, [])
        self.assertEqual([(a["package"], a["reason"], a["task"]) for a in d.settings["asked"]],
                         [("ffmpeg", "to cut a clip", "t-1")])
        v = d.app(App, {"package": "ffmpeg", "allow": True}, PC)
        self.assertEqual((v["allowed"], v["asked"]), (["ffmpeg"], []))
        text, refused = d.call("t-1", True, "desk_install", {"package": "ffmpeg", "reason": "to cut a clip"})
        self.assertFalse(refused)
        self.assertIn("is installed", text)
        self.assertEqual(ran[0][0].count("ffmpeg"), 3)
        self.assertEqual(ran[0][0].count("apt-get install"), 1)

    def test_a_name_that_is_not_a_package_never_reaches_a_shell(self):
        d, _ = a_desk()
        ran = []
        d.sh = lambda *a, **k: (ran.append(a), (0, "", ""))[1]
        d.settings["allowed"] = ["git; rm -rf ~", "$(id)"]
        for pkg in ("git; rm -rf ~", "$(id)", "a b", "-o", "x" * 80, ""):
            text, refused = d.call("t-1", True, "desk_install", {"package": pkg, "reason": "r"})
            self.assertTrue(refused, pkg)
            with self.assertRaises(workroom.Refused):
                d.app(App, {"package": pkg, "allow": True}, PC)
        self.assertEqual(ran, [])
        self.assertEqual(d.settings["asked"], [])

    def test_nothing_is_installed_without_the_internet_or_a_reason(self):
        d, _ = a_desk()
        d.settings["allowed"] = ["ffmpeg"]
        self.assertIn("internet is switched off", d.call("t-1", False, "desk_install", {"package": "ffmpeg", "reason": "r"})[0])
        self.assertIn("why", d.call("t-1", True, "desk_install", {"package": "ffmpeg"})[0])


class TheDoor(unittest.TestCase):
    """Nothing runs for an agent except through root's own door, and no agent's words reach a command line."""

    def test_the_agents_user_always_goes_through_the_door(self):
        seen = []
        old, desk._wsl = desk._wsl, lambda args, stdin=None, timeout=60: (seen.append((args, stdin)), (0, "", ""))[1]
        try:
            desk.sh("echo $(id); rm -rf ~\r\n")
            desk.sh("true", user="root", shell="sh")
        finally:
            desk._wsl = old
        self.assertEqual(seen[0][0], ["-d", desk.NAME, "-u", "root", "--", desk.DOOR, "sh"])
        self.assertEqual(seen[0][1], b"echo $(id); rm -rf ~\n")          # the script is input, never an argument
        self.assertEqual(seen[1][0], ["-d", desk.NAME, "-u", "root", "--", "sh", "-s"])
        for what in ("helper", "untar", "sh"):
            self.assertEqual(desk._door(what)[1:], ["-d", desk.NAME, "-u", "root", "--", desk.DOOR, what])

    def test_what_the_door_and_the_rules_must_say(self):
        for must in ("ip netns exec desk", "--reuid=agent", "--regid=agent", "--init-groups", "--no-new-privs",
                     "env -i", "/run/desk-ready", "exit 97"):
            self.assertIn(must, desk.ENTER, must)
        self.assertNotIn('"$1"', desk.ENTER.split("esac")[1])           # only the three fixed things are started
        for must in ("hook forward priority 0; policy drop", 'iifname "vd0" jump desk_no comment "internet off"',
                     "10.0.0.0/8", "100.64.0.0/10", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16",
                     'oifname "lo" reject', "meta skuid != 0 reject", "ip netns add desk"):
            self.assertIn(must, desk.NET, must)
        fwd = desk.NET.split("chain desk_fwd")[1].split("}")[0]
        self.assertLess(fwd.index("$first"), fwd.index("ct state established"))     # "off" also ends what is open
        self.assertIn((desk.DOOR, desk.ENTER, "755"), desk._files())
        for must in ("enabled=false", "appendWindowsPath=false", "default=agent", "command=/usr/local/sbin/desk-boot"):
            self.assertIn(must, desk.WSL_CONF)

    def test_the_check_tries_this_pcs_own_addresses(self):
        asked = []

        def fake(script, user=desk.USER, timeout=60, shell="bash"):
            asked.append((user, script))
            if user == "root":
                return 0, "rules\tok\tfine\ngw\t172.26.208.1\t\nmode\ton\t\ndisk\t5\t100\n", ""
            return 0, "".join(f"{k}\tok\t{k}\n" for k in ("boot", "user", "root", "drives", "programs", "screen",
                                                           "private")) + "public\topen\tThe public internet is open\n", ""

        old = (desk.sh, desk._pc_addrs)
        desk.sh, desk._pc_addrs = fake, lambda: ["192.168.50.7", "100.80.1.2"]
        try:
            rows, more = desk.check(8765, True)
            self.assertTrue(all(r["ok"] for r in rows))
            self.assertEqual((more["mode"], more["disk"]), ("on", {"used": 5, "total": 100}))
            inside = [s for u, s in asked if u == desk.USER][0]
            self.assertIn("for a in 172.26.208.1 192.168.50.7 100.80.1.2; do", inside)
            self.assertIn("for port in 135 445 8765", inside)
            rows, _ = desk.check(8765, False)                               # open, when it should be closed
            self.assertEqual([r["key"] for r in rows if not r["ok"]], ["public"])
            desk.sh = lambda script, user=desk.USER, timeout=60, shell="bash": (1, "", "no machine")
            rows, _ = desk.check(8765, True)                                # no answer is never taken as good
            self.assertEqual(len([r for r in rows if not r["ok"]]), 9)
        finally:
            desk.sh, desk._pc_addrs = old


class WhatAnAgentIsTold(unittest.TestCase):
    def test_a_page_is_marked_as_information(self):
        d, _ = a_desk()
        text, _ = d.call("t-1", True, "desk_browser", {"action": "open", "url": "https://example.org"})
        self.assertIn("[1] link \"More\" -> https://example.org/more", text)
        self.assertTrue(text.rstrip().endswith(desk.NOTE))

    def test_what_was_done_is_listed_for_the_owner(self):
        d, _ = a_desk()
        d.call("t-1", True, "desk_run", {"command": "echo hi"})
        d.call("t-1", True, "desk_write_file", {"path": "a.txt", "content": "secret words"})
        v = d.view(App, PC)
        self.assertEqual([(r["tool"], r["what"]) for r in v["recent"]], [("desk_write_file", "a.txt"), ("desk_run", "echo hi")])
        self.assertNotIn("secret words", json.dumps(v))
        self.assertEqual(v["disk"]["used"], 5)
        self.assertEqual(v["holder"]["task"], "t-1")


class NoBrowser(unittest.TestCase):
    """A job that is not given the desk is told so, and so is the dispatcher that plans it."""

    def lines(self, on, there, web=True):
        with mock.patch.dict(desk._desk.settings, {"on": on}),                 mock.patch.object(desk._desk, "exists", lambda fresh=False: there):
            return desk.missing(web)

    def test_switched_off(self):
        rule, note = self.lines(False, True)
        self.assertIn("no web browser on this job", rule)
        self.assertIn("web_search, web_fetch", rule)
        self.assertIn("do not guess a result", rule)
        self.assertIn("which the owner switches on under Agents, Desk", rule)
        self.assertIn("switched off", note)
        self.assertIn("sign up", note)

    def test_not_made_yet(self):
        rule, note = self.lines(True, False)
        self.assertIn("cbm.py desk setup", rule)
        self.assertIn("not made yet", note)

    def test_without_web_tools_none_are_named(self):
        rule, _ = self.lines(False, True, web=False)
        self.assertNotIn("web_search", rule)
        self.assertIn("cannot click", rule)

    def test_nothing_is_said_when_the_desk_is_on(self):
        self.assertEqual(self.lines(True, True), (None, None))

    def test_a_job_without_a_shell_is_not_told_about_run_command(self):
        with mock.patch.dict(desk._desk.settings, {"on": False}), mock.patch.object(desk._desk, "exists", lambda fresh=False: True):
            self.assertIn("run_command", desk.missing(True)[0])
            self.assertNotIn("run_command", desk.missing(True, False)[0])

    def test_requests_that_have_a_page_operated(self):
        for text in ("Sign up for an account on the Moltbook website", "the sign up steps", "log in and post on the forum",
                     "create a new GitHub account", "fill out the contact form", "register the agent on moltbook"):
            self.assertTrue(desk.needs_page(text), text)
        for text in ("Summarise the README and join the two tables", "fix the crash in app.py", "list the open ports", "", None):
            self.assertFalse(desk.needs_page(text), text)

    def test_the_report_of_such_a_job_says_what_was_missing(self):
        with mock.patch.dict(desk._desk.settings, {"on": False}), mock.patch.object(desk._desk, "exists", lambda fresh=False: True):
            note = desk.missing_note("Sign up for an account on moltbook.com")
            self.assertIn("this job had no web browser", note)
            self.assertIn("switch on under Agents, Desk.)", note)
            self.assertEqual(desk.missing_note("list the open ports"), "")
        with mock.patch.dict(desk._desk.settings, {"on": True}), mock.patch.object(desk._desk, "exists", lambda fresh=False: True):
            self.assertEqual(desk.missing_note("Sign up for an account on moltbook.com"), "")


if __name__ == "__main__":
    unittest.main()

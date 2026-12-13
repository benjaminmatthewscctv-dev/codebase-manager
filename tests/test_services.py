"""Services: what the features stand on, checked, and restarted with the owner's button (services.py).

Run from the codebase-manager folder:  python -m unittest discover -s tests -v
No service is asked, stopped or started: the desk gets stand-ins for the look at a service, for the commands a
restart runs and for the list of who holds a port. The last class uses the real dispatcher with its local runner
replaced by a function. Everything is written to a temporary folder.
"""
import json
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log
from cbm import assign, capacity, config, dispatch, services, workroom  # noqa: E402
from cbm.workroom import Refused  # noqa: E402

GB = capacity.GB
_real = (config.DATA, dispatch.elevate.get, dispatch._http, capacity.probe, dispatch.get, services._desk,
         workroom.sealed.label, dispatch._ollama_caps, dispatch._ollama_models, assign._desk)
_tmp = None
PC = {"actor": "local"}
PHONE = {"route": "tailscale", "remote": True, "actor": "phone"}
HOME = {"route": "lan", "remote": True, "actor": "phone"}
WEB = {"route": "web", "remote": True, "actor": "phone"}
TTS = '"D:\\BiMo\\tts\\venv\\Scripts\\python.exe"  "D:\\BiMo\\tts\\tts_server.py"'
OLLAMA = '"C:\\Users\\x\\AppData\\Local\\Programs\\Ollama\\ollama.exe" serve'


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


def _no_label(folder):
    raise workroom.sealed.SealError("not in this test")


def wait_for(fn, seconds=20.0):
    end = time.time() + seconds
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.02)
    return False


def setUpModule():
    global _tmp
    _tmp = Path(tempfile.mkdtemp(prefix="cbm-test-"))
    config.DATA = _tmp
    dispatch.elevate.get = lambda cfg: _Elevation()
    dispatch._http = lambda url, *a, **k: {"models": []}
    dispatch._ollama_models = lambda cfg: ["small:14b"]
    capacity.probe = _probe
    workroom.sealed.label = _no_label
    assign._desk = assign._Desk()


def _settle(seconds=8.0):
    end = time.time() + seconds
    for t in threading.enumerate():
        if t.name in ("services-restart", "dispatch-plan", "dispatch-run") and t is not threading.current_thread():
            t.join(max(0.0, end - time.time()))


def tearDownModule():
    _settle()
    (config.DATA, dispatch.elevate.get, dispatch._http, capacity.probe, dispatch.get, services._desk,
     workroom.sealed.label, dispatch._ollama_caps, dispatch._ollama_models, assign._desk) = _real
    shutil.rmtree(_tmp, ignore_errors=True)


def events(kind):
    try:
        lines = (config.DATA / "dispatch" / "audit.jsonl").read_text("utf-8").splitlines()
    except OSError:
        return []
    return [e for e in map(json.loads, lines) if e.get("type") == kind]


class _App:
    def __init__(self, **remote):
        script = _tmp / "front" / "scripts" / "proxy.ps1"
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text("# stands in for the front door's script\n", "utf-8")
        studio = _tmp / "studio" / "scripts" / "run.ps1"
        studio.parent.mkdir(parents=True, exist_ok=True)
        studio.write_text("# stands in for the studio's script\n", "utf-8")
        self.cfg = {"roots": [str(_tmp)], "containers": [], "dispatch": {"workroom_root": str(_tmp / "rooms")},
                    "studio": {"url": "http://127.0.0.1:8200", "source": str(_tmp / "studio")},
                    "services": {"front_script": str(script)},
                    "remote": {"enabled": True, "host": "100.64.0.1", "web": True, "web_front_port": 8770, **remote}}


class _Case(unittest.TestCase):
    """A desk whose services are up or down as the test says, and whose commands are only written down."""

    def setUp(self):
        shutil.rmtree(_tmp / "dispatch", ignore_errors=True)
        self.app = _App()
        self.up = {"ollama": True, "tts": True, "stt": True, "studio": True, "frontdoor": True}
        self.after = {}         # key -> how many more looks it stays down once a restart has run a command
        self.cmds, self.spawned, self.held, self.tasks_running, self.bad = [], [], {}, {"BiMo Host", "Scrapwired Studio"}, {}
        desk = self.desk = services._desk = services._Desk()
        desk.cfg, desk.started, desk.sleep = self.app.cfg, True, lambda s: None
        desk.others = lambda cfg: [{"key": "tailscale", "name": "Tailscale", "for": "The phone.", "up": True,
                                    "why": "", "how": "Open Tailscale."}]

        def probe(row):
            key = row["key"]
            if key in self.after and (self.desk.jobs.get(key) or {}).get("state") == "restarting":
                self.after[key] -= 1
                if self.after[key] < 0:
                    self.up[key] = True
            return (True, "") if self.up[key] else (False, f"nothing answers on port {row['port']}")

        def cmd(args, timeout=20):
            self.cmds.append(list(args))
            if args[0] == "schtasks" and "/Query" in args:
                name = args[args.index("/TN") + 1]
                if name in self.bad.get("no_task", ()):
                    return 1, "ERROR: The system cannot find the file specified."
                return 0, f'"\\{name}","N/A","{"Running" if name in self.tasks_running else "Ready"}"\n'
            if args[0] == "schtasks" and "/Run" in args:
                self.tasks_running.add(args[args.index("/TN") + 1])
                return 0, "SUCCESS"
            if args[0] == "powershell.exe" and "-File" in args:
                return self.bad.get("script", (0, "The proxy is running (process 1) on 127.0.0.1:8770."))
            return 0, ""
        desk.probe, desk.cmd = probe, cmd
        desk.listeners = lambda port: list(self.held.get(port, []))
        desk.spawn = lambda args, key: self.spawned.append((key, list(args)))

    def row(self, key):
        return next(r for r in self.desk.check(fresh=True) if r["key"] == key)

    def restart(self, key, ctx=PC, **more):
        got = self.desk.restart(self.app, {"key": key, **more}, ctx)
        _settle()
        return got

    def ran(self, *start):
        return [c for c in self.cmds if tuple(c[:len(start)]) == start]


# ---------------------------------------------------------------- the list
class Table(unittest.TestCase):
    def test_the_services_and_how_each_is_started(self):
        rows = {r["key"]: r for r in services.table(_App().cfg)}
        self.assertEqual(list(rows), ["ollama", "tts", "stt", "studio", "frontdoor"])
        self.assertEqual([rows[k]["port"] for k in rows], [11434, 8098, 8099, 8200, 8770])
        for key in ("ollama", "tts", "stt"):
            self.assertEqual(rows[key]["restart"]["task"], "BiMo Host")
        self.assertTrue(rows["studio"]["restart"]["only_down"])
        self.assertEqual(rows["frontdoor"]["restart"]["script"][-1], "start")
        self.assertEqual(rows["frontdoor"]["restart"]["again"][-1], "restart")
        for r in rows.values():         # a recipe is a task, a pattern and a script: never a line a model wrote
            self.assertTrue(set(r["restart"]) <= {"task", "proc", "script", "again", "only_down", "detached", "grace_s"})

    def test_the_patterns_know_their_own_program_only(self):
        rows = {r["key"]: r for r in services.table(_App().cfg)}
        import re
        self.assertTrue(re.search(rows["ollama"]["restart"]["proc"], OLLAMA, re.I))
        self.assertTrue(re.search(rows["tts"]["restart"]["proc"], TTS, re.I))
        self.assertTrue(re.search(rows["studio"]["restart"]["proc"], '"D:\\s\\.venv\\Scripts\\python.exe" -m studio', re.I))
        for other in ('"C:\\Program Files\\Google\\Chrome\\chrome.exe" --type=renderer', "node server.js",
                      '"ollama.exe" run llama3', "python stt_server.py"):
            self.assertFalse(re.search(rows["tts"]["restart"]["proc"], other, re.I), other)
            self.assertFalse(re.search(rows["ollama"]["restart"]["proc"], other, re.I), other)

    def test_addresses_come_from_the_settings(self):
        app = _App(web=False)
        app.cfg["dispatch"].update(ollama_url="http://127.0.0.1:11500", tts_url="http://127.0.0.1:9001/")
        rows = {r["key"]: r for r in services.table(app.cfg)}
        self.assertNotIn("frontdoor", rows)             # no website address, no front door to look at
        self.assertEqual((rows["ollama"]["port"], rows["tts"]["port"]), (11500, 9001))
        self.assertEqual(rows["tts"]["check"], ("http", "http://127.0.0.1:9001/"))


# ---------------------------------------------------------------- looking
class Looking(_Case):
    def test_what_is_up_and_what_is_down(self):
        self.up.update(tts=False, frontdoor=False)
        view = self.desk.view(self.app, PC)
        got = {r["key"]: r for r in view["services"]}
        self.assertEqual([k for k, r in got.items() if r["state"] == "down"], ["tts", "frontdoor"])
        self.assertEqual(view["down"], 2)
        self.assertIn("8098", got["tts"]["why"])
        self.assertTrue(got["tts"]["can_restart"])
        self.assertEqual((got["tailscale"]["state"], got["tailscale"]["can_restart"]), ("up", False))
        self.assertEqual([r["key"] for r in services.down()], ["tts", "frontdoor"])
        self.assertIn("The voice (Kokoro)", services.lines()[0])
        self.assertIn("You cannot restart", services.lines()[0])
        self.assertTrue(view["can_restart"])
        self.assertFalse(self.desk.view(self.app, HOME)["can_restart"])
        self.assertTrue(self.desk.view(self.app, PHONE)["can_restart"])

    def test_a_change_goes_into_the_audit_log(self):
        self.desk.check(fresh=True)
        self.assertEqual(events("service.down") + events("service.up"), [])     # all up at the first look: nothing to say
        self.up["stt"] = False
        self.desk.at = 0
        self.desk.check(fresh=True)
        self.desk.at = 0
        self.desk.check(fresh=True)
        self.assertEqual([e["data"]["service"] for e in events("service.down")], ["stt"])       # said once
        self.up["stt"] = True
        self.desk.at = 0
        self.desk.check(fresh=True)
        self.assertEqual([e["data"]["service"] for e in events("service.up")], ["stt"])
        self.assertEqual(services.lines(), [])

    def test_a_look_is_kept_for_a_few_seconds(self):
        looks = []
        probe = self.desk.probe
        self.desk.probe = lambda row: (looks.append(row["key"]), probe(row))[1]
        self.desk.check()
        self.desk.check()
        self.assertEqual(len(looks), 5)
        self.desk.at = 0
        self.desk.check(fresh=True)
        self.assertEqual(len(looks), 10)

    def test_a_part_of_the_check_that_fails_does_not_take_the_rest_with_it(self):
        def broken(cfg):
            raise RuntimeError("no")
        self.desk.others = broken
        rows = self.desk.check(fresh=True)
        self.assertEqual([r["state"] for r in rows[:5]], ["up"] * 5)
        self.assertEqual(rows[-1]["state"], "down")

    def test_the_owners_switches_are_listed_and_not_changed(self):
        d = dispatch.Dispatcher(self.app.cfg)
        dispatch.get = lambda cfg: d
        d.settings.update(web=False, pc_control="off", level=0)
        before = json.dumps(d.settings, sort_keys=True)
        got = {f["key"]: f for f in self.desk.features(self.app.cfg)}
        self.assertEqual([got[k]["on"] for k in ("web", "pc", "level", "social", "phone")],
                         [False, False, False, False, True])
        self.assertTrue(all(f["where"] for f in got.values()))
        self.assertEqual(json.dumps(d.settings, sort_keys=True), before)
        self.assertEqual(set(services.routes(lambda f: f)),
                         {("GET", "/api/crew/services"), ("POST", "/api/crew/services/restart")})


# ---------------------------------------------------------------- restarting
class Restarting(_Case):
    def setUp(self):
        super().setUp()
        d = self.d = dispatch.Dispatcher(self.app.cfg)
        dispatch.get = lambda cfg: d

    def test_asked_at_the_pc_or_over_tailscale_only(self):
        self.up["tts"] = False
        for ctx in (HOME, WEB):
            with self.assertRaises(Refused) as e:
                self.desk.restart(self.app, {"key": "tts"}, ctx)
            self.assertEqual(e.exception.status, 403)
            with self.assertRaises(Refused):
                self.desk.restart(self.app, {"all": True}, ctx)
        self.assertEqual(self.cmds, [])
        self.after["tts"] = 0
        self.restart("tts", PHONE)
        self.assertEqual(self.row("tts")["state"], "up")
        asked = events("service.restart_asked")[-1]
        self.assertEqual((asked["actor"], asked["data"]["service"], asked["data"]["route"]), ("phone", "tts", "tailscale"))

    def test_what_is_not_restarted(self):
        for key, status in (("myspace", 404), ("tailscale", 404), (None, 404)):
            with self.assertRaises(Refused) as e:
                self.desk.restart(self.app, {"key": key}, PC)
            self.assertEqual(e.exception.status, status)
        with self.assertRaises(Refused) as e:          # it answers: only when asked a second time
            self.desk.restart(self.app, {"key": "tts"}, PC)
        self.assertIn("Ask again", str(e.exception))
        with self.assertRaises(Refused) as e:          # the studio may be recording
            self.desk.restart(self.app, {"key": "studio", "force": True}, PC)
        self.assertIn("only when it is down", str(e.exception))
        self.d.active["local"] = 1
        with self.assertRaises(Refused) as e:          # not from under a job
            self.desk.restart(self.app, {"key": "ollama", "force": True}, PC)
        self.assertIn("working on a job", str(e.exception))
        with self.assertRaises(Refused) as e:
            self.desk.restart(self.app, {"all": True}, PC)
        self.assertIn("nothing", str(e.exception))
        self.assertEqual(self.cmds, [])
        self.assertEqual(events("service.restart_asked"), [])

    def test_a_service_that_is_down_under_a_supervisor_that_runs(self):
        self.up["tts"], self.after["tts"] = False, 2
        got = self.restart("tts")
        self.assertEqual(self.ran("taskkill"), [])              # nothing holds the port: nothing is stopped
        self.assertEqual(self.ran("schtasks", "/Run"), [])       # its startup task is running already
        row = self.row("tts")
        self.assertEqual((row["state"], row["job"]["state"]), ("up", "back"))
        self.assertIn("answers again", row["job"]["note"])
        self.assertEqual(events("service.restarted")[-1]["data"]["service"], "tts")

    def test_a_service_whose_startup_task_stopped(self):
        self.up["ollama"], self.after["ollama"] = False, 1
        self.tasks_running.discard("BiMo Host")
        self.restart("ollama")
        self.assertEqual(self.ran("schtasks", "/Run"), [["schtasks", "/Run", "/TN", "BiMo Host"]])
        self.assertEqual(self.row("ollama")["state"], "up")

    def test_a_service_that_hangs_is_stopped_and_only_that(self):
        self.held[8098] = [(3752, TTS)]
        self.after["tts"] = 1
        with self.assertRaises(Refused):
            self.desk.restart(self.app, {"key": "tts"}, PC)
        self.up["tts"] = False                                  # it holds its port but does not answer
        self.restart("tts")
        self.assertEqual(self.ran("taskkill"), [["taskkill", "/PID", "3752", "/T", "/F"]])
        self.assertEqual(self.row("tts")["job"]["state"], "back")

    def test_a_port_held_by_another_program_is_left_alone(self):
        self.up["tts"] = False
        self.held[8098] = [(4242, '"C:\\Games\\game.exe" --port 8098'), (3752, TTS)]
        self.restart("tts")
        self.assertEqual(self.ran("taskkill"), [])
        job = self.row("tts")["job"]
        self.assertEqual(job["state"], "failed")
        self.assertIn("another program (process 4242)", job["note"])
        self.assertNotIn("game.exe", json.dumps(events("service.restart_failed")))     # a command line is never logged

    def test_asked_again_for_one_that_answers(self):
        self.held[11434] = [(13264, OLLAMA)]
        self.after["ollama"] = 0
        self.restart("ollama", force=True)
        self.assertEqual(self.ran("taskkill"), [["taskkill", "/PID", "13264", "/T", "/F"]])
        self.assertTrue(events("service.restart_asked")[-1]["data"]["was_up"])
        with self.assertRaises(Refused) as e:                  # and not again straight away
            self.desk.restart(self.app, {"key": "ollama", "force": True}, PC)
        self.assertIn("a moment ago", str(e.exception))

    def test_the_studio(self):
        self.up["studio"], self.after["studio"] = False, 1
        self.tasks_running.discard("Scrapwired Studio")
        self.restart("studio")
        self.assertEqual(self.ran("schtasks", "/Run"), [["schtasks", "/Run", "/TN", "Scrapwired Studio"]])
        self.assertEqual(self.spawned, [])                     # its task was started: the script is not run as well
        self.assertEqual(self.row("studio")["state"], "up")

    def test_the_studio_when_its_task_runs_but_nothing_answers(self):
        self.up["studio"] = False
        self.after["studio"] = 0
        self.desk.jobs.clear()
        probe = self.desk.probe
        self.desk.probe = lambda row: probe(row) if self.spawned or row["key"] != "studio" else (False, "nothing answers")
        self.restart("studio")
        self.assertEqual(self.ran("schtasks", "/Run"), [])
        self.assertEqual([k for k, _ in self.spawned], ["studio"])
        self.assertTrue(self.spawned[0][1][-1].endswith("run.ps1"))
        self.assertEqual(self.row("studio")["job"]["state"], "back")

    def test_the_front_door(self):
        self.up["frontdoor"], self.after["frontdoor"] = False, 0
        self.restart("frontdoor")
        script = self.ran("powershell.exe")
        self.assertEqual(len(script), 1)
        self.assertEqual(script[0][-1], "start")
        self.assertEqual(self.row("frontdoor")["state"], "up")
        self.desk.jobs.clear()
        self.up["frontdoor"] = False
        self.after.clear()
        self.bad["script"] = (1, "At line:1\ncaddy.exe is not the binary that was built and recorded. Not started.")
        self.restart("frontdoor")
        job = self.row("frontdoor")["job"]
        self.assertEqual(job["state"], "failed")
        self.assertIn("Not started", job["note"])
        self.desk.jobs.clear()
        self.app.cfg["services"]["front_script"] = str(_tmp / "gone" / "proxy.ps1")
        self.restart("frontdoor")
        self.assertIn("was not found", self.row("frontdoor")["job"]["note"])

    def test_one_that_does_not_come_back_is_said(self):
        self.up["stt"] = False
        self.restart("stt")
        row = self.row("stt")
        self.assertEqual((row["state"], row["job"]["state"]), ("down", "failed"))
        self.assertIn("did not answer within 90 seconds", row["job"]["note"])
        self.assertEqual(events("service.restart_failed")[-1]["data"]["service"], "stt")

    def test_everything_that_is_down_at_once(self):
        self.up.update(tts=False, stt=False, frontdoor=False)
        self.after.update(tts=0, stt=0, frontdoor=0)
        self.desk.restart(self.app, {"all": True}, PC)
        _settle()
        self.assertEqual(sorted(e["data"]["service"] for e in events("service.restart_asked")), ["frontdoor", "stt", "tts"])
        self.assertEqual([r["key"] for r in self.desk.check(fresh=True) if r["state"] != "up"], [])


# ---------------------------------------------------------------- a job that needs a service
class Holding(_Case):
    def setUp(self):
        super().setUp()
        for name in ("dispatch", "workroom", "rooms"):
            shutil.rmtree(_tmp / name, ignore_errors=True)
        d = self.d = dispatch.Dispatcher(self.app.cfg)
        d.settings.update(pc_control="ask", level=1, remote_max_scope="machine", executor="auto", web=True)
        d.availability = lambda: {"claude": {"available": False, "why": "-"}, "gemini": {"available": False, "why": "-"},
                                  "local": {"available": True, "why": "", "models": ["small:14b"],
                                            "tools": ["small:14b"], "info": []}}
        d.projects = lambda: {}
        d._hub_consider = lambda kind: None
        d._local_model = lambda need_tools=False, kind="general": "small:14b"
        dispatch._ollama_caps = lambda cfg, model: {"tools", "completion"}
        self.ran = []

        class Persona:
            def report(_, text, result):
                return {"text": "Done.", "model": "small:9b", "mood": "calm"}

            def record(_, *a, **k):
                return None
        d._persona = lambda: Persona()

        def run(task, prompt, model, scope, target, cwd, transcript, res):
            self.ran.append(task["id"])
            res["result"] = "It is done."
        d._run_local = run
        dispatch.get = lambda cfg: d
        self.gate = threading.Event()
        self.desk.sleep = lambda s: self.gate.wait(0.05)        # a look every now and then, not a real three seconds

    def tearDown(self):
        self.gate.set()
        _settle()

    def send(self):
        return self.d.submit("List the files in the project.", "text", "local", direct=True, executor="local",
                             func={"key": "test.job", "label": "A test job"})

    def test_what_a_job_needs(self):
        self.assertEqual(services.needs({"executor": "local"}), ["ollama"])
        self.assertEqual(services.needs({"executor": "manager", "kind": "pull"}), ["ollama"])
        self.assertEqual(services.needs({"executor": "claude"}), [])
        self.assertEqual(services.needs(None), [])

    def test_a_job_goes_straight_through_when_its_service_is_up(self):
        t = self.send()
        self.assertTrue(wait_for(lambda: t["state"] == "done"))
        self.assertNotIn("service", self.d._summary(t))
        self.assertEqual(events("service.job_waiting"), [])

    def test_a_job_waits_for_its_service_and_then_runs(self):
        self.up["ollama"] = False
        t = self.send()
        self.assertTrue(wait_for(lambda: t.get("service")))
        self.assertEqual(t["state"], "planning")                # a local model asked for by name: held before the plan
        self.assertEqual(self.d._summary(t)["service"], {"key": "ollama", "name": "Ollama", "can_restart": True})
        self.assertTrue(wait_for(lambda: t["status"].startswith("Waiting:")), t["status"])     # said after the button
        self.assertIn("Waiting: Ollama is not answering", t["status"])
        self.assertEqual(self.d._view(t)["service"]["key"], "ollama")      # the task's own page gets the button too
        self.assertEqual(self.ran, [])
        self.desk.check(fresh=True)
        state = self.d.state()                                  # what the dock is drawn from
        self.assertEqual(state["tasks"][0]["service"]["key"], "ollama")
        self.assertEqual([x["key"] for x in state["services"]], ["ollama"])
        self.up["ollama"] = True                                # the owner pressed the button, or it came back
        self.assertTrue(wait_for(lambda: t["state"] == "done"))
        self.assertEqual(self.ran, [t["id"]])
        self.assertNotIn("service", t)
        self.assertEqual(events("service.job_waiting")[-1]["task"], t["id"])

    def test_a_job_the_dispatcher_gave_to_a_local_model_waits_before_it_runs(self):
        self.d.settings.update(executor="local")                # nobody named the agent: the setting did
        self.up["ollama"] = False
        t = self.d.submit("List the files in the project.", "text", "local", direct=True,
                          func={"key": "test.job", "label": "A test job"})
        self.assertTrue(wait_for(lambda: t.get("service")))
        self.assertEqual(t["state"], "queued")
        self.assertEqual(self.ran, [])
        self.up["ollama"] = True
        self.assertTrue(wait_for(lambda: t["state"] == "done"))
        self.assertEqual(self.ran, [t["id"]])

    def test_a_restart_that_did_not_work_is_said_on_the_job_that_waits(self):
        self.up["ollama"] = False
        t = self.send()
        self.assertTrue(wait_for(lambda: t.get("service")))
        with self.desk.lock:
            self.desk.jobs["ollama"] = {"state": "failed", "at": 5.0, "note": "the startup task was not found on this PC."}
        self.assertTrue(wait_for(lambda: "did not start" in t["status"]))
        self.assertIn("Waiting: Ollama did not start (the startup task was not found on this PC)", t["status"])
        self.assertEqual(t["service"]["key"], "ollama")         # the button stays
        self.up["ollama"] = True
        self.assertTrue(wait_for(lambda: t["state"] == "done"))

    def test_a_job_that_waited_too_long_fails_and_keeps_the_button(self):
        self.up["ollama"] = False
        old, services.HOLD_S = services.HOLD_S, 9
        self.addCleanup(setattr, services, "HOLD_S", old)
        t = self.send()
        self.assertTrue(wait_for(lambda: t["state"] == "failed" and t["status"].startswith("Failed")), t["status"])
        self.assertIn("Ollama is not running, so this job could not start", t["error"])
        self.assertTrue(t["status"].startswith("Failed: Ollama is not running"))
        self.assertEqual(t["service"]["key"], "ollama")
        self.assertEqual(self.ran, [])

    def test_a_job_cancelled_while_it_waits(self):
        self.up["ollama"] = False
        t = self.send()
        self.assertTrue(wait_for(lambda: t.get("service")))
        self.d.cancel(t["id"], PC)
        self.assertTrue(wait_for(lambda: t["state"] == "cancelled"))
        _settle()
        self.assertEqual(self.ran, [])

    def test_nothing_is_held_when_no_check_runs(self):
        self.desk.started = False                               # the command line, or another module's tests
        self.up["ollama"] = False
        t = self.send()
        self.assertTrue(wait_for(lambda: t["state"] == "done"))
        self.assertEqual(services.down(), [])


if __name__ == "__main__":
    unittest.main()

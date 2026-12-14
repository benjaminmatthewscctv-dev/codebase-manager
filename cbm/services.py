"""Services: what the manager's features stand on, checked, and started again with the owner's button.

The dispatcher and its agents need other programs on this PC: Ollama for local models, the two speech engines,
Scrapwired Studio, the website's front door, Tailscale, the fingerprint helper. Each has something that starts it
when the owner logs on, and most have a supervisor that brings them back. This module does not replace any of
that. It looks, says what it sees, and gives the owner one button for each service that can be started from here.

  check     every half minute, and before a job starts, each service is asked whether it answers. A change is
            written to the audit log (service.down, service.up).
  hold      a job that cannot run without a service (a local model needs Ollama) does not fail when that service
            is down: it waits, says which service it waits for, and starts by itself when the service is back.
            After five minutes it fails with that reason, and the task keeps the button.
  restart   one fixed recipe for each service, the same one its own start-up uses, never a command from a model:
              - a process that holds the service's port and is the service's own program is stopped (the port is
                never taken from another program);
              - the startup task that keeps the service running is started when it is not running;
              - for the front door, its own script starts the proxy.
            Nothing here needs administrator rights, and nothing that does is offered: Tailscale and the fingerprint
            helper are reported with what the owner can do, not restarted.
  features  the owner's own switches (the internet for agents, control of this PC, social sites, the routes in),
            listed next to the services so one page says everything that is off. They are not changed here, and
            no agent can change them: each says where it is switched.

A restart is asked for at the PC or in the phone app over Tailscale, like every job that acts on this PC. Agents
have no tool for it. A service that answers is restarted only when asked a second time, Ollama not while a local
job runs, and the studio not at all while it answers (it may be recording).

Standard library only. Windows only for the restart; the check works anywhere.
"""
import re
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

from . import audit, config, remote, social
from .workroom import Refused

BIMO_TASK, STUDIO_TASK = "BiMo Host", "Scrapwired Studio"       # the startup tasks that keep these running
FRONT_SCRIPT = "D:/salavage/web-guardian/scripts/proxy.ps1"
CHECK_S, CACHE_S = 30, 10       # the loop's pause; how long one look is good for
HOLD_S = 300                    # how long a job waits for its service before it fails
COOL_S = 30                     # between two restarts of one service
PROBE_S = 2.5
_PS = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File"]


class _Cannot(Exception):
    """A restart that could not be done, said in words for the owner."""


def _opt(cfg, key, default):
    return (cfg.get("services") or {}).get(key) or default


def _url(cfg, key, default):
    return str((cfg.get("dispatch") or {}).get(key) or default).rstrip("/")


def _port(url, default):
    try:
        return urlparse(url).port or default
    except ValueError:
        return default


def table(cfg):
    """The services, in the order they are shown. `restart` is the recipe, or None when it is only reported."""
    ollama = _url(cfg, "ollama_url", "http://localhost:11434")
    tts, stt = _url(cfg, "tts_url", "http://127.0.0.1:8098"), _url(cfg, "stt_url", "http://127.0.0.1:8099")
    st = cfg.get("studio") or {}
    studio = str(st.get("url") or "http://127.0.0.1:8200").rstrip("/")
    run = Path(str(st.get("source") or "D:/salavage/scrapwired-studio")) / "scripts" / "run.ps1"
    host, front = _opt(cfg, "host_task", BIMO_TASK), str(_opt(cfg, "front_script", FRONT_SCRIPT))
    r = remote.settings(cfg)
    rows = [
        {"key": "ollama", "name": "Ollama", "check": ("http", ollama + "/api/tags"), "port": _port(ollama, 11434),
         "for": "Local models: local agents, the dispatcher's own replies, practice and schedules on a local model.",
         "restart": {"task": host, "proc": r"ollama(\.exe)?\"?\s+serve\b"}, "wait_s": 60},
        {"key": "tts", "name": "The voice (Kokoro)", "check": ("http", tts + "/"), "port": _port(tts, 8098),
         "for": "Replies said aloud, here and in the phone app.",
         "restart": {"task": host, "proc": r"tts_server\.py"}, "wait_s": 90},
        {"key": "stt", "name": "The ears (Whisper)", "check": ("http", stt + "/"), "port": _port(stt, 8099),
         "for": "What you say to the dispatcher, turned into words.",
         "restart": {"task": host, "proc": r"stt_server\.py"}, "wait_s": 90},
        {"key": "studio", "name": "Scrapwired Studio", "check": ("http", studio + "/api/director"),
         "port": _port(studio, 8200), "for": "The Studio tab and the video workflow.",
         "restart": {"task": _opt(cfg, "studio_task", STUDIO_TASK), "proc": r"-m\s+studio\s*$", "only_down": True,
                     "script": _PS + [str(run)], "detached": True, "grace_s": 15}, "wait_s": 60},
    ]
    if r["web"] and r["web_front_port"]:
        rows.append({"key": "frontdoor", "name": "The website's front door", "port": r["web_front_port"],
                     "check": ("tcp", "127.0.0.1", r["web_front_port"]),
                     "for": "The phone app over your website address, with Tailscale off.",
                     "restart": {"script": _PS + [front, "start"], "again": _PS + [front, "restart"]}, "wait_s": 20})
    return rows


class _Desk:
    def __init__(self):
        self.lock, self.looking = threading.RLock(), threading.Lock()
        self.cfg, self.started, self.thread = {}, False, None
        self.rows, self.at = [], 0.0
        self.known = {}         # key -> (up, since)
        self.jobs = {}          # key -> {"state": "restarting" | "back" | "failed", "at", "note"}
        self.probe, self.cmd, self.listeners, self.spawn = self._probe, self._cmd, self._listeners, self._spawn
        self.others, self.sleep = self._others, time.sleep

    # ---- looking
    @staticmethod
    def _probe(row):
        """Does it answer? -> (True, "") or (False, why not)"""
        kind = row["check"][0]
        try:
            if kind == "tcp":
                socket.create_connection((row["check"][1], row["check"][2]), timeout=PROBE_S).close()
                return True, ""
            from . import dispatch
            dispatch._http(row["check"][1], timeout=PROBE_S)
            return True, ""
        except Exception as e:      # down, slow or answering nonsense: all the same to a job that needs it
            port = f" on port {row['port']}" if row.get("port") else ""
            refused = isinstance(getattr(e, "reason", e), ConnectionRefusedError) or isinstance(e, ConnectionRefusedError)
            return False, ("nothing answers" if refused else f"it does not answer ({e.__class__.__name__})") + port

    def _others(self, cfg):
        """What is only reported: -> [{"key", "name", "for", "up": bool or None (not in use), "why", "how"}]"""
        from . import dispatch
        d, out = dispatch.get(cfg), []
        r = remote.settings(cfg)
        if r["enabled"] and r["host"] == "tailscale":
            up = bool(remote.tailscale_ip())
            out.append({"key": "tailscale", "name": "Tailscale", "for": "The phone app away from home, and every "
                        "job that acts on this PC from the phone.", "up": up,
                        "why": "" if up else "Tailscale is not connected on this PC",
                        "how": "Open Tailscale from its icon next to the clock and connect. It is a Windows service, "
                               "so it is not restarted from here."})
        ok, why = d._elevate().ready()
        out.append({"key": "fingerprint", "name": "The fingerprint helper", "up": bool(ok), "why": why,
                    "for": "Administrator commands, approved with your fingerprint.",
                    "how": "It starts when you log on (startup task 'Dispatch Elevation Helper'). Logging off and on "
                           "starts it again. It is not started from here, because it runs with administrator rights."})
        if d._web():
            try:
                socket.create_connection(("1.1.1.1", 443), timeout=PROBE_S).close()
                up, why = True, ""
            except OSError:
                up, why = False, "the internet cannot be reached from this PC"
            out.append({"key": "internet", "name": "The internet connection", "up": up, "why": why,
                        "for": "Agents' web search and reading, schedules that research, social sites.",
                        "how": "Check this PC's network connection."})
        if social._desk.keys():
            up = bool(social.find_chrome(cfg))
            out.append({"key": "chrome", "name": "Google Chrome", "up": up, "for": "Social sites, read by local agents.",
                        "why": "" if up else "Google Chrome was not found on this PC", "how": "Install Google Chrome."})
        av = d.availability()
        for key, name in (("claude", "Claude Code"), ("gemini", "Gemini")):
            a = av.get(key) or {}
            out.append({"key": key, "name": name, "up": bool(a.get("available")), "why": str(a.get("why") or ""),
                        "for": "Jobs given to " + name.split()[0] + ".",
                        "how": "It is a program you sign in to yourself, in a terminal at the PC."})
        return out

    def check(self, fresh=False):
        """Every service, as the page shows them."""
        with self.lock:
            if not fresh and self.rows and time.time() - self.at < CACHE_S:
                return self._dressed()
        with self.looking:      # one look at a time; whoever waited takes what the look before found
            with self.lock:
                if self.rows and time.time() - self.at < (1.0 if fresh else CACHE_S):
                    return self._dressed()
            rows = []
            for row in table(self.cfg):
                up, why = self.probe(row)
                rows.append({"key": row["key"], "name": row["name"], "for": row["for"], "up": bool(up),
                             "why": "" if up else why, "can_restart": bool(row.get("restart")),
                             "only_down": bool((row.get("restart") or {}).get("only_down")), "how": "",
                             "since": self._since(row["key"], bool(up), row["name"], why)})
            try:
                more = self.others(self.cfg)
            except Exception as e:      # a look must never fail as a whole
                more = [{"key": "check", "name": "The rest of the check", "for": "", "up": False,
                         "why": f"it could not be done ({e.__class__.__name__})", "how": ""}]
            for o in more:
                rows.append({"key": o["key"], "name": o["name"], "for": o["for"], "up": bool(o["up"]),
                             "why": "" if o["up"] else o["why"], "can_restart": False, "only_down": False,
                             "how": o["how"], "since": self._since(o["key"], bool(o["up"]), o["name"], o["why"])})
            with self.lock:
                self.rows, self.at = rows, time.time()
                return self._dressed()

    def _dressed(self):
        """The last look, with what a restart is doing right now laid over it."""
        out = []
        with self.lock:
            for r in self.rows:
                job = self.jobs.get(r["key"])
                if job and job["state"] == "back" and time.time() - job["at"] > 120:
                    self.jobs.pop(r["key"], None)       # "it answers again" has been said for long enough
                    job = None
                state = "restarting" if job and job["state"] == "restarting" else "up" if r["up"] else "down"
                out.append({**{k: v for k, v in r.items() if k != "up"}, "state": state,
                            "job": dict(job) if job else None})
        return out

    def _since(self, key, up, name, why):
        """When it came to be as it is; a change goes into the audit log."""
        now = time.time()
        with self.lock:
            was = self.known.get(key)
            if was and was[0] == up:
                return was[1]
            self.known[key] = (up, now)
        if was is not None or not up:       # the first look says only what is down
            audit.log("service.up" if up else "service.down", actor="manager", service=key, name=name,
                      **({} if up else {"why": str(why)[:200]}))
        return now

    def one(self, key):
        """One service, asked now. -> (row of the table or None, up, why)"""
        row = next((r for r in table(self.cfg) if r["key"] == key), None)
        if not row:
            return None, True, ""
        up, why = self.probe(row)
        self._set(key, up, row["name"], why)
        return row, up, why

    def _set(self, key, up, name, why):
        """What was just learned about one service goes into the last look, so every page has it at once."""
        since = self._since(key, bool(up), name, why)
        with self.lock:
            for r in self.rows:
                if r["key"] == key:
                    r.update(up=bool(up), why="" if up else str(why), since=since)

    def down(self):
        """What is down, from the last look, for the dock. Never waits."""
        return [{"key": r["key"], "name": r["name"], "can_restart": r["can_restart"], "state": r["state"]}
                for r in self._dressed() if r["state"] != "up"]

    # ---- the owner's switches, shown next to the services
    def features(self, cfg):
        from . import dispatch
        d = dispatch.get(cfg)
        r, pc, sites = remote.settings(cfg), d._pc(), social._desk.keys()
        return [
            {"key": "web", "name": "The internet for agents", "on": bool(d._web()),
             "text": "Agents search and read the public internet." if d._web() else "Agents cannot search or read web pages.",
             "where": "Agents, Overview, at the PC."},
            {"key": "pc", "name": "Control of this PC", "on": pc != "off",
             "text": {"off": "No agent can act on the real PC.", "ask": "Each such job waits for your approval.",
                      "auto": "Such jobs run without asking."}.get(pc, ""),
             "where": "Dispatcher, Settings, Control level, at the PC."},
            {"key": "level", "name": f"Control level {d.settings['level']}", "on": d.settings["level"] > 0,
             "text": "Level 0: every job that changes anything waits for you." if d.settings["level"] == 0
             else "Jobs in the workroom start by themselves.",
             "where": "Dispatcher, Settings, at the PC or in the phone app over Tailscale."},
            {"key": "social", "name": "Social sites for local agents", "on": bool(sites),
             "text": ("On: " + ", ".join(social.SITES[k]["name"] for k in sites) + ".") if sites
             else "No site is switched on.", "where": "Agents, Social, at the PC."},
            {"key": "phone", "name": "The phone app's ways in", "on": bool(r["enabled"]),
             "text": ", ".join(n for n, on in (("Tailscale", r["enabled"]), ("home network", r["lan"]),
                                               ("website address", r["web"])) if on) + "." if r["enabled"]
             else "None: this PC only.",
             "where": "config.json, at the PC."},
        ]

    def view(self, app, ctx):
        route = ctx.get("route") or (None if ctx.get("remote") else "local")
        rows = self.check(fresh=str((ctx.get("params") or {}).get("fresh") or "") in ("1", "true"))
        return {"services": rows, "features": self.features(app.cfg), "checked": self.at, "hold_s": HOLD_S,
                "can_restart": route in remote.MACHINE_ROUTES, "route": route,
                "down": sum(1 for r in rows if r["state"] != "up")}

    # ---- starting one again
    @staticmethod
    def _cmd(args, timeout=20):
        """Run one fixed command without a window. -> (exit code, what it printed)"""
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        try:
            p = subprocess.run(args, capture_output=True, text=True, timeout=timeout, creationflags=flags,
                               stdin=subprocess.DEVNULL)
            return p.returncode, (p.stdout or "") + (p.stderr or "")
        except (OSError, subprocess.SubprocessError) as e:
            return 1, f"{e.__class__.__name__}: {e}"

    @staticmethod
    def _spawn(args, key):
        """Start a script that keeps running, apart from the manager, its output in data/logs."""
        log = config.DATA / "logs" / f"service-{key}.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        flags = 0
        if sys.platform == "win32":
            flags = subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        with open(log, "ab") as out:
            subprocess.Popen(args, cwd=str(Path(args[-1]).parent.parent), stdin=subprocess.DEVNULL, stdout=out,
                             stderr=subprocess.STDOUT, creationflags=flags, close_fds=True)

    def _listeners(self, port):
        """The processes that listen on a port of this PC. -> [(pid, its command line or "")]"""
        code, out = self.cmd(["netstat", "-ano", "-p", "TCP"], 15)
        pids = sorted({int(m.group(1)) for m in re.finditer(rf"^\s*TCP\s+\S+:{int(port)}\s+\S+\s+LISTENING\s+(\d+)\s*$",
                                                            out, re.M) if int(m.group(1)) > 4})
        if not pids:
            return []
        ask = ("Get-CimInstance Win32_Process -Filter \"" + " OR ".join(f"ProcessId={p}" for p in pids)
               + "\" | ForEach-Object { \"$($_.ProcessId)`t$($_.CommandLine)\" }")
        code, out = self.cmd(["powershell.exe", "-NoProfile", "-Command", ask], 20)
        lines = dict(line.split("\t", 1) for line in out.splitlines() if "\t" in line)
        return [(p, lines.get(str(p), "")) for p in pids]

    def _task_running(self, name):
        code, out = self.cmd(["schtasks", "/Query", "/TN", name, "/FO", "CSV", "/NH"], 15)
        if code:
            raise _Cannot(f"the startup task '{name}' was not found on this PC")
        return any(line.rstrip().rstrip('"').endswith("Running") for line in out.splitlines())

    def restart(self, app, body, ctx):
        """{"key": ...} starts one service again; {"all": true} every one that is down and can be. "force": true
        is needed for a service that answers."""
        from . import dispatch
        d = dispatch.get(app.cfg)
        via = d._via(ctx)
        if via not in remote.MACHINE_ROUTES:
            raise Refused("A service is restarted at the PC or in the phone app over Tailscale, not over "
                          + dispatch.ROUTE_NAMES.get(via, "this route") + ".", 403)
        actor = ctx.get("actor", "local")
        if body.get("all") is True:
            n = 0
            for row in table(self.cfg):
                if row.get("restart") and not self.probe(row)[0]:
                    try:
                        self._begin(d, row, False, actor, via)
                        n += 1
                    except Refused:
                        pass
            if not n:
                raise Refused("nothing that can be restarted from here is down", 409)
            return self.view(app, ctx)
        row = next((r for r in table(self.cfg) if r["key"] == body.get("key")), None)
        if not row:
            raise Refused("there is no such service", 404)
        if not row.get("restart"):
            raise Refused(f"{row['name']} is not restarted from here", 409)
        self._begin(d, row, body.get("force") is True, actor, via)
        return self.view(app, ctx)

    def _begin(self, d, row, force, actor, via):
        key, r = row["key"], row["restart"]
        up, _ = self.probe(row)
        with self.lock:
            job = self.jobs.get(key)
            if job and job["state"] == "restarting":
                return
            if job and time.time() - job["at"] < COOL_S:
                raise Refused(f"{row['name']} was restarted a moment ago. Give it half a minute.", 409)
            if up:
                if r.get("only_down"):
                    raise Refused(f"{row['name']} is answering, and it is restarted only when it is down.", 409)
                if not force:
                    raise Refused(f"{row['name']} is answering. Ask again to restart it anyway.", 409)
                if key == "ollama" and int(d.active.get("local", 0)):
                    raise Refused("A local model is working on a job right now. Ollama is not restarted under it.", 409)
            self.jobs[key] = {"state": "restarting", "at": time.time(), "note": "", "by": actor}
        audit.log("service.restart_asked", actor=actor, service=key, name=row["name"], route=via, was_up=bool(up))
        threading.Thread(target=self._do, args=(row, up), daemon=True, name="services-restart").start()

    def _back(self, row, seconds):
        """Ask every two seconds until it answers or the time is up."""
        for _ in range(max(1, int(seconds / 2))):
            if self.probe(row)[0]:
                return True
            self.sleep(2)
        return self.probe(row)[0]

    def _do(self, row, was_up):
        key, r, done = row["key"], row["restart"], []
        try:
            if r.get("proc") and row.get("port"):
                for pid, line in self.listeners(row["port"]):
                    if not re.search(r["proc"], line or "", re.I):
                        raise _Cannot(f"port {row['port']} is held by another program (process {pid}), which was "
                                      "left alone")
                    self.cmd(["taskkill", "/PID", str(pid), "/T", "/F"], 20)
                    done.append("its process was stopped")
                if done:
                    self.sleep(2)
            back, task = False, r.get("task")
            if task:
                try:
                    running = self._task_running(task)
                except _Cannot:
                    if not r.get("script"):
                        raise
                    task = None             # no such task on this PC: its start script does it
                if task and not running:
                    code, out = self.cmd(["schtasks", "/Run", "/TN", task], 20)
                    if code:
                        raise _Cannot(f"the startup task '{task}' could not be started")
                    done.append(f"the startup task '{task}' was started")
                    back = self._back(row, row["wait_s"])
                    if not back:            # just started and still not there: a second start would only fight it
                        raise _Cannot(f"it did not answer within {row['wait_s']} seconds")
                elif task:
                    done.append(f"the startup task '{task}' is running")
                    back = self._back(row, r.get("grace_s", 15) if r.get("script") else row["wait_s"])
            if not back and r.get("script"):
                args = r["again"] if was_up and r.get("again") else r["script"]
                script = next((a for a in args if str(a).lower().endswith(".ps1")), "")
                if not Path(script).is_file():
                    raise _Cannot(f"its start script was not found ({script})")
                if r.get("detached"):
                    self.spawn(args, key)
                else:
                    code, out = self.cmd(args, 60)
                    if code:
                        raise _Cannot("its start script failed: " + (out.strip().splitlines() or ["no reason given"])[-1][:200])
                done.append("its start script was run")
                back = self._back(row, row["wait_s"])
            if not back:
                raise _Cannot(f"it did not answer within {row['wait_s']} seconds")
            state, note = "back", "It answers again: " + "; ".join(done) + "."
        except _Cannot as e:
            state, note = "failed", ("; ".join(done) + ". But " if done else "") + str(e) + "."
        except Exception as e:      # a restart must never take the manager down
            state, note = "failed", f"The restart stopped with an error ({e.__class__.__name__})."
        with self.lock:
            self.jobs[key] = {**self.jobs.get(key, {}), "state": state, "at": time.time(), "note": note[:400]}
        audit.log("service.restarted" if state == "back" else "service.restart_failed", actor="manager", service=key,
                  name=row["name"], note=note[:300])
        self._set(key, state == "back", row["name"], note)

    # ---- a job that needs a service
    def wait(self, d, task, keys, hold=None):
        """Before a job starts: every service it cannot run without is asked. One that is down holds the job, which
        says so and starts when the service is back. -> None to go on, or why the job cannot start."""
        if not self.started:        # no check is running (a test, the command line): nothing is held
            return None
        hold, was = (HOLD_S if hold is None else hold), task["state"]
        for key in keys:
            row, up, why = self.one(key)
            if up:
                continue
            can = bool(row.get("restart"))
            # noted before the task shows its button: a restart that fails from then on is said on the task, also
            # one that failed while the lines below were still being written
            tried = (self.jobs.get(key) or {}).get("at")
            with d.lock:
                task["service"] = {"key": key, "name": row["name"], "can_restart": can}
            audit.log("service.job_waiting", task["id"], actor="manager", service=key, why=str(why)[:200])
            d._event(task, "status", f"Waiting: {row['name']} is not answering. Restart it with the button here or "
                     "under Agents, Services. This job starts by itself when it is back.", status=True, save=True)
            for _ in range(max(1, int(hold / 3))):     # asked every three seconds
                if task["state"] != was:            # cancelled while it waited
                    return None
                self.sleep(3)
                job = self.jobs.get(key) or {}
                if job.get("state") == "failed" and job.get("at") != tried:     # the button was pressed, in vain
                    tried = job.get("at")
                    d._event(task, "status", f"Waiting: {row['name']} did not start ({job.get('note', '').rstrip('.')}). "
                             "This job starts by itself when it is back.", status=True, save=True)
                up = self.probe(row)[0]
                if up:
                    break
            if not up:
                return (f"{row['name']} is not running, so this job could not start. Restart it (the button here, "
                        "or Agents, Services) and run the job again.")
            with d.lock:
                task.pop("service", None)
            if key == "ollama" and hasattr(d, "_local_cache"):
                d._local_cache = (0, None)      # the dispatcher asks Ollama afresh which models it has
            self._set(key, True, row["name"], "")
            d._event(task, "status", f"{row['name']} is back.", status=True, save=True)
        return None

    def blame(self, task, keys):
        """A job failed where one of these services is used: when one is down, the task gets its button.
        -> the service's name, or None"""
        if not self.started:
            return None
        for key in keys:
            row, up, _ = self.one(key)
            if row and not up:
                task["service"] = {"key": key, "name": row["name"], "can_restart": bool(row.get("restart"))}
                return row["name"]
        return None

    def _loop(self):
        while True:
            try:
                self.check(fresh=True)
            except Exception as e:
                print(f"services: the check failed: {e.__class__.__name__}: {e}")
            time.sleep(CHECK_S)


_desk = _Desk()


class Down(RuntimeError):
    """A job waited for a service that did not come back."""


def needs(plan):
    """The services a planned job cannot run without."""
    plan = plan or {}
    return ["ollama"] if plan.get("executor") == "local" or plan.get("kind") == "pull" else []


def wait(d, task, keys):
    return _desk.wait(d, task, keys)


def blame(task, keys):
    return _desk.blame(task, keys)


def down():
    return _desk.down() if _desk.started else []


def lines():
    """For the dispatcher's notes on how this PC is set: what is down right now, or nothing."""
    rows = down()
    if not rows:
        return []
    return ["- Not answering right now: " + ", ".join(r["name"] for r in rows) + ". The owner restarts a service "
            "with its button on the Agents page under Services (at the PC or over Tailscale). You cannot restart "
            "one, and no agent can."]


def routes(wrap):
    return {
        ("GET", "/api/crew/services"): wrap(lambda app, p, ctx: _desk.view(app, {**ctx, "params": p})),
        ("POST", "/api/crew/services/restart"): wrap(lambda app, p, ctx: _desk.restart(app, p, ctx)),
    }


def start(app, run=True):
    _desk.cfg = app.cfg
    if run and not _desk.thread:
        _desk.started = True
        _desk.thread = threading.Thread(target=_desk._loop, daemon=True, name="services-check")
        _desk.thread.start()

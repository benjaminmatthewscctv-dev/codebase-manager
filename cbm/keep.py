"""Keeping the manager running.

`cbm.py keep run` is what the startup task "Codebase Manager" starts when the owner logs on: it starts the manager
(`cbm.py serve`) with no window, writes what it prints to data/logs/serve.log, and starts it again whenever it
stops, waiting longer after each quick failure. If the port is already taken (the manager was started by hand), it
waits its turn instead of fighting over it.

    cbm.py keep status      is it running, since when, and the last lines it printed
    cbm.py keep restart     restart the manager, for instance after its code changed
    cbm.py keep run         the supervisor itself (the startup task runs this)

Standard library only.
"""
import json
import os
import socket
import subprocess
import sys
import time

from . import config

TASK = "Codebase Manager"
MAX_LOG = 2_000_000


def _logs():
    d = config.DATA / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _state_file():
    return config.DATA / "keep.json"


def _read_state():
    try:
        return json.loads(_state_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write_state(**kw):
    tmp = str(_state_file()) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(kw, f)
    os.replace(tmp, _state_file())


def _port_busy(port):
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def _alive(pid):
    if not pid:
        return False
    if sys.platform != "win32":
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    out = subprocess.run(["tasklist", "/FI", f"PID eq {int(pid)}", "/FO", "CSV", "/NH"], capture_output=True, text=True,
                         creationflags=0x08000000).stdout
    return f'"{int(pid)}"' in out


def _note(text):
    with open(_logs() / "keep.log", "a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {text}\n")


def _roll(path):
    try:
        if path.stat().st_size > MAX_LOG:
            os.replace(path, path.with_suffix(".old.log"))
    except OSError:
        pass


def run(cfg):
    port = int(os.environ.get("PORT") or cfg.get("port", 8765))
    exe = sys.executable
    if os.path.basename(exe).lower() == "pythonw.exe":       # the server prints; give it the console build
        exe = os.path.join(os.path.dirname(exe), "python.exe")
    script = str(config.TOOL_DIR / "cbm.py")
    wait, told = 2.0, False
    _note(f"supervisor started (pid {os.getpid()})")
    while True:
        if _port_busy(port):
            if not told:
                _note(f"port {port} is in use by another manager; waiting for it to stop")
                told = True
            _write_state(supervisor=os.getpid(), server=None, since=None, waiting=True)
            time.sleep(10)
            continue
        told = False
        log = _logs() / "serve.log"
        _roll(log)
        started = time.time()
        with open(log, "a", encoding="utf-8") as out:
            out.write(f"\n==== started {time.strftime('%Y-%m-%d %H:%M:%S')} ====\n")
            out.flush()
            proc = subprocess.Popen([exe, "-u", script, "serve"], cwd=str(config.TOOL_DIR), stdout=out,
                                    stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                    creationflags=0x08000000 if sys.platform == "win32" else 0)
            _write_state(supervisor=os.getpid(), server=proc.pid, since=started, waiting=False)
            _note(f"manager started (pid {proc.pid})")
            code = proc.wait()
        ran = time.time() - started
        _note(f"manager stopped after {ran:.0f} s with exit code {code}")
        wait = 2.0 if ran > 120 else min(wait * 2, 60.0)       # quick failures back off; a long run starts fresh
        time.sleep(wait)


def status(cfg):
    st, port = _read_state(), int(cfg.get("port", 8765))
    sup, srv = _alive(st.get("supervisor")), _alive(st.get("server"))
    up = _port_busy(port)
    return {"supervised": sup, "server_pid": st.get("server") if srv else None, "since": st.get("since") if srv else None,
            "answering": up, "port": port, "waiting": bool(st.get("waiting")) and sup}


def _busy(port):
    """How many dispatcher tasks a restart would cut off (running or being planned); 0 when it cannot be asked."""
    try:
        import urllib.request
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"http://127.0.0.1:{port}/api/state", timeout=5) as r:
            tasks = (json.loads(r.read().decode("utf-8", "replace")).get("dispatch") or {}).get("tasks") or []
        return sum(1 for t in tasks if t.get("state") in ("planning", "queued", "running"))
    except (OSError, ValueError):
        return 0


def restart(cfg, force=False):
    """Stop the manager the supervisor started; the supervisor starts it again. -> seconds until it answered"""
    st = _read_state()
    busy = _busy(int(cfg.get("port", 8765)))
    if busy and not force:
        raise RuntimeError(f"{busy} dispatcher task(s) are in progress and a restart would cut them off. Wait for "
                           f"them, or restart anyway with: cbm.py keep restart --force")
    if not _alive(st.get("supervisor")):
        raise RuntimeError(f"the manager is not being kept running here: the startup task '{TASK}' is not active. "
                           f"Start it with: Start-ScheduledTask -TaskName '{TASK}'")
    pid, port = st.get("server"), int(cfg.get("port", 8765))
    if _alive(pid):
        subprocess.run(["taskkill", "/PID", str(int(pid)), "/T", "/F"], capture_output=True,
                       creationflags=0x08000000)
    t0 = time.time()
    time.sleep(1.0)
    while time.time() - t0 < 90:
        now = _read_state()
        if now.get("server") != pid and _alive(now.get("server")) and _port_busy(port):
            return time.time() - t0
        time.sleep(0.5)
    raise RuntimeError("the manager did not come back within 90 s; see data/logs/serve.log")


def _tail(path, n=12):
    try:
        return path.read_text(encoding="utf-8", errors="replace").splitlines()[-n:]
    except OSError:
        return []


def _cmd_keep(a, cfg):
    if a.action == "run":
        return run(cfg)
    if a.action == "restart":
        print(f"The manager is back and answering after {restart(cfg, a.force):.0f} s.")
        return
    s = status(cfg)
    if s["answering"] and s["server_pid"]:
        print(f"Running (pid {s['server_pid']}) since {time.strftime('%Y-%m-%d %H:%M', time.localtime(s['since']))}, "
              f"kept running by the startup task '{TASK}'.")
    elif s["answering"]:
        print(f"A manager is answering on port {s['port']}, but it was started by hand"
              + (": the startup task is waiting for it to stop." if s["waiting"] else
                 f" and the startup task '{TASK}' is not active."))
    elif s["supervised"]:
        print("The startup task is active but the manager is not answering yet (starting, or failing: see below).")
    else:
        print(f"Not running. Start it with: Start-ScheduledTask -TaskName '{TASK}'")
    for line in _tail(_logs() / "serve.log", a.lines):
        print("  | " + line)


def add_cli(subparsers):
    p = subparsers.add_parser("keep", help="keep the manager running: status, restart, or the supervisor itself")
    p.add_argument("action", nargs="?", default="status", choices=["status", "restart", "run"])
    p.add_argument("--lines", type=int, default=12)
    p.add_argument("--force", action="store_true", help="restart even while dispatcher tasks are in progress")
    return {"keep": _cmd_keep}

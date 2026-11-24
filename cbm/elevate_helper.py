"""The elevation helper: runs one command with administrator rights when, and only when, that exact command carries
the signature of a fingerprint key enrolled at this PC.

It is installed by D:\\_migration\\RUN-8-INSTALL-DISPATCH-ELEVATION.cmd into a folder only administrators can write
(C:\\ProgramData\\CbmElevate) and started elevated at logon. From there:

    pythonw -I helper.py serve                 listen on 127.0.0.1:8767
    python  -I helper.py enrol <pending.json>  add a phone's key (run elevated, at the PC)
    python  -I helper.py keys | revoke <code>

What it trusts: nothing that reaches it. Any program on this PC can connect, and the manager that forwards requests
runs without administrator rights and could be imitated, so a request is a signed text and nothing else counts:

- the text names this PC, a command, a time limit and an expiry at most 15 minutes ahead;
- the signature over that text verifies against an enrolled key (the phone signs only after a fingerprint);
- each request id is accepted once.

The helper reads its keys, its record of used requests and its own code from the folder it runs in, never from an
environment variable or an argument a caller could set. Standard library only, plus p256.py beside it.
"""
import ctypes
import hashlib
import json
import os
import socket
import socketserver
import subprocess
import sys
import threading
import time
from pathlib import Path

HOME = Path(__file__).resolve().parent
sys.path.insert(0, str(HOME))
import p256  # noqa: E402

VERSION = 1
PORT = 8767
MAX_LINE = 65536
MAX_AHEAD_S = 900
MAX_TIMEOUT_S = 3600
MAX_OUTPUT = 200_000
MAX_KEYS = 4
_run_lock = threading.Lock()
_used_lock = threading.Lock()


def elevated():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _read(name, default):
    try:
        return json.loads((HOME / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(name, data):
    tmp = HOME / (name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(tmp, HOME / name)


def keys():
    return [k for k in _read("keys.json", []) if isinstance(k, dict) and k.get("spki")]


def _log(**entry):
    try:
        with open(HOME / "log.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"t": time.time(), "iso": time.strftime("%Y-%m-%dT%H:%M:%S"), **entry}) + "\n")
    except OSError:
        pass


def check(signed, signature):
    """-> (request dict, key) when the signed text is acceptable, else (None, reason)."""
    if not isinstance(signed, str) or not isinstance(signature, str) or len(signed) > 16384:
        return None, "the request is not a signed text"
    try:
        req = json.loads(signed)
    except ValueError:
        return None, "the signed text is not JSON"
    if not isinstance(req, dict) or req.get("v") != VERSION:
        return None, "the request is of an unknown kind"
    # Only the one canonical spelling is accepted, so the text cannot mean one thing to the phone that showed it
    # and another here (a repeated key, for instance, of which a reader may take the first or the last).
    if json.dumps(req, sort_keys=True, separators=(",", ":"), ensure_ascii=False) != signed:
        return None, "the signed text is not in its canonical form"
    rid, command, exp = req.get("id"), req.get("command"), req.get("exp")
    if not (isinstance(rid, str) and 4 <= len(rid) <= 40 and rid.replace("-", "").isalnum()):
        return None, "the request has no usable id"
    if not isinstance(command, str) or not command.strip() or len(command) > 8000 or "\0" in command:
        return None, "the request has no usable command"
    if str(req.get("host", "")).lower() != socket.gethostname().lower():
        return None, "the request was signed for a different PC"
    now = time.time()
    if not isinstance(exp, (int, float)) or isinstance(exp, bool) or exp < now:
        return None, "the request has expired"
    if exp > now + MAX_AHEAD_S:
        return None, "the request's expiry is too far ahead"
    timeout = req.get("timeout", 600)
    if not isinstance(timeout, int) or isinstance(timeout, bool) or not 1 <= timeout <= MAX_TIMEOUT_S:
        return None, "the request's time limit is not valid"
    if not isinstance(req.get("cwd", ""), str):
        return None, "the request's folder is not valid"
    key = next((k for k in keys() if p256.verify(k["spki"], signed.encode("utf-8"), signature)), None)
    if not key:
        return None, "the signature is not from a fingerprint key enrolled at this PC"
    with _used_lock:
        now = time.time()
        used = {k: v for k, v in _read("used.json", {}).items() if isinstance(v, (int, float)) and v > now - 60}
        if rid in used:
            return None, "this request was already used"
        used[rid] = exp
        _write("used.json", used)
    return req, key


def run(req):
    """Run the approved command in PowerShell with this process's rights. -> {"exit", "output", "seconds"}"""
    work = HOME / "run"
    work.mkdir(exist_ok=True)
    script = work / f"{req['id']}.ps1"
    script.write_text("$ProgressPreference='SilentlyContinue'; try { [Console]::OutputEncoding = New-Object "
                      "System.Text.UTF8Encoding $false; $OutputEncoding = [Console]::OutputEncoding } catch {}\n"
                      + req["command"] + "\nif ($LASTEXITCODE -is [int]) { exit $LASTEXITCODE }\n",
                      encoding="utf-8-sig")
    cwd = req.get("cwd") or ""
    cwd = cwd if cwd and os.path.isdir(cwd) else str(HOME)
    root = os.environ.get("SystemRoot") or r"C:\Windows"
    shell = os.path.join(root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    t0 = time.time()
    try:
        p = subprocess.run([shell, "-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                            str(script)], cwd=cwd, capture_output=True, timeout=req.get("timeout", 600),
                           stdin=subprocess.DEVNULL, creationflags=0x08000000)
        out = (p.stdout + p.stderr).decode("utf-8", "replace")
        code = p.returncode
    except subprocess.TimeoutExpired as e:
        out = ((e.stdout or b"") + (e.stderr or b"")).decode("utf-8", "replace") + \
              f"\nStopped: the command ran past its {req.get('timeout', 600)} s limit."
        code = 124
    except OSError as e:
        out, code = f"The command could not be started: {e}", 126
    finally:
        try:
            script.unlink()
        except OSError:
            pass
    if len(out) > MAX_OUTPUT:
        out = out[:MAX_OUTPUT // 2] + "\n... (cut) ...\n" + out[-MAX_OUTPUT // 2:]
    return {"exit": code, "output": out, "seconds": round(time.time() - t0, 1)}


def handle(msg):
    op = msg.get("op") if isinstance(msg, dict) else None
    if op == "ping":
        return {"ok": True, "version": VERSION, "elevated": elevated(), "host": socket.gethostname(),
                "keys": [{"name": k.get("name"), "code": k.get("code"), "spki": k["spki"], "added": k.get("added")}
                         for k in keys()]}
    if op == "run":
        req, key = check(msg.get("signed"), msg.get("signature"))
        if req is None:
            _log(event="refused", reason=key, signed_sha256=hashlib.sha256(
                str(msg.get("signed")).encode("utf-8", "replace")).hexdigest())
            return {"ok": False, "refused": key}
        _log(event="started", id=req["id"], key=key.get("code"), command=req["command"], cwd=req.get("cwd"),
             elevated=elevated())
        with _run_lock:                 # one admin command at a time
            res = run(req)
        _log(event="finished", id=req["id"], exit=res["exit"], seconds=res["seconds"],
             output_sha256=hashlib.sha256(res["output"].encode("utf-8", "replace")).hexdigest())
        return {"ok": True, "id": req["id"], "key": key.get("code"), "elevated": elevated(), **res}
    return {"ok": False, "refused": "unknown request"}


class _Handler(socketserver.StreamRequestHandler):
    def handle(self):
        try:
            self.connection.settimeout(20)
            line = self.rfile.readline(MAX_LINE + 1)
            if not line or len(line) > MAX_LINE:
                return
            self.connection.settimeout(None)
            try:
                out = handle(json.loads(line.decode("utf-8")))
            except ValueError:
                out = {"ok": False, "refused": "not JSON"}
            self.wfile.write((json.dumps(out) + "\n").encode("utf-8"))
        except OSError:
            pass


class _Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = False


def serve(port):
    _log(event="serving", port=port, elevated=elevated(), keys=len(keys()))
    with _Server(("127.0.0.1", port), _Handler) as srv:
        srv.serve_forever()


def enrol(pending_path):
    """Add a phone's key. Run elevated at the PC: the person at the keyboard confirms the key by typing the number
    the phone shows, so a key swapped in by another program is not enrolled by mistake."""
    try:
        pend = json.loads(Path(pending_path).read_text(encoding="utf-8"))
        spki, name = pend["spki"], str(pend.get("name") or "phone")[:40]
        code = p256.code(spki)
    except (OSError, ValueError, KeyError) as e:
        sys.exit(f"No usable key is waiting to be enrolled ({e.__class__.__name__}). In the Dispatch app, open "
                 f"Fingerprint key and choose Set up first.")
    if not elevated():
        sys.exit("Enrolling a key needs administrator rights: run RUN-9-ENROL-FINGERPRINT-KEY.cmd.")
    current = keys()
    if any(k["spki"] == spki for k in current):
        print(f"The key {code} of '{name}' is already enrolled.")
        return
    if len(current) >= MAX_KEYS:
        sys.exit(f"{MAX_KEYS} keys are enrolled already; revoke one first (helper.py revoke <code>).")
    print(f"\nA fingerprint key from '{name}' is waiting to be enrolled.")
    print("The Dispatch app shows a 16-digit number for this key on its Fingerprint key screen.")
    typed = input("Type that number here to enrol the key (or just Enter to cancel): ")
    if "".join(c for c in typed if c.isdigit()) != code.replace("-", ""):
        sys.exit("That is not this key's number. Nothing was enrolled.")
    current.append({"name": name, "code": code, "spki": spki, "added": time.time()})
    _write("keys.json", current)
    _log(event="enrolled", name=name, code=code)
    print(f"Enrolled. Admin commands approved with this phone's fingerprint (key {code}) will now run on this PC.")


def main():
    args = sys.argv[1:]
    cmd = args[0] if args else "serve"
    if cmd == "serve":
        serve(int(args[args.index("--port") + 1]) if "--port" in args else PORT)
    elif cmd == "enrol" and len(args) > 1:
        enrol(args[1])
    elif cmd == "keys":
        for k in keys():
            print(f"{k.get('code')}  {k.get('name')}  added {time.strftime('%Y-%m-%d %H:%M', time.localtime(k.get('added') or 0))}")
        print(f"{len(keys())} key(s) in {HOME}")
    elif cmd == "revoke" and len(args) > 1:
        if not elevated():
            sys.exit("Revoking a key needs administrator rights.")
        kept = [k for k in keys() if k.get("code") != args[1]]
        _write("keys.json", kept)
        _log(event="revoked", code=args[1])
        print(f"{len(kept)} key(s) remain.")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()

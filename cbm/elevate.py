"""Admin commands, approved by fingerprint on the owner's phone.

Windows asks for consent to an administrator-level change on a screen no program can reach, which is why such a
change could only be approved by someone sitting at the PC. This replaces that click for commands the Dispatcher
runs: the command is shown on the phone, the phone signs it with a key that works only after a fingerprint, and
the elevation helper (elevate_helper.py, installed once with administrator rights) runs exactly the signed command.

The manager is only the messenger. It writes the request, shows it to the phone, and carries the signed text to the
helper; it holds no key and cannot approve anything, and neither can an agent, the control level or a voice. A
request is good for five minutes and for one use.

    request -> waiting -> (signature) -> running -> done | failed
                       -> denied | expired

Standard library only.
"""
import base64
import json
import os
import re
import secrets
import socket
import sys
import threading
import time
import urllib.error
import urllib.request

from . import audit, config, p256
from .workroom import Refused

# elevate_require_admin is switched off only by tests, which run a helper that has no administrator rights.
DEFAULTS = {"elevate_port": 8767, "elevate_ttl_s": 300, "elevate_timeout_s": 600, "elevate_require_admin": True}
LIVE = ("waiting", "running")
MAX_WAITING = 6
MAX_COMMAND = 8000
MAX_KEPT = 200
INSTALL = config.script_path("RUN-8-INSTALL-DISPATCH-ELEVATION.cmd")
ENROL = config.script_path("RUN-9-ENROL-FINGERPRINT-KEY.cmd")


def opt(cfg, key):
    return (cfg.get("dispatch") or {}).get(key, DEFAULTS[key])


def _dir():
    d = config.DATA / "elevate"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _write(path, data):
    tmp = str(path) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)


def _read(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def helper_call(cfg, msg, timeout=6.0):
    """One question to the elevation helper. -> its answer, or None when it is not running."""
    try:
        with socket.create_connection(("127.0.0.1", int(opt(cfg, "elevate_port"))), timeout=min(timeout, 3.0)) as s:
            s.settimeout(timeout)
            s.sendall((json.dumps(msg) + "\n").encode("utf-8"))
            buf = b""
            while not buf.endswith(b"\n"):
                chunk = s.recv(65536)
                if not chunk:
                    break
                buf += chunk
        out = json.loads(buf.decode("utf-8"))
        return out if isinstance(out, dict) else None
    except (OSError, ValueError):
        return None


class Elevation:
    def __init__(self, cfg):
        self.cfg = cfg
        self.lock = threading.RLock()
        self.changed = threading.Condition(self.lock)
        self.requests = {}
        self.listeners = []         # fn(request, event): event is approved | done | failed | denied | expired
        # Requests that are a grant, not a command (desktop.py): kind -> {"keys": fn() -> the enrolled keys, read
        # from where only administrators can write, "what": its name}. Nothing of a grant goes to the helper.
        self.kinds = {}
        self._ping = (0.0, None)
        for name in sorted(os.listdir(_dir() / "requests")) if (_dir() / "requests").is_dir() else []:
            r = _read(_dir() / "requests" / name)
            if isinstance(r, dict) and r.get("id"):
                if r.get("state") in LIVE:          # the manager restarted: nothing is waiting on it any more
                    r["state"], r["error"] = "expired", "the manager restarted while this was waiting"
                self.requests[r["id"]] = r
        threading.Thread(target=self._sweep, daemon=True, name="elevate-sweep").start()

    # ---- the helper
    def helper(self, fresh=False):
        """What the helper says about itself: {"up", "elevated", "keys": [{"name", "code", "added"}]}"""
        at, val = self._ping
        if fresh or time.time() - at > 5:
            got = helper_call(self.cfg, {"op": "ping"}, timeout=3.0)
            val = {"up": bool(got and got.get("ok")), "elevated": bool(got and got.get("elevated")),
                   "keys": [k for k in (got or {}).get("keys") or [] if isinstance(k, dict) and k.get("spki")]}
            self._ping = (time.time(), val)
        return val

    def ready(self):
        """-> (True, "") when an admin command can be approved right now, else (False, what is missing)."""
        h = self.helper()
        if not h["up"]:
            return False, f"the elevation helper is not running on this PC (it is installed with {INSTALL})"
        if not h["elevated"] and opt(self.cfg, "elevate_require_admin"):
            return False, "the elevation helper is running without administrator rights"
        if not h["keys"]:
            return False, ("no fingerprint key is enrolled yet: set one up in the Dispatch app under Fingerprint "
                           f"key, then run {ENROL} at the PC")
        return True, ""

    # ---- a phone's key, waiting to be enrolled at the PC
    def enrol(self, spki, actor):
        try:
            code = p256.code(spki)
        except p256.BadKey as e:
            raise Refused(f"that is not a usable fingerprint key ({e})")
        name = actor.split(":", 1)[1] if actor.startswith("device:") else "this PC's browser"
        _write(_dir() / "pending_key.json", {"name": name, "spki": spki, "code": code, "at": time.time(),
                                             "from": actor})
        audit.log("elevate.key_offered", None, actor, name=name, code=code)
        enrolled = any(k["spki"] == spki for k in self.helper(fresh=True)["keys"])
        return {"code": code, "enrolled": enrolled, "run": ENROL}

    def pending_key(self):
        p = _read(_dir() / "pending_key.json")
        if not isinstance(p, dict) or not p.get("spki"):
            return None
        if any(k["spki"] == p["spki"] for k in self.helper()["keys"]):
            return None
        return {"name": p.get("name"), "code": p.get("code"), "at": p.get("at")}

    # ---- requests
    def _save(self, r):
        (_dir() / "requests").mkdir(exist_ok=True)
        _write(_dir() / "requests" / f"{r['id']}.json", r)

    def _set(self, r, state, event=None, **fields):
        with self.changed:
            r["state"] = state
            r.update(fields)
            r["updated"] = time.time()
            self.changed.notify_all()
        self._save(r)
        if event:
            for fn in list(self.listeners):
                try:
                    fn(dict(r), event)
                except Exception as e:
                    print(f"elevate: a listener failed on {event}: {e.__class__.__name__}: {e}")

    def request(self, command, cwd="", reason="", task=None, actor="local", timeout=None, kind=None):
        """Ask for one command to be run with administrator rights. Nothing runs until the phone signs it.
        kind: the request is a grant of that kind instead (self.kinds). Its `command` is the text the owner reads
        and signs: one line that starts with "#", which would run nothing even if it reached the helper."""
        command = str(command or "").strip()
        if not command:
            raise Refused("there is no command to run")
        if len(command) > MAX_COMMAND or "\0" in command:
            raise Refused(f"the command is too long (the limit is {MAX_COMMAND} characters)")
        if kind is not None:
            if kind not in self.kinds:
                raise Refused("that kind of approval is not known here")
            if not command.startswith("# ") or re.search(r"[\r\n]", command):
                raise Refused("a grant is described in one line that starts with '# '")
        ok, why = self.ready()
        if not ok:
            raise Refused("an admin command cannot be approved right now: " + why, 409)
        try:
            timeout = max(1, min(3600, int(timeout or opt(self.cfg, "elevate_timeout_s"))))
        except (TypeError, ValueError):
            raise Refused("the time limit is not a number")
        with self.lock:
            if sum(1 for r in self.requests.values() if r["state"] == "waiting") >= MAX_WAITING:
                raise Refused("too many admin requests are waiting for a fingerprint already", 429)
            rid = "a-" + secrets.token_hex(4)
            now = time.time()
            body = {"v": 1, "id": rid, "nonce": secrets.token_hex(16), "exp": int(now + int(opt(self.cfg, "elevate_ttl_s"))),
                    "host": socket.gethostname(), "command": command, "cwd": str(cwd or ""), "timeout": timeout,
                    "reason": str(reason or "")[:400], "task": task, "asked_by": actor}
            # The phone shows what is in this text and signs this text: one string, byte for byte.
            signed = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
            r = {**body, "signed": signed, "state": "waiting", "created": now, "updated": now, "result": None,
                 "key": None, "approved_by": None, "error": None, "kind": kind}
            self.requests[rid] = r
            for old in sorted(self.requests.values(), key=lambda x: x["created"])[:-MAX_KEPT]:
                if old["state"] not in LIVE:
                    self.requests.pop(old["id"], None)
        self._save(r)
        audit.log("elevate.requested", task, actor, request=rid, command=command, cwd=body["cwd"],
                  reason=body["reason"], expires=body["exp"])
        with self.changed:
            self.changed.notify_all()
        return dict(r)

    def get(self, rid):
        with self.lock:
            r = self.requests.get(str(rid or ""))
        if not r:
            raise Refused("unknown admin request", 404)
        return r

    def view(self, rid, wait=0, seen=None):
        """A request; with wait, holds on up to that many seconds for its state to move on from `seen`."""
        r = self.get(rid)
        deadline = time.time() + max(0.0, min(float(wait or 0), 25.0))
        with self.changed:
            while seen and r["state"] == seen and time.time() < deadline:
                self.changed.wait(deadline - time.time())
            return dict(r)

    def summaries(self):
        with self.lock:
            rows = sorted(self.requests.values(), key=lambda x: -x["created"])[:30]
            return [{k: r.get(k) for k in ("id", "state", "command", "cwd", "reason", "task", "asked_by", "created",
                                           "exp", "key", "approved_by", "error", "kind")}
                    | {"exit": (r.get("result") or {}).get("exit")} for r in rows]

    def approve(self, rid, signature, actor):
        """Take the phone's signature for a waiting request and hand both to the helper."""
        r = self.get(rid)
        with self.lock:
            if r["state"] != "waiting":
                raise Refused(f"this admin request is not waiting (it is {r['state']})", 409)
            if time.time() > r["exp"]:
                raise Refused("this admin request has expired; ask again", 410)
            grant = r.get("kind")
            if grant is not None and grant not in self.kinds:
                raise Refused("that kind of approval is not known here any more; ask again", 409)
            # A command: checked here for a prompt answer; the helper checks again, and its check is the one that
            # counts. A grant: this is the only check, so its keys come from where only administrators can write.
            keys = self.kinds[grant]["keys"]() if grant is not None else self.helper(fresh=True)["keys"]
            key = next((k for k in keys
                        if p256.verify(k["spki"], r["signed"].encode("utf-8"), str(signature or ""))), None)
            if not key:
                audit.log("elevate.refused", r.get("task"), actor, request=rid,
                          reason="signature not from an enrolled key")
                raise Refused("that signature is not from a fingerprint key enrolled at this PC", 403)
            r["state"] = "running"
        audit.log("elevate.approved", r.get("task"), actor, request=rid, key=key.get("code"), key_name=key.get("name"),
                  command=r["command"])
        if grant is not None:       # nothing to run: the grant is the signature itself
            audit.log("elevate.granted", r.get("task"), actor, request=rid, kind=grant, key=key.get("code"))
            self._set(r, "done", "done", key=key.get("code"), approved_by=actor,
                      result={"exit": 0, "output": "", "seconds": 0, "elevated": False, "granted": grant})
            return dict(r)
        self._set(r, "running", "approved", key=key.get("code"), approved_by=actor)
        threading.Thread(target=self._run, args=(r, str(signature)), daemon=True, name="elevate-run").start()
        return dict(r)

    def _run(self, r, signature):
        got = helper_call(self.cfg, {"op": "run", "signed": r["signed"], "signature": signature},
                          timeout=r["timeout"] + 90)
        if not got:
            err = "the elevation helper did not answer"
        elif not got.get("ok"):
            err = "the elevation helper refused it: " + str(got.get("refused"))
        else:
            err = None
        if err:
            audit.log("elevate.finished", r.get("task"), "helper", request=r["id"], state="failed", error=err)
            return self._set(r, "failed", "failed", error=err)
        res = {"exit": got.get("exit"), "output": str(got.get("output") or ""), "seconds": got.get("seconds"),
               "elevated": bool(got.get("elevated"))}
        ok = res["exit"] == 0
        audit.log("elevate.finished", r.get("task"), "helper", request=r["id"], state="done" if ok else "failed",
                  exit=res["exit"], seconds=res["seconds"], elevated=res["elevated"], output_chars=len(res["output"]))
        self._set(r, "done" if ok else "failed", "done" if ok else "failed", result=res,
                  error=None if ok else f"the command ended with exit code {res['exit']}")

    def deny(self, rid, actor):
        r = self.get(rid)
        with self.lock:
            if r["state"] != "waiting":
                raise Refused(f"this admin request is not waiting (it is {r['state']})", 409)
            r["state"] = "denied"
        audit.log("elevate.denied", r.get("task"), actor, request=rid)
        self._set(r, "denied", "denied", error=f"not allowed by {actor}")
        return dict(r)

    def _sweep(self):
        while True:
            time.sleep(3)
            with self.lock:
                late = [r for r in self.requests.values() if r["state"] == "waiting" and time.time() > r["exp"]]
                for r in late:
                    r["state"] = "expired"
            for r in late:
                audit.log("elevate.expired", r.get("task"), "manager", request=r["id"])
                self._set(r, "expired", "expired", error="nobody approved it within the time allowed")

    def state(self):
        h = self.helper()
        with self.lock:
            waiting = [r["id"] for r in sorted(self.requests.values(), key=lambda x: x["created"])
                       if r["state"] == "waiting"]
        ok, why = self.ready()
        return {"helper": h["up"], "elevated": h["elevated"], "ready": ok, "why": why,
                "keys": [{"name": k.get("name"), "code": k.get("code"), "added": k.get("added")} for k in h["keys"]],
                "pending_key": self.pending_key(), "waiting": waiting, "install": INSTALL, "enrol": ENROL}


_inst = None
_inst_lock = threading.Lock()


def get(cfg):
    global _inst
    with _inst_lock:
        if _inst is None:
            _inst = Elevation(cfg)
        return _inst


# ---------------------------------------------------------------- HTTP
def _wrap(fn):
    def handler(app, p, ctx):
        try:
            return fn(get(app.cfg), p, ctx)
        except Refused as e:
            return e.status, {"error": str(e)}
    return handler


def routes(app):
    def request(e, p, ctx):
        if ctx["remote"]:
            raise Refused("an admin command is asked for on the PC and approved on the phone, not the other way "
                          "round", 403)
        return e.request(p.get("command"), p.get("cwd"), p.get("reason"), None, ctx["actor"], p.get("timeout"))

    def full(e, p, ctx):
        return {**e.state(), "requests": e.summaries()}

    return {("GET", "/api/elevate/state"): _wrap(full),
            ("GET", "/api/elevate/request"): _wrap(lambda e, p, ctx: e.view(p.get("id"), p.get("wait") or 0,
                                                                            p.get("seen"))),
            ("POST", "/api/elevate/request"): _wrap(request),
            ("POST", "/api/elevate/approve"): _wrap(lambda e, p, ctx: e.approve(p.get("id"), p.get("signature"),
                                                                              ctx["actor"])),
            ("POST", "/api/elevate/deny"): _wrap(lambda e, p, ctx: e.deny(p.get("id"), ctx["actor"])),
            ("POST", "/api/elevate/enrol"): _wrap(lambda e, p, ctx: e.enrol(p.get("spki"), ctx["actor"]))}


def state(app):
    s = get(app.cfg).state()
    return {"ready": s["ready"], "helper": s["helper"], "keys": len(s["keys"]), "waiting": s["waiting"],
            "pending_key": bool(s["pending_key"])}


# ---------------------------------------------------------------- command line
def _api(cfg, path, body=None, timeout=40):
    port = os.environ.get("PORT") or cfg.get("port", 8765)
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}",
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", "X-CBM": "1"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        try:
            raise Refused(json.loads(e.read().decode("utf-8", "replace")).get("error", str(e)), e.code)
        except ValueError:
            raise Refused(str(e), e.code)


def _cmd_admin(a, cfg):
    try:
        if a.action == "status":
            s = _api(cfg, "/api/elevate/state")
            print("Ready: admin commands can be approved by fingerprint." if s["ready"] else "Not ready: " + s["why"])
            for k in s["keys"]:
                print(f"  key {k['code']}  {k['name']}")
            if s["pending_key"]:
                print(f"  a key from '{s['pending_key']['name']}' is waiting to be enrolled: run {s['enrol']}")
            for r in s["requests"][:10]:
                print(f"  {r['id']}  {r['state']:<8} {r['command'][:90]}")
            return
        if a.b64:
            try:
                command = base64.b64decode(a.b64, validate=True).decode("utf-8").strip()
            except ValueError:
                sys.exit("Not run: --b64 is not valid base64 UTF-8")
        else:
            command = " ".join(a.command).strip()
        if not command:
            sys.exit("give the command after --, for example: cbm.py admin run --reason \"why\" -- Restart-Service Spooler")
        r = _api(cfg, "/api/elevate/request", {"command": command, "cwd": os.getcwd(), "reason": a.reason,
                                               "timeout": a.timeout})
        print(f"Waiting for the owner's fingerprint on their phone (request {r['id']}, good for "
              f"{int(r['exp'] - time.time())} s)...", file=sys.stderr, flush=True)
        while r["state"] in LIVE:
            r = _api(cfg, f"/api/elevate/request?id={r['id']}&wait=20&seen={r['state']}")
    except Refused as e:
        sys.exit(f"Not run: {e}")
    except OSError:
        sys.exit("Not run: the Codebase Manager is not running on this PC.")
    res = r.get("result") or {}
    if res.get("output"):
        sys.stdout.write(res["output"] if res["output"].endswith("\n") else res["output"] + "\n")
    if r["state"] != "done":
        print(f"Not completed ({r['state']}): {r.get('error')}", file=sys.stderr)
        sys.exit(res["exit"] if isinstance(res.get("exit"), int) and 0 < res["exit"] < 256 else 3)


def add_cli(subparsers):
    p = subparsers.add_parser("admin", help="run one command with administrator rights, approved by fingerprint on "
                                            "the owner's phone")
    p.add_argument("action", choices=["status", "run"])
    p.add_argument("--reason", default="", help="why it is needed: shown on the phone")
    p.add_argument("--timeout", type=int, default=0, help="seconds the command may run")
    p.add_argument("--b64", default="", help="the PowerShell command as base64 UTF-8")
    p.add_argument("command", nargs="*", help="after --: the PowerShell command")
    return {"admin": _cmd_admin}

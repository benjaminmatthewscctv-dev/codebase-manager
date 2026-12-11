"""The Dispatcher's workroom.

Agents never change the owner's files. A job that needs a change gets a room: a folder of its own under the workroom
root that holds a copy of the project (the mirror). The agent reads anything on the PC, writes only inside its room,
and runs commands only through the seal (sealed.py). What it changed is worked out against a manifest taken when the
copy was made, and goes back over the original only when the owner approves an "overwrite": the manager then copies
the changed files itself, after backing up every file it replaces.

Layout:
  <root>/<name>-<id>/            the room, labelled so that sealed commands may write here and nowhere else
      <name>/                    the copy the agent works in
      .room/tmp, .room/cache     where sealed commands keep temporary files and caches
  data/workroom/<id>/            the manager's own record, out of reach of sealed commands:
      room.json, manifest.json, guard.json, backups/<time>/...

Standard library only.
"""
import base64
import contextlib
import difflib
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from . import config, sealed

ROOM_RE = re.compile(r"^r-[0-9a-f]{6}$")
DEFAULTS = {"workroom_root": "", "workroom_max_mb": 4096, "workroom_max_files": 60000, "workroom_file_mb": 64,
            "workroom_memory_mb": 8192, "workroom_processes": 128, "workroom_command_s": 3600}
# Tool-owned folders that are never copied into a room and never counted as a change made in one.
DOT_SKIP = {".git", ".pio", ".venv", ".cache", ".gradle", ".idea", ".vs", ".mypy_cache", ".pytest_cache", ".tox",
            ".next", ".nuxt", ".dart_tool", ".svn", ".hg", ".ruff_cache", ".turbo", ".parcel-cache", ".expo", ".room"}
KINDS = ("added", "modified", "deleted")
MAX_LISTED = 400            # changed files listed per kind in a reply
MAX_DIFF_BYTES = 400_000
MAX_DIFF_LINES = 1500
CBM = str(config.TOOL_DIR / "cbm.py")
GUARD = str(Path(__file__).resolve().parent / "guard.py")
# File names that say they hold credentials: closed to every confined agent (guard.py, localagent.py).
SECRET_NAMES = config.SENSITIVE_FILE_RE.pattern + r"|^\.env(\..*)?$|\.pem$|^id_(rsa|ed25519)"
_ENV_DROP = re.compile(r"key|token|secret|passw|credential|^claude|^anthropic|^gemini|^google_api|^openai", re.I)


class Refused(Exception):
    """A request the manager will not carry out; `status` is the HTTP status to answer with."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def opt(cfg, key):
    return (cfg.get("dispatch") or {}).get(key, DEFAULTS[key])


def root(cfg):
    """The folder that holds every room: configured workroom_root (relative paths resolve under TOOL_DIR),
    else <drive of the first workspace root>/Dispatch-Workroom."""
    r = opt(cfg, "workroom_root")
    if r:
        return config.resolve_path(r)
    drive = os.path.splitdrive(os.path.abspath(cfg["roots"][0]))[0]
    return Path(os.path.abspath(os.path.join(drive + os.sep, "Dispatch-Workroom")))


def skip_dir(name, extra=()):
    return name in DOT_SKIP or name in config.IGNORE_DIRS or name in extra or bool(config.IGNORE_DIR_RE.search(name))


def _link(entry):
    """Symbolic links and junctions are never followed: a room must not reach outside itself through one."""
    try:
        return entry.is_symlink() or bool(getattr(entry, "is_junction", lambda: False)())
    except OSError:
        return True


def _walk(base, extra=()):
    """Every file under base that counts: -> (relative path with forward slashes, DirEntry)."""
    stack = [("", str(base))]
    while stack:
        rel, path = stack.pop()
        try:
            entries = sorted(os.scandir(path), key=lambda e: e.name)
        except OSError:
            continue
        for e in entries:
            r = f"{rel}/{e.name}" if rel else e.name
            if _link(e):
                continue
            try:
                if e.is_dir(follow_symlinks=False):
                    if not skip_dir(e.name, extra):
                        stack.append((r, e.path))
                elif e.is_file(follow_symlinks=False):
                    yield r, e
            except OSError:
                continue


def _sha_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _copy(src, dst):
    """Copy one file, keeping its modified time. -> sha256 of what was copied"""
    h = hashlib.sha256()
    with open(src, "rb") as a, open(dst, "wb") as b:
        for chunk in iter(lambda: a.read(1 << 20), b""):
            h.update(chunk)
            b.write(chunk)
    st = os.stat(src)
    os.utime(dst, ns=(st.st_atime_ns, st.st_mtime_ns))
    return h.hexdigest()


def _real(path):
    return os.path.normcase(os.path.realpath(str(path)))


def inside(path, folder):
    """True when path, with every link in it resolved, is folder or lies under it."""
    p, f = _real(path), _real(folder)
    return p == f or p.startswith(f.rstrip("\\/") + os.sep)


def _rel_ok(rel):
    parts = str(rel).replace("\\", "/").split("/")
    return bool(rel) and not os.path.isabs(str(rel)) and ":" not in str(rel) and all(
        p and p not in (".", "..") for p in parts)


def _safe_name(name):
    s = re.sub(r"[^A-Za-z0-9._-]+", "-", str(name or "")).strip("-.")[:40]
    return s or "scratch"


def _write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def _read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _rm_tree(path):
    def retry(fn, p, exc):
        try:
            os.chmod(p, stat.S_IWRITE)
            fn(p)
        except OSError:
            pass
    shutil.rmtree(path, onerror=retry)


# ---------------------------------------------------------------- the seal
def selftest(base):
    """Prove the seal on this drive: a sealed PowerShell command must start cleanly, write inside a labelled folder
    and fail to write beside it. -> {"ok": bool, "why": str}"""
    if not sealed.supported():
        return {"ok": False, "why": "sealing needs Windows; commands are switched off in the workroom"}
    box = Path(base) / f".selftest-{os.getpid()}-{uuid.uuid4().hex[:6]}"
    room, a, b = box / "in", box / "in" / "a.txt", box / "b.txt"
    try:
        (room / ".room" / "tmp").mkdir(parents=True)
        (room / ".room" / "cache").mkdir(parents=True)
        sealed.label(room)
        qa, qb = str(a).replace("'", "''"), str(b).replace("'", "''")
        ps_cmd = (f"try {{ [System.IO.File]::WriteAllText('{qa}', 'ok') }} catch {{}}\n"
                  f"try {{ [System.IO.File]::WriteAllText('{qb}', 'bad') }} catch {{}}\n"
                  f"exit 0")
        code = exec_sealed(room, ps_cmd, timeout=40)
        if code != 0:
            return {"ok": False, "why": f"a sealed PowerShell command could not be run (exit {code})"}
        if not a.exists():
            return {"ok": False, "why": "a sealed command could not write inside its own room"}
        if b.exists():
            return {"ok": False, "why": "a sealed command wrote outside its room: the seal does not hold on this "
                                        "drive (it needs NTFS)"}
        return {"ok": True, "why": "sealed commands can write inside a room and nowhere else"}
    except (OSError, sealed.SealError) as e:
        return {"ok": False, "why": str(e)[:300]}
    finally:
        _rm_tree(box)


_OFFLINE_SITECUSTOMIZE = (
    "import os, socket\n"
    "if os.environ.get('CBM_NO_NETWORK') == '1':\n"
    "    def _blocked(*a, **k):\n"
    "        raise OSError('Outbound network is disabled in this deterministic offline workroom sandbox.')\n"
    "    socket.socket.connect = _blocked\n"
    "    socket.socket.connect_ex = _blocked\n"
    "    socket.create_connection = _blocked\n"
    "    socket.getaddrinfo = _blocked\n"
)


def room_env(room_dir, no_network=False):
    """The environment a sealed command gets: the owner's, without secrets, with temporary files and caches kept in
    the room (everywhere else is read-only to it). When `no_network=True`, outbound Python/HTTP sockets are blocked."""
    env = plain_env()
    keep = Path(room_dir) / ".room"
    tmp, cache = keep / "tmp", keep / "cache"
    for d in (tmp, cache):
        d.mkdir(parents=True, exist_ok=True)
    env.update({"TEMP": str(tmp), "TMP": str(tmp), "TMPDIR": str(tmp),
                "PIP_CACHE_DIR": str(cache / "pip"), "PIP_DISABLE_PIP_VERSION_CHECK": "1",
                "npm_config_cache": str(cache / "npm"), "PYTHONPYCACHEPREFIX": str(cache / "pycache"),
                "GRADLE_USER_HOME": str(cache / "gradle"), "DOTNET_CLI_HOME": str(cache / "dotnet"),
                "CBM_ROOM_DIR": str(room_dir)})
    if no_network:
        offline_dir = keep / "offline_py"
        offline_dir.mkdir(parents=True, exist_ok=True)
        sc = offline_dir / "sitecustomize.py"
        if not sc.is_file():
            sc.write_text(_OFFLINE_SITECUSTOMIZE, encoding="utf-8")
        prev_pp = env.get("PYTHONPATH") or ""
        env["PYTHONPATH"] = str(offline_dir) + (os.pathsep + prev_pp if prev_pp else "")
        env.update({
            "CBM_NO_NETWORK": "1",
            "HTTP_PROXY": "http://127.0.0.1:9",
            "HTTPS_PROXY": "http://127.0.0.1:9",
            "ALL_PROXY": "http://127.0.0.1:9",
            "NO_PROXY": "",
        })
    return env


def _shell():
    return shutil.which("powershell") or shutil.which("pwsh") or "powershell.exe"


def ps_script(command, no_network=False):
    """One PowerShell command as the text of a script file. Run from a file because, with a command passed on the
    command line, Windows PowerShell writes its errors as XML. The last line passes on the exit code of the last
    program the command ran. Write it with encoding "utf-8-sig"."""
    net_guard = ""
    if no_network:
        net_guard = (
            "function Invoke-WebRequest { throw 'Outbound network is disabled in this offline workroom sandbox.' }\n"
            "function Invoke-RestMethod { throw 'Outbound network is disabled in this offline workroom sandbox.' }\n"
            "function Start-BitsTransfer { throw 'Outbound network is disabled in this offline workroom sandbox.' }\n"
        )
    return ("$ProgressPreference='SilentlyContinue'; try { [Console]::OutputEncoding = "
            "New-Object System.Text.UTF8Encoding $false; $OutputEncoding = [Console]::OutputEncoding } catch {}\n"
            + net_guard + command + "\nif ($LASTEXITCODE -is [int]) { exit $LASTEXITCODE }\n")


def ps_argv(script_path):
    return [_shell(), "-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
            str(script_path)]


def plain_env():
    """The owner's environment without variables that hold secrets: what a command run for an agent is given."""
    return {k: v for k, v in os.environ.items() if not _ENV_DROP.search(k)}


def exec_sealed(room_dir, command, timeout=None, limits=None, no_network=False):
    """Run one PowerShell command sealed in a room. Called only by the launcher (`cbm.py room exec`). -> exit code"""
    room_dir = Path(room_dir).resolve()
    if not (room_dir / ".room").is_dir():
        print(f"{room_dir} is not a workroom", file=sys.stderr)
        return 2
    cwd = os.getcwd()
    if not inside(cwd, room_dir):
        work = [p for p in room_dir.iterdir() if p.is_dir() and p.name != ".room"]
        cwd = str(work[0] if work else room_dir)
    f = room_dir / ".room" / "tmp" / f"cmd-{uuid.uuid4().hex[:10]}.ps1"     # a file in the room: see ps_script
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(ps_script(command, no_network=no_network), encoding="utf-8-sig")
    argv = ps_argv(f)
    try:
        code, late = sealed.run(argv, cwd, room_env(room_dir, no_network=no_network), timeout=timeout, limits=limits)
    except sealed.SealError as e:
        print(f"The sealed command could not be started: {e}", file=sys.stderr)
        return 126
    finally:
        with contextlib.suppress(OSError):
            f.unlink()
    if late:
        print(f"Stopped: the command ran past its {timeout:.0f} s limit.", file=sys.stderr)
    return code


# ---------------------------------------------------------------- rooms
class Rooms:
    def __init__(self, cfg):
        self.cfg = cfg
        self.lock = threading.RLock()
        self.busy = {}
        self.opening = threading.Lock()
        self._seal = None
        self._counts = {}               # room id -> (when, counts, conflicts): the page asks every few seconds

    # ---- records
    def _meta(self, room_id):
        return config.DATA / "workroom" / room_id

    def _save(self, room):
        room["updated"] = time.time()
        _write_json(self._meta(room["id"]) / "room.json", room)

    def _manifest(self, room_id):
        return _read_json(self._meta(room_id) / "manifest.json", None) or {"files": {}}

    def get(self, room_id):
        if not ROOM_RE.match(str(room_id or "")):
            raise Refused("that is not a room", 404)
        room = _read_json(self._meta(room_id) / "room.json")
        if not room:
            raise Refused("that room does not exist", 404)
        if room["state"] == "open" and not os.path.isdir(room["dir"]):
            room["state"] = "gone"          # its folder was deleted by hand
            self._save(room)
        return room

    def list(self):
        base = config.DATA / "workroom"
        out = []
        try:
            names = [e.name for e in os.scandir(base) if e.is_dir() and ROOM_RE.match(e.name)]
        except OSError:
            names = []
        for name in names:
            try:
                out.append(self.get(name))
            except Refused:
                pass
        return sorted(out, key=lambda r: (r["state"] != "open", -r.get("updated", 0)))

    def find(self, source, assignment=None):
        """The open room that mirrors this folder (source None: the scratch room), or None. A room made for an
        assignment (assign.py) is that assignment's alone: it is found only when the assignment is named."""
        want = _real(source) if source else None
        for room in self.list():
            mirrors = (_real(room["source"]) if room.get("source") else None) == want
            if room["state"] == "open" and mirrors and (room.get("assignment") or None) == (assignment or None):
                return room
        return None

    def latest(self, project=None):
        """The most recently used open room with an original, of this project when one is named."""
        rooms = [r for r in self.list() if r["state"] == "open" and r.get("source")
                 and (not project or r.get("project") == project)]
        return rooms[0] if rooms else None

    @contextlib.contextmanager
    def hold(self, room_id, wait=True):
        """One job at a time in a room. wait=False raises Refused when the room is in use."""
        with self.lock:
            lock = self.busy.setdefault(room_id, threading.Lock())
        if not lock.acquire(blocking=wait):
            raise Refused("an agent is working in that room right now; wait for it to finish", 409)
        try:
            yield
        finally:
            lock.release()

    def in_use(self, room_id):
        lock = self.busy.get(room_id)
        return bool(lock and lock.locked())

    # ---- the seal
    def seal(self, fresh=False):
        """Whether commands can be sealed on the workroom's drive. Tested once per run of the manager, in a process
        of its own (the test starts a sealed command, which must not inherit the server's handles)."""
        with self.lock:
            if self._seal and not fresh:
                return self._seal
        base = root(self.cfg)
        try:
            base.mkdir(parents=True, exist_ok=True)
            r = subprocess.run([sys.executable, CBM, "room", "selftest", "--root", str(base)], capture_output=True,
                               text=True, timeout=90, creationflags=0x08000000 if sys.platform == "win32" else 0)
            got = json.loads(r.stdout.strip().splitlines()[-1])
            res = {"ok": bool(got.get("ok")), "why": str(got.get("why") or "")}
        except Exception as e:
            res = {"ok": False, "why": f"the seal could not be tested ({e.__class__.__name__}: {str(e)[:160]})"}
        res["checked"] = time.time()
        with self.lock:
            self._seal = res
        return res

    # ---- opening a room
    def open(self, name, source=None, actor="local", project=None, fresh=False, progress=None, assignment=None):
        """The room for a folder: the one already open for it, or a new mirror. -> (room, created)
        `assignment`: the id of the assignment this room belongs to; no other job is ever given it."""
        with self.opening:
            return self._open(name, source, actor, project, fresh, progress, assignment)

    def _open(self, name, source, actor, project, fresh, progress, assignment=None):
        if source:
            source = os.path.abspath(str(source))
            if not os.path.isdir(source):
                raise Refused(f"{source} is not a folder on this PC")
            if inside(source, root(self.cfg)):
                raise Refused("the workroom cannot mirror itself or a folder inside it")
        with self.lock:
            if not fresh:
                room = self.find(source, assignment)
                if room:
                    return room, False
            base = root(self.cfg)
            base.mkdir(parents=True, exist_ok=True)
            rid = "r-" + uuid.uuid4().hex[:6]
            while self._meta(rid).exists():
                rid = "r-" + uuid.uuid4().hex[:6]
            safe = _safe_name(name)
            folder = base / f"{safe}-{rid}"
            work = folder / safe
            room = {"id": rid, "name": str(name or "scratch")[:60], "project": project, "source": source,
                    "dir": str(folder), "work": str(work), "created": time.time(), "updated": time.time(),
                    "by": actor, "state": "open", "files": 0, "bytes": 0, "skipped": [], "applied": [],
                    "tasks": [], "sealed": False, **({"assignment": str(assignment)} if assignment else {})}
        try:
            folder.mkdir()
            try:
                sealed.label(folder)
                room["sealed"] = True
            except sealed.SealError:
                room["sealed"] = False      # no label: sealed commands could not write here, so none are run
            work.mkdir()
            (folder / ".room" / "tmp").mkdir(parents=True)
            (folder / ".room" / "cache").mkdir()
            manifest = {"files": {}}
            if source:
                self._mirror(room, manifest, progress)
            _write_json(self._meta(rid) / "manifest.json", manifest)
            self._save(room)
        except BaseException:
            _rm_tree(folder)
            _rm_tree(self._meta(rid))
            raise
        return room, True

    def _mirror(self, room, manifest, progress=None):
        extra = set(self.cfg.get("ignore_dirs") or ())
        max_files = int(opt(self.cfg, "workroom_max_files"))
        max_bytes = int(opt(self.cfg, "workroom_max_mb")) * 1024 * 1024
        max_file = int(opt(self.cfg, "workroom_file_mb")) * 1024 * 1024
        work, files, total, skipped, last = Path(room["work"]), manifest["files"], 0, [], time.time()
        wr_root = os.path.normcase(os.path.abspath(str(root(self.cfg))))
        stack = [("", room["source"])]
        while stack:
            rel, path = stack.pop()
            try:
                entries = sorted(os.scandir(path), key=lambda e: e.name)
            except OSError:
                continue
            for e in entries:
                r = f"{rel}/{e.name}" if rel else e.name
                if _link(e):
                    skipped.append(r + " (a link)")
                    continue
                try:
                    if e.is_dir(follow_symlinks=False):
                        if skip_dir(e.name, extra) or os.path.normcase(os.path.abspath(e.path)) == wr_root:
                            skipped.append(r + "/")
                        else:
                            (work / r).mkdir(exist_ok=True)
                            stack.append((r, e.path))
                        continue
                    if not e.is_file(follow_symlinks=False):
                        continue
                    size = e.stat(follow_symlinks=False).st_size
                except OSError:
                    continue
                if size > max_file:
                    skipped.append(f"{r} ({size // (1024 * 1024)} MB)")
                    continue
                if len(files) >= max_files or total + size > max_bytes:
                    raise Refused(f"{room['source']} is too large to mirror (more than {max_files} files or "
                                  f"{max_bytes // (1024 * 1024)} MB of source after build and vendor folders are "
                                  f"left out). Raise dispatch.workroom_max_files or dispatch.workroom_max_mb in "
                                  f"config.json, or name a smaller folder.")
                dst = work / r
                try:
                    sha = _copy(e.path, dst)
                    st = os.stat(dst)
                except OSError as err:
                    skipped.append(f"{r} (could not be copied: {err.__class__.__name__})")
                    continue
                files[r] = [sha, st.st_size, st.st_mtime_ns]
                total += size
                if progress and time.time() - last > 1.5:
                    last = time.time()
                    progress(len(files), total)
        room["files"], room["bytes"], room["skipped"] = len(files), total, skipped[:200]
        room["skipped_count"] = len(skipped)

    # ---- what changed
    def changes(self, room_id):
        """What differs between a room's copy and the copy as it was made.
        -> {"added": [...], "modified": [...], "deleted": [...], "counts": {...}, "digest": str, "conflicts": int}
        A conflict is a file whose original changed after the copy was made: it is never overwritten."""
        room = self.get(room_id)
        out = {k: [] for k in KINDS}
        if room["state"] != "open":
            return {**out, "counts": {k: 0 for k in KINDS}, "digest": "", "conflicts": 0}
        man = self._manifest(room_id)
        files, dirty, seen = man["files"], False, set()
        source = Path(room["source"]) if room.get("source") else None
        extra = set(self.cfg.get("ignore_dirs") or ())
        for rel, e in _walk(room["work"], extra):
            seen.add(rel)
            try:
                st = e.stat(follow_symlinks=False)
                rec = files.get(rel)
                if rec and rec[1] == st.st_size and rec[2] == st.st_mtime_ns:
                    continue
                sha = _sha_file(e.path)
            except OSError:
                continue
            if rec and rec[0] == sha:       # touched, not changed
                rec[1], rec[2], dirty = st.st_size, st.st_mtime_ns, True
                continue
            out["modified" if rec else "added"].append(
                {"path": rel, "size": st.st_size, "sha": sha, "conflict": self._conflict(source, rel, rec, sha)})
        for rel, rec in files.items():
            if rel not in seen:
                out["deleted"].append({"path": rel, "size": rec[1], "sha": "", "conflict": False})
        if dirty:
            _write_json(self._meta(room_id) / "manifest.json", man)
        for k in KINDS:
            out[k].sort(key=lambda c: c["path"])
        h = hashlib.sha256(json.dumps([room_id, room.get("source")] + [[k, c["path"], c["sha"], c["conflict"]]
                                                                      for k in KINDS for c in out[k]]).encode())
        return {**out, "counts": {k: len(out[k]) for k in KINDS}, "digest": h.hexdigest(),
                "conflicts": sum(c["conflict"] for k in KINDS for c in out[k])}

    @staticmethod
    def _conflict(source, rel, rec, sha):
        if not source:
            return False
        orig = source / rel
        try:
            if rec:
                return not orig.is_file() or _sha_file(orig) != rec[0]
            return orig.exists() and not (orig.is_file() and _sha_file(orig) == sha)
        except OSError:
            return True

    def summary(self, room, counts=True):
        s = {k: room.get(k) for k in ("id", "name", "project", "source", "dir", "work", "created", "updated", "by",
                                      "state", "files", "bytes", "sealed", "assignment")}
        s["skipped"] = room.get("skipped_count", len(room.get("skipped") or []))
        s["busy"] = self.in_use(room["id"])
        s["applied"] = len(room.get("applied") or [])
        s["tasks"] = (room.get("tasks") or [])[-20:]
        if counts and room["state"] == "open":
            at, c, n = self._counts.get(room["id"], (0, None, 0))
            if time.time() - at > 4:
                try:
                    ch = self.changes(room["id"])
                    c, n = ch["counts"], ch["conflicts"]
                except OSError:
                    c, n = None, 0
                self._counts[room["id"]] = (time.time(), c, n)
            s["counts"], s["conflicts"] = c, n
        return s

    def view(self, room_id):
        room = self.get(room_id)
        ch = self.changes(room_id)
        self._counts[room_id] = (time.time(), ch["counts"], ch["conflicts"])
        listed = {k: [{"path": c["path"], "size": c["size"], "conflict": c["conflict"],
                       "sensitive": bool(config.SENSITIVE_FILE_RE.search(os.path.basename(c["path"])))}
                      for c in ch[k][:MAX_LISTED]] for k in KINDS}
        return {**self.summary(room, counts=False), "counts": ch["counts"], "conflicts": ch["conflicts"],
                "digest": ch["digest"], "changes": listed,
                "more": {k: max(0, len(ch[k]) - MAX_LISTED) for k in KINDS},
                "skipped_list": (room.get("skipped") or [])[:60], "history": (room.get("applied") or [])[-10:]}

    def diff(self, room_id, rel):
        """A file in the room against the original as it is now."""
        room = self.get(room_id)
        if not _rel_ok(rel):
            raise Refused("that is not a file in the room")
        rel = str(rel).replace("\\", "/")
        mine = Path(room["work"]) / rel
        orig = Path(room["source"]) / rel if room.get("source") else None
        if mine.exists() and not inside(mine, room["work"]):
            raise Refused("that is not a file in the room")
        out = {"path": rel, "diff": "", "note": None, "truncated": False}
        if config.SENSITIVE_FILE_RE.search(os.path.basename(rel)):
            out["note"] = "This may be a credential file, so its contents are not shown."
            return out

        def read(p):
            if not p or not p.is_file():
                return None
            if p.stat().st_size > MAX_DIFF_BYTES:
                return False
            data = p.read_bytes()
            return False if b"\0" in data[:8000] else data.decode("utf-8", "replace").splitlines()

        a, b = read(orig), read(mine)
        if a is False or b is False:
            out["note"] = "This file is binary or too large to compare here."
            return out
        if a is None and b is None:
            raise Refused("that file is in neither the room nor the original", 404)
        lines = list(difflib.unified_diff(a or [], b or [], "original/" + rel if a is not None else "/dev/null",
                                          "workroom/" + rel if b is not None else "/dev/null", lineterm="", n=3))
        if not lines:
            out["note"] = "The room's copy is the same as the original."
        out["truncated"] = len(lines) > MAX_DIFF_LINES
        out["diff"] = "\n".join(lines[:MAX_DIFF_LINES])
        return out

    # ---- settling one file
    def settle(self, room_id, rel, keep):
        """Settle one file by hand. keep="original": the room's copy is replaced by the original as it is now (an
        undo). keep="room": the original as it is now is accepted as the starting point, so the room's version may
        overwrite it."""
        room = self.get(room_id)
        if room["state"] != "open" or not room.get("source"):
            raise Refused("that room has no original")
        if not _rel_ok(rel) or keep not in ("original", "room"):
            raise Refused("name a file in the room and say which version to keep: original or room")
        rel = str(rel).replace("\\", "/")
        with self.hold(room_id, wait=False):
            man = self._manifest(room_id)
            mine, orig = Path(room["work"]) / rel, Path(room["source"]) / rel
            if mine.exists() and not inside(mine, room["work"]):
                raise Refused("that is not a file in the room")
            if keep == "original":
                if orig.is_file():
                    mine.parent.mkdir(parents=True, exist_ok=True)
                    sha = _copy(orig, mine)
                    st = os.stat(mine)
                    man["files"][rel] = [sha, st.st_size, st.st_mtime_ns]
                else:
                    if mine.is_file():
                        mine.unlink()
                    man["files"].pop(rel, None)
            elif orig.is_file():
                man["files"][rel] = [_sha_file(orig), -1, -1]    # -1: the room's copy is compared by content
            else:
                man["files"].pop(rel, None)
            _write_json(self._meta(room_id) / "manifest.json", man)
            self._save(room)
        self._counts.pop(room_id, None)
        return self.view(room_id)

    # ---- overwriting the original
    def apply(self, room_id, digest, actor="local", task=None):
        """Copy a room's added and modified files over the original. Only ever called for an approved overwrite,
        with the digest of the change set that was approved: if the room changed since, nothing is copied.
        Every file that is replaced is backed up first. Files deleted in the room are left in the original, and so
        are files whose original changed after the copy was made."""
        room = self.get(room_id)
        if room["state"] != "open":
            raise Refused(f"that room is {room['state']}")
        if not room.get("source"):
            raise Refused("that room has no original to overwrite")
        source = Path(room["source"])
        if not source.is_dir():
            raise Refused(f"the original folder {source} is no longer there")
        with self.hold(room_id, wait=False):
            ch = self.changes(room_id)
            if not digest or ch["digest"] != digest:
                raise Refused("the room changed after this overwrite was requested, so nothing was copied; ask "
                              "again to see what would be copied now", 409)
            man = self._manifest(room_id)
            work = Path(room["work"])
            stamp = time.strftime("%Y%m%d-%H%M%S")
            backup = self._meta(room_id) / "backups" / stamp
            written, kept, failed = [], [], []
            for kind in ("added", "modified"):
                for c in ch[kind]:
                    rel = c["path"]
                    if c["conflict"]:
                        kept.append(rel)
                        continue
                    src, dst = work / rel, source / rel
                    tmp = dst.with_name(dst.name + ".cbm-new")
                    try:
                        if not _rel_ok(rel) or not inside(src, work) or not src.is_file():
                            raise OSError("not a plain file inside the room")
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        if not inside(dst.parent, source):
                            raise OSError("its folder in the original leads somewhere else")
                        replaced = dst.is_file()
                        if replaced:
                            (backup / rel).parent.mkdir(parents=True, exist_ok=True)
                            shutil.copy2(dst, backup / rel)
                        if _copy(src, tmp) != c["sha"]:
                            raise OSError("it changed while being copied")
                        os.replace(tmp, dst)
                        st = os.stat(src)
                        man["files"][rel] = [c["sha"], st.st_size, st.st_mtime_ns]
                        written.append({"path": rel, "sha256": c["sha"], "replaced": replaced})
                    except OSError as e:
                        failed.append({"path": rel, "error": str(e)[:200]})
                        with contextlib.suppress(OSError):
                            tmp.unlink()
            _write_json(self._meta(room_id) / "manifest.json", man)
            report = {"at": time.time(), "by": actor, "task": task, "source": str(source), "written": written,
                      "kept_conflicts": kept, "failed": failed, "left_deleted": [c["path"] for c in ch["deleted"]],
                      "backup": str(backup) if backup.exists() else None}
            room.setdefault("applied", []).append({**report, "written": len(written),
                                                   "replaced": sum(w["replaced"] for w in written),
                                                   "kept_conflicts": len(kept), "failed": len(failed),
                                                   "left_deleted": len(ch["deleted"])})
            self._save(room)
        self._counts.pop(room_id, None)
        return report

    def discard(self, room_id, actor="local"):
        """Delete a room's folder. The record and any backups of overwritten originals are kept."""
        room = self.get(room_id)
        with self.hold(room_id, wait=False):
            folder, base = Path(room["dir"]), root(self.cfg)
            if room["state"] == "open":
                if folder.parent.resolve() != base.resolve() or not folder.name.endswith(room_id) \
                        or not (folder / ".room").is_dir():
                    raise Refused("that room's folder is not where the workroom keeps its rooms; it was left alone")
                _rm_tree(folder)
                if folder.exists():
                    raise Refused("some files in the room are in use and could not be deleted; close whatever has "
                                  "them open and try again", 409)
            room["state"], room["discarded"] = "discarded", {"at": time.time(), "by": actor}
            with contextlib.suppress(OSError):
                (self._meta(room_id) / "manifest.json").unlink()
            self._save(room)
        return room

    def note_task(self, room_id, task_id):
        room = self.get(room_id)
        if task_id not in room.setdefault("tasks", []):
            room["tasks"].append(task_id)
        self._save(room)

    # ---- the agent's guard
    def guard_file(self, room, can_run, web=False):
        """Write what the guard hook (guard.py) needs to confine an agent to this room. -> path of the file"""
        path = self._meta(room["id"]) / "guard.json"
        _write_json(path, {
            "room": room["dir"], "work": room["work"], "python": sys.executable, "cbm": CBM,
            "sealed": bool(can_run), "web": bool(web), "memory_mb": int(opt(self.cfg, "workroom_memory_mb")),
            "processes": int(opt(self.cfg, "workroom_processes")), "timeout_s": int(opt(self.cfg, "workroom_command_s")),
            "secret": SECRET_NAMES})
        return str(path)

    def state(self):
        rooms = self.list()
        seal = self._seal or {"ok": None, "why": "not tested yet", "checked": None}
        return {"root": str(root(self.cfg)), "seal": seal,
                "rooms": [self.summary(r) for r in rooms if r["state"] == "open"][:40],
                "closed": [self.summary(r, counts=False) for r in rooms if r["state"] != "open"][:20]}


_rooms = None
_rooms_lock = threading.Lock()


def get(cfg):
    global _rooms
    with _rooms_lock:
        if _rooms is None:
            _rooms = Rooms(cfg)
        return _rooms


def guard_command(guard_path):
    """The hook command an agent's CLI runs before every tool call."""
    return f'"{Path(sys.executable).as_posix()}" -I "{Path(GUARD).as_posix()}" "{Path(guard_path).as_posix()}"'


# ---------------------------------------------------------------- HTTP
def _wrap(fn):
    def handler(app, p, ctx):
        try:
            return fn(get(app.cfg), p, ctx)
        except Refused as e:
            return e.status, {"error": str(e)}
    return handler


def routes(app):
    from . import audit

    def room(r, p, ctx):
        return r.view(p.get("id"))

    def diff(r, p, ctx):
        return r.diff(p.get("id"), p.get("path", ""))

    def settle(r, p, ctx):
        out = r.settle(p.get("id"), p.get("path", ""), p.get("keep"))
        audit.log("workroom.settled", None, ctx["actor"], room=p.get("id"), path=p.get("path"), keep=p.get("keep"))
        return out

    def discard(r, p, ctx):
        before = r.get(p.get("id"))
        out = r.discard(p.get("id"), ctx["actor"])
        audit.log("workroom.discarded", None, ctx["actor"], room=out["id"], name=out["name"], dir=before["dir"])
        return r.state()

    def apply(r, p, ctx):
        # Asking is not doing: this files a task that waits for approval (or is approved by the control level).
        from . import dispatch
        target = r.get(p.get("id"))
        if target["state"] != "open" or not target.get("source"):
            raise Refused("that room has no original to overwrite")
        ch = r.changes(target["id"])
        if not any(not c["conflict"] for k in ("added", "modified") for c in ch[k]):
            raise Refused("there is nothing in that room to copy back"
                          + (": the changed files are held back because their originals changed too"
                             if ch["conflicts"] else ""), 409)
        task = dispatch.get(app.cfg).submit(f"Overwrite the original of {target['name']} with the workroom copy",
                                            actor=ctx["actor"], scope="overwrite", room=target["id"],
                                            route=dispatch.Dispatcher._via(ctx))
        return dispatch.get(app.cfg)._view(task)

    def seal(r, p, ctx):
        if ctx["remote"]:
            raise Refused("the seal is tested from the PC", 403)
        return r.seal(fresh=True)

    return {("GET", "/api/workroom/state"): _wrap(lambda r, p, ctx: r.state()),
            ("GET", "/api/workroom/room"): _wrap(room),
            ("GET", "/api/workroom/diff"): _wrap(diff),
            ("POST", "/api/workroom/settle"): _wrap(settle),
            ("POST", "/api/workroom/discard"): _wrap(discard),
            ("POST", "/api/workroom/apply"): _wrap(apply),
            ("POST", "/api/workroom/seal"): _wrap(seal)}


def state(app):
    r = get(app.cfg)
    rooms = [x for x in r.list() if x["state"] == "open"]
    return {"root": str(root(app.cfg)), "rooms": len(rooms), "seal": (r._seal or {}).get("ok")}


def start(app):
    threading.Thread(target=get(app.cfg).seal, daemon=True, name="workroom-seal").start()


# ---------------------------------------------------------------- CLI
def _cmd_room(a, cfg):
    if a.action == "exec":
        try:
            command = base64.b64decode(a.b64 or "", validate=True).decode("utf-8")
        except ValueError:
            print("room exec: the command is not valid base64", file=sys.stderr)
            sys.exit(2)
        sys.stdout.flush()
        code = exec_sealed(a.dir, command, timeout=a.timeout or None,
                           limits={"memory_mb": a.memory_mb, "processes": a.processes},
                           no_network=bool(getattr(a, "no_network", False)))
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(code if 0 <= code < 256 else 1)
    if a.action == "selftest":
        base = Path(a.root) if a.root else root(cfg)
        base.mkdir(parents=True, exist_ok=True)
        print(json.dumps(selftest(base)))
        return
    rooms = Rooms(cfg)
    if a.action == "list":
        for r in rooms.list():
            s = rooms.summary(r)
            c = s.get("counts") or {}
            print(f"{r['id']}  {r['state']:<9} {r['name']:<28} "
                  + (f"+{c.get('added', 0)} ~{c.get('modified', 0)} -{c.get('deleted', 0)}  " if c else "")
                  + (r.get("source") or "(scratch)"))
        print(f"Rooms are kept in {root(cfg)}")
        return
    if not a.target:
        print("name a room (see `cbm.py room list`)", file=sys.stderr)
        sys.exit(2)
    try:
        if a.action == "changes":
            v = rooms.view(a.target)
            for k in KINDS:
                for c in v["changes"][k]:
                    print(f"{k:<9} {c['path']}" + ("   (the original changed too: it will be left alone)"
                                                   if c["conflict"] else ""))
            print(f"{v['counts']['added']} added, {v['counts']['modified']} modified, {v['counts']['deleted']} "
                  f"deleted in {v['work']}")
        elif a.action == "diff":
            d = rooms.diff(a.target, a.path or "")
            print(d["note"] or d["diff"])
    except Refused as e:
        print(e, file=sys.stderr)
        sys.exit(1)


def add_cli(subparsers):
    p = subparsers.add_parser("room", help="the Dispatcher's workroom: rooms, what changed in them, the seal")
    p.add_argument("action", choices=["list", "changes", "diff", "selftest", "exec"])
    p.add_argument("target", nargs="?", help="a room id (changes, diff)")
    p.add_argument("path", nargs="?", help="a file in the room (diff)")
    p.add_argument("--root", help="selftest: the folder to test in")
    p.add_argument("--dir", help="exec: the room's folder")
    p.add_argument("--b64", help="exec: the command, base64 of UTF-8")
    p.add_argument("--timeout", type=float, default=0)
    p.add_argument("--memory-mb", type=int, default=DEFAULTS["workroom_memory_mb"])
    p.add_argument("--processes", type=int, default=DEFAULTS["workroom_processes"])
    p.add_argument("--no-network", action="store_true", help="exec: block outbound network sockets in the sealed room")
    return {"room": _cmd_room}

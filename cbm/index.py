"""Structural index: scan projects, extract symbols, resolve connectors, group into sections.

Everything here is deterministic and costs no model tokens. A project is a
top-level folder of the workspace root; a section is a directory that directly
holds source files. Connectors are resolved imports, resolved calls and matched
HTTP routes, between files and (aggregated) between sections.
"""
import hashlib
import json
import os
import posixpath
import re
import threading
import time
from collections import defaultdict
from pathlib import Path

from . import config
from .extract import FAMILY, LANG_BY_EXT, extract

SCHEMA = 6
# Names too generic to link by "only one function in the project has this name".
COMMON = set("""get set init main run start stop open close read write send update render create delete
remove add load save parse format print log error warn info debug test setup loop begin end reset clear
next push pop map filter find sort join split keys values items then call apply bind on off emit handle
handler callback done exit show hide draw tick step process connect disconnect toString valueOf length
size count index name type value data result status state config options default build make check""".split())
JS_EXTS = [".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx"]
C_SOURCE_EXTS = (".c", ".cpp", ".cc", ".cxx", ".ino")
TEST_RE = re.compile(r"(^|/)(tests?|__tests__|specs?|e2e|qa|mocks?|fixtures?)(/|$)|\.(test|spec)\.[a-z]+$|"
                     r"(^|/)(qa|test|mock)[-_][^/]*$|_test\.[a-z]+$", re.I)


def is_test(path):
    return bool(TEST_RE.search(path))


# ---------------------------------------------------------------- storage helpers
def _read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f"{path.suffix}.{os.getpid()}.tmp")
    text = json.dumps(obj, separators=(",", ":"))   # (in one go: `json.dump` writes it piece by piece, ten times slower)
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    for attempt in range(20):  # on Windows a reader can briefly hold the target open
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(0.05)


def _pid_alive(pid):
    """Is a process with this id still running? Unknown or unreadable ids count as alive."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return True
    if pid == os.getpid():
        return True
    if os.name == "nt":
        import ctypes
        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        code = ctypes.c_ulong()
        ok = ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(handle)
        return bool(ok) and code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except OSError:
        return True


class file_lock:
    """Lock shared by every process using this data folder: the manager, the CLI and agents'
    `brief`/`note` calls all rewrite the same index and notes files."""

    # `stale` must exceed the longest honest hold (a full re-index, about a minute) and stay below
    # `timeout`, so a lock left by a killed process is broken by whoever waits next instead of failing them.
    def __init__(self, name, timeout=300, stale=150):
        self.path = config.DATA / f".{name}.lock"
        self.timeout, self.stale = timeout, stale

    def __enter__(self):
        config.DATA.mkdir(parents=True, exist_ok=True)
        deadline, denied = time.time() + self.timeout, 0
        while True:
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, str(os.getpid()).encode())
                os.close(fd)
                return self
            except PermissionError:
                # Windows, for a moment after the holder deleted the lock file while another process still had it
                # open (to read who holds it): the name cannot be made again until that one lets go. A folder that
                # really cannot be written to says the same and goes on saying it.
                denied += 1
                if denied > 50:
                    raise
                time.sleep(0.02)
            except FileExistsError:
                denied = 0
                try:
                    # The holder was killed (its PID is gone), or the lock is simply too old.
                    if not _pid_alive(self.path.read_text().strip())                             or time.time() - self.path.stat().st_mtime > self.stale:
                        self.path.unlink(missing_ok=True)
                        continue
                except OSError:
                    pass
                if time.time() > deadline:
                    raise RuntimeError(f"another Codebase Manager process has held {self.path.name} too long")
                time.sleep(0.1)

    def __exit__(self, *exc):
        for _ in range(20):     # on Windows a process that waits for the lock can briefly hold the file open: a
            try:                # lock left behind then would hold everyone, its owner too, until it is `stale`
                self.path.unlink(missing_ok=True)
                return
            except PermissionError:
                time.sleep(0.02)
            except OSError:
                return


def _child_dirs(path, extra):
    try:
        entries = list(os.scandir(path))
    except OSError:
        return []
    out = []
    for e in entries:
        try:
            if e.is_dir(follow_symlinks=False) and not e.name.startswith("$") \
                    and e.name != "System Volume Information" and not config.ignored_dir(e.name, extra):
                out.append(e)
        except OSError:
            pass
    return out


def projects(cfg):
    """-> {project name: folder}. Each child of a root is a project; a container's children are
    projects in their own right (D:/salavage holds many)."""
    extra = set(cfg.get("ignore_dirs") or ())
    skip = {s.lower() for s in cfg.get("ignore_projects") or ()}
    containers = {os.path.normcase(os.path.normpath(c)) for c in cfg.get("containers") or ()}
    out = {}
    from . import workroom      # the Dispatcher's rooms hold copies of projects: they are not projects themselves
    rooms = os.path.normcase(os.path.normpath(str(workroom.root(cfg))))

    def add(entry, parent):
        if entry.name.lower() in skip or os.path.normcase(os.path.normpath(entry.path)) == rooms:
            return
        name = entry.name if entry.name not in out else f"{entry.name} ({parent})"
        out[name] = entry.path

    for root in cfg["roots"]:
        for e in _child_dirs(root, extra):
            if os.path.normcase(os.path.normpath(e.path)) in containers:
                for c in _child_dirs(e.path, extra):
                    add(c, e.name)
            else:
                add(e, os.path.basename(os.path.normpath(root)) or root)
    return dict(sorted(out.items(), key=lambda kv: kv[0].lower()))


def project_names(cfg):
    return list(projects(cfg))


def load_project(name):
    return _read_json(config.INDEX_DIR / f"{name}.json")


def load_cards(name):
    return _read_json(config.CARDS_DIR / f"{name}.json", {}) or {}


def save_cards(name, cards):
    _write_json(config.CARDS_DIR / f"{name}.json", cards)


def load_workspace():
    return _read_json(config.DATA / "workspace.json")


# ---------------------------------------------------------------- scanning
def _scan(root, extra):
    """Yield (relative posix path, DirEntry) for every indexable source file."""
    stack = [(root, "")]
    while stack:
        base, rel = stack.pop()
        try:
            entries = list(os.scandir(base))
        except OSError:
            continue
        lowered = {e.name.lower() for e in entries}
        if "pyvenv.cfg" in lowered or "conda-meta" in lowered or ("python.exe" in lowered and "lib" in lowered):
            continue  # a Python environment or install: other people's code
        for e in entries:
            try:
                if e.is_dir(follow_symlinks=False):
                    if not config.ignored_dir(e.name, extra):
                        stack.append((e.path, rel + e.name + "/"))
                elif e.is_file(follow_symlinks=False):
                    ext = os.path.splitext(e.name)[1].lower()
                    if ext in LANG_BY_EXT and not config.IGNORE_FILE_RE.search(e.name):
                        yield rel + e.name, e
            except OSError:
                continue


def _file_record(rel, entry, prev):
    st = entry.stat()
    old = prev.get(rel)
    if old and old.get("size") == st.st_size and old.get("mt") == st.st_mtime_ns:
        return old, False
    ext = os.path.splitext(rel)[1].lower()
    rec = {"p": rel, "lang": LANG_BY_EXT[ext], "size": st.st_size, "mt": st.st_mtime_ns, "lines": 0,
           "h": "", "sy": [], "im": [], "ht": {"r": [], "c": []}, "pkg": None, "skip": None,
           "sens": bool(config.SENSITIVE_FILE_RE.search(posixpath.basename(rel)))}
    try:
        with open(entry.path, "rb") as f:
            raw = f.read()
    except OSError as e:
        rec["skip"] = f"unreadable: {e.__class__.__name__}"
        return rec, True
    rec["h"] = hashlib.sha1(raw).hexdigest()[:16]
    if st.st_size > config.MAX_FILE_BYTES:
        rec["skip"] = "too large"
        return rec, True
    text = raw.decode("utf-8", errors="replace")
    lines = text.split("\n")
    rec["lines"] = len(lines)
    if b"\x00" in raw[:4096]:
        rec["skip"] = "binary"
    elif len(text) / max(1, len(lines)) > 250 or max(map(len, lines)) > 4000:
        rec["skip"] = "minified or generated"
    if rec["skip"]:
        return rec, True
    try:
        ex = extract(ext, text)
        rec.update(sy=ex["sy"], im=ex["im"], ht=ex["ht"], pkg=ex["pkg"])
        if rec["sens"]:  # a signature can carry a default value; keep names only
            for s in rec["sy"]:
                s["s"] = ""
    except Exception as e:  # one unparsable file must not sink the index
        rec["skip"] = f"extract failed: {e.__class__.__name__}"
    return rec, True


# ---------------------------------------------------------------- import resolution
class _Resolver:
    def __init__(self, files):
        self.files = files
        self.by_path = {f["p"]: i for i, f in enumerate(files)}
        self.by_base = defaultdict(list)
        for i, f in enumerate(files):
            self.by_base[posixpath.basename(f["p"])].append(i)
        self.jvm = {}
        for i, f in enumerate(files):
            if f.get("pkg"):
                stem = posixpath.splitext(posixpath.basename(f["p"]))[0]
                self.jvm[f["pkg"] + "." + stem] = i
                for s in f["sy"]:
                    if s["k"] == "class" and s["d"] == 0:
                        self.jvm.setdefault(f["pkg"] + "." + s["n"], i)

    def _suffix(self, tail, near):
        """A file whose path ends with `tail`, preferring the one closest to `near`."""
        tail = posixpath.normpath(tail).lstrip("./")
        cands = [i for i in self.by_base.get(posixpath.basename(tail), ())
                 if self.files[i]["p"] == tail or self.files[i]["p"].endswith("/" + tail)]
        if not cands:
            return None
        if len(cands) == 1:
            return cands[0]
        near_parts = near.split("/")

        def closeness(i):
            parts = self.files[i]["p"].split("/")
            n = 0
            for a, b in zip(parts, near_parts):
                if a != b:
                    break
                n += 1
            return (-n, len(parts))

        return min(cands, key=closeness)

    def _first(self, paths):
        for p in paths:
            i = self.by_path.get(posixpath.normpath(p))
            if i is not None:
                return i
        return None

    def js(self, spec, src):
        d = posixpath.dirname(src)
        spec = spec.split("?")[0]
        if spec.startswith("."):
            base = posixpath.join(d, spec)
        elif spec.startswith(("@/", "~/")):
            parts = d.split("/")
            for n in range(len(parts), -1, -1):
                hit = self._js_file(posixpath.join(*parts[:n], "src", spec[2:]) if n else posixpath.join("src", spec[2:]))
                if hit is not None:
                    return hit, None
            return None, spec
        elif spec.startswith("/"):
            return None, None
        else:
            segs = spec.split("/")
            return None, "/".join(segs[:2]) if spec.startswith("@") else segs[0]
        return self._js_file(base), None

    def _js_file(self, base):
        stem, ext = posixpath.splitext(base)
        tries = [base] + [base + e for e in JS_EXTS] + [posixpath.join(base, "index" + e) for e in JS_EXTS]
        if ext in (".js", ".mjs", ".cjs", ".jsx"):
            tries += [stem + e for e in (".ts", ".tsx", ".jsx")]
        return self._first(tries)

    def python(self, imp, src):
        d = posixpath.dirname(src)
        mod = imp["m"].replace(".", "/") if imp["m"] else ""
        hits = []
        if imp["lv"]:
            base = d
            for _ in range(imp["lv"] - 1):
                base = posixpath.dirname(base)
            bases = [base]
        else:
            parts = d.split("/") if d else []
            bases = ["/".join(parts[:n]) for n in range(len(parts), -1, -1)]
        for base in bases:
            root = posixpath.join(base, mod) if mod else base
            i = self._first([root + ".py", posixpath.join(root, "__init__.py")])
            for name in imp["names"]:
                j = self._first([posixpath.join(root, name + ".py"), posixpath.join(root, name, "__init__.py")])
                if j is not None:
                    hits.append(j)
            if i is not None:
                hits.append(i)
            if hits:
                return hits, None
        if mod and not imp["lv"]:
            i = self._suffix(mod + ".py", src)
            if i is None:
                i = self._suffix(mod + "/__init__.py", src)
            if i is not None and ("/" in mod or len(self.by_base.get(mod + ".py", ())) == 1):
                return [i], None
        return [], (imp["m"].split(".")[0] if imp["m"] and not imp["lv"] else None)

    def c(self, spec, src):
        angle = spec.startswith("<")
        spec = spec.lstrip("<")
        if not angle:
            i = self._first([posixpath.join(posixpath.dirname(src), spec)])
            if i is not None:
                return i, None
        i = self._suffix(spec, src)
        return (i, None) if i is not None else (None, spec)

    def dart(self, spec, src):
        if spec.startswith("dart:"):
            return None, spec
        if spec.startswith("package:"):
            pkg, _, rest = spec[8:].partition("/")
            i = self._suffix("lib/" + rest, src)
            return (i, None) if i is not None else (None, "package:" + pkg)
        return self._first([posixpath.join(posixpath.dirname(src), spec)]), None

    def jvm_import(self, spec):
        i = self.jvm.get(spec)
        if i is None and "." in spec:
            i = self.jvm.get(spec.rsplit(".", 1)[0])  # import of a member
        return (i, None) if i is not None else (None, ".".join(spec.split(".")[:2]))

    def script(self, spec, src):
        spec = spec.replace("\\", "/")
        i = self._first([posixpath.join(posixpath.dirname(src), spec)])
        if i is None:
            i = self._suffix(posixpath.basename(spec), src)
        return (i, None) if i is not None else (None, None)

    def resolve(self, f):
        deps, ext = set(), set()
        lang, src = f["lang"], f["p"]
        for imp in f["im"]:
            if lang == "python":
                hits, e = self.python(imp, src)
                deps.update(hits)
            else:
                if lang == "js":
                    hit, e = self.js(imp, src)
                elif lang == "c":
                    hit, e = self.c(imp, src)
                elif lang == "dart":
                    hit, e = self.dart(imp, src)
                elif lang in ("kotlin", "java"):
                    hit, e = self.jvm_import(imp)
                elif lang in ("shell", "powershell"):
                    hit, e = self.script(imp, src)
                else:
                    hit, e = None, imp
                if hit is not None:
                    deps.add(hit)
            if e:
                ext.add(e)
        return deps, ext


# ---------------------------------------------------------------- connectors
def _path_match(client, route):
    a, b = client.split("/"), route.split("/")
    if len(a) == len(b):
        return all(x == y or x == "*" or y == "*" for x, y in zip(a, b))
    return len(b) >= 3 and len(a) > len(b) and all(x == y or y == "*" for x, y in zip(a, b))


def _name_only_ok(f, name, member, strict):
    """May a call be linked to the one function in the project with that name, when the caller's file
    neither defines nor imports it? This is the weakest kind of link, so it is kept narrow."""
    if name in COMMON:
        return False
    if FAMILY[f["lang"]] in ("js", "python"):
        # obj.trim() is a library method far more often than the project's own trim(); and a module
        # that imports anything gets its names through imports, so an unimported name is a builtin.
        return not member and not f["im"] and len(name) >= 4
    if member:
        return len(name) >= 6
    return len(name) >= 4 and (not strict or "_" in name or "-" in name)


def _connect(files):
    res = _Resolver(files)
    deps = []
    for f in files:
        d, ext = res.resolve(f)
        d.discard(res.by_path[f["p"]])
        deps.append(d)
        f["ext"] = sorted(ext)

    # A C header stands in for the source file that implements it.
    stems = defaultdict(list)
    for i, f in enumerate(files):
        if f["p"].endswith(C_SOURCE_EXTS):
            stems[posixpath.splitext(posixpath.basename(f["p"]))[0]].append(i)
    reach = []
    for i, f in enumerate(files):
        r = set(deps[i])
        if f["lang"] == "c":
            for j in deps[i]:
                r.update(stems.get(posixpath.splitext(posixpath.basename(files[j]["p"]))[0], ()))
        reach.append(r)

    names = defaultdict(lambda: defaultdict(list))  # family -> name -> [(file, sym)]
    for i, f in enumerate(files):
        fam = FAMILY[f["lang"]]
        for si, s in enumerate(f["sy"]):
            if s["k"] != "module":
                names[fam][s["n"]].append((i, si))

    calls = set()
    for i, f in enumerate(files):
        table = names[FAMILY[f["lang"]]]
        strict = f["lang"] in ("shell", "powershell")
        for si, s in enumerate(f["sy"]):
            for raw in s["c"]:
                member = raw.startswith(".")
                callee = raw[1:] if member else raw
                cands = table.get(callee)
                if not cands:
                    continue
                local = [c for c in cands if c[0] == i and c[1] != si]
                if local:
                    same_parent = [c for c in local if f["sy"][c[1]]["p"] == s["p"]]
                    target = (same_parent or local)[0]
                else:
                    near = [c for c in cands if c[0] in reach[i]]
                    if near:
                        target = near[0]
                    elif len(cands) == 1 and cands[0][0] != i and _name_only_ok(f, callee, member, strict):
                        target = cands[0]
                    else:
                        continue
                calls.add((i, si, target[0], target[1]))

    routes = defaultdict(set)
    for i, f in enumerate(files):
        for r in f["ht"]["r"]:
            routes[r].add(i)
    # A route defined in real code outranks the same path intercepted by a test or mock.
    for r, owners in routes.items():
        real = {o for o in owners if not is_test(files[o]["p"])}
        routes[r] = real or owners
    http, answers = set(), {}
    for i, f in enumerate(files):
        for c in f["ht"]["c"]:
            if c not in answers:                    # many files call the same address: it is looked up once
                answers[c] = [r for r in routes if _path_match(c, r)]
            for r in answers[c]:
                for o in routes[r]:
                    if o != i:
                        http.add((i, o, r))

    return {"imports": sorted((i, j) for i, d in enumerate(deps) for j in d),
            "calls": sorted(calls), "http": sorted(http)}


def _sections(files, edges):
    by_dir = defaultdict(list)
    for i, f in enumerate(files):
        by_dir[posixpath.dirname(f["p"]) or "."].append(i)
    # Tests that sit beside the code they test become a section of their own.
    for d in list(by_dir):
        tests = [i for i in by_dir[d] if is_test(files[i]["p"])]
        if tests and len(tests) < len(by_dir[d]) and not is_test(d + "/"):
            by_dir[d] = [i for i in by_dir[d] if i not in set(tests)]
            by_dir[d + " [tests]"] = tests
    sections, sec_of = [], {}
    for d in sorted(by_dir):
        idxs = by_dir[d]
        h = hashlib.sha1("|".join(f"{files[i]['p']}:{files[i]['h']}" for i in idxs).encode()).hexdigest()[:16]
        for i in idxs:
            sec_of[i] = len(sections)
        sections.append({
            "id": d, "files": idxs, "h": h,
            "fns": sum(1 for i in idxs for s in files[i]["sy"] if s["k"] in ("fn", "method")),
            "lines": sum(files[i]["lines"] for i in idxs),
            "langs": sorted({files[i]["lang"] for i in idxs}),
        })
    agg = defaultdict(lambda: [0, 0, 0])
    for a, b in edges["imports"]:
        if sec_of[a] != sec_of[b]:
            agg[(sec_of[a], sec_of[b])][0] += 1
    for a, _, b, _ in edges["calls"]:
        if sec_of[a] != sec_of[b]:
            agg[(sec_of[a], sec_of[b])][1] += 1
    for a, b, _ in edges["http"]:
        if sec_of[a] != sec_of[b]:
            agg[(sec_of[a], sec_of[b])][2] += 1
    links = sorted([a, b, *v] for (a, b), v in agg.items())
    return sections, links


# ---------------------------------------------------------------- build
def build_project(name, root, cfg, force=False):
    """(Re)index one project incrementally. -> (project dict, change summary)"""
    root = Path(root)
    prev = None if force else load_project(name)
    if prev and prev.get("schema") != SCHEMA:
        prev = None
    prev_files = {f["p"]: f for f in prev["files"]} if prev else {}
    extra = set(cfg.get("ignore_dirs") or ())
    files, changed = [], {"added": [], "modified": [], "removed": []}
    seen = set()
    for rel, entry in sorted(_scan(str(root), extra), key=lambda x: x[0]):
        rec, fresh = _file_record(rel, entry, prev_files)
        seen.add(rel)
        if fresh:
            old = prev_files.get(rel)
            if old is None:
                changed["added"].append(rel)
            elif old.get("h") != rec["h"]:
                changed["modified"].append(rel)
        files.append(rec)
    changed["removed"] = sorted(set(prev_files) - seen)
    if prev is None:  # first index of this project: nothing to compare against
        changed = {"added": [], "modified": [], "removed": []}
    edges = _connect(files)
    sections, links = _sections(files, edges)
    ext = defaultdict(int)
    langs = defaultdict(int)
    for f in files:
        langs[f["lang"]] += 1
        for e in f.get("ext", ()):
            ext[e] += 1
    proj = {
        "schema": SCHEMA, "name": name, "root": str(root), "generated": time.time(),
        "files": files, "sections": sections, "links": links, "edges": edges,
        "ext": dict(sorted(ext.items(), key=lambda kv: -kv[1])[:200]),
        "stats": {"files": len(files), "fns": sum(s["fns"] for s in sections),
                  "lines": sum(f["lines"] for f in files), "sections": len(sections),
                  "langs": dict(langs), "skipped": sum(1 for f in files if f["skip"])},
    }
    _write_json(config.INDEX_DIR / f"{name}.json", proj)
    return proj, changed


def section_status(proj, cards):
    """-> {section id: {"state": fresh|stale|unmapped, "changed": [paths]}}"""
    out = {}
    for sec in proj["sections"]:
        card = cards.get(sec["id"])
        if not card:
            out[sec["id"]] = {"state": "unmapped", "changed": []}
        else:
            # The per-file hashes recorded with the notes are the ground truth for staleness.
            now = {proj["files"][i]["p"]: proj["files"][i]["h"] for i in sec["files"]}
            was = card.get("files")
            if was == now or (was is None and card.get("h") == sec["h"]):
                out[sec["id"]] = {"state": "fresh", "changed": []}
            else:
                was = was or {}
                diff = sorted({p for p in now if was.get(p) != now[p]} | {p for p in was if p not in now})
                out[sec["id"]] = {"state": "stale", "changed": diff}
    return out


_BUILD_LOCK = threading.Lock()


# What the last pass of this process found of each project: {name: (what its files looked like, the index file's own
# time, its stats, when it was indexed)}. The manager looks for changed files every minute. Reading, linking and
# writing all the projects again took seconds of work and tens of megabytes of writing a minute with nothing changed.
_SEEN = {}
_COUNTS = {}                # {name: (index file's time, notes file's time, fresh/stale/unmapped)}


def _mtime(path):
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return None


def _look(root, cfg):
    """What the source files of a project look like from outside: names, sizes, times. The same again: no change."""
    h = hashlib.sha1(json.dumps([str(root), sorted(cfg.get("ignore_dirs") or ())]).encode())
    rows = []
    for rel, entry in _scan(str(root), set(cfg.get("ignore_dirs") or ())):
        st = entry.stat()
        rows.append(f"{rel}|{st.st_size}|{st.st_mtime_ns}")
    for row in sorted(rows):
        h.update(row.encode("utf-8", "surrogatepass"))
    return h.hexdigest()


def _counts(name, proj=None):
    """How many of a project's sections have fresh, stale or no notes; worked out again only when the index or the
    notes have been written since."""
    key = (_mtime(config.INDEX_DIR / f"{name}.json"), _mtime(config.CARDS_DIR / f"{name}.json"))
    hit = _COUNTS.get(name)
    if hit and hit[0] == key and key[0] is not None:
        return hit[1]
    proj = proj or load_project(name)
    counts = {"fresh": 0, "stale": 0, "unmapped": 0}
    for s in section_status(proj, load_cards(name)).values():
        counts[s["state"]] += 1
    _COUNTS[name] = (key, counts)
    return counts


def build_all(cfg, only=None, force=False):
    """Index every project (or just `only`). -> (workspace summary, change log)"""
    with _BUILD_LOCK, file_lock("index"):
        return _build_all(cfg, only, force)


def _build_all(cfg, only, force):
    paths = projects(cfg)
    names = list(paths)
    summary, log = [], []
    for name in names:
        if only and name not in only:
            proj = load_project(name)
            if proj is None or proj.get("schema") != SCHEMA or proj.get("root") != str(Path(paths[name])):
                proj, changed = build_project(name, paths[name], cfg, force)
            else:
                changed = None
        else:
            look, was = _look(paths[name], cfg), _SEEN.get(name)
            if not force and was and was[0] == look and was[1] is not None and was[1] == _mtime(config.INDEX_DIR / f"{name}.json"):
                summary.append({"name": name, **was[2], "generated": was[3], **_counts(name)})
                continue
            proj, changed = build_project(name, paths[name], cfg, force)
            _SEEN[name] = (look, _mtime(config.INDEX_DIR / f"{name}.json"), proj["stats"], proj["generated"])
        if changed and any(changed.values()):
            log.append({"t": time.time(), "project": name, **changed})
        summary.append({"name": name, **proj["stats"], "generated": proj["generated"], **_counts(name, proj)})
    for gone in set(_SEEN) - set(names):
        _SEEN.pop(gone, None)
        _COUNTS.pop(gone, None)
    for stale in set(p.stem for p in config.INDEX_DIR.glob("*.json")) - set(names):
        (config.INDEX_DIR / f"{stale}.json").unlink(missing_ok=True)
    ws = {"root": cfg["root"], "generated": time.time(), "projects": summary}
    _write_json(config.DATA / "workspace.json", ws)
    if log:
        config.DATA.mkdir(parents=True, exist_ok=True)
        with open(config.DATA / "changes.jsonl", "a", encoding="utf-8") as f:
            for entry in log:
                for k in ("added", "modified", "removed"):
                    entry[k] = entry[k][:200]
                f.write(json.dumps(entry) + "\n")
    return ws, log


def recent_changes(limit=40):
    path = config.DATA / "changes.jsonl"
    if not path.exists():
        return []
    with open(path, encoding="utf-8") as f:
        lines = f.readlines()[-limit:]
    out = []
    for ln in lines:
        try:
            out.append(json.loads(ln))
        except ValueError:
            pass
    return out[::-1]

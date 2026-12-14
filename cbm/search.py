"""Directory and connection search over the whole index, for people and for AI models.

An in-memory lexical search (sections, files, functions, routes, dependencies), connection lookups
(callers, imports, section links), and a context bundle that pulls the most relevant notes and source
snippets into one block of text. Structures are built lazily per project and cached against the mtimes
of the project's index and notes files. Files marked "sens" are never read; only files that are in the
index and inside the project folder can be read.
"""
import bisect
import heapq
import math
import posixpath
import re
import threading
from functools import lru_cache
from pathlib import Path

from . import config, index

KINDS = ("section", "file", "function", "route", "dependency")
KIND_CODE = {k: i for i, k in enumerate(KINDS)}
KIND_PRIOR = (1.15, 0.9, 1.0, 1.0, 0.8)
# field codes (low 4 bits of a posting) and their weights
F_NAME, F_PARENT, F_SIG, F_PATH, F_BASE, F_PURPOSE, F_TAGS, F_FNSUM, F_CONN, F_GOTCHA, F_SECID, F_ROUTE, F_DEP, \
    F_FNNOTE = range(14)
WEIGHT = (4.0, 1.5, 0.5, 2.0, 3.5, 2.0, 2.5, 1.2, 1.0, 0.8, 2.5, 3.5, 3.5, 1.6)
FIELD_LABEL = ("name", "class", "signature", "path", "file name", "notes", "tags", "function notes", "connectors",
               "gotchas", "section path", "route", "dependency", "function notes")
STOP = frozenset("""the an of in on to is are was were be been where what which who whom how does do did for and or
with from this that these those it its me my show find about into by as at we you can used use implemented
implement handled there their then than""".split())
_TOK = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")
_ALNUM = re.compile(r"[^a-z0-9]+")
MAX_FILE_READ = 8_000_000
LRU_PROJECTS = 8

_lock = threading.RLock()
_CACHE = {}      # project -> _PI
_PROJ = {}       # project -> (index mtime, proj, extras); small LRU
_GDF = {"key": None, "df": {}, "n": 1}


# ---------------------------------------------------------------- text
def _stem(w):
    if len(w) > 5 and w.endswith("ing"):
        w = w[:-3]
    elif len(w) > 4 and w.endswith("ed"):
        w = w[:-2]
    elif len(w) > 4 and w.endswith("es"):
        w = w[:-2]
    elif len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
        w = w[:-1]
    if len(w) > 3 and w.endswith("e"):
        w = w[:-1]
    return w


@lru_cache(maxsize=200_000)
def _tok(text):
    """-> tuple of distinct stemmed lowercase tokens of an identifier, path or sentence."""
    out = []
    for t in _TOK.findall(text):
        t = t.lower()
        if len(t) > 1 or t.isdigit():
            s = _stem(t)
            if s not in out:
                out.append(s)
    return tuple(out)


def _nk(text):
    return _ALNUM.sub("", text.lower())


def _query(q):
    words = [t.lower() for t in _TOK.findall(q or "")]
    words = [w for w in words if len(w) > 1 or w.isdigit()]
    content = [w for w in words if w not in STOP] or words
    stems, shown = [], []
    for w in content:
        s = _stem(w)
        if s not in stems:
            stems.append(s)
            shown.append(w)
    keys = {k for k in (_nk(q or ""), "".join(content)) if len(k) >= 2}
    return stems, shown, keys


# ---------------------------------------------------------------- per-project structures
def _names():
    try:
        return sorted(p.stem for p in config.INDEX_DIR.glob("*.json"))
    except OSError:
        return []


def _mtime(path):
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return 0


def _key(name):
    return (_mtime(config.INDEX_DIR / f"{name}.json"), _mtime(config.CARDS_DIR / f"{name}.json"))


class _PI:
    """Search structures of one project."""

    def __init__(self, name, key):
        self.name, self.key = name, key
        self.docs = []      # (kind, fi, si, secidx, name, line, detail)
        self.post = {}      # stem -> [doc << 4 | field]
        self.exact = {}     # name key -> [doc]
        self.sorted = []    # [(name key, doc)] for prefix lookups
        self.vocab = []
        self.paths = []
        self.secs = []


def _build(name, proj, cards, key):
    pi = _PI(name, key)
    files, secs = proj["files"], proj["sections"]
    pi.paths = [f["p"] for f in files]
    pi.secs = [s["id"] for s in secs]
    sec_of = {}
    for i, s in enumerate(secs):
        for fi in s["files"]:
            sec_of[fi] = i
    docs, post, exact, names = pi.docs, pi.post, pi.exact, []

    def add(rec, fields, keys):
        d = len(docs)
        docs.append(rec)
        best = {}
        for text, fc in fields:
            for t in _tok(text):
                if WEIGHT[fc] > WEIGHT[best.get(t, F_SIG)] or t not in best:
                    best[t] = fc
        for t, fc in best.items():
            post.setdefault(t, []).append(d << 4 | fc)
        for k in keys:
            if k:
                exact.setdefault(k, []).append(d)
                names.append((k, d))

    for si, sec in enumerate(secs):
        card = cards.get(sec["id"]) or {}
        fn = card.get("functions") or []
        fields = [(sec["id"], F_SECID), (card.get("purpose", ""), F_PURPOSE),
                  (" ".join([card.get("category", "")] + list(card.get("tags") or [])), F_TAGS),
                  (" ".join(f"{x.get('name', '')} {x.get('summary', '')}" for x in fn), F_FNSUM),
                  (" ".join(f"{c.get('target', '')} {c.get('how', '')}" for c in card.get("connectors") or []), F_CONN),
                  (" ".join(card.get("gotchas") or []), F_GOTCHA)]
        last = sec["id"].replace(" [tests]", "").rsplit("/", 1)[-1]
        detail = (card.get("purpose") or "")[:160] or f"{len(sec['files'])} files, {sec['fns']} functions"
        add((0, -1, -1, si, sec["id"], None, detail), fields, {_nk(sec["id"]), _nk(last)})

    for fi, f in enumerate(files):
        base = posixpath.basename(f["p"])
        add((1, fi, -1, sec_of.get(fi, -1), base, None, f"{f['lang']}, {f['lines']} lines"),
            [(posixpath.dirname(f["p"]), F_PATH), (base, F_BASE)],
            {_nk(posixpath.splitext(base)[0]), _nk(base), _nk(f["p"])})
        for r in f["ht"]["r"]:
            add((3, fi, -1, sec_of.get(fi, -1), r, None, "route"), [(r, F_ROUTE)], {_nk(r)})
        notes = {}
        card = cards.get(secs[sec_of[fi]]["id"]) if fi in sec_of else None
        for x in (card or {}).get("functions") or []:
            notes.setdefault(x.get("name"), x.get("summary", ""))
        for si, s in enumerate(f["sy"]):
            if s["k"] == "module":
                continue
            disp = (s["p"] + "." if s["p"] else "") + s["n"]
            fields = [(s["n"], F_NAME), (s["p"] or "", F_PARENT), ((s["s"] or "")[:160], F_SIG)]
            if s["n"] in notes:
                fields.append((notes[s["n"]], F_FNNOTE))
            add((2, fi, si, sec_of.get(fi, -1), disp, s["l"], (s["s"] or "")[:120]), fields, {_nk(s["n"])})
    for dep, n in (proj.get("ext") or {}).items():
        add((4, -1, -1, -1, dep, None, f"used in {n} files"), [(dep, F_DEP)], {_nk(dep)})
    names.sort()
    pi.sorted = names
    pi.vocab = sorted(post)
    return pi


def _extras(proj):
    """Lookup tables for connection queries."""
    files = proj["files"]
    ex = {"by_path": {f["p"]: i for i, f in enumerate(files)}, "sec_of": {}, "cin": {}, "cout": {}, "iin": {},
          "iout": {}, "hin": {}, "hout": {}}
    for i, s in enumerate(proj["sections"]):
        for fi in s["files"]:
            ex["sec_of"][fi] = i
    e = proj["edges"]
    for a, b, c, d in e["calls"]:
        ex["cout"].setdefault((a, b), []).append((c, d))
        ex["cin"].setdefault((c, d), []).append((a, b))
    for a, b in e["imports"]:
        ex["iout"].setdefault(a, []).append(b)
        ex["iin"].setdefault(b, []).append(a)
    for a, b, p in e["http"]:
        ex["hout"].setdefault(a, []).append((b, p))
        ex["hin"].setdefault(b, []).append((a, p))
    return ex


def _project(name):
    """-> (proj, extras) for an indexed project, or (None, None)."""
    with _lock:
        mt = _mtime(config.INDEX_DIR / f"{name}.json")
        hit = _PROJ.pop(name, None)
        if hit and hit[0] == mt:
            _PROJ[name] = hit
            return hit[1], hit[2]
    proj = index.load_project(name)
    if not proj:
        return None, None
    ex = _extras(proj)
    with _lock:
        _PROJ[name] = (mt, proj, ex)
        while len(_PROJ) > LRU_PROJECTS:
            _PROJ.pop(next(iter(_PROJ)))
    return proj, ex


def _structure(name):
    key = _key(name)
    with _lock:
        pi = _CACHE.get(name)
        if pi and pi.key == key:
            return pi
    proj = index.load_project(name)
    if not proj:
        return None
    pi = _build(name, proj, index.load_cards(name), key)
    with _lock:
        _CACHE[name] = pi
    return pi


def _structures(project=None):
    names = _names()
    if project:
        names = [n for n in names if n == project]
    out = [pi for pi in (_structure(n) for n in names) if pi]
    with _lock:
        for gone in set(_CACHE) - set(_names()):
            _CACHE.pop(gone, None)
    return out


def _global_df(pis):
    key = tuple((p.name, p.key) for p in pis)
    with _lock:
        if _GDF["key"] == key:
            return _GDF["df"], _GDF["n"]
    df, n = {}, 0
    for p in pis:
        n += len(p.docs)
        for t, lst in p.post.items():
            df[t] = df.get(t, 0) + len(lst)
    with _lock:
        _GDF.update(key=key, df=df, n=max(n, 1))
    return df, max(n, 1)


# ---------------------------------------------------------------- search
def _score(pi, stems, shown, keys, df, n, kindset, want):
    st = {}  # doc -> [score, qmask, fmask, tag]
    nq = len(stems)
    vocab, post = pi.vocab, pi.post
    for qi, s in enumerate(stems):
        toks = [(s, 1.0)]
        if len(s) >= 3:
            i = bisect.bisect_left(vocab, s)
            c = 0
            while i < len(vocab) and vocab[i].startswith(s) and c < 40:
                if vocab[i] != s:
                    toks.append((vocab[i], 0.55))
                    c += 1
                i += 1
        best = {}
        for t, fac in toks:
            lst = post.get(t)
            if not lst:
                continue
            idf = math.log(1 + n / df.get(t, 1))
            for p in lst:
                v = idf * WEIGHT[p & 15] * fac
                cur = best.get(p >> 4)
                if cur is None or v > cur[0]:
                    best[p >> 4] = (v, p & 15)
        for d, (v, fc) in best.items():
            e = st.get(d)
            if e is None:
                st[d] = [v, 1 << qi, 1 << fc, ""]
            else:
                e[0] += v
                e[1] |= 1 << qi
                e[2] |= 1 << fc
    for d, e in st.items():
        e[0] *= (bin(e[1]).count("1") / nq) ** 1.5 * KIND_PRIOR[pi.docs[d][0]]
    for k in keys:
        for d in pi.exact.get(k, ()):
            e = st.setdefault(d, [0.0, 0, 0, ""])
            e[0] += 60 * KIND_PRIOR[pi.docs[d][0]]
            e[3] = "exact name"
        if len(k) >= 3:
            i = bisect.bisect_left(pi.sorted, (k, -1))
            c = 0
            while i < len(pi.sorted) and pi.sorted[i][0].startswith(k) and c < 60:
                nk, d = pi.sorted[i]
                i += 1
                if nk == k:
                    continue
                e = st.setdefault(d, [0.0, 0, 0, ""])
                if not e[3]:
                    e[0] += (14 + 14 * len(k) / len(nk)) * KIND_PRIOR[pi.docs[d][0]]
                    e[3] = "name starts with query"
                c += 1
    out = []
    for d, e in st.items():
        if pi.docs[d][0] in kindset:
            out.append((e[0], d, e))
    return heapq.nlargest(want, out, key=lambda x: x[0])


def _why(e, shown):
    parts = []
    if e[3]:
        parts.append(e[3])
    words = [w for i, w in enumerate(shown) if e[1] >> i & 1]
    if words:
        fields = sorted((fc for fc in range(14) if e[2] >> fc & 1), key=lambda fc: -WEIGHT[fc])
        labels = []
        for fc in fields:
            if FIELD_LABEL[fc] not in labels:
                labels.append(FIELD_LABEL[fc])
        parts.append("'" + " ".join(words) + "' in " + ", ".join(labels[:3]))
    return "; ".join(parts)


def search(query, project=None, kinds=None, limit=30):
    """Ranked matches across the index. -> [{kind, project, section, file, name, line, score, why, detail}]"""
    stems, shown, keys = _query(query)
    if not stems:
        return []
    if isinstance(kinds, str):
        kinds = [k for k in re.split(r"[,\s]+", kinds) if k]
    kindset = {KIND_CODE[k] for k in (kinds or ()) if k in KIND_CODE} or set(range(len(KINDS)))
    limit = max(1, min(int(limit or 30), 200))
    pis = _structures(project)
    if not pis:
        return []
    df, n = _global_df(pis)
    cands = []
    for pi in pis:
        for score, d, e in _score(pi, stems, shown, keys, df, n, kindset, limit * 4):
            cands.append((score, pi, d, e))
    cands.sort(key=lambda c: -c[0])
    chosen, seen = [], set()
    if len(kindset) > 1:  # keep every kind visible: the best few of each first
        floor = max(2, limit // 6)
        per = {}
        for c in cands:
            k = c[1].docs[c[2]][0]
            if per.get(k, 0) < floor and len(chosen) < limit:
                per[k] = per.get(k, 0) + 1
                chosen.append(c)
                seen.add((c[1].name, c[2]))
    for c in cands:
        if len(chosen) >= limit:
            break
        if (c[1].name, c[2]) not in seen:
            chosen.append(c)
    chosen.sort(key=lambda c: -c[0])
    out = []
    for score, pi, d, e in chosen:
        kind, fi, si, sec, name, line, detail = pi.docs[d]
        out.append({"kind": KINDS[kind], "project": pi.name, "section": pi.secs[sec] if sec >= 0 else None,
                    "file": pi.paths[fi] if fi >= 0 else None, "name": name, "line": line,
                    "score": round(score, 1), "why": _why(e, shown), "detail": detail})
    return out


# ---------------------------------------------------------------- connections
def _fn_ref(proj, ex, fi, si):
    f, s = proj["files"][fi], proj["files"][fi]["sy"][si]
    sec = ex["sec_of"].get(fi)
    return {"project": proj["name"], "file": f["p"], "line": s["l"], "name": (s["p"] + "." if s["p"] else "") + s["n"],
            "section": proj["sections"][sec]["id"] if sec is not None else None}


def _file_ref(proj, ex, fi, **more):
    sec = ex["sec_of"].get(fi)
    return {"project": proj["name"], "file": proj["files"][fi]["p"], "line": None, "name": proj["files"][fi]["p"],
            "section": proj["sections"][sec]["id"] if sec is not None else None, **more}


def _find_fns(proj, target):
    out = []
    for fi, f in enumerate(proj["files"]):
        for si, s in enumerate(f["sy"]):
            if s["k"] != "module" and (s["n"] == target or (s["p"] and f"{s['p']}.{s['n']}" == target)):
                out.append((fi, si))
    return out or [(fi, si) for fi, f in enumerate(proj["files"]) for si, s in enumerate(f["sy"])
                   if s["k"] != "module" and s["n"].lower() == target.lower()]


def _section_index(proj, target):
    t = target.replace("\\", "/").strip("/") or "."
    ids = [s["id"] for s in proj["sections"]]
    if t in ids:
        return ids.index(t)
    hits = [i for i, x in enumerate(ids) if x == t + " [tests]" or x.endswith("/" + t)]
    return hits[0] if len(hits) == 1 else None


def _file_index(proj, ex, target):
    t = target.replace("\\", "/").lstrip("./") if target != "." else target
    if t in ex["by_path"]:
        return ex["by_path"][t]
    hits = [i for p, i in ex["by_path"].items() if p.endswith("/" + t)]
    return hits[0] if len(hits) == 1 else None


def connections(project, target):
    """Callers and callees, imports, section links and routes for a function name, file path or section id."""
    if project not in _names():
        return {"error": f"unknown project '{project}'"}
    proj, ex = _project(project)
    if not proj:
        return {"error": f"project '{project}' is not indexed"}
    target = (target or "").strip()
    pathlike = "/" in target or "\\" in target or target == "." or bool(re.search(r"\.\w{1,5}$", target))
    order = ("section", "file", "function") if pathlike else ("function", "section", "file")
    matches = []
    for kind in order:
        if kind == "function":
            for fi, si in _find_fns(proj, target)[:8]:
                f, s = proj["files"][fi], proj["files"][fi]["sy"][si]
                matches.append({"kind": "function", **_fn_ref(proj, ex, fi, si), "signature": s["s"] or "",
                                "end_line": s["e"],
                                "callers": [_fn_ref(proj, ex, *c) for c in ex["cin"].get((fi, si), [])],
                                "callees": [_fn_ref(proj, ex, *c) for c in ex["cout"].get((fi, si), [])],
                                "routes": f["ht"]["r"]})
        elif kind == "file":
            fi = _file_index(proj, ex, target)
            if fi is not None:
                f = proj["files"][fi]
                matches.append({"kind": "file", **_file_ref(proj, ex, fi),
                                "imports": [_file_ref(proj, ex, j) for j in ex["iout"].get(fi, [])],
                                "imported_by": [_file_ref(proj, ex, j) for j in ex["iin"].get(fi, [])],
                                "routes": f["ht"]["r"], "requests": f["ht"]["c"],
                                "calls_routes_in": [_file_ref(proj, ex, j, route=p) for j, p in ex["hout"].get(fi, [])],
                                "called_over_http_by": [_file_ref(proj, ex, j, route=p) for j, p in ex["hin"].get(fi, [])],
                                "external": f.get("ext", [])})
        else:
            si = _section_index(proj, target)
            if si is not None:
                sec, ids = proj["sections"][si], [s["id"] for s in proj["sections"]]
                uses = [{"section": ids[b], "imports": im, "calls": ca, "http": ht}
                        for a, b, im, ca, ht in proj["links"] if a == si]
                used = [{"section": ids[a], "imports": im, "calls": ca, "http": ht}
                        for a, b, im, ca, ht in proj["links"] if b == si]
                files = [proj["files"][i] for i in sec["files"]]
                matches.append({"kind": "section", "project": project, "section": sec["id"], "file": None,
                                "line": None, "name": sec["id"], "uses": uses, "used_by": used,
                                "routes": sorted({r for f in files for r in f["ht"]["r"]}),
                                "external": sorted({e for f in files for e in f.get("ext", [])})})
        if matches:
            break
    res = {"project": project, "target": target, "matches": matches}
    if not matches:
        res["error"] = f"no function, file or section '{target}' in {project}"
        res["suggestions"] = [{k: r[k] for k in ("kind", "file", "name", "line")} for r in search(target, project, limit=5)]
    return res


def _loc(r):
    if r.get("file"):
        return f"{r['project']}/{r['file']}" + (f":{r['line']}" if r.get("line") else "")
    return f"{r['project']}/{r.get('section') or ''}"


def format_connections(res):
    if res.get("error") and not res.get("matches"):
        out = [res["error"]]
        for s in res.get("suggestions", []):
            out.append(f"  maybe: {s['kind']} {s['name']}" + (f"  {s['file']}:{s['line']}" if s.get("file") else ""))
        return "\n".join(out)
    out = []
    cap = 40

    def lst(label, rows, fmt):
        out.append(f"  {label} ({len(rows)}):")
        for r in rows[:cap]:
            out.append("    " + fmt(r))
        if len(rows) > cap:
            out.append(f"    ... {len(rows) - cap} more")

    for m in res["matches"]:
        if m["kind"] == "function":
            out.append(f"function {_loc(m)}  {m['name']}  (section {m['section']}, to line {m['end_line']})")
            if m["signature"]:
                out.append(f"  {m['signature']}")
            lst("called by", m["callers"], lambda r: f"{_loc(r)}  {r['name']}")
            lst("calls", m["callees"], lambda r: f"{_loc(r)}  {r['name']}")
            if m["routes"]:
                out.append("  routes in file: " + ", ".join(m["routes"][:12]))
        elif m["kind"] == "file":
            out.append(f"file {_loc(m)}  (section {m['section']})")
            lst("imports", m["imports"], lambda r: _loc(r))
            lst("imported by", m["imported_by"], lambda r: _loc(r))
            if m["routes"]:
                out.append("  defines routes: " + ", ".join(m["routes"][:12]))
            if m["requests"]:
                out.append("  requests: " + ", ".join(m["requests"][:12]))
            if m["calls_routes_in"]:
                lst("http client of", m["calls_routes_in"], lambda r: f"{_loc(r)}  {r['route']}")
            if m["called_over_http_by"]:
                lst("http served to", m["called_over_http_by"], lambda r: f"{_loc(r)}  {r['route']}")
            if m["external"]:
                out.append("  external: " + ", ".join(m["external"][:20]))
        else:
            out.append(f"section {m['project']}/{m['section']}")
            lst("uses", m["uses"], lambda r: f"{r['section']}  (imports {r['imports']}, calls {r['calls']}, http {r['http']})")
            lst("used by", m["used_by"], lambda r: f"{r['section']}  (imports {r['imports']}, calls {r['calls']}, http {r['http']})")
            if m["routes"]:
                out.append("  routes: " + ", ".join(m["routes"][:20]))
            if m["external"]:
                out.append("  external: " + ", ".join(m["external"][:30]))
    return "\n".join(out)


# ---------------------------------------------------------------- reading files
def _rec_for(project, path):
    """-> (proj, file record, absolute path) or (None, None, error message)."""
    if project not in _names():
        return None, None, f"unknown project '{project}'"
    proj, ex = _project(project)
    if not proj:
        return None, None, f"project '{project}' is not indexed"
    rel = (path or "").replace("\\", "/").lstrip("/")
    fi = ex["by_path"].get(rel)
    if fi is None:
        return None, None, f"'{path}' is not an indexed file of {project}"
    rec = proj["files"][fi]
    if rec.get("sens"):
        return None, None, "contents hidden: this file may hold credentials"
    if rec.get("skip") in ("binary", "minified or generated") or rec["size"] > MAX_FILE_READ:
        return None, None, f"not readable here ({rec.get('skip') or 'too large'})"
    root = Path(proj["root"]).resolve()
    full = (root / rel).resolve()
    if root not in full.parents:
        return None, None, "path is outside the project folder"
    return proj, rec, full


def _lines(full):
    with open(full, encoding="utf-8", errors="replace") as f:
        return f.read().split("\n")


def read_file(project, path, start=1, end=None, max_lines=400):
    """Lines of an indexed, non-sensitive file. -> {project, path, start, end, total, text} or {error}."""
    proj, rec, full = _rec_for(project, path)
    if proj is None:
        return {"error": full}
    try:
        lines = _lines(full)
    except OSError as e:
        return {"error": f"cannot read file: {e.__class__.__name__}"}
    total = len(lines)
    start = max(1, int(start or 1))
    max_lines = max(1, min(int(max_lines or 400), 2000))
    end = min(total, int(end) if end else start + max_lines - 1, start + max_lines - 1)
    return {"project": project, "path": rec["p"], "start": start, "end": end, "total": total,
            "text": "\n".join(lines[start - 1:end])}


# ---------------------------------------------------------------- notes text
def section_text(project, section, max_fns=150):
    """One section as text: notes, connectors, files and functions."""
    if project not in _names():
        return f"unknown project '{project}'"
    proj, ex = _project(project)
    si = _section_index(proj, section) if proj else None
    if si is None:
        ids = [s["id"] for s in (proj or {}).get("sections", [])]
        near = [i for i in ids if section.lower().strip("/") in i.lower()][:8]
        return f"no section '{section}' in {project}" + (f"; similar: {', '.join(near)}" if near else "")
    sec = proj["sections"][si]
    cards = index.load_cards(project)
    card = cards.get(sec["id"])
    state = index.section_status(proj, cards)[sec["id"]]["state"]
    out = [f"{project}/{sec['id']}  [notes {state}]  {len(sec['files'])} files, {sec['fns']} functions, "
           f"{sec['lines']} lines, {', '.join(sec['langs'])}"]
    if card:
        out.append(f"category: {card.get('category')}   tags: {', '.join(card.get('tags') or [])}")
        out.append(f"purpose: {card.get('purpose')}")
        for g in card.get("gotchas") or []:
            out.append(f"gotcha: {g}")
        for c in card.get("connectors") or []:
            out.append(f"connector: {c.get('target')}: {c.get('how')}")
    ids = [s["id"] for s in proj["sections"]]
    for label, mine, other in (("uses", 0, 1), ("used by", 1, 0)):
        for row in proj["links"]:
            if row[mine] == si:
                out.append(f"{label}: {ids[row[other]]}  (imports {row[2]}, calls {row[3]}, http {row[4]})")
    notes = {x.get("name"): x.get("summary") for x in (card or {}).get("functions", [])}
    shown = 0
    for fi in sec["files"]:
        f = proj["files"][fi]
        out.append(f"\n{f['p']}  ({f['lines']} lines{', ' + f['skip'] if f['skip'] else ''}"
                   f"{', contents hidden' if f.get('sens') else ''})")
        for s in f["sy"]:
            if s["k"] == "module":
                continue
            if shown >= max_fns:
                continue
            shown += 1
            out.append(f"  {s['l']:5}  {(s['p'] + '.' if s['p'] else '') + s['n']}"
                       + (f"  - {notes[s['n']]}" if s["n"] in notes else ""))
    if sec["fns"] > shown:
        out.append(f"\n... {sec['fns'] - shown} more functions; use search_code or find_connections")
    return "\n".join(out)


def projects_text():
    ws = index.load_workspace() or {"projects": []}
    out = []
    for p in ws["projects"]:
        out.append(f"{p['name']}  {p['files']} files, {p['fns']} functions, {p['sections']} sections, "
                   f"{', '.join(sorted(p['langs']))}; notes: {p['fresh']} fresh, {p['stale']} stale, {p['unmapped']} unmapped")
    return "\n".join(out) or "no projects indexed"


# ---------------------------------------------------------------- context bundle
def context(query, project=None, budget_chars=24000):
    """The most relevant notes, function source and file paths for a task, as one markdown block."""
    budget = max(2000, min(int(budget_chars or 24000), 400_000))
    res = search(query, project, limit=80)
    out = {"query": query, "sections": [], "functions": [], "files": [], "text": "", "chars": 0}
    if not res:
        out["text"] = f"# Context for: {query}\n\nNothing in the index matched.\n"
        out["chars"] = len(out["text"])
        return out
    agg = {}
    for r in res:
        if r["section"] is None:
            continue
        k = (r["project"], r["section"])
        agg[k] = agg.get(k, 0) + r["score"] * (1.0 if r["kind"] == "section" else 0.5)
    n_sec = max(1, min(5, budget // 6000))
    top_secs = [k for k, _ in sorted(agg.items(), key=lambda kv: -kv[1])[:n_sec]]
    parts = [f"# Context for: {query}",
             "Built from the last index; line numbers can drift after edits. Source below is from disk now.\n"]
    used = len(parts[0]) + len(parts[1])
    note_cap = int(budget * 0.4)
    hit_fns = {}
    for r in res:
        if r["kind"] == "function":
            hit_fns.setdefault((r["project"], r["section"]), []).append(r["name"].rsplit(".", 1)[-1])
    parts.append("## Sections")
    for pname, sid in top_secs:
        cards = index.load_cards(pname)
        card = cards.get(sid) or {}
        proj, ex = _project(pname)
        if not proj:
            continue
        si = _section_index(proj, sid)
        sec = proj["sections"][si]
        lines = [f"### {pname}/{sid}" + (f"  [{card['category']}]" if card.get("category") else ""),
                 card.get("purpose") or f"(no notes yet) {len(sec['files'])} files, {sec['fns']} functions"]
        if card.get("tags"):
            lines.append("tags: " + ", ".join(card["tags"]))
        for g in (card.get("gotchas") or [])[:3]:
            lines.append(f"- gotcha: {g[:300]}")
        want = set(hit_fns.get((pname, sid), []))
        fnotes = sorted(card.get("functions") or [], key=lambda x: x.get("name") not in want)[:8]
        for x in fnotes:
            lines.append(f"- {x.get('name')}: {(x.get('summary') or '')[:200]}")
        for c in (card.get("connectors") or [])[:5]:
            lines.append(f"- connects to {c.get('target')}: {(c.get('how') or '')[:160]}")
        block = "\n".join(lines) + "\n"
        if used + len(block) > note_cap and out["sections"]:
            break
        parts.append(block)
        used += len(block)
        out["sections"].append({"project": pname, "section": sid, "category": card.get("category"),
                                "purpose": (card.get("purpose") or "")[:200]})

    reserve = 1800
    parts.append("## Functions")
    used += 14
    for r in res:
        if r["kind"] != "function" or len(out["functions"]) >= 10:
            continue
        room = budget - used - reserve
        if room < 500:
            break
        proj, ex = _project(r["project"])
        fi = ex["by_path"].get(r["file"]) if ex else None
        if fi is None:
            continue
        rec = proj["files"][fi]
        sym = next((s for s in rec["sy"] if s["l"] == r["line"] and s["n"] == r["name"].rsplit(".", 1)[-1]), None)
        if sym is None or any(f["file"] == r["file"] and f["project"] == r["project"] and f["line"] == r["line"]
                              for f in out["functions"]):
            continue
        head = f"### {r['project']}/{r['file']}:{r['line']}  {r['name']}"
        if rec.get("sens"):
            block = head + "\n(contents hidden: this file may hold credentials)\n"
        else:
            _, _, full = _rec_for(r["project"], r["file"])
            try:
                src = _lines(full)
            except (OSError, TypeError):
                continue
            end = min(sym["e"], sym["l"] + (40 if sym["k"] == "class" else 80) - 1)
            body = "\n".join(src[sym["l"] - 1:end])
            cap = min(3500, room - len(head) - 40)
            clipped = len(body) > cap or end < sym["e"]
            body = body[:cap].rstrip()
            block = f"{head}\n```{rec['lang']}\n{body}\n```" + ("\n(clipped; use read_file for the rest)" if clipped else "") + "\n"
        parts.append(block)
        used += len(block)
        out["functions"].append({"project": r["project"], "file": r["file"], "name": r["name"], "line": r["line"],
                                 "chars": len(block)})

    seen = set()
    flist = []
    for r in res:
        if r["file"] and (r["project"], r["file"]) not in seen and len(flist) < 15:
            seen.add((r["project"], r["file"]))
            flist.append((r["project"], r["file"]))
    for pname, sid in top_secs[:2]:
        proj, ex = _project(pname)
        si = _section_index(proj, sid) if proj else None
        for fi in (proj["sections"][si]["files"] if si is not None else [])[:6]:
            k = (pname, proj["files"][fi]["p"])
            if k not in seen and len(flist) < 20:
                seen.add(k)
                flist.append(k)
    parts.append("## Files")
    for pname, path in flist:
        proj, ex = _project(pname)
        rec = proj["files"][ex["by_path"][path]]
        line = f"- {pname}/{path}  ({rec['lines']} lines)"
        if used + len(line) + 1 > budget:
            break
        parts.append(line)
        used += len(line) + 1
        out["files"].append({"project": pname, "path": path})
    out["text"] = "\n".join(parts) + "\n"
    out["chars"] = len(out["text"])
    return out


# ---------------------------------------------------------------- text output for CLI and MCP
def format_results(results):
    if not results:
        return "no matches"
    out = []
    tag = {"section": "sec", "file": "file", "function": "fn", "route": "route", "dependency": "dep"}
    for r in results:
        if r["kind"] == "section":
            loc = f"{r['project']}/{r['name']}"
        elif r["kind"] == "dependency":
            loc = f"{r['project']}: {r['name']}"
        elif r["kind"] == "function":
            loc = f"{r['project']}/{r['file']}:{r['line']}  {r['name']}"
        else:
            loc = f"{r['project']}/{r['file']}" + (f"  {r['name']}" if r["kind"] == "route" else "")
        extra = r.get("detail") if r["kind"] in ("section", "dependency") else ""
        out.append(f"[{tag[r['kind']]}] {loc}  ({r['score']}) {r['why']}" + (f" | {extra}" if extra else ""))
    return "\n".join(out)


# ---------------------------------------------------------------- web routes
def _int(v, default=None):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def routes(app):
    def find(app, p, ctx):
        q = (p.get("q") or "").strip()
        if not q:
            return {"query": q, "results": []}
        return {"query": q, "results": search(q, p.get("project") or None, p.get("kind") or None,
                                              _int(p.get("limit"), 30))}

    def conns(app, p, ctx):
        if not p.get("project") or not p.get("target"):
            return 400, {"error": "project and target are required"}
        res = connections(p["project"], p["target"])
        return (404, res) if res.get("error") and not res.get("matches") else res

    def ctxt(app, p, ctx):
        q = (p.get("q") or "").strip()
        if not q:
            # no query: the caller wants the owner's personal context (who is active, what has been taught),
            # which the context engine keeps at /api/context/profile
            eng = app.ext.get("context_engine")
            if eng:
                return eng.view(app, p, ctx)
            return 400, {"error": "q is required"}
        return context(q, p.get("project") or None, _int(p.get("budget"), 24000))

    def fil(app, p, ctx):
        res = read_file(p.get("project", ""), p.get("path", ""), _int(p.get("start"), 1), _int(p.get("end")))
        return (404, res) if "error" in res else res

    return {("GET", "/api/find"): find, ("GET", "/api/connections"): conns,
            ("GET", "/api/context"): ctxt, ("GET", "/api/file"): fil}


# ---------------------------------------------------------------- command line
def add_cli(subparsers):
    p = subparsers.add_parser("search", help="ranked search over sections, files, functions, routes, dependencies")
    p.add_argument("query")
    p.add_argument("--project")
    p.add_argument("--kind", help="comma list of: " + ", ".join(KINDS))
    p.add_argument("--limit", type=int, default=30)
    p = subparsers.add_parser("connections", help="callers, callees, imports and section links of a target")
    p.add_argument("project")
    p.add_argument("target", help="function name, file path or section id")
    p = subparsers.add_parser("context", help="notes and source snippets for a task, ready to paste into a prompt")
    p.add_argument("query")
    p.add_argument("--project")
    p.add_argument("--budget", type=int, default=24000)
    subparsers.add_parser("mcp", help="run the MCP server (stdio) for AI clients")

    def need(cfg):
        if index.load_workspace() is None:
            index.build_all(cfg)

    def c_search(a, cfg):
        need(cfg)
        print(format_results(search(a.query, a.project, a.kind, a.limit)))

    def c_conn(a, cfg):
        need(cfg)
        print(format_connections(connections(a.project, a.target)))

    def c_ctx(a, cfg):
        need(cfg)
        print(context(a.query, a.project, a.budget)["text"])

    def c_mcp(a, cfg):
        from . import mcp_server
        mcp_server.main()

    return {"search": c_search, "connections": c_conn, "context": c_ctx, "mcp": c_mcp}

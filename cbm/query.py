"""Read-side helpers shared by the CLI and the web API."""
from . import index


def sym_id(fi, si):
    return f"{fi}:{si}"


def project_view(proj, cards):
    """The index trimmed for the browser: no raw call names, no raw imports."""
    status = index.section_status(proj, cards)
    files = []
    for f in proj["files"]:
        files.append({
            "p": f["p"], "lang": f["lang"], "lines": f["lines"], "skip": f["skip"], "ext": f.get("ext", []),
            "sens": bool(f.get("sens")),
            "routes": f["ht"]["r"],
            "sy": [{"n": s["n"], "k": s["k"], "l": s["l"], "e": s["e"], "s": s["s"], "p": s["p"], "d": s["d"]}
                   for s in f["sy"]],
        })
    sections = []
    for sec in proj["sections"]:
        st = status[sec["id"]]
        sections.append({**sec, "state": st["state"], "changed": st["changed"], "card": cards.get(sec["id"])})
    return {"name": proj["name"], "root": proj["root"], "generated": proj["generated"], "stats": proj["stats"],
            "files": files, "sections": sections, "links": proj["links"], "edges": proj["edges"],
            "ext": proj["ext"]}


def find_symbols(name, projects=None, exact=False, limit=60):
    """-> [(project, file, symbol)] whose name matches."""
    needle = name.lower()
    out = []
    ws = index.load_workspace() or {"projects": []}
    for p in ws["projects"]:
        if projects and p["name"] not in projects:
            continue
        proj = index.load_project(p["name"])
        if not proj:
            continue
        for fi, f in enumerate(proj["files"]):
            for si, s in enumerate(f["sy"]):
                if s["k"] == "module":
                    continue
                n = s["n"].lower()
                if n == needle or (not exact and needle in n):
                    out.append((proj, fi, si, 0 if n == needle else 1))
    out.sort(key=lambda r: (r[3], r[0]["name"], r[0]["files"][r[1]]["p"]))
    return out[:limit]


def callers_callees(proj, fi, si):
    callers, callees = [], []
    for a, b, c, d in proj["edges"]["calls"]:
        if (c, d) == (fi, si):
            callers.append((a, b))
        if (a, b) == (fi, si):
            callees.append((c, d))
    return callers, callees


def fmt_sym(proj, fi, si, with_sig=True):
    f = proj["files"][fi]
    s = f["sy"][si]
    name = (s["p"] + "." if s["p"] else "") + s["n"]
    loc = f"{proj['name']}/{f['p']}:{s['l']}"
    return f"{loc}  {name}" + (f"  — {s['s']}" if with_sig and s["s"] else "")


def section_of(proj, fi):
    return next(i for i, s in enumerate(proj["sections"]) if fi in s["files"])


def section_neighbors(proj, sidx):
    out_, in_ = [], []
    for a, b, im, ca, ht in proj["links"]:
        if a == sidx:
            out_.append((proj["sections"][b]["id"], im, ca, ht))
        elif b == sidx:
            in_.append((proj["sections"][a]["id"], im, ca, ht))
    return out_, in_

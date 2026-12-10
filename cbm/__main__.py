"""Codebase Manager command line.

  python cbm.py index [project ...] [--force]   rebuild the structural index (no model tokens)
  python cbm.py status                          sections whose notes are missing or out of date
  python cbm.py map [project]                   the categorised map: every section and what it is for
  python cbm.py find <name> [--project P]       where a function or class is defined
  python cbm.py callers <name> [--project P]    who calls it, and what it calls
  python cbm.py section <project> <dir>         one section in full: notes, files, functions, connectors
  python cbm.py sync [project] [--limit N] [--model M] [--stale-only]
                                                send agents to refresh missing or out-of-date notes
  python cbm.py brief <project> <dir>           print the agent brief for a section (to run it yourself)
  python cbm.py note <project> <dir> <file.json> [--model NAME]
                                                store notes written outside the built-in agent runner
  python cbm.py serve [--port N]                the interactive manager in a browser
"""
import argparse
import json
import sys
import time

from . import config, index, query


def _need_index(cfg):
    if index.load_workspace() is None:
        print("No index yet; building it now...", file=sys.stderr)
        index.build_all(cfg)
    return index.load_workspace()


def cmd_index(a, cfg):
    t = time.time()
    ws, log = index.build_all(cfg, only=set(a.projects) or None, force=a.force)
    for p in ws["projects"]:
        print(f"{p['name']:28} {p['files']:5} files {p['fns']:6} functions {p['sections']:4} sections"
              f"   notes: {p['fresh']} fresh, {p['stale']} stale, {p['unmapped']} unmapped")
    for e in log:
        print(f"changed in {e['project']}: +{len(e['added'])} ~{len(e['modified'])} -{len(e['removed'])}")
    print(f"indexed in {time.time() - t:.1f}s")


def cmd_status(a, cfg):
    ws = _need_index(cfg)
    for p in ws["projects"]:
        proj = index.load_project(p["name"])
        status = index.section_status(proj, index.load_cards(p["name"]))
        rows = [(sid, s) for sid, s in status.items() if s["state"] != "fresh"]
        if not rows:
            continue
        print(f"{p['name']}: {p['stale']} stale, {p['unmapped']} unmapped of {p['sections']} sections")
        for sid, s in rows:
            if s["state"] == "stale":
                print(f"  stale     {sid}  ({', '.join(s['changed'][:4])}{' ...' if len(s['changed']) > 4 else ''})")
        if a.verbose:
            for sid, s in rows:
                if s["state"] == "unmapped":
                    print(f"  unmapped  {sid}")


def cmd_map(a, cfg):
    ws = _need_index(cfg)
    for p in ws["projects"]:
        if a.project and p["name"] != a.project:
            continue
        proj = index.load_project(p["name"])
        cards = index.load_cards(p["name"])
        status = index.section_status(proj, cards)
        print(f"# {p['name']}  ({p['files']} files, {p['fns']} functions; {', '.join(sorted(p['langs']))})")
        for sec in proj["sections"]:
            card = cards.get(sec["id"])
            flag = {"fresh": "", "stale": " [notes out of date]", "unmapped": ""}[status[sec["id"]]["state"]]
            what = f"[{card['category']}] {card['purpose']}" if card else "(no notes yet)"
            print(f"  {sec['id']}  ({len(sec['files'])} files, {sec['fns']} fns){flag}: {what}")
        print()


def cmd_find(a, cfg):
    _need_index(cfg)
    hits = query.find_symbols(a.name, [a.project] if a.project else None, exact=a.exact)
    if not hits:
        print(f"no function or class matching '{a.name}'")
    for proj, fi, si, _ in hits:
        print(query.fmt_sym(proj, fi, si))


def cmd_callers(a, cfg):
    _need_index(cfg)
    hits = [h for h in query.find_symbols(a.name, [a.project] if a.project else None, exact=True)]
    if not hits:
        print(f"no function named exactly '{a.name}'")
    for proj, fi, si, _ in hits:
        callers, callees = query.callers_callees(proj, fi, si)
        print(query.fmt_sym(proj, fi, si))
        print(f"  called by ({len(callers)}):")
        for c in callers:
            print("    " + query.fmt_sym(proj, *c, with_sig=False))
        print(f"  calls ({len(callees)}):")
        for c in callees:
            print("    " + query.fmt_sym(proj, *c, with_sig=False))


def cmd_section(a, cfg):
    _need_index(cfg)
    proj = index.load_project(a.project)
    if not proj:
        sys.exit(f"unknown project '{a.project}'")
    sid = _sid(a.dir)
    sidx = next((i for i, s in enumerate(proj["sections"]) if s["id"] == sid), None)
    if sidx is None:
        sys.exit(f"no section '{sid}' in {a.project}; try: python cbm.py map {a.project}")
    sec = proj["sections"][sidx]
    card = index.load_cards(a.project).get(sid)
    state = index.section_status(proj, index.load_cards(a.project))[sid]
    print(f"{a.project}/{sid}  [{state['state']}]")
    if card:
        print(f"category: {card['category']}   tags: {', '.join(card.get('tags', []))}")
        print(f"purpose: {card['purpose']}")
        for g in card.get("gotchas", []):
            print(f"note: {g}")
    notes = {f["name"]: f["summary"] for f in (card or {}).get("functions", [])}
    out_, in_ = query.section_neighbors(proj, sidx)
    for label, rows in (("uses", out_), ("used by", in_)):
        for other, im, ca, ht in rows:
            print(f"{label}: {other}  (imports {im}, calls {ca}, http {ht})")
    for fi in sec["files"]:
        f = proj["files"][fi]
        print(f"\n{f['p']}  ({f['lines']} lines{', ' + f['skip'] if f['skip'] else ''})")
        for s in f["sy"]:
            if s["k"] == "module":
                continue
            name = (s["p"] + "." if s["p"] else "") + s["n"]
            print(f"  {s['l']:5}  {name}" + (f"  — {notes[s['n']]}" if s["n"] in notes else ""))


def cmd_sync(a, cfg):
    from . import agents
    _need_index(cfg)
    index.build_all(cfg)
    jobs = agents.plan(cfg, project=a.project, stale_only=a.stale_only, limit=a.limit)
    if not jobs:
        print("every section's notes are up to date")
        return
    print(f"sending agents to {len(jobs)} section(s) with model '{a.model or cfg['agent_model']}'")
    done = agents.run_blocking(cfg, jobs, model=a.model, on_update=lambda j: print(
        f"  {j['state']:8} {j['project']}/{j['section']}" + (f"  ({j['error']})" if j.get("error") else "")))
    ok = sum(1 for j in done if j["state"] == "done")
    cost = sum(j.get("cost_usd") or 0 for j in done)
    print(f"{ok}/{len(done)} sections updated, reported cost ${cost:.3f}")


def _sid(d):
    return d.replace("\\", "/").strip("/") or "."


def cmd_brief(a, cfg):
    from . import agents
    proj, sec, prompt, _ = agents.prepare(cfg, a.project, _sid(a.dir))
    agents.record_brief(proj, sec)
    # Printed last on stdout: a stderr line lands in an unpredictable place once the two are merged.
    print(prompt)
    print(f"\n[brief recorded for {a.project}/{sec['id']} at hash {sec['h']}; store the result with "
          f"`cbm.py note {a.project} \"{sec['id']}\" <file.json>`]")


def cmd_note(a, cfg):
    from . import agents
    index.build_all(cfg, only={a.project})
    proj = index.load_project(a.project)
    sec = next((s for s in (proj or {}).get("sections", []) if s["id"] == _sid(a.dir)), None)
    if sec is None:
        sys.exit(f"no section '{_sid(a.dir)}' in {a.project}")
    with open(a.file, encoding="utf-8") as f:
        note = json.load(f)
    # Notes are dated to the brief they were written from, when one was issued in the last day.
    card = agents.store(proj, sec, note, a.model, seen=agents.recorded_brief(a.project, sec["id"]))
    index.build_all(cfg, only={a.project})  # refresh the fresh/stale counts
    print(f"stored notes for {a.project}/{sec['id']}: [{card['category']}] {card['purpose'][:100]}")


def cmd_serve(a, cfg):
    from . import server
    server.serve(cfg, port=a.port or cfg["port"])


def main(argv=None):
    ap = argparse.ArgumentParser(prog="cbm", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("index"); p.add_argument("projects", nargs="*"); p.add_argument("--force", action="store_true")
    p = sub.add_parser("status"); p.add_argument("-v", "--verbose", action="store_true")
    p = sub.add_parser("map"); p.add_argument("project", nargs="?")
    p = sub.add_parser("find"); p.add_argument("name"); p.add_argument("--project"); p.add_argument("--exact", action="store_true")
    p = sub.add_parser("callers"); p.add_argument("name"); p.add_argument("--project")
    p = sub.add_parser("section"); p.add_argument("project"); p.add_argument("dir")
    p = sub.add_parser("sync"); p.add_argument("project", nargs="?"); p.add_argument("--limit", type=int, default=10)
    p.add_argument("--model"); p.add_argument("--stale-only", action="store_true")
    p = sub.add_parser("brief"); p.add_argument("project"); p.add_argument("dir")
    p = sub.add_parser("note"); p.add_argument("project"); p.add_argument("dir"); p.add_argument("file")
    p.add_argument("--hash", help=argparse.SUPPRESS)  # accepted for old briefs; the brief record is used
    p.add_argument("--model", default="session")
    p = sub.add_parser("serve"); p.add_argument("--port", type=int)
    extra = {}
    for modname in ("search", "dispatch", "studio", "talk", "persona", "workroom", "elevate", "keep", "security", "appupdate", "harness", "desk", "programs", "spaice_sync"):  # feature modules may add subcommands
        try:
            mod = __import__("cbm." + modname, fromlist=["add_cli"])
        except ImportError:
            continue
        if hasattr(mod, "add_cli"):
            extra.update(mod.add_cli(sub) or {})
    a = ap.parse_args(argv)
    cfg = config.load()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    commands = {"index": cmd_index, "status": cmd_status, "map": cmd_map, "find": cmd_find,
                "callers": cmd_callers, "section": cmd_section, "sync": cmd_sync, "brief": cmd_brief,
                "note": cmd_note, "serve": cmd_serve, **extra}
    try:
        commands[a.cmd](a, cfg)
    except RuntimeError as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()

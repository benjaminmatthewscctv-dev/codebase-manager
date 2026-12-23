"""Agents keep the written notes in step with the code.

The structural index is free and always current. What needs a model is the
meaning: what a section is for, which category it belongs to, what its key
functions do. Each section's notes record the content hash they were written
against, so a section is "stale" the moment any of its files change. An agent
is a headless, read-only `claude -p` run over one section; it returns notes as
JSON and this module stores them. Agents never write to the codebase.
"""
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import config, index, query

CATEGORIES = ["firmware", "hardware-driver", "protocol-comms", "server-api", "data-pipeline", "ui",
              "mobile-app", "ml-vision", "storage", "build-deploy", "tooling-scripts", "tests", "config",
              "docs-examples", "vendor-third-party", "other"]
INLINE_BYTES = 48_000        # sections up to this size are pasted into the prompt: one turn, no tools
DIGEST_CHARS = 14_000
NOTE_SCHEMA = {
    "type": "object",
    "properties": {
        "purpose": {"type": "string"},
        "category": {"type": "string", "enum": CATEGORIES},
        "tags": {"type": "array", "items": {"type": "string"}},
        "functions": {"type": "array", "items": {
            "type": "object",
            "properties": {"name": {"type": "string"}, "summary": {"type": "string"}},
            "required": ["name", "summary"]}},
        "connectors": {"type": "array", "items": {
            "type": "object",
            "properties": {"target": {"type": "string"}, "how": {"type": "string"}},
            "required": ["target", "how"]}},
        "gotchas": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["purpose", "category", "tags", "functions"],
}


_claude_at = {"for": None, "until": 0.0, "path": None}


def claude_path():
    """Where the 'claude' command is, or None. Every open page asks every three seconds, and looking along PATH is
    hundreds of looks at the disk: the answer is kept for a minute (a changed PATH is looked along at once)."""
    now, asked = time.monotonic(), (os.environ.get("PATH"), shutil.which)
    if _claude_at["for"] != asked or now >= _claude_at["until"]:
        _claude_at.update({"path": shutil.which("claude"), "until": now + 60.0, "for": asked})
    return _claude_at["path"]


def _child_env():
    """Started from inside a Claude session, the CLI inherits that session's host-auth variables and
    cannot use them. Drop them so the agent runs on the CLI's own stored login, as it would from a terminal."""
    env = dict(os.environ)
    if any(k in env for k in ("CLAUDECODE", "CLAUDE_CODE_CHILD_SESSION", "CLAUDE_CODE_ENTRYPOINT")):
        env = {k: v for k, v in env.items()
               if not (k.upper().startswith("CLAUDE") or k.upper() == "ANTHROPIC_BASE_URL")}
    return env


LOGIN_HELP = "The Claude CLI is not logged in. Run `claude auth login` in a terminal, then send the agents again."


def _is_auth_error(msg):
    m = msg.lower()
    return "authenticate" in m or "oauth" in m or "/login" in m or "not logged in" in m or "invalid api key" in m


class AuthError(RuntimeError):
    pass


# ---------------------------------------------------------------- prompt
def _digest(proj, sec):
    """Compact structural facts: files, their functions, and how connected each file is."""
    weight = {}
    for a, b in proj["edges"]["imports"]:
        weight[a] = weight.get(a, 0) + 1
        weight[b] = weight.get(b, 0) + 1
    for a, _, b, _ in proj["edges"]["calls"]:
        weight[a] = weight.get(a, 0) + 1
        weight[b] = weight.get(b, 0) + 1
    order = sorted(sec["files"], key=lambda i: -weight.get(i, 0))
    lines, used = [], 0
    for i in order:
        f = proj["files"][i]
        syms = [f"{(s['p'] + '.') if s['p'] else ''}{s['n']}@{s['l']}" for s in f["sy"] if s["k"] != "module"]
        row = f"- {f['p']} ({f['lines']} lines{', SENSITIVE: do not open' if f.get('sens') else ''}): " \
            + (", ".join(syms[:40]) or "no functions")
        if len(syms) > 40:
            row += f", ... {len(syms) - 40} more"
        if used + len(row) > DIGEST_CHARS:
            lines.append(f"- ... and {len(order) - len(lines)} more files")
            break
        lines.append(row)
        used += len(row)
    return "\n".join(lines), [proj["files"][i]["p"] for i in order[:8]]


def build_prompt(proj, sec, sidx, previous, changed):
    digest, top = _digest(proj, sec)
    uses, used_by = query.section_neighbors(proj, sidx)
    ext = sorted({e for i in sec["files"] for e in proj["files"][i].get("ext", [])})
    root = Path(proj["root"])
    total = sum(proj["files"][i]["size"] for i in sec["files"])
    inline = total <= INLINE_BYTES
    parts = [
        "You are writing the notes for one section of a codebase map. The notes are read by engineers and by "
        "coding agents deciding where to look, so they must be accurate and short. Describe only what the code "
        "shows; if something is unclear, leave it out rather than guess.",
        f"Project: {proj['name']}\nSection: {sec['id']}  ({len(sec['files'])} files, {sec['fns']} functions, "
        f"{sec['lines']} lines, {', '.join(sec['langs'])})",
        "Files and functions found by static analysis (name@line), most connected first:\n" + digest,
    ]
    conn = []
    for label, rows in (("uses", uses), ("is used by", used_by)):
        for other, im, ca, ht in rows[:15]:
            conn.append(f"- {label} {other} (imports {im}, calls {ca}, http routes {ht})")
    if ext:
        conn.append("- external dependencies: " + ", ".join(ext[:40]))
    if conn:
        parts.append("Connectors found by static analysis:\n" + "\n".join(conn))
    if previous:
        keep = {k: previous.get(k) for k in ("purpose", "category", "tags", "functions", "connectors", "gotchas")}
        parts.append("Earlier notes for this section, written before these files changed: "
                     + (", ".join(changed[:20]) or "(unknown)") + "\n" + json.dumps(keep)
                     + "\nRevise them: keep what is still true, correct what the changes made wrong.")
    if inline:
        blobs = []
        for i in sec["files"]:
            f = proj["files"][i]
            if f.get("sens"):
                blobs.append(f"=== {f['p']} ===\n[contents withheld: this file may hold credentials]")
                continue
            try:
                blobs.append(f"=== {f['p']} ===\n" + (root / f["p"]).read_text(encoding="utf-8", errors="replace"))
            except OSError:
                pass
        parts.append("Source of every file in the section:\n" + "\n\n".join(blobs))
    else:
        parts.append(f"Read the code before answering. The paths above are relative to the project root, "
                     f"{root.as_posix()}/ (use full paths if that is not your working directory). Start with: " + ", ".join(top) + ". Skim the rest; you do not need "
                     "to read every file of a large section, but do not describe a file you have not opened.")
    parts.append(
        "Files marked SENSITIVE may hold credentials: never open them, and never put a key, password, token "
        "or other secret value in the notes.\n\n"
        "Return the notes as one JSON object with these keys:\n"
        "- purpose (string): one or two sentences on what this section does and why it exists.\n"
        f"- category (string): the best fit of {', '.join(CATEGORIES)}.\n"
        "- tags (array of strings): 3 to 6 short lowercase tags.\n"
        '- functions (array of {"name", "summary"}): up to 12 of the functions that matter most, each with a '
        "one-line summary. The name must match a name listed above exactly; for a dotted name such as "
        "Outer.inner either form is accepted.\n"
        '- connectors (array of {"target", "how"}): up to 8 entries on how this section interacts with a '
        "neighbouring section, device, service or protocol.\n"
        "- gotchas (array of strings): up to 4 non-obvious facts someone editing this code must know. Leave "
        "empty if there are none.")
    return "\n\n".join(parts), inline


# ---------------------------------------------------------------- one run
def _clean(note, valid_names):
    if not isinstance(note, dict) or not str(note.get("purpose", "")).strip():
        raise ValueError("agent returned no usable notes")
    cat = note.get("category") if note.get("category") in CATEGORIES else "other"
    fns = [{"name": str(f["name"])[:120], "summary": str(f["summary"])[:300]}
           for f in note.get("functions") or [] if isinstance(f, dict) and f.get("name") and f.get("summary")]
    known = [f for f in fns if f["name"] in valid_names or f["name"].split(".")[-1] in valid_names]
    return {
        "purpose": str(note["purpose"]).strip()[:600],
        "category": cat,
        "tags": [str(t)[:30] for t in (note.get("tags") or [])][:6],
        "functions": known[:12],
        "connectors": [{"target": str(c["target"])[:120], "how": str(c["how"])[:300]}
                       for c in note.get("connectors") or [] if isinstance(c, dict) and c.get("target") and c.get("how")][:8],
        "gotchas": [str(g)[:300] for g in (note.get("gotchas") or [])][:4],
    }


def _parse(stdout):
    data = json.loads(stdout)
    if isinstance(data, list):  # stream form: take the result event
        data = next((d for d in reversed(data) if isinstance(d, dict) and d.get("type") == "result"), {})
    if data.get("is_error"):
        raise RuntimeError(str(data.get("result") or data.get("subtype") or "agent error")[:300])
    note = data.get("structured_output")
    if note is None:
        text = data.get("result") or ""
        a, b = text.find("{"), text.rfind("}")
        if a < 0 or b <= a:
            raise ValueError("agent reply had no JSON")
        note = json.loads(text[a:b + 1])
    return note, data


def prepare(cfg, project, section_id):
    """Fresh structural facts and the agent brief for one section."""
    try:  # a bulk run asks for many sections of one project: re-index it at most every 45 s
        recent = time.time() - (config.INDEX_DIR / f"{project}.json").stat().st_mtime < 45
    except OSError:
        recent = False
    if not recent:
        index.build_all(cfg, only={project})
    proj = index.load_project(project)
    if proj is None:
        raise RuntimeError(f"unknown project '{project}'")
    sidx = next((i for i, s in enumerate(proj["sections"]) if s["id"] == section_id), None)
    if sidx is None:
        ids = ", ".join(s["id"] for s in proj["sections"][:12])
        raise RuntimeError(f"no section '{section_id}' in {project}; sections there: {ids}")
    sec = proj["sections"][sidx]
    cards = index.load_cards(project)
    state = index.section_status(proj, cards)[section_id]
    previous = cards.get(section_id) if state["state"] == "stale" else None
    prompt, inline = build_prompt(proj, sec, sidx, previous, state["changed"])
    return proj, sec, prompt, inline


BRIEFS = config.DATA / "briefs.json"
BRIEF_TTL = 86400


def snapshot(proj, sec):
    """What an agent was shown: the section's files and their content hashes."""
    return {"h": sec["h"], "files": {proj["files"][i]["p"]: proj["files"][i]["h"] for i in sec["files"]}}


def record_brief(proj, sec):
    """Remember what a brief showed, so notes written from it are dated to that moment even if the
    code changes before they are stored. Agents do not have to carry a hash back."""
    with index.file_lock("cards"):
        briefs = index._read_json(BRIEFS, {}) or {}
        now = time.time()
        briefs = {k: v for k, v in briefs.items() if now - v.get("t", 0) < BRIEF_TTL}
        briefs[f"{proj['name']}|{sec['id']}"] = {**snapshot(proj, sec), "t": now}
        index._write_json(BRIEFS, briefs)


def recorded_brief(project, section_id):
    rec = (index._read_json(BRIEFS, {}) or {}).get(f"{project}|{section_id}")
    return rec if rec and time.time() - rec.get("t", 0) < BRIEF_TTL else None


def store(proj, sec, note, model, cost=None, turns=None, seen=None):
    """Validate an agent's notes and save them against the file contents they describe.
    `seen` is the snapshot the agent worked from; it defaults to the section as it is now."""
    valid = {s["n"] for i in sec["files"] for s in proj["files"][i]["sy"]}
    card = _clean(note, valid)
    seen = seen or snapshot(proj, sec)
    card.update(h=seen["h"], files=seen["files"],
                updated=time.time(), model=model, cost_usd=cost, turns=turns)
    with _cards_lock, index.file_lock("cards"):
        cards = index.load_cards(proj["name"])
        cards[sec["id"]] = card
        index.save_cards(proj["name"], cards)
    return card


def run_section(cfg, project, section_id, model=None, register=None):
    """Run one headless agent over one section and store its notes. -> result dict (raises on failure)."""
    exe = claude_path()
    if not exe:
        raise RuntimeError("the 'claude' command was not found on PATH")
    proj, sec, prompt, inline = prepare(cfg, project, section_id)
    model = model or cfg["agent_model"]
    cmd = [exe, "-p", "--output-format", "json", "--json-schema", json.dumps(NOTE_SCHEMA),
           "--model", model, "--no-session-persistence", "--strict-mcp-config",
           "--max-budget-usd", str(cfg["agent_budget_usd"]),
           "--tools", "" if inline else "Read,Grep,Glob"]
    if not inline:
        cmd += ["--allowedTools", "Read,Grep,Glob"]
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    proc = subprocess.Popen(cmd, cwd=proj["root"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                            creationflags=flags, env=_child_env())
    if register:
        register(proc)
    try:
        out, err = proc.communicate(prompt, timeout=cfg["agent_timeout_s"])
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()
        raise RuntimeError(f"agent timed out after {cfg['agent_timeout_s']}s")
    try:
        if proc.returncode != 0 and not out.strip():
            raise RuntimeError((err or "agent exited with an error").strip()[-300:])
        note, meta = _parse(out)
    except RuntimeError as e:
        if _is_auth_error(str(e)):
            raise AuthError(LOGIN_HELP) from None
        raise
    store(proj, sec, note, model, meta.get("total_cost_usd"), meta.get("num_turns"), seen=snapshot(proj, sec))
    return {"cost_usd": meta.get("total_cost_usd"), "turns": meta.get("num_turns"), "inline": inline}


_cards_lock = threading.Lock()


# ---------------------------------------------------------------- planning and the queue
def plan(cfg, project=None, stale_only=False, limit=None, sections=None):
    """Which sections need an agent: stale first, then unmapped, biggest first. -> [(project, section)]"""
    ws = index.load_workspace() or {"projects": []}
    stale, unmapped = [], []
    for p in ws["projects"]:
        if project and p["name"] != project:
            continue
        proj = index.load_project(p["name"])
        status = index.section_status(proj, index.load_cards(p["name"]))
        for sec in proj["sections"]:
            if sections is not None and sec["id"] not in sections:
                continue
            st = status[sec["id"]]["state"]
            if st == "stale":
                stale.append((-sec["fns"], p["name"], sec["id"]))
            elif st == "unmapped" and not stale_only:
                unmapped.append((-sec["fns"], p["name"], sec["id"]))
    jobs = [(p, s) for _, p, s in sorted(stale) + sorted(unmapped)]
    return jobs[:limit] if limit else jobs


class Manager:
    """In-process job queue with a small worker pool."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.jobs = {}
        self.order = []
        self.lock = threading.Lock()
        self.pool = ThreadPoolExecutor(max_workers=max(1, int(cfg["agent_concurrency"])))
        self.procs = {}
        self.on_update = None
        self.blocked = None  # set when agents cannot run at all (CLI not logged in)

    def _active(self, project, section):
        return any(j["project"] == project and j["section"] == section and j["state"] in ("queued", "running")
                   for j in self.jobs.values())

    def submit(self, pairs, model=None):
        new = []
        with self.lock:
            for project, section in pairs:
                if self._active(project, section):
                    continue
                job = {"id": uuid.uuid4().hex[:10], "project": project, "section": section, "state": "queued",
                       "model": model or self.cfg["agent_model"], "queued": time.time(), "started": None,
                       "ended": None, "error": None, "cost_usd": None, "turns": None}
                self.jobs[job["id"]] = job
                self.order.append(job["id"])
                new.append(job)
        for job in new:
            self.pool.submit(self._work, job)
        return new

    def _work(self, job):
        with self.lock:
            if job["state"] != "queued":
                return
            job["state"], job["started"] = "running", time.time()
        self._notify(job)
        try:
            res = run_section(self.cfg, job["project"], job["section"], job["model"],
                              register=lambda p: self.procs.__setitem__(job["id"], p))
            with self.lock:
                self.blocked = None
                if job["state"] == "running":
                    job.update(state="done", cost_usd=res["cost_usd"], turns=res["turns"])
        except AuthError as e:
            with self.lock:
                self.blocked = str(e)
                if job["state"] == "running":
                    job.update(state="failed", error=str(e))
                for other in self.jobs.values():  # no point failing the rest one by one
                    if other["state"] == "queued":
                        other.update(state="cancelled", ended=time.time(), error="cancelled: CLI not logged in")
        except Exception as e:
            with self.lock:
                if job["state"] == "running":
                    job.update(state="failed", error=str(e)[:300])
        finally:
            self.procs.pop(job["id"], None)
            job["ended"] = time.time()
            self._log(job)
            self._notify(job)

    def cancel(self, job_id):
        with self.lock:
            job = self.jobs.get(job_id)
            if not job or job["state"] not in ("queued", "running"):
                return False
            job.update(state="cancelled", ended=time.time())
        proc = self.procs.get(job_id)
        if proc:
            proc.kill()
        return True

    def cancel_all(self):
        return sum(1 for j in list(self.jobs.values()) if self.cancel(j["id"]))

    def snapshot(self, limit=80):
        with self.lock:
            return [dict(self.jobs[i]) for i in self.order[-limit:]][::-1]

    def busy(self):
        with self.lock:
            return sum(1 for j in self.jobs.values() if j["state"] in ("queued", "running"))

    def _announce(self):
        """Write this process's queued and running jobs where the manager can see them."""
        path = config.DATA / "active" / f"{os.getpid()}.json"
        try:
            with self.lock:
                live = [{"project": j["project"], "section": j["section"], "state": j["state"], "kind": "notes"}
                        for j in self.jobs.values() if j["state"] in ("queued", "running")]
            if live:
                index._write_json(path, live[:400])
            else:
                path.unlink(missing_ok=True)
        except OSError:
            pass

    def _notify(self, job):
        self._announce()
        if self.on_update:
            try:
                self.on_update(dict(job))
            except Exception:
                pass

    def _log(self, job):
        try:
            config.DATA.mkdir(parents=True, exist_ok=True)
            with open(config.DATA / "jobs.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps(job) + "\n")
        except OSError:
            pass


def run_blocking(cfg, pairs, model=None, on_update=None):
    mgr = Manager(cfg)
    mgr.on_update = (lambda j: on_update(j) if j["state"] != "running" else None) if on_update else None
    jobs = mgr.submit(pairs, model)
    try:
        while mgr.busy():
            time.sleep(0.5)
    except KeyboardInterrupt:
        mgr.cancel_all()
    mgr.pool.shutdown(wait=True)
    return jobs

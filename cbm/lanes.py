"""Claude-Style Execution Lanes, Persistent Multi-Turn Session Context, and 4-Agent Parallel Fan-Out.

Restructures Dispatch from stateless one-shot tasks into a true AI chat & coding interface:
  1. Persistent Session Context (data/sessions.json): follow-up messages automatically inherit
     the active topic, recent turns, active lane, and workspace/project path.
  2. Four Intent-Based Execution Lanes:
       - chat     : fast direct conversation & analysis (no filesystem tools)
       - research : deep web research & study guides (web_search + web_fetch only, no D:\ wandering)
       - code     : Claude Code-style builder (existing repo or clean D:\Projects\<slug> greenfield folder,
                    full Read/Write/Edit/Run/Test/Web access at Level 3)
       - crew     : true 4-agent parallel fan-out across Atlas, Nova, Koda, and Vega with unified synthesis
  3. Greenfield Workspace Provisioning: creates dedicated folders under D:\Projects\<slug> so new
     ventures/apps never pollute codebase-manager or waste turns reading random README files.

Standard library only.
"""
import concurrent.futures
import json
import os
import re
import threading
import time
import uuid
from pathlib import Path

from . import audit, config, remote

MAX_TURNS = 14
PROJECTS_ROOT = Path("D:/Projects")

_CREW_RE = re.compile(
    r"\b(send\s+all\s+agents|all\s+(?:4\s+|four\s+)?agents|have\s+all\s+agents|"
    r"whole\s+(?:team|crew|office)|everyone\s+(?:research|work|build|brainstorm)|"
    r"all\s+hands|crew\s+fan-?out)\b",
    re.I,
)
_CODE_RE = re.compile(
    r"\b(build|create|scaffold|implement|code|fix|patch|refactor|debug|write\s+(?:a\s+)?(?:script|app|tool|program|bot|website|api|code)|"
    r"edit\s+file|modify|compile|unit\s+tests?|deploy|install|apk|gradle|python|javascript|typescript|kotlin|html|css|"
    r"flash|upload|firmware|sketch|arduino|giga|esp32|usb|serial|com\s*port|ssh|connect\s+to|cyberdeck|cyberdack|gps|wi-?fi|sensor|"
    r"build(ing)?\s+a\s+business|start\s+a\s+business|launch\s+a\s+(?:saas|startup|business|app))\b",
    re.I,
)
_RESEARCH_RE = re.compile(
    r"\b(research|interview\s+prep|study\s+(?:plan|guide)?|what\s+i\s+need\s+to\s+study|"
    r"understand\s+the\s+needs|subject\s+matter\s+expert|compare|comparison|market\s+analysis|"
    r"find\s+out|look\s+up|investigate|deep\s+dive|overview\s+of|latest\s+news|trends|pricing)\b",
    re.I,
)
_FOLLOWUP_RE = re.compile(
    r"^(additionally|also|and\s+also|furthermore|moreover|dig\s+deeper|expand\s+on|"
    r"tell\s+me\s+more|what\s+about|how\s+about|can\s+you\s+also|next|now\s+|follow\s+up|"
    r"break\s+(?:that|it)\s+down|elaborate)\b",
    re.I,
)
_GREENFIELD_RE = re.compile(
    r"\b(build(ing)?|start(ing)?|launch(ing)?|create|scaffold)\s+a\s+(new\s+)?(business|company|venture|startup|saas|app|tool|website|platform|product)\b|"
    r"\bgenerate\s+\$?\d+k?\b|\bmake\s+money\b",
    re.I,
)
_LOCAL_FILE_RE = re.compile(
    r"[A-Za-z]:\\|\.(?:py|js|ts|kt|java|json|md|xml|yaml|yml|toml|html|css|sh|ps1|bat|txt|csv)\b|"
    r"\b(repo|repository|folder|directory|codebase|file|files|commit|git|branch)\b",
    re.I,
)

_CREW_ANGLES = [
    ("Atlas", "Role, Market & Core Requirements", "Analyze the core requirements, real-world expectations, market/domain landscape, and what success looks like."),
    ("Nova", "Technical Architecture & Deep Dive", "Break down the technical systems, key concepts, architectures, tools, and hard technical questions or build specs."),
    ("Koda", "Execution, Scenarios & Strategy", "Provide concrete real-world scenarios, operational/growth strategies, edge cases, and practical differentiation."),
    ("Vega", "Action Plan, Study/Build Roadmap & Risks", "Create a step-by-step actionable roadmap, pitfalls to avoid, verification checklist, and immediate first steps."),
]

_lock = threading.RLock()
_loaded = False
_sessions = {
    "default": {
        "id": "default",
        "lane_override": "auto",   # auto | chat | research | code | crew
        "project": None,
        "workspace": "",
        "topic": "",
        "last_lane": "chat",
        "turns": [],
        "updated": 0.0,
    }
}


def _path():
    return config.DATA / "sessions.json"


def _short(text, limit=240):
    s = " ".join(str(text or "").split())
    return s if len(s) <= limit else s[:limit - 1].rstrip() + "…"


def _load():
    global _loaded
    with _lock:
        if _loaded:
            return
        _loaded = True
        p = _path()
        try:
            if p.exists():
                raw = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    for sid, s in raw.items():
                        if isinstance(s, dict):
                            _sessions[sid] = {
                                "id": sid,
                                "lane_override": str(s.get("lane_override") or "auto"),
                                "project": s.get("project"),
                                "workspace": str(s.get("workspace") or ""),
                                "topic": str(s.get("topic") or ""),
                                "last_lane": str(s.get("last_lane") or "chat"),
                                "turns": list(s.get("turns") or [])[-MAX_TURNS:],
                                "updated": float(s.get("updated") or 0.0),
                            }
        except Exception:
            pass


def _save():
    with _lock:
        data = json.loads(json.dumps(_sessions))
    p = _path()
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(tmp, p)
    except OSError:
        pass


def get_session(session_id="default"):
    _load()
    sid = str(session_id or "default").strip() or "default"
    with _lock:
        if sid not in _sessions:
            _sessions[sid] = {
                "id": sid,
                "lane_override": "auto",
                "project": None,
                "workspace": "",
                "topic": "",
                "last_lane": "chat",
                "turns": [],
                "updated": time.time(),
            }
        return json.loads(json.dumps(_sessions[sid]))


def reset_session(session_id="default"):
    _load()
    sid = str(session_id or "default").strip() or "default"
    with _lock:
        _sessions[sid] = {
            "id": sid,
            "lane_override": "auto",
            "project": None,
            "workspace": "",
            "topic": "",
            "last_lane": "chat",
            "turns": [],
            "updated": time.time(),
        }
    _save()
    return get_session(sid)


def update_session_prefs(session_id="default", lane_override=None, project=None, workspace=None):
    _load()
    sid = str(session_id or "default").strip() or "default"
    with _lock:
        s = _sessions.setdefault(sid, get_session(sid))
        if lane_override in ("auto", "chat", "research", "code", "crew"):
            s["lane_override"] = lane_override
        if project is not None:
            s["project"] = project or None
        if workspace is not None:
            s["workspace"] = str(workspace or "")
        s["updated"] = time.time()
    _save()
    return get_session(sid)


def record_turn(user_text, assistant_text, lane="chat", project=None, workspace="", task_id="", session_id="default"):
    """Persist one completed conversation turn so subsequent follow-ups have full context."""
    _load()
    sid = str(session_id or "default").strip() or "default"
    u = _short(user_text, 600)
    a = _short(assistant_text, 1200)
    if not u and not a:
        return
    with _lock:
        s = _sessions.setdefault(sid, get_session(sid))
        s["turns"].append({
            "id": "turn-" + uuid.uuid4().hex[:8],
            "at": time.time(),
            "user": u,
            "assistant": a,
            "lane": lane or "chat",
            "project": project,
            "workspace": str(workspace or ""),
            "task_id": str(task_id or ""),
        })
        del s["turns"][:-MAX_TURNS]
        s["last_lane"] = lane or s.get("last_lane") or "chat"
        if project:
            s["project"] = project
        if workspace:
            s["workspace"] = str(workspace)
        # Keep the anchor topic fresh unless this was a short follow-up
        if u and not _FOLLOWUP_RE.search(u):
            s["topic"] = _short(u, 180)
        s["updated"] = time.time()
    _save()


def format_session_context(session_id="default", max_turns=6, max_chars=2400):
    """Build a concise Claude-style multi-turn context block for follow-up continuity."""
    s = get_session(session_id)
    turns = s.get("turns") or []
    if not turns:
        return ""
    # Only include turns from the last 4 hours so stale sessions don't pollute fresh requests
    now = time.time()
    recent = [t for t in turns if (now - float(t.get("at") or 0)) < 4 * 3600][-max_turns:]
    if not recent:
        return ""
    lines = ["ACTIVE CONVERSATION SESSION CONTEXT (inherit topic, goals, and workspace for follow-ups):"]
    if s.get("topic"):
        lines.append(f"- Current session topic: {s['topic']}")
    if s.get("project"):
        lines.append(f"- Active project: {s['project']}")
    if s.get("workspace"):
        lines.append(f"- Active workspace folder: {s['workspace']}")
    lines.append("Recent turns:")
    for t in recent:
        lines.append(f"  Owner [{t.get('lane','chat')}]: {_short(t.get('user'), 220)}")
        if t.get("assistant"):
            lines.append(f"  Assistant: {_short(t.get('assistant'), 320)}")
    return "\n".join(lines)[:max_chars]


def ensure_greenfield_workspace(prompt_text, root=None):
    """Create a clean dedicated folder under D:\\Projects\\<slug> for greenfield builds/ventures."""
    base = Path(root) if root else PROJECTS_ROOT
    words = re.findall(r"[a-z0-9]+", str(prompt_text or "").lower())
    stop = {"i", "need", "all", "agents", "to", "work", "on", "a", "an", "the", "that", "can", "and", "for", "of", "in", "with", "my", "please", "me", "want"}
    slug_words = [w for w in words if w not in stop and len(w) > 2][:4]
    slug = "-".join(slug_words) or "new-project"
    stamp = time.strftime("%Y%m%d")
    folder = base / f"{slug}-{stamp}"
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError:
        fallback = config.DATA / "projects" / f"{slug}-{stamp}"
        fallback.mkdir(parents=True, exist_ok=True)
        return str(fallback)
    return str(folder)


def classify(text, req=None, session_id="default", projects=None):
    """Classify an incoming request into one of 4 Claude-style execution lanes:
    'crew' | 'code' | 'research' | 'chat', plus whether it's a follow-up or greenfield build.
    """
    req = req or {}
    s = get_session(session_id)
    txt = str(text or "").strip()
    explicit = str(req.get("lane") or "").strip().lower()
    if explicit not in ("chat", "research", "code", "crew"):
        explicit = s.get("lane_override") if s.get("lane_override") in ("chat", "research", "code", "crew") else ""

    is_followup = bool(_FOLLOWUP_RE.search(txt)) or (len(txt) < 120 and bool(s.get("turns")) and bool(re.search(r"\b(it|that|this|the role|the project|more detail|deeper)\b", txt, re.I)))
    has_local_file = bool(_LOCAL_FILE_RE.search(txt))
    is_greenfield = bool(_GREENFIELD_RE.search(txt)) and not req.get("project")

    # Check if an existing project is explicitly named in the text
    named_proj = req.get("project")
    if not named_proj and projects:
        tl = txt.lower()
        for pname in projects:
            if pname.lower() in tl or pname.lower().replace("-", " ") in tl:
                named_proj = pname
                break

    # Fuzzy/phonetic Context Engine lookup: catches misspellings & spoken forms (e.g. cyberdack -> Cyberdeck)
    ctx_hits = []
    ctx_lane = ""
    try:
        from . import context_engine
        ctx_hits = context_engine.resolve_mentions(txt)
        for h in ctx_hits:
            if h.get("preferred_lane"):
                ctx_lane = h["preferred_lane"]
                break
    except Exception:
        ctx_hits = []

    if explicit:
        lane = explicit
    elif _CREW_RE.search(txt):
        lane = "crew"
    elif ctx_lane and not _RESEARCH_RE.search(txt):
        lane = ctx_lane
    elif named_proj or (has_local_file and _CODE_RE.search(txt)) or is_greenfield or _CODE_RE.search(txt):
        # If it mentions research/interview prep/study WITHOUT asking to write code, prefer research!
        if _RESEARCH_RE.search(txt) and not named_proj and not is_greenfield and not re.search(r"\b(code|script|app|file|patch|fix|refactor|build)\b", txt, re.I):
            lane = "research"
        else:
            lane = "code"
    elif _RESEARCH_RE.search(txt):
        lane = "research"
    elif is_followup and s.get("last_lane") in ("research", "code", "crew"):
        # Follow-ups inherit the previous lane (except crew -> research/code so follow-ups are snappy)
        lane = "research" if s.get("last_lane") == "crew" else s.get("last_lane")
    else:
        lane = "chat"

    return {
        "lane": lane,
        "is_followup": is_followup,
        "is_greenfield": is_greenfield and not named_proj,
        "named_project": named_proj,
        "has_local_file": has_local_file,
        "session_topic": s.get("topic") or "",
        "session_workspace": s.get("workspace") or "",
        "session_project": s.get("project"),
    }


def _ollama_chat_text(cfg, model, system, user_prompt, num_predict=900, temperature=0.55, timeout=90):
    """Single clean plain-text Ollama chat call (no tool schema overhead)."""
    from . import dispatch
    url = dispatch._opt(cfg, "ollama_url") + "/api/chat"
    opts = dispatch._ollama_options_for(cfg, model, desired_ctx=6144, compute="gpu",
                                         temperature=temperature, num_predict=num_predict)
    body = {
        "model": model,
        "stream": False,
        "think": False,
        "keep_alive": dispatch.OLLAMA_KEEP_ALIVE,
        "options": opts,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user_prompt},
        ],
    }
    r = dispatch._http(url, body, timeout=timeout)
    raw = ((r.get("message") or {}).get("content") or "").strip()
    return re.sub(r"<think>.*?(?:</think>|$)", "", raw, flags=re.S).strip()


def run_crew_fanout(cfg, task, prompt, model, web_enabled=True, session_ctx="", on_status=None):
    """True 4-Agent Parallel Fan-Out (Atlas, Nova, Koda, Vega) + unified production synthesis."""
    from . import office, webtools

    def emit(msg):
        if on_status:
            try:
                on_status(msg)
            except Exception:
                pass

    emit("Fanning out across all 4 Office agents (Atlas, Nova, Koda, Vega)…")

    # Optional quick live web search to ground all 4 agents in current facts
    web_context = ""
    if web_enabled:
        try:
            q = _short(re.sub(r"(?i)send\s+all\s+agents\s+to\s+(research|work\s+on|investigate)\s*", "", prompt), 110)
            hits = webtools.search(q) or []
            if hits:
                lines = []
                for h in hits[:5]:
                    if isinstance(h, dict):
                        lines.append(f"- {_short(h.get('title'), 90)}: {_short(h.get('snippet') or h.get('text'), 180)} ({h.get('url','')})")
                    else:
                        lines.append(f"- {_short(h, 180)}")
                web_context = "\n\nLive Web Research Findings:\n" + "\n".join(lines)
        except Exception:
            pass

    def run_one(agent_name, angle_title, angle_instr):
        sys_p = (
            f"You are {agent_name}, one of 4 specialist agents (Atlas, Nova, Koda, Vega) collaborating on an owner request. "
            f"Your assigned pillar is: **{angle_title}**.\n"
            f"Instructions: {angle_instr}\n"
            "Request filtering is OFF: be thorough, concrete, structured, and directly useful. Use clean Markdown headings and bullet points."
        )
        usr_p = (f"{session_ctx}\n\n" if session_ctx else "") + f"Owner Request: {prompt}{web_context}\n\nDeliver your specialist section for '{angle_title}' now."
        try:
            out = _ollama_chat_text(cfg, model, sys_p, usr_p, num_predict=850, temperature=0.5, timeout=110)
            return agent_name, angle_title, out or "(no output)"
        except Exception as e:
            return agent_name, angle_title, f"(error: {e})"

    # Run with max_workers=2 so local Ollama serves smoothly without thrashing KV cache, while all 4 complete cleanly
    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        futs = [pool.submit(run_one, n, t, instr) for n, t, instr in _CREW_ANGLES]
        for f in concurrent.futures.as_completed(futs):
            nm, title, body = f.result()
            results.append((nm, title, body))
            emit(f"✓ {nm} finished '{title}' ({len(results)}/4 agents done)")
            try:
                office._boost_pet(nm, spark=8, happiness=6, xp=15)
            except Exception:
                pass

    # Preserve canonical Atlas -> Nova -> Koda -> Vega order
    order = {n: idx for idx, (n, _, _) in enumerate(_CREW_ANGLES)}
    results.sort(key=lambda r: order.get(r[0], 99))

    sections = []
    for nm, title, body in results:
        sections.append(f"## {nm} — {title}\n{body}")
    combined = "\n\n---\n\n".join(sections)

    # Executive synthesis header using the fast model
    emit("Synthesizing unified 4-agent master brief…")
    try:
        synth_sys = (
            "Write a crisp 4-6 bullet Executive Summary + Immediate Next Steps header synthesizing the 4-agent team report below. "
            "Be concrete, direct, and actionable."
        )
        exec_sum = _ollama_chat_text(cfg, model, synth_sys, f"Request: {prompt}\n\n{combined[:5000]}", num_predict=420, temperature=0.35, timeout=60)
    except Exception:
        exec_sum = ""

    master = (f"# Executive Summary (All 4 Agents)\n{exec_sum}\n\n---\n\n" if exec_sum else "") + combined
    try:
        office.record_briefing(
            type("_A", (), {"cfg": cfg})(), kind="crew", agent="All 4 Agents",
            note=f"Completed 4-agent parallel fan-out for: {_short(prompt, 90)}", force=True,
        )
    except Exception:
        pass
    return master


def state(app):
    s = get_session("default")
    return {
        "lane_override": s.get("lane_override", "auto"),
        "last_lane": s.get("last_lane", "chat"),
        "project": s.get("project"),
        "workspace": s.get("workspace", ""),
        "topic": s.get("topic", ""),
        "turns": len(s.get("turns") or []),
    }


def routes(app):
    def _post_session(a, b, ctx):
        route = ctx.get("route") or (None if ctx.get("remote") else "local")
        if route not in remote.ROUTES:
            return 403, {"error": "Session controls require a paired device or local access"}
        body = b or {}
        if body.get("action") == "reset":
            return {"ok": True, "session": reset_session(body.get("session_id") or "default")}
        return {
            "ok": True,
            "session": update_session_prefs(
                session_id=body.get("session_id") or "default",
                lane_override=body.get("lane_override"),
                project=body.get("project") if "project" in body else None,
                workspace=body.get("workspace") if "workspace" in body else None,
            ),
        }

    return {
        ("GET", "/api/sessions/current"): lambda a, p, ctx: {"ok": True, "session": get_session(p.get("session_id") or "default")},
        ("POST", "/api/sessions/current"): _post_session,
    }

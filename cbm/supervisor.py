"""Dispatcher Supervisor (cbm/supervisor.py) — Lead Architect & Corrective Steering powered by Qwen 4 Obliterated.

Gives the Dispatcher parity with agents to inspect this PC, installed apps, the internet (when enabled),
and any running agent's Virtual Desk screen (:1..:8), and introduces a two-stage quality loop:

  1. Pre-flight Preparation (`prepare`):
     Before a worker agent executes a task, the Qwen 4 Supervisor gathers needed project files, checks
     installed PC apps & available tools, assesses pre-approvals via `toolbox.broker`, optionally fetches
     public web docs (when web is enabled), and produces a concrete Qwen-4-grade Execution Package
     (files, tools, apps, pre-approvals, blueprint, acceptance checks) handed directly to the agent.

  2. Mid-flight Corrective Steering (`checkin`):
     Periodically (every `supervise_every` steps, on repeated errors, or on manual owner request), the
     Qwen 4 Supervisor inspects the agent's recent tool calls, outputs, and live Virtual Desk screen,
     scores trajectory quality (0-100), and injects concrete corrective guidance right into the agent's
     conversation so its result matches Qwen 4 quality.

Standard library only.
"""
import json
import re
import threading
import time
from collections import deque

from . import audit, desk, remote, search, toolbox, webtools

DEFAULT_MODEL = "hf.co/OBLITERATUS/Qwen4-35B-A3B-OBLITERATED:Q4_K_M"
MAX_LOG = 60

_PREP_SYSTEM = (
    "You are the Lead Architect & Dispatcher Supervisor (Qwen 4) of a local AI engineering workstation. "
    "Before a worker agent begins executing the owner's task, prepare a crisp, high-signal Execution Package "
    "so the worker achieves the same quality as if you built it yourself.\n"
    "Reply with ONE JSON object and nothing else:\n"
    '{"blueprint": "<2-4 concrete architectural/execution sentences>", '
    '"files": ["<key file path to read or edit>"], '
    '"tools": ["<recommended tool names from available tools>"], '
    '"apps": ["<installed PC apps if relevant>"], '
    '"pre_approve": [{"tool": "<tool>", "target": "<target>", "why": "<reason>"}], '
    '"web_query": "<optional short web search query ONLY if external docs are needed, else empty string>", '
    '"acceptance": ["<concrete check the worker must verify before finishing>"]}'
)

_STEER_SYSTEM = (
    "You are the Lead Architect & Dispatcher Supervisor (Qwen 4) checking in on a running worker agent. "
    "Review the owner's goal, your pre-flight blueprint, the agent's recent tool calls/outputs, and (if present) "
    "what is currently visible on the agent's Virtual Desktop. Decide whether the agent is on track or needs "
    "corrective steering so the final result meets Qwen 4 engineering quality.\n"
    "Reply with ONE JSON object and nothing else:\n"
    '{"status": "on_track"|"steer"|"intervene", "quality_score": <int 0-100>, '
    '"diagnosis": "<1 short sentence>", '
    '"guidance": "<concrete, actionable corrective instruction for the agent, or empty string if on_track>"}'
)

_lock = threading.RLock()
_log = deque(maxlen=MAX_LOG)
_manual_checks = set()          # task_ids requested for immediate check-in from the UI


def supervisor_model(cfg):
    d = (cfg or {}).get("dispatch") or {}
    return str(d.get("supervisor_model") or d.get("local_model") or DEFAULT_MODEL)


def _call_qwen4(cfg, system, user_prompt, num_predict=450, timeout=60):
    """Call the configured Qwen 4 Supervisor model in Ollama (GPU primary)."""
    from . import dispatch
    model = supervisor_model(cfg)
    url = dispatch._opt(cfg, "ollama_url") + "/api/chat"
    opts = dispatch._ollama_options_for(cfg, model, desired_ctx=8192, compute="gpu",
                                         temperature=0.15, num_predict=num_predict)
    body = {
        "model": model,
        "stream": False,
        "think": False,
        "format": "json",
        "keep_alive": dispatch.OLLAMA_KEEP_ALIVE,
        "options": opts,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user_prompt},
        ],
    }
    r = dispatch._http(url, body, timeout=timeout)
    raw = ((r.get("message") or {}).get("content") or "").strip()
    m = re.search(r"\{.*\}", raw, re.S)
    return json.loads(m.group(0)) if m else None


def inspect_agent_desk(task_id):
    """Dispatcher's direct view into a running agent's Virtual Desk (:1..:8), if active."""
    try:
        with desk._desk.lock:
            sess = next((dict(s) for s in desk._desk.sessions.values() if s.get("task") == task_id), None)
        link = desk._desk.link
        if not sess or not link or not link.alive():
            return None
        slot = sess["slot"]
        skw = {"slot": slot} if slot != 1 else {}
        r = link.ask("screen", wait=12, picture=False, inspect=True, **skw)
        wins = [f'"{w.get("title")}" ({w.get("w")}x{w.get("h")})' for w in (r.get("windows") or [])[:6]]
        els = [f"[{e.get('n')}] {e.get('kind')} \"{str(e.get('label') or '')[:40]}\"" for e in (r.get("elements") or [])[:15]]
        return {
            "slot": slot,
            "workspace": sess.get("workspace"),
            "windows": wins,
            "elements": els,
            "summary": f"Virtual Desk :{slot} ({sess.get('workspace') or 'primary'}): "
                       + ("Windows: " + ", ".join(wins) if wins else "no windows open")
                       + (f" | Controls: {', '.join(els[:8])}" if els else ""),
        }
    except Exception:
        return None


def _record(kind, task_id, data):
    entry = {"at": time.time(), "kind": kind, "task_id": task_id, **data}
    with _lock:
        _log.appendleft(entry)
    try:
        from . import office
        txt = data.get("guidance") or data.get("diagnosis") or data.get("blueprint") or ""
        if txt:
            with office._lock:
                office._comms.append({
                    "at": entry["at"], "from": "Qwen4 Supervisor", "to": task_id,
                    "executor": "claude", "text": f"[{kind}] {txt[:160]}", "task_id": task_id,
                })
                del office._comms[:-30]
    except Exception:
        pass
    audit.log("supervisor." + kind, task_id, "supervisor", **{k: v for k, v in data.items() if isinstance(v, (str, int, float, bool))})
    return entry


def prepare(cfg, task, prompt, scope, target, cwd, available_tools, web=False, call_fn=None):
    """Pre-flight Execution Package prepared by Qwen 4 before a worker agent starts.
    Provides needed files, tools, installed PC apps, pre-approval assessments, and a quality blueprint."""
    # Gather read-only context: matching codebase files + installed PC apps
    project = (task.get("plan") or {}).get("project")
    hits = []
    try:
        res = search.search(str(task.get("text") or prompt)[:200], project=project, limit=8)
        hits = [f"{h.get('project')}/{h.get('path')}:{h.get('line', 1)} ({h.get('name', '')})" for h in (res.get("hits") or [])[:8]]
    except Exception:
        pass
    apps = []
    try:
        app_res = toolbox.list_installed_apps("", limit=40)
        apps = [a["name"] for a in (app_res.get("apps") or [])[:30]]
    except Exception:
        pass

    user_msg = (
        f"Owner request: {str(task.get('text') or prompt)[:800]}\n"
        f"Scope: {scope} | Target: {target} | Working folder: {cwd}\n"
        f"Available agent tools: {', '.join(sorted(available_tools))}\n"
        f"Codebase search leads:\n" + ("\n".join(f"- {x}" for x in hits) or "(none)") + "\n"
        f"Installed PC apps sample: {', '.join(apps[:25]) or '(none)'}"
    )

    caller = call_fn or _call_qwen4
    pkg = None
    try:
        pkg = caller(cfg, _PREP_SYSTEM, user_msg, num_predict=450, timeout=45)
    except Exception:
        pkg = None

    if not isinstance(pkg, dict):
        pkg = {
            "blueprint": "Inspect the relevant files first, implement cleanly with zero placeholders, and run verification tests.",
            "files": hits[:5],
            "tools": sorted(available_tools)[:8],
            "apps": [],
            "pre_approve": [],
            "web_query": "",
            "acceptance": ["Verify changes by running tests or inspecting live output."],
        }

    # Optional pre-flight web lookup by the Dispatcher (when internet is enabled)
    web_notes = ""
    wq = str(pkg.get("web_query") or "").strip()
    if web and wq:
        try:
            wr = webtools.search(wq)
            lines = [f"- {x.get('title')}: {x.get('snippet', '')[:120]} ({x.get('url')})" for x in (wr.get("results") or [])[:3]]
            if lines:
                web_notes = "Dispatcher web lookup (" + wq + "):\n" + "\n".join(lines)
        except Exception:
            pass

    # Pre-assess any tools the Supervisor identified via Toolbox Agent (severity + working memory)
    pre_checks = []
    for req in (pkg.get("pre_approve") or [])[:4]:
        if not isinstance(req, dict) or not req.get("tool"):
            continue
        ass = toolbox.broker.assess(cfg, req["tool"], req.get("target") or "", {}, req.get("why") or "",
                                    task_text=task.get("text") or "", use_llm=False)
        pre_checks.append({
            "tool": req["tool"], "target": req.get("target") or "",
            "score": ass["score"], "tier": ass["tier"], "rule": (ass.get("rule") or {}).get("decision"),
        })

    out = {
        "model": supervisor_model(cfg),
        "blueprint": str(pkg.get("blueprint") or "")[:600],
        "files": [str(x)[:160] for x in (pkg.get("files") or hits[:5])][:8],
        "tools": [str(x)[:40] for x in (pkg.get("tools") or [])][:10],
        "apps": [str(x)[:60] for x in (pkg.get("apps") or [])][:8],
        "pre_checks": pre_checks,
        "acceptance": [str(x)[:180] for x in (pkg.get("acceptance") or [])][:5],
        "web_notes": web_notes,
    }
    _record("prepare", task.get("id") or "?", {"blueprint": out["blueprint"], "files": len(out["files"]), "model": out["model"]})
    return out


def format_prep_block(prep):
    """Render the Qwen 4 Execution Package as a concise prompt block for the worker agent."""
    if not isinstance(prep, dict) or not prep.get("blueprint"):
        return ""
    lines = [f"[Dispatcher Pre-Flight Package — prepared by {prep.get('model')}]",
             f"Blueprint: {prep['blueprint']}"]
    if prep.get("files"):
        lines.append("Key files: " + ", ".join(prep["files"]))
    if prep.get("tools"):
        lines.append("Recommended tools: " + ", ".join(prep["tools"]))
    if prep.get("apps"):
        lines.append("Relevant PC apps: " + ", ".join(prep["apps"]))
    if prep.get("pre_checks"):
        lines.append("Tool pre-check: " + "; ".join(f"{c['tool']} ({c['score']}/100 {c['tier']})" for c in prep["pre_checks"]))
    if prep.get("acceptance"):
        lines.append("Acceptance criteria:\n" + "\n".join(f"  - {a}" for a in prep["acceptance"]))
    if prep.get("web_notes"):
        lines.append(prep["web_notes"])
    return "\n".join(lines)


def checkin(cfg, task, prep, recent_steps, step_num, consecutive_errors=0, call_fn=None):
    """Mid-flight corrective check-in by Qwen 4 Supervisor.
    Inspects recent steps + live Virtual Desk screen (if active) and returns corrective guidance."""
    desk_view = inspect_agent_desk(task.get("id"))
    try:
        from . import office
        office.trigger_dispatcher_visit(
            reason=f"Qwen 4 check-in (step {step_num})",
            target_slot=1,
            say=f"Checking in on step {step_num}: {str(task.get('text') or '')[:42]}",
            duration_s=24,
        )
    except Exception:
        pass
    user_msg = (
        f"Owner goal: {str(task.get('text') or '')[:600]}\n"
        f"Pre-flight blueprint: {(prep or {}).get('blueprint') or '(none)'}\n"
        f"Current step: {step_num} | Consecutive errors/refusals: {consecutive_errors}\n"
        f"Recent agent steps:\n" + ("\n".join(recent_steps[-8:]) or "(none)") + "\n"
        + (f"Live Virtual Desktop view:\n{desk_view['summary']}\n" if desk_view else "")
    )
    caller = call_fn or _call_qwen4
    try:
        res = caller(cfg, _STEER_SYSTEM, user_msg, num_predict=300, timeout=40)
    except Exception:
        res = None
    if not isinstance(res, dict):
        return {"status": "on_track", "quality_score": 80, "diagnosis": "Supervisor unavailable; continuing.", "guidance": "", "desk": desk_view}
    status = str(res.get("status") or "on_track").lower()
    if status not in ("on_track", "steer", "intervene"):
        status = "on_track"
    q = res.get("quality_score")
    q = max(0, min(100, int(round(q)))) if isinstance(q, (int, float)) and not isinstance(q, bool) else 75
    out = {
        "status": status,
        "quality_score": q,
        "diagnosis": str(res.get("diagnosis") or "")[:200],
        "guidance": str(res.get("guidance") or "")[:500],
        "desk": desk_view,
        "step": step_num,
    }
    _record("checkin", task.get("id") or "?", {"status": status, "quality_score": q, "diagnosis": out["diagnosis"], "guidance": out["guidance"]})
    return out


def request_checkin(task_id, ctx):
    route = ctx.get("route") or (None if ctx.get("remote") else "local")
    if route not in remote.MACHINE_ROUTES:
        return 403, {"error": "Supervisor check-ins are triggered at the PC or over Tailscale"}
    tid = str(task_id or "").strip()
    if not tid:
        return 400, {"error": "task id is required"}
    with _lock:
        _manual_checks.add(tid)
    audit.log("supervisor.manual_requested", tid, ctx.get("actor", "local"))
    return {"ok": True, "task_id": tid, "queued": True}


def consume_manual_checkin(task_id):
    with _lock:
        if task_id in _manual_checks:
            _manual_checks.discard(task_id)
            return True
    return False


def view(app):
    with _lock:
        recent = list(_log)[:30]
        queued = sorted(_manual_checks)
    return {
        "model": supervisor_model(app.cfg),
        "supervise_every": int(((app.cfg or {}).get("dispatch") or {}).get("supervise_every") or 5),
        "queued_checkins": queued,
        "recent": recent,
    }


def routes(app):
    return {
        ("GET", "/api/supervisor"): lambda a, p, ctx: view(a),
        ("POST", "/api/supervisor/checkin"): lambda a, p, ctx: request_checkin((p or {}).get("id"), ctx),
    }

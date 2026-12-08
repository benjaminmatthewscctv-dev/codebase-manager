"""Reinforcement Learning & Self-Improvement Layer across all levels of agent control and access.

Captures execution outcomes (tool calls, local/cloud agent tasks, dispatcher routing, and Office trophy rewards),
distills recurring failure modes into actionable guardrails, tracks per-executor/model and per-tool reliability
scores (EMA Q-values), and injects context-relevant learned lessons into prompts before agents act.

Standard library only. Persisted at data/reinforcement.json.
"""
import json
import os
import re
import threading
import time
import uuid

from . import audit, config, remote

MAX_EPISODES = 200
MAX_LESSONS = 60
EMA_ALPHA = 0.22
SAVE_INTERVAL_S = 4.0

_lock = threading.RLock()
_loaded = False
_dirty = False
_last_save = 0.0

_state = {
    "episodes": [],      # recent RL episodes: {id, at, level, scope, executor, model, tool, reward, ok, error_kind, summary}
    "lessons": [],       # distilled guardrails & best practices: {id, key, scope, tool, kind, text, strength, hits, positive, updated}
    "scores": {          # EMA reliability & reward Q-table
        "executors": {}, # "executor:model" -> {ema_reward, ok, fail, total, updated}
        "tools": {},     # "tool:scope" -> {ema_reward, ok, fail, total, updated}
    },
    "stats": {
        "total_episodes": 0,
        "total_ok": 0,
        "total_fail": 0,
        "total_rewards": 0,
    },
}

# Built-in error-signature -> actionable guardrail distillation patterns
_ERROR_PATTERNS = [
    (
        "empty_report",
        re.compile(r"no report|empty.*report|exhausted.*tool|out of steps", re.I),
        "Stop calling tools with at least 2 steps remaining and write a concise plain-text final report summarizing everything already verified.",
    ),
    (
        "json_tool_syntax",
        re.compile(r"expected\s*'\{'\s*in tool call|invalid json|malformed.*arguments|must be a json", re.I),
        "Always emit strictly valid JSON objects for tool arguments — double-check quotes, braces, and parameter types before calling a tool.",
    ),
    (
        "path_not_found",
        re.compile(r"no such file|cannot find the path|does not exist|not found|FileNotFoundError", re.I),
        "Verify file and directory paths with list_files or glob_files before calling read_file, replace_in_file, or delete_file.",
    ),
    (
        "missing_arg",
        re.compile(r"give the path|no command to run|must be text|missing.*required|give a short reason", re.I),
        "Check every required tool parameter (path, command, reason, old_text/new_text) and supply non-empty values before invoking the tool.",
    ),
    (
        "permission_scope",
        re.compile(r"read-only|not allowed|denied|refused|credential files stay closed|outside.*workroom|cannot write", re.I),
        "Respect the current access scope (read-only vs workroom vs machine): never read credential files or write outside the allowed root; request elevated scope if needed.",
    ),
    (
        "replace_mismatch",
        re.compile(r"not found in|multiple times|more than once|did not match|old_text", re.I),
        "Read the exact surrounding lines of a file first so replace_in_file / multi_edit target text matches verbatim and uniquely.",
    ),
    (
        "timeout_or_hang",
        re.compile(r"timed out|past its.*limit|TimeoutExpired|deadline", re.I),
        "Keep shell commands bounded and non-interactive (avoid watch loops or huge recursive scans) so commands finish well inside the timeout.",
    ),
    (
        "network_or_ollama",
        re.compile(r"connection refused|unreachable|urlopen|http.*50\d|socket|reset by peer", re.I),
        "When a network or local endpoint fails transiently, report the exact failure cleanly instead of retrying blindly in a loop.",
    ),
    (
        "workroom_mirror",
        re.compile(r"cannot mirror itself|folder that contains it", re.I),
        "Never mirror a bare drive root or parent folder containing the workroom; target a specific project folder or scratch workroom.",
    ),
]


def _path():
    return config.DATA / "reinforcement.json"


def _short(text, limit=180):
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
                    if isinstance(raw.get("episodes"), list):
                        _state["episodes"] = raw["episodes"][-MAX_EPISODES:]
                    if isinstance(raw.get("lessons"), list):
                        _state["lessons"] = raw["lessons"][-MAX_LESSONS:]
                    if isinstance(raw.get("scores"), dict):
                        for k in ("executors", "tools"):
                            if isinstance(raw["scores"].get(k), dict):
                                _state["scores"][k] = raw["scores"][k]
                    if isinstance(raw.get("stats"), dict):
                        _state["stats"].update(raw["stats"])
        except Exception:
            pass


def _save(force=False):
    global _dirty, _last_save
    now = time.time()
    with _lock:
        if not force and not _dirty:
            return
        if not force and (now - _last_save) < SAVE_INTERVAL_S:
            return
        _dirty = False
        _last_save = now
        snapshot = json.loads(json.dumps(_state))
    p = _path()
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(snapshot, indent=2), encoding="utf-8")
        os.replace(tmp, p)
    except OSError:
        pass


def _update_ema(bucket, key, reward, ok):
    if not key:
        return
    rec = bucket.get(key)
    now = time.time()
    if not isinstance(rec, dict):
        rec = {"ema_reward": round(float(reward), 3), "ok": 0, "fail": 0, "total": 0, "updated": now}
        bucket[key] = rec
    else:
        prev = float(rec.get("ema_reward") or 0.0)
        rec["ema_reward"] = round(prev * (1.0 - EMA_ALPHA) + float(reward) * EMA_ALPHA, 3)
        rec["updated"] = now
    rec["total"] = int(rec.get("total") or 0) + 1
    if ok:
        rec["ok"] = int(rec.get("ok") or 0) + 1
    else:
        rec["fail"] = int(rec.get("fail") or 0) + 1
    # Cap dictionary size so old keys never grow unbounded
    if len(bucket) > 80:
        oldest = sorted(bucket.items(), key=lambda kv: float(kv[1].get("updated") or 0))[:-60]
        for k, _ in oldest:
            bucket.pop(k, None)


def _distill_error_lesson(tool="", scope="", error=""):
    err = _short(error, 220)
    for kind, rx, advice in _ERROR_PATTERNS:
        if rx.search(err):
            prefix = f"When using `{tool}`" + (f" ({scope})" if scope else "") + ": " if tool else ""
            return kind, prefix + advice
    if tool and err:
        return "tool_error", f"When using `{tool}`, avoid repeating this past error: {_short(err, 120)}"
    if err:
        return "task_error", f"Avoid this past execution failure: {_short(err, 130)}"
    return "", ""


def _upsert_lesson(key, text, scope="", tool="", kind="guardrail", delta=0.35, positive=False):
    clean = _short(text, 220)
    if not clean:
        return None
    now = time.time()
    norm_key = re.sub(r"[^a-z0-9:_-]+", "_", str(key or clean[:48]).lower()).strip("_")
    with _lock:
        for item in _state["lessons"]:
            if item.get("key") == norm_key:
                item["strength"] = round(max(0.1, min(5.0, float(item.get("strength") or 1.0) + delta)), 2)
                item["hits"] = int(item.get("hits") or 1) + 1
                item["updated"] = now
                if clean and len(clean) >= len(item.get("text") or ""):
                    item["text"] = clean
                return dict(item)
        entry = {
            "id": "les-" + uuid.uuid4().hex[:8],
            "key": norm_key,
            "scope": str(scope or "all"),
            "tool": str(tool or ""),
            "kind": str(kind or "guardrail"),
            "text": clean,
            "strength": round(max(0.4, min(5.0, 1.0 + delta)), 2),
            "hits": 1,
            "positive": bool(positive),
            "updated": now,
        }
        _state["lessons"].append(entry)
        # Keep the strongest / freshest lessons
        if len(_state["lessons"]) > MAX_LESSONS:
            _state["lessons"].sort(key=lambda x: (float(x.get("strength") or 0), float(x.get("updated") or 0)), reverse=True)
            del _state["lessons"][MAX_LESSONS:]
        return dict(entry)


def _append_episode(ep):
    global _dirty
    _state["episodes"].append(ep)
    del _state["episodes"][:-MAX_EPISODES]
    st = _state["stats"]
    st["total_episodes"] = int(st.get("total_episodes") or 0) + 1
    if ep.get("ok"):
        st["total_ok"] = int(st.get("total_ok") or 0) + 1
    else:
        st["total_fail"] = int(st.get("total_fail") or 0) + 1
    _dirty = True


def record_tool_outcome(tool, scope="workroom", ok=True, error="", refused=False):
    """Level 1 RL hook: record tool-level success/error from localagent.Runner.call."""
    _load()
    t_name = str(tool or "").strip()
    sc = str(scope or "workroom").strip()
    reward = 0.25 if ok else (-0.85 if refused else -0.65)
    err_kind, lesson_txt = ("", "") if ok else _distill_error_lesson(tool=t_name, scope=sc, error=error)
    with _lock:
        _update_ema(_state["scores"]["tools"], f"{t_name}:{sc}", reward, ok)
        if not ok:
            if lesson_txt:
                _upsert_lesson(f"tool:{t_name}:{err_kind}", lesson_txt, scope=sc, tool=t_name, kind=err_kind, delta=0.35, positive=False)
            _append_episode({
                "id": "ep-" + uuid.uuid4().hex[:8],
                "at": time.time(),
                "level": "tool",
                "scope": sc,
                "executor": "local",
                "model": "",
                "tool": t_name,
                "reward": reward,
                "ok": False,
                "error_kind": err_kind,
                "summary": _short(error, 140),
            })
        else:
            # Gently mark dirty for EMA updates without spamming episodes for every single clean read_file
            global _dirty
            _dirty = True
    _save(force=not ok)


def record_task_outcome(task_id, prompt, executor="local", model="", scope="read",
                        ok=True, cancelled=False, error="", turns=0, seconds=0.0):
    """Level 2 RL hook: record end-to-end task outcome across all executors (Claude, Gemini, Local/Qwen)."""
    _load()
    if cancelled:
        return
    ex = str(executor or "local").strip()
    mod = str(model or "").strip()
    sc = str(scope or "read").strip()
    # Reward scales slightly better for fast, clean completions; penalizes failures
    if ok:
        reward = 1.0 if (turns <= 12) else 0.8
    else:
        reward = -1.0
    err_kind, lesson_txt = ("", "") if ok else _distill_error_lesson(tool="", scope=sc, error=error)
    with _lock:
        _update_ema(_state["scores"]["executors"], f"{ex}:{mod or 'default'}", reward, ok)
        if not ok and lesson_txt:
            _upsert_lesson(f"task:{sc}:{err_kind}", lesson_txt, scope=sc, tool="", kind=err_kind, delta=0.45, positive=False)
        elif ok:
            # Slightly decay old negative guardrail pressure when tasks succeed cleanly in this scope
            for les in _state["lessons"]:
                if not les.get("positive") and les.get("scope") in (sc, "all"):
                    les["strength"] = round(max(0.25, float(les.get("strength") or 1.0) - 0.04), 2)
        _append_episode({
            "id": "ep-" + uuid.uuid4().hex[:8],
            "at": time.time(),
            "level": "dispatch",
            "scope": sc,
            "executor": ex,
            "model": mod,
            "tool": "",
            "task_id": str(task_id or ""),
            "reward": reward,
            "ok": bool(ok),
            "error_kind": err_kind,
            "summary": _short(error if not ok else f"Completed in {turns} turns ({seconds:.0f}s): {prompt}", 150),
        })
    _save(force=True)
    audit.log("reinforce.task", task_id=task_id, executor=ex, model=mod, ok=ok, reward=reward, error_kind=err_kind)


def record_reward(level="office", actor="Team", reward=1.0, lesson="", scope="office", tool="", context=""):
    """Level 3/4 RL hook: record explicit positive or negative reinforcement (trophy awards, owner feedback)."""
    _load()
    r = max(-1.5, min(1.5, float(reward)))
    ok = r >= 0
    with _lock:
        _state["stats"]["total_rewards"] = int(_state["stats"].get("total_rewards") or 0) + 1
        les = None
        if lesson:
            key = f"{level}:{actor}:{lesson[:32]}"
            les = _upsert_lesson(key, lesson, scope=scope, tool=tool,
                                 kind=("best_practice" if ok else "guardrail"),
                                 delta=(0.5 if ok else 0.45), positive=ok)
        _append_episode({
            "id": "ep-" + uuid.uuid4().hex[:8],
            "at": time.time(),
            "level": str(level or "office"),
            "scope": str(scope or "all"),
            "executor": str(actor or "agent"),
            "model": "",
            "tool": str(tool or ""),
            "reward": round(r, 2),
            "ok": ok,
            "error_kind": "" if ok else "feedback",
            "summary": _short(context or lesson or f"Reward {r:+.1f} for {actor}", 150),
        })
    _save(force=True)
    audit.log("reinforce.reward", level=level, actor=actor, reward=r)
    return {"ok": True, "lesson": les}


def lessons_for(query="", scope="", executor="", tool_names=None, max_items=6, max_chars=900):
    """Retrieve the highest-signal learned guardrails & positive strategies relevant to this agent run."""
    _load()
    q_words = set(re.findall(r"[a-z0-9_]{3,}", str(query or "").lower()))
    t_set = {str(t).lower() for t in (tool_names or [])}
    sc = str(scope or "").lower()

    with _lock:
        candidates = list(_state["lessons"])

    if not candidates:
        return ""

    scored = []
    for item in candidates:
        score = float(item.get("strength") or 1.0)
        isc = str(item.get("scope") or "all").lower()
        itool = str(item.get("tool") or "").lower()
        if sc and isc == sc:
            score += 0.9
        elif isc == "all":
            score += 0.3
        elif sc and isc != sc and isc == "office":
            continue
        if itool and t_set and itool in t_set:
            score += 1.1
        l_words = set(re.findall(r"[a-z0-9_]{3,}", str(item.get("text") or "").lower()))
        overlap = len(q_words & l_words)
        if overlap:
            score += min(1.0, overlap * 0.25)
        scored.append((score, item))

    scored.sort(key=lambda x: x[0], reverse=True)
    chosen = [it for _, it in scored[:max_items]]
    if not chosen:
        return ""

    lines = ["LEARNED FROM PAST EXPERIENCE (Reinforcement Guardrails — follow strictly to avoid past errors):"]
    for it in chosen:
        tag = "✓" if it.get("positive") else "!"
        lines.append(f"- [{tag}] {it['text']}")
    out = "\n".join(lines)
    return out[:max_chars]


def reliability_hint(executor, model=""):
    """Return EMA reliability dict for an executor/model pair, or None if unseen."""
    _load()
    key = f"{executor}:{model or 'default'}"
    with _lock:
        rec = _state["scores"]["executors"].get(key)
        return dict(rec) if rec else None


def snapshot(app=None, ctx=None):
    _load()
    with _lock:
        st = dict(_state["stats"])
        tot = int(st.get("total_episodes") or 0)
        ok_n = int(st.get("total_ok") or 0)
        rate = round(100.0 * ok_n / tot, 1) if tot > 0 else 100.0
        lessons = sorted(_state["lessons"], key=lambda x: float(x.get("strength") or 0), reverse=True)
        return {
            "ok": True,
            "stats": {**st, "success_rate": rate, "active_lessons": len(lessons)},
            "scores": json.loads(json.dumps(_state["scores"])),
            "lessons": lessons[:30],
            "episodes": list(reversed(_state["episodes"][-30:])),
        }


def feedback(app, body, ctx):
    _load()
    route = ctx.get("route") or (None if ctx.get("remote") else "local")
    if route not in remote.ROUTES:
        return 403, {"error": "Reinforcement feedback requires a paired device or local access"}
    b = body or {}
    action = str(b.get("action") or "feedback").strip().lower()
    if action == "delete_lesson":
        lid = str(b.get("id") or "").strip()
        with _lock:
            before = len(_state["lessons"])
            _state["lessons"] = [x for x in _state["lessons"] if x.get("id") != lid]
            removed = len(_state["lessons"]) < before
        if removed:
            _save(force=True)
        return {"ok": True, "removed": removed}
    if action == "prune":
        with _lock:
            _state["lessons"] = [x for x in _state["lessons"] if float(x.get("strength") or 0) >= 0.6]
        _save(force=True)
        return {"ok": True, "remaining": len(_state["lessons"])}
    reward = float(b.get("reward", 1.0))
    lesson = str(b.get("lesson") or "").strip()
    level = str(b.get("level") or "owner").strip()
    scope = str(b.get("scope") or "all").strip()
    tool = str(b.get("tool") or "").strip()
    actor = str(b.get("actor") or ctx.get("actor") or "owner").strip()
    context = str(b.get("context") or "").strip()
    return record_reward(level=level, actor=actor, reward=reward, lesson=lesson, scope=scope, tool=tool, context=context)


def state(app):
    _load()
    with _lock:
        st = _state["stats"]
        tot = int(st.get("total_episodes") or 0)
        ok_n = int(st.get("total_ok") or 0)
        return {
            "episodes": tot,
            "lessons": len(_state["lessons"]),
            "success_rate": round(100.0 * ok_n / tot, 1) if tot > 0 else 100.0,
        }


def routes(app):
    return {
        ("GET", "/api/reinforce"): lambda a, p, ctx: snapshot(a, ctx),
        ("POST", "/api/reinforce/feedback"): lambda a, p, ctx: feedback(a, p, ctx),
    }

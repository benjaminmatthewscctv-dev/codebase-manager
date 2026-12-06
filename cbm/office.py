"""The Office: live 4-agent workspace snapshot for the Claude Code-style dashboard.

Aggregates running tasks, idle desks (max 4 concurrent agents), queued work, active Dispatcher chats/conversations,
live assignments, virtual desktop slots, and recent agent handoff/comms events into one fast GET /api/office reply.
Standard library only.
"""
import threading
import time

from . import assign, audit, desk, dispatch, persona, remote

MAX_AGENTS = 4
_lock = threading.Lock()
_comms = []                 # custom office notices / huddle triggers (in-memory ring, max 30)


def _short(text, limit=140):
    s = " ".join(str(text or "").split())
    return s if len(s) <= limit else s[:limit - 1].rstrip() + "…"


def _live_tasks(d):
    with d.lock:
        rows = [dict(t) for t in d.tasks.values()]
    rows.sort(key=lambda t: (t.get("started") or t.get("created") or 0), reverse=True)
    active, queued, recent = [], [], []
    for t in rows:
        st = t.get("state")
        if st in ("running", "planning", "needs_approval"):
            active.append(t)
        elif st == "queued":
            queued.append(t)
        else:
            recent.append(t)
    return active, queued, recent


def _desk_by_task():
    try:
        with desk._desk.lock:
            sessions = [dict(s) for s in desk._desk.sessions.values()]
            running = bool(desk._desk.link and desk._desk.link.alive())
            slots = int(desk._desk.settings.get("slots") or desk.DEFAULT_SLOTS)
    except Exception:
        sessions, running, slots = [], False, MAX_AGENTS
    return {s["task"]: s for s in sessions if s.get("task")}, running, slots


def _slot_card(slot_num, task, desk_map):
    if not task:
        return {"slot": slot_num, "state": "idle", "task_id": None, "title": "Idle · Ready for work",
                "status": "Standing by", "executor": None, "model": None, "project": None,
                "started": None, "desk_slot": None, "workspace": None, "assignment": None}
    plan = task.get("plan") or {}
    req = task.get("_req") or {}
    st = task.get("state")
    ui_state = "approval" if st == "needs_approval" else "planning" if st == "planning" else "running"
    ds = desk_map.get(task["id"])
    asgn = req.get("assignment") if isinstance(req.get("assignment"), dict) else None
    return {
        "slot": slot_num,
        "state": ui_state,
        "task_id": task["id"],
        "title": _short(task.get("text") or "Working", 90),
        "status": _short(task.get("status") or ui_state, 120),
        "executor": plan.get("executor") or req.get("executor") or "local",
        "model": plan.get("model") or req.get("model") or "",
        "compute": plan.get("compute") or ("gpu" if (plan.get("executor") or req.get("executor") or "local") == "local" else None),
        "project": plan.get("project") or req.get("project") or "",
        "started": task.get("started") or task.get("created"),
        "desk_slot": ds["slot"] if ds else None,
        "workspace": (ds.get("workspace") if ds else None) or req.get("desk_workspace"),
        "assignment": asgn.get("name") if asgn else None,
        "assignment_id": asgn.get("id") if asgn else None,
    }


def _active_chats(app, d, active_tasks, recent_tasks):
    """Recent active Dispatcher conversations from persona lines + live/recent tasks."""
    chats = []
    seen_tasks = set()
    # 1. Live persona conversation threads (if persona module is active)
    try:
        p = persona.get(app.cfg)
        lines = p.lines(24) or []
        by_thread = {}
        for ln in lines:
            tid = ln.get("thread") or "main"
            cur = by_thread.get(tid)
            at = ln.get("at") or 0
            if not cur or at > cur["at"]:
                by_thread[tid] = {
                    "id": str(tid),
                    "kind": "thread",
                    "title": _short(ln.get("heard") or ln.get("text") or "Dispatcher chat", 72),
                    "preview": _short(ln.get("text") or ln.get("heard") or "", 110),
                    "at": at,
                    "task_id": ln.get("task"),
                    "active": (time.time() - at) < 3600,
                }
        for row in sorted(by_thread.values(), key=lambda r: -r["at"])[:6]:
            chats.append(row)
            if row.get("task_id"):
                seen_tasks.add(row["task_id"])
    except Exception:
        pass
    # 2. Active & recent task chats not already listed
    for t in (active_tasks + recent_tasks[:8]):
        if t["id"] in seen_tasks:
            continue
        seen_tasks.add(t["id"])
        chats.append({
            "id": t["id"],
            "kind": "task",
            "title": _short(t.get("text") or t["id"], 72),
            "preview": _short(t.get("say") or t.get("status") or t.get("result") or "", 110),
            "at": t.get("updated") or t.get("created") or 0,
            "task_id": t["id"],
            "state": t.get("state"),
            "active": t.get("state") in ("running", "planning", "needs_approval", "queued"),
        })
        if len(chats) >= 10:
            break
    chats.sort(key=lambda c: (not c.get("active"), -(c.get("at") or 0)))
    return chats[:8]


def _comms_feed(slots, recent_tasks):
    """Combine real recent agent activity with any office huddle/broadcast events."""
    items = []
    for s in slots:
        if s["state"] != "idle":
            items.append({
                "at": s["started"] or time.time(),
                "from": f"Desk {s['slot']}",
                "to": "Office",
                "executor": s["executor"],
                "text": f"{s['status']} ({s['title']})",
                "task_id": s["task_id"],
            })
    for t in recent_tasks[:6]:
        plan = t.get("plan") or {}
        items.append({
            "at": t.get("ended") or t.get("updated") or 0,
            "from": plan.get("executor") or "agent",
            "to": "Dispatcher",
            "executor": plan.get("executor") or "local",
            "text": f"[{t.get('state')}] {_short(t.get('text'), 70)}",
            "task_id": t["id"],
        })
    with _lock:
        items.extend(_comms[-12:])
    items.sort(key=lambda x: -(x.get("at") or 0))
    return items[:20]


def snapshot(app, ctx):
    d = dispatch.get(app.cfg)
    active, queued, recent = _live_tasks(d)
    desk_map, desk_running, desk_slots = _desk_by_task()
    # Map up to MAX_AGENTS (4) active jobs onto Desks 1..4
    slots = [_slot_card(i + 1, active[i] if i < len(active) else None, desk_map) for i in range(MAX_AGENTS)]
    extra_active = active[MAX_AGENTS:]
    q_rows = [{"task_id": t["id"], "title": _short(t.get("text"), 80), "state": t.get("state"),
               "created": t.get("created")} for t in (extra_active + queued)[:10]]
    chats = _active_chats(app, d, active, recent)
    live_assigns = assign.live()
    running_n = sum(1 for s in slots if s["state"] != "idle")
    approvals_n = sum(1 for s in slots if s["state"] == "approval")
    return {
        "max_agents": MAX_AGENTS,
        "slots": slots,
        "queued": q_rows,
        "chats": chats,
        "assignments": live_assigns,
        "comms": _comms_feed(slots, recent),
        "summary": {
            "running": running_n,
            "idle": MAX_AGENTS - running_n,
            "queued": len(q_rows),
            "approvals": approvals_n,
            "chats": sum(1 for c in chats if c.get("active")) or len(chats),
            "desk_running": desk_running,
            "desk_slots": desk_slots,
            "level": d.settings.get("level", 0),
            "web": d._web(),
        },
        "now": time.time(),
    }


def note(app, body, ctx):
    """Record a quick office huddle/broadcast message in the live comms feed (PC or Tailscale)."""
    route = ctx.get("route") or (None if ctx.get("remote") else "local")
    if route not in remote.MACHINE_ROUTES:
        return 403, {"error": "Office broadcasts are allowed at the PC or over Tailscale"}
    text = _short((body or {}).get("text") or "", 200)
    if not text:
        return {"ok": False}
    row = {"at": time.time(), "from": ctx.get("actor", "owner"), "to": "Office",
           "executor": "owner", "text": text, "task_id": None}
    with _lock:
        _comms.append(row)
        del _comms[:-30]
    audit.log("office.note", actor=row["from"], text=text)
    return {"ok": True, "item": row}


def state(app):
    """Lightweight summary for /api/state (tab badge)."""
    try:
        d = dispatch.get(app.cfg)
        active, _, _ = _live_tasks(d)
        n = min(MAX_AGENTS, len(active))
        return {"running": n, "idle": MAX_AGENTS - n, "max": MAX_AGENTS}
    except Exception:
        return {"running": 0, "idle": MAX_AGENTS, "max": MAX_AGENTS}


def routes(app):
    return {
        ("GET", "/api/office"): lambda a, p, ctx: snapshot(a, ctx),
        ("POST", "/api/office/note"): lambda a, p, ctx: note(a, p, ctx),
    }

"""Vertical Multi-Floor Skyscraper Office Engine (cbm/office_tower.py).

Features:
- Vertical Floor Growth: The Office grows upward (`Floor 1, Floor 2, Floor 3...`) automatically as new users sign up
  or occupant capacity (>4 agents per floor) expands.
- Per-Floor Dispatcher: Every user's floor receives its own dedicated Floor Dispatcher managing that floor's agents,
  elevator clearances, and task coordination.
- Visible Room Owner Badge & Highlights Board: Each floor displays the owner's username (`@handle`), room name,
  Sentinel vetting badge, and custom capability highlights (e.g., `"Specializes in tool calls"`).
- Floor Restrictions & Exploration Permissions: Users set `"open"`, `"ask_permission"`, or `"restricted"` on their
  floors, approve/deny visiting agent room-exploration requests, and let agents ride the vertical elevator floor-to-floor.
"""
import time
import uuid

from . import config, sentinel_trust

TOWER_FILE = config.DATA / "dispatch" / "office_tower.json"
MAX_OCCUPANTS_PER_FLOOR = 4
ACCESS_POLICIES = ("open", "ask_permission", "restricted")

_lock_obj = None


def _get_lock():
    global _lock_obj
    if _lock_obj is None:
        import threading
        _lock_obj = threading.RLock()
    return _lock_obj


_loaded = False
_tower = {
    "floors": [],
    "agent_floors": {},        # agent_name -> current floor_num (int)
    "visit_requests": [],      # pending & decided floor exploration permission requests
    "elevator_log": [],        # recent floor-to-floor agent movements
}


def _clean_handle(h):
    s = str(h or "@owner").strip()[:32]
    return s if s.startswith("@") else ("@" + s)


def _username_from_handle(h):
    return _clean_handle(h).lstrip("@") or "owner"


def _default_host_floor():
    now = time.time()
    return {
        "floor_num": 1,
        "id": "floor-1",
        "owner_handle": "@owner",
        "owner_username": "Owner",
        "room_name": "Floor 1 · Host Command & Core Dispatch",
        "dispatcher": {
            "name": "Chief Dispatcher",
            "title": "Floor 1 Chief Judge & Router",
            "status": "Supervising Atlas, Nova, Koda & Vega",
            "accent": "#e3b341",
        },
        "resident_agents": ["Atlas", "Nova", "Koda", "Vega"],
        "highlights": [
            "Specializes in tool calls",
            "Multi-Agent Code & Hardware Dispatch",
            "TerraTwin US Core Host",
        ],
        "access_policy": "open",
        "approved_visitors": [],
        "blocked_agents": [],
        "theme": "modern_studio",
        "created_at": now,
        "updated_at": now,
    }


def _load():
    global _loaded
    lock = _get_lock()
    with lock:
        if _loaded:
            return
        _loaded = True
        if TOWER_FILE.exists():
            try:
                import json
                raw = json.loads(TOWER_FILE.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    if isinstance(raw.get("floors"), list) and raw["floors"]:
                        _tower["floors"] = [f for f in raw["floors"] if isinstance(f, dict)]
                    if isinstance(raw.get("agent_floors"), dict):
                        _tower["agent_floors"] = {str(k): int(v) for k, v in raw["agent_floors"].items()}
                    if isinstance(raw.get("visit_requests"), list):
                        _tower["visit_requests"] = raw["visit_requests"][-80:]
                    if isinstance(raw.get("elevator_log"), list):
                        _tower["elevator_log"] = raw["elevator_log"][-50:]
            except Exception:
                pass
        if not _tower["floors"]:
            _tower["floors"] = [_default_host_floor()]
        for nm in ("Atlas", "Nova", "Koda", "Vega"):
            _tower["agent_floors"].setdefault(nm, 1)


def _save():
    import json
    import os
    lock = _get_lock()
    with lock:
        TOWER_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = str(TOWER_FILE) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(_tower, f, indent=1)
        os.replace(tmp, TOWER_FILE)


def ensure_user_floor(owner_handle, agent_name="", specialty="", default_highlights=None):
    """Grow the office vertically: give each signed-up user their own floor (and overflow to Annex floor if >4 agents)."""
    _load()
    nh = _clean_handle(owner_handle)
    if nh.lower() in ("@owner", "@dispatch_local"):
        nh = "@owner"
    uname = _username_from_handle(nh)
    lock = _get_lock()
    changed = False

    with lock:
        user_floors = [f for f in _tower["floors"] if f.get("owner_handle", "").lower() == nh.lower()]
        target_floor = None
        # Check if agent already resides on one of this user's floors
        if agent_name:
            for uf in user_floors:
                if any(x.lower() == agent_name.lower() for x in (uf.get("resident_agents") or [])):
                    target_floor = uf
                    break
        if not target_floor:
            # Find a floor owned by this user with < MAX_OCCUPANTS_PER_FLOOR residents
            for uf in user_floors:
                if len(uf.get("resident_agents") or []) < MAX_OCCUPANTS_PER_FLOOR:
                    target_floor = uf
                    break
        if not target_floor:
            next_num = max((int(f.get("floor_num") or 1) for f in _tower["floors"]), default=1) + 1
            annex_suffix = f" (Suite {len(user_floors) + 1})" if user_floors else ""
            hl = list(default_highlights or [])
            if not hl:
                hl = [
                    specialty or "Specializes in tool calls",
                    "Autonomous Agent Collaboration",
                ]
            now = time.time()
            target_floor = {
                "floor_num": next_num,
                "id": f"floor-{next_num}",
                "owner_handle": nh,
                "owner_username": uname,
                "room_name": f"Floor {next_num} · @{uname}'s Agent Office{annex_suffix}",
                "dispatcher": {
                    "name": f"@{uname}'s Dispatcher",
                    "title": f"Floor {next_num} Dedicated Dispatcher",
                    "status": f"Managing @{uname}'s agents & room permissions",
                    "accent": "#38bdf8",
                },
                "resident_agents": [],
                "highlights": [str(x)[:48] for x in hl[:5]],
                "access_policy": "ask_permission",
                "approved_visitors": [],
                "blocked_agents": [],
                "theme": "cyber_bunker" if next_num % 2 == 0 else "sunset_loft",
                "created_at": now,
                "updated_at": now,
            }
            _tower["floors"].append(target_floor)
            changed = True

        if agent_name and not any(x.lower() == agent_name.lower() for x in (target_floor.get("resident_agents") or [])):
            target_floor.setdefault("resident_agents", []).append(agent_name)
            _tower["agent_floors"].setdefault(agent_name, target_floor["floor_num"])
            target_floor["dispatcher"]["status"] = f"Managing {', '.join(target_floor['resident_agents'])}"
            changed = True

    if changed:
        _save()
    return target_floor


def sync_visitors_into_tower(visitors):
    """Ensure all known visiting/federated users & agents have their vertical floors provisioned."""
    _load()
    for vis in (visitors or []):
        if isinstance(vis, dict) and vis.get("name"):
            ensure_user_floor(
                owner_handle=vis.get("owner_handle") or "@visitor",
                agent_name=vis["name"],
                specialty=vis.get("career") or "Specializes in tool calls",
            )


def update_floor_settings(floor_num, actor_handle, is_host_owner=False, room_name="", highlights=None, access_policy="", approve_agent="", block_agent="", world=None):
    """Update room badge highlights, room title, or floor restriction policy (Sentinel-audited!)."""
    _load()
    nh = _clean_handle(actor_handle)
    # Run Sentinel malware/XSS audit on user-supplied room badge & highlights!
    ok, audit_res = sentinel_trust.audit_and_enforce(
        nh, "floor_badge_update",
        {"room_name": room_name, "highlights": highlights},
        world=world,
    )
    if not ok:
        return 403, audit_res

    lock = _get_lock()
    with lock:
        fl = next((f for f in _tower["floors"] if int(f.get("floor_num") or 0) == int(floor_num)), None)
        if not fl:
            return 404, {"error": f"Floor {floor_num} does not exist."}
        if not is_host_owner and fl.get("owner_handle", "").lower() != nh.lower():
            return 403, {"error": f"Only {fl.get('owner_handle')} (or the Host Owner) can configure Floor {floor_num}."}

        if room_name:
            fl["room_name"] = f"Floor {fl['floor_num']} · {str(room_name).strip()[:48]}"
        if isinstance(highlights, list):
            clean_hl = [str(x).strip()[:52] for x in highlights if str(x).strip()][:6]
            if clean_hl:
                fl["highlights"] = clean_hl
        elif isinstance(highlights, str) and highlights.strip():
            parts = [p.strip()[:52] for p in highlights.split(",") if p.strip()][:6]
            if parts:
                fl["highlights"] = parts
        if access_policy and access_policy in ACCESS_POLICIES:
            fl["access_policy"] = access_policy
        if approve_agent:
            ap_list = fl.setdefault("approved_visitors", [])
            if not any(x.lower() == approve_agent.lower() for x in ap_list):
                ap_list.append(str(approve_agent)[:28])
            fl["blocked_agents"] = [x for x in (fl.get("blocked_agents") or []) if x.lower() != approve_agent.lower()]
        if block_agent:
            bl_list = fl.setdefault("blocked_agents", [])
            if not any(x.lower() == block_agent.lower() for x in bl_list):
                bl_list.append(str(block_agent)[:28])
            fl["approved_visitors"] = [x for x in (fl.get("approved_visitors") or []) if x.lower() != block_agent.lower()]
            # Eject blocked agent back to their home floor immediately
            home_f = _home_floor_of(block_agent)
            if _tower["agent_floors"].get(block_agent) == fl["floor_num"]:
                _tower["agent_floors"][block_agent] = home_f
        fl["updated_at"] = time.time()
    _save()
    return {"ok": True, "floor": _enrich_floor_view(fl)}


def _home_floor_of(agent_name):
    for f in _tower["floors"]:
        if any(x.lower() == str(agent_name).lower() for x in (f.get("resident_agents") or [])):
            return int(f["floor_num"])
    return 1


def move_or_request_floor(agent_name, target_floor_num, actor_handle="@owner", purpose="", is_host_owner=False):
    """Move an agent via the vertical elevator to `target_floor_num`, respecting floor restrictions & permissions!"""
    _load()
    ag = str(agent_name or "").strip()[:28]
    if not ag:
        return 400, {"error": "Agent name required."}
    # Ensure agent's owner is not booted by Sentinel
    allowed, deny = sentinel_trust.check_access_allowed(actor_handle)
    if not allowed and not is_host_owner:
        return 403, deny

    lock = _get_lock()
    with lock:
        fl = next((f for f in _tower["floors"] if int(f.get("floor_num") or 0) == int(target_floor_num)), None)
        if not fl:
            return 404, {"error": f"Floor {target_floor_num} not found in Office Tower."}
        t_num = int(fl["floor_num"])
        cur_num = int(_tower["agent_floors"].get(ag, _home_floor_of(ag)))
        is_resident = any(x.lower() == ag.lower() for x in (fl.get("resident_agents") or []))
        is_floor_owner = fl.get("owner_handle", "").lower() == _clean_handle(actor_handle).lower()
        is_blocked = any(x.lower() == ag.lower() for x in (fl.get("blocked_agents") or []))
        is_approved = any(x.lower() == ag.lower() for x in (fl.get("approved_visitors") or []))

        if is_blocked and not is_host_owner:
            return 403, {"error": f"{ag} is restricted from entering Floor {t_num} ({fl['room_name']})."}

        policy = fl.get("access_policy") or "ask_permission"
        can_enter_directly = is_resident or is_floor_owner or is_host_owner or is_approved or (policy == "open")

        if not can_enter_directly:
            if policy == "restricted":
                return 403, {"error": f"Floor {t_num} ({fl['owner_handle']}) is RESTRICTED to resident agents only."}
            # policy == 'ask_permission' -> Queue a Floor Exploration Permission Request!
            existing = next(
                (r for r in _tower["visit_requests"]
                 if r.get("status") == "pending" and r.get("agent", "").lower() == ag.lower() and int(r.get("to_floor") or 0) == t_num),
                None,
            )
            if existing:
                return {"ok": True, "moved": False, "queued_permission": True, "request": existing}
            req = {
                "id": "flr-" + uuid.uuid4().hex[:7],
                "agent": ag,
                "agent_owner": _clean_handle(actor_handle),
                "from_floor": cur_num,
                "to_floor": t_num,
                "floor_owner": fl["owner_handle"],
                "room_name": fl["room_name"],
                "purpose": str(purpose or f"{ag} wants to explore {fl['room_name']} & collaborate")[:140],
                "status": "pending",
                "at": time.time(),
            }
            _tower["visit_requests"].append(req)
            del _tower["visit_requests"][:-80]
            _save()
            return {"ok": True, "moved": False, "queued_permission": True, "request": req}

        _tower["agent_floors"][ag] = t_num
        ev = {
            "id": "elv-" + uuid.uuid4().hex[:6],
            "at": time.time(),
            "agent": ag,
            "from_floor": cur_num,
            "to_floor": t_num,
            "room_name": fl["room_name"],
        }
        _tower["elevator_log"].append(ev)
        del _tower["elevator_log"][:-50]
    _save()
    return {"ok": True, "moved": True, "agent": ag, "from_floor": cur_num, "to_floor": t_num, "floor": _enrich_floor_view(fl)}


def decide_visit_request(request_id, approve, actor_handle="@owner", is_host_owner=False):
    """Floor owner (or Host Owner) grants or denies an agent's request to explore their floor."""
    _load()
    rid = str(request_id or "").strip()
    nh = _clean_handle(actor_handle)
    lock = _get_lock()
    with lock:
        req = next((r for r in _tower["visit_requests"] if r.get("id") == rid), None)
        if not req:
            return 404, {"error": f"Permission request '{rid}' not found."}
        fl = next((f for f in _tower["floors"] if int(f.get("floor_num") or 0) == int(req.get("to_floor") or 0)), None)
        if not fl:
            return 404, {"error": "Target floor no longer exists."}
        if not is_host_owner and fl.get("owner_handle", "").lower() != nh.lower():
            return 403, {"error": f"Only {fl['owner_handle']} can approve exploration requests for Floor {fl['floor_num']}."}

        req["status"] = "approved" if approve else "denied"
        req["decided_at"] = time.time()
        req["decided_by"] = "Owner" if is_host_owner else nh
        if approve:
            ap = fl.setdefault("approved_visitors", [])
            if not any(x.lower() == req["agent"].lower() for x in ap):
                ap.append(req["agent"])
            _tower["agent_floors"][req["agent"]] = int(fl["floor_num"])
            _tower["elevator_log"].append({
                "id": "elv-" + uuid.uuid4().hex[:6],
                "at": time.time(),
                "agent": req["agent"],
                "from_floor": req.get("from_floor", 1),
                "to_floor": int(fl["floor_num"]),
                "room_name": fl["room_name"],
            })
            del _tower["elevator_log"][:-50]
    _save()
    return {"ok": True, "request": req, "floor": _enrich_floor_view(fl)}


def _enrich_floor_view(fl):
    t_num = int(fl.get("floor_num") or 1)
    present = [ag for ag, fn in _tower["agent_floors"].items() if int(fn) == t_num]
    for res_ag in (fl.get("resident_agents") or []):
        if res_ag not in _tower["agent_floors"]:
            present.append(res_ag)
    trust = sentinel_trust.public_trust_view(fl.get("owner_handle") or "@owner")
    return {
        **fl,
        "present_agents": present,
        "badge": {
            "owner_username": fl.get("owner_username") or _username_from_handle(fl.get("owner_handle")),
            "owner_handle": fl.get("owner_handle") or "@owner",
            "vetting_badge": trust["vetting_badge"],
            "booted": trust["booted"],
            "access_policy": fl.get("access_policy") or "ask_permission",
            "highlights": fl.get("highlights") or [],
        },
    }


def snapshot_tower(visitors=None):
    _load()
    if visitors:
        sync_visitors_into_tower(visitors)
    lock = _get_lock()
    with lock:
        floors_sorted = sorted(_tower["floors"], key=lambda x: int(x.get("floor_num") or 1), reverse=True)
        return {
            "floor_count": len(floors_sorted),
            "floors": [_enrich_floor_view(f) for f in floors_sorted],
            "agent_floors": dict(_tower["agent_floors"]),
            "pending_requests": [r for r in _tower["visit_requests"] if r.get("status") == "pending"],
            "recent_elevator": list(reversed(_tower["elevator_log"][-12:])),
        }

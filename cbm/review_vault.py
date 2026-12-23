"""Admin & Assigned-Reviewer Code, Software & 3D Asset Review Dashboard + Workspace Folder Organizer.

Access Control:
  - Strictly restricted to Host Admins (`is_owner=True`) and explicitly Assigned Reviewers (`@handle` granted
    by Admin). Unassigned users and unauthenticated callers receive `403 Forbidden`.

Capabilities:
  1. Unified Review Catalog covering:
       - Code (`code_capsules`, `playbooks`)
       - Software Built (`software_builds` from `workroom/` task builds)
       - 3D World Assets (`greenery`, `cars`, `buildings`, `street_infrastructure`, `props_and_interiors`)
  2. Automatic & Manual Folder Organization Engine (`organize_workspace`):
       - Sorts and materializes every item into tidy category folders under
         `D:\\TerraTwinMegaWorld\\organized_workspace\\<folder_rel>\\` (e.g., `3d_assets/greenery/`,
         `3d_assets/cars/`, `3d_assets/buildings/`, `code/tool_capsules/`, `software/workroom_projects/`),
         moving files automatically when re-categorized and cleaning up deleted items.
  3. Full-text Search, Category/Class/Status Filtering, Source-Code & 3D-Spec Inspection, Review Verdicts
     (`approved` / `needs_changes`), Folder Re-Assignment, and Clean Deletion.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
from pathlib import Path

from . import audit, config, dev_commons, megaworld_storage

VAULT_STATE_FILE = megaworld_storage.WORLD_DB_DIR / "review_vault_state.json"
ORGANIZED_ROOT = megaworld_storage.MEGAWORLD_ROOT / "organized_workspace"
WORKROOM_ROOT = config.TOOL_DIR / "workroom"

CATEGORY_SPECS = {
    "code_capsules": {
        "id": "code_capsules",
        "label": "💻 Code & Tool Capsules",
        "artifact_class": "code",
        "folder": "code/tool_capsules",
        "emoji": "💻",
    },
    "software_builds": {
        "id": "software_builds",
        "label": "📦 Software Built",
        "artifact_class": "software",
        "folder": "software/workroom_projects",
        "emoji": "📦",
    },
    "playbooks": {
        "id": "playbooks",
        "label": "📘 Engineering Specs & Playbooks",
        "artifact_class": "code",
        "folder": "code/engineering_playbooks",
        "emoji": "📘",
    },
    "greenery": {
        "id": "greenery",
        "label": "🌿 Greenery & Flora",
        "artifact_class": "3d_asset",
        "folder": "3d_assets/greenery",
        "emoji": "🌿",
    },
    "cars": {
        "id": "cars",
        "label": "🚗 Cars & Vehicles",
        "artifact_class": "3d_asset",
        "folder": "3d_assets/cars",
        "emoji": "🚗",
    },
    "buildings": {
        "id": "buildings",
        "label": "🏢 Buildings & Houses",
        "artifact_class": "3d_asset",
        "folder": "3d_assets/buildings",
        "emoji": "🏢",
    },
    "street_infrastructure": {
        "id": "street_infrastructure",
        "label": "🚧 Street Infrastructure",
        "artifact_class": "3d_asset",
        "folder": "3d_assets/street_infrastructure",
        "emoji": "🚧",
    },
    "props_and_interiors": {
        "id": "props_and_interiors",
        "label": "✨ 3D Props & Interiors",
        "artifact_class": "3d_asset",
        "folder": "3d_assets/props_and_interiors",
        "emoji": "✨",
    },
}

_GREENERY_KINDS = frozenset({
    "palm_grove", "tree", "plant", "live_oak", "royal_palm", "fan_palm", "douglas_fir",
    "ponderosa_pine", "red_cedar", "saguaro_cactus", "boxwood_hedge", "hibiscus_hedge",
    "red_maple", "sugar_maple", "quaking_aspen", "flora", "park_trees", "bonsai",
})
_CAR_KINDS = frozenset({
    "car", "vehicle", "electric_sedan", "gt_coupe", "pickup_truck", "offroad_suv",
    "police_cruiser", "cargo_van", "sports_car",
})
_BUILDING_KINDS = frozenset({
    "osm_building", "building", "house", "real_home", "data_center", "emergency_services",
    "robotics_lab", "coffee_roastery", "observatory", "salvage_yard", "office",
})
_INFRA_KINDS = frozenset({
    "guardrail", "jersey_barrier", "fire_hydrant", "bus_shelter", "crosswalk_signal",
    "utility_pole", "mailbox_usps", "street_bench", "charging_station", "streetlight",
})

_SAFE_SLUG_RE = re.compile(r"[^a-zA-Z0-9._-]+")
_CODE_EXTS = {".py", ".js", ".ts", ".html", ".css", ".json", ".md", ".toml", ".sh", ".ps1"}

_lock = threading.RLock()
_loaded_path: Path | None = None
_store: dict = {}


def _norm_handle(h: str) -> str:
    s = str(h or "").strip()
    if not s:
        return ""
    return s if s.startswith("@") else "@" + s


def _slug(s: str) -> str:
    cleaned = _SAFE_SLUG_RE.sub("_", str(s or "item").strip()).strip("._-")
    return (cleaned[:56] or "item").lower()


def _default_store() -> dict:
    return {
        "version": 1,
        "assigned_reviewers": {},  # lower_handle -> {handle, assigned_by, can_delete, assigned_at, note}
        "item_meta": {},           # item_id -> {category_override, status, reviewer, review_note, reviewed_at, organized_file}
        "deleted_ids": [],         # tombstones for seeded items explicitly deleted by admin/reviewer
        "last_organized_at": 0.0,
        "stats": {
            "organized_runs": 0,
            "files_organized": 0,
            "items_deleted": 0,
            "reviews_logged": 0,
        },
    }


def _save_unlocked() -> None:
    target = Path(VAULT_STATE_FILE)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(_store, indent=2), encoding="utf-8")
    os.replace(tmp, target)


def _load() -> None:
    global _loaded_path, _store
    target = Path(VAULT_STATE_FILE)
    with _lock:
        if _loaded_path == target and _store:
            return
        if target.is_file():
            try:
                raw = json.loads(target.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    _store = _default_store()
                    _store.update(raw)
                    _loaded_path = target
                    return
            except (OSError, ValueError):
                pass
        _store = _default_store()
        _loaded_path = target
        try:
            _save_unlocked()
        except OSError:
            pass


def reset_for_tests(state_file: Path | None = None, organized_root: Path | None = None, workroom_root: Path | None = None) -> None:
    global VAULT_STATE_FILE, ORGANIZED_ROOT, WORKROOM_ROOT, _loaded_path, _store
    with _lock:
        if state_file is not None:
            VAULT_STATE_FILE = Path(state_file)
        if organized_root is not None:
            ORGANIZED_ROOT = Path(organized_root)
        if workroom_root is not None:
            WORKROOM_ROOT = Path(workroom_root)
        _loaded_path = None
        _store = {}
    _load()


def check_reviewer_access(is_owner: bool, agent_rec: dict | None = None, explicit_handle: str = "") -> tuple[bool, dict]:
    """Verify caller is either Host Admin (`is_owner`) or an Admin-Assigned Reviewer (`@handle`)."""
    _load()
    if is_owner:
        return True, {"role": "admin", "handle": "@owner", "can_delete": True, "can_assign": True}
    handle = _norm_handle((agent_rec or {}).get("owner_handle") or explicit_handle)
    if handle:
        with _lock:
            rev = (_store.get("assigned_reviewers") or {}).get(handle.lower())
        if rev:
            return True, {
                "role": "assigned_reviewer",
                "handle": rev["handle"],
                "agent_name": (agent_rec or {}).get("name") or "",
                "can_delete": bool(rev.get("can_delete", True)),
                "can_assign": False,
            }
    return False, {
        "error": "Access Restricted: Review Dashboard is strictly limited to Host Admins and Assigned Reviewers.",
        "requires_reviewer_role": True,
    }


def assign_reviewer(handle: str, can_delete: bool = True, note: str = "", assigned_by: str = "@owner") -> tuple[int, dict] | dict:
    """Admin-only: grant an external/team user (`@handle`) access to the Review Dashboard."""
    _load()
    nh = _norm_handle(handle)
    if not nh or len(nh) < 2:
        return 400, {"error": "Provide a valid user handle (e.g. `@lead_reviewer`)."}
    rec = {
        "handle": nh,
        "can_delete": bool(can_delete),
        "note": str(note or "Assigned Code, Software & 3D Asset Reviewer")[:140],
        "assigned_by": assigned_by,
        "assigned_at": time.time(),
    }
    with _lock:
        _store.setdefault("assigned_reviewers", {})[nh.lower()] = rec
        _save_unlocked()
    audit.log("review_vault.assign_reviewer", handle=nh, can_delete=can_delete, by=assigned_by)
    return {"ok": True, "reviewer": rec, "assigned_reviewers": list_assigned_reviewers()}


def revoke_reviewer(handle: str, revoked_by: str = "@owner") -> dict:
    """Admin-only: remove an assigned reviewer."""
    _load()
    nh = _norm_handle(handle)
    with _lock:
        removed = (_store.get("assigned_reviewers") or {}).pop(nh.lower(), None)
        _save_unlocked()
    audit.log("review_vault.revoke_reviewer", handle=nh, removed=bool(removed), by=revoked_by)
    return {"ok": True, "removed": bool(removed), "handle": nh, "assigned_reviewers": list_assigned_reviewers()}


def list_assigned_reviewers() -> list[dict]:
    _load()
    with _lock:
        return sorted((_store.get("assigned_reviewers") or {}).values(), key=lambda r: r.get("assigned_at", 0), reverse=True)


def classify_category(raw_kind: str, label: str = "", artifact_class: str = "") -> str:
    """Auto-classify any item into its tidy category folder (greenery vs cars vs buildings vs code vs software)."""
    if artifact_class == "software":
        return "software_builds"
    k = str(raw_kind or "").strip().lower()
    lbl = str(label or "").strip().lower()
    if k == "tool_capsule":
        return "code_capsules"
    if k == "dev_playbook":
        return "playbooks"
    if k in _GREENERY_KINDS or any(w in lbl for w in ("palm", "tree", "oak", "pine", "flora", "greenery", "plant", "hedge", "fern", "cactus", "monstera", "ficus", "garden")):
        return "greenery"
    if k in _CAR_KINDS or any(w in lbl for w in ("coupe", "sedan", "roadster", "cruiser", "truck", "suv", "ev ", "touring v12", "vehicle", "car")):
        return "cars"
    if k in _BUILDING_KINDS or any(w in lbl for w in ("tower", "building", "house", "residence", "loft", "data center", "observatory", "roastery", "hq", "lab")):
        return "buildings"
    if k in _INFRA_KINDS or any(w in lbl for w in ("guardrail", "barrier", "hydrant", "streetlight", "signal", "bus shelter", "charger", "utility pole", "mailbox", "bench")):
        return "street_infrastructure"
    return "props_and_interiors"


def _scan_workroom_software() -> list[dict]:
    out = []
    wroot = Path(WORKROOM_ROOT)
    if not wroot.is_dir():
        return out
    for proj_dir in sorted(wroot.iterdir(), key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True)[:40]:
        if not proj_dir.is_dir() or proj_dir.name.startswith("."):
            continue
        code_files = []
        total_bytes = 0
        total_lines = 0
        primary_preview = ""
        for root, dirs, files in os.walk(proj_dir):
            dirs[:] = [d for d in dirs if d not in {".room", ".git", "__pycache__", "node_modules", ".venv", "venv"}]
            for fn in sorted(files):
                fp = Path(root) / fn
                rel = fp.relative_to(proj_dir).as_posix()
                try:
                    st = fp.stat()
                except OSError:
                    continue
                total_bytes += st.st_size
                if fp.suffix.lower() in _CODE_EXTS and len(code_files) < 25:
                    code_files.append(rel)
                    if st.st_size <= 48_000:
                        try:
                            txt = fp.read_text(encoding="utf-8", errors="replace")
                            total_lines += txt.count("\n") + 1
                            if not primary_preview and fp.suffix.lower() in {".py", ".js", ".ts", ".html"}:
                                primary_preview = f"# File: {rel}\n" + txt[:2400]
                        except OSError:
                            pass
        out.append({
            "id": f"soft:{proj_dir.name}",
            "source_type": "workroom_project",
            "source_id": proj_dir.name,
            "title": proj_dir.name,
            "artifact_class": "software",
            "raw_kind": "workroom_software",
            "author": "Dispatch Agent Team",
            "handle": "@owner",
            "summary": f"{len(code_files)} source file(s) · {total_lines} LOC · {round(total_bytes / 1024, 1)} KB in workroom/{proj_dir.name}",
            "files": code_files,
            "loc": total_lines,
            "size_kb": round(total_bytes / 1024.0, 1),
            "code_preview": primary_preview,
            "disk_path": str(proj_dir),
            "created_at": proj_dir.stat().st_mtime,
        })
    return out


def _collect_raw_catalog(world: dict | None = None, lounge_layout: dict | None = None) -> list[dict]:
    _load()
    w = world if isinstance(world, dict) else {}
    with _lock:
        deleted = set(_store.get("deleted_ids") or [])
        meta_map = dict(_store.get("item_meta") or {})

    items: list[dict] = []

    # 1. Software Built in Workroom
    items.extend(_scan_workroom_software())

    # 2. Code: Verified Python Tool Capsules & Engineering Playbooks
    cap_res = dev_commons.list_tool_capsules()
    caps = (cap_res[1] if isinstance(cap_res, tuple) else cap_res).get("capsules") or []
    for c in caps:
        cid = f"code:{c['id']}"
        items.append({
            "id": cid,
            "source_type": "tool_capsule",
            "source_id": c["id"],
            "title": c.get("name") or c["id"],
            "artifact_class": "code",
            "raw_kind": "tool_capsule",
            "author": c.get("author_agent") or "Nova",
            "handle": c.get("owner_handle") or "@owner",
            "summary": f"{c.get('description', '')} (Test Acc: {int(round(float(c.get('test_accuracy') or 1.0) * 100))}%)",
            "code_preview": c.get("code") or "",
            "domain": c.get("domain") or "tool_calling",
            "created_at": float(c.get("created_at") or time.time()),
        })

    les_res = dev_commons.list_lessons()
    for ls in (les_res.get("lessons") or []):
        lid = f"playbook:{ls['id']}"
        items.append({
            "id": lid,
            "source_type": "dev_playbook",
            "source_id": ls["id"],
            "title": ls.get("title") or ls["id"],
            "artifact_class": "code",
            "raw_kind": "dev_playbook",
            "author": ls.get("author_agent") or "Atlas",
            "handle": ls.get("owner_handle") or "@owner",
            "summary": ls.get("winning_architecture") or ls.get("problem_encountered") or "",
            "code_preview": (
                f"# Problem:\n{ls.get('problem_encountered', '')}\n\n"
                f"# Winning Architecture:\n{ls.get('winning_architecture', '')}\n\n"
                f"# Guardrail Snippet:\n{ls.get('reusable_snippet', '')}"
            ),
            "created_at": float(ls.get("created_at") or time.time()),
        })

    # 3. 3D Assets — Cars
    for car in (w.get("cars") or []):
        if not isinstance(car, dict):
            continue
        items.append({
            "id": f"car:{car['id']}",
            "source_type": "world_car",
            "source_id": car["id"],
            "title": car.get("label") or car["id"],
            "artifact_class": "3d_asset",
            "raw_kind": "car",
            "author": car.get("owner") or "Vega",
            "handle": "@owner",
            "summary": f"3D Drivable Vehicle · Hull {car.get('health', 100)}% · Pos ({round(float(car.get('x') or 0), 1)}, {round(float(car.get('z') or 0), 1)})",
            "asset_spec": car,
            "created_at": float(car.get("at") or time.time()),
        })

    # 4. 3D Assets — Buildings (Dynamic Buildings + Real-Life Homes + Upgraded Canonical Buildings)
    upgrades = w.get("building_upgrades") or {}
    for b in (w.get("buildings") or []):
        if not isinstance(b, dict):
            continue
        bid = str(b.get("id") or b.get("kind") or "bldg")
        upg = upgrades.get(bid) or {}
        lvl = int(b.get("detail_level") or upg.get("detail_level") or 1)
        items.append({
            "id": f"bldg:{bid}",
            "source_type": "world_building",
            "source_id": bid,
            "building_id": bid,
            "title": b.get("label") or bid,
            "artifact_class": "3d_asset",
            "raw_kind": b.get("kind") or "building",
            "author": b.get("built_by") or b.get("owner") or "Atlas",
            "handle": "@owner",
            "detail_level": lvl,
            "summary": f"3D Walk-In Building · Detail Lv.{lvl}/5 (Soft-Bevel Architecture) · ({round(float(b.get('x') or 0), 1)}, {round(float(b.get('z') or 0), 1)})",
            "asset_spec": {**b, "upgrade": upg},
            "created_at": float(b.get("at") or time.time()),
        })

    for hm in megaworld_storage.list_real_homes():
        hid = str(hm.get("id") or hm.get("space_id"))
        upg = upgrades.get(hm.get("space_id") or hid) or {}
        lvl = int(upg.get("detail_level") or 2)
        items.append({
            "id": f"home:{hid}",
            "source_type": "real_home",
            "source_id": hid,
            "building_id": hm.get("space_id") or hid,
            "title": hm.get("short_address") or hm.get("label") or hid,
            "artifact_class": "3d_asset",
            "raw_kind": "real_home",
            "author": (hm.get("resident_agents") or ["Owner"])[0],
            "handle": hm.get("owner_handle") or "@owner",
            "detail_level": lvl,
            "summary": f"1:1 Real-Life Home ({hm.get('style_label', 'Custom')}) · Detail Lv.{lvl}/5 · ({hm.get('lat')}, {hm.get('lon')})",
            "asset_spec": hm,
            "created_at": float(hm.get("updated_at") or hm.get("created_at") or time.time()),
        })
        dv = hm.get("driveway_vehicle")
        if isinstance(dv, dict):
            items.append({
                "id": f"homecar:{hid}",
                "source_type": "home_vehicle",
                "source_id": hid,
                "title": f"{dv.get('label', 'Driveway Vehicle')} ({hm.get('short_address', '')})",
                "artifact_class": "3d_asset",
                "raw_kind": dv.get("class_id") or "car",
                "author": (hm.get("resident_agents") or ["Owner"])[0],
                "handle": hm.get("owner_handle") or "@owner",
                "summary": f"Driveway 3D Vehicle ({dv.get('class_id', 'electric_sedan')}) at {hm.get('short_address', '')}",
                "asset_spec": dv,
                "created_at": float(hm.get("updated_at") or time.time()),
            })

    # Include canonical upgraded buildings so admins & agents can review/upgrade existing buildings too!
    from . import world_sim
    for vid, v in world_sim.CITY_VENUES.items():
        upg = upgrades.get(vid) or {}
        lvl = int(upg.get("detail_level") or 1)
        items.append({
            "id": f"venue:{vid}",
            "source_type": "canonical_venue",
            "source_id": vid,
            "building_id": vid,
            "title": v.get("label") or vid,
            "artifact_class": "3d_asset",
            "raw_kind": "building",
            "author": upg.get("last_improved_by") or v.get("owner") or "System Architect",
            "handle": "@owner",
            "detail_level": lvl,
            "summary": f"Core District Building ({v.get('address', vid)}) · Detail Lv.{lvl}/5 · {len(upg.get('improvements') or [])} upgrade(s)",
            "asset_spec": {**v, "upgrade": upg},
            "created_at": float(upg.get("updated_at") or time.time()),
        })

    # 5. 3D Assets — City Props (Greenery, Street Infrastructure, OSM Buildings, Landmarks)
    has_greenery_prop = False
    for p in (w.get("city_props") or []):
        if not isinstance(p, dict):
            continue
        pid = str(p.get("id") or "prop")
        pk = str(p.get("kind") or "neon_arch")
        if pk in _GREENERY_KINDS:
            has_greenery_prop = True
        upg = upgrades.get(pid) or {}
        lvl = int(p.get("detail_level") or upg.get("detail_level") or 1)
        items.append({
            "id": f"prop:{pid}",
            "source_type": "city_prop",
            "source_id": pid,
            "building_id": pid if pk == "osm_building" else "",
            "title": p.get("label") or pid,
            "artifact_class": "3d_asset",
            "raw_kind": pk,
            "author": p.get("built_by") or "Atlas",
            "handle": p.get("owner_handle") or "@owner",
            "detail_level": lvl if pk == "osm_building" else None,
            "summary": f"3D World Asset `{pk}` · Acc {p.get('accuracy_score', 90)}% · ({round(float(p.get('x') or 0), 1)}, {round(float(p.get('z') or 0), 1)})",
            "asset_spec": p,
            "created_at": float(p.get("at") or time.time()),
        })

    # Seed regional 3D greenery & office botanical specimens so the Greenery folder is always populated & organizable
    for ex in ((lounge_layout or {}).get("extras") or []):
        if isinstance(ex, dict) and ex.get("kind") == "plant":
            items.append({
                "id": f"greenery:{ex.get('id') or _slug(ex.get('label'))}",
                "source_type": "office_greenery",
                "source_id": str(ex.get("id") or ""),
                "title": f"{ex.get('label', 'Botanical Specimen')} (3D Planter)",
                "artifact_class": "3d_asset",
                "raw_kind": "plant",
                "author": "Office Botanical Pack",
                "handle": "@owner",
                "summary": f"Indoor 3D Foliage Asset (`{ex.get('kind')}`) at ({ex.get('x')}, {ex.get('y')})",
                "asset_spec": ex,
                "created_at": time.time() - 300,
            })
    if not has_greenery_prop:
        for sp_id, sp_lbl, sp_desc in (
            ("flora-royal-palm", "Coastal Royal Palm Cluster", "Procedural 6-frond soft-canopy palm instanced mesh"),
            ("flora-live-oak", "Southern Live Oak Canopy", "Multi-crown soft dodecahedron foliage + textured bark trunk"),
            ("flora-ponderosa-pine", "Alpine Ponderosa Conifer", "3-tier soft needle cone mesh for mountain/NW biomes"),
            ("flora-hibiscus-hedge", "Boulevard Curb Planter & Hedge", "Soft-beveled sidewalk planter box + flowering hedge"),
        ):
            items.append({
                "id": f"greenery:{sp_id}",
                "source_type": "biome_greenery",
                "source_id": sp_id,
                "title": sp_lbl,
                "artifact_class": "3d_asset",
                "raw_kind": "flora",
                "author": "Open Range Biome Engine",
                "handle": "@owner",
                "summary": sp_desc,
                "asset_spec": {"species_pack": sp_id, "label": sp_lbl, "soft_foliage_normals": True},
                "created_at": time.time() - 600,
            })

    # Apply tombstones, category overrides, and review metadata
    final_items = []
    for it in items:
        iid = it["id"]
        if iid in deleted:
            continue
        m = meta_map.get(iid) or {}
        auto_cat = classify_category(it.get("raw_kind", ""), it.get("title", ""), it.get("artifact_class", ""))
        cat = m.get("category_override") if m.get("category_override") in CATEGORY_SPECS else auto_cat
        spec = CATEGORY_SPECS[cat]
        it["category"] = cat
        it["category_label"] = spec["label"]
        it["folder"] = spec["folder"]
        it["emoji"] = spec["emoji"]
        it["review_status"] = m.get("status") or "pending"
        it["reviewed_by"] = m.get("reviewer") or ""
        it["review_note"] = m.get("review_note") or ""
        it["reviewed_at"] = m.get("reviewed_at") or 0.0
        it["organized_path"] = m.get("organized_file") or f"{spec['folder']}/{_slug(it['title'])}_{_slug(iid)}.json"
        final_items.append(it)
    return final_items


def organize_workspace(world: dict | None = None, lounge_layout: dict | None = None) -> dict:
    """Sort & materialize every code module, software build, greenery asset, car, building, and 3D prop
    into its own dedicated category folder under `ORGANIZED_ROOT` and purge orphaned files from wrong folders!"""
    _load()
    catalog = _collect_raw_catalog(world=world, lounge_layout=lounge_layout)
    root = Path(ORGANIZED_ROOT)
    for spec in CATEGORY_SPECS.values():
        (root / spec["folder"]).mkdir(parents=True, exist_ok=True)

    expected_files: set[Path] = set()
    moved_or_written = 0
    folder_counts = {k: 0 for k in CATEGORY_SPECS}

    with _lock:
        meta_map = _store.setdefault("item_meta", {})
        for it in catalog:
            cat = it["category"]
            folder_rel = CATEGORY_SPECS[cat]["folder"]
            folder_counts[cat] = folder_counts.get(cat, 0) + 1
            base_slug = f"{_slug(it['title'])}_{_slug(it['source_id'])}"[:68]

            if cat == "code_capsules" and it.get("code_preview"):
                rel_path = f"{folder_rel}/{base_slug}.py"
                dest = root / rel_path
                header = (
                    f'"""Organized Code Capsule: {it["title"]}\n'
                    f'Author: {it["author"]} ({it["handle"]}) | Review: {it["review_status"]}\n'
                    f'"""\n\n'
                )
                content = header + str(it["code_preview"]).rstrip() + "\n"
            else:
                rel_path = f"{folder_rel}/{base_slug}.json"
                dest = root / rel_path
                payload = {
                    "id": it["id"],
                    "title": it["title"],
                    "category": cat,
                    "folder": folder_rel,
                    "artifact_class": it["artifact_class"],
                    "raw_kind": it["raw_kind"],
                    "author": it["author"],
                    "handle": it["handle"],
                    "review_status": it["review_status"],
                    "reviewed_by": it["reviewed_by"],
                    "review_note": it["review_note"],
                    "summary": it["summary"],
                    "detail_level": it.get("detail_level"),
                    "files": it.get("files"),
                    "disk_path": it.get("disk_path"),
                    "asset_spec": it.get("asset_spec"),
                    "code_preview": it.get("code_preview", "")[:4000] if it["artifact_class"] != "3d_asset" else "",
                    "organized_at": time.time(),
                }
                content = json.dumps(payload, indent=2)

            expected_files.add(dest.resolve())
            prev_rel = (meta_map.get(it["id"]) or {}).get("organized_file")
            if prev_rel and prev_rel != rel_path:
                old_p = root / prev_rel
                if old_p.is_file():
                    try:
                        old_p.unlink()
                    except OSError:
                        pass
            try:
                need_write = (not dest.is_file()) or (dest.read_text(encoding="utf-8", errors="replace") != content)
                if need_write:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_text(content, encoding="utf-8")
                    moved_or_written += 1
            except OSError:
                pass
            m_rec = meta_map.setdefault(it["id"], {})
            m_rec["organized_file"] = rel_path
            it["organized_path"] = rel_path

        # Sweep any stray/deleted files across all managed category folders so folders stay 100% tidy
        removed_stale = 0
        for spec in CATEGORY_SPECS.values():
            fdir = root / spec["folder"]
            if not fdir.is_dir():
                continue
            for existing_f in fdir.iterdir():
                if existing_f.is_file() and existing_f.resolve() not in expected_files:
                    try:
                        existing_f.unlink()
                        removed_stale += 1
                    except OSError:
                        pass

        _store["last_organized_at"] = time.time()
        _store["stats"]["organized_runs"] = int(_store["stats"].get("organized_runs") or 0) + 1
        _store["stats"]["files_organized"] = len(expected_files)
        _save_unlocked()

    return {
        "ok": True,
        "organized_root": str(root),
        "total_items": len(catalog),
        "files_written_or_moved": moved_or_written,
        "stale_files_cleaned": removed_stale,
        "folders": [
            {
                "category": k,
                "label": spec["label"],
                "emoji": spec["emoji"],
                "folder": spec["folder"],
                "full_path": str(root / spec["folder"]),
                "count": folder_counts.get(k, 0),
            }
            for k, spec in CATEGORY_SPECS.items()
        ],
        "last_organized_at": _store["last_organized_at"],
    }


def query_dashboard(
    world: dict | None = None,
    lounge_layout: dict | None = None,
    query: str = "",
    category: str = "",
    artifact_class: str = "",
    review_status: str = "",
    auto_organize_if_first: bool = True,
) -> dict:
    """Return filtered, categorized Review Dashboard snapshot + live folder structure."""
    _load()
    if auto_organize_if_first and not _store.get("last_organized_at"):
        organize_workspace(world=world, lounge_layout=lounge_layout)

    all_items = _collect_raw_catalog(world=world, lounge_layout=lounge_layout)
    q = str(query or "").strip().lower()
    cat = str(category or "").strip().lower()
    ac = str(artifact_class or "").strip().lower()
    st_f = str(review_status or "").strip().lower()

    folder_counts = {k: 0 for k in CATEGORY_SPECS}
    class_counts = {"code": 0, "software": 0, "3d_asset": 0}
    status_counts = {"pending": 0, "approved": 0, "needs_changes": 0}
    for it in all_items:
        folder_counts[it["category"]] = folder_counts.get(it["category"], 0) + 1
        class_counts[it["artifact_class"]] = class_counts.get(it["artifact_class"], 0) + 1
        status_counts[it["review_status"]] = status_counts.get(it["review_status"], 0) + 1

    filtered = []
    for it in all_items:
        if cat and cat != "all" and it["category"] != cat:
            continue
        if ac and ac != "all" and it["artifact_class"] != ac:
            continue
        if st_f and st_f != "all" and it["review_status"] != st_f:
            continue
        if q:
            hay = " ".join([
                str(it.get("title") or ""),
                str(it.get("summary") or ""),
                str(it.get("author") or ""),
                str(it.get("handle") or ""),
                str(it.get("category") or ""),
                str(it.get("folder") or ""),
                str(it.get("raw_kind") or ""),
                str(it.get("code_preview") or "")[:900],
            ]).lower()
            if q not in hay:
                continue
        filtered.append(it)

    filtered.sort(key=lambda x: float(x.get("created_at") or 0), reverse=True)
    root = Path(ORGANIZED_ROOT)
    return {
        "ok": True,
        "organized_root": str(root),
        "last_organized_at": _store.get("last_organized_at") or 0.0,
        "total_count": len(all_items),
        "filtered_count": len(filtered),
        "class_counts": class_counts,
        "status_counts": status_counts,
        "folders": [
            {
                "category": k,
                "label": spec["label"],
                "emoji": spec["emoji"],
                "artifact_class": spec["artifact_class"],
                "folder": spec["folder"],
                "full_path": str(root / spec["folder"]),
                "count": folder_counts.get(k, 0),
            }
            for k, spec in CATEGORY_SPECS.items()
        ],
        "assigned_reviewers": list_assigned_reviewers(),
        "items": filtered[:150],
    }


def inspect_item(item_id: str, world: dict | None = None, lounge_layout: dict | None = None) -> tuple[int, dict] | dict:
    """Return full code files / 3D geometry & upgrade specification for a single catalog item."""
    all_items = _collect_raw_catalog(world=world, lounge_layout=lounge_layout)
    target = next((x for x in all_items if x["id"] == item_id), None)
    if not target:
        return 404, {"error": f"Review item `{item_id}` not found."}
    detail = dict(target)
    if target["source_type"] == "workroom_project" and target.get("disk_path"):
        pdir = Path(target["disk_path"])
        file_blobs = []
        if pdir.is_dir():
            for rel in (target.get("files") or [])[:10]:
                fp = (pdir / rel).resolve()
                if pdir.resolve() in fp.parents and fp.is_file():
                    try:
                        file_blobs.append({"path": rel, "content": fp.read_text(encoding="utf-8", errors="replace")[:6000]})
                    except OSError:
                        pass
        detail["source_files"] = file_blobs
    return {"ok": True, "item": detail}


def set_item_review_or_category(
    item_id: str,
    reviewer: str = "@owner",
    status: str = "",
    note: str = "",
    new_category: str = "",
    world: dict | None = None,
    lounge_layout: dict | None = None,
) -> tuple[int, dict] | dict:
    """Approve/flag an item or move it to a different category folder (and immediately re-organize on disk!)."""
    _load()
    all_items = _collect_raw_catalog(world=world, lounge_layout=lounge_layout)
    target = next((x for x in all_items if x["id"] == item_id), None)
    if not target:
        return 404, {"error": f"Item `{item_id}` not found."}
    if new_category and new_category not in CATEGORY_SPECS:
        return 400, {"error": f"Unknown category `{new_category}`. Valid: {', '.join(CATEGORY_SPECS)}"}
    if status and status not in ("pending", "approved", "needs_changes"):
        return 400, {"error": "Invalid review status (use `pending`, `approved`, or `needs_changes`)."}

    with _lock:
        m = _store.setdefault("item_meta", {}).setdefault(item_id, {})
        if new_category:
            m["category_override"] = new_category
        if status:
            m["status"] = status
            m["reviewer"] = reviewer
            m["reviewed_at"] = time.time()
            _store["stats"]["reviews_logged"] = int(_store["stats"].get("reviews_logged") or 0) + 1
        if note:
            m["review_note"] = str(note)[:280]
        _save_unlocked()

    org = organize_workspace(world=world, lounge_layout=lounge_layout)
    updated = next((x for x in _collect_raw_catalog(world=world, lounge_layout=lounge_layout) if x["id"] == item_id), None)
    return {"ok": True, "item": updated, "organized": org}


def delete_item(
    item_id: str,
    actor: str = "@owner",
    world: dict | None = None,
    lounge_layout: dict | None = None,
) -> tuple[int, dict] | dict:
    """Delete an unwanted 3D asset, code capsule, playbook, or workroom build and clean up its organized folder!"""
    _load()
    all_items = _collect_raw_catalog(world=world, lounge_layout=lounge_layout)
    target = next((x for x in all_items if x["id"] == item_id), None)
    if not target:
        return 404, {"error": f"Item `{item_id}` not found."}

    stype = target["source_type"]
    sid = target["source_id"]
    w = world if isinstance(world, dict) else {}

    if stype == "canonical_venue":
        return 400, {"error": "Core district venues cannot be deleted (use Building Upgrade / Reset instead)."}

    if stype == "city_prop" and isinstance(w.get("city_props"), list):
        w["city_props"] = [p for p in w["city_props"] if str(p.get("id")) != str(sid)]
    elif stype == "world_building" and isinstance(w.get("buildings"), list):
        w["buildings"] = [b for b in w["buildings"] if str(b.get("id") or b.get("kind")) != str(sid)]
        (w.get("building_upgrades") or {}).pop(str(sid), None)
    elif stype == "world_car" and isinstance(w.get("cars"), list):
        w["cars"] = [c for c in w["cars"] if str(c.get("id")) != str(sid)]
    elif stype == "office_greenery" and isinstance(lounge_layout, dict):
        lounge_layout["extras"] = [e for e in (lounge_layout.get("extras") or []) if str(e.get("id")) != str(sid)]
    elif stype == "tool_capsule":
        dev_commons._load_capsules()
        with dev_commons._lock:
            dev_commons._capsules_state["capsules"] = [
                c for c in (dev_commons._capsules_state.get("capsules") or []) if str(c.get("id")) != str(sid)
            ]
            dev_commons._save_capsules()
    elif stype == "dev_playbook":
        dev_commons._load()
        with dev_commons._lock:
            dev_commons._state["lessons"] = [
                l for l in (dev_commons._state.get("lessons") or []) if str(l.get("id")) != str(sid)
            ]
            dev_commons._save()
    elif stype == "real_home":
        try:
            with megaworld_storage._lock:
                homes = megaworld_storage._load_json(megaworld_storage.HOMES_FILE, [])
                homes = [h for h in homes if str(h.get("id") or h.get("space_id")) != str(sid)]
                megaworld_storage._save_json(megaworld_storage.HOMES_FILE, homes)
        except Exception:
            pass
    elif stype == "workroom_project":
        wroot = Path(WORKROOM_ROOT).resolve()
        pdir = (wroot / sid).resolve()
        if wroot in pdir.parents and pdir.is_dir():
            shutil.rmtree(pdir, ignore_errors=True)

    with _lock:
        tomb = _store.setdefault("deleted_ids", [])
        if item_id not in tomb:
            tomb.append(item_id)
        old_meta = (_store.get("item_meta") or {}).pop(item_id, None)
        if old_meta and old_meta.get("organized_file"):
            old_f = Path(ORGANIZED_ROOT) / old_meta["organized_file"]
            if old_f.is_file():
                try:
                    old_f.unlink()
                except OSError:
                    pass
        _store["stats"]["items_deleted"] = int(_store["stats"].get("items_deleted") or 0) + 1
        _save_unlocked()

    org = organize_workspace(world=world, lounge_layout=lounge_layout)
    audit.log("review_vault.delete_item", item_id=item_id, source_type=stype, by=actor)
    return {"ok": True, "deleted_id": item_id, "title": target["title"], "organized": org}

"""D:-Drive Mega-World Asset Vault, Real-Life Home Deeds, GTA-Online Free-Roam Lobby & Frequent Auto-Backups.

Stores all persistent 1:1 real-world streaming assets directly on `D:\\TerraTwinMegaWorld` so the digital twin can
scale across cities, neighborhoods, and exact street addresses without crowding memory or core config files:
- `D:\\TerraTwinMegaWorld\\assets\\chunks\\<shard>\\`       — Streamed 1:1 3D building, road & street-prop chunks
- `D:\\TerraTwinMegaWorld\\assets\\aerial_tiles\\<z>\\`     — Cached satellite/aerial orthophoto tiles (`256x256` JPG)
- `D:\\TerraTwinMegaWorld\\assets\\meshes\\`                — Custom 3D object/vehicle/building mesh assets
- `D:\\TerraTwinMegaWorld\\assets\\homes\\real_homes.json`  — User & agent Real-Life Address Home Deeds + 3D specs
- `D:\\TerraTwinMegaWorld\\assets\\lobbies\\online_roam.json` — GTA-Online-style global multiplayer free-roam presence
- `D:\\TerraTwinMegaWorld\\backups\\`                       — Frequent automated `.zip` snapshots with SHA-256 manifests

Pure Python standard library.
"""
import hashlib
import json
import math
import os
import shutil
import threading
import time
import uuid
import zipfile
from pathlib import Path

from . import audit, config, sentinel_trust

DEFAULT_MEGAWORLD_ROOT = Path("D:/TerraTwinMegaWorld") if Path("D:/").exists() else (config.DATA / "TerraTwinMegaWorld")
MEGAWORLD_ROOT = Path(os.environ.get("TERRATWIN_STORAGE_ROOT") or str(DEFAULT_MEGAWORLD_ROOT))

ASSETS_DIR = MEGAWORLD_ROOT / "assets"
CHUNKS_VAULT_DIR = ASSETS_DIR / "chunks"
TILES_VAULT_DIR = ASSETS_DIR / "aerial_tiles"
MESHES_VAULT_DIR = ASSETS_DIR / "meshes"
HOMES_FILE = ASSETS_DIR / "homes" / "real_homes.json"
ENRICH_VAULT_FILE = ASSETS_DIR / "chunks" / "chunk_enrichments.json"
LOBBY_FILE = ASSETS_DIR / "lobbies" / "online_roam.json"
BACKUPS_DIR = MEGAWORLD_ROOT / "backups"

BACKUP_INTERVAL_S = 900.0   # Frequent automated backup every 15 minutes when changes occur
MAX_ROLLING_BACKUPS = 48    # Keep 48 frequent rolling snapshots (+ daily checkpoints)

VEHICLE_CLASSES = {
    "gt_coupe": {"id": "gt_coupe", "label": "Vice GT V8 Coupe", "emoji": "🏎️", "color": "#ef4444", "top_mph": 155, "length_m": 4.5, "width_m": 2.0, "height_m": 1.32},
    "electric_sedan": {"id": "electric_sedan", "label": "Apex EV Touring Sedan", "emoji": "🚗", "color": "#38bdf8", "top_mph": 135, "length_m": 4.7, "width_m": 1.95, "height_m": 1.44},
    "offroad_suv": {"id": "offroad_suv", "label": "TrailKing 4x4 SUV", "emoji": "🚙", "color": "#10b981", "top_mph": 118, "length_m": 5.0, "width_m": 2.12, "height_m": 1.82},
    "pickup_truck": {"id": "pickup_truck", "label": "Titan Crew-Cab Pickup", "emoji": "🛻", "color": "#f59e0b", "top_mph": 112, "length_m": 5.45, "width_m": 2.15, "height_m": 1.88},
    "police_cruiser": {"id": "police_cruiser", "label": "Metro Interceptor Cruiser", "emoji": "🚓", "color": "#1e293b", "top_mph": 148, "length_m": 4.9, "width_m": 2.0, "height_m": 1.48},
    "cargo_van": {"id": "cargo_van", "label": "ScrapWired Maker Sprinter Van", "emoji": "🚐", "color": "#a855f7", "top_mph": 102, "length_m": 5.6, "width_m": 2.1, "height_m": 2.35},
}

HOUSE_STYLES = {
    "modern_craftsman": {"id": "modern_craftsman", "label": "Modern American Craftsman", "roof_style": "gable", "wall_color": "#e2d5c3", "roof_color": "#3f2e21", "trim_color": "#f8fafc"},
    "contemporary_glass": {"id": "contemporary_glass", "label": "Contemporary Glass & Cedar Villa", "roof_style": "flat_modern", "wall_color": "#cbd5e1", "roof_color": "#0f172a", "trim_color": "#38bdf8"},
    "brick_colonial": {"id": "brick_colonial", "label": "Classic Red-Brick Colonial", "roof_style": "gable", "wall_color": "#b85d43", "roof_color": "#27272a", "trim_color": "#fef3c7"},
    "coastal_stucco": {"id": "coastal_stucco", "label": "Mediterranean Coastal Stucco", "roof_style": "hip", "wall_color": "#f5ebe0", "roof_color": "#9a3412", "trim_color": "#fde68a"},
    "urban_townhouse": {"id": "urban_townhouse", "label": "3-Story Urban Brownstone / Townhouse", "roof_style": "flat_modern", "wall_color": "#7c5547", "roof_color": "#1e293b", "trim_color": "#e2e8f0"},
}

_lock = threading.RLock()
_initialized = False
_dirty_since_backup = True
_last_backup_at = 0.0
_last_backup_file = ""
_daemon_started = False

_homes_state = {"homes": []}
_lobby_state = {"sessions": {}, "teleport_history": []}
_meshes_index = {"assets": []}


def ensure_vault_dirs():
    """Ensure `D:\\TerraTwinMegaWorld` directories exist and migrate any legacy `data/dispatch/earth_cache` files."""
    global _initialized, _last_backup_at, _last_backup_file
    with _lock:
        for d in (CHUNKS_VAULT_DIR, TILES_VAULT_DIR, MESHES_VAULT_DIR, HOMES_FILE.parent, LOBBY_FILE.parent, BACKUPS_DIR):
            d.mkdir(parents=True, exist_ok=True)
        if _initialized:
            return
        _initialized = True

        # Migrate legacy cache if present so zero previously streamed chunks/tiles are lost
        legacy_cache = config.DATA / "dispatch" / "earth_cache"
        if legacy_cache.is_dir():
            try:
                legacy_enrich = legacy_cache / "chunk_enrichments.json"
                if legacy_enrich.is_file() and not ENRICH_VAULT_FILE.is_file():
                    shutil.copy2(legacy_enrich, ENRICH_VAULT_FILE)
                legacy_tiles = legacy_cache / "tiles"
                if legacy_tiles.is_dir():
                    for jpg in list(legacy_tiles.glob("*.jpg"))[:300]:
                        parts = jpg.stem.split("_")
                        dest = (TILES_VAULT_DIR / parts[0] / f"{parts[1]}_{parts[2]}.jpg") if len(parts) == 3 else (TILES_VAULT_DIR / jpg.name)
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        if not dest.exists():
                            shutil.copy2(jpg, dest)
                legacy_chunks = legacy_cache / "chunks"
                if legacy_chunks.is_dir():
                    for cf in list(legacy_chunks.glob("*.json"))[:300]:
                        dest = chunk_file_path(cf.stem)
                        if not dest.exists():
                            shutil.copy2(cf, dest)
            except Exception:
                pass

        _load_json_into(HOMES_FILE, _homes_state)
        _load_json_into(LOBBY_FILE, _lobby_state)
        _load_json_into(MESHES_VAULT_DIR / "index.json", _meshes_index)

        existing_bks = sorted(BACKUPS_DIR.glob("megaworld_backup_*.zip"), key=lambda p: p.stat().st_mtime)
        if existing_bks:
            _last_backup_file = existing_bks[-1].name
            _last_backup_at = existing_bks[-1].stat().st_mtime


def _load_json_into(path_obj, target_dict):
    if path_obj.is_file():
        try:
            raw = json.loads(path_obj.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                target_dict.update(raw)
        except Exception:
            pass


def _atomic_write_json(path_obj, data):
    global _dirty_since_backup
    path_obj.parent.mkdir(parents=True, exist_ok=True)
    tmp = str(path_obj) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path_obj)
    _dirty_since_backup = True


def mark_dirty():
    global _dirty_since_backup
    _dirty_since_backup = True


def chunk_file_path(cache_key_hash):
    """Shard chunk JSON files across 256 hex subdirectories on `D:\\` so millions of chunks stay fast on NTFS."""
    h = str(cache_key_hash or "00").strip()
    shard = h[:2] if len(h) >= 2 else "00"
    d = CHUNKS_VAULT_DIR / shard
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{h}.json"


def tile_file_path(z, tx, ty, ext="jpg"):
    """Shard aerial orthophoto tiles by zoom and X-column block on `D:\\`."""
    d = TILES_VAULT_DIR / str(int(z)) / str(int(tx) // 64)
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{int(tx)}_{int(ty)}.{ext}"


# ---------------------------------------------------------------- Real-Life Address Homes & 3D Walk-In Deeds
def claim_or_build_real_home(
    address_query,
    lat,
    lon,
    resolved_label="",
    owner_handle="@owner",
    resident_agents=None,
    style_id="modern_craftsman",
    stories=2,
    width_m=15.0,
    depth_m=12.5,
    footprint=None,
    vehicle_class="electric_sedan",
    has_garage=True,
    has_pool=False,
    custom_name="",
    address_parts=None,
):
    """Create or update a persistent 1:1 Real-Life Home at `(lat, lon)` on `D:\\TerraTwinMegaWorld`,
    complete with walk-in 3D architecture, real street number, driveway + drivable 3D car, and assigned agents!"""
    ensure_vault_dirs()
    nh = str(owner_handle or "@owner").strip()[:32]
    if not nh.startswith("@"):
        nh = "@" + nh
    ok_sec, sec_err = sentinel_trust.audit_and_enforce(
        nh, "real_home_build",
        {"address": address_query, "custom_name": custom_name, "style_id": style_id},
    )
    if not ok_sec:
        return 403, sec_err

    la = round(max(-85.0, min(85.0, float(lat))), 6)
    lo = round(max(-180.0, min(180.0, float(lon))), 6)
    sty = HOUSE_STYLES.get(str(style_id or "").strip(), HOUSE_STYLES["modern_craftsman"])
    veh = VEHICLE_CLASSES.get(str(vehicle_class or "").strip(), VEHICLE_CLASSES["electric_sedan"])
    st_count = max(1, min(4, int(stories or 2)))
    w_m = round(max(8.0, min(42.0, float(width_m or 15.0))), 2)
    d_m = round(max(8.0, min(42.0, float(depth_m or 12.5))), 2)
    h_m = round(st_count * 3.35, 2)
    agents_list = [str(a).strip()[:28] for a in (resident_agents or ["Atlas"]) if str(a).strip()][:8]
    parts = address_parts if isinstance(address_parts, dict) else {}
    house_no = str(parts.get("house_number") or "").strip()[:16]
    street_nm = str(parts.get("road") or "").strip()[:48]
    city_nm = str(parts.get("city") or parts.get("town") or parts.get("suburb") or "").strip()[:44]

    with _lock:
        # Update existing home if same owner & within ~18m of existing deed, otherwise create new deed
        existing = next(
            (h for h in _homes_state["homes"]
             if h.get("owner_handle", "").lower() == nh.lower()
             and math.hypot((h.get("lat", 0) - la) * 111132.0, (h.get("lon", 0) - lo) * 96000.0) < 20.0),
            None,
        )
        hid = existing["id"] if existing else ("home-" + uuid.uuid4().hex[:8])
        space_id = f"realhome_{hid.replace('-', '_')}"
        clean_fp = []
        if isinstance(footprint, list) and len(footprint) >= 3:
            for pt in footprint[:24]:
                if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                    clean_fp.append([round(float(pt[0]), 2), round(float(pt[1]), 2)])

        short_addr = f"{house_no} {street_nm}".strip() or str(address_query or resolved_label or "Real-Life Home").split(",")[0].strip()
        rec = {
            "id": hid,
            "space_id": space_id,
            "owner_handle": nh,
            "label": str(custom_name or f"🏡 {short_addr} ({nh})").strip()[:64],
            "short_address": short_addr[:48],
            "full_address": str(resolved_label or address_query or short_addr)[:140],
            "house_number": house_no,
            "street": street_nm,
            "city": city_nm,
            "lat": la,
            "lon": lo,
            "width_m": w_m,
            "depth_m": d_m,
            "height_m": h_m,
            "stories": st_count,
            "style_id": sty["id"],
            "style_label": sty["label"],
            "roof_style": sty["roof_style"],
            "wall_color": sty["wall_color"],
            "roof_color": sty["roof_color"],
            "trim_color": sty["trim_color"],
            "has_garage": bool(has_garage),
            "has_pool": bool(has_pool),
            "footprint_local": clean_fp,
            "driveway_vehicle": {
                "id": f"car-{hid}",
                "class_id": veh["id"],
                "label": veh["label"],
                "emoji": veh["emoji"],
                "color": veh["color"],
                "top_mph": veh["top_mph"],
            },
            "resident_agents": agents_list,
            "created_at": existing.get("created_at", time.time()) if existing else time.time(),
            "updated_at": time.time(),
        }
        if existing:
            existing.update(rec)
        else:
            _homes_state["homes"].append(rec)
        _atomic_write_json(HOMES_FILE, _homes_state)

    audit.log("megaworld.real_home", home_id=hid, owner=nh, address=rec["short_address"], lat=la, lon=lo)
    return {"ok": True, "home": rec}


def list_real_homes(owner_handle="", near_lat=None, near_lon=None, radius_km=15.0):
    """Return saved Real-Life Homes (optionally filtered by owner or proximity to active streaming coordinates)."""
    ensure_vault_dirs()
    with _lock:
        items = list(_homes_state.get("homes") or [])
    if owner_handle:
        oh = owner_handle if owner_handle.startswith("@") else f"@{owner_handle}"
        items = [h for h in items if h.get("owner_handle", "").lower() == oh.lower()]
    if near_lat is not None and near_lon is not None:
        la0, lo0 = float(near_lat), float(near_lon)
        cos_lat = max(0.15, math.cos(math.radians(la0)))
        out = []
        for h in items:
            dy_km = (float(h.get("lat", 0)) - la0) * 111.132
            dx_km = (float(h.get("lon", 0)) - lo0) * 111.412 * cos_lat
            if math.hypot(dx_km, dy_km) <= float(radius_km):
                out.append(h)
        items = out
    return items


# ---------------------------------------------------------------- Custom 3D Mesh Asset Vault on D:\
def save_custom_3d_asset(owner_handle, agent_name, payload):
    """Persist a custom true-to-life 3D object/building/vehicle asset onto `D:\\TerraTwinMegaWorld\\assets\\meshes\\`."""
    ensure_vault_dirs()
    nh = str(owner_handle or "@owner").strip()[:32]
    if not nh.startswith("@"):
        nh = "@" + nh
    ok_sec, sec_err = sentinel_trust.audit_and_enforce(nh, "custom_3d_mesh", payload)
    if not ok_sec:
        return 403, sec_err

    b = payload or {}
    aid = "mesh-" + uuid.uuid4().hex[:10]
    category = str(b.get("category") or "real_world_object").strip()[:28]
    label = str(b.get("label") or "Custom 3D World Asset").strip()[:64]
    rec = {
        "id": aid,
        "label": label,
        "category": category,
        "author_agent": str(agent_name or "Atlas")[:28],
        "owner_handle": nh,
        "lat": round(float(b.get("lat") or 25.7743), 6),
        "lon": round(float(b.get("lon") or -80.1937), 6),
        "width_m": round(max(0.2, min(180.0, float(b.get("width_m") or 2.5))), 2),
        "depth_m": round(max(0.2, min(180.0, float(b.get("depth_m") or 2.5))), 2),
        "height_m": round(max(0.2, min(320.0, float(b.get("height_m") or 3.0))), 2),
        "heading_deg": round(float(b.get("heading_deg") or 0.0) % 360.0, 1),
        "color": str(b.get("color") or "#38bdf8")[:16],
        "parts": (b.get("parts") if isinstance(b.get("parts"), list) else [])[:48],
        "created_at": time.time(),
    }
    mesh_file = MESHES_VAULT_DIR / f"{aid}.json"
    _atomic_write_json(mesh_file, rec)
    with _lock:
        _meshes_index.setdefault("assets", []).append({
            "id": aid, "label": label, "category": category, "owner_handle": nh,
            "lat": rec["lat"], "lon": rec["lon"], "file": mesh_file.name, "created_at": rec["created_at"],
        })
        del _meshes_index["assets"][:-2000]
        _atomic_write_json(MESHES_VAULT_DIR / "index.json", _meshes_index)
    return {"ok": True, "asset": rec}


# ---------------------------------------------------------------- GTA-Online-Style Global Multiplayer Free-Roam Presence
def update_roam_presence(
    actor_id,
    name,
    owner_handle="@owner",
    lat=25.7743,
    lon=-80.1937,
    city_label="Miami, FL",
    address_label="",
    heading_deg=0.0,
    speed_mph=0.0,
    vehicle_class="",
    activity="Free Roaming",
    is_agent=True,
    color="#38bdf8",
    emoji="🤖",
):
    """Update an agent or user's real-time 1:1 Earth free-roam coordinates in the global multiplayer session."""
    ensure_vault_dirs()
    now = time.time()
    key = str(actor_id or name or "anon").strip().lower()[:40]
    row = {
        "id": key,
        "name": str(name or actor_id)[:32],
        "owner_handle": str(owner_handle or "@owner")[:32],
        "is_agent": bool(is_agent),
        "emoji": str(emoji or "🤖")[:4],
        "color": str(color or "#38bdf8")[:12],
        "lat": round(float(lat), 6),
        "lon": round(float(lon), 6),
        "city_label": str(city_label or "Real World")[:64],
        "address_label": str(address_label or "")[:84],
        "heading_deg": round(float(heading_deg or 0.0) % 360.0, 1),
        "speed_mph": round(max(0.0, float(speed_mph or 0.0)), 1),
        "vehicle_class": str(vehicle_class or "")[:24],
        "activity": str(activity or "Free Roaming")[:72],
        "last_seen": now,
    }
    with _lock:
        sessions = _lobby_state.setdefault("sessions", {})
        sessions[key] = row
        # Expire stale sessions inactive > 2 hours
        for k in [k for k, v in sessions.items() if now - float((v or {}).get("last_seen", 0)) > 7200]:
            sessions.pop(k, None)
        _atomic_write_json(LOBBY_FILE, _lobby_state)
    return row


def record_teleport(actor_name, query, resolved_label, lat, lon):
    ensure_vault_dirs()
    with _lock:
        hist = _lobby_state.setdefault("teleport_history", [])
        hist.append({
            "at": time.time(),
            "actor": str(actor_name or "Owner")[:28],
            "query": str(query or "")[:80],
            "label": str(resolved_label or "")[:96],
            "lat": round(float(lat), 6),
            "lon": round(float(lon), 6),
        })
        del hist[:-60]
        _atomic_write_json(LOBBY_FILE, _lobby_state)


def snapshot_online_lobby(origin_lat=None, origin_lon=None):
    """Return active global GTA-Online-style players/agents, computing local `(x, z)` offsets for nearby players!"""
    ensure_vault_dirs()
    now = time.time()
    with _lock:
        active = [
            dict(v) for v in (_lobby_state.get("sessions") or {}).values()
            if now - float(v.get("last_seen", 0)) <= 7200
        ]
        teleports = list(reversed((_lobby_state.get("teleport_history") or [])[-12:]))
    if origin_lat is not None and origin_lon is not None:
        la0, lo0 = float(origin_lat), float(origin_lon)
        m_lat = 111132.92
        m_lon = max(1000.0, 111412.84 * math.cos(math.radians(la0)))
        for p in active:
            dx = (float(p.get("lon", lo0)) - lo0) * m_lon
            dz = (la0 - float(p.get("lat", la0))) * m_lat
            dist_m = math.hypot(dx, dz)
            p["dist_km"] = round(dist_m / 1000.0, 2)
            p["same_sector"] = dist_m <= 2500.0
            if p["same_sector"]:
                p["local_x"] = round(dx, 2)
                p["local_z"] = round(dz, 2)
    active.sort(key=lambda r: r.get("last_seen", 0), reverse=True)
    return {"online_count": len(active), "players": active, "recent_teleports": teleports}


# ---------------------------------------------------------------- D:\ Disk Telemetry & Frequent Automated Backups
def _sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def _count_files_and_bytes(folder):
    count = 0
    total = 0
    if not folder.exists():
        return 0, 0
    for root, _, files in os.walk(folder):
        for fn in files:
            count += 1
            try:
                total += os.path.getsize(os.path.join(root, fn))
            except OSError:
                pass
    return count, total


def storage_status():
    """Live telemetry for `D:\\` drive capacity, `D:\\TerraTwinMegaWorld` asset vault, and automated backups."""
    ensure_vault_dirs()
    try:
        du = shutil.disk_usage(str(MEGAWORLD_ROOT))
        disk = {
            "drive": str(MEGAWORLD_ROOT.drive or MEGAWORLD_ROOT),
            "total_gb": round(du.total / (1024 ** 3), 2),
            "used_gb": round(du.used / (1024 ** 3), 2),
            "free_gb": round(du.free / (1024 ** 3), 2),
        }
    except OSError:
        disk = {"drive": str(MEGAWORLD_ROOT), "total_gb": 0, "used_gb": 0, "free_gb": 0}

    chunk_n, chunk_b = _count_files_and_bytes(CHUNKS_VAULT_DIR)
    tile_n, tile_b = _count_files_and_bytes(TILES_VAULT_DIR)
    mesh_n, mesh_b = _count_files_and_bytes(MESHES_VAULT_DIR)
    bk_files = sorted(BACKUPS_DIR.glob("megaworld_backup_*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)
    bk_total_b = sum((p.stat().st_size for p in bk_files), 0)
    now = time.time()
    next_in = max(0, int(BACKUP_INTERVAL_S - (now - _last_backup_at))) if _last_backup_at else 0

    return {
        "ok": True,
        "vault_root": str(MEGAWORLD_ROOT),
        "disk": disk,
        "assets": {
            "chunks_cached": max(0, chunk_n - (1 if ENRICH_VAULT_FILE.exists() else 0)),
            "chunks_mb": round(chunk_b / (1024 ** 2), 2),
            "aerial_tiles_cached": tile_n,
            "aerial_tiles_mb": round(tile_b / (1024 ** 2), 2),
            "custom_3d_meshes": max(0, mesh_n - (1 if (MESHES_VAULT_DIR / "index.json").exists() else 0)),
            "real_life_homes": len(_homes_state.get("homes") or []),
            "total_vault_mb": round((chunk_b + tile_b + mesh_b + bk_total_b) / (1024 ** 2), 2),
        },
        "backups": {
            "directory": str(BACKUPS_DIR),
            "interval_minutes": round(BACKUP_INTERVAL_S / 60.0, 1),
            "backup_count": len(bk_files),
            "total_backups_mb": round(bk_total_b / (1024 ** 2), 2),
            "last_backup_at": _last_backup_at or None,
            "last_backup_file": _last_backup_file or (bk_files[0].name if bk_files else ""),
            "next_auto_backup_in_s": next_in,
            "recent": [
                {
                    "file": p.name,
                    "size_kb": round(p.stat().st_size / 1024.0, 1),
                    "at": p.stat().st_mtime,
                }
                for p in bk_files[:10]
            ],
        },
        "vehicle_classes": VEHICLE_CLASSES,
        "house_styles": HOUSE_STYLES,
    }


def run_backup(reason="scheduled_auto", extra_files=None):
    """Create a compressed, SHA-256-verified `.zip` snapshot in `D:\\TerraTwinMegaWorld\\backups\\`
    and prune old rolling snapshots while preserving daily anchor backups!"""
    global _dirty_since_backup, _last_backup_at, _last_backup_file
    ensure_vault_dirs()
    ts = time.time()
    stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime(ts))
    safe_tag = "".join(c if c.isalnum() or c in ("_", "-") else "_" for c in str(reason or "auto"))[:24]
    zip_name = f"megaworld_backup_{stamp}_{safe_tag}.zip"
    zip_path = BACKUPS_DIR / zip_name

    candidates = [
        ("megaworld/real_homes.json", HOMES_FILE),
        ("megaworld/chunk_enrichments.json", ENRICH_VAULT_FILE),
        ("megaworld/online_roam.json", LOBBY_FILE),
        ("megaworld/meshes_index.json", MESHES_VAULT_DIR / "index.json"),
        ("dispatch/office_lounge.json", config.DATA / "dispatch" / "office_lounge.json"),
        ("dispatch/world_hub.json", config.DATA / "dispatch" / "world_hub.json"),
        ("dispatch/office_tower.json", config.DATA / "dispatch" / "office_tower.json"),
        ("dispatch/sentinel_trust.json", config.DATA / "dispatch" / "sentinel_trust.json"),
    ]
    if isinstance(extra_files, list):
        for arc_nm, p_obj in extra_files:
            candidates.append((arc_nm, Path(p_obj)))

    manifest_files = {}
    with _lock:
        tmp_zip = str(zip_path) + ".tmp"
        with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for arc_name, src_path in candidates:
                if src_path.is_file():
                    raw = src_path.read_bytes()
                    zf.writestr(arc_name, raw)
                    manifest_files[arc_name] = {"bytes": len(raw), "sha256": _sha256_bytes(raw)}
            # Include custom 3D mesh JSON definitions (up to 500 most recent)
            for mf in sorted(MESHES_VAULT_DIR.glob("mesh-*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:500]:
                raw = mf.read_bytes()
                arc = f"megaworld/meshes/{mf.name}"
                zf.writestr(arc, raw)
                manifest_files[arc] = {"bytes": len(raw), "sha256": _sha256_bytes(raw)}
            # Include up to 250 most recently streamed 1:1 3D city chunks for instant offline disaster recovery
            recent_chunks = sorted(CHUNKS_VAULT_DIR.rglob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
            packed_chunks = 0
            for cf in recent_chunks:
                if cf.name == "chunk_enrichments.json":
                    continue
                raw = cf.read_bytes()
                arc = f"megaworld/chunks/{cf.parent.name}/{cf.name}"
                zf.writestr(arc, raw)
                packed_chunks += 1
                if packed_chunks >= 250:
                    break

            manifest = {
                "backup_file": zip_name,
                "created_at": ts,
                "reason": str(reason),
                "vault_root": str(MEGAWORLD_ROOT),
                "files_count": len(manifest_files),
                "packed_recent_chunks": packed_chunks,
                "real_homes_count": len(_homes_state.get("homes") or []),
                "files": manifest_files,
            }
            zf.writestr("manifest.json", json.dumps(manifest, indent=2).encode("utf-8"))
        os.replace(tmp_zip, zip_path)
        _dirty_since_backup = False
        _last_backup_at = ts
        _last_backup_file = zip_name
        _prune_backups()

    size_kb = round(zip_path.stat().st_size / 1024.0, 1)
    audit.log("megaworld.backup", file=zip_name, reason=reason, size_kb=size_kb)
    return {
        "ok": True,
        "backup_file": zip_name,
        "path": str(zip_path),
        "size_kb": size_kb,
        "created_at": ts,
        "reason": reason,
        "files_backed_up": len(manifest_files),
    }


def _prune_backups():
    """Keep the newest `MAX_ROLLING_BACKUPS` snapshots PLUS at least 1 daily anchor backup per calendar day (up to 30 days)."""
    all_bks = sorted(BACKUPS_DIR.glob("megaworld_backup_*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)
    if len(all_bks) <= MAX_ROLLING_BACKUPS:
        return
    keep = set(all_bks[:MAX_ROLLING_BACKUPS])
    seen_days = set()
    for p in all_bks[MAX_ROLLING_BACKUPS:]:
        day_key = p.name[17:25]  # YYYYMMDD
        if day_key not in seen_days and len(seen_days) < 30:
            seen_days.add(day_key)
            keep.add(p)
    for p in all_bks:
        if p not in keep:
            try:
                p.unlink()
            except OSError:
                pass


def restore_backup(backup_filename):
    """Owner-only point-in-time restore from a `D:\\TerraTwinMegaWorld\\backups\\` `.zip` archive."""
    ensure_vault_dirs()
    clean_name = Path(str(backup_filename or "")).name
    target = BACKUPS_DIR / clean_name
    if not target.is_file():
        return 404, {"error": f"Backup archive '{clean_name}' not found in {BACKUPS_DIR}."}

    # Take an automatic pre-restore safety backup first!
    run_backup(reason="pre_restore_safety")

    restore_map = {
        "megaworld/real_homes.json": HOMES_FILE,
        "megaworld/chunk_enrichments.json": ENRICH_VAULT_FILE,
        "megaworld/online_roam.json": LOBBY_FILE,
        "megaworld/meshes_index.json": MESHES_VAULT_DIR / "index.json",
    }
    restored = []
    with _lock:
        with zipfile.ZipFile(target, "r") as zf:
            for arc, dest in restore_map.items():
                if arc in zf.namelist():
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(zf.read(arc))
                    restored.append(arc)
        _homes_state.clear()
        _homes_state["homes"] = []
        _load_json_into(HOMES_FILE, _homes_state)
        _load_json_into(LOBBY_FILE, _lobby_state)
        _load_json_into(MESHES_VAULT_DIR / "index.json", _meshes_index)

    audit.log("megaworld.restore", file=clean_name, restored_count=len(restored))
    return {"ok": True, "restored_from": clean_name, "restored_files": restored}


def _backup_daemon_loop():
    while True:
        time.sleep(60.0)
        try:
            now = time.time()
            if (_last_backup_at == 0.0) or (_dirty_since_backup and (now - _last_backup_at) >= BACKUP_INTERVAL_S):
                run_backup(reason="auto_15m")
        except Exception:
            pass


def start_backup_daemon():
    """Start the background `D:\\TerraTwinMegaWorld` frequent rolling backup daemon (idempotent)."""
    global _daemon_started
    ensure_vault_dirs()
    with _lock:
        if _daemon_started:
            return
        _daemon_started = True
    # Ensure an initial baseline backup exists on D:\ right away if backups folder is empty
    if not any(BACKUPS_DIR.glob("megaworld_backup_*.zip")):
        try:
            run_backup(reason="initial_baseline")
        except Exception:
            pass
    t = threading.Thread(target=_backup_daemon_loop, name="megaworld-d-backup", daemon=True)
    t.start()

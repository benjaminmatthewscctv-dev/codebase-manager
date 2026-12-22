"""D:-Drive Mega-World Asset Vault, Complete Local World DB, CPU/RAM Streaming Engine & Frequent Auto-Backups.

Stores the complete local copy of the world directly on `D:\\TerraTwinMegaWorld` and utilizes host PC multi-core CPU
workers + a Hot-RAM LRU ring cache to stream 3D visuals at sub-millisecond latency:
- `D:\\TerraTwinMegaWorld\\world_db\\world_progress.json`   — Complete world progress, common goal, missions, interiors & rulesets
- `D:\\TerraTwinMegaWorld\\world_db\\buildings_3d.json`     — Master 3D buildings registry (venues, custom builds, homes & sector counts)
- `D:\\TerraTwinMegaWorld\\world_db\\locations_atlas.json`  — Master US & Global explored locations, biomes & parcel claims
- `D:\\TerraTwinMegaWorld\\world_db\\map_manifest.json`     — Spatial digest index of every cached 320m 3D map chunk on `D:\\`
- `D:\\TerraTwinMegaWorld\\world_db\\weather_cache.json`    — Cached live regional US weather telemetry
- `D:\\TerraTwinMegaWorld\\assets\\chunks\\<shard>\\`       — Streamed 1:1 3D building, architecture, guardrail, flora & road chunks
- `D:\\TerraTwinMegaWorld\\assets\\aerial_tiles\\<z>\\`     — Cached satellite/aerial orthophoto tiles (`256x256` JPG)
- `D:\\TerraTwinMegaWorld\\assets\\meshes\\`                — Custom 3D object/vehicle/building mesh assets
- `D:\\TerraTwinMegaWorld\\assets\\homes\\real_homes.json`  — User & agent Real-Life Address Home Deeds + 3D specs
- `D:\\TerraTwinMegaWorld\\assets\\lobbies\\online_roam.json` — GTA-Online-style global multiplayer free-roam presence
- `D:\\TerraTwinMegaWorld\\backups\\`                       — Frequent automated `.zip` snapshots with SHA-256 manifests

Pure Python standard library.
"""
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
import ctypes
import gzip
import hashlib
import json
import math
import os
import shutil
import sqlite3
import threading
import time
import uuid
import zipfile
import zlib
from pathlib import Path

from . import audit, config, sentinel_trust

DEFAULT_MEGAWORLD_ROOT = Path("D:/TerraTwinMegaWorld") if Path("D:/").exists() else (config.DATA / "TerraTwinMegaWorld")
MEGAWORLD_ROOT = Path(os.environ.get("TERRATWIN_STORAGE_ROOT") or str(DEFAULT_MEGAWORLD_ROOT))

WORLD_DB_DIR = MEGAWORLD_ROOT / "world_db"
WORLD_PROGRESS_FILE = WORLD_DB_DIR / "world_progress.json"
BUILDINGS_DB_FILE = WORLD_DB_DIR / "buildings_3d.json"
LOCATIONS_DB_FILE = WORLD_DB_DIR / "locations_atlas.json"
MAP_MANIFEST_FILE = WORLD_DB_DIR / "map_manifest.json"
WEATHER_CACHE_FILE = WORLD_DB_DIR / "weather_cache.json"

ASSETS_DIR = MEGAWORLD_ROOT / "assets"
CHUNKS_VAULT_DIR = ASSETS_DIR / "chunks"
TILES_VAULT_DIR = ASSETS_DIR / "aerial_tiles"
MESHES_VAULT_DIR = ASSETS_DIR / "meshes"
HOMES_FILE = ASSETS_DIR / "homes" / "real_homes.json"
ENRICH_VAULT_FILE = ASSETS_DIR / "chunks" / "chunk_enrichments.json"
LOBBY_FILE = ASSETS_DIR / "lobbies" / "online_roam.json"
BACKUPS_DIR = MEGAWORLD_ROOT / "backups"
WORLD_PACKS_DIR = MEGAWORLD_ROOT / "world_packs"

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
_map_manifest = {"chunks": {}, "total_3d_buildings_indexed": 0, "total_road_segments_indexed": 0, "updated_at": 0.0}
_locations_atlas = {"explored": {}, "updated_at": 0.0}
_last_progress_sync = 0.0


# ---------------------------------------------------------------- Host PC Multi-Core CPU & Hot-RAM Streaming Engine
class _WinMemoryStatusEx(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def host_hardware_resources():
    """Query host PC logical CPU cores and physical RAM (pure stdlib ctypes on Windows) to size the streaming engine."""
    cores = max(2, int(os.cpu_count() or 4))
    total_mb, avail_mb, load_pct = 16384.0, 8192.0, 45
    if os.name == "nt":
        try:
            stat = _WinMemoryStatusEx()
            stat.dwLength = ctypes.sizeof(_WinMemoryStatusEx)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                total_mb = round(stat.ullTotalPhys / (1024 ** 2), 1)
                avail_mb = round(stat.ullAvailPhys / (1024 ** 2), 1)
                load_pct = int(stat.dwMemoryLoad)
        except Exception:
            pass
    budget_mb = max(128.0, min(1536.0, round(avail_mb * 0.18, 1)))
    worker_threads = max(4, min(16, cores))
    return {
        "cpu_logical_cores": cores,
        "worker_threads": worker_threads,
        "ram_total_gb": round(total_mb / 1024.0, 2),
        "ram_avail_gb": round(avail_mb / 1024.0, 2),
        "ram_load_pct": load_pct,
        "hot_cache_budget_mb": budget_mb,
    }


_HW_SPEC = host_hardware_resources()
CPU_STREAM_POOL = ThreadPoolExecutor(max_workers=_HW_SPEC["worker_threads"], thread_name_prefix="megaworld-cpu")
_ram_lock = threading.RLock()
_ram_chunk_cache = OrderedDict()  # key -> {"obj": dict, "json_bytes": bytes, "gzip_bytes": bytes, "digest": str, "bytes": int, "ts": float}
_ram_tile_cache = OrderedDict()   # key -> {"data": bytes, "ctype": str, "bytes": int, "ts": float}
_ram_stats = {"bytes_used": 0, "hits": 0, "misses": 0, "prefetched_chunks": 0, "gzip_served": 0}


def ram_cache_get_chunk(cache_key):
    with _ram_lock:
        entry = _ram_chunk_cache.get(cache_key)
        if entry is not None:
            _ram_chunk_cache.move_to_end(cache_key)
            _ram_stats["hits"] += 1
            return entry
        _ram_stats["misses"] += 1
        return None


def ram_cache_put_chunk(cache_key, chunk_dict):
    """Pre-serialize and pre-GZIP a 3D chunk into Hot RAM so both local and remote users stream in <1ms!"""
    raw_json = json.dumps(chunk_dict, separators=(",", ":")).encode("utf-8")
    gz_bytes = gzip.compress(raw_json, compresslevel=4)
    digest = hashlib.sha1(raw_json).hexdigest()[:12]
    entry_size = len(raw_json) + len(gz_bytes)
    budget_bytes = int(_HW_SPEC["hot_cache_budget_mb"] * 1024 * 1024)
    entry = {
        "obj": chunk_dict,
        "json_bytes": raw_json,
        "gzip_bytes": gz_bytes,
        "digest": digest,
        "bytes": entry_size,
        "ts": time.time(),
    }
    with _ram_lock:
        old = _ram_chunk_cache.pop(cache_key, None)
        if old:
            _ram_stats["bytes_used"] = max(0, _ram_stats["bytes_used"] - old["bytes"])
        _ram_chunk_cache[cache_key] = entry
        _ram_stats["bytes_used"] += entry_size
        while _ram_stats["bytes_used"] > budget_bytes and len(_ram_chunk_cache) > 16:
            _, evicted = _ram_chunk_cache.popitem(last=False)
            _ram_stats["bytes_used"] = max(0, _ram_stats["bytes_used"] - evicted["bytes"])
    return entry


def ram_cache_invalidate_prefix(prefix=""):
    with _ram_lock:
        if not prefix:
            _ram_chunk_cache.clear()
            _ram_stats["bytes_used"] = sum(v["bytes"] for v in _ram_tile_cache.values())
            return
        for k in [k for k in _ram_chunk_cache if k.startswith(prefix)]:
            ev = _ram_chunk_cache.pop(k, None)
            if ev:
                _ram_stats["bytes_used"] = max(0, _ram_stats["bytes_used"] - ev["bytes"])


def ram_cache_get_tile(tile_key):
    with _ram_lock:
        entry = _ram_tile_cache.get(tile_key)
        if entry is not None:
            _ram_tile_cache.move_to_end(tile_key)
            _ram_stats["hits"] += 1
            return entry["data"], entry["ctype"]
        return None, None


def ram_cache_put_tile(tile_key, data_bytes, ctype):
    sz = len(data_bytes or b"")
    if sz <= 0 or sz > 2_000_000:
        return
    with _ram_lock:
        old = _ram_tile_cache.pop(tile_key, None)
        if old:
            _ram_stats["bytes_used"] = max(0, _ram_stats["bytes_used"] - old["bytes"])
        _ram_tile_cache[tile_key] = {"data": data_bytes, "ctype": ctype, "bytes": sz, "ts": time.time()}
        _ram_stats["bytes_used"] += sz
        while len(_ram_tile_cache) > 600:
            _, ev = _ram_tile_cache.popitem(last=False)
            _ram_stats["bytes_used"] = max(0, _ram_stats["bytes_used"] - ev["bytes"])


def record_chunk_in_manifest(chunk_key, center_lat, center_lon, biome_id, building_count, road_count, digest):
    """Index every streamed 3D map chunk in `D:\\TerraTwinMegaWorld\\world_db\\map_manifest.json`."""
    ensure_vault_dirs()
    now = time.time()
    with _lock:
        chunks = _map_manifest.setdefault("chunks", {})
        is_new_or_changed = (chunks.get(chunk_key) or {}).get("digest") != digest
        chunks[chunk_key] = {
            "lat": round(float(center_lat), 5),
            "lon": round(float(center_lon), 5),
            "biome": str(biome_id or "temperate"),
            "buildings": int(building_count or 0),
            "roads": int(road_count or 0),
            "digest": str(digest or ""),
            "updated_at": now,
        }
        if is_new_or_changed:
            _map_manifest["total_3d_buildings_indexed"] = sum(int(v.get("buildings", 0)) for v in chunks.values())
            _map_manifest["total_road_segments_indexed"] = sum(int(v.get("roads", 0)) for v in chunks.values())
            _map_manifest["updated_at"] = now
            if len(chunks) % 5 == 1 or len(chunks) <= 12:
                _atomic_write_json(MAP_MANIFEST_FILE, _map_manifest)


def sync_world_state_to_d_drive(world_dict, canonical_venues=None, force=False):
    """Mirror complete world progress, 3D buildings, locations, and interiors onto `D:\\TerraTwinMegaWorld\\world_db\\`."""
    global _last_progress_sync
    if not isinstance(world_dict, dict):
        return None
    now = time.time()
    if not force and (now - _last_progress_sync) < 12.0:
        return None
    ensure_vault_dirs()
    _last_progress_sync = now
    geo = world_dict.get("geo_anchor") or {}
    loc_key = f"{round(float(geo.get('origin_lat') or 25.765), 3)}_{round(float(geo.get('origin_lon') or -80.1918), 3)}"
    with _lock:
        # 1. Locations Atlas on D:\
        explored = _locations_atlas.setdefault("explored", {})
        explored[loc_key] = {
            "city": geo.get("city") or "Miami, FL",
            "label": geo.get("label") or "Miami, FL",
            "lat": geo.get("origin_lat", 25.7650),
            "lon": geo.get("origin_lon", -80.1918),
            "biome": (world_dict.get("active_biome") or {}).get("id", "subtropical_coastal"),
            "last_visited": now,
        }
        _locations_atlas["active_anchor"] = geo
        _locations_atlas["parcel_claims"] = world_dict.get("parcel_claims") or {}
        _locations_atlas["teleport_history"] = (_lobby_state.get("teleport_history") or [])[-40:]
        _locations_atlas["updated_at"] = now
        _atomic_write_json(LOCATIONS_DB_FILE, _locations_atlas)

        # 2. Complete 3D Buildings Registry on D:\
        buildings_payload = {
            "updated_at": now,
            "canonical_venues": list((canonical_venues or {}).values()) if isinstance(canonical_venues, dict) else [],
            "custom_agent_buildings": list(world_dict.get("buildings") or []),
            "real_life_homes": list(_homes_state.get("homes") or []),
            "community_3d_props": list(world_dict.get("city_props") or []),
            "streamed_map_buildings_indexed": int(_map_manifest.get("total_3d_buildings_indexed") or 0),
            "streamed_chunks_indexed": len(_map_manifest.get("chunks") or {}),
        }
        _atomic_write_json(BUILDINGS_DB_FILE, buildings_payload)

        # 3. Complete World Progress & Interiors Mirror on D:\
        progress_payload = {
            "updated_at": now,
            "geo_anchor": geo,
            "weather": world_dict.get("weather"),
            "live_weather": world_dict.get("live_weather"),
            "active_biome": world_dict.get("active_biome"),
            "common_goal": world_dict.get("common_goal"),
            "rulesets": world_dict.get("rulesets"),
            "graphics": world_dict.get("graphics"),
            "missions": list(world_dict.get("missions") or []),
            "agents": world_dict.get("agents") or {},
            "visitors": list(world_dict.get("visitors") or []),
            "interiors": world_dict.get("interiors") or {},
            "interior_styles": world_dict.get("interior_styles") or {},
            "interior_proposals": list(world_dict.get("interior_proposals") or []),
            "social_feed": list((world_dict.get("social_feed") or [])[-50:]),
        }
        _atomic_write_json(WORLD_PROGRESS_FILE, progress_payload)
        _atomic_write_json(MAP_MANIFEST_FILE, _map_manifest)
    return {
        "world_db_dir": str(WORLD_DB_DIR),
        "explored_locations": len(_locations_atlas.get("explored") or {}),
        "chunks_indexed": len(_map_manifest.get("chunks") or {}),
        "buildings_indexed": buildings_payload["streamed_map_buildings_indexed"] + len(buildings_payload["canonical_venues"]) + len(buildings_payload["custom_agent_buildings"]) + len(buildings_payload["real_life_homes"]),
    }


DIRS_SEEN_S = 20.0
_dirs_seen = ((), 0.0)          # the folders made sure of last, and until when that holds


def ensure_vault_dirs():
    """Ensure `D:\\TerraTwinMegaWorld` directories exist and migrate any legacy `data/dispatch/earth_cache` files."""
    global _initialized, _last_backup_at, _last_backup_file, _dirs_seen
    dirs = (WORLD_DB_DIR, CHUNKS_VAULT_DIR, TILES_VAULT_DIR, MESHES_VAULT_DIR, HOMES_FILE.parent, LOBBY_FILE.parent, BACKUPS_DIR)
    # One step of the town asks for this over a thousand times, each time seven looks at the disk: made sure of
    # once every so often instead.
    if _initialized and _dirs_seen[0] == dirs and time.monotonic() < _dirs_seen[1]:
        return
    with _lock:
        for d in dirs:
            d.mkdir(parents=True, exist_ok=True)
        _dirs_seen = (dirs, time.monotonic() + DIRS_SEEN_S)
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
        _load_json_into(MAP_MANIFEST_FILE, _map_manifest)
        _load_json_into(LOCATIONS_DB_FILE, _locations_atlas)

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


_pack_lock = threading.RLock()
_pack_conns = {}


def _get_pack_conn(db_path):
    key = str(db_path)
    with _pack_lock:
        conn = _pack_conns.get(key)
        if conn is None:
            conn = sqlite3.connect(key, check_same_thread=False)
            _pack_conns[key] = conn
        return conn


def release_pack(db_path):
    """Close the open connection to a pack, if there is one, so that the file can be replaced by a newer one."""
    with _pack_lock:
        conn = _pack_conns.pop(str(db_path), None)
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass


def _shift_chunk_geom(geom, dx, dz):
    """Translate a world-pack chunk's local-meter geometry by `(dx, dz)` into the active `(origin_lat, origin_lon)` frame."""
    if abs(dx) < 0.01 and abs(dz) < 0.01:
        return geom
    out = dict(geom)
    bldgs = []
    for b in (geom.get("buildings") or []):
        nb = dict(b)
        nb["cx"] = round(float(nb.get("cx") or 0.0) + dx, 2)
        nb["cz"] = round(float(nb.get("cz") or 0.0) + dz, 2)
        if nb.get("footprint"):
            nb["footprint"] = [[round(pt[0] + dx, 2), round(pt[1] + dz, 2)] for pt in nb["footprint"]]
        if nb.get("holes"):
            nb["holes"] = [[[round(pt[0] + dx, 2), round(pt[1] + dz, 2)] for pt in hole] for hole in nb["holes"]]
        bldgs.append(nb)
    out["buildings"] = bldgs

    roads = []
    for rd in (geom.get("roads") or []):
        nrd = dict(rd)
        if nrd.get("points"):
            nrd["points"] = [[round(pt[0] + dx, 2), round(pt[1] + dz, 2)] for pt in nrd["points"]]
        if nrd.get("pts_3d"):
            nrd["pts_3d"] = [[round(pt[0] + dx, 2), round(pt[1] + dz, 2), pt[2]] for pt in nrd["pts_3d"]]
        roads.append(nrd)
    out["roads"] = roads

    zones = []
    for zn in (geom.get("zones") or []):
        nzn = dict(zn)
        if nzn.get("points"):
            nzn["points"] = [[round(pt[0] + dx, 2), round(pt[1] + dz, 2)] for pt in nzn["points"]]
        if nzn.get("holes"):
            nzn["holes"] = [[[round(pt[0] + dx, 2), round(pt[1] + dz, 2)] for pt in hole] for hole in nzn["holes"]]
        zones.append(nzn)
    out["zones"] = zones
    if geom.get("waterways"):
        out["waterways"] = [{**ww, "points": [[round(pt[0] + dx, 2), round(pt[1] + dz, 2)] for pt in (ww.get("points") or [])]}
                            for ww in geom["waterways"]]

    if isinstance(geom.get("dressing"), dict):
        from . import dressing as street_dress
        out["dressing"] = street_dress.shifted(geom["dressing"], dx, dz)

    for list_key in ("world_objects", "flora", "guardrails", "crosswalks", "parked_cars"):
        shifted = []
        for it in (geom.get(list_key) or []):
            nit = dict(it)
            nit["x"] = round(float(nit.get("x") or 0.0) + dx, 2)
            nit["z"] = round(float(nit.get("z") or 0.0) + dz, 2)
            shifted.append(nit)
        out[list_key] = shifted

    tlanes = []
    for tl in (geom.get("traffic_lanes") or []):
        ntl = dict(tl)
        if ntl.get("points"):
            ntl["points"] = [[round(pt[0] + dx, 2), round(pt[1] + dz, 2)] for pt in ntl["points"]]
        tlanes.append(ntl)
    out["traffic_lanes"] = tlanes
    return out


PACK_CELL_HALF_M = 161.0     # half a pack cell, and a metre for rounding
PACK_CELL_M = 320.0
PACK_EMPTY_REACH_DEG = 0.046  # about 5 km: this near a pack's cells, a place the pack has no cell for is empty


SPIKE_STEP_M = 15.0          # a rise this much from one post to the next (20 m) is a wall, not a hillside
SPIKE_MOST_OF_CELL = 0.25    # a tower, or a block of them, covers no more of a cell than this


def _tower_posts(rows, least_m):
    """The posts of a grid that stand on a tower: far from the cell's middle height (by more than the cell's own
    ground varies), in a patch with a wall at its edge, and the patch a small part of the cell. A hillside at the
    edge of a plain is far from the middle height too, but it has no wall; a table-land is too big."""
    n, m = len(rows), len(rows[0])
    flat = sorted(float(v) for r in rows for v in r)
    mid = flat[len(flat) // 2]
    spread = sorted(abs(v - mid) for v in flat)[len(flat) // 2]
    limit = max(2 * least_m, 4 * spread)
    far = {(z, x) for z in range(n) for x in range(m) if abs(float(rows[z][x]) - mid) > limit}
    towers, seen = set(), set()
    for start in far:
        if start in seen:
            continue
        patch, todo, wall = set(), [start], False
        seen.add(start)
        while todo:
            z, x = todo.pop()
            patch.add((z, x))
            for j, i in ((z - 1, x), (z + 1, x), (z, x - 1), (z, x + 1)):
                if not (0 <= j < n and 0 <= i < m):
                    continue
                if abs(float(rows[z][x]) - float(rows[j][i])) > SPIKE_STEP_M:
                    wall = True
                if (j, i) in far and (j, i) not in seen:
                    seen.add((j, i))
                    todo.append((j, i))
        if wall and len(patch) <= SPIKE_MOST_OF_CELL * n * m:
            towers |= patch
    return towers, mid


def _window_ends(rows, reach):
    """-> (the lowest, the highest) of the posts within `reach` of each post, each way"""
    out = []
    for pick in (min, max):
        across = [[pick(r[max(0, x - reach):x + reach + 1]) for x in range(len(r))] for r in ([float(v) for v in q] for q in rows)]
        down = [[pick(c[max(0, z - reach):z + reach + 1]) for z in range(len(c))] for c in zip(*across)]
        out.append([list(r) for r in zip(*down)])
    return out[0], out[1]


def despike_heights(rows, reach=3, least_m=3.0):
    """A grid of ground heights with its spikes taken out. The elevation tiles a pack is built from have towers
    left in them in a city centre: posts standing 50 or 200 m over flat streets, with a dip round the foot, and
    every road near them would climb them. First the towers (`_tower_posts`) are set to the ground beside them.
    Then any post further from the middle value of the posts round it (`reach` posts each way) than those posts
    vary among themselves is set to that middle value; a hillside, where the posts round about vary as much as the
    post does, is left as it is. -> (rows, how many posts were changed)"""
    n = len(rows)
    if n < 3 or any(len(r) != len(rows[0]) for r in rows):
        return rows, 0
    m = len(rows[0])
    flat = [float(v) for r in rows for v in r]
    if max(flat) - min(flat) < 2 * least_m:
        return rows, 0
    touched = set()
    towers, cell_mid = _tower_posts(rows, least_m)
    if towers:
        out = [list(r) for r in rows]
        for z, x in towers:
            beside = []
            for far in range(2, max(n, m)):                    # the nearest ground that is not a tower
                beside = [float(rows[j][i]) for j in range(max(0, z - far), min(n, z + far + 1))
                          for i in range(max(0, x - far), min(m, x + far + 1)) if (j, i) not in towers]
                if len(beside) >= 5:
                    break
            out[z][x] = round(sorted(beside)[len(beside) // 2] if beside else cell_mid, 1)
        rows, touched = out, set(towers)
    for _ in range(4):                 # what is left of a tower's flanks shows only once its top is out of the way
        out, again = [list(r) for r in rows], False
        lows, highs = _window_ends(rows, reach)
        for z in range(n):
            for x in range(m):
                if highs[z][x] - lows[z][x] <= least_m:
                    continue           # nothing round here is `least_m` from anything else: no spike
                around = sorted(float(rows[j][i]) for j in range(max(0, z - reach), min(n, z + reach + 1))
                                for i in range(max(0, x - reach), min(m, x + reach + 1)))
                mid = around[len(around) // 2]
                spread = sorted(abs(v - mid) for v in around)[len(around) // 2]
                if abs(float(rows[z][x]) - mid) > max(least_m, 2.5 * spread):
                    out[z][x] = round(mid, 1)
                    touched.add((z, x))
                    again = True
        rows = out
        if not again:
            break
    return rows, len(touched)


def _with_clean_ground(geom):
    """A pack cell with the spikes out of its ground (`despike_heights`), and its lowest and highest put right."""
    grid = geom.get("elevation")
    if not isinstance(grid, dict) or not grid.get("is_real_dem") or not grid.get("heights"):
        return geom
    rows, changed = despike_heights(grid["heights"])
    if not changed:
        return geom
    lo, hi = min(min(r) for r in rows), max(max(r) for r in rows)
    return {**geom, "elevation": {**grid, "heights": rows, "min_y_m": round(lo, 2), "max_y_m": round(hi, 2),
                                  "relief_span_m": round(hi - lo, 2), "despiked": changed}}


def _ring_m2(pts):
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:] + pts[:1]))) / 2.0 if pts else 0.0


def _empty_pack_cell(pack_name, near, near_x, near_z, clat, clon, olat, olon):
    """The cell a pack does not hold because nothing is mapped there (open water, bare land): level ground with
    nothing on it, where that cell lies in the pack's grid, at the height of the nearest cell's nearest edge. It
    stands in for the made-up town that would otherwise be put there, whose streets join nothing."""
    from . import world_pack
    _gx, _gz, cell_lat, cell_lon = world_pack.cell_of(float(clat), float(clon))
    mid_x = (cell_lon - float(olon)) * 111412.0 * max(0.25, math.cos(math.radians(float(olat))))
    mid_z = -(cell_lat - float(olat)) * 111132.0
    rows_off = int(round((mid_z - near_z) / PACK_CELL_M))      # rows of cells are not in step with each other,
    east_off = mid_x - near_x                                  # so only the row is counted in whole cells
    grid = near.get("elevation") if isinstance(near.get("elevation"), dict) else {}
    rows = [r for r in (grid.get("heights") or []) if r]
    level = 0.0
    if rows:
        if rows_off == 0 and abs(east_off) < PACK_CELL_M * 1.5:        # next door in its row: the side that faces it
            vals = [r[-1] if east_off > 0 else r[0] for r in rows]
        elif abs(rows_off) == 1 and abs(east_off) < PACK_CELL_M:       # in the row above or below: that edge
            vals = rows[-1] if rows_off > 0 else rows[0]
        else:
            vals = [v for r in rows for v in r]
        level = round(sum(float(v) for v in vals) / max(1, len(vals)), 1)
    out = {"source": f"world_pack:{pack_name}", "empty_cell": True, "biome_id": near.get("biome_id"),
           "buildings": [], "roads": [], "zones": [], "waterways": [], "world_objects": [], "flora": [],
           "guardrails": [], "crosswalks": [], "parked_cars": [], "traffic_lanes": []}
    seas = [z for z in near.get("zones") or [] if str(z.get("id") or "").startswith("zn-sea")]
    if seas and not near.get("roads") and not near.get("buildings") and sum(_ring_m2(z.get("points")) for z in seas) > 0.98 * PACK_CELL_M ** 2:
        sea = seas[0]
        half = PACK_CELL_M / 2.0                               # beyond the last cell of open sea there is more of it
        out["zones"] = [{**{k: v for k, v in sea.items() if k != "holes"}, "id": f"zn-sea-{_gx}.{_gz}",
                         "points": [[round(mid_x + x, 2), round(mid_z + z, 2)] for x, z in ((-half, half), (half, half), (half, -half), (-half, -half))]}]
    if rows:
        out["elevation"] = {**{k: v for k, v in grid.items() if k != "heights"},
                            "subdivisions": 1, "step_m": PACK_CELL_M, "heights": [[level, level], [level, level]],
                            "min_y_m": level, "max_y_m": level, "relief_span_m": 0.0,
                            "cx": round(mid_x, 2), "cz": round(mid_z, 2)}
    return out


def lookup_world_pack_chunk(clat, clon, cx, cz, olat, olon, packs_dir=None):
    """The cell of a world pack (local SQLite packs on D:\\: real ground, real buildings, roads, signs, plants) that
    the chunk round (clat, clon) lies in, moved into the world's own metres. Where a pack reaches this far but has no
    cell here, an empty one (`_empty_pack_cell`); None where no pack reaches."""
    pdir = Path(packs_dir) if packs_dir else WORLD_PACKS_DIR
    if not pdir.is_dir():
        return None
    reach = PACK_EMPTY_REACH_DEG
    cos_lat = max(0.25, math.cos(math.radians(float(olat))))
    empty = None
    from . import world_pack
    _gx, _gz, own_lat, own_lon = world_pack.cell_of(float(clat), float(clon))
    for db_file in sorted(pdir.glob("*.sqlite")):
        try:
            conn = _get_pack_conn(db_file)
            row = None
            # The cell the point lies in, by its own middle: near a corner of it the middle of a cell next door is
            # closer by, as the rows are not in step. Then what is close by (a pack on another grid); only when there
            # is none, the wider look that tells a place the pack has nothing for from a place it does not reach.
            for at_lat, at_lon, lat_pad, lon_pad in ((own_lat, own_lon, 0.00002, 0.00002), (clat, clon, 0.0022, 0.0026),
                                                     (clat, clon, reach, reach)):
                with _pack_lock:
                    row = conn.execute(
                        "SELECT lat, lon, payload_zlib FROM chunks "
                        "WHERE lat BETWEEN ? AND ? AND lon BETWEEN ? AND ? "
                        "ORDER BY ((lat - ?) * (lat - ?) + (lon - ?) * (lon - ?)) ASC LIMIT 1",
                        (at_lat - lat_pad, at_lat + lat_pad, at_lon - lon_pad, at_lon + lon_pad, clat, clat, clon, clon),
                    ).fetchone()
                if row:
                    break
            if not row:
                continue
            cell_lat, cell_lon, blob = float(row[0]), float(row[1]), row[2]
            geom = _with_clean_ground(json.loads(zlib.decompress(blob).decode("utf-8")))
            cell_x = (cell_lon - float(olon)) * 111412.0 * cos_lat
            cell_z = -(cell_lat - float(olat)) * 111132.0
            # Only the cell the point lies in will do (a cell is 320 m square round its middle). Where the pack has
            # no cell (open water, empty land) the cell next door is not handed out a second time in its place.
            if (abs(cell_lat - float(clat)) * 111132.0 > PACK_CELL_HALF_M
                    or abs(cell_lon - float(clon)) * 111412.0 * max(0.25, math.cos(math.radians(cell_lat))) > PACK_CELL_HALF_M):
                if empty is None:
                    empty = _empty_pack_cell(db_file.stem, geom, cell_x, cell_z, clat, clon, olat, olon)
                continue
            shifted = _shift_chunk_geom(geom, cell_x, cell_z)
            if isinstance(shifted.get("elevation"), dict):
                # the cell's ground lies round the cell's own middle, which is not the middle of the chunk asked for
                shifted["elevation"] = {**shifted["elevation"], "cx": round(cell_x, 2), "cz": round(cell_z, 2)}
            shifted.setdefault("source", f"world_pack:{db_file.stem}")
            return shifted
        except Exception:
            continue
    return empty


def world_pack_summary(packs_dir=None):
    pdir = Path(packs_dir) if packs_dir else WORLD_PACKS_DIR
    if not pdir.is_dir():
        return {"packs": [], "total_chunks": 0, "total_mb": 0.0}
    packs = []
    tot_chunks = 0
    tot_bytes = 0
    for db_file in sorted(pdir.glob("*.sqlite")):
        sz = db_file.stat().st_size
        tot_bytes += sz
        cnt = 0
        try:
            conn = _get_pack_conn(db_file)
            with _pack_lock:
                cnt = int(conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0])
        except Exception:
            cnt = 0
        tot_chunks += cnt
        packs.append({"name": db_file.name, "chunks": cnt, "size_mb": round(sz / (1024 * 1024), 2)})
    return {"packs": packs, "total_chunks": tot_chunks, "total_mb": round(tot_bytes / (1024 * 1024), 2)}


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

    hw = host_hardware_resources()
    with _ram_lock:
        ram_info = {
            "chunks_in_ram": len(_ram_chunk_cache),
            "tiles_in_ram": len(_ram_tile_cache),
            "ram_cache_mb": round(_ram_stats["bytes_used"] / (1024 ** 2), 2),
            "budget_mb": hw["hot_cache_budget_mb"],
            "cache_hits": _ram_stats["hits"],
            "cache_misses": _ram_stats["misses"],
            "prefetched_chunks": _ram_stats["prefetched_chunks"],
        }
    db_n, db_b = _count_files_and_bytes(WORLD_DB_DIR)

    return {
        "ok": True,
        "vault_root": str(MEGAWORLD_ROOT),
        "world_db_dir": str(WORLD_DB_DIR),
        "disk": disk,
        "hardware_streamer": {**hw, **ram_info},
        "world_db": {
            "explored_locations": len(_locations_atlas.get("explored") or {}),
            "indexed_chunks": len(_map_manifest.get("chunks") or {}),
            "indexed_3d_buildings": int(_map_manifest.get("total_3d_buildings_indexed") or 0),
            "indexed_road_segments": int(_map_manifest.get("total_road_segments_indexed") or 0),
            "world_db_kb": round(db_b / 1024.0, 1),
            "files_present": db_n,
        },
        "assets": {
            "chunks_cached": max(0, chunk_n - (1 if ENRICH_VAULT_FILE.exists() else 0)),
            "chunks_mb": round(chunk_b / (1024 ** 2), 2),
            "aerial_tiles_cached": tile_n,
            "aerial_tiles_mb": round(tile_b / (1024 ** 2), 2),
            "custom_3d_meshes": max(0, mesh_n - (1 if (MESHES_VAULT_DIR / "index.json").exists() else 0)),
            "real_life_homes": len(_homes_state.get("homes") or []),
            "total_vault_mb": round((chunk_b + tile_b + mesh_b + db_b + bk_total_b) / (1024 ** 2), 2),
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
        ("world_db/world_progress.json", WORLD_PROGRESS_FILE),
        ("world_db/buildings_3d.json", BUILDINGS_DB_FILE),
        ("world_db/locations_atlas.json", LOCATIONS_DB_FILE),
        ("world_db/map_manifest.json", MAP_MANIFEST_FILE),
        ("world_db/weather_cache.json", WEATHER_CACHE_FILE),
        ("world_db/dev_experience_atlas.json", WORLD_DB_DIR / "dev_experience_atlas.json"),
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
        _load_json_into(MAP_MANIFEST_FILE, _map_manifest)
        _load_json_into(LOCATIONS_DB_FILE, _locations_atlas)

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

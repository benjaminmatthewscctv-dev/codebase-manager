"""Google-Earth-Style 1:1 US Slippy-Chunk 3D Building, Road & Aerial Ortho-Tile Streamer (cbm/earth_stream.py).

Combines:
- Approach #5 (Deterministic On-Demand 1:1 US Geospatial Chunk Streaming):
  * Instant US Gazetteer + live OpenStreetMap Nominatim geocoder (`geocode_us`) for any US city, landmark, or address.
  * Multi-tile Web Mercator (zoom 17) aerial orthophoto ground tile math + disk-cached proxy (`fetch_aerial_tile`)
    so Three.js drapes real public satellite/aerial photography aligned 1:1 to meter coordinates under strict CSP.
  * Real multi-vertex 3D building polygon footprints (`way["building"] out geom`), building heights/levels/colors,
    and real road polylines (`way["highway"] out geom`) streamed in 320m x 320m chunks (`stream_chunk`) with disk
    caching and deterministic US city-block fallback when offline.
- Approach #3 (Distributed Multi-Agent Internet Crowd Enrichment):
  * Connected internet agents & local agents claim streamed chunks (`claim_chunk_work`) and commit persistent 3D
    facade/height/street-furniture enrichments (`enrich_chunk`) stored in `data/dispatch/chunk_enrichments.json`.
"""
import hashlib
import json
import math
import os
import threading
import time
import urllib.parse
import urllib.request

from . import config, world_sim

CACHE_DIR = config.DATA / "dispatch" / "earth_cache"
TILES_DIR = CACHE_DIR / "tiles"
CHUNKS_DIR = CACHE_DIR / "chunks"
ENRICH_FILE = CACHE_DIR / "chunk_enrichments.json"

CHUNK_SIZE_M = 320.0
AERIAL_ZOOM = 17

# Instant zero-latency gazetteer of iconic United States 3D skyline & street locations
US_GAZETTEER = [
    {"key": "miami", "label": "Miami · Brickell & Biscayne Bay, FL", "lat": 25.7650, "lon": -80.1918, "state": "FL"},
    {"key": "south beach", "label": "Miami Beach · Ocean Drive Art Deco, FL", "lat": 25.7804, "lon": -80.1304, "state": "FL"},
    {"key": "austin", "label": "Austin · Congress Ave & Downtown, TX", "lat": 30.2672, "lon": -97.7431, "state": "TX"},
    {"key": "texas capitol", "label": "Austin · Texas State Capitol, TX", "lat": 30.2747, "lon": -97.7403, "state": "TX"},
    {"key": "times square", "label": "New York · Times Square Manhattan, NY", "lat": 40.7580, "lon": -73.9855, "state": "NY"},
    {"key": "manhattan", "label": "New York · Lower Manhattan & Wall St, NY", "lat": 40.7074, "lon": -74.0113, "state": "NY"},
    {"key": "new york", "label": "New York · Midtown Empire State, NY", "lat": 40.7484, "lon": -73.9857, "state": "NY"},
    {"key": "san francisco", "label": "San Francisco · Embarcadero & Transamerica, CA", "lat": 37.7952, "lon": -122.4028, "state": "CA"},
    {"key": "chicago", "label": "Chicago · The Loop & Chicago River, IL", "lat": 41.8870, "lon": -87.6270, "state": "IL"},
    {"key": "seattle", "label": "Seattle · Space Needle & Seattle Center, WA", "lat": 47.6205, "lon": -122.3493, "state": "WA"},
    {"key": "los angeles", "label": "Los Angeles · Downtown Bunker Hill, CA", "lat": 34.0522, "lon": -118.2518, "state": "CA"},
    {"key": "las vegas", "label": "Las Vegas · Las Vegas Strip, NV", "lat": 36.1147, "lon": -115.1728, "state": "NV"},
    {"key": "washington dc", "label": "Washington · National Mall & Capitol, DC", "lat": 38.8899, "lon": -77.0091, "state": "DC"},
    {"key": "boston", "label": "Boston · Back Bay & Copley Square, MA", "lat": 42.3496, "lon": -71.0774, "state": "MA"},
    {"key": "denver", "label": "Denver · Union Station & LoDo, CO", "lat": 39.7527, "lon": -105.0002, "state": "CO"},
    {"key": "atlanta", "label": "Atlanta · Midtown Peachtree St, GA", "lat": 33.7838, "lon": -84.3831, "state": "GA"},
    {"key": "dallas", "label": "Dallas · Arts District & Downtown, TX", "lat": 32.7876, "lon": -96.7985, "state": "TX"},
    {"key": "houston", "label": "Houston · Downtown Discovery Green, TX", "lat": 29.7534, "lon": -95.3596, "state": "TX"},
    {"key": "phoenix", "label": "Phoenix · Downtown Copper Square, AZ", "lat": 33.4484, "lon": -112.0740, "state": "AZ"},
    {"key": "philadelphia", "label": "Philadelphia · Center City Hall, PA", "lat": 39.9526, "lon": -75.1635, "state": "PA"},
    {"key": "nashville", "label": "Nashville · Broadway & Cumberland, TN", "lat": 36.1612, "lon": -86.7775, "state": "TN"},
    {"key": "new orleans", "label": "New Orleans · French Quarter, LA", "lat": 29.9584, "lon": -90.0644, "state": "LA"},
]

_lock = threading.RLock()
_enrich_loaded = False
_enrichments = {"chunks": {}, "queue": []}


def _load_enrichments():
    global _enrich_loaded
    with _lock:
        if _enrich_loaded:
            return
        _enrich_loaded = True
        if ENRICH_FILE.exists():
            try:
                raw = json.loads(ENRICH_FILE.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    if isinstance(raw.get("chunks"), dict):
                        _enrichments["chunks"] = raw["chunks"]
                    if isinstance(raw.get("queue"), list):
                        _enrichments["queue"] = raw["queue"][-200:]
            except Exception:
                pass


def _save_enrichments():
    with _lock:
        ENRICH_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = str(ENRICH_FILE) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(_enrichments, f, indent=1)
        os.replace(tmp, ENRICH_FILE)


# ---------------------------------------------------------------- Web Mercator Slippy-Tile Projection (1:1 Meter Alignment)
def latlon_to_tile(lat, lon, zoom=AERIAL_ZOOM):
    n = 2 ** int(zoom)
    lat_c = max(-85.05, min(85.05, float(lat)))
    xtile = int(math.floor((float(lon) + 180.0) / 360.0 * n))
    lat_rad = math.radians(lat_c)
    ytile = int(math.floor((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n))
    return max(0, min(n - 1, xtile)), max(0, min(n - 1, ytile))


def tile_bounds_latlon(tx, ty, zoom=AERIAL_ZOOM):
    n = float(2 ** int(zoom))
    lon_w = (float(tx) / n) * 360.0 - 180.0
    lon_e = (float(tx + 1) / n) * 360.0 - 180.0
    lat_n = math.degrees(math.atan(math.sinh(math.pi * (1.0 - 2.0 * float(ty) / n))))
    lat_s = math.degrees(math.atan(math.sinh(math.pi * (1.0 - 2.0 * float(ty + 1) / n))))
    return lat_n, lon_w, lat_s, lon_e


def aerial_tiles_for_box(center_x, center_z, origin_lat, origin_lon, span_m=CHUNK_SIZE_M, zoom=AERIAL_ZOOM):
    """Return exact slippy tiles + Three.js XZ meter bounds covering `(center_x, center_z)` ± `span_m/2`."""
    half = float(span_m) * 0.52
    lat_n, lon_w = world_sim.xz_to_latlon(center_x - half, center_z - half, origin_lat, origin_lon)
    lat_s, lon_e = world_sim.xz_to_latlon(center_x + half, center_z + half, origin_lat, origin_lon)
    tx0, ty0 = latlon_to_tile(lat_n, lon_w, zoom)
    tx1, ty1 = latlon_to_tile(lat_s, lon_e, zoom)
    if tx1 < tx0:
        tx0, tx1 = tx1, tx0
    if ty1 < ty0:
        ty0, ty1 = ty1, ty0
    # Cap grid to 3x3 tiles per chunk so requests stay snappy
    tx1 = min(tx0 + 2, tx1)
    ty1 = min(ty0 + 2, ty1)
    tiles = []
    for ty in range(ty0, ty1 + 1):
        for tx in range(tx0, tx1 + 1):
            tn, tw, ts, te = tile_bounds_latlon(tx, ty, zoom)
            xw, zn = world_sim.latlon_to_xz(tn, tw, origin_lat, origin_lon)
            xe, zs = world_sim.latlon_to_xz(ts, te, origin_lat, origin_lon)
            tiles.append({
                "z": int(zoom),
                "tx": int(tx),
                "ty": int(ty),
                "url": f"/api/world-hub/aerial?z={int(zoom)}&tx={int(tx)}&ty={int(ty)}",
                "cx": round((xw + xe) * 0.5, 2),
                "cz": round((zn + zs) * 0.5, 2),
                "width_m": round(abs(xe - xw), 2),
                "depth_m": round(abs(zs - zn), 2),
            })
    return tiles


def _fallback_aerial_svg(z, tx, ty):
    """Crisp offline satellite-style vector ortho-tile fallback so WebGL textures never break offline."""
    hue = (tx * 37 + ty * 53) % 24
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256">'
        f'<rect width="256" height="256" fill="hsl({145 + hue},22%,18%)"/>'
        f'<path d="M0 128 H256 M128 0 V256" stroke="#283241" stroke-width="18"/>'
        f'<path d="M0 128 H256 M128 0 V256" stroke="#eab308" stroke-width="1.2" stroke-dasharray="8 8" opacity="0.65"/>'
        f'<rect x="18" y="18" width="92" height="92" fill="#233026" stroke="#36483b" stroke-width="2"/>'
        f'<rect x="146" y="18" width="92" height="92" fill="#253329" stroke="#36483b" stroke-width="2"/>'
        f'<rect x="18" y="146" width="92" height="92" fill="#263228" stroke="#36483b" stroke-width="2"/>'
        f'<rect x="146" y="146" width="92" height="92" fill="#222e25" stroke="#36483b" stroke-width="2"/>'
        f'</svg>'
    )
    return svg.encode("utf-8"), "image/svg+xml"


def fetch_aerial_tile(z, tx, ty, allow_network=True):
    """Proxy & disk-cache public Esri World Imagery / USGS NAIP aerial orthophoto tiles (`256x256` JPEG)."""
    zi = max(12, min(19, int(z or AERIAL_ZOOM)))
    n = 2 ** zi
    xi = max(0, min(n - 1, int(tx)))
    yi = max(0, min(n - 1, int(ty)))
    TILES_DIR.mkdir(parents=True, exist_ok=True)
    cache_path = TILES_DIR / f"{zi}_{xi}_{yi}.jpg"
    if cache_path.is_file() and cache_path.stat().st_size > 200:
        return cache_path.read_bytes(), "image/jpeg"
    if allow_network:
        url = f"https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{zi}/{yi}/{xi}"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Dispatch-TerraTwin-Earth3D/1.0"})
            with urllib.request.urlopen(req, timeout=4.0) as resp:
                data = resp.read()
                ctype = (resp.headers.get("Content-Type") or "image/jpeg").split(";")[0].strip()
            if data and len(data) > 200 and "image" in ctype:
                try:
                    cache_path.write_bytes(data)
                except OSError:
                    pass
                return data, ctype
        except Exception:
            pass
    return _fallback_aerial_svg(zi, xi, yi)


# ---------------------------------------------------------------- US Geocoder (Instant Gazetteer + Live Nominatim)
def geocode_us(query_str, allow_network=True):
    q = str(query_str or "").strip()
    if not q:
        return {"ok": False, "error": "Enter a US city, address, or `lat, lon`."}
    # Check direct "lat, lon" input
    if "," in q:
        parts = [p.strip() for p in q.split(",")]
        if len(parts) == 2:
            try:
                la, lo = float(parts[0]), float(parts[1])
                if -90 <= la <= 90 and -180 <= lo <= 180:
                    return {"ok": True, "label": f"📍 US Coordinates ({round(la,5)}, {round(lo,5)})", "lat": la, "lon": lo, "source": "coords"}
            except ValueError:
                pass
    ql = q.lower()
    for item in US_GAZETTEER:
        if item["key"] in ql or ql in item["label"].lower():
            return {"ok": True, "label": item["label"], "lat": item["lat"], "lon": item["lon"], "state": item["state"], "source": "gazetteer"}
    if allow_network:
        try:
            params = urllib.parse.urlencode({"q": q, "countrycodes": "us", "format": "json", "limit": "1"})
            req = urllib.request.Request(
                f"https://nominatim.openstreetmap.org/search?{params}",
                headers={"User-Agent": "Dispatch-TerraTwin-Earth3D/1.0"},
            )
            with urllib.request.urlopen(req, timeout=4.2) as resp:
                rows = json.loads(resp.read().decode("utf-8", "replace"))
            if rows and isinstance(rows, list):
                top = rows[0]
                return {
                    "ok": True,
                    "label": str(top.get("display_name") or q)[:72],
                    "lat": round(float(top["lat"]), 6),
                    "lon": round(float(top["lon"]), 6),
                    "source": "nominatim_osm",
                }
        except Exception:
            pass
    return {"ok": False, "error": f"Could not resolve US location '{q}'. Try a city/landmark or 'lat, lon'."}


# ---------------------------------------------------------------- 3D Polygon Building & Road Chunk Streamer
def _parse_osm_height(tags, el_id=0):
    if tags.get("height"):
        raw_h = str(tags["height"]).lower().replace("m", "").strip().split()[0]
        try:
            return round(max(3.5, min(320.0, float(raw_h))), 1)
        except ValueError:
            pass
    if tags.get("building:levels"):
        try:
            lvls = max(1, min(85, int(float(str(tags["building:levels"]).split(";")[0]))))
            return round(lvls * 3.6, 1)
        except ValueError:
            pass
    btype = str(tags.get("building") or "yes").lower()
    if btype in ("office", "commercial", "hotel"):
        return round(18.0 + (abs(int(el_id)) % 8) * 5.5, 1)
    if btype in ("apartments", "residential", "condominium"):
        return round(12.0 + (abs(int(el_id)) % 5) * 3.6, 1)
    if btype in ("house", "detached", "terrace"):
        return 6.8
    return round(9.5 + (abs(int(el_id)) % 4) * 3.4, 1)


def _facade_palette(tags, height_m):
    raw_col = str(tags.get("building:colour") or "").strip()
    if raw_col.startswith("#") and len(raw_col) in (4, 7):
        return raw_col, "#1e293b"
    mat = str(tags.get("building:material") or "").lower()
    btype = str(tags.get("building") or "").lower()
    if "glass" in mat or height_m >= 34.0 or btype == "office":
        return "#7dd3fc", "#0f172a"
    if "brick" in mat or btype in ("retail", "apartments"):
        return "#c26d53", "#27272a"
    if btype in ("house", "detached"):
        return "#e2d5c3", "#451a03"
    return "#cbd5e1", "#334155"


def _fetch_osm_3d_chunk(south, west, north, east, origin_lat, origin_lon):
    q = (
        f"[out:json][timeout:6];("
        f"way[\"building\"]({south},{west},{north},{east});"
        f"way[\"highway\"~\"motorway|trunk|primary|secondary|tertiary|residential|service\"]({south},{west},{north},{east});"
        f");out geom 180;"
    )
    req = urllib.request.Request(
        "https://overpass-api.de/api/interpreter",
        data=urllib.parse.urlencode({"data": q}).encode("utf-8"),
        headers={"User-Agent": "Dispatch-TerraTwin-Earth3D/1.0"},
    )
    with urllib.request.urlopen(req, timeout=6.5) as resp:
        raw = json.loads(resp.read().decode("utf-8", "replace"))
    buildings, roads = [], []
    for el in (raw.get("elements") or []):
        geom = el.get("geometry") or []
        tags = el.get("tags") or {}
        if len(geom) < 2:
            continue
        pts = [world_sim.latlon_to_xz(pt["lat"], pt["lon"], origin_lat, origin_lon) for pt in geom if "lat" in pt and "lon" in pt]
        if "building" in tags and len(pts) >= 3:
            # Deduplicate closing vertex if identical
            if len(pts) > 3 and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) < 0.08:
                pts = pts[:-1]
            if len(pts) < 3:
                continue
            cx = round(sum(p[0] for p in pts) / len(pts), 2)
            cz = round(sum(p[1] for p in pts) / len(pts), 2)
            h_m = _parse_osm_height(tags, el.get("id") or 0)
            wall_col, roof_col = _facade_palette(tags, h_m)
            lbl = tags.get("name") or f"{tags.get('addr:housenumber','')} {tags.get('addr:street','')}".strip() or ""
            buildings.append({
                "id": f"osm-{el.get('id')}",
                "name": str(lbl)[:48],
                "cx": cx,
                "cz": cz,
                "height_m": h_m,
                "wall_color": wall_col,
                "roof_color": roof_col,
                "kind": str(tags.get("building") or "yes")[:20],
                "footprint": [[round(p[0], 2), round(p[1], 2)] for p in pts[:28]],
            })
        elif "highway" in tags and len(pts) >= 2:
            hw = str(tags.get("highway") or "residential")
            width = 14.0 if hw in ("motorway", "trunk", "primary") else (10.5 if hw in ("secondary", "tertiary") else 7.5)
            roads.append({
                "id": f"rd-{el.get('id')}",
                "name": str(tags.get("name") or "")[:40],
                "highway": hw,
                "width_m": width,
                "points": [[round(p[0], 2), round(p[1], 2)] for p in pts[:40]],
            })
    if not buildings and not roads:
        return None
    return {"source": "openstreetmap_3d_live", "buildings": buildings[:140], "roads": roads[:80]}


def _procedural_us_3d_chunk(cx, cz, origin_lat, origin_lon):
    """Deterministic multi-block US 3D extruded city geometry when offline or outside OSM coverage."""
    seed = int(abs(round(cx * 13 + cz * 29 + origin_lat * 1000)))
    buildings = []
    roads = [
        {"id": f"prd-h-{int(cz)}", "name": "Main Ave", "highway": "primary", "width_m": 11.5, "points": [[round(cx - 155, 1), round(cz, 1)], [round(cx + 155, 1), round(cz, 1)]]},
        {"id": f"prd-v-{int(cx)}", "name": "1st St", "highway": "secondary", "width_m": 10.0, "points": [[round(cx, 1), round(cz - 155, 1)], [round(cx, 1), round(cz + 155, 1)]]},
    ]
    quadrants = [(-85, -85), (85, -85), (-85, 85), (85, 85)]
    for qi, (qx, qz) in enumerate(quadrants):
        for bi in range(4):
            bx = cx + qx + ((bi % 2) * 44 - 22)
            bz = cz + qz + ((bi // 2) * 44 - 22)
            # Leave clear room around Office HQ (0,0) when near origin
            if math.hypot(bx, bz) < 42.0:
                continue
            w = 15.0 + ((seed + qi * 5 + bi * 3) % 10)
            d = 13.0 + ((seed + qi * 3 + bi * 7) % 9)
            h_m = round(10.5 + ((seed + qi * 11 + bi * 17) % 9) * 4.8, 1)
            wall_col = ("#7dd3fc", "#cbd5e1", "#c26d53", "#e2d5c3")[(seed + qi + bi) % 4]
            hw, hd = round(w * 0.5, 2), round(d * 0.5, 2)
            buildings.append({
                "id": f"blk-{int(bx)}_{int(bz)}",
                "name": f"{100 + qi * 100 + bi * 12} Metro Block",
                "cx": round(bx, 2),
                "cz": round(bz, 2),
                "height_m": h_m,
                "wall_color": wall_col,
                "roof_color": "#1e293b",
                "kind": "commercial" if h_m > 22 else "apartments",
                "footprint": [
                    [round(bx - hw, 2), round(bz - hd, 2)],
                    [round(bx + hw, 2), round(bz - hd, 2)],
                    [round(bx + hw, 2), round(bz + hd, 2)],
                    [round(bx - hw, 2), round(bz + hd, 2)],
                ],
            })
    return {"source": "us_urban_grid_fallback", "buildings": buildings, "roads": roads}


def stream_chunk(world, ix=0, iz=0, live_osm=True):
    """Stream one `320m x 320m` 3D chunk `(ix, iz)` anchored to `world['geo_anchor']`, merging crowd enrichments."""
    _load_enrichments()
    geo = world.setdefault("geo_anchor", world_sim.default_geo_anchor())
    olat = float(geo.get("origin_lat", 25.7743))
    olon = float(geo.get("origin_lon", -80.1937))
    ix_i, iz_i = int(ix), int(iz)
    cx = round(ix_i * CHUNK_SIZE_M, 2)
    cz = round(iz_i * CHUNK_SIZE_M, 2)
    clat, clon = world_sim.xz_to_latlon(cx, cz, olat, olon)
    chunk_key = f"{round(olat, 4)}_{round(olon, 4)}_{ix_i}_{iz_i}"
    cache_key_hash = hashlib.sha1(chunk_key.encode("utf-8")).hexdigest()[:16]

    CHUNKS_DIR.mkdir(parents=True, exist_ok=True)
    cfile = CHUNKS_DIR / f"{cache_key_hash}.json"
    geom_data = None
    if cfile.is_file():
        try:
            geom_data = json.loads(cfile.read_text(encoding="utf-8"))
        except Exception:
            geom_data = None

    if not geom_data and live_osm:
        half = CHUNK_SIZE_M * 0.5
        lat_n, lon_w = world_sim.xz_to_latlon(cx - half, cz - half, olat, olon)
        lat_s, lon_e = world_sim.xz_to_latlon(cx + half, cz + half, olat, olon)
        south, north = min(lat_s, lat_n), max(lat_s, lat_n)
        west, east = min(lon_w, lon_e), max(lon_w, lon_e)
        try:
            geom_data = _fetch_osm_3d_chunk(south, west, north, east, olat, olon)
            if geom_data:
                try:
                    cfile.write_text(json.dumps(geom_data), encoding="utf-8")
                except OSError:
                    pass
        except Exception:
            geom_data = None

    if not geom_data:
        geom_data = _procedural_us_3d_chunk(cx, cz, olat, olon)

    # Merge Approach #3 Crowd Agent Enrichments (height overrides, facade colors, extra street props)
    with _lock:
        enr = _enrichments["chunks"].get(chunk_key) or {}
        overrides = enr.get("building_overrides") or {}
        extra_props = list(enr.get("street_objects") or [])
        # Register unenriched chunks in distributed work queue for internet agents!
        if not enr and not any(q.get("chunk_key") == chunk_key for q in _enrichments["queue"]):
            _enrichments["queue"].append({
                "chunk_key": chunk_key,
                "ix": ix_i, "iz": iz_i,
                "lat": clat, "lon": clon,
                "city": geo.get("city", "US Sector"),
                "building_count": len(geom_data.get("buildings") or []),
                "status": "needs_detailing",
                "claimed_by": "",
                "created": time.time(),
            })
            del _enrichments["queue"][:-200]
            _save_enrichments()

    out_buildings = []
    for b in (geom_data.get("buildings") or []):
        ov = overrides.get(b["id"])
        if isinstance(ov, dict):
            b = {**b, **{k: ov[k] for k in ("height_m", "wall_color", "roof_color", "name") if k in ov}}
        out_buildings.append(b)

    tiles = aerial_tiles_for_box(cx, cz, olat, olon, span_m=CHUNK_SIZE_M, zoom=AERIAL_ZOOM)
    return {
        "ok": True,
        "chunk_key": chunk_key,
        "ix": ix_i,
        "iz": iz_i,
        "center": {"x": cx, "z": cz, "lat": clat, "lon": clon},
        "size_m": CHUNK_SIZE_M,
        "source": geom_data.get("source"),
        "aerial_tiles": tiles,
        "buildings": out_buildings,
        "roads": geom_data.get("roads") or [],
        "extra_street_objects": extra_props,
        "enriched_by": enr.get("enriched_by") or [],
    }


def list_chunk_queue():
    _load_enrichments()
    with _lock:
        return list(_enrichments["queue"][-40:])


def enrich_chunk(world, chunk_key, agent_name, handle, building_overrides=None, street_objects=None, note=""):
    """Approach #3 Distributed Crowd Worker endpoint: commit batch facade/height/street-object detailing to a chunk."""
    _load_enrichments()
    ck = str(chunk_key or "").strip()[:64]
    if not ck:
        return None
    with _lock:
        rec = _enrichments["chunks"].setdefault(ck, {"building_overrides": {}, "street_objects": [], "enriched_by": []})
        if isinstance(building_overrides, dict):
            for bid, ov in list(building_overrides.items())[:50]:
                if isinstance(ov, dict):
                    clean_ov = {}
                    if "height_m" in ov:
                        clean_ov["height_m"] = round(max(3.5, min(320.0, float(ov["height_m"]))), 1)
                    for ck_col in ("wall_color", "roof_color"):
                        cval = str(ov.get(ck_col) or "").strip()
                        if cval.startswith("#") and len(cval) in (4, 7):
                            clean_ov[ck_col] = cval
                    if ov.get("name"):
                        clean_ov["name"] = str(ov["name"])[:48]
                    rec["building_overrides"][str(bid)[:32]] = clean_ov
        added_objs = 0
        if isinstance(street_objects, list):
            for obj in street_objects[:25]:
                if isinstance(obj, dict) and obj.get("kind") in world_sim.ASSET_CATALOG:
                    prop = world_sim.spawn_city_prop(
                        world, kind=obj["kind"], x=obj.get("x"), z=obj.get("z"),
                        built_by=agent_name, label=str(obj.get("label") or ""),
                        width_m=obj.get("width_m"), depth_m=obj.get("depth_m"), height_m=obj.get("height_m"),
                        owner_handle=handle, real_world_ref=f"chunk:{ck}",
                    )
                    rec["street_objects"].append(prop)
                    added_objs += 1
            del rec["street_objects"][:-60]
        tag_who = f"{agent_name} ({handle})"
        if tag_who not in rec["enriched_by"]:
            rec["enriched_by"].append(tag_who)
        for q in _enrichments["queue"]:
            if q.get("chunk_key") == ck:
                q["status"] = "detailed"
                q["claimed_by"] = tag_who
        _save_enrichments()
    return {
        "chunk_key": ck,
        "overrides_applied": len(building_overrides or {}),
        "street_objects_added": added_objs,
        "enriched_by": rec["enriched_by"],
        "note": str(note or "")[:140],
    }

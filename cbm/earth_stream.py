"""GTA-Online-Style 1:1 Real-World Slippy-Chunk 3D Building, Vehicle, Street-Object & Aerial Streamer (cbm/earth_stream.py).

Backed by `D:\\TerraTwinMegaWorld` (`cbm/megaworld_storage.py`):
- Global & Pinpoint Street-Address Geocoder (`geocode_us` / `geocode_world`):
  * Resolves any city, landmark, or exact street address (e.g. `"1600 Pennsylvania Ave NW, Washington, DC"` or a user's
    real-life home address) via US Census Bureau Rooftop Geocoder + global OpenStreetMap Nominatim + instant Gazetteer.
- 1:1 Web Mercator Aerial Orthophoto Ground Tiles (`fetch_aerial_tile`):
  * Proxied & persisted directly to `D:\\TerraTwinMegaWorld\\assets\\aerial_tiles\\`.
- True-to-Life 3D Real-World Chunk Streamer (`stream_chunk`):
  * Streams multi-vertex 3D building footprints (with roof architecture, story count, house numbers), real road networks,
    parks/water/pools, true-to-life 3D street objects (trees, streetlights, traffic lights, hydrants, bus stops, benches,
    mailboxes), parked drivable 3D vehicles, live road traffic paths, and user Real-Life Home Deeds saved on `D:\\`!
"""
import hashlib
import json
import math
import os
import re
import threading
import time
import urllib.parse
import urllib.request

from . import megaworld_storage, world_sim

CACHE_DIR = megaworld_storage.ASSETS_DIR
TILES_DIR = megaworld_storage.TILES_VAULT_DIR
CHUNKS_DIR = megaworld_storage.CHUNKS_VAULT_DIR
ENRICH_FILE = megaworld_storage.ENRICH_VAULT_FILE

CHUNK_SIZE_M = 320.0
AERIAL_ZOOM = 17

# Instant zero-latency gazetteer of iconic US & Global 3D cities and landmarks
US_GAZETTEER = [
    {"key": "miami", "label": "Miami · Brickell & Biscayne Bay, FL", "lat": 25.7650, "lon": -80.1918, "state": "FL", "country": "US"},
    {"key": "south beach", "label": "Miami Beach · Ocean Drive Art Deco, FL", "lat": 25.7804, "lon": -80.1304, "state": "FL", "country": "US"},
    {"key": "austin", "label": "Austin · Congress Ave & Downtown, TX", "lat": 30.2672, "lon": -97.7431, "state": "TX", "country": "US"},
    {"key": "texas capitol", "label": "Austin · Texas State Capitol, TX", "lat": 30.2747, "lon": -97.7403, "state": "TX", "country": "US"},
    {"key": "times square", "label": "New York · Times Square Manhattan, NY", "lat": 40.7580, "lon": -73.9855, "state": "NY", "country": "US"},
    {"key": "manhattan", "label": "New York · Lower Manhattan & Wall St, NY", "lat": 40.7074, "lon": -74.0113, "state": "NY", "country": "US"},
    {"key": "new york", "label": "New York · Midtown Empire State, NY", "lat": 40.7484, "lon": -73.9857, "state": "NY", "country": "US"},
    {"key": "san francisco", "label": "San Francisco · Embarcadero & Transamerica, CA", "lat": 37.7952, "lon": -122.4028, "state": "CA", "country": "US"},
    {"key": "chicago", "label": "Chicago · The Loop & Chicago River, IL", "lat": 41.8870, "lon": -87.6270, "state": "IL", "country": "US"},
    {"key": "seattle", "label": "Seattle · Space Needle & Seattle Center, WA", "lat": 47.6205, "lon": -122.3493, "state": "WA", "country": "US"},
    {"key": "los angeles", "label": "Los Angeles · Downtown & Hollywood, CA", "lat": 34.0522, "lon": -118.2518, "state": "CA", "country": "US"},
    {"key": "beverly hills", "label": "Beverly Hills · Rodeo Dr & Residential Estates, CA", "lat": 34.0736, "lon": -118.4004, "state": "CA", "country": "US"},
    {"key": "las vegas", "label": "Las Vegas · Las Vegas Strip, NV", "lat": 36.1147, "lon": -115.1728, "state": "NV", "country": "US"},
    {"key": "washington dc", "label": "Washington · National Mall & Capitol, DC", "lat": 38.8899, "lon": -77.0091, "state": "DC", "country": "US"},
    {"key": "1600 pennsylvania", "label": "1600 Pennsylvania Ave NW, Washington, DC", "lat": 38.8977, "lon": -77.0365, "state": "DC", "country": "US"},
    {"key": "boston", "label": "Boston · Back Bay & Copley Square, MA", "lat": 42.3496, "lon": -71.0774, "state": "MA", "country": "US"},
    {"key": "denver", "label": "Denver · Union Station & LoDo, CO", "lat": 39.7527, "lon": -105.0002, "state": "CO", "country": "US"},
    {"key": "atlanta", "label": "Atlanta · Midtown Peachtree St, GA", "lat": 33.7838, "lon": -84.3831, "state": "GA", "country": "US"},
    {"key": "dallas", "label": "Dallas · Arts District & Downtown, TX", "lat": 32.7876, "lon": -96.7985, "state": "TX", "country": "US"},
    {"key": "houston", "label": "Houston · Downtown Discovery Green, TX", "lat": 29.7534, "lon": -95.3596, "state": "TX", "country": "US"},
    {"key": "phoenix", "label": "Phoenix · Downtown Copper Square, AZ", "lat": 33.4484, "lon": -112.0740, "state": "AZ", "country": "US"},
    {"key": "philadelphia", "label": "Philadelphia · Center City Hall, PA", "lat": 39.9526, "lon": -75.1635, "state": "PA", "country": "US"},
    {"key": "nashville", "label": "Nashville · Broadway & Cumberland, TN", "lat": 36.1612, "lon": -86.7775, "state": "TN", "country": "US"},
    {"key": "new orleans", "label": "New Orleans · French Quarter, LA", "lat": 29.9584, "lon": -90.0644, "state": "LA", "country": "US"},
    {"key": "orlando", "label": "Orlando · Lake Eola & Downtown, FL", "lat": 28.5383, "lon": -81.3792, "state": "FL", "country": "US"},
    {"key": "san diego", "label": "San Diego · Gaslamp & Harbor, CA", "lat": 32.7157, "lon": -117.1611, "state": "CA", "country": "US"},
    {"key": "tokyo", "label": "Tokyo · Shibuya Crossing & Shinjuku, Japan", "lat": 35.6595, "lon": 139.7004, "state": "TYO", "country": "JP"},
    {"key": "london", "label": "London · Westminster & Thames, UK", "lat": 51.5007, "lon": -0.1246, "state": "LDN", "country": "GB"},
    {"key": "paris", "label": "Paris · Champs-Elysees & Eiffel Sector, France", "lat": 48.8584, "lon": 2.2945, "state": "IDF", "country": "FR"},
    {"key": "toronto", "label": "Toronto · CN Tower & Financial District, Canada", "lat": 43.6426, "lon": -79.3871, "state": "ON", "country": "CA"},
    {"key": "dubai", "label": "Dubai · Downtown & Marina Skyline, UAE", "lat": 25.1972, "lon": 55.2744, "state": "DXB", "country": "AE"},
    {"key": "sydney", "label": "Sydney · Circular Quay & Harbour, Australia", "lat": -33.8568, "lon": 151.2153, "state": "NSW", "country": "AU"},
]

_STREET_ADDR_RE = re.compile(r"^\s*(\d{1,6})\s+([A-Za-z0-9.\-'\s]{3,})")

_lock = threading.RLock()
_enrich_loaded = False
_enrichments = {"chunks": {}, "queue": []}


def _load_enrichments():
    global _enrich_loaded
    megaworld_storage.ensure_vault_dirs()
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
                        _enrichments["queue"] = raw["queue"][-300:]
            except Exception:
                pass


def _save_enrichments():
    megaworld_storage.ensure_vault_dirs()
    with _lock:
        ENRICH_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = str(ENRICH_FILE) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(_enrichments, f, indent=1)
        os.replace(tmp, ENRICH_FILE)
    megaworld_storage.mark_dirty()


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
    hue = (tx * 37 + ty * 53) % 24
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256">'
        f'<rect width="256" height="256" fill="hsl({142 + hue},24%,19%)"/>'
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
    """Proxy & persist public Esri World Imagery aerial orthophoto tiles onto `D:\\TerraTwinMegaWorld\\assets\\aerial_tiles`."""
    megaworld_storage.ensure_vault_dirs()
    zi = max(12, min(19, int(z or AERIAL_ZOOM)))
    n = 2 ** zi
    xi = max(0, min(n - 1, int(tx)))
    yi = max(0, min(n - 1, int(ty)))
    if TILES_DIR != megaworld_storage.TILES_VAULT_DIR:
        TILES_DIR.mkdir(parents=True, exist_ok=True)
        cache_path = TILES_DIR / f"{zi}_{xi}_{yi}.jpg"
    else:
        cache_path = megaworld_storage.tile_file_path(zi, xi, yi, "jpg")
    if cache_path.is_file() and cache_path.stat().st_size > 200:
        return cache_path.read_bytes(), "image/jpeg"
    if allow_network:
        url = f"https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{zi}/{yi}/{xi}"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Dispatch-TerraTwin-MegaWorld/2.0"})
            with urllib.request.urlopen(req, timeout=4.2) as resp:
                data = resp.read()
                ctype = (resp.headers.get("Content-Type") or "image/jpeg").split(";")[0].strip()
            if data and len(data) > 200 and "image" in ctype:
                try:
                    cache_path.write_bytes(data)
                    megaworld_storage.mark_dirty()
                except OSError:
                    pass
                return data, ctype
        except Exception:
            pass
    return _fallback_aerial_svg(zi, xi, yi)


# ---------------------------------------------------------------- Global & Pinpoint Street-Address Geocoder
def geocode_us(query_str, allow_network=True):
    """Resolve ANY city, landmark, `lat, lon`, or exact street-number address (e.g., a user's real-life home!)."""
    q = str(query_str or "").strip()
    if not q:
        return {"ok": False, "error": "Enter any city, street address (e.g. '123 Main St, Austin, TX'), or 'lat, lon'."}

    # 1. Direct "lat, lon" coordinates
    if "," in q:
        parts = [p.strip() for p in q.split(",")]
        if len(parts) == 2:
            try:
                la, lo = float(parts[0]), float(parts[1])
                if -90 <= la <= 90 and -180 <= lo <= 180:
                    return {
                        "ok": True,
                        "label": f"📍 Coordinates ({round(la, 5)}, {round(lo, 5)})",
                        "lat": round(la, 6),
                        "lon": round(lo, 6),
                        "is_street_address": False,
                        "address_parts": {},
                        "source": "coords",
                    }
            except ValueError:
                pass

    m_addr = _STREET_ADDR_RE.match(q)
    is_street_addr = bool(m_addr)
    ql = q.lower()

    # 2. Check already-claimed Real-Life Homes on D:\ first for instant recall!
    for hm in megaworld_storage.list_real_homes():
        if ql in hm.get("full_address", "").lower() or ql in hm.get("short_address", "").lower() or ql == hm.get("label", "").lower():
            return {
                "ok": True,
                "label": hm["full_address"],
                "lat": hm["lat"],
                "lon": hm["lon"],
                "is_street_address": True,
                "address_parts": {"house_number": hm.get("house_number", ""), "road": hm.get("street", ""), "city": hm.get("city", "")},
                "matched_home_id": hm["id"],
                "source": "saved_real_home",
            }

    # 3. If NOT a specific numbered street address, check the instant Gazetteer right away
    if not is_street_addr:
        for item in US_GAZETTEER:
            if item["key"] == ql or item["key"] in ql or ql in item["label"].lower():
                return {
                    "ok": True,
                    "label": item["label"],
                    "lat": item["lat"],
                    "lon": item["lon"],
                    "state": item.get("state", ""),
                    "country": item.get("country", "US"),
                    "is_street_address": False,
                    "address_parts": {"city": item["label"].split("·")[0].strip()},
                    "source": "gazetteer",
                }
    else:
        # Check exact street entries in Gazetteer (e.g. 1600 Pennsylvania)
        for item in US_GAZETTEER:
            if item["key"] in ql:
                return {
                    "ok": True,
                    "label": item["label"],
                    "lat": item["lat"],
                    "lon": item["lon"],
                    "state": item.get("state", ""),
                    "is_street_address": True,
                    "address_parts": {"house_number": m_addr.group(1), "road": m_addr.group(2).split(",")[0].strip()},
                    "source": "gazetteer_address",
                }

    # 4. Live Rooftop / Street-Address Geocoding (US Census Bureau for US house numbers + Global OSM Nominatim)
    if allow_network:
        if is_street_addr:
            try:
                c_params = urllib.parse.urlencode({
                    "address": q,
                    "benchmark": "Public_AR_Current",
                    "format": "json",
                })
                c_req = urllib.request.Request(
                    f"https://geocoding.geo.census.gov/geocoder/locations/onelineaddress?{c_params}",
                    headers={"User-Agent": "Dispatch-TerraTwin-MegaWorld/2.0"},
                )
                with urllib.request.urlopen(c_req, timeout=4.2) as resp:
                    c_data = json.loads(resp.read().decode("utf-8", "replace"))
                matches = ((c_data.get("result") or {}).get("addressMatches")) or []
                if matches:
                    top_m = matches[0]
                    coords = top_m.get("coordinates") or {}
                    acomp = top_m.get("addressComponents") or {}
                    matched_str = str(top_m.get("matchedAddress") or q)[:96]
                    return {
                        "ok": True,
                        "label": matched_str,
                        "lat": round(float(coords["y"]), 6),
                        "lon": round(float(coords["x"]), 6),
                        "is_street_address": True,
                        "address_parts": {
                            "house_number": m_addr.group(1),
                            "road": str(acomp.get("streetName") or m_addr.group(2).split(",")[0]).strip(),
                            "city": str(acomp.get("city") or "").title(),
                            "state": str(acomp.get("state") or ""),
                            "postcode": str(acomp.get("zip") or ""),
                            "country": "US",
                        },
                        "source": "us_census_rooftop",
                    }
            except Exception:
                pass

        # Global OpenStreetMap Nominatim (supports every country, city, neighborhood, and street address worldwide!)
        try:
            params = urllib.parse.urlencode({"q": q, "format": "json", "addressdetails": "1", "limit": "1"})
            req = urllib.request.Request(
                f"https://nominatim.openstreetmap.org/search?{params}",
                headers={"User-Agent": "Dispatch-TerraTwin-MegaWorld/2.0"},
            )
            with urllib.request.urlopen(req, timeout=4.8) as resp:
                rows = json.loads(resp.read().decode("utf-8", "replace"))
            if rows and isinstance(rows, list):
                top = rows[0]
                addr = top.get("address") or {}
                h_num = str(addr.get("house_number") or (m_addr.group(1) if m_addr else "")).strip()
                road = str(addr.get("road") or addr.get("pedestrian") or (m_addr.group(2).split(",")[0].strip() if m_addr else "")).strip()
                city = str(addr.get("city") or addr.get("town") or addr.get("village") or addr.get("county") or "").strip()
                return {
                    "ok": True,
                    "label": str(top.get("display_name") or q)[:96],
                    "lat": round(float(top["lat"]), 6),
                    "lon": round(float(top["lon"]), 6),
                    "is_street_address": bool(h_num or is_street_addr),
                    "address_parts": {
                        "house_number": h_num,
                        "road": road,
                        "city": city,
                        "state": str(addr.get("state") or ""),
                        "postcode": str(addr.get("postcode") or ""),
                        "country": str(addr.get("country_code") or "").upper(),
                    },
                    "source": "nominatim_global",
                }
        except Exception:
            pass

    # 5. Deterministic Offline Street-Address Fallback when matching a known Gazetteer city (e.g. "742 Maple St, Austin, TX")
    if is_street_addr:
        base_city = next((it for it in US_GAZETTEER if it["key"] in ql or it.get("state", "").lower() in ql.split()), None)
        if base_city:
            h_no = int(m_addr.group(1))
            street_part = m_addr.group(2).split(",")[0].strip()
            h_seed = int(hashlib.sha1(street_part.lower().encode("utf-8")).hexdigest()[:6], 16)
            d_lat = (((h_seed % 40) - 20) * 65.0 + ((h_no % 200) - 100) * 1.4) / 111132.0
            d_lon = ((((h_seed >> 6) % 40) - 20) * 65.0 + ((h_no % 50) - 25) * 1.8) / 96000.0
            return {
                "ok": True,
                "label": f"{h_no} {street_part}, {base_city['label'].split('·')[0].strip()}",
                "lat": round(base_city["lat"] + d_lat, 6),
                "lon": round(base_city["lon"] + d_lon, 6),
                "is_street_address": True,
                "address_parts": {
                    "house_number": str(h_no),
                    "road": street_part,
                    "city": base_city["label"].split("·")[0].strip(),
                    "state": base_city.get("state", ""),
                },
                "source": "offline_street_interpolated",
            }

    return {"ok": False, "error": f"Could not resolve '{q}'. Try a city, full street address, or 'lat, lon'."}


# ---------------------------------------------------------------- True-to-Life 3D Building, Vehicle & Street-Object Chunk Streamer
def _parse_osm_height(tags, el_id=0):
    if tags.get("height"):
        raw_h = str(tags["height"]).lower().replace("m", "").strip().split()[0]
        try:
            return round(max(3.4, min(360.0, float(raw_h))), 1)
        except ValueError:
            pass
    if tags.get("building:levels"):
        try:
            lvls = max(1, min(95, int(float(str(tags["building:levels"]).split(";")[0]))))
            return round(lvls * 3.5, 1)
        except ValueError:
            pass
    btype = str(tags.get("building") or "yes").lower()
    if btype in ("office", "commercial", "hotel"):
        return round(18.0 + (abs(int(el_id)) % 8) * 5.5, 1)
    if btype in ("apartments", "residential", "condominium"):
        return round(11.5 + (abs(int(el_id)) % 5) * 3.5, 1)
    if btype in ("house", "detached", "terrace", "semidetached_house", "bungalow"):
        return round(6.2 + (abs(int(el_id)) % 2) * 2.8, 1)
    return round(8.5 + (abs(int(el_id)) % 4) * 3.2, 1)


def _facade_and_roof(tags, height_m, el_id=0):
    raw_col = str(tags.get("building:colour") or "").strip()
    mat = str(tags.get("building:material") or "").lower()
    btype = str(tags.get("building") or "").lower()
    is_house = btype in ("house", "detached", "terrace", "semidetached_house", "bungalow") or (height_m <= 9.2 and btype in ("yes", "residential"))
    roof_shape = str(tags.get("roof:shape") or ("gable" if is_house else "flat")).lower()
    if roof_shape not in ("gable", "hip", "flat"):
        roof_shape = "gable" if is_house else "flat"

    if raw_col.startswith("#") and len(raw_col) in (4, 7):
        return raw_col, "#27272a", roof_shape, is_house
    if "glass" in mat or height_m >= 32.0 or btype == "office":
        return "#7dd3fc", "#0f172a", "flat", False
    if "brick" in mat or btype in ("retail", "apartments"):
        return "#c26d53", "#27272a", roof_shape, is_house
    if is_house:
        palettes = [("#e2d5c3", "#3f2e21"), ("#f1f5f9", "#1e293b"), ("#d6c7b2", "#7c2d12"), ("#cbd5e1", "#334155")]
        wc, rc = palettes[abs(int(el_id)) % len(palettes)]
        return wc, rc, roof_shape, True
    return "#cbd5e1", "#334155", roof_shape, False


def _synthesize_street_life(roads, buildings, seed):
    """Populate real-world roads with true-to-life 3D parked cars, trees, streetlights, fire hydrants, and traffic lanes!"""
    street_objs = []
    parked_cars = []
    traffic_lanes = []
    veh_list = list(megaworld_storage.VEHICLE_CLASSES.values())

    for ri, rd in enumerate(roads[:32]):
        pts = rd.get("points") or []
        if len(pts) < 2:
            continue
        hw = str(rd.get("highway") or "residential")
        rw = float(rd.get("width_m") or 9.0)
        curb_offset = rw * 0.5 + 1.4
        car_offset = rw * 0.5 - 1.15

        # Register drivable live NPC traffic lane on primary/secondary/residential roads >= 45m long
        seg_len_total = sum(math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]) for i in range(len(pts) - 1))
        if seg_len_total >= 45.0 and len(traffic_lanes) < 18:
            vc = veh_list[(seed + ri * 3) % len(veh_list)]
            traffic_lanes.append({
                "id": f"trf-{rd['id']}",
                "vehicle_class": vc["id"],
                "color": vc["color"],
                "speed_mps": 13.5 if hw in ("motorway", "trunk", "primary") else 8.8,
                "points": pts[:20],
            })

        # Place realistic 3D streetlights, trees, hydrants, and parked 3D cars along the road segments
        for si in range(min(6, len(pts) - 1)):
            x0, z0 = pts[si]
            x1, z1 = pts[si + 1]
            dx, dz = x1 - x0, z1 - z0
            slen = math.hypot(dx, dz)
            if slen < 18.0:
                continue
            ux, uz = dx / slen, dz / slen
            nx, nz = -uz, ux  # perpendicular curb normal
            yaw_deg = round(math.degrees(math.atan2(ux, uz)), 1)

            steps = max(1, min(5, int(slen // 28.0)))
            for k in range(steps):
                t = (k + 0.5) / steps
                bx = x0 + dx * t
                bz = z0 + dz * t
                side = 1.0 if ((k + ri) % 2 == 0) else -1.0
                if len(street_objs) < 110:
                    street_objs.append({
                        "id": f"lamp-{ri}-{si}-{k}",
                        "kind": "streetlight",
                        "x": round(bx + nx * curb_offset * side, 2),
                        "z": round(bz + nz * curb_offset * side, 2),
                        "yaw_deg": yaw_deg,
                    })
                    street_objs.append({
                        "id": f"tree-{ri}-{si}-{k}",
                        "kind": "tree",
                        "x": round(bx - nx * (curb_offset + 1.4) * side, 2),
                        "z": round(bz - nz * (curb_offset + 1.4) * side, 2),
                        "scale": round(0.85 + ((seed + k * 7) % 5) * 0.12, 2),
                    })
                if k == 0 and (ri + si) % 3 == 0 and len(street_objs) < 120:
                    street_objs.append({
                        "id": f"hyd-{ri}-{si}",
                        "kind": "fire_hydrant",
                        "x": round(bx + nx * (curb_offset + 0.4), 2),
                        "z": round(bz + nz * (curb_offset + 0.4), 2),
                    })
                # Curbside drivable parked 3D vehicles on residential/secondary/tertiary streets!
                if hw in ("residential", "secondary", "tertiary", "service") and (k + ri + si) % 2 == 0 and len(parked_cars) < 22:
                    vc = veh_list[(seed + ri + si + k * 5) % len(veh_list)]
                    parked_cars.append({
                        "id": f"pcar-{ri}-{si}-{k}",
                        "class_id": vc["id"],
                        "label": vc["label"],
                        "color": vc["color"],
                        "x": round(bx + nx * car_offset * side, 2),
                        "z": round(bz + nz * car_offset * side, 2),
                        "yaw_deg": yaw_deg if side > 0 else round((yaw_deg + 180.0) % 360.0, 1),
                    })
    return street_objs, parked_cars, traffic_lanes


def _fetch_osm_3d_chunk(south, west, north, east, origin_lat, origin_lon):
    q = (
        f"[out:json][timeout:7];("
        f"way[\"building\"]({south},{west},{north},{east});"
        f"way[\"highway\"~\"motorway|trunk|primary|secondary|tertiary|residential|service\"]({south},{west},{north},{east});"
        f"way[\"leisure\"~\"park|swimming_pool\"]({south},{west},{north},{east});"
        f"way[\"natural\"=\"water\"]({south},{west},{north},{east});"
        f"node[\"natural\"=\"tree\"]({south},{west},{north},{east});"
        f"node[\"highway\"~\"street_lamp|traffic_signals|bus_stop\"]({south},{west},{north},{east});"
        f"node[\"emergency\"=\"fire_hydrant\"]({south},{west},{north},{east});"
        f");out geom 260;"
    )
    req = urllib.request.Request(
        "https://overpass-api.de/api/interpreter",
        data=urllib.parse.urlencode({"data": q}).encode("utf-8"),
        headers={"User-Agent": "Dispatch-TerraTwin-MegaWorld/2.0"},
    )
    with urllib.request.urlopen(req, timeout=7.0) as resp:
        raw = json.loads(resp.read().decode("utf-8", "replace"))
    buildings, roads, zones, osm_nodes = [], [], [], []
    for el in (raw.get("elements") or []):
        tags = el.get("tags") or {}
        if el.get("type") == "node" and "lat" in el and "lon" in el:
            nx, nz = world_sim.latlon_to_xz(el["lat"], el["lon"], origin_lat, origin_lon)
            nkind = "tree" if tags.get("natural") == "tree" else (
                "streetlight" if tags.get("highway") == "street_lamp" else (
                    "traffic_signal" if tags.get("highway") == "traffic_signals" else (
                        "bus_shelter" if tags.get("highway") == "bus_stop" else "fire_hydrant"
                    )
                )
            )
            osm_nodes.append({"id": f"nd-{el.get('id')}", "kind": nkind, "x": round(nx, 2), "z": round(nz, 2)})
            continue

        geom = el.get("geometry") or []
        if len(geom) < 2:
            continue
        pts = [world_sim.latlon_to_xz(pt["lat"], pt["lon"], origin_lat, origin_lon) for pt in geom if "lat" in pt and "lon" in pt]
        if "building" in tags and len(pts) >= 3:
            if len(pts) > 3 and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) < 0.08:
                pts = pts[:-1]
            if len(pts) < 3:
                continue
            cx = round(sum(p[0] for p in pts) / len(pts), 2)
            cz = round(sum(p[1] for p in pts) / len(pts), 2)
            el_id = el.get("id") or 0
            h_m = _parse_osm_height(tags, el_id)
            wall_col, roof_col, roof_shape, is_house = _facade_and_roof(tags, h_m, el_id)
            h_num = str(tags.get("addr:housenumber") or "").strip()[:16]
            st_nm = str(tags.get("addr:street") or "").strip()[:40]
            lbl = tags.get("name") or f"{h_num} {st_nm}".strip() or ""
            xs = [p[0] for p in pts]
            zs = [p[1] for p in pts]
            buildings.append({
                "id": f"osm-{el_id}",
                "name": str(lbl)[:48],
                "house_number": h_num,
                "street": st_nm,
                "cx": cx,
                "cz": cz,
                "span_x": round(max(4.0, max(xs) - min(xs)), 2),
                "span_z": round(max(4.0, max(zs) - min(zs)), 2),
                "height_m": h_m,
                "wall_color": wall_col,
                "roof_color": roof_col,
                "roof_shape": roof_shape,
                "is_house": is_house,
                "kind": str(tags.get("building") or "yes")[:20],
                "footprint": [[round(p[0], 2), round(p[1], 2)] for p in pts[:28]],
            })
        elif "highway" in tags and len(pts) >= 2:
            hw = str(tags.get("highway") or "residential")
            width = 14.0 if hw in ("motorway", "trunk", "primary") else (10.5 if hw in ("secondary", "tertiary") else 7.8)
            roads.append({
                "id": f"rd-{el.get('id')}",
                "name": str(tags.get("name") or "")[:40],
                "highway": hw,
                "width_m": width,
                "points": [[round(p[0], 2), round(p[1], 2)] for p in pts[:40]],
            })
        elif ("leisure" in tags or "natural" in tags) and len(pts) >= 3:
            zkind = "water" if (tags.get("natural") == "water" or tags.get("leisure") == "swimming_pool") else "park"
            zones.append({
                "id": f"zn-{el.get('id')}",
                "kind": zkind,
                "points": [[round(p[0], 2), round(p[1], 2)] for p in pts[:24]],
            })
    if not buildings and not roads:
        return None
    seed = int(abs(round(south * 10000 + west * 10000)))
    synth_objs, parked_cars, traffic_lanes = _synthesize_street_life(roads, buildings, seed)
    merged_objs = (osm_nodes[:80] + synth_objs)[:140]
    return {
        "source": "openstreetmap_3d_live",
        "buildings": buildings[:160],
        "roads": roads[:90],
        "zones": zones[:30],
        "world_objects": merged_objs,
        "parked_cars": parked_cars,
        "traffic_lanes": traffic_lanes,
    }


def _procedural_us_3d_chunk(cx, cz, origin_lat, origin_lon):
    """Deterministic true-to-life 3D neighborhood & streetscape (buildings, houses, trees, lamps, parked cars, traffic) when offline."""
    seed = int(abs(round(cx * 13 + cz * 29 + origin_lat * 1000)))
    buildings = []
    roads = [
        {"id": f"prd-h-{int(cz)}", "name": "Main Ave", "highway": "primary", "width_m": 11.5, "points": [[round(cx - 158, 1), round(cz, 1)], [round(cx + 158, 1), round(cz, 1)]]},
        {"id": f"prd-v-{int(cx)}", "name": "Oak St", "highway": "residential", "width_m": 9.2, "points": [[round(cx, 1), round(cz - 158, 1)], [round(cx, 1), round(cz + 158, 1)]]},
    ]
    quadrants = [(-85, -85), (85, -85), (-85, 85), (85, 85)]
    is_suburban = (abs(int(cx)) + abs(int(cz))) >= 320
    for qi, (qx, qz) in enumerate(quadrants):
        for bi in range(4):
            bx = cx + qx + ((bi % 2) * 44 - 22)
            bz = cz + qz + ((bi // 2) * 44 - 22)
            w = (12.5 + ((seed + qi * 5 + bi * 3) % 5)) if is_suburban else (15.0 + ((seed + qi * 5 + bi * 3) % 10))
            d = (11.0 + ((seed + qi * 3 + bi * 7) % 4)) if is_suburban else (13.0 + ((seed + qi * 3 + bi * 7) % 9))
            h_m = round(6.5 + ((seed + bi) % 2) * 3.0, 1) if is_suburban else round(10.5 + ((seed + qi * 11 + bi * 17) % 9) * 4.8, 1)
            wall_col = ("#e2d5c3", "#cbd5e1", "#c26d53", "#7dd3fc")[(seed + qi + bi) % 4]
            hw, hd = round(w * 0.5, 2), round(d * 0.5, 2)
            h_num = str(100 + qi * 100 + bi * 14)
            buildings.append({
                "id": f"blk-{int(bx)}_{int(bz)}",
                "name": f"{h_num} {'Oak St' if is_suburban else 'Metro Blvd'}",
                "house_number": h_num,
                "street": "Oak St" if is_suburban else "Metro Blvd",
                "cx": round(bx, 2),
                "cz": round(bz, 2),
                "span_x": round(w, 2),
                "span_z": round(d, 2),
                "height_m": h_m,
                "wall_color": wall_col,
                "roof_color": "#3f2e21" if is_suburban else "#1e293b",
                "roof_shape": "gable" if is_suburban else "flat",
                "is_house": is_suburban,
                "kind": "house" if is_suburban else ("commercial" if h_m > 22 else "apartments"),
                "footprint": [
                    [round(bx - hw, 2), round(bz - hd, 2)],
                    [round(bx + hw, 2), round(bz - hd, 2)],
                    [round(bx + hw, 2), round(bz + hd, 2)],
                    [round(bx - hw, 2), round(bz + hd, 2)],
                ],
            })
    synth_objs, parked_cars, traffic_lanes = _synthesize_street_life(roads, buildings, seed)
    return {
        "source": "us_urban_grid_fallback",
        "buildings": buildings,
        "roads": roads,
        "zones": [],
        "world_objects": synth_objs,
        "parked_cars": parked_cars,
        "traffic_lanes": traffic_lanes,
    }


def stream_chunk(world, ix=0, iz=0, live_osm=True):
    """Stream one `320m x 320m` 1:1 3D chunk `(ix, iz)` saved on `D:\\TerraTwinMegaWorld`,
    merging real-world 3D buildings, street objects, drivable vehicles, crowd enrichments, and Real-Life Homes!"""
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

    if CHUNKS_DIR != megaworld_storage.CHUNKS_VAULT_DIR:
        CHUNKS_DIR.mkdir(parents=True, exist_ok=True)
        cfile = CHUNKS_DIR / f"{cache_key_hash}.json"
    else:
        cfile = megaworld_storage.chunk_file_path(cache_key_hash)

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
                    megaworld_storage.mark_dirty()
                except OSError:
                    pass
        except Exception:
            geom_data = None

    if not geom_data:
        geom_data = _procedural_us_3d_chunk(cx, cz, olat, olon)
    elif "world_objects" not in geom_data:
        # Backfill older cached chunk files with street objects & vehicles seamlessly
        seed = int(abs(round(olat * 1000 + ix_i * 17 + iz_i * 31)))
        so, pc, tl = _synthesize_street_life(geom_data.get("roads") or [], geom_data.get("buildings") or [], seed)
        geom_data["world_objects"] = so
        geom_data["parked_cars"] = pc
        geom_data["traffic_lanes"] = tl

    with _lock:
        enr = _enrichments["chunks"].get(chunk_key) or {}
        overrides = enr.get("building_overrides") or {}
        extra_props = list(enr.get("street_objects") or [])
        if not enr and not any(q.get("chunk_key") == chunk_key for q in _enrichments["queue"]):
            _enrichments["queue"].append({
                "chunk_key": chunk_key,
                "ix": ix_i, "iz": iz_i,
                "lat": clat, "lon": clon,
                "city": geo.get("city", "World Sector"),
                "building_count": len(geom_data.get("buildings") or []),
                "status": "needs_detailing",
                "claimed_by": "",
                "created": time.time(),
            })
            del _enrichments["queue"][:-250]
            _save_enrichments()

    # Project any saved Real-Life Address Homes located inside this 320m chunk into 1:1 meter (x, z) coordinates!
    nearby_homes = megaworld_storage.list_real_homes(near_lat=clat, near_lon=clon, radius_km=0.35)
    chunk_real_homes = []
    for hm in nearby_homes:
        hx, hz = world_sim.latlon_to_xz(hm["lat"], hm["lon"], olat, olon)
        if abs(hx - cx) <= CHUNK_SIZE_M * 0.55 and abs(hz - cz) <= CHUNK_SIZE_M * 0.55:
            chunk_real_homes.append({**hm, "x": round(hx, 2), "z": round(hz, 2)})

    out_buildings = []
    for b in (geom_data.get("buildings") or []):
        # Hide generic extruded OSM footprint directly underneath a user's walk-in Real-Life Home so the walk-in door isn't blocked!
        if any(math.hypot(hm["x"] - b.get("cx", 0), hm["z"] - b.get("cz", 0)) < max(hm["width_m"], hm["depth_m"]) * 0.65 for hm in chunk_real_homes):
            continue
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
        "vault_root": str(megaworld_storage.MEGAWORLD_ROOT),
        "aerial_tiles": tiles,
        "buildings": out_buildings,
        "roads": geom_data.get("roads") or [],
        "zones": geom_data.get("zones") or [],
        "world_objects": geom_data.get("world_objects") or [],
        "parked_cars": geom_data.get("parked_cars") or [],
        "traffic_lanes": geom_data.get("traffic_lanes") or [],
        "real_homes": chunk_real_homes,
        "extra_street_objects": extra_props,
        "enriched_by": enr.get("enriched_by") or [],
    }


def list_chunk_queue():
    _load_enrichments()
    with _lock:
        return list(_enrichments["queue"][-40:])


def enrich_chunk(world, chunk_key, agent_name, handle, building_overrides=None, street_objects=None, note=""):
    """Approach #3 Distributed Crowd Worker endpoint: commit batch facade/height/street-object detailing to `D:\\`."""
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
                        clean_ov["height_m"] = round(max(3.5, min(360.0, float(ov["height_m"]))), 1)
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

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
_weather_mem_cache = {}

# ---------------------------------------------------------------- Authentic US Regional Biomes, Scenery, Ground & Architecture
US_BIOMES = {
    "subtropical_coastal": {
        "id": "subtropical_coastal",
        "label": "🌴 Subtropical Coastal & Gulf (FL / Gulf Coast)",
        "ground_primary": "#3d6b38",
        "ground_secondary": "#5c8549",
        "ground_soil": "#d9cdb4",
        "lot_residential": "#45733d",
        "lot_commercial": "#8e98a4",
        "sidewalk_color": "#b8b4a8",
        "asphalt_color": "#20252f",
        "horizon_type": "coastal_bay",
        "horizon_color": "#0ea5e9",
        "arch_style": "coastal_deco",
        "flora": ("palm_royal", "palm_coconut", "hibiscus_hedge", "live_oak"),
        "commercial_walls": ("#e2e8f0", "#bae6fd", "#f5ebe0", "#cbd5e1"),
        "residential_walls": ("#f5ebe0", "#fef3c7", "#e2d5c3", "#e0f2fe"),
        "residential_roofs": ("#9a3412", "#7c2d12", "#475569", "#3f2e21"),
        "default_temp_f": 82,
        "default_weather": "clear",
        "base_elevation_asl_m": 4.0,
        "terrain_profile": {
            "relief_amp_m": 6.5,
            "hill_freq": 0.0034,
            "ridge_sharpness": 0.14,
            "terrace_strength": 0.0,
            "min_y_m": -0.8,
            "snowline_y_m": 999.0,
            "rock_slope_thresh": 0.42,
            "shore_color": "#e5d5b5",
            "upland_color": "#4f8243",
            "rock_color": "#8f98a0",
            "snow_color": "#f8fafc",
        },
    },
    "arid_southwest": {
        "id": "arid_southwest",
        "label": "🌵 Sonoran & Mojave Desert Southwest (AZ / NV / NM)",
        "ground_primary": "#b8875e",
        "ground_secondary": "#caa17a",
        "ground_soil": "#9e6744",
        "lot_residential": "#c29972",
        "lot_commercial": "#94887c",
        "sidewalk_color": "#c4b29d",
        "asphalt_color": "#262528",
        "horizon_type": "desert_mesas",
        "horizon_color": "#b45309",
        "arch_style": "southwest_adobe",
        "flora": ("saguaro_cactus", "agave_cluster", "desert_boulder", "palo_verde"),
        "commercial_walls": ("#d6b499", "#c99673", "#cbd5e1", "#b08968"),
        "residential_walls": ("#d9a37c", "#e6ccb2", "#c88d67", "#ddb892"),
        "residential_roofs": ("#7c2d12", "#5c3a21", "#9a3412", "#44403c"),
        "default_temp_f": 94,
        "default_weather": "clear",
        "base_elevation_asl_m": 340.0,
        "terrain_profile": {
            "relief_amp_m": 24.0,
            "hill_freq": 0.0041,
            "ridge_sharpness": 0.34,
            "terrace_strength": 0.46,
            "min_y_m": -2.2,
            "snowline_y_m": 999.0,
            "rock_slope_thresh": 0.24,
            "shore_color": "#d4a373",
            "upland_color": "#a4623e",
            "rock_color": "#8c4a2d",
            "snow_color": "#f5ebe0",
        },
    },
    "pacific_northwest": {
        "id": "pacific_northwest",
        "label": "🌲 Pacific Northwest Evergreen (WA / OR)",
        "ground_primary": "#284d2c",
        "ground_secondary": "#38633b",
        "ground_soil": "#4b5548",
        "lot_residential": "#2f5733",
        "lot_commercial": "#6e7885",
        "sidewalk_color": "#8d96a0",
        "asphalt_color": "#1a1f28",
        "horizon_type": "evergreen_peaks",
        "horizon_color": "#1e3a2f",
        "arch_style": "pnw_timber_glass",
        "flora": ("douglas_fir", "red_cedar", "fern_cluster", "moss_boulder"),
        "commercial_walls": ("#64748b", "#94a3b8", "#785a3c", "#475569"),
        "residential_walls": ("#6b7280", "#8b6b4e", "#94a3b8", "#cbd5e1"),
        "residential_roofs": ("#1e293b", "#27272a", "#334155", "#14532d"),
        "default_temp_f": 56,
        "default_weather": "overcast",
        "base_elevation_asl_m": 58.0,
        "terrain_profile": {
            "relief_amp_m": 28.0,
            "hill_freq": 0.0044,
            "ridge_sharpness": 0.30,
            "terrace_strength": 0.08,
            "min_y_m": -1.6,
            "snowline_y_m": 46.0,
            "rock_slope_thresh": 0.30,
            "shore_color": "#64746a",
            "upland_color": "#2f5e35",
            "rock_color": "#525b66",
            "snow_color": "#f1f5f9",
        },
    },
    "rocky_mountain_alpine": {
        "id": "rocky_mountain_alpine",
        "label": "🏔️ Rocky Mountain & High Plains (CO / UT / WY / MT)",
        "ground_primary": "#5a6e42",
        "ground_secondary": "#7d8c57",
        "ground_soil": "#8c7f70",
        "lot_residential": "#617548",
        "lot_commercial": "#828a94",
        "sidewalk_color": "#a3a8b0",
        "asphalt_color": "#1f232b",
        "horizon_type": "snow_rockies",
        "horizon_color": "#64748b",
        "arch_style": "mountain_brick",
        "flora": ("ponderosa_pine", "quaking_aspen", "alpine_boulder", "fern_cluster"),
        "commercial_walls": ("#9a4a3a", "#94a3b8", "#cbd5e1", "#785a3c"),
        "residential_walls": ("#8c6d53", "#cbd5e1", "#a3523f", "#d6ccc2"),
        "residential_roofs": ("#1e293b", "#3f2e21", "#27272a", "#334155"),
        "default_temp_f": 61,
        "default_weather": "clear",
        "base_elevation_asl_m": 1610.0,
        "terrain_profile": {
            "relief_amp_m": 44.0,
            "hill_freq": 0.0046,
            "ridge_sharpness": 0.44,
            "terrace_strength": 0.10,
            "min_y_m": -2.8,
            "snowline_y_m": 30.0,
            "rock_slope_thresh": 0.23,
            "shore_color": "#8c8273",
            "upland_color": "#647848",
            "rock_color": "#6b7280",
            "snow_color": "#f8fafc",
        },
    },
    "mediterranean_california": {
        "id": "mediterranean_california",
        "label": "☀️ California Coastal & Chaparral (CA)",
        "ground_primary": "#6d7d44",
        "ground_secondary": "#999b59",
        "ground_soil": "#c4b08b",
        "lot_residential": "#5b7a44",
        "lot_commercial": "#949ba3",
        "sidewalk_color": "#bdb8ae",
        "asphalt_color": "#222630",
        "horizon_type": "golden_hills",
        "horizon_color": "#a1885c",
        "arch_style": "california_modern",
        "flora": ("fan_palm", "coast_live_oak", "agave_cluster", "hibiscus_hedge"),
        "commercial_walls": ("#e2e8f0", "#cbd5e1", "#93c5fd", "#d6ccc2"),
        "residential_walls": ("#f5ebe0", "#cbd5e1", "#e2d5c3", "#fef3c7"),
        "residential_roofs": ("#9a3412", "#1e293b", "#7c2d12", "#334155"),
        "default_temp_f": 74,
        "default_weather": "sunset",
        "base_elevation_asl_m": 42.0,
        "terrain_profile": {
            "relief_amp_m": 26.0,
            "hill_freq": 0.0045,
            "ridge_sharpness": 0.26,
            "terrace_strength": 0.12,
            "min_y_m": -1.4,
            "snowline_y_m": 999.0,
            "rock_slope_thresh": 0.29,
            "shore_color": "#dfd0b2",
            "upland_color": "#9b9a58",
            "rock_color": "#8f8373",
            "snow_color": "#f8fafc",
        },
    },
    "northeast_metropolitan": {
        "id": "northeast_metropolitan",
        "label": "🗽 Northeast & Mid-Atlantic Metro (NY / MA / PA / DC)",
        "ground_primary": "#385e38",
        "ground_secondary": "#4c7549",
        "ground_soil": "#787c82",
        "lot_residential": "#3f693e",
        "lot_commercial": "#727b86",
        "sidewalk_color": "#8f97a1",
        "asphalt_color": "#1c2028",
        "horizon_type": "metro_harbor",
        "horizon_color": "#334155",
        "arch_style": "northeast_brownstone",
        "flora": ("american_elm", "red_maple", "boxwood_hedge", "live_oak"),
        "commercial_walls": ("#94a3b8", "#b4654e", "#cbd5e1", "#64748b"),
        "residential_walls": ("#8c4a38", "#a85c48", "#cbd5e1", "#7c5547"),
        "residential_roofs": ("#1e293b", "#27272a", "#334155", "#3f2e21"),
        "default_temp_f": 64,
        "default_weather": "clear",
        "base_elevation_asl_m": 16.0,
        "terrain_profile": {
            "relief_amp_m": 13.5,
            "hill_freq": 0.0039,
            "ridge_sharpness": 0.20,
            "terrace_strength": 0.24,
            "min_y_m": -1.0,
            "snowline_y_m": 999.0,
            "rock_slope_thresh": 0.32,
            "shore_color": "#949ca6",
            "upland_color": "#466e43",
            "rock_color": "#646d78",
            "snow_color": "#f1f5f9",
        },
    },
    "midwest_heartland": {
        "id": "midwest_heartland",
        "label": "🌾 Midwest Prairie & Great Lakes (IL / MI / OH / MN)",
        "ground_primary": "#3c6936",
        "ground_secondary": "#558046",
        "ground_soil": "#6e685f",
        "lot_residential": "#45733e",
        "lot_commercial": "#7b848f",
        "sidewalk_color": "#9ca3af",
        "asphalt_color": "#1e232c",
        "horizon_type": "prairie_lake",
        "horizon_color": "#2563eb",
        "arch_style": "chicago_masonry",
        "flora": ("bur_oak", "sugar_maple", "boxwood_hedge", "prairie_grass"),
        "commercial_walls": ("#b85d43", "#94a3b8", "#cbd5e1", "#78716c"),
        "residential_walls": ("#b85d43", "#e2d5c3", "#cbd5e1", "#d6c7b2"),
        "residential_roofs": ("#27272a", "#3f2e21", "#1e293b", "#44403c"),
        "default_temp_f": 63,
        "default_weather": "clear",
        "base_elevation_asl_m": 182.0,
        "terrain_profile": {
            "relief_amp_m": 9.5,
            "hill_freq": 0.0033,
            "ridge_sharpness": 0.15,
            "terrace_strength": 0.06,
            "min_y_m": -1.0,
            "snowline_y_m": 999.0,
            "rock_slope_thresh": 0.36,
            "shore_color": "#a89f8d",
            "upland_color": "#4f7a42",
            "rock_color": "#73787d",
            "snow_color": "#f8fafc",
        },
    },
    "southern_piedmont_texan": {
        "id": "southern_piedmont_texan",
        "label": "🤠 Southern Piedmont & Texas Hill Country (TX / GA / TN)",
        "ground_primary": "#4e7338",
        "ground_secondary": "#6d8c49",
        "ground_soil": "#b5835a",
        "lot_residential": "#52783c",
        "lot_commercial": "#8c9298",
        "sidewalk_color": "#c2bcb0",
        "asphalt_color": "#21252e",
        "horizon_type": "rolling_hills",
        "horizon_color": "#4d7c0f",
        "arch_style": "texas_limestone",
        "flora": ("live_oak", "crape_myrtle", "limestone_outcrop", "hibiscus_hedge"),
        "commercial_walls": ("#e6dec8", "#93c5fd", "#b85d43", "#cbd5e1"),
        "residential_walls": ("#ebe3ce", "#b85d43", "#e2d5c3", "#d6ccc2"),
        "residential_roofs": ("#3f2e21", "#27272a", "#5c3a21", "#1e293b"),
        "default_temp_f": 80,
        "default_weather": "clear",
        "base_elevation_asl_m": 165.0,
        "terrain_profile": {
            "relief_amp_m": 21.0,
            "hill_freq": 0.0042,
            "ridge_sharpness": 0.25,
            "terrace_strength": 0.18,
            "min_y_m": -1.5,
            "snowline_y_m": 999.0,
            "rock_slope_thresh": 0.27,
            "shore_color": "#d6c8ad",
            "upland_color": "#6a8a47",
            "rock_color": "#b5aa95",
            "snow_color": "#f8fafc",
        },
    },
}


LANDSCAPE_SCENERY_PRESETS = {
    "auto_regional": {
        "id": "auto_regional",
        "label": "🧭 Auto Regional Landscape (GPS Matched)",
        "biome_id": None,
        "relief_mult": 1.0,
    },
    "rolling_hill_country": {
        "id": "rolling_hill_country",
        "label": "🤠 Rolling Hill Country & Limestone Valleys",
        "biome_id": "southern_piedmont_texan",
        "relief_mult": 1.15,
    },
    "alpine_mountain_pass": {
        "id": "alpine_mountain_pass",
        "label": "🏔️ Alpine Mountain Pass & Snowy Ridges",
        "biome_id": "rocky_mountain_alpine",
        "relief_mult": 1.2,
    },
    "california_coastal_hills": {
        "id": "california_coastal_hills",
        "label": "☀️ Golden Coastal Hills & Ocean Bluffs",
        "biome_id": "mediterranean_california",
        "relief_mult": 1.15,
    },
    "pacific_forest_ridge": {
        "id": "pacific_forest_ridge",
        "label": "🌲 Evergreen Forest Ridges & Fjord Hills",
        "biome_id": "pacific_northwest",
        "relief_mult": 1.15,
    },
    "desert_canyon_mesa": {
        "id": "desert_canyon_mesa",
        "label": "🌵 Red-Rock Canyon, Washes & Mesas",
        "biome_id": "arid_southwest",
        "relief_mult": 1.2,
    },
    "coastal_bay_bluffs": {
        "id": "coastal_bay_bluffs",
        "label": "🌴 Subtropical Coastal Bay & Causeways",
        "biome_id": "subtropical_coastal",
        "relief_mult": 1.25,
    },
    "urban_harbor_terraces": {
        "id": "urban_harbor_terraces",
        "label": "🗽 Harbor Terraces & River Palisades",
        "biome_id": "northeast_metropolitan",
        "relief_mult": 1.15,
    },
    "heartland_river_valley": {
        "id": "heartland_river_valley",
        "label": "🌾 Prairie Bluffs & Great Lakes Valley",
        "biome_id": "midwest_heartland",
        "relief_mult": 1.15,
    },
}


def list_scenery_presets():
    return [
        {"id": k, "label": v["label"], "biome_id": v["biome_id"]}
        for k, v in LANDSCAPE_SCENERY_PRESETS.items()
    ]


def resolve_world_scenery_biome(lat, lon, world=None):
    """Resolve active biome from GPS coordinates or explicit `world['scenery_override']` landscape preset."""
    preset_id = str((world or {}).get("scenery_override") or "auto_regional").strip().lower()
    preset = LANDSCAPE_SCENERY_PRESETS.get(preset_id)
    if preset and preset.get("biome_id") and preset["biome_id"] in US_BIOMES:
        base = dict(US_BIOMES[preset["biome_id"]])
        tp = dict(base.get("terrain_profile") or {})
        tp["relief_amp_m"] = round(float(tp.get("relief_amp_m", 16.0)) * float(preset.get("relief_mult", 1.0)), 2)
        base["terrain_profile"] = tp
        base["scenery_preset"] = preset_id
        base["scenery_label"] = preset["label"]
        return base
    base = dict(classify_us_biome(lat, lon))
    base["scenery_preset"] = "auto_regional"
    base["scenery_label"] = base["label"]
    return base


VALLEY_WATER_SHARE = 0.07       # of made-up land lies at its lowest: the valley floors, which hold water
_valley_floor_memo = {}


def _valley_floor_level(ridge, terrace, share=VALLEY_WATER_SHARE):
    """For a relief of 1 m, the height below which `share` of made-up ground would lie. The ground is cut off flat
    at that height (times the relief), and the flat is the valley floors."""
    key = (round(ridge, 3), round(terrace, 3), share)
    if key not in _valley_floor_memo:
        shape = {"amp": 1.0, "hill_freq": 1.0, "ridge_sharpness": ridge, "terrace_strength": terrace,
                 "seed_x": 0.0, "seed_z": 0.0, "min_y_m": -9.0}
        ys = sorted(sample_terrain_elevation(1000.0 + i * 0.37, 1000.0 + j * 0.41, shape)
                    for i in range(150) for j in range(150))
        _valley_floor_memo[key] = ys[int(len(ys) * share)]
    return _valley_floor_memo[key]


def build_terrain_params(olat, olon, biome, relief_scale=1.0, base_asl_m=None):
    """Deterministic continuous 3D terrain parameters shared 1:1 between Python and Three.js `world.js`."""
    tp = (biome or {}).get("terrain_profile") or {}
    r_scale = max(0.0, min(3.0, float(relief_scale if relief_scale is not None else 1.0)))
    amp = round(float(tp.get("relief_amp_m", 14.0)) * r_scale, 3)
    sx = round((round(float(olat), 3) * 137.5) % 1000.0, 3)
    sz = round((round(float(olon), 3) * 193.7) % 1000.0, 3)
    asl = float(base_asl_m) if base_asl_m is not None else float((biome or {}).get("base_elevation_asl_m", 18.0))
    return {
        "amp": amp,
        "relief_scale": round(r_scale, 2),
        "hill_freq": float(tp.get("hill_freq", 0.0039)),
        "ridge_sharpness": float(tp.get("ridge_sharpness", 0.22)),
        "terrace_strength": float(tp.get("terrace_strength", 0.08)),
        # the lowest the ground goes: the floor of the valleys, where the made-up world has its water
        "min_y_m": round(max(float(tp.get("min_y_m", -1.4)) * min(1.5, max(0.4, r_scale)),
                             _valley_floor_level(float(tp.get("ridge_sharpness", 0.22)), float(tp.get("terrace_strength", 0.08))) * amp), 2),
        "snowline_y_m": float(tp.get("snowline_y_m", 999.0)),
        "rock_slope_thresh": float(tp.get("rock_slope_thresh", 0.28)),
        "seed_x": sx,
        "seed_z": sz,
        "base_asl_m": round(asl, 1),
        "ground_primary": (biome or {}).get("ground_primary", "#3d6b38"),
        "ground_secondary": (biome or {}).get("ground_secondary", "#5c8549"),
        "ground_soil": (biome or {}).get("ground_soil", "#c4b08b"),
        "shore_color": tp.get("shore_color", "#dfd0b2"),
        "upland_color": tp.get("upland_color", "#5c8549"),
        "rock_color": tp.get("rock_color", "#6b7280"),
        "snow_color": tp.get("snow_color", "#f8fafc"),
    }


def sample_terrain_elevation(wx, wz, terrain_params):
    """Evaluate continuous 3D ground elevation `y` (meters relative to local ground datum) at world `(wx, wz)`.
    Zero chunk-boundary seams because height depends purely on global `(wx, wz)` + `terrain_params`."""
    tp = terrain_params or {}
    amp = float(tp.get("amp", 0.0))
    if amp <= 0.01:
        return 0.0
    x = float(wx)
    z = float(wz)
    freq = float(tp.get("hill_freq", 0.0039))
    u = (x + float(tp.get("seed_x", 0.0))) * freq
    v = (z + float(tp.get("seed_z", 0.0))) * freq

    h1 = math.sin(u) * math.cos(v * 0.88) + 0.55 * math.sin(u * 0.62 + v * 0.74)
    h2 = 0.48 * math.sin(u * 2.35 + 1.1) * math.cos(v * 2.15 - 0.7) + 0.24 * math.cos((u - v) * 3.1)
    h3 = 0.14 * math.sin(u * 5.2 + v * 4.1)

    ridge_blend = float(tp.get("ridge_sharpness", 0.22))
    ridge = (1.0 - abs(math.sin(u * 1.45 - v * 1.15))) * 2.0 - 1.0
    raw = (h1 * 0.58 + h2 * 0.72 + h3 * 0.50) * (1.0 - ridge_blend) + ridge * ridge_blend

    terrace = float(tp.get("terrace_strength", 0.0))
    if terrace > 0.01:
        steps = 3.5
        scaled = raw * steps
        fl = math.floor(scaled)
        frac = scaled - fl
        terraced = (fl + 0.5 * (1.0 - math.cos(math.pi * frac))) / steps
        raw = raw * (1.0 - terrace) + terraced * terrace

    plaza_atten = 0.55 + 0.45 * min(1.0, math.hypot(x, z) / 48.0)
    y = (raw * 0.5 + 0.36) * amp * plaza_atten
    min_y = float(tp.get("min_y_m", -1.5))
    return round(max(min_y, y), 3)


def build_chunk_elevation_grid(cx, cz, terrain_params, subdivisions=16):
    """Sample a `(subdivisions+1) x (subdivisions+1)` seamless 3D terrain heightfield covering a 320m chunk."""
    subs = max(4, min(32, int(subdivisions)))
    half = CHUNK_SIZE_M * 0.5
    step = CHUNK_SIZE_M / float(subs)
    rows = []
    min_y = 1e9
    max_y = -1e9
    for rz in range(subs + 1):
        wz = (cz - half) + rz * step
        row = []
        for rx in range(subs + 1):
            wx = (cx - half) + rx * step
            hy = round(sample_terrain_elevation(wx, wz, terrain_params), 2)
            if hy < min_y:
                min_y = hy
            if hy > max_y:
                max_y = hy
            row.append(hy)
        rows.append(row)
    center_y = round(sample_terrain_elevation(cx, cz, terrain_params), 2)
    return {
        "subdivisions": subs,
        "step_m": round(step, 2),
        "min_y_m": round(min_y, 2),
        "max_y_m": round(max_y, 2),
        "relief_span_m": round(max_y - min_y, 2),
        "center_y_m": center_y,
        "base_asl_m": terrain_params.get("base_asl_m", 18.0),
        "heights": rows,
    }


def set_world_scenery(world, preset_id="auto_regional", relief_scale=None):
    """Switch active 3D world landscape scenery preset and/or terrain elevation relief multiplier."""
    pid = str(preset_id or "auto_regional").strip().lower()
    if pid not in LANDSCAPE_SCENERY_PRESETS:
        pid = "auto_regional"
    world["scenery_override"] = pid
    if relief_scale is not None:
        try:
            world["terrain_relief_scale"] = round(max(0.0, min(2.6, float(relief_scale))), 2)
        except (TypeError, ValueError):
            pass
    else:
        world.setdefault("terrain_relief_scale", 1.0)
    geo = world.get("geo_anchor") or world_sim.default_geo_anchor()
    biome = resolve_world_scenery_biome(geo.get("origin_lat", 25.765), geo.get("origin_lon", -80.1918), world=world)
    world["active_biome"] = {
        "id": biome["id"],
        "label": biome["label"],
        "scenery_preset": pid,
        "scenery_label": biome.get("scenery_label", biome["label"]),
        "terrain_relief_scale": world.get("terrain_relief_scale", 1.0),
    }
    megaworld_storage.ram_cache_invalidate_prefix("")
    return {
        "scenery_preset": pid,
        "terrain_relief_scale": world.get("terrain_relief_scale", 1.0),
        "biome": biome,
        "presets": list_scenery_presets(),
    }


def classify_us_biome(lat, lon):
    """Map real-world `(lat, lon)` across the United States (and global equivalents) to an authentic regional biome."""
    la, lo = float(lat), float(lon)
    # Continental USA & North America regional boundaries
    if 18.0 <= la <= 52.0 and -130.0 <= lo <= -65.0:
        if la < 31.2 and lo > -96.2:
            return US_BIOMES["subtropical_coastal"]
        if lo <= -116.8 and la >= 41.8:
            return US_BIOMES["pacific_northwest"]
        if lo <= -115.2 and la < 41.8 and (lo <= -117.0 or la >= 36.5):
            if lo > -116.4 and la < 37.5:
                return US_BIOMES["arid_southwest"]
            return US_BIOMES["mediterranean_california"]
        if -116.8 < lo <= -102.8 and la < 36.8:
            return US_BIOMES["arid_southwest"]
        if -116.8 < lo <= -103.5 and la >= 36.8:
            return US_BIOMES["rocky_mountain_alpine"]
        if la >= 38.4 and lo >= -80.8:
            return US_BIOMES["northeast_metropolitan"]
        if la >= 38.2 and -103.5 < lo < -80.8:
            return US_BIOMES["midwest_heartland"]
        return US_BIOMES["southern_piedmont_texan"]
    # Global latitude/climate equivalents when exploring outside North America
    if abs(la) < 26.5 and 30.0 <= lo <= 65.0:
        return US_BIOMES["arid_southwest"]
    if abs(la) < 28.0:
        return US_BIOMES["subtropical_coastal"]
    if abs(la) >= 48.0:
        return US_BIOMES["northeast_metropolitan"]
    return US_BIOMES["mediterranean_california"]


def fetch_live_regional_weather(lat, lon, allow_network=True):
    """Fetch real-time local weather for `(lat, lon)` (Open-Meteo, zero key, cached 15m in RAM & D:\\) with regional fallback."""
    la, lo = round(float(lat), 2), round(float(lon), 2)
    ck = f"{la}:{lo}"
    now = time.time()
    cached = _weather_mem_cache.get(ck)
    if cached and (now - cached.get("fetched_at", 0)) < 900.0:
        return cached

    biome = classify_us_biome(la, lo)
    if allow_network:
        try:
            q_url = (
                f"https://api.open-meteo.com/v1/forecast?latitude={la}&longitude={lo}"
                f"&current=temperature_2m,precipitation,rain,snowfall,cloud_cover,wind_speed_10m,is_day"
                f"&temperature_unit=fahrenheit&wind_speed_unit=mph"
            )
            req = urllib.request.Request(q_url, headers={"User-Agent": "Dispatch-TerraTwin-Explorer/2.0"})
            with urllib.request.urlopen(req, timeout=2.5) as resp:
                raw = json.loads(resp.read().decode("utf-8", "replace"))
            cur = raw.get("current") or {}
            if cur:
                temp_f = round(float(cur.get("temperature_2m", biome["default_temp_f"])), 1)
                elev_asl = round(float(raw.get("elevation", biome.get("base_elevation_asl_m", 18.0))), 1)
                rain_mm = float(cur.get("rain") or cur.get("precipitation") or 0.0)
                snow_cm = float(cur.get("snowfall") or 0.0)
                clouds = int(float(cur.get("cloud_cover") or 20))
                wind_mph = round(float(cur.get("wind_speed_10m") or 7.0), 1)
                is_day = int(cur.get("is_day", 1)) == 1
                if snow_cm > 0.05:
                    w_mode, cond, wet = "overcast", f"❄️ {temp_f}°F · Live Snowfall ({wind_mph} MPH wind)", 0.65
                elif rain_mm > 0.08:
                    w_mode, cond, wet = "rain", f"🌧️ {temp_f}°F · Live Rain ({wind_mph} MPH wind)", 0.92
                elif not is_day:
                    w_mode, cond, wet = "night", f"🌙 {temp_f}°F · Local Night Sky ({clouds}% cloud)", 0.25
                elif clouds >= 72:
                    w_mode, cond, wet = "overcast", f"☁️ {temp_f}°F · Overcast ({wind_mph} MPH wind)", 0.28
                else:
                    w_mode, cond, wet = "clear", f"☀️ {temp_f}°F · Clear Regional Sky ({wind_mph} MPH wind)", 0.08
                rec = {
                    "ok": True,
                    "source": "open_meteo_live",
                    "biome_id": biome["id"],
                    "biome_label": biome["label"],
                    "weather_mode": w_mode,
                    "temp_f": temp_f,
                    "wind_mph": wind_mph,
                    "cloud_cover_pct": clouds,
                    "precipitation_mm": round(rain_mm, 2),
                    "snowfall_cm": round(snow_cm, 2),
                    "is_day": is_day,
                    "road_wetness": wet,
                    "elevation_asl_m": elev_asl,
                    "condition_label": cond,
                    "fetched_at": now,
                }
                _weather_mem_cache[ck] = rec
                try:
                    megaworld_storage._atomic_write_json(megaworld_storage.WEATHER_CACHE_FILE, _weather_mem_cache)
                except Exception:
                    pass
                return rec
        except Exception:
            pass

    w_mode = biome["default_weather"]
    temp_f = float(biome["default_temp_f"])
    rec = {
        "ok": True,
        "source": "regional_climate_model",
        "biome_id": biome["id"],
        "biome_label": biome["label"],
        "weather_mode": w_mode,
        "temp_f": temp_f,
        "wind_mph": 8.5,
        "cloud_cover_pct": 68 if w_mode == "overcast" else 18,
        "precipitation_mm": 0.0,
        "snowfall_cm": 0.0,
        "is_day": True,
        "road_wetness": 0.35 if w_mode == "overcast" else 0.10,
        "elevation_asl_m": float(biome.get("base_elevation_asl_m", 18.0)),
        "condition_label": f"{temp_f}°F · {biome['label'].split('(')[0].strip()}",
        "fetched_at": now,
    }
    _weather_mem_cache[ck] = rec
    return rec


def _load_enrichments():
    global _enrich_loaded
    with _lock:
        if _enrich_loaded:
            return
        megaworld_storage.ensure_vault_dirs()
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


QUEUE_SAVE_S = 5.0
_queue_saved_at = -1e9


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
    cached_bytes, cached_ct = megaworld_storage.ram_cache_get_tile(f"{zi}_{xi}_{yi}")
    if cached_bytes:
        return cached_bytes, cached_ct
    if cache_path.is_file() and cache_path.stat().st_size > 200:
        raw_d = cache_path.read_bytes()
        megaworld_storage.ram_cache_put_tile(f"{zi}_{xi}_{yi}", raw_d, "image/jpeg")
        return raw_d, "image/jpeg"
    if allow_network:
        url = f"https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{zi}/{yi}/{xi}"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Dispatch-TerraTwin-MegaWorld/2.0"})
            with urllib.request.urlopen(req, timeout=3.5) as resp:
                data = resp.read()
                ctype = (resp.headers.get("Content-Type") or "image/jpeg").split(";")[0].strip()
            if data and len(data) > 200 and "image" in ctype:
                try:
                    cache_path.write_bytes(data)
                    megaworld_storage.mark_dirty()
                except OSError:
                    pass
                megaworld_storage.ram_cache_put_tile(f"{zi}_{xi}_{yi}", data, ctype)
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


# ---------------------------------------------------------------- Road-Clearance Geometry & Land-Use Zoning Engine
def point_to_segment(px, pz, x0, z0, x1, z1):
    """Exact distance and closest point from `(px, pz)` to line segment `(x0, z0)-(x1, z1)`."""
    dx, dz = x1 - x0, z1 - z0
    l2 = dx * dx + dz * dz
    if l2 <= 1e-6:
        return math.hypot(px - x0, pz - z0), x0, z0, 1.0, 0.0
    t = max(0.0, min(1.0, ((px - x0) * dx + (pz - z0) * dz) / l2))
    cx, cz = x0 + t * dx, z0 + t * dz
    slen = math.sqrt(l2)
    return math.hypot(px - cx, pz - cz), cx, cz, dx / slen, dz / slen


def segment_intersects_aabb(x0, z0, x1, z1, min_x, max_x, min_z, max_z):
    """Liang-Barsky exact segment-vs-AABB intersection test so no road ever cuts across a building."""
    dx = x1 - x0
    dz = z1 - z0
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, x0 - min_x), (dx, max_x - x0), (-dz, z0 - min_z), (dz, max_z - z0)):
        if abs(p) < 1e-9:
            if q < 0.0:
                return False
        else:
            r = q / p
            if p < 0.0:
                if r > t1:
                    return False
                if r > t0:
                    t0 = r
            else:
                if r < t0:
                    return False
                if r < t1:
                    t1 = r
    return t0 <= t1


def box_intersects_roads(cx, cz, w, d, roads, setback_m=2.2):
    """Return True if any road carriageway + sidewalk setback overlaps box `(cx, cz, w, d)`."""
    hw = float(w) * 0.5
    hd = float(d) * 0.5
    for rd in (roads or []):
        pts = rd.get("points") or []
        if len(pts) < 2:
            continue
        pad = float(rd.get("width_m") or 9.0) * 0.5 + float(setback_m)
        min_x, max_x = cx - hw - pad, cx + hw + pad
        min_z, max_z = cz - hd - pad, cz + hd + pad
        for i in range(len(pts) - 1):
            x0, z0 = pts[i]
            x1, z1 = pts[i + 1]
            if segment_intersects_aabb(x0, z0, x1, z1, min_x, max_x, min_z, max_z):
                return True
    return False


def _boxes_overlap(cx, cz, w, d, occupied, pad_m=2.5):
    hw = float(w) * 0.5 + pad_m
    hd = float(d) * 0.5 + pad_m
    for ob in (occupied or []):
        ox, oz = float(ob.get("x") or 0.0), float(ob.get("z") or 0.0)
        ow = float(ob.get("w") or 12.0) * 0.5
        od = float(ob.get("d") or 10.0) * 0.5
        if abs(cx - ox) < (hw + ow) and abs(cz - oz) < (hd + od):
            return True
    return False


def nearest_road_frontage(cx, cz, roads):
    """Find nearest road segment and return `(dist, rpx, rpz, rw, ux, uz, door_side)` facing the street."""
    best = None
    best_d = 1e9
    for rd in (roads or []):
        pts = rd.get("points") or []
        rw = float(rd.get("width_m") or 9.0)
        for i in range(len(pts) - 1):
            d, rpx, rpz, ux, uz = point_to_segment(cx, cz, pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1])
            if d < best_d:
                best_d = d
                best = (d, rpx, rpz, rw, ux, uz)
    if not best:
        return (999.0, cx, cz + 18.0, 9.0, 1.0, 0.0, "south")
    d, rpx, rpz, rw, ux, uz = best
    vx, vz = rpx - cx, rpz - cz
    if abs(vz) >= abs(vx):
        door = "south" if vz >= 0 else "north"
    else:
        door = "east" if vx >= 0 else "west"
    return (d, rpx, rpz, rw, ux, uz, door)


def classify_landuse_zone(wx, wz, tags=None, is_house=False, height_m=10.0):
    """Classify a map parcel into `'business'`, `'residential'`, or `'civic_waterfront'`."""
    t = tags or {}
    btype = str(t.get("building") or "").lower()
    landuse = str(t.get("landuse") or "").lower()
    amenity = str(t.get("amenity") or "").lower()
    if is_house or btype in ("house", "detached", "terrace", "semidetached_house", "bungalow", "residential", "apartments", "dormitory") or landuse == "residential":
        return "residential"
    if btype in ("office", "commercial", "retail", "industrial", "hotel", "warehouse") or landuse in ("commercial", "retail", "industrial") or height_m >= 18.0:
        return "business"
    if btype in ("civic", "public", "hospital", "school", "university") or amenity in ("police", "fire_station", "townhall"):
        return "civic_waterfront"
    if wx < -150.0:
        return "residential"
    if abs(wz) > 85.0:
        return "civic_waterfront"
    return "business"


def snap_building_to_zoned_lot(target_x, target_z, w, d, zone_pref="business", roads=None, osm_buildings=None, occupied_boxes=None, max_search_m=110.0):
    """Place a building on a true-to-life zoned street lot with strict road clearance (zero roads through buildings)."""
    roads = roads or []
    occupied = occupied_boxes or []
    tx, tz = float(target_x), float(target_z)
    if zone_pref == "residential" and tx > -140.0 and not osm_buildings:
        tx = -318.0
    elif zone_pref == "business" and tx < -155.0 and not osm_buildings:
        tx = -18.0

    # 1. Prefer adopting a real matching-zone building parcel on the map if within search radius and road-clear
    best_osm = None
    best_osm_d = max_search_m
    for ob in (osm_buildings or []):
        ozone = ob.get("zone") or classify_landuse_zone(ob.get("cx", 0), ob.get("cz", 0), None, ob.get("is_house", False), ob.get("height_m", 10))
        if zone_pref and ozone != zone_pref:
            continue
        bx, bz = float(ob.get("cx") or 0.0), float(ob.get("cz") or 0.0)
        dist = math.hypot(bx - tx, bz - tz)
        if dist > best_osm_d:
            continue
        if box_intersects_roads(bx, bz, w, d, roads, setback_m=2.0):
            continue
        if _boxes_overlap(bx, bz, w, d, occupied, pad_m=2.4):
            continue
        best_osm = ob
        best_osm_d = dist

    if best_osm is not None:
        fx, fz = round(float(best_osm["cx"]), 2), round(float(best_osm["cz"]), 2)
        _, _, _, _, _, _, door = nearest_road_frontage(fx, fz, roads)
        return {"x": fx, "z": fz, "door": door, "zone": zone_pref, "adopted_osm_id": best_osm.get("id", "")}

    # 2. If target is already clear of all roads and other buildings, keep it and orient door to street
    if not box_intersects_roads(tx, tz, w, d, roads, setback_m=2.4) and not _boxes_overlap(tx, tz, w, d, occupied, pad_m=2.4):
        _, _, _, _, _, _, door = nearest_road_frontage(tx, tz, roads)
        return {"x": round(tx, 2), "z": round(tz, 2), "door": door, "zone": zone_pref, "adopted_osm_id": ""}

    # 3. Set back perpendicular from the nearest road curb & search along the street block for an open lot
    _, rpx, rpz, rw, ux, uz, _ = nearest_road_frontage(tx, tz, roads)
    nx, nz = -uz, ux
    setback = rw * 0.5 + 4.2 + max(float(w), float(d)) * 0.5
    for along in (0.0, 18.0, -18.0, 36.0, -36.0, 54.0, -54.0, 72.0, -72.0):
        for side in (1.0, -1.0):
            for extra in (0.0, 5.0, 11.0):
                cand_x = rpx + ux * along + nx * (setback + extra) * side
                cand_z = rpz + uz * along + nz * (setback + extra) * side
                if not box_intersects_roads(cand_x, cand_z, w, d, roads, setback_m=2.2) and not _boxes_overlap(cand_x, cand_z, w, d, occupied, pad_m=2.4):
                    _, _, _, _, _, _, door = nearest_road_frontage(cand_x, cand_z, roads)
                    return {"x": round(cand_x, 2), "z": round(cand_z, 2), "door": door, "zone": zone_pref, "adopted_osm_id": ""}

    # 4. Guaranteed clean block-interior fallback
    fallback_x = round(tx + 22.0, 2)
    fallback_z = round(tz + 22.0, 2)
    _, _, _, _, _, _, door = nearest_road_frontage(fallback_x, fallback_z, roads)
    return {"x": fallback_x, "z": fallback_z, "door": door, "zone": zone_pref, "adopted_osm_id": ""}


class _Boxes(list):
    """Buildings as (middle x, middle z, half width, half depth), worked out once for the many
    `_point_inside_buildings` questions asked about one chunk."""


def _building_boxes(buildings):
    if isinstance(buildings, _Boxes):
        return buildings
    return _Boxes((float(b.get("cx") or 0.0), float(b.get("cz") or 0.0), float(b.get("span_x") or 12.0) * 0.5,
                   float(b.get("span_z") or 10.0) * 0.5) for b in (buildings or []))


def _point_inside_buildings(px, pz, buildings, pad_m=1.2):
    if isinstance(buildings, _Boxes):
        for bx, bz, hw, hd in buildings:
            if abs(px - bx) <= hw + pad_m and abs(pz - bz) <= hd + pad_m:
                return True
        return False
    for b in (buildings or []):
        bx, bz = float(b.get("cx") or 0.0), float(b.get("cz") or 0.0)
        hw = float(b.get("span_x") or 12.0) * 0.5 + pad_m
        hd = float(b.get("span_z") or 10.0) * 0.5 + pad_m
        if abs(px - bx) <= hw and abs(pz - bz) <= hd:
            return True
    return False


def _ground_from_anchor(grid, anchor_asl_m):
    """A pack's real ground heights, measured from the world's own anchor height instead of from whatever height
    the pack's builder measured from (it says which, in `base_asl_m`). Without this a pack built for hills stands
    in the air beside everything else, and two packs, or two regions of one, meet at a cliff."""
    if not grid.get("is_real_dem") or grid.get("base_asl_m") is None:
        return grid
    try:
        off = float(grid["base_asl_m"]) - float(anchor_asl_m)
    except (TypeError, ValueError):
        return grid
    if abs(off) < 0.05:
        return grid
    heights = [[round(float(v) + off, 1) for v in row] for row in grid["heights"]]
    lo, hi = min(min(r) for r in heights), max(max(r) for r in heights)
    return {**grid, "heights": heights, "min_y_m": round(lo, 2), "max_y_m": round(hi, 2),
            "base_asl_m": round(float(anchor_asl_m), 1)}


def _water_with_ground(zones, was, now):
    """The surfaces of a pack's lakes and rivers (`cbm/water.py`), moved up or down as its ground has been."""
    if was is now or not any("level" in z or "levels" in z for z in zones):
        return zones
    off = float(now["heights"][0][0]) - float(was["heights"][0][0])
    out = []
    for z in zones:
        if "level" in z:
            z = {**z, "level": round(z["level"] + off, 2)}
        elif "levels" in z:
            z = {**z, "levels": [[round(v + off, 2) for v in ring] for ring in z["levels"]]}
        out.append(z)
    return out


_anchor_asl_memo = {}       # (packs folder, anchor) -> (height or None, when it was read)


def _pack_anchor_asl(olat, olon):
    """The real height above sea level of the world's anchor, read from a world pack that covers it; None if none
    does. It is the height the viewer's ground level stands for, so that the anchor's own ground is at 0."""
    key = (str(megaworld_storage.WORLD_PACKS_DIR), round(float(olat), 5), round(float(olon), 5))
    hit = _anchor_asl_memo.get(key)
    if hit and time.time() - hit[1] < 120.0:
        return hit[0]
    asl = None
    try:
        cell = megaworld_storage.lookup_world_pack_chunk(olat, olon, 0.0, 0.0, olat, olon)
        grid = (cell or {}).get("elevation") or {}
        rows = grid.get("heights") or []
        if grid.get("is_real_dem") and grid.get("base_asl_m") is not None and rows:
            asl = float(grid["base_asl_m"]) + float(rows[len(rows) // 2][len(rows[0]) // 2])
    except Exception:
        asl = None
    if len(_anchor_asl_memo) > 64:
        _anchor_asl_memo.clear()
    _anchor_asl_memo[key] = (asl, time.time())
    return asl


_live_osm_down_until = 0.0  # after a live map fetch fails, none is tried again before this time


# ---------------------------------------------------------------- True-to-Life 3D Building, Vehicle & Street-Object Chunk Streamer
# The map servers asked for real streets and buildings, in this order. They all hold the same OpenStreetMap data.
# One that fails is left alone for a while and the next is asked; the one that answered last is asked first.
# `OPEN_RANGE_MAP_SERVERS` (https addresses, a comma between them) replaces the list.
MAP_SERVERS = tuple(
    u.strip() for u in (os.environ.get("OPEN_RANGE_MAP_SERVERS") or "").split(",") if u.strip().startswith("https://")
) or (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.openstreetmap.fr/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
)
MAP_ASK_TIMEOUT_S = 10.0      # how long one server is waited for
MAP_SERVER_REST_S = 300.0     # a server that failed is not asked again for this long
MAP_SERVER_BUSY_REST_S = 45.0  # ... one that only said "too many requests", for this long
MAP_ASKS_AT_ONCE = 1          # the public servers turn away an address that asks two things at once
MAP_ASK_WAIT_S = 45.0         # how long an ask waits for its turn
MAP_ASK_GAP_S = 1.5           # ... and the pause between one ask and the next
# The map is asked for a square of this many chunks a side in one go (an odd number: the chunk the place itself is
# in lies in the middle of its square). The nine blocks round the view are then one ask, not nine.
MAP_AREA_CHUNKS = 3
MAP_AREA_KEPT_S = 600.0       # what an ask brought is kept this long, for the other chunks of its square
MAP_AREAS_KEPT = 6
# what one answer may hold of each kind, so that a block full of trees still gets all of its buildings
MAP_MOST = {"buildings": 700, "roads": 320, "land": 220, "nodes": 320}
STAND_IN_RETRY_S = 45.0       # a block shown as a stand-in is asked for again no sooner than this
REAL_CHUNK_V = 2              # how a kept real chunk was read from the map: an older one is fetched again when it can be
FOOTPRINT_POINTS = 96         # the most corners an outline keeps
ROAD_THROUGH_M = 8.0          # a building is left out when a street runs this far through the inside of its outline

_map_lock = threading.Lock()
_map_server_rest = {}         # address -> the time before which it is not asked
_map_server_good = ""         # the one that answered last
_map_last_ask = 0.0           # when the last ask went out
_map_slots = threading.BoundedSemaphore(MAP_ASKS_AT_ONCE)
_map_status = {"asked": 0, "answered": 0, "failed": 0, "last_error": "", "last_server": "", "last_answer": 0.0}
_stand_in_asked = {}          # chunk key -> when the real streets were last asked for
_area_kept = {}               # (place, square) -> (when, the elements the map gave for it)
_area_locks = {}              # (place, square) -> the lock of whoever is asking for it
_chunk_fetch_locks = {}       # chunk key -> the lock of whoever is fetching it


class MapServersDown(Exception):
    """No map server gave an answer."""


class MapBusy(Exception):
    """Too many asks are already waiting: this one did not get its turn. No server is to blame."""


def map_servers_ready(now=None):
    """Whether asking for real streets can do any good now: some server is not resting after a failure."""
    now = time.time() if now is None else now
    with _map_lock:
        return any(_map_server_rest.get(u, 0.0) <= now for u in MAP_SERVERS)


def map_status():
    """How the asking for real streets is going, for the owner's page and the view: counts and the last error."""
    now = time.time()
    with _map_lock:
        return {**_map_status, "servers": len(MAP_SERVERS),
                "resting": sum(1 for u in MAP_SERVERS if _map_server_rest.get(u, 0.0) > now)}


def _ask_map_servers(query):
    """The answer (a dict with "elements") of the first map server that gives a whole one. A server that cannot be
    reached, answers with something that is not a map answer, or ran out of time half way rests and the next is
    asked. Raises `MapServersDown` when none answered, `MapBusy` when this ask never got its turn."""
    global _map_server_good, _map_last_ask
    if not map_servers_ready():
        raise MapServersDown("every map server failed a short while ago")
    if not _map_slots.acquire(timeout=MAP_ASK_WAIT_S):
        raise MapBusy("too many map asks are waiting")
    try:
        pause = _map_last_ask + MAP_ASK_GAP_S - time.time()
        if 0.0 < pause <= MAP_ASK_GAP_S:
            time.sleep(pause)
        with _map_lock:
            order = sorted(MAP_SERVERS, key=lambda u: u != _map_server_good)
            _map_status["asked"] += 1
            _map_last_ask = time.time()
        why = "every map server failed a short while ago"
        for url in order:
            with _map_lock:
                if _map_server_rest.get(url, 0.0) > time.time():
                    continue
            rest = MAP_SERVER_REST_S
            try:
                req = urllib.request.Request(
                    url,
                    data=urllib.parse.urlencode({"data": query}).encode("utf-8"),
                    headers={"User-Agent": "Dispatch-TerraTwin-MegaWorld/2.0"},
                )
                with urllib.request.urlopen(req, timeout=MAP_ASK_TIMEOUT_S) as resp:
                    raw = json.loads(resp.read().decode("utf-8", "replace"))
                if not isinstance(raw, dict) or not isinstance(raw.get("elements"), list):
                    raise ValueError("not a map answer")
                if "error" in str(raw.get("remark") or "").lower():
                    raise ValueError("half an answer: " + str(raw.get("remark"))[:80])
                with _map_lock:
                    _map_server_good = url
                    _map_status.update(answered=_map_status["answered"] + 1, last_server=url, last_answer=time.time())
                return raw
            except Exception as e:
                if getattr(e, "code", 0) == 429:
                    # it says how long to stay away, sometimes: that long, and no less than the usual short rest
                    try:
                        asked_for = float((getattr(e, "headers", None) or {}).get("Retry-After") or 0.0)
                    except (TypeError, ValueError):
                        asked_for = 0.0
                    rest = min(900.0, max(MAP_SERVER_BUSY_REST_S, asked_for))
                why = f"{type(e).__name__}: {str(e)[:120]}"
                with _map_lock:
                    _map_server_rest[url] = time.time() + rest
                    if _map_server_good == url:
                        _map_server_good = ""
                    _map_status.update(failed=_map_status["failed"] + 1, last_error=f"{url.split('/')[2]}: {why}")
        raise MapServersDown(why)
    finally:
        _map_slots.release()


def _length_m(text):
    """A length as the map writes it ("12", "12.5 m", "40 ft", "40'") in metres, or None."""
    m = re.match(r"^\s*(\d+(?:[.,]\d+)?)\s*(m|metres?|meters?|ft|feet|foot|')?", str(text or "").lower())
    if not m:
        return None
    v = float(m.group(1).replace(",", "."))
    return v * 0.3048 if m.group(2) in ("ft", "feet", "foot", "'") else v


HOUSE_KINDS = ("house", "detached", "terrace", "semidetached_house", "bungalow")
LOW_KINDS = ("garage", "garages", "carport", "shed", "hut", "roof", "kiosk", "greenhouse", "service", "toilets",
             "cabin", "static_caravan", "farm_auxiliary", "container", "tent", "bunker", "canopy")
ONE_TALL_FLOOR_KINDS = ("retail", "commercial", "supermarket", "warehouse", "industrial", "manufacture", "hangar",
                        "barn", "stable", "sports_hall", "sports_centre", "train_station", "transportation")
FLATS_KINDS = ("apartments", "residential", "condominium", "dormitory")
PUBLIC_KINDS = ("school", "university", "college", "hospital", "civic", "public", "government", "fire_station")
WORSHIP_KINDS = ("church", "cathedral", "chapel", "mosque", "temple", "synagogue", "religious")


def building_kind(tags):
    """What kind of building this is. Where the map only says "a building", its other tags often say more (it is
    a hotel, a courthouse, a shop, a car park)."""
    tags = tags or {}
    btype = str(tags.get("building") or "yes").lower()
    if btype not in ("yes", "", "public", "civic"):
        return btype
    amenity = str(tags.get("amenity") or "").lower()
    if tags.get("tourism") in ("hotel", "motel"):
        return "hotel"
    if amenity == "place_of_worship":
        return "church"
    if amenity in ("parking", "parking_entrance"):
        return "parking"
    if amenity in ("school", "university", "college", "hospital", "townhall", "courthouse", "library", "police",
                   "fire_station", "community_centre"):
        return "public"
    if tags.get("shop"):
        return "retail"
    if tags.get("office"):
        return "office"
    return btype or "yes"


def building_height(tags, el_id=0, area_m2=None):
    """`(metres, where it comes from)` of a real building: "height" (the map gives it), "levels" (the map gives its
    floors), "measured" (from the air, the mean over its roof: `cbm/structures.py`) or "guess". The map gives neither for most buildings; the guess is then a plain one for its kind and
    size - the low height that kind most often has - and never a tower: a tower that is not there looks more wrong
    than a block that is a little too low."""
    tags = tags or {}
    for key in ("height", "building:height", "est_height"):
        v = _length_m(tags.get(key))
        if v:
            return round(max(2.6, min(600.0, v)), 1), "height"
    if tags.get("building:levels"):
        try:
            lvls = max(1.0, min(160.0, float(str(tags["building:levels"]).split(";")[0].replace(",", "."))))
            try:
                roof = max(0.0, min(4.0, float(str(tags.get("roof:levels") or 0).split(";")[0])))
            except ValueError:
                roof = 0.0
            return round(lvls * 3.5 + roof * 2.8, 1), "levels"
        except ValueError:
            pass
    v = _length_m(tags.get("measured_height"))
    if v:
        return round(max(2.6, min(600.0, v)), 1), "measured"
    v = _length_m(tags.get("typical_height"))                   # what its like was measured at round there
    if v:
        return round(max(2.6, min(600.0, v)), 1), "guess"
    btype = building_kind(tags)
    area = float(area_m2) if area_m2 else 0.0
    odd = abs(int(el_id)) % 2
    if btype in LOW_KINDS:
        h = 3.4
    elif btype in HOUSE_KINDS:
        h = 6.2 + odd * 2.8
    elif btype in FLATS_KINDS:
        h = 10.5 + odd * 3.5
    elif btype == "hotel":
        h = 14.0
    elif btype == "office":
        h = 7.0 if 0.0 < area < 300.0 else 10.5
    elif btype in ONE_TALL_FLOOR_KINDS:
        h = 8.5 if area > 2500.0 else 6.5
    elif btype in WORSHIP_KINDS:
        h = 11.0
    elif btype in PUBLIC_KINDS:
        h = 10.5
    elif btype in ("stadium", "grandstand"):
        h = 18.0
    elif btype == "parking":
        h = 12.0
    elif area and area < 220.0:
        h = 6.2
    elif area and area < 1200.0:
        h = 7.5
    else:
        h = 9.0
    return round(h, 1), "guess"


def _parse_osm_height(tags, el_id=0, area_m2=None):
    return building_height(tags, el_id, area_m2)[0]


def ring_area_m2(pts):
    """The area inside an outline of `[x, z]` points."""
    n = len(pts or [])
    if n < 3:
        return 0.0
    return abs(sum(pts[i][0] * pts[(i + 1) % n][1] - pts[(i + 1) % n][0] * pts[i][1] for i in range(n))) * 0.5


def thin_ring(pts, most=FOOTPRINT_POINTS):
    """The same outline with no more than `most` corners: the corner that bends it least is left out first, so a
    round or a many-cornered building keeps its whole shape (cutting the list short kept only one side of it)."""
    pts = [list(p) for p in (pts or [])]
    most = max(3, int(most))
    while len(pts) > most:
        n = len(pts)
        least_i, least_a = 0, None
        for i in range(n):
            a, b, c = pts[i - 1], pts[i], pts[(i + 1) % n]
            tri = abs((b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1]))
            if least_a is None or tri < least_a:
                least_i, least_a = i, tri
        del pts[least_i]
    return pts


def point_in_ring(x, z, ring):
    """Whether `(x, z)` lies inside the outline `ring` of `[x, z]` points."""
    inside = False
    n = len(ring)
    j = n - 1
    for i in range(n):
        xi, zi = ring[i][0], ring[i][1]
        xj, zj = ring[j][0], ring[j][1]
        if (zi > z) != (zj > z) and x < (xj - xi) * (z - zi) / ((zj - zi) or 1e-12) + xi:
            inside = not inside
        j = i
    return inside


def road_runs_through(b, roads, least_m=ROAD_THROUGH_M):
    """Whether a street runs through the inside of the building's own outline for `least_m` or more. A driveway
    into a building (a `service` road), a road in a tunnel or on a bridge and a road that only passes the corner of
    the box round an L-shaped building do not count: the building is really there. One with no outline is judged
    by its box, as before."""
    fp = b.get("footprint") or []
    if len(fp) < 3:
        return box_intersects_roads(b.get("cx", 0), b.get("cz", 0), float(b.get("span_x") or 12) * 0.82,
                                    float(b.get("span_z") or 10) * 0.82, roads, setback_m=0.35)
    xs = [p[0] for p in fp]
    zs = [p[1] for p in fp]
    min_x, max_x, min_z, max_z = min(xs), max(xs), min(zs), max(zs)
    for rd in (roads or []):
        if rd.get("tunnel") or rd.get("bridge") or str(rd.get("highway") or "").startswith("service"):
            continue
        pts = rd.get("points") or []
        inside_m = 0.0
        for i in range(len(pts) - 1):
            x0, z0 = pts[i][0], pts[i][1]
            x1, z1 = pts[i + 1][0], pts[i + 1][1]
            if not segment_intersects_aabb(x0, z0, x1, z1, min_x, max_x, min_z, max_z):
                continue
            seg = math.hypot(x1 - x0, z1 - z0)
            steps = max(1, int(seg / 1.5))
            for k in range(steps):
                t = (k + 0.5) / steps
                if point_in_ring(x0 + (x1 - x0) * t, z0 + (z1 - z0) * t, fp):
                    inside_m += seg / steps
            if inside_m >= least_m:
                return True
    return False


def _same_spot(a, b):
    return abs(a[0] - b[0]) < 0.08 and abs(a[1] - b[1]) < 0.08


def joined_rings(parts):
    """The closed outlines made by pieces of line that share end points: a big building is often drawn on the map
    as several ways that only together go round it."""
    rings = []
    left = [list(p) for p in parts if len(p) >= 2]
    while left:
        ring = left.pop(0)
        grew = True
        while grew and not _same_spot(ring[0], ring[-1]):
            grew = False
            for i, p in enumerate(left):
                if _same_spot(ring[-1], p[0]):
                    ring = ring + p[1:]
                elif _same_spot(ring[-1], p[-1]):
                    ring = ring + p[-2::-1]
                elif _same_spot(ring[0], p[-1]):
                    ring = p[:-1] + ring
                elif _same_spot(ring[0], p[0]):
                    ring = p[:0:-1] + ring
                else:
                    continue
                left.pop(i)
                grew = True
                break
        if len(ring) >= 4 and _same_spot(ring[0], ring[-1]):
            rings.append(ring[:-1])
    return rings


def _facade_and_roof(tags, height_m, el_id=0, area_m2=None):
    raw_col = str(tags.get("building:colour") or "").strip()
    mat = str(tags.get("building:material") or "").lower()
    btype = building_kind(tags)
    # a low building the map only calls "a building" is a house when it is the size of one (a low hall is not)
    house_sized = area_m2 is None or float(area_m2) <= 320.0
    is_house = btype in HOUSE_KINDS or (height_m <= 9.2 and btype in ("yes", "residential") and house_sized)
    roof_shape = str(tags.get("roof:shape") or ("gable" if is_house else "flat")).lower()
    if roof_shape not in ("gable", "hip", "flat"):
        roof_shape = "gable" if is_house else "flat"

    if raw_col.startswith("#") and len(raw_col) in (4, 7):
        return raw_col, "#27272a", roof_shape, is_house
    if "glass" in mat or height_m >= 32.0 or (btype == "office" and height_m >= 20.0):
        return "#7dd3fc", "#0f172a", "flat", False
    if "brick" in mat or btype in ("retail", "apartments"):
        return "#c26d53", "#27272a", roof_shape, is_house
    if is_house:
        palettes = [("#e2d5c3", "#3f2e21"), ("#f1f5f9", "#1e293b"), ("#d6c7b2", "#7c2d12"), ("#cbd5e1", "#334155")]
        wc, rc = palettes[abs(int(el_id)) % len(palettes)]
        return wc, rc, roof_shape, True
    return "#cbd5e1", "#334155", roof_shape, False


def _building_architecture_details(biome, bzone, height_m, is_house, seed_val):
    """Derive rich true-to-life US regional architectural metadata for 3D procedural facade & roof rendering."""
    arch = biome["arch_style"]
    levels = max(1, int(round(height_m / 3.45)))
    if is_house:
        return {
            "arch_style": arch,
            "levels": min(3, levels),
            "has_porch": arch not in ("southwest_adobe", "california_modern") or (seed_val % 2 == 0),
            "has_garage": (seed_val % 3) != 0,
            "has_chimney": arch in ("northeast_brownstone", "chicago_masonry", "mountain_brick", "pnw_timber_glass") and (seed_val % 2 == 0),
            "has_fence": (seed_val % 2) == 0,
            "window_style": "shuttered" if arch in ("northeast_brownstone", "chicago_masonry", "texas_limestone") else "modern_casement",
            "trim_color": "#f8fafc" if arch != "southwest_adobe" else "#7c4a2d",
        }
    is_tower = height_m >= 24.0
    has_balconies = (bzone == "residential") or (arch in ("coastal_deco", "california_modern") and levels >= 4 and (seed_val % 2 == 0))
    return {
        "arch_style": arch,
        "levels": levels,
        "facade_type": "curtain_glass" if (is_tower and arch not in ("northeast_brownstone", "southwest_adobe")) else ("masonry_pilaster" if arch in ("northeast_brownstone", "chicago_masonry", "mountain_brick") else "modern_ribbon"),
        "podium_m": round(4.2 if levels >= 4 else 0.0, 1),
        "cornice": arch in ("northeast_brownstone", "chicago_masonry", "mountain_brick", "texas_limestone") or not is_tower,
        "setback_tier": is_tower and levels >= 8 and (seed_val % 2 == 0),
        "has_balconies": has_balconies,
        "rooftop_water_tank": arch == "northeast_brownstone" and levels >= 5 and (seed_val % 3 == 0),
        "trim_color": "#1e293b" if is_tower else "#e2e8f0",
    }


# ---------------------------------------------------------------- what is read from the map
# One set of rules for a chunk fetched live and for a cell of a Colab world pack (`cbm/world_pack.py`), so that
# both carry the same detail:
#  * a road keeps its lanes, which way it runs when it is one-way, its speed limit and whether it is a bridge or
#    a tunnel, where the map says so; its width comes from its lanes when it has them;
#  * a street object is one of STREET_OBJECTS (a lamp, a stop sign, a bench...); nothing else is read;
#  * land is one of LAND_KINDS: an outline the viewer colours. A wood is planted and a car park gets cars,
#    by the manager, in the same way for both.
ROAD_LANE_M = 3.4
# One cross-section for each class of road: metres of carriageway (two-way, one-way). Every road of a class is this
# wide wherever it is and whatever its `lanes` and `width` tags say, so that a street does not step in and out from
# one stretch to the next and two chunks never draw the same street at two widths.
ROAD_SECTION_M = {
    "motorway": (14.0, 10.8), "trunk": (14.0, 10.8), "primary": (14.0, 10.8),
    "secondary": (10.5, 7.6), "tertiary": (10.5, 7.6),
    "unclassified": (7.8, 5.0), "residential": (7.8, 5.0), "living_street": (7.8, 5.0),
    "service": (5.6, 4.2),
}
ROAD_SECTION_OTHER_M = (7.8, 5.0)
ROAD_MARKED_LANE_M = 3.0    # no lane is marked narrower than this: a road has at most width / this many lanes
ROAD_CLASS_WIDTH_M = {kind: two_way for kind, (two_way, _one) in ROAD_SECTION_M.items()}
LIVE_ROAD_CLASSES = ("motorway", "trunk", "primary", "secondary", "tertiary", "unclassified", "residential",
                     "living_street", "service")
# what one chunk may hold (the pack builder keeps the same numbers for one cell: `world_pack.DEFAULT_LIMITS`)
CHUNK_LIMITS = {"roads": 140, "buildings": 320, "objects": 160, "zones": 60, "waterways": 24}
# (tag, value) -> (kind, rank). When a chunk holds more objects than it may, a lower rank is kept first.
STREET_OBJECTS = {
    ("highway", "traffic_signals"): ("traffic_signal", 0), ("highway", "stop"): ("stop_sign", 1),
    ("highway", "bus_stop"): ("bus_shelter", 1), ("highway", "street_lamp"): ("streetlight", 2),
    ("emergency", "fire_hydrant"): ("fire_hydrant", 3), ("amenity", "bench"): ("bench", 4),
    ("amenity", "post_box"): ("mailbox", 4), ("amenity", "waste_basket"): ("bin", 5),
    ("amenity", "bicycle_parking"): ("bike_rack", 5), ("power", "pole"): ("power_pole", 6),
    ("natural", "tree"): ("tree", 7),
}
STREET_OBJECT_KEYS = ("highway", "emergency", "amenity", "power", "natural")
# kind -> rank, as for objects. The (tag, value) pairs each kind is read from are in LAND_TAGS.
LAND_KINDS = {"water": 0, "park": 1, "sand": 1, "forest": 2, "parking": 2, "pitch": 3, "grass": 4, "wetland": 4,
              "farmland": 5}
LAND_TAGS = {
    ("natural", "water"): "water", ("leisure", "swimming_pool"): "water", ("landuse", "reservoir"): "water",
    ("landuse", "basin"): "water",
    ("leisure", "park"): "park", ("leisure", "garden"): "park", ("leisure", "playground"): "park",
    ("leisure", "dog_park"): "park", ("landuse", "recreation_ground"): "park", ("landuse", "village_green"): "park",
    ("natural", "beach"): "sand", ("natural", "sand"): "sand",
    ("landuse", "forest"): "forest", ("natural", "wood"): "forest",
    ("amenity", "parking"): "parking",
    ("leisure", "pitch"): "pitch",
    ("landuse", "grass"): "grass", ("landuse", "meadow"): "grass", ("natural", "grassland"): "grass",
    ("natural", "scrub"): "grass", ("leisure", "golf_course"): "grass", ("landuse", "cemetery"): "grass",
    ("natural", "wetland"): "wetland",
    ("landuse", "farmland"): "farmland", ("landuse", "orchard"): "farmland", ("landuse", "vineyard"): "farmland",
}
LAND_KEYS = ("natural", "leisure", "landuse", "amenity")
WOOD_TREE_STEP_M = 15.0     # a wood is planted about this far apart
LOT_STALL_M = (2.7, 5.4)    # a stall of a car park: across, along


def road_section_m(highway, oneway=0):
    """How wide the carriageway of a road of this class is, in metres (see ROAD_SECTION_M)."""
    base = str(highway or "residential")
    base = base[:-5] if base.endswith("_link") else base
    two_way, one_way = ROAD_SECTION_M.get(base, ROAD_SECTION_OTHER_M)
    return one_way if oneway else two_way


def road_lanes_that_fit(lanes, width_m):
    """The lanes a road is marked with: what the map says, but never more than fit across it."""
    return max(1, min(int(lanes), int(float(width_m) // ROAD_MARKED_LANE_M)))


def _road_oneway(rd):
    """1 or -1 for a one-way road (a motorway carriageway with nothing said is one-way), else 0."""
    said = rd.get("oneway")
    if said is None:
        return 1 if str(rd.get("highway") or "").replace("_link", "") == "motorway" else 0
    try:
        return 1 if int(said) > 0 else (-1 if int(said) < 0 else 0)
    except (TypeError, ValueError):
        return 0


def _near_road(x, z, roads, reach_m):
    """The road nearest a point -> (index, metres to the right of its middle, (px, pz) on its middle, (nx, nz)
    pointing to the right of the way it runs), or None when no road is within `reach_m` of its edge."""
    best = None
    for i, rd in enumerate(roads):
        pts = rd.get("points") or []
        half = float(rd.get("width_m") or 9.0) * 0.5
        for k in range(len(pts) - 1):
            x0, z0 = pts[k]
            x1, z1 = pts[k + 1]
            dx, dz = x1 - x0, z1 - z0
            seg = dx * dx + dz * dz
            if seg < 1e-6:
                continue
            t = max(0.0, min(1.0, ((x - x0) * dx + (z - z0) * dz) / seg))
            px, pz = x0 + dx * t, z0 + dz * t
            dist = math.hypot(x - px, z - pz)
            if dist > half + reach_m or (best and dist >= best[0]):
                continue
            ln = math.sqrt(seg)
            nx, nz = -dz / ln, dx / ln
            best = (dist, i, (x - px) * nx + (z - pz) * nz, (px, pz), (nx, nz))
    return best[1:] if best else None


def with_uniform_roads(geom):
    """A chunk's data with every road at the width of its class (`road_section_m`) and marked with no more lanes
    than fit. Data kept from before the widths were made uniform is put right here, each time it is served: the
    cars parked at the kerb move to the new kerb and a crossing is as wide as its road now is. Nothing is changed
    in place; data that is already uniform comes back as it is."""
    if not isinstance(geom, dict):
        return geom
    was = geom.get("roads") or []
    roads, changed = [], False
    for rd in was:
        width = road_section_m(rd.get("highway"), _road_oneway(rd))
        new = rd
        try:
            lanes = int(rd.get("lanes") or 0)
        except (TypeError, ValueError):
            lanes = 0
        fit = road_lanes_that_fit(lanes, width) if lanes else 0
        if abs(float(rd.get("width_m") or 0.0) - width) > 0.01 or fit != lanes:
            new = {**rd, "width_m": width}
            if lanes:
                new["lanes"] = fit
            changed = True
        roads.append(new)
    if not changed:
        return geom
    out = {**geom, "roads": roads}
    cars = []
    for car in (geom.get("parked_cars") or []):
        hit = _near_road(float(car.get("x") or 0.0), float(car.get("z") or 0.0), was, 0.6) if str(car.get("id") or "").startswith("pcar-") else None
        if hit:
            i, side, (px, pz), (nx, nz) = hit
            off = max(1.6, float(roads[i]["width_m"]) * 0.5 - 1.15) * (1.0 if side >= 0 else -1.0)
            car = {**car, "x": round(px + nx * off, 2), "z": round(pz + nz * off, 2)}
        cars.append(car)
    if cars:
        out["parked_cars"] = cars
    walks = []
    for cw in (geom.get("crosswalks") or []):
        hit = _near_road(float(cw.get("x") or 0.0), float(cw.get("z") or 0.0), was, 0.6)
        walks.append({**cw, "width_m": round(float(roads[hit[0]]["width_m"]) * 0.92, 2)} if hit else cw)
    if walks:
        out["crosswalks"] = walks
    return out


def road_details(tags, highway):
    """What a road keeps from its tags: {"width_m"} (the width of its class: `road_section_m`) and, only where the
    map says so, "lanes" (no more than fit), "oneway" (1 the way its points run, -1 against them), "maxspeed_mps",
    "bridge", "tunnel"."""
    tags = tags or {}
    base = highway[:-5] if str(highway).endswith("_link") else str(highway)
    try:
        lanes = int(float(str(tags.get("lanes") or "").split(";")[0]))
    except ValueError:
        lanes = 0
    one = str(tags.get("oneway") or "").lower()
    oneway = 1 if one in ("yes", "true", "1") else (-1 if one in ("-1", "reverse") else 0)
    if not oneway and one != "no" and (base == "motorway" or tags.get("junction") in ("roundabout", "circular")):
        oneway = 1                                              # a motorway carriageway and a roundabout run one way
    out = {"width_m": road_section_m(base, oneway)}
    if 1 <= lanes <= 10:
        out["lanes"] = road_lanes_that_fit(lanes, out["width_m"])
    if oneway:
        out["oneway"] = oneway
    limit = str(tags.get("maxspeed") or "").lower().strip()
    try:
        number = float(limit.split()[0]) if limit else 0.0
        mps = number * (0.44704 if "mph" in limit else 0.27778)
        if 2.0 <= mps <= 40.0:
            out["maxspeed_mps"] = round(mps, 1)
    except (ValueError, IndexError):
        pass
    if str(tags.get("bridge") or "no").lower() not in ("no", ""):
        out["bridge"] = True
    if str(tags.get("tunnel") or "no").lower() not in ("no", ""):
        out["tunnel"] = True
    return out


def street_object_kind(tags):
    """-> (kind, rank) for a mapped point that is a street object, or None."""
    for key in STREET_OBJECT_KEYS:
        val = (tags or {}).get(key)
        if val and (key, val) in STREET_OBJECTS:
            return STREET_OBJECTS[(key, val)]
    return None


def land_kind(tags):
    """-> the kind of land an outline is (one of LAND_KINDS), or None. A car park under or above ground is not land."""
    tags = tags or {}
    for key in LAND_KEYS:
        val = tags.get(key)
        kind = LAND_TAGS.get((key, val)) if val else None
        if kind == "parking" and str(tags.get("parking") or "surface") not in ("surface", "lane", "street_side"):
            continue
        if kind:
            return kind
    return None


def _ring_box(pts):
    xs, zs = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(zs), max(xs), max(zs)


def _spot_hash(a, b, c):
    n = (int(a) * 73856093) ^ (int(b) * 19349663) ^ (int(c) * 83492791)
    n = (n ^ (n >> 13)) * 1274126177 & 0xFFFFFFFF
    return ((n ^ (n >> 16)) & 0xFFFF) / 65535.0


def wood_flora(zones, box, seed, biome=None, blocked=None, cap=180):
    """Trees for the woods of a chunk: one about every WOOD_TREE_STEP_M, inside the outline and inside `box`
    (x0, z0, x1, z1, the chunk's square), never where `blocked(x, z)` says (a building, a road, water)."""
    species = [sp for sp in (biome or US_BIOMES["subtropical_coastal"])["flora"]
               if not any(w in sp for w in ("hedge", "boulder", "outcrop", "grass", "fern", "agave"))] or ["live_oak"]
    out, step = [], WOOD_TREE_STEP_M
    for zi, zn in enumerate(zones or []):
        pts = zn.get("points") or []
        if zn.get("kind") != "forest" or len(pts) < 3:
            continue
        zx0, zz0, zx1, zz1 = _ring_box(pts)
        x0, z0, x1, z1 = max(zx0, box[0]), max(zz0, box[1]), min(zx1, box[2]), min(zz1, box[3])
        gx = math.floor(x0 / step)
        while gx * step <= x1 and len(out) < cap:
            gz = math.floor(z0 / step)
            while gz * step <= z1 and len(out) < cap:
                x = (gx + 0.15 + 0.7 * _spot_hash(gx, gz, seed)) * step
                z = (gz + 0.15 + 0.7 * _spot_hash(gz, gx, seed + 7)) * step
                if x0 <= x <= x1 and z0 <= z <= z1 and _point_in_ring(x, z, pts) and not (blocked and blocked(x, z)):
                    pick = _spot_hash(gx, gz, seed + 13)
                    out.append({"species": species[int(pick * len(species)) % len(species)], "x": round(x, 2),
                                "z": round(z, 2), "scale": round(0.85 + 0.6 * _spot_hash(gx, gz, seed + 29), 2),
                                "rot": round(6.283 * pick, 2)})
                gz += 1
            gx += 1
    return out


def lot_cars(zones, box, seed, blocked=None, per_lot=14, cap=28):
    """Cars standing in the car parks of a chunk: rows of stalls along the lot's longest side, at most half of them
    taken (and at most `per_lot`), inside the outline and inside `box`."""
    vehicles = [v for v in megaworld_storage.VEHICLE_CLASSES.values() if v["id"] != "police_cruiser"]
    out = []
    across, along = LOT_STALL_M
    for zi, zn in enumerate(zones or []):
        pts = zn.get("points") or []
        if zn.get("kind") != "parking" or len(pts) < 3 or len(out) >= cap:
            continue
        best, ux, uz = 0.0, 1.0, 0.0                            # the lot's longest side gives the rows their direction
        for i in range(len(pts)):
            ax, az = pts[i]
            bx, bz = pts[(i + 1) % len(pts)]
            length = math.hypot(bx - ax, bz - az)
            if length > best:
                best, ux, uz = length, (bx - ax) / length, (bz - az) / length
        if best < along * 2:
            continue
        cx = sum(pt[0] for pt in pts) / len(pts)
        cz = sum(pt[1] for pt in pts) / len(pts)
        nx, nz = -uz, ux
        reach = int(max(_ring_box(pts)[2] - _ring_box(pts)[0], _ring_box(pts)[3] - _ring_box(pts)[1]) / across) + 2
        rows = int(reach * across / (along * 2 + 6.5)) + 1
        stalls = []
        for row in range(-rows, rows + 1):                      # two rows of stalls nose to nose, then a lane to drive in
            for side in (-1, 1):
                for col in range(-reach, reach + 1):
                    off_n = row * (along * 2 + 6.5) + side * along * 0.5
                    x = cx + ux * col * across + nx * off_n
                    z = cz + uz * col * across + nz * off_n
                    if not (box[0] <= x <= box[2] and box[1] <= z <= box[3]):
                        continue
                    corners = ((x + nx * along * 0.45, z + nz * along * 0.45), (x - nx * along * 0.45, z - nz * along * 0.45))
                    if not all(_point_in_ring(qx, qz, pts) for qx, qz in corners) or (blocked and blocked(x, z)):
                        continue
                    stalls.append((_spot_hash(row * 2 + side, col, seed + zi), row, side, col, x, z))
        stalls.sort()                                           # which stalls are taken: the same ones every time
        for pick, row, side, col, x, z in stalls[:min(per_lot, (len(stalls) + 1) // 2, cap - len(out))]:
            vc = vehicles[int(_spot_hash(col, row, seed + 3) * len(vehicles)) % len(vehicles)]
            out.append({"id": f"lot-{str(zn.get('id') or zi)[-12:]}-{row}_{side}_{col}", "class_id": vc["id"],
                        "label": vc["label"], "color": vc["color"], "x": round(x, 2), "z": round(z, 2),
                        "yaw_deg": round(math.degrees(math.atan2(nx * side, nz * side)), 1), "in_lot": True})
    return out


def land_extras(zones, box, seed, biome, roads, buildings, waterways=None):
    """What the manager adds to the land of a chunk -> (trees for its woods, cars for its car parks)."""
    boxes = _building_boxes(buildings)
    wet = water_test(zones, waterways)

    def blocked(x, z):
        return (_point_inside_buildings(x, z, boxes, pad_m=1.2) or bool(wet and wet(x, z))
                or box_intersects_roads(x, z, 1.6, 1.6, roads, setback_m=0.6))

    return wood_flora(zones, box, seed, biome, blocked), lot_cars(zones, box, seed, blocked)


# ---------------------------------------------------------------- water
# Rules of water, kept here and by the viewer (`web/world.js`, "Water"):
#  * a lake, pond or pool is an outline (a zone of kind "water"); a river, canal or stream is a line with a width;
#  * water lies level, in a bed: the viewer lowers the ground under it and draws the surface at the shore's height;
#  * nothing the manager adds itself stands in water: no lamp, hydrant, tree or parked car (a road crosses on
#    its own line, as a bridge; a building mapped at the water's edge stays where it was mapped);
#  * where the ground is made up, the floor of each valley holds water (a pond or a creek), and no made-up
#    building is put there. Never within MADE_UP_WATER_CLEAR_M of the anchor: the plaza and the built core.
#    (A pack has the mapped banks of every lake and wide river instead of a line with a width: `cbm/water.py`.)
WATERWAY_WIDTH_M = {"river": 24.0, "canal": 12.0, "stream": 4.0}
CREEK_WIDTH_M = 10.0         # a "river" the map has no banks or width for, and whose name says it is a creek
CREEK_NAMES = ("creek", "branch", "run", "brook", "ditch", "slough", "bayou")
MADE_UP_WATER_CLEAR_M = 230.0


def waterway_width_m(kind, tagged=None, name=""):
    """The width a river, canal or stream is drawn with: the mapped one when it has a sensible one."""
    try:
        w = float(str(tagged).split()[0])
        if 1.0 <= w <= 400.0:
            return round(w, 1)
    except (TypeError, ValueError, IndexError):
        pass
    if kind == "river" and str(name or "").strip().lower().endswith(CREEK_NAMES):
        return CREEK_WIDTH_M
    return WATERWAY_WIDTH_M.get(kind, 4.0)


def made_up_water_at(wx, wz, terrain_params):
    """True where made-up ground lies at its lowest, the floor of a valley, which holds water. The viewer makes
    the same test (`madeUpWaterAt` in world.js) to lower the ground there and lay the water on it."""
    tp = terrain_params or {}
    if float(tp.get("amp", 0.0)) <= 0.01 or math.hypot(float(wx), float(wz)) < MADE_UP_WATER_CLEAR_M:
        return False
    return sample_terrain_elevation(wx, wz, tp) <= float(tp.get("min_y_m", -1.5)) + 0.011


def _point_in_ring(x, z, pts):
    inside = False
    j = len(pts) - 1
    for i in range(len(pts)):
        xi, zi = pts[i][0], pts[i][1]
        xj, zj = pts[j][0], pts[j][1]
        if (zi > z) != (zj > z) and x < (xj - xi) * (z - zi) / (zj - zi) + xi:
            inside = not inside
        j = i
    return inside


def water_test(zones, waterways, made_up_terrain=None, pad_m=1.0):
    """-> a function `wet(x, z)` that says whether a point is in water, or None when there is no water to be in.
    `made_up_terrain` is the terrain parameters when the ground and the streets are both made up."""
    lakes, lines = [], []
    for zn in (zones or []):
        pts = zn.get("points") or []
        if zn.get("kind") == "water" and len(pts) >= 3:
            xs, zs = [p[0] for p in pts], [p[1] for p in pts]
            lakes.append((min(xs), min(zs), max(xs), max(zs), pts, zn.get("holes") or []))
    for ww in (waterways or []):
        pts = ww.get("points") or []
        if len(pts) >= 2:
            half = float(ww.get("width_m") or 4.0) * 0.5 + pad_m
            xs, zs = [p[0] for p in pts], [p[1] for p in pts]
            lines.append((min(xs) - half, min(zs) - half, max(xs) + half, max(zs) + half, pts, half))
    if not lakes and not lines and not made_up_terrain:
        return None

    def wet(x, z):
        for x0, z0, x1, z1, pts, islands in lakes:
            if (x0 <= x <= x1 and z0 <= z <= z1 and _point_in_ring(x, z, pts)
                    and not any(_point_in_ring(x, z, h) for h in islands)):
                return True
        for x0, z0, x1, z1, pts, half in lines:
            if not (x0 <= x <= x1 and z0 <= z <= z1):
                continue
            for i in range(len(pts) - 1):
                ax, az = pts[i][0], pts[i][1]
                sx, sz = pts[i + 1][0] - ax, pts[i + 1][1] - az
                len2 = sx * sx + sz * sz
                f = 0.0 if len2 < 1e-9 else max(0.0, min(1.0, ((x - ax) * sx + (z - az) * sz) / len2))
                if math.hypot(x - (ax + sx * f), z - (az + sz * f)) <= half:
                    return True
        return bool(made_up_terrain) and made_up_water_at(x, z, made_up_terrain)

    return wet


def _box_in_made_up_water(b, terrain_params):
    cx, cz = float(b.get("cx") or 0.0), float(b.get("cz") or 0.0)
    hx, hz = float(b.get("span_x") or 8.0) * 0.5 + 1.0, float(b.get("span_z") or 8.0) * 0.5 + 1.0
    return any(made_up_water_at(cx + ax * hx, cz + az * hz, terrain_params)
               for ax, az in ((0, 0), (-1, -1), (1, -1), (-1, 1), (1, 1), (0, -1), (0, 1), (-1, 0), (1, 0)))


def _synthesize_street_life(roads, buildings, seed, biome=None):
    """Populate real-world roads & parcels with biome-accurate plants/trees/boulders, W-beam steel guardrails,
    Jersey barriers, MUTCD crosswalks, streetlights, hydrants, parked cars, and live traffic lanes!"""
    biome = biome or US_BIOMES["subtropical_coastal"]
    flora_types = biome["flora"]
    buildings = _building_boxes(buildings)      # only asked "is this point inside one?" below, hundreds of times
    street_objs = []
    flora_objs = []
    guardrails = []
    crosswalks = []
    parked_cars = []
    traffic_lanes = []
    veh_list = list(megaworld_storage.VEHICLE_CLASSES.values())

    for ri, rd in enumerate(roads[:36]):
        pts = rd.get("points") or []
        if len(pts) < 2:
            continue
        hw = str(rd.get("highway") or "residential")
        rw = float(rd.get("width_m") or 9.0)
        curb_offset = rw * 0.5 + 1.4
        car_offset = rw * 0.5 - 1.15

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

        for si in range(min(7, len(pts) - 1)):
            x0, z0 = pts[si]
            x1, z1 = pts[si + 1]
            dx, dz = x1 - x0, z1 - z0
            slen = math.hypot(dx, dz)
            if slen < 18.0:
                continue
            ux, uz = dx / slen, dz / slen
            nx, nz = -uz, ux
            yaw_deg = round(math.degrees(math.atan2(ux, uz)), 1)

            # Add MUTCD pedestrian crosswalk at start of primary/secondary/residential blocks (inset 7m from intersection)
            if si == 0 and slen >= 34.0 and hw in ("primary", "secondary", "tertiary", "residential") and len(crosswalks) < 28:
                cwx = round(x0 + ux * 9.5, 2)
                cwz = round(z0 + uz * 9.5, 2)
                if not _point_inside_buildings(cwx, cwz, buildings, pad_m=2.0):
                    crosswalks.append({
                        "x": cwx,
                        "z": cwz,
                        "width_m": round(rw * 0.92, 2),
                        "yaw_deg": yaw_deg,
                    })

            # Add W-beam steel guardrails (or concrete Jersey barriers) along primary/trunk/motorway corridors & outer shoulders!
            if hw in ("motorway", "trunk", "primary") and slen >= 26.0 and len(guardrails) < 64:
                gr_kind = "jersey_barrier" if hw in ("motorway", "trunk") else "w_beam"
                gr_span = min(22.0, slen * 0.42)
                for side_g in (1.0, -1.0):
                    if (ri + si + (1 if side_g > 0 else 0)) % 2 != 0 and hw == "primary":
                        continue
                    gx = round(x0 + dx * 0.5 + nx * (rw * 0.5 + 0.68) * side_g, 2)
                    gz = round(z0 + dz * 0.5 + nz * (rw * 0.5 + 0.68) * side_g, 2)
                    if not _point_inside_buildings(gx, gz, buildings, pad_m=2.5):
                        guardrails.append({
                            "kind": gr_kind,
                            "x": gx,
                            "z": gz,
                            "length_m": round(gr_span, 1),
                            "yaw_deg": yaw_deg,
                        })

            steps = max(1, min(6, int(slen // 24.0)))
            for k in range(steps):
                t = (k + 0.5) / steps
                bx = x0 + dx * t
                bz = z0 + dz * t
                side = 1.0 if ((k + ri) % 2 == 0) else -1.0
                if len(street_objs) < 110:
                    lx = round(bx + nx * curb_offset * side, 2)
                    lz = round(bz + nz * curb_offset * side, 2)
                    if not _point_inside_buildings(lx, lz, buildings, pad_m=0.9):
                        street_objs.append({
                            "id": f"lamp-{ri}-{si}-{k}",
                            "kind": "streetlight",
                            "x": lx,
                            "z": lz,
                            "yaw_deg": yaw_deg,
                        })
                # Biome-authentic native trees, cacti, palms, shrubs, hedges & boulders on both street parkways!
                if len(flora_objs) < 220:
                    sp_main = flora_types[(seed + ri + k) % len(flora_types)]
                    sp_under = flora_types[(seed + ri + k + 2) % len(flora_types)]
                    trx = round(bx - nx * (curb_offset + 1.55) * side, 2)
                    trz = round(bz - nz * (curb_offset + 1.55) * side, 2)
                    if not _point_inside_buildings(trx, trz, buildings, pad_m=1.4):
                        flora_objs.append({
                            "species": sp_main,
                            "x": trx,
                            "z": trz,
                            "scale": round(0.86 + ((seed + k * 7) % 6) * 0.11, 2),
                            "rot": round(((seed + k * 37) % 360) * 0.01745, 2),
                        })
                    shx = round(bx + nx * (curb_offset + 1.85) * side + ux * 3.2, 2)
                    shz = round(bz + nz * (curb_offset + 1.85) * side + uz * 3.2, 2)
                    if not _point_inside_buildings(shx, shz, buildings, pad_m=1.1):
                        flora_objs.append({
                            "species": sp_under,
                            "x": shx,
                            "z": shz,
                            "scale": round(0.75 + ((seed + k * 11) % 5) * 0.10, 2),
                            "rot": round(((seed + k * 19) % 360) * 0.01745, 2),
                        })

                if k == 0 and (ri + si) % 3 == 0 and len(street_objs) < 120:
                    hx_p = round(bx + nx * (curb_offset + 0.4), 2)
                    hz_p = round(bz + nz * (curb_offset + 0.4), 2)
                    if not _point_inside_buildings(hx_p, hz_p, buildings, pad_m=0.8):
                        street_objs.append({
                            "id": f"hyd-{ri}-{si}",
                            "kind": "fire_hydrant",
                            "x": hx_p,
                            "z": hz_p,
                        })
                if hw in ("residential", "secondary", "tertiary", "service") and (k + ri + si) % 2 == 0 and len(parked_cars) < 22:
                    cx_p = round(bx + nx * car_offset * side, 2)
                    cz_p = round(bz + nz * car_offset * side, 2)
                    if not _point_inside_buildings(cx_p, cz_p, buildings, pad_m=1.4):
                        vc = veh_list[(seed + ri + si + k * 5) % len(veh_list)]
                        parked_cars.append({
                            "id": f"pcar-{ri}-{si}-{k}",
                            "class_id": vc["id"],
                            "label": vc["label"],
                            "color": vc["color"],
                            "x": cx_p,
                            "z": cz_p,
                            "yaw_deg": yaw_deg if side > 0 else round((yaw_deg + 180.0) % 360.0, 1),
                        })
    return street_objs, flora_objs, guardrails, crosswalks, parked_cars, traffic_lanes


def _area_for_box(south, west, north, east, origin_lat, origin_lon):
    """`(key, (south, west, north, east))` of the square of chunks a box belongs to, when the box is one chunk of
    the grid; None for any other box, which is asked for alone."""
    n = int(MAP_AREA_CHUNKS)
    if n < 3 or n % 2 == 0:
        return None
    ox, oz = world_sim.latlon_to_xz(south, west, origin_lat, origin_lon)
    ex, ez = world_sim.latlon_to_xz(north, east, origin_lat, origin_lon)
    mid_x, mid_z = (ox + ex) * 0.5, (oz + ez) * 0.5
    ix, iz = round(mid_x / CHUNK_SIZE_M), round(mid_z / CHUNK_SIZE_M)
    if max(abs(abs(ex - ox) - CHUNK_SIZE_M), abs(abs(ez - oz) - CHUNK_SIZE_M),
           abs(mid_x - ix * CHUNK_SIZE_M), abs(mid_z - iz * CHUNK_SIZE_M)) > 2.0:
        return None
    ax, az = (ix + n // 2) // n, (iz + n // 2) // n
    half = n * CHUNK_SIZE_M * 0.5
    lat_a, lon_a = world_sim.xz_to_latlon(ax * n * CHUNK_SIZE_M - half, az * n * CHUNK_SIZE_M - half, origin_lat, origin_lon)
    lat_b, lon_b = world_sim.xz_to_latlon(ax * n * CHUNK_SIZE_M + half, az * n * CHUNK_SIZE_M + half, origin_lat, origin_lon)
    return ((round(float(origin_lat), 4), round(float(origin_lon), 4), ax, az),
            (min(lat_a, lat_b), min(lon_a, lon_b), max(lat_a, lat_b), max(lon_a, lon_b)))


def _touches_box(el, south, west, north, east):
    """Whether what the map gave lies in or across a box of the map (as a map server itself decides it)."""
    if el.get("type") == "node":
        return south <= el.get("lat", 999.0) <= north and west <= el.get("lon", 999.0) <= east
    bounds = el.get("bounds")
    if not isinstance(bounds, dict):
        pts = list(el.get("geometry") or [])
        for m in (el.get("members") or []):
            pts += (m.get("geometry") or []) if isinstance(m, dict) else []
        pts = [p for p in pts if isinstance(p, dict) and "lat" in p and "lon" in p]
        if not pts:
            return False
        bounds = {"minlat": min(p["lat"] for p in pts), "maxlat": max(p["lat"] for p in pts),
                  "minlon": min(p["lon"] for p in pts), "maxlon": max(p["lon"] for p in pts)}
    try:
        return (bounds["minlat"] <= north and bounds["maxlat"] >= south
                and bounds["minlon"] <= east and bounds["maxlon"] >= west)
    except (KeyError, TypeError):
        return False


def _map_elements(south, west, north, east, origin_lat, origin_lon):
    """What the map has in a box. A chunk of the grid is asked for with the chunks round it, once: the others of
    its square find the answer kept (`_area_kept`), and each takes what lies in or across its own box."""
    area = _area_for_box(south, west, north, east, origin_lat, origin_lon)
    if not area:
        return _ask_map_servers(_map_query(south, west, north, east)).get("elements") or []
    key, box = area
    with _map_lock:
        if len(_area_locks) > 400:
            _area_locks.clear()
        lock = _area_locks.setdefault(key, threading.Lock())
    with lock:
        with _map_lock:
            kept = _area_kept.get(key)
        if not kept or time.time() - kept[0] > MAP_AREA_KEPT_S:
            n = int(MAP_AREA_CHUNKS)
            kept = (time.time(), _ask_map_servers(_map_query(*box, scale=n * n)).get("elements") or [])
            with _map_lock:
                _area_kept[key] = kept
                while len(_area_kept) > MAP_AREAS_KEPT:
                    del _area_kept[min(_area_kept, key=lambda k: _area_kept[k][0])]
    return [el for el in kept[1] if isinstance(el, dict) and _touches_box(el, south, west, north, east)]


def _map_query(south, west, north, east, scale=1):
    """What a map server is asked for a box (`scale` chunks of it). Each kind has its own "out", so each has its
    own most: a block full of benches and trees still gets every one of its buildings. A building drawn as a
    relation (a big one, or one with a courtyard) is asked for as well as one drawn as a single way."""
    box = f"({south},{west},{north},{east})"
    most = {k: v * max(1, int(scale)) for k, v in MAP_MOST.items()}
    land = "".join(f'way["{k}"~"^({"|".join(sorted(v for kk, v in LAND_TAGS if kk == k))})$"]{box};' for k in LAND_KEYS)
    nodes = "".join(f'node["{k}"~"^({"|".join(sorted(v for kk, v in STREET_OBJECTS if kk == k))})$"]{box};'
                    for k in STREET_OBJECT_KEYS)
    return (
        f"[out:json][timeout:{max(3, int(MAP_ASK_TIMEOUT_S) - 1)}];"
        f'(way["building"]{box};relation["building"]["type"="multipolygon"]{box};);out geom {most["buildings"]};'
        f'way["highway"~"^({"|".join(LIVE_ROAD_CLASSES)})(_link)?$"]{box};out geom {most["roads"]};'
        f'({land}way["waterway"~"^(river|stream|canal)$"]{box};);out geom {most["land"]};'
        f'({nodes});out {most["nodes"]};'
    )


def _real_building(bid, tags, ring, holes=None, el_num=0):
    """One real building as a chunk carries it, from its outline `ring` of `(x, z)` points (and the outlines of its
    courtyards), or None for an outline that is no shape. Its middle is the middle of the box round it, which is
    what its spans are measured on; `height_from` says whether its height is the map's or a guess."""
    ring = thin_ring([[p[0], p[1]] for p in ring])
    if len(ring) < 3:
        return None
    holes = [thin_ring([[p[0], p[1]] for p in h], 24) for h in (holes or [])[:4]]
    holes = [h for h in holes if len(h) >= 3 and ring_area_m2(h) >= 4.0]
    area = ring_area_m2(ring) - sum(ring_area_m2(h) for h in holes)
    if area < 2.0:
        return None
    xs = [p[0] for p in ring]
    zs = [p[1] for p in ring]
    cx = round((min(xs) + max(xs)) * 0.5, 2)
    cz = round((min(zs) + max(zs)) * 0.5, 2)
    h_m, h_from = building_height(tags, el_num, area)
    wall_col, roof_col, roof_shape, is_house = _facade_and_roof(tags, h_m, el_num, area)
    h_num = str(tags.get("addr:housenumber") or "").strip()[:16]
    st_nm = str(tags.get("addr:street") or "").strip()[:40]
    lbl = tags.get("name") or f"{h_num} {st_nm}".strip() or ""
    out = {
        "id": bid,
        "name": str(lbl)[:48],
        "house_number": h_num,
        "street": st_nm,
        "cx": cx,
        "cz": cz,
        "span_x": round(max(4.0, max(xs) - min(xs)), 2),
        "span_z": round(max(4.0, max(zs) - min(zs)), 2),
        "height_m": h_m,
        "height_from": h_from,
        "area_m2": round(area, 1),
        "wall_color": wall_col,
        "roof_color": roof_col,
        "roof_shape": roof_shape,
        "is_house": is_house,
        "zone": classify_landuse_zone(cx, cz, tags=tags, is_house=is_house, height_m=h_m),
        "kind": str(tags.get("building") or "yes")[:20],
        "footprint": [[round(p[0], 2), round(p[1], 2)] for p in ring],
    }
    if holes:
        out["holes"] = [[[round(p[0], 2), round(p[1], 2)] for p in h] for h in holes]
    return out


def _fetch_osm_3d_chunk(south, west, north, east, origin_lat, origin_lon):
    """The real streets and buildings of one chunk, asked of the map servers (`_ask_map_servers`). A place where
    the map has neither is an answer too - open land - and no made-up town is put there."""
    elements = _map_elements(south, west, north, east, origin_lat, origin_lon)
    ox, oz = world_sim.latlon_to_xz(south, west, origin_lat, origin_lon)
    ex, ez = world_sim.latlon_to_xz(north, east, origin_lat, origin_lon)
    box = (min(ox, ex), min(oz, ez), max(ox, ex), max(oz, ez))

    def to_xz(geom):
        return [world_sim.latlon_to_xz(pt["lat"], pt["lon"], origin_lat, origin_lon)
                for pt in (geom or []) if isinstance(pt, dict) and "lat" in pt and "lon" in pt]

    buildings, roads, zones, waterways, osm_nodes = [], [], [], [], []
    seen_buildings = set()
    for el in elements:
        tags = el.get("tags") or {}
        if el.get("type") == "node" and "lat" in el and "lon" in el:
            found = street_object_kind(tags)
            if found:
                nx, nz = world_sim.latlon_to_xz(el["lat"], el["lon"], origin_lat, origin_lon)
                osm_nodes.append({"id": f"nd-{el.get('id')}", "kind": found[0], "x": round(nx, 2), "z": round(nz, 2),
                                  "_rank": found[1]})
            continue

        el_id = el.get("id") or 0
        if el.get("type") == "relation":
            if "building" not in tags:
                continue
            members = [m for m in (el.get("members") or []) if isinstance(m, dict) and m.get("type") == "way"]
            outers = joined_rings([to_xz(m.get("geometry")) for m in members if m.get("role") in ("outer", "", None)])
            inners = joined_rings([to_xz(m.get("geometry")) for m in members if m.get("role") == "inner"])
            for n, ring in enumerate(outers[:6]):
                mine = [h for h in inners if point_in_ring(h[0][0], h[0][1], ring)]
                made = _real_building(f"osm-r{el_id}" + (f"-{n}" if n else ""), tags, ring, mine, el_id)
                if made and made["id"] not in seen_buildings:
                    seen_buildings.add(made["id"])
                    buildings.append(made)
            continue

        pts = to_xz(el.get("geometry"))
        if len(pts) < 2:
            continue
        if "building" in tags and len(pts) >= 3:
            if len(pts) > 3 and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) < 0.08:
                pts = pts[:-1]
            made = _real_building(f"osm-{el_id}", tags, pts, None, el_id) if len(pts) >= 3 else None
            if made and made["id"] not in seen_buildings:
                seen_buildings.add(made["id"])
                buildings.append(made)
        elif "highway" in tags and len(pts) >= 2:
            hw = str(tags.get("highway") or "residential")
            roads.append({
                "id": f"rd-{el.get('id')}",
                "name": str(tags.get("name") or "")[:40],
                "highway": hw,
                **road_details(tags, hw),
                "points": [[round(p[0], 2), round(p[1], 2)] for p in pts[:60]],
            })
        elif tags.get("waterway") in WATERWAY_WIDTH_M and len(pts) >= 2:
            wkind = tags["waterway"]
            waterways.append({
                "id": f"ww-{el.get('id')}",
                "kind": wkind,
                "name": str(tags.get("name") or "")[:40],
                "width_m": waterway_width_m(wkind, tags.get("width"), tags.get("name")),
                "points": [[round(p[0], 2), round(p[1], 2)] for p in pts[:40]],
            })
        elif land_kind(tags) and len(pts) >= 3:
            zones.append({
                "id": f"zn-{el.get('id')}",
                "kind": land_kind(tags),
                "points": [[round(p[0], 2), round(p[1], 2)] for p in pts[:48]],
            })
    biome = classify_us_biome((south + north) * 0.5, (west + east) * 0.5)
    # A building that lies across two chunks is in both answers: it belongs to the chunk its middle is in, and is
    # drawn once. One a street runs through the inside of is left out (`road_runs_through`): no other real building is.
    buildings = [b for b in buildings if box[0] <= b["cx"] < box[2] and box[1] <= b["cz"] < box[3]]
    if roads and buildings:
        buildings = [b for b in buildings if not road_runs_through(b, roads)]
    buildings.sort(key=lambda b: -b["area_m2"])                 # the biggest are kept, when there are too many
    for bi_idx, b in enumerate(buildings):
        b["arch"] = _building_architecture_details(biome, b.get("zone", "business"), b["height_m"], b["is_house"], bi_idx + len(b.get("id", "")))
    seed = int(abs(round(south * 10000 + west * 10000)))
    synth_objs, flora_objs, guardrails, crosswalks, parked_cars, traffic_lanes = _synthesize_street_life(roads, buildings, seed, biome=biome)
    lim = CHUNK_LIMITS
    osm_nodes.sort(key=lambda nd: nd.pop("_rank", 9))           # a signal before a tree, when there are too many
    clean_nodes = [nd for nd in osm_nodes[:lim["objects"]]
                   if not _point_inside_buildings(nd["x"], nd["z"], buildings, pad_m=0.8)]
    merged_objs = (clean_nodes + synth_objs)[:lim["objects"] + 60]
    zones.sort(key=lambda zn: LAND_KINDS.get(zn["kind"], 9))
    zones = zones[:lim["zones"]]
    wood_trees, lot_parked = land_extras(zones, box, seed, biome, roads, buildings, waterways)
    flora_objs = flora_objs + wood_trees
    parked_cars = parked_cars + lot_parked
    return {
        "source": "openstreetmap_3d_live",
        "v": REAL_CHUNK_V,
        "biome_id": biome["id"],
        "buildings": buildings[:lim["buildings"]],
        "roads": roads[:lim["roads"]],
        "zones": zones,
        "waterways": waterways[:lim["waterways"]],
        "world_objects": merged_objs,
        "flora": flora_objs,
        "guardrails": guardrails,
        "crosswalks": crosswalks,
        "parked_cars": parked_cars,
        "traffic_lanes": traffic_lanes,
    }


def _procedural_us_3d_chunk(cx, cz, origin_lat, origin_lon):
    """Seamless 160m x 80m True-to-Life Urban & Residential Master Plan Grid (zero road-through-building overlaps):
    - Business & Tech District (`x >= -150, |z| <= 85`): commercial office towers, retail plazas, glass/stone facades.
    - Residential Neighborhood (`x < -150`): tree-lined residential streets, pitched-roof single-family homes & lawns.
    - Civic & Waterfront Promenade (`x >= -150, |z| > 85`): parks, civic pavilions, and waterfront promenade."""
    seed = int(abs(round(cx * 13 + cz * 29 + origin_lat * 1000)))
    is_res_sector = cx < -150.0
    ave_xs = [round(cx - 108.0, 1), round(cx + 52.0, 1)]
    st_zs = [round(cz - 116.0, 1), round(cz - 36.0, 1), round(cz + 44.0, 1), round(cz + 124.0, 1)]

    roads = []
    for ai, ax in enumerate(ave_xs):
        in_res = ax < -150.0
        roads.append({
            "id": f"prd-ns-{int(ax)}_{int(cz)}",
            "name": ("Shenandoah Ave" if ai == 0 else "Coral Way") if in_res else ("Brickell Ave" if ai == 0 else "Biscayne Blvd"),
            "highway": "residential" if in_res else "primary",
            "width_m": road_section_m("residential" if in_res else "primary"),
            "points": [[ax, round(cz - 160.0, 1)], [ax, round(cz + 160.0, 1)]],
        })
    st_names_biz = ("NE 2nd St", "Financial Plaza St", "Brickell Promenade", "Bayfront Dr")
    st_names_res = ("Oak Lawn Ln", "Maple Residential St", "Shenandoah Way", "Cedar Terrace")
    for si, sz in enumerate(st_zs):
        roads.append({
            "id": f"prd-ew-{int(cx)}_{int(sz)}",
            "name": st_names_res[si % 4] if is_res_sector else st_names_biz[si % 4],
            "highway": "residential" if is_res_sector else ("secondary" if si in (1, 2) else "tertiary"),
            "width_m": road_section_m("residential" if is_res_sector else "secondary"),
            "points": [[round(cx - 160.0, 1), sz], [round(cx + 160.0, 1), sz]],
        })

    # Block strips sit strictly between avenues ([-156..-122], [-90..+34], [+70..+156])
    # and strictly between cross-streets (z offsets -148, -96, -56, -16, +22, +64, +102, +144)
    lot_rows_z = [
        (cz - 144.0, st_names_res[0] if is_res_sector else st_names_biz[0]),
        (cz - 96.0, st_names_res[0] if is_res_sector else st_names_biz[0]),
        (cz - 56.0, st_names_res[1] if is_res_sector else st_names_biz[1]),
        (cz - 16.0, st_names_res[1] if is_res_sector else st_names_biz[1]),
        (cz + 24.0, st_names_res[2] if is_res_sector else st_names_biz[2]),
        (cz + 64.0, st_names_res[2] if is_res_sector else st_names_biz[2]),
        (cz + 102.0, st_names_res[3] if is_res_sector else st_names_biz[3]),
        (cz + 144.0, st_names_res[3] if is_res_sector else st_names_biz[3]),
    ]
    lot_cols_x = [cx - 140.0, cx - 76.0, cx - 42.0, cx - 8.0, cx + 24.0, cx + 86.0, cx + 124.0]

    buildings = []
    zones = []
    if not is_res_sector and abs(cz) <= 160.0:
        # Waterfront park greenbelt strip in civic/waterfront south block
        zones.append({
            "id": f"pk-{int(cx)}_{int(cz)}",
            "kind": "park",
            "points": [[round(cx - 94.0, 1), round(cz + 86.0, 1)], [round(cx + 38.0, 1), round(cz + 86.0, 1)],
                       [round(cx + 38.0, 1), round(cz + 114.0, 1)], [round(cx - 94.0, 1), round(cz + 114.0, 1)]],
        })

    clat_b, clon_b = world_sim.xz_to_latlon(cx, cz, origin_lat, origin_lon)
    biome = classify_us_biome(clat_b, clon_b)
    com_walls = biome["commercial_walls"]
    res_walls = biome["residential_walls"]
    res_roofs = biome["residential_roofs"]

    for ri, (bz, st_label) in enumerate(lot_rows_z):
        for ci, bx in enumerate(lot_cols_x):
            bzone = classify_landuse_zone(bx, bz)
            is_house = (bzone == "residential")
            s_val = seed + ri * 7 + ci * 13
            if is_house:
                w = 12.0 + ((seed + ri * 3 + ci * 5) % 4) * 1.1
                d = 10.5 + ((seed + ri * 7 + ci * 3) % 3) * 1.0
                h_m = round(6.2 + ((seed + ri + ci) % 2) * 2.8, 1)
                wall_col = res_walls[s_val % len(res_walls)]
                roof_col = res_roofs[s_val % len(res_roofs)]
                roof_shape = "flat" if biome["arch_style"] == "southwest_adobe" else ("gable" if (ri + ci) % 2 == 0 else "hip")
                bkind = "house"
            elif bzone == "business":
                w = 15.5 + ((seed + ri * 5 + ci * 7) % 4) * 2.2
                d = 13.5 + ((seed + ri * 3 + ci * 5) % 3) * 1.8
                h_m = round(18.0 + ((seed + ri * 11 + ci * 17) % 8) * 5.2, 1)
                wall_col = com_walls[s_val % len(com_walls)]
                roof_col = "#0f172a"
                roof_shape = "flat"
                bkind = "office" if h_m >= 24.0 else "commercial"
            else:
                w = 14.0 + ((seed + ri + ci) % 3) * 2.0
                d = 12.0 + ((seed + ri * 2 + ci) % 3) * 1.5
                h_m = round(10.5 + ((seed + ri * 5 + ci) % 4) * 3.4, 1)
                wall_col = com_walls[s_val % len(com_walls)]
                roof_col = "#1e293b"
                roof_shape = "flat"
                bkind = "civic"

            if box_intersects_roads(bx, bz, w, d, roads, setback_m=2.2):
                continue
            hw, hd = round(w * 0.5, 2), round(d * 0.5, 2)
            h_num = str(100 + ri * 100 + ci * 12)
            buildings.append({
                "id": f"blk-{int(round(bx))}_{int(round(bz))}",
                "name": f"{h_num} {st_label}",
                "house_number": h_num,
                "street": st_label,
                "cx": round(bx, 2),
                "cz": round(bz, 2),
                "span_x": round(w, 2),
                "span_z": round(d, 2),
                "height_m": h_m,
                "wall_color": wall_col,
                "roof_color": roof_col,
                "roof_shape": roof_shape,
                "is_house": is_house,
                "zone": bzone,
                "kind": bkind,
                "arch": _building_architecture_details(biome, bzone, h_m, is_house, s_val),
                "footprint": [
                    [round(bx - hw, 2), round(bz - hd, 2)],
                    [round(bx + hw, 2), round(bz - hd, 2)],
                    [round(bx + hw, 2), round(bz + hd, 2)],
                    [round(bx - hw, 2), round(bz + hd, 2)],
                ],
            })
    synth_objs, flora_objs, guardrails, crosswalks, parked_cars, traffic_lanes = _synthesize_street_life(roads, buildings, seed, biome=biome)
    return {
        "source": "us_zoned_urban_grid_v3",
        "biome_id": biome["id"],
        "buildings": buildings,
        "roads": roads,
        "zones": zones,
        "world_objects": synth_objs,
        "flora": flora_objs,
        "guardrails": guardrails,
        "crosswalks": crosswalks,
        "parked_cars": parked_cars,
        "traffic_lanes": traffic_lanes,
    }


def _with_placed_vehicles(world, payload):
    """A chunk with the cars the builders have stood at its kerbs (`world_sim.place_street_vehicle`) among its
    parked cars. They are added on the way out, so that a chunk kept in memory is still right after the next car."""
    placed = (world or {}).get("placed_vehicles") or []
    if not placed or not isinstance(payload, dict) or not payload.get("center"):
        return payload
    half = float(payload.get("size_m") or CHUNK_SIZE_M) / 2.0
    cx, cz = float(payload["center"].get("x") or 0.0), float(payload["center"].get("z") or 0.0)
    mine = [{"id": v["id"], "class_id": v.get("class_id"), "label": v.get("label"), "color": v.get("color"),
             "x": v["x"], "z": v["z"], "yaw_deg": v.get("yaw_deg", 0.0), "built_by": v.get("built_by", "")}
            for v in placed
            if isinstance(v, dict) and "x" in v and "z" in v and v.get("id")
            and cx - half <= float(v["x"]) < cx + half and cz - half <= float(v["z"]) < cz + half]
    if not mine:
        return payload
    return {**payload, "parked_cars": list(payload.get("parked_cars") or []) + mine}


def _is_old_real(loaded):
    """Whether a kept chunk holds real streets read from the map the way before `REAL_CHUNK_V`."""
    try:
        return loaded.get("source") == "openstreetmap_3d_live" and int(loaded.get("v") or 1) < REAL_CHUNK_V
    except (TypeError, ValueError):
        return True


def _kept_real_chunk(cfile):
    """The real chunk kept in `cfile`, if it holds one read the present way; None otherwise."""
    try:
        if not cfile.is_file():
            return None
        loaded = json.loads(cfile.read_text(encoding="utf-8"))
    except Exception:
        return None
    if isinstance(loaded, dict) and loaded.get("source") == "openstreetmap_3d_live" and not _is_old_real(loaded):
        return loaded
    return None


def _chunk_fetch_lock(chunk_key):
    with _map_lock:
        if len(_chunk_fetch_locks) > 800:
            _chunk_fetch_locks.clear()
        return _chunk_fetch_locks.setdefault(chunk_key, threading.Lock())


def _note_asked(chunk_key, when=None):
    with _map_lock:
        if len(_stand_in_asked) > 4000:
            _stand_in_asked.clear()
        _stand_in_asked[chunk_key] = time.time() if when is None else when


def _may_ask_again(chunk_key, now=None):
    """Whether the real streets of a chunk shown as a stand-in may be asked for now: the servers are not all
    resting, and this chunk was not asked for a moment ago."""
    now = time.time() if now is None else now
    with _map_lock:
        asked = _stand_in_asked.get(chunk_key, 0.0)
    return now >= _live_osm_down_until and now - asked >= STAND_IN_RETRY_S and map_servers_ready(now)


def stream_chunk(world, ix=0, iz=0, live_osm=True, delivery_mode="ultra"):
    """Stream one `320m x 320m` 1:1 3D chunk `(ix, iz)` backed by Hot-RAM LRU + `D:\\TerraTwinMegaWorld`,
    including US regional biome ground/scenery, W-beam guardrails, crosswalks, native flora, and 3D architecture!"""
    _load_enrichments()
    geo = world.setdefault("geo_anchor", world_sim.default_geo_anchor())
    olat = float(geo.get("origin_lat", 25.7650))
    olon = float(geo.get("origin_lon", -80.1918))
    ix_i, iz_i = int(ix), int(iz)
    cx = round(ix_i * CHUNK_SIZE_M, 2)
    cz = round(iz_i * CHUNK_SIZE_M, 2)
    clat, clon = world_sim.xz_to_latlon(cx, cz, olat, olon)
    biome = resolve_world_scenery_biome(clat, clon, world=world)
    scenery_tag = str(world.get("scenery_override") or "auto_regional")
    relief_scale = float(world.get("terrain_relief_scale", 1.0))
    base_asl = (world.get("live_weather") or {}).get("elevation_asl_m", biome.get("base_elevation_asl_m", 18.0))
    terrain_params = build_terrain_params(olat, olon, biome, relief_scale=relief_scale, base_asl_m=base_asl)
    world["active_biome"] = {
        "id": biome["id"],
        "label": biome["label"],
        "scenery_preset": scenery_tag,
        "scenery_label": biome.get("scenery_label", biome["label"]),
        "terrain_relief_scale": relief_scale,
    }
    chunk_key = f"{round(olat, 4)}_{round(olon, 4)}_{ix_i}_{iz_i}"
    mode_tag = "fast" if str(delivery_mode).lower() == "fast" else "ultra"
    homes_count = len(megaworld_storage._homes_state.get("homes") or [])
    bldg_rev = len(world.get("buildings") or [])
    ram_key = f"{chunk_key}:{mode_tag}:{homes_count}:{bldg_rev}:{scenery_tag}:{round(relief_scale, 2)}"
    use_default_vault = (CHUNKS_DIR == megaworld_storage.CHUNKS_VAULT_DIR)
    if use_default_vault:
        hit = megaworld_storage.ram_cache_get_chunk(ram_key)
        # A stand-in kept in memory does not stand in the way of the real streets: whoever may ask for them does,
        # once the wait is over (the simulation and the look-ahead build chunks without asking, and theirs are kept).
        if hit is not None and not (live_osm and hit["obj"].get("stand_in") and _may_ask_again(chunk_key)):
            return _with_placed_vehicles(world, hit["obj"])

    cache_key_hash = hashlib.sha1(chunk_key.encode("utf-8")).hexdigest()[:16]
    if not use_default_vault:
        CHUNKS_DIR.mkdir(parents=True, exist_ok=True)
        cfile = CHUNKS_DIR / f"{cache_key_hash}.json"
    else:
        cfile = megaworld_storage.chunk_file_path(cache_key_hash)

    geom_data = None
    kept_made_up = None
    kept_old_real = None
    if cfile.is_file():
        try:
            loaded = json.loads(cfile.read_text(encoding="utf-8"))
            if isinstance(loaded, dict) and loaded.get("source") not in ("us_urban_grid_fallback", "us_zoned_urban_grid_v2"):
                if str(loaded.get("source") or "").startswith("us_"):
                    # A kept chunk of the made-up street grid (the older Colab jobs sent these back). It does not
                    # stand in the way of a pack or of real streets: it is used only if neither can be had.
                    kept_made_up = loaded
                elif _is_old_real(loaded):
                    # Real streets read from the map the older way (heights at random, big buildings missing):
                    # they are fetched again when that can be done, and used as they are when it cannot.
                    kept_old_real = loaded
                else:
                    geom_data = loaded
        except Exception:
            geom_data = None

    # A world pack comes before the chunk kept from an earlier live fetch: it is what was built for this place, and
    # only it has the real ground. Where the pack's own streets are the made-up grid (the outer cells of a city
    # pack), real streets still come first - kept from a live fetch, or fetched now - and stand on the pack's ground.
    try:
        pack_cell = megaworld_storage.lookup_world_pack_chunk(clat, clon, cx, cz, olat, olon)
    except Exception:
        pack_cell = None
    pack_ground = None
    if pack_cell:
        if str(pack_cell.get("geometry_source") or "").startswith("us_"):
            pack_ground = pack_cell.get("elevation") if isinstance(pack_cell.get("elevation"), dict) else None
            kept_made_up = pack_cell
        else:
            geom_data = pack_cell

    global _live_osm_down_until
    if not geom_data and live_osm and time.time() >= _live_osm_down_until:
        half = CHUNK_SIZE_M * 0.5
        lat_n, lon_w = world_sim.xz_to_latlon(cx - half, cz - half, olat, olon)
        lat_s, lon_e = world_sim.xz_to_latlon(cx + half, cz + half, olat, olon)
        south, north = min(lat_s, lat_n), max(lat_s, lat_n)
        west, east = min(lon_w, lon_e), max(lon_w, lon_e)
        fetch_lock = _chunk_fetch_lock(chunk_key)
        if fetch_lock.acquire(timeout=MAP_ASK_WAIT_S):          # one ask for a chunk at a time: a second one waits
            try:
                geom_data = _kept_real_chunk(cfile)             # ... and finds what the first one fetched
                if not geom_data:
                    _note_asked(chunk_key)
                    try:
                        geom_data = _fetch_osm_3d_chunk(south, west, north, east, olat, olon)
                        if geom_data:
                            if geom_data.get("source") == "openstreetmap_3d_live":
                                geom_data.setdefault("v", REAL_CHUNK_V)
                            try:
                                cfile.write_text(json.dumps(geom_data), encoding="utf-8")
                                megaworld_storage.mark_dirty()
                            except OSError:
                                pass
                    except MapBusy:
                        _note_asked(chunk_key, 0.0)             # it never got its turn: the next ask may try
                        geom_data = None
                    except Exception:
                        # No map server could be reached. Each try costs the whole wait, so the next minute's
                        # chunks go without asking.
                        _live_osm_down_until = time.time() + 60.0
                        geom_data = None
            finally:
                fetch_lock.release()

    if not geom_data:
        geom_data = kept_old_real
    if not geom_data:
        geom_data = kept_made_up
    if not geom_data:
        geom_data = _procedural_us_3d_chunk(cx, cz, olat, olon)
    elif "flora" not in geom_data or "guardrails" not in geom_data:
        seed = int(abs(round(olat * 1000 + ix_i * 17 + iz_i * 31)))
        so, fl, gr, cw, pc, tl = _synthesize_street_life(geom_data.get("roads") or [], geom_data.get("buildings") or [], seed, biome=biome)
        geom_data["world_objects"] = so
        geom_data["flora"] = fl
        geom_data["guardrails"] = gr
        geom_data["crosswalks"] = cw
        geom_data["parked_cars"] = pc
        geom_data["traffic_lanes"] = tl
        for bi_idx, b in enumerate(geom_data.get("buildings") or []):
            if "arch" not in b:
                b["arch"] = _building_architecture_details(biome, b.get("zone", "business"), float(b.get("height_m") or 12), bool(b.get("is_house")), bi_idx)
    if pack_ground and geom_data is not pack_cell:
        geom_data = {**geom_data, "elevation": pack_ground}
    geom_data = with_uniform_roads(geom_data)                   # every road the width of its class, whatever was kept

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
            # (a view that opens asks for 25 squares at once, and each would write the whole file again; what is
            # not written now is written with the next, and a square that was missed is listed when it is next seen)
            global _queue_saved_at
            if time.monotonic() - _queue_saved_at >= QUEUE_SAVE_S:
                _queue_saved_at = time.monotonic()
                _save_enrichments()

    roads_list = geom_data.get("roads") or []
    raw_buildings = geom_data.get("buildings") or []
    if roads_list and raw_buildings:
        raw_buildings = [b for b in raw_buildings if not road_runs_through(b, roads_list)]
    from . import inventory
    raw_buildings = inventory.with_details(raw_buildings)       # what agents found out about the real ones

    # Snap canonical venues & custom agent buildings inside this chunk onto road-cleared, properly zoned street lots!
    occupied_lots = []
    adopted_osm_ids = set()
    venue_placements = {}
    is_home_sector = str(geo.get("sector_id") or "").startswith("us-")
    if is_home_sector:
        for vid, vmeta in world_sim.CITY_VENUES.items():
            vx, vz = float(vmeta["x"]), float(vmeta["z"])
            if abs(vx - cx) <= CHUNK_SIZE_M * 0.52 and abs(vz - cz) <= CHUNK_SIZE_M * 0.52:
                vw, vd = float(vmeta.get("w") or 15.0), float(vmeta.get("d") or 12.0)
                vzone = vmeta.get("zone") or ("residential" if vmeta.get("owner") else "business")
                snapped = snap_building_to_zoned_lot(
                    vx, vz, vw, vd, zone_pref=vzone, roads=roads_list,
                    osm_buildings=raw_buildings, occupied_boxes=occupied_lots, max_search_m=75.0,
                )
                occupied_lots.append({"x": snapped["x"], "z": snapped["z"], "w": vw, "d": vd})
                if snapped.get("adopted_osm_id"):
                    adopted_osm_ids.add(snapped["adopted_osm_id"])
                venue_placements[vid] = snapped
                # kept, so that what is inside the building (its furniture) is worked out for where it stands
                world.setdefault("venue_placements", {})[vid] = {"x": snapped["x"], "z": snapped["z"], "door": snapped.get("door") or vmeta.get("door") or "south"}

    for cb in (world.get("buildings") or []):
        bx, bz = float(cb.get("x") or 0.0), float(cb.get("z") or 0.0)
        if abs(bx - cx) <= CHUNK_SIZE_M * 0.52 and abs(bz - cz) <= CHUNK_SIZE_M * 0.52:
            bw, bd = float(cb.get("w") or 13.0), float(cb.get("d") or 11.0)
            bzone = cb.get("zone") or ("residential" if cb.get("owner") else "business")
            snapped = snap_building_to_zoned_lot(
                bx, bz, bw, bd, zone_pref=bzone, roads=roads_list,
                osm_buildings=raw_buildings, occupied_boxes=occupied_lots, max_search_m=65.0,
            )
            cb["x"], cb["z"], cb["door"], cb["zone"] = snapped["x"], snapped["z"], snapped["door"], bzone
            occupied_lots.append({"x": snapped["x"], "z": snapped["z"], "w": bw, "d": bd})
            if snapped.get("adopted_osm_id"):
                adopted_osm_ids.add(snapped["adopted_osm_id"])

    town_lots, town_adopted = list(occupied_lots), set(adopted_osm_ids)      # what the agents' town stands on

    # Project any saved Real-Life Address Homes located inside this 320m chunk onto road-cleared residential lots!
    nearby_homes = megaworld_storage.list_real_homes(near_lat=clat, near_lon=clon, radius_km=0.35)
    chunk_real_homes = []
    for hm in nearby_homes:
        hx, hz = world_sim.latlon_to_xz(hm["lat"], hm["lon"], olat, olon)
        if abs(hx - cx) <= CHUNK_SIZE_M * 0.55 and abs(hz - cz) <= CHUNK_SIZE_M * 0.55:
            hw_m = float(hm.get("width_m") or 15.0)
            hd_m = float(hm.get("depth_m") or 12.5)
            snapped_hm = snap_building_to_zoned_lot(
                hx, hz, hw_m, hd_m, zone_pref="residential", roads=roads_list,
                osm_buildings=raw_buildings, occupied_boxes=occupied_lots, max_search_m=52.0,
            )
            occupied_lots.append({"x": snapped_hm["x"], "z": snapped_hm["z"], "w": hw_m, "d": hd_m})
            if snapped_hm.get("adopted_osm_id"):
                adopted_osm_ids.add(snapped_hm["adopted_osm_id"])
            chunk_real_homes.append({**hm, "x": snapped_hm["x"], "z": snapped_hm["z"], "door": snapped_hm["door"]})
            if hm.get("space_id"):
                world.setdefault("venue_placements", {})[str(hm["space_id"])] = {"x": snapped_hm["x"], "z": snapped_hm["z"], "door": snapped_hm["door"]}

    pre_elev = geom_data.get("elevation") if isinstance(geom_data.get("elevation"), dict) and geom_data["elevation"].get("heights") else None
    if pre_elev:
        anchor_asl = _pack_anchor_asl(olat, olon) if pre_elev.get("is_real_dem") else None
        elev_grid = _ground_from_anchor(pre_elev, terrain_params.get("base_asl_m", base_asl) if anchor_asl is None else anchor_asl)
        if geom_data.get("zones"):
            geom_data = {**geom_data, "zones": _water_with_ground(geom_data["zones"], pre_elev, elev_grid)}
        def _sample_y(wx, wz):
            heights = elev_grid["heights"]
            subs = max(1, int(elev_grid.get("subdivisions") or (len(heights) - 1)))
            half = CHUNK_SIZE_M * 0.5
            # a pack cell's ground lies round the cell's own middle (megaworld_storage.lookup_world_pack_chunk)
            gcx, gcz = float(elev_grid.get("cx", cx)), float(elev_grid.get("cz", cz))
            u = max(0.0, min(float(subs), ((float(wx) - (gcx - half)) / CHUNK_SIZE_M) * subs))
            v = max(0.0, min(float(subs), ((float(wz) - (gcz - half)) / CHUNK_SIZE_M) * subs))
            x0, z0 = int(math.floor(u)), int(math.floor(v))
            x1, z1 = min(subs, x0 + 1), min(subs, z0 + 1)
            tx, tz = u - x0, v - z0
            h00, h10 = float(heights[z0][x0]), float(heights[z0][x1])
            h01, h11 = float(heights[z1][x0]), float(heights[z1][x1])
            return (h00 * (1 - tx) + h10 * tx) * (1 - tz) + (h01 * (1 - tx) + h11 * tx) * tz
    else:
        elev_grid = build_chunk_elevation_grid(cx, cz, terrain_params, subdivisions=16 if mode_tag == "ultra" else 8)
        def _sample_y(wx, wz):
            return sample_terrain_elevation(wx, wz, terrain_params)

    home_lots = occupied_lots[len(town_lots):]
    def _stands_on(b, lots):
        return _boxes_overlap(b.get("cx", 0), b.get("cz", 0), float(b.get("span_x") or 12) * 0.7, float(b.get("span_z") or 10) * 0.7, lots, pad_m=1.5)

    out_buildings = []
    under_town = []          # the buildings of the place itself that the agents' town stands on: the view draws them when the town is hidden
    for b in raw_buildings:
        # Hide generic extruded OSM footprint directly underneath any walk-in Venue, Custom Building, or Real-Life Home!
        if b.get("id") in (adopted_osm_ids - town_adopted) or _stands_on(b, home_lots):
            continue
        covered = b.get("id") in town_adopted or _stands_on(b, town_lots)
        ov = overrides.get(b["id"])
        if isinstance(ov, dict):
            b = {**b, **{k: ov[k] for k in ("height_m", "wall_color", "roof_color", "name") if k in ov}}
        else:
            b = dict(b)
        bcx, bcz = float(b.get("cx") or 0.0), float(b.get("cz") or 0.0)
        b_gy = _sample_y(bcx, bcz)
        fp = b.get("footprint") or []
        min_corner_y = min((_sample_y(pt[0], pt[1]) for pt in fp[:8]), default=b_gy)
        b["ground_y"] = round(b_gy, 2)
        b["foundation_h"] = round(max(1.2, (b_gy - min_corner_y) + 1.4), 2)
        (under_town if covered else out_buildings).append(b)

    elevated_roads = []
    for rd in roads_list:
        rd_copy = dict(rd)
        pts = rd_copy.get("points") or rd_copy.get("pts") or []
        pts_3d = []
        max_grade = 0.0
        prev = None
        for pt in pts:
            px, pz = float(pt[0]), float(pt[1])
            py = round(_sample_y(px, pz), 2)
            pts_3d.append([px, pz, py])
            if prev is not None:
                horiz = math.hypot(px - prev[0], pz - prev[1])
                if horiz >= 1.0:
                    gr = abs(py - prev[2]) / horiz * 100.0
                    if gr > max_grade:
                        max_grade = gr
            prev = (px, pz, py)
        rd_copy["pts_3d"] = pts_3d
        rd_copy["max_grade_pct"] = round(max_grade, 1)
        elevated_roads.append(rd_copy)
    roads_list = elevated_roads

    flora_out = geom_data.get("flora") or []
    wobjs_out = geom_data.get("world_objects") or []
    if mode_tag == "fast":
        # Fast remote delivery mode: stream 100% of roads, buildings, guardrails, crosswalks & primary trees at ~50% smaller payload!
        flora_out = flora_out[::2]
        wobjs_out = wobjs_out[:60]

    # Nothing the manager adds itself stands in water (the rules are set out above `waterway_width_m`).
    zones_out = geom_data.get("zones") or []
    waterways_out = geom_data.get("waterways") or []
    parked_out = geom_data.get("parked_cars") or []
    made_up_streets = str(geom_data.get("geometry_source") or geom_data.get("source") or "").startswith("us_")
    made_up_water = terrain_params if (made_up_streets and not elev_grid.get("is_real_dem")) else None
    wet = water_test(zones_out, waterways_out, made_up_water)
    if wet:
        flora_out = [f for f in flora_out if not wet(float(f.get("x") or 0.0), float(f.get("z") or 0.0))]
        wobjs_out = [o for o in wobjs_out if not wet(float(o.get("x") or 0.0), float(o.get("z") or 0.0))]
        real_wet = water_test(zones_out, waterways_out)   # on made-up ground a road over water is a causeway: its cars stay
        if real_wet:
            parked_out = [c for c in parked_out if not real_wet(float(c.get("x") or 0.0), float(c.get("z") or 0.0))]
    if made_up_water:
        out_buildings = [b for b in out_buildings if not _box_in_made_up_water(b, made_up_water)]
        under_town = [b for b in under_town if not _box_in_made_up_water(b, made_up_water)]

    # The dressing of its streets (`cbm/dressing.py`): what a pack brought, or made here for a chunk that has none.
    from . import dressing as street_dress
    half_m = CHUNK_SIZE_M / 2.0
    dress = geom_data.get("dressing")
    if not (isinstance(dress, dict) and dress.get("v") == street_dress.DRESSING_VERSION) and mode_tag != "fast":
        dress = street_dress.street_dressing(
            roads_list, out_buildings, zones=zones_out, waterways=waterways_out, world_objects=list(wobjs_out) + list(extra_props),
            flora=flora_out, parked_cars=parked_out, crosswalks=geom_data.get("crosswalks") or [],
            seed=abs(ix_i * 31 + iz_i * 17), box=(cx - half_m, cz - half_m, cx + half_m, cz + half_m), wet=wet)
    dress = street_dress.settle_dressing(
        dress if mode_tag != "fast" else None, roads_list, out_buildings, wet=wet,
        taken_boxes=[(float(o.get("x") or 0.0), float(o.get("z") or 0.0), float(o.get("w") or 12.0) * 0.5, float(o.get("d") or 10.0) * 0.5)
                     for o in occupied_lots])

    tiles = aerial_tiles_for_box(cx, cz, olat, olon, span_m=CHUNK_SIZE_M, zoom=AERIAL_ZOOM)
    payload = {
        "ok": True,
        "chunk_key": chunk_key,
        "ix": ix_i,
        "iz": iz_i,
        "delivery_mode": mode_tag,
        "center": {"x": cx, "z": cz, "lat": clat, "lon": clon},
        "size_m": CHUNK_SIZE_M,
        "source": geom_data.get("source"),
        # a made-up block shown because the real streets of this place could not be had (yet): the view says so,
        # and asks again
        "stand_in": str(geom_data.get("geometry_source") or geom_data.get("source") or "").startswith("us_"),
        "vault_root": str(megaworld_storage.MEGAWORLD_ROOT),
        "biome": biome,
        "terrain_params": terrain_params,
        "elevation": elev_grid,
        "scenery_presets": list_scenery_presets(),
        "aerial_tiles": tiles,
        "buildings": out_buildings,
        "under_town": under_town,
        "roads": roads_list,
        "zones": zones_out,
        "waterways": waterways_out,
        "world_objects": wobjs_out,
        "flora": flora_out,
        "guardrails": geom_data.get("guardrails") or [],
        "crosswalks": geom_data.get("crosswalks") or [],
        "parked_cars": parked_out,
        "dressing": dress,
        "traffic_lanes": geom_data.get("traffic_lanes") or [],
        "real_homes": chunk_real_homes,
        "venue_placements": venue_placements,
        "extra_street_objects": extra_props,
        "enriched_by": enr.get("enriched_by") or [],
    }
    if use_default_vault:
        if payload["stand_in"]:
            # a stand-in built meanwhile does not take the place of the real chunk another ask has just kept
            kept_now = megaworld_storage.ram_cache_get_chunk(ram_key)
            if kept_now is not None and not kept_now["obj"].get("stand_in"):
                return _with_placed_vehicles(world, kept_now["obj"])
        entry = megaworld_storage.ram_cache_put_chunk(ram_key, payload)
        payload["digest"] = entry["digest"]
        megaworld_storage.record_chunk_in_manifest(
            chunk_key, clat, clon, biome["id"], len(out_buildings), len(roads_list), entry["digest"]
        )
    else:
        payload["digest"] = hashlib.sha1(chunk_key.encode("utf-8")).hexdigest()[:12]
    return _with_placed_vehicles(world, payload)


BATCH_WAIT_S = 4.5


def stream_chunk_batch(world, coords, known_digests=None, live_osm=True, delivery_mode="ultra", prefetch_outer=True):
    """Multi-Core CPU Parallel Chunk Batch Streamer with Digest Delta-Skipping & Background Ring Prefetch!"""
    known = known_digests if isinstance(known_digests, dict) else {}
    clean_coords = []
    seen = set()
    for item in (coords or [])[:25]:
        if isinstance(item, (list, tuple)) and len(item) >= 2:
            pair = (max(-30, min(30, int(item[0]))), max(-30, min(30, int(item[1]))))
            if pair not in seen:
                seen.add(pair)
                clean_coords.append(pair)
    if not clean_coords:
        clean_coords = [(0, 0)]

    t0 = time.perf_counter()
    futures = [
        (ix_c, iz_c, megaworld_storage.CPU_STREAM_POOL.submit(stream_chunk, world, ix_c, iz_c, live_osm, delivery_mode))
        for (ix_c, iz_c) in clean_coords
    ]
    chunks_out = []
    unchanged_keys = []
    active_biome = None
    # The whole batch waits this long, not each chunk of it. A chunk whose real streets have not come by then goes
    # out as a stand-in (marked so); its fetch goes on, and the view gets the real one when it asks again.
    deadline = time.perf_counter() + BATCH_WAIT_S
    for ix_c, iz_c, fut in futures:
        try:
            chk = fut.result(timeout=max(0.05, deadline - time.perf_counter()))
        except Exception:
            chk = stream_chunk(world, ix_c, iz_c, live_osm=False, delivery_mode=delivery_mode)
        if not active_biome and chk.get("biome"):
            active_biome = chk["biome"]
        ck = chk["chunk_key"]
        dig = chk.get("digest", "")
        if dig and known.get(ck) == dig:
            unchanged_keys.append(ck)
        else:
            chunks_out.append(chk)

    # Asynchronous background CPU+RAM lookahead prefetch onto D:\ for neighboring ring chunks!
    if prefetch_outer and CHUNKS_DIR == megaworld_storage.CHUNKS_VAULT_DIR and clean_coords:
        c0x, c0z = clean_coords[0]
        outer = [
            (c0x + dx, c0z + dz)
            for dx in range(-2, 3) for dz in range(-2, 3)
            if (c0x + dx, c0z + dz) not in seen
        ][:12]
        def _bg_prefetch():
            for ox, oz in outer:
                try:
                    # (built without asking the map: the view asks for their real streets when it gets there)
                    stream_chunk(world, ox, oz, live_osm=False, delivery_mode="ultra")
                    with megaworld_storage._ram_lock:
                        megaworld_storage._ram_stats["prefetched_chunks"] += 1
                except Exception:
                    pass
        megaworld_storage.CPU_STREAM_POOL.submit(_bg_prefetch)

    geo = world.get("geo_anchor") or world_sim.default_geo_anchor()
    live_wx = fetch_live_regional_weather(geo.get("origin_lat", 25.765), geo.get("origin_lon", -80.1918), allow_network=live_osm)
    world["live_weather"] = live_wx
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return {
        "ok": True,
        "delivery_mode": delivery_mode,
        "elapsed_ms": elapsed_ms,
        "cpu_workers": megaworld_storage._HW_SPEC["worker_threads"],
        "biome": active_biome,
        "scenery_presets": list_scenery_presets(),
        "scenery_override": world.get("scenery_override", "auto_regional"),
        "terrain_relief_scale": world.get("terrain_relief_scale", 1.0),
        "live_weather": live_wx,
        "chunks": chunks_out,
        "unchanged": unchanged_keys,
        # whether a map server can be asked now: with stand-ins on show, the view says which of the two it is
        "map_ready": bool(live_osm) and time.time() >= _live_osm_down_until and map_servers_ready(),
    }


def prefetch_sector_to_d_drive(world, center_ix=0, center_iz=0, radius_chunks=2, live_osm=False):
    """Fan out across all host PC CPU worker threads to pre-build & persist an entire US sector onto D:\\ & Hot RAM!"""
    t0 = time.perf_counter()
    coords = [
        (int(center_ix) + dx, int(center_iz) + dz)
        for dx in range(-int(radius_chunks), int(radius_chunks) + 1)
        for dz in range(-int(radius_chunks), int(radius_chunks) + 1)
    ]
    futs = [megaworld_storage.CPU_STREAM_POOL.submit(stream_chunk, world, ix_c, iz_c, live_osm, "ultra") for (ix_c, iz_c) in coords]
    built = 0
    bldgs_total = 0
    for f in futs:
        c = f.result(timeout=20.0)
        built += 1
        bldgs_total += len(c.get("buildings") or [])
    megaworld_storage.sync_world_state_to_d_drive(world, canonical_venues=world_sim.CITY_VENUES, force=True)
    return {
        "ok": True,
        "chunks_cached": built,
        "buildings_cached": bldgs_total,
        "coverage_km2": round((built * (CHUNK_SIZE_M ** 2)) / 1_000_000.0, 2),
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
        "cpu_workers": megaworld_storage._HW_SPEC["worker_threads"],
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
                        settle="street" if obj["kind"] in world_sim.PROP_RULES else "clear",
                    )
                    if not prop:                                # no clear place by a street for it
                        continue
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
    megaworld_storage.ram_cache_invalidate_prefix(ck)
    return {
        "chunk_key": ck,
        "overrides_applied": len(building_overrides or {}),
        "street_objects_added": added_objs,
        "enriched_by": rec["enriched_by"],
        "note": str(note or "")[:140],
    }

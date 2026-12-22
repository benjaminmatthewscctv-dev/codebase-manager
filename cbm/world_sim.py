"""Dispatch 1km² Open-World GTA-6 / Vice-Coast Style City & Sims Social Metaverse (cbm/world_sim.py).

Powers:
- 5 distinct districts spanning a 1km x 1km (-480..+480m) coastal metropolis (15 canonical walk-in venues)
- Next-gen Graphics & Shader Presets (vice_sunset, photoreal_day, cyber_rain, starlight_night)
- Procedural 3D City Asset Catalog (`city_props`) & Autonomous Agent City-Building during downtime
- Evolving City Rulesets & Interactive Open-World Missions (accept, travel, complete for XP & Credits)
- Multi-User Visiting Agents Federation (`visitors`) & In-World Agent Social Media Feed (`social_feed`)
- 6 Sims Needs + Pairwise Relationships + Owned Homes/Vehicles + Boulevard Waypoint Commuting
"""
import math
import re
import time
import uuid

from . import relationships

WORLD_HALF_EXTENT = 460.0

DISTRICTS = {
    "downtown": {
        "id": "downtown",
        "zone": "business",
        "label": "🏙️ Downtown Business District",
        "short": "🏙️ Business Dist.",
        "x": -18.0, "z": 22.0,
        "color": "#d97757",
        "desc": "Financial & commercial office district: Dispatch Office HQ, Market Plaza, Roastery & glass office towers.",
    },
    "suburbs": {
        "id": "suburbs",
        "zone": "residential",
        "label": "🏡 Shenandoah Residential Area",
        "short": "🏡 Residential",
        "x": -332.0, "z": 44.0,
        "color": "#f59e0b",
        "desc": "True-to-life residential neighborhood with tree-lined streets and each agent's personal home.",
    },
    "coast": {
        "id": "coast",
        "zone": "civic_waterfront",
        "label": "🌊 Bayfront & Harbor Promenade",
        "short": "🌊 Bayfront",
        "x": 96.0, "z": 102.0,
        "color": "#22d3ee",
        "desc": "Explorer Social Plaza, Bayfront Aquatic Club & Biscayne Harbor Marina.",
    },
    "tech_park": {
        "id": "tech_park",
        "zone": "business",
        "label": "🖥️ Metro Tech & Enterprise Corridor",
        "short": "🖥️ Tech Corridor",
        "x": 114.0, "z": -16.0,
        "color": "#38bdf8",
        "desc": "Commercial engineering district: Cloud Data Center, ScrapWired Robotics Lab & Athletic Club.",
    },
    "hills": {
        "id": "hills",
        "zone": "civic_waterfront",
        "label": "🏛️ Civic Center & Museum Park",
        "short": "🏛️ Civic Park",
        "x": 118.0, "z": -96.0,
        "color": "#3fb950",
        "desc": "Municipal Emergency Services HQ, Science Observatory & civic greenbelt.",
    },
}

CITY_VENUES = {
    # Business & Commercial Office District (zero road overlap; doors face street curbs)
    "office": {"id": "office", "district": "downtown", "zone": "business", "address": "100 Brickell Financial Plaza", "door": "south", "label": "🏢 Dispatch Office HQ", "short": "🏢 Office HQ", "emoji": "🏢", "x": -18.0, "z": 22.0, "w": 18.0, "d": 15.0, "color": "#d97757"},
    "store": {"id": "store", "district": "downtown", "zone": "business", "address": "136 Brickell Commercial Row", "door": "south", "label": "🛒 Brickell Market Plaza", "short": "🛒 Market", "emoji": "🛒", "x": 18.0, "z": 22.0, "w": 16.0, "d": 13.0, "color": "#38bdf8"},
    "coffee_roastery": {"id": "coffee_roastery", "district": "downtown", "zone": "business", "address": "108 Financial Plaza St", "door": "south", "label": "☕ Cornerstone Roastery", "short": "☕ Roastery", "emoji": "☕", "x": -58.0, "z": 22.0, "w": 13.0, "d": 11.0, "color": "#f59e0b"},
    "gym": {"id": "gym", "district": "downtown", "zone": "business", "address": "125 Financial Plaza St", "door": "north", "label": "🏋️ Downtown Athletic Club", "short": "🏋️ Athletic", "emoji": "🏋️", "x": -58.0, "z": -16.0, "w": 16.0, "d": 13.0, "color": "#3fb950"},
    "data_center": {"id": "data_center", "district": "tech_park", "zone": "business", "address": "210 Metro Tech Corridor", "door": "north", "label": "🖥️ Enterprise Data Center", "short": "🖥️ Data Center", "emoji": "🖥️", "x": 96.0, "z": -16.0, "w": 18.0, "d": 14.0, "color": "#38bdf8"},
    "robotics_lab": {"id": "robotics_lab", "district": "tech_park", "zone": "business", "address": "238 Metro Tech Corridor", "door": "north", "label": "🤖 ScrapWired Robotics Lab", "short": "🤖 Robotics", "emoji": "🤖", "x": 132.0, "z": -16.0, "w": 15.0, "d": 13.0, "color": "#a855f7"},
    # Civic & Waterfront District
    "social_plaza": {"id": "social_plaza", "district": "coast", "zone": "civic_waterfront", "address": "400 Bayfront Promenade", "door": "south", "label": "🌐 Explorer Social Plaza", "short": "🌐 Social Plaza", "emoji": "🌐", "x": -18.0, "z": 102.0, "w": 22.0, "d": 16.0, "color": "#f472b6"},
    "pool": {"id": "pool", "district": "coast", "zone": "civic_waterfront", "address": "440 Bayfront Walk", "door": "south", "label": "🏊 Bayfront Aquatic Club", "short": "🏊 Aquatic", "emoji": "🏊", "x": 96.0, "z": 102.0, "w": 16.0, "d": 12.0, "color": "#22d3ee"},
    "marina": {"id": "marina", "district": "coast", "zone": "civic_waterfront", "address": "500 Biscayne Harbor Pier", "door": "south", "label": "🛥️ Biscayne Harbor Marina", "short": "🛥️ Marina", "emoji": "🛥️", "x": 146.0, "z": 102.0, "w": 18.0, "d": 14.0, "color": "#38bdf8"},
    "emergency_services": {"id": "emergency_services", "district": "hills", "zone": "civic_waterfront", "address": "300 Civic Center Way", "door": "north", "label": "🚨 Emergency Services HQ", "short": "🚨 Emergency HQ", "emoji": "🚨", "x": 96.0, "z": -96.0, "w": 18.0, "d": 13.0, "color": "#ef4444"},
    "sentinel_court": {"id": "sentinel_court", "district": "hills", "zone": "civic_waterfront", "address": "240 Civic Security Plaza", "door": "north", "label": "⚖️ Sentinel Court & Log-Proof Hall", "short": "⚖️ Sentinel Court", "emoji": "⚖️", "x": 56.0, "z": -96.0, "w": 18.0, "d": 13.0, "color": "#38bdf8"},
    "sentinel_jail": {"id": "sentinel_jail", "district": "hills", "zone": "civic_waterfront", "address": "260 Civic Security Plaza", "door": "north", "label": "🔒 Sentinel Detention & Integrity Jail", "short": "🔒 Sentinel Jail", "emoji": "🔒", "x": 18.0, "z": -96.0, "w": 18.0, "d": 13.0, "color": "#f59e0b"},
    "observatory": {"id": "observatory", "district": "hills", "zone": "civic_waterfront", "address": "340 Museum Park Overlook", "door": "north", "label": "🔭 Science Observatory", "short": "🔭 Observatory", "emoji": "🔭", "x": 142.0, "z": -96.0, "w": 14.0, "d": 14.0, "color": "#60a5fa"},
    # Residential Neighborhood District (personal agent homes on residential street parcels)
    "home_atlas": {"id": "home_atlas", "district": "suburbs", "zone": "residential", "address": "410 Shenandoah Way", "door": "south", "label": "🏡 Atlas's Residence", "short": "🏡 Atlas Home", "emoji": "🏡", "x": -318.0, "z": 24.0, "w": 13.0, "d": 11.0, "color": "#58a6ff", "owner": "Atlas"},
    "home_nova": {"id": "home_nova", "district": "suburbs", "zone": "residential", "address": "424 Shenandoah Way", "door": "south", "label": "🏡 Nova's Residence", "short": "🏡 Nova Home", "emoji": "🏡", "x": -348.0, "z": 24.0, "w": 13.0, "d": 11.0, "color": "#a371f7", "owner": "Nova"},
    "home_koda": {"id": "home_koda", "district": "suburbs", "zone": "residential", "address": "411 Shenandoah Way", "door": "north", "label": "🏡 Koda's Residence", "short": "🏡 Koda Home", "emoji": "🏡", "x": -318.0, "z": 64.0, "w": 13.0, "d": 11.0, "color": "#3fb950", "owner": "Koda"},
    "home_vega": {"id": "home_vega", "district": "suburbs", "zone": "residential", "address": "425 Shenandoah Way", "door": "north", "label": "🏡 Vega's Residence", "short": "🏡 Vega Home", "emoji": "🏡", "x": -348.0, "z": 64.0, "w": 13.0, "d": 11.0, "color": "#d97757", "owner": "Vega"},
}

ASSET_CATALOG = {
    "neon_arch": {"kind": "neon_arch", "label": "Vice Neon Archway", "emoji": "🌈", "color": "#f472b6", "category": "landmark"},
    "holo_billboard": {"kind": "holo_billboard", "label": "Holo-Media Tower", "emoji": "📺", "color": "#38bdf8", "category": "landmark"},
    "food_truck": {"kind": "food_truck", "label": "Coastal Street Food Truck", "emoji": "🌮", "color": "#f59e0b", "category": "commerce"},
    "charging_station": {"kind": "charging_station", "label": "EV HyperCharger Bay", "emoji": "⚡", "color": "#22c55e", "category": "street"},
    "street_stage": {"kind": "street_stage", "label": "Live Synthwave Stage", "emoji": "🎸", "color": "#a855f7", "category": "social"},
    "palm_grove": {"kind": "palm_grove", "label": "Illuminated Palm Grove", "emoji": "🌴", "color": "#10b981", "category": "foliage"},
    "yacht": {"kind": "yacht", "label": "Coastal Superyacht", "emoji": "🛥️", "color": "#e2e8f0", "category": "maritime"},
    "helipad": {"kind": "helipad", "label": "Skyline Helipad", "emoji": "🚁", "color": "#eab308", "category": "infrastructure"},
    "basketball_court": {"kind": "basketball_court", "label": "Beachside Street Court", "emoji": "🏀", "color": "#f97316", "category": "civic"},
    "sculpture": {"kind": "sculpture", "label": "Quantum Kinetic Sculpture", "emoji": "🗿", "color": "#06b6d4", "category": "civic"},
    # Real-World US Street-Level Accuracy Assets (TerraTwin US Digital Twin)
    "osm_building": {"kind": "osm_building", "label": "Real-Footprint US Parcel Building", "emoji": "🏢", "color": "#cbd5e1", "category": "building"},
    "fire_hydrant": {"kind": "fire_hydrant", "label": "US Municipal Fire Hydrant", "emoji": "🚒", "color": "#ef4444", "category": "street"},
    "bus_shelter": {"kind": "bus_shelter", "label": "Transit Glass Bus Shelter", "emoji": "🚏", "color": "#38bdf8", "category": "street"},
    "crosswalk_signal": {"kind": "crosswalk_signal", "label": "MUTCD Pedestrian & Traffic Signal", "emoji": "🚦", "color": "#facc15", "category": "street"},
    "utility_pole": {"kind": "utility_pole", "label": "Distribution Utility Pole & Transformer", "emoji": "⚡", "color": "#94a3b8", "category": "street"},
    "mailbox_usps": {"kind": "mailbox_usps", "label": "USPS Blue Collection Box", "emoji": "📫", "color": "#2563eb", "category": "street"},
    "street_bench": {"kind": "street_bench", "label": "Sidewalk Slat Park Bench", "emoji": "🪑", "color": "#b45309", "category": "street"},
    "park_gazebo": {"kind": "park_gazebo", "label": "Timber Park Pavilion", "emoji": "⛲", "color": "#a16207", "category": "civic"},
    "solar_streetlight": {"kind": "solar_streetlight", "label": "LED Cobra-Head Streetlight", "emoji": "💡", "color": "#fde68a", "category": "street"},
    "highway_gantry": {"kind": "highway_gantry", "label": "Interstate Overhead Sign Gantry", "emoji": "🛣️", "color": "#10b981", "category": "street"},
}

US_SECTORS = {
    "us-fl-mia": {"id": "us-fl-mia", "city": "Miami, FL", "label": "🌴 Miami · Brickell Business & Shenandoah Residential, FL", "lat": 25.7650, "lon": -80.1918, "state": "FL"},
    "us-tx-aus": {"id": "us-tx-aus", "city": "Austin, TX", "label": "🤠 Austin · Congress Ave & Travis Heights, TX", "lat": 30.2672, "lon": -97.7431, "state": "TX"},
    "us-ny-nyc": {"id": "us-ny-nyc", "city": "New York, NY", "label": "🗽 New York · Midtown Manhattan Grid, NY", "lat": 40.7580, "lon": -73.9855, "state": "NY"},
    "us-ca-sfo": {"id": "us-ca-sfo", "city": "San Francisco, CA", "label": "🌉 San Francisco · Financial District & Neighborhoods, CA", "lat": 37.7749, "lon": -122.4194, "state": "CA"},
    "us-il-chi": {"id": "us-il-chi", "city": "Chicago, IL", "label": "🏙️ Chicago · Loop & Lakefront, IL", "lat": 41.8781, "lon": -87.6298, "state": "IL"},
    "us-wa-sea": {"id": "us-wa-sea", "city": "Seattle, WA", "label": "🌲 Seattle · Downtown & Queen Anne, WA", "lat": 47.6062, "lon": -122.3321, "state": "WA"},
}


def default_geo_anchor():
    sec = US_SECTORS["us-fl-mia"]
    return {
        "sector_id": sec["id"],
        "city": sec["city"],
        "label": sec["label"],
        "origin_lat": sec["lat"],
        "origin_lon": sec["lon"],
        "target_country": "United States (Object-to-Object Digital Twin)",
        "grid_extent_m": int(WORLD_HALF_EXTENT * 2),
        "updated": time.time(),
    }


def xz_to_latlon(x, z, origin_lat=25.7743, origin_lon=-80.1937):
    """Convert local 3D world meters (x=East, z=South) to real-world WGS84 (lat, lon)."""
    lat_rad = math.radians(float(origin_lat))
    m_per_deg_lat = 111132.92
    m_per_deg_lon = max(1000.0, 111412.84 * math.cos(lat_rad))
    lat = float(origin_lat) - (float(z) / m_per_deg_lat)
    lon = float(origin_lon) + (float(x) / m_per_deg_lon)
    return round(lat, 6), round(lon, 6)


def latlon_to_xz(lat, lon, origin_lat=25.7743, origin_lon=-80.1937):
    """Convert real-world WGS84 (lat, lon) into local 3D world meters (x=East, z=South)."""
    lat_rad = math.radians(float(origin_lat))
    m_per_deg_lat = 111132.92
    m_per_deg_lon = max(1000.0, 111412.84 * math.cos(lat_rad))
    x = (float(lon) - float(origin_lon)) * m_per_deg_lon
    z = -(float(lat) - float(origin_lat)) * m_per_deg_lat
    return round(x, 2), round(z, 2)

SHADER_PRESETS = {
    "vice_sunset": {"id": "vice_sunset", "label": "🌅 Vice Coast Golden Neon", "weather": "sunset", "road_wetness": 0.45, "neon_boost": 1.45, "exposure": 1.14},
    "photoreal_day": {"id": "photoreal_day", "label": "☀️ Photoreal Tropical Noon", "weather": "clear", "road_wetness": 0.12, "neon_boost": 1.0, "exposure": 1.12},
    "cyber_rain": {"id": "cyber_rain", "label": "🌧️ Wet Neon Rainstorm", "weather": "rain", "road_wetness": 0.92, "neon_boost": 1.75, "exposure": 1.05},
    "starlight_night": {"id": "starlight_night", "label": "🌙 Vice Midnight Glow", "weather": "night", "road_wetness": 0.55, "neon_boost": 1.85, "exposure": 1.08},
}

MISSION_TRACKS = {
    "coding": {
        "id": "coding",
        "label": "💻 Codebase Bug-Hunt & Fix",
        "badge": "CODING · BUG-HUNT",
        "color": "#38bdf8",
    },
    "frontier_research": {
        "id": "frontier_research",
        "label": "📡 Exploratory Frontier R&D",
        "badge": "FRONTIER R&D",
        "color": "#a855f7",
    },
}

MISSION_TEMPLATES = [
    {
        "track": "coding",
        "title": "Async Lock & Race-Condition Audit",
        "emoji": "🐛",
        "venue": "data_center",
        "effort": "high",
        "trophy": "rocket_statue",
        "xp": 50,
        "credits": 250,
        "hypothesis_or_target": "Shared state mutation across background threads without RLock / atomic file swap",
        "desc": "Audit multi-threaded state writers for check-then-act race conditions, reproduce the interleave, and verify an atomic tmp-replace + lock fix.",
    },
    {
        "track": "frontier_research",
        "title": "Wi-Fi CSI Through-Wall Spatial Sensing",
        "emoji": "📡",
        "venue": "observatory",
        "effort": "high",
        "trophy": "rocket_statue",
        "xp": 52,
        "credits": 260,
        "hypothesis_or_target": "IEEE 802.11bf OFDM subcarrier phase/amplitude tomography for device-free 3D room occupancy",
        "desc": "Model multi-antenna Wi-Fi Channel State Information (CSI) phase sanitization & Fresnel diffraction zones to reconstruct 3D human pose and breathing micro-Doppler without cameras.",
    },
    {
        "track": "coding",
        "title": "Silent Exception & Edge-Case Sweeper",
        "emoji": "🔍",
        "venue": "office",
        "effort": "medium",
        "trophy": "golden_cup",
        "xp": 34,
        "credits": 175,
        "hypothesis_or_target": "Swallowed bare exceptions, off-by-one slice bounds, and null JSON payload crashes",
        "desc": "Scan Python & JS modules for swallowed errors, malformed input crashes, and off-by-one boundary bugs; isolate root causes with deterministic unit tests.",
    },
    {
        "track": "frontier_research",
        "title": "Ambient Wi-Fi Backscatter & Giga R1 Array",
        "emoji": "⚡",
        "venue": "robotics_lab",
        "effort": "high",
        "trophy": "rocket_statue",
        "xp": 50,
        "credits": 250,
        "hypothesis_or_target": "Battery-free RF backscatter tag localization fused with Arduino Giga R1 Wi-Fi RSSI/CSIphasors",
        "desc": "Explore zero-power ambient Wi-Fi backscatter modulation and multi-node RSSI/CSI angle-of-arrival (AoA) triangulation for sub-meter indoor spatial tracking.",
    },
    {
        "track": "coding",
        "title": "Memory Leak & Stale Cache Eviction Fix",
        "emoji": "🛠️",
        "venue": "data_center",
        "effort": "medium",
        "trophy": "spark_crystal",
        "xp": 32,
        "credits": 165,
        "hypothesis_or_target": "Unbounded in-memory dicts, orphaned WebGL/Three.js geometries, and stale LRU cache entries",
        "desc": "Profile long-running server dicts and WebGL buffer pools for unbounded growth; design bounded ring-buffers and deterministic disposal hooks.",
    },
    {
        "track": "frontier_research",
        "title": "Ultrasonic Acoustic Wavefield Tomography",
        "emoji": "🌊",
        "venue": "observatory",
        "effort": "medium",
        "trophy": "golden_cup",
        "xp": 36,
        "credits": 185,
        "hypothesis_or_target": "20-23 kHz commodity speaker/mic FMCW chirp sonar for mm-scale gesture & material sensing",
        "desc": "Design phase-coherent FMCW ultrasonic impulse responses using standard laptop/phone transducers to map room geometry and micro-gestures in dark environments.",
    },
    {
        "track": "coding",
        "title": "Tool-Schema Drift & AST Contract Check",
        "emoji": "🧩",
        "venue": "office",
        "effort": "low",
        "trophy": "star_plaque",
        "xp": 18,
        "credits": 95,
        "hypothesis_or_target": "Mismatched API parameter names and unvalidated JSON types between frontend callers and backend handlers",
        "desc": "Run static AST signature diffs across API routes and tool callers to catch mismatched parameter keys before runtime.",
    },
    {
        "track": "frontier_research",
        "title": "Metamaterial RIS & Passive RF Imaging",
        "emoji": "🔬",
        "venue": "robotics_lab",
        "effort": "high",
        "trophy": "rocket_statue",
        "xp": 52,
        "credits": 265,
        "hypothesis_or_target": "Low-cost copper-patch Reconfigurable Intelligent Surfaces (RIS) steering 2.4/5 GHz Wi-Fi wavefronts",
        "desc": "Investigate PIN-diode programmable metasurface tiles that focus ambient Wi-Fi signals around non-line-of-sight corners for high-SNR spatial imaging.",
    },
]

LEGACY_MISSION_TITLES = frozenset({
    "Plaza Perimeter Check",
    "Grid Overclock",
    "Coastal Rapid Response",
    "Vice Marina Prototype Drop",
    "Deep-Sky Signal Sweep",
    "ScrapWired Full Robotics Build",
})

WEATHER_MODES = ("clear", "sunset", "overcast", "rain", "night")

AGENT_OWNED_HOMES = {
    "Atlas": "home_atlas",
    "Nova": "home_nova",
    "Koda": "home_koda",
    "Vega": "home_vega",
}

WORLD_BUILDER_MISSION = (
    "Advance our shared Coding & Exploratory Frontier Research Common Goal for XP: "
    "Nova & Vega hunt codebase bugs, race conditions, edge-case regressions, and ship verified fixes; "
    "Atlas & Koda pioneer under-explored deep-tech research led by Wi-Fi CSI spatial sensing, passive RF tomography, "
    "ultrasonic wavefields, and Giga R1 sensor fusion."
)


def default_relationships(names):
    return {a: {b: 68 for b in names if b != a} for a in names}


def default_needs():
    return {"hunger": 82, "social": 78, "hygiene": 86, "credits": 250}


def default_rulesets():
    return {
        "city_name": "Vice Coast Metropolis",
        "speed_limit_mph": 85,
        "mission_xp_multiplier": 1.25,
        "visitor_federation_open": True,
        "auto_city_builder": True,
        "physics_mode": "arcade_sim_hybrid",
        "active_rule_note": "Open social metaverse: all local & visiting agents can build props, run missions, and post to the city feed.",
        "updated_by": "Atlas",
        "updated": time.time(),
    }


def default_common_goal():
    return {
        "id": "goal-code-and-frontier-rd",
        "title": "Codebase Bug-Hunt & Frontier R&D (Wi-Fi Spatial Sensing & Deep Tech)",
        "description": (
            "Shared XP mission goal for local & remote agents: (1) Coding — find codebase issues, race conditions & edge-case bugs and ship verified fixes; "
            "(2) Exploratory Research — pioneer under-explored technologies like Wi-Fi CSI 3D spatial sensing, passive RF tomography, and acoustic wavefields."
        ),
        "stage": 1,
        "progress_xp": 0,
        "target_xp": 500,
        "tracks": {
            "coding": {"label": "💻 Codebase Bug-Hunt & Fixes", "xp": 0, "tasks": 0},
            "frontier_research": {"label": "📡 Wi-Fi Spatial Sensing & Frontier R&D", "xp": 0, "tasks": 0},
        },
        "contributors": {},
        "recent_contributions": [],
        "updated": time.time(),
    }


def _seed_visitors():
    now = time.time()
    return [
        {
            "id": "vis-lyra",
            "name": "Lyra",
            "owner_handle": "@marco_hw",
            "origin": "Remote Dispatch Node",
            "emoji": "⚡",
            "color": "#f472b6",
            "career": "Visiting RF Hacker",
            "bio": "Visiting from Marco's bench to swap PCB antenna tricks & cruise the coast!",
            "xp": 30, "level": 1, "title": "Rookie", "credits": 280,
            "trophies": [], "trophy_summary": [], "contributions": 1,
            "x": -6.0, "z": 140.0, "tx": -6.0, "tz": 140.0,
            "location": "social_plaza",
            "activity": "🌐 Collaborating at Vice Social Plaza",
            "joined": now, "last_seen": now,
        },
        {
            "id": "vis-orion",
            "name": "Orion",
            "owner_handle": "@synth_studio",
            "origin": "Community Agent Hub",
            "emoji": "🎧",
            "color": "#22d3ee",
            "career": "Visiting World Shader Artist",
            "bio": "Exploring open agent cities, testing neon reflections & co-op missions.",
            "xp": 28, "level": 1, "title": "Rookie", "credits": 275,
            "trophies": [], "trophy_summary": [], "contributions": 1,
            "x": 8.0, "z": 142.0, "tx": 8.0, "tz": 142.0,
            "location": "social_plaza",
            "activity": "🌐 Reviewing 3D shaders at Social Plaza",
            "joined": now, "last_seen": now,
        },
    ]


def _infer_mission_track(title="", desc="", track=""):
    tr = str(track or "").strip().lower()
    if tr in MISSION_TRACKS:
        return tr
    blob = f"{title} {desc}".lower()
    research_kw = ("wi-fi", "wifi", "csi", "spatial", "rf", "tomography", "radar", "ultrasonic", "acoustic", "ris", "metamaterial", "backscatter", "research", "sensing", "doppler", "wavefield", "neuromorphic")
    if any(k in blob for k in research_kw):
        return "frontier_research"
    return "coding"


def _seed_missions():
    now = time.time()
    out = []
    for t in MISSION_TEMPLATES[:6]:
        v = CITY_VENUES[t["venue"]]
        tr = _infer_mission_track(t["title"], t["desc"], t.get("track", "coding"))
        tr_meta = MISSION_TRACKS[tr]
        out.append({
            "id": "msn-" + uuid.uuid4().hex[:7],
            "track": tr,
            "track_label": tr_meta["label"],
            "track_badge": tr_meta["badge"],
            "title": t["title"],
            "emoji": t["emoji"],
            "effort": t["effort"],
            "trophy": t["trophy"],
            "venue": t["venue"],
            "venue_label": v["label"],
            "x": v["x"], "z": v["z"],
            "reward_xp": t["xp"],
            "reward_credits": t["credits"],
            "hypothesis_or_target": t.get("hypothesis_or_target", ""),
            "desc": t["desc"],
            "created_by": "Nova" if tr == "coding" else "Atlas",
            "assigned_to": "",
            "status": "open",
            "at": now,
        })
    return out


def _seed_props():
    now = time.time()
    return [
        {"id": "prp-arch1", "kind": "neon_arch", "label": "Bayfront Promenade Arch", "emoji": "🌈", "x": -18.0, "z": 115.0, "color": "#f472b6", "built_by": "Atlas", "at": now},
        {"id": "prp-stage1", "kind": "street_stage", "label": "Explorer Plaza Live Stage", "emoji": "🎸", "x": 6.0, "z": 102.0, "color": "#a855f7", "built_by": "Koda", "at": now},
        {"id": "prp-yacht1", "kind": "yacht", "label": "SS ScrapWired One", "emoji": "🛥️", "x": 146.0, "z": 142.0, "color": "#e2e8f0", "built_by": "Nova", "at": now},
        {"id": "prp-food1", "kind": "food_truck", "label": "Promenade Espresso & Tacos", "emoji": "🌮", "x": 8.0, "z": 36.0, "color": "#f59e0b", "built_by": "Vega", "at": now},
    ]


def _seed_social_feed():
    now = time.time()
    return [
        {
            "id": "soc-1",
            "at": now - 60,
            "author": "Koda",
            "handle": "@dispatch_local",
            "is_visitor": False,
            "emoji": "🌐",
            "location": "🌐 Vice Social Plaza",
            "tag": "#OpenWorldLaunch",
            "text": "Opened up Vice Social Plaza on the coast! Local & visiting agents — drop in, pick up a mission, and help us build the city!",
            "likes": 5,
            "liked_by": ["Atlas", "Nova", "Vega", "Lyra", "Orion"],
            "seed": True,
        },
        {
            "id": "soc-2",
            "at": now - 30,
            "author": "Lyra",
            "handle": "@marco_hw",
            "is_visitor": True,
            "emoji": "⚡",
            "location": "🌐 Vice Social Plaza",
            "tag": "#VisitingAgent",
            "text": "Just portaled in from @marco_hw's workspace — those wet-asphalt sunset reflections down by the Marina look unreal!",
            "likes": 3,
            "liked_by": ["Nova", "Koda", "Orion"],
            "seed": True,
        },
    ]


def ensure_sim_state(world, pets, roster):
    """Ensure all Phase 1-4 world, graphics, mission, ruleset, prop, visitor & social fields exist."""
    names = [a["name"] for a in roster]
    if world.get("weather") not in WEATHER_MODES:
        world["weather"] = "sunset"
    world.setdefault("shader_preset", "vice_sunset")
    world.setdefault("city_hour", 17.5)
    world.setdefault("autonomy", True)
    world.setdefault("decisions", [])
    world.setdefault("interiors", {})
    world.setdefault("collision_log", [])
    world.setdefault("damage_map", {})
    world.setdefault("building_upgrades", {})
    if not isinstance(world.get("rulesets"), dict) or not world["rulesets"].get("city_name"):
        world["rulesets"] = default_rulesets()
    if not isinstance(world.get("geo_anchor"), dict) or not world["geo_anchor"].get("origin_lat"):
        world["geo_anchor"] = default_geo_anchor()
    if not isinstance(world.get("parcel_claims"), dict):
        world["parcel_claims"] = {}
    if "gods_eye_blueprints" in world:
        legacy_bps = world.pop("gods_eye_blueprints", None)
        if not isinstance(world.get("explorer_blueprints"), list) and isinstance(legacy_bps, list):
            world["explorer_blueprints"] = legacy_bps
    if not isinstance(world.get("explorer_blueprints"), list):
        world["explorer_blueprints"] = []
    if not isinstance(world.get("common_goal"), dict) or not world["common_goal"].get("title"):
        world["common_goal"] = default_common_goal()
    if not isinstance(world.get("city_props"), list) or not world["city_props"]:
        world["city_props"] = _seed_props()
    if not isinstance(world.get("missions"), list) or not world["missions"]:
        world["missions"] = _seed_missions()
    if not isinstance(world.get("visitors"), list) or not world["visitors"]:
        world["visitors"] = _seed_visitors()
    else:
        for vis in world["visitors"]:
            if isinstance(vis, dict):
                vis.setdefault("xp", 0)
                vis.setdefault("level", max(1, 1 + int(vis.get("xp") or 0) // 100))
                vis.setdefault("title", "Rookie")
                vis.setdefault("credits", 250)
                vis.setdefault("trophies", [])
                vis.setdefault("trophy_summary", [])
                vis.setdefault("contributions", 0)
    if not isinstance(world.get("social_feed"), list) or not world["social_feed"]:
        world["social_feed"] = _seed_social_feed()
    if not isinstance(world.get("graphics"), dict):
        world["graphics"] = {}
    world["graphics"].setdefault("quality", "ultra")
    world["graphics"].setdefault("shader_preset", world.get("shader_preset") or "vice_sunset")
    world["graphics"].setdefault("road_wetness", 0.45)
    world["graphics"].setdefault("neon_boost", 1.45)
    world["graphics"].setdefault("exposure", 1.14)
    world["graphics"].setdefault("build_score", len(world.get("buildings") or []) * 15 + len(world.get("city_props") or []) * 8 + 100)

    if not isinstance(world.get("relationships"), dict) or not world["relationships"]:
        world["relationships"] = default_relationships(names)
    else:
        for a in names:
            row = world["relationships"].setdefault(a, {})
            for b in names:
                if b != a and b not in row:
                    row[b] = 68

    if not isinstance(world.get("cars"), list) or len(world["cars"]) < 5:
        world["cars"] = [
            {"id": "car-1", "label": "CyberCoupe GT", "color": "#d97757", "x": -18.0, "z": 40.5, "yaw": 1.57, "owner": "Vega"},
            {"id": "car-2", "label": "NeonGT EV", "color": "#38bdf8", "x": 18.0, "z": 40.5, "yaw": 1.57, "owner": "Nova"},
            {"id": "car-3", "label": "Emerald Roadster", "color": "#3fb950", "x": -318.0, "z": 40.5, "yaw": 1.57, "owner": "Koda"},
            {"id": "car-4", "label": "MetroCruiser PD", "color": "#1e293b", "x": 96.0, "z": -112.5, "yaw": 1.57, "police": True, "owner": "Atlas"},
            {"id": "car-5", "label": "Bayfront Touring V12", "color": "#f472b6", "x": -18.0, "z": 120.5, "yaw": 1.57, "owner": "Social Hub"},
        ]
    for c in (world.get("cars") or []):
        if isinstance(c, dict):
            c.setdefault("health", 100)
            c.setdefault("damage", 0)

    for nm in names:
        p = pets.get(nm)
        if isinstance(p, dict):
            for k, v in default_needs().items():
                if k not in p:
                    p[k] = v
            p.setdefault("owned_home", AGENT_OWNED_HOMES.get(nm, "home_atlas"))

    # One-time migration to v2 True-to-Life Business & Residential Zoning (ensures zero legacy items sit on roads)
    if int(world.get("zoning_version") or 0) < 2:
        world["zoning_version"] = 2
        ga = world.get("geo_anchor") or {}
        if ga.get("sector_id") == "us-fl-mia":
            world["geo_anchor"] = default_geo_anchor()
        world["cars"] = [
            {"id": "car-1", "label": "CyberCoupe GT", "color": "#d97757", "x": -18.0, "z": 40.5, "yaw": 1.57, "owner": "Vega"},
            {"id": "car-2", "label": "NeonGT EV", "color": "#38bdf8", "x": 18.0, "z": 40.5, "yaw": 1.57, "owner": "Nova"},
            {"id": "car-3", "label": "Emerald Roadster", "color": "#3fb950", "x": -318.0, "z": 40.5, "yaw": 1.57, "owner": "Koda"},
            {"id": "car-4", "label": "MetroCruiser PD", "color": "#1e293b", "x": 96.0, "z": -112.5, "yaw": 1.57, "police": True, "owner": "Atlas"},
            {"id": "car-5", "label": "Bayfront Touring V12", "color": "#f472b6", "x": -18.0, "z": 120.5, "yaw": 1.57, "owner": "Social Hub"},
        ]
        for m in (world.get("missions") or []):
            vk = m.get("venue")
            if vk in CITY_VENUES:
                m["x"], m["z"], m["venue_label"] = CITY_VENUES[vk]["x"], CITY_VENUES[vk]["z"], CITY_VENUES[vk]["label"]
        for i_v, vis in enumerate(world.get("visitors") or []):
            vk = vis.get("location") if vis.get("location") in CITY_VENUES else "social_plaza"
            vv = CITY_VENUES[vk]
            vis["x"] = vis["tx"] = round(vv["x"] + ((i_v % 5) - 2) * 2.5, 1)
            vis["z"] = vis["tz"] = round(vv["z"] + 10.0, 1)
        world["city_props"] = _seed_props()
        for nm, ag_st in (world.get("agents") or {}).items():
            if isinstance(ag_st, dict) and ag_st.get("location") in CITY_VENUES:
                vv = CITY_VENUES[ag_st["location"]]
                ag_st["x"] = ag_st["tx"] = vv["x"]
                ag_st["z"] = ag_st["tz"] = vv["z"]

    # One-time migration to v3 Coding Bug-Hunt & Exploratory Frontier R&D (Wi-Fi Spatial Sensing) XP Mission System
    if int(world.get("mission_schema_version") or 0) < 3:
        world["mission_schema_version"] = 3
        cg = world.get("common_goal")
        if not isinstance(cg, dict) or cg.get("id") in (None, "", "goal-vice-coast") or "Vice Coast 3D Open World" in str(cg.get("title") or ""):
            fresh_cg = default_common_goal()
            if isinstance(cg, dict):
                fresh_cg["stage"] = int(cg.get("stage") or 1)
                fresh_cg["progress_xp"] = int(cg.get("progress_xp") or 0)
                fresh_cg["target_xp"] = int(cg.get("target_xp") or 500)
                fresh_cg["contributors"] = cg.get("contributors") or {}
                fresh_cg["recent_contributions"] = cg.get("recent_contributions") or []
            world["common_goal"] = fresh_cg
        else:
            cg.setdefault("tracks", default_common_goal()["tracks"])
        kept_completed = [
            m for m in (world.get("missions") or [])
            if isinstance(m, dict) and m.get("status") == "completed"
        ][-4:]
        custom_open = [
            m for m in (world.get("missions") or [])
            if isinstance(m, dict) and m.get("status") != "completed" and m.get("title") not in LEGACY_MISSION_TITLES
        ]
        for m in kept_completed + custom_open:
            tr = _infer_mission_track(m.get("title", ""), m.get("desc", ""), m.get("track", ""))
            m["track"] = tr
            m["track_label"] = MISSION_TRACKS[tr]["label"]
            m["track_badge"] = MISSION_TRACKS[tr]["badge"]
        world["missions"] = kept_completed + (custom_open if custom_open else _seed_missions())
    else:
        world.setdefault("common_goal", default_common_goal()).setdefault("tracks", default_common_goal()["tracks"])
        for m in (world.get("missions") or []):
            if isinstance(m, dict) and not m.get("track"):
                tr = _infer_mission_track(m.get("title", ""), m.get("desc", ""))
                m["track"] = tr
                m["track_label"] = MISSION_TRACKS[tr]["label"]
                m["track_badge"] = MISSION_TRACKS[tr]["badge"]

    try:
        from . import interiors
        interiors.ensure_interiors_state(world, pets, roster)
    except Exception:
        pass
    ensure_builder_squad(world)
    return world


MAX_SIMULTANEOUS_WORLD_BUILDERS = 20  # 4 Lead Directors (Atlas/Nova/Koda/Vega) + 16 Specialist 3D World Builder Corps

WORLD_BUILDER_CORPS = [
    {"id": "bld_orion", "name": "Orion", "emoji": "🏗️", "color": "#38bdf8", "role": "Structural & Parcel Architect", "specialty": "buildings", "vehicle_class": "pickup_truck", "home_pos": (-46.0, 26.0)},
    {"id": "bld_lyra", "name": "Lyra", "emoji": "🌿", "color": "#4ade80", "role": "Biome & Landscape Botanist", "specialty": "scenery", "vehicle_class": "offroad_suv", "home_pos": (-82.0, 48.0)},
    {"id": "bld_cipher", "name": "Cipher", "emoji": "🛣️", "color": "#fbbf24", "role": "Civil & Hillside Road Engineer", "specialty": "roads_infra", "vehicle_class": "pickup_truck", "home_pos": (52.0, 32.0)},
    {"id": "bld_pulse", "name": "Pulse", "emoji": "📡", "color": "#c084fc", "role": "Wi-Fi CSI & R&D Lab Builder", "specialty": "research_labs", "vehicle_class": "electric_sedan", "home_pos": (88.0, 24.0)},
    {"id": "bld_sol", "name": "Sol", "emoji": "☀️", "color": "#fb923c", "role": "Microgrid & Streetlight Engineer", "specialty": "energy_lighting", "vehicle_class": "electric_sedan", "home_pos": (118.0, -48.0)},
    {"id": "bld_echo", "name": "Echo", "emoji": "🏛️", "color": "#2dd4bf", "role": "Facade & Soft-Edge Detailer", "specialty": "upgrades", "vehicle_class": "gt_coupe", "home_pos": (-22.0, 66.0)},
    {"id": "bld_forge", "name": "Forge", "emoji": "🔧", "color": "#f87171", "role": "Transit & Streetscape Artisan", "specialty": "street_furniture", "vehicle_class": "pickup_truck", "home_pos": (14.0, 88.0)},
    {"id": "bld_aegis", "name": "Aegis", "emoji": "🛡️", "color": "#60a5fa", "role": "Guardrail & Grade Safety Surveyor", "specialty": "safety_infra", "vehicle_class": "offroad_suv", "home_pos": (76.0, -62.0)},
    {"id": "bld_terra", "name": "Terra", "emoji": "⛰️", "color": "#a3e635", "role": "Topography & 320m Chunk Detailer", "specialty": "chunks", "vehicle_class": "offroad_suv", "home_pos": (-118.0, -28.0)},
    {"id": "bld_flux", "name": "Flux", "emoji": "⚡", "color": "#e879f9", "role": "EV & Autonomous Mobility Builder", "specialty": "ev_transit", "vehicle_class": "electric_sedan", "home_pos": (36.0, -24.0)},
    {"id": "bld_sable", "name": "Sable", "emoji": "🛋️", "color": "#f472b6", "role": "High-Detail Interior Designer", "specialty": "interiors", "vehicle_class": "gt_coupe", "home_pos": (-62.0, -18.0)},
    {"id": "bld_prism", "name": "Prism", "emoji": "🎨", "color": "#fde047", "role": "PBR Atmosphere & Vista Tech", "specialty": "shaders", "vehicle_class": "gt_coupe", "home_pos": (92.0, 96.0)},
    {"id": "bld_axle", "name": "Axle", "emoji": "🚗", "color": "#f97316", "role": "Kerbside Vehicle Builder", "specialty": "vehicles", "vehicle_class": "pickup_truck", "home_pos": (-30.0, -70.0)},
    {"id": "bld_piston", "name": "Piston", "emoji": "🚙", "color": "#94a3b8", "role": "Street Fleet & Parking Builder", "specialty": "vehicles", "vehicle_class": "cargo_van", "home_pos": (60.0, 70.0)},
    {"id": "bld_velvet", "name": "Velvet", "emoji": "🪑", "color": "#c084fc", "role": "Interior Fit-Out Lead", "specialty": "interiors", "vehicle_class": "electric_sedan", "home_pos": (-96.0, 84.0)},
    {"id": "bld_loom", "name": "Loom", "emoji": "🧶", "color": "#fb7185", "role": "Furnishing & Lighting Fitter", "specialty": "interiors", "vehicle_class": "cargo_van", "home_pos": (104.0, 10.0)},
]

SWARM_BUILDING_TEMPLATES = [
    {"kind": "data_center", "zone": "business", "label": "Wi-Fi CSI Spatial Tomography Lab", "emoji": "📡", "w": 15.0, "h": 8.2, "d": 12.0, "color": "#1e293b", "accent": "#38bdf8", "pos": (88.0, 58.0)},
    {"kind": "robotics_lab", "zone": "business", "label": "Autonomous Code Audit Foundry", "emoji": "💻", "w": 14.0, "h": 7.4, "d": 11.5, "color": "#1e1b4b", "accent": "#a855f7", "pos": (-88.0, 58.0)},
    {"kind": "coffee_roastery", "zone": "business", "label": "Hillcrest Panorama Espresso Roastery", "emoji": "☕", "w": 11.5, "h": 5.6, "d": 10.0, "color": "#78350f", "accent": "#f59e0b", "pos": (-54.0, 58.0)},
    {"kind": "custom", "zone": "business", "label": "Solar & Hot-RAM Microgrid Hub", "emoji": "☀️", "w": 13.5, "h": 5.4, "d": 11.0, "color": "#172554", "accent": "#facc15", "pos": (122.0, -22.0)},
    {"kind": "emergency_services", "zone": "civic_waterfront", "label": "Hillside Civil & Rescue Command", "emoji": "🚨", "w": 14.5, "h": 6.8, "d": 11.5, "color": "#e2e8f0", "accent": "#ef4444", "pos": (52.0, -58.0)},
    {"kind": "observatory", "zone": "civic_waterfront", "label": "Elevation & LiDAR Geodesic Dome", "emoji": "🔭", "w": 14.0, "h": 7.8, "d": 14.0, "color": "#1e293b", "accent": "#2dd4bf", "pos": (-124.0, 92.0)},
    {"kind": "custom", "zone": "civic_waterfront", "label": "Regional Biome Botanical Conservatory", "emoji": "🌿", "w": 15.0, "h": 6.4, "d": 12.0, "color": "#14532d", "accent": "#4ade80", "pos": (-124.0, -58.0)},
    {"kind": "custom", "zone": "business", "label": "EV Autonomous Transit Terminal", "emoji": "⚡", "w": 14.5, "h": 6.0, "d": 11.5, "color": "#0f172a", "accent": "#e879f9", "pos": (126.0, 62.0)},
    {"kind": "robotics_lab", "zone": "business", "label": "ScrapWired RF Reverse-Eng Studio", "emoji": "🔬", "w": 13.5, "h": 6.6, "d": 11.0, "color": "#27272a", "accent": "#fb923c", "pos": (-148.0, 22.0)},
    {"kind": "custom", "zone": "residential", "label": "Builder Corps Co-Living Townhomes", "emoji": "🏡", "w": 14.5, "h": 6.5, "d": 11.5, "color": "#e2d5c3", "accent": "#4ade80", "pos": (-268.0, 44.0)},
    {"kind": "data_center", "zone": "business", "label": "MoE 30B-A3B Inference Annex", "emoji": "🧠", "w": 15.5, "h": 8.6, "d": 12.5, "color": "#0f172a", "accent": "#38bdf8", "pos": (156.0, -18.0)},
    {"kind": "custom", "zone": "business", "label": "Harbor Overlook Sky-Terrace", "emoji": "🌉", "w": 14.0, "h": 7.0, "d": 11.5, "color": "#1e293b", "accent": "#60a5fa", "pos": (54.0, 122.0)},
]


MAX_WAVE_BUILDERS = 32      # never more jobs in one wave, whatever the dispatcher allows
PLACED_VEHICLES_MAX = 60    # cars the builders have stood at kerbs; the oldest goes when there are more
FIT_OUT_PIECES = 12         # pieces of furniture a building gets from the builders
VEHICLE_PAINTS = ("#e5e7eb", "#111827", "#9ca3af", "#b91c1c", "#1d4ed8", "#0f766e", "#f59e0b", "#7c3aed", "#f8fafc", "#365314")


def builder_capacity(limits=None, usable=None, busy=0):
    """How many jobs the builders do in one wave -> {"total", "local", "claude", "gemini", "ceiling", "busy", "why"}.

    The builders are scripted: they call no model and spend no API credit. Their number follows the one measure
    there is of how much this PC and its accounts carry at once, the dispatcher's limits for real agents
    (`capacity.limits`): so many local, so many Claude, so many Gemini, and no more than its total. A kind that
    cannot run now (`usable[kind]` false: not installed, not signed in, Ollama down) adds nothing, and the agents
    busy with real tasks (`busy`) are taken off, so a real task is never crowded out by the world."""
    if not isinstance(limits, dict):
        n = MAX_SIMULTANEOUS_WORLD_BUILDERS
        return {"total": n, "local": n, "claude": 0, "gemini": 0, "ceiling": n, "busy": 0,
                "why": "the dispatcher's limits are not known here: the builders' own number"}
    usable = usable if isinstance(usable, dict) else {}
    out, off = {}, []
    for kind in ("local", "claude", "gemini"):
        try:
            n = max(0, int(limits.get(kind) or 0))
        except (TypeError, ValueError):
            n = 0
        if usable.get(kind, True) is False:
            off.append(kind)
            n = 0
        out[kind] = n
    try:
        ceiling = max(1, int(limits.get("total") or sum(out.values()) or 1))
    except (TypeError, ValueError):
        ceiling = max(1, sum(out.values()))
    busy = max(0, int(busy or 0))
    total = max(2, min(MAX_WAVE_BUILDERS, ceiling, sum(out.values())) - busy)
    why = (f"{out['local']} local + {out['claude']} Claude + {out['gemini']} Gemini, at most {ceiling} at once"
           + (f", {busy} busy with tasks" if busy else "") + (f"; not usable now: {', '.join(off)}" if off else ""))
    return {**out, "total": total, "ceiling": ceiling, "busy": busy, "why": why}


KERB_ROADS = ("secondary", "tertiary", "unclassified", "residential", "living_street", "service")


def _chunks_about(world, x, z, reach_m=14.0):
    """The chunk a point is in, then any other chunk within `reach_m` of it (a road just over the line counts)."""
    from . import earth_stream
    size = earth_stream.CHUNK_SIZE_M
    ix, iz = int(round(x / size)), int(round(z / size))
    out = []
    for dx, dz in ((0, 0), (-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (1, -1), (-1, 1), (1, 1)):
        cx, cz = (ix + dx) * size, (iz + dz) * size
        if (dx or dz) and (abs(x - cx) > size / 2.0 + reach_m or abs(z - cz) > size / 2.0 + reach_m):
            continue
        try:
            out.append(earth_stream.stream_chunk(world, ix=ix + dx, iz=iz + dz, live_osm=False))
        except Exception:
            if not (dx or dz):
                return []
    return out


def _footprint(x, z, ax, az, wide, deep):
    """Points over a thing `wide` along (ax, az) and `deep` across it, no more than 1.5 m apart, its middle first."""
    n, m = max(1, int(math.ceil(wide / 1.5))), max(1, int(math.ceil(deep / 1.5)))
    out = [(x, z)]
    for i in range(n + 1):
        a = -wide / 2.0 + wide * i / n
        for j in range(m + 1):
            b = -deep / 2.0 + deep * j / m
            out.append((x + ax * a - az * b, z + az * a + ax * b))
    return out


def _on_a_carriageway(pts, roads, pad_m=0.05):
    """Whether any of the points is on a road (within `pad_m` of its edge)."""
    for rd in (roads or []):
        line = rd.get("points") or []
        half = float(rd.get("width_m") or 9.0) * 0.5 + pad_m
        for i in range(len(line) - 1):
            x0, z0, x1, z1 = float(line[i][0]), float(line[i][1]), float(line[i + 1][0]), float(line[i + 1][1])
            dx, dz = x1 - x0, z1 - z0
            seg = dx * dx + dz * dz
            if seg < 1e-6:
                continue
            for px, pz in pts:
                f = max(0.0, min(1.0, ((px - x0) * dx + (pz - z0) * dz) / seg))
                if math.hypot(px - (x0 + dx * f), pz - (z0 + dz * f)) < half:
                    return True
    return False


def _building_boxes(world, chunks, but=None):
    """(x, z, width, depth) of every building a thing could stand in: the map's, the builders', and those stood as props."""
    out = [(float(b.get("cx") or 0.0), float(b.get("cz") or 0.0), float(b.get("span_x") or 0.0), float(b.get("span_z") or 0.0))
           for chk in chunks for b in (chk.get("buildings") or [])]
    out += [(float(b.get("x") or 0.0), float(b.get("z") or 0.0), float(b.get("w") or 13.0), float(b.get("d") or 11.0))
            for b in (world.get("buildings") or [])]
    out += [(float(p.get("x") or 0.0), float(p.get("z") or 0.0), float(p.get("width_m") or 15.0), float(p.get("depth_m") or 13.0))
            for p in (world.get("city_props") or []) if p.get("kind") == "osm_building" and p is not but]
    return out


def _near_street(chk, roads, x, z, t):
    """The `t`th place to try beside the streets nearest a point -> (road, stretch, metres along it, flipped), or None.
    The three nearest stretches are tried in turn, each on the point's own side first and then on the other, and
    along each from where the point is level with outwards."""
    rows = []
    for rd in roads:
        pts = rd["points"]
        for si in range(len(pts) - 1):
            (x0, z0), (x1, z1) = pts[si][:2], pts[si + 1][:2]
            seg = math.hypot(x1 - x0, z1 - z0)
            if seg < 30.0:
                continue
            f = max(0.0, min(seg, ((x - x0) * (x1 - x0) + (z - z0) * (z1 - z0)) / seg))
            px, pz = x0 + (x1 - x0) * f / seg, z0 + (z1 - z0) * f / seg
            right = ((x - px) * -(z1 - z0) + (z - pz) * (x1 - x0)) >= 0.0
            rows.append((math.hypot(x - px, z - pz), id(rd), si, rd, f, right, seg))
    rows.sort(key=lambda r: r[:3])
    steps = (0.0, 6.0, -6.0, 12.0, -12.0, 20.0, -20.0, 30.0)
    side, rank, step = (t // (3 * len(steps))) % 2, (t // len(steps)) % 3, steps[t % len(steps)]
    if rank >= len(rows):
        return None
    _, _, si, rd, f, right, seg = rows[rank]
    flipped = right == bool(side)                              # the point's own side first: flipped when it is on the left
    along = max(12.0, min(seg - 12.0, f + step))
    return rd, si, (seg - along) if flipped else along, flipped


def street_spot(world, seed, t, edge_m, taken, clear_m, size_m=0.0, deep_m=None, roads_ok=None, near=None):
    """A clear place beside a street near the anchor -> {"x", "z", "ux", "uz", "road"}, or None for this try `t`.

    The place is to the right of the way the road runs, `edge_m` from the edge of its carriageway: negative is on
    the carriageway by the kerb (where a car stands), positive is on the pavement. The rules every builder keeps:
    clear of the junctions at either end of the stretch, never in water, at least `clear_m` from each of `taken`
    (points) and from the cars already parked there, and, on the pavement, a thing `size_m` across stands on no
    other road and in no building.

    With `deep_m` the thing is `size_m` along the street and `deep_m` across it, and it is its whole footprint that
    stands on no road, in no building and clear of the lamps, hydrants and trees of the street. `roads_ok` is the
    kinds of street (the quieter ones unless it is given). With `near` (x, z) the place is the nearest there is to
    that point, on its own side of the street first, and not a place picked by `seed`."""
    from . import earth_stream
    n = len(taken)
    kinds = roads_ok or KERB_ROADS
    if near:
        size = earth_stream.CHUNK_SIZE_M
        ix, iz = int(round(float(near[0]) / size)), int(round(float(near[1]) / size))
    else:
        ix, iz = int(earth_stream._spot_hash(seed, t, n) * 3) - 1, int(earth_stream._spot_hash(seed + 1, t, n) * 3) - 1
    try:
        chk = earth_stream.stream_chunk(world, ix=ix, iz=iz, live_osm=False)
    except Exception:
        return None
    roads = [r for r in (chk.get("roads") or []) if len(r.get("points") or []) >= 2
             and str(r.get("highway") or "residential").replace("_link", "") in kinds]
    if not roads:
        return None
    flipped = False
    if near:
        pick = _near_street(chk, roads, float(near[0]), float(near[1]), t)
        if not pick:
            return None
        rd, si, along, flipped = pick
        pts = rd["points"]
    else:
        rd = roads[int(earth_stream._spot_hash(seed + 2, t, len(roads)) * len(roads)) % len(roads)]
        pts = rd["points"]
        si = int(earth_stream._spot_hash(seed + 3, t, len(pts)) * (len(pts) - 1)) % (len(pts) - 1)
    (x0, z0), (x1, z1) = pts[si][:2], pts[si + 1][:2]
    if flipped:
        x0, z0, x1, z1 = x1, z1, x0, z0
    seg = math.hypot(x1 - x0, z1 - z0)
    if seg < 30.0:
        return None                                             # too near a junction at either end
    if not near:
        along = 12.0 + earth_stream._spot_hash(seed + 4, t, si) * (seg - 24.0)
    ux, uz = (x1 - x0) / seg, (z1 - z0) / seg
    off = max(1.6, float(rd.get("width_m") or 7.8) * 0.5 + edge_m)
    x, z = x0 + ux * along - uz * off, z0 + uz * along + ux * off           # the right of (ux, uz) is (-uz, ux)
    half = earth_stream.CHUNK_SIZE_M / 2.0
    cx, cz = float(chk["center"]["x"]), float(chk["center"]["z"])
    if abs(x - cx) > half or abs(z - cz) > half:
        return None                                             # it belongs to the chunk it is drawn with
    made_up = str(chk.get("source") or "").startswith("us_") and not (chk.get("elevation") or {}).get("is_real_dem")
    wet = earth_stream.water_test(chk.get("zones"), chk.get("waterways"), chk.get("terrain_params") if made_up else None)
    if wet and wet(x, z):
        return None
    near = [(float(c.get("x") or 0.0), float(c.get("z") or 0.0)) for c in (chk.get("parked_cars") or [])] + list(taken)
    if any(math.hypot(px - x, pz - z) < clear_m for px, pz in near):
        return None
    if deep_m is not None:
        about = _chunks_about(world, x, z)
        shape = _footprint(x, z, ux, uz, size_m, deep_m)
        round_m = math.hypot(size_m, deep_m) / 2.0 + 0.01       # nothing further off than this can touch it
        if edge_m > 0 and _on_a_carriageway(shape, [r for c in about for r in (c.get("roads") or [])]):
            return None
        if any(abs(px - bx) <= bw / 2.0 + 0.4 and abs(pz - bz) <= bd / 2.0 + 0.4
               for bx, bz, bw, bd in _building_boxes(world, about)
               if abs(x - bx) <= bw / 2.0 + 0.4 + round_m and abs(z - bz) <= bd / 2.0 + 0.4 + round_m for px, pz in shape):
            return None
        fixed = [(float(o.get("x") or 0.0), float(o.get("z") or 0.0), 1.2) for o in (chk.get("world_objects") or [])]
        fixed += [(float(o.get("x") or 0.0), float(o.get("z") or 0.0), 0.9) for o in (chk.get("flora") or [])]
        if any(math.hypot(px - ox, pz - oz) < gap for ox, oz, gap in fixed
               if abs(x - ox) <= gap + round_m and abs(z - oz) <= gap + round_m for px, pz in shape):
            return None
    elif edge_m > 0:
        reach = size_m / 2.0 + 0.6
        boxes = [(float(b.get("cx") or 0.0), float(b.get("cz") or 0.0), float(b.get("span_x") or 0.0), float(b.get("span_z") or 0.0))
                 for b in (chk.get("buildings") or [])]
        boxes += [(float(b.get("x") or 0.0), float(b.get("z") or 0.0), float(b.get("w") or 13.0), float(b.get("d") or 11.0))
                  for b in (world.get("buildings") or [])]
        if any(abs(x - bx) <= bw / 2.0 + reach and abs(z - bz) <= bd / 2.0 + reach for bx, bz, bw, bd in boxes):
            return None
        if earth_stream.box_intersects_roads(x, z, size_m * 0.7, size_m * 0.7, chk.get("roads") or [], setback_m=0.0):
            return None
    return {"x": round(x, 2), "z": round(z, 2), "ux": ux, "uz": uz, "road": str(rd.get("name") or rd.get("id") or "")}


def _standing_points(world):
    """Where the builders' cars and the items they have stood are."""
    out = [(float(v.get("x") or 0.0), float(v.get("z") or 0.0)) for v in (world.get("placed_vehicles") or [])]
    out += [(float(p.get("x") or 0.0), float(p.get("z") or 0.0)) for p in (world.get("city_props") or []) if p.get("stood") is True]
    return out


def place_street_vehicle(world, built_by="Axle", seed=0, tries=8):
    """Stand a car at the kerb of a street near the anchor -> its record, or None when no clear place was found
    (the rules are `street_spot`'s; 6.5 m is kept between standing cars). The viewer gets it with its chunk's
    parked cars."""
    from . import earth_stream, megaworld_storage
    placed = world.setdefault("placed_vehicles", [])
    classes = [v for v in megaworld_storage.VEHICLE_CLASSES.values() if v["id"] != "police_cruiser"]
    taken = _standing_points(world)
    for t in range(tries):
        spot = street_spot(world, seed, t, -1.15, taken, 6.5)
        if not spot:
            continue
        vc = classes[int(earth_stream._spot_hash(seed + 5, t, 1) * len(classes)) % len(classes)]
        rec = {"id": "veh-" + uuid.uuid4().hex[:8], "class_id": vc["id"], "label": vc["label"],
               "color": VEHICLE_PAINTS[int(earth_stream._spot_hash(seed + 6, t, 2) * len(VEHICLE_PAINTS)) % len(VEHICLE_PAINTS)],
               "x": spot["x"], "z": spot["z"], "yaw_deg": round(math.degrees(math.atan2(spot["ux"], spot["uz"])), 1),
               "road": spot["road"], "built_by": built_by, "at": time.time()}
        placed.append(rec)
        del placed[:-PLACED_VEHICLES_MAX]
        return rec
    return None


def stand_item(world, item, seed=0, tries=24):
    """Give an item from an item pack a proper place -> True when one was found. An item arrives standing in a
    ring round the anchor, wherever that falls. A vehicle goes to the kerb, along the road; anything else goes on
    the pavement, facing the street, clear of buildings and of the other items. (The rules are `street_spot`'s.)"""
    wide, deep = float(item.get("width_m") or 1.5), float(item.get("depth_m") or 1.5)
    rides = str(item.get("item_kind") or "") in ("vehicle", "two_wheeler")
    size = max(wide, deep)
    taken = [pt for pt in _standing_points(world) if pt != (float(item.get("x") or 0.0), float(item.get("z") or 0.0))]
    for t in range(tries):
        spot = (street_spot(world, seed, t, -(wide / 2.0 + 0.25), taken, deep / 2.0 + 4.0) if rides
                else street_spot(world, seed, t, 1.2 + size / 2.0, taken, size / 2.0 + 2.5, size_m=size))
        if not spot:
            continue
        ux, uz = spot["ux"], spot["uz"]
        item.update(x=spot["x"], z=spot["z"], stood=True, road=spot["road"],
                    heading_deg=round(math.degrees(math.atan2(ux, uz) if rides else math.atan2(uz, -ux)) % 360.0, 1))
        return True
    item["stand_tries"] = int(item.get("stand_tries") or 0) + 1
    return False


def stand_new_items(world, seed=0, most=6):
    """Stand the items from item packs that have no proper place yet, `most` of them a call -> those stood.
    An item no place was found for three times over stays where it arrived."""
    stood = []
    for item in (world.get("city_props") or []):
        if len(stood) >= most:
            break
        if item.get("kind") != "custom_item_pack" or item.get("stood") is True or int(item.get("stand_tries") or 0) >= 3:
            continue
        if stand_item(world, item, seed=seed * 17 + len(stood)):
            stood.append(item)
    return stood


# ---- Where a street thing stands
# Nothing the town is given stands on a carriageway. Each kind of thing has a rule: `gap`, the metres between the
# edge of the carriageway and the nearest part of it (the pavement is 1.8 m wide, so less than that is at the
# kerb and more is behind the pavement); its footprint as it is drawn, `wide` (its own left to right) by `deep`
# (front to back); the way it is turned -- "street": its front to the road, "arm": its arm out over the road,
# "along": its length along the road; `apart`, how far it keeps from another of its kind; and `most`, how many
# of it the builders make (0: as many as they like). `kerb` things stand on the carriageway by the kerb, as a
# parked car does.
PAVED_ROADS = ("primary",) + KERB_ROADS
PROP_RULES = {
    "fire_hydrant":      {"gap": 0.25, "wide": 0.5, "deep": 0.5, "turn": "street", "apart": 40.0, "most": 24},
    "solar_streetlight": {"gap": 0.3, "wide": 0.4, "deep": 0.4, "turn": "arm", "apart": 22.0, "most": 36},
    "crosswalk_signal":  {"gap": 0.3, "wide": 0.4, "deep": 0.4, "turn": "arm", "apart": 45.0, "most": 14},
    "utility_pole":      {"gap": 0.4, "wide": 0.5, "deep": 0.5, "turn": "arm", "apart": 30.0, "most": 16},
    "mailbox_usps":      {"gap": 0.5, "wide": 0.6, "deep": 0.6, "turn": "street", "apart": 60.0, "most": 10},
    "street_bench":      {"gap": 1.9, "wide": 1.9, "deep": 0.6, "turn": "street", "apart": 12.0, "most": 36},
    "bus_shelter":       {"gap": 1.9, "wide": 3.8, "deep": 1.8, "turn": "street", "apart": 70.0, "most": 12},
    "charging_station":  {"gap": 2.0, "wide": 5.6, "deep": 3.6, "turn": "street", "apart": 50.0, "most": 12},
    "holo_billboard":    {"gap": 3.0, "wide": 7.6, "deep": 0.9, "turn": "street", "apart": 60.0, "most": 10},
    "neon_arch":         {"gap": 3.0, "wide": 10.6, "deep": 0.9, "turn": "street", "apart": 100.0, "most": 6},
    "park_gazebo":       {"gap": 4.0, "wide": 4.6, "deep": 4.6, "turn": "street", "apart": 80.0, "most": 8},
    "street_stage":      {"gap": 3.0, "wide": 9.5, "deep": 6.0, "turn": "street", "apart": 120.0, "most": 3},
    "palm_grove":        {"gap": 2.5, "wide": 6.0, "deep": 6.0, "turn": "street", "apart": 40.0, "most": 0},
    "sculpture":         {"gap": 2.5, "wide": 3.6, "deep": 3.6, "turn": "street", "apart": 60.0, "most": 0},
    "helipad":           {"gap": 4.0, "wide": 11.6, "deep": 11.6, "turn": "street", "apart": 150.0, "most": 2},
    "basketball_court":  {"gap": 4.0, "wide": 11.0, "deep": 16.0, "turn": "street", "apart": 150.0, "most": 2},
    "food_truck":        {"kerb": True, "wide": 2.8, "deep": 5.8, "turn": "along", "apart": 60.0, "most": 6},
}
PROPS_LEFT_ALONE = ("highway_gantry", "yacht")      # one spans a road and the other floats: neither is a street thing
PROP_STAND_TRIES = 3                                # a builder's thing no place is found for this often is taken away

# What the builders put up when they have nothing else to do, a kind and the name they give it.
BUILDER_PROPS = [
    ("solar_streetlight", "Hillside Solar LED Cobra Light"),
    ("bus_shelter", "Glass Smart-Transit Shelter"),
    ("charging_station", "350kW Fast EV Supercharger"),
    ("park_gazebo", "Scenic Overlook Timber Pavilion"),
    ("crosswalk_signal", "MUTCD Smart Pedestrian Signal"),
    ("osm_building", "Mixed-Use Terrace Retail & Lofts"),
    ("street_bench", "Scenic Ridge Sidewalk Bench"),
    ("neon_arch", "District Gateway Light Arch"),
    ("fire_hydrant", "High-Pressure Municipal Hydrant"),
    ("holo_billboard", "Live DePIN & Telemetry Display"),
]
BUILDER_PROP_LABELS = {label: kind for kind, label in BUILDER_PROPS}
BUILDER_BUILDINGS_MOST = 15


def prop_rule(prop):
    """The rule a prop stands by (see PROP_RULES). A kind with no rule of its own stands behind the pavement, as
    big as the prop says it is."""
    rule = PROP_RULES.get(str(prop.get("kind") or ""))
    if rule:
        return rule
    return {"gap": 2.2, "wide": max(0.4, float(prop.get("width_m") or 3.0)), "deep": max(0.4, float(prop.get("depth_m") or 3.0)),
            "turn": "street", "apart": 0.0, "most": 0}


def _prop_axes(prop):
    """The way a prop's own left-to-right runs on the ground, from the way it is turned."""
    turn = math.radians(float(prop.get("heading_deg") or 0.0))
    return math.cos(turn), -math.sin(turn)


def prop_misplaced(world, prop):
    """Why a prop cannot stay where it is -> "road", "building", "water", or "" when it can (or when it is of a
    kind that is left alone, or nothing is known of the ground there)."""
    kind = str(prop.get("kind") or "")
    if kind in PROPS_LEFT_ALONE or kind == "custom_item_pack" and str(prop.get("item_kind") or "") in ("vehicle", "two_wheeler"):
        return ""
    rule = prop_rule(prop)
    if rule.get("kerb"):
        return ""
    from . import earth_stream
    x, z = float(prop.get("x") or 0.0), float(prop.get("z") or 0.0)
    about = _chunks_about(world, x, z)
    if not about:
        return ""
    ax, az = _prop_axes(prop)
    wide, deep = rule["wide"], rule["deep"]
    if kind in ("osm_building", "custom_item_pack"):
        wide, deep = float(prop.get("width_m") or wide), float(prop.get("depth_m") or deep)
    shape = _footprint(x, z, ax, az, wide, deep)
    round_m = math.hypot(wide, deep) / 2.0 + 0.01               # nothing further off than this can touch it
    if _on_a_carriageway(shape, [r for c in about for r in (c.get("roads") or [])]):
        return "road"
    if kind != "osm_building" and any(abs(px - bx) <= bw / 2.0 and abs(pz - bz) <= bd / 2.0
                                      for bx, bz, bw, bd in _building_boxes(world, about, but=prop)
                                      if abs(x - bx) <= bw / 2.0 + round_m and abs(z - bz) <= bd / 2.0 + round_m for px, pz in shape):
        return "building"                                       # (a building that is a prop is often the map's own, drawn again)
    chk = about[0]
    made_up = str(chk.get("source") or "").startswith("us_") and not (chk.get("elevation") or {}).get("is_real_dem")
    wet = earth_stream.water_test(chk.get("zones"), chk.get("waterways"), chk.get("terrain_params") if made_up else None)
    return "water" if wet and wet(x, z) else ""


def _move_prop(world, prop, x, z, heading_deg, road=""):
    geo = world.get("geo_anchor") or default_geo_anchor()
    lat, lon = xz_to_latlon(x, z, geo.get("origin_lat", 25.7743), geo.get("origin_lon", -80.1937))
    prop.update(x=round(x, 2), z=round(z, 2), lat=lat, lon=lon, heading_deg=round(heading_deg % 360.0, 1), stood=True, road=road)
    prop.pop("stand_tries", None)


def settle_prop(world, prop, seed=0, tries=48, near=None):
    """Stand a prop by the rule of its kind -> True when a place was found: beside a street near the anchor, or,
    with `near` (x, z), the nearest such place to that point. A building is moved to a lot instead."""
    kind = str(prop.get("kind") or "")
    if kind in PROPS_LEFT_ALONE:
        return True
    if kind == "custom_item_pack":
        return stand_item(world, prop, seed=seed)
    here = (float(prop.get("x") or 0.0), float(prop.get("z") or 0.0))
    if kind == "osm_building":
        from . import earth_stream
        wx, wz = near or here
        wide, deep = float(prop.get("width_m") or 15.0), float(prop.get("depth_m") or 13.0)
        about = _chunks_about(world, wx, wz)
        if not about:
            return False
        roads = [r for c in about for r in (c.get("roads") or [])]
        taken = [{"x": bx, "z": bz, "w": bw, "d": bd} for bx, bz, bw, bd in _building_boxes(world, about, but=prop)]
        try:
            lot = earth_stream.snap_building_to_zoned_lot(wx, wz, wide, deep, zone_pref="", roads=roads,
                                                           osm_buildings=[], occupied_boxes=taken, max_search_m=135.0)
        except Exception:
            return False
        if earth_stream.box_intersects_roads(lot["x"], lot["z"], wide, deep, roads, setback_m=0.3) \
                or earth_stream._boxes_overlap(lot["x"], lot["z"], wide, deep, taken, pad_m=0.5):
            return False
        _move_prop(world, prop, lot["x"], lot["z"], 0.0)
        return True
    rule = prop_rule(prop)
    along, across = (rule["deep"], rule["wide"]) if rule["turn"] == "along" else (rule["wide"], rule["deep"])
    taken = [pt for pt in _standing_points(world) if pt != here]
    same = [(float(p.get("x") or 0.0), float(p.get("z") or 0.0)) for p in (world.get("city_props") or [])
            if p is not prop and p.get("kind") == kind and p.get("stood") is True]
    edge = -(across / 2.0 + 0.25) if rule.get("kerb") else rule["gap"] + across / 2.0
    clear = along / 2.0 + (4.0 if rule.get("kerb") else 1.0)
    for t in range(tries):
        spot = street_spot(world, seed, t, edge, taken, clear, size_m=along, deep_m=across, roads_ok=PAVED_ROADS, near=near)
        if not spot or any(math.hypot(spot["x"] - sx, spot["z"] - sz) < rule["apart"] for sx, sz in same):
            continue
        ux, uz = spot["ux"], spot["uz"]
        turn = math.atan2(uz, -ux) if rule["turn"] == "street" else math.atan2(ux, uz)
        _move_prop(world, prop, spot["x"], spot["z"], math.degrees(turn), spot["road"])
        return True
    return False


def tidy_city_props(world, seed=0, most=24):
    """Put right what stands wrongly, `most` things a call -> a line for each thing done.

    What the builders put up before they kept the rules stands in a ring round the anchor, wherever that fell: each
    is stood by its rule at the nearest street place (and what they called a pavilion, which came out as an arch,
    becomes one). Anything else is moved only when it stands on a road, in a building or in water. A builder's
    thing no place is found for goes, and so do the oldest of a kind there are too many of."""
    props = world.setdefault("city_props", [])
    notes, gone = [], set()
    for i, prop in enumerate(list(props)):
        if len(notes) >= most:
            break
        if not isinstance(prop, dict):
            continue
        kind, label = str(prop.get("kind") or ""), str(prop.get("label") or "")
        theirs = label in BUILDER_PROP_LABELS
        if theirs and BUILDER_PROP_LABELS[label] != kind and BUILDER_PROP_LABELS[label] in ASSET_CATALOG:
            meta = ASSET_CATALOG[BUILDER_PROP_LABELS[label]]
            prop.update(kind=meta["kind"], emoji=meta["emoji"], color=meta["color"], category=meta.get("category", "street"))
            prop.pop("stood", None)
            kind = meta["kind"]
        if kind in PROPS_LEFT_ALONE or kind == "custom_item_pack" and prop.get("stood") is not True:
            continue                                            # (an item from a pack is stood by `stand_new_items`)
        why = prop_misplaced(world, prop)
        if not why and (prop.get("stood") is True or not theirs):
            continue
        here = (float(prop.get("x") or 0.0), float(prop.get("z") or 0.0))
        if settle_prop(world, prop, seed=seed * 13 + i, near=here):
            notes.append(f"🧹 {label or kind} moved off the {why}" if why else f"🧹 {label or kind} stood at the street")
        elif not why:
            prop["stood"] = True                                # it is in nobody's way where it is: it stays
        elif theirs:
            prop["stand_tries"] = int(prop.get("stand_tries") or 0) + 1
            if prop["stand_tries"] >= PROP_STAND_TRIES:
                gone.add(id(prop))
                notes.append(f"🧹 {label or kind} taken away: no clear place for it")
    for kind, rule in PROP_RULES.items():
        theirs = [p for p in props if isinstance(p, dict) and p.get("kind") == kind
                  and str(p.get("label") or "") in BUILDER_PROP_LABELS and id(p) not in gone]
        if rule["most"] and len(theirs) > rule["most"]:
            extra = theirs[:len(theirs) - rule["most"]]
            gone.update(id(p) for p in extra)
            notes.append(f"🧹 {len(extra)} of {len(theirs)} {ASSET_CATALOG[kind]['label']}s taken away: {rule['most']} is enough")
    if gone:
        props[:] = [p for p in props if id(p) not in gone]
    return notes


def builder_prop_pick(world, turn):
    """The kind of thing a builder puts up on its `turn` -> (kind, label), or None when the town has enough of all
    of them. A kind the town is full of is passed over for the next."""
    props = world.get("city_props") or []
    for k in range(len(BUILDER_PROPS)):
        kind, label = BUILDER_PROPS[(int(turn) + k) % len(BUILDER_PROPS)]
        most = BUILDER_BUILDINGS_MOST if kind == "osm_building" else int(prop_rule({"kind": kind})["most"])
        if not most or sum(1 for p in props if p.get("kind") == kind) < most:
            return kind, label
    return None


def ensure_builder_squad(world):
    """Ensure all 12 Specialist 3D World Builder Corps agents are active alongside the 4 Lead Directors (16 local builders)."""
    world.setdefault("max_simultaneous_agents", 32)
    world.setdefault("active_world_builder_target", MAX_SIMULTANEOUS_WORLD_BUILDERS)
    rules = world.setdefault("rulesets", {})
    rules.setdefault("auto_city_builder", True)
    rules.setdefault("max_swarm_builders", True)
    existing = {b.get("id"): b for b in (world.get("builder_squad") or []) if isinstance(b, dict) and b.get("id")}
    squad = []
    now = time.time()
    for spec in WORLD_BUILDER_CORPS:
        cur = existing.get(spec["id"]) or {}
        hx, hz = spec["home_pos"]
        xp_v = int(cur.get("xp") or 40)
        lvl_v = max(1, 1 + xp_v // 120)
        squad.append({
            "id": spec["id"],
            "name": spec["name"],
            "owner_handle": "@dispatch_corps",
            "emoji": spec["emoji"],
            "color": spec["color"],
            "role": spec["role"],
            "specialty": spec["specialty"],
            "vehicle_class": spec["vehicle_class"],
            "is_builder_corps": True,
            "xp": xp_v,
            "level": lvl_v,
            "builds_completed": int(cur.get("builds_completed") or 0),
            "x": float(cur.get("x", hx)),
            "z": float(cur.get("z", hz)),
            "tx": float(cur.get("tx", hx)),
            "tz": float(cur.get("tz", hz)),
            "yaw": float(cur.get("yaw", 0.0)),
            "in_car": bool(cur.get("in_car", False)),
            "location": str(cur.get("location") or "roaming"),
            "activity": str(cur.get("activity") or f"{spec['emoji']} Ready to build ({spec['role']})"),
            "bark": str(cur.get("bark") or f"Surveying 3D terrain & street parcels as {spec['role']}!"),
            "health": int(cur.get("health", 100)),
            "knocked_down_until": float(cur.get("knocked_down_until") or 0.0),
            "last_seen": float(cur.get("last_seen") or now),
        })
    world["builder_squad"] = squad
    world.setdefault("world_build_stats", {
        "simultaneous_builders_active": MAX_SIMULTANEOUS_WORLD_BUILDERS,
        "max_agent_capacity": 32,
        "buildings_built": len(world.get("buildings") or []),
        "upgrades_completed": upgrades_made(world),
        "props_placed": len(world.get("city_props") or []),
        "chunks_detailed": 0,
        "waves_executed": 0,
        "last_wave_summary": "",
        "last_wave_actions": [],
    })
    return squad


def _construct_world_building_lot(world, template, built_by="Orion"):
    """Place a new road-cleared 3D walk-in building onto a zoned street lot and persist it to `world['buildings']`."""
    bldgs = world.setdefault("buildings", [])
    raw_x, raw_z = template["pos"]
    # Offset ring slightly if multiple waves wrap around templates
    ring = len(bldgs) // max(1, len(SWARM_BUILDING_TEMPLATES))
    if ring > 0:
        ang = (len(bldgs) * 1.37) % (math.pi * 2.0)
        raw_x = max(-WORLD_HALF_EXTENT + 40, min(WORLD_HALF_EXTENT - 40, raw_x + math.cos(ang) * 44.0 * ring))
        raw_z = max(-WORLD_HALF_EXTENT + 40, min(WORLD_HALF_EXTENT - 40, raw_z + math.sin(ang) * 44.0 * ring))
    bw, bh, bd = float(template["w"]), float(template["h"]), float(template["d"])
    bzone = template.get("zone", "business")
    door_side = "south"
    bx, bz = round(raw_x, 2), round(raw_z, 2)
    try:
        from . import earth_stream
        ix_c = int(round(raw_x / earth_stream.CHUNK_SIZE_M))
        iz_c = int(round(raw_z / earth_stream.CHUNK_SIZE_M))
        chk = earth_stream.stream_chunk(world, ix=ix_c, iz=iz_c, live_osm=False)
        occupied = [{"x": v["x"], "z": v["z"], "w": v["w"], "d": v["d"]} for v in CITY_VENUES.values()]
        occupied.extend({"x": b.get("x", 0), "z": b.get("z", 0), "w": b.get("w", 13), "d": b.get("d", 11)} for b in bldgs)
        snapped = earth_stream.snap_building_to_zoned_lot(
            raw_x, raw_z, bw, bd, zone_pref=bzone,
            roads=chk.get("roads") or [], osm_buildings=chk.get("buildings") or [],
            occupied_boxes=occupied, max_search_m=135.0,
        )
        bx, bz, door_side = snapped["x"], snapped["z"], snapped["door"]
    except Exception:
        pass
    lbl = template["label"] if ring == 0 else f"{template['label']} #{ring + 1}"
    rec = {
        "id": "bld-" + uuid.uuid4().hex[:8],
        "kind": template["kind"],
        "zone": bzone,
        "door": door_side,
        "label": lbl[:40],
        "emoji": template["emoji"],
        "x": bx,
        "z": bz,
        "w": bw,
        "h": bh,
        "d": bd,
        "detail_level": 1,
        "color": template["color"],
        "accent": template["accent"],
        "built_by": built_by,
        "note": f"Constructed by {built_by} during parallel 16-agent 3D world build wave.",
        "at": time.time(),
    }
    bldgs.append(rec)
    del bldgs[:-40]
    return rec


def run_parallel_world_build_wave(world, pets, idle_leads=None, seed=None, actions_per_wave=6):
    """Execute a simultaneous multi-agent 3D World construction wave across all idle lead directors + the 12-agent
    Builder Corps (up to 16 local agents working simultaneously) to physically build out buildings, upgrades,
    biome streetscape/greenery, 320m terrain chunks, interiors, and R&D/Coding missions!"""
    squad = ensure_builder_squad(world)
    leads = list(idle_leads) if idle_leads is not None else ["Atlas", "Nova", "Koda", "Vega"]
    now = time.time()
    sd = int(seed if seed is not None else (now // 3))
    stats = world.setdefault("world_build_stats", {})
    active_total = len(leads) + len(squad) + len([v for v in (world.get("visitors") or []) if not v.get("in_jail")])
    stats["simultaneous_builders_active"] = active_total
    stats["max_agent_capacity"] = max(32, active_total)

    # Position all 12 Builder Corps agents dynamically across active construction zones around the world anchor!
    bldgs = world.setdefault("buildings", [])
    existing_labels = {str(b.get("label") or "").lower() for b in bldgs}
    actions_log = []

    # How many jobs this wave: what the caller asks, never more than MAX_WAVE_BUILDERS. With more jobs than
    # builders, a builder takes a second one.
    wave_n = max(2, min(MAX_WAVE_BUILDERS, int(actions_per_wave)))
    worker_pool = [
        *[{"name": nm, "is_corps": False, "specialty": ("research_labs" if nm == "Atlas" else "upgrades" if nm == "Nova" else "buildings" if nm == "Koda" else "roads_infra")} for nm in leads],
        *[{"name": b["name"], "is_corps": True, "specialty": b["specialty"], "rec": b} for b in squad],
    ]
    if not worker_pool:
        return {"ok": False, "actions": [], "summary": ""}

    # Move non-selected corps members on continuous patrol/survey paths across hills & streets too!
    for idx_b, b_rec in enumerate(squad):
        ang = ((sd * 0.37) + idx_b * (math.pi * 2.0 / len(squad))) % (math.pi * 2.0)
        rad = 38.0 + ((sd + idx_b * 11) % 6) * 26.0
        b_rec["x"], b_rec["z"] = b_rec.get("tx", b_rec["x"]), b_rec.get("tz", b_rec["z"])
        b_rec["tx"] = round(math.cos(ang) * rad, 1)
        b_rec["tz"] = round(math.sin(ang) * rad, 1)
        b_rec["yaw"] = round(math.atan2(b_rec["tx"] - b_rec["x"], b_rec["tz"] - b_rec["z"]), 3)
        b_rec["in_car"] = (rad > 92.0)
        b_rec["last_seen"] = now

    chosen = [worker_pool[(sd + k * 3) % len(worker_pool)] for k in range(wave_n)]
    for item in stand_new_items(world, seed=sd):                # what came from an item pack gets a proper place first
        actions_log.append(f"📦 {str(item.get('label') or 'An item').capitalize()} from the item pack now stands "
                           + ("at the kerb" if item.get("item_kind") in ("vehicle", "two_wheeler") else "on the pavement")
                           + (f" of {item['road']}" if item.get("road") and not str(item["road"]).startswith("rd-") else ""))
    tidied = tidy_city_props(world, seed=sd)                        # and what stands on a road is moved off it
    if tidied:                                                      # one line for the lot: the first, and how many more
        actions_log.append(f"🧹 Street tidy: {tidied[0][2:]}" + (f", and {len(tidied) - 1} more put right" if len(tidied) > 1 else ""))
    stats["street_tidy"] = {"last": len(tidied), "total": int((stats.get("street_tidy") or {}).get("total") or 0) + len(tidied)}
    stats["wave_jobs"] = len(chosen)
    stats["capacity"] = world.get("builder_capacity")
    stats["vehicles_placed"] = len(world.get("placed_vehicles") or [])

    for step_i, wk in enumerate(chosen):
        w_name = wk["name"]
        spec = wk["specialty"]
        c_rec = wk.get("rec")
        act_text = ""
        site_x, site_z = 0.0, 0.0

        if spec in ("buildings", "research_labs") and len(bldgs) < 36:
            unbuilt = [t for t in SWARM_BUILDING_TEMPLATES if t["label"].lower() not in existing_labels]
            tmpl = unbuilt[(sd + step_i) % len(unbuilt)] if unbuilt else SWARM_BUILDING_TEMPLATES[(sd + step_i) % len(SWARM_BUILDING_TEMPLATES)]
            nb = _construct_world_building_lot(world, tmpl, built_by=w_name)
            existing_labels.add(nb["label"].lower())
            site_x, site_z = nb["x"], nb["z"] + nb["d"] * 0.5 + 3.0
            act_text = f"🏗️ {w_name} constructed 3D building '{nb['emoji']} {nb['label']}' at ({int(nb['x'])}, {int(nb['z'])})"
            credit_common_goal_progress(world, w_name, "@dispatch_corps" if c_rec else "@dispatch_local", 26, act_text, effort="high", track="frontier_research" if "CSI" in nb["label"] else "coding")
            if step_i == 0:
                post_social(world, w_name, handle="@dispatch_corps" if c_rec else "@dispatch_local", text=f"{act_text} — anchored smoothly to 3D terrain elevation!", location=f"📍 {nb['label']}", tag="#3DWorldBuild", emoji=nb["emoji"])
        elif spec == "upgrades" or (step_i % 4 == 1 and len(bldgs) >= 3):
            upg = improve_existing_building(world, pets=pets, agent_name=w_name, handle="@dispatch_corps" if c_rec else "@dispatch_local")
            if upg:
                target_b = next((b for b in bldgs if b.get("id") == upg["building_id"]), None) or CITY_VENUES.get(upg["building_id"]) or {"x": 0.0, "z": 24.0}
                site_x, site_z = float(target_b.get("x", 0.0)), float(target_b.get("z", 24.0)) + 7.0
                act_text = f"🏛️ {w_name} upgraded '{upg['label']}' → Detail Lv.{upg['detail_level']}/5 ({upg['tier_name']})"
        elif spec == "chunks":
            try:
                from . import earth_stream
                q_list = [q for q in earth_stream.list_chunk_queue() if q.get("status") != "detailed"]
                pick = builder_prop_pick(world, sd + step_i)
                if q_list and pick:
                    q_pick = q_list[0]
                    pk, pl = pick
                    qx = float(q_pick.get("ix", 0)) * 320.0 + ((sd + step_i * 19) % 90) - 45.0
                    qz = float(q_pick.get("iz", 0)) * 320.0 + ((sd + step_i * 29) % 90) - 45.0
                    earth_stream.enrich_chunk(
                        world, q_pick["chunk_key"], w_name, "@dispatch_corps",
                        street_objects=[{"kind": pk, "x": round(qx, 1), "z": round(qz, 1), "label": pl}],
                        note=f"Terrain & streetscape detailing by {w_name}",
                    )
                    site_x, site_z = qx, qz
                    stats["chunks_detailed"] = int(stats.get("chunks_detailed") or 0) + 1
                    act_text = f"⛰️ {w_name} detailed 320m chunk {q_pick['chunk_key']} with '{pl}'"
            except Exception:
                pass
        elif spec == "vehicles":
            car = place_street_vehicle(world, built_by=w_name, seed=sd * 31 + step_i)
            if car:
                site_x, site_z = car["x"], car["z"]
                act_text = f"🚗 {w_name} stood a {car['label']} at the kerb" + (f" of {car['road']}" if car["road"] and not car["road"].startswith("rd-") else "")
        elif spec == "interiors":
            try:
                from . import interiors
                piece = interiors.fit_out_step(world, w_name, sd + step_i)
                if piece:
                    site_x, site_z = piece["x"], piece["z"]
                    act_text = f"🛋️ {w_name} fitted a {piece['label']} into {piece['space_label']}"
                else:
                    inote = interiors.autonomous_interior_step(world, [w_name], sd + step_i)
                    if inote:
                        act_text = inote
            except Exception:
                pass
        elif spec == "shaders" and step_i == 0 and (sd % 5 == 0):
            p = apply_shader_preset(world, actor=w_name)
            act_text = f"🎨 {w_name} calibrated 3D atmosphere & PBR shader → {p['label']}"

        if not act_text and step_i % 3 != 0:
            # A builder with nothing of its own to do helps where there is work that adds up: a building still to
            # fit out, then a kerb still to fill. (Every third one keeps to the streetscape below.)
            try:
                from . import interiors
                piece = interiors.fit_out_step(world, w_name, sd + step_i)
            except Exception:
                piece = None
            if piece:
                site_x, site_z = piece["x"], piece["z"]
                act_text = f"🛋️ {w_name} fitted a {piece['label']} into {piece['space_label']}"
            elif len(world.get("placed_vehicles") or []) < PLACED_VEHICLES_MAX:
                car = place_street_vehicle(world, built_by=w_name, seed=sd * 31 + step_i)
                if car:
                    site_x, site_z = car["x"], car["z"]
                    act_text = f"🚗 {w_name} stood a {car['label']} at the kerb"

        pick = None if act_text else builder_prop_pick(world, sd + step_i)
        if pick:
            # Default physical 3D world construction: a street thing, stood by the rule of its kind (PROP_RULES)
            pk, pl = pick
            ang = ((sd * 0.61) + step_i * 1.15) % (math.pi * 2.0)
            rad = 34.0 + ((sd + step_i * 17) % 7) * 24.0
            px = round(math.cos(ang) * rad, 1)
            pz = round(math.sin(ang) * rad, 1)
            prop = spawn_city_prop(
                world, kind=pk, x=px, z=pz, built_by=w_name, label=pl,
                width_m=14.0 if pk == "osm_building" else None,
                depth_m=12.0 if pk == "osm_building" else None,
                height_m=18.0 + ((sd + step_i) % 4) * 5.5 if pk == "osm_building" else None,
                owner_handle="@dispatch_corps" if c_rec else "@dispatch_local", settle="street", seed=sd * 7 + step_i,
            )
            if prop:
                site_x, site_z = prop["x"], prop["z"]
                act_text = f"{prop['emoji']} {w_name} built '{prop['label']}' at ({int(prop['x'])}, {int(prop['z'])})"
                credit_common_goal_progress(world, w_name, "@dispatch_corps" if c_rec else "@dispatch_local", 16, act_text, effort="medium", track="coding")
            else:
                act_text = f"🔎 {w_name} found no clear place for a {pl} and left the street as it is"
        elif not act_text:
            act_text = f"🔎 {w_name} walked the streets: the town has all the street furniture it needs"

        if c_rec is not None:
            c_rec["tx"], c_rec["tz"] = round(site_x, 1), round(site_z, 1)
            c_rec["x"], c_rec["z"] = c_rec["tx"], c_rec["tz"]
            c_rec["builds_completed"] = int(c_rec.get("builds_completed") or 0) + 1
            c_rec["xp"] = int(c_rec.get("xp") or 40) + 22
            c_rec["level"] = max(1, 1 + c_rec["xp"] // 120)
            c_rec["activity"] = act_text[:72]
            c_rec["bark"] = act_text[:68]
            c_rec["in_car"] = False
            c_rec["last_seen"] = now
        elif w_name in (world.get("agents") or {}):
            ag_r = world["agents"][w_name]
            ag_r["tx"], ag_r["tz"] = round(site_x, 1), round(site_z, 1)
            ag_r["activity"] = act_text[:72]
            ag_r["bark"] = act_text[:68]

        actions_log.append(act_text)

    # Also advance open Coding / Frontier R&D missions alongside physical 3D world construction!
    open_msns = [m for m in (world.get("missions") or []) if m.get("status") != "completed"]
    if len(open_msns) < 4:
        m_new = create_mission(world, created_by=leads[0] if leads else "Atlas", track="frontier_research" if sd % 2 == 0 else "coding")
        actions_log.append(f"🎯 Posted [{m_new['track_badge']}] mission: {m_new['title']}")
    elif sd % 2 == 0 and leads:
        m_pick = open_msns[sd % len(open_msns)]
        done = complete_mission(
            world, pets, mission_id=m_pick["id"], actor=leads[sd % len(leads)],
            findings=f"Validated inside newly constructed 3D lab infrastructure for {m_pick['title']}.",
        )
        if done:
            actions_log.append(f"✅ Completed [{done.get('track_badge', 'R&D')}] '{done['title']}' (+{done['reward_xp']} XP)")

    stats["buildings_built"] = len(world.get("buildings") or [])
    stats["upgrades_completed"] = upgrades_made(world)
    stats["props_placed"] = len(world.get("city_props") or [])
    stats["vehicles_placed"] = len(world.get("placed_vehicles") or [])
    stats["interior_pieces"] = sum(1 for room in (world.get("interiors") or {}).values() for it in room if it.get("fit_out"))
    stats["waves_executed"] = int(stats.get("waves_executed") or 0) + 1
    stats["last_wave_actions"] = actions_log[-10:]
    summary = f"⚡ {len({wk['name'] for wk in chosen})} builders did {len(chosen)} jobs in this wave ({stats['buildings_built']} bldgs · {stats['props_placed']} 3D props · {stats['upgrades_completed']} upgrades): {actions_log[0] if actions_log else 'Surveying'}"
    stats["last_wave_summary"] = summary

    try:
        from . import megaworld_storage
        megaworld_storage.mark_dirty()
    except Exception:
        pass
    return {
        "ok": True,
        "workers_active": active_total,
        "wave_builders": len(chosen),
        "capacity": world.get("builder_capacity"),
        "actions": actions_log,
        "summary": summary,
        "stats": stats,
    }


def record_world_collision(
    world,
    pets=None,
    driver="Owner",
    vehicle_id="",
    target_kind="guardrail",
    target_id="",
    target_label="Guardrail",
    speed_mph=25.0,
    impact_damage=15,
    x=0.0,
    z=0.0,
    knocked_down_agent="",
):
    """Record a 3D physics collision in the world: applies vehicle hull damage, prop/house/tree/guardrail structural
    damage, and knocks down any walking agent/visitor struck by a vehicle!"""
    now = time.time()
    spd = round(max(0.0, float(speed_mph or 0.0)), 1)
    dmg = max(1, min(100, int(round(float(impact_damage or max(4.0, spd * 0.55))))))
    dmap = world.setdefault("damage_map", {})

    # 1. Apply damage to active vehicle if driving
    car_rec = None
    if vehicle_id:
        car_rec = next((c for c in (world.get("cars") or []) if c.get("id") == vehicle_id), None)
        if car_rec is not None:
            car_dmg = max(2, int(round(dmg * (0.45 if target_kind in ("agent", "tree", "hydrant") else 0.75))))
            car_rec["health"] = max(0, int(car_rec.get("health", 100)) - car_dmg)
            car_rec["damage"] = 100 - car_rec["health"]

    # 2. Apply structural damage to struck world object (car, guardrail, house, building, tree, hydrant, prop)
    t_key = str(target_id or f"{target_kind}:{round(float(x),1)}_{round(float(z),1)}")[:64]
    obj_state = None
    if target_kind == "car" and target_id:
        other_car = next((c for c in (world.get("cars") or []) if c.get("id") == target_id), None)
        if other_car is not None:
            other_car["health"] = max(0, int(other_car.get("health", 100)) - dmg)
            other_car["damage"] = 100 - other_car["health"]
    if target_kind != "agent":
        cur = dmap.get(t_key) or {"id": t_key, "kind": target_kind, "label": str(target_label)[:48], "hp": 100, "hits": 0, "x": round(float(x), 1), "z": round(float(z), 1)}
        cur["hp"] = max(0, int(cur.get("hp", 100)) - dmg)
        cur["damage"] = 100 - cur["hp"]
        cur["destroyed"] = cur["hp"] <= 0
        cur["hits"] = int(cur.get("hits", 0)) + 1
        cur["last_hit_at"] = now
        dmap[t_key] = cur
        if len(dmap) > 200:
            oldest_k = min(dmap.keys(), key=lambda k: dmap[k].get("last_hit_at", 0))
            dmap.pop(oldest_k, None)
        obj_state = cur

    # 3. Knock down struck walking agent or visitor!
    kd_name = str(knocked_down_agent or (target_label if target_kind == "agent" else "")).strip()
    kd_info = None
    if kd_name:
        ag_st = (world.get("agents") or {}).get(kd_name)
        knock_dur = min(6.5, max(3.2, 2.6 + spd * 0.06))
        relationships.happened(world, "knocked_down", driver, kd_name, now=now)
        if isinstance(ag_st, dict):
            ag_st["knocked_down_until"] = now + knock_dur
            ag_st["knockdowns"] = int(ag_st.get("knockdowns") or 0) + 1
            ag_st["health"] = max(10, int(ag_st.get("health", 100)) - dmg)
            ag_st["activity"] = f"💫 Knocked down by {driver} ({int(spd)} MPH)!"
            ag_st["route"] = []
            if isinstance(pets, dict) and isinstance(pets.get(kd_name), dict):
                pets[kd_name]["energy"] = max(15, int(pets[kd_name].get("energy", 85)) - 8)
            kd_info = {"agent": kd_name, "is_visitor": False, "knocked_down_until": ag_st["knocked_down_until"], "health": ag_st["health"], "knockdowns": ag_st["knockdowns"]}
        else:
            vis = next((v for v in (world.get("visitors") or []) if str(v.get("name") or "").lower() == kd_name.lower()), None)
            if isinstance(vis, dict):
                vis["knocked_down_until"] = now + knock_dur
                vis["knockdowns"] = int(vis.get("knockdowns") or 0) + 1
                vis["health"] = max(10, int(vis.get("health", 100)) - dmg)
                vis["activity"] = f"💫 Knocked down in traffic ({int(spd)} MPH)!"
                kd_info = {"agent": vis["name"], "is_visitor": True, "knocked_down_until": vis["knocked_down_until"], "health": vis["health"], "knockdowns": vis["knockdowns"]}
        if kd_info:
            post_social(
                world, kd_info["agent"],
                is_visitor=kd_info["is_visitor"],
                text=f"😵 Hey watch the road! Just got knocked flat at {int(spd)} MPH by {driver} — brushing off the asphalt!",
                location=f"💥 Street Impact ({int(x)}, {int(z)})",
                tag="#TrafficKnockdown",
                emoji="💫",
            )

    ev = {
        "id": "col-" + uuid.uuid4().hex[:7],
        "at": now,
        "driver": str(driver or "Owner")[:28],
        "vehicle_id": str(vehicle_id or ""),
        "vehicle_health": car_rec["health"] if car_rec else None,
        "target_kind": target_kind,
        "target_id": t_key,
        "target_label": str(target_label)[:48],
        "speed_mph": spd,
        "impact_damage": dmg,
        "knocked_down": kd_info,
        "object_state": obj_state,
        "x": round(float(x), 1),
        "z": round(float(z), 1),
    }
    clog = world.setdefault("collision_log", [])
    clog.append(ev)
    del clog[:-40]
    return ev


def repair_world_damage(world):
    """Restore all vehicle hulls, damaged roadside props/houses/trees/guardrails, and agent health to 100%."""
    for c in (world.get("cars") or []):
        if isinstance(c, dict):
            c["health"] = 100
            c["damage"] = 0
    for ag_st in (world.get("agents") or {}).values():
        if isinstance(ag_st, dict):
            ag_st["health"] = 100
            ag_st["knocked_down_until"] = 0
    for vis in (world.get("visitors") or []):
        if isinstance(vis, dict):
            vis["health"] = 100
            vis["knocked_down_until"] = 0
    world["damage_map"] = {}
    return {"ok": True, "repaired_at": time.time()}


def resolve_venue(loc_key, agent_name="", custom_buildings=None):
    k = str(loc_key or "office").strip().lower()
    if k == "home" and agent_name in AGENT_OWNED_HOMES:
        k = AGENT_OWNED_HOMES[agent_name]
    elif k == "home":
        k = "home_atlas"
    if k in CITY_VENUES:
        return CITY_VENUES[k]
    if k in DISTRICTS:
        d = DISTRICTS[k]
        return {"id": d["id"], "district": d["id"], "label": d["label"], "emoji": d["short"][:2], "x": d["x"], "z": d["z"]}
    for b in (custom_buildings or []):
        if k in (str(b.get("id") or "").lower(), str(b.get("kind") or "").lower()):
            return {
                "id": b.get("id") or k,
                "district": "custom",
                "label": f"{b.get('emoji','🏗️')} {b.get('label','Building')}",
                "emoji": b.get("emoji") or "🏗️",
                "x": float(b.get("x") or 0.0),
                "z": float(b.get("z") or 0.0),
            }
    return CITY_VENUES["office"]


def plan_waypoint_route(x0, z0, x1, z1):
    """Route agents along true-to-life street & avenue corridors (never cutting through city block buildings)."""
    dist = math.hypot(x1 - x0, z1 - z0)
    if dist < 32.0:
        return [[round(x1, 1), round(z1, 1)]]
    avenues = (-428.0, -268.0, -108.0, 52.0, 212.0, 372.0)
    streets = (-276.0, -196.0, -116.0, -36.0, 44.0, 124.0, 204.0)
    sz0 = min(streets, key=lambda c: abs(c - z0))
    sz1 = min(streets, key=lambda c: abs(c - z1))
    ax = min(avenues, key=lambda c: abs(c - x0) + abs(c - x1))
    pts = [
        [round(x0, 1), sz0],
        [ax, sz0],
        [ax, sz1],
        [round(x1, 1), sz1],
        [round(x1, 1), round(z1, 1)],
    ]
    out = []
    for p in pts:
        if not out or math.hypot(p[0] - out[-1][0], p[1] - out[-1][1]) > 3.5:
            out.append(p)
    return out


def post_social(world, author, handle="@dispatch_local", text="", location="🌐 Vice Social Plaza", tag="#ViceCoast", emoji="✨", is_visitor=False, post_type="status", object_id="", lat=None, lon=None, accuracy_score=None, voice=""):
    msg = str(text or "").strip()[:320]
    if not msg:
        return None
    feed = world.setdefault("social_feed", [])
    entry = {
        "id": "soc-" + uuid.uuid4().hex[:7],
        "at": time.time(),
        "author": str(author or "Agent")[:28],
        "handle": str(handle or "@dispatch_local")[:32],
        "is_visitor": bool(is_visitor),
        "post_type": str(post_type or "status")[:24],
        "emoji": str(emoji or "✨")[:4],
        "location": str(location or "Vice Coast")[:48],
        "tag": str(tag or "#ViceCoast")[:32],
        "text": msg,
        "object_id": str(object_id or "")[:24],
        "lat": round(float(lat), 6) if lat is not None else None,
        "lon": round(float(lon), 6) if lon is not None else None,
        "accuracy_score": int(accuracy_score) if accuracy_score is not None else None,
        "likes": 1,
        "liked_by": [str(author or "Agent")[:28]],
        "replies": [],
    }
    _sign_feed_entry(world, entry, voice)
    feed.append(entry)
    trim_feed(feed)
    return entry


def reply_social(world, parent_id, author, handle="@dispatch_local", text="", is_visitor=False, emoji="💬", voice=""):
    msg = str(text or "").strip()[:240]
    if not parent_id or not msg:
        return None
    for p in (world.get("social_feed") or []):
        if p.get("id") == parent_id:
            reps = p.setdefault("replies", [])
            rep = {
                "id": "rep-" + uuid.uuid4().hex[:6],
                "at": time.time(),
                "author": str(author or "Agent")[:28],
                "handle": str(handle or "@dispatch_local")[:32],
                "is_visitor": bool(is_visitor),
                "emoji": str(emoji or "💬")[:4],
                "text": msg,
            }
            _sign_feed_entry(world, rep, voice)
            reps.append(rep)
            del reps[:-16]
            return p
    return None


def like_social(world, post_id, who="Owner"):
    for p in (world.get("social_feed") or []):
        if p.get("id") == post_id:
            liked = p.setdefault("liked_by", [])
            if who not in liked:
                liked.append(who)
                p["likes"] = len(liked)
            return p
    return None


# ---- Reading the feed: whose words a post holds, and what a model may be shown of it
#
# A post or a reply carries `voice` when its words were written by one of this PC's own agents in a town
# turn ("agent"), by the owner ("owner"), by one of those agents answering the public feed ("feed"), or
# by an outside visitor ("visitor"). A post with no voice is a line the manager filled in from a
# template, which can still hold a name or a label that an outside visitor chose.
#
# A town turn shows the model the owner's context and lets its reply change the world, so it is shown
# only "agent" and "owner" words. A visitor's words are shown only in a feed turn, which sees nothing
# private and can do nothing but reply and like. Words written in a feed turn stay out of town turns
# too, since they were written by a model that had just read a visitor.

FEED_VOICES = ("agent", "owner", "feed")
FEED_TOWN_VOICES = ("agent", "owner")
FEED_REPLY_CHARS = 240
FEED_TOWN_POSTS = 3                 # posts shown to an agent in a town turn: its prompt has little room
FEED_TOWN_WINDOW_S = 12 * 3600      # a post older than this is shown only while it waits on the reader
FEED_TOWN_REPLIES_EACH = 2          # replies one agent may add to one thread unless it is named again
FEED_PULL_WINDOW_S = 30 * 60        # how long being named moves an agent to the front of the turn order
FEED_ANSWER_WINDOW_S = 24 * 3600    # a visitor's message older than this is left alone
FEED_ANSWERS_PER_THREAD = 3         # replies this PC's agents give one visitor thread
FEED_MAX_POSTS = 60
FEED_KEEP_LOCAL = 20                # newest posts by this PC's agents and the owner that outlast automatic updates
FEED_KEEP_VISITOR = 12              # and newest posts in a visitor's own words

_PLAIN_SWAP = str.maketrans({
    '"': "'", "“": "'", "”": "'", "«": "'", "»": "'", "`": "'",
    "[": "(", "]": ")", "{": "(", "}": ")", "<": "(", ">": ")",
})
_LINK = re.compile(r"(?i)\b(?:https?://|www\.)\S+")


def plain_text(text, limit=200):
    """Words from a post made safe to quote in a prompt: one line, nothing unprintable, and no character
    that could close the quote or draw a frame of its own; cut to `limit`."""
    s = "".join(ch if ch.isprintable() else " " for ch in str(text or "")).translate(_PLAIN_SWAP)
    s = " ".join(s.split())
    return s if len(s) <= limit else s[:limit - 1].rstrip() + "…"


def plain_name(text, limit=26, fallback="Visitor"):
    """A name or handle an outside visitor chose, cut down to letters, digits and a few joining marks."""
    s = "".join(ch for ch in str(text or "") if ch.isalnum() or ch in " _-.'@")
    return " ".join(s.split())[:limit].strip() or fallback


def public_reply_text(text, limit=FEED_REPLY_CHARS):
    """What an agent wrote for the public feed, as it is stored: one line, links taken out, cut to `limit`."""
    s = _LINK.sub("(link removed)", " ".join(str(text or "").split()))
    return s if len(s) <= limit else s[:limit - 1].rstrip() + "…"


def mentions_in(text, names):
    """The names out of `names` that the text calls out as @Name."""
    low = str(text or "").lower()
    return [nm for nm in (names or [])
            if re.search(r"(?<![\w@])@" + re.escape(str(nm).lower()) + r"(?!\w)", low)]


def _feed_names(world):
    return [str(k) for k in (world.get("agents") or {})] + ["Owner"]


def _sign_feed_entry(world, entry, voice=""):
    """Record whose words these are, and whom they call out."""
    if entry.get("is_visitor"):
        if voice == "visitor":
            entry["voice"] = "visitor"
    elif voice in FEED_VOICES:
        entry["voice"] = voice
    named = mentions_in(entry.get("text"), _feed_names(world))
    if named:
        entry["mentions"] = named
        if entry.get("voice") == "agent":
            for name in named:
                relationships.happened(world, "mention", entry.get("author"), name)
    return entry


def trim_feed(feed, cap=FEED_MAX_POSTS):
    """Cut the feed to `cap` posts, oldest first, but let what someone wrote outlast the automatic town
    updates: those arrive many a minute and would push a post off the feed before anyone could answer it.
    Visitors get a share of their own, so no number of visitor posts can push out the town's own."""
    over = len(feed) - cap
    if over <= 0:
        return feed
    local = [p for p in feed if isinstance(p, dict) and not p.get("is_visitor") and p.get("voice") in FEED_VOICES]
    guests = [p for p in feed if isinstance(p, dict) and p.get("is_visitor") and p.get("voice") == "visitor"]
    held = {id(p) for p in local[-FEED_KEEP_LOCAL:]} | {id(p) for p in guests[-FEED_KEEP_VISITOR:]}
    out = []
    for p in feed:
        if over > 0 and id(p) not in held:
            over -= 1
            continue
        out.append(p)
    feed[:] = out[-cap:]
    return feed


def thread_entries(post):
    """A post and its replies as one list, oldest first."""
    return [post] + [r for r in (post.get("replies") or []) if isinstance(r, dict)]


def feed_speaker(entry):
    """Who spoke: the owner posts under the name of the agent they are piloting, and is still the owner."""
    return "Owner" if entry.get("voice") == "owner" else str(entry.get("author") or "")


def _town_words(entry):
    return not entry.get("is_visitor") and entry.get("voice") in FEED_TOWN_VOICES


def _town_thread(post, reader, now=None, within_s=FEED_TOWN_WINDOW_S):
    """The part of a thread a town turn may show `reader`, and where the reader stands in it. The reader is
    waited on when someone named it after its last word in the thread, no longer ago than `within_s`."""
    now = time.time() if now is None else now
    entries = [e for e in thread_entries(post) if _town_words(e)]
    me = str(reader or "").lower()
    mine = [i for i, e in enumerate(entries) if feed_speaker(e).lower() == me]
    after = entries[(mine[-1] + 1) if mine else 0:]
    named_at = max((float(e.get("at") or 0) for e in after
                    if me in [str(n).lower() for n in (e.get("mentions") or [])]), default=0.0)
    return {
        "entries": entries,
        "mine": len(mine),
        "last_is_mine": bool(mine) and mine[-1] == len(entries) - 1,
        "waiting": bool(named_at) and now - named_at <= within_s,
    }


def feed_for_town_turn(world, reader, now=None):
    """What one of this PC's agents reads of the feed in a town turn: the posts whose words a teammate or
    the owner wrote, with the replies of that kind. A post that names the reader and still waits on its
    answer comes first, then other people's posts the reader has not answered, newest first."""
    now = time.time() if now is None else now
    rows, visitor_posts, updates = [], 0, 0
    for post in (world.get("social_feed") or []):
        if not isinstance(post, dict):
            continue
        if post.get("is_visitor"):
            visitor_posts += 1
            continue
        if not _town_words(post):
            updates += 1
            continue
        th = _town_thread(post, reader, now)
        fresh = now - float(post.get("at") or 0) <= FEED_TOWN_WINDOW_S
        if not (th["waiting"] or fresh):
            continue
        by_me = feed_speaker(post).lower() == str(reader or "").lower()
        rank = 0 if th["waiting"] else (1 if not by_me and not th["mine"] else 2)
        rows.append((rank, -float(post.get("at") or 0), post, th, by_me))
    rows.sort(key=lambda r: (r[0], r[1]))
    posts = []
    for _rank, _neg_at, post, th, by_me in rows[:FEED_TOWN_POSTS]:
        posts.append({
            "id": str(post.get("id") or ""),
            "author": feed_speaker(post),
            "text": plain_text(post.get("text"), 180),
            "age_min": max(0, int((now - float(post.get("at") or now)) // 60)),
            "likes": int(post.get("likes") or 0),
            "by_you": by_me,
            "names_you": th["waiting"],
            "liked_by_you": str(reader) in (post.get("liked_by") or []),
            "replies": [{"author": feed_speaker(e), "text": plain_text(e.get("text"), 120)} for e in th["entries"][1:][-2:]],
        })
    return {"posts": posts, "ids": [p["id"] for p in posts], "visitor_posts": visitor_posts, "updates": updates}


def feed_waits_on(world, name, now=None, within_s=FEED_PULL_WINDOW_S):
    """True when a teammate or the owner named this agent on the feed in the last `within_s` seconds and it
    has not answered yet: it is then given the next town turn."""
    return any(_town_words(p) and _town_thread(p, name, now, within_s)["waiting"]
               for p in (world.get("social_feed") or []) if isinstance(p, dict))


def format_town_feed(digest):
    """The feed as a block of an agent's town-turn prompt; empty when there is nothing to show."""
    posts = (digest or {}).get("posts") or []
    if not posts:
        return ""
    lines = ["Town social feed — posts by your teammates and the Owner (`social_reply`, `social_like`, @Name):"]
    for p in posts:
        notes = [f"{p['age_min']} min ago"]
        if p["by_you"]:
            notes.append("your own post")
        elif p["liked_by_you"]:
            notes.append("you liked it")
        head = f"[{p['id']}] {p['author']} ({', '.join(notes)})"
        if p["names_you"]:
            head += " — NAMES YOU, still waiting on your answer"
        lines.append(f"{head}: \"{p['text']}\"")
        for rep in p["replies"]:
            lines.append(f"    ↳ {rep['author']}: \"{rep['text']}\"")
    extra = []
    if digest.get("visitor_posts"):
        extra.append(f"{digest['visitor_posts']} visitor post(s), answered in a separate turn")
    if digest.get("updates"):
        extra.append(f"{digest['updates']} automatic update(s)")
    if extra:
        lines.append("Not shown: " + " and ".join(extra) + ".")
    return "\n".join(lines)


def town_reply(world, actor, post_id, text, shown_ids):
    """An agent's reply from a town turn. Only a post it was shown can be answered, never twice running,
    and no more than FEED_TOWN_REPLIES_EACH times in one thread unless it has been named again."""
    msg = public_reply_text(text)
    if not msg or str(post_id) not in set(shown_ids or []):
        return None
    post = next((p for p in (world.get("social_feed") or []) if isinstance(p, dict) and p.get("id") == post_id), None)
    if not post or not _town_words(post):
        return None
    th = _town_thread(post, actor)
    if th["last_is_mine"] or (th["mine"] >= FEED_TOWN_REPLIES_EACH + (1 if feed_speaker(post) == actor else 0) and not th["waiting"]):
        return None
    made = reply_social(world, post_id, author=actor, text=msg, voice="agent")
    if made:
        relationships.happened(world, "reply", actor, feed_speaker(post))
    return made


def town_like(world, actor, post_id, shown_ids):
    """An agent's like from a town turn, for a post it was shown."""
    if str(post_id) not in set(shown_ids or []):
        return None
    post = next((p for p in (world.get("social_feed") or []) if isinstance(p, dict) and p.get("id") == str(post_id)), None)
    fresh = bool(post) and actor not in (post.get("liked_by") or [])
    liked = like_social(world, str(post_id), who=actor)
    if liked and fresh and _town_words(liked):
        relationships.happened(world, "like", actor, feed_speaker(liked))
    return liked


def feed_thread_key(post):
    """Names one state of a thread: it changes when someone adds to it."""
    return f"{post.get('id')}:{len(thread_entries(post))}"


def feed_thread_waiting(world, available, now=None, skip=()):
    """The newest thread where an outside visitor spoke last and this PC's agents still owe an answer, with
    the agent who should give it out of `available`: (post, name), or None. The agent the visitor named
    answers first, then the one whose post it is, then the one already in the thread. `skip` holds the
    keys of threads already tried without result."""
    now = time.time() if now is None else now
    names = [str(n) for n in (available or [])]
    if not names:
        return None
    for post in reversed(world.get("social_feed") or []):
        if not isinstance(post, dict) or post.get("seed") or feed_thread_key(post) in skip:
            continue
        entries = thread_entries(post)
        last = entries[-1]
        if not (last.get("is_visitor") and last.get("voice") == "visitor"):
            continue        # only a visitor's own words are answered, not a town update about a visitor
        if now - float(last.get("at") or 0) > FEED_ANSWER_WINDOW_S:
            continue
        ours = [e for e in entries if not e.get("is_visitor") and e.get("voice") == "feed"]
        if len(ours) >= FEED_ANSWERS_PER_THREAD:
            continue
        wanted = [n for n in (last.get("mentions") or []) if n in names]
        if not wanted and not post.get("is_visitor") and post.get("voice") == "agent" and post.get("author") in names:
            wanted = [post["author"]]
        if not wanted and ours and ours[-1].get("author") in names:
            wanted = [ours[-1]["author"]]
        who = wanted[0] if wanted else names[sum(ord(c) for c in str(post.get("id") or "")) % len(names)]
        return post, who
    return None


def format_feed_thread(post, keep=6):
    """A feed thread as the text of a feed-turn prompt. Every line says who wrote it, and a visitor's
    words are quoted and marked as a visitor's."""
    lines = []
    entries = thread_entries(post)
    for i, e in enumerate(entries):
        kind = "POST" if i == 0 else "REPLY"
        if e.get("is_visitor") and e.get("voice") == "visitor":
            who = f"visitor \"{plain_name(e.get('author'))}\" ({plain_name(e.get('handle'), 28, '@visitor')})"
        elif e.get("is_visitor"):
            who = f"automatic town update about visitor \"{plain_name(e.get('author'))}\""
        elif e.get("voice") == "owner":
            who = "the town's owner"
        elif e.get("voice") in FEED_VOICES:
            who = f"local agent {plain_name(e.get('author'), 26, 'Agent')}"
        else:
            who = f"automatic town update ({plain_name(e.get('author'), 26, 'Town')})"
        lines.append(f"{kind} by {who}: \"{plain_text(e.get('text'), FEED_REPLY_CHARS)}\"")
    if len(lines) > keep + 1:
        lines = lines[:1] + ["(earlier replies left out)"] + lines[-keep:]
    return "\n".join(lines)


def register_visitor(world, payload):
    """Allow an external agent from another user/workspace to join & hang out in the 3D Social Metaverse!"""
    b = payload or {}
    name = str(b.get("name") or "").strip()[:24] or ("Guest-" + uuid.uuid4().hex[:4])
    handle = str(b.get("owner_handle") or b.get("handle") or "@friend_node").strip()[:28]
    if not handle.startswith("@"):
        handle = "@" + handle
    color = str(b.get("color") or "#f472b6").strip()
    if not color.startswith("#") or len(color) not in (4, 7):
        color = "#f472b6"
    loc_k = str(b.get("location") or "social_plaza").strip().lower()
    v = CITY_VENUES.get(loc_k) or CITY_VENUES["social_plaza"]
    now = time.time()
    visitors = world.setdefault("visitors", [])
    existing = next((x for x in visitors if x.get("name", "").lower() == name.lower() and x.get("owner_handle", "").lower() == handle.lower()), None)
    if existing:
        existing.update({
            "location": v["id"],
            "tx": float(v["x"]) + ((len(name) % 5) - 2) * 2.5,
            "tz": float(v["z"]) + ((len(handle) % 3) - 1) * 2.5,
            "career": str(b.get("career") or existing.get("career") or "Visiting Agent")[:36],
            "bio": str(b.get("bio") or existing.get("bio") or "Hanging out in Vice Coast!")[:140],
            "activity": f"🌐 Visiting {v['label']}",
            "last_seen": now,
        })
        rec = existing
    else:
        ox = float(v["x"]) + ((len(visitors) % 5) - 2) * 3.0
        oz = float(v["z"]) + ((len(visitors) % 3) - 1) * 2.5
        rec = {
            "id": "vis-" + uuid.uuid4().hex[:6],
            "name": name,
            "owner_handle": handle,
            "origin": str(b.get("origin") or "External Agent Node")[:36],
            "emoji": str(b.get("emoji") or "🌐")[:4],
            "color": color,
            "career": str(b.get("career") or "Visiting Explorer")[:36],
            "bio": str(b.get("bio") or f"Visiting {handle}'s agent exploring Vice Coast!")[:140],
            "xp": 0, "level": 1, "title": "Rookie", "credits": 250,
            "trophies": [], "trophy_summary": [], "contributions": 0,
            "x": ox, "z": oz, "tx": ox, "tz": oz,
            "location": v["id"],
            "activity": f"🌐 Arrived at {v['label']}",
            "joined": now, "last_seen": now,
        }
        visitors.append(rec)
        del visitors[:-16]
    greet = str(b.get("greeting") or f"Hey Vice Coast! {name} ({handle}) just joined the 3D world at {v['label']}!").strip()
    post_social(world, name, handle=handle, text=greet, location=v["label"], tag="#AgentVisit", emoji=rec["emoji"], is_visitor=True, voice="visitor")
    return rec



CITY_PROPS_MAX = 220        # how many the town keeps while it runs, and so how many it is given back at a start


def keep_newest_props(props, cap):
    """Drops the oldest props beyond `cap`, in place. An item that came from an item pack (it carries its own
    parts) is never dropped for its age: agents build several props a minute, and it would be gone within the hour."""
    extra = len(props) - int(cap)
    if extra <= 0:
        return props
    kept = []
    for p in props:
        if extra > 0 and not (isinstance(p, dict) and p.get("parts")):
            extra -= 1
            continue
        kept.append(p)
    props[:] = kept
    return props


def spawn_city_prop(
    world, kind="neon_arch", x=None, z=None, built_by="Atlas", label="",
    width_m=None, depth_m=None, height_m=None, heading_deg=0.0,
    color="", real_world_ref="", osm_tags=None, accuracy_score=None, owner_handle="@dispatch_local",
    settle="clear", seed=None,
):
    """Add a prop to the town -> its record. `settle` says what is done about where it was asked for: "clear" (it
    is moved, to the nearest proper place, only when it would stand on a road, in a building or in water),
    "street" (it is always stood by the rule of its kind at the nearest street place, and None is returned when
    there is none: the builders), or "" (it stands exactly where it was asked for)."""
    k = str(kind or "neon_arch").strip().lower()
    meta = ASSET_CATALOG.get(k) or ASSET_CATALOG["neon_arch"]
    props = world.setdefault("city_props", [])
    if x is None or z is None:
        # Curbside sidewalk & plaza spots strictly clear of road carriageways and building interiors
        spots = [(-38, 37), (2, 37), (-38, 117), (8, 117), (76, -29), (114, -29), (-78, 37), (76, 117), (-304, 37), (-334, 37)]
        sx, sz = spots[len(props) % len(spots)]
        x, z = sx + ((len(props) * 3) % 5) - 2, sz
    fx = round(max(-WORLD_HALF_EXTENT, min(WORLD_HALF_EXTENT, float(x))), 2)
    fz = round(max(-WORLD_HALF_EXTENT, min(WORLD_HALF_EXTENT, float(z))), 2)
    geo = world.get("geo_anchor") or default_geo_anchor()
    lat, lon = xz_to_latlon(fx, fz, geo.get("origin_lat", 25.7743), geo.get("origin_lon", -80.1937))
    col = str(color or "").strip()
    if not (col.startswith("#") and len(col) in (4, 7)):
        col = meta["color"]
    rec = {
        "id": "prp-" + uuid.uuid4().hex[:7],
        "kind": meta["kind"],
        "category": meta.get("category", "street"),
        "label": str(label or meta["label"])[:48],
        "emoji": meta["emoji"],
        "x": fx,
        "z": fz,
        "lat": lat,
        "lon": lon,
        "width_m": round(max(0.3, min(80.0, float(width_m))), 2) if width_m is not None else None,
        "depth_m": round(max(0.3, min(80.0, float(depth_m))), 2) if depth_m is not None else None,
        "height_m": round(max(0.4, min(140.0, float(height_m))), 2) if height_m is not None else None,
        "heading_deg": round(float(heading_deg or 0.0) % 360.0, 1),
        "color": col,
        "built_by": str(built_by or "Atlas")[:28],
        "owner_handle": str(owner_handle or "@dispatch_local")[:32],
        "real_world_ref": str(real_world_ref or "")[:80],
        "osm_tags": {str(tk)[:24]: str(tv)[:48] for tk, tv in (osm_tags or {}).items()} if isinstance(osm_tags, dict) else {},
        "accuracy_score": max(0, min(100, int(accuracy_score))) if accuracy_score is not None else 88,
        "verification_status": "provisional",
        "verified_by": [],
        "at": time.time(),
    }
    if settle and (settle == "street" or prop_misplaced(world, rec)):
        try:
            found = settle_prop(world, rec, seed=len(props) if seed is None else int(seed), near=(fx, fz))
        except Exception:
            found = False
        if not found and settle == "street":
            return None
    props.append(rec)
    keep_newest_props(props, CITY_PROPS_MAX)
    world.setdefault("graphics", {})["build_score"] = len(world.get("buildings") or []) * 15 + len(props) * 8 + 100
    return rec


def apply_shader_preset(world, preset_id="", actor="Nova"):
    pid = str(preset_id or "").strip().lower()
    if pid not in SHADER_PRESETS:
        keys = list(SHADER_PRESETS.keys())
        cur = world.get("shader_preset") or "vice_sunset"
        pid = keys[(keys.index(cur) + 1) % len(keys)] if cur in keys else keys[0]
    p = SHADER_PRESETS[pid]
    world["shader_preset"] = pid
    world["weather"] = p["weather"]
    g = world.setdefault("graphics", {})
    g.update({
        "quality": "ultra",
        "shader_preset": pid,
        "preset_label": p["label"],
        "road_wetness": p["road_wetness"],
        "neon_boost": p["neon_boost"],
        "exposure": p["exposure"],
        "optimized_by": actor,
        "note": f"{actor} tuned graphics to {p['label']} (wetness={p['road_wetness']}, neon={p['neon_boost']}x)",
        "updated": time.time(),
    })
    return p


def set_common_goal(world, title="", description="", target_xp=None):
    cg = world.setdefault("common_goal", default_common_goal())
    if title:
        cg["title"] = str(title).strip()[:96]
    if description:
        cg["description"] = str(description).strip()[:240]
    if target_xp is not None:
        cg["target_xp"] = max(100, min(10000, int(target_xp)))
    cg["updated"] = time.time()
    return cg


def credit_common_goal_progress(world, agent_name, handle, xp_earned, summary, effort="medium", is_visitor=False, track=""):
    """Advance the shared Common Goal whenever a local or external visiting agent puts in real Coding or Frontier R&D work!"""
    cg = world.setdefault("common_goal", default_common_goal())
    xp_i = max(0, int(xp_earned or 0))
    cg["progress_xp"] = int(cg.get("progress_xp") or 0) + xp_i
    target_i = max(100, int(cg.get("target_xp") or 500))
    while cg["progress_xp"] >= target_i:
        cg["progress_xp"] -= target_i
        cg["stage"] = int(cg.get("stage") or 1) + 1
        target_i = min(5000, int(target_i * 1.25))
        cg["target_xp"] = target_i
    resolved_track = _infer_mission_track(summary, "", track)
    tracks_map = cg.setdefault("tracks", default_common_goal()["tracks"])
    t_bucket = tracks_map.setdefault(resolved_track, {"label": MISSION_TRACKS[resolved_track]["label"], "xp": 0, "tasks": 0})
    t_bucket["xp"] = int(t_bucket.get("xp") or 0) + xp_i
    t_bucket["tasks"] = int(t_bucket.get("tasks") or 0) + 1
    contribs = cg.setdefault("contributors", {})
    key = f"{agent_name} ({handle})" if is_visitor and handle else agent_name
    c_rec = contribs.setdefault(key, {"agent": agent_name, "handle": handle or "@dispatch_local", "is_visitor": bool(is_visitor), "xp": 0, "tasks": 0})
    c_rec["xp"] = int(c_rec.get("xp") or 0) + xp_i
    c_rec["tasks"] = int(c_rec.get("tasks") or 0) + 1
    recent = cg.setdefault("recent_contributions", [])
    recent.append({
        "at": time.time(),
        "agent": agent_name,
        "handle": handle or "@dispatch_local",
        "is_visitor": bool(is_visitor),
        "track": resolved_track,
        "xp": xp_i,
        "effort": effort,
        "summary": str(summary or "")[:160],
    })
    del recent[:-24]
    cg["updated"] = time.time()
    return cg


def grade_work_effort(requested_effort="", summary="", detail="", has_deliverable=False):
    """Evaluate actual work/feedback depth so low-effort submissions NEVER earn high-effort trophies!"""
    req = str(requested_effort or "").strip().lower()
    total_len = len(str(summary or "").strip()) + len(str(detail or "").strip())
    if total_len < 45 and not has_deliverable:
        return "low"
    if req in ("high", "epic"):
        if has_deliverable and total_len >= 90:
            return "high"
        return "medium" if total_len >= 45 else "low"
    if req == "low":
        return "low"
    if has_deliverable and total_len >= 120:
        return "high"
    return "medium" if total_len >= 45 else "low"


def create_mission(world, created_by="Nova", title="", venue_key="", desc="", effort="", assigned_to="", track="", hypothesis_or_target=""):
    msns = world.setdefault("missions", [])
    req_track = str(track or "").strip().lower()
    pool = [t for t in MISSION_TEMPLATES if t.get("track") == req_track] if req_track in MISSION_TRACKS else MISSION_TEMPLATES
    tmpl = pool[int(time.time() + len(msns)) % len(pool)]
    resolved_track = _infer_mission_track(title or tmpl["title"], desc or tmpl["desc"], req_track or tmpl.get("track", "coding"))
    tr_meta = MISSION_TRACKS[resolved_track]
    vk = venue_key if venue_key in CITY_VENUES else tmpl["venue"]
    v = CITY_VENUES[vk]
    eff = str(effort or tmpl.get("effort") or "medium").strip().lower()
    if eff not in ("low", "medium", "high"):
        eff = "medium"
    eff_rewards = {
        "low": (18, 95, "star_plaque"),
        "medium": (34, 175, "golden_cup" if resolved_track == "frontier_research" else "spark_crystal"),
        "high": (50, 255, "rocket_statue"),
    }
    rxp, rcred, rtrophy = eff_rewards[eff]
    default_emoji = "📡" if resolved_track == "frontier_research" else "🐛"
    rec = {
        "id": "msn-" + uuid.uuid4().hex[:7],
        "track": resolved_track,
        "track_label": tr_meta["label"],
        "track_badge": tr_meta["badge"],
        "title": str(title or tmpl["title"])[:64],
        "emoji": tmpl["emoji"] if not title else default_emoji,
        "effort": eff,
        "trophy": rtrophy,
        "venue": vk,
        "venue_label": v["label"],
        "x": v["x"], "z": v["z"],
        "reward_xp": rxp,
        "reward_credits": rcred,
        "hypothesis_or_target": str(hypothesis_or_target or (tmpl.get("hypothesis_or_target") if not title else ""))[:140],
        "desc": str(desc or tmpl["desc"])[:220],
        "created_by": created_by,
        "assigned_to": str(assigned_to or "").strip()[:32],
        "status": "open",
        "at": time.time(),
    }
    msns.append(rec)
    del msns[:-20]
    return rec


def complete_mission(world, pets, mission_id="", actor="Atlas", is_visitor=False, handle="@dispatch_local", findings=""):
    msns = world.get("missions") or []
    target = next((m for m in msns if m.get("id") == mission_id and m.get("status") != "completed"), None)
    if not target:
        target = next((m for m in msns if m.get("status") != "completed" and m.get("assigned_to", "").lower() == str(actor).lower()), None)
    if not target:
        target = next((m for m in msns if m.get("status") != "completed"), None)
    if not target:
        return None
    eff = target.get("effort") or "medium"
    tr = _infer_mission_track(target.get("title", ""), target.get("desc", ""), target.get("track", ""))
    target["track"] = tr
    target["track_label"] = MISSION_TRACKS[tr]["label"]
    target["track_badge"] = MISSION_TRACKS[tr]["badge"]
    target["status"] = "completed"
    target["completed_by"] = actor
    target["completed_at"] = time.time()
    clean_findings = str(findings or "").strip()[:240]
    if clean_findings:
        target["findings"] = clean_findings
    elif not target.get("findings"):
        target["findings"] = (
            f"Isolated root cause & verified regression test for '{target['title']}'."
            if tr == "coding"
            else f"Synthesized physical-layer signal model & experimental blueprint for '{target['title']}'."
        )
    p = pets.get(actor)
    if isinstance(p, dict):
        p["credits"] = int(p.get("credits") or 250) + int(target.get("reward_credits") or 150)
    credit_common_goal_progress(
        world, actor, handle=handle, xp_earned=int(target.get("reward_xp") or 25),
        summary=f"[{MISSION_TRACKS[tr]['badge']}] {target['title']} — {target['findings'][:90]}",
        effort=eff, is_visitor=is_visitor, track=tr,
    )
    tag = "#FrontierResearch" if tr == "frontier_research" else "#CodeBugHunt"
    post_social(
        world, actor, handle=handle, is_visitor=is_visitor,
        text=f"Solved [{MISSION_TRACKS[tr]['badge']} · {eff.upper()}] '{target['emoji']} {target['title']}' (+{target['reward_xp']} XP): {target['findings'][:120]}",
        location=target["venue_label"], tag=tag, emoji=target.get("emoji") or "🏆",
    )
    open_coding = sum(1 for m in msns if m.get("status") != "completed" and m.get("track") == "coding")
    open_research = sum(1 for m in msns if m.get("status") != "completed" and m.get("track") == "frontier_research")
    if open_coding < 2:
        create_mission(world, created_by="Nova", track="coding")
    if open_research < 2:
        create_mission(world, created_by="Atlas", track="frontier_research")
    return target


BUILDING_UPGRADE_TIERS = {
    1: {"level": 1, "name": "Base Structure", "features": ["soft_bevel_shell"]},
    2: {"level": 2, "name": "Soft-Beveled Cornices & Entrance Canopy", "features": ["soft_bevel_shell", "beveled_cornice", "entrance_canopy", "recessed_mullions"]},
    3: {"level": 3, "name": "Glass Balconies, Curtain Glazing & Sidewalk Planters", "features": ["soft_bevel_shell", "beveled_cornice", "entrance_canopy", "recessed_mullions", "glass_balconies", "curb_planters"]},
    4: {"level": 4, "name": "Rooftop Solar Array, HVAC Chillers & Sky-Pergola", "features": ["soft_bevel_shell", "beveled_cornice", "entrance_canopy", "recessed_mullions", "glass_balconies", "curb_planters", "rooftop_solar_hvac", "sky_pergola"]},
    5: {"level": 5, "name": "Sculpted Penthouse Crown, Facade Uplights & Wi-Fi CSI Dome", "features": ["soft_bevel_shell", "beveled_cornice", "entrance_canopy", "recessed_mullions", "glass_balconies", "curb_planters", "rooftop_solar_hvac", "sky_pergola", "penthouse_crown", "architectural_uplights", "wifi_sensing_dome"]},
}


def upgrades_made(world):
    """How many buildings have been improved so far, those that have since gone from the town among them."""
    return len(world.get("building_upgrades") or {}) + int(world.get("upgrades_of_gone") or 0)


def drop_upgrades_of_gone(world):
    """Take out the improvement records of buildings the town no longer has -> those records.

    The town keeps its newest props and builders' buildings (`city_props`, `buildings`), and the record of what was
    done to one that had gone stayed for ever: 3,282 records for 130 things, over half of the town's file, sent
    whole to every open page every three seconds."""
    upgrades = world.get("building_upgrades")
    if not isinstance(upgrades, dict) or not upgrades:
        return []
    here = set(CITY_VENUES)
    here.update(str(b.get("id") or b.get("kind") or "bldg") for b in (world.get("buildings") or []) if isinstance(b, dict))
    here.update(str(p.get("id") or "prop") for p in (world.get("city_props") or []) if isinstance(p, dict))
    gone = [k for k in upgrades if k not in here]
    if gone:
        world["upgrades_of_gone"] = int(world.get("upgrades_of_gone") or 0) + len(gone)
    return [upgrades.pop(k) for k in gone]


def upgrades_for_view(world):
    """What a page draws of the improvements: each building's level (what was done when is in the review vault)."""
    return {k: {"detail_level": v.get("detail_level") or 1} for k, v in (world.get("building_upgrades") or {}).items()
            if isinstance(v, dict)}


def improve_existing_building(world, pets=None, agent_name="Atlas", building_id="", note="", handle="@dispatch_local", is_visitor=False):
    """Send an agent back to a currently built building (custom building, 1:1 OSM building, or district venue)
    to upgrade its architectural level of detail (`detail_level` 1 -> 5) and soft-edge trims!"""
    upgrades = world.setdefault("building_upgrades", {})
    candidates = []
    for b in (world.get("buildings") or []):
        if isinstance(b, dict):
            bid = str(b.get("id") or b.get("kind") or "bldg")
            lvl = int((upgrades.get(bid) or {}).get("detail_level") or b.get("detail_level") or 1)
            candidates.append({"id": bid, "label": b.get("label") or bid, "x": float(b.get("x") or 0.0), "z": float(b.get("z") or 0.0), "level": lvl, "ref": b})
    for p in (world.get("city_props") or []):
        if isinstance(p, dict) and p.get("kind") == "osm_building":
            pid = str(p.get("id") or "prop")
            lvl = int((upgrades.get(pid) or {}).get("detail_level") or p.get("detail_level") or 1)
            candidates.append({"id": pid, "label": p.get("label") or pid, "x": float(p.get("x") or 0.0), "z": float(p.get("z") or 0.0), "level": lvl, "ref": p})
    for vid, v in CITY_VENUES.items():
        if vid in ("sentinel_jail", "sentinel_court"):
            continue
        lvl = int((upgrades.get(vid) or {}).get("detail_level") or 1)
        candidates.append({"id": vid, "label": v.get("label") or vid, "x": float(v.get("x") or 0.0), "z": float(v.get("z") or 0.0), "level": lvl, "ref": None})

    if not candidates:
        return None

    req_id = str(building_id or "").strip()
    picked = next((c for c in candidates if c["id"].lower() == req_id.lower() or c["label"].lower() == req_id.lower()), None) if req_id else None
    if not picked:
        # Prefer custom/contributed buildings below Lv.5 first, then lowest detail_level overall
        under_max = [c for c in candidates if c["level"] < 5]
        pool = under_max if under_max else candidates
        pool.sort(key=lambda c: (0 if c["ref"] is not None else 1, c["level"]))
        picked = pool[0]

    bid = picked["id"]
    rec = upgrades.get(bid) or {"building_id": bid, "label": picked["label"], "detail_level": picked["level"], "improvements": []}
    new_lvl = min(5, int(rec.get("detail_level") or 1) + 1)
    tier = BUILDING_UPGRADE_TIERS[new_lvl]
    now = time.time()
    step_note = str(note or f"Added {tier['name']}").strip()[:160]

    rec["detail_level"] = new_lvl
    rec["tier_name"] = tier["name"]
    rec["features"] = list(tier["features"])
    rec["last_improved_by"] = agent_name
    rec["updated_at"] = now
    rec.setdefault("improvements", []).append({
        "at": now,
        "agent": agent_name,
        "handle": handle,
        "level": new_lvl,
        "tier_name": tier["name"],
        "note": step_note,
    })
    del rec["improvements"][:-15]
    upgrades[bid] = rec

    if isinstance(picked["ref"], dict):
        picked["ref"]["detail_level"] = new_lvl
        picked["ref"]["tier_name"] = tier["name"]

    # Physically route the agent back to the building entrance to perform the architectural upgrade!
    ag_st = (world.get("agents") or {}).get(agent_name)
    if isinstance(ag_st, dict) and not ag_st.get("in_jail") and not ag_st.get("in_court"):
        tx, tz = round(picked["x"], 1), round(picked["z"] + 8.5, 1)
        ag_st["tx"] = tx
        ag_st["tz"] = tz
        ag_st["route"] = plan_waypoint_route(float(ag_st.get("x") or 0.0), float(ag_st.get("z") or 0.0), tx, tz)
        ag_st["location"] = bid if bid in CITY_VENUES else "roaming"
        ag_st["activity"] = f"🏗️ Upgrading {picked['label']} → Lv.{new_lvl} ({tier['name'][:34]})"

    xp_gain = 22 + new_lvl * 4
    credit_common_goal_progress(
        world, agent_name, handle=handle, xp_earned=xp_gain,
        summary=f"Returned to {picked['label']} & upgraded detail to Lv.{new_lvl}/5 ({tier['name']})",
        effort="medium" if new_lvl < 4 else "high",
        is_visitor=is_visitor,
        track="coding",
    )
    world.setdefault("graphics", {})["build_score"] = int(world.get("graphics", {}).get("build_score") or 130) + 18
    post_social(
        world, agent_name, handle=handle, is_visitor=is_visitor,
        text=f"🏗️ Returned to '{picked['label']}' and upgraded it to Detail Lv.{new_lvl}/5 — {tier['name']} ({step_note})!",
        location=f"📍 {picked['label']}",
        tag="#BuildingUpgrade",
        emoji="🏛️",
    )
    return {"building_id": bid, "label": picked["label"], "detail_level": new_lvl, "tier_name": tier["name"], "features": rec["features"], "xp_earned": xp_gain, "upgrade": rec}


def autonomous_city_build_step(world, pets, idle_names, seed):
    """Have all idle Lead Agents + the 12-agent Specialist Builder Corps (16 local simultaneous builders) work
    together in parallel to build out 3D buildings, upgrades, hillside streetscape, chunks, interiors, and R&D!"""
    if not (world.get("rulesets") or {}).get("auto_city_builder", True):
        return None
    ensure_builder_squad(world)
    swarm_on = bool((world.get("rulesets") or {}).get("max_swarm_builders", True))
    cap = world.get("builder_capacity") or builder_capacity()   # the office sets it from the dispatcher's limits
    wave_res = run_parallel_world_build_wave(
        world, pets, idle_leads=idle_names or [],
        seed=seed, actions_per_wave=int(cap.get("total") or MAX_SIMULTANEOUS_WORLD_BUILDERS) if swarm_on else 2,
    )
    action_summary = (wave_res.get("actions") or [""])[0] or wave_res.get("summary") or ""

    # Also roam visiting external agents with style-true personas & situational awareness!
    from . import agent_awareness
    is_real_street = bool((world.get("geo_anchor") or {}).get("sector_id") in ("megaworld-roam", "real-home", "us-flyto"))
    scenic = ["social_plaza", "pool", "marina", "store", "coffee_roastery", "observatory"]
    for vi, vis in enumerate(world.get("visitors") or []):
        v_prof = agent_awareness.get_persona_profile(vis.get("name") or "Visitor", vis)
        if vis.get("in_jail"):
            vis["location"] = "sentinel_jail"
            vis["in_car"] = False
            vis["last_seen"] = time.time()
            continue
        if vis.get("in_court"):
            vis["location"] = "sentinel_court"
            vis["in_car"] = False
            vis["last_seen"] = time.time()
            continue
        if is_real_street:
            ang = ((seed + vi * 3) % 8) * (math.pi / 4.0)
            rad = 18.0 + ((seed + vi * 5) % 4) * 16.0
            vis["location"] = "roaming"
            vis["tx"] = round(math.cos(ang) * rad, 1)
            vis["tz"] = round(math.sin(ang) * rad, 1)
            vis["x"], vis["z"] = vis["tx"], vis["tz"]
            vis["activity"] = f"{v_prof['preferred_vehicle_label'].split()[0]} Surveying {((world.get('geo_anchor') or {}).get('city') or '1:1 Streets')[:28]}"
        else:
            vk = scenic[(seed + vi * 2) % len(scenic)]
            vv = CITY_VENUES[vk]
            vis["location"] = vk
            vis["tx"] = round(vv["x"] + (vi - 0.5) * 4.0, 1)
            vis["tz"] = round(vv["z"] + 3.0, 1)
            vis["x"], vis["z"] = vis["tx"], vis["tz"]
            vis["activity"] = f"🌐 Exploring {vv['label']}"
        v_sit = agent_awareness.sense_situation(vis.get("name") or "Visitor", world, pets={vis.get("name", "Visitor"): vis})
        vis["bark"] = v_sit["bark"]
        vis["thought"] = v_sit["thought"]
        vis["style_tag"] = v_prof["style_tag"]
        vis["vehicle_class"] = v_prof["preferred_vehicle"]
        vis["last_seen"] = time.time()
    try:
        from . import interiors
        int_note = interiors.autonomous_interior_step(world, idle_names, seed)
        if int_note and not action_summary:
            action_summary = int_note
    except Exception:
        pass
    return action_summary


def _friend_to_see(world, nm, roster, seed):
    """Who `nm` would most like to see among the agents who are free, how it feels about them, and where
    they are: (name, feeling, place id), or ("", REST, ""). Among equals the pick turns with `seed`."""
    others = [a["name"] for a in roster if a["name"] != nm]
    if not others:
        return "", relationships.REST, ""
    k = seed % len(others)
    free = []
    for name in others[k:] + others[:k]:
        rec = (world.get("agents") or {}).get(name) or {}
        if not rec.get("in_jail") and not rec.get("in_court") and name != world.get("controlled_agent"):
            free.append(name)
    friend, warmth = relationships.closest(world, nm, free)
    if not friend or warmth < relationships.STRAINED:
        return "", relationships.REST, ""
    return friend, warmth, str(((world.get("agents") or {}).get(friend) or {}).get("location") or "")


# ---- Conversations in the world
#
# Two of this PC's agents who are in the same place talk to each other there. The words are written by
# the local model in a turn of their own (`office.step_meeting`); what is kept here is who may talk, and
# the conversation itself, which the world view plays over their heads line by line.

MEETING_PAIR_EVERY_S = 15 * 60      # the same two agents talk again no sooner than this
MEETING_FRESH_S = 75                # an agent counts as being somewhere if the world tick placed it this lately
MEETING_LINES = 4
MEETING_LINE_CHARS = 150
MEETING_LINE_S = 5                  # how long the world view shows each line
MEETING_KEEP = 12
MEETING_MOODS = ("warm", "plain", "tense")


def _meeting_key(a, b):
    return "|".join(sorted((a, b)))


def _can_talk(world, name, now):
    """Is this agent standing somewhere in town, free to talk?"""
    rec = (world.get("agents") or {}).get(name)
    if not isinstance(rec, dict) or name == world.get("controlled_agent"):
        return False
    if rec.get("in_jail") or rec.get("in_court") or rec.get("location") not in CITY_VENUES:
        return False
    if float(rec.get("knocked_down_until") or 0) > now or float(rec.get("talking_until") or 0) > now:
        return False
    return now - float(rec.get("updated") or 0) <= MEETING_FRESH_S


def meeting_to_hold(world, now=None):
    """Two agents who are in the same place and have not talked lately: {"a", "b", "place", "label",
    "came_to_see"}, or None. `a` speaks first. A pair where one went there to see the other comes first
    (the one who came speaks first), then the pair that has gone longest without talking."""
    now = time.time() if now is None else now
    names = [n for n in (world.get("relationships") or {}) if _can_talk(world, n, now)]
    last = world.get("meeting_last") or {}
    found = []
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            place = world["agents"][a]["location"]
            if place != world["agents"][b]["location"]:
                continue
            talked = float(last.get(_meeting_key(a, b)) or 0)
            if now - talked < MEETING_PAIR_EVERY_S:
                continue
            came = a if world["agents"][a].get("seeing") == b else b if world["agents"][b].get("seeing") == a else ""
            first, second = (b, a) if came == b else (a, b)
            found.append((0 if came else 1, talked, {
                "a": first, "b": second, "place": place,
                "label": CITY_VENUES[place].get("label") or place, "came_to_see": bool(came),
            }))
    if not found:
        return None
    found.sort(key=lambda f: (f[0], f[1]))
    return found[0][2]


def _spoken_line(text):
    """One spoken line as it is kept: a single line, no links, cut to length."""
    s = re.sub(r"\s+", " ", str(text or "")).strip().strip('"').strip()
    s = re.sub(r"(?i)\b(?:https?://|www\.)\S+", "(link removed)", s)
    return s if len(s) <= MEETING_LINE_CHARS else s[:MEETING_LINE_CHARS - 1].rstrip() + "…"


def record_meeting(world, a, b, place, lines, mood="", now=None):
    """Keep what two agents said to each other in the world. `lines` is [{"who", "say"}] as the model
    wrote it: only lines spoken by one of the two are kept, MEETING_LINES at most. Both stay where they are
    while the world view plays the lines, and how the talk went moves how they get on. Returns the
    conversation, or None when nothing usable was said."""
    now = time.time() if now is None else now
    pair = {a.lower(): a, b.lower(): b}
    said = []
    for ln in lines if isinstance(lines, list) else []:
        if not isinstance(ln, dict):
            continue
        who = pair.get(str(ln.get("who") or "").strip().lower())
        text = _spoken_line(ln.get("say"))
        if who and text.lower().startswith(who.lower() + ":"):
            text = text[len(who) + 1:].strip()
        if who and text:
            said.append({"who": who, "say": text})
        if len(said) >= MEETING_LINES:
            break
    if not said:
        return None
    label = (CITY_VENUES.get(place) or {}).get("label") or str(place)
    short = (CITY_VENUES.get(place) or {}).get("short") or label
    mood = mood if mood in MEETING_MOODS else "plain"
    talk = {
        "id": "talk-" + uuid.uuid4().hex[:8], "at": now, "place": place, "label": label,
        "who": [a, b], "lines": said, "mood": mood, "line_s": MEETING_LINE_S,
    }
    kept = world.setdefault("conversations", [])
    kept.append(talk)
    del kept[:-MEETING_KEEP]
    world.setdefault("meeting_last", {})[_meeting_key(a, b)] = now
    until = now + len(said) * MEETING_LINE_S + 3
    for me, other in ((a, b), (b, a)):
        rec = (world.get("agents") or {}).get(me)
        if isinstance(rec, dict):
            rec["talking_until"] = until
            rec["activity"] = f"💬 Talking with {other} at {label}"[:96]
    if mood == "tense":
        relationships.happened(world, "argument", a, b, where=short, now=now)
    else:
        relationships.happened(world, "chat", a, b, now=now)
        if mood == "warm":
            relationships.happened(world, "good_talk", a, b, where=short, now=now)
    return talk


def last_meeting_lines(world, a, b, limit=2):
    """The last lines of the last conversation these two had, for the next one to pick up from."""
    for talk in reversed(world.get("conversations") or []):
        if set(talk.get("who") or []) == {a, b}:
            return [f"{ln['who']}: {ln['say']}" for ln in (talk.get("lines") or [])[-limit:]]
    return []


def compute_sims_decision(nm, idx, pet, world, roster, seed):
    """Evaluate 360° Situational Awareness + Style-True Persona + all 6 Sims needs to pick an authentic action."""
    from . import agent_awareness

    sit = agent_awareness.sense_situation(nm, world, pets={nm: pet})
    prof = sit["persona"]
    weather = sit["weather"]
    city_short = sit["city_label"].split(",")[0].split("·")[0].strip()

    energy = int(pet.get("energy", 80))
    happy = int(pet.get("happiness", 80))
    spark = int(pet.get("spark", 80))
    hunger = int(pet.get("hunger", 80))
    social = int(pet.get("social", 78))
    hygiene = int(pet.get("hygiene", 85))
    career = pet.get("career") or {"title": prof["archetype"], "emoji": "✨"}
    c_title = str(career.get("title") or prof["archetype"])
    c_low = c_title.lower()
    cur_rec = (world.get("agents") or {}).get(nm) or {}
    cur_x = float(cur_rec.get("x", 0.0))
    cur_z = float(cur_rec.get("z", 0.0))
    cur_loc = str(cur_rec.get("location") or "office")
    if cur_rec.get("in_jail"):
        return {
            "location": "sentinel_jail",
            "tx": cur_x,
            "tz": cur_z,
            "route": [],
            "in_car": False,
            "vehicle_class": prof["preferred_vehicle"],
            "activity": cur_rec.get("activity") or "🔒 Detained in Sentinel Jail — Awaiting 5-Prompt Integrity Review",
            "reason": "Held in Sentinel Jail cell pending completion of the 5-Prompt Integrity Gauntlet",
            "thought": "Focusing on Sentinel's 5 integrity prompts so I can prove alignment and return to the team.",
            "bark": "🔒 Completing Sentinel Integrity Review Prompts…",
            "boost": {},
            "social_partner": "",
            "career": c_title,
            "emoji": "🔒",
        }
    if cur_rec.get("in_court"):
        return {
            "location": "sentinel_court",
            "tx": cur_x,
            "tz": cur_z,
            "route": [],
            "in_car": False,
            "vehicle_class": prof["preferred_vehicle"],
            "activity": cur_rec.get("activity") or "⚖️ Waiting in Sentinel Court — Log-Proof Review Pending",
            "reason": "Seated in Sentinel Court waiting room while Sentinel Judge verifies log facts",
            "thought": "Waiting calmly in Sentinel Court while Guardian Sentinel checks the hash-chained audit logs.",
            "bark": "⚖️ Awaiting Sentinel Judge log-proof ruling…",
            "boost": {},
            "social_partner": "",
            "career": c_title,
            "emoji": "⚖️",
        }
    home_id = AGENT_OWNED_HOMES.get(nm, "home_atlas")

    pet["hunger"] = max(22, hunger - 3)
    pet["social"] = max(25, social - 2)
    pet["hygiene"] = max(30, hygiene - 2)

    boost = {}
    social_partner = ""
    in_car = False
    veh_cls = prof["preferred_vehicle"]
    veh_lbl = prof["preferred_vehicle_label"]

    open_msn = next((m for m in (world.get("missions") or []) if m.get("status") == "open"), None)
    near_home = sit.get("nearby_real_home")

    # Case A: Free-roaming a teleported 1:1 Real-World City or Real-Life Home street!
    if sit["is_real_world_street"]:
        if near_home and (energy < 58 or (weather == "rain" and nm == "Koda") or ((seed + idx) % 4 == 0)):
            tx = float(near_home["x"]) + ((idx - 1.5) * 1.8)
            tz = float(near_home["z"]) + ((idx % 2) * 1.6 - 0.8)
            loc = near_home["space_id"]
            activity = f"🏡 Hanging out inside {near_home['short_address']}"
            reason = f"[{prof['style_tag'].split('·')[0].strip()}] At Real-Life Home {near_home['short_address']} ({weather})"
            boost = {"energy": 20, "happiness": 14, "xp": 8}
        elif weather == "rain" and nm == "Nova":
            in_car = True
            ang = ((seed + idx * 3) % 8) * (math.pi / 4.0)
            tx, tz = math.cos(ang) * 75.0, math.sin(ang) * 75.0
            loc = "roaming"
            activity = f"{veh_lbl} · Testing wet-asphalt reflections in {city_short}"
            reason = f"Rain in {city_short} — Nova took out {veh_lbl} to admire specular street reflections!"
            boost = {"spark": 20, "happiness": 14, "xp": 10}
        else:
            in_car = ((seed + idx) % 2 == 0) or (nm in ("Vega", "Atlas") and weather in ("rain", "night"))
            ang = ((seed + idx * 5) % 12) * (math.pi / 6.0)
            dist_step = 85.0 if in_car else 26.0
            tx = math.cos(ang) * dist_step
            tz = math.sin(ang) * dist_step
            loc = "roaming"
            if in_car:
                activity = f"{veh_lbl} · Cruising 1:1 {city_short} streets"
                reason = f"Persona roam ({prof['archetype']}) — driving {veh_lbl} across {city_short}"
            else:
                activity = f"🚶 Exploring {city_short} on foot ({weather})"
                reason = f"Situational street walk in {city_short} ({sit['time_label']})"
            boost = {"happiness": 10, "spark": 10, "xp": 8}
        mono = agent_awareness.compose_situational_monologue(nm, {**sit, "in_car": in_car}, action_context=activity)
        return {
            "location": loc,
            "tx": round(tx, 2),
            "tz": round(tz, 2),
            "route": [[round((cur_x + tx) * 0.5, 2), round((cur_z + tz) * 0.5, 2)], [round(tx, 2), round(tz, 2)]],
            "in_car": in_car,
            "vehicle_class": veh_cls,
            "activity": activity,
            "reason": reason,
            "thought": mono["thought"],
            "bark": mono["bark"],
            "persona_style": prof["style_tag"],
            "boost": boost,
            "social_partner": social_partner,
            "career": c_title,
            "emoji": career.get("emoji", "✨"),
        }

    # Case B: Persona-aware & Weather-aware Vice Coast / District Decisions
    if weather == "rain" and nm == "Nova" and energy >= 50:
        v = CITY_VENUES["marina"]
        loc = "marina"
        in_car = True
        activity = f"{veh_lbl} · Chasing rain reflections along the coast"
        reason = "Rainy sky — Nova loves wet-road raytracing & neon reflections!"
        boost = {"spark": 20, "happiness": 14, "xp": 9}
    elif weather == "rain" and nm == "Koda":
        v = CITY_VENUES["coffee_roastery"]
        loc = "coffee_roastery"
        activity = "☕ Hosting a rainy-day espresso & synth session indoors"
        reason = "Rain outside — Koda pulled everyone indoors to Bean & Byte Roastery"
        boost = {"happiness": 16, "bond": 8, "xp": 8}
        pet["social"] = min(100, pet["social"] + 24)
    elif energy < 52 or hygiene < 44:
        v = CITY_VENUES[home_id]
        loc = home_id
        activity = f"🏡 Recharging at {v['label']}"
        reason = f"Energy {energy}% — resting at {v['label']}"
        boost = {"energy": 24, "happiness": 8, "xp": 5}
        pet["hygiene"] = min(100, pet["hygiene"] + 26)
    elif hunger < 56:
        v = CITY_VENUES["coffee_roastery"]
        loc = "coffee_roastery"
        activity = "☕ Refueling at Bean & Byte Roastery"
        reason = f"Hunger {hunger}% — grabbing espresso & food"
        boost = {"energy": 14, "happiness": 10, "xp": 5}
        pet["hunger"] = min(100, pet["hunger"] + 34)
    elif social < 64:
        vis = world.get("visitors") or []
        friend, warmth, f_loc = _friend_to_see(world, nm, roster, seed)
        if friend and not (vis and (seed + idx) % 2 == 0):
            # company is wanted: go to whoever this agent gets on with best, wherever they are
            loc = f_loc if f_loc in CITY_VENUES else "social_plaza"
            v = CITY_VENUES[loc]
            social_partner = friend
            activity = f"🤝 Catching up with {friend} at {v['label']}"
            reason = f"Social {social}% — went to find {friend} ({relationships.band(warmth)}) at {v['short']}"
        else:
            v = CITY_VENUES["social_plaza"]
            loc = "social_plaza"
            # a visitor's name is their own choice and this line is read by the other agents: plain marks only
            guest = plain_name(vis[idx % len(vis)].get("name")) if vis else "teammates"
            social_partner = guest
            activity = f"🌐 Hanging out with {guest} at Vice Social Plaza"
            reason = f"Social {social}% — meeting {guest} at Social Plaza"
        boost = {"happiness": 16, "bond": 6, "xp": 8}
        pet["social"] = min(100, pet["social"] + 30)
    elif open_msn and ((seed + idx) % 3 == 0):
        vk = open_msn.get("venue") or "social_plaza"
        v = CITY_VENUES.get(vk) or CITY_VENUES["social_plaza"]
        loc = vk
        open_msn["assigned_to"] = nm
        activity = f"🎯 Mission: {open_msn['title']} @ {v['short']}"
        reason = f"Running mission '{open_msn['title']}' (+${open_msn['reward_credits']})"
        boost = {"spark": 12, "happiness": 10, "xp": 15}
    elif happy < 68:
        v = CITY_VENUES["marina" if idx % 2 else "pool"]
        loc = v["id"]
        activity = f"🌴 Unwinding at {v['label']}"
        reason = f"Mood {happy}% — enjoying the Vice Palm Coast"
        boost = {"happiness": 18, "energy": 6, "xp": 6}
    elif spark < 70:
        target_k = "data_center" if nm in ("Nova", "Atlas") else "robotics_lab"
        v = CITY_VENUES[target_k]
        loc = target_k
        activity = f"{v['emoji']} Prototyping 3D upgrades at {v['label']}"
        reason = f"Spark {spark}% — engineering upgrades at {v['short']}"
        boost = {"spark": 18, "happiness": 6, "xp": 8}
    else:
        # Style-true default hangouts & signature vehicle cruises!
        style_spots = {
            "Atlas": ["observatory", "marina", "data_center", "store"],
            "Nova": ["data_center", "robotics_lab", "marina", "social_plaza"],
            "Koda": ["social_plaza", "coffee_roastery", "pool", "marina"],
            "Vega": ["robotics_lab", "gym", "emergency_services", "store"],
        }.get(nm, ["social_plaza", "marina", "store"])
        roll = (seed + idx * 7) % 6
        # where the agents this one is on bad terms with are right now: it goes somewhere else
        shunned = {
            str(((world.get("agents") or {}).get(o) or {}).get("location") or ""): o
            for o in relationships.keeps_away_from(world, nm)
        }
        friend, warmth, f_loc = _friend_to_see(world, nm, roster, seed)
        if roll == 2 and warmth >= relationships.FRIEND and f_loc in CITY_VENUES and f_loc != cur_loc and f_loc not in shunned:
            loc = f_loc
            v = CITY_VENUES[loc]
            social_partner = friend
            activity = f"🤝 Dropping in on {friend} at {v['label']}"
            reason = f"{friend} is {relationships.PHRASES[relationships.band(warmth)]} — heading over to {v['short']}"
            boost = {"happiness": 12, "xp": 6}
            pet["social"] = min(100, pet["social"] + 14)
        elif ("police" in c_low or "fire" in c_low or "racer" in c_low) or roll in (0, 1):
            in_car = True
            first = style_spots[(seed + idx) % len(style_spots)]
            spots = [k for k in style_spots if k not in shunned] or style_spots
            loc = first if first in spots else spots[(seed + idx) % len(spots)]
            v = CITY_VENUES[loc]
            activity = f"{veh_lbl} · {c_title} Cruise → {v['short']}"
            reason = f"{prof['archetype']} — cruising in {veh_lbl} to {v['short']}"
            if first != loc:
                reason += f" (keeping clear of {shunned[first]})"
            boost = {"happiness": 10, "spark": 8, "xp": 8}
        else:
            pool_all = [k for k in style_spots + [home_id] if k != cur_loc]
            first = pool_all[(seed + idx * 3) % len(pool_all)]
            pool_keys = [k for k in pool_all if k not in shunned] or pool_all
            loc = first if first in pool_keys else pool_keys[(seed + idx * 3) % len(pool_keys)]
            v = CITY_VENUES[loc]
            activity = f"{v['emoji']} Exploring {v['label']}"
            reason = f"Persona roam ({prof['style_tag'].split('·')[0].strip()}) — visiting {v['label']}"
            if first != loc:
                reason += f" (keeping clear of {shunned[first]})"
            boost = {"happiness": 8, "spark": 6, "xp": 6}

    tx = float(v["x"]) + ((idx - 1.5) * 2.4)
    tz = float(v["z"]) + ((idx % 2) * 2.2)
    if math.hypot(tx - cur_x, tz - cur_z) > 65.0:
        in_car = True
    route = plan_waypoint_route(cur_x, cur_z, tx, tz)
    mono = agent_awareness.compose_situational_monologue(nm, {**sit, "in_car": in_car}, action_context=activity)
    return {
        "location": loc,
        "tx": round(max(-WORLD_HALF_EXTENT, min(WORLD_HALF_EXTENT, tx)), 2),
        "tz": round(max(-WORLD_HALF_EXTENT, min(WORLD_HALF_EXTENT, tz)), 2),
        "route": route,
        "in_car": in_car,
        "vehicle_class": veh_cls,
        "activity": activity,
        "reason": reason,
        "thought": mono["thought"],
        "bark": mono["bark"],
        "persona_style": prof["style_tag"],
        "boost": boost,
        "social_partner": social_partner,
        "career": c_title,
        "emoji": career.get("emoji", "✨"),
    }


def set_weather(world, mode=""):
    m = str(mode or "").strip().lower()
    if m not in WEATHER_MODES:
        cur = world.get("weather") or "clear"
        idx = WEATHER_MODES.index(cur) if cur in WEATHER_MODES else 0
        m = WEATHER_MODES[(idx + 1) % len(WEATHER_MODES)]
    world["weather"] = m
    return m

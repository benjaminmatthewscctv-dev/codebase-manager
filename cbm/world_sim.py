"""Dispatch 1km² Open-World Sims Simulator (cbm/world_sim.py).

Phase 3 world simulation engine:
- 5 distinct districts spanning a 1km x 1km (-480..+480m) coastal city:
    1. Downtown Core (Office HQ, CyberMart Plaza, Glass Skyscrapers)
    2. Sunset Suburbs (Individual Owned Homes for Atlas, Nova, Koda, Vega)
    3. Palm Coast & Boardwalk (Beach, Ocean, SunDeck Pool & Cabana, Pier)
    4. ScrapWired Tech & Industrial Park (Data Center, Emergency Services HQ, Robotics Lab, Gym)
    5. Vista Hills & Observatory Park (Rolling Hills, Starlight Observatory, Coffee Roastery)
- 6 Sims Needs per agent (energy, happiness, spark, social, hunger, hygiene)
- Pairwise agent Relationships (0-100) + Owned Homes & Cars
- Dynamic Weather (clear, sunset, overcast, rain, night) & Road Waypoint Commuting
- Autonomous needs + career + social decision engine
"""
import math
import time
import uuid

WORLD_HALF_EXTENT = 460.0

DISTRICTS = {
    "downtown": {
        "id": "downtown",
        "label": "🏙️ Downtown Core",
        "short": "🏙️ Downtown",
        "x": 0.0, "z": 0.0,
        "color": "#d97757",
        "desc": "Dispatch Office HQ, CyberMart Plaza, neon boulevards & skyscrapers.",
    },
    "suburbs": {
        "id": "suburbs",
        "label": "🏡 Sunset Suburbs",
        "short": "🏡 Suburbs",
        "x": -210.0, "z": 30.0,
        "color": "#f59e0b",
        "desc": "Tree-lined residential cul-de-sac with each agent's owned home.",
    },
    "coast": {
        "id": "coast",
        "label": "🌴 Palm Coast & Pool",
        "short": "🌴 Coast",
        "x": 0.0, "z": 245.0,
        "color": "#22d3ee",
        "desc": "SunDeck Pool, sandy beach, animated ocean shoreline & pier.",
    },
    "tech_park": {
        "id": "tech_park",
        "label": "🖥️ ScrapWired Tech Park",
        "short": "🖥️ Tech Park",
        "x": 215.0, "z": -115.0,
        "color": "#38bdf8",
        "desc": "Quantum Data Center, Emergency Services HQ, Robotics Lab & IronWorks Gym.",
    },
    "hills": {
        "id": "hills",
        "label": "🔭 Vista Hills & Park",
        "short": "🔭 Vista Hills",
        "x": -185.0, "z": -210.0,
        "color": "#3fb950",
        "desc": "Rolling hills, Starlight Observatory, Bean & Byte Roastery & park trails.",
    },
}

# Canonical 1km² city venues (all walk-in & decoratable!)
CITY_VENUES = {
    "office": {"id": "office", "district": "downtown", "label": "🏢 Dispatch Office HQ", "short": "🏢 Office", "emoji": "🏢", "x": 0.0, "z": 0.0, "w": 18.0, "d": 15.0, "color": "#d97757"},
    "store": {"id": "store", "district": "downtown", "label": "🛒 CyberMart Plaza", "short": "🛒 CyberMart", "emoji": "🛒", "x": 58.0, "z": -26.0, "w": 16.0, "d": 13.0, "color": "#38bdf8"},
    "home_atlas": {"id": "home_atlas", "district": "suburbs", "label": "🏡 Atlas's Villa", "short": "🏡 Atlas Home", "emoji": "🏡", "x": -192.0, "z": -18.0, "w": 13.0, "d": 11.0, "color": "#58a6ff", "owner": "Atlas"},
    "home_nova": {"id": "home_nova", "district": "suburbs", "label": "🏡 Nova's Loft", "short": "🏡 Nova Home", "emoji": "🏡", "x": -232.0, "z": -18.0, "w": 13.0, "d": 11.0, "color": "#a371f7", "owner": "Nova"},
    "home_koda": {"id": "home_koda", "district": "suburbs", "label": "🏡 Koda's House", "short": "🏡 Koda Home", "emoji": "🏡", "x": -192.0, "z": 58.0, "w": 13.0, "d": 11.0, "color": "#3fb950", "owner": "Koda"},
    "home_vega": {"id": "home_vega", "district": "suburbs", "label": "🏡 Vega's Studio", "short": "🏡 Vega Home", "emoji": "🏡", "x": -232.0, "z": 58.0, "w": 13.0, "d": 11.0, "color": "#d97757", "owner": "Vega"},
    "pool": {"id": "pool", "district": "coast", "label": "🏊 SunDeck Beach Pool", "short": "🏊 Pool", "emoji": "🏊", "x": 0.0, "z": 240.0, "w": 22.0, "d": 15.0, "color": "#22d3ee"},
    "gym": {"id": "gym", "district": "tech_park", "label": "🏋️ IronWorks Gym", "short": "🏋️ Gym", "emoji": "🏋️", "x": 182.0, "z": -56.0, "w": 16.0, "d": 13.0, "color": "#3fb950"},
    "data_center": {"id": "data_center", "district": "tech_park", "label": "🖥️ Quantum Data Center", "short": "🖥️ Data Center", "emoji": "🖥️", "x": 226.0, "z": -138.0, "w": 18.0, "d": 14.0, "color": "#38bdf8"},
    "emergency_services": {"id": "emergency_services", "district": "tech_park", "label": "🚨 Emergency Services HQ", "short": "🚨 Emergency HQ", "emoji": "🚨", "x": 168.0, "z": -155.0, "w": 18.0, "d": 13.0, "color": "#ef4444"},
    "robotics_lab": {"id": "robotics_lab", "district": "tech_park", "label": "🤖 ScrapWired Robotics Lab", "short": "🤖 Robotics Lab", "emoji": "🤖", "x": 258.0, "z": -78.0, "w": 15.0, "d": 13.0, "color": "#a855f7"},
    "coffee_roastery": {"id": "coffee_roastery", "district": "hills", "label": "☕ Bean & Byte Roastery", "short": "☕ Roastery", "emoji": "☕", "x": -148.0, "z": -175.0, "w": 13.0, "d": 11.0, "color": "#f59e0b"},
    "observatory": {"id": "observatory", "district": "hills", "label": "🔭 Starlight Observatory", "short": "🔭 Observatory", "emoji": "🔭", "x": -218.0, "z": -242.0, "w": 14.0, "d": 14.0, "color": "#60a5fa"},
}

WEATHER_MODES = ("clear", "sunset", "overcast", "rain", "night")

AGENT_OWNED_HOMES = {
    "Atlas": "home_atlas",
    "Nova": "home_nova",
    "Koda": "home_koda",
    "Vega": "home_vega",
}


def default_relationships(names):
    """Initialize symmetric pairwise friendship scores (0..100) for all agents."""
    rels = {}
    for a in names:
        rels[a] = {b: 65 for b in names if b != a}
    return rels


def default_needs():
    return {
        "hunger": 82,
        "social": 78,
        "hygiene": 86,
    }


def ensure_sim_state(world, pets, roster):
    """Ensure Phase 3 fields (weather, relationships, districts, needs, cars) exist on world & pets."""
    names = [a["name"] for a in roster]
    if world.get("weather") not in WEATHER_MODES:
        world["weather"] = "clear"
    world.setdefault("city_hour", 11.5)
    world.setdefault("autonomy", True)
    world.setdefault("decisions", [])
    world.setdefault("interiors", {})
    if not isinstance(world.get("relationships"), dict) or not world["relationships"]:
        world["relationships"] = default_relationships(names)
    else:
        for a in names:
            row = world["relationships"].setdefault(a, {})
            for b in names:
                if b != a and b not in row:
                    row[b] = 65
    # Ensure 5 flagship vehicles exist across the 1km² city
    if not isinstance(world.get("cars"), list) or len(world["cars"]) < 4:
        world["cars"] = [
            {"id": "car-1", "label": "CyberCoupe GT", "color": "#d97757", "x": -16.0, "z": 24.0, "yaw": 0.0, "owner": "Vega"},
            {"id": "car-2", "label": "NeonGT EV", "color": "#38bdf8", "x": 22.0, "z": -24.0, "yaw": 1.57, "owner": "Nova"},
            {"id": "car-3", "label": "Emerald Roadster", "color": "#3fb950", "x": -186.0, "z": 18.0, "yaw": 3.14, "owner": "Koda"},
            {"id": "car-4", "label": "MetroCruiser PD", "color": "#1e293b", "x": 168.0, "z": -136.0, "yaw": 0.0, "police": True, "owner": "Atlas"},
            {"id": "car-5", "label": "Coastal Spider", "color": "#f59e0b", "x": 18.0, "z": 224.0, "yaw": -1.57, "owner": "Shared"},
        ]
    for nm in names:
        p = pets.get(nm)
        if isinstance(p, dict):
            for k, v in default_needs().items():
                if k not in p:
                    p[k] = v
            p.setdefault("owned_home", AGENT_OWNED_HOMES.get(nm, "home_atlas"))
    return world


def resolve_venue(loc_key, agent_name="", custom_buildings=None):
    """Map a zone alias ('home', 'pool', 'store', etc.) or venue/building id to coordinates & metadata."""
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
    """Compute a clean multi-point boulevard route across the 1km² city grid so agents drive along roads."""
    dist = math.hypot(x1 - x0, z1 - z0)
    if dist < 55.0:
        return [[round(x1, 1), round(z1, 1)]]
    # Route via nearest boulevard intersection spine (x in {-180, 0, 180}, z in {-180, 0, 180})
    def snap(v):
        return min((-180.0, 0.0, 180.0), key=lambda c: abs(c - v))
    sx0, sz0 = snap(x0), snap(z0)
    sx1, sz1 = snap(x1), snap(z1)
    pts = []
    if math.hypot(sx0 - x0, sz0 - z0) > 25.0:
        pts.append([sx0, z0])
    pts.append([sx0, sz0])
    if sx0 != sx1:
        pts.append([sx1, sz0])
    if sz0 != sz1:
        pts.append([sx1, sz1])
    pts.append([round(x1, 1), round(z1, 1)])
    # Deduplicate consecutive identical points
    out = []
    for p in pts:
        if not out or math.hypot(p[0] - out[-1][0], p[1] - out[-1][1]) > 4.0:
            out.append(p)
    return out


def compute_sims_decision(nm, idx, pet, world, roster, seed):
    """Evaluate all 6 Sims needs + sentient career + relationships to pick an autonomous destination & action."""
    energy = int(pet.get("energy", 80))
    happy = int(pet.get("happiness", 80))
    spark = int(pet.get("spark", 80))
    hunger = int(pet.get("hunger", 80))
    social = int(pet.get("social", 78))
    hygiene = int(pet.get("hygiene", 85))
    career = pet.get("career") or {"title": "Explorer", "emoji": "✨"}
    c_title = str(career.get("title") or "Explorer")
    c_low = c_title.lower()
    cur_rec = (world.get("agents") or {}).get(nm) or {}
    cur_x = float(cur_rec.get("x", 0.0))
    cur_z = float(cur_rec.get("z", 0.0))
    cur_loc = str(cur_rec.get("location") or "office")
    home_id = AGENT_OWNED_HOMES.get(nm, "home_atlas")

    # Gentle decay of hunger/social/hygiene over ticks so agents naturally cycle activities
    pet["hunger"] = max(22, hunger - 3)
    pet["social"] = max(25, social - 2)
    pet["hygiene"] = max(30, hygiene - 2)

    boost = {}
    social_partner = ""
    in_car = False

    if energy < 54 or hygiene < 45:
        v = CITY_VENUES[home_id]
        loc = home_id
        activity = f"🏡 Recharging at {v['label']}"
        reason = f"Energy {energy}% — headed to {v['label']} to rest & freshen up"
        thought = "Home sweet home for a quick recharge."
        boost = {"energy": 22, "happiness": 8, "xp": 5}
        pet["hygiene"] = min(100, pet["hygiene"] + 25)
    elif hunger < 58:
        v = CITY_VENUES["coffee_roastery"]
        loc = "coffee_roastery"
        activity = "☕ Grabbing food & espresso at Bean & Byte"
        reason = f"Hunger {hunger}% — grabbing espresso & pastries in Vista Hills"
        thought = "Definitely need coffee and a bite at Bean & Byte."
        boost = {"energy": 14, "happiness": 10, "xp": 5}
        pet["hunger"] = min(100, pet["hunger"] + 34)
    elif social < 62:
        # Join another idle agent at their current location to hang out!
        other = next(
            (a["name"] for a in roster if a["name"] != nm and (world.get("agents") or {}).get(a["name"], {}).get("location") not in (None, "")),
            None,
        )
        if other:
            ore = world["agents"][other]
            loc = ore.get("location") or "pool"
            v = {"x": float(ore.get("tx", 0.0)) + 2.2, "z": float(ore.get("tz", 0.0)) + 1.8, "label": loc}
            social_partner = other
            activity = f"💬 Hanging out with {other}"
            reason = f"Social {social}% — meeting up with {other} to catch up"
            thought = f"Going to hang out with {other}!"
            boost = {"happiness": 14, "bond": 6, "xp": 6}
            pet["social"] = min(100, pet["social"] + 28)
            rels = world.setdefault("relationships", {})
            rels.setdefault(nm, {})[other] = min(100, int(rels.get(nm, {}).get(other, 65)) + 4)
            rels.setdefault(other, {})[nm] = min(100, int(rels.get(other, {}).get(nm, 65)) + 4)
        else:
            v = CITY_VENUES["pool"]
            loc = "pool"
            activity = "🏊 Socializing at SunDeck Beach Pool"
            reason = f"Social {social}% — heading to Palm Coast boardwalk"
            thought = "Heading down to the coast!"
            boost = {"happiness": 15, "xp": 5}
            pet["social"] = min(100, pet["social"] + 24)
    elif happy < 68:
        v = CITY_VENUES["pool"]
        loc = "pool"
        activity = "🌴 Unwinding at Palm Coast & SunDeck Pool"
        reason = f"Mood {happy}% — taking a coastal beach & pool break"
        thought = "Ocean breeze and a swim will reset my mood."
        boost = {"happiness": 18, "energy": 6, "xp": 5}
    elif spark < 70:
        target_k = "data_center" if idx % 2 == 0 else "robotics_lab"
        v = CITY_VENUES[target_k]
        loc = target_k
        activity = f"{v['emoji']} Prototyping at {v['label']}"
        reason = f"Spark {spark}% — tinkering in ScrapWired Tech Park"
        thought = f"Let's build something cool at {v['label']}."
        boost = {"spark": 18, "happiness": 6, "xp": 7}
    else:
        # High vitals: live out sentient career or explore across all 5 districts!
        roll = (seed + idx * 7) % 6
        if ("police" in c_low or "fire" in c_low) and roll in (0, 1, 2):
            in_car = True
            patrol_targets = ["emergency_services", "store", "pool", "coffee_roastery", "office"]
            loc = patrol_targets[(seed + idx) % len(patrol_targets)]
            v = CITY_VENUES[loc]
            activity = f"{career.get('emoji','🚔')} {c_title} City Patrol → {v['short']}"
            reason = f"{c_title} shift — patrolling across districts to {v['short']}"
            thought = "Cruising the boulevards on city patrol!"
            boost = {"happiness": 8, "spark": 6, "xp": 7}
        elif "racer" in c_low and roll in (0, 1, 2):
            in_car = True
            race_pts = ["pool", "observatory", "data_center", "store"]
            loc = race_pts[(seed + idx) % len(race_pts)]
            v = CITY_VENUES[loc]
            activity = f"🏎️ Coastal Highway Run → {v['short']}"
            reason = f"Street Racer run — tearing down the boulevard to {v['short']}"
            thought = "Time to open up the throttle on the coastal highway!"
            boost = {"happiness": 10, "spark": 8, "xp": 7}
        else:
            pool_keys = [k for k in ("store", "gym", "pool", "data_center", "robotics_lab", "coffee_roastery", "observatory", home_id) if k != cur_loc]
            loc = pool_keys[(seed + idx * 3) % len(pool_keys)]
            v = CITY_VENUES[loc]
            activity = f"{v['emoji']} Exploring {v['label']}"
            reason = f"Free-roam curiosity — visiting {v['label']}"
            thought = f"Checking out {v['label']}!"
            boost = {"happiness": 8, "spark": 6, "xp": 6}

    tx = float(v["x"]) + ((idx - 1.5) * 2.2)
    tz = float(v["z"]) + ((idx % 2) * 2.0)
    dist = math.hypot(tx - cur_x, tz - cur_z)
    if dist > 65.0:
        in_car = True
    route = plan_waypoint_route(cur_x, cur_z, tx, tz)
    return {
        "location": loc,
        "tx": round(max(-WORLD_HALF_EXTENT, min(WORLD_HALF_EXTENT, tx)), 2),
        "tz": round(max(-WORLD_HALF_EXTENT, min(WORLD_HALF_EXTENT, tz)), 2),
        "route": route,
        "in_car": in_car,
        "activity": activity,
        "reason": reason,
        "thought": thought,
        "boost": boost,
        "social_partner": social_partner,
        "career": c_title,
        "emoji": career.get("emoji", "✨"),
    }


def set_weather(world, mode=""):
    """Set or cycle dynamic city weather (clear -> sunset -> overcast -> rain -> night)."""
    m = str(mode or "").strip().lower()
    if m not in WEATHER_MODES:
        cur = world.get("weather") or "clear"
        idx = WEATHER_MODES.index(cur) if cur in WEATHER_MODES else 0
        m = WEATHER_MODES[(idx + 1) % len(WEATHER_MODES)]
    world["weather"] = m
    return m

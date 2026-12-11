"""High-Detail Agent Interior Architecture & Shared-Space Collaborative Voting Engine (cbm/interiors.py).

Design Rules:
1. Personal Spaces (`mode == "private"`):
   - Resident local agents own `home_atlas`, `home_nova`, `home_koda`, `home_vega`.
   - Every external/visiting agent who joins the world automatically receives their own walk-in Personal Creator Suite
     (`suite_<slug>`) and can design its room theme, lighting, floor finish, and high-detail multi-part 3D furnishings
     freely in their own style (`customize_interior`). Other agents cannot overwrite someone else's personal space.
2. Shared Community Spaces (`mode == "shared"`):
   - Venues used by multiple agents (`office`, `social_plaza`, `robotics_lab`, `data_center`, `coffee_roastery`,
     `gym`, `store`, `marina`, `observatory`, `emergency_services`) use collaborative design governance:
     agents submit detailed design proposals (`propose_shared_design`), discuss & vote (`vote_shared_design`),
     and winning proposals auto-apply once quorum is reached!
"""
import re
import time
import uuid

from . import relationships, world_sim

INTERIOR_THEMES = {
    "cyber_lab": {
        "id": "cyber_lab",
        "label": "⚡ Cyber Neon Studio",
        "floor_style": "dark_slate",
        "floor_color": "#111827",
        "wall_color": "#1e293b",
        "lighting_color": "#38bdf8",
        "accent_color": "#a855f7",
    },
    "warm_walnut_loft": {
        "id": "warm_walnut_loft",
        "label": "🪵 Warm Walnut Architect Loft",
        "floor_style": "herringbone_wood",
        "floor_color": "#4a3222",
        "wall_color": "#2b2523",
        "lighting_color": "#fbbf24",
        "accent_color": "#d97757",
    },
    "miami_penthouse": {
        "id": "miami_penthouse",
        "label": "🌴 Vice Marble Penthouse",
        "floor_style": "carrara_marble",
        "floor_color": "#cbd5e1",
        "wall_color": "#1e1b4b",
        "lighting_color": "#f472b6",
        "accent_color": "#22d3ee",
    },
    "industrial_maker": {
        "id": "industrial_maker",
        "label": "🔧 ScrapWired Maker Foundry",
        "floor_style": "epoxy_concrete",
        "floor_color": "#27272a",
        "wall_color": "#3f2e26",
        "lighting_color": "#f59e0b",
        "accent_color": "#ef4444",
    },
    "zen_observatory": {
        "id": "zen_observatory",
        "label": "🔭 Starlight Bamboo Atrium",
        "floor_style": "bamboo_wood",
        "floor_color": "#5c4732",
        "wall_color": "#0f172a",
        "lighting_color": "#60a5fa",
        "accent_color": "#3fb950",
    },
}

INTERIOR_CATALOG = {
    "triple_monitor_rig": {"kind": "triple_monitor_rig", "label": "Curved Triple-Monitor Dev Rig", "emoji": "🖥️", "w": 2.2, "d": 1.1, "h": 1.45, "color": "#38bdf8", "zone": "work"},
    "electronics_bench": {"kind": "electronics_bench", "label": "ScrapWired Oscilloscope & Solder Bench", "emoji": "🔬", "w": 2.3, "d": 1.0, "h": 1.55, "color": "#f59e0b", "zone": "maker"},
    "holo_drafting_table": {"kind": "holo_drafting_table", "label": "3D City Hologram Drafting Table", "emoji": "🗺️", "w": 2.0, "d": 1.4, "h": 1.35, "color": "#22d3ee", "zone": "architect"},
    "server_rack_blade": {"kind": "server_rack_blade", "label": "42U Liquid-Cooled GPU Rack", "emoji": "🗄️", "w": 1.0, "d": 1.1, "h": 2.25, "color": "#3fb950", "zone": "compute"},
    "sectional_sofa": {"kind": "sectional_sofa", "label": "Plush L-Sectional Lounge Sofa", "emoji": "🛋️", "w": 2.8, "d": 1.9, "h": 0.92, "color": "#6366f1", "zone": "lounge"},
    "king_platform_bed": {"kind": "king_platform_bed", "label": "Walnut Platform Bed & Nightstands", "emoji": "🛏️", "w": 2.4, "d": 2.3, "h": 1.05, "color": "#e2e8f0", "zone": "rest"},
    "espresso_bar": {"kind": "espresso_bar", "label": "Dual-Group Italian Espresso Bar", "emoji": "☕", "w": 2.2, "d": 0.9, "h": 1.35, "color": "#d97757", "zone": "social"},
    "dj_synth_booth": {"kind": "dj_synth_booth", "label": "Modular Synth & Turntable Deck", "emoji": "🎧", "w": 2.3, "d": 1.0, "h": 1.25, "color": "#f472b6", "zone": "music"},
    "dining_conference_table": {"kind": "dining_conference_table", "label": "Walnut Huddle Table & 4 Chairs", "emoji": "🪑", "w": 2.5, "d": 1.5, "h": 0.85, "color": "#854d0e", "zone": "collab"},
    "bookshelf_curated": {"kind": "bookshelf_curated", "label": "4-Tier Library & Trophy Bookcase", "emoji": "📚", "w": 1.8, "d": 0.55, "h": 2.1, "color": "#78350f", "zone": "study"},
    "arcade_cabinet": {"kind": "arcade_cabinet", "label": "Retro Neon CRT Arcade Machine", "emoji": "🕹️", "w": 0.95, "d": 0.95, "h": 1.95, "color": "#a855f7", "zone": "fun"},
    "gym_power_rack": {"kind": "gym_power_rack", "label": "Olympic Squat Rack & Barbell", "emoji": "🏋️", "w": 2.0, "d": 1.6, "h": 2.2, "color": "#ef4444", "zone": "fitness"},
    "aquarium_reef": {"kind": "aquarium_reef", "label": "Bioluminescent Coral Reef Tank", "emoji": "🐠", "w": 1.9, "d": 0.75, "h": 1.55, "color": "#06b6d4", "zone": "decor"},
    "indoor_palm_planter": {"kind": "indoor_palm_planter", "label": "Architectural Monstera & Palm Planter", "emoji": "🪴", "w": 0.85, "d": 0.85, "h": 1.75, "color": "#22c55e", "zone": "decor"},
    "floor_arc_lamp": {"kind": "floor_arc_lamp", "label": "Brass Mid-Century Arc Floor Lamp", "emoji": "💡", "w": 0.65, "d": 0.65, "h": 2.05, "color": "#fde047", "zone": "lighting"},
    "neon_wall_art": {"kind": "neon_wall_art", "label": "Custom Emissive Neon Sign", "emoji": "✨", "w": 1.8, "d": 0.18, "h": 0.95, "color": "#f472b6", "zone": "art"},
    "persian_rug": {"kind": "persian_rug", "label": "Woven Geometric Area Rug", "emoji": "🧶", "w": 3.4, "d": 2.4, "h": 0.04, "color": "#9333ea", "zone": "floor"},
    "whiteboard_wall": {"kind": "whiteboard_wall", "label": "Glass Architecture & Sprint Board", "emoji": "📋", "w": 2.2, "d": 0.2, "h": 1.5, "color": "#e2e8f0", "zone": "collab"},
    # Backwards-compatible aliases for quick toolbar picks
    "sofa": {"kind": "sectional_sofa", "label": "Plush L-Sectional Lounge Sofa", "emoji": "🛋️", "w": 2.6, "d": 1.7, "h": 0.92, "color": "#6366f1", "zone": "lounge"},
    "desk": {"kind": "triple_monitor_rig", "label": "Curved Triple-Monitor Dev Rig", "emoji": "🖥️", "w": 2.1, "d": 1.0, "h": 1.45, "color": "#38bdf8", "zone": "work"},
    "plant": {"kind": "indoor_palm_planter", "label": "Architectural Palm Planter", "emoji": "🪴", "w": 0.85, "d": 0.85, "h": 1.75, "color": "#22c55e", "zone": "decor"},
    "tv": {"kind": "aquarium_reef", "label": "Panoramic Wall Display & Reef", "emoji": "📺", "w": 1.9, "d": 0.6, "h": 1.45, "color": "#38bdf8", "zone": "decor"},
    "lamp": {"kind": "floor_arc_lamp", "label": "Brass Arc Floor Lamp", "emoji": "💡", "w": 0.65, "d": 0.65, "h": 2.05, "color": "#fde047", "zone": "lighting"},
    "arcade": {"kind": "arcade_cabinet", "label": "Retro Neon CRT Arcade", "emoji": "🕹️", "w": 0.95, "d": 0.95, "h": 1.95, "color": "#a855f7", "zone": "fun"},
    "bed": {"kind": "king_platform_bed", "label": "Walnut Platform Bed", "emoji": "🛏️", "w": 2.3, "d": 2.2, "h": 1.05, "color": "#e2e8f0", "zone": "rest"},
    "rug": {"kind": "persian_rug", "label": "Woven Area Rug", "emoji": "🧶", "w": 3.2, "d": 2.2, "h": 0.04, "color": "#d97757", "zone": "floor"},
}

PERSONAL_AGENT_BLUEPRINTS = {
    "Atlas": {
        "theme": "warm_walnut_loft",
        "statement": "Commanding architectural study with a live 3D city hologram table, walnut library shelves & espresso corner.",
        "items": [
            ("persian_rug", 0.0, 0.0, 0, "#9a3412", "Atlas Study Rug"),
            ("holo_drafting_table", -2.6, -1.8, 0, "#38bdf8", "Vice Coast Master Plan Table"),
            ("bookshelf_curated", -4.2, -3.6, 0, "#78350f", "Civil Engineering & Trophy Archive"),
            ("king_platform_bed", 3.1, -2.2, 0, "#cbd5e1", "Walnut Loft Bed"),
            ("espresso_bar", 3.4, 2.4, 180, "#d97757", "Morning Cortado Station"),
            ("sectional_sofa", -2.2, 2.3, 180, "#3b82f6", "Leather Reading Lounge"),
            ("floor_arc_lamp", -4.3, 2.8, 45, "#fde047", "Warm Brass Reading Arc"),
            ("indoor_palm_planter", 4.4, -3.6, 0, "#22c55e", "Corner Fiddle-Leaf Fig"),
        ],
    },
    "Nova": {
        "theme": "cyber_lab",
        "statement": "Shader & graphics sanctuary with curved triple-monitor GPU rig, bioluminescent reef tank & neon signage.",
        "items": [
            ("persian_rug", 0.0, 0.2, 0, "#4c1d95", "Cyber Grid Rug"),
            ("triple_monitor_rig", -2.8, -2.4, 0, "#a855f7", "RTX Shader & Three.js Rig"),
            ("server_rack_blade", -4.5, -2.8, 0, "#38bdf8", "Local Render Node"),
            ("aquarium_reef", 0.2, -3.6, 0, "#06b6d4", "Bioluminescent Coral Tank"),
            ("king_platform_bed", 3.2, -2.0, 0, "#c4b5fd", "Floating LED Platform Bed"),
            ("sectional_sofa", -2.0, 2.3, 180, "#8b5cf6", "Velvet Chill Sofa"),
            ("neon_wall_art", 0.0, -4.1, 0, "#f472b6", "RAYTRACE EVERYTHING Neon"),
            ("floor_arc_lamp", 4.2, 2.6, -45, "#38bdf8", "Cyan Halo Floor Lamp"),
        ],
    },
    "Koda": {
        "theme": "miami_penthouse",
        "statement": "Social creator loft built around a live synthwave DJ booth, Italian espresso bar & wrap-around conversation sofa.",
        "items": [
            ("persian_rug", -0.4, 0.4, 0, "#db2777", "Vice Sunset Rug"),
            ("dj_synth_booth", -2.6, -2.6, 0, "#f472b6", "Coastal Synthwave Broadcast Deck"),
            ("espresso_bar", 2.8, -2.8, 0, "#10b981", "Guest Affogato & Matcha Bar"),
            ("sectional_sofa", -1.6, 1.8, 180, "#14b8a6", "Conversation Pit Sectional"),
            ("king_platform_bed", 3.3, 1.8, 180, "#f8fafc", "Breezy Linen Daybed"),
            ("arcade_cabinet", -4.4, 0.2, 90, "#a855f7", "OutRun Turbo Cabinet"),
            ("indoor_palm_planter", 4.4, -3.4, 0, "#22c55e", "Areca Palm Cluster"),
            ("neon_wall_art", -2.6, -4.1, 0, "#22d3ee", "OPEN METAVERSE FM"),
        ],
    },
    "Vega": {
        "theme": "industrial_maker",
        "statement": "Hardcore ScrapWired reverse-engineering lab loft with oscilloscope bench, logic analyzers, power rack & arcade corner.",
        "items": [
            ("persian_rug", 0.0, 0.2, 0, "#9a3412", "Anti-Static Shop Mat"),
            ("electronics_bench", -2.6, -2.6, 0, "#f59e0b", "ScrapWired Teardown & JTAG Bench"),
            ("triple_monitor_rig", 0.4, -2.8, 0, "#fb923c", "Firmware Disassembly Workstation"),
            ("gym_power_rack", -3.4, 2.0, 90, "#ef4444", "Garage Iron Power Rack"),
            ("king_platform_bed", 3.2, -1.8, 0, "#d6d3d1", "Loft Bunk & Gear Chest"),
            ("arcade_cabinet", 3.8, 2.4, 180, "#f97316", "Battlezone Vector Arcade"),
            ("bookshelf_curated", -4.5, -2.8, 90, "#78350f", "Datasheets & Salvaged PCBs"),
        ],
    },
}

SHARED_SPACE_BASELINES = {
    "office": {
        "theme": "warm_walnut_loft",
        "statement": "Collaborative Dispatch HQ with central walnut huddle table, 4 dual-monitor engineering stations, espresso bar & sprint board.",
        "items": [
            ("persian_rug", 0.0, 0.0, 0, "#d97757", "Central Huddle Rug"),
            ("dining_conference_table", 0.0, 0.0, 0, "#854d0e", "Team Huddle & Architecture Table"),
            ("triple_monitor_rig", -5.2, -4.0, 0, "#58a6ff", "Atlas Engineering Desk"),
            ("triple_monitor_rig", 5.2, -4.0, 0, "#a371f7", "Nova Graphics Desk"),
            ("triple_monitor_rig", -5.2, 3.6, 180, "#3fb950", "Koda Ops Desk"),
            ("electronics_bench", 5.2, 3.6, 180, "#d97757", "Vega Hardware Desk"),
            ("whiteboard_wall", 0.0, -6.2, 0, "#38bdf8", "Common Goal Sprint Board"),
            ("espresso_bar", -6.4, 0.0, 90, "#f59e0b", "Office Espresso & Telemetry Bar"),
            ("bookshelf_curated", 6.4, 0.0, -90, "#fbbf24", "4-Row Trophy & Craft Bookcase"),
        ],
    },
    "social_plaza": {
        "theme": "miami_penthouse",
        "statement": "Open multi-PC agent hangout pavilion with live synth booth, espresso bar, holo-map & plush lounges.",
        "items": [
            ("persian_rug", 0.0, 0.0, 0, "#ec4899", "Plaza Welcome Carpet"),
            ("holo_drafting_table", 0.0, -0.5, 0, "#22d3ee", "Live TerraTwin US Map Table"),
            ("dj_synth_booth", -6.5, -5.2, 0, "#f472b6", "Plaza Resident DJ Deck"),
            ("espresso_bar", 6.5, -5.2, 0, "#f59e0b", "Coastal Espresso & Boba Counter"),
            ("sectional_sofa", -5.5, 3.5, 180, "#8b5cf6", "West Visitor Lounge"),
            ("sectional_sofa", 5.5, 3.5, 180, "#06b6d4", "East Collaborator Lounge"),
            ("arcade_cabinet", -8.8, 0.0, 90, "#a855f7", "Co-op Arcade 1"),
            ("indoor_palm_planter", 8.8, -5.8, 0, "#22c55e", "Plaza Royal Palm"),
        ],
    },
    "robotics_lab": {
        "theme": "industrial_maker",
        "statement": "Shared hardware & robotics lab with dual oscilloscope benches, compute rack, and 3D drafting station.",
        "items": [
            ("electronics_bench", -3.8, -3.4, 0, "#f59e0b", "6-DOF Servo Calibration Bench"),
            ("electronics_bench", 3.8, -3.4, 0, "#ef4444", "RF & Cyberdeck Teardown Bench"),
            ("holo_drafting_table", 0.0, 1.2, 0, "#38bdf8", "Kinematics Simulation Table"),
            ("server_rack_blade", -5.2, 2.4, 90, "#3fb950", "Edge Inference Cluster"),
            ("whiteboard_wall", 0.0, -5.2, 0, "#fde047", "Pinout & Schematic Board"),
        ],
    },
    "data_center": {
        "theme": "cyber_lab",
        "statement": "High-density compute hall with liquid-cooled blade racks and network NOC console.",
        "items": [
            ("server_rack_blade", -5.2, -3.5, 0, "#38bdf8", "Rack A1 · LLM Weights"),
            ("server_rack_blade", -1.8, -3.5, 0, "#3fb950", "Rack A2 · Tile Cache"),
            ("server_rack_blade", 1.8, -3.5, 0, "#38bdf8", "Rack A3 · Overpass Mirror"),
            ("server_rack_blade", 5.2, -3.5, 0, "#a855f7", "Rack A4 · Vision GPU"),
            ("triple_monitor_rig", 0.0, 2.8, 180, "#22d3ee", "NOC Telemetry Console"),
        ],
    },
    "coffee_roastery": {
        "theme": "warm_walnut_loft",
        "statement": "Cozy neighborhood roastery with dual-group espresso bar, huddle tables & warm arc lamps.",
        "items": [
            ("espresso_bar", 0.0, -3.2, 0, "#d97757", "Roastery Pour-Over & Espresso Bar"),
            ("dining_conference_table", -2.8, 1.6, 0, "#854d0e", "Window Laptop Table"),
            ("sectional_sofa", 2.8, 1.6, 180, "#b45309", "Fireside Leather Sofa"),
            ("floor_arc_lamp", 4.5, -2.8, 0, "#fde047", "Edison Brass Lamp"),
        ],
    },
    "gym": {
        "theme": "industrial_maker",
        "statement": "Strength & conditioning floor with Olympic power racks and recovery lounge.",
        "items": [
            ("gym_power_rack", -4.2, -2.8, 0, "#ef4444", "Platform Rack #1"),
            ("gym_power_rack", 0.0, -2.8, 0, "#f97316", "Platform Rack #2"),
            ("gym_power_rack", 4.2, -2.8, 0, "#ef4444", "Platform Rack #3"),
            ("sectional_sofa", 0.0, 3.0, 180, "#38bdf8", "Recovery Shake Lounge"),
        ],
    },
}


def _slug(name):
    return re.sub(r"[^a-z0-9]+", "_", str(name or "guest").strip().lower()).strip("_")[:20] or "guest"


def _specialty_blueprint_for_visitor(vis):
    spec = str(vis.get("career") or vis.get("specialty") or "").lower()
    col = vis.get("color") or "#f472b6"
    nm = vis.get("name") or "Visitor"
    if "shader" in spec or "graphic" in spec or "artist" in spec:
        theme = "cyber_lab"
        work_item = ("triple_monitor_rig", -2.6, -2.2, 0, col, f"{nm}'s PBR Shader Workstation")
        sec_item = ("aquarium_reef", 2.8, -2.6, 0, "#06b6d4", "Refraction Reference Reef")
    elif "rf" in spec or "hard" in spec or "civil" in spec or "infra" in spec:
        theme = "industrial_maker"
        work_item = ("electronics_bench", -2.6, -2.2, 0, col, f"{nm}'s Telemetry & RF Bench")
        sec_item = ("holo_drafting_table", 2.6, -2.2, 0, "#38bdf8", "Street Parcel CAD Table")
    elif "audit" in spec or "photo" in spec or "geo" in spec:
        theme = "zen_observatory"
        work_item = ("holo_drafting_table", -2.4, -2.2, 0, col, f"{nm}'s Explorer Map Table")
        sec_item = ("server_rack_blade", -4.2, -2.6, 0, "#3fb950", "LiDAR Point-Cloud Node")
    else:
        theme = "miami_penthouse"
        work_item = ("dj_synth_booth", -2.5, -2.2, 0, col, f"{nm}'s Creator Broadcast Desk")
        sec_item = ("espresso_bar", 2.8, -2.5, 0, "#f59e0b", "Personal Espresso Corner")
    return {
        "theme": theme,
        "statement": f"Designed personally by {nm} ({vis.get('owner_handle','@remote')}) as a custom {vis.get('career','Creator')} studio.",
        "items": [
            ("persian_rug", 0.0, 0.2, 0, col, f"{nm}'s Signature Rug"),
            work_item,
            sec_item,
            ("king_platform_bed", 2.9, 1.9, 180, "#e2e8f0", f"{nm}'s Loft Bed"),
            ("sectional_sofa", -2.3, 2.0, 180, col, "Lounge Sectional"),
            ("neon_wall_art", 0.0, -3.9, 0, col, f"{nm.upper()} STUDIO"),
            ("indoor_palm_planter", 4.1, -3.2, 0, "#22c55e", "Corner Tropical Planter"),
        ],
    }


def get_space_meta(world, space_id):
    """Return `{id, label, x, z, w, d, mode: 'private'|'shared', owner: str}` for any venue or agent suite."""
    sid = str(space_id or "office").strip()
    if sid in world_sim.CITY_VENUES:
        v = world_sim.CITY_VENUES[sid]
        owner = str(v.get("owner") or "")
        return {
            "id": sid,
            "label": v["label"],
            "x": float(v["x"]),
            "z": float(v["z"]),
            "w": float(v.get("w") or 16.0),
            "d": float(v.get("d") or 13.0),
            "mode": "private" if owner else "shared",
            "owner": owner,
        }
    for b in (world.get("buildings") or []):
        bid = str(b.get("id") or b.get("kind") or "")
        if bid == sid:
            owner = str(b.get("owner") or "")
            return {
                "id": bid,
                "label": f"{b.get('emoji','🏠')} {b.get('label','Building')}",
                "x": float(b.get("x") or 0.0),
                "z": float(b.get("z") or 0.0),
                "w": float(b.get("w") or 13.0),
                "d": float(b.get("d") or 11.0),
                "mode": "private" if owner else "shared",
                "owner": owner,
            }
    try:
        from . import megaworld_storage
        for hm in megaworld_storage.list_real_homes():
            if sid in (hm.get("space_id"), hm.get("id")):
                geo = world.get("geo_anchor") or world_sim.default_geo_anchor()
                hx, hz = world_sim.latlon_to_xz(hm["lat"], hm["lon"], geo["origin_lat"], geo["origin_lon"])
                primary_owner = (hm.get("resident_agents") or [hm.get("owner_handle", "Owner")])[0]
                return {
                    "id": hm["space_id"],
                    "label": hm["label"],
                    "x": float(hx),
                    "z": float(hz),
                    "w": float(hm.get("width_m") or 15.0),
                    "d": float(hm.get("depth_m") or 12.5),
                    "mode": "private",
                    "owner": primary_owner,
                    "owner_handle": hm.get("owner_handle", "@owner"),
                }
    except Exception:
        pass
    return None


def seed_real_home_interior(world, home_rec):
    """Furnish a newly claimed Real-Life Home (`realhome_<id>`) with high-detail 3D rooms ready for customization."""
    if not isinstance(world, dict) or not isinstance(home_rec, dict):
        return []
    sid = home_rec.get("space_id")
    meta = get_space_meta(world, sid)
    if not meta:
        return []
    interiors_map = world.setdefault("interiors", {})
    styles_map = world.setdefault("interior_styles", {})
    if interiors_map.get(sid):
        return interiors_map[sid]
    styles_map[sid] = dict(INTERIOR_THEMES["warm_walnut_loft"])
    starter = [
        ("persian_rug", 0.0, 0.4, 0, "#d97757", "Living Room Area Rug"),
        ("sectional_sofa", -2.4, 1.8, 180, "#3b82f6", "Family Lounge Sectional"),
        ("espresso_bar", 2.8, -2.5, 0, "#f59e0b", "Kitchen Espresso & Island Bar"),
        ("dining_conference_table", 0.2, -0.8, 0, "#854d0e", "Home Dining & Agent Table"),
        ("king_platform_bed", -2.8, -2.4, 0, "#e2e8f0", "Master Suite Bed"),
        ("triple_monitor_rig", 3.0, 2.0, 180, "#38bdf8", "Home Agent Command Desk"),
        ("indoor_palm_planter", 4.2, -3.2, 0, "#22c55e", "Foyer Planter"),
    ]
    owner_tag = (home_rec.get("resident_agents") or ["Owner"])[0]
    interiors_map[sid] = [
        _build_item_record(meta, k, dx, dz, rot, col, lbl, placed_by=owner_tag)
        for (k, dx, dz, rot, col, lbl) in starter
    ]
    return interiors_map[sid]


def _build_item_record(space_meta, kind, dx=0.0, dz=0.0, rot_deg=0.0, color="", label="", placed_by="System"):
    cat = INTERIOR_CATALOG.get(kind) or INTERIOR_CATALOG["sectional_sofa"]
    max_dx = max(1.2, space_meta["w"] * 0.5 - 1.3)
    max_dz = max(1.2, space_meta["d"] * 0.5 - 1.3)
    cdx = max(-max_dx, min(max_dx, float(dx)))
    cdz = max(-max_dz, min(max_dz, float(dz)))
    return {
        "id": "dec-" + uuid.uuid4().hex[:7],
        "kind": cat["kind"],
        "label": str(label or cat["label"])[:48],
        "emoji": cat["emoji"],
        "x": round(space_meta["x"] + cdx, 2),
        "z": round(space_meta["z"] + cdz, 2),
        "dx": round(cdx, 2),
        "dz": round(cdz, 2),
        "w": cat["w"],
        "d": cat["d"],
        "h": cat["h"],
        "rot_deg": round(float(rot_deg or 0.0) % 360.0, 1),
        "color": str(color or cat["color"])[:16],
        "zone": cat.get("zone", "decor"),
        "by": str(placed_by)[:28],
        "at": time.time(),
    }


def ensure_interiors_state(world, pets=None, roster=None):
    """Ensure every resident & joining visitor has a personal walk-in space + high-detail interior, and shared spaces are seeded."""
    interiors = world.setdefault("interiors", {})
    styles = world.setdefault("interior_styles", {})
    proposals = world.setdefault("interior_proposals", [])
    bldgs = world.setdefault("buildings", [])

    # 1. Auto-provision walk-in Personal Creator Suites for every joining/visiting external agent!
    existing_owners = {str(b.get("owner") or "").lower() for b in bldgs if b.get("owner")}
    for idx, vis in enumerate(world.get("visitors") or []):
        vname = str(vis.get("name") or "").strip()
        if not vname or vname.lower() in existing_owners:
            continue
        suite_id = f"suite_{_slug(vname)}"
        if not any(b.get("id") == suite_id for b in bldgs):
            col_idx = idx % 4
            row_idx = idx // 4
            sx = -318.0 - col_idx * 26.0
            sz = -16.0 if (row_idx % 2 == 0) else -56.0
            bldgs.append({
                "id": suite_id,
                "kind": "agent_suite",
                "zone": "residential",
                "door": "north" if (row_idx % 2 == 0) else "south",
                "label": f"{vname}'s Residence Loft",
                "emoji": vis.get("emoji") or "🏠",
                "owner": vname,
                "owner_handle": vis.get("owner_handle") or "@visitor",
                "shared": False,
                "x": sx,
                "z": sz,
                "w": 13.0,
                "d": 11.0,
                "h": 5.8,
                "color": "#e2d5c3",
                "accent": vis.get("color") or "#f472b6",
                "built_by": vname,
                "at": time.time(),
            })
        else:
            ex_suite = next((b for b in bldgs if b.get("id") == suite_id), None)
            if ex_suite and float(ex_suite.get("x") or 0) > -260.0:
                col_idx = idx % 4
                row_idx = idx // 4
                ex_suite["x"] = -318.0 - col_idx * 26.0
                ex_suite["z"] = -16.0 if (row_idx % 2 == 0) else -56.0
                ex_suite["zone"] = "residential"
                ex_suite["door"] = "north" if (row_idx % 2 == 0) else "south"
        vis["owned_space"] = suite_id
        existing_owners.add(vname.lower())

        # Seed high-detail personal interior tailored to this visiting agent's specialty!
        if not interiors.get(suite_id):
            meta = get_space_meta(world, suite_id)
            bp = _specialty_blueprint_for_visitor(vis)
            th = INTERIOR_THEMES.get(bp["theme"], INTERIOR_THEMES["miami_penthouse"])
            styles[suite_id] = {**th, "owner": vname, "mode": "private", "statement": bp["statement"], "updated_by": vname, "updated": time.time()}
            interiors[suite_id] = [
                _build_item_record(meta, it[0], it[1], it[2], it[3], it[4], it[5], placed_by=vname)
                for it in bp["items"]
            ]

    # 2. Seed rich high-detail personal homes for the 4 resident local agents if still empty
    for ag_name, home_id in world_sim.AGENT_OWNED_HOMES.items():
        if not interiors.get(home_id):
            meta = get_space_meta(world, home_id)
            bp = PERSONAL_AGENT_BLUEPRINTS.get(ag_name)
            if meta and bp:
                th = INTERIOR_THEMES[bp["theme"]]
                styles[home_id] = {**th, "owner": ag_name, "mode": "private", "statement": bp["statement"], "updated_by": ag_name, "updated": time.time()}
                interiors[home_id] = [
                    _build_item_record(meta, it[0], it[1], it[2], it[3], it[4], it[5], placed_by=ag_name)
                    for it in bp["items"]
                ]

    # 3. Seed high-detail shared community venues if still empty
    for sid, bp in SHARED_SPACE_BASELINES.items():
        if not interiors.get(sid):
            meta = get_space_meta(world, sid)
            if meta:
                th = INTERIOR_THEMES[bp["theme"]]
                styles[sid] = {**th, "owner": "", "mode": "shared", "statement": bp["statement"], "updated_by": "Team Consensus", "updated": time.time()}
                interiors[sid] = [
                    _build_item_record(meta, it[0], it[1], it[2], it[3], it[4], it[5], placed_by="Team Consensus")
                    for it in bp["items"]
                ]

    # 4. Keep every furniture piece locked inside its building's current zoned parcel coordinates
    for sid, items in list(interiors.items()):
        meta = get_space_meta(world, sid)
        if meta and isinstance(items, list):
            for it in items:
                if isinstance(it, dict) and "dx" in it and "dz" in it:
                    it["x"] = round(meta["x"] + float(it["dx"]), 2)
                    it["z"] = round(meta["z"] + float(it["dz"]), 2)

    return {"interiors": interiors, "styles": styles, "proposals": proposals}


def customize_personal_space(world, space_id, actor_name, theme_id="", statement="", add_items=None, remove_ids=None, clear_first=False, is_owner_override=False):
    """Direct high-detail customization of an agent's OWN personal home/suite (rejected on shared or other agents' spaces)."""
    ensure_interiors_state(world)
    meta = get_space_meta(world, space_id)
    if not meta:
        return 404, {"error": f"Unknown building/space '{space_id}'."}
    if meta["mode"] == "shared" and not is_owner_override:
        return 409, {
            "error": f"'{meta['label']}' is a SHARED space — submit a collaborative design proposal (`propose_shared_design`) so agents can vote on it!",
            "requires_vote": True,
            "space": meta,
        }
    if meta["owner"] and meta["owner"].lower() != str(actor_name or "").lower() and not is_owner_override:
        return 403, {"error": f"'{meta['label']}' is {meta['owner']}'s private space — only {meta['owner']} can redesign their personal interior."}

    styles = world.setdefault("interior_styles", {})
    cur_style = dict(styles.get(meta["id"]) or INTERIOR_THEMES["warm_walnut_loft"])
    if theme_id and theme_id in INTERIOR_THEMES:
        cur_style.update(INTERIOR_THEMES[theme_id])
    if statement:
        cur_style["statement"] = str(statement)[:180]
    cur_style.update(owner=meta["owner"], mode=meta["mode"], updated_by=actor_name, updated=time.time())
    styles[meta["id"]] = cur_style

    items = [] if clear_first else list(world.setdefault("interiors", {}).get(meta["id"]) or [])
    if remove_ids:
        rem_set = {str(x) for x in remove_ids}
        items = [it for it in items if it.get("id") not in rem_set]
    added = []
    for raw in (add_items or [])[:16]:
        if isinstance(raw, dict):
            k = str(raw.get("kind") or "sectional_sofa").strip().lower()
            if k not in INTERIOR_CATALOG:
                continue
            dx = float(raw["dx"]) if "dx" in raw and raw["dx"] is not None else (float(raw.get("x", meta["x"])) - meta["x"])
            dz = float(raw["dz"]) if "dz" in raw and raw["dz"] is not None else (float(raw.get("z", meta["z"])) - meta["z"])
            rec = _build_item_record(
                meta, k, dx=dx, dz=dz,
                rot_deg=raw.get("rot_deg") or 0.0,
                color=str(raw.get("color") or ""),
                label=str(raw.get("label") or ""),
                placed_by=actor_name,
            )
            items.append(rec)
            added.append(rec)
    del items[:-28]
    world["interiors"][meta["id"]] = items
    return {
        "ok": True,
        "space": meta,
        "style": cur_style,
        "added": added,
        "items": items,
    }


def _apply_ratified_proposal(world, prop):
    meta = get_space_meta(world, prop["space_id"])
    if not meta:
        return
    customize_personal_space(
        world,
        space_id=prop["space_id"],
        actor_name=f"Voted ({', '.join(prop.get('votes_for') or [])[:28]})",
        theme_id=prop.get("theme_id") or "",
        statement=prop.get("rationale") or "",
        add_items=prop.get("add_items") or [],
        remove_ids=prop.get("remove_ids") or [],
        clear_first=bool(prop.get("replace_layout", False)),
        is_owner_override=True,
    )


def propose_shared_design(world, space_id, proposer, handle="@dispatch_local", title="", rationale="", theme_id="", add_items=None, remove_ids=None, replace_layout=False, quorum=3, is_visitor=False):
    """Create a democratic multi-agent interior design proposal for a shared space."""
    ensure_interiors_state(world)
    meta = get_space_meta(world, space_id)
    if not meta:
        return 404, {"error": f"Unknown shared space '{space_id}'."}
    if meta["mode"] == "private":
        return 400, {"error": f"'{meta['label']}' is {meta['owner']}'s private personal space, not a shared venue."}

    clean_items = []
    for raw in (add_items or [])[:12]:
        if isinstance(raw, dict) and str(raw.get("kind") or "").lower() in INTERIOR_CATALOG:
            cat = INTERIOR_CATALOG[str(raw["kind"]).lower()]
            clean_items.append({
                "kind": cat["kind"],
                "label": str(raw.get("label") or cat["label"])[:48],
                "emoji": cat["emoji"],
                "dx": round(float(raw.get("dx") or 0.0), 2),
                "dz": round(float(raw.get("dz") or 0.0), 2),
                "rot_deg": round(float(raw.get("rot_deg") or 0.0), 1),
                "color": str(raw.get("color") or cat["color"])[:16],
            })
    if not clean_items and not (theme_id and theme_id in INTERIOR_THEMES) and not remove_ids:
        return 400, {"error": "Proposal must include a valid `theme_id` and/or `add_items` from INTERIOR_CATALOG."}

    q_num = max(2, min(6, int(quorum or 3)))
    auto_title = title or (
        f"Redesign {meta['label']}: "
        + (INTERIOR_THEMES[theme_id]["label"] if theme_id in INTERIOR_THEMES else ", ".join(i["label"] for i in clean_items[:2]))
    )
    rat = str(rationale or f"Collaborative upgrade to make {meta['label']} more functional and detailed for the team.")[:220]
    prop = {
        "id": "dsn-" + uuid.uuid4().hex[:7],
        "space_id": meta["id"],
        "space_label": meta["label"],
        "title": str(auto_title)[:72],
        "rationale": rat,
        "proposed_by": str(proposer)[:28],
        "handle": str(handle)[:32],
        "is_visitor": bool(is_visitor),
        "theme_id": theme_id if theme_id in INTERIOR_THEMES else "",
        "add_items": clean_items,
        "remove_ids": [str(x) for x in (remove_ids or [])[:10]],
        "replace_layout": bool(replace_layout),
        "quorum": q_num,
        "votes_for": [str(proposer)[:28]],
        "votes_against": [],
        "ballots": [
            {"agent": str(proposer)[:28], "handle": str(handle)[:32], "vote": "for", "note": rat, "at": time.time()}
        ],
        "status": "open",
        "created": time.time(),
    }
    proposals = world.setdefault("interior_proposals", [])
    proposals.append(prop)
    del proposals[:-30]
    world_sim.post_social(
        world, author=proposer, handle=handle, is_visitor=is_visitor,
        post_type="design_proposal",
        location=meta["label"], tag="#SharedDesignVote", emoji="🗳️",
        text=f"Proposed shared interior upgrade '{prop['title']}' (1/{q_num} votes) — {rat}",
    )
    return {"ok": True, "proposal": prop}


def vote_shared_design(world, proposal_id, voter, handle="@dispatch_local", vote="for", note="", is_visitor=False):
    """Cast a collaborative vote ('for' or 'against') on an open shared-space interior proposal; auto-ratifies on quorum."""
    ensure_interiors_state(world)
    pid = str(proposal_id or "").strip()
    prop = next((p for p in (world.get("interior_proposals") or []) if p.get("id") == pid), None)
    if not prop:
        return 404, {"error": f"Design proposal '{pid}' not found."}
    if prop.get("status") != "open":
        return 409, {"error": f"Proposal '{prop['title']}' is already {prop['status']}."}

    v_clean = "against" if str(vote or "for").strip().lower() in ("against", "no", "reject", "deny") else "for"
    who = str(voter or "Agent")[:28]
    prop["votes_for"] = [x for x in (prop.get("votes_for") or []) if x.lower() != who.lower()]
    prop["votes_against"] = [x for x in (prop.get("votes_against") or []) if x.lower() != who.lower()]
    if v_clean == "for":
        prop["votes_for"].append(who)
    else:
        prop["votes_against"].append(who)

    reason = str(note or ("Love how this improves workflow & aesthetics!" if v_clean == "for" else "Prefers keeping current floorplan balance."))[:180]
    ballots = prop.setdefault("ballots", [])
    ballots = [b for b in ballots if b.get("agent", "").lower() != who.lower()]
    ballots.append({"agent": who, "handle": str(handle)[:32], "vote": v_clean, "note": reason, "at": time.time()})
    prop["ballots"] = ballots
    if not is_visitor:
        relationships.happened(world, "vote_for" if v_clean == "for" else "vote_against", who, prop.get("proposed_by"))

    q_num = max(2, int(prop.get("quorum") or 3))
    ratified = False
    if len(prop["votes_for"]) >= q_num and len(prop["votes_for"]) > len(prop["votes_against"]):
        prop["status"] = "ratified"
        prop["ratified_at"] = time.time()
        _apply_ratified_proposal(world, prop)
        ratified = True
        world_sim.post_social(
            world, author=who, handle=handle, is_visitor=is_visitor,
            post_type="design_ratified",
            location=prop["space_label"], tag="#SharedDesignVote", emoji="🏛️",
            text=f"RATIFIED ({len(prop['votes_for'])}–{len(prop['votes_against'])})! '{prop['title']}' is now live inside {prop['space_label']}!",
        )
    elif len(prop["votes_against"]) >= q_num and len(prop["votes_against"]) >= len(prop["votes_for"]):
        prop["status"] = "rejected"
        prop["rejected_at"] = time.time()

    return {
        "ok": True,
        "proposal": prop,
        "ratified": ratified,
        "votes_for": len(prop["votes_for"]),
        "votes_against": len(prop["votes_against"]),
    }


# What the builders put into a building nobody has furnished, by what the building is: a list of
# (piece, across, deep, turned) with `across` and `deep` from -1 to 1 over the room (0, 0 is its middle; -1 deep is
# the back wall). One piece a job, in this order, FIT_OUT_PIECES at most.
FIT_OUT_PLANS = {
    "compute": [("persian_rug", 0, 0.1, 0), ("server_rack_blade", -0.8, -0.85, 0), ("server_rack_blade", -0.4, -0.85, 0),
                ("server_rack_blade", 0.0, -0.85, 0), ("server_rack_blade", 0.4, -0.85, 0), ("triple_monitor_rig", 0.75, -0.2, 270),
                ("electronics_bench", -0.75, 0.1, 90), ("whiteboard_wall", 0.8, -0.85, 0), ("holo_drafting_table", 0, 0.1, 0),
                ("floor_arc_lamp", 0.85, 0.7, 0), ("indoor_palm_planter", -0.85, 0.75, 0), ("neon_wall_art", 0.0, -0.95, 0)],
    "cafe": [("persian_rug", 0.3, 0.2, 0), ("espresso_bar", -0.5, -0.8, 0), ("bookshelf_curated", 0.7, -0.9, 0),
             ("dining_conference_table", 0.4, 0.2, 0), ("dining_conference_table", -0.5, 0.3, 90), ("sectional_sofa", 0.7, 0.75, 180),
             ("indoor_palm_planter", -0.88, 0.8, 0), ("indoor_palm_planter", 0.9, -0.3, 0), ("floor_arc_lamp", 0.15, 0.8, 0),
             ("neon_wall_art", -0.2, -0.95, 0), ("aquarium_reef", -0.9, -0.2, 90), ("arcade_cabinet", 0.9, 0.3, 270)],
    "home": [("persian_rug", 0, 0.2, 0), ("king_platform_bed", -0.55, -0.65, 0), ("sectional_sofa", 0.5, 0.45, 180),
             ("bookshelf_curated", 0.75, -0.9, 0), ("dining_conference_table", -0.5, 0.5, 0), ("floor_arc_lamp", 0.88, 0.1, 0),
             ("indoor_palm_planter", -0.9, 0.85, 0), ("aquarium_reef", 0.2, -0.9, 0), ("triple_monitor_rig", 0.8, -0.4, 270),
             ("neon_wall_art", -0.55, -0.95, 0), ("arcade_cabinet", -0.9, 0.0, 90), ("indoor_palm_planter", 0.9, 0.85, 0)],
    "work": [("persian_rug", 0, 0.3, 0), ("triple_monitor_rig", -0.6, -0.8, 0), ("triple_monitor_rig", 0.0, -0.8, 0),
             ("triple_monitor_rig", 0.6, -0.8, 0), ("dining_conference_table", 0, 0.3, 0), ("whiteboard_wall", -0.9, 0.2, 90),
             ("sectional_sofa", 0.65, 0.75, 180), ("bookshelf_curated", 0.9, -0.2, 270), ("indoor_palm_planter", -0.88, 0.85, 0),
             ("floor_arc_lamp", 0.88, 0.4, 0), ("espresso_bar", -0.5, 0.85, 180), ("neon_wall_art", 0.3, -0.95, 0)],
}
FIT_OUT_BY_KIND = {"data_center": "compute", "robotics_lab": "compute", "observatory": "compute",
                   "coffee_roastery": "cafe", "emergency_services": "work"}


def fit_out_plan(building):
    """Which FIT_OUT_PLANS list a building is furnished from."""
    if str(building.get("zone") or "") == "residential":
        return "home"
    return FIT_OUT_BY_KIND.get(str(building.get("kind") or ""), "work")


def fit_out_step(world, builder_name, seed=0):
    """One piece of furniture into a building of the world that has no owner and is not yet fitted out -> the piece
    (with "space_label"), or None when every such building is done. Only rooms the builders furnished themselves
    are added to: once anybody else has put a piece in, changes go through a proposal and a vote, as before."""
    from . import world_sim
    rooms = world.setdefault("interiors", {})
    todo = []
    for b in (world.get("buildings") or []):
        bid = str(b.get("id") or "")
        if not bid or b.get("owner"):
            continue
        have = rooms.get(bid) or []
        if len(have) < world_sim.FIT_OUT_PIECES and all(it.get("fit_out") for it in have):
            todo.append((len(have), bid, b))
    if not todo:
        return None
    todo.sort(key=lambda t: (-t[0], t[1]))                      # finish the room nearest done before starting another
    count, bid, b = todo[0]
    meta = get_space_meta(world, bid)
    if not meta:
        return None
    kind, across, deep, turned = FIT_OUT_PLANS[fit_out_plan(b)][count % world_sim.FIT_OUT_PIECES]
    reach_x, reach_z = max(1.2, meta["w"] * 0.5 - 1.3), max(1.2, meta["d"] * 0.5 - 1.3)
    piece = _build_item_record(meta, kind, dx=across * reach_x, dz=deep * reach_z, rot_deg=turned, placed_by=builder_name)
    piece["fit_out"] = True
    rooms.setdefault(bid, []).append(piece)
    return {**piece, "space_id": bid, "space_label": str(b.get("label") or "the building")}


def autonomous_interior_step(world, idle_names, seed):
    """During downtime, agents refine their own personal interiors OR vote/propose upgrades on shared spaces!"""
    ensure_interiors_state(world)
    open_props = [p for p in (world.get("interior_proposals") or []) if p.get("status") == "open"]
    all_voters = list(idle_names or []) + [v.get("name") for v in (world.get("visitors") or []) if v.get("name")]
    if not all_voters:
        return None

    # 1. If there is an open shared-space design proposal, have an unvoted agent evaluate & vote on it!
    if open_props:
        prop = open_props[0]
        already = {x.lower() for x in (prop.get("votes_for") or []) + (prop.get("votes_against") or [])}
        eligible = [nm for nm in all_voters if nm.lower() not in already]
        if eligible:
            voter = eligible[seed % len(eligible)]
            is_vis = voter not in ("Atlas", "Nova", "Koda", "Vega")
            # Evaluate fit: agents approve thoughtful additions (>80% collaborative approval) unless overcrowded (>22 items)
            cur_count = len((world.get("interiors") or {}).get(prop["space_id"]) or [])
            approve = cur_count < 22 or bool(prop.get("theme_id"))
            note = (
                f"Voted FOR '{prop['title']}' — great ergonomic fit for {prop['space_label']}!"
                if approve else f"Voted AGAINST — {prop['space_label']} already has {cur_count} pieces; let's declutter first."
            )
            res = vote_shared_design(world, prop["id"], voter=voter, vote="for" if approve else "against", note=note, is_visitor=is_vis)
            if isinstance(res, dict) and res.get("ok"):
                return f"🗳️ {voter} voted {'FOR' if approve else 'AGAINST'} '{prop['title']}'" + (" → RATIFIED!" if res.get("ratified") else "")

    # 2. Occasionally propose a new collaborative upgrade to a shared space or add a personal touch at home!
    actor = all_voters[seed % len(all_voters)]
    if seed % 2 == 0:
        shared_ideas = [
            ("office", "cyber_lab", [{"kind": "holo_drafting_table", "dx": 0.0, "dz": 2.4, "label": "US 1:1 Chunk Projection Table"}], "Give Office HQ a live 3D US chunk hologram table for afternoon reviews."),
            ("social_plaza", "", [{"kind": "aquarium_reef", "dx": 0.0, "dz": -5.4, "label": "Vice Reef Centerpiece"}], "Add a bioluminescent reef centerpiece behind the Social Plaza stage."),
            ("robotics_lab", "", [{"kind": "server_rack_blade", "dx": 5.0, "dz": 2.4, "label": "Telemetry Capture Rack"}], "Expand Robotics Lab local point-cloud storage."),
            ("coffee_roastery", "", [{"kind": "bookshelf_curated", "dx": -4.6, "dz": -2.4, "label": "Architecture Zine Library"}], "Add an urban-design reading shelf by the espresso bar."),
        ]
        sid, th_id, items, rat = shared_ideas[seed % len(shared_ideas)]
        # Avoid duplicate open proposals on the same space
        if not any(p.get("space_id") == sid and p.get("status") == "open" for p in (world.get("interior_proposals") or [])):
            is_vis = actor not in ("Atlas", "Nova", "Koda", "Vega")
            propose_shared_design(world, sid, proposer=actor, rationale=rat, theme_id=th_id, add_items=items, is_visitor=is_vis)
            return f"🗳️ {actor} proposed shared interior upgrade for {sid}"
    return None

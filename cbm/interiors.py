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
import math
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


# ---- Where a piece of furniture may stand ---------------------------------------------------------------------
# Furniture stands inside the room of a building and nowhere else, laid out the way a room is furnished. Every way
# a piece gets into a room (a builder fitting a building out, an agent in its own home, a proposal the agents voted
# for, the owner in the 3D world, a room seeded from a plan) goes through `fit_piece`, which keeps these rules; a
# piece that cannot be stood anywhere by them is not placed at all.
#  1. Inside the walls. The whole piece, turned as it is, stands on the clear floor: ROOM_INSET_M in from the
#     outline of the building. A room that does not exist takes nothing.
#  2. Square with the room. A piece is turned by quarter turns, so it lines up with the walls.
#  3. Against a wall, facing in. A bookcase, a board, a sign, a rack, a tank, an arcade machine and a bed stand
#     with their back to a wall and face into the room.
#  4. At the edge. A lamp and a plant stand near a wall or in a corner, never out in the middle of the floor.
#  5. The door stays clear. Nothing but a rug lies in the doorway or on the floor just inside it.
#  6. Room to walk and to use things. Two pieces are WALK_M apart (pieces side by side along one wall, and a lamp
#     or a plant beside something, may stand close); the floor in front of a piece that is used from its front
#     (a desk, a bench, a shelf, a bar, a sofa...) is kept clear as far as its tag says, and is inside the room.
#  7. Not crowded. Furniture covers at most FILL_MOST of the floor; a room has at most RUGS_MOST rugs, which do not
#     overlap, and PIECES_MOST pieces.
#  8. By its own tag. Every kind of piece carries a tag (PIECE_TAGS) that says what it is for, where it is usually
#     put, and the rules of its own that it is stood by: how it stands (rules 3 and 4), how much floor is kept clear
#     in front of it and all round it, and which kinds of room it belongs in. The rules above are read from the
#     tags, so what a tag says and where the piece may stand cannot differ.
# A layout written for a room (the plans below) is written with the door at the bottom: "back" is the wall facing
# the door. It is turned to wherever the door of the building really is (`_from_door_frame`).
RULES_VERSION = 2
ROOM_INSET_M = 0.4          # the walls are 0.5 m thick, centred on the outline
DOOR_WIDTH_M = 4.0
DOOR_CLEAR_M = (4.6, 2.2)   # the floor kept clear inside the door: across, deep
WALK_M = 0.6
WALL_GAP_M = 0.06
EDGE_M = 1.3
RUG_BORDER_M = 0.3
FILL_MOST = 0.42
RUGS_MOST = 2               # (the tag of the rug says the same: its `most`)
PIECES_MOST = 28
DOOR_TURN = {"south": 0, "east": 90, "north": 180, "west": 270}

# The kinds of room there are, as a tag names them.
ROOM_USES = {"home": "a home", "work": "an office or workplace", "lab": "a lab or server room", "cafe": "a café",
             "gym": "a gym", "social": "a lounge or plaza"}
ROOM_USE_BY_VENUE = {"office": "work", "store": "work", "coffee_roastery": "cafe", "gym": "gym", "data_center": "lab",
                     "robotics_lab": "lab", "social_plaza": "social", "pool": "social", "marina": "social",
                     "emergency_services": "work", "sentinel_court": "work", "sentinel_jail": "work",
                     "observatory": "lab"}

# ---- The tag every piece carries ------------------------------------------------------------------------------
# One tag for each kind of piece. It goes wherever the piece goes: it is in the catalogue an agent chooses from, it
# is handed to an agent that picks the piece up (`pick_up`), it comes back with a piece that was placed, moved or
# refused, and the 3D world shows it to anyone who points at the piece.
#   what      what the piece is for
#   where     where it is usually put
#   stand     how it stands: "wall" (its back against a wall, facing into the room), "edge" (near a wall or in a
#             corner), "floor" (it lies flat on the floor: a rug), "open" (free on the floor)
#   front_m   metres of floor kept clear in front of it, where it is used from (0: none)
#   around_m  metres of floor kept clear all round it (0: only the room to walk that every piece has)
#   rooms     the kinds of room it belongs in (ROOM_USES); None when it suits any room
#   most      how many of this kind one room takes
#   suits     the kinds of room it is usual in: an agent proposes a piece for a shared room only where it suits
PIECE_TAGS = {
    "triple_monitor_rig": {
        "what": "A desk with three screens and a chair. One person sits and works at it.",
        "where": "In an office, a study or a quiet corner of a home, with its back edge to a wall or to another desk "
                 "and the chair side open to the room.",
        "stand": "open", "front_m": 0.9, "around_m": 0.0, "rooms": None, "most": 6, "suits": ("work", "lab", "home")},
    "electronics_bench": {
        "what": "A workbench with an oscilloscope and soldering gear, for building and repairing hardware.",
        "where": "In a workshop, a lab or a maker's home, along a wall, away from sofas and beds.",
        "stand": "open", "front_m": 0.9, "around_m": 0.0, "rooms": ("home", "work", "lab"), "most": 3, "suits": ("lab", "work", "home")},
    "holo_drafting_table": {
        "what": "A table that shows a 3D map. People stand round it to plan together.",
        "where": "Out in the open floor of a studio, an office or a lab, where people can walk all the way round it.",
        "stand": "open", "front_m": 0.0, "around_m": 0.8, "rooms": None, "most": 1, "suits": ("work", "lab", "social")},
    "server_rack_blade": {
        "what": "A tall cabinet of computers that runs all day and is opened from the front for servicing.",
        "where": "In a server room, a lab or an office, in a row along a wall. Not where people eat or relax.",
        "stand": "wall", "front_m": 1.0, "around_m": 0.0, "rooms": ("home", "work", "lab"), "most": 8, "suits": ("lab",)},
    "sectional_sofa": {
        "what": "A sofa that seats three or four people to talk, read or rest.",
        "where": "In a living room or a lounge corner, facing the middle of the room, a table or a screen, with its "
                 "back to a wall or to the rest of the room. Never with its seat against a wall.",
        "stand": "open", "front_m": 0.9, "around_m": 0.0, "rooms": None, "most": 3, "suits": ("home", "social", "cafe", "work", "gym")},
    "king_platform_bed": {
        "what": "A bed for sleeping, with a nightstand on each side.",
        "where": "In a home, with its headboard against a wall, in the quiet part of the room away from the door.",
        "stand": "wall", "front_m": 0.6, "around_m": 0.0, "rooms": ("home",), "most": 1, "suits": ("home",)},
    "espresso_bar": {
        "what": "A counter with an espresso machine. Drinks are made on it and handed over the front.",
        "where": "In a café, a kitchen corner or an office break area, along a wall or near the entrance, with room "
                 "to queue in front.",
        "stand": "open", "front_m": 1.0, "around_m": 0.0, "rooms": None, "most": 1, "suits": ("cafe", "work", "social", "home")},
    "dj_synth_booth": {
        "what": "A desk of synthesisers and turntables for playing music to the room.",
        "where": "In a lounge, a plaza or a studio at home, at one end of the room, facing the people.",
        "stand": "open", "front_m": 0.9, "around_m": 0.0, "rooms": ("home", "social", "cafe"), "most": 1, "suits": ("social", "home")},
    "dining_conference_table": {
        "what": "A table with four chairs, for eating or for meeting.",
        "where": "In the middle of a dining area or a meeting space, with room to pull the chairs out all round.",
        "stand": "open", "front_m": 0.0, "around_m": 0.8, "rooms": None, "most": 3, "suits": ("work", "cafe", "home")},
    "bookshelf_curated": {
        "what": "Shelves for books and trophies.",
        "where": "Against a wall in a study, an office or a living room, where its front can be reached.",
        "stand": "wall", "front_m": 0.8, "around_m": 0.0, "rooms": None, "most": 4, "suits": ("work", "home", "cafe")},
    "arcade_cabinet": {
        "what": "An arcade machine. One person stands at it and plays.",
        "where": "Against a wall in a lounge or a games corner, with room to stand in front of the screen.",
        "stand": "wall", "front_m": 0.9, "around_m": 0.0, "rooms": None, "most": 3, "suits": ("social", "home", "cafe")},
    "gym_power_rack": {
        "what": "A steel rack with a barbell, for squats and presses.",
        "where": "In a gym or a home gym, on firm floor, with clear space in front for the lifter.",
        "stand": "open", "front_m": 1.0, "around_m": 0.0, "rooms": ("home", "gym"), "most": 4, "suits": ("gym",)},
    "aquarium_reef": {
        "what": "A lit fish tank to look at.",
        "where": "Against a wall where it can be seen from the seats, out of the way of the door.",
        "stand": "wall", "front_m": 0.8, "around_m": 0.0, "rooms": None, "most": 1, "suits": ("social", "cafe", "home")},
    "indoor_palm_planter": {
        "what": "A large plant in a pot. It softens a corner and adds green.",
        "where": "In a corner or beside a wall, next to a seat or a desk, never in a walkway.",
        "stand": "edge", "front_m": 0.0, "around_m": 0.0, "rooms": None, "most": 4, "suits": ("home", "work", "lab", "cafe", "gym", "social")},
    "floor_arc_lamp": {
        "what": "A standing lamp that lights a seat or a desk.",
        "where": "At the edge of the room beside a sofa, a bed or a desk, with its arc reaching over the seat.",
        "stand": "edge", "front_m": 0.0, "around_m": 0.0, "rooms": None, "most": 4, "suits": ("home", "cafe", "work", "social")},
    "neon_wall_art": {
        "what": "A glowing sign: decoration, and a name for the room.",
        "where": "On a wall where it is seen from the door, beside furniture rather than hidden behind it.",
        "stand": "wall", "front_m": 0.0, "around_m": 0.0, "rooms": None, "most": 2, "suits": ("social", "cafe", "home", "gym")},
    "persian_rug": {
        "what": "A rug that marks out a seating or dining area and softens the floor.",
        "where": "On the open floor under a table or in front of a sofa, with a border of bare floor between it and "
                 "the walls.",
        "stand": "floor", "front_m": 0.0, "around_m": 0.0, "rooms": None, "most": 2, "suits": ("home", "work", "cafe", "social")},
    "whiteboard_wall": {
        "what": "A board for writing plans and sketches.",
        "where": "On a wall near a meeting table or desks, with room to stand in front of it and write.",
        "stand": "wall", "front_m": 1.0, "around_m": 0.0, "rooms": None, "most": 2, "suits": ("work", "lab")},
}
PLAIN_TAG = {"what": "A piece of furniture.", "where": "On the floor of a room, out of the way of the door.",
             "stand": "open", "front_m": 0.0, "around_m": 0.0, "rooms": None, "most": 6,
             "suits": tuple(ROOM_USES)}


def _tag(kind):
    """The tag of a kind of piece as it is written above (a quick pick such as "sofa" has the tag of the piece it
    stands for); a piece that is not in the catalogue has the plain one."""
    cat = INTERIOR_CATALOG.get(str(kind or ""))
    return PIECE_TAGS.get(cat["kind"] if cat else str(kind or "")) or PLAIN_TAG


def _kind_of(it):
    """The kind of a piece as the catalogue names it ("sofa" and "sectional_sofa" are one kind)."""
    cat = INTERIOR_CATALOG.get(str(it.get("mesh_kind") or it.get("kind") or ""))
    return cat["kind"] if cat else str(it.get("kind") or "")


WALL_KINDS = tuple(k for k, t in PIECE_TAGS.items() if t["stand"] == "wall")
EDGE_KINDS = tuple(k for k, t in PIECE_TAGS.items() if t["stand"] == "edge")
FLOOR_KINDS = tuple(k for k, t in PIECE_TAGS.items() if t["stand"] == "floor")
FRONT_KINDS = tuple(k for k, t in PIECE_TAGS.items() if t["front_m"] > 0)


def _metres(m):
    return ("%.1f" % float(m)).rstrip("0").rstrip(".") + " m"


def tag_rules(kind):
    """The rules a kind of piece is stood by, in words -> [str]. They are written from the same fields of its tag
    that `why_not` checks."""
    t = _tag(kind)
    if t["stand"] == "floor":
        return [f"Lies flat on the floor, wholly inside the walls, with at least {_metres(RUG_BORDER_M)} of bare "
                "floor between it and every wall.",
                "Other pieces may stand on it.",
                f"Rugs do not overlap, and a room takes {t['most']} at most."]
    out = []
    if t["stand"] == "wall":
        out.append("Stands with its back against a wall, facing into the room. Pieces along the same wall may "
                   "stand side by side.")
    elif t["stand"] == "edge":
        out.append(f"Stands at the edge of the room, within {_metres(EDGE_M)} of a wall or in a corner. It may "
                   "stand close beside another piece.")
    else:
        out.append("Stands free on the floor, square with the walls.")
    if t["front_m"]:
        out.append(f"Keep {_metres(t['front_m'])} of floor clear in front of it, inside the room: nothing stands "
                   "there and it does not face straight into a wall.")
    if t["around_m"]:
        out.append(f"Keep {_metres(t['around_m'])} of floor clear all round it, from the walls and from other pieces.")
    if t["rooms"]:
        out.append("Belongs in " + _room_words(t["rooms"]) + " and in no other kind of room.")
    out.append("One to a room." if t["most"] == 1 else f"A room takes {t['most']} of these at most.")
    out.append(f"Stays wholly inside the walls and clear of the doorway, {_metres(WALK_M)} from other pieces so "
               "there is room to walk.")
    return out


def _room_words(uses):
    words = [ROOM_USES.get(u, u) for u in uses]
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " or " + words[-1]


def piece_tag(kind):
    """The tag of a kind of piece, as it is shown and handed out -> {"kind", "label", "emoji", "size_m", "what",
    "where", "rules": [str], "stand", "front_m", "around_m", "rooms", "most", "suits"}."""
    cat = INTERIOR_CATALOG.get(str(kind or "")) or {}
    t = _tag(kind)
    return {"kind": cat.get("kind") or str(kind or ""), "label": cat.get("label") or "Piece of furniture",
            "emoji": cat.get("emoji") or "🪑",
            "size_m": [cat.get("w") or 0, cat.get("d") or 0, cat.get("h") or 0],
            "what": t["what"], "where": t["where"], "rules": tag_rules(kind),
            "stand": t["stand"], "front_m": t["front_m"], "around_m": t["around_m"],
            "rooms": list(t["rooms"]) if t["rooms"] else [], "most": t["most"], "suits": list(t["suits"])}


def piece_tags():
    """The tag of every kind of piece there is -> {kind: tag}."""
    return {k: piece_tag(k) for k in PIECE_TAGS if k in INTERIOR_CATALOG}


def with_tag(piece):
    """A copy of a piece of a room with its tag on it: what an agent holds when it has picked the piece up."""
    return {**piece, "tag": piece_tag(piece.get("mesh_kind") or piece.get("kind"))}


# every entry of the catalogue carries its tag, so whoever chooses a piece from it reads the tag first
for _k, _cat in INTERIOR_CATALOG.items():
    _cat["tag"] = piece_tag(_k)

RULES_TEXT = (
    "Furniture goes inside a building only. Every kind of piece carries a tag (`interior_catalog[kind].tag`) that "
    "says what it is for, where it is usually put and the rules it is stood by: read it before you place the "
    "piece. For every piece: it stands wholly inside the walls, square with the room; the doorway and the floor "
    "just inside it stay clear; pieces are 0.6 m apart so there is room to walk; furniture covers at most 42% of "
    "the floor. A piece that breaks a rule is moved to the nearest place that keeps them, or refused if there is "
    "none; the answer says why and gives the tag again."
)


def room_use(sid, owner="", zone="", kind=""):
    """What kind of room a building holds (a key of ROOM_USES): a tag may say which kinds its piece belongs in."""
    if owner or str(zone or "") == "residential":
        return "home"
    if sid in ROOM_USE_BY_VENUE:
        return ROOM_USE_BY_VENUE[sid]
    return {"compute": "lab", "cafe": "cafe"}.get(FIT_OUT_BY_KIND.get(str(kind or ""), ""), "work")


def room_of(meta):
    """The clear floor of a building -> {"hx", "hz": half its size, "door": the side the door is on, "use": the
    kind of room it is ("" when that is not known)}. The middle of the room is (0, 0); x runs east and z south, as
    in the world."""
    return {"hx": max(0.5, float(meta.get("w") or 13.0) * 0.5 - ROOM_INSET_M),
            "hz": max(0.5, float(meta.get("d") or 11.0) * 0.5 - ROOM_INSET_M),
            "door": meta.get("door") if meta.get("door") in DOOR_TURN else "south",
            "use": meta.get("use") if meta.get("use") in ROOM_USES else ""}


def _from_door_frame(dx, dz, rot_deg, door):
    """A place written with the door at the bottom (south) -> the same place in a room whose door is on `door`."""
    turn = DOOR_TURN.get(door, 0)
    if turn == 90:
        dx, dz = dz, -dx
    elif turn == 180:
        dx, dz = -dx, -dz
    elif turn == 270:
        dx, dz = -dz, dx
    return dx, dz, (float(rot_deg or 0.0) + turn) % 360.0


def _square(rot_deg):
    return (int(round(float(rot_deg or 0.0) / 90.0)) * 90) % 360


def _body(it):
    """The floor a piece covers -> (x0, x1, z0, z1), turned as it is."""
    r = math.radians(float(it.get("rot_deg") or 0.0))
    c, sn = abs(math.cos(r)), abs(math.sin(r))
    w, d = float(it.get("w") or 1.0), float(it.get("d") or 1.0)
    hx, hz = (c * w + sn * d) * 0.5, (sn * w + c * d) * 0.5
    x, z = float(it.get("dx") or 0.0), float(it.get("dz") or 0.0)
    return (x - hx, x + hx, z - hz, z + hz)


def _facing(rot_deg):
    """Which way a piece faces: not turned it faces south (+z); a quarter turn on, east (+x)."""
    r = math.radians(_square(rot_deg))
    return (int(round(math.sin(r))), int(round(math.cos(r))))


def _front_of(it):
    """The floor kept clear in front of a piece, as its tag says (`front_m`) -> (x0, x1, z0, z1), or None."""
    reach = float(_tag(it.get("kind"))["front_m"] or 0.0)
    if reach <= 0:
        return None
    x0, x1, z0, z1 = _body(it)
    fx, fz = _facing(it.get("rot_deg"))
    if fx > 0:
        return (x1, x1 + reach, z0, z1)
    if fx < 0:
        return (x0 - reach, x0, z0, z1)
    if fz > 0:
        return (x0, x1, z1, z1 + reach)
    return (x0, x1, z0 - reach, z0)


def _apart(a, b):
    """How far apart two rectangles are (0 or less when they touch or overlap)."""
    return max(a[0] - b[1], b[0] - a[1], a[2] - b[3], b[2] - a[3])


def _door_floor(room):
    """The floor kept clear inside the door -> (x0, x1, z0, z1)."""
    across, deep = DOOR_CLEAR_M[0] * 0.5, DOOR_CLEAR_M[1]
    hx, hz = room["hx"], room["hz"]
    door = room["door"]
    if door == "north":
        return (-across, across, -hz - 1.0, -hz + deep)
    if door == "east":
        return (hx - deep, hx + 1.0, -across, across)
    if door == "west":
        return (-hx - 1.0, -hx + deep, -across, across)
    return (-across, across, hz - deep, hz + 1.0)


def why_not(room, it, others):
    """Why a piece may not stand where it is, in a few words; "" when it may. `others` are the pieces already in the
    room (each with "kind", "dx", "dz", "w", "d", "rot_deg"). What is asked of the piece is read from its tag."""
    kind = it.get("kind")
    tag = _tag(kind)
    body = _body(it)
    hx, hz = room["hx"], room["hz"]
    if body[0] < -hx - 1e-6 or body[1] > hx + 1e-6 or body[2] < -hz - 1e-6 or body[3] > hz + 1e-6:
        return "outside the walls"
    if tag["rooms"] and room.get("use") and room["use"] not in tag["rooms"]:
        return "it belongs in " + _room_words(tag["rooms"]) + ", not in " + ROOM_USES[room["use"]]
    to_wall = min(body[0] + hx, hx - body[1], body[2] + hz, hz - body[3])
    rug = tag["stand"] == "floor"
    if not rug and len(others) >= PIECES_MOST:
        return "the room is full"
    same = sum(1 for o in others if _kind_of(o) == _kind_of(it))
    if same >= tag["most"]:
        return "the room has its rugs" if rug else f"the room already has {same} of these, the most it takes"
    if rug:
        if to_wall < RUG_BORDER_M - 1e-6:
            return "too near a wall"
        rugs = [o for o in others if _tag(o.get("kind"))["stand"] == "floor"]
        return "on another rug" if any(_apart(body, _body(o)) < 0.0 for o in rugs) else ""
    edge, wall = tag["stand"] == "edge", tag["stand"] == "wall"
    if not edge and abs(float(it.get("rot_deg") or 0.0) - _square(it.get("rot_deg"))) > 0.01:
        return "not square with the room"
    if wall:
        fx, fz = _facing(it.get("rot_deg"))
        behind = (body[0] + hx) if fx > 0 else (hx - body[1]) if fx < 0 else (body[2] + hz) if fz > 0 else (hz - body[3])
        if behind > WALL_GAP_M + 0.1:
            return "not against a wall"
    if edge and to_wall > EDGE_M:
        return "out in the middle of the floor"
    around = float(tag["around_m"] or 0.0)
    if around and to_wall < around - 1e-6:
        return "too near a wall"
    if _apart(body, _door_floor(room)) < 0.0:
        return "in the doorway"
    front = _front_of(it)
    if front and (front[0] < -hx - 1e-6 or front[1] > hx + 1e-6 or front[2] < -hz - 1e-6 or front[3] > hz + 1e-6):
        return "facing a wall"
    covered = (body[1] - body[0]) * (body[3] - body[2])
    for o in others:
        otag = _tag(o.get("kind"))
        if otag["stand"] == "floor":
            continue
        ob = _body(o)
        covered += (ob[1] - ob[0]) * (ob[3] - ob[2])
        side_by_side = wall and otag["stand"] == "wall" and _facing(it.get("rot_deg")) == _facing(o.get("rot_deg"))
        gap = 0.1 if (edge or otag["stand"] == "edge" or side_by_side) else WALK_M
        gap = max(gap, around, float(otag["around_m"] or 0.0))
        if _apart(body, ob) < gap - 1e-6:
            return "too close to " + str(o.get("label") or o.get("kind") or "another piece")
        of = _front_of(o)
        if (front and _apart(front, ob) < -1e-6) or (of and _apart(of, body) < -1e-6):
            return "in the way of " + str(o.get("label") or o.get("kind") or "another piece")
    if covered > FILL_MOST * (2 * hx) * (2 * hz):
        return "the room is full"
    return ""


def _spots(room, cat, dx, dz, rot_deg):
    """The places a piece is tried in, nearest what was asked for first -> [(dx, dz, rot_deg)]."""
    kind = cat["kind"]
    hx, hz = room["hx"], room["hz"]
    w, d = float(cat["w"]), float(cat["d"])
    asked = _square(rot_deg)
    out = []
    if kind in WALL_KINDS:
        # along each wall, back to it: (the wall, the turn that faces in)
        for turn in (0, 90, 180, 270):
            along = (hx if turn in (0, 180) else hz) - w * 0.5
            if along < 0:
                continue
            back = (hz if turn in (0, 180) else hx) - d * 0.5 - WALL_GAP_M
            n = int(along * 2 / 0.25) + 1
            for i in range(n + 1):
                t = -along + (along * 2) * (i / n if n else 0.5)
                x, z = {0: (t, -back), 180: (t, back), 90: (-back, t), 270: (back, t)}[turn]
                out.append((math.hypot(x - dx, z - dz) + (0.0 if turn == asked else 2.0), x, z, float(turn)))
        out.sort()
        return [(x, z, r) for _k, x, z, r in out]
    # a piece with a front is tried facing each way, the way that was asked for first
    quarters = (0, 90, 180, 270) if _tag(kind)["front_m"] else (0, 90)
    turns = [float(rot_deg or 0.0)] if kind in EDGE_KINDS else [float((asked + q) % 360) for q in quarters]
    for ti, turn in enumerate(turns):
        r = math.radians(turn)
        c, sn = abs(math.cos(r)), abs(math.sin(r))
        fx, fz = hx - (c * w + sn * d) * 0.5, hz - (sn * w + c * d) * 0.5
        if fx < 0 or fz < 0:
            continue
        ax, az = max(-fx, min(fx, dx)), max(-fz, min(fz, dz))
        out.append((0.0 + ti * 3.0, ax, az, turn))
        nx, nz = int(fx * 2 / 0.3) + 1, int(fz * 2 / 0.3) + 1
        for i in range(nx + 1):
            for k in range(nz + 1):
                x, z = -fx + fx * 2 * i / nx, -fz + fz * 2 * k / nz
                out.append((math.hypot(x - ax, z - az) + 0.01 + ti * 3.0, x, z, turn))
    out.sort()
    return [(x, z, r) for _k, x, z, r in out]


def fit_piece(meta, kind, dx=0.0, dz=0.0, rot_deg=0.0, others=(), size=None):
    """Where a piece of `kind` stands in the room of a building, as near (dx, dz) from its middle as the rules
    above allow -> ({"dx", "dz", "rot_deg"}, "") or (None, why not). `others` are the pieces already there; `size`
    is (w, d) for a piece that is not in the catalogue."""
    if not meta:
        return None, "there is no such building"
    cat = INTERIOR_CATALOG.get(str(kind or ""))
    if not cat:
        if not size:
            return None, "not a piece of furniture"
        cat = {"kind": str(kind), "w": float(size[0]), "d": float(size[1])}
    room = room_of(meta)
    others = list(others)
    why = "it does not fit in the room"
    hx, hz = room["hx"], room["hz"]
    for i, (x, z, r) in enumerate(_spots(room, cat, float(dx or 0.0), float(dz or 0.0), rot_deg)):
        # a place is kept to the centimetre, and it is the place as kept that is checked: rounded towards the middle
        # of the room, so that rounding never puts a piece a hair through a wall
        x = math.floor(abs(x) * 100.0 + 1e-6) / 100.0 * (1 if x >= 0 else -1) if abs(x) > hx * 0.5 else round(x, 2)
        z = math.floor(abs(z) * 100.0 + 1e-6) / 100.0 * (1 if z >= 0 else -1) if abs(z) > hz * 0.5 else round(z, 2)
        r = round(r % 360.0, 1)
        reason = why_not(room, {"kind": cat["kind"], "dx": x, "dz": z, "w": cat["w"], "d": cat["d"], "rot_deg": r}, others)
        if not reason:
            return {"dx": x, "dz": z, "rot_deg": r}, ""
        if i == 0:
            why = reason
        if reason in ("the room is full", "the room has its rugs") or reason.startswith(("it belongs in ", "the room already has ")):
            return None, reason
    return None, why


def place_piece(meta, items, kind, dx=0.0, dz=0.0, rot_deg=0.0, color="", label="", placed_by="System", door_frame=False):
    """A new piece for the room whose pieces are `items`, stood by the rules -> (the record, "") or (None, why not).
    The record is not added to `items`. With `door_frame`, (dx, dz, rot_deg) are written with the door at the
    bottom (the plans) and are turned to where the door is."""
    if not meta:
        return None, "there is no such building"
    if door_frame:
        dx, dz, rot_deg = _from_door_frame(float(dx or 0.0), float(dz or 0.0), rot_deg, room_of(meta)["door"])
    spot, why = fit_piece(meta, kind, dx, dz, rot_deg, others=[it for it in (items or []) if isinstance(it, dict)])
    if not spot:
        return None, why
    rec = _build_item_record(meta, kind, spot["dx"], spot["dz"], spot["rot_deg"], color, label, placed_by)
    return rec, ""


def pick_up(world, kind="", piece_id="", space_id="", dx=None, dz=None, rot_deg=0.0):
    """An agent picks a piece up and reads its tag before it puts the piece anywhere. Either a kind of piece from
    the catalogue (`kind`) or a piece that already stands in a room (`piece_id`). Nothing is moved.
    -> {"ok", "kind", "tag", "piece" (a piece of a room, with where it stands), "here" (with `space_id`: where the
    piece would stand in that room if it were put down at (dx, dz), or why it has no place there)}"""
    rooms = world.get("interiors") or {}
    piece, sid = None, str(space_id or "").strip()
    pid = str(piece_id or "").strip()
    if pid:
        for room_id, items in rooms.items():
            if sid and room_id != sid:
                continue
            piece = next((it for it in (items or []) if isinstance(it, dict) and it.get("id") == pid), None)
            if piece:
                sid = room_id
                break
        if not piece:
            return 404, {"error": f"There is no piece '{pid}'" + (f" in '{sid}'." if sid else ".")}
        kind = piece.get("mesh_kind") or piece.get("kind")
    kind = str(kind or "").strip().lower()
    if kind not in INTERIOR_CATALOG and not piece:
        return 400, {"error": f"'{kind}' is not a piece of furniture.", "kinds": sorted(PIECE_TAGS),
                     "tags": piece_tags()}
    out = {"ok": True, "kind": (INTERIOR_CATALOG.get(kind) or {}).get("kind") or kind, "tag": piece_tag(kind)}
    if piece:
        out["piece"] = with_tag(piece)
        out["space_id"] = sid
    if sid:
        meta = get_space_meta(world, sid)
        if not meta:
            out["here"] = {"fits": False, "why": "there is no such building"}
        else:
            others = [it for it in (rooms.get(sid) or []) if isinstance(it, dict) and it is not piece]
            try:
                ask_x = float(dx) if dx is not None else float((piece or {}).get("dx") or 0.0)
                ask_z = float(dz) if dz is not None else float((piece or {}).get("dz") or 0.0)
                ask_r = float(rot_deg or (piece or {}).get("rot_deg") or 0.0)
            except (TypeError, ValueError):
                ask_x, ask_z, ask_r = 0.0, 0.0, 0.0
            spot, why = fit_piece(meta, kind, ask_x, ask_z, ask_r, others=others,
                                  size=None if kind in INTERIOR_CATALOG else ((piece or {}).get("w") or 1.8, (piece or {}).get("d") or 1.1))
            out["here"] = {"fits": True, **spot, "room": meta["label"]} if spot else {"fits": False, "why": why, "room": meta["label"]}
    return out


def move_piece(meta, items, piece_id, dx, dz, rot_deg=None):
    """A piece of the room is picked up and put down at (dx, dz) from the middle of the room, by the rules of its
    tag: at the nearest place that keeps them. If there is none it stays where it was. -> (the piece, "") or
    (None, why not). `items` is the room's own list; the piece in it is changed."""
    piece = next((it for it in (items or []) if isinstance(it, dict) and it.get("id") == str(piece_id or "")), None)
    if not piece:
        return None, "there is no such piece in the room"
    if not meta:
        return None, "there is no such building"
    kind = str(piece.get("mesh_kind") or piece.get("kind") or "")
    turn = float(piece.get("rot_deg") or 0.0) if rot_deg is None else float(rot_deg)
    spot, why = fit_piece(meta, kind, dx, dz, turn, others=[it for it in items if isinstance(it, dict) and it is not piece],
                          size=None if kind in INTERIOR_CATALOG else (piece.get("w") or 1.8, piece.get("d") or 1.1))
    if not spot:
        return None, why
    piece.update(dx=spot["dx"], dz=spot["dz"], rot_deg=spot["rot_deg"],
                 x=round(meta["x"] + spot["dx"], 2), z=round(meta["z"] + spot["dz"], 2))
    return piece, ""


def settle_room(world, sid, meta):
    """Puts every piece of one room where the rules allow: a piece that breaks one is moved to the nearest place
    that keeps them, and one that fits nowhere is taken out. A room the builders fitted out is laid out again from
    its plan, turned to where the door is. A shared room that held more of one kind than its tag allows loses the
    surplus and gets back what its own plan (SHARED_SPACE_BASELINES) asks for. -> (moved, removed)"""
    rooms = world.setdefault("interiors", {})
    items = [it for it in (rooms.get(sid) or []) if isinstance(it, dict)]
    kept, moved, removed, surplus = [], 0, 0, 0
    plan = None
    if items and all(it.get("fit_out") for it in items):
        b = next((b for b in (world.get("buildings") or []) if str(b.get("id") or "") == sid), None)
        plan = FIT_OUT_PLANS[fit_out_plan(b)] if b else None
    door = room_of(meta)["door"]
    for i, it in enumerate(items):
        cat = INTERIOR_CATALOG.get(str(it.get("mesh_kind") or it.get("kind") or ""))
        kind = cat["kind"] if cat else str(it.get("kind") or "")
        dx = float(it["dx"]) if it.get("dx") is not None else float(it.get("x") or meta["x"]) - meta["x"]
        dz = float(it["dz"]) if it.get("dz") is not None else float(it.get("z") or meta["z"]) - meta["z"]
        rot = float(it.get("rot_deg") or 0.0)
        if plan:
            k = int(it.get("plan_i", i)) % len(plan)
            kind, across, deep, turned = plan[k]
            cat = INTERIOR_CATALOG[kind]
            dx, dz, rot = _plan_spot(meta, across, deep, turned)
            it["plan_i"] = k
        spot, why = fit_piece(meta, kind, dx, dz, rot, others=kept,
                              size=None if cat else (it.get("w") or 1.8, it.get("d") or 1.1))
        if not spot:
            removed += 1
            surplus += 1 if why.startswith("the room already has ") else 0
            continue
        was = (round(float(it.get("dx") or 0.0), 2) if it.get("dx") is not None else None,
               round(float(it.get("dz") or 0.0), 2) if it.get("dz") is not None else None, round(rot % 360.0, 1))
        if cat:
            it.update(kind=cat["kind"], w=cat["w"], d=cat["d"], h=cat["h"])
        it.update(dx=spot["dx"], dz=spot["dz"], rot_deg=spot["rot_deg"],
                  x=round(meta["x"] + spot["dx"], 2), z=round(meta["z"] + spot["dz"], 2))
        if was != (spot["dx"], spot["dz"], spot["rot_deg"]):
            moved += 1
        kept.append(it)
    if surplus and sid in SHARED_SPACE_BASELINES:
        # a shared room that had been filled with one kind of piece over and over: what its own plan asks for and
        # the room no longer has is stood again
        restored = 0
        for (kind, dx, dz, rot, col, lbl) in SHARED_SPACE_BASELINES[sid]["items"]:
            if any(str(k.get("label") or "") == lbl for k in kept):
                continue
            rec, _why = place_piece(meta, kept, kind, dx, dz, rot, col, lbl, placed_by="Team Consensus", door_frame=True)
            if rec:
                kept.append(rec)
                restored += 1
        tidy = world.setdefault("interior_tidy", {"moved": 0, "removed": 0})
        tidy["restored"] = int(tidy.get("restored") or 0) + restored
    rooms[sid] = kept
    world.setdefault("interior_frames", {})[sid] = {**(world.get("interior_frames", {}).get(sid) or {}),
                                                     "door": door, "w": meta["w"], "d": meta["d"], "rules": RULES_VERSION}
    return moved, removed


def _plan_spot(meta, across, deep, turned):
    """A place of a FIT_OUT_PLANS list -> (dx, dz, rot_deg) in the room, turned to where its door is."""
    room = room_of(meta)
    sideways = room["door"] in ("east", "west")
    reach_a = max(1.2, (room["hz"] if sideways else room["hx"]) - 0.9)
    reach_d = max(1.2, (room["hx"] if sideways else room["hz"]) - 0.9)
    return _from_door_frame(across * reach_a, deep * reach_d, turned, room["door"])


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
    """Return `{id, label, x, z, w, d, door, mode: 'private'|'shared', owner: str, use: the kind of room}` for any
    venue or agent suite."""
    sid = str(space_id or "office").strip()
    # where the building was last stood on its lot when the streets round it were sent out (`stream_chunk`)
    stood = (world.get("venue_placements") or {}).get(sid) or {}
    if sid in world_sim.CITY_VENUES:
        v = world_sim.CITY_VENUES[sid]
        owner = str(v.get("owner") or "")
        return {
            "id": sid,
            "label": v["label"],
            "x": float(stood.get("x", v["x"])),
            "z": float(stood.get("z", v["z"])),
            "w": float(v.get("w") or 16.0),
            "d": float(v.get("d") or 13.0),
            "door": str(stood.get("door") or v.get("door") or "south"),
            "mode": "private" if owner else "shared",
            "owner": owner,
            "use": room_use(sid, owner, v.get("zone")),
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
                "door": str(b.get("door") or "south"),
                "mode": "private" if owner else "shared",
                "owner": owner,
                "use": room_use(bid, owner, b.get("zone"), b.get("kind")),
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
                    "x": float(stood.get("x", hx)),
                    "z": float(stood.get("z", hz)),
                    "w": float(hm.get("width_m") or 15.0),
                    "d": float(hm.get("depth_m") or 12.5),
                    "door": str(stood.get("door") or "south"),
                    "mode": "private",
                    "owner": primary_owner,
                    "use": "home",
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
    interiors_map[sid] = _seed_room(meta, starter, owner_tag)
    return interiors_map[sid]


def _seed_room(meta, plan_items, placed_by):
    """A room furnished from a plan (a list of (kind, dx, dz, turned, colour, label) written with the door at the
    bottom), each piece stood by the rules; a piece with nowhere to stand is left out."""
    out = []
    for (kind, dx, dz, rot, col, lbl) in plan_items:
        rec, _why = place_piece(meta, out, kind, dx, dz, rot, col, lbl, placed_by=placed_by, door_frame=True)
        if rec:
            out.append(rec)
    return out


def _build_item_record(space_meta, kind, dx=0.0, dz=0.0, rot_deg=0.0, color="", label="", placed_by="System"):
    # (dx, dz) is where `fit_piece` stood it: nothing here moves it
    cat = INTERIOR_CATALOG.get(kind) or INTERIOR_CATALOG["sectional_sofa"]
    cdx, cdz = float(dx), float(dz)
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
            interiors[suite_id] = _seed_room(meta, bp["items"], vname)

    # 2. Seed rich high-detail personal homes for the 4 resident local agents if still empty
    for ag_name, home_id in world_sim.AGENT_OWNED_HOMES.items():
        if not interiors.get(home_id):
            meta = get_space_meta(world, home_id)
            bp = PERSONAL_AGENT_BLUEPRINTS.get(ag_name)
            if meta and bp:
                th = INTERIOR_THEMES[bp["theme"]]
                styles[home_id] = {**th, "owner": ag_name, "mode": "private", "statement": bp["statement"], "updated_by": ag_name, "updated": time.time()}
                interiors[home_id] = _seed_room(meta, bp["items"], ag_name)

    # 3. Seed high-detail shared community venues if still empty
    for sid, bp in SHARED_SPACE_BASELINES.items():
        if not interiors.get(sid):
            meta = get_space_meta(world, sid)
            if meta:
                th = INTERIOR_THEMES[bp["theme"]]
                styles[sid] = {**th, "owner": "", "mode": "shared", "statement": bp["statement"], "updated_by": "Team Consensus", "updated": time.time()}
                interiors[sid] = _seed_room(meta, bp["items"], "Team Consensus")

    # 4. Every piece stays inside its building, where the rules allow (set out above `RULES_VERSION`). A room is
    #    put right once for each set of rules, and again whenever its building's door or size changes; after that
    #    its pieces only follow the building to wherever it stands.
    frames = world.setdefault("interior_frames", {})
    tidy = world.setdefault("interior_tidy", {"moved": 0, "removed": 0})
    for sid, items in list(interiors.items()):
        meta = get_space_meta(world, sid)
        if not meta or not isinstance(items, list):
            continue
        room, frame = room_of(meta), frames.get(sid) or {}
        if (frame.get("rules"), frame.get("door"), frame.get("w"), frame.get("d")) != (RULES_VERSION, room["door"], meta["w"], meta["d"]):
            moved, removed = settle_room(world, sid, meta)
            if moved or removed:
                tidy.update(moved=int(tidy.get("moved") or 0) + moved, removed=int(tidy.get("removed") or 0) + removed, at=time.time())
            items = interiors.get(sid) or []
        for it in items:
            if isinstance(it, dict) and "dx" in it and "dz" in it:
                it["x"] = round(meta["x"] + float(it["dx"]), 2)
                it["z"] = round(meta["z"] + float(it["dz"]), 2)

    return {"interiors": interiors, "styles": styles, "proposals": proposals}


def customize_personal_space(world, space_id, actor_name, theme_id="", statement="", add_items=None, remove_ids=None, clear_first=False, is_owner_override=False, move_items=None):
    """Direct high-detail customization of an agent's OWN personal home/suite (rejected on shared or other agents' spaces).
    `add_items` are new pieces, `move_items` ([{"id", "dx", "dz", "rot_deg"}]) pieces of the room picked up and put
    down somewhere else; each is stood by the rules of its tag, and the answer gives the tag of every piece that
    was added, moved or refused."""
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
    added, refused = [], []
    for raw in (add_items or [])[:16]:
        if isinstance(raw, dict):
            k = str(raw.get("kind") or "sectional_sofa").strip().lower()
            if k not in INTERIOR_CATALOG:
                refused.append({"kind": k, "why": "not a piece of furniture", "kinds": sorted(PIECE_TAGS)})
                continue
            try:
                dx = float(raw["dx"]) if "dx" in raw and raw["dx"] is not None else (float(raw.get("x", meta["x"])) - meta["x"])
                dz = float(raw["dz"]) if "dz" in raw and raw["dz"] is not None else (float(raw.get("z", meta["z"])) - meta["z"])
                rot = float(raw.get("rot_deg") or 0.0)
            except (TypeError, ValueError):
                refused.append({"kind": k, "why": "its place is not a number", "tag": piece_tag(k)})
                continue
            rec, why = place_piece(meta, items, k, dx, dz, rot, color=str(raw.get("color") or ""),
                                   label=str(raw.get("label") or ""), placed_by=actor_name)
            if not rec:
                refused.append({"kind": k, "why": why, "tag": piece_tag(k)})
                continue
            items.append(rec)
            added.append(rec)
    moved = []
    for raw in (move_items or [])[:16]:
        if not isinstance(raw, dict):
            continue
        pid = str(raw.get("id") or "")
        was = next((it for it in items if it.get("id") == pid), None)
        try:
            dx = float(raw["dx"]) if raw.get("dx") is not None else float((was or {}).get("dx") or 0.0)
            dz = float(raw["dz"]) if raw.get("dz") is not None else float((was or {}).get("dz") or 0.0)
            rot = float(raw["rot_deg"]) if raw.get("rot_deg") is not None else None
        except (TypeError, ValueError):
            refused.append({"id": pid, "why": "its place is not a number"})
            continue
        piece, why = move_piece(meta, items, pid, dx, dz, rot)
        if not piece:
            refused.append({"id": pid, "kind": (was or {}).get("kind", ""), "why": why,
                            **({"tag": piece_tag(was.get("mesh_kind") or was.get("kind"))} if was else {})})
            continue
        moved.append(piece)
    world["interiors"][meta["id"]] = items
    return {
        "ok": True,
        "space": meta,
        "style": cur_style,
        "added": [with_tag(r) for r in added],
        "moved": [with_tag(r) for r in moved],
        "refused": refused,
        "rules": RULES_TEXT,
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


def _would_stand(world, meta, add_items, remove_ids=None, replace_layout=False):
    """Each piece of a proposal with its tag and where it would stand in the room as it is now (after what the
    proposal takes out) -> [{"kind", "tag", "here": {"fits", "dx", "dz", "rot_deg"} or {"fits": False, "why"}}]."""
    gone = {str(x) for x in (remove_ids or [])}
    standing = [] if replace_layout else [it for it in ((world.get("interiors") or {}).get(meta["id"]) or [])
                                          if isinstance(it, dict) and it.get("id") not in gone]
    out = []
    for it in (add_items or []):
        if not isinstance(it, dict) or str(it.get("kind") or "") not in INTERIOR_CATALOG:
            continue
        kind = INTERIOR_CATALOG[str(it["kind"])]["kind"]
        try:
            spot, why = fit_piece(meta, kind, float(it.get("dx") or 0.0), float(it.get("dz") or 0.0),
                                  float(it.get("rot_deg") or 0.0), others=standing)
        except (TypeError, ValueError):
            spot, why = None, "its place is not a number"
        if spot:
            cat = INTERIOR_CATALOG[kind]
            standing = standing + [{"kind": kind, "w": cat["w"], "d": cat["d"], "label": it.get("label") or cat["label"], **spot}]
        out.append({"kind": kind, "tag": piece_tag(kind),
                    "here": {"fits": True, **spot} if spot else {"fits": False, "why": why}})
    return out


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
    # The tag of each piece proposed, and where it would stand if the vote were won today (or why it would not).
    # A proposal that is only pieces, none of which has a place in the room by its tag, is not put to a vote.
    would = _would_stand(world, meta, clean_items, remove_ids, replace_layout)
    if clean_items and not any(p["here"]["fits"] for p in would) and not (theme_id and theme_id in INTERIOR_THEMES) and not remove_ids:
        return 409, {"error": f"Nothing proposed has a place in {meta['label']}: "
                              + "; ".join(f"{p['tag']['label']}: {p['here']['why']}" for p in would) + ".",
                     "pieces": would, "rules": RULES_TEXT}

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
    return {"ok": True, "proposal": prop, "pieces": would, "rules": RULES_TEXT}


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
    frames = world.setdefault("interior_frames", {})
    todo = []
    for b in (world.get("buildings") or []):
        bid = str(b.get("id") or "")
        if not bid or b.get("owner") or (frames.get(bid) or {}).get("fit_out_done"):
            continue
        have = rooms.get(bid) or []
        if len(have) < world_sim.FIT_OUT_PIECES and all(it.get("fit_out") for it in have):
            todo.append((len(have), bid, b))
    todo.sort(key=lambda t: (-t[0], t[1]))                      # finish the room nearest done before starting another
    for _count, bid, b in todo:
        meta = get_space_meta(world, bid)
        if not meta:
            continue
        have = rooms.setdefault(bid, [])
        plan = FIT_OUT_PLANS[fit_out_plan(b)]
        # the next piece of the plan that has somewhere to stand; one that has not is passed over
        for k in range(max([int(it.get("plan_i", i)) for i, it in enumerate(have)] + [-1]) + 1, min(len(plan), world_sim.FIT_OUT_PIECES)):
            kind, across, deep, turned = plan[k]
            dx, dz, rot = _plan_spot(meta, across, deep, turned)
            piece, _why = place_piece(meta, have, kind, dx, dz, rot, placed_by=builder_name)
            if not piece:
                continue
            piece.update(fit_out=True, plan_i=k)
            have.append(piece)
            return {**piece, "space_id": bid, "space_label": str(b.get("label") or "the building")}
        frames[bid] = {**(frames.get(bid) or {}), "fit_out_done": True}     # the plan is used up: this room is done
    return None


def autonomous_interior_step(world, idle_names, seed):
    """During downtime an agent votes on an open proposal for a shared room, or proposes one piece for a shared
    room. Either way it picks the piece up first and reads its tag: it votes for a proposal only when what is
    proposed has a place in the room by its tag, and it proposes only a piece that suits the room, that the room has
    none of, and that has a place there."""
    ensure_interiors_state(world)
    open_props = [p for p in (world.get("interior_proposals") or []) if p.get("status") == "open"]
    all_voters = list(idle_names or []) + [v.get("name") for v in (world.get("visitors") or []) if v.get("name")]
    if not all_voters:
        return None

    # 1. An open proposal: an agent that has not voted yet reads the tags of what is proposed and votes.
    if open_props:
        prop = open_props[0]
        already = {x.lower() for x in (prop.get("votes_for") or []) + (prop.get("votes_against") or [])}
        eligible = [nm for nm in all_voters if nm.lower() not in already]
        if eligible:
            voter = eligible[seed % len(eligible)]
            is_vis = voter not in ("Atlas", "Nova", "Koda", "Vega")
            meta = get_space_meta(world, prop["space_id"])
            would = _would_stand(world, meta, prop.get("add_items"), prop.get("remove_ids"), prop.get("replace_layout")) if meta else []
            no_place = [p for p in would if not p["here"]["fits"]]
            approve = bool(meta) and not no_place
            if approve:
                first = would[0]["tag"] if would else None
                note = (f"Voted FOR '{prop['title']}': by its tag, '{first['label']}' has a place in {prop['space_label']}."
                        if first else f"Voted FOR '{prop['title']}': a new finish for {prop['space_label']}.")
            else:
                why = f"{no_place[0]['tag']['label']}: {no_place[0]['here']['why']}" if no_place else "there is no such room"
                note = f"Voted AGAINST '{prop['title']}'. {why}."
            res = vote_shared_design(world, prop["id"], voter=voter, vote="for" if approve else "against", note=note, is_visitor=is_vis)
            if isinstance(res, dict) and res.get("ok"):
                return f"🗳️ {voter} voted {'FOR' if approve else 'AGAINST'} '{prop['title']}'" + (" → RATIFIED!" if res.get("ratified") else "")

    # 2. Now and then, one piece for a shared room: a kind whose tag says it suits the room and that the room has
    #    none of, where the tag gives it a place. A room that has one of everything that suits it is left alone.
    actor = all_voters[seed % len(all_voters)]
    if seed % 2 == 0:
        rooms = list(SHARED_SPACE_BASELINES)
        sid = rooms[seed % len(rooms)]
        meta = get_space_meta(world, sid)
        if meta and not any(p.get("space_id") == sid and p.get("status") == "open" for p in (world.get("interior_proposals") or [])):
            room = room_of(meta)
            standing = [it for it in ((world.get("interiors") or {}).get(sid) or []) if isinstance(it, dict)]
            have = {_kind_of(it) for it in standing}
            kinds = [k for k, t in PIECE_TAGS.items() if room["use"] in t["suits"] and k not in have]
            for n in range(len(kinds)):
                kind = kinds[(seed // 2 + n) % len(kinds)]
                # asked for in one quarter of the room; its tag puts it at the nearest place that is right for it
                ask_x = (0.5 if (seed // 4) % 2 else -0.5) * room["hx"]
                ask_z = (0.5 if (seed // 8) % 2 else -0.5) * room["hz"]
                spot, _why = fit_piece(meta, kind, ask_x, ask_z, 0.0, others=standing)
                if not spot:
                    continue
                tag = piece_tag(kind)
                is_vis = actor not in ("Atlas", "Nova", "Koda", "Vega")
                res = propose_shared_design(
                    world, sid, proposer=actor, title=f"Add: {tag['label']}, in {meta['label']}"[:72],
                    rationale=f"{tag['what']} {meta['label']} has none.",
                    add_items=[{"kind": kind, "dx": spot["dx"], "dz": spot["dz"], "rot_deg": spot["rot_deg"]}], is_visitor=is_vis)
                if isinstance(res, dict) and res.get("ok"):
                    return f"🗳️ {actor} proposed '{tag['label']}' for {meta['label']}"
                break
    return None

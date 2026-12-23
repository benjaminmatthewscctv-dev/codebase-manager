"""The item library: one short entry for every kind of object in the town.

An object in the town carries no description of its own. It carries its kind (`kerb_bench`, `sectional_sofa`,
`fire_hydrant`), and that kind is a key into this library. What the object is, where it goes and the rules it is
stood by are written once, here, however many of the kind the town holds.

Who reads it:
 * The 3D world. It is sent the library once (`for_viewer`) and shows an entry as a tag when someone presses the
   (i) button on an object they have walked right up to. Nothing is shown before that.
 * An agent that connects to the town. `GET /api/world-hub/items` is the index (`index`): a kind, its name and its
   group on each row. `?kind=` gives one entry (`entry`), `?q=` finds one from a word or two (`find`), and `?x=&z=`
   or `?space_id=` lists the kinds standing near a place (`tags_near`), to be looked up one by one.
 * The office's own agents. A turn may name a thing near the agent in `look_up`; the entry is one line of that
   agent's next turn (`line`).

The four groups:
 * furniture  the pieces of a room. Written in `cbm/interiors.py` (PIECE_TAGS), which also holds their rules; this
              library reads them from there, so the two cannot differ.
 * street     what stands on a pavement, a lot, a park or in a road: the dressing of a street (`cbm/dressing.py`)
              and the street objects read from the map (`cbm/earth_stream.py`, STREET_OBJECTS).
 * roof       the plant on a flat roof (`cbm/dressing.py`).
 * built      what the town's builders put up (`cbm/world_sim.py`, ASSET_CATALOG).
"""
import math
import re

from . import dressing, interiors, world_sim

LIBRARY_VERSION = 1
GROUPS = {
    "furniture": "Furniture: the pieces of a room",
    "street": "Street furniture: on a pavement, a lot, a park or in a road",
    "roof": "Roof plant: on a flat roof",
    "built": "Built: put up by the town's builders",
}
NEAR_REACH_M = 6.0          # how far `tags_near` looks when it is not told
NEAR_REACH_MOST_M = 60.0
NEAR_MOST = 24

# kind -> (group, name, emoji, how tall it stands in metres, what it is, where it goes).
# Everything out of doors. Furniture is read from `interiors` (see `_rows`).
OUTDOORS = {
    # ---- the dressing of a street
    "street_sign": ("street", "Street-name sign", "🪧", 2.9,
                    "A post with the names of the streets that meet here.",
                    "At a street corner, on the pavement by the kerb."),
    "litter_bin": ("street", "Litter bin", "🗑️", 1.0,
                   "A bin for rubbish carried by people on foot.",
                   "On the pavement by the kerb, every block or so, and by benches."),
    "mailbox_post": ("street", "Letter box on a post", "📬", 1.2,
                     "A house's own letter box. The post is delivered into it.",
                     "At the front of a house lot, by the pavement."),
    "bike_rack": ("street", "Bicycle rack", "🚲", 0.9,
                  "A steel rail that bicycles are locked to.",
                  "On the pavement outside shops and offices, clear of doors."),
    "tree_tub": ("street", "Young tree in a tub", "🌳", 2.6,
                 "A small tree in a planter. It shades the pavement and softens the street.",
                 "Along the kerb, spaced out, never in front of a door."),
    "kerb_bench": ("street", "Pavement bench", "🪑", 0.9,
                   "A bench for people to sit and rest on.",
                   "On the pavement, its back to the road or to a wall, facing where people walk."),
    "planter": ("street", "Planter", "🪴", 0.8,
                "A long box of flowers and shrubs.",
                "On the pavement outside shops, between the kerb and where people walk."),
    "cafe_set": ("street", "Café table and chairs", "☕", 1.0,
                 "A small table with chairs, sometimes under a parasol, for eating and drinking outside.",
                 "Behind the pavement, in front of a café, a restaurant or a shop."),
    "parking_meter": ("street", "Parking meter", "🅿️", 1.3,
                      "A post where a driver pays to park in the bay beside it.",
                      "At the kerb of a shopping street, one for each parking bay."),
    "park_bench": ("street", "Park bench", "🪑", 0.9,
                   "A bench for sitting in a park.",
                   "In a park, beside a path or facing open grass."),
    "picnic_table": ("street", "Picnic table", "🧺", 0.8,
                     "A table with a bench fixed to each side, for eating outdoors.",
                     "On the grass of a park, away from its edges."),
    "bollard": ("street", "Bollard", "🚧", 0.9,
                "A short post that keeps cars off the pavement.",
                "At a street corner, in a row along the kerb."),
    "news_box": ("street", "Newspaper box", "📰", 1.1,
                 "A coin box that holds newspapers.",
                 "On the pavement of a shopping street, by the kerb."),
    "sandwich_board": ("street", "Sandwich board", "📋", 1.0,
                       "A folding sign that says what a shop is offering today.",
                       "Behind the pavement, by the door of the shop it belongs to."),
    "wheelie_bins": ("street", "Wheelie bins", "♻️", 1.1,
                     "A house's bins for rubbish and recycling.",
                     "At the front of a house lot, where the lorry can reach them."),
    "park_bin": ("street", "Park bin", "🗑️", 1.0,
                 "A litter bin for a park.",
                 "In a park, near its benches and tables."),
    "drain": ("street", "Road drain", "🕳️", 0.05,
              "A grating that takes rain off the road. It lies flat and is driven over.",
              "In the road by the kerb."),
    "manhole": ("street", "Manhole cover", "⚙️", 0.05,
                "A round cover over a way down to the pipes under the road. It lies flat and is driven over.",
                "In the road, along its middle."),
    # ---- on a flat roof
    "roof_ac": ("roof", "Air-conditioning unit", "❄️", 1.2,
                "A box with a fan that cools the building under it.",
                "On a flat roof, away from its middle."),
    "roof_hatch": ("roof", "Roof hatch", "🚪", 1.0,
                   "A small housing with a door, where the stairs come up onto the roof.",
                   "On a flat roof, near one edge."),
    "roof_vent": ("roof", "Roof vent", "💨", 0.9,
                  "A cowl that lets stale air out of the building.",
                  "On a flat roof, near the plant it serves."),
    "roof_dish": ("roof", "Satellite dish", "📡", 1.4,
                  "A dish that receives television or data from a satellite.",
                  "On a flat roof with a clear view of the sky."),
    "roof_solar": ("roof", "Solar panels", "🔆", 0.9,
                   "A row of panels that makes electricity from sunlight.",
                   "On a flat roof, tilted to the sun, clear of other plant."),
    # ---- street objects read from the map
    "traffic_signal": ("street", "Traffic signal", "🚦", 5.2,
                       "Lights that tell drivers and people on foot when to go and when to stop.",
                       "At a junction, one facing each road that enters it."),
    "stop_sign": ("street", "Stop sign", "🛑", 2.6,
                  "A red sign. A driver stops at it and gives way before going on.",
                  "At the kerb where a smaller road meets a larger one."),
    "bus_shelter": ("street", "Bus shelter", "🚏", 2.6,
                    "A glass shelter with a seat where people wait for the bus. Buses stop beside it.",
                    "On the pavement of a bus route, by the kerb."),
    "streetlight": ("street", "Street light", "💡", 7.0,
                    "A lamp on a tall post. It lights the road from dusk to dawn.",
                    "Along the kerb, every few dozen metres."),
    "fire_hydrant": ("street", "Fire hydrant", "🚒", 0.9,
                     "A valve on the water main that a fire crew connects its hoses to.",
                     "On the pavement by the kerb, never in the road, kept clear of parked cars."),
    "bench": ("street", "Bench", "🪑", 0.9,
              "A bench marked on the map, for sitting.",
              "On a pavement or in a park, where the map puts it."),
    "mailbox": ("street", "Post box", "📮", 1.2,
                "A box that letters are posted into and collected from.",
                "On the pavement, where the map puts it."),
    "bin": ("street", "Litter bin", "🗑️", 1.0,
            "A litter bin marked on the map.",
            "On a pavement or in a park, where the map puts it."),
    "power_pole": ("street", "Power pole", "🔌", 9.4,
                   "A wooden pole that carries power lines and a transformer along the street.",
                   "At the side of a road, in a line with the next pole."),
    "tree": ("street", "Tree", "🌳", 6.0,
             "A tree marked on the map.",
             "Where the map puts it: on a pavement, in a garden or in a park."),
    # ---- put up by the builders
    "neon_arch": ("built", "Neon archway", "🌈", 7.0,
                  "A glowing arch that marks the way into a district. A landmark.",
                  "Over a path or at the edge of a plaza, never across a road."),
    "holo_billboard": ("built", "Holo-media tower", "📺", 9.0,
                       "A tall screen that shows the town's news and adverts.",
                       "Beside a busy street or on a plaza, where it is seen from far off."),
    "food_truck": ("built", "Food truck", "🌮", 2.8,
                   "A parked truck that sells street food from a hatch in its side.",
                   "On a plaza or a wide pavement, its hatch to the people."),
    "charging_station": ("built", "Car charging bay", "⚡", 2.4,
                         "Chargers for electric cars.",
                         "Beside a road or in a car park, with room for a car to pull in."),
    "street_stage": ("built", "Street stage", "🎸", 3.4,
                     "A small stage for live music.",
                     "On a plaza or in a park, facing open ground for the crowd."),
    "palm_grove": ("built", "Palm grove", "🌴", 8.0,
                   "A clump of lit palm trees.",
                   "On open ground, in a park or along the shore."),
    "yacht": ("built", "Yacht", "🛥️", 5.0,
              "A large motor yacht.",
              "On the water, at the marina."),
    "helipad": ("built", "Helipad", "🚁", 0.4,
                "A marked pad where a helicopter lands.",
                "On open ground or a flat roof, clear all round."),
    "basketball_court": ("built", "Basketball court", "🏀", 3.2,
                         "A half court with a hoop, for a street game.",
                         "On open ground in a park or by the beach."),
    "sculpture": ("built", "Kinetic sculpture", "🗿", 4.5,
                  "A moving sculpture. Public art.",
                  "On a plaza or in a park, where people can walk round it."),
    "osm_building": ("built", "Building on its mapped lot", "🏢", 12.0,
                     "A building put up on the outline the map gives for its lot.",
                     "On its own lot, back from the road."),
    "crosswalk_signal": ("built", "Crossing signal", "🚦", 4.0,
                         "A signal that tells people on foot when to cross.",
                         "At a crossing, on the pavement at each end of it."),
    "utility_pole": ("built", "Utility pole", "🔌", 9.0,
                     "A pole that carries power lines and a transformer.",
                     "At the side of a road."),
    "mailbox_usps": ("built", "Collection box", "📫", 1.3,
                     "A blue box that letters are posted into.",
                     "On the pavement near a corner."),
    "street_bench": ("built", "Slatted bench", "🪑", 0.9,
                     "A bench for sitting.",
                     "On a pavement or in a park."),
    "park_gazebo": ("built", "Park pavilion", "⛲", 4.2,
                    "A timber shelter, open at the sides, to sit under.",
                    "In a park, on open grass."),
    "solar_streetlight": ("built", "Solar street light", "💡", 7.5,
                          "A street light that runs from its own solar panel.",
                          "Along a kerb or a path."),
    "highway_gantry": ("built", "Sign gantry", "🛣️", 7.5,
                       "A frame that holds direction signs over a wide road.",
                       "Across a main road, its legs on the verges."),
}
# other names a kind goes by -> the kind
ALIASES = {
    "hydrant": "fire_hydrant", "street_lamp": "streetlight", "lamp_post": "streetlight", "street_light": "streetlight",
    "traffic_light": "traffic_signal", "traffic_lights": "traffic_signal", "bus_stop": "bus_shelter",
    "post_box": "mailbox", "waste_basket": "bin", "trash_can": "litter_bin", "bicycle_rack": "bike_rack",
    "manhole_cover": "manhole", "parasol_table": "cafe_set",
}

_built = {}


def _rows():
    """kind -> {"kind", "group", "name", "emoji", "tall_m", "what", "where"}, made once."""
    if _built:
        return _built
    for kind, tag in interiors.PIECE_TAGS.items():
        cat = interiors.INTERIOR_CATALOG.get(kind)
        if not cat:
            continue
        _built[kind] = {"kind": kind, "group": "furniture", "name": cat.get("label") or kind,
                        "emoji": cat.get("emoji") or "🪑", "tall_m": float(cat.get("h") or 1.0),
                        "what": tag["what"], "where": tag["where"]}
    for kind, (group, name, emoji, tall, what, where) in OUTDOORS.items():
        _built[kind] = {"kind": kind, "group": group, "name": name, "emoji": emoji, "tall_m": float(tall),
                        "what": what, "where": where}
    return _built


def _slug(text):
    return re.sub(r"[^a-z0-9]+", "_", str(text or "").strip().lower()).strip("_")


def kind_of(name):
    """The library's kind for a name an object goes by, or "" -> str. A quick pick of the furnishing strip
    ("sofa") is the piece it stands for; an alias ("hydrant") is its kind."""
    key = _slug(name)
    if not key:
        return ""
    rows = _rows()
    if key in rows:
        return key
    if key in ALIASES:
        return ALIASES[key]
    cat = interiors.INTERIOR_CATALOG.get(key)
    if cat and cat.get("kind") in rows:
        return cat["kind"]
    return ""


def kinds():
    return sorted(_rows())


def entry(kind):
    """One entry of the library in full, or None -> {"kind", "name", "emoji", "group", "what", "where", "rules",
    "size_m"?}. A piece of furniture also has the rules it is stood by and its size."""
    k = kind_of(kind)
    if not k:
        return None
    row = _rows()[k]
    out = {"kind": k, "name": row["name"], "emoji": row["emoji"], "group": row["group"],
           "what": row["what"], "where": row["where"], "rules": []}
    if row["group"] == "furniture":
        cat = interiors.INTERIOR_CATALOG.get(k) or {}
        out["rules"] = interiors.tag_rules(k)
        out["size_m"] = [cat.get("w") or 0, cat.get("d") or 0, cat.get("h") or 0]
    elif k in dressing.KINDS:
        rule = dressing.KINDS[k]
        out["size_m"] = [rule["wide"], rule["deep"], row["tall_m"]]
        out["rules"] = _dressing_rules(k)
    return out


def _dressing_rules(kind):
    """The rules a thing of the street's dressing is placed by, in words -> [str] (from `dressing.KINDS`)."""
    rule = dressing.KINDS[kind]
    where = rule["where"]
    out = []
    if where == "road":
        out.append("Lies flat in its own road, not where another road crosses it. It is no obstacle.")
    elif where == "roof":
        out.append("Stands on a flat roof, all of it inside the roof's outline and away from its middle.")
    else:
        out.append("Never stands on a carriageway, inside a building or in water.")
        if where == "kerb":
            out.append("Stands on the pavement of a street that has one, about %.1f m in from the kerb."
                       % float(rule.get("edge") or 0.5))
        elif where == "front":
            out.append("Stands behind the pavement, before the front of a building that is not a house.")
        elif where == "lot":
            out.append("Stands at the front of a house lot.")
        elif where == "park":
            out.append("Stands inside a park.")
    if rule.get("apart"):
        out.append("No two stand closer than %g m." % float(rule["apart"]))
    return out


def find(text):
    """The entry a word or two names -> (entry or None, [kinds it might have meant]). Tried in turn: the kind
    itself or another name for it; a name in the library that holds every word; any one word."""
    k = kind_of(text)
    if k:
        return entry(k), []
    words = [w for w in _slug(text).split("_") if len(w) > 1]
    if not words:
        return None, []
    rows = _rows()
    every, some = [], []
    for kind in sorted(rows):
        hay = kind + "_" + _slug(rows[kind]["name"])
        hits = sum(1 for w in words if w in hay)
        if hits == len(words):
            every.append(kind)
        elif hits:
            some.append(kind)
    if len(every) == 1 or (not every and len(some) == 1):
        return entry((every or some)[0]), []
    return None, (every or some)[:8]


def index():
    """The whole library on one page: a row for each kind, [kind, name, group] -> dict. An agent reads this to
    see what there is, then asks for the entries it wants."""
    rows = _rows()
    return {"v": LIBRARY_VERSION, "count": len(rows), "groups": dict(GROUPS),
            "items": [[k, rows[k]["name"], rows[k]["group"]] for k in sorted(rows)],
            "how": "An object carries only its kind. Ask for an entry by kind: ?kind=<kind>. "
                   "Ask what stands near a place: ?x=<metres east>&z=<metres south>&reach=<metres>, "
                   "or in a room: ?space_id=<room>."}


def line(kind):
    """An entry on one line, as it is put before an agent -> str ("" for a kind the library does not hold)."""
    e = entry(kind)
    if not e:
        return ""
    return f"{e['name']} ({e['kind']}): {e['what']} Where it goes: {e['where']}"


def for_viewer():
    """The library as the 3D world keeps it -> {"v", "items": {kind: [name, emoji, tall_m, what, where, group,
    [rules]]}, "alias": {name: kind}}. A piece of furniture has no rules here: the catalogue of the room
    (`interiors.INTERIOR_CATALOG`, each kind's `tag`) already carries them to the page."""
    rows = _rows()
    items = {}
    for k in sorted(rows):
        r = rows[k]
        rules = _dressing_rules(k) if k in dressing.KINDS else []
        items[k] = [r["name"], r["emoji"], r["tall_m"], r["what"], r["where"], r["group"], rules]
    alias = dict(ALIASES)
    for name, cat in interiors.INTERIOR_CATALOG.items():
        if cat.get("kind") != name and cat.get("kind") in rows:
            alias[name] = cat["kind"]
    return {"v": LIBRARY_VERSION, "items": items, "alias": alias}


def _num(value):
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def tags_near(world, x=None, z=None, reach_m=NEAR_REACH_M, space_id="", chunk=None, most=NEAR_MOST):
    """What stands near a place, each thing as its tag and no more -> {"outdoors": [[kind, x, z, metres away]],
    "room": [[kind, piece id]], "names": {kind: name}}. Nearest first, `most` at the most.
     * out of doors (x, z given): what the builders put up, and, when the cell of the map the place is in is
       handed over (`chunk`), its street objects and the dressing of its streets;
     * in a room (`space_id`): its furniture.
    A kind the library does not hold is left out."""
    w = world if isinstance(world, dict) else {}
    reach = max(0.5, min(NEAR_REACH_MOST_M, _num(reach_m) or NEAR_REACH_M))
    most = max(1, min(60, int(most or NEAR_MOST)))
    names, outdoors, room = {}, [], []
    px, pz = _num(x), _num(z)

    def seen(kind):
        k = kind_of(kind)
        if k:
            names[k] = _rows()[k]["name"]
        return k

    if px is not None and pz is not None:
        found = []

        def take(kind, ox, oz):
            ox, oz = _num(ox), _num(oz)
            if ox is None or oz is None:
                return
            far = math.hypot(ox - px, oz - pz)
            if far <= reach:
                found.append((far, kind, ox, oz))

        for p in (w.get("city_props") or []):
            if isinstance(p, dict) and p.get("kind") != "osm_building":
                take(p.get("kind"), p.get("x"), p.get("z"))
        c = chunk if isinstance(chunk, dict) else {}
        for o in (c.get("world_objects") or []):
            if isinstance(o, dict):
                take(o.get("kind"), o.get("x"), o.get("z"))
        dress = c.get("dressing") if isinstance(c.get("dressing"), dict) else {}
        dkinds = [str(k) for k in (dress.get("kinds") or [])]
        for it in (dress.get("at") or []):
            if isinstance(it, (list, tuple)) and len(it) >= 3:
                idx = it[0] if isinstance(it[0], int) else -1
                if 0 <= idx < len(dkinds):
                    take(dkinds[idx], it[1], it[2])
        for far, kind, ox, oz in sorted(found, key=lambda r: (r[0], str(r[1]))):
            k = seen(kind)
            if k:
                outdoors.append([k, round(ox, 1) + 0.0, round(oz, 1) + 0.0, round(far, 1)])
            if len(outdoors) >= most:
                break
    sid = str(space_id or "").strip()
    if sid:
        for it in ((w.get("interiors") or {}).get(sid) or []):
            if not isinstance(it, dict):
                continue
            k = seen(it.get("mesh_kind") or it.get("kind"))
            if k:
                room.append([k, str(it.get("id") or "")])
            if len(room) >= most:
                break
    return {"outdoors": outdoors, "room": room, "names": names}


def kinds_near(world, x=None, z=None, space_id="", reach_m=40.0, most=6):
    """The kinds an agent standing at a place could ask about, each once -> [kind]: the furniture of the room it
    is in, or, out of doors, what the builders put up within `reach_m`."""
    got = tags_near(world, x=None if space_id else x, z=None if space_id else z, reach_m=reach_m,
                    space_id=space_id, most=60)
    out = []
    for row in got["room"] + got["outdoors"]:
        if row[0] not in out:
            out.append(row[0])
    return out[:max(1, int(most or 6))]

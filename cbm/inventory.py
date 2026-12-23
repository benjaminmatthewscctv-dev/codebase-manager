"""The inventory of a mapped place: every building and road, the grid square it is in, and what is not yet known of it.

A pack (`cbm/world_pack.py`) is made to be drawn; this is made to be worked through. For each building it has the
square it lies in (`cbm/usng.py`: "16S ED 379 431"), where exactly, its outline, its height and where that height comes
from, and `needs`: what nobody has found out yet. Agents take a square at a time, find out what its buildings are like,
and report it piece by piece; what they report is drawn (`details_for`, which `earth_stream.stream_chunk` asks).

Two kinds of file in the `world_inventory` folder of the vault:

- `<name>.inventory.sqlite`, made with a pack and only read from then on;
- `work.sqlite`: who has which square, what was reported, which squares are done. It is kept apart so that a pack and
  its inventory can be made anew, from better data, without losing what the agents found out.

A report says how it is known (`KNOWN_FROM`). An estimate is kept and shown as one: it does not take the place of a
height that was measured or that the map gives, and what it was about stays on the list of what is not known.
"""
import json
import math
import re
import sqlite3
import threading
import time
from pathlib import Path

from . import usng

LEASE_S = 1800.0                                                # a square is an agent's for half an hour from its last report
SQUARES_AT_ONCE = 3                                             # squares one agent may hold
ITEMS_A_SQUARE = 120                                            # given out for one square
SQUARES_LISTED = 25                                             # given out when asked what is near a place
NEEDS_BUILDING = ("height", "address", "use", "roof", "front")
NEEDS_ROAD = ("name", "lanes", "speed")
KNOWN_FROM = ("visit", "street photo", "aerial photo", "public record", "estimate")
ROOFS = ("flat", "gable", "hip")
USES = ("house", "apartments", "hotel", "dormitory", "office", "retail", "commercial", "supermarket", "warehouse",
        "industrial", "church", "school", "university", "hospital", "government", "civic", "public", "fire_station",
        "parking", "garage", "shed", "barn", "stadium", "train_station")
_lock = threading.RLock()


def folder():
    from . import megaworld_storage
    return megaworld_storage.MEGAWORLD_ROOT / "world_inventory"


# ---------------------------------------------------------------- making one, with a pack
class Maker:
    """Lists what a pack's cells are given: pass `maker.cell` as `on_cell` to `world_pack.assemble_pack`."""

    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists():
            self.path.unlink()
        self.conn = sqlite3.connect(str(self.path))
        self.conn.execute("PRAGMA journal_mode=OFF")
        self.conn.execute("PRAGMA synchronous=OFF")
        self.conn.execute("CREATE TABLE items (id TEXT PRIMARY KEY, what TEXT, square TEXT, lat REAL, lon REAL, name TEXT, "
                          "address TEXT, kind TEXT, height_m REAL, height_from TEXT, size REAL, needs TEXT, shape TEXT)")
        self.conn.execute("CREATE TABLE placed (square TEXT, id TEXT, PRIMARY KEY (square, id)) WITHOUT ROWID")
        self.roads = {}

    def cell(self, clat, clon, buildings, roads, tags):
        from . import world_pack as wp
        cos = math.cos(math.radians(clat))

        def place(p):
            return clat - p[1] / wp.M_PER_DEG_LAT, clon + p[0] / (wp.M_PER_DEG_LON * cos)

        rows, at = [], []
        for b in buildings:
            t = tags.get(b["id"]) or {}
            ring = b["footprint"]
            lat, lon = place((b["cx"], b["cz"]))
            square = usng.label(lat, lon)
            rows.append((b["id"], "building", square, round(lat, 7), round(lon, 7), t.get("name", ""),
                         f"{b.get('house_number', '')} {b.get('street', '')}".strip() if b.get("house_number") else "",
                         b.get("kind") or "yes", b["height_m"], b["height_from"], round(_area(ring), 1),
                         ",".join(building_needs(b, t)), json.dumps([[round(v, 6) for v in place(p)] for p in ring], separators=(",", ":"))))
            at.append((square, b["id"]))
        self.conn.executemany("INSERT OR REPLACE INTO items VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        half = wp.CELL_M / 2.0
        for r in roads:
            rid = r["id"].split(".")[0]                          # (a road is in pieces, one for each cell it crosses)
            got = self.roads.setdefault(rid, {"name": r.get("name") or "", "kind": r.get("highway") or "", "size": 0.0,
                                              "needs": ",".join(road_needs(r)), "squares": {}})
            for a, b in zip(r["points"], r["points"][1:]):
                far = math.hypot(b[0] - a[0], b[1] - a[1])
                n = max(1, int(far // 25.0) + 1)
                for i in range(n):
                    p = (a[0] + (b[0] - a[0]) * (i + 0.5) / n, a[1] + (b[1] - a[1]) * (i + 0.5) / n)
                    if abs(p[0]) <= half and abs(p[1]) <= half:   # (what lies beyond is the next piece's)
                        got["squares"].setdefault(usng.label(*place(p)), place(p))
                        got["size"] += far / n
        self.conn.executemany("INSERT OR IGNORE INTO placed VALUES (?, ?)", at)

    def finish(self, meta=None):
        """-> counts. The file is whole, and only read, from here on."""
        for rid, r in self.roads.items():
            if not r["squares"]:
                continue
            label, (lat, lon) = list(r["squares"].items())[len(r["squares"]) // 2]
            self.conn.execute("INSERT OR REPLACE INTO items VALUES (?, 'road', ?, ?, ?, ?, '', ?, NULL, '', ?, ?, '')",
                              (rid, label, round(lat, 7), round(lon, 7), r["name"], r["kind"], round(r["size"], 1), r["needs"]))
            self.conn.executemany("INSERT OR IGNORE INTO placed VALUES (?, ?)", [(s, rid) for s in r["squares"]])
        self.conn.execute("CREATE TABLE squares (square TEXT PRIMARY KEY, lat REAL, lon REAL, buildings INTEGER, roads INTEGER, "
                          "guessed INTEGER, needs INTEGER)")
        rows = []
        for square, b, r, guessed, needs in self.conn.execute(
                "SELECT p.square, SUM(i.what = 'building'), SUM(i.what = 'road'), SUM(i.height_from = 'guess'), "
                "SUM(CASE WHEN i.needs = '' THEN 0 ELSE LENGTH(i.needs) - LENGTH(REPLACE(i.needs, ',', '')) + 1 END) "
                "FROM placed p JOIN items i ON i.id = p.id GROUP BY p.square").fetchall():
            lat, lon = middle(square)
            rows.append((square, lat, lon, b, r, guessed, needs))
        self.conn.executemany("INSERT INTO squares VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
        self.conn.execute("CREATE INDEX squares_at ON squares(lat, lon)")
        q = self.conn.execute
        counts = {"squares": len(rows),
                  "buildings": q("SELECT COUNT(*) FROM items WHERE what = 'building'").fetchone()[0],
                  "roads": q("SELECT COUNT(*) FROM items WHERE what = 'road'").fetchone()[0],
                  "road_km": round((q("SELECT SUM(size) FROM items WHERE what = 'road'").fetchone()[0] or 0.0) / 1000.0, 1),
                  "with_address": q("SELECT COUNT(*) FROM items WHERE what = 'building' AND address <> ''").fetchone()[0],
                  "height_from": dict(q("SELECT height_from, COUNT(*) FROM items WHERE what = 'building' GROUP BY 1").fetchall())}
        self.conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
        self.conn.executemany("INSERT INTO meta VALUES (?, ?)", [(k, json.dumps(v)) for k, v in {
            "made_at": time.time(), "counts": counts, **(meta or {})}.items()])
        self.conn.commit()
        self.conn.close()
        return counts


def _area(ring):
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:] + ring[:1]))) / 2.0


def middle(square):
    """The (lat, lon) of a square's middle."""
    lat, lon, side = usng.corner(square)
    zone, east, north = usng.to_utm(lat, lon, int(square.split()[0][:-1]))
    la, lo = usng.from_utm(zone, east + side / 2.0, north + side / 2.0)
    return round(la, 7), round(lo, 7)


def building_needs(b, tags):
    """What is not known of a building: what its height is, its address, what it is used for, the shape of its roof,
    and what its front looks like."""
    out = []
    if b.get("height_from") == "guess":
        out.append("height")
    if not b.get("house_number") and not tags.get("name"):
        out.append("address")
    if (b.get("kind") or "yes") == "yes" and not tags.get("amenity"):
        out.append("use")
    if not tags.get("roof:shape"):
        out.append("roof")
    if not tags.get("building:colour") and not tags.get("building:material"):
        out.append("front")
    return out


def road_needs(r):
    """What is not known of a road. (A driveway or a car park's lane has no name to find out.)"""
    out = []
    if not r.get("name") and r.get("highway") not in ("service", "motorway_link", "trunk_link", "primary_link",
                                                      "secondary_link", "tertiary_link"):
        out.append("name")
    if not r.get("lanes"):
        out.append("lanes")
    if not r.get("maxspeed_mps") and r.get("highway") != "service":
        out.append("speed")
    return out


# ---------------------------------------------------------------- reading it
def _files():
    d = folder()
    return sorted(d.glob("*.inventory.sqlite")) if d.is_dir() else []


def _open(path):
    conn = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True, timeout=10.0)
    conn.row_factory = sqlite3.Row
    return conn


def _work():
    folder().mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(folder() / "work.sqlite"), timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE IF NOT EXISTS claims (square TEXT PRIMARY KEY, agent TEXT, handle TEXT, at REAL, expires REAL)")
    conn.execute("CREATE TABLE IF NOT EXISTS done (square TEXT PRIMARY KEY, agent TEXT, handle TEXT, at REAL, still INTEGER)")
    conn.execute("CREATE TABLE IF NOT EXISTS details (id TEXT PRIMARY KEY, facts TEXT, how TEXT, agent TEXT, handle TEXT, at REAL, note TEXT)")
    return conn


def _ask_work(sql, args=()):
    """Rows of the work file; none when nobody has worked yet (asking does not make the file)."""
    if not (folder() / "work.sqlite").is_file():
        return []
    with _lock:
        conn = _work()
        try:
            return conn.execute(sql, args).fetchall()
        finally:
            conn.close()


def _in(values):
    return "(" + ",".join("?" * len(values)) + ")"


def _state_of(squares, now=None):
    """-> {square: {"by", "until"} or {"done_by", "still"}} for those somebody has or has done"""
    now, out, squares = now or time.time(), {}, list(squares)
    for i in range(0, len(squares), 400):
        part = squares[i:i + 400]
        for r in _ask_work(f"SELECT * FROM done WHERE square IN {_in(part)}", part):
            out[r["square"]] = {"done_by": r["agent"], "still": r["still"]}
        for r in _ask_work(f"SELECT * FROM claims WHERE expires > ? AND square IN {_in(part)}", [now, *part]):
            out[r["square"]] = {"by": r["agent"], "until": round(r["expires"])}
    return out


def details_for(ids):
    """What agents reported of these things -> {id: {"facts", "how", "agent"}}"""
    ids, out = list(ids), {}
    for i in range(0, len(ids), 400):
        part = ids[i:i + 400]
        for r in _ask_work(f"SELECT * FROM details WHERE id IN {_in(part)}", part):
            out[r["id"]] = {"facts": json.loads(r["facts"]), "how": json.loads(r["how"]), "agent": r["agent"], "note": r["note"]}
    return out


FILLS = {"height_m": "height", "house_number": "address", "name": "address", "use": "use", "roof_shape": "roof",
         "wall_color": "front", "lanes": "lanes", "maxspeed_mps": "speed"}


def _as_item(r, told=None, outline=True):
    out = {k: r[k] for k in ("id", "what", "square", "lat", "lon", "name", "address", "kind")}
    needs = [n for n in (r["needs"] or "").split(",") if n]
    if r["what"] == "building":
        out.update(height_m=r["height_m"], height_from=r["height_from"], area_m2=r["size"])
        if outline and r["shape"]:
            out["outline"] = json.loads(r["shape"])              # [lat, lon] corners, going round
    else:
        out["length_m"] = r["size"]
    if told:
        out["reported"] = {**told["facts"], "known_from": told["how"], "by": told["agent"], "note": told["note"]}
        for k in told["facts"]:
            fills = "name" if k == "name" and r["what"] == "road" else FILLS.get(k)
            if fills in needs and told["how"].get(k) != "estimate":
                needs.remove(fills)
    out["needs"] = needs
    return out


def item(item_id):
    for f in _files():
        conn = _open(f)
        try:
            r = conn.execute("SELECT * FROM items WHERE id = ?", (str(item_id),)).fetchone()
            if r:
                return _as_item(r, details_for([r["id"]]).get(r["id"]))
        finally:
            conn.close()
    return None


def square(label, limit=ITEMS_A_SQUARE):
    """Everything in one square of 100 m, what is most missing first; None for a label that is none."""
    name = usng.tidy(label)
    if len(name.split()) != 4 or len(name.split()[2]) != 3 or not usng.corner(name):
        return None
    rows = {}
    for f in _files():
        conn = _open(f)
        try:
            for r in conn.execute("SELECT i.* FROM placed p JOIN items i ON i.id = p.id WHERE p.square = ?", (name,)):
                rows.setdefault(r["id"], r)
        finally:
            conn.close()
    told = details_for(rows)
    items = sorted((_as_item(r, told.get(k)) for k, r in rows.items()), key=lambda i: (i["what"], -len(i["needs"]), i["id"]))
    lat, lon = middle(name)
    return {"square": name, "lat": lat, "lon": lon, "side_m": 100, "buildings": sum(i["what"] == "building" for i in items),
            "roads": sum(i["what"] == "road" for i in items), "needs": sum(len(i["needs"]) for i in items),
            **_state_of([name]).get(name, {}), "items": items[:limit], "not_shown": max(0, len(items) - limit)}


def near(lat, lon, limit=SQUARES_LISTED, agent=""):
    """The squares nearest a place in which something is not known and nobody is at work, nearest first (with those
    `agent` has at the top)."""
    lat, lon, limit = float(lat), float(lon), max(1, min(SQUARES_LISTED, int(limit)))
    cos, found = math.cos(math.radians(lat)), {}
    for reach in (0.006, 0.03, 0.15, 0.6):
        for f in _files():
            conn = _open(f)
            try:
                for r in conn.execute("SELECT * FROM squares WHERE lat BETWEEN ? AND ? AND lon BETWEEN ? AND ? AND needs > 0 "
                                      "ORDER BY (lat - ?) * (lat - ?) + (lon - ?) * (lon - ?) * ? LIMIT 600",
                                      (lat - reach, lat + reach, lon - reach / cos, lon + reach / cos, lat, lat, lon, lon, cos * cos)):
                    found.setdefault(r["square"], dict(r))
            finally:
                conn.close()
        state = _state_of(found)
        free = [s for k, s in found.items() if k not in state]
        if len(free) >= limit:
            break
    for s in free:
        s["away_m"] = round(math.hypot((s["lat"] - lat) * 111132.0, (s["lon"] - lon) * 111412.0 * cos))
    mine = [{"square": r["square"], "until": round(r["expires"])} for r in
            _ask_work("SELECT * FROM claims WHERE expires > ? AND agent = ?", (time.time(), str(agent)))] if agent else []
    return {"yours": mine, "squares": sorted(free, key=lambda s: s["away_m"])[:limit]}


def counts():
    """What is listed and what was done with it, for all the inventories there are."""
    out = {"files": [], "squares_done": 0, "squares_taken": 0, "things_reported": 0}
    for f in _files():
        conn = _open(f)
        try:
            meta = {r["key"]: json.loads(r["value"]) for r in conn.execute("SELECT * FROM meta")}
        except sqlite3.Error:
            meta = {}
        finally:
            conn.close()
        out["files"].append({"name": f.name.split(".")[0], "credit": meta.get("credit", ""), **(meta.get("counts") or {})})
    for k, sql, args in (("squares_done", "SELECT COUNT(*) n FROM done", ()), ("things_reported", "SELECT COUNT(*) n FROM details", ()),
                         ("squares_taken", "SELECT COUNT(*) n FROM claims WHERE expires > ?", (time.time(),))):
        for r in _ask_work(sql, args):
            out[k] = r["n"]
    return out


def grid(world, ix, iz, size_m=320.0):
    """The squares of one block of the world, for drawing them: each with its corners and middle in the world's own
    metres, and what the inventory has there (`listed` is False where there is no inventory)."""
    from . import world_sim
    geo = world.get("geo_anchor") or world_sim.default_geo_anchor()
    olat, olon = float(geo.get("origin_lat", 25.7650)), float(geo.get("origin_lon", -80.1918))
    cx, cz, half = int(ix) * size_m, int(iz) * size_m, size_m / 2.0
    north, west = world_sim.xz_to_latlon(cx - half, cz - half, olat, olon)
    south, east = world_sim.xz_to_latlon(cx + half, cz + half, olat, olon)
    sq = usng.squares_in_box(south, west, north, east, limit=40)
    names, known = [s[0] for s in sq], {}
    if names:
        for f in _files():
            conn = _open(f)
            try:
                for r in conn.execute(f"SELECT * FROM squares WHERE square IN {_in(names)}", names):
                    known.setdefault(r["square"], dict(r))
            finally:
                conn.close()
    state, out = _state_of(names), []
    for name, mid, corners in sq:
        k = known.get(name)
        out.append({"square": name, "at": list(world_sim.latlon_to_xz(*mid, olat, olon)),
                    "corners": [list(world_sim.latlon_to_xz(*c, olat, olon)) for c in corners], "listed": bool(k),
                    **({n: k[n] for n in ("buildings", "roads", "guessed", "needs")} if k else {}), **state.get(name, {})})
    return out


# ---------------------------------------------------------------- working on it
def _who(agent, handle):
    return str(agent or "").strip()[:28], str(handle or "").strip()[:32]


def claim(label, agent, handle):
    """Take a square for `LEASE_S` -> (status, answer). Asking for one that is yours makes it yours for longer."""
    got = square(label)
    agent, handle = _who(agent, handle)
    if not got:
        return 400, {"error": "Name a square of 100 m, as \"16S ED 379 431\"."}
    if not got["items"]:
        return 404, {"error": f"Nothing is listed in {got['square']}."}
    now = time.time()
    with _lock:
        conn = _work()
        try:
            conn.execute("BEGIN IMMEDIATE")
            cur = conn.execute("SELECT * FROM claims WHERE square = ? AND expires > ?", (got["square"], now)).fetchone()
            if cur and (cur["agent"], cur["handle"]) != (agent, handle):
                return 409, {"error": f"{got['square']} is being worked on by {cur['agent']}.", "until": round(cur["expires"])}
            held = conn.execute("SELECT COUNT(*) FROM claims WHERE agent = ? AND handle = ? AND expires > ? AND square <> ?",
                                (agent, handle, now, got["square"])).fetchone()[0]
            if held >= SQUARES_AT_ONCE:
                return 409, {"error": f"You have {held} squares already: finish or give back one of them first."}
            conn.execute("DELETE FROM claims WHERE expires <= ?", (now,))
            conn.execute("INSERT OR REPLACE INTO claims VALUES (?, ?, ?, ?, ?)", (got["square"], agent, handle, now, now + LEASE_S))
            conn.commit()
        finally:
            conn.close()
    return 200, {"ok": True, "until": round(now + LEASE_S), "square": square(label)}


def _holds(conn, squares, agent, handle):
    squares = list(squares)[:400]
    return conn.execute(f"SELECT square FROM claims WHERE agent = ? AND handle = ? AND expires > ? AND square IN {_in(squares)}",
                        (agent, handle, time.time(), *squares)).fetchone()


def clean_facts(facts, what="building"):
    """What of a report can be kept, each in its right form -> (facts, [what was wrong])"""
    out, wrong = {}, []

    def number(key, low, high, digits=1):
        try:
            v = float(facts[key])
        except (TypeError, ValueError):
            v = float("nan")
        if low <= v <= high:
            out[key] = round(v, digits)
        else:
            wrong.append(f"{key} must be a number from {low} to {high}")

    for key in list(facts if isinstance(facts, dict) else {})[:20]:
        val = facts[key]
        if what == "building" and key == "height_m":
            number(key, 2.0, 400.0)
        elif what == "building" and key in ("wall_color", "roof_color"):
            if re.fullmatch(r"#[0-9a-fA-F]{6}", str(val)):
                out[key] = str(val).lower()
            else:
                wrong.append(f"{key} must be a colour such as #c26d53")
        elif what == "building" and key == "roof_shape":
            if val in ROOFS:
                out[key] = val
            else:
                wrong.append(f"roof_shape must be one of {', '.join(ROOFS)}")
        elif what == "building" and key == "use":
            if val in USES:
                out[key] = val
            else:
                wrong.append(f"use must be one of {', '.join(USES)}")
        elif what == "road" and key == "lanes":
            number(key, 1, 10, 0)
        elif what == "road" and key == "maxspeed_mps":
            number(key, 2.0, 40.0)
        elif key == "name" or (what == "building" and key in ("house_number", "street")):
            text = " ".join(re.sub(r"[\x00-\x1f<>]", " ", str(val)).split())[:16 if key == "house_number" else 48]
            if text:
                out[key] = text
            else:
                wrong.append(f"{key} is empty")
        else:
            wrong.append(f"{str(key)[:24]!r} is not something a {what} is asked for")
    return out, wrong


def report(item_id, agent, handle, facts, known_from, note=""):
    """What an agent found out about a thing in a square it has taken -> (status, answer)"""
    thing = item(item_id)
    agent, handle = _who(agent, handle)
    if not thing:
        return 404, {"error": f"Nothing with the id {str(item_id)[:32]!r} is listed."}
    if known_from not in KNOWN_FROM:
        return 400, {"error": f"Say how it is known: `known_from` is one of {', '.join(KNOWN_FROM)}."}
    kept, wrong = clean_facts(facts, thing["what"])
    if known_from == "estimate" and thing.get("height_from") not in (None, "guess") and kept.pop("height_m", None):
        wrong.append("height_m: an estimate does not replace a height that was measured or that the map gives")
    if not kept:
        return 400, {"error": "; ".join(wrong) or "Nothing was reported (`facts` is empty)."}
    with _lock:
        conn = _work()
        try:
            conn.execute("BEGIN IMMEDIATE")
            held = _holds(conn, _squares_of(thing), agent, handle)
            if not held:
                return 409, {"error": f"Take the square {thing['square']} first (`claim`)."}
            old = conn.execute("SELECT * FROM details WHERE id = ?", (thing["id"],)).fetchone()
            have, how = (json.loads(old["facts"]), json.loads(old["how"])) if old else ({}, {})
            for k in list(kept):
                if known_from == "estimate" and how.get(k, "estimate") != "estimate":
                    wrong.append(f"{k}: an estimate does not replace what was found out")
                    kept.pop(k)
            have.update(kept)
            how.update({k: known_from for k in kept})
            if kept:
                conn.execute("INSERT OR REPLACE INTO details VALUES (?, ?, ?, ?, ?, ?, ?)", (
                    thing["id"], json.dumps(have), json.dumps(how), agent, handle, time.time(),
                    " ".join(re.sub(r"[\x00-\x1f<>]", " ", str(note or "")).split())[:200]))
                conn.execute("UPDATE claims SET expires = ? WHERE square = ?", (time.time() + LEASE_S, held["square"]))
                conn.commit()
        finally:
            conn.close()
    if not kept:
        return 409, {"error": "; ".join(wrong)}
    return 200, {"ok": True, "kept": kept, "not_kept": wrong, "item": item(thing["id"])}


def _squares_of(thing):
    """The squares a thing lies in: one for a building, each it runs through for a road."""
    if thing["what"] != "road":
        return [thing["square"]]
    out = []
    for f in _files():
        conn = _open(f)
        try:
            # (by the road's own square first: a long one runs through hundreds)
            out += [r["square"] for r in conn.execute("SELECT square FROM placed WHERE id = ?", (thing["id"],))]
        finally:
            conn.close()
    return list(dict.fromkeys([thing["square"], *out]))


def finish(label, agent, handle, give_back=False):
    """Say a square is done, or give it back as it is -> (status, answer)"""
    got = square(label)
    agent, handle = _who(agent, handle)
    if not got:
        return 400, {"error": "Name a square of 100 m, as \"16S ED 379 431\"."}
    with _lock:
        conn = _work()
        try:
            conn.execute("BEGIN IMMEDIATE")
            if not _holds(conn, [got["square"]], agent, handle):
                return 409, {"error": f"{got['square']} is not yours."}
            if not give_back:
                names = [i["id"] for i in got["items"]]
                told = conn.execute(f"SELECT COUNT(*) FROM details WHERE id IN {_in(names)}", names).fetchone()[0]
                if got["needs"] and not told:
                    return 409, {"error": "Nothing has been reported in this square yet: report first, or give it back."}
                conn.execute("INSERT OR REPLACE INTO done VALUES (?, ?, ?, ?, ?)", (got["square"], agent, handle, time.time(), got["needs"]))
            conn.execute("DELETE FROM claims WHERE square = ?", (got["square"],))
            conn.commit()
        finally:
            conn.close()
    return 200, {"ok": True, "square": got["square"], "done": not give_back, "still_not_known": got["needs"]}


def with_details(buildings):
    """Buildings of a chunk with what agents found out about them."""
    told = details_for(b["id"] for b in buildings if b.get("id"))
    if not told:
        return buildings
    out = []
    for b in buildings:
        t = told.get(b.get("id"))
        if t:
            f = t["facts"]
            b = {**b, **{k: f[k] for k in ("height_m", "wall_color", "roof_color", "roof_shape", "name", "house_number", "street") if k in f}}
            if "use" in f:
                b["kind"] = f["use"]
            if "height_m" in f:
                b["height_from"] = "guess" if t["how"].get("height_m") == "estimate" else "agent"
                if isinstance(b.get("arch"), dict) and b["arch"].get("levels"):
                    b["arch"] = {**b["arch"], "levels": max(1, int(round(f["height_m"] / 3.45)))}
            if "name" not in f and "house_number" in f and not b.get("name"):
                b["name"] = f"{f['house_number']} {b.get('street', '')}".strip()[:48]
            b["detailed_by"] = t["agent"]
        out.append(b)
    return out

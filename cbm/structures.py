"""FEMA's "USA Structures": the buildings OpenStreetMap does not have, and measured heights.

OpenStreetMap has about a quarter of Alabama's buildings. USA Structures (Oak Ridge National Laboratory for FEMA, a work
of the US government: public domain) has an outline for nearly every building in the country, mostly with its address
and what it is used for, and in the large cities its height as measured from the air. This module reads it for a place
and puts it together with the buildings a pack already has (`world_pack.Staging`):

- a building both have stays as OpenStreetMap drew it (more corners, its name, its courtyards) and is given the
  measured height and the address it lacks;
- a building only FEMA has is added;
- nothing is drawn twice: an outline that lies on another is the same building, or a part of it.

A measured height is the mean over the building's roof, so a tower with a low wing reads lower than its top.
Where there is no measured height the guess is what buildings of that kind and size were measured at round there, and
the building still says it is a guess (`height_from`).

A place is read from FEMA's service (`fetch_box`), a whole state from the file FEMA has of it (`read_gdb`,
`combine_state`). A structure's number is its own only within its state: Georgia and Tennessee have 1.9 million
numbers in common. So a building of a state's file is called by both, `fema-GA-123`.
"""
import gzip
import json
import math
import struct
import time
import urllib.parse
import urllib.request
from pathlib import Path

SERVICE = ("https://services2.arcgis.com/FiaPA4ga0iQKduv3/ArcGIS/rest/services/USA_Structures_View/FeatureServer/0/query")
FIELDS = "OBJECTID,BUILD_ID,OCC_CLS,PRIM_OCC,PROP_ADDR,OUTBLDG,HEIGHT,SQMETERS,USNG,LONGITUDE,LATITUDE"
PAGE = 2000                                                     # what the service gives at a time
ASK_GAP_S = 1.5                                                 # a free, shared service: never two asks at once
MIN_AREA_M2 = 12.0                                              # smaller than this is a tank or a mistake
SAME_SHARE = 0.10                                               # an outline this much covered is not a building of its own
GIVES_HEIGHT_SHARE = 0.25                                       # how much of a building a measured outline must cover
MARGIN_CELLS = 1
TILE_CELLS = 48                                                 # a state is done a square of this many cells (15 km) at a time

# What FEMA says a building is used for, as the tag OpenStreetMap would have (what a guess of its height, its roof and
# its windows go by). What is not here is "yes": a building, and no more is known.
KINDS = {
    "Single Family Dwelling": "house", "Manufactured Home": "static_caravan", "Multi - Family Dwelling": "apartments",
    "Temporary Lodging": "hotel", "Institutional Dormitory": "dormitory", "Nursing Home": "apartments",
    "Retail Trade": "retail", "Wholesale Trade": "warehouse", "Personal and Repair Services": "retail",
    "Professional/Technical Services": "office", "Banks": "office", "Hospital": "hospital", "Medical Office/Clinic": "office",
    "Entertainment and Recreation": "commercial", "Theaters": "commercial", "Parking": "parking",
    "Heavy": "industrial", "Light": "industrial", "Food/Drugs/Chemicals": "industrial", "Construction": "industrial",
    "Metals/Minerals Processing": "industrial", "High Technology": "industrial", "Agriculture": "barn",
    "Religious": "church", "General Services": "government", "Emergency Response": "fire_station",
    "Pre-K - 12 Schools": "school", "Colleges/Universities": "university",
}


# ---------------------------------------------------------------- reading it
def _ask(params, timeout=90.0):
    body = urllib.parse.urlencode({**params, "f": "json"}).encode("utf-8")
    req = urllib.request.Request(SERVICE, data=body, headers={"User-Agent": "Dispatch-MapPack/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        got = json.loads(resp.read().decode("utf-8", "replace"))
    if got.get("error"):
        raise OSError(f"the structures service said: {got['error']}")
    return got


def fetch_box(south, west, north, east, out_path, ask=None, gap_s=ASK_GAP_S, progress=None):
    """Every structure that touches a box, into one `.jsonl.gz` -> how many. The file is put in its place only when
    it is whole, so one that is there is never half of an answer."""
    ask = ask or _ask
    box = {"geometry": f"{west},{south},{east},{north}", "geometryType": "esriGeometryEnvelope", "inSR": "4326",
           "spatialRel": "esriSpatialRelIntersects"}
    total = int(ask({**box, "where": "1=1", "returnCountOnly": "true"})["count"])
    out, part, last, done = Path(out_path), Path(str(out_path) + ".part"), 0, 0
    with gzip.open(part, "wt", encoding="utf-8") as f:
        while True:
            time.sleep(gap_s)
            # by number, from the last one had: a page is never missed or had twice when the data changes meanwhile
            got = ask({**box, "where": f"OBJECTID>{last}", "outFields": FIELDS, "outSR": "4326", "returnGeometry": "true",
                       "geometryPrecision": "7", "orderByFields": "OBJECTID", "resultRecordCount": str(PAGE)})
            rows = got.get("features") or []
            for r in rows:
                rings = (r.get("geometry") or {}).get("rings") or []
                f.write(json.dumps({**r["attributes"], "rings": rings}, separators=(",", ":")) + "\n")
            done += len(rows)
            if progress:
                progress(done, total)
            if not rows or (len(rows) < PAGE and not got.get("exceededTransferLimit")):
                break
            last = rows[-1]["attributes"]["OBJECTID"]
    if done < total * 0.99:
        raise OSError(f"only {done} of {total} structures came")
    part.replace(out)
    return done


def read_file(path):
    with gzip.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            yield json.loads(line)


# ---------------------------------------------------------------- shapes
def _area(ring):
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:] + ring[:1]))) / 2.0


def _inside(x, z, ring):
    hit, j = False, len(ring) - 1
    for i in range(len(ring)):
        (ax, az), (bx, bz) = ring[i], ring[j]
        if (az > z) != (bz > z) and x < (bx - ax) * (z - az) / (bz - az) + ax:
            hit = not hit
        j = i
    return hit


try:
    import numpy as _np
    _STEPS = _np.arange(64, dtype=float)
except ImportError:                                             # (only slower without it)
    _np = None


def _spread(values, n, inner):
    return _np.tile(values, n) if inner else _np.repeat(values, n)


def _inside_many(px, pz, ring):
    """`_inside` for many points at once."""
    r = _np.asarray(ring, dtype=float)
    ax, az = r[:, 0:1], r[:, 1:2]
    bx, bz = _np.roll(ax, 1, axis=0), _np.roll(az, 1, axis=0)
    over = (az > pz) != (bz > pz)
    rise = _np.where(bz == az, 1.0, bz - az)
    return (_np.logical_and(over, px < (bx - ax) * (pz - az) / rise + ax).sum(axis=0) & 1).astype(bool)


def _box(ring):
    xs, zs = [p[0] for p in ring], [p[1] for p in ring]
    return min(xs), min(zs), max(xs), max(zs)


def common_area(a, b, steps=14):
    """About how many square metres two outlines share: the part of their common box that is inside both, looked at
    on a grid of points."""
    ax0, az0, ax1, az1 = _box(a)
    bx0, bz0, bx1, bz1 = _box(b)
    x0, z0, x1, z1 = max(ax0, bx0), max(az0, bz0), min(ax1, bx1), min(az1, bz1)
    if x1 - x0 <= 0.2 or z1 - z0 <= 0.2:
        return 0.0
    dx, dz, n = (x1 - x0) / steps, (z1 - z0) / steps, 0
    if _np is not None:
        px = _spread(x0 + (_STEPS[:steps] + 0.5) * dx, steps, False)
        pz = _spread(z0 + (_STEPS[:steps] + 0.5) * dz, steps, True)
        both = _inside_many(px, pz, a)
        return int((both & _inside_many(px, pz, b)).sum()) * dx * dz if both.any() else 0.0
    for i in range(steps):
        x = x0 + (i + 0.5) * dx
        for j in range(steps):
            z = z0 + (j + 0.5) * dz
            if _inside(x, z, a) and _inside(x, z, b):
                n += 1
    return n * dx * dz


# ---------------------------------------------------------------- putting the two together
def outer_ring(rings):
    """The outline among a structure's rings: the largest (the others are its courtyards)."""
    rings = [r[:-1] if len(r) > 3 and r[0] == r[-1] else r for r in rings or []]
    rings = sorted((r for r in rings if len(r) >= 3), key=_area, reverse=True)
    return (rings[0], rings[1:]) if rings else (None, [])


def as_tags(rec):
    """A structure's facts as the tags the pack's builder reads."""
    kind = KINDS.get(str(rec.get("PRIM_OCC") or ""), "yes")
    if str(rec.get("OUTBLDG") or "").upper().startswith("Y"):
        kind = "shed"
    tags = {"building": kind}
    number, _, street = str(rec.get("PROP_ADDR") or "").strip().partition(" ")
    if number[:1].isdigit() and street.strip():
        tags["addr:housenumber"] = number[:16]
        tags["addr:street"] = street.strip().title()[:48]
    if (rec.get("HEIGHT") or 0) > 0:
        tags["measured_height"] = f"{float(rec['HEIGHT']):.2f}"
    return tags


def combine(staging, records, progress=None):
    """Put the structures together with the buildings already staged -> counts. Done a block of cells at a time with
    the cells round it, since a building and its double may have their middles in neighbouring cells."""
    from . import world_pack as wp
    staging.finish()
    stats = dict.fromkeys(COUNTED, 0)
    by_cell = _put_together(staging, records, stats, progress)
    staging.finish()
    stats["guessed_by_those_round_it"] = _typical(staging, by_cell)
    staging.finish()
    stats["osm"] = staging.conn.execute("SELECT COUNT(*) FROM feat WHERE kind = ?", (wp.KIND_BUILDING,)).fetchone()[0] - stats["added"]
    return stats


COUNTED = ("structures", "too_small", "both", "added", "on_top_of_several", "partly", "osm", "osm_given_height",
           "osm_given_address", "added_with_height")


def _put_together(staging, records, stats, progress=None, ours=None):
    """The work of `combine`, for the structures whose middle is in a cell that is `ours(gx, gz)` -> them by cell"""
    from . import world_pack as wp
    by_cell, seen = {}, set()
    for rec in records:
        if rec.get("BUILD_ID") in seen:
            continue
        seen.add(rec.get("BUILD_ID"))
        ring, holes = outer_ring(rec.get("rings"))
        if not ring:
            continue
        lat, lon = wp.ring_centroid([(p[1], p[0]) for p in ring])
        gx, gz, _clat, _clon = wp.cell_of(lat, lon)
        if ours and not ours(gx, gz):
            continue
        stats["structures"] += 1
        by_cell.setdefault((gx, gz), []).append((rec, ring, holes))
    updates, n = [], 0
    for (gx, gz), recs in by_cell.items():
        clat, clon = wp.cell_center(gx, gz)
        near = []                                                # the staged buildings round here, in this cell's metres
        for rowid, ox, oz, body in staging.conn.execute(
                "SELECT rowid, gx, gz, body FROM feat WHERE kind = ? AND gx BETWEEN ? AND ? AND gz BETWEEN ? AND ? "
                "AND bx BETWEEN ? AND ? AND bz BETWEEN ? AND ?",
                (wp.KIND_BUILDING, gx - MARGIN_CELLS, gx + MARGIN_CELLS, gz - MARGIN_CELLS, gz + MARGIN_CELLS,
                 (gx - MARGIN_CELLS) // wp.BLOCK_CELLS, (gx + MARGIN_CELLS) // wp.BLOCK_CELLS,
                 (gz - MARGIN_CELLS) // wp.BLOCK_CELLS, (gz + MARGIN_CELLS) // wp.BLOCK_CELLS)):
            b = json.loads(body)
            if b.get("fema"):
                continue
            dx, dz = wp.to_local(*wp.cell_center(ox, oz), clat, clon)
            fp = [(p[0] + dx, p[1] + dz) for p in b["footprint"]]
            near.append((rowid, fp, _box(fp), _area(fp)))
        for rec, ring, holes in recs:
            mine = [wp.to_local(p[1], p[0], clat, clon) for p in ring]
            area = _area(mine)
            if area < MIN_AREA_M2:
                stats["too_small"] += 1
                continue
            bx = _box(mine)
            on = []
            for rowid, fp, fb, fa in near:
                if bx[0] < fb[2] and fb[0] < bx[2] and bx[1] < fb[3] and fb[1] < bx[3]:
                    shared = common_area(mine, fp)
                    if shared > 0:
                        on.append((rowid, shared, fa))
            covered = sum(s for _r, s, _a in on) / area
            # covered by buildings the map has, or lying over the better part of one: it is that building
            if covered >= SAME_SHARE or any(s / max(a, 1.0) >= 0.3 for _r, s, a in on):
                stats["both"] += 1
                stats["on_top_of_several"] += len(on) > 1
                stats["partly"] += covered < 0.5
                updates.extend((rowid, shared, fa, rec) for rowid, shared, fa in on)
                continue
            tags = as_tags(rec)
            staging.add_building(rec.get("BUILD_ID") or rec.get("OBJECTID") or 0, tags, [(p[1], p[0]) for p in ring],
                                 holes_ll=[[(p[1], p[0]) for p in h] for h in holes], fema=rec.get("STATE") or True)
            stats["added"] += 1
            stats["added_with_height"] += "measured_height" in tags
        n += 1
        if progress and n % 500 == 0:
            progress(n, len(by_cell))
    _give(staging, updates, stats)
    return by_cell


def _give(staging, updates, stats):
    """Give each building of the map what the structures on it know: the height (their mean, by how much of it each
    covers) and, when one lies on it alone, the address it lacks."""
    by_row = {}
    for rowid, shared, area, rec in updates:
        by_row.setdefault(rowid, []).append((shared, area, rec))
    for rowid, got in by_row.items():
        body = json.loads(staging.conn.execute("SELECT body FROM feat WHERE rowid = ?", (rowid,)).fetchone()[0])
        tags, changed = body["tags"], False
        tall = [(s, float(r["HEIGHT"])) for s, _a, r in got if (r.get("HEIGHT") or 0) > 0]
        if tall and sum(s for s, _h in tall) >= GIVES_HEIGHT_SHARE * max(got[0][1], 1.0):
            tags["measured_height"] = f"{sum(s * h for s, h in tall) / sum(s for s, _h in tall):.2f}"
            stats["osm_given_height"] += 1
            changed = True
        best = max(got, key=lambda g: g[0])
        more = as_tags(best[2])
        if best[0] >= 0.5 * max(best[1], 1.0):
            if not tags.get("addr:street") and more.get("addr:street"):
                tags["addr:housenumber"], tags["addr:street"] = more["addr:housenumber"], more["addr:street"]
                stats["osm_given_address"] += 1
                changed = True
            if tags.get("building", "yes") == "yes" and not tags.get("amenity") and more["building"] != "yes":
                tags["building"], changed = more["building"], True
        if changed:
            staging.conn.execute("UPDATE feat SET body = ? WHERE rowid = ?", (json.dumps(body, separators=(",", ":")), rowid))
    staging.conn.commit()


def _size(area):
    return 0 if area < 100.0 else 1 if area < 220.0 else 2 if area < 1200.0 else 3


def _heights_of(by_cell, heights):
    """Note the measured heights of these structures in `heights`, by kind and size."""
    from . import world_pack as wp
    for recs in by_cell.values():
        for rec, ring, _holes in recs:
            if (rec.get("HEIGHT") or 0) > 0:
                lat = math.radians(ring[0][1])
                area = _area([(p[0] * wp.M_PER_DEG_LON * math.cos(lat), p[1] * wp.M_PER_DEG_LAT) for p in ring])
                heights.setdefault((as_tags(rec)["building"], _size(area)), []).append(float(rec["HEIGHT"]))


def _middles(heights, enough):
    return {k: sorted(v)[len(v) // 2] for k, v in heights.items() if len(v) >= enough}


def _with_usual(text, *middles):
    """A staged building nobody measured, with the usual height of its kind (from the first of `middles` that has
    one); None when it needs none or none is known."""
    body = json.loads(text)
    tags = body["tags"]
    if tags.get("height") or tags.get("building:levels") or tags.get("measured_height"):
        return None
    key = (tags.get("building", "yes"), _size(_area(body["footprint"])))
    usual = next((m[key] for m in middles if key in m), None)
    if not usual:
        return None
    tags["typical_height"] = f"{usual:.1f}"
    return json.dumps(body, separators=(",", ":"))


def _typical(staging, by_cell, enough=20):
    """Give the buildings nobody measured the middle height of the measured ones of their kind and size, as what they
    are guessed at (`typical_height`) -> how many"""
    from . import world_pack as wp
    heights = {}
    _heights_of(by_cell, heights)
    middle = _middles(heights, enough)
    changes = []
    for gx, gz in by_cell:
        for rowid, text in staging.conn.execute("SELECT rowid, body FROM feat WHERE bx = ? AND bz = ? AND gx = ? AND gz = ? AND kind = ?",
                                                (gx // wp.BLOCK_CELLS, gz // wp.BLOCK_CELLS, gx, gz, wp.KIND_BUILDING)):
            body = _with_usual(text, middle)
            if body:
                changes.append((body, rowid))
    staging.conn.executemany("UPDATE feat SET body = ? WHERE rowid = ?", changes)
    staging.conn.commit()
    return len(changes)


# ---------------------------------------------------------------- a whole state
def _rings_of_wkb(buf):
    """The rings of a polygon or of several, as a database file gives them (little-endian WKB, no heights)."""
    kind, rings, at, todo = struct.unpack_from("<I", buf, 1)[0], [], 5, 1
    if kind == 6:
        todo, at = struct.unpack_from("<I", buf, 5)[0], 9 + 5
    elif kind != 3:
        return []
    for part in range(todo):
        if part:
            at += 5
        n, at = struct.unpack_from("<I", buf, at)[0], at + 4
        for _ in range(n):
            m, at = struct.unpack_from("<I", buf, at)[0], at + 4
            flat = struct.unpack_from(f"<{2 * m}d", buf, at)
            rings.append(list(zip(flat[0::2], flat[1::2])))
            at += 16 * m
    return rings


def read_gdb(path, state, box):
    """The structures of FEMA's file of a state that touch a box (south, west, north, east), as the service gives
    them. Needs `pyogrio`."""
    import pyogrio
    south, west, north, east = box
    meta, _fid, shapes, cols = pyogrio.raw.read(str(path), columns=["BUILD_ID", "PRIM_OCC", "PROP_ADDR", "OUTBLDG", "HEIGHT"],
                                                bbox=(west, south, east, north))
    names = list(meta["fields"])
    cols = {n: c.tolist() for n, c in zip(names, cols)}
    for i, shape in enumerate(shapes):
        if shape is None:
            continue
        tall = cols["HEIGHT"][i]
        yield {"BUILD_ID": cols["BUILD_ID"][i], "PRIM_OCC": cols["PRIM_OCC"][i], "PROP_ADDR": cols["PROP_ADDR"][i],
               "OUTBLDG": cols["OUTBLDG"][i], "HEIGHT": tall if tall and tall > 0 else None,      # (none is "not a number")
               "STATE": state, "rings": _rings_of_wkb(shape)}


def _tile_box(tx, tz):
    """-> (south, west, north, east) round all the cells of a tile, with room for a building that sticks out"""
    from . import world_pack as wp
    corners = [wp.cell_center(gx, gz) for gx in (tx * TILE_CELLS - 1, (tx + 1) * TILE_CELLS)
               for gz in (tz * TILE_CELLS - 1, (tz + 1) * TILE_CELLS)]
    lats, lons = [c[0] for c in corners], [c[1] for c in corners]
    return min(lats), min(lons), max(lats), max(lons)


def combine_state(staging, read, bounds, progress=None, enough=20):
    """`combine` for a whole state, a tile at a time so that it need not all be held at once. `read(box)` gives the
    structures in a box, `bounds` is (south, west, north, east) of the state -> counts. The usual height of a kind
    of building is that of those measured in the same tile, or else in the state."""
    from . import world_pack as wp
    staging.finish()
    stats = dict.fromkeys(COUNTED, 0)
    stats["osm"] = staging.conn.execute("SELECT COUNT(*) FROM feat WHERE kind = ?", (wp.KIND_BUILDING,)).fetchone()[0]
    south, west, north, east = bounds
    ends = [wp.cell_of(la, lo)[:2] for la in (south, north) for lo in (west, east)]
    txs, tzs = [g[0] // TILE_CELLS for g in ends], [g[1] // TILE_CELLS for g in ends]
    tiles = [(tx, tz) for tz in range(min(tzs), max(tzs) + 1) for tx in range(min(txs), max(txs) + 1)]
    everywhere, here = {}, {}
    for n, (tx, tz) in enumerate(tiles):
        by_cell = _put_together(staging, read(_tile_box(tx, tz)), stats,
                                ours=lambda gx, gz: gx // TILE_CELLS == tx and gz // TILE_CELLS == tz)
        staging.flush()
        heights = {}
        _heights_of(by_cell, heights)
        here[(tx, tz)] = _middles(heights, enough)
        for k, v in heights.items():
            everywhere.setdefault(k, []).extend(v)
        if progress:
            progress(n + 1, len(tiles), stats)
    everywhere, guessed, last = _middles(everywhere, enough), 0, 0
    while True:
        rows = staging.conn.execute("SELECT rowid, gx, gz, kind, body FROM feat WHERE rowid > ? ORDER BY rowid LIMIT 50000", (last,)).fetchall()
        if not rows:
            break
        last = rows[-1][0]
        changes = []
        for rowid, gx, gz, kind, text in rows:
            if kind == wp.KIND_BUILDING:
                body = _with_usual(text, here.get((gx // TILE_CELLS, gz // TILE_CELLS)) or {}, everywhere)
                if body:
                    changes.append((body, rowid))
        staging.conn.executemany("UPDATE feat SET body = ? WHERE rowid = ?", changes)
        staging.conn.commit()
        guessed += len(changes)
    stats["guessed_by_those_round_it"] = guessed
    staging.finish()
    return stats


def share_border(one, other):
    """Where two states meet, a cell has what either of them has of it. Each state's file stops at its border, and
    both packs have the cells the border runs through; whichever is asked must give the whole cell -> how many cells
    and how many things each was given. A building both files have under two names is kept once."""
    from . import world_pack as wp
    both = [s.finish() or {tuple(r) for r in s.conn.execute("SELECT DISTINCT gx, gz FROM feat")} for s in (one, other)]
    cells, given = both[0] & both[1], [0, 0]

    def had(staging, gx, gz):
        out = {}
        for rowid, kind, rank, text in staging.conn.execute(
                "SELECT rowid, kind, rank, body FROM feat WHERE bx = ? AND bz = ? AND gx = ? AND gz = ?",
                (gx // wp.BLOCK_CELLS, gz // wp.BLOCK_CELLS, gx, gz)):
            body = json.loads(text)
            out[(kind, body.get("id") or (body.get("fema"), body.get("n")))] = (rowid, rank, body)
        return out

    for gx, gz in sorted(cells):
        have = [had(one, gx, gz), had(other, gx, gz)]
        for n, staging in enumerate((one, other)):
            mine, theirs = have[n], have[1 - n]
            shapes = [b["footprint"] for (k, _i), (_r, _rk, b) in mine.items() if k == wp.KIND_BUILDING]
            for key, (_rowid, rank, body) in theirs.items():
                if key in mine:
                    extra = {k: v for k, v in (body.get("tags") or {}).items() if k not in mine[key][2]["tags"]} if key[0] == wp.KIND_BUILDING else {}
                    if extra:                                    # (the one that met its structure knows more)
                        merged = {**mine[key][2], "tags": {**mine[key][2]["tags"], **extra}}
                        staging.conn.execute("UPDATE feat SET body = ? WHERE rowid = ?", (json.dumps(merged, separators=(",", ":")), mine[key][0]))
                    continue
                if key[0] == wp.KIND_BUILDING and any(
                        common_area(body["footprint"], s) >= SAME_SHARE * min(_area(body["footprint"]), _area(s)) for s in shapes):
                    continue
                staging._add(gx, gz, key[0], rank, body)
                given[n] += 1
    for staging in (one, other):
        staging.finish()
    return {"cells": len(cells), "given": given}


def box_round(lat, lon, half_km):
    """-> (south, west, north, east) of the square that reaches `half_km` each way from a place"""
    dlat = half_km * 1000.0 / 111132.0
    dlon = half_km * 1000.0 / (111412.0 * math.cos(math.radians(lat)))
    return lat - dlat, lon - dlon, lat + dlat, lon + dlon

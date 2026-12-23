"""Building a world pack: one SQLite file of 320 m cells for a state or a set of cities.

This is what the Colab notebooks run. It is a module of its own, and not text inside a notebook cell, so that it can be
tested on this PC before a Colab session is spent on it (`tests/test_world_pack.py`).

What goes in a cell: the roads, buildings and street objects OpenStreetMap has there, and a 17 x 17 grid of ground
heights sampled from the public Terrarium elevation tiles. `megaworld_storage.lookup_world_pack_chunk` reads the
file on the PC.

How it is put together, and why:

- **One grid.** A cell is found from a point's latitude first; the width of a cell in degrees of longitude is then
  taken from the latitude of that row's middle, the same for every point in the row. (Taken from the point's own
  latitude, as the notebook did, the width differs from point to point and the things in one block scatter over
  hundreds of keys, of which the pack keeps one.)
- **A road belongs to every cell it crosses.** It is cut where it leaves a cell; each piece also holds the first
  point beyond the cell, so that the pieces meet.
- **Nothing is held in memory for a whole state.** What is read from the OpenStreetMap file goes to a staging
  database on disk; cells are then put together a few thousand at a time.
- **The elevation tiles are fetched side by side, each read once, and sampled a tile's worth of cells at a time.**
  Sampling is a small part of the work (measured here: about a twentieth of the time to pack a cell, on a
  processor), so a graphics card changes little. Most of the time goes to reading the map file and to
  `earth_stream._synthesize_street_life`.

Needs `torch`, `numpy` and `Pillow` for the elevation, and `osmium` to read a `.osm.pbf`; each is imported where it
is used, so the manager itself never needs them.
"""
import json
import math
import os
import sqlite3
import time
import urllib.parse
import urllib.request
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PACK_VERSION = 7            # 1 was the notebooks' own builder, whose grid kept about one thing in fifty; 2 gave
                            # a cell fewer things than a live chunk has, and without their names, roofs or parks;
                            # 3 had lakes and ponds but no rivers, canals or streams; 4 knew three street objects
                            # and two kinds of land, and nothing of a road's lanes or which way it runs; 5 had no
                            # dressing for its streets (`cbm/dressing.py`): the manager made it for each chunk;
                            # 6 had no lake or river mapped as more than one outline, and none in a cell out in
                            # the middle of one (`cbm/water.py`)
CELL_M = 320.0
M_PER_DEG_LAT = 111132.0
M_PER_DEG_LON = 111412.0
SUBS = 16
TILE_PX = 256
DEM_URL = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"

KIND_OBJECT, KIND_ROAD, KIND_BUILDING, KIND_ZONE, KIND_WATERWAY = 0, 1, 2, 3, 4
# What a cell may hold, and what a thing in it looks like, are those of a chunk the manager fetches live
# (`earth_stream._fetch_osm_3d_chunk`), so that the viewer draws a pack cell and a live chunk alike.
# (the first five numbers are `earth_stream.CHUNK_LIMITS`).
DEFAULT_LIMITS = {"roads": 140, "buildings": 320, "objects": 160, "zones": 60, "waterways": 24, "road_points": 60,
                  "footprint_points": 40, "zone_points": 48, "zone_cells": 256}
WATERWAY_RANK = {"river": 0, "canal": 1, "stream": 2}       # a river before a stream, when a cell has too many
# Roads a car drives on. A footpath or a cycle track is left out: drawn as a road it would be a street 8 m wide.
ROAD_RANK = {"motorway": 0, "trunk": 0, "motorway_link": 1, "trunk_link": 1, "primary": 1, "primary_link": 2,
             "secondary": 2, "secondary_link": 3, "tertiary": 3, "tertiary_link": 4, "unclassified": 4,
             "residential": 4, "living_street": 5, "service": 6}
BUILDING_TAGS = ("building", "height", "building:levels", "building:colour", "building:material", "roof:shape",
                 "name", "addr:housenumber", "addr:street", "landuse", "amenity",
                 "measured_height", "typical_height")        # (these two are no tags of the map: `cbm/structures.py` gives them)
# The only tags anything is read from. Which values of them are a street object or a kind of land is set out in
# `earth_stream` ("what is read from the map"), for a live chunk and a cell alike.
OSM_KEYS = ("highway", "building", "emergency", "natural", "leisure", "waterway", "amenity", "landuse", "power")
AFLOAT_M2 = 150.0           # a larger thing than this in the water is no boathouse (`_afloat`)
BLOCK_CELLS = 24            # a block of 24 x 24 cells is about one elevation tile at zoom 12


# ---------------------------------------------------------------- the grid
def _cos(lat):
    return max(0.25, math.cos(math.radians(lat)))


def cell_of(lat, lon):
    """The cell a point is in -> (gx, gz, the cell's middle latitude, its middle longitude)."""
    lat_step = CELL_M / M_PER_DEG_LAT
    gz = math.floor(lat / lat_step)
    clat = (gz + 0.5) * lat_step
    lon_step = CELL_M / (M_PER_DEG_LON * _cos(clat))        # from the row's middle, not from the point
    gx = math.floor(lon / lon_step)
    return gx, gz, clat, (gx + 0.5) * lon_step


def cell_center(gx, gz):
    lat_step = CELL_M / M_PER_DEG_LAT
    clat = (gz + 0.5) * lat_step
    return clat, (gx + 0.5) * CELL_M / (M_PER_DEG_LON * _cos(clat))


def to_local(lat, lon, clat, clon):
    """Metres east (x) and south (z) of a cell's middle."""
    return round((lon - clon) * M_PER_DEG_LON * _cos(clat), 2), round(-(lat - clat) * M_PER_DEG_LAT, 2)


def _dist_m(a, b):
    return math.hypot((b[1] - a[1]) * M_PER_DEG_LON * _cos(a[0]), (b[0] - a[0]) * M_PER_DEG_LAT)


def densify(pts_ll, max_gap_m=80.0, max_points=4000):
    """The same line with points added wherever two were further apart than max_gap_m, so that no cell a long
    straight stretch crosses is stepped over."""
    out = [pts_ll[0]]
    for a, b in zip(pts_ll, pts_ll[1:]):
        n = int(_dist_m(a, b) // max_gap_m)
        if n and len(out) + n < max_points:
            for i in range(1, n + 1):
                f = i / (n + 1)
                out.append((a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f))
        out.append(b)
    return out


def thin(pts, max_points):
    """At most max_points of a list of points, evenly taken, the first and the last kept."""
    if len(pts) <= max_points or max_points < 2:
        return list(pts)
    step = (len(pts) - 1) / (max_points - 1)
    return [pts[round(i * step)] for i in range(max_points)]


def split_line_by_cell(pts_ll, max_gap_m=80.0):
    """A line cut into the pieces that lie in each cell -> [((gx, gz), [(lat, lon), ...]), ...]. A piece ends with
    the first point beyond its cell, so the piece in the next cell starts where this one stops."""
    pts = densify(pts_ll, max_gap_m)
    pieces, cur, run = [], None, []
    for p in pts:
        c = cell_of(p[0], p[1])[:2]
        if cur is None:
            cur, run = c, [p]
        elif c == cur:
            run.append(p)
        else:
            run.append(p)
            pieces.append((cur, run))
            cur, run = c, [p]
    if len(run) >= 2:
        pieces.append((cur, run))
    return pieces


def ring_centroid(pts_ll):
    n = len(pts_ll)
    return sum(p[0] for p in pts_ll) / n, sum(p[1] for p in pts_ll) / n


# ---------------------------------------------------------------- staging: what was read, kept on disk
class Staging:
    """What was read from OpenStreetMap, on disk, a row a thing: (cell, kind, rank, the thing as JSON). The rank
    decides what is kept when a cell holds more than it may: a lower rank first (a main road before a footpath, a
    large building before a shed)."""

    def __init__(self, path, batch=20000):
        self.path = str(path)
        self.conn = sqlite3.connect(self.path)
        self.conn.execute("PRAGMA journal_mode=OFF")
        self.conn.execute("PRAGMA synchronous=OFF")
        self.conn.execute("CREATE TABLE IF NOT EXISTS feat (bx INTEGER, bz INTEGER, gx INTEGER, gz INTEGER, "
                          "kind INTEGER, rank REAL, body TEXT)")
        self._rows, self._batch = [], batch
        self.counts = {"objects": 0, "roads": 0, "road_pieces": 0, "buildings": 0, "zones": 0, "waterways": 0}

    def _add(self, gx, gz, kind, rank, body):
        self._rows.append((gx // BLOCK_CELLS, gz // BLOCK_CELLS, gx, gz, kind, rank,
                           json.dumps(body, separators=(",", ":"))))
        if len(self._rows) >= self._batch:
            self.flush()

    def flush(self):
        if self._rows:
            self.conn.executemany("INSERT INTO feat VALUES (?, ?, ?, ?, ?, ?, ?)", self._rows)
            self.conn.commit()
            self._rows = []

    def add_object(self, node_id, lat, lon, kind, rank=0.0):
        gx, gz, clat, clon = cell_of(lat, lon)
        x, z = to_local(lat, lon, clat, clon)
        self._add(gx, gz, KIND_OBJECT, float(rank), {"id": f"nd-{node_id}", "kind": kind, "x": x, "z": z})
        self.counts["objects"] += 1

    def add_road(self, way_id, highway, pts_ll, name="", max_points=DEFAULT_LIMITS["road_points"], tags=None):
        """`tags` is the road's OpenStreetMap tags: its lanes, which way it runs, its speed limit and whether it is
        a bridge are kept from them (`earth_stream.road_details`). Each piece runs the way the road does."""
        if len(pts_ll) < 2 or highway not in ROAD_RANK:
            return
        from . import earth_stream
        details = earth_stream.road_details(tags, highway)
        rank = float(ROAD_RANK[highway])
        for n, ((gx, gz), run) in enumerate(split_line_by_cell(pts_ll)):
            clat, clon = cell_center(gx, gz)
            pts = [list(to_local(la, lo, clat, clon)) for la, lo in thin(run, max_points)]
            self._add(gx, gz, KIND_ROAD, rank, {"id": f"rd-{way_id}" + (f".{n}" if n else ""), "name": str(name or "")[:40],
                                                "highway": highway, **details, "points": pts})
            self.counts["road_pieces"] += 1
        self.counts["roads"] += 1

    def add_waterway(self, way_id, kind, pts_ll, name="", width=None, max_points=DEFAULT_LIMITS["road_points"]):
        """A river, canal or stream: a line with a width, cut into the pieces that lie in each cell as a road is."""
        if len(pts_ll) < 2 or kind not in WATERWAY_RANK:
            return
        from . import earth_stream
        width_m = earth_stream.waterway_width_m(kind, width, name)
        for n, ((gx, gz), run) in enumerate(split_line_by_cell(pts_ll)):
            clat, clon = cell_center(gx, gz)
            pts = [list(to_local(la, lo, clat, clon)) for la, lo in thin(run, max_points)]
            self._add(gx, gz, KIND_WATERWAY, float(WATERWAY_RANK[kind]), {
                "id": f"ww-{way_id}" + (f".{n}" if n else ""), "kind": kind, "name": str(name or "")[:40],
                "width_m": width_m, "points": pts})
        self.counts["waterways"] += 1

    def add_building(self, way_id, tags, pts_ll, max_points=DEFAULT_LIMITS["footprint_points"], holes_ll=None, fema=False):
        """`tags` is the building's OpenStreetMap tags; those in BUILDING_TAGS are kept, and its height, colours,
        roof and zone are worked out from them when the cell is put together. `holes_ll` are its courtyards; `fema`
        says it is one of FEMA's structures (`cbm/structures.py`), whose numbers are not OpenStreetMap's, and
        may be the state whose number it is."""
        if len(pts_ll) >= 2 and pts_ll[0] == pts_ll[-1]:
            pts_ll = pts_ll[:-1]                               # a closed ring names its first corner twice
        if len(pts_ll) < 3:
            return
        mlat, mlon = ring_centroid(pts_ll)
        gx, gz, clat, clon = cell_of(mlat, mlon)
        fp = [list(to_local(la, lo, clat, clon)) for la, lo in thin(pts_ll, max_points)]
        xs, zs = [p[0] for p in fp], [p[1] for p in fp]
        sx, sz = round(max(4.0, max(xs) - min(xs)), 2), round(max(4.0, max(zs) - min(zs)), 2)
        kept = {k: str(tags[k])[:48] for k in BUILDING_TAGS if tags.get(k)}
        body = {"n": int(way_id), "cx": round(sum(xs) / len(xs), 2), "cz": round(sum(zs) / len(zs), 2),
                "span_x": sx, "span_z": sz, "tags": kept, "footprint": fp}
        holes = [[list(to_local(la, lo, clat, clon)) for la, lo in thin(h, 24)] for h in (holes_ll or [])[:4]]
        if any(len(h) >= 3 for h in holes):
            body["holes"] = [h for h in holes if len(h) >= 3]
        if fema:
            body["fema"] = 1 if fema is True else str(fema)
        self._add(gx, gz, KIND_BUILDING, -(sx * sz), body)
        self.counts["buildings"] += 1

    def add_zone(self, way_id, kind, pts_ll, max_points=DEFAULT_LIMITS["zone_points"], max_cells=DEFAULT_LIMITS["zone_cells"]):
        """A piece of land of one kind (`earth_stream.LAND_KINDS`: water, a park, a wood, a car park...). The whole
        outline goes to every cell its edge runs through (at most `max_cells` of them), as a live chunk gets the
        whole outline of a park it touches."""
        from . import earth_stream
        if kind not in earth_stream.LAND_KINDS:
            return
        if len(pts_ll) >= 2 and pts_ll[0] == pts_ll[-1]:
            pts_ll = pts_ll[:-1]
        if len(pts_ll) < 3:
            return
        outline = thin(pts_ll, max_points)
        cells = []
        for la, lo in densify(pts_ll + [pts_ll[0]], max_gap_m=160.0):
            c = cell_of(la, lo)[:2]
            if c not in cells:
                cells.append(c)
                if len(cells) >= max_cells:
                    break
        for gx, gz in cells:
            clat, clon = cell_center(gx, gz)
            self._add(gx, gz, KIND_ZONE, float(earth_stream.LAND_KINDS[kind]), {"id": f"zn-{way_id}", "kind": kind,
                                               "points": [list(to_local(la, lo, clat, clon)) for la, lo in outline]})
        self.counts["zones"] += 1

    def add_water(self, area_id, outer_ll, holes_ll=None, flows=False, keep=None, part=None):
        """A lake or a wide river mapped as an area, cut into the part that lies in each cell (`cbm/water.py`).
        `flows`: it is a river, whose surface falls with its valley; a lake's is level. `keep(gx, gz)` says which cells
        are wanted; `part` is this piece's own name when several make up one area."""
        from . import water
        found = False
        for gx, gz, shapes in water.into_cells(outer_ll, holes_ll, keep):
            for n, (outline, holes) in enumerate(shapes):
                body = {"id": f"zn-{part or area_id}" + (f".{n}" if n else ""), "kind": "water", "area": str(area_id), "points": outline}
                if holes:
                    body["holes"] = holes
                if flows:
                    body["flows"] = 1
                self._add(gx, gz, KIND_ZONE, -min(0.99, abs(water.area_of(outline)) / (CELL_M * CELL_M)), body)
                found = True
        self.counts["zones"] += bool(found)

    def finish(self):
        self.flush()
        self.conn.execute("CREATE INDEX IF NOT EXISTS feat_cell ON feat(bx, bz, gx, gz, kind, rank)")
        self.conn.commit()

    def cell_count(self):
        return self.conn.execute("SELECT COUNT(*) FROM (SELECT DISTINCT gx, gz FROM feat)").fetchone()[0]

    def cells(self):
        """Every cell with what is in it -> (gx, gz, {kind: [things, best rank first]}). Cells come block by
        block, so that those sharing an elevation tile follow one another."""
        cur = self.conn.execute("SELECT gx, gz, kind, body FROM feat ORDER BY bx, bz, gx, gz, kind, rank")
        key, got = None, None
        for gx, gz, kind, body in cur:
            if (gx, gz) != key:
                if key is not None:
                    yield key[0], key[1], got
                key, got = (gx, gz), {KIND_OBJECT: [], KIND_ROAD: [], KIND_BUILDING: [], KIND_ZONE: [], KIND_WATERWAY: []}
            got[kind].append(body)
        if key is not None:
            yield key[0], key[1], got

    def close(self, remove=False):
        self.conn.close()
        if remove:
            try:
                os.remove(self.path)
            except OSError:
                pass


ROAD_TAGS = ("lanes", "oneway", "maxspeed", "bridge", "tunnel", "width", "junction")


def stage_node(staging, node_id, tag, lat, lon):
    """Stage a mapped point if it is a street object. `tag(key)` gives a tag's value, or None."""
    from . import earth_stream
    found = earth_stream.street_object_kind({k: tag(k) for k in earth_stream.STREET_OBJECT_KEYS})
    if found:
        staging.add_object(node_id, lat, lon, found[0], rank=found[1])


def stage_way(staging, way_id, tag, points):
    """Stage a mapped line or outline as what it is: a building, a road, a waterway or a piece of land; anything
    else is left out. `points()` gives its (lat, lon) corners and is asked for only when the way is kept."""
    from . import earth_stream
    hw = tag("highway")
    if tag("building"):
        staging.add_building(way_id, {k: tag(k) for k in BUILDING_TAGS}, points())
    elif hw in ROAD_RANK:
        staging.add_road(way_id, hw, points(), name=tag("name") or "", tags={k: tag(k) for k in ROAD_TAGS})
    elif tag("waterway") in WATERWAY_RANK:
        staging.add_waterway(way_id, tag("waterway"), points(), name=tag("name") or "", width=tag("width"))
    else:
        land = earth_stream.land_kind({**{k: tag(k) for k in earth_stream.LAND_KEYS}, "parking": tag("parking")})
        if land == "water" or tag("waterway") == "riverbank":
            pts = points()
            if len(pts) >= 4 and pts[0] == pts[-1]:             # (one that is not closed is the side of a larger area)
                staging.add_water(way_id, pts, flows=_flows(tag))
        elif land:
            staging.add_zone(way_id, land, points())


def _flows(tag):
    from . import water
    return (tag("water") or "") in water.FLOWS or (tag("waterway") or "") in water.FLOWS


def stage_water_area(staging, area_id, tag, outers):
    """Stage a lake or a river that is mapped as several outlines, or with islands. `outers()` gives each outline
    with its islands: [(points, [island, ...]), ...]. -> whether it is water at all"""
    from . import earth_stream
    if earth_stream.land_kind({k: tag(k) for k in earth_stream.LAND_KEYS}) != "water" and tag("waterway") != "riverbank":
        return False
    for n, (outer, holes) in enumerate(outers()):
        staging.add_water(f"r{area_id}" + (f"-{n}" if n else ""), outer, holes, flows=_flows(tag))
    return True


def read_osm_pbf(pbf_path, staging, idx="flex_mem"):
    """Read roads, buildings, land and street objects from a `.osm.pbf` into the staging database. Needs `osmium`."""
    import osmium

    class _Reader(osmium.SimpleHandler):
        def node(self, n):
            if n.location.valid():
                stage_node(staging, n.id, n.tags.get, n.location.lat, n.location.lon)

        def way(self, w):
            stage_way(staging, w.id, w.tags.get, lambda: [(nd.lat, nd.lon) for nd in w.nodes if nd.location.valid()])

        def area(self, a):
            if not a.from_way():                           # (one closed line is read above, as a way)
                stage_water_area(staging, a.orig_id(), a.tags.get, lambda: [
                    ([(nd.lat, nd.lon) for nd in ring], [[(nd.lat, nd.lon) for nd in hole] for hole in a.inner_rings(ring)])
                    for ring in a.outer_rings()])

    reader, filtered = _Reader(), True
    try:
        # Nearly every node of a state has no tag at all. With the filter they are dropped inside osmium (after
        # their positions were kept for the ways); without it each one costs a call into Python.
        reader.apply_file(str(pbf_path), locations=True, idx=idx, filters=[osmium.filter.KeyFilter(*OSM_KEYS)])
    except (TypeError, AttributeError):                    # an osmium from before filters
        filtered = False
        reader.apply_file(str(pbf_path), locations=True, idx=idx)
    staging.finish()
    return {**staging.counts, "tag_filter": filtered}


def download(url, dest, chunk=1 << 20, timeout=60.0):
    """Fetch a large file. It has another name until all of it is there, so a fetch cut short is not taken for the
    file on the next run."""
    dest = Path(dest)
    if dest.is_file() and dest.stat().st_size > 0:
        return dest
    tmp = dest.with_name(dest.name + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "world-pack-builder/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp, open(tmp, "wb") as fh:
        while True:
            block = resp.read(chunk)
            if not block:
                break
            fh.write(block)
    os.replace(tmp, dest)
    return dest


# ---------------------------------------------------------------- elevation
def tile_xy(lat, lon, zoom):
    n = 2.0 ** zoom
    lat_r = math.radians(max(-85.0, min(85.0, lat)))
    return (lon + 180.0) / 360.0 * n, (1.0 - math.asinh(math.tan(lat_r)) / math.pi) / 2.0 * n


def _cell_tile_box(clat, clon, zoom):
    """A cell's north-west and south-east corners in tile units -> (tx0, ty0, tx1, ty1)."""
    dlat = (CELL_M / 2) / M_PER_DEG_LAT
    dlon = (CELL_M / 2) / (M_PER_DEG_LON * _cos(clat))
    tx0, ty0 = tile_xy(clat + dlat, clon - dlon, zoom)
    tx1, ty1 = tile_xy(clat - dlat, clon + dlon, zoom)
    return tx0, ty0, tx1, ty1


class DemSampler:
    """Ground heights for cells, from Terrarium elevation tiles kept in a folder. `fallback(clat, clon)` gives the
    grid for a cell no tile could be had for (the sea far out, or no network)."""

    def __init__(self, cache_dir, zoom=12, device=None, offline=False, workers=16, fallback=None, max_tiles=1024, floor_m=None):
        import torch
        self.torch = torch
        self.dir = Path(cache_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.zoom = int(zoom)
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.offline, self.workers, self.fallback, self.max_tiles = bool(offline), int(workers), fallback, int(max_tiles)
        self.floor_m = floor_m                                  # ground below this is raised to it (the bed of the sea)
        self._tiles = {}
        self.stats = {"tiles_fetched": 0, "tiles_missing": 0, "tiles_read": 0, "cells_real": 0, "cells_fallback": 0,
                      "cells_across_tiles": 0, "sample_calls": 0}

    def _file(self, ix, iy):
        return self.dir / f"{self.zoom}_{ix}_{iy}.png"

    def tiles_for(self, cells):
        need = set()
        for clat, clon in cells:
            tx0, ty0, tx1, ty1 = _cell_tile_box(clat, clon, self.zoom)
            for ix in range(math.floor(tx0), math.floor(tx1) + 1):
                for iy in range(math.floor(ty0), math.floor(ty1) + 1):
                    need.add((ix, iy))
        return need

    def _fetch(self, tile):
        ix, iy = tile
        f = self._file(ix, iy)
        for attempt in range(3):
            try:
                req = urllib.request.Request(DEM_URL.format(z=self.zoom, x=ix, y=iy),
                                             headers={"User-Agent": "world-pack-builder/1.0"})
                with urllib.request.urlopen(req, timeout=12.0) as resp:
                    data = resp.read()
                tmp = f.with_suffix(".part")
                tmp.write_bytes(data)
                os.replace(tmp, f)
                return True
            except Exception:
                time.sleep(0.4 * (attempt + 1))
        return False

    def prefetch(self, cells):
        """Fetch every tile these cells need and that is not in the folder yet, `workers` at a time."""
        missing = [t for t in self.tiles_for(cells) if not self._file(*t).is_file()]
        if not missing or self.offline:
            self.stats["tiles_missing"] += len(missing) if self.offline else 0
            return 0
        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            got = sum(1 for ok in pool.map(self._fetch, missing) if ok)
        self.stats["tiles_fetched"] += got
        self.stats["tiles_missing"] += len(missing) - got
        return got

    def _tile(self, ix, iy):
        """One tile as heights in metres, a [256, 256] tensor on the device; None when there is no such file."""
        key = (ix, iy)
        if key in self._tiles:
            return self._tiles[key]
        ten, f = None, self._file(ix, iy)
        if f.is_file():
            try:
                import numpy as np
                from PIL import Image
                arr = np.asarray(Image.open(f).convert("RGB"), dtype=np.float32)
                elev = (arr[:, :, 0] * 256.0 + arr[:, :, 1] + arr[:, :, 2] / 256.0) - 32768.0
                ten = self.torch.from_numpy(elev).to(self.device)
                self.stats["tiles_read"] += 1
            except Exception:
                ten = None
        if len(self._tiles) >= self.max_tiles:
            self._tiles.pop(next(iter(self._tiles)))
        self._tiles[key] = ten
        return ten

    def _sample(self, image, boxes):
        """Heights at the 17 x 17 points of each box, from one image. `boxes` is rows of (u0, v0, u1, v1) as
        fractions of the image, 0 at its left and upper edge and 1 at its right and lower edge. One call."""
        torch = self.torch
        b = torch.tensor(boxes, dtype=torch.float32, device=self.device)
        t = torch.linspace(0.0, 1.0, SUBS + 1, device=self.device)
        us = (b[:, 0:1] + (b[:, 2:3] - b[:, 0:1]) * t) * 2.0 - 1.0          # [N, 17], west to east
        vs = (b[:, 1:2] + (b[:, 3:4] - b[:, 1:2]) * t) * 2.0 - 1.0          # [N, 17], north to south
        n = b.shape[0]
        grid = torch.stack([us[:, None, :].expand(n, SUBS + 1, SUBS + 1), vs[:, :, None].expand(n, SUBS + 1, SUBS + 1)], dim=-1)
        src = image[None, None].expand(n, 1, image.shape[0], image.shape[1])
        self.stats["sample_calls"] += 1
        return torch.nn.functional.grid_sample(src, grid, mode="bicubic", padding_mode="border", align_corners=False)[:, 0]

    def sample_many(self, cells):
        """The elevation grid of each cell. `cells` is rows of (clat, clon, the height to measure from, or None for
        the cell's own lowest point). The answer has a row for each, in the same order."""
        torch = self.torch
        out = [None] * len(cells)
        groups, across = {}, []
        for i, (clat, clon, _d) in enumerate(cells):
            tx0, ty0, tx1, ty1 = _cell_tile_box(clat, clon, self.zoom)
            ix, iy = math.floor(tx0), math.floor(ty0)
            if ix == math.floor(tx1) and iy == math.floor(ty1):
                groups.setdefault((ix, iy), []).append((i, (tx0 - ix, ty0 - iy, tx1 - ix, ty1 - iy)))
            else:
                across.append((i, (tx0, ty0, tx1, ty1)))

        def take(image, members):
            for lo in range(0, len(members), 4096):
                part = members[lo:lo + 4096]
                sampled = self._sample(image, [m[1] for m in part])
                if self.floor_m is not None:
                    sampled = sampled.clamp(min=float(self.floor_m))
                datums = [cells[m[0]][2] for m in part]
                own_min = sampled.amin(dim=(1, 2))
                base = torch.tensor([float("nan") if d is None else float(d) for d in datums], device=self.device)
                base = torch.where(torch.isnan(base), own_min, base)
                rel = torch.round((sampled - base[:, None, None]) * 10.0) / 10.0     # the source is good to metres
                lows, highs = rel.amin(dim=(1, 2)).tolist(), rel.amax(dim=(1, 2)).tolist()
                bases = base.tolist()
                rows = [[[round(v, 1) for v in row] for row in grid] for grid in rel.cpu().tolist()]
                for (i, _box), lo_y, hi_y, b_m, heights in zip(part, lows, highs, bases, rows):
                    out[i] = {"subdivisions": SUBS, "step_m": round(CELL_M / SUBS, 2), "min_y_m": round(lo_y, 2),
                              "max_y_m": round(hi_y, 2), "relief_span_m": round(hi_y - lo_y, 2),
                              "base_asl_m": round(b_m, 1), "is_real_dem": True, "heights": heights}
                self.stats["cells_real"] += len(part)

        for (ix, iy), members in groups.items():
            image = self._tile(ix, iy)
            if image is not None:
                take(image, members)
        # A cell that lies over the edge of a tile: its tiles are put side by side and it is sampled from that. The
        # cells along one edge share the same tiles, so they are put side by side once.
        edges = {}
        for i, (tx0, ty0, tx1, ty1) in across:
            span = (math.floor(tx0), math.floor(ty0), math.floor(tx1), math.floor(ty1))
            edges.setdefault(span, []).append((i, (tx0, ty0, tx1, ty1)))
        for (ix0, iy0, ix1, iy1), members in edges.items():
            rows = [[self._tile(ix, iy) for ix in range(ix0, ix1 + 1)] for iy in range(iy0, iy1 + 1)]
            if any(t is None for row in rows for t in row):
                continue
            image = torch.cat([torch.cat(row, dim=1) for row in rows], dim=0)
            w, h = ix1 - ix0 + 1, iy1 - iy0 + 1
            take(image, [(i, ((tx0 - ix0) / w, (ty0 - iy0) / h, (tx1 - ix0) / w, (ty1 - iy0) / h))
                         for i, (tx0, ty0, tx1, ty1) in members])
            self.stats["cells_across_tiles"] += len(members)
        for i, (clat, clon, _d) in enumerate(cells):
            if out[i] is None:
                grid = dict(self.fallback(clat, clon)) if self.fallback else {
                    "subdivisions": SUBS, "step_m": round(CELL_M / SUBS, 2), "min_y_m": 0.0, "max_y_m": 0.0,
                    "relief_span_m": 0.0, "base_asl_m": 0.0, "heights": [[0.0] * (SUBS + 1) for _ in range(SUBS + 1)]}
                grid["is_real_dem"] = False
                out[i] = grid
                self.stats["cells_fallback"] += 1
        return out


def synthetic_grid(clat, clon):
    """The made-up terrain the manager itself uses where there is no elevation tile."""
    from . import earth_stream
    biome = earth_stream.classify_us_biome(clat, clon)
    return earth_stream.build_chunk_elevation_grid(0.0, 0.0, earth_stream.build_terrain_params(clat, clon, biome),
                                                   subdivisions=SUBS)


# ---------------------------------------------------------------- the pack
def open_pack(db_path):
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("CREATE TABLE IF NOT EXISTS chunks (cell_key TEXT PRIMARY KEY, lat REAL NOT NULL, lon REAL NOT NULL, "
                 "payload_zlib BLOB NOT NULL)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_chunks_latlon ON chunks(lat, lon)")
    conn.commit()
    return conn


def close_pack(conn, meta=None):
    """Note what the pack is, and leave it as one plain file (no write-ahead file beside it) so it can be copied."""
    if meta:
        conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
        conn.executemany("INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)",
                         [(k, json.dumps(v)) for k, v in {"pack_version": PACK_VERSION, **meta}.items()])
        conn.commit()
    try:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        conn.execute("PRAGMA journal_mode=DELETE")
    except sqlite3.Error:
        pass
    conn.close()


def pack_meta(db_path):
    """What `close_pack` noted in a pack; {} for a pack from before notes were kept."""
    try:
        conn = sqlite3.connect(f"file:{Path(db_path).as_posix()}?mode=ro", uri=True)
        try:
            return {k: json.loads(v) for k, v in conn.execute("SELECT key, value FROM meta")}
        finally:
            conn.close()
    except (sqlite3.Error, ValueError):
        return {}


def pack_blob(payload):
    return zlib.compress(json.dumps(payload, separators=(",", ":")).encode("utf-8"), 6)


def _finish_building(raw):
    """A staged building as the viewer wants it: the same fields, worked out by the same functions, as a building
    of a live chunk. Its `arch` is added by `assemble_pack`, once the cell's buildings are settled."""
    from . import earth_stream
    tags, way_id = raw.get("tags") or {}, int(raw.get("n") or 0)
    holes = raw.get("holes") or []
    area = (earth_stream.ring_area_m2(raw.get("footprint") or []) - sum(earth_stream.ring_area_m2(h) for h in holes)) or None
    height, height_from = earth_stream.building_height(tags, way_id, area)
    wall, roof, roof_shape, is_house = earth_stream._facade_and_roof(tags, height, way_id, area)
    number, street = tags.get("addr:housenumber", "")[:16], tags.get("addr:street", "")[:40]
    whose = raw.get("fema")
    return {"id": f"osm-{way_id}" if not whose else f"fema-{way_id}" if whose == 1 else f"fema-{whose}-{way_id}", "name": (tags.get("name") or f"{number} {street}".strip())[:48],
            "house_number": number, "street": street, "cx": raw["cx"], "cz": raw["cz"],
            "span_x": raw["span_x"], "span_z": raw["span_z"], "height_m": height, "height_from": height_from,
            "wall_color": wall,
            "roof_color": roof, "roof_shape": roof_shape, "is_house": is_house,
            # A cell has no "west side of town": where the tags do not say, a building is business.
            "zone": earth_stream.classify_landuse_zone(0.0, 0.0, tags=tags, is_house=is_house, height_m=height),
            "kind": tags.get("building", "yes")[:20], "footprint": raw["footprint"], **({"holes": holes} if holes else {})}


def assemble_pack(staging, pack_conn, name, sampler, limits=None, batch_cells=2048, progress=None, total=None,
                  keep=None, pack_name=None, on_cell=None, levels=None):
    """Put every staged cell into the pack: what is kept of its roads, buildings and objects, the street life the
    manager adds to them, and its elevation grid. -> counts, with how much each limit left out. `keep(gx, gz)`
    says which cells are wanted (all, without it); `pack_name` is the pack's own name when `name` is only that of
    one part of it (a city of the cities pack). `on_cell(clat, clon, buildings, roads, tags)` is told what each cell
    was given, with the tags each building had by its id (`cbm/inventory.py` lists them). `levels` is how high the
    water lies, when that is known already."""
    lim = {**DEFAULT_LIMITS, **(limits or {})}
    levels = levels or _water_levels(staging, sampler, keep)
    stats, pending = _no_stats(total), []

    def write():
        if not pending:
            return
        grids = sampler.sample_many([(clat, clon, datum) for _k, clat, clon, datum, _p in pending])
        rows = []
        for (key, clat, clon, _datum, payload), grid in zip(pending, grids):
            payload["elevation"] = grid
            rows.append((key, clat, clon, pack_blob(payload)))
        pack_conn.executemany("INSERT OR REPLACE INTO chunks(cell_key, lat, lon, payload_zlib) VALUES (?, ?, ?, ?)", rows)
        pack_conn.commit()
        stats["cells"] += len(rows)
        pending.clear()
        if progress:
            progress(stats)

    for gx, gz, got in staging.cells():
        if keep and not keep(gx, gz):
            continue
        row, told = _cell_payload(gx, gz, got, name, pack_name, lim, levels, stats, bool(on_cell))
        if on_cell:
            on_cell(*told)
        pending.append(row)
        if len(pending) >= batch_cells:
            write()
    write()
    return stats


def _no_stats(total=None):
    return {"cells": 0, "of": total, "roads": 0, "buildings": 0, "objects": 0, "zones": 0, "waterways": 0, "dressing": 0,
            "left_out": {"roads": 0, "buildings": 0, "objects": 0, "zones": 0, "waterways": 0}}


def _afloat(b, wet):
    """Whether a structure is none of a town's: something large in the water of which FEMA only has the outline, seen
    from the air, or anything at all where there is only sea. It is a gas platform, a barge, a ship. A boathouse
    or a house on piles stays."""
    from . import earth_stream, water
    if not b["id"].startswith("fema-") or b["kind"] != "yes" or b["house_number"]:
        return False
    sea = sum(earth_stream.ring_area_m2(z["points"]) for z in wet if z["id"].startswith("zn-sea") and not z.get("holes"))
    return ((sea > 0.98 * CELL_M ** 2 or earth_stream.ring_area_m2(b["footprint"]) > AFLOAT_M2)
            and any(water.in_water(b["cx"], b["cz"], z) for z in wet))


def _cell_payload(gx, gz, got, name, pack_name, lim, levels, stats, want_tags):
    """One staged cell as the pack has it, but for its ground -> ((its key, middle latitude and longitude, the height
    its ground is measured from, the cell), what `on_cell` is told). What it holds is counted in `stats`."""
    from . import dressing as street_dress, earth_stream, water
    clat, clon = cell_center(gx, gz)
    biome = earth_stream.classify_us_biome(clat, clon)
    raw_roads, raw_blds, raw_objs, raw_zones = got[KIND_ROAD], got[KIND_BUILDING], got[KIND_OBJECT], got[KIND_ZONE]
    raw_water = got.get(KIND_WATERWAY) or []
    for what, raw in (("roads", raw_roads), ("buildings", raw_blds), ("objects", raw_objs), ("zones", raw_zones),
                      ("waterways", raw_water)):
        stats["left_out"][what] += max(0, len(raw) - lim[what])
    roads = [json.loads(b) for b in raw_roads[:lim["roads"]]]
    staged = [json.loads(b) for b in raw_blds[:lim["buildings"]]]
    buildings = [_finish_building(b) for b in staged]
    tags_of = {b["id"]: raw.get("tags") or {} for b, raw in zip(buildings, staged)} if want_tags else {}
    zones = levels.put_on(gx, gz, [json.loads(b) for b in raw_zones[:lim["zones"]]], biome.get("base_elevation_asl_m", 40.0))
    waterways = water.off_the_water([json.loads(b) for b in raw_water[:lim["waterways"]]], zones)
    wet = [z for z in zones if z.get("kind") == "water"]
    if wet:
        buildings = [b for b in buildings if not _afloat(b, wet)]
    # From here on, what `earth_stream._fetch_osm_3d_chunk` does with a live chunk: no building a street runs
    # through, the street life the manager adds, no lamp or tree inside a building.
    if roads and buildings:
        buildings = [b for b in buildings if not earth_stream.road_runs_through(b, roads)]
    for n, b in enumerate(buildings):
        b["arch"] = earth_stream._building_architecture_details(biome, b["zone"], b["height_m"], b["is_house"],
                                                                n + len(b["id"]))
    seed = abs(gx * 31 + gz * 17)
    so, fl, gr, cw, pc, tl = earth_stream._synthesize_street_life(roads, buildings, seed, biome=biome)
    half = CELL_M / 2.0                                     # the woods are planted and the car parks filled
    wood_trees, lot_parked = earth_stream.land_extras(zones, (-half, -half, half, half), seed, biome, roads,
                                                      buildings, waterways)
    fl, pc = fl + wood_trees, pc + lot_parked
    boxes = earth_stream._building_boxes(buildings)
    objects = [o for o in (json.loads(b) for b in raw_objs[:lim["objects"]])
               if not earth_stream._point_inside_buildings(o["x"], o["z"], boxes, pad_m=0.8)]
    # The dressing of its streets, by the widths the viewer draws its roads at and clear of all the above.
    kept_objects = (objects + so)[:lim["objects"] + 60]
    dress = street_dress.street_dressing(
        earth_stream.with_uniform_roads({"roads": roads})["roads"], buildings, zones=zones, waterways=waterways,
        world_objects=kept_objects, flora=fl, parked_cars=pc, crosswalks=cw, seed=seed, box=(-half, -half, half, half),
        wet=earth_stream.water_test(zones, waterways))
    stats["dressing"] += len(dress["at"]) + len(dress["roof"])
    stats["roads"] += len(roads)
    stats["buildings"] += len(buildings)
    stats["objects"] += len(objects)
    stats["zones"] += len(zones)
    stats["waterways"] += len(waterways)
    row = (f"{name}:{gx}:{gz}", clat, clon, biome.get("base_elevation_asl_m", 40.0), {
        "source": f"world_pack:{pack_name or name}", "biome_id": biome["id"], "buildings": buildings, "roads": roads,
        "zones": zones, "waterways": waterways, "world_objects": kept_objects, "flora": fl,
        "guardrails": gr,
        "crosswalks": cw, "parked_cars": pc, "traffic_lanes": tl, "dressing": dress})
    return row, (clat, clon, buildings, roads, tags_of)


# ---------------------------------------------------------------- the same, on several processors
_worker = {}


def _worker_start(staging_path, levels_path, tiles_dir, name, floor_m):
    import pickle
    import torch
    torch.set_num_threads(1)
    with open(levels_path, "rb") as f:
        levels = pickle.load(f)
    _worker.update(conn=sqlite3.connect(f"file:{Path(staging_path).as_posix()}?mode=ro", uri=True), levels=levels, name=name,
                   sampler=DemSampler(tiles_dir, zoom=12, device="cpu", offline=True, fallback=synthetic_grid, max_tiles=24, floor_m=floor_m))


def _worker_block(block):
    """All the cells of one block -> (rows for the pack, what `on_cell` is told of each, the counts)"""
    stats, rows, told = _no_stats(), [], []
    cells = {}
    for gx, gz, kind, body in _worker["conn"].execute(
            "SELECT gx, gz, kind, body FROM feat WHERE bx = ? AND bz = ? ORDER BY gx, gz, kind, rank", block):
        cells.setdefault((gx, gz), {k: [] for k in (KIND_OBJECT, KIND_ROAD, KIND_BUILDING, KIND_ZONE, KIND_WATERWAY)})[kind].append(body)
    for (gx, gz), got in cells.items():
        row, say = _cell_payload(gx, gz, got, _worker["name"], None, DEFAULT_LIMITS, _worker["levels"], stats, True)
        rows.append(row)
        told.append(say)
    grids = _worker["sampler"].sample_many([r[1:4] for r in rows])
    out = []
    for (key, clat, clon, _datum, payload), grid in zip(rows, grids):
        payload["elevation"] = grid
        out.append((key, clat, clon, pack_blob(payload)))
    stats["cells"] = len(out)
    stats["made_up_ground"] = sum(not g.get("is_real_dem") for g in grids)
    return out, told, stats


def assemble_parallel(staging_path, pack_conn, name, levels, tiles_dir, workers=8, on_cell=None, progress=None, floor_m=None):
    """`assemble_pack` with a block of cells to each of several processes; only this one writes. The elevation tiles
    must be in `tiles_dir` already."""
    import multiprocessing
    import pickle
    with sqlite3.connect(str(staging_path)) as conn:
        blocks = conn.execute("SELECT DISTINCT bx, bz FROM feat").fetchall()
    levels_path = Path(f"{staging_path}.levels")
    levels_path.write_bytes(pickle.dumps(levels))
    stats = {**_no_stats(), "made_up_ground": 0}
    try:
        with multiprocessing.get_context("spawn").Pool(workers, _worker_start, (str(staging_path), str(levels_path), str(tiles_dir), name, floor_m)) as pool:
            for n, (rows, told, got) in enumerate(pool.imap_unordered(_worker_block, blocks)):
                pack_conn.executemany("INSERT OR REPLACE INTO chunks(cell_key, lat, lon, payload_zlib) VALUES (?, ?, ?, ?)", rows)
                pack_conn.commit()
                for say in told if on_cell else ():
                    on_cell(*say)
                for k, v in got.items():
                    if k == "left_out":
                        for kk, vv in v.items():
                            stats[k][kk] += vv
                    elif v:
                        stats[k] += v
                if progress:
                    progress(n + 1, len(blocks), stats)
    finally:
        levels_path.unlink(missing_ok=True)
    stats["of"] = stats["cells"]
    return stats


def _water_levels(staging, sampler, keep=None, batch=1024, levels=None, finish=True):
    """How high every lake and river lies, from the ground of all the cells they are in (`water.Levels`). For a lake
    in two states, give the `levels` of the one to the other and `finish` with the last."""
    from . import water
    levels, waiting = levels or water.Levels(), {}

    def look():
        cells = list(waiting)
        for cell, grid in zip(cells, sampler.sample_many([(*cell_center(*c), 0.0) for c in cells])):
            if grid.get("is_real_dem"):
                levels.add(*cell, waiting[cell], grid["heights"])
        waiting.clear()

    for gx, gz, body in staging.conn.execute("SELECT gx, gz, body FROM feat WHERE kind = ? AND rank <= 0 ORDER BY bx, bz, gx, gz", (KIND_ZONE,)):
        if keep and not keep(gx, gz):
            continue
        zone = json.loads(body)
        if zone.get("kind") != "water" or "area" not in zone:
            continue
        if (gx, gz) not in waiting and len(waiting) >= batch:
            look()
        waiting.setdefault((gx, gz), []).append(zone)
    if waiting:
        look()
    if finish:
        levels.finish()
    return levels


def build_state_pack(pbf_path, name, db_path, sampler, work_dir=None, limits=None, progress=None):
    """A whole `.osm.pbf` into one pack file. The staging database is made beside the pack and removed afterwards."""
    t0 = time.perf_counter()
    stage_path = Path(work_dir or Path(db_path).parent) / f"{name}.staging.sqlite"
    if stage_path.exists():
        stage_path.unlink()
    staging = Staging(stage_path)
    try:
        read = read_osm_pbf(pbf_path, staging)
        t_read = time.perf_counter()
        centers = [cell_center(gx, gz) for gx, gz in staging.conn.execute("SELECT DISTINCT gx, gz FROM feat")]
        sampler.prefetch(centers)
        t_dem = time.perf_counter()
        conn = open_pack(db_path)
        stats = None
        try:
            stats = assemble_pack(staging, conn, name, sampler, limits=limits, progress=progress, total=len(centers))
            stats.update(read=read, dem=dict(sampler.stats), seconds={
                "read": round(t_read - t0, 1), "elevation_tiles": round(t_dem - t_read, 1),
                "assemble": round(time.perf_counter() - t_dem, 1), "all": round(time.perf_counter() - t0, 1)})
        finally:
            close_pack(conn, meta={"name": name, "built_at": time.time(), "stats": stats} if stats else None)
    finally:
        staging.close(remove=True)
    return stats


AREA_MAP_URLS = ("https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter")


def fetch_area(south, west, north, east, timeout=120.0):
    """Everything the builder reads, for one box of the map, in a single request -> the map's elements. A city is
    a few kilometres across: one request for it instead of one for each of its cells, which the map server turns
    away. Raises when no server answers."""
    from . import earth_stream
    box = f"({south:.5f},{west:.5f},{north:.5f},{east:.5f})"
    nodes = "".join(f'node["{k}"~"^({"|".join(sorted(v for kk, v in earth_stream.STREET_OBJECTS if kk == k))})$"]{box};'
                    for k in earth_stream.STREET_OBJECT_KEYS)
    land = "".join(f'way["{k}"~"^({"|".join(sorted(v for kk, v in earth_stream.LAND_TAGS if kk == k))})$"]{box};'
                   for k in earth_stream.LAND_KEYS)
    query = (f'[out:json][timeout:{int(timeout)}];(way["building"]{box};'
             f'way["highway"~"^({"|".join(ROAD_RANK)})$"]{box};'
             f'way["waterway"~"^({"|".join(WATERWAY_RANK)})$"]{box};{land}{nodes});out geom;')
    last = None
    for url in AREA_MAP_URLS:
        try:
            req = urllib.request.Request(url, data=urllib.parse.urlencode({"data": query}).encode("utf-8"),
                                         headers={"User-Agent": "Dispatch-TerraTwin-MegaWorld/2.0"})
            with urllib.request.urlopen(req, timeout=timeout + 15.0) as resp:
                return json.loads(resp.read().decode("utf-8", "replace")).get("elements") or []
        except Exception as e:                                  # the next server is asked
            last = e
    raise OSError(f"no map server answered for {box}: {last}")


def stage_elements(elements, staging):
    """Stage the elements of an area fetch, by the rules the map file of a state is read with."""
    for el in elements:
        tags = el.get("tags") or {}
        if el.get("type") == "node" and "lat" in el and "lon" in el:
            stage_node(staging, el.get("id"), tags.get, float(el["lat"]), float(el["lon"]))
        elif el.get("type") == "way" and el.get("geometry"):
            geom = el["geometry"]
            stage_way(staging, el.get("id"), tags.get,
                      lambda geom=geom: [(float(g["lat"]), float(g["lon"])) for g in geom if g and "lat" in g and "lon" in g])
    staging.finish()


def _city_from_the_map(city, db_path, sampler, limits=None, fetch=None):
    """One city into the cities pack from a single fetch of its whole area -> its counts. Raises when the map
    cannot be had, with the pack untouched."""
    olat, olon, rad = float(city["lat"]), float(city["lon"]), int(city.get("radius", 4))
    cgx, cgz = cell_of(olat, olon)[:2]
    dlat = (rad + 0.5) * CELL_M / M_PER_DEG_LAT
    dlon = (rad + 0.5) * CELL_M / (M_PER_DEG_LON * _cos(olat))
    elements = (fetch or fetch_area)(olat - dlat, olon - dlon, olat + dlat, olon + dlon)
    stage_path = Path(db_path).with_name(f"{city['id']}.staging.sqlite")
    if stage_path.exists():
        stage_path.unlink()
    staging = Staging(stage_path)
    try:
        stage_elements(elements, staging)

        def keep(gx, gz):
            return abs(gx - cgx) <= rad and abs(gz - cgz) <= rad

        centers = [cell_center(gx, gz) for gx, gz in staging.conn.execute("SELECT DISTINCT gx, gz FROM feat") if keep(gx, gz)]
        if not centers:
            raise OSError(f"the map has nothing for {city['name']}")
        sampler.prefetch(centers)
        conn = open_pack(db_path)
        try:
            stats = assemble_pack(staging, conn, city["id"], sampler, limits=limits, total=len(centers), keep=keep,
                                  pack_name="us_major_cities")
        finally:
            close_pack(conn, meta={"name": "us_major_cities", "built_at": time.time()})
    finally:
        staging.close(remove=True)
    return stats


def _city_made_up(city, db_path, sampler):
    """One city into the cities pack as the manager itself would show it with no map to hand: a made-up grid of
    streets on the real ground. -> the number of cells."""
    from . import earth_stream, megaworld_storage
    olat, olon, rad = float(city["lat"]), float(city["lon"]), int(city.get("radius", 4))
    world = {"geo_anchor": {"origin_lat": olat, "origin_lon": olon, "city": city["name"],
                            "sector_id": f"us-{city['id']}"}, "buildings": [], "city_props": []}
    chunks = [(dx, dz, earth_stream.stream_chunk(world, ix=dx, iz=dz, live_osm=False, delivery_mode="ultra"))
              for dx in range(-rad, rad + 1) for dz in range(-rad, rad + 1)]
    centers = [(c["center"]["lat"], c["center"]["lon"]) for _dx, _dz, c in chunks]
    sampler.prefetch(centers + [(olat, olon)])
    datum = sampler.sample_many([(olat, olon, None)])[0].get("base_asl_m", 18.0)
    grids = sampler.sample_many([(la, lo, datum) for la, lo in centers])
    rows = []
    for (dx, dz, chk), grid in zip(chunks, grids):
        cx, cz = chk["center"]["x"], chk["center"]["z"]
        rel = dict(megaworld_storage._shift_chunk_geom(chk, -cx, -cz))     # about its own middle
        rel["elevation"] = grid
        rel["geometry_source"] = chk.get("source") or ""       # the made-up grid: real streets found later win
        rel["source"] = "world_pack:us_major_cities"
        rows.append((f"{city['id']}:{dx}:{dz}", chk["center"]["lat"], chk["center"]["lon"], pack_blob(rel)))
    conn = open_pack(db_path)
    try:
        conn.executemany("INSERT OR REPLACE INTO chunks(cell_key, lat, lon, payload_zlib) VALUES (?, ?, ?, ?)", rows)
        conn.commit()
    finally:
        close_pack(conn, meta={"name": "us_major_cities", "built_at": time.time()})
    return len(rows)


def build_cities_pack(cities, db_path, sampler, done=None, live_osm=True, on_city=None, limits=None, fetch=None):
    """One pack for a list of cities: `{"id", "name", "lat", "lon", "radius"}` each, the radius in cells. A city
    is its real streets, buildings and land, fetched whole and cut into cells as a state is. Where the map cannot
    be had (or `live_osm` is off) the city is a made-up grid on the real ground, marked as such so that real
    streets found later take its place. A city in `done` is left alone; `on_city(city, count)` is called after
    each, with the pack closed, so that the caller can keep a copy and note it as done.
    -> {"cells", "real": [ids], "made_up": [ids], "left_out": {...}}"""
    done = set(done or [])
    out = {"cells": 0, "real": [], "made_up": [], "left_out": {}}
    for city in cities:
        if city["id"] in done:
            continue
        count = None
        if live_osm:
            try:
                stats = _city_from_the_map(city, db_path, sampler, limits=limits, fetch=fetch)
                count = stats["cells"]
                out["real"].append(city["id"])
                for what, n in stats["left_out"].items():
                    out["left_out"][what] = out["left_out"].get(what, 0) + n
            except (OSError, ValueError) as e:
                print(f"  {city['name']}: the map could not be had ({str(e)[:120]}); a made-up grid for now")
        if count is None:
            count = _city_made_up(city, db_path, sampler)
            out["made_up"].append(city["id"])
        out["cells"] += count
        if on_city:
            on_city(city, count)
    return out


ITEM_PALETTE = ["#38bdf8", "#f59e0b", "#4ade80", "#f472b6", "#a855f7", "#fb7185", "#facc15", "#2dd4bf"]
ITEM_DETAIL = 2             # 1 was a base, a body and a cap for every name; 2 shapes an item by what its name says it is
_DARK, _STEEL, _GLASS, _TYRE, _WHITE, _WOOD = "#1e293b", "#94a3b8", "#8ad4ff", "#11151d", "#f1f5f9", "#8b5a2b"
# What an item is, by a word of its name. The last word that names a kind decides ("ev scooter rack" is a rack).
ITEM_KINDS = (
    ("vehicle", ("car", "taxi", "cab", "truck", "pickup", "van", "bus", "suv", "sedan", "coupe", "jeep", "ambulance",
                 "limo", "cruiser", "wagon")),
    ("two_wheeler", ("scooter", "bike", "bicycle", "motorcycle", "motorbike", "moped")),
    ("booth", ("booth", "kiosk", "vending", "machine", "atm", "cabin", "toilet", "terminal")),
    ("stand", ("stand", "stall", "cart", "market", "bar", "counter", "grill")),
    ("fountain", ("fountain", "pond", "well", "birdbath")),
    ("rack", ("rack", "dock", "charger", "station", "hub", "locker", "lockers")),
    ("mast", ("beacon", "radar", "tower", "antenna", "mast", "pole", "lamp", "light", "lantern", "turbine", "flag")),
    ("cones", ("cone", "cones", "barrier", "barricade", "bollard", "bollards")),
    ("seat", ("bench", "seat", "table", "chair", "swing", "hammock")),
    ("planter", ("tree", "planter", "garden", "flower", "flowers", "bush", "palm", "cactus")),
    ("sign", ("sign", "billboard", "board", "banner", "screen", "clock")),
    ("statue", ("statue", "sculpture", "monument", "art", "obelisk", "totem")),
)


def item_kind(slug):
    """What kind of thing an item's name says it is -> one of ITEM_KINDS, or "crate"."""
    words = [w for w in str(slug).lower().replace("-", "_").split("_") if w]
    for word in reversed(words):
        for kind, names in ITEM_KINDS:
            if word in names:
                return kind
    return "crate"


def _part(shape, x, y, z, w, h, d, color, **more):
    """One part of an item: a box, cylinder, sphere or cone `w` wide, `h` high and `d` deep, its middle `y` above
    the ground, `x` to the side and `z` to the front. `roll_deg` lays a cylinder on its side (a wheel)."""
    out = {"shape": shape, "x": round(x, 2), "y": round(y, 2), "z": round(z, 2), "w": round(w, 2), "h": round(h, 2),
           "d": round(d, 2), "color": color, "metalness": 0.3, "roughness": 0.5}
    out.update(more)
    return out


def _wheel(x, z, dia=0.66, thick=0.24):
    return [_part("cylinder", x, dia / 2, z, dia, thick, dia, _TYRE, roll_deg=90, roughness=0.85, metalness=0.1),
            _part("cylinder", x + (0.02 if x > 0 else -0.02), dia / 2, z, dia * 0.5, thick, dia * 0.5, "#cbd5e1",
                  roll_deg=90, metalness=0.85, roughness=0.2)]


def _vehicle(slug, f, col):
    bed = "pickup" in slug
    tall = not bed and any(w in slug for w in ("van", "bus", "ambulance", "truck"))
    length = 10.5 if "bus" in slug else (5.6 if tall or bed else 4.4 + f(1) * 0.5)
    wide = 2.5 if "bus" in slug else 1.95 + f(2) * 0.2
    body_h = 0.75 if not tall else (2.3 if "bus" in slug else 1.7)
    if "taxi" in slug or "cab" in slug.split("_"):
        col = "#facc15"
    if "ambulance" in slug:
        col = _WHITE
    parts = [_part("box", 0, 0.42, 0, wide * 0.94, 0.2, length * 0.96, _TYRE, roughness=0.8),
             _part("box", 0, 0.5 + body_h / 2, 0, wide, body_h, length, col, metalness=0.7, roughness=0.22)]
    top = 0.5 + body_h
    if tall and not bed:                                        # a van or a bus: glass along its sides, a cab in front
        rows = max(2, int(length / 1.6))
        for k in range(rows):
            zc = -length / 2 + (k + 0.5) * (length / rows)
            for side in (-1, 1):
                parts.append(_part("box", side * (wide / 2 + 0.01), top - 0.55, zc, 0.04, 0.6, length / rows * 0.7, _GLASS,
                                   metalness=0.85, roughness=0.1))
        parts.append(_part("box", 0, top - 0.5, length / 2 + 0.01, wide * 0.86, 0.7, 0.04, _GLASS, metalness=0.85, roughness=0.1))
        parts.append(_part("box", 0, top + 0.06, 0, wide * 0.9, 0.12, length * 0.92, _WHITE, roughness=0.4))
        if "food" in slug or "taco" in slug or "ice" in slug:   # a hatch to serve from, with an awning
            parts.append(_part("box", wide / 2 + 0.45, top - 0.35, 0, 0.9, 0.08, length * 0.45, "#ef4444"))
            parts.append(_part("box", wide / 2 + 0.03, top - 0.85, 0, 0.06, 0.8, length * 0.42, _DARK))
    else:
        cab_len = length * (0.34 if bed else 0.5)
        cab_z = length * (0.12 if bed else -0.04)
        parts.append(_part("box", 0, top + 0.3, cab_z, wide * 0.88, 0.6, cab_len, _GLASS, metalness=0.85, roughness=0.1))
        parts.append(_part("box", 0, top + 0.64, cab_z, wide * 0.9, 0.09, cab_len * 0.96, col, metalness=0.7, roughness=0.22))
        for side in (-1, 1):
            for end in (-1, 1):                                 # the posts of the cabin
                parts.append(_part("box", side * wide * 0.43, top + 0.3, cab_z + end * cab_len * 0.48, 0.09, 0.6, 0.09, col,
                                   metalness=0.7, roughness=0.22))
        if bed:                                                 # the open bed of a pickup: a floor and three walls
            bz = -length * 0.27
            parts.append(_part("box", 0, top + 0.2, -length / 2 + 0.05, wide, 0.4, 0.1, col, metalness=0.7, roughness=0.22))
            for side in (-1, 1):
                parts.append(_part("box", side * (wide / 2 - 0.05), top + 0.2, bz, 0.1, 0.4, length * 0.42, col,
                                   metalness=0.7, roughness=0.22))
    for side in (-1, 1):
        for end in (-1, 1):
            parts += _wheel(side * (wide / 2 - 0.02), end * length * 0.31, dia=0.9 if "bus" in slug else 0.68)
        parts.append(_part("box", side * wide * 0.33, 0.78, length / 2 + 0.02, 0.36, 0.16, 0.06, "#fef9c3", emissive="#fde68a"))
        parts.append(_part("box", side * wide * 0.36, 0.82, -length / 2 - 0.02, 0.3, 0.14, 0.06, "#7f1d1d", emissive="#ef4444"))
        parts.append(_part("box", side * (wide / 2 + 0.12), top + 0.08, length * 0.2, 0.2, 0.12, 0.08, _DARK))
    parts.append(_part("box", 0, 0.5, length / 2 + 0.06, wide * 0.96, 0.22, 0.16, _DARK))
    parts.append(_part("box", 0, 0.5, -length / 2 - 0.06, wide * 0.96, 0.22, 0.16, _DARK))
    parts.append(_part("box", 0, 0.62, -length / 2 - 0.15, 0.5, 0.14, 0.02, _WHITE))
    if "taxi" in slug or "cab" in slug.split("_"):
        parts.append(_part("box", 0, top + 0.78, cab_z if not tall else 0, 0.6, 0.18, 0.24, "#fef08a", emissive="#facc15"))
    if "police" in slug or "cruiser" in slug or "ambulance" in slug:
        for side, lamp in ((-1, "#ef4444"), (1, "#3b82f6")):
            parts.append(_part("box", side * 0.3, top + (0.2 if tall else 0.76), 0 if tall else cab_z, 0.5, 0.14, 0.24, lamp, emissive=lamp))
    return parts


def _two_wheeler(slug, f, col):
    motor = "motor" in slug or "moped" in slug
    base = 1.25 if not motor else 1.5
    parts = []
    for end in (-1, 1):
        parts += _wheel(0, end * base / 2, dia=0.62 if motor else (0.26 if "scooter" in slug else 0.66),
                        thick=0.16 if motor else 0.06)
    wheel_r = parts[0]["w"] / 2
    deck_y = wheel_r + (0.3 if motor else 0.05)
    parts.append(_part("box", 0, deck_y, 0, 0.16 if not motor else 0.3, 0.08 if not motor else 0.34, base * 0.9, col,
                       metalness=0.6, roughness=0.3))
    parts.append(_part("cylinder", 0, deck_y + 0.5, base / 2 - 0.05, 0.06, 1.0, 0.06, _STEEL, metalness=0.8, roughness=0.25))
    parts.append(_part("box", 0, deck_y + 1.0, base / 2 - 0.05, 0.56, 0.05, 0.05, _DARK))
    for side in (-1, 1):
        parts.append(_part("box", side * 0.26, deck_y + 1.0, base / 2 - 0.05, 0.1, 0.07, 0.07, _TYRE))
    parts.append(_part("box", 0, deck_y + 0.86, base / 2 + 0.03, 0.12, 0.1, 0.05, "#fef9c3", emissive="#fde68a"))
    parts.append(_part("box", 0, wheel_r + 0.2, -base / 2 - 0.06, 0.1, 0.06, 0.04, "#7f1d1d", emissive="#ef4444"))
    if motor or "bike" in slug or "bicycle" in slug:
        parts.append(_part("box", 0, deck_y + (0.34 if motor else 0.62), -base * 0.16, 0.24, 0.08, 0.46, _DARK, roughness=0.8))
        parts.append(_part("cylinder", 0, deck_y + 0.3, -base * 0.16, 0.05, 0.6, 0.05, _STEEL, metalness=0.8, roughness=0.25))
    parts.append(_part("box", 0.12, 0.16, -base * 0.05, 0.04, 0.32, 0.04, _STEEL))      # its stand
    return parts


def _booth(slug, f, col):
    w, d, h = 1.1 + f(1) * 0.3, 1.1 + f(2) * 0.3, 2.3 + f(3) * 0.3
    machine = any(k in slug for k in ("vending", "machine", "atm", "terminal"))
    parts = [_part("box", 0, 0.06, 0, w + 0.14, 0.12, d + 0.14, "#475569", roughness=0.8)]
    if machine:                                                 # a cabinet with a lit front, a slot and a tray
        parts.append(_part("box", 0, 0.12 + h / 2, 0, w, h, d * 0.8, col, metalness=0.5, roughness=0.35))
        parts.append(_part("box", -w * 0.12, 0.12 + h * 0.6, d * 0.4 + 0.01, w * 0.62, h * 0.55, 0.04, "#0f172a", emissive=col))
        for row in range(3):
            parts.append(_part("box", -w * 0.12, 0.12 + h * (0.42 + row * 0.17), d * 0.4 + 0.03, w * 0.56, 0.03, 0.03, _STEEL))
        parts.append(_part("box", w * 0.33, 0.12 + h * 0.62, d * 0.4 + 0.02, w * 0.2, h * 0.28, 0.04, _DARK))
        parts.append(_part("box", w * 0.33, 0.12 + h * 0.66, d * 0.4 + 0.045, w * 0.12, 0.1, 0.02, "#22c55e", emissive="#22c55e"))
        parts.append(_part("box", w * 0.33, 0.12 + h * 0.5, d * 0.4 + 0.045, w * 0.1, 0.03, 0.02, _TYRE))
        parts.append(_part("box", -w * 0.12, 0.12 + h * 0.16, d * 0.4 + 0.02, w * 0.6, h * 0.12, 0.05, _TYRE))
        parts.append(_part("box", 0, 0.12 + h + 0.08, 0, w * 1.02, 0.16, d * 0.84, _DARK))
        parts.append(_part("box", 0, 0.12 + h + 0.08, d * 0.42, w * 0.9, 0.12, 0.03, _WHITE, emissive=col))
        return parts
    for sx in (-1, 1):
        for sz in (-1, 1):
            parts.append(_part("box", sx * w / 2, 0.12 + h / 2, sz * d / 2, 0.09, h, 0.09, col, metalness=0.6, roughness=0.3))
    for sx in (-1, 1):                                          # glass at the sides and the back; the front is the door
        parts.append(_part("box", sx * w / 2, 0.12 + h * 0.55, 0, 0.03, h * 0.82, d * 0.88, _GLASS, metalness=0.85, roughness=0.1))
    parts.append(_part("box", 0, 0.12 + h * 0.55, -d / 2, w * 0.88, h * 0.82, 0.03, _GLASS, metalness=0.85, roughness=0.1))
    parts.append(_part("box", w * 0.2, 0.12 + h * 0.55, d / 2, w * 0.5, h * 0.82, 0.03, _GLASS, metalness=0.85, roughness=0.1))
    parts.append(_part("box", -w * 0.06, 0.12 + h * 0.5, d / 2 + 0.03, 0.04, 0.3, 0.04, _STEEL, metalness=0.85))
    parts.append(_part("box", 0, 0.12 + h + 0.1, 0, w + 0.2, 0.2, d + 0.2, col, metalness=0.5, roughness=0.3))
    parts.append(_part("box", 0, 0.12 + h + 0.1, d / 2 + 0.11, w * 0.8, 0.14, 0.03, _WHITE, emissive="#fde68a"))
    parts.append(_part("box", 0, 0.12 + h * 0.56, -d / 2 + 0.14, w * 0.34, 0.5, 0.16, _DARK))       # what is used inside
    parts.append(_part("box", 0, 0.12 + h * 0.4, -d / 2 + 0.18, w * 0.5, 0.04, 0.26, _STEEL))
    return parts


def _stand(slug, f, col):
    w, d = 2.4 + f(1) * 0.8, 1.5 + f(2) * 0.4
    cart = "cart" in slug
    lift = 0.5 if cart else 0.0
    parts = [_part("box", 0, lift + 0.5, 0, w, 1.0, d, _WOOD if not cart else col, roughness=0.7),
             _part("box", 0, lift + 1.04, 0, w + 0.16, 0.08, d + 0.2, _WHITE, roughness=0.35),
             _part("box", 0, lift + 0.55, d / 2 + 0.01, w * 0.9, 0.5, 0.03, col)]
    if cart:
        for side in (-1, 1):
            parts += _wheel(side * (w / 2 - 0.1), -d * 0.2, dia=0.9, thick=0.1)
        parts.append(_part("box", 0, 0.25, d * 0.42, 0.08, 0.5, 0.08, _DARK))
        parts.append(_part("box", 0, lift + 0.95, -d / 2 - 0.3, w * 0.7, 0.05, 0.05, _STEEL))
    for sx in (-1, 1):
        for sz in (-1, 1):
            parts.append(_part("cylinder", sx * (w / 2 - 0.06), lift + 1.75, sz * (d / 2 - 0.06), 0.06, 1.5, 0.06, _STEEL, metalness=0.8))
    stripes = 5
    for k in range(stripes):                                    # a striped awning
        parts.append(_part("box", -w / 2 - 0.15 + (k + 0.5) * (w + 0.3) / stripes, lift + 2.56, 0.1, (w + 0.3) / stripes, 0.1,
                           d + 0.6, col if k % 2 == 0 else _WHITE, roughness=0.8))
    parts.append(_part("box", 0, lift + 2.4, d / 2 + 0.4, w + 0.3, 0.26, 0.04, col))
    parts.append(_part("box", -w * 0.3, lift + 1.9, -d / 2 + 0.03, w * 0.34, 0.6, 0.04, _DARK, emissive="#fde68a"))
    for k in range(3):                                          # what is on the counter
        parts.append(_part("cylinder", -w * 0.3 + k * w * 0.3, lift + 1.2, d * 0.15, 0.22, 0.24, 0.22,
                           ("#ef4444", "#facc15", "#22c55e")[k], roughness=0.6))
    parts.append(_part("box", w * 0.32, lift + 1.2, -d * 0.2, 0.4, 0.24, 0.34, _STEEL, metalness=0.8, roughness=0.25))
    return parts


def _fountain(slug, f, col):
    r = 1.8 + f(1) * 0.9
    water = "#38bdf8"
    parts = [_part("cylinder", 0, 0.1, 0, r * 2 + 0.5, 0.2, r * 2 + 0.5, "#94a3b8", roughness=0.85),
             _part("cylinder", 0, 0.4, 0, r * 2, 0.5, r * 2, "#cbd5e1", roughness=0.7),
             _part("cylinder", 0, 0.62, 0, r * 2 - 0.3, 0.08, r * 2 - 0.3, water, emissive="#0ea5e9", metalness=0.6, roughness=0.12),
             _part("cylinder", 0, 1.1, 0, 0.5, 1.2, 0.7, "#cbd5e1", roughness=0.7),
             _part("cylinder", 0, 1.78, 0, r * 0.95, 0.16, 0.5, "#cbd5e1", roughness=0.7),
             _part("cylinder", 0, 1.88, 0, r * 0.85, 0.06, r * 0.85, water, emissive="#0ea5e9", metalness=0.6, roughness=0.12),
             _part("cylinder", 0, 2.3, 0, 0.26, 0.8, 0.36, "#cbd5e1", roughness=0.7),
             _part("cylinder", 0, 2.76, 0, r * 0.45, 0.12, 0.26, "#cbd5e1", roughness=0.7),
             _part("sphere", 0, 3.0, 0, 0.36, 0.36, 0.36, col, metalness=0.7, roughness=0.25),
             _part("cylinder", 0, 3.5, 0, 0.08, 0.7, 0.14, water, emissive="#7dd3fc")]
    for k in range(6):                                          # jets round the basin, and stones on its rim
        ang = k * math.pi / 3
        parts.append(_part("cylinder", math.cos(ang) * r * 0.62, 0.95, math.sin(ang) * r * 0.62, 0.05, 0.6, 0.1, water, emissive="#7dd3fc"))
        parts.append(_part("sphere", math.cos(ang + 0.5) * (r + 0.02), 0.7, math.sin(ang + 0.5) * (r + 0.02), 0.24, 0.2, 0.24, "#e2e8f0"))
    return parts


def _rack(slug, f, col):
    units = 3 + int(f(1) * 3)
    span = units * 0.95
    d = 1.6
    parts = [_part("box", 0, 0.06, 0, span + 0.5, 0.12, d + 0.3, "#475569", roughness=0.85)]
    for k in range(units):
        x = -span / 2 + (k + 0.5) * span / units
        if any(w in slug for w in ("dock", "charger", "station", "hub", "locker")):    # a post with a lit head, and a pad
            parts.append(_part("box", x, 0.75, -d * 0.3, 0.26, 1.3, 0.22, col, metalness=0.55, roughness=0.3))
            parts.append(_part("box", x, 1.18, -d * 0.3 + 0.12, 0.18, 0.26, 0.02, "#0f172a", emissive="#22c55e"))
            parts.append(_part("cylinder", x, 0.14, d * 0.12, 0.7, 0.05, 0.7, _DARK, emissive=col))
            parts.append(_part("box", x + 0.16, 0.6, -d * 0.3 + 0.13, 0.05, 0.5, 0.05, _TYRE))
        else:                                                   # a hoop to lean a bike or a scooter on
            parts.append(_part("box", x - 0.3, 0.5, 0, 0.05, 0.76, 0.05, _STEEL, metalness=0.85))
            parts.append(_part("box", x + 0.3, 0.5, 0, 0.05, 0.76, 0.05, _STEEL, metalness=0.85))
            parts.append(_part("box", x, 0.9, 0, 0.65, 0.05, 0.05, _STEEL, metalness=0.85))
    if "scooter" in slug or "bike" in slug:                     # one or two of them standing in it
        for k in range(0, units, 2):
            x = -span / 2 + (k + 0.5) * span / units
            parts.append(_part("box", x, 0.2, 0.25, 0.12, 0.06, 0.9, col, metalness=0.6))
            parts.append(_part("cylinder", x, 0.65, 0.66, 0.05, 0.9, 0.05, _DARK))
            parts.append(_part("box", x, 1.1, 0.66, 0.42, 0.04, 0.04, _DARK))
            for end in (-0.18, 0.68):
                parts.append(_part("cylinder", x, 0.13, end, 0.24, 0.05, 0.24, _TYRE, roll_deg=90))
    for sx in (-1, 1):
        parts.append(_part("cylinder", sx * (span / 2 + 0.1), 1.3, -d * 0.45, 0.08, 2.4, 0.08, _STEEL, metalness=0.8))
    roof = "#0f172a" if "solar" in slug else col                # a roof over it; solar panels on that, when it is solar
    parts.append(_part("box", 0, 2.56, -d * 0.1, span + 0.6, 0.08, d + 0.3, roof, metalness=0.5, roughness=0.3))
    if "solar" in slug:
        for k in range(units):
            parts.append(_part("box", -span / 2 + (k + 0.5) * span / units, 2.62, -d * 0.1, span / units - 0.08, 0.03, d + 0.1,
                               "#1d4ed8", metalness=0.85, roughness=0.15))
    if "drone" in slug:                                         # a drone on the first pad: a body and four rotors
        x = -span / 2 + 0.5 * span / units
        parts.append(_part("box", x, 0.3, d * 0.12, 0.3, 0.1, 0.3, _WHITE))
        for sx in (-1, 1):
            for sz in (-1, 1):
                parts.append(_part("cylinder", x + sx * 0.24, 0.36, d * 0.12 + sz * 0.24, 0.26, 0.02, 0.26, _DARK))
    parts.append(_part("box", span / 2 + 0.1, 1.9, -d * 0.45 + 0.06, 0.5, 0.36, 0.04, _WHITE, emissive=col))
    return parts


def _mast(slug, f, col):
    h = 5.0 + f(1) * 3.0
    lamp = any(w in slug for w in ("lamp", "light", "lantern"))
    parts = [_part("cylinder", 0, 0.15, 0, 1.1, 0.3, 1.3, "#475569", roughness=0.85),
             _part("box", 0.34, 0.55, 0, 0.3, 0.5, 0.26, _STEEL, metalness=0.7),
             _part("cylinder", 0, 0.3 + h / 2, 0, 0.14, h, 0.24, _STEEL, metalness=0.8, roughness=0.25)]
    top = 0.3 + h
    for k in range(3):                                          # bands up the mast
        parts.append(_part("cylinder", 0, 0.3 + h * (0.25 + k * 0.25), 0, 0.28, 0.08, 0.28, col))
    if lamp:
        parts.append(_part("box", 0.7, top - 0.1, 0, 1.4, 0.08, 0.1, _STEEL, metalness=0.8))
        parts.append(_part("box", 1.3, top - 0.2, 0, 0.6, 0.14, 0.3, _DARK))
        parts.append(_part("box", 1.3, top - 0.28, 0, 0.5, 0.04, 0.24, "#fef9c3", emissive="#fde68a"))
    elif "turbine" in slug:
        parts.append(_part("box", 0, top, 0.2, 0.4, 0.4, 1.0, _WHITE))
        for k in range(3):
            parts.append(_part("box", math.sin(k * 2.094) * 1.2, top + math.cos(k * 2.094) * 1.2, 0.74, 0.16, 2.4, 0.05, _WHITE,
                               roll_deg=-math.degrees(k * 2.094)))
    elif "flag" in slug:
        parts.append(_part("box", 0.75, top - 0.45, 0, 1.5, 0.9, 0.03, col))
        parts.append(_part("sphere", 0, top + 0.08, 0, 0.2, 0.2, 0.2, "#facc15", metalness=0.8))
    else:                                                       # a platform with a dish or aerials, and a light on top
        parts.append(_part("cylinder", 0, top, 0, 1.2, 0.1, 1.2, _DARK))
        for k in range(4):
            parts.append(_part("box", math.cos(k * 1.571) * 0.56, top + 0.3, math.sin(k * 1.571) * 0.56, 0.04, 0.5, 0.04, _STEEL))
        if "radar" in slug or "dish" in slug or "weather" in slug:
            parts.append(_part("cone", 0.2, top + 0.75, 0, 1.3, 0.5, 1.3, _WHITE, roll_deg=-55))
            parts.append(_part("cylinder", 0, top + 0.4, 0, 0.12, 0.6, 0.12, _STEEL))
        else:
            for k in range(3):
                parts.append(_part("cylinder", math.cos(k * 2.094) * 0.3, top + 0.8, math.sin(k * 2.094) * 0.3, 0.04, 1.5, 0.04, _STEEL))
        parts.append(_part("cylinder", 0, top + 1.2, 0, 0.06, 1.4, 0.08, _STEEL, metalness=0.8))
        parts.append(_part("sphere", 0, top + 1.98, 0, 0.26, 0.26, 0.26, "#fca5a5", emissive="#ef4444"))
    return parts


def _cones(slug, f, col):
    count = 5 + int(f(1) * 3)
    parts = []
    for k in range(count):
        ang = k * 2.4 + f(k + 2)
        rad = 0.5 + (k % 3) * 0.55
        x, z = math.cos(ang) * rad, math.sin(ang) * rad
        if "barrier" in slug or "barricade" in slug:
            parts.append(_part("box", x, 0.45, z, 1.4, 0.9, 0.4, "#f97316" if k % 2 == 0 else _WHITE, rot_deg=round(math.degrees(ang))))
            parts.append(_part("box", x, 0.95, z, 0.2, 0.12, 0.2, "#fde047", emissive="#f59e0b"))
        elif "bollard" in slug:
            parts.append(_part("cylinder", x, 0.5, z, 0.2, 1.0, 0.24, _DARK))
            parts.append(_part("cylinder", x, 0.86, z, 0.22, 0.1, 0.22, "#fde047", emissive="#f59e0b"))
        else:
            parts.append(_part("box", x, 0.03, z, 0.46, 0.06, 0.46, _TYRE))
            parts.append(_part("cone", x, 0.4, z, 0.36, 0.7, 0.36, "#f97316", roughness=0.6))
            parts.append(_part("cylinder", x, 0.42, z, 0.2, 0.12, 0.24, _WHITE))
    return parts


def _seat(slug, f, col):
    if "table" in slug:                                         # a picnic table: a top, two benches, two frames
        parts = [_part("box", 0, 0.76, 0, 1.9, 0.07, 0.8, _WOOD, roughness=0.8)]
        for side in (-1, 1):
            parts.append(_part("box", 0, 0.45, side * 0.72, 1.9, 0.06, 0.3, _WOOD, roughness=0.8))
            parts.append(_part("box", side * 0.75, 0.38, 0, 0.08, 0.76, 1.5, _DARK))
            parts.append(_part("box", side * 0.75, 0.42, 0, 0.08, 0.06, 1.7, _DARK))
        if "umbrella" in slug or "parasol" in slug:
            parts.append(_part("cylinder", 0, 1.6, 0, 0.05, 1.7, 0.05, _STEEL))
            parts.append(_part("cone", 0, 2.5, 0, 2.4, 0.5, 2.4, col))
        return parts
    w = 1.7 + f(1) * 0.4
    parts = []
    for k in range(4):                                          # the slats of the seat and of the back
        parts.append(_part("box", 0, 0.46, -0.16 + k * 0.11, w, 0.04, 0.09, _WOOD, roughness=0.8))
    for k in range(3):
        parts.append(_part("box", 0, 0.62 + k * 0.13, -0.27, w, 0.1, 0.04, _WOOD, roughness=0.8))
    for side in (-1, 1):
        parts.append(_part("box", side * (w / 2 - 0.1), 0.23, 0, 0.07, 0.46, 0.5, _DARK))
        parts.append(_part("box", side * (w / 2 - 0.1), 0.7, -0.27, 0.07, 0.5, 0.06, _DARK))
        parts.append(_part("box", side * (w / 2 - 0.1), 0.66, 0, 0.07, 0.05, 0.5, _DARK))
    return parts


def _planter(slug, f, col):
    w = 1.3 + f(1) * 0.6
    parts = [_part("box", 0, 0.3, 0, w, 0.6, w, "#78716c", roughness=0.9),
             _part("box", 0, 0.62, 0, w + 0.1, 0.06, w + 0.1, "#57534e", roughness=0.9),
             _part("box", 0, 0.6, 0, w - 0.14, 0.06, w - 0.14, "#3f2d1c", roughness=1.0)]
    if "cactus" in slug:
        parts.append(_part("cylinder", 0, 1.5, 0, 0.36, 1.8, 0.4, "#15803d", roughness=0.8))
        parts.append(_part("cylinder", 0.34, 1.6, 0, 0.2, 0.7, 0.2, "#15803d", roughness=0.8))
        parts.append(_part("cylinder", -0.34, 1.3, 0, 0.2, 0.6, 0.2, "#15803d", roughness=0.8))
    elif any(k in slug for k in ("flower", "garden", "bush")):
        for k in range(7):
            ang = k * 0.9
            parts.append(_part("sphere", math.cos(ang) * w * 0.26, 0.84, math.sin(ang) * w * 0.26, 0.44, 0.4, 0.44, "#16a34a", roughness=0.9))
            parts.append(_part("sphere", math.cos(ang) * w * 0.26, 1.04, math.sin(ang) * w * 0.26, 0.16, 0.16, 0.16,
                               ITEM_PALETTE[k % len(ITEM_PALETTE)]))
    else:
        tall = 3.2 + f(2) * 1.6
        parts.append(_part("cylinder", 0, 0.6 + tall / 2, 0, 0.2, tall, 0.32, "#5b4636", roughness=0.9))
        if "palm" in slug:
            for k in range(7):
                ang = k * 0.898
                parts.append(_part("box", math.cos(ang) * 0.9, 0.6 + tall + 0.05, math.sin(ang) * 0.9, 1.9, 0.06, 0.36, "#15803d",
                                   rot_deg=round(-math.degrees(ang))))
            parts.append(_part("sphere", 0, 0.6 + tall, 0, 0.4, 0.4, 0.4, "#854d0e"))
        else:
            for k, (dx, dy, dz, size) in enumerate(((0, 0.3, 0, 2.2), (0.6, 0, 0.3, 1.5), (-0.5, 0.1, -0.4, 1.6), (0.1, 0.9, -0.2, 1.4))):
                parts.append(_part("sphere", dx, 0.6 + tall + dy, dz, size, size * 0.85, size, "#15803d" if k % 2 == 0 else "#16a34a", roughness=0.9))
    return parts


def _sign(slug, f, col):
    big = "billboard" in slug or "screen" in slug
    w, h = (6.0, 3.0) if big else (1.8 + f(1) * 0.8, 1.1 + f(2) * 0.4)
    stand = 5.0 if big else 2.2
    parts = []
    for side in ((-1, 1) if big else (0,)):
        parts.append(_part("cylinder", side * w * 0.3, stand / 2, 0, 0.2 if big else 0.1, stand, 0.26 if big else 0.12, _STEEL, metalness=0.8))
        parts.append(_part("cylinder", side * w * 0.3, 0.08, 0, 0.7, 0.16, 0.7, "#475569"))
    parts.append(_part("box", 0, stand + h / 2, 0, w + 0.2, h + 0.2, 0.16, _DARK))
    parts.append(_part("box", 0, stand + h / 2, 0.09, w, h, 0.03, col, emissive=col))
    parts.append(_part("box", 0, stand + h * 0.72, 0.11, w * 0.8, h * 0.14, 0.02, _WHITE, emissive="#ffffff"))
    parts.append(_part("box", 0, stand + h * 0.42, 0.11, w * 0.6, h * 0.08, 0.02, _WHITE))
    parts.append(_part("box", 0, stand + h * 0.26, 0.11, w * 0.5, h * 0.08, 0.02, _WHITE))
    if "clock" in slug:
        parts.append(_part("cylinder", 0, stand + h / 2, 0.12, min(w, h) * 0.8, 0.03, min(w, h) * 0.8, _WHITE, roll_deg=0, tilt_deg=90))
    for k in range(3 if big else 1):                            # lamps that light it
        parts.append(_part("box", (k - (1 if big else 0)) * w * 0.3, stand - 0.1, 0.5, 0.3, 0.1, 0.16, _DARK, emissive="#fde68a"))
        parts.append(_part("box", (k - (1 if big else 0)) * w * 0.3, stand - 0.06, 0.26, 0.04, 0.04, 0.5, _STEEL))
    return parts


def _statue(slug, f, col):
    parts = [_part("box", 0, 0.15, 0, 2.2, 0.3, 2.2, "#94a3b8", roughness=0.85),
             _part("box", 0, 0.75, 0, 1.5, 0.9, 1.5, "#cbd5e1", roughness=0.75),
             _part("box", 0, 1.26, 0, 1.7, 0.12, 1.7, "#94a3b8", roughness=0.85),
             _part("box", 0, 0.8, 0.76, 0.9, 0.4, 0.03, "#a16207", metalness=0.8)]
    if "obelisk" in slug or "monument" in slug or "totem" in slug:
        parts.append(_part("cylinder", 0, 3.6, 0, 0.5, 4.6, 0.9, "#e2e8f0", roughness=0.7))
        parts.append(_part("cone", 0, 6.2, 0, 0.5, 0.6, 0.5, col, metalness=0.8))
    else:                                                       # a figure: legs, a body, arms, a head, something held up
        for side in (-1, 1):
            parts.append(_part("cylinder", side * 0.2, 1.82, 0, 0.2, 1.0, 0.24, col, metalness=0.8, roughness=0.3))
            parts.append(_part("cylinder", side * 0.46, 2.9, 0, 0.14, 0.9, 0.16, col, metalness=0.8, roughness=0.3,
                               roll_deg=-side * (20 if side < 0 else 140)))
        parts.append(_part("cylinder", 0, 2.8, 0, 0.5, 1.0, 0.6, col, metalness=0.8, roughness=0.3))
        parts.append(_part("sphere", 0, 3.56, 0, 0.42, 0.46, 0.42, col, metalness=0.8, roughness=0.3))
        parts.append(_part("sphere", 0.86, 3.5, 0, 0.3, 0.3, 0.3, "#fde047", emissive="#f59e0b"))
    return parts


def _crate(slug, f, col):
    w, h, d = 1.2 + f(1) * 1.6, 1.3 + f(2) * 1.4, 1.2 + f(3) * 1.2
    parts = [_part("box", 0, 0.1, 0, w * 1.06, 0.2, d * 1.06, "#334155", metalness=0.6, roughness=0.4),
             _part("box", 0, 0.2 + h / 2, 0, w, h, d, col, metalness=0.35, roughness=0.45)]
    for k in range(3):                                          # bands round it, a lit panel, vents, a cap with a light
        parts.append(_part("box", 0, 0.2 + h * (0.2 + k * 0.3), 0, w * 1.02, 0.06, d * 1.02, _DARK))
    parts.append(_part("box", 0, 0.2 + h * 0.62, d / 2 + 0.02, w * 0.6, h * 0.3, 0.03, "#0f172a", emissive=col))
    for k in range(4):
        parts.append(_part("box", -w * 0.24 + k * w * 0.16, 0.2 + h * 0.22, d / 2 + 0.02, w * 0.1, h * 0.16, 0.02, _TYRE))
    for sx in (-1, 1):
        for sz in (-1, 1):
            parts.append(_part("box", sx * w * 0.44, 0.05, sz * d * 0.44, 0.16, 0.1, 0.16, _TYRE))
    cap = min(w, d) * 0.55
    parts.append(_part("cylinder", 0, 0.2 + h + 0.14, 0, cap, 0.28, cap, "#e2e8f0", emissive=col, metalness=0.4, roughness=0.2))
    parts.append(_part("sphere", 0, 0.2 + h + 0.36, 0, 0.2, 0.2, 0.2, "#fde047", emissive="#f59e0b"))
    return parts


_ITEM_BUILDERS = {"vehicle": _vehicle, "two_wheeler": _two_wheeler, "booth": _booth, "stand": _stand,
                  "fountain": _fountain, "rack": _rack, "mast": _mast, "cones": _cones, "seat": _seat,
                  "planter": _planter, "sign": _sign, "statue": _statue, "crate": _crate}


def item_blueprint(spec, idx, pack_name="custom_agent_items", built_by="Dispatch"):
    """A placeable item from a name, shaped by what the name says it is (`item_kind`): a taxi has a body, a cabin,
    wheels and lights; a fountain a basin, bowls and jets. Its sizes and colour come from the name alone, so the
    same name always gives the same item. Plain arithmetic: no graphics card, no network."""
    import hashlib
    slug, label = spec["slug"], spec["label"]
    h = int(hashlib.sha1(slug.encode("utf-8")).hexdigest()[:8], 16)

    def f(n):                                                   # a number from 0 to 1 that is this name's own
        return int(hashlib.sha1(f"{slug}/{n}".encode("utf-8")).hexdigest()[:6], 16) / 16777215.0

    col = ITEM_PALETTE[(h + idx) % len(ITEM_PALETTE)]
    kind = item_kind(slug)
    parts = _ITEM_BUILDERS[kind](slug, f, col)

    def across_up(p):                                           # a part laid on its side is as wide as it was high
        return (p["h"], p["w"]) if abs(p.get("roll_deg") or 0) == 90 else (p["w"], max(p["h"], p["w"] if p.get("roll_deg") else 0))

    xs = [(p["x"] - across_up(p)[0] / 2, p["x"] + across_up(p)[0] / 2) for p in parts]
    zs = [(p["z"] - p["d"] / 2, p["z"] + p["d"] / 2) for p in parts]
    w_m = round(max(b for _a, b in xs) - min(a for a, _b in xs), 2)
    d_m = round(max(b for _a, b in zs) - min(a for a, _b in zs), 2)
    h_m = round(max(p["y"] + across_up(p)[1] / 2 for p in parts), 2)
    ang, rad = idx * 0.85, 26.0 + (idx % 5) * 9.0
    return {"id": f"itm-{slug[:18]}-{h % 9999:04d}", "kind": "custom_item_pack", "slug": slug, "label": label,
            "emoji": "\U0001f9e9", "pack_name": pack_name, "item_kind": kind, "detail": ITEM_DETAIL, "width_m": w_m,
            "height_m": h_m, "depth_m": d_m, "color": col, "parts": parts, "x": round(math.cos(ang) * rad, 1),
            "z": round(math.sin(ang) * rad, 1), "built_by": built_by}


def item_pack_doc(job, built_by="Dispatch"):
    """The whole answer for an item-pack job, in the shape `spaice_sync.pull_colab_outputs` reads."""
    name = job.get("pack_name", "custom_agent_items")
    items = [item_blueprint(sp, i, pack_name=name, built_by=built_by) for i, sp in enumerate(job.get("items") or [])]
    return {"job_id": job["job_id"], "pack_name": name, "generated_at": time.time(), "gpu_device": built_by,
            "item_pack": items, "city_props": items}


def copy_when_whole(src, dst):
    """Copy a finished pack to where it is fetched from (Drive), under another name until all of it is there, so
    that a copy cut short is never taken for a pack."""
    import shutil
    dst = Path(dst)
    tmp = dst.with_name(dst.name + ".part")
    shutil.copy2(src, tmp)
    os.replace(tmp, dst)
    return dst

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
import urllib.request
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PACK_VERSION = 2            # 1 was the notebooks' own builder, whose grid kept about one thing in fifty
CELL_M = 320.0
M_PER_DEG_LAT = 111132.0
M_PER_DEG_LON = 111412.0
SUBS = 16
TILE_PX = 256
DEM_URL = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"

KIND_OBJECT, KIND_ROAD, KIND_BUILDING = 0, 1, 2
DEFAULT_LIMITS = {"roads": 24, "buildings": 45, "objects": 60, "road_points": 40, "footprint_points": 12}
ROAD_RANK = {"motorway": 0, "trunk": 0, "motorway_link": 1, "trunk_link": 1, "primary": 1, "primary_link": 2,
             "secondary": 2, "secondary_link": 3, "tertiary": 3, "tertiary_link": 4, "unclassified": 4,
             "residential": 4, "living_street": 5, "service": 6, "pedestrian": 6, "footway": 7, "cycleway": 7,
             "path": 8, "track": 8, "steps": 8}
NODE_HIGHWAYS = ("traffic_signals", "stop", "give_way", "street_lamp", "crossing", "bus_stop")
OSM_KEYS = ("highway", "building", "emergency", "natural")     # the only tags anything here is read from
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
        self.counts = {"objects": 0, "roads": 0, "road_pieces": 0, "buildings": 0}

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

    def add_object(self, lat, lon, kind, label):
        gx, gz, clat, clon = cell_of(lat, lon)
        x, z = to_local(lat, lon, clat, clon)
        self._add(gx, gz, KIND_OBJECT, 0.0, {"kind": kind, "x": x, "z": z, "label": label})
        self.counts["objects"] += 1

    def add_road(self, way_id, highway, pts_ll, max_points=DEFAULT_LIMITS["road_points"]):
        if len(pts_ll) < 2:
            return
        width = 13.0 if highway in ("motorway", "trunk", "primary") else (10.0 if highway in ("secondary", "tertiary") else 7.5)
        rank = float(ROAD_RANK.get(highway, 6))
        for n, ((gx, gz), run) in enumerate(split_line_by_cell(pts_ll)):
            clat, clon = cell_center(gx, gz)
            pts = [list(to_local(la, lo, clat, clon)) for la, lo in thin(run, max_points)]
            self._add(gx, gz, KIND_ROAD, rank, {"id": f"w{way_id}" + (f".{n}" if n else ""), "highway": highway,
                                                "width_m": width, "points": pts})
            self.counts["road_pieces"] += 1
        self.counts["roads"] += 1

    def add_building(self, way_id, tag, levels_tag, pts_ll, max_points=DEFAULT_LIMITS["footprint_points"]):
        if len(pts_ll) >= 2 and pts_ll[0] == pts_ll[-1]:
            pts_ll = pts_ll[:-1]                               # a closed ring names its first corner twice
        if len(pts_ll) < 3:
            return
        mlat, mlon = ring_centroid(pts_ll)
        gx, gz, clat, clon = cell_of(mlat, mlon)
        fp = [list(to_local(la, lo, clat, clon)) for la, lo in thin(pts_ll, max_points)]
        xs, zs = [p[0] for p in fp], [p[1] for p in fp]
        try:
            lvls = max(1, min(40, int(str(levels_tag or "2").split(".")[0])))
        except ValueError:
            lvls = 2
        sx, sz = round(max(4.5, max(xs) - min(xs)), 2), round(max(4.5, max(zs) - min(zs)), 2)
        self._add(gx, gz, KIND_BUILDING, -(sx * sz), {
            "id": f"b{way_id}", "cx": round(sum(xs) / len(xs), 2), "cz": round(sum(zs) / len(zs), 2),
            "span_x": sx, "span_z": sz, "lvls": lvls, "tag": str(tag or "yes")[:24], "seed": int(way_id) % 100,
            "footprint": fp})
        self.counts["buildings"] += 1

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
                key, got = (gx, gz), {KIND_OBJECT: [], KIND_ROAD: [], KIND_BUILDING: []}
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


def read_osm_pbf(pbf_path, staging, idx="flex_mem"):
    """Read roads, buildings and street objects from a `.osm.pbf` into the staging database. Needs `osmium`."""
    import osmium

    class _Reader(osmium.SimpleHandler):
        def node(self, n):
            if not n.location.valid():
                return
            t = n.tags
            hw, em, nat = t.get("highway"), t.get("emergency"), t.get("natural")
            if hw in NODE_HIGHWAYS or em == "fire_hydrant" or nat == "tree":
                kind = ("fire_hydrant" if em == "fire_hydrant" else "tree" if nat == "tree" else
                        "bus_shelter" if hw == "bus_stop" else "streetlight" if hw == "street_lamp" else "traffic_signal")
                staging.add_object(n.location.lat, n.location.lon, kind, t.get("name") or hw or kind)

        def way(self, w):
            t = w.tags
            hw, bld = t.get("highway"), t.get("building")
            if not hw and not bld:
                return
            pts = [(nd.lat, nd.lon) for nd in w.nodes if nd.location.valid()]
            if hw:
                staging.add_road(w.id, hw, pts)
            elif bld:
                staging.add_building(w.id, bld, t.get("building:levels"), pts)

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

    def __init__(self, cache_dir, zoom=12, device=None, offline=False, workers=16, fallback=None, max_tiles=1024):
        import torch
        self.torch = torch
        self.dir = Path(cache_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.zoom = int(zoom)
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.offline, self.workers, self.fallback, self.max_tiles = bool(offline), int(workers), fallback, int(max_tiles)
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


def _finish_building(raw, biome):
    from . import earth_stream
    lvls = int(raw.get("lvls") or 2)
    is_house = raw.get("tag") in ("house", "detached", "residential", "bungalow") or lvls <= 2
    zone = "residential" if is_house else "business"
    return {"id": raw["id"], "cx": raw["cx"], "cz": raw["cz"], "span_x": raw["span_x"], "span_z": raw["span_z"],
            "height_m": round(lvls * 3.4, 1), "is_house": is_house, "zone": zone,
            "wall_color": biome["residential_walls"][0] if is_house else biome["commercial_walls"][0],
            "roof_color": biome["residential_roofs"][0], "footprint": raw["footprint"],
            "arch": earth_stream._building_architecture_details(biome, zone, lvls * 3.4, is_house, int(raw.get("seed") or 0))}


def assemble_pack(staging, pack_conn, name, sampler, limits=None, batch_cells=2048, progress=None, total=None):
    """Put every staged cell into the pack: what is kept of its roads, buildings and objects, the street life the
    manager adds to them, and its elevation grid. -> counts, with how much each limit left out."""
    from . import earth_stream
    lim = {**DEFAULT_LIMITS, **(limits or {})}
    stats = {"cells": 0, "of": total, "roads": 0, "buildings": 0, "objects": 0,
             "left_out": {"roads": 0, "buildings": 0, "objects": 0}}
    pending = []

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
        clat, clon = cell_center(gx, gz)
        biome = earth_stream.classify_us_biome(clat, clon)
        raw_roads, raw_blds, raw_objs = got[KIND_ROAD], got[KIND_BUILDING], got[KIND_OBJECT]
        for what, raw in (("roads", raw_roads), ("buildings", raw_blds), ("objects", raw_objs)):
            stats["left_out"][what] += max(0, len(raw) - lim[what])
        roads = [json.loads(b) for b in raw_roads[:lim["roads"]]]
        buildings = [_finish_building(json.loads(b), biome) for b in raw_blds[:lim["buildings"]]]
        objects = [json.loads(b) for b in raw_objs[:lim["objects"]]]
        so, fl, gr, cw, pc, tl = earth_stream._synthesize_street_life(roads, buildings, abs(gx * 31 + gz * 17), biome=biome)
        stats["roads"] += len(roads)
        stats["buildings"] += len(buildings)
        stats["objects"] += len(objects)
        pending.append((f"{name}:{gx}:{gz}", clat, clon, biome.get("base_elevation_asl_m", 40.0), {
            "source": f"world_pack:{name}", "biome_id": biome["id"], "buildings": buildings, "roads": roads,
            "zones": [], "world_objects": (objects + so)[:lim["objects"] + 20], "flora": fl, "guardrails": gr,
            "crosswalks": cw, "parked_cars": pc, "traffic_lanes": tl}))
        if len(pending) >= batch_cells:
            write()
    write()
    return stats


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


def build_cities_pack(cities, db_path, sampler, done=None, live_osm=True, live_radius=1, on_city=None):
    """One pack for a list of cities: `{"id", "name", "lat", "lon", "radius"}` each, the radius in cells. Each cell
    is what the manager itself would show there (`earth_stream.stream_chunk`), with the real ground heights put in.
    A city in `done` is left alone; `on_city(city, count)` is called after each, with the pack closed, so that the
    caller can keep a copy and note it as done."""
    from . import earth_stream, megaworld_storage
    done = set(done or [])
    total = 0
    for city in cities:
        if city["id"] in done:
            continue
        olat, olon, rad = float(city["lat"]), float(city["lon"]), int(city.get("radius", 4))
        world = {"geo_anchor": {"origin_lat": olat, "origin_lon": olon, "city": city["name"],
                                "sector_id": f"us-{city['id']}"}, "buildings": [], "city_props": []}
        chunks = []
        for dx in range(-rad, rad + 1):
            for dz in range(-rad, rad + 1):
                near = live_osm and abs(dx) <= live_radius and abs(dz) <= live_radius
                chunks.append((dx, dz, earth_stream.stream_chunk(world, ix=dx, iz=dz, live_osm=near, delivery_mode="ultra")))
        centers = [(c["center"]["lat"], c["center"]["lon"]) for _dx, _dz, c in chunks]
        sampler.prefetch(centers + [(olat, olon)])
        datum = sampler.sample_many([(olat, olon, None)])[0].get("base_asl_m", 18.0)
        grids = sampler.sample_many([(la, lo, datum) for la, lo in centers])
        rows = []
        for (dx, dz, chk), grid in zip(chunks, grids):
            cx, cz = chk["center"]["x"], chk["center"]["z"]
            rel = dict(megaworld_storage._shift_chunk_geom(chk, -cx, -cz))     # about its own middle
            rel["elevation"] = grid
            rel["source"] = "world_pack:us_major_cities"
            rows.append((f"{city['id']}:{dx}:{dz}", chk["center"]["lat"], chk["center"]["lon"], pack_blob(rel)))
        conn = open_pack(db_path)
        try:
            conn.executemany("INSERT OR REPLACE INTO chunks(cell_key, lat, lon, payload_zlib) VALUES (?, ?, ?, ?)", rows)
            conn.commit()
        finally:
            close_pack(conn, meta={"name": "us_major_cities", "built_at": time.time()})
        total += len(rows)
        if on_city:
            on_city(city, len(rows))
    return {"cells": total}


ITEM_PALETTE = ["#38bdf8", "#f59e0b", "#4ade80", "#f472b6", "#a855f7", "#fb7185", "#facc15", "#2dd4bf"]


def item_blueprint(spec, idx, pack_name="custom_agent_items", built_by="Dispatch"):
    """A placeable item from a name: a base, a body and a cap, with a mast or a canopy for some names. Its sizes and
    colour come from the name alone, so the same name always gives the same item. Plain arithmetic: no graphics
    card, no network."""
    import hashlib
    slug, label = spec["slug"], spec["label"]
    h = int(hashlib.sha1(slug.encode("utf-8")).hexdigest()[:8], 16)
    w_m = round(1.2 + (h % 97) / 97.0 * 2.4, 2)
    h_m = round(1.4 + ((h >> 5) % 89) / 89.0 * 2.2, 2)
    d_m = round(1.2 + ((h >> 11) % 83) / 83.0 * 2.0, 2)
    col = ITEM_PALETTE[(h + idx) % len(ITEM_PALETTE)]
    cap = round(min(w_m, d_m) * 0.55, 2)
    parts = [
        {"shape": "box", "x": 0.0, "y": 0.12, "z": 0.0, "w": round(w_m * 1.05, 2), "h": 0.24, "d": round(d_m * 1.05, 2),
         "color": "#334155", "metalness": 0.65, "roughness": 0.35},
        {"shape": "box", "x": 0.0, "y": round(0.24 + h_m * 0.42, 2), "z": 0.0, "w": round(w_m * 0.86, 2),
         "h": round(h_m * 0.84, 2), "d": round(d_m * 0.86, 2), "color": col, "metalness": 0.25, "roughness": 0.45},
        {"shape": "cylinder", "x": 0.0, "y": round(0.24 + h_m * 0.90, 2), "z": 0.0, "w": cap, "h": 0.28, "d": cap,
         "color": "#e2e8f0", "emissive": col, "metalness": 0.4, "roughness": 0.2},
    ]
    if any(k in slug for k in ("cone", "beacon", "tower", "pole", "fountain")):
        parts.append({"shape": "cylinder", "x": 0.0, "y": round(h_m + 0.55, 2), "z": 0.0, "w": 0.22, "h": 0.75, "d": 0.22,
                      "color": "#fde047", "emissive": "#f59e0b", "metalness": 0.5, "roughness": 0.25})
    elif any(k in slug for k in ("stand", "booth", "dock", "rack", "kiosk", "vending")):
        parts.append({"shape": "box", "x": 0.0, "y": round(h_m + 0.28, 2), "z": round(d_m * 0.15, 2),
                      "w": round(w_m * 1.12, 2), "h": 0.18, "d": round(d_m * 1.18, 2), "color": "#1e293b",
                      "metalness": 0.55, "roughness": 0.35})
    ang, rad = idx * 0.85, 26.0 + (idx % 5) * 9.0
    return {"id": f"itm-{slug[:18]}-{h % 9999:04d}", "kind": "custom_item_pack", "slug": slug, "label": label,
            "emoji": "\U0001f9e9", "pack_name": pack_name, "width_m": w_m, "height_m": round(h_m + 0.35, 2),
            "depth_m": d_m, "color": col, "parts": parts, "x": round(math.cos(ang) * rad, 1),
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

"""The world-pack builder the Colab notebooks run (`cbm/world_pack.py`), the notebooks themselves, and the pull.

Nothing here goes on the network: elevation tiles are made up in a folder, the OpenStreetMap reader is a stand-in,
and the notebooks are run with their own "offline" switches.
"""
import contextlib
import hashlib
import io
import json
import math
import os
import random
import sqlite3
import sys
import tempfile
import types
import unittest
import zipfile
import zlib
from pathlib import Path
from unittest import mock

import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log
from cbm import config, earth_stream, megaworld_storage, spaice_sync, world_pack

try:
    import numpy as np
    import torch  # noqa: F401
    from PIL import Image
    HAVE_DEM = True
except ImportError:                                            # the manager itself needs none of these
    HAVE_DEM = False

ROOT = Path(__file__).resolve().parent.parent
BHM = (33.5186, -86.8104)                                      # Birmingham, AL
ZOOM = 12


def plane(tx, ty, tx0, ty0):
    """A made-up ground: metres above sea level at a place given in tile units. A slope, so that every point has
    its own height and a sample taken in the wrong place shows."""
    return 100.0 + 200.0 * (tx - tx0) + 100.0 * (ty - ty0)


def write_tile(folder, ix, iy, tx0, ty0):
    px = (np.arange(256, dtype=np.float64) + 0.5) / 256.0
    elev = plane(ix + px[None, :], iy + px[:, None], tx0, ty0)
    v = elev + 32768.0
    whole = np.floor(v)
    rgb = np.stack([whole // 256, whole % 256, np.floor((v - whole) * 256.0)], axis=-1).astype(np.uint8)
    Image.fromarray(rgb).save(Path(folder) / f"{ZOOM}_{ix}_{iy}.png")


def tiles_around(folder, lat, lon, reach=1):
    tx, ty = world_pack.tile_xy(lat, lon, ZOOM)
    ix0, iy0 = math.floor(tx), math.floor(ty)
    for ix in range(ix0 - reach, ix0 + reach + 1):
        for iy in range(iy0 - reach, iy0 + reach + 1):
            write_tile(folder, ix, iy, ix0, iy0)
    return ix0, iy0


def close_pool():
    with megaworld_storage._pack_lock:
        for c in list(megaworld_storage._pack_conns.values()):
            c.close()
        megaworld_storage._pack_conns.clear()


class Grid(unittest.TestCase):
    def test_everything_in_one_block_gets_one_key(self):
        gx, gz, clat, clon = world_pack.cell_of(*BHM)
        rnd = random.Random(1)
        dlat = 150.0 / world_pack.M_PER_DEG_LAT
        dlon = 150.0 / (world_pack.M_PER_DEG_LON * math.cos(math.radians(clat)))
        keys = {world_pack.cell_of(clat + rnd.uniform(-dlat, dlat), clon + rnd.uniform(-dlon, dlon)) for _ in range(2000)}
        self.assertEqual(keys, {(gx, gz, clat, clon)})

    def test_a_cell_is_320_m_each_way_and_its_middle_is_its_own(self):
        gx, gz, clat, clon = world_pack.cell_of(*BHM)
        self.assertEqual(world_pack.cell_center(gx, gz), (clat, clon))
        self.assertEqual(world_pack.cell_of(clat, clon)[:2], (gx, gz))
        east = world_pack.cell_center(gx + 1, gz)
        north = world_pack.cell_center(gx, gz + 1)
        self.assertAlmostEqual(world_pack.to_local(east[0], east[1], clat, clon)[0], 320.0, delta=0.05)
        self.assertAlmostEqual(world_pack.to_local(north[0], north[1], clat, clon)[1], -320.0, delta=0.05)

    def test_a_long_road_is_in_every_cell_it_crosses_and_its_pieces_meet(self):
        _gx, _gz, clat, clon = world_pack.cell_of(*BHM)
        dlon = 1000.0 / (world_pack.M_PER_DEG_LON * math.cos(math.radians(clat)))
        pieces = world_pack.split_line_by_cell([(clat, clon - dlon), (clat, clon + dlon)])   # 2 km, two points
        cells = [c for c, _run in pieces]
        self.assertEqual(len(cells), len(set(cells)))
        self.assertEqual([c[0] for c in cells], list(range(cells[0][0], cells[0][0] + len(cells))))
        self.assertGreaterEqual(len(cells), 7)
        for (_c1, run1), (_c2, run2) in zip(pieces, pieces[1:]):
            self.assertEqual(run1[-1], run2[0])
        for (gx, gz), run in pieces:
            mid = world_pack.cell_center(gx, gz)
            for la, lo in run:
                x, _z = world_pack.to_local(la, lo, mid[0], mid[1])
                self.assertLess(abs(x), 160.0 + 81.0)          # at most one step beyond the cell's edge

    def test_thin_keeps_both_ends(self):
        pts = list(range(100))
        got = world_pack.thin(pts, 12)
        self.assertEqual((len(got), got[0], got[-1]), (12, 0, 99))
        self.assertEqual(world_pack.thin(pts[:5], 12), pts[:5])


class StagingAndLimits(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.staging = world_pack.Staging(Path(self.td.name) / "stage.sqlite", batch=7)
        self.addCleanup(lambda: self.staging.conn.close())
        _gx, _gz, self.clat, self.clon = world_pack.cell_of(*BHM)

    def near(self, east_m, south_m):
        return (self.clat - south_m / world_pack.M_PER_DEG_LAT,
                self.clon + east_m / (world_pack.M_PER_DEG_LON * math.cos(math.radians(self.clat))))

    def test_a_building_goes_to_the_cell_of_its_middle_and_a_closed_ring_loses_its_repeat(self):
        ring = [self.near(150, 0), self.near(170, 0), self.near(170, 20), self.near(150, 20)]
        self.staging.add_building(42, {"building": "house", "building:levels": "1", "name": None, "shop": "no"},
                                  ring + [ring[0]])
        self.staging.finish()
        (gx, gz, got), = list(self.staging.cells())
        b = json.loads(got[world_pack.KIND_BUILDING][0])
        self.assertEqual((gx, gz), world_pack.cell_of(*self.near(160, 10))[:2])
        self.assertEqual(len(b["footprint"]), 4)
        self.assertAlmostEqual(b["span_x"], 20.0, delta=0.1)
        self.assertEqual((b["n"], b["tags"]), (42, {"building": "house", "building:levels": "1"}))

    class NoTiles:
        stats = {}

        def sample_many(self, cells):
            return [{"is_real_dem": False, "heights": []} for _ in cells]

    def the_one_cell(self):
        self.staging.finish()
        pack = world_pack.open_pack(Path(self.td.name) / "p.sqlite")
        stats = world_pack.assemble_pack(self.staging, pack, "t", self.NoTiles())
        blobs = [r[0] for r in pack.execute("SELECT payload_zlib FROM chunks")]
        world_pack.close_pack(pack, meta={"name": "t"})
        self.assertEqual(len(blobs), 1)
        return json.loads(zlib.decompress(blobs[0])), stats

    def test_when_a_cell_is_over_full_the_main_road_and_the_big_building_stay(self):
        lim = world_pack.DEFAULT_LIMITS
        for i in range(lim["roads"] + 10):
            self.staging.add_road(100 + i, "service", [self.near(-50, -20 + i * 0.4), self.near(50, -20 + i * 0.4)])
        self.staging.add_road(999, "motorway", [self.near(-50, 40), self.near(50, 40)])
        for i in range(lim["buildings"] + 10):
            x, south = -150 + (i % 60) * 5, -100 - (i // 60) * 8
            self.staging.add_building(2000 + i, {"building": "shed"},
                                      [self.near(x, south), self.near(x + 4, south), self.near(x + 4, south + 4)])
        self.staging.add_building(998, {"building": "office", "building:levels": "12"},
                                  [self.near(0, 80), self.near(60, 80), self.near(60, 140), self.near(0, 140)])
        cell, stats = self.the_one_cell()
        self.assertEqual(len(cell["roads"]), lim["roads"])
        self.assertEqual(cell["roads"][0]["id"], "rd-999")
        self.assertEqual(len(cell["buildings"]), lim["buildings"])
        self.assertEqual(cell["buildings"][0]["id"], "osm-998")
        self.assertEqual(cell["buildings"][0]["zone"], "business")
        self.assertEqual(stats["left_out"], {"roads": 11, "buildings": 11, "objects": 0, "zones": 0, "waterways": 0})
        self.assertEqual(world_pack.pack_meta(Path(self.td.name) / "p.sqlite")["pack_version"], world_pack.PACK_VERSION)

    def test_a_cell_out_in_a_lake_is_water_from_edge_to_edge_with_its_surface_height(self):
        # (an outline went only to the cells its edge runs through: the middle of a lake was dry land)
        ring = [self.near(-900, -900), self.near(900, -900), self.near(900, 900), self.near(-900, 900)]
        self.staging.add_water(77, ring + [ring[0]], [[self.near(-20, -20), self.near(20, -20), self.near(20, 20), self.near(-20, 20)]])
        self.staging.add_waterway(78, "river", [self.near(-150, 90), self.near(150, 90)], name="Old Channel")
        self.staging.finish()

        class Level:
            def sample_many(self, cells):
                n = world_pack.SUBS + 1
                return [{"is_real_dem": True, "heights": [[180.0 - (d or 0.0)] * n for _ in range(n)]} for _la, _lo, d in cells]

        pack = world_pack.open_pack(Path(self.td.name) / "lake.sqlite")
        world_pack.assemble_pack(self.staging, pack, "t", Level())
        gx, gz = world_pack.cell_of(*self.near(0, 0))[:2]
        blob, = pack.execute("SELECT payload_zlib FROM chunks WHERE cell_key = ?", (f"t:{gx}:{gz}",)).fetchone()
        world_pack.close_pack(pack, meta={"name": "t"})
        cell = json.loads(zlib.decompress(blob))
        (lake,), lines = cell["zones"], cell["waterways"]
        self.assertEqual(lake["kind"], "water")
        self.assertAlmostEqual(max(x for x, _z in lake["points"]) - min(x for x, _z in lake["points"]), world_pack.CELL_M, delta=1.0)
        self.assertEqual(len(lake["holes"]), 1)
        self.assertIsInstance(lake["level"], float)
        self.assertNotIn("area", lake)
        self.assertEqual(lines, [])                                           # no second river down the middle of it

    def test_a_cell_is_made_of_what_a_live_chunk_is_made_of(self):
        """The viewer draws a pack cell with the code that draws a chunk fetched live, so a building, a road and
        a park of a cell carry the fields those of a live chunk do (`earth_stream._fetch_osm_3d_chunk`)."""
        self.staging.add_road(7, "residential", [self.near(-90, 0), self.near(90, 0)], name="Elm Street")
        self.staging.add_road(8, "footway", [self.near(-90, 30), self.near(90, 30)])
        self.staging.add_building(9, {"building": "house", "name": "Corner House", "addr:housenumber": "12",
                                      "addr:street": "Elm Street", "roof:shape": "hip", "height": "7.5 m"},
                                  [self.near(20, 20), self.near(34, 20), self.near(34, 32), self.near(20, 32)])
        self.staging.add_building(10, {"building": "yes"},                      # stands in the road: not kept
                                  [self.near(-10, -3), self.near(10, -3), self.near(10, 3), self.near(-10, 3)])
        park = [self.near(60, 60), self.near(120, 60), self.near(120, 120), self.near(60, 120)]
        self.staging.add_zone(11, "park", park + [park[0]])
        self.staging.add_object(12, *self.near(-40, 12), "streetlight")
        self.staging.add_object(13, *self.near(27, 26), "tree")                 # inside the house: not kept
        cell, stats = self.the_one_cell()
        (road,), (house,), (zone,) = cell["roads"], cell["buildings"], cell["zones"]
        self.assertEqual(set(road), {"id", "name", "highway", "width_m", "points"})
        self.assertEqual((road["id"], road["name"], road["width_m"]), ("rd-7", "Elm Street", 7.8))
        self.assertEqual(set(house), {"id", "name", "house_number", "street", "cx", "cz", "span_x", "span_z", "height_m",
                                      "height_from", "wall_color", "roof_color", "roof_shape", "is_house", "zone", "kind",
                                      "footprint", "arch"})
        self.assertEqual((house["id"], house["name"], house["house_number"], house["street"]),
                         ("osm-9", "Corner House", "12", "Elm Street"))
        self.assertEqual((house["height_m"], house["roof_shape"], house["is_house"], house["zone"], house["kind"]),
                         (7.5, "hip", True, "residential", "house"))
        self.assertEqual((zone["id"], zone["kind"], len(zone["points"])), ("zn-11", "park", 4))
        self.assertAlmostEqual(zone["points"][0][0], 60.0, delta=0.5)
        lamps = [o for o in cell["world_objects"] if str(o.get("id", "")).startswith("nd-")]
        self.assertEqual([(o["id"], o["kind"]) for o in lamps], [("nd-12", "streetlight")])
        self.assertEqual((stats["roads"], stats["buildings"], stats["zones"]), (1, 1, 1))

    def test_a_big_park_is_in_every_cell_its_edge_runs_through(self):
        park = [self.near(-300, -100), self.near(300, -100), self.near(300, 100), self.near(-300, 100)]
        self.staging.add_zone(5, "water", park)
        self.staging.finish()
        cells = list(self.staging.cells())
        self.assertGreaterEqual(len(cells), 3)
        self.assertEqual(self.staging.counts["zones"], 1)
        for gx, gz, got in cells:
            zone = json.loads(got[world_pack.KIND_ZONE][0])
            clat, clon = world_pack.cell_center(gx, gz)
            first = world_pack.to_local(*park[0], clat, clon)
            self.assertEqual(zone["points"][0], list(first))                    # the whole outline, about this cell


@unittest.skipUnless(HAVE_DEM, "needs torch, numpy and Pillow")
class Elevation(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.ix0, self.iy0 = tiles_around(self.td.name, *BHM)
        self.sampler = world_pack.DemSampler(self.td.name, zoom=ZOOM, offline=True, device="cpu")

    def expected(self, lat, lon):
        tx, ty = world_pack.tile_xy(lat, lon, ZOOM)
        return plane(tx, ty, self.ix0, self.iy0)

    def check_cell(self, clat, clon, grid):
        self.assertTrue(grid["is_real_dem"])
        self.assertEqual((len(grid["heights"]), len(grid["heights"][0])), (17, 17))
        half_lat = 160.0 / world_pack.M_PER_DEG_LAT
        half_lon = 160.0 / (world_pack.M_PER_DEG_LON * math.cos(math.radians(clat)))
        for row, col in ((0, 0), (0, 16), (8, 8), (16, 0), (16, 16), (3, 11)):
            lat = clat + half_lat - row * half_lat / 8.0       # row 0 is the north edge
            lon = clon - half_lon + col * half_lon / 8.0       # column 0 is the west edge
            # The grid steps evenly in tile units, the test in degrees: over 320 m the two differ by centimetres.
            self.assertAlmostEqual(grid["heights"][row][col], self.expected(lat, lon), delta=0.2)

    def test_a_tile_worth_of_cells_is_sampled_in_one_call_and_in_the_right_places(self):
        gx, gz, _clat, _clon = world_pack.cell_of(*BHM)
        cells = []
        for dx in range(-6, 7):
            for dz in range(-6, 7):
                clat, clon = world_pack.cell_center(gx + dx, gz + dz)
                tx0, ty0, tx1, ty1 = world_pack._cell_tile_box(clat, clon, ZOOM)
                if math.floor(tx0) == math.floor(tx1) == self.ix0 and math.floor(ty0) == math.floor(ty1) == self.iy0:
                    cells.append((clat, clon, 0.0))
        self.assertGreater(len(cells), 20)
        grids = self.sampler.sample_many(cells)
        self.assertEqual(self.sampler.stats["sample_calls"], 1)
        self.assertEqual(self.sampler.stats["tiles_read"], 1)
        for (clat, clon, _d), grid in zip(cells, grids):
            self.check_cell(clat, clon, grid)

    def test_a_cell_over_the_edge_of_a_tile_is_sampled_from_both(self):
        edge_lon = (self.ix0 + 1) / 2.0 ** ZOOM * 360.0 - 180.0
        _gx, _gz, clat, clon = world_pack.cell_of(BHM[0], edge_lon)
        grid, = self.sampler.sample_many([(clat, clon, 0.0)])
        self.assertEqual(self.sampler.stats["cells_across_tiles"], 1)
        self.check_cell(clat, clon, grid)

    def test_without_a_height_to_measure_from_the_cell_starts_at_its_own_lowest_point(self):
        _gx, _gz, clat, clon = world_pack.cell_of(*BHM)
        grid, = self.sampler.sample_many([(clat, clon, None)])
        self.assertEqual(grid["min_y_m"], 0.0)
        self.assertAlmostEqual(grid["base_asl_m"], min(self.expected(clat + d, clon - e) for d in (-0.00144, 0.00144)
                                                        for e in (-0.00172, 0.00172)), delta=0.3)

    def test_no_tile_gives_the_made_up_ground_and_says_so(self):
        sampler = world_pack.DemSampler(Path(self.td.name) / "empty", zoom=ZOOM, offline=True, device="cpu",
                                        fallback=world_pack.synthetic_grid)
        _gx, _gz, clat, clon = world_pack.cell_of(40.0, -100.0)
        self.assertEqual(sampler.prefetch([(clat, clon)]), 0)
        grid, = sampler.sample_many([(clat, clon, 10.0)])
        self.assertFalse(grid["is_real_dem"])
        self.assertEqual(len(grid["heights"]), 17)
        self.assertEqual(sampler.stats["cells_fallback"], 1)

    def test_missing_tiles_are_fetched_side_by_side_and_kept(self):
        folder = Path(self.td.name) / "fetched"
        sampler = world_pack.DemSampler(folder, zoom=ZOOM, device="cpu", workers=4)
        asked = []

        class Answer(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def fake_open(req, timeout=None):
            asked.append(req.full_url)
            return Answer((Path(self.td.name) / f"{ZOOM}_{self.ix0}_{self.iy0}.png").read_bytes())

        gx, gz, _a, _b = world_pack.cell_of(*BHM)
        cells = [world_pack.cell_center(gx + dx, gz) for dx in range(0, 60, 5)]      # across a few tiles
        with mock.patch.object(world_pack.urllib.request, "urlopen", fake_open):
            got = sampler.prefetch(cells)
            again = sampler.prefetch(cells)
        self.assertEqual(got, len(sampler.tiles_for(cells)))
        self.assertGreaterEqual(got, 2)
        self.assertEqual(again, 0)
        self.assertEqual(len(asked), got)
        self.assertTrue(all("elevation-tiles-prod/terrarium/12/" in u for u in asked))
        self.assertEqual(list(folder.glob("*.part")), [])


class FakeTags(dict):
    pass


def fake_node(lat, lon, **tags):
    loc = types.SimpleNamespace(lat=lat, lon=lon, valid=lambda: True)
    return types.SimpleNamespace(id=int(abs(lat * 1e7)) % 100000, location=loc, lat=lat, lon=lon, tags=FakeTags(tags))


def fake_way(way_id, pts, **tags):
    return types.SimpleNamespace(id=way_id, tags=FakeTags({k.replace("__", ":"): v for k, v in tags.items()}),
                                 nodes=[fake_node(la, lo) for la, lo in pts])


def fake_osmium(nodes, ways, calls, takes_filters=True):
    """A stand-in for the `osmium` package: a handler whose `apply_file` hands over the given nodes and ways."""
    mod = types.ModuleType("osmium")

    class SimpleHandler:
        def _feed(self):
            for n in nodes:
                self.node(n)
            for w in ways:
                self.way(w)

        if takes_filters:
            def apply_file(self, path, locations=False, idx="flex_mem", filters=None):
                calls.append({"path": path, "locations": locations, "idx": idx, "filters": filters})
                self._feed()
        else:
            def apply_file(self, path, locations=False, idx="flex_mem"):
                calls.append({"path": path, "locations": locations, "idx": idx, "filters": None})
                self._feed()

    mod.SimpleHandler = SimpleHandler
    mod.filter = types.SimpleNamespace(KeyFilter=lambda *keys: ("KeyFilter",) + keys)
    return mod


def a_small_town():
    _gx, _gz, clat, clon = world_pack.cell_of(*BHM)
    m_lat = 1.0 / world_pack.M_PER_DEG_LAT
    m_lon = 1.0 / (world_pack.M_PER_DEG_LON * math.cos(math.radians(clat)))

    def at(east, south):
        return clat - south * m_lat, clon + east * m_lon

    nodes = [fake_node(*at(10, 10), highway="traffic_signals", name="Main & 1st"),
             fake_node(*at(30, 5), natural="tree"),
             fake_node(*at(40, 5), amenity="bench"),
             fake_node(*at(50, 5), amenity="cafe")]                                # not something the pack holds
    ways = [fake_way(1, [at(-600, 0), at(600, 0)], highway="primary", name="Main Street"),
            fake_way(2, [at(20, 20), at(40, 20), at(40, 40), at(20, 40), at(20, 20)], building="house", building__levels="2"),
            fake_way(3, [at(-100, -100), at(-60, -100), at(-60, -60), at(-100, -60)], building="office", building__levels="9"),
            fake_way(4, [at(-100, 50), at(100, 50)], highway="footway"),             # a path is not drawn as a street
            fake_way(5, [at(60, 60), at(120, 60), at(120, 120), at(60, 120), at(60, 60)], leisure="park"),
            fake_way(6, [at(0, 90), at(30, 90), at(30, 110)], barrier="fence")]      # nothing the pack holds
    return (clat, clon), nodes, ways


@unittest.skipUnless(HAVE_DEM, "needs torch, numpy and Pillow")
class StatePack(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.addCleanup(close_pool)
        self.tiles = Path(self.td.name) / "tiles"
        self.tiles.mkdir()
        tiles_around(self.tiles, *BHM)
        (Path(self.td.name) / "t.osm.pbf").write_bytes(b"stand-in")

    def build(self, takes_filters=True):
        self.center, nodes, ways = a_small_town()
        self.calls = []
        sampler = world_pack.DemSampler(self.tiles, zoom=ZOOM, offline=True, device="cpu", fallback=world_pack.synthetic_grid)
        packs = Path(self.td.name) / "world_packs"
        packs.mkdir(exist_ok=True)
        with mock.patch.dict(sys.modules, {"osmium": fake_osmium(nodes, ways, self.calls, takes_filters)}):
            stats = world_pack.build_state_pack(Path(self.td.name) / "t.osm.pbf", "testland", packs / "testland.sqlite",
                                                sampler, work_dir=self.td.name)
        return packs, stats

    def test_untagged_nodes_are_dropped_inside_osmium(self):
        _packs, stats = self.build()
        self.assertEqual(self.calls[0]["filters"], [("KeyFilter",) + world_pack.OSM_KEYS])
        self.assertTrue(self.calls[0]["locations"])
        self.assertTrue(stats["read"]["tag_filter"])

    def test_an_osmium_without_filters_still_reads(self):
        _packs, stats = self.build(takes_filters=False)
        self.assertFalse(stats["read"]["tag_filter"])
        self.assertEqual(stats["read"]["buildings"], 2)

    def test_the_pack_holds_the_town_and_the_staging_file_is_gone(self):
        packs, stats = self.build()
        self.assertEqual(stats["read"]["roads"], 1)
        self.assertGreaterEqual(stats["read"]["road_pieces"], 4)                    # 1.2 km of road, 320 m cells
        self.assertEqual(stats["cells"], stats["read"]["road_pieces"])
        self.assertEqual((stats["buildings"], stats["objects"], stats["zones"]), (2, 3, 1))     # light, tree, bench
        self.assertEqual(stats["dem"]["cells_fallback"], 0)
        self.assertEqual(list(Path(self.td.name).glob("*.staging.sqlite")), [])
        self.assertEqual([p.name for p in packs.iterdir()], ["testland.sqlite"])    # one plain file, nothing beside it
        meta = world_pack.pack_meta(packs / "testland.sqlite")
        self.assertEqual((meta["pack_version"], meta["name"]), (world_pack.PACK_VERSION, "testland"))

    def test_the_manager_reads_the_pack(self):
        packs, _stats = self.build()
        clat, clon = self.center
        cell = megaworld_storage.lookup_world_pack_chunk(clat, clon, 0.0, 0.0, clat, clon, packs_dir=packs)
        self.assertEqual(cell["source"], "world_pack:testland")
        self.assertEqual(sorted(b["id"] for b in cell["buildings"]), ["osm-2", "osm-3"])
        self.assertEqual({b["id"]: b["zone"] for b in cell["buildings"]}, {"osm-2": "residential", "osm-3": "business"})
        self.assertIn("arch", cell["buildings"][0])
        self.assertEqual([(r["highway"], r["name"]) for r in cell["roads"]], [("primary", "Main Street")])
        self.assertEqual([z["kind"] for z in cell["zones"]], ["park"])
        self.assertIn("traffic_signal", [o.get("kind") for o in cell["world_objects"]])
        self.assertTrue(cell["elevation"]["is_real_dem"])
        chunk = self.stream(packs)
        self.assertEqual(chunk["source"], "world_pack:testland")
        self.assertTrue(chunk["elevation"]["is_real_dem"])
        self.assertEqual(sorted(b["id"] for b in chunk["buildings"] if str(b.get("id", "")).startswith("osm-")),
                         ["osm-2", "osm-3"])
        self.assertEqual([z["kind"] for z in chunk["zones"]], ["park"])

    def stream(self, packs, kept=None, world_extra=None):
        """What the manager hands the viewer for the middle chunk of a world anchored on the town. `kept` is a
        chunk it kept from an earlier live fetch."""
        clat, clon = self.center
        chunks_dir = Path(self.td.name) / "chunks"
        with mock.patch.object(megaworld_storage, "WORLD_PACKS_DIR", packs), \
                mock.patch.object(earth_stream, "CHUNKS_DIR", chunks_dir), \
                mock.patch.object(earth_stream, "TILES_DIR", Path(self.td.name) / "es_tiles"), \
                mock.patch.object(earth_stream, "ENRICH_FILE", Path(self.td.name) / "enrich.json"):
            earth_stream._enrich_loaded = False
            earth_stream._enrichments = {"chunks": {}, "queue": []}
            world = {"geo_anchor": {"origin_lat": clat, "origin_lon": clon, "city": "Test", "sector_id": "t"},
                     "buildings": [], "city_props": [], **(world_extra or {})}
            if kept is not None:
                key = f"{round(clat, 4)}_{round(clon, 4)}_0_0"
                chunks_dir.mkdir(exist_ok=True)
                (chunks_dir / (hashlib.sha1(key.encode("utf-8")).hexdigest()[:16] + ".json")).write_text(
                    json.dumps(kept), encoding="utf-8")
            return earth_stream.stream_chunk(world, ix=0, iz=0, live_osm=False)

    KEPT = {"source": "openstreetmap_3d_live", "biome_id": "x", "zones": [], "world_objects": [], "flora": [],
            "guardrails": [], "crosswalks": [], "parked_cars": [], "traffic_lanes": [],
            "roads": [{"id": "rd-77", "name": "Kept Road", "highway": "residential", "width_m": 7.8,
                       "points": [[-100.0, 120.0], [100.0, 120.0]]}],
            "buildings": [{"id": "osm-77", "name": "", "cx": 50.0, "cz": -50.0, "span_x": 12.0, "span_z": 10.0,
                           "height_m": 7.0, "wall_color": "#e2d5c3", "roof_color": "#3f2e21", "roof_shape": "gable",
                           "is_house": True, "zone": "residential", "kind": "house",
                           "footprint": [[44.0, -55.0], [56.0, -55.0], [56.0, -45.0], [44.0, -45.0]]}]}

    def test_a_pack_comes_before_a_chunk_kept_from_a_live_fetch(self):
        packs, _stats = self.build()
        chunk = self.stream(packs, kept=self.KEPT)
        self.assertEqual(chunk["source"], "world_pack:testland")
        self.assertNotIn("osm-77", [b.get("id") for b in chunk["buildings"]])
        self.assertTrue(chunk["elevation"]["is_real_dem"])

    def test_real_streets_kept_from_a_live_fetch_stay_where_the_pack_has_a_made_up_grid(self):
        packs, _stats = self.build()
        conn = sqlite3.connect(str(packs / "testland.sqlite"))
        for key, blob in conn.execute("SELECT cell_key, payload_zlib FROM chunks").fetchall():
            cell = json.loads(zlib.decompress(blob))
            cell["geometry_source"] = "us_zoned_urban_grid_v3"
            conn.execute("UPDATE chunks SET payload_zlib = ? WHERE cell_key = ?", (world_pack.pack_blob(cell), key))
        conn.commit()
        conn.close()
        close_pool()
        chunk = self.stream(packs, kept=self.KEPT)
        self.assertEqual(chunk["source"], "openstreetmap_3d_live")
        self.assertIn("osm-77", [b.get("id") for b in chunk["buildings"]])
        self.assertTrue(chunk["elevation"]["is_real_dem"])                          # with the pack's real ground

    def test_the_ground_is_measured_from_the_height_of_the_worlds_anchor(self):
        """A pack says what height its ground is measured from. The viewer's ground level is the anchor's own
        ground, so the manager moves the pack's heights to that: a pack of high country does not stand in the
        air, and the weather service's idea of the anchor's height does not come into it."""
        packs, _stats = self.build()
        clat, clon = self.center
        cell = megaworld_storage.lookup_world_pack_chunk(clat, clon, 0.0, 0.0, clat, clon, packs_dir=packs)
        was = cell["elevation"]
        mid = was["heights"][8][8]
        chunk = self.stream(packs, world_extra={"live_weather": {"elevation_asl_m": was["base_asl_m"] - 137.0}})
        now = chunk["elevation"]
        self.assertAlmostEqual(now["heights"][8][8], 0.0, places=1)                 # the anchor stands on its ground
        self.assertAlmostEqual(now["heights"][3][5], was["heights"][3][5] - mid, places=1)
        self.assertAlmostEqual(now["min_y_m"], was["min_y_m"] - mid, places=1)
        self.assertAlmostEqual(now["base_asl_m"], was["base_asl_m"] + mid, places=1)
        self.assertEqual(megaworld_storage.lookup_world_pack_chunk(clat, clon, 0.0, 0.0, clat, clon, packs_dir=packs)
                         ["elevation"]["heights"][8][8], mid)                       # the pack's own copy is not touched

    def test_where_no_pack_covers_the_anchor_its_height_comes_from_the_world(self):
        grid = {"is_real_dem": True, "base_asl_m": 200.0, "min_y_m": 1.0, "max_y_m": 3.0, "heights": [[1.0, 3.0], [2.0, 2.5]]}
        moved = earth_stream._ground_from_anchor(grid, 150.0)
        self.assertEqual((moved["heights"], moved["min_y_m"], moved["max_y_m"], moved["base_asl_m"]),
                         ([[51.0, 53.0], [52.0, 52.5]], 51.0, 53.0, 150.0))
        self.assertIs(earth_stream._ground_from_anchor(grid, 200.0), grid)
        made_up = {"heights": [[1.0]], "base_asl_m": 4.0}                           # not real ground: left as it is
        self.assertIs(earth_stream._ground_from_anchor(made_up, 90.0), made_up)
        with mock.patch.object(megaworld_storage, "WORLD_PACKS_DIR", Path(self.td.name) / "no_packs_here"):
            self.assertIsNone(earth_stream._pack_anchor_asl(*BHM))


class KeptChunks(unittest.TestCase):
    """The older Colab jobs sent back chunks of the made-up street grid, and the manager kept them."""
    MADE_UP = {"source": "us_zoned_urban_grid_v3", "generated_by": "colab_cuda", "zones": [], "world_objects": [],
               "flora": [], "guardrails": [], "crosswalks": [], "parked_cars": [], "traffic_lanes": [], "roads": [],
               "buildings": [{"id": "blk-kept", "cx": 60.0, "cz": 60.0, "span_x": 12.0, "span_z": 10.0, "height_m": 9.0,
                              "is_house": False, "zone": "business",
                              "footprint": [[54.0, 55.0], [66.0, 55.0], [66.0, 65.0], [54.0, 65.0]]}]}

    def stream(self, fetch):
        with tempfile.TemporaryDirectory() as td:
            chunks_dir = Path(td) / "chunks"
            chunks_dir.mkdir()
            key = f"{round(BHM[0], 4)}_{round(BHM[1], 4)}_0_0"
            kept_file = chunks_dir / (hashlib.sha1(key.encode("utf-8")).hexdigest()[:16] + ".json")
            kept_file.write_text(json.dumps(self.MADE_UP), encoding="utf-8")
            with mock.patch.object(megaworld_storage, "WORLD_PACKS_DIR", Path(td) / "none"), \
                    mock.patch.object(earth_stream, "CHUNKS_DIR", chunks_dir), \
                    mock.patch.object(earth_stream, "TILES_DIR", Path(td) / "es_tiles"), \
                    mock.patch.object(earth_stream, "ENRICH_FILE", Path(td) / "enrich.json"), \
                    mock.patch.object(earth_stream, "_fetch_osm_3d_chunk", fetch):
                earth_stream._enrich_loaded = False
                earth_stream._enrichments = {"chunks": {}, "queue": []}
                earth_stream._live_osm_down_until = 0.0
                self.addCleanup(setattr, earth_stream, "_live_osm_down_until", 0.0)
                world = {"geo_anchor": {"origin_lat": BHM[0], "origin_lon": BHM[1], "city": "Test", "sector_id": "t"},
                         "buildings": [], "city_props": []}
                chunk = earth_stream.stream_chunk(world, ix=0, iz=0, live_osm=True)
                self.again = earth_stream.stream_chunk({**world, "buildings": [{"label": "x"}]}, ix=0, iz=0, live_osm=True)
            return chunk, json.loads(kept_file.read_text(encoding="utf-8"))["source"]

    def test_a_kept_made_up_chunk_does_not_stand_in_the_way_of_real_streets(self):
        chunk, kept_now = self.stream(lambda *a: dict(StatePack.KEPT))
        self.assertEqual(chunk["source"], "openstreetmap_3d_live")
        self.assertIn("osm-77", [b.get("id") for b in chunk["buildings"]])
        self.assertEqual(kept_now, "openstreetmap_3d_live")                         # and the real streets are kept

    def test_it_is_still_used_when_the_map_cannot_be_reached(self):
        asked = []

        def down(*a):
            asked.append(a)
            raise OSError("no network")
        chunk, kept_now = self.stream(down)
        self.assertEqual(len(asked), 1)                 # the second chunk, a moment later, did not wait for it again
        self.assertEqual(self.again["source"], "us_zoned_urban_grid_v3")
        self.assertEqual(chunk["source"], "us_zoned_urban_grid_v3")
        self.assertIn("blk-kept", [b.get("id") for b in chunk["buildings"]])
        self.assertEqual(kept_now, "us_zoned_urban_grid_v3")


class Download(unittest.TestCase):
    def test_a_fetch_that_stops_leaves_no_file_under_the_real_name(self):
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "state.osm.pbf"

            class Breaks:
                def __enter__(self):
                    return self

                def __exit__(self, *a):
                    return False

                def read(self, n):
                    raise OSError("connection lost")

            with mock.patch.object(world_pack.urllib.request, "urlopen", lambda req, timeout=None: Breaks()):
                with self.assertRaises(OSError):
                    world_pack.download("https://example.invalid/x", dest)
            self.assertFalse(dest.exists())

            class Whole(io.BytesIO):
                def __enter__(self):
                    return self

                def __exit__(self, *a):
                    return False

            with mock.patch.object(world_pack.urllib.request, "urlopen", lambda req, timeout=None: Whole(b"x" * 3000)):
                world_pack.download("https://example.invalid/x", dest, chunk=1024)
            self.assertEqual(dest.stat().st_size, 3000)
            self.assertFalse(Path(str(dest) + ".part").exists())


class Items(unittest.TestCase):
    def test_the_same_name_gives_the_same_item_and_no_graphics_card_is_asked_for(self):
        job = {"job_id": "j1", "pack_name": "p", "items": [{"slug": "park_fountain", "label": "park fountain"},
                                                           {"slug": "ev_scooter_rack", "label": "ev scooter rack"}]}
        one, two = world_pack.item_pack_doc(job), world_pack.item_pack_doc(job)
        self.assertEqual(one["item_pack"], two["item_pack"])
        self.assertIs(one["item_pack"], one["city_props"])
        fountain, rack = one["item_pack"]
        self.assertEqual((fountain["item_kind"], rack["item_kind"]), ("fountain", "rack"))   # shaped by what the name says
        self.assertEqual(fountain["detail"], world_pack.ITEM_DETAIL)
        self.assertGreater(len(fountain["parts"]), 8)
        self.assertNotEqual([p["shape"] for p in fountain["parts"]], [p["shape"] for p in rack["parts"]])
        self.assertTrue(fountain["id"].startswith("itm-park_fountain-"))
        self.assertEqual(fountain["pack_name"], "p")
        import inspect
        self.assertNotIn("torch", inspect.getsource(world_pack.item_blueprint))


def run_cells(cells, env):
    """Run a notebook's code cells here, top to bottom, as Colab would -> (what the cells defined, what they printed)."""
    ns, out = {"__name__": "__colab__"}, io.StringIO()
    path_before = list(sys.path)
    try:
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(out):
            for n, cell in enumerate(cells):
                exec(compile("".join(cell["source"]), f"<cell {n + 1}>", "exec"), ns)
    finally:
        sys.path[:] = path_before
    return ns, out.getvalue()


class Notebooks(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.addCleanup(close_pool)
        self.tmp = Path(self.td.name)
        self.drive, self.work = self.tmp / "drive", self.tmp / "work"
        self.work.mkdir()
        patcher = mock.patch.object(config, "DATA", self.tmp / "data")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.env = {"SPAICE_DRIVE_DIR": str(self.drive), "SPAICE_REPO_DIR": str(ROOT),
                    "TERRATWIN_STORAGE_ROOT": str(self.work), "SPAICE_SKIP_PIP": "1", "SPAICE_OFFLINE_DEM": "1",
                    "SPAICE_OFFLINE_OSM": "1", "SPAICE_SKIP_PBF_DOWNLOAD": "1", "GITHUB_TOKEN": ""}

    def code_cells(self, built):
        nb = json.loads(Path(built["notebook_path"]).read_text(encoding="utf-8"))
        return nb, [c for c in nb["cells"] if c["cell_type"] == "code"]

    def test_every_notebook_is_whole_python_asks_for_no_gpu_and_keeps_the_token_out_of_the_address(self):
        world = {"geo_anchor": {"origin_lat": 25.765, "origin_lon": -80.1918, "city": "Miami, FL"}}
        made = [spaice_sync.build_colab_notebook_and_job(world),
                spaice_sync.build_colab_notebook_and_job(world, target_state="alabama"),
                spaice_sync.build_colab_notebook_and_job(world, target_state="us-major-cities"),
                spaice_sync.build_colab_item_pack_notebook_and_job(world, "park fountain, taco stand")]
        self.assertEqual(Path(made[1]["notebook_path"]).name, "SpAIce_Colab_GPU_Alabama.ipynb")
        for built in made:
            nb, cells = self.code_cells(built)
            self.assertNotIn("accelerator", nb["metadata"])
            self.assertNotIn("gpuType", nb["metadata"]["colab"])
            for cell in cells:
                src = "".join(cell["source"])
                compile(src, "<cell>", "exec")
                self.assertNotIn("@@", src)
                self.assertNotIn("@github.com", src)                               # no token inside an address
            self.assertIn("http.extraheader", "".join(cells[0]["source"]))
        _nb, alabama = self.code_cells(made[1])
        self.assertIn("import osmium", "".join(alabama[0]["source"]))
        self.assertIn("'target_states': ['alabama']", "".join(alabama[1]["source"]))
        self.assertIn("colab_job_alabama.json", "".join(alabama[1]["source"]))
        _nb, cities = self.code_cells(made[2])
        self.assertNotIn("osmium", "".join(cities[0]["source"]))                   # nothing to install for cities
        _nb, items = self.code_cells(made[3])
        self.assertNotIn("torch", "".join("".join(c["source"]) for c in items))

    def test_the_bundle_carries_the_stamp_its_notebook_expects_and_the_same_code_gives_the_same_file(self):
        built = spaice_sync.build_colab_item_pack_notebook_and_job({}, "park fountain")
        first = Path(built["bundle_path"]).read_bytes()
        with zipfile.ZipFile(built["bundle_path"]) as zf:
            info = json.loads(zf.read("BUNDLE_INFO.json"))
            self.assertIn("cbm/world_pack.py", zf.namelist())
        _nb, cells = self.code_cells(built)
        self.assertIn(f"CODE_STAMP = '{info['stamp']}'", "".join(cells[0]["source"]))
        spaice_sync.build_colab_code_bundle(built["bundle_path"])
        self.assertEqual(Path(built["bundle_path"]).read_bytes(), first)

    def test_the_item_notebook_runs_from_the_bundle_on_drive(self):
        built = spaice_sync.build_colab_item_pack_notebook_and_job({}, "park fountain, taco stand", pack_name="fair")
        _nb, cells = self.code_cells(built)
        self.drive.mkdir()
        (self.drive / "spaice_code_bundle.zip").write_bytes(Path(built["bundle_path"]).read_bytes())
        (self.drive / "colab_item_pack_manifest.json").write_bytes(Path(built["job_path"]).read_bytes())
        env = {**self.env, "SPAICE_REPO_DIR": str(self.tmp / "repo")}
        _ns, printed = run_cells(cells, env)
        self.assertIn("the code bundle on Drive", printed)
        self.assertNotIn("was not made with this notebook", printed)
        self.assertTrue((self.tmp / "repo" / "cbm" / "world_pack.py").is_file())
        doc = json.loads((self.drive / "colab_outputs" / f"item_pack_{built['job']['job_id']}.json").read_text(encoding="utf-8"))
        self.assertEqual([i["label"] for i in doc["item_pack"]], ["park fountain", "taco stand"])
        self.assertEqual(doc["pack_name"], "fair")
        self.assertTrue((self.drive / "world_assets" / "item_pack_fair.json").is_file())

    def test_without_any_code_the_first_cell_says_what_to_do(self):
        built = spaice_sync.build_colab_item_pack_notebook_and_job({}, "park fountain")
        _nb, cells = self.code_cells(built)
        with self.assertRaises(FileNotFoundError) as caught:
            run_cells(cells, {**self.env, "SPAICE_REPO_DIR": str(self.tmp / "nothing")})
        self.assertIn("Send the job again from Dispatch", str(caught.exception))

    @unittest.skipUnless(HAVE_DEM, "needs torch, numpy and Pillow")
    def test_the_world_notebook_builds_a_city_and_a_state_then_leaves_them_alone(self):
        (clat, clon), nodes, ways = a_small_town()
        calls = []
        city = [{"id": "testville", "name": "Testville, AL", "lat": clat, "lon": clon, "radius": 1}]
        with mock.patch.object(spaice_sync, "DEFAULT_MAJOR_US_CITIES", city), \
                mock.patch.object(spaice_sync, "DEFAULT_TARGET_STATES", ["alabama"]):
            built = spaice_sync.build_colab_notebook_and_job({})
        _nb, cells = self.code_cells(built)
        self.assertEqual(len(cells), 4)
        (self.work / "alabama-latest.osm.pbf").write_bytes(b"stand-in")
        with mock.patch.dict(sys.modules, {"osmium": fake_osmium(nodes, ways, calls)}), \
                mock.patch.object(megaworld_storage, "WORLD_PACKS_DIR", self.tmp / "none"), \
                mock.patch.object(earth_stream, "CHUNKS_DIR", self.tmp / "chunks"), \
                mock.patch.object(earth_stream, "TILES_DIR", self.tmp / "es_tiles"), \
                mock.patch.object(earth_stream, "ENRICH_FILE", self.tmp / "enrich.json"):
            earth_stream._enrich_loaded = False
            earth_stream._enrichments = {"chunks": {}, "queue": []}
            _ns, printed = run_cells(cells, self.env)
            assets = self.drive / "world_assets"
            self.assertEqual(sorted(p.name for p in assets.iterdir()),
                             ["alabama.sqlite", "us_major_cities.sqlite", "world_build_progress.json"])
            progress = json.loads((assets / "world_build_progress.json").read_text(encoding="utf-8"))
            self.assertEqual(progress["pack_version"], world_pack.PACK_VERSION)
            self.assertEqual(progress["completed_packs"], ["us_major_cities", "alabama"])
            self.assertEqual(progress["cities_done"], ["testville"])
            conn = sqlite3.connect(str(assets / "us_major_cities.sqlite"))
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0], 9)
            conn.close()
            conn = sqlite3.connect(str(assets / "alabama.sqlite"))
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0], progress["stats"]["alabama"]["cells"])
            conn.close()
            self.assertFalse((self.work / "alabama-latest.osm.pbf").exists())      # room made for the next state
            self.assertFalse((self.work / "alabama.sqlite").exists())
            telemetry = json.loads((self.drive / "telemetry_logs" / "colab_last_run.json").read_text(encoding="utf-8"))
            self.assertEqual(telemetry["job_id"], built["job"]["job_id"])

            # A second run of all cells: nothing is read or built again.
            calls.clear()
            stamp = (assets / "alabama.sqlite").stat().st_mtime_ns
            _ns, printed = run_cells(cells, self.env)
            self.assertEqual(calls, [])
            self.assertEqual((assets / "alabama.sqlite").stat().st_mtime_ns, stamp)
            self.assertIn("alabama: already built.", printed)

            # Progress written by the earlier builder does not count: its packs are made again.
            (assets / "world_build_progress.json").write_text(json.dumps({"completed_packs": ["alabama", "us_major_cities"]}),
                                                               encoding="utf-8")
            (self.work / "alabama-latest.osm.pbf").write_bytes(b"stand-in")
            run_cells(cells, self.env)
            self.assertEqual(len(calls), 1)


class Pull(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.addCleanup(close_pool)
        self.tmp = Path(self.td.name)
        self.packs = self.tmp / "world_packs"
        for target, value in ((megaworld_storage, ("WORLD_PACKS_DIR", self.packs)), (config, ("DATA", self.tmp / "data")),
                              (spaice_sync, ("STATE_FILE", self.tmp / "state.json"))):
            patcher = mock.patch.object(target, *value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def make_pack(self, path, label):
        conn = world_pack.open_pack(path)
        conn.execute("INSERT INTO chunks VALUES (?, ?, ?, ?)", ("k", 33.5, -86.8, world_pack.pack_blob({"label": label})))
        conn.commit()
        world_pack.close_pack(conn)

    def gdrive(self, payload):
        listing = json.dumps([{"id": "f1", "name": "alabama.sqlite", "modifiedTime": "2026-12-11T10:00:00Z"},
                              {"id": "f2", "name": "us_major_cities.unfinished", "modifiedTime": "x"}])

        def run(args, timeout=180):
            if args[:2] == ["readonly", "ls"]:
                return 0, (listing if "13nqkeDxuYNYDTzw8l8cIeSAOURjhyqwN" in args else "[]"), ""
            if args[:2] == ["readonly", "download"]:
                self.assertEqual(args[2], "f1")                                     # an unfinished pack is not fetched
                Path(args[4]).write_bytes(payload)
                return 0, "", ""
            return 1, "", "unexpected"
        return run

    def label_in_use(self):
        conn = megaworld_storage._get_pack_conn(self.packs / "alabama.sqlite")
        blob = conn.execute("SELECT payload_zlib FROM chunks").fetchone()[0]
        return json.loads(zlib.decompress(blob))["label"]

    def test_a_half_fetched_pack_never_replaces_the_one_in_use(self):
        self.packs.mkdir()
        self.make_pack(self.packs / "alabama.sqlite", "old")
        self.make_pack(self.tmp / "new.sqlite", "new")
        whole = (self.tmp / "new.sqlite").read_bytes()
        self.assertEqual(self.label_in_use(), "old")                               # the manager has the file open

        with mock.patch.object(spaice_sync, "_run_gdrive", self.gdrive(whole[: len(whole) // 3])):
            res = spaice_sync.pull_colab_outputs({})
        self.assertEqual((res["packs_synced"], res["packs_refused"]), (0, ["alabama.sqlite"]))
        self.assertEqual(self.label_in_use(), "old")
        self.assertEqual([p.name for p in self.packs.iterdir()], ["alabama.sqlite"])

        with mock.patch.object(spaice_sync, "_run_gdrive", self.gdrive(whole)):
            res = spaice_sync.pull_colab_outputs({})
        self.assertEqual((res["packs_synced"], res["packs_refused"]), (1, []))
        self.assertEqual(self.label_in_use(), "new")


class PullItemsOnly(Pull):
    def test_items_come_in_and_the_packs_stay_on_drive(self):
        job = {"job_id": "j9", "pack_name": "fair", "items": [{"slug": "park_fountain", "label": "park fountain"}]}
        doc = json.dumps(world_pack.item_pack_doc(job, built_by="Colab"))
        asked = []

        def run(args, timeout=180):
            asked.append(args[1])
            if args[:2] == ["readonly", "ls"]:
                return 0, json.dumps([{"id": "p1", "name": "item_pack_j9.json"}]), ""
            if args[:2] == ["readonly", "download"]:
                Path(args[4]).write_text(doc, encoding="utf-8")
                return 0, "", ""
            return 1, "", "unexpected"

        world = {}
        with mock.patch.object(spaice_sync, "_run_gdrive", run), \
                mock.patch.object(megaworld_storage, "save_custom_3d_asset") as saved, \
                mock.patch.object(megaworld_storage, "mark_dirty"), \
                mock.patch.object(megaworld_storage, "ram_cache_invalidate_prefix"):
            res = spaice_sync.pull_colab_outputs(world, include_packs=False)
            again = spaice_sync.pull_colab_outputs(world, include_packs=False)
        self.assertEqual((res["items_imported"], res["packs_synced"], res["packs_refused"]), (1, 0, []))
        self.assertEqual([i["label"] for i in world["agent_item_packs"]], ["park fountain"])
        self.assertEqual(saved.call_count, 1)
        self.assertEqual(again["items_imported"], 0)                                # a patch is merged once
        self.assertEqual(asked.count("ls"), 2)                                      # the packs folder was never listed
        self.assertFalse(self.packs.exists())


if __name__ == "__main__":
    unittest.main()

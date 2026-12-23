"""Whole states side by side (`scripts/build_usa_states.py`): FEMA's state files, cells on a state line, the sea,
and a pack made on several processors."""
import json
import math
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import _audit_isolation  # noqa: F401,E402
from cbm import megaworld_storage, structures, water, world_pack  # noqa: E402
from test_usa_map import Place, record  # noqa: E402


def wkb(*polygons):
    out = struct.pack("<BII", 1, 6, len(polygons))
    for rings in polygons:
        out += struct.pack("<BII", 1, 3, len(rings))
        for ring in rings:
            out += struct.pack("<I", len(ring)) + b"".join(struct.pack("<dd", *p) for p in ring)
    return out


class StateFiles(Place):
    def test_shapes_are_read_with_their_courtyards_and_parts(self):
        a, b, c = [(0, 0), (4, 0), (4, 4), (0, 0)], [(1, 1), (2, 1), (2, 2), (1, 1)], [(9, 9), (8, 9), (8, 8), (9, 9)]
        self.assertEqual(structures._rings_of_wkb(wkb([a, b], [c])), [a, b, c])
        self.assertEqual(structures._rings_of_wkb(wkb([a])[9:]), [a])                       # a single polygon

    def test_the_quick_way_to_measure_an_overlap_gives_the_same(self):
        if structures._np is None:
            self.skipTest("no numpy")
        shapes = [[(0, 0), (20, 2), (18, 14), (3, 11)], [(5, 5), (30, 5), (30, 9), (12, 9), (12, 30), (5, 30)], [(19, 1), (25, 1), (22, 8)]]
        quick = [structures.common_area(a, b) for a in shapes for b in shapes]
        np, structures._np = structures._np, None
        try:
            self.assertEqual([round(v, 9) for v in quick], [round(structures.common_area(a, b), 9) for a in shapes for b in shapes])
        finally:
            structures._np = np

    def test_a_state_is_put_together_tile_by_tile_each_building_once(self):
        far = 60 * world_pack.CELL_M                                                        # in another tile
        recs = [record(n, self.box(40 * n, 0, 12, 10), STATE="GA", HEIGHT=4.0 + n) for n in range(3)]
        recs.append(record(7, self.box(far, 0, 12, 10), STATE="GA"))
        asked = []

        def read(box):
            asked.append(box)
            south, west, north, east = box
            return [r for r in recs if any(west <= lo <= east and south <= la <= north for lo, la in r["rings"][0])]

        corners = [self.near(-500, 500), self.near(far + 500, -500)]
        got = structures.combine_state(self.staging, read, (*corners[0], *corners[1]), enough=3)
        self.assertGreater(len(asked), 1)
        self.assertEqual((got["structures"], got["added"]), (4, 4))
        built = self.build()
        self.assertEqual(set(built), {"fema-GA-0", "fema-GA-1", "fema-GA-2", "fema-GA-7"})   # (Tennessee has a 7 as well)
        self.assertEqual((built["fema-GA-7"]["height_m"], built["fema-GA-7"]["height_from"]), (5.0, "guess"))    # what is usual in the state


class StateLine(Place):
    def test_a_cell_on_the_line_is_whole_in_both_packs(self):
        other = world_pack.Staging(self.dir / "other.sqlite")
        self.addCleanup(other.conn.close)
        self.staging.add_building(1, {"building": "house"}, self.box(-60, 0, 12, 10))
        self.staging.add_building(5, {"building": "house"}, self.box(0, 0, 12, 10))          # both files have this one
        other.add_building(5, {"building": "house", "measured_height": "6.50"}, self.box(0, 0, 12, 10))
        other.add_building(9, {"building": "house"}, self.box(60, 0, 12, 10), fema="TN")
        other.add_building(8, {"building": "house"}, self.box(-60, 0, 12, 10), fema="TN")    # the first one, under another name
        other.add_building(3, {"building": "house"}, self.box(5000, 0, 12, 10))              # well inside the other state
        got = structures.share_border(self.staging, other)
        self.assertEqual(got["cells"], 1)
        built = self.build()
        self.assertEqual(set(built), {"osm-1", "osm-5", "fema-TN-9"})
        self.assertEqual(built["osm-5"]["height_m"], 6.5)
        self.assertEqual(other.conn.execute("SELECT COUNT(*) FROM feat").fetchone()[0], 4)   # (not the first one twice)


class TheSea(Place):
    def sea(self):
        # a shore running north and south 50 m east of the middle, open water beyond it, and an island in it
        outer = [self.near(50, 60000), self.near(50, -60000), self.near(60000, -60000), self.near(60000, 60000)]
        island = [self.near(*p) for p in ((90, 0), (120, 0), (120, 30), (90, 30))]
        return [(outer, [island])]

    def test_it_is_laid_off_the_coast_and_no_further(self):
        self.staging.add_building(1, {"building": "house"}, self.box(-60, 0, 12, 10))
        cells = water.stage_sea(self.staging, self.sea())
        self.assertGreater(cells, 60)
        self.assertLess(cells, 900)
        far = max(abs(world_pack.cell_center(gx, gz)[1] - self.clon) for gx, gz in self.staging.conn.execute("SELECT gx, gz FROM feat"))
        self.assertLess(far, 3 * water.SEA_REACH_DEG)

    def test_two_states_have_the_same_sea_once(self):
        other = world_pack.Staging(self.dir / "other.sqlite")
        self.addCleanup(other.conn.close)
        elsewhere = ([self.near(*p) for p in ((-9000, 0), (-9000, -300), (-8700, -300), (-8700, 0))], [])
        self.staging.add_building(1, {"building": "house"}, self.box(-60, 0, 12, 10))
        other.add_building(2, {"building": "house"}, self.box(-60, 40, 12, 10))
        water.stage_sea(self.staging, self.sea())
        water.stage_sea(other, [elsewhere] + self.sea())                                     # (it is sent more of them)
        structures.share_border(self.staging, other)
        for staging in (self.staging, other):
            got = staging.conn.execute("SELECT gx FROM feat WHERE kind = ?", (world_pack.KIND_ZONE,)).fetchall()
            cells = staging.conn.execute("SELECT COUNT(*) FROM (SELECT DISTINCT gx, gz FROM feat WHERE kind = ?)", (world_pack.KIND_ZONE,)).fetchone()[0]
            self.assertGreater(cells, 60)
            self.assertEqual(len(got), cells)

    def test_it_lies_at_nought_with_the_ground_above_it(self):
        class Tiles:                                             # what the height data has: the bed of the sea
            stats = {}

            def sample_many(self, cells):
                return [{"is_real_dem": True, "subdivisions": 16, "min_y_m": 0.1 - (d or 0.0), "max_y_m": 0.1 - (d or 0.0), "base_asl_m": d,
                         "heights": [[0.1 - (d or 0.0)] * 17 for _ in range(17)]} for _a, _o, d in cells]

        self.staging.add_building(1, {"building": "house"}, self.box(-60, 0, 12, 10))
        water.stage_sea(self.staging, self.sea())
        packs = megaworld_storage.WORLD_PACKS_DIR
        packs.mkdir(parents=True)
        pack = world_pack.open_pack(packs / "t.sqlite")
        world_pack.assemble_pack(self.staging, pack, "t", Tiles())
        world_pack.close_pack(pack)
        self.addCleanup(megaworld_storage.release_pack, packs / "t.sqlite")
        at = megaworld_storage.lookup_world_pack_chunk(self.clat, self.clon, 0, 0, self.clat, self.clon)
        (zone,) = [z for z in at["zones"] if z["kind"] == "water"]
        self.assertEqual(len(zone["holes"]), 1)
        self.assertAlmostEqual(at["elevation"]["heights"][0][0] - zone["level"], 0.1, places=2)
        self.assertFalse(water.in_water(0, 0, zone))
        self.assertTrue(water.in_water(60, 60, zone))
        # past the last cell of it there is more sea, not a field
        row = world_pack.cell_of(*self.near(0, 0))[1]
        last = max(gx for gx, gz in self.staging.conn.execute("SELECT gx, gz FROM feat") if gz == row)
        lat, lon = world_pack.cell_center(last + 3, row)
        out = megaworld_storage.lookup_world_pack_chunk(lat, lon, 0, 0, lat, lon)
        self.assertTrue(out["empty_cell"])
        self.assertEqual([z["kind"] for z in out["zones"]], ["water"])
        self.assertTrue(water.in_water(0, 0, out["zones"][0]))
        self.assertEqual(out["zones"][0]["level"], zone["level"])


class InTheWater(Place):
    def test_a_platform_or_a_barge_is_no_building_but_a_boathouse_is(self):
        self.staging.add_water("lake", self.box(-150, -150, 200, 300))
        everything = [record(1, self.box(-100, 0, 50, 36), PRIM_OCC="Unclassified", HEIGHT=20.4),      # a gas platform
                      record(2, self.box(-40, 0, 9, 8), PRIM_OCC="Unclassified"),                      # a boathouse
                      record(3, self.box(0, 60, 18, 14)),                                              # a house on piles
                      record(4, self.box(80, 0, 50, 36), PRIM_OCC="Unclassified")]                     # ... and on land
        structures.combine(self.staging, everything)
        self.assertEqual(set(self.build()), {"fema-2", "fema-3", "fema-4"})


def back(x, z, clat, clon):
    return clat - z / world_pack.M_PER_DEG_LAT, clon + x / (world_pack.M_PER_DEG_LON * math.cos(math.radians(clat)))


class WhereAPointLies(Place):
    def test_a_point_near_a_corner_gets_its_own_cell_and_not_an_empty_one(self):
        gx, gz, clat, clon = world_pack.cell_of(self.clat, self.clon)
        for n, (dx, dz) in enumerate((i, j) for i in (-1, 0, 1) for j in (-1, 0, 1)):
            lat, lon = world_pack.cell_center(gx + dx, gz + dz)
            self.staging.add_building(n + 1, {"building": "house"}, [back(x, z, lat, lon) for x, z in ((0, 0), (10, 0), (10, 8), (0, 8))])
        self.build()
        for x in (-155, -80, 0, 80, 155):
            for z in (-155, 0, 155):
                lat, lon = back(x, z, clat, clon)
                at = megaworld_storage.lookup_world_pack_chunk(lat, lon, 0, 0, lat, lon)
                self.assertFalse(at.get("empty_cell"), (x, z))
                self.assertEqual([b["id"] for b in at["buildings"]], ["osm-5"])


class OnSeveralProcessors(Place):
    def test_the_pack_is_the_one_a_single_process_makes(self):
        try:
            import torch  # noqa: F401
        except ImportError:
            self.skipTest("no torch")
        for n in range(6):
            self.staging.add_building(n + 1, {"building": "house"}, self.box(9000 * n, 0, 12, 10))
            self.staging.add_road(n + 1, "residential", [self.near(9000 * n - 100, 30), self.near(9000 * n + 100, 30)], name="Mill St")
        self.staging.finish()
        (self.dir / "tiles").mkdir()
        sampler = world_pack.DemSampler(self.dir / "tiles", device="cpu", offline=True, fallback=world_pack.synthetic_grid)
        one, many, heard = world_pack.open_pack(self.dir / "one.sqlite"), world_pack.open_pack(self.dir / "many.sqlite"), []
        world_pack.assemble_pack(self.staging, one, "t", sampler)
        levels = world_pack._water_levels(self.staging, sampler)
        got = world_pack.assemble_parallel(self.dir / "stage.sqlite", many, "t", levels, self.dir / "tiles", workers=2,
                                           on_cell=lambda clat, clon, b, r, tags: heard.extend(x["id"] for x in b))
        cells = [{k: json.loads(zlib.decompress(v)) for k, v in c.execute("SELECT cell_key, payload_zlib FROM chunks")} for c in (one, many)]
        one.close()
        many.close()
        self.assertEqual(cells[0], cells[1])
        self.assertEqual((got["cells"], got["buildings"], sorted(heard)), (len(cells[0]), 6, [f"osm-{n + 1}" for n in range(6)]))


if __name__ == "__main__":
    unittest.main()

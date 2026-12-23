"""Lakes and rivers at their mapped size (`cbm/water.py`): cut into a pack's cells, with their islands, a surface
height from the ground under them, and no second river drawn down the middle of a mapped one."""
import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import _audit_isolation  # noqa: F401,E402
from cbm import earth_stream, megaworld_storage, water, world_pack  # noqa: E402

AT = world_pack.cell_center(-24900, 12070)                  # the middle of a cell in north Alabama
EAST = world_pack.M_PER_DEG_LON * world_pack._cos(AT[0])


def ll(points):
    """Metres east and north of AT -> (lat, lon)."""
    return [(AT[0] + y / world_pack.M_PER_DEG_LAT, AT[1] + x / EAST) for x, y in points]


def cut(outer, holes=()):
    return {(gx, gz): shapes for gx, gz, shapes in water.into_cells(ll(outer), [ll(h) for h in holes])}


def total(cells):
    return sum(abs(water.area_of(o)) - sum(abs(water.area_of(h)) for h in hs) for shapes in cells.values() for o, hs in shapes)


def circle(x, y, r, n=90):
    return [(x + r * math.cos(2 * math.pi * k / n), y + r * math.sin(2 * math.pi * k / n)) for k in range(n)]


class IntoCells(unittest.TestCase):
    def test_a_lake_keeps_its_size_and_fills_the_cells_in_its_middle(self):
        ring = circle(0, 0, 1000)
        cells = cut(ring)
        self.assertAlmostEqual(total(cells) / abs(water.area_of(ring)), 1.0, delta=0.004)
        middle = cells[(-24900, 12070)]
        self.assertEqual(len(middle), 1)
        self.assertAlmostEqual(abs(water.area_of(middle[0][0])), 320 * 320, delta=700)       # the whole square is water
        self.assertGreater(len(cells), 30)

    def test_an_island_is_cut_out_wherever_the_cells_fall(self):
        ring, small, large = circle(0, 0, 1000), circle(20, 30, 40, 24), circle(300, 200, 260)
        cells = cut(ring, [small, large])
        want = abs(water.area_of(ring)) - abs(water.area_of(small)) - abs(water.area_of(large))
        self.assertAlmostEqual(total(cells) / want, 1.0, delta=0.005)
        zone = {"points": cells[(-24900, 12070)][0][0], "holes": cells[(-24900, 12070)][0][1]}
        self.assertFalse(water.in_water(20, -30, zone))                                       # on the small island
        self.assertTrue(water.in_water(-100, 100, zone))

    def test_a_river_that_crosses_a_cell_twice_is_two_pieces(self):
        # a bend: in from the west, out to the east and back, 60 m wide, two arms 160 m apart
        bend = [(-900, 80), (500, 80), (500, -80), (-900, -80), (-900, -20), (440, -20), (440, 20), (-900, 20)]
        cells = cut(bend)
        self.assertEqual(len(cells[(-24900, 12070)]), 2)
        self.assertAlmostEqual(total(cells) / abs(water.area_of(bend)), 1.0, delta=0.005)

    def test_neighbours_meet_at_the_same_places(self):
        cells = cut([(-700, 33), (700, 71), (700, -48), (-700, -90)])
        def on(cell, x):
            return sorted(p[1] for o, _h in cells[cell] for p in o if abs(p[0] - x) < 0.6)
        self.assertEqual(len(on((-24900, 12070), 160)), 2)
        for a, b in zip(on((-24900, 12070), 160), on((-24899, 12070), -160)):
            self.assertAlmostEqual(a, b, delta=0.05)


class Surface(unittest.TestCase):
    def test_a_lake_is_level_and_a_river_falls_the_same_on_both_sides_of_an_edge(self):
        levels = water.Levels()
        n = world_pack.SUBS + 1
        whole = [[-160, -160], [160, -160], [160, 160], [-160, 160]]
        for k in range(-4, 5):
            levels.add(k, 12070, [{"area": "1", "flows": 1, "points": whole}], [[100.0 - k] * n for _ in range(n)])
            levels.add(k, 12090, [{"area": "2", "points": whole}], [[50.0 + (k == 3) * 9] * n for _ in range(n)])
        levels.finish()
        for k in (-2, 0, 1):
            self.assertAlmostEqual(levels.river_at(k, 12070, 160, 40), levels.river_at(k + 1, 12070, -160, 40), places=3)
        self.assertGreater(levels.river_at(-2, 12070, 0, 0), levels.river_at(2, 12070, 0, 0))
        river, = levels.put_on(0, 12070, [{"kind": "water", "area": "1", "flows": 1, "points": whole}], 40.0)
        self.assertEqual((len(river["levels"]), len(river["levels"][0])), (1, 4))
        self.assertAlmostEqual(river["levels"][0][0], 60.0, delta=1.0)
        lake, = levels.put_on(3, 12090, [{"kind": "water", "area": "2", "points": whole}], 40.0)
        self.assertEqual(lake["level"], 10.0)
        self.assertNotIn("area", lake)


class Lines(unittest.TestCase):
    LAKE = {"kind": "water", "points": [[-50, -50], [50, -50], [50, 50], [-50, 50]]}

    def test_a_river_is_not_drawn_twice(self):
        line = {"id": "ww-1", "kind": "river", "width_m": 24.0, "points": [[-40, 0], [40, 0]]}
        self.assertEqual(water.off_the_water([line], [self.LAKE]), [])

    def test_a_stream_ends_where_its_lake_begins(self):
        line = {"id": "ww-2", "kind": "stream", "width_m": 3.0, "points": [[-150, 0], [0, 0], [150, 20]]}
        first, second = water.off_the_water([line], [self.LAKE])
        self.assertEqual((first["points"][0], second["points"][-1]), ([-150, 0], [150, 20]))
        self.assertTrue(-50 <= first["points"][-1][0] <= -40)
        self.assertEqual(len({first["id"], second["id"]}), 2)

    def test_away_from_water_it_stays_as_it_was(self):
        line = {"id": "ww-3", "kind": "stream", "width_m": 3.0, "points": [[-150, 90], [150, 90]]}
        self.assertEqual(water.off_the_water([line], [self.LAKE]), [line])


class Manager(unittest.TestCase):
    ZONE = {"id": "z", "kind": "water", "points": [[0, 0], [90, 0], [90, 90], [0, 90]], "holes": [[[30, 30], [60, 30], [60, 60], [30, 60]]]}

    def test_an_island_is_dry_and_moves_with_its_lake(self):
        wet = earth_stream.water_test([self.ZONE], [])
        self.assertTrue(wet(10, 10))
        self.assertFalse(wet(45, 45))
        moved = megaworld_storage._shift_chunk_geom({"zones": [self.ZONE]}, 100.0, 5.0)
        self.assertEqual(moved["zones"][0]["holes"][0][0], [130, 35])

    def test_the_water_moves_with_the_ground_when_it_is_measured_from_the_anchor(self):
        ground = {"is_real_dem": True, "base_asl_m": 165.0, "heights": [[4.4, 5.0], [4.4, 6.0]]}
        zones = [{**self.ZONE, "level": 4.45}, {**self.ZONE, "levels": [[4.4, 4.5, 4.5, 4.4], [4.4] * 4]}, {"id": "p", "kind": "park", "points": []}]
        now = earth_stream._ground_from_anchor(ground, 169.5)
        lake, river, park = earth_stream._water_with_ground(zones, ground, now)
        self.assertAlmostEqual(lake["level"] - now["heights"][0][0], 0.05, places=2)
        self.assertEqual(river["levels"][0], [-0.1, 0.0, 0.0, -0.1])
        self.assertEqual(park, zones[2])
        self.assertIs(earth_stream._water_with_ground(zones, ground, ground), zones)


if __name__ == "__main__":
    unittest.main()

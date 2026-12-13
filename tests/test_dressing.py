"""The dressing of a street (cbm/dressing.py): the small things a cell is given for its kerbs, its shop fronts, its
houses, its parks, its roads and its flat roofs. The same function makes them in the Colab pack builder and in the
manager, by the same rules; these are the rules."""
import json
import math
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log
from cbm import dressing, earth_stream, megaworld_storage, world_pack  # noqa: E402

MIA = (25.7650, -80.1918)
BOX = (-160.0, -160.0, 160.0, 160.0)


def box_ring(cx, cz, w, d):
    return [[cx - w / 2, cz - d / 2], [cx + w / 2, cz - d / 2], [cx + w / 2, cz + d / 2], [cx - w / 2, cz + d / 2]]


def building(bid, cx, cz, w, d, height=12.0, house=False, kind="commercial", **arch):
    return {"id": bid, "cx": cx, "cz": cz, "span_x": w, "span_z": d, "height_m": height, "is_house": house,
            "zone": "residential" if house else "business", "kind": "house" if house else kind,
            "roof_shape": "gable" if house else "flat", "footprint": box_ring(cx, cz, w, d),
            "arch": {"cornice": False, "setback_tier": False, "rooftop_water_tank": False, **arch}}


def a_cell():
    """Two streets that cross (a shopping street east-west, a street of houses north-south), a service road, a
    motorway along the north edge, a park, a pond, lamps, a tree and parked cars."""
    roads = [
        {"id": "main", "name": "Main St", "highway": "secondary", "width_m": 10.5, "points": [[-160, 0], [0, 0], [160, 0]]},
        {"id": "elm", "name": "Elm St", "highway": "residential", "width_m": 7.8, "points": [[0, -160], [0, 0], [0, 160]]},
        {"id": "yard", "highway": "service", "width_m": 5.6, "points": [[60, 0], [60, -70]]},
        {"id": "m1", "highway": "motorway", "width_m": 14.0, "points": [[-160, -140], [160, -140]]},
        {"id": "over", "highway": "tertiary", "width_m": 10.5, "bridge": True, "points": [[-160, 120], [-60, 120]]},
    ]
    buildings = []
    for n, x in enumerate((-130, -100, -70, -40, 95, 125)):         # shops, set back from Main St
        buildings.append(building(f"shop-{n}", x, -24.0, 22.0, 24.0, height=9.0 + n, kind="retail"))
    buildings.append(building("corner", -17.0, -24.0, 18.0, 24.0, height=11.0, kind="retail"))    # the shop at the crossing
    buildings.append(building("tower", 110.0, 40.0, 30.0, 40.0, height=40.0, kind="office", cornice=True))
    buildings.append(building("close", -110.0, 13.0, 24.0, 12.0, height=10.0, kind="retail"))    # its front is at the pavement
    buildings.append(building("stepped", -40.0, 60.0, 26.0, 26.0, height=30.0, kind="office", setback_tier=True))
    for n, z in enumerate((40, 62, 84, 106, 128)):                  # houses along Elm St
        buildings.append(building(f"house-{n}", 17.0, float(z), 12.0, 14.0, height=6.0, house=True))
    zones = [{"kind": "park", "points": box_ring(-110.0, -100.0, 70.0, 50.0)},
             {"kind": "water", "points": box_ring(-60.0, 100.0, 36.0, 30.0)}]
    lamps = [{"id": f"lamp-{n}", "kind": "streetlight", "x": float(x), "z": 5.25 + 1.4} for n, x in enumerate(range(-150, 150, 24))]
    flora = [{"species": "live_oak", "x": -20.0, "z": -8.2, "scale": 1.0}]
    parked = [{"id": "p1", "x": -90.0, "z": -4.1}, {"id": "p2", "x": -84.0, "z": -4.1}]
    walks = [{"x": 9.5, "z": 0.0, "width_m": 9.6, "yaw_deg": 90}]
    return roads, buildings, zones, lamps, flora, parked, walks


def dress(**more):
    roads, buildings, zones, lamps, flora, parked, walks = a_cell()
    args = dict(zones=zones, world_objects=lamps, flora=flora, parked_cars=parked, crosswalks=walks, seed=5, box=BOX,
                wet=earth_stream.water_test(zones, []))
    args.update(more)
    return dressing.street_dressing(roads, buildings, **args), (roads, buildings, zones, lamps, flora, parked, walks)


def from_the_edge(x, z, roads, only=None):
    """-> (metres from the edge of the nearest carriageway, negative on it; that road)"""
    best = (1e9, None)
    for rd in roads:
        if only and rd["id"] not in only:
            continue
        half = rd["width_m"] / 2.0
        for (ax, az), (bx, bz) in zip(rd["points"], rd["points"][1:]):
            seg2 = (bx - ax) ** 2 + (bz - az) ** 2 or 1.0
            t = max(0.0, min(1.0, ((x - ax) * (bx - ax) + (z - az) * (bz - az)) / seg2))
            d = math.hypot(x - (ax + (bx - ax) * t), z - (az + (bz - az) * t)) - half
            if d < best[0]:
                best = (d, rd)
    return best


class TheRules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out, (cls.roads, cls.buildings, cls.zones, cls.lamps, cls.flora, cls.parked, cls.walks) = dress()
        cls.things = [(cls.out["kinds"][k], x, z, yaw) for k, x, z, yaw in cls.out["at"]]
        cls.roof = [(cls.out["kinds"][k], x, z, yaw, bid) for k, x, z, yaw, bid in cls.out["roof"]]

    def of(self, kind):
        return [t for t in self.things if t[0] == kind]

    def corners(self, kind, x, z, yaw):
        rule = dressing.KINDS[kind]
        fx, fz = math.sin(math.radians(yaw)), math.cos(math.radians(yaw))
        return dressing._footprint(x, z, fx, fz, rule["wide"], rule["deep"])

    def test_a_cell_is_given_every_kind_it_has_room_for(self):
        self.assertEqual((self.out["v"], self.out["kinds"]), (dressing.DRESSING_VERSION, dressing.KIND_LIST))
        got = {t[0] for t in self.things} | {t[0] for t in self.roof}
        for kind in ("street_sign", "bollard", "litter_bin", "planter", "bike_rack", "parking_meter", "cafe_set", "mailbox_post",
                     "park_bench", "drain", "manhole", "roof_ac", "tree_tub", "kerb_bench"):
            self.assertIn(kind, got)
        self.assertGreater(len(self.things), 60)
        self.assertLessEqual(len(self.things), dressing.DRESSING_MOST)

    def test_most_of_what_a_street_is_given_stands_up_and_is_seen(self):
        # (covers and drains were once more than a third of it: they lie flat and are hardly seen)
        flat = [t for t in self.things if t[0] in dressing.FLAT]
        self.assertLess(len(flat), len(self.things) * 0.22)
        seen = [t for t in self.things if t[0] in ("tree_tub", "kerb_bench", "planter", "litter_bin", "bike_rack", "cafe_set")]
        self.assertGreater(len(seen), len(self.things) * 0.45)
        self.assertGreater(len(seen), 2 * len(flat))
        # along one road a drain comes every other step and a cover every fourth
        for road, along in (("main", 1), ("elm", 2)):
            for kind, least in (("drain", 2 * dressing.COVER_STEP_M), ("manhole", 4 * dressing.COVER_STEP_M)):
                at = sorted(t[along] for t in self.of(kind) if from_the_edge(t[1], t[2], self.roads)[1]["id"] == road)
                self.assertGreaterEqual(len(at), 2, (road, kind))
                for one, next_one in zip(at, at[1:]):
                    self.assertGreaterEqual(next_one - one, least - 0.2, (road, kind))

    def test_nothing_stands_on_a_carriageway(self):
        for kind, x, z, yaw in self.things:
            if kind in dressing.FLAT:
                continue
            for px, pz in self.corners(kind, x, z, yaw):
                self.assertGreater(from_the_edge(px, pz, self.roads)[0], 0.0, (kind, x, z))

    def test_a_cover_and_a_drain_lie_in_the_road_and_not_on_a_crossing(self):
        flat = [t for t in self.things if t[0] in dressing.FLAT]
        self.assertGreater(len(flat), 8)
        for kind, x, z, _yaw in flat:
            self.assertLess(from_the_edge(x, z, self.roads)[0], 0.0, (kind, x, z))
            self.assertGreater(math.hypot(x - 9.5, z - 0.0), 4.4, (kind, x, z))
        for _kind, x, z, _yaw in self.of("drain"):                               # a drain is in the gutter
            self.assertGreater(from_the_edge(x, z, self.roads)[0], -0.6)

    def test_a_kerb_thing_stands_on_the_pavement_of_a_street_that_has_one(self):
        kerb = [t for t in self.things if dressing.KINDS[t[0]]["where"] == "kerb"]
        self.assertGreater(len(kerb), 20)
        for kind, x, z, _yaw in kerb:
            edge, road = from_the_edge(x, z, self.roads, only=("main", "elm"))
            self.assertAlmostEqual(edge, dressing.KINDS[kind]["edge"], delta=0.12, msg=(kind, x, z))
            self.assertLess(edge + dressing.KINDS[kind]["deep"] / 2.0, dressing.PAVEMENT_M + 0.01, (kind, x, z))
            self.assertIn(road["highway"], dressing.PAVED)
        for kind, x, z, _yaw in self.things:                                     # nothing along the motorway, the yard or the bridge
            if kind in dressing.FLAT:
                self.assertNotEqual(from_the_edge(x, z, self.roads)[1]["id"], "m1")
                self.assertNotEqual(from_the_edge(x, z, self.roads)[1]["id"], "over")
            else:
                self.assertGreater(from_the_edge(x, z, self.roads, only=("m1",))[0], 3.0, (kind, x, z))

    def test_a_kerb_thing_faces_the_street(self):
        for kind, x, z, yaw in self.things:
            if dressing.KINDS[kind]["where"] != "kerb":
                continue
            fx, fz = math.sin(math.radians(yaw)), math.cos(math.radians(yaw))
            here, road = from_the_edge(x, z, self.roads, only=("main", "elm"))
            self.assertLess(from_the_edge(x + fx * 0.3, z + fz * 0.3, [road])[0], here + (0.01 if kind == "bollard" else -0.2), (kind, x, z, yaw))

    def test_nothing_is_in_a_building_in_water_or_outside_the_cell(self):
        wet = earth_stream.water_test(self.zones, [])
        for kind, x, z, yaw in self.things:
            self.assertTrue(BOX[0] <= x < BOX[2] and BOX[1] <= z < BOX[3], (kind, x, z))
            for px, pz in self.corners(kind, x, z, yaw):
                self.assertFalse(wet(px, pz), (kind, x, z))
                for b in self.buildings:
                    self.assertFalse(abs(px - b["cx"]) <= b["span_x"] / 2 and abs(pz - b["cz"]) <= b["span_z"] / 2, (kind, x, z, b["id"]))

    def test_things_keep_clear_of_lamps_trees_and_each_other(self):
        standing = [t for t in self.things if t[0] not in dressing.FLAT]
        for kind, x, z, _yaw in standing:
            for lamp in self.lamps:
                self.assertGreaterEqual(math.hypot(x - lamp["x"], z - lamp["z"]), dressing.CLEAR_THING_M - 0.06, (kind, x, z))
            self.assertGreaterEqual(math.hypot(x + 20.0, z + 8.2), dressing.CLEAR_PLANT_M - 0.06, (kind, x, z))
        for i, a in enumerate(standing):
            for b in standing[i + 1:]:
                self.assertGreaterEqual(math.hypot(a[1] - b[1], a[2] - b[2]), dressing.CLEAR_OTHER_M - 0.06, (a, b))
                if a[0] == b[0]:
                    self.assertGreaterEqual(math.hypot(a[1] - b[1], a[2] - b[2]), dressing.KINDS[a[0]]["apart"] - 0.11, (a, b))

    def test_a_sign_stands_where_two_streets_meet_and_bollards_guard_the_corner_by_the_shops(self):
        signs = self.of("street_sign")
        self.assertTrue(signs)                                                    # (one a corner: signs keep apart)
        for _kind, x, z, _yaw in signs:
            self.assertLess(math.hypot(x, z), 16.0, (x, z))                        # the one crossing, at the middle
        self.assertTrue(self.of("bollard"))
        for _kind, x, z, _yaw in self.of("bollard"):
            self.assertLess(math.hypot(x, z), 18.0)

    def test_a_meter_stands_where_cars_are_parked(self):
        meters = self.of("parking_meter")
        self.assertTrue(meters)
        for _kind, x, z, _yaw in meters:
            self.assertLess(min(math.hypot(x - c["x"], z - c["z"]) for c in self.parked), 7.5, (x, z))

    def test_tables_stand_before_a_shop_behind_the_pavement_and_a_house_has_its_letter_box_at_the_kerb(self):
        sets = self.of("cafe_set")
        self.assertTrue(sets)
        for _kind, x, z, yaw in sets:
            edge, _road = from_the_edge(x, z, self.roads, only=("main", "elm"))
            self.assertGreaterEqual(edge - dressing.KINDS["cafe_set"]["deep"] / 2.0, dressing.PAVEMENT_M - 0.06, (x, z))
            self.assertTrue(any(not b["is_house"] and abs(x - b["cx"]) <= b["span_x"] / 2 + 2.0 and abs(z - b["cz"]) <= b["span_z"] / 2 + 2.0
                                for b in self.buildings), (x, z))                 # (its front, or its side on a corner)
        # the shop whose front is at the pavement has no room before it
        self.assertFalse([t for t in self.things if t[0] in ("cafe_set", "sandwich_board") and abs(t[1] + 110.0) <= 12.0 and 0.0 < t[2] < 8.0])
        boxes = self.of("mailbox_post")
        self.assertEqual(len(boxes), 5)                                           # one a house
        for _kind, x, z, _yaw in boxes:
            self.assertAlmostEqual(from_the_edge(x, z, self.roads, only=("elm",))[0], dressing.KINDS["mailbox_post"]["edge"], delta=0.1)
            self.assertGreater(x, 0.0)                                            # on the houses' side of Elm St

    def test_the_park_has_its_benches(self):
        park = [t for t in self.things if dressing.KINDS[t[0]]["where"] == "park"]
        self.assertGreaterEqual(len(park), 3)
        for kind, x, z, _yaw in park:
            self.assertTrue(-145.0 <= x <= -75.0 and -125.0 <= z <= -75.0, (kind, x, z))

    def test_a_roof_thing_is_on_a_flat_roof_inside_its_outline(self):
        by_id = {b["id"]: b for b in self.buildings}
        self.assertGreaterEqual(len(self.roof), 6)
        on = {bid for *_rest, bid in self.roof}
        self.assertIn("tower", on)
        self.assertFalse([bid for bid in on if bid.startswith("house") or bid == "stepped"])     # no pitched roof, no stepped tower
        for kind, x, z, yaw, bid in self.roof:
            b = by_id[bid]
            fx, fz = math.sin(math.radians(yaw)), math.cos(math.radians(yaw))
            for px, pz in dressing._footprint(x, z, fx, fz, dressing.KINDS[kind]["wide"], dressing.KINDS[kind]["deep"]):
                self.assertTrue(abs(px - b["cx"]) < b["span_x"] / 2 and abs(pz - b["cz"]) < b["span_z"] / 2, (kind, bid))
            self.assertGreater(math.hypot(x - b["cx"], z - b["cz"]), 2.0)          # the middle is kept clear
        self.assertGreaterEqual(sum(1 for *_r, bid in self.roof if bid == "tower"), 3)   # a big roof holds more

    def test_the_same_cell_is_dressed_the_same_way_each_time_and_another_seed_differs(self):
        again, _ = dress()
        self.assertEqual(again, self.out)
        other, _ = dress(seed=6)
        self.assertNotEqual(other["at"], self.out["at"])

    def test_when_a_cell_has_too_many_the_least_important_are_left_out(self):
        few, _ = dress(most=20, roof_most=3)
        self.assertEqual((len(few["at"]), len(few["roof"])), (20, 3))
        kinds = [few["kinds"][it[0]] for it in few["at"]]
        self.assertIn("street_sign", kinds)
        self.assertFalse(set(kinds) & {"drain", "manhole"})
        self.assertLessEqual(max(dressing.KINDS[k]["rank"] for k in kinds), 2)


class AsItIsSent(unittest.TestCase):
    def setUp(self):
        self.out, (self.roads, self.buildings, self.zones, *_rest) = dress()
        for b in self.buildings:
            b["ground_y"] = 3.0

    def test_a_roof_thing_is_given_the_height_of_its_roof(self):
        sent = dressing.settle_dressing(self.out, self.roads, self.buildings)
        self.assertEqual((sent["v"], sent["kinds"], len(sent["at"])), (dressing.DRESSING_VERSION, dressing.KIND_LIST, len(self.out["at"])))
        tops = {(x, z): y for _k, x, z, _yaw, y in sent["roof"]}
        tower = [(x, z) for _k, x, z, _yaw, bid in self.out["roof"] if bid == "tower"]
        self.assertTrue(tower)
        for at in tower:
            self.assertAlmostEqual(tops[at], 3.0 + 40.0 + 0.5)                     # the ground, the height, the cornice
        shop = [(x, z) for _k, x, z, _yaw, bid in self.out["roof"] if bid == "shop-0"]
        for at in shop:
            self.assertAlmostEqual(tops[at], 3.0 + 9.0 + 0.15)

    def test_what_no_longer_fits_the_chunk_is_left_out(self):
        whole = dressing.settle_dressing(self.out, self.roads, self.buildings)
        # the building is gone (a builder's stands there): so is what was on its roof
        fewer = dressing.settle_dressing(self.out, self.roads, [b for b in self.buildings if b["id"] != "tower"])
        self.assertEqual(len(whole["roof"]) - len(fewer["roof"]), sum(1 for *_r, bid in self.out["roof"] if bid == "tower"))
        # the street is drawn wider than the pack had it: what would now stand in it is left out
        wide = [dict(r, width_m=r["width_m"] + 3.0) for r in self.roads]
        kept = dressing.settle_dressing(self.out, wide, self.buildings)
        self.assertLess(len(kept["at"]), len(whole["at"]))
        for k, x, z, _yaw in kept["at"]:
            if kept["kinds"][k] not in dressing.FLAT:
                self.assertGreater(from_the_edge(x, z, wide)[0], 0.0)
        # a lot that is taken, and water that was not there
        lot = dressing.settle_dressing(self.out, self.roads, self.buildings, taken_boxes=[(-100.0, -8.0, 30.0, 6.0)])
        self.assertLess(len(lot["at"]), len(whole["at"]))
        self.assertFalse([it for it in lot["at"] if abs(it[1] + 100.0) <= 30.0 and abs(it[2] + 8.0) <= 6.0])
        dry = dressing.settle_dressing(self.out, self.roads, self.buildings, wet=lambda x, z: x > 0)
        self.assertTrue(dry["at"])
        self.assertFalse([it for it in dry["at"] if it[1] > 0])

    def test_what_is_not_dressing_is_not_sent(self):
        self.assertIsNone(dressing.settle_dressing(None, self.roads, self.buildings))
        self.assertIsNone(dressing.settle_dressing({"at": [[0, 1, 2, 3]]}, self.roads, self.buildings))
        odd = {"v": 1, "kinds": ["bollard", "a_thing_from_later"], "at": [[0, 50.0, 30.0, 0], [1, 52.0, 30.0, 0], ["x"], [0, 0.0, 0.0, 0]], "roof": [[0, 1, 2, 3, "tower"]]}
        sent = dressing.settle_dressing(odd, self.roads, self.buildings)
        self.assertEqual(sent["at"], [[dressing.KIND_LIST.index("bollard"), 50.0, 30.0, 0]])     # the one in the road, and the unknown kind, are gone
        self.assertEqual(sent["roof"], [])

    def test_a_pack_cell_is_moved_with_its_dressing(self):
        moved = dressing.shifted(self.out, 320.0, -640.0)
        self.assertEqual(len(moved["at"]), len(self.out["at"]))
        a, b = self.out["at"][0], moved["at"][0]
        self.assertEqual((b[0], b[3]), (a[0], a[3]))
        self.assertAlmostEqual(b[1] - a[1], 320.0, places=1)
        self.assertAlmostEqual(b[2] - a[2], -640.0, places=1)
        self.assertEqual(moved["roof"][0][4], self.out["roof"][0][4])
        geom = megaworld_storage._shift_chunk_geom({"buildings": [], "roads": [], "dressing": self.out}, 320.0, -640.0)
        self.assertEqual(geom["dressing"], moved)


class ThePackBuilderAndTheStream(unittest.TestCase):
    """The Colab pack builder makes the dressing for each cell; the manager makes it for a chunk that has none."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)

    class NoTiles:
        stats = {}

        def sample_many(self, cells):
            return [{"is_real_dem": False, "heights": []} for _ in cells]

    def test_a_pack_cell_brings_its_dressing(self):
        staging = world_pack.Staging(Path(self.td.name) / "stage.sqlite", batch=7)
        self.addCleanup(lambda: staging.conn.close())
        _gx, _gz, clat, clon = world_pack.cell_of(33.5186, -86.8104)

        def near(east_m, south_m):
            return (clat - south_m / world_pack.M_PER_DEG_LAT, clon + east_m / (world_pack.M_PER_DEG_LON * math.cos(math.radians(clat))))

        staging.add_road(1, "secondary", [near(-150, 0), near(150, 0)], name="Main St")
        staging.add_road(2, "residential", [near(0, -150), near(0, 150)], name="Elm St")
        for n, x in enumerate((-120, -90, -60, 60, 90, 120)):
            ring = [near(x - 10, -36), near(x + 10, -36), near(x + 10, -12), near(x - 10, -12)]
            staging.add_building(10 + n, {"building": "retail", "building:levels": "3"}, ring + [ring[0]])
        staging.finish()
        pack = world_pack.open_pack(Path(self.td.name) / "p.sqlite")
        stats = world_pack.assemble_pack(staging, pack, "t", self.NoTiles())
        blobs = [r[0] for r in pack.execute("SELECT payload_zlib FROM chunks")]
        world_pack.close_pack(pack, meta={"name": "t"})
        self.assertGreaterEqual(world_pack.PACK_VERSION, 6)
        cell = json.loads(zlib.decompress(blobs[0]))
        got = cell["dressing"]
        self.assertEqual((got["v"], got["kinds"]), (dressing.DRESSING_VERSION, dressing.KIND_LIST))
        self.assertGreater(len(got["at"]), 15)
        self.assertEqual(stats["dressing"], len(got["at"]) + len(got["roof"]))
        roads = earth_stream.with_uniform_roads({"roads": cell["roads"]})["roads"]
        for k, x, z, _yaw in got["at"]:
            if got["kinds"][k] not in dressing.FLAT:
                self.assertIsNone(earth_stream._near_road(x, z, roads, 0.0), (got["kinds"][k], x, z))
            self.assertTrue(-160.0 <= x < 160.0 and -160.0 <= z < 160.0)
        ids = {b["id"] for b in cell["buildings"]}
        self.assertTrue(got["roof"])
        self.assertTrue(all(it[4] in ids for it in got["roof"]))

    def stream(self, **patches):
        tmp = Path(self.td.name)
        for p in (mock.patch.object(megaworld_storage, "WORLD_PACKS_DIR", tmp / "none"),
                  mock.patch.object(megaworld_storage, "mark_dirty", lambda *a, **k: None),
                  mock.patch.object(earth_stream, "CHUNKS_DIR", tmp / "chunks"),
                  mock.patch.object(earth_stream, "TILES_DIR", tmp / "tiles"),
                  mock.patch.object(earth_stream, "ENRICH_FILE", tmp / "enrich.json")):
            p.start()
            self.addCleanup(p.stop)
        earth_stream._enrich_loaded = False
        earth_stream._enrichments = {"chunks": {}, "queue": []}
        world = {"geo_anchor": {"origin_lat": MIA[0], "origin_lon": MIA[1], "city": "Miami, FL", "sector_id": "us-miami"},
                 "buildings": [], "city_props": []}
        return earth_stream.stream_chunk(world, ix=0, iz=0, live_osm=False, **patches)

    def test_a_chunk_with_no_dressing_is_given_it_as_it_is_sent(self):
        chunk = self.stream()
        got = chunk["dressing"]
        self.assertEqual((got["v"], got["kinds"]), (dressing.DRESSING_VERSION, dressing.KIND_LIST))
        self.assertGreater(len(got["at"]), 40)
        self.assertLessEqual(len(got["at"]), dressing.DRESSING_MOST)
        self.assertLessEqual(len(got["roof"]), dressing.DRESSING_ROOF_MOST)
        cx, cz = chunk["center"]["x"], chunk["center"]["z"]
        for k, x, z, _yaw in got["at"]:
            kind = got["kinds"][k]
            self.assertTrue(abs(x - cx) <= 160.0 and abs(z - cz) <= 160.0, (kind, x, z))
            if kind not in dressing.FLAT:
                self.assertIsNone(earth_stream._near_road(x, z, chunk["roads"], 0.0), (kind, x, z))
        tops = {b["id"]: b["ground_y"] + dressing.roof_top_m(b) for b in chunk["buildings"]}
        self.assertTrue(got["roof"])
        for _k, x, z, _yaw, y in got["roof"]:
            self.assertTrue(any(abs(y - top) < 0.011 for top in tops.values()), (x, z, y))
        self.assertLess(len(json.dumps(got, separators=(",", ":"))), 16000)        # a few kilobytes a chunk

    def test_the_fast_delivery_leaves_it_out(self):
        self.assertIsNone(self.stream(delivery_mode="fast")["dressing"])


if __name__ == "__main__":
    unittest.main()

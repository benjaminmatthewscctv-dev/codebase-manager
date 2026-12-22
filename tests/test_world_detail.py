"""Full detail: what a pack and a live chunk read from the map, the shapes of items, and what the builders add.

A pack built in Colab and a chunk fetched live go by one list (`cbm/earth_stream.py`, "what is read from the map"):
how many lanes a road has, which way a one-way street runs and how fast it is, the benches, bins and stop signs
that stand on a street, woods, beaches, fields and car parks. The viewer's cars keep to those lanes. An item from an
item pack is shaped by what its name says it is. The world's builders work in the number the dispatcher's agent
limits give, stand cars at kerbs and furnish the buildings."""
import io
import json
import math
import shutil
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log
from cbm import earth_stream, interiors, megaworld_storage, office, spaice_sync, world_pack, world_sim  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")
MIA = (25.765, -80.1918)
BOX = (-160.0, -160.0, 160.0, 160.0)


class ReadFromTheMap(unittest.TestCase):
    def test_a_road_carries_its_lanes_its_way_and_its_speed_only_where_the_map_gives_them(self):
        self.assertEqual(earth_stream.road_details({"lanes": "4", "oneway": "yes", "maxspeed": "45 mph", "bridge": "yes"}, "primary"),
                         {"width_m": 10.8, "lanes": 3, "oneway": 1, "maxspeed_mps": 20.1, "bridge": True})
        self.assertEqual(earth_stream.road_details({}, "residential"), {"width_m": 7.8})
        self.assertEqual(earth_stream.road_details({"oneway": "-1", "maxspeed": "50"}, "tertiary")["oneway"], -1)
        self.assertEqual(earth_stream.road_details({"oneway": "-1", "maxspeed": "50"}, "tertiary")["maxspeed_mps"], 13.9)
        self.assertEqual(earth_stream.road_details({}, "motorway")["oneway"], 1)            # a motorway carriageway
        self.assertEqual(earth_stream.road_details({"junction": "roundabout"}, "tertiary")["oneway"], 1)
        self.assertEqual(earth_stream.road_details({"tunnel": "yes", "width": "9"}, "service"), {"width_m": 5.6, "tunnel": True})

    def test_every_road_of_a_class_is_one_width_whatever_its_tags_say(self):
        for kind in ("primary", "secondary", "residential", "service", "primary_link", "track"):
            widths = {earth_stream.road_details(tags, kind)["width_m"]
                      for tags in ({}, {"lanes": "1"}, {"lanes": "2"}, {"lanes": "6"}, {"width": "4"}, {"width": "22"}, {"lanes": "3", "width": "30"})}
            self.assertEqual(widths, {earth_stream.road_section_m(kind)}, kind)
            self.assertLess(earth_stream.road_section_m(kind, 1), earth_stream.road_section_m(kind), kind)   # one-way is narrower
        self.assertGreater(earth_stream.road_section_m("primary"), earth_stream.road_section_m("secondary"))
        self.assertGreater(earth_stream.road_section_m("secondary"), earth_stream.road_section_m("residential"))
        self.assertGreater(earth_stream.road_section_m("residential"), earth_stream.road_section_m("service"))
        # a road is marked with no more lanes than fit across it
        self.assertEqual(earth_stream.road_details({"lanes": "8"}, "residential")["lanes"], 2)
        self.assertEqual(earth_stream.road_details({"lanes": "2"}, "primary")["lanes"], 2)

    def test_a_chunk_kept_from_before_is_served_with_uniform_roads(self):
        kept = {
            "roads": [
                {"id": "a", "highway": "residential", "width_m": 12.0, "lanes": 3, "points": [[0, 0], [100, 0]]},
                {"id": "b", "highway": "residential", "width_m": 7.8, "points": [[0, 50], [100, 50]]},
                {"id": "m", "highway": "motorway", "width_m": 20.0, "points": [[0, 90], [100, 90]]},
            ],
            "parked_cars": [{"id": "pcar-0-0-0", "x": 50, "z": 4.85}, {"id": "pcar-0-0-1", "x": 60, "z": -4.85},
                            {"id": "lot-1", "x": 50, "z": 4.85}],
            "crosswalks": [{"x": 9.5, "z": 0.0, "width_m": 11.04, "yaw_deg": 90.0}],
            "flora": [{"id": "t1"}],
        }
        before = json.dumps(kept, sort_keys=True)
        got = earth_stream.with_uniform_roads(kept)
        self.assertEqual(json.dumps(kept, sort_keys=True), before)                     # what was kept is not touched
        self.assertEqual([(r["id"], r["width_m"], r.get("lanes")) for r in got["roads"]],
                         [("a", 7.8, 2), ("b", 7.8, None), ("m", 10.8, None)])         # a motorway carriageway is one-way
        cars = {c["id"]: (c["x"], c["z"]) for c in got["parked_cars"]}
        self.assertEqual(cars["pcar-0-0-0"], (50.0, 2.75))                             # at the new kerb, on its own side
        self.assertEqual(cars["pcar-0-0-1"], (60.0, -2.75))
        self.assertEqual(cars["lot-1"], (50, 4.85))                                    # a car in a car park stays
        self.assertEqual(got["crosswalks"][0]["width_m"], 7.18)
        self.assertIs(got["flora"], kept["flora"])
        self.assertIs(earth_stream.with_uniform_roads(got), got)                       # already uniform: as it is
        # and every chunk that is sent out goes through it
        src = (ROOT / "cbm" / "earth_stream.py").read_text(encoding="utf-8")
        self.assertIn("geom_data = with_uniform_roads(geom_data)", src)

    def test_what_stands_on_a_street_and_what_the_land_is(self):
        kinds = {("highway", "stop"): "stop_sign", ("amenity", "bench"): "bench", ("power", "pole"): "power_pole",
                 ("emergency", "fire_hydrant"): "fire_hydrant", ("amenity", "waste_basket"): "bin",
                 ("amenity", "post_box"): "mailbox", ("amenity", "bicycle_parking"): "bike_rack",
                 ("highway", "street_lamp"): "streetlight", ("natural", "tree"): "tree"}
        for (key, value), kind in kinds.items():
            self.assertEqual(earth_stream.street_object_kind({key: value})[0], kind)
        self.assertIsNone(earth_stream.street_object_kind({"amenity": "cafe"}))
        # a traffic light is kept before a tree when a cell holds more than it may
        self.assertLess(earth_stream.street_object_kind({"highway": "traffic_signals"})[1],
                        earth_stream.street_object_kind({"natural": "tree"})[1])
        land = {("natural", "wood"): "forest", ("landuse", "forest"): "forest", ("natural", "beach"): "sand",
                ("leisure", "pitch"): "pitch", ("landuse", "farmland"): "farmland", ("natural", "wetland"): "wetland",
                ("landuse", "grass"): "grass", ("natural", "water"): "water", ("leisure", "park"): "park",
                ("amenity", "parking"): "parking"}
        for (key, value), kind in land.items():
            self.assertEqual(earth_stream.land_kind({key: value}), kind)
        self.assertIsNone(earth_stream.land_kind({"landuse": "industrial"}))
        self.assertIsNone(earth_stream.land_kind({"amenity": "parking", "parking": "multi-storey"}))   # a building

    def test_a_wood_has_trees_and_a_car_park_has_cars_in_rows(self):
        wood = {"id": "zn-1", "kind": "forest", "points": [[-100, -100], [0, -100], [0, 0], [-100, 0]]}
        lot = {"id": "zn-2", "kind": "parking", "points": [[40, 40], [110, 40], [110, 100], [40, 100]]}
        road = {"id": "rd-1", "highway": "residential", "width_m": 8.0, "points": [[-160, -50], [160, -50]]}
        trees, cars = earth_stream.land_extras([wood, lot], BOX, 7, None, [road], [])
        again = earth_stream.land_extras([wood, lot], BOX, 7, None, [road], [])
        self.assertEqual((trees, cars), again)
        self.assertGreater(len(trees), 20)
        for t in trees:
            self.assertTrue(-100 <= t["x"] <= 0 and -100 <= t["z"] <= 0)
            self.assertGreater(abs(t["z"] + 50), 4.0)                               # none on the road through the wood
        self.assertTrue(4 <= len(cars) <= 14)                                       # never a full car park
        for c in cars:
            self.assertTrue(40 <= c["x"] <= 110 and 40 <= c["z"] <= 100)
            self.assertTrue(c["in_lot"])
            self.assertNotEqual(c["class_id"], "police_cruiser")
        gaps = [math.hypot(a["x"] - b["x"], a["z"] - b["z"]) for i, a in enumerate(cars) for b in cars[i + 1:]]
        self.assertGreaterEqual(min(gaps), earth_stream.LOT_STALL_M[0] - 0.01)       # each in a stall of its own
        self.assertGreater(len({c["z"] for c in cars}), 1)                          # not all along one edge

    def test_a_pack_and_a_live_chunk_hold_the_same_amount(self):
        for what, n in earth_stream.CHUNK_LIMITS.items():
            self.assertEqual(world_pack.DEFAULT_LIMITS[what], n)
        self.assertGreaterEqual(world_pack.PACK_VERSION, 5)


class LiveChunk(unittest.TestCase):
    """What the manager makes of the map server's answer for one chunk."""

    @staticmethod
    def line(*offsets):
        return [{"lat": MIA[0] + dlat, "lon": MIA[1] + dlon} for dlat, dlon in offsets]

    def test_lanes_street_objects_and_land_are_asked_for_and_kept(self):
        m = 1.0 / world_pack.M_PER_DEG_LAT
        elements = [
            {"type": "way", "id": 1, "tags": {"highway": "primary", "name": "Biscayne Blvd", "lanes": "3", "oneway": "yes",
                                              "maxspeed": "35 mph"}, "geometry": self.line((0.0, -0.001), (0.0, 0.001))},
            {"type": "way", "id": 2, "tags": {"natural": "wood"},
             "geometry": self.line((60 * m, -0.001), (120 * m, -0.001), (120 * m, -0.0003), (60 * m, -0.0003), (60 * m, -0.001))},
            {"type": "way", "id": 3, "tags": {"amenity": "parking"},
             "geometry": self.line((-120 * m, 0.0002), (-60 * m, 0.0002), (-60 * m, 0.0009), (-120 * m, 0.0009), (-120 * m, 0.0002))},
            {"type": "node", "id": 4, "lat": MIA[0] + 10 * m, "lon": MIA[1] + 0.0002, "tags": {"amenity": "bench"}},
            {"type": "node", "id": 5, "lat": MIA[0] + 10 * m, "lon": MIA[1] + 0.0004, "tags": {"highway": "stop"}},
            {"type": "node", "id": 6, "lat": MIA[0] + 10 * m, "lon": MIA[1] + 0.0006, "tags": {"amenity": "cafe"}},
        ]
        asked = []

        def fake_open(req, timeout=None):
            asked.append(req.data.decode("utf-8"))
            return io.BytesIO(json.dumps({"elements": elements}).encode("utf-8"))

        with mock.patch.object(earth_stream.urllib.request, "urlopen", fake_open):
            got = earth_stream._fetch_osm_3d_chunk(MIA[0] - 0.002, MIA[1] - 0.002, MIA[0] + 0.002, MIA[1] + 0.002, *MIA)
        for word in ("bench", "waste_basket", "wood", "parking", "beach"):
            self.assertIn(word, asked[0])
        (road,) = got["roads"]
        self.assertEqual((road["lanes"], road["oneway"], road["maxspeed_mps"]), (3, 1, 15.6))
        self.assertEqual(sorted(o["kind"] for o in got["world_objects"] if str(o.get("id", "")).startswith("nd-")),
                         ["bench", "stop_sign"])
        self.assertEqual(sorted(z["kind"] for z in got["zones"]), ["forest", "parking"])
        self.assertTrue(got["flora"])                                               # the wood's trees
        self.assertTrue([c for c in got["parked_cars"] if c.get("in_lot")])         # the car park's cars


class StandInTiles:
    """Ground with no height tiles to hand."""
    stats = {}

    def prefetch(self, cells):
        return None

    def sample_many(self, cells):
        return [{"is_real_dem": False, "heights": [], "base_asl_m": 18.0} for _ in cells]


class CityFromTheMap(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.tmp = Path(self.td.name)
        _gx, _gz, self.clat, self.clon = world_pack.cell_of(*MIA)
        self.city = {"id": "testville", "name": "Testville, FL", "lat": self.clat, "lon": self.clon, "radius": 1}
        for p in (mock.patch.object(megaworld_storage, "WORLD_PACKS_DIR", self.tmp / "none"),
                  mock.patch.object(earth_stream, "CHUNKS_DIR", self.tmp / "chunks"),
                  mock.patch.object(earth_stream, "TILES_DIR", self.tmp / "tiles"),
                  mock.patch.object(earth_stream, "ENRICH_FILE", self.tmp / "enrich.json")):
            p.start()
            self.addCleanup(p.stop)
        earth_stream._enrich_loaded = False
        earth_stream._enrichments = {"chunks": {}, "queue": []}

    def at(self, east, south):
        return {"lat": self.clat - south / world_pack.M_PER_DEG_LAT,
                "lon": self.clon + east / (world_pack.M_PER_DEG_LON * math.cos(math.radians(self.clat)))}

    def cells(self, db):
        import sqlite3
        conn = sqlite3.connect(str(db))
        rows = {k: json.loads(zlib.decompress(blob)) for k, blob in conn.execute("SELECT cell_key, payload_zlib FROM chunks")}
        conn.close()
        return rows

    def test_a_city_is_its_real_streets_from_one_request_for_its_whole_area(self):
        asked = []

        def fetch(south, west, north, east):
            asked.append((south, west, north, east))
            return [
                {"type": "way", "id": 1, "tags": {"highway": "secondary", "name": "Flagler St", "lanes": "2", "oneway": "yes"},
                 "geometry": [self.at(-700, 10), self.at(700, 10)]},              # runs on past the city: cut to it
                {"type": "way", "id": 2, "tags": {"building": "office", "building:levels": "6"},
                 "geometry": [self.at(20, 40), self.at(50, 40), self.at(50, 70), self.at(20, 70), self.at(20, 40)]},
                {"type": "way", "id": 3, "tags": {"waterway": "canal"}, "geometry": [self.at(-100, -90), self.at(100, -90)]},
                {"type": "node", "id": 4, **self.at(30, 20), "tags": {"amenity": "bench"}},
            ]

        done = []
        out = world_pack.build_cities_pack([self.city], self.tmp / "c.sqlite", StandInTiles(), fetch=fetch,
                                           on_city=lambda city, n: done.append((city["id"], n)))
        self.assertEqual(len(asked), 1)
        south, west, north, east = asked[0]
        self.assertAlmostEqual((north - south) * world_pack.M_PER_DEG_LAT, 3 * world_pack.CELL_M, delta=1.0)
        self.assertEqual((out["real"], out["made_up"], out["cells"]), (["testville"], [], 3))
        self.assertEqual(done, [("testville", 3)])
        cells = self.cells(self.tmp / "c.sqlite")
        self.assertEqual(len(cells), 3)                                             # the road's cells within the city only
        middle = [c for c in cells.values() if c["buildings"]][0]
        self.assertEqual(middle["source"], "world_pack:us_major_cities")
        self.assertEqual((middle["roads"][0]["name"], middle["roads"][0]["lanes"], middle["roads"][0]["oneway"]),
                         ("Flagler St", 2, 1))
        self.assertEqual(middle["waterways"][0]["kind"], "canal")
        self.assertIn("bench", [o["kind"] for o in middle["world_objects"]])
        self.assertEqual(list(self.tmp.glob("*.staging.sqlite")), [])
        self.assertEqual(world_pack.pack_meta(self.tmp / "c.sqlite")["name"], "us_major_cities")

    def test_with_no_map_to_be_had_the_city_is_a_made_up_grid_and_says_so(self):
        def fetch(*box):
            raise OSError("no map server answered")

        with mock.patch("builtins.print"):
            out = world_pack.build_cities_pack([self.city], self.tmp / "c.sqlite", StandInTiles(), fetch=fetch)
        self.assertEqual((out["real"], out["made_up"], out["cells"]), ([], ["testville"], 9))
        cell = next(iter(self.cells(self.tmp / "c.sqlite").values()))
        self.assertTrue(cell["geometry_source"].startswith("us_"))                  # real streets found later win

    def test_a_city_already_done_is_left_alone(self):
        out = world_pack.build_cities_pack([self.city], self.tmp / "c.sqlite", StandInTiles(), done=["testville"],
                                           fetch=lambda *box: self.fail("asked for a city that is done"))
        self.assertEqual(out["cells"], 0)


class ItemShapes(unittest.TestCase):
    def test_the_name_says_what_an_item_is(self):
        for slug, kind in (("park_fountain", "fountain"), ("ev_scooter_rack", "rack"), ("yellow_taxi_cab", "vehicle"),
                           ("hot_dog_cart", "stand"), ("news_kiosk", "booth"), ("street_lamp", "mast"),
                           ("police_motorcycle", "two_wheeler"), ("mystery_thing", "crate")):
            self.assertEqual(world_pack.item_kind(slug), kind)

    def test_a_vehicle_stands_on_four_wheels_and_every_part_is_inside_its_stated_size(self):
        truck = world_pack.item_blueprint({"slug": "pickup_truck", "label": "pickup truck"}, 0)
        self.assertEqual((truck["item_kind"], truck["detail"]), ("vehicle", world_pack.ITEM_DETAIL))
        tyres = [p for p in truck["parts"] if p.get("roll_deg") and p["color"] == world_pack._TYRE]
        self.assertEqual(len(tyres), 4)
        self.assertEqual(len({(p["x"] > 0, p["z"] > 0) for p in tyres}), 4)         # one at each corner
        for p in tyres:
            self.assertAlmostEqual(p["y"], p["w"] / 2.0, delta=0.02)                # on the ground, not in it
        self.assertTrue(4.5 < truck["depth_m"] < 7.0 and 1.7 < truck["width_m"] < 2.8 and 1.4 < truck["height_m"] < 2.6)
        for slug in ("pickup_truck", "park_fountain", "news_kiosk", "street_lamp", "bike_rack", "taco_stand", "city_bus"):
            item = world_pack.item_blueprint({"slug": slug, "label": slug.replace("_", " ")}, 0)
            self.assertGreaterEqual(len(item["parts"]), 5, slug)
            for p in item["parts"]:
                self.assertIn(p["shape"], ("box", "cylinder", "sphere", "cone"), slug)
                self.assertGreaterEqual(p["y"], -0.01, slug)
                self.assertLessEqual(p["y"], item["height_m"] + 0.01, slug)
            # the stated size covers every part (a lamp's arm reaches out to one side: the item need not be centred)
            xs, zs = [p["x"] for p in item["parts"]], [p["z"] for p in item["parts"]]
            self.assertLessEqual(max(xs) - min(xs), item["width_m"] + 0.01, slug)
            self.assertLessEqual(max(zs) - min(zs), item["depth_m"] + 0.01, slug)

    def test_an_item_already_in_the_world_gets_its_new_shape_where_it_stands(self):
        new = world_pack.item_blueprint({"slug": "park_fountain", "label": "park fountain"}, 0)
        old = {**new, "detail": 1, "parts": [{"shape": "box"}], "width_m": 1.0, "x": 77.0, "z": -12.0}
        have = [old, {"id": "prp-bench", "kind": "street_bench"}]
        self.assertEqual(spaice_sync._refresh_item(have, new), 1)
        self.assertEqual((old["detail"], old["parts"], old["width_m"]), (world_pack.ITEM_DETAIL, new["parts"], new["width_m"]))
        self.assertEqual((old["x"], old["z"]), (77.0, -12.0))                       # it is not moved
        self.assertEqual(spaice_sync._refresh_item(have, new), 0)                   # nothing more to do
        self.assertEqual(spaice_sync._refresh_item(have, {**new, "id": "itm-other"}), 0)


class Builders(unittest.TestCase):
    LIMITS = {"total": 32, "local": 16, "claude": 12, "gemini": 10}

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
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
        self.world = {"geo_anchor": {"origin_lat": MIA[0], "origin_lon": MIA[1], "city": "Miami, FL", "sector_id": "us-miami"},
                      "buildings": [], "city_props": []}
        self.pets = {}
        world_sim.ensure_sim_state(self.world, self.pets, [{"name": n} for n in ("Atlas", "Nova", "Koda", "Vega")])

    def waves(self, n, jobs):
        res = None
        for i in range(n):
            res = world_sim.run_parallel_world_build_wave(self.world, self.pets, idle_leads=["Atlas", "Nova", "Koda", "Vega"],
                                                          seed=500 + i, actions_per_wave=jobs)
        return res

    def test_a_wave_is_as_big_as_the_agent_limits_allow(self):
        full = world_sim.builder_capacity(self.LIMITS)
        self.assertEqual((full["total"], full["ceiling"]), (32, 32))                # 38 by kind, 32 at once
        self.assertIn("16 local + 12 Claude + 10 Gemini", full["why"])
        no_gemini = world_sim.builder_capacity(self.LIMITS, {"gemini": False}, busy=3)
        self.assertEqual((no_gemini["gemini"], no_gemini["total"]), (0, 25))        # 28 usable, 3 at real tasks
        self.assertIn("gemini", no_gemini["why"])
        only_local = world_sim.builder_capacity(self.LIMITS, {"gemini": False, "claude": False})
        self.assertEqual(only_local["total"], 16)
        self.assertEqual(world_sim.builder_capacity(self.LIMITS, busy=40)["total"], 2)   # real tasks come first
        self.assertEqual(world_sim.builder_capacity({"total": 500, "local": 200, "claude": 200, "gemini": 200})["total"],
                         world_sim.MAX_WAVE_BUILDERS)
        self.assertEqual(world_sim.builder_capacity()["total"], world_sim.MAX_SIMULTANEOUS_WORLD_BUILDERS)

    def test_the_office_reads_the_limits_without_starting_anything(self):
        class D:
            _probe_cache = (0, {"claude": {"available": True}, "gemini": {"available": False, "why": "not installed"}})
            _local_cache = (0, {"available": True})
            blocked = {}

            def limits(self):
                return dict(Builders.LIMITS)

            def availability(self, fresh=False):
                raise AssertionError("the sign-ins were looked up again")

        cap = office._builder_capacity(D(), busy=2)
        self.assertEqual((cap["local"], cap["claude"], cap["gemini"], cap["total"]), (16, 12, 0, 26))
        D.blocked = {"claude": ("not signed in", 0)}
        self.assertEqual(office._builder_capacity(D(), busy=0)["total"], 16)
        self.assertEqual(office._builder_capacity(None)["total"], world_sim.MAX_SIMULTANEOUS_WORLD_BUILDERS)

    def test_a_full_wave_does_that_many_jobs_and_the_automatic_one_follows_the_capacity(self):
        res = self.waves(1, 32)
        self.assertEqual(res["wave_builders"], 32)
        self.assertGreaterEqual(len(res["actions"]), 32)                            # a line a job, and any mission news
        self.assertEqual(self.waves(1, 500)["wave_builders"], world_sim.MAX_WAVE_BUILDERS)
        self.world["builder_capacity"] = world_sim.builder_capacity(self.LIMITS, {"gemini": False}, busy=3)
        seen = []
        real = world_sim.run_parallel_world_build_wave
        with mock.patch.object(world_sim, "run_parallel_world_build_wave",
                               lambda *a, **k: (seen.append(k["actions_per_wave"]), real(*a, **k))[1]):
            world_sim.autonomous_city_build_step(self.world, self.pets, ["Atlas"], 9)
        self.assertEqual(seen, [25])
        self.assertEqual(self.world["world_build_stats"]["capacity"]["total"], 25)
        names = {b["name"] for b in self.world["builder_squad"]}
        self.assertTrue({"Axle", "Piston", "Velvet", "Loom"} <= names)

    def test_cars_are_stood_at_the_kerb_on_the_right_clear_of_each_other(self):
        self.waves(10, 32)
        cars = self.world["placed_vehicles"]
        self.assertGreaterEqual(len(cars), 10)
        self.assertLessEqual(len(cars), world_sim.PLACED_VEHICLES_MAX)
        self.assertEqual(self.world["world_build_stats"]["vehicles_placed"], len(cars))
        for i, c in enumerate(cars):
            self.assertNotEqual(c["class_id"], "police_cruiser")
            for o in cars[i + 1:]:
                self.assertGreaterEqual(math.hypot(c["x"] - o["x"], c["z"] - o["z"]), 6.5)
            chunk = earth_stream.stream_chunk(self.world, ix=round(c["x"] / 320.0), iz=round(c["z"] / 320.0), live_osm=False)
            self.assertIn(c["id"], [p["id"] for p in chunk["parked_cars"]])         # the viewer gets it with its chunk
            # a step to its left by its offset from the middle of the road lands on a road's line
            ux, uz = math.sin(math.radians(c["yaw_deg"])), math.cos(math.radians(c["yaw_deg"]))
            on_line = False
            for rd in chunk["roads"]:
                off = max(1.6, float(rd.get("width_m") or 7.8) * 0.5 - 1.15)
                px, pz = c["x"] + uz * off, c["z"] - ux * off
                for (ax, az), (bx, bz) in zip(rd["points"], rd["points"][1:]):
                    ax, az, bx, bz = float(ax), float(az), float(bx), float(bz)
                    seg = math.hypot(bx - ax, bz - az) or 1.0
                    t = max(0.0, min(1.0, ((px - ax) * (bx - ax) + (pz - az) * (bz - az)) / seg ** 2))
                    along = abs((bx - ax) * ux + (bz - az) * uz) / seg
                    if math.hypot(px - (ax + (bx - ax) * t), pz - (az + (bz - az) * t)) < 0.1 and along > 0.99 and 10 <= t * seg <= seg - 10:
                        on_line = True
            self.assertTrue(on_line, c)

    def from_a_road(self, x, z):
        """-> (how far the point is from the middle of the nearest road, that road's width)."""
        chunk = earth_stream.stream_chunk(self.world, ix=round(x / 320.0), iz=round(z / 320.0), live_osm=False)
        best = (1e9, 0.0)
        for rd in chunk["roads"]:
            for (ax, az), (bx, bz) in zip(rd["points"], rd["points"][1:]):
                ax, az, bx, bz = float(ax), float(az), float(bx), float(bz)
                seg2 = (bx - ax) ** 2 + (bz - az) ** 2 or 1.0
                t = max(0.0, min(1.0, ((x - ax) * (bx - ax) + (z - az) * (bz - az)) / seg2))
                d = math.hypot(x - (ax + (bx - ax) * t), z - (az + (bz - az) * t))
                if d < best[0]:
                    best = (d, float(rd.get("width_m") or 7.8))
        return best, chunk

    def test_items_from_a_pack_are_stood_at_the_kerb_or_on_the_pavement_not_where_they_fell(self):
        names = ["yellow taxi cab", "city bus", "bmx bike", "park fountain", "news kiosk", "billboard sign", "park bench"]
        items = world_pack.item_pack_doc({"job_id": "j", "items": [{"slug": n.replace(" ", "_"), "label": n} for n in names]})["item_pack"]
        arrived = {it["id"]: (it["x"], it["z"]) for it in items}
        self.world["city_props"] += items
        res = self.waves(2, 8)                                                  # six items a wave
        self.assertTrue([a for a in res["actions"] if "from the item pack now stands" in a])
        for it in items:
            self.assertIs(it.get("stood"), True, it["label"])
            self.assertNotEqual((it["x"], it["z"]), arrived[it["id"]])
            (dist, width), chunk = self.from_a_road(it["x"], it["z"])
            if it["item_kind"] in ("vehicle", "two_wheeler"):
                self.assertLess(dist + it["width_m"] / 2.0, width / 2.0 + 0.01, it["label"])     # on the road, by its kerb
                self.assertGreater(dist, 0.8, it["label"])                                        # not down its middle
            else:
                size = max(it["width_m"], it["depth_m"])
                self.assertGreaterEqual(dist - size * 0.35, width / 2.0, it["label"])             # clear of every carriageway
                for b in chunk["buildings"]:
                    self.assertFalse(abs(it["x"] - b["cx"]) <= b["span_x"] / 2.0 and abs(it["z"] - b["cz"]) <= b["span_z"] / 2.0,
                                     it["label"])
        for i, a in enumerate(items):
            for b in items[i + 1:]:
                self.assertGreater(math.hypot(a["x"] - b["x"], a["z"] - b["z"]), 2.5)
        where = {it["id"]: (it["x"], it["z"]) for it in items}
        self.waves(1, 8)
        self.assertEqual(where, {it["id"]: (it["x"], it["z"]) for it in items})  # once stood, an item stays

    def test_the_item_pack_is_a_street_full_of_things_by_default(self):
        specs = spaice_sync._parse_item_specs("")
        kinds = [world_pack.item_kind(sp["slug"]) for sp in specs]
        self.assertGreaterEqual(len(specs), 30)
        self.assertGreaterEqual(kinds.count("vehicle"), 10)
        self.assertGreaterEqual(len(set(kinds)), 10)
        self.assertEqual([sp["slug"] for sp in specs[:2]], ["solar_drone_dock", "roadside_taco_stand"])   # the old ones keep their ids
        self.assertEqual(len({sp["slug"] for sp in specs}), len(specs))

    def test_a_chunk_kept_in_memory_still_shows_the_next_car(self):
        first = earth_stream.stream_chunk(self.world, ix=0, iz=0, live_osm=False)
        self.world.setdefault("placed_vehicles", []).append(
            {"id": "veh-test", "class_id": "electric_sedan", "label": "Sedan", "color": "#fff", "x": 12.0, "z": -30.0, "yaw_deg": 90.0})
        again = earth_stream.stream_chunk(self.world, ix=0, iz=0, live_osm=False)
        self.assertEqual(len(again["parked_cars"]), len(first["parked_cars"]) + 1)
        self.assertNotIn("veh-test", [p["id"] for p in earth_stream.stream_chunk(self.world, ix=1, iz=0, live_osm=False)["parked_cars"]])
        self.assertNotIn("veh-test", [p["id"] for p in first["parked_cars"]])       # what was handed out is not altered

    def test_buildings_are_fitted_out_piece_by_piece_and_an_owners_room_is_left_alone(self):
        self.world["buildings"] += [
            {"id": "bld-lab", "kind": "data_center", "label": "Test Lab", "x": 60.0, "z": 60.0, "w": 14.0, "h": 7.0, "d": 12.0},
            {"id": "bld-home", "kind": "villa", "zone": "residential", "label": "Test House", "x": 120.0, "z": 60.0, "w": 12.0, "d": 10.0},
            {"id": "bld-mine", "kind": "villa", "label": "Owner's House", "owner": "Atlas", "x": 180.0, "z": 60.0, "w": 12.0, "d": 10.0},
            {"id": "bld-used", "kind": "coffee_roastery", "label": "Lived-In Cafe", "x": 240.0, "z": 60.0, "w": 12.0, "d": 10.0},
        ]
        self.world.setdefault("interiors", {})["bld-used"] = [{"id": "dec-1", "kind": "sectional_sofa", "by": "Owner"}]
        pieces = []
        while True:
            piece = interiors.fit_out_step(self.world, "Velvet", seed=len(pieces))
            if not piece:
                break
            pieces.append(piece)
        rooms = self.world["interiors"]
        self.assertEqual(len(pieces), 2 * world_sim.FIT_OUT_PIECES)
        self.assertEqual({p["space_id"] for p in pieces[:world_sim.FIT_OUT_PIECES]}, {pieces[0]["space_id"]})   # one room at a time
        self.assertEqual((len(rooms["bld-lab"]), len(rooms["bld-home"])), (world_sim.FIT_OUT_PIECES,) * 2)
        self.assertNotIn("bld-mine", rooms)
        self.assertEqual(len(rooms["bld-used"]), 1)                                 # somebody furnished it: by vote only
        self.assertIn("server_rack_blade", [it["kind"] for it in rooms["bld-lab"]])
        self.assertIn("king_platform_bed", [it["kind"] for it in rooms["bld-home"]])
        for bid, (x, z, w, d) in (("bld-lab", (60.0, 60.0, 14.0, 12.0)), ("bld-home", (120.0, 60.0, 12.0, 10.0))):
            for it in rooms[bid]:
                self.assertTrue(abs(it["x"] - x) <= w / 2.0 and abs(it["z"] - z) <= d / 2.0)      # inside its walls
                self.assertEqual((it["by"], it["fit_out"]), ("Velvet", True))
        for plan in interiors.FIT_OUT_PLANS.values():
            self.assertEqual(len(plan), world_sim.FIT_OUT_PIECES)
            for kind, across, deep, _turned in plan:
                self.assertIn(kind, interiors.INTERIOR_CATALOG)
                self.assertTrue(-1 <= across <= 1 and -1 <= deep <= 1)

    def test_the_cars_at_the_kerb_are_still_there_after_a_restart(self):
        file = Path(self.td.name) / "office_lounge.json"
        world = office._default_world()
        world["placed_vehicles"] = [{"id": f"veh-{i}", "class_id": "electric_sedan", "x": float(i), "z": 0.0}
                                    for i in range(world_sim.PLACED_VEHICLES_MAX + 5)]
        file.write_text(json.dumps({"enabled": True, "world": world}), encoding="utf-8")
        before = dict(office._lounge)

        def put_back():
            office._lounge.clear()
            office._lounge.update(before)
            office._lounge_loaded = True
        self.addCleanup(put_back)
        with mock.patch.object(office, "_lounge_path", lambda: file):
            office._lounge["world"] = office._default_world()
            office._lounge_loaded = False
            office._load_lounge()
        kept = office._lounge["world"]["placed_vehicles"]
        self.assertEqual(len(kept), world_sim.PLACED_VEHICLES_MAX)
        self.assertEqual(kept[-1]["id"], f"veh-{world_sim.PLACED_VEHICLES_MAX + 4}")


ONE_WAY_RUNNER = r"""
const fs = require('fs');
const src = fs.readFileSync(process.argv[2], 'utf8');
// the rules of the roads, the traffic, the people on foot and the town are files of their own, loaded before the viewer
['world-roads.js', 'world-traffic.js', 'world-people.js', 'world-town.js', 'world-ground.js'].forEach((f) => require(require('path').join(require('path').dirname(process.argv[2]), f)));
const a = src.indexOf('  // ---- The rules of the town');
const b = src.indexOf('  // ---- Land and street objects read from the map');
if (a < 0 || b < a) throw new Error('the traffic functions were not found in world.js');
const api = new Function(src.slice(a, b) + `; return { trafficLaneOf, trafficAddLane, trafficExits, trafficPose, trafficStep,
  planChunkTraffic };`)();
const chunk = { chunk_key: 't', source: 'world_pack:t' };
const road = (id, more, points) => api.trafficLaneOf(chunk, { id, highway: 'secondary', width_m: 11.4, points, ...more });
const east = road('east', { oneway: 1, lanes: 3, maxspeed_mps: 20.1 }, [[0, 0], [400, 0]]);
const west = road('west', { oneway: -1, lanes: 2 }, [[0, 40], [400, 40]]);
const both = road('both', { lanes: 4, width_m: 14.8 }, [[0, 80], [400, 80]]);
const plain = road('plain', {}, [[0, 120], [400, 120]]);
const side = api.trafficLaneOf(chunk, { id: 'side', highway: 'residential', width_m: 8, points: [[200, -90], [200, -1.5]] });
const net = { lanes: [], cells: null };
[east, west, both, plain, side].forEach((l) => api.trafficAddLane(net, l));
const offsets = (lane, dir) => Array.from({ length: lane.lanesEachWay }, (_, laneIdx) => {
  const p = api.trafficPose({ lane, d: 100, dir, laneIdx, ox: 0, oz: 0 });
  return Math.round(((p.x - 100) * -p.hz + (p.z - lane.pts[0][1]) * p.hx) * 100) / 100;      // + is the car's right
});
const out = {
  east: { oneway: east.oneway, lanes: east.lanesEachWay, laneW: east.laneW, speed: east.speed, offsets: offsets(east, 1) },
  west: { oneway: west.oneway, lanes: west.lanesEachWay, offsets: offsets(west, -1) },
  both: { oneway: both.oneway, lanes: both.lanesEachWay, laneW: both.laneW, offsets: offsets(both, 1) },
  plain: { oneway: plain.oneway, lanes: plain.lanesEachWay, speed: plain.speed },
  dirs: {
    east: [...new Set(api.planChunkTraffic([east], 99).map((c) => c.dir))],
    west: [...new Set(api.planChunkTraffic([west], 99).map((c) => c.dir))],
    plain: [...new Set(api.planChunkTraffic([plain], 99).map((c) => c.dir))].sort(),
  },
  fromSide: api.trafficExits(net, side, side.pts.length - 1).map((w) => w.lane.id + (w.dir > 0 ? '+' : '-')).sort(),
};
// a car at the end of a one-way street that leads nowhere: it drives out of the town there. It does not come back the
// wrong way, and it is not put back at the street's own start, which is often in the middle of a junction
const car = { id: 'x', lane: east, d: east.total - 0.5, dir: 1, laneIdx: 0, speed: 5, pace: 1, ox: 0, oz: 0 };
api.trafficStep(net, car, 1.0, () => 0.3);
out.atTheEnd = { lane: car.lane.id, dir: car.dir, d: car.d, cameIn: car.cameIn || 0, turnsBack: car.turnsBack || 0, off: !!car.off };
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "needs Node to run the viewer's own code")
class OneWayStreets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as td:
            runner = Path(td) / "run.js"
            runner.write_text(ONE_WAY_RUNNER, encoding="utf-8")
            done = subprocess.run([NODE, str(runner), str(ROOT / "web" / "world.js")], capture_output=True, text=True,
                                  encoding="utf-8", timeout=120)
        if done.returncode != 0:
            raise AssertionError(done.stderr[-2000:])
        cls.out = json.loads(done.stdout)

    def test_every_lane_of_a_one_way_street_goes_its_way(self):
        east, west = self.out["east"], self.out["west"]
        self.assertEqual((east["oneway"], east["lanes"]), (1, 3))
        self.assertAlmostEqual(east["laneW"], 3.8, places=2)
        self.assertEqual(east["offsets"], [-3.8, 0.0, 3.8])                         # across the whole road, not its right half
        self.assertEqual((west["oneway"], west["lanes"]), (-1, 2))
        self.assertEqual(west["offsets"], [-2.85, 2.85])
        self.assertEqual(self.out["dirs"], {"east": [1], "west": [-1], "plain": [-1, 1]})

    def test_a_two_way_road_keeps_each_way_to_its_right_half(self):
        both = self.out["both"]
        self.assertEqual((both["oneway"], both["lanes"]), (0, 2))                   # four lanes: two each way
        self.assertAlmostEqual(both["laneW"], 3.7, places=2)
        self.assertEqual(both["offsets"], [1.85, 5.55])
        self.assertEqual((self.out["plain"]["oneway"], self.out["plain"]["lanes"]), (0, 1))

    def test_the_speed_limit_of_the_map_is_kept_to(self):
        self.assertTrue(20.1 * 0.9 <= self.out["east"]["speed"] <= 20.1 * 1.02)
        self.assertLess(self.out["plain"]["speed"], 20.1 * 0.9)                     # no limit mapped: the road's usual pace

    def test_nobody_turns_into_a_one_way_street_the_wrong_way_or_turns_round_in_one(self):
        self.assertEqual(self.out["fromSide"], ["t_east+"])
        self.assertEqual(self.out["atTheEnd"], {"lane": "t_east", "dir": 1, "d": 400, "cameIn": 0, "turnsBack": 0, "off": True})


if __name__ == "__main__":
    unittest.main()

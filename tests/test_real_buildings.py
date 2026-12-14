"""The buildings of a place are the real ones.

A place that is asked for by name (Huntsville, Alabama) was drawn as a made-up street grid whenever the one map
server was out of reach, and stayed made-up. And where real buildings did come, an office with no height on the
map was given a tower's height at random, a big building drawn on the map as a relation was missing, a building
whose box touched a street was left out, and a many-cornered one kept only its first forty corners.

- the map servers: several, the next asked when one fails, a few asks at a time (`_ask_map_servers`)
- a real building: its height from the map or a plain guess that is never a tower, its whole outline, its
  courtyards, drawn once, kept unless a street really runs through it (`_fetch_osm_3d_chunk`)
- a stand-in is marked, and does not stand in the way of the real chunk (`stream_chunk`, `stream_chunk_batch`)
- what the view says and when it asks again (`web/world.js`, run in Node)
"""
import io
import json
import math
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _audit_isolation  # noqa: E402,F401

from cbm import earth_stream, megaworld_storage, world_pack, world_sim  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")
HSV = (34.7298, -86.5859)                                       # the middle of Huntsville, Alabama
A, B, C = "https://a.example/api", "https://b.example/api", "https://c.example/api"
REAL_GAP_S = earth_stream.MAP_ASK_GAP_S                         # the pause between asks, as the manager runs


def fresh_map_state(case, servers=(A, B, C)):
    """No server resting, none known good, no chunk asked for: as when the manager starts."""
    for name, value in (("MAP_SERVERS", tuple(servers)), ("_map_server_rest", {}), ("_map_server_good", ""),
                        ("_stand_in_asked", {}), ("_chunk_fetch_locks", {}), ("_live_osm_down_until", 0.0),
                        ("_area_kept", {}), ("_area_locks", {}), ("_map_last_ask", 0.0), ("MAP_ASK_GAP_S", 0.0),
                        ("_map_slots", threading.BoundedSemaphore(earth_stream.MAP_ASKS_AT_ONCE)),
                        ("_map_status", {"asked": 0, "answered": 0, "failed": 0, "last_error": "", "last_server": "",
                                         "last_answer": 0.0})):
        patcher = mock.patch.object(earth_stream, name, value)
        patcher.start()
        case.addCleanup(patcher.stop)


def answer(elements, remark=None):
    body = {"elements": elements}
    if remark:
        body["remark"] = remark
    return io.BytesIO(json.dumps(body).encode("utf-8"))


class MapServers(unittest.TestCase):
    def setUp(self):
        fresh_map_state(self)
        self.asked = []

    def opener(self, by_server):
        def fake_open(req, timeout=None):
            self.asked.append(req.full_url)
            got = by_server[req.full_url]
            if isinstance(got, Exception):
                raise got
            return got() if callable(got) else got
        return mock.patch.object(earth_stream.urllib.request, "urlopen", fake_open)

    def test_the_next_server_is_asked_when_one_cannot_be_reached(self):
        with self.opener({A: urllib.error.URLError("timed out"), B: lambda: answer([{"type": "node", "id": 1}])}):
            got = earth_stream._ask_map_servers("q")
            self.assertEqual(len(got["elements"]), 1)
            self.assertEqual(self.asked, [A, B])
            earth_stream._ask_map_servers("q")
        # the one that failed rests, and the one that answered is asked first
        self.assertEqual(self.asked, [A, B, B])
        status = earth_stream.map_status()
        self.assertEqual((status["answered"], status["failed"], status["resting"]), (2, 1, 1))
        self.assertIn("a.example", status["last_error"])

    def test_a_page_that_is_not_a_map_answer_is_a_failure(self):
        # two of the public servers answered "200 OK" with a page of error text on the day this was written
        page = lambda: io.BytesIO(b"<?xml version='1.0'?><html><body>runtime error: open64: No such file</body></html>")  # noqa: E731
        with self.opener({A: page, B: lambda: answer([], remark="runtime error: Query timed out in \"query\""),
                          C: lambda: answer([])}):
            got = earth_stream._ask_map_servers("q")
        self.assertEqual(got, {"elements": []})
        self.assertEqual(self.asked, [A, B, C])                 # half an answer is not kept as the place either

    def test_no_server_answers(self):
        down = urllib.error.URLError("no route")
        with self.opener({A: down, B: down, C: down}):
            with self.assertRaises(earth_stream.MapServersDown):
                earth_stream._ask_map_servers("q")
            self.assertFalse(earth_stream.map_servers_ready())
            with self.assertRaises(earth_stream.MapServersDown):
                earth_stream._ask_map_servers("q")
        self.assertEqual(self.asked, [A, B, C])                 # the second ask cost no waiting: none was asked
        # ... and they are asked again once they have rested
        self.assertTrue(earth_stream.map_servers_ready(time.time() + earth_stream.MAP_SERVER_REST_S + 1))

    def test_a_server_that_says_too_many_requests_rests_a_shorter_while(self):
        busy = urllib.error.HTTPError(A, 429, "Too Many Requests", {}, None)
        self.addCleanup(busy.close)
        with self.opener({A: busy, B: lambda: answer([])}):
            earth_stream._ask_map_servers("q")
        rest_a = earth_stream._map_server_rest[A] - time.time()
        self.assertLess(rest_a, earth_stream.MAP_SERVER_BUSY_REST_S + 1)
        self.assertLess(earth_stream.MAP_SERVER_BUSY_REST_S, earth_stream.MAP_SERVER_REST_S)

    def test_a_server_that_says_how_long_to_stay_away_is_left_alone_that_long(self):
        busy = urllib.error.HTTPError(A, 429, "Too Many Requests", {"Retry-After": "240"}, None)
        self.addCleanup(busy.close)
        with self.opener({A: busy, B: lambda: answer([])}):
            earth_stream._ask_map_servers("q")
        self.assertAlmostEqual(earth_stream._map_server_rest[A] - time.time(), 240.0, delta=2.0)

    def test_there_is_a_pause_between_one_ask_and_the_next(self):
        times = []

        def stamp():
            times.append(time.time())
            return answer([])

        with self.opener({A: stamp}), mock.patch.object(earth_stream, "MAP_ASK_GAP_S", 0.2):
            for _ in range(3):
                earth_stream._ask_map_servers("q")
        self.assertGreaterEqual(times[1] - times[0], 0.19)
        self.assertGreaterEqual(times[2] - times[1], 0.19)
        self.assertGreater(REAL_GAP_S, 0.0)                             # (the tests switch the real pause off)

    def test_only_a_few_asks_are_out_at_once(self):
        state = {"now": 0, "most": 0}
        lock = threading.Lock()

        def slow():
            with lock:
                state["now"] += 1
                state["most"] = max(state["most"], state["now"])
            time.sleep(0.05)
            with lock:
                state["now"] -= 1
            return answer([])

        with self.opener({A: slow}):
            threads = [threading.Thread(target=earth_stream._ask_map_servers, args=("q",)) for _ in range(8)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual(len(self.asked), 8)
        self.assertEqual(state["most"], earth_stream.MAP_ASKS_AT_ONCE)

    def test_an_ask_that_never_gets_its_turn_blames_no_server(self):
        with mock.patch.object(earth_stream, "MAP_ASK_WAIT_S", 0.05):
            for _ in range(earth_stream.MAP_ASKS_AT_ONCE):
                earth_stream._map_slots.acquire()
            try:
                with self.assertRaises(earth_stream.MapBusy):
                    earth_stream._ask_map_servers("q")
            finally:
                for _ in range(earth_stream.MAP_ASKS_AT_ONCE):
                    earth_stream._map_slots.release()
        self.assertTrue(earth_stream.map_servers_ready())

    def test_what_is_asked(self):
        q = earth_stream._map_query(34.72, -86.59, 34.73, -86.58)
        self.assertIn('way["building"](34.72,-86.59,34.73,-86.58)', q)
        self.assertIn('relation["building"]["type"="multipolygon"]', q)      # a big building, one with a courtyard
        # each kind has its own most: a block full of trees still gets all of its buildings
        self.assertEqual(q.count(";out "), 4)
        self.assertIn(f'out geom {earth_stream.MAP_MOST["buildings"]};', q)
        self.assertIn(f'out geom {earth_stream.MAP_MOST["buildings"] * 9};', earth_stream._map_query(1, 2, 3, 4, scale=9))
        self.assertGreater(earth_stream.MAP_MOST["buildings"], earth_stream.CHUNK_LIMITS["buildings"])
        for url in earth_stream.MAP_SERVERS:
            self.assertTrue(url.startswith("https://"))


class Heights(unittest.TestCase):
    def test_the_height_the_map_gives(self):
        h = earth_stream.building_height
        self.assertEqual(h({"building": "yes", "height": "42"}), (42.0, "height"))
        self.assertEqual(h({"building": "yes", "height": "12.5 m"}), (12.5, "height"))
        self.assertEqual(h({"building": "yes", "height": "100 ft"}), (30.5, "height"))
        self.assertEqual(h({"building": "yes", "height": "40'"}), (12.2, "height"))
        self.assertEqual(h({"building": "office", "building:levels": "12"}), (42.0, "levels"))
        self.assertEqual(h({"building": "house", "building:levels": "2", "roof:levels": "1"}), (9.8, "levels"))
        self.assertEqual(h({"building": "yes", "height": "tall", "building:levels": "3"}), (10.5, "levels"))

    def test_a_guess_is_never_a_tower(self):
        # an office with no height on the map used to get 18 to 56 metres by the number of its way
        for kind in ("office", "commercial", "hotel", "apartments", "residential", "retail", "yes", "church",
                     "school", "warehouse", "house", "garage", "roof", "parking", "industrial"):
            for el_id in range(0, 40, 3):
                for area in (None, 60.0, 500.0, 6000.0):
                    metres, source = earth_stream.building_height({"building": kind}, el_id, area)
                    self.assertEqual(source, "guess")
                    self.assertLessEqual(metres, 14.0, (kind, el_id, area))
                    self.assertGreaterEqual(metres, 3.4)
        self.assertEqual(earth_stream.building_height({"building": "garage"}, 1, 30.0)[0], 3.4)
        self.assertLess(earth_stream.building_height({"building": "office"}, 1, 200.0)[0],
                        earth_stream.building_height({"building": "office"}, 1, 2000.0)[0])
        # the old name still gives the number alone (the pack builder and older callers)
        self.assertEqual(earth_stream._parse_osm_height({"building": "yes", "height": "20"}, 5), 20.0)

    def test_what_kind_a_plain_building_is(self):
        kind = earth_stream.building_kind
        self.assertEqual(kind({"building": "yes", "tourism": "hotel"}), "hotel")
        self.assertEqual(kind({"building": "yes", "amenity": "courthouse"}), "public")
        self.assertEqual(kind({"building": "yes", "amenity": "place_of_worship"}), "church")
        self.assertEqual(kind({"building": "yes", "amenity": "parking"}), "parking")
        self.assertEqual(kind({"building": "yes", "shop": "hardware"}), "retail")
        self.assertEqual(kind({"building": "retail", "tourism": "hotel"}), "retail")      # what the map says, first
        self.assertEqual(kind({"building": "yes"}), "yes")

    def test_a_low_hall_is_not_a_house_and_a_low_office_is_not_glass(self):
        _w, _r, roof, is_house = earth_stream._facade_and_roof({"building": "yes"}, 9.0, 3, 2400.0)
        self.assertEqual((roof, is_house), ("flat", False))
        self.assertTrue(earth_stream._facade_and_roof({"building": "yes"}, 6.2, 3, 140.0)[3])
        self.assertTrue(earth_stream._facade_and_roof({"building": "yes"}, 6.2, 3)[3])         # as before, size unknown
        self.assertNotEqual(earth_stream._facade_and_roof({"building": "office"}, 10.5, 3, 900.0)[0], "#7dd3fc")
        self.assertEqual(earth_stream._facade_and_roof({"building": "office"}, 42.0, 3, 900.0)[0], "#7dd3fc")


def at(x, z, origin=HSV):
    lat, lon = world_sim.xz_to_latlon(x, z, *origin)
    return {"lat": lat, "lon": lon}


def way(el_id, tags, *xz, close=True):
    pts = [at(x, z) for x, z in xz]
    return {"type": "way", "id": el_id, "tags": tags, "geometry": pts + ([pts[0]] if close else [])}


def chunk_box(ix=0, iz=0, origin=HSV):
    half = earth_stream.CHUNK_SIZE_M * 0.5
    cx, cz = ix * earth_stream.CHUNK_SIZE_M, iz * earth_stream.CHUNK_SIZE_M
    lat_n, lon_w = world_sim.xz_to_latlon(cx - half, cz - half, *origin)
    lat_s, lon_e = world_sim.xz_to_latlon(cx + half, cz + half, *origin)
    return min(lat_s, lat_n), min(lon_w, lon_e), max(lat_s, lat_n), max(lon_w, lon_e)


def fetched(elements, ix=0, iz=0):
    with mock.patch.object(earth_stream, "_ask_map_servers", lambda q: {"elements": elements}), \
            mock.patch.object(earth_stream, "_area_kept", {}):
        return earth_stream._fetch_osm_3d_chunk(*chunk_box(ix, iz), *HSV)


def square(x, z, side):
    return [(x, z), (x + side, z), (x + side, z + side), (x, z + side)]


class OneAskForTheBlocksRoundTheView(unittest.TestCase):
    """Nine chunks asked one by one were nine asks at once, and a public server turns that away."""

    def setUp(self):
        fresh_map_state(self)
        self.queries = []
        self.elements = [
            way(1, {"building": "yes", "name": "middle"}, *square(-10, -10, 20)),
            way(2, {"building": "yes", "name": "east"}, *square(300, -10, 20)),
            way(3, {"highway": "residential", "name": "Long Street"}, (-400, 100), (400, 100), close=False),
            {"type": "node", "id": 4, **at(-330, 5), "tags": {"amenity": "bench"}},
        ]

        def ask(query):
            self.queries.append(query)
            return {"elements": self.elements}
        patcher = mock.patch.object(earth_stream, "_ask_map_servers", ask)
        patcher.start()
        self.addCleanup(patcher.stop)

    def chunk(self, ix, iz):
        return earth_stream._fetch_osm_3d_chunk(*chunk_box(ix, iz), *HSV)

    def test_the_nine_blocks_are_one_ask_and_each_gets_what_is_its_own(self):
        got = {(ix, iz): self.chunk(ix, iz) for ix in (-1, 0, 1) for iz in (-1, 0, 1)}
        self.assertEqual(len(self.queries), 1)
        south, west, north, east = chunk_box(0, 0)
        lat_s, lon_w = (float(v) for v in self.queries[0].split('way["building"](')[1].split(")")[0].split(",")[:2])
        self.assertLess(lat_s, south - 0.002)                           # the box asked for is the whole square
        self.assertLess(lon_w, west - 0.002)
        self.assertIn(f'out geom {earth_stream.MAP_MOST["buildings"] * 9};', self.queries[0])
        names = {k: [b["name"] for b in v["buildings"]] for k, v in got.items()}
        self.assertEqual((names[(0, 0)], names[(1, 0)], names[(-1, 0)]), (["middle"], ["east"], []))
        self.assertEqual(sum(len(v["buildings"]) for v in got.values()), 2)
        # the street runs through the three of the middle row, and is in each of them
        self.assertEqual(sorted(k for k, v in got.items() if v["roads"]), [(-1, 0), (0, 0), (1, 0)])
        self.assertEqual([k for k, v in got.items() if any(o["id"] == "nd-4" for o in v["world_objects"])], [(-1, 0)])

    def test_the_next_square_is_another_ask_and_a_kept_one_grows_old(self):
        self.chunk(0, 0)
        self.chunk(1, 1)
        self.assertEqual(len(self.queries), 1)
        self.chunk(2, 0)                                                # chunks 2 to 4 are the square to the east
        self.chunk(4, 1)
        self.assertEqual(len(self.queries), 2)
        with mock.patch.object(earth_stream, "MAP_AREA_KEPT_S", -1.0):
            self.chunk(0, 0)
        self.assertEqual(len(self.queries), 3)
        self.assertLessEqual(len(earth_stream._area_kept), earth_stream.MAP_AREAS_KEPT)

    def test_a_box_that_is_no_chunk_of_the_grid_is_asked_for_alone(self):
        earth_stream._fetch_osm_3d_chunk(HSV[0] - 0.002, HSV[1] - 0.002, HSV[0] + 0.002, HSV[1] + 0.002, *HSV)
        self.assertEqual(len(self.queries), 1)
        self.assertIn(f"({HSV[0] - 0.002},{HSV[1] - 0.002},", self.queries[0])
        self.assertEqual(earth_stream._area_kept, {})

    def test_an_ask_that_fails_is_not_kept_as_the_place(self):
        with mock.patch.object(earth_stream, "_ask_map_servers", side_effect=earth_stream.MapServersDown("no route")):
            with self.assertRaises(earth_stream.MapServersDown):
                self.chunk(0, 0)
        self.assertEqual([b["name"] for b in self.chunk(0, 0)["buildings"]], ["middle"])


class RealBuildings(unittest.TestCase):
    def test_a_building_is_what_the_map_says(self):
        got = fetched([way(11, {"building": "yes", "name": "Madison County Courthouse", "amenity": "courthouse",
                                "building:levels": "11"}, *square(20, 20, 50)),
                       way(12, {"building": "office", "addr:housenumber": "101", "addr:street": "Church Street"},
                           *square(-90, 20, 40))])
        court, office = sorted(got["buildings"], key=lambda b: b["id"])
        self.assertEqual((got["source"], got["v"]), ("openstreetmap_3d_live", earth_stream.REAL_CHUNK_V))
        self.assertEqual((court["name"], court["height_m"], court["height_from"]), ("Madison County Courthouse", 38.5, "levels"))
        self.assertAlmostEqual(court["area_m2"], 2500.0, delta=5.0)
        self.assertAlmostEqual(court["cx"], 45.0, delta=0.1)
        self.assertAlmostEqual(court["cz"], 45.0, delta=0.1)
        self.assertEqual((office["name"], office["height_from"]), ("101 Church Street", "guess"))
        self.assertLessEqual(office["height_m"], 14.0)
        self.assertIn("arch", office)

    def test_a_many_cornered_building_keeps_its_whole_shape(self):
        # a round arena of 300 corners: the first forty of them were one eighth of the circle
        ring = [(60 * math.cos(i * math.tau / 300), 60 * math.sin(i * math.tau / 300)) for i in range(300)]
        (arena,) = fetched([way(21, {"building": "stadium"}, *ring)])["buildings"]
        self.assertLessEqual(len(arena["footprint"]), earth_stream.FOOTPRINT_POINTS)
        self.assertAlmostEqual(arena["span_x"], 120.0, delta=1.0)
        self.assertAlmostEqual(arena["span_z"], 120.0, delta=1.0)
        self.assertAlmostEqual(arena["area_m2"], math.pi * 3600, delta=math.pi * 3600 * 0.02)
        xs = [p[0] for p in arena["footprint"]]
        self.assertLess(min(xs), -59.0)
        self.assertGreater(max(xs), 59.0)

    def test_a_building_drawn_as_a_relation_is_read_with_its_courtyard(self):
        outer_a = [at(0, 0), at(80, 0), at(80, 60)]
        outer_b = [at(0, 0), at(0, 60), at(80, 60)]                         # runs the other way: joined all the same
        inner = [at(30, 20), at(50, 20), at(50, 40), at(30, 40), at(30, 20)]
        rel = {"type": "relation", "id": 31, "tags": {"type": "multipolygon", "building": "university", "name": "Hall"},
               "members": [{"type": "way", "ref": 1, "role": "outer", "geometry": outer_a},
                           {"type": "way", "ref": 2, "role": "outer", "geometry": outer_b},
                           {"type": "way", "ref": 3, "role": "inner", "geometry": inner},
                           {"type": "node", "ref": 4, "role": "label", "lat": HSV[0], "lon": HSV[1]}]}
        (hall,) = fetched([rel])["buildings"]
        self.assertEqual((hall["id"], hall["name"]), ("osm-r31", "Hall"))
        self.assertAlmostEqual(hall["area_m2"], 80 * 60 - 20 * 20, delta=10.0)
        self.assertEqual(len(hall["holes"]), 1)
        self.assertEqual(len(hall["holes"][0]), 4)
        self.assertEqual(len(hall["footprint"]), 4)
        # pieces that do not close make no building, and a relation that is not one is left alone
        broken = dict(rel, id=32, members=rel["members"][:1])
        park = dict(rel, id=33, tags={"type": "multipolygon", "leisure": "park"})
        self.assertEqual(fetched([broken, park])["buildings"], [])

    def test_a_building_across_two_chunks_is_drawn_once(self):
        # both chunks get it in their answer: it lies across the line between them
        elements = [way(41, {"building": "retail"}, (130, 10), (200, 10), (200, 60), (130, 60))]
        here = [b["id"] for b in fetched(elements, 0, 0)["buildings"]]
        east = [b["id"] for b in fetched(elements, 1, 0)["buildings"]]
        self.assertEqual(sorted(here + east), ["osm-41"])
        self.assertEqual(east, ["osm-41"])                                  # its middle (x 165) is in the east one

    def test_a_real_building_stays_unless_a_street_runs_through_it(self):
        street = way(50, {"highway": "residential", "name": "Clinton Avenue"}, (-150, 0), (150, 0), close=False)
        drive = way(51, {"highway": "service"}, (-100, -100), (-100, -40), close=False)
        tunnel = way(52, {"highway": "primary", "tunnel": "yes"}, (100, 60), (100, 150), close=False)
        elements = [
            street, drive, tunnel,
            way(53, {"building": "yes", "name": "L"}, (10, -40), (30, -40), (30, 30), (80, 30), (80, 50), (10, 50)),
            way(54, {"building": "yes", "name": "close"}, *square(-60, 5.5, 20)),         # right beside the street
            way(55, {"building": "parking", "name": "garage"}, *square(-120, -90, 40)),   # the driveway runs into it
            way(56, {"building": "yes", "name": "over the tunnel"}, *square(80, 80, 40)),
            way(57, {"building": "yes", "name": "astride"}, *square(-10, -100, 20)),      # not near the street
            way(58, {"building": "yes", "name": "in the street"}, (100, -6), (140, -6), (140, 6), (100, 6)),
        ]
        names = sorted(b["name"] for b in fetched(elements)["buildings"])
        self.assertEqual(names, ["astride", "close", "garage", "over the tunnel"])
        # (the street runs through the L from x 10 to 30, and all along the one in the street)
        # An L with a street across the empty corner of the box round it: the old rule left it out for that.
        corner_street = way(59, {"highway": "residential"}, (70, 40), (30, 80), close=False)
        ell = way(60, {"building": "yes", "name": "L2"}, (0, 10), (60, 10), (60, 30), (20, 30), (20, 70), (0, 70))
        got = fetched([corner_street, ell])
        self.assertEqual([b["name"] for b in got["buildings"]], ["L2"])
        self.assertTrue(earth_stream.box_intersects_roads(30.0, 40.0, 60 * 0.82, 60 * 0.82, got["roads"], setback_m=0.35))

    def test_open_land_is_open_land(self):
        got = fetched([way(60, {"natural": "wood"}, *square(-100, -100, 150))])
        self.assertEqual((got["source"], got["buildings"], got["roads"]), ("openstreetmap_3d_live", [], []))
        self.assertEqual([z["kind"] for z in got["zones"]], ["forest"])
        empty = fetched([])
        self.assertEqual((empty["source"], empty["buildings"], empty["roads"]), ("openstreetmap_3d_live", [], []))

    def test_the_biggest_are_kept_when_there_are_too_many(self):
        elements = [way(100 + n, {"building": "house"}, *square(-150 + (n % 20) * 14, -150 + (n // 20) * 14, 5 + (n % 7)))
                    for n in range(400)]
        with mock.patch.dict(earth_stream.CHUNK_LIMITS, {"buildings": 50}):
            kept = fetched(elements)["buildings"]
        self.assertEqual(len(kept), 50)
        self.assertGreaterEqual(min(b["area_m2"] for b in kept), 100.0)       # the eleven-metre ones (121 m2)

    def test_the_pack_builder_follows_the_same_rules(self):
        raw = {"n": 7, "tags": {"building": "office"}, "cx": 0.0, "cz": 0.0, "span_x": 40.0, "span_z": 40.0,
               "footprint": [[-20, -20], [20, -20], [20, 20], [-20, 20]]}
        made = world_pack._finish_building(raw)
        self.assertEqual((made["height_m"], made["height_from"]), (10.5, "guess"))


class StandIns(unittest.TestCase):
    """`stream_chunk` with the vault of the test run and its memory of chunks, as the manager runs it."""
    n = 0

    def setUp(self):
        fresh_map_state(self)
        StandIns.n += 1
        # a place of its own for each test, so that no chunk kept by another is found
        self.origin = (round(41.0 + StandIns.n * 0.013, 4), -100.5)
        self.world = {"geo_anchor": {"origin_lat": self.origin[0], "origin_lon": self.origin[1], "city": "Test",
                                     "sector_id": "megaworld-roam"}, "buildings": [], "city_props": []}
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        for target, name, value in ((megaworld_storage, "WORLD_PACKS_DIR", Path(td.name) / "none"),
                                    (earth_stream, "TILES_DIR", Path(td.name) / "tiles"),
                                    (earth_stream, "ENRICH_FILE", Path(td.name) / "enrich.json"),
                                    (earth_stream, "_enrich_loaded", False),
                                    (earth_stream, "_enrichments", {"chunks": {}, "queue": []})):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.assertEqual(earth_stream.CHUNKS_DIR, megaworld_storage.CHUNKS_VAULT_DIR)
        self.calls = 0

    def real(self, *a):
        self.calls += 1
        lat, lon = world_sim.xz_to_latlon(0, 0, *self.origin)
        with mock.patch.object(earth_stream, "_ask_map_servers", lambda q: {"elements": [
                {"type": "way", "id": 900 + self.calls, "tags": {"building": "yes", "name": "Real"},
                 "geometry": [{"lat": la, "lon": lo} for la, lo in (
                     world_sim.xz_to_latlon(x, z, *self.origin) for x, z in square(-20, -20, 30) + [(-20, -20)])]}]}):
            return self.real_fetch(*a)

    def down(self, *a):
        self.calls += 1
        raise earth_stream.MapServersDown("no route")

    def fetch(self, fn):
        self.real_fetch = earth_stream._fetch_osm_3d_chunk
        return mock.patch.object(earth_stream, "_fetch_osm_3d_chunk", fn)

    def test_a_made_up_block_is_marked_and_a_real_one_is_not(self):
        with self.fetch(self.down):
            chunk = earth_stream.stream_chunk(self.world, 0, 0, live_osm=True)
        self.assertTrue(chunk["stand_in"])
        self.assertTrue(chunk["source"].startswith("us_"))
        fresh_map_state(self)
        with self.fetch(self.real):
            real = earth_stream.stream_chunk(self.world, 1, 0, live_osm=True)
        self.assertFalse(real["stand_in"])
        self.assertEqual(real["source"], "openstreetmap_3d_live")

    def test_a_stand_in_built_without_asking_does_not_stand_in_the_way(self):
        # the simulation and the look-ahead build chunks without asking the map; theirs were kept in memory and
        # given to the view from then on, so a place stayed made-up however well the map server answered
        with self.fetch(self.real):
            quiet = earth_stream.stream_chunk(self.world, 0, 0, live_osm=False)
            self.assertTrue(quiet["stand_in"])
            self.assertEqual(self.calls, 0)
            asked = earth_stream.stream_chunk(self.world, 0, 0, live_osm=True)
            self.assertEqual((asked["stand_in"], asked["source"]), (False, "openstreetmap_3d_live"))
            self.assertEqual([b["name"] for b in asked["buildings"]], ["Real"])
            self.assertNotEqual(asked["digest"], quiet["digest"])           # so the view is sent the real one
            # from then on it is the real one for everyone, and the map is not asked again
            again = earth_stream.stream_chunk(self.world, 0, 0, live_osm=False)
            self.assertFalse(again["stand_in"])
            self.assertEqual(self.calls, 1)

    def test_a_chunk_that_failed_is_asked_for_again_after_a_wait_not_at_once(self):
        with self.fetch(self.down):
            earth_stream.stream_chunk(self.world, 0, 0, live_osm=True)
            self.assertEqual(self.calls, 1)
            earth_stream._live_osm_down_until = 0.0                 # the servers are back the next moment
            earth_stream.stream_chunk(self.world, 0, 0, live_osm=True)
            self.assertEqual(self.calls, 1)                         # asked a moment ago: the stand-in is given
        key = f"{round(self.origin[0], 4)}_{round(self.origin[1], 4)}_0_0"
        self.assertFalse(earth_stream._may_ask_again(key))
        self.assertTrue(earth_stream._may_ask_again(key, time.time() + earth_stream.STAND_IN_RETRY_S + 1))
        earth_stream._note_asked(key, time.time() - earth_stream.STAND_IN_RETRY_S - 1)
        with self.fetch(self.real):
            chunk = earth_stream.stream_chunk(self.world, 0, 0, live_osm=True)
        self.assertFalse(chunk["stand_in"])

    def test_a_stand_in_built_meanwhile_does_not_replace_the_real_chunk(self):
        with self.fetch(self.real):
            real = earth_stream.stream_chunk(self.world, 0, 0, live_osm=True)
        # a second builder that started before the real one was kept, and finishes after it
        with mock.patch.object(megaworld_storage, "ram_cache_get_chunk",
                               side_effect=[None, megaworld_storage.ram_cache_get_chunk(
                                   next(k for k in megaworld_storage._ram_chunk_cache if k.startswith(real["chunk_key"])))]), \
                mock.patch.object(megaworld_storage, "chunk_file_path", lambda h: Path(tempfile.gettempdir()) / "none" / h):
            late = earth_stream.stream_chunk(self.world, 0, 0, live_osm=False)
        self.assertFalse(late["stand_in"])
        self.assertFalse(earth_stream.stream_chunk(self.world, 0, 0, live_osm=False)["stand_in"])

    def test_real_streets_kept_the_old_way_are_fetched_again_when_they_can_be(self):
        key = f"{round(self.origin[0], 4)}_{round(self.origin[1], 4)}_0_0"
        import hashlib
        kept_file = megaworld_storage.chunk_file_path(hashlib.sha1(key.encode("utf-8")).hexdigest()[:16])
        old = {"source": "openstreetmap_3d_live", "biome_id": "temperate", "roads": [], "zones": [], "waterways": [],
               "buildings": [{"id": "osm-1", "name": "Old", "cx": 0, "cz": 0, "span_x": 20, "span_z": 20, "height_m": 51.0,
                              "wall_color": "#7dd3fc", "roof_color": "#0f172a", "roof_shape": "flat", "is_house": False,
                              "zone": "business", "kind": "office",
                              "footprint": [[-10, -10], [10, -10], [10, 10], [-10, 10]]}]}
        kept_file.write_text(json.dumps(old), encoding="utf-8")
        self.addCleanup(lambda: kept_file.unlink(missing_ok=True))
        with self.fetch(self.down):                                 # it cannot: the old one is the place, not a stand-in
            chunk = earth_stream.stream_chunk(self.world, 0, 0, live_osm=True)
        self.assertEqual(([b["name"] for b in chunk["buildings"]], chunk["stand_in"]), (["Old"], False))
        fresh_map_state(self)
        self.world["buildings"] = [{"label": "x", "x": 9000, "z": 9000}]     # (another key in memory)
        with self.fetch(self.real):
            chunk = earth_stream.stream_chunk(self.world, 0, 0, live_osm=True)
        self.assertEqual([b["name"] for b in chunk["buildings"]], ["Real"])
        self.assertEqual(json.loads(kept_file.read_text(encoding="utf-8"))["v"], earth_stream.REAL_CHUNK_V)
        self.world["buildings"] = [{"label": "x", "x": 9000, "z": 9000}, {"label": "y", "x": 9000, "z": 9100}]
        with self.fetch(self.down):                                 # the new one is kept: no ask is needed for it
            calls = self.calls
            chunk = earth_stream.stream_chunk(self.world, 0, 0, live_osm=True)
        self.assertEqual(([b["name"] for b in chunk["buildings"]], self.calls), (["Real"], calls))

    def test_a_batch_does_not_wait_for_a_slow_map_and_gets_the_real_chunks_later(self):
        gate = threading.Event()

        def slow(*a):
            gate.wait(5.0)
            return self.real(*a)

        coords = [(0, 0), (1, 0)]
        with self.fetch(slow), mock.patch.object(earth_stream, "BATCH_WAIT_S", 0.3), \
                mock.patch.object(earth_stream, "fetch_live_regional_weather", lambda *a, **k: {}):
            t0 = time.time()
            first = earth_stream.stream_chunk_batch(self.world, coords, prefetch_outer=False)
            self.assertLess(time.time() - t0, 3.0)
            self.assertEqual([c["stand_in"] for c in first["chunks"]], [True, True])
            self.assertTrue(first["map_ready"])
            gate.set()
            digests = {c["chunk_key"]: c["digest"] for c in first["chunks"]}
            deadline = time.time() + 8.0
            while time.time() < deadline:
                later = earth_stream.stream_chunk_batch(self.world, coords, known_digests=digests, prefetch_outer=False)
                if len(later["chunks"]) == 2 and not any(c["stand_in"] for c in later["chunks"]):
                    break
                time.sleep(0.1)
            self.assertEqual([c["source"] for c in later["chunks"]], ["openstreetmap_3d_live"] * 2)
            self.assertEqual(later["unchanged"], [])
            # ... and what has not changed since is not sent again
            now = {c["chunk_key"]: c["digest"] for c in later["chunks"]}
            self.assertEqual(len(earth_stream.stream_chunk_batch(self.world, coords, known_digests=now,
                                                                  prefetch_outer=False)["unchanged"]), 2)

    def test_the_batch_says_when_no_map_server_can_be_asked(self):
        with self.fetch(self.down), mock.patch.object(earth_stream, "fetch_live_regional_weather", lambda *a, **k: {}):
            got = earth_stream.stream_chunk_batch(self.world, [(0, 0)], prefetch_outer=False)
        self.assertEqual((got["chunks"][0]["stand_in"], got["map_ready"]), (True, False))


RUNNER = r"""
const fs = require('fs');
const src = fs.readFileSync(process.argv[2], 'utf8');
const a = src.indexOf('  // ---- Stand-in blocks');
const b = src.indexOf('  // ---- Land and street objects read from the map');
if (a < 0 || b < a) throw new Error('the tested functions were not found in world.js');
const api = new Function(src.slice(a, b) + '; return { STAND_IN_WAITS_S, chunkIsStandIn, standInWaitS, standInNotice, footprintRings };')();
const out = {
  waits: [0, 1, 2, 3, 4, 9, 10, 99, -1].map(api.standInWaitS),
  total_s: api.STAND_IN_WAITS_S.reduce((s, x) => s + x, 0),
  stand_in: [{ stand_in: true, source: 'world_pack:x' }, { stand_in: false, source: 'us_zoned_urban_grid_v3' },
             { source: 'us_zoned_urban_grid_v3' }, { source: 'openstreetmap_3d_live' }, null].map(api.chunkIsStandIn),
  none: api.standInNotice(0, 9, true, 0),
  coming: api.standInNotice(6, 9, true, 0),
  down: api.standInNotice(9, 9, false, 2),
  gave_up: api.standInNotice(1, 1, false, 10),
  rings: api.footprintRings({ footprint: [[0, 0], [10, 0], [10, 8]], holes: [[[2, 1], [4, 1], [4, 3]], [[1, 1]]] }),
  no_rings: api.footprintRings({}),
};
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "Node is needed to run the viewer's own functions")
class TheView(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as td:
            runner = Path(td) / "run.js"
            runner.write_text(RUNNER, encoding="utf-8")
            done = subprocess.run([NODE, str(runner), str(ROOT / "web" / "world.js")], capture_output=True, text=True,
                                  encoding="utf-8", timeout=60)
        assert done.returncode == 0, done.stderr
        cls.got = json.loads(done.stdout)
        cls.src = (ROOT / "web" / "world.js").read_text(encoding="utf-8")

    def test_it_asks_again_after_waits_that_grow_and_then_stops(self):
        waits = self.got["waits"]
        self.assertEqual(waits[:5], [4, 8, 15, 30, 60])
        self.assertEqual(waits[5:], [60, 0, 0, 0])
        self.assertGreater(self.got["total_s"], 240)                    # it keeps asking for some minutes
        self.assertLess(self.got["total_s"], 900)                       # ... and not for ever

    def test_which_chunk_is_a_stand_in(self):
        # the mark, where there is one; a chunk kept in the browser from before the mark, by where it came from
        self.assertEqual(self.got["stand_in"], [True, False, True, False, False])

    def test_what_it_says(self):
        self.assertEqual(self.got["none"], "")
        self.assertIn("6 of 9 blocks here are stand-ins for now", self.got["coming"])
        self.assertIn("on their way", self.got["coming"])
        self.assertIn("not answering", self.got["down"])
        self.assertIn("not the real place", self.got["down"])
        self.assertIn("1 of 1 block here", self.got["gave_up"])
        self.assertIn("retry", self.got["gave_up"])

    def test_the_outline_and_the_courtyards_of_a_building(self):
        self.assertEqual(self.got["rings"], {"outer": [[0, 0], [10, 0], [10, -8]], "holes": [[[2, -1], [4, -1], [4, -3]]]})
        self.assertEqual(self.got["no_rings"], {"outer": [], "holes": []})

    def test_the_page_uses_them(self):
        for line in ("shape.holes.push(yard)", "noteStandIns(place, coords, r.map_ready !== false, anchorKey)",
                     "world.standInEl,", "showStandInNotice('')", "standIns: Object.values(world.loadedChunks",
                     "coords.length < 25 && c && chunkIsStandIn(c)"):
            self.assertIn(line, self.src)


if __name__ == "__main__":
    unittest.main()

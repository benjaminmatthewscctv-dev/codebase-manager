"""Water in the 3D world: lakes, rivers, canals and streams from the map, and the ponds of made-up valleys.

The rules are set out in `cbm/earth_stream.py` (above `waterway_width_m`) and in `web/world.js` ("Water"). Nothing
here goes on the network: the map server's answer is a stand-in, and the viewer's own functions are cut out of the
script and run in Node."""
import io
import json
import math
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log
from cbm import earth_stream, megaworld_storage, world_pack  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")
MIA = (25.765, -80.1918)
LAKE = {"id": "zn-1", "kind": "water", "points": [[0.0, 0.0], [60.0, 0.0], [60.0, 40.0], [0.0, 40.0]]}
PARK = {"id": "zn-2", "kind": "park", "points": [[100.0, 0.0], [160.0, 0.0], [160.0, 40.0], [100.0, 40.0]]}
RIVER = {"id": "ww-1", "kind": "river", "width_m": 24.0, "points": [[-100.0, 100.0], [100.0, 100.0]]}


class Rules(unittest.TestCase):
    def test_a_point_is_in_water_in_a_lake_or_within_a_rivers_width(self):
        wet = earth_stream.water_test([LAKE, PARK], [RIVER])
        self.assertTrue(wet(30.0, 20.0))                       # in the lake
        self.assertFalse(wet(130.0, 20.0))                     # in the park
        self.assertTrue(wet(0.0, 110.0))                       # 10 m from the river's line, 12 m to its bank
        self.assertFalse(wet(0.0, 116.0))
        self.assertFalse(wet(150.0, 100.0))                    # past the end of the river
        self.assertIsNone(earth_stream.water_test([PARK], []))

    def test_a_mapped_width_is_used_when_it_is_a_sensible_one(self):
        self.assertEqual(earth_stream.waterway_width_m("river", "35 m"), 35.0)
        self.assertEqual(earth_stream.waterway_width_m("river", "wide"), 24.0)
        self.assertEqual(earth_stream.waterway_width_m("stream", None), 4.0)
        self.assertEqual(earth_stream.waterway_width_m("river", None, "Pinhook Creek"), 10.0)   # a creek mapped as a river
        self.assertEqual(earth_stream.waterway_width_m("river", "30", "Pinhook Creek"), 30.0)
        self.assertEqual(earth_stream.waterway_width_m("canal", "9000"), 12.0)


class LiveChunk(unittest.TestCase):
    """What the manager makes of the map server's answer for one chunk."""

    def fetch(self, elements):
        answer = json.dumps({"elements": elements}).encode("utf-8")
        asked = []

        def fake_open(req, timeout=None):
            asked.append(req.data.decode("utf-8"))
            return io.BytesIO(answer)

        with mock.patch.object(earth_stream.urllib.request, "urlopen", fake_open):
            got = earth_stream._fetch_osm_3d_chunk(MIA[0] - 0.002, MIA[1] - 0.002, MIA[0] + 0.002, MIA[1] + 0.002, *MIA)
        return got, asked[0]

    @staticmethod
    def line(*offsets):
        return [{"lat": MIA[0] + dlat, "lon": MIA[1] + dlon} for dlat, dlon in offsets]

    def test_rivers_canals_and_streams_are_asked_for_and_kept(self):
        got, asked = self.fetch([
            {"type": "way", "id": 1, "tags": {"highway": "residential", "name": "River Road"},
             "geometry": self.line((0.0, -0.001), (0.0, 0.001))},
            {"type": "way", "id": 2, "tags": {"waterway": "river", "name": "Miami River", "width": "40"},
             "geometry": self.line((0.0005, -0.001), (0.0005, 0.001))},
            {"type": "way", "id": 3, "tags": {"waterway": "stream"}, "geometry": self.line((0.001, -0.001), (0.001, 0.0))},
            {"type": "way", "id": 4, "tags": {"waterway": "weir"}, "geometry": self.line((0.0015, -0.001), (0.0015, 0.0))},
        ])
        self.assertIn("waterway", asked)
        self.assertEqual([(w["id"], w["kind"], w["width_m"], w["name"]) for w in got["waterways"]],
                         [("ww-2", "river", 40.0, "Miami River"), ("ww-3", "stream", 4.0, "")])
        self.assertEqual(len(got["waterways"][0]["points"]), 2)
        self.assertEqual(len(got["roads"]), 1)                                  # a river is not a road


class Streamed(unittest.TestCase):
    """A chunk as the viewer gets it."""

    def stream(self, fetch=None, ix=0, iz=0, anchor=MIA):
        with tempfile.TemporaryDirectory() as td:
            patches = [mock.patch.object(megaworld_storage, "WORLD_PACKS_DIR", Path(td) / "none"),
                       mock.patch.object(earth_stream, "CHUNKS_DIR", Path(td) / "chunks"),
                       mock.patch.object(earth_stream, "TILES_DIR", Path(td) / "tiles"),
                       mock.patch.object(earth_stream, "ENRICH_FILE", Path(td) / "enrich.json")]
            if fetch:
                patches.append(mock.patch.object(earth_stream, "_fetch_osm_3d_chunk", fetch))
            for pt in patches:
                pt.start()
            try:
                earth_stream._enrich_loaded = False
                earth_stream._enrichments = {"chunks": {}, "queue": []}
                earth_stream._live_osm_down_until = 0.0
                world = {"geo_anchor": {"origin_lat": anchor[0], "origin_lon": anchor[1], "city": "Test", "sector_id": "t"},
                         "buildings": [], "city_props": []}
                coords = [(ix, iz)] if isinstance(ix, int) else list(ix)
                return [earth_stream.stream_chunk(world, ix=a, iz=b, live_osm=bool(fetch)) for a, b in coords]
            finally:
                for pt in patches:
                    pt.stop()
                earth_stream._live_osm_down_until = 0.0

    def test_nothing_the_manager_adds_stands_in_a_lake_or_a_river(self):
        geom = {
            "source": "openstreetmap_3d_live", "biome_id": "subtropical_coastal",
            "buildings": [{"id": "osm-9", "cx": 30.0, "cz": 20.0, "span_x": 10.0, "span_z": 8.0, "height_m": 6.0, "is_house": True,
                           "zone": "residential", "footprint": [[25.0, 16.0], [35.0, 16.0], [35.0, 24.0], [25.0, 24.0]]}],
            "roads": [{"id": "rd-1", "name": "Bridge Street", "highway": "residential", "width_m": 7.8,
                       "points": [[0.0, -120.0], [0.0, 140.0]]}],
            "zones": [LAKE, PARK], "waterways": [RIVER],
            "world_objects": [{"id": "lamp-wet", "kind": "streetlight", "x": 5.0, "z": 104.0},
                              {"id": "lamp-dry", "kind": "streetlight", "x": 5.0, "z": 60.0}],
            "flora": [{"species": "royal_palm", "x": 30.0, "z": 30.0, "scale": 1.0, "rot": 0.0},
                      {"species": "royal_palm", "x": 130.0, "z": 20.0, "scale": 1.0, "rot": 0.0}],
            "guardrails": [], "crosswalks": [],
            "parked_cars": [{"id": "pcar-wet", "class_id": "electric_sedan", "x": 2.5, "z": 100.0, "yaw_deg": 0.0},
                            {"id": "pcar-dry", "class_id": "electric_sedan", "x": 2.5, "z": 50.0, "yaw_deg": 0.0}],
            "traffic_lanes": [],
        }
        chunk = self.stream(fetch=lambda *a, **k: json.loads(json.dumps(geom)))[0]
        self.assertEqual(chunk["source"], "openstreetmap_3d_live")
        self.assertEqual([w["id"] for w in chunk["waterways"]], ["ww-1"])
        self.assertEqual([o["id"] for o in chunk["world_objects"] if o["id"].startswith("lamp-")], ["lamp-dry"])
        self.assertEqual([(f["x"], f["z"]) for f in chunk["flora"]], [(130.0, 20.0)])         # the palm in the park stays
        self.assertEqual([c["id"] for c in chunk["parked_cars"]], ["pcar-dry"])
        self.assertEqual([b["id"] for b in chunk["buildings"]], ["osm-9"])                    # mapped there: it stays
        self.assertEqual(len(chunk["roads"]), 1)                                              # the road crosses, as a bridge

    def test_made_up_valleys_hold_water_and_no_made_up_building_stands_in_it(self):
        chunks = self.stream(ix=[(a, b) for a in range(-3, 4) for b in range(-3, 4)])
        tp = chunks[0]["terrain_params"]
        self.assertTrue(all(c["source"].startswith("us_") and not c["elevation"].get("is_real_dem") for c in chunks))
        # valley floors hold water, but never by the plaza
        pts = [(x, z) for x in range(-1100, 1101, 20) for z in range(-1100, 1101, 20)]
        self.assertGreater(sum(earth_stream.made_up_water_at(x, z, tp) for x, z in pts), 100)      # there is water in sight
        self.assertFalse(any(earth_stream.made_up_water_at(x, z, tp) for x, z in pts if math.hypot(x, z) < 230))
        buildings = [b for c in chunks for b in c["buildings"]]
        self.assertGreater(len(buildings), 200)
        self.assertEqual([b["id"] for b in buildings if earth_stream._box_in_made_up_water(b, tp)], [])
        for kind in ("flora", "world_objects"):
            things = [t for c in chunks for t in c[kind]]
            self.assertGreater(len(things), 200)
            self.assertEqual([t for t in things if earth_stream.made_up_water_at(t["x"], t["z"], tp)], [], kind)
        # roads cross the water as causeways: they are all still there, and at the floor's height on it
        on_water = [p for c in chunks for r in c["roads"] for p in r["points"] if earth_stream.made_up_water_at(p[0], p[1], tp)]
        self.assertTrue(all(abs(earth_stream.sample_terrain_elevation(p[0], p[1], tp) - tp["min_y_m"]) < 0.02 for p in on_water))

    def test_the_valley_floor_is_the_same_share_of_the_land_in_every_region(self):
        for biome in earth_stream.US_BIOMES.values():
            tp = earth_stream.build_terrain_params(MIA[0], MIA[1], biome)
            pts = [(x, z) for x in range(-4000, 4001, 50) for z in range(-4000, 4001, 50) if math.hypot(x, z) >= 230]
            share = sum(earth_stream.made_up_water_at(x, z, tp) for x, z in pts) / len(pts)
            self.assertTrue(0.03 <= share <= 0.12, (biome["id"], share))
            self.assertGreater(max(earth_stream.sample_terrain_elevation(x, z, tp) for x, z in pts), tp["min_y_m"] + tp["amp"] * 0.5)
        flat = earth_stream.build_terrain_params(MIA[0], MIA[1], earth_stream.US_BIOMES["subtropical_coastal"], relief_scale=0.0)
        self.assertFalse(earth_stream.made_up_water_at(900.0, 900.0, flat))    # no relief, no valleys, no water


class Pack(unittest.TestCase):
    """Rivers in a world pack built in Colab."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.staging = world_pack.Staging(Path(self.td.name) / "stage.sqlite", batch=7)
        self.addCleanup(lambda: self.staging.conn.close())
        _gx, _gz, self.clat, self.clon = world_pack.cell_of(*MIA)

    def near(self, east_m, south_m):
        return (self.clat - south_m / world_pack.M_PER_DEG_LAT,
                self.clon + east_m / (world_pack.M_PER_DEG_LON * math.cos(math.radians(self.clat))))

    def test_a_river_is_in_every_cell_it_crosses_and_its_pieces_meet(self):
        self.staging.add_waterway(7, "river", [self.near(-500, 30), self.near(500, 30)], name="Test River", width="30")
        self.staging.add_waterway(8, "stream", [self.near(0, -100), self.near(0, 100)])
        self.staging.add_waterway(9, "ditch", [self.near(50, -100), self.near(50, 100)])       # not kept
        self.staging.finish()
        self.assertEqual(self.staging.counts["waterways"], 2)
        cells = {(gx, gz): [json.loads(b) for b in got[world_pack.KIND_WATERWAY]] for gx, gz, got in self.staging.cells()}
        river = sorted((key, w) for key, ws in cells.items() for w in ws if w["id"].startswith("ww-7"))
        self.assertGreaterEqual(len(river), 3)                                 # a kilometre of river, 320 m cells
        self.assertTrue(all(w["width_m"] == 30.0 and w["kind"] == "river" and w["name"] == "Test River" for _k, w in river))
        ends = []
        for (gx, gz), w in river:                                              # back to latitude and longitude
            clat, clon = world_pack.cell_center(gx, gz)
            m_lon = world_pack.M_PER_DEG_LON * math.cos(math.radians(clat))
            ends.append([(clon + p[0] / m_lon, clat - p[1] / world_pack.M_PER_DEG_LAT) for p in (w["points"][0], w["points"][-1])])
        ends.sort()
        for a, b in zip(ends, ends[1:]):                                       # each piece starts where the last one stops
            self.assertAlmostEqual(a[1][0], b[0][0], places=5)
        middle = cells[world_pack.cell_of(*MIA)[:2]]
        self.assertEqual([w["kind"] for w in middle], ["river", "stream"])     # the river first, should the cell be over full

    def test_the_reader_takes_rivers_from_the_map_and_the_manager_moves_them_with_the_cell(self):
        ways = [types_way(11, [self.near(-200, 0), self.near(200, 0)], waterway="canal", name="C-4"),
                types_way(12, [self.near(-200, 50), self.near(200, 50)], waterway="dam")]
        import types
        mod = types.ModuleType("osmium")

        class SimpleHandler:
            def apply_file(self, path, locations=False, idx="flex_mem", filters=None):
                for w in ways:
                    self.way(w)

        mod.SimpleHandler = SimpleHandler
        mod.filter = types.SimpleNamespace(KeyFilter=lambda *keys: keys)
        with mock.patch.dict(sys.modules, {"osmium": mod}):
            stats = world_pack.read_osm_pbf(Path(self.td.name) / "t.osm.pbf", self.staging)
        self.assertEqual(stats["waterways"], 1)
        self.assertIn("waterway", world_pack.OSM_KEYS)
        got = megaworld_storage._shift_chunk_geom({"waterways": [dict(RIVER)], "zones": [], "roads": [], "buildings": []}, 1000.0, -500.0)
        self.assertEqual(got["waterways"][0]["points"], [[900.0, -400.0], [1100.0, -400.0]])
        self.assertEqual(RIVER["points"][0], [-100.0, 100.0])                  # the cell itself is left as it was


def types_way(way_id, pts, **tags):
    import types
    node = lambda la, lo: types.SimpleNamespace(lat=la, lon=lo, location=types.SimpleNamespace(valid=lambda: True))
    return types.SimpleNamespace(id=way_id, tags=dict(tags), nodes=[node(la, lo) for la, lo in pts])


RUNNER = r"""
const fs = require('fs');
const src = fs.readFileSync(process.argv[2], 'utf8');
const cut = (from, to) => { const a = src.indexOf(from), b = src.indexOf(to); if (a < 0 || b < a) throw new Error('not found: ' + from); return src.slice(a, b); };
const job = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
const world = { demChunks: null, terrainParams: job.tp };
const api = new Function('world', cut('  function getEffectiveTerrainParams() {', '  function getTerrainSlopePitch(')
  + cut('  function pointInRing(x, z, pts) {', '  function waterMaterial() {')
  + cut('  const MADE_UP_WATER_CLEAR_M', '  const WATER_COLOR')
  + '; return { getTerrainHeight, pointInRing, distToLine, madeUpWaterAt, chunkWaterBed };')(world);
const out = { heights: job.points.map((p) => api.getTerrainHeight(p[0], p[1])) };
out.wet = job.points.map((p, i) => api.madeUpWaterAt(p[0], p[1], out.heights[i], job.tp));
const bed = api.chunkWaterBed({ zones: [job.lake, job.park], waterways: [job.river, job.stream] });
// [in the lake, in the park, in the middle of the river, at its bank, on the stream, in the lake but on the chunk's edge]
out.bed = [bed(30, 20, 0, false), bed(130, 20, 0, false), bed(0, 100, 0, false), bed(0, 111, 0, false), bed(0, 200, 0, false), bed(30, 20, 0, true)];
out.none = api.chunkWaterBed({ zones: [job.park], waterways: [job.stream] });
// a pack's lake (its surface 1.5 under the ground as mapped) with an island, and a river that falls from 4 to 2
const lake = { kind: 'water', level: 3.5, points: [[-160, -160], [160, -160], [160, 0], [-160, 0]], holes: [[[-40, -120], [40, -120], [40, -60], [-40, -60]]] };
const river = { kind: 'water', levels: [[4, 2, 2, 4]], points: [[-160, 60], [160, 60], [160, 90], [-160, 90]] };
const pack = api.chunkWaterBed({ size_m: 320, elevation: { cx: 0, cz: 0 }, zones: [lake, river], waterways: [] });
// [out in the lake, on its edge where the lake goes on, on the edge on land, on the island, just off the bank, well off it]
out.pack = [pack(-100, -100, 5, false), pack(160, -100, 5, true), pack(160, 130, 5, true), pack(0, -90, 5, false), pack(0, 10, 5, false), pack(0, 30, 5, false)];
out.falls = [pack(-150, 75, 5, false), pack(150, 75, 5, false)];
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "needs Node to run the viewer's own code")
class Viewer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tp = earth_stream.build_terrain_params(MIA[0], MIA[1], earth_stream.US_BIOMES["pacific_northwest"])
        cls.points = [[x, z] for x in range(-900, 901, 45) for z in range(-900, 901, 45)]
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "job.json").write_text(json.dumps({
                "tp": cls.tp, "points": cls.points, "lake": LAKE, "park": PARK, "river": RIVER,
                "stream": {"id": "ww-2", "kind": "stream", "width_m": 4.0, "points": [[-100.0, 200.0], [100.0, 200.0]]}}),
                encoding="utf-8")
            (Path(td) / "run.js").write_text(RUNNER, encoding="utf-8")
            done = subprocess.run([NODE, str(Path(td) / "run.js"), str(ROOT / "web" / "world.js"), str(Path(td) / "job.json")],
                                  capture_output=True, text=True, timeout=120)
        cls.err = done.stderr
        cls.got = json.loads(done.stdout) if done.returncode == 0 else None

    def setUp(self):
        self.assertIsNotNone(self.got, self.err)

    def test_the_viewer_and_the_manager_agree_on_the_made_up_ground_and_its_water(self):
        ours = [earth_stream.sample_terrain_elevation(x, z, self.tp) for x, z in self.points]
        self.assertLess(max(abs(a - b) for a, b in zip(ours, self.got["heights"])), 0.002)
        wet = [earth_stream.made_up_water_at(x, z, self.tp) for x, z in self.points]
        self.assertEqual(wet, self.got["wet"])
        self.assertGreater(sum(wet), 20)

    def test_a_packs_lake_has_its_bed_under_its_surface_right_across_the_edge_of_a_chunk(self):
        mid, edge, land, island, bank, off = (round(v, 2) for v in self.got["pack"])
        self.assertEqual((mid, edge), (2.5, 2.5))                              # a metre of water over the bed, on both
        self.assertEqual((land, island, off), (0, 0, 0))
        self.assertEqual(bank, 1.55)                                           # the bank is seen where it is mapped
        self.assertLess(self.got["falls"][0] + 1.0, self.got["falls"][1])       # a river's bed falls with it

    def test_the_ground_is_lowered_under_a_lake_and_a_river_but_never_on_a_chunks_edge(self):
        self.assertEqual(self.got["bed"], [1.0, 0, 0.7, 0, 0, 0])
        self.assertIsNone(self.got["none"])                                    # a park and a stream: no bed to dig


if __name__ == "__main__":
    unittest.main()

"""Looking round the 3D world and the roads in it.

- zoom, pan and tilt: the sums in `web/world.js`, run in Node as they are in the page
- roads drawn as one ribbon each, closed at every bend and at both ends
- a world pack hands a chunk the cell it lies in, with where that cell's ground belongs, and never the cell next door
"""
import json
import math
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import _audit_isolation  # noqa: F401,E402  a test run stays out of the live audit log
from cbm import megaworld_storage, world_pack  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")

RUNNER = r"""
const fs = require('fs');
const src = fs.readFileSync(process.argv[2], 'utf8');
const a = src.indexOf('  function textHash(str) {');
const b = src.indexOf('  // ---- Land and street objects read from the map');
if (a < 0 || b < a) throw new Error('the tested functions were not found in world.js');
const api = new Function(src.slice(a, b) + `; return { roadOneWay, trafficLaneOf, trafficPose, roadCentreLine, ribbonSides, pushRibbon, roadLaneLines, chunkRoadArrays,
  wheelZoomFactor, groundUnderPixel, zoomAboutPoint, grabPanShift, ORBIT_PITCH_MIN, ORBIT_PITCH_MAX, CAMERA_FOV_DEG };`)();

// is the point (x, z) under one of the triangles of a mesh, and are all of them facing up?
const tris = (m) => Array.from({ length: m.idx.length / 3 }, (_, t) => [0, 1, 2].map((k) => {
  const i = m.idx[t * 3 + k] * 3;
  return [m.pos[i], m.pos[i + 1], m.pos[i + 2]];
}));
const under = (m, x, z) => tris(m).some(([p, q, r]) => {
  const s = (u, v) => (u[0] - x) * (v[2] - z) - (v[0] - x) * (u[2] - z);
  const d1 = s(p, q), d2 = s(q, r), d3 = s(r, p);
  return !((d1 < -1e-9 || d2 < -1e-9 || d3 < -1e-9) && (d1 > 1e-9 || d2 > 1e-9 || d3 > 1e-9));
});
const facesUp = (m) => tris(m).every(([p, q, r]) => ((q[2] - p[2]) * (r[0] - p[0]) - (q[0] - p[0]) * (r[2] - p[2])) >= -1e-9);
const flat = () => 0;

// a road with a right-angle bend, 8 m wide
const bendRoad = { id: 'bend', width_m: 8, points: [[0, 0], [60, 0], [60, 60]] };
const bend = api.chunkRoadArrays([bendRoad], flat);
// two roads that meet end to end at an angle, and one that ends against the side of another
const joined = api.chunkRoadArrays([
  { id: 'a', width_m: 8, points: [[0, 0], [50, 0]] },
  { id: 'b', width_m: 8, points: [[50, 0], [90, 40]] },
], flat);
const hill = api.chunkRoadArrays([{ id: 'h', width_m: 8, points: [[0, 0], [100, 0]] }], (x) => x * 0.1);
const ys = []; for (let i = 1; i < hill.tar.pos.length; i += 3) ys.push(hill.tar.pos[i]);

// the camera: south of what it looks at, `dist` away, `elev` radians above the ground
const pose = (fx, fz, dist, elev) => ({ eye: [fx, dist * Math.sin(elev), fz + dist * Math.cos(elev)], look: [fx, 0, fz], fov: api.CAMERA_FOV_DEG });
const W = 1200, H = 800;
const p1 = pose(0, 0, 100, 0.6);
const held = api.groundUnderPixel(p1, 900, 250, W, H, 0);
const f2 = api.zoomAboutPoint([0, 0], held, 0.5, 0);
const afterZoom = api.groundUnderPixel(pose(f2[0], f2[1], 50, 0.6), 900, 250, W, H, 0);
const from = [400, 500], to = [520, 380];
const grabbed = api.groundUnderPixel(p1, from[0], from[1], W, H, 0);
const shift = api.grabPanShift(p1, from, to, W, H, 0, 500);
const afterPan = api.groundUnderPixel(pose(shift[0], shift[1], 100, 0.6), to[0], to[1], W, H, 0);
let tenSmall = 1; for (let i = 0; i < 10; i++) tenSmall *= api.wheelZoomFactor(10, 0, false, 800);

// which side of the road a car is on: + is its own right
const laneOf = (more) => api.trafficLaneOf({ chunk_key: 't', source: 'world_pack:t' }, { id: 'r', highway: 'secondary', width_m: 10, points: [[0, 0], [0, -300]], ...more });
const sideOf = (lane, dir) => {
  const p = api.trafficPose({ lane, d: 100, dir, laneIdx: 0, ox: 0, oz: 0 });
  return { east: Math.round(p.x * 100) / 100, heading: [Math.round(p.hx), Math.round(p.hz)], yaw: Math.round(p.yaw * 100) / 100 };
};
const north = laneOf({});                                        // a two-way road that runs north

console.log(JSON.stringify({
  sides: { goingNorth: sideOf(north, 1), goingSouth: sideOf(north, -1) },
  oneWay: {
    said: [api.roadOneWay({ oneway: 1 }), api.roadOneWay({ oneway: -1 }), api.roadOneWay({ oneway: 0, highway: 'motorway' })],
    motorway: [api.roadOneWay({ highway: 'motorway' }), api.roadOneWay({ highway: 'motorway_link' })],
    street: api.roadOneWay({ highway: 'primary' }),
    motorwayLane: laneOf({ highway: 'motorway', width_m: 11 }).oneway,
  },
  line: api.roadCentreLine([[0, 0], [0, 0], [30, 0], [30, 0.01], [30, 40]], 11.5),
  bend: {
    onTheLegs: [[10, 0], [30, 3.9], [30, -3.9], [60, 30], [63.9, 30], [56.1, 30]].every(([x, z]) => under(bend.tar, x, z)),
    outsideOfTheBend: under(bend.tar, 60 + 3.9 * Math.SQRT1_2, -3.9 * Math.SQRT1_2),
    offTheRoad: under(bend.tar, 30, 4.6) || under(bend.tar, 30, -4.6),
    pavementBesideIt: under(bend.bed, 30, 5.6) && under(bend.bed, 30, -5.6) && !under(bend.bed, 30, 6.4),
    endsRounded: under(bend.tar, -3.5, 0) && under(bend.tar, 60, 63.5) && !under(bend.tar, -4.5, 0),
    facesUp: facesUp(bend.tar) && facesUp(bend.mid) && facesUp(bend.lanes),
    drawn: bend.drawn,
  },
  joined: {
    // the outside of the angle between the two roads, where two squared-off ends leave a notch
    wedge: under(joined.tar, 50 + 3.7 * Math.sin(Math.PI / 8), -3.7 * Math.cos(Math.PI / 8)),
    middle: under(joined.tar, 50, 0),
  },
  hill: { lowest: Math.min(...ys), highest: Math.max(...ys) },
  marks: {
    fourLanes: api.roadLaneLines({ width_m: 14.8, lanes: 4 }),
    oneWay: api.roadLaneLines({ width_m: 11.4, lanes: 3, oneway: 1 }),
    lane: api.roadLaneLines({ width_m: 6 }),
  },
  wheel: {
    notchOut: api.wheelZoomFactor(100, 0, false, 800), notchIn: api.wheelZoomFactor(-100, 0, false, 800), tenSmall,
    lines: api.wheelZoomFactor(3, 1, false, 800), flick: api.wheelZoomFactor(90000, 0, false, 800),
    still: api.wheelZoomFactor(0, 0, false, 800), pinch: api.wheelZoomFactor(-10, 0, true, 800),
  },
  ground: {
    middle: api.groundUnderPixel(p1, W / 2, H / 2, W, H, 0),
    right: api.groundUnderPixel(p1, W * 0.75, H / 2, W, H, 0),
    lower: api.groundUnderPixel(p1, W / 2, H * 0.9, W, H, 0),
    sky: api.groundUnderPixel(pose(0, 0, 10, 0.02), W / 2, 5, W, H, 0),
  },
  zoom: { held, afterZoom, focus: f2, capped: api.zoomAboutPoint([0, 0], [1000, 0], 0.5, 100) },
  pan: { grabbed, afterPan, shift, sky: api.grabPanShift(pose(0, 0, 10, 0.02), [600, 5], [600, 400], W, H, 0, 500),
         tooFar: api.grabPanShift(p1, from, to, W, H, 0, 1) },
  tilt: [api.ORBIT_PITCH_MIN, api.ORBIT_PITCH_MAX],
}));
"""


@unittest.skipUnless(NODE, "node is not installed")
class InTheViewer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as td:
            runner = Path(td) / "run.js"
            runner.write_text(RUNNER, encoding="utf-8")
            done = subprocess.run([NODE, str(runner), str(ROOT / "web" / "world.js")], capture_output=True, text=True,
                                  encoding="utf-8", timeout=120)
        if done.returncode != 0:
            raise AssertionError(done.stderr[-2000:])
        cls.out = json.loads(done.stdout)
        cls.src = (ROOT / "web" / "world.js").read_text(encoding="utf-8")

    # ---- roads
    def test_a_road_is_one_line_with_no_repeated_point_and_no_long_stretch(self):
        line = self.out["line"]
        self.assertEqual((line[0], line[-1]), ([0, 0], [30, 40]))
        steps = [math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(line, line[1:])]
        self.assertTrue(all(0.05 <= s <= 11.5 + 1e-6 for s in steps), steps)

    def test_a_bend_is_closed_on_its_outside_and_the_road_keeps_its_width(self):
        bend = self.out["bend"]
        self.assertTrue(bend["onTheLegs"])
        self.assertTrue(bend["outsideOfTheBend"])           # where two boxes end to end leave a notch
        self.assertFalse(bend["offTheRoad"])
        self.assertTrue(bend["pavementBesideIt"])
        self.assertTrue(bend["endsRounded"])
        self.assertTrue(bend["facesUp"])
        self.assertEqual(bend["drawn"], 1)

    def test_two_roads_that_meet_end_to_end_close_up_on_each_other(self):
        self.assertEqual(self.out["joined"], {"wedge": True, "middle": True})

    def test_a_road_lies_on_the_ground_it_is_given(self):
        hill = self.out["hill"]                              # the ground rises 10 m along it
        self.assertAlmostEqual(hill["lowest"], 0.205, places=3)
        self.assertAlmostEqual(hill["highest"], 10.205, places=3)

    def test_the_lines_on_a_road_follow_its_lanes(self):
        marks = self.out["marks"]
        self.assertEqual((marks["fourLanes"]["centre"], sorted(marks["fourLanes"]["lines"])), (True, [-3.7, 3.7]))
        self.assertEqual(marks["oneWay"]["centre"], False)    # nothing comes the other way: no yellow line
        self.assertEqual([round(v, 2) for v in marks["oneWay"]["lines"]], [-1.9, 1.9])
        self.assertEqual((marks["lane"]["centre"], marks["lane"]["lines"]), (False, []))

    def test_a_chunk_draws_its_roads_as_ribbons_and_sets_them_down_again_when_ground_arrives(self):
        self.assertIn("grp.add(buildChunkRoadGroup(chunk, biome, grp));", self.src)
        self.assertIn("reseatRoadsSoon();", self.src)
        self.assertNotIn("new THREE.BoxGeometry(rw", self.src)   # the box a stretch that left notches

    # ---- cars
    def test_cars_keep_to_the_right_of_a_two_way_road(self):
        north, south = self.out["sides"]["goingNorth"], self.out["sides"]["goingSouth"]
        self.assertEqual((north["heading"], south["heading"]), ([0, -1], [0, 1]))
        self.assertEqual((north["east"], south["east"]), (2.5, -2.5))    # going north: the east half; going south: the west
        self.assertAlmostEqual(abs(north["yaw"]), 3.14, places=2)        # and the car faces the way it goes
        self.assertEqual(south["yaw"], 0)

    def test_a_motorway_carriageway_runs_one_way_even_where_the_chunk_does_not_say(self):
        one_way = self.out["oneWay"]
        self.assertEqual(one_way["said"], [1, -1, 0])                    # what the map says comes first
        self.assertEqual((one_way["motorway"], one_way["street"], one_way["motorwayLane"]), ([1, 1], 0, 1))

    # ---- zoom
    def test_the_wheel_zooms_by_how_far_it_turned(self):
        wheel = self.out["wheel"]
        self.assertAlmostEqual(wheel["notchOut"], 1.15, places=2)
        self.assertAlmostEqual(wheel["notchIn"], 1 / 1.15, places=2)
        self.assertAlmostEqual(wheel["tenSmall"], wheel["notchOut"], places=6)   # a trackpad's small turns add up
        self.assertAlmostEqual(wheel["lines"], wheel["notchOut"], places=2)      # a wheel that counts in lines
        self.assertAlmostEqual(wheel["flick"], math.exp(0.7), places=6)          # one event never jumps the view
        self.assertEqual(wheel["still"], 1)
        self.assertLess(wheel["pinch"], 0.9)

    def test_the_ground_under_the_pointer_is_found(self):
        ground = self.out["ground"]
        self.assertAlmostEqual(ground["middle"][0], 0, places=6)
        self.assertAlmostEqual(ground["middle"][1], 0, places=6)
        self.assertGreater(ground["right"][0], 20)            # the camera looks north: the right of the view is east
        self.assertGreater(ground["lower"][1], 20)            # lower in the view is nearer the camera, to the south
        self.assertIsNone(ground["sky"])

    def test_a_zoom_keeps_the_ground_under_the_pointer_where_it_is(self):
        zoom = self.out["zoom"]
        for was, now in zip(zoom["held"], zoom["afterZoom"]):
            self.assertAlmostEqual(was, now, places=6)
        self.assertGreater(math.hypot(*zoom["focus"]), 5)      # the view moved towards the pointer to do it
        self.assertEqual(zoom["capped"], [50, 0])              # a pointer on the far skyline pulls no further than its reach

    # ---- pan
    def test_a_pan_keeps_hold_of_the_ground_it_took(self):
        pan = self.out["pan"]
        for was, now in zip(pan["grabbed"], pan["afterPan"]):
            self.assertAlmostEqual(was, now, places=6)
        self.assertIsNone(pan["sky"])
        self.assertIsNone(pan["tooFar"])
        self.assertIn("panWorldByDrag(world.lookDrag.x, world.lookDrag.y, e.clientX, e.clientY);", self.src)

    # ---- tilt
    def test_the_tilt_stops_where_the_camera_stops(self):
        low, high = self.out["tilt"]
        self.assertEqual((low, high), (-1.49, 0.34))
        self.assertIn("return Math.max(ORBIT_PITCH_MIN, Math.min(ORBIT_PITCH_MAX, p));", self.src)
        self.assertIn("const elevAngle = Math.max(-ORBIT_PITCH_MAX, Math.min(-ORBIT_PITCH_MIN, -world.cam.pitch));", self.src)


class PackCells(unittest.TestCase):
    """A chunk is handed the pack cell it lies in. The cell's middle is not the chunk's middle, so its ground comes
    with where it belongs; and where the pack has no cell, the cell next door is not handed out again."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.db = self.dir / "t.sqlite"
        conn = sqlite3.connect(self.db)
        conn.execute("CREATE TABLE chunks (cell_key TEXT PRIMARY KEY, lat REAL NOT NULL, lon REAL NOT NULL, payload_zlib BLOB NOT NULL)")
        self.gx, self.gz, self.clat, self.clon = world_pack.cell_of(33.5, -86.8)
        cell = {"roads": [{"id": "rd-1", "highway": "residential", "width_m": 8, "points": [[-100, 0], [100, 0]]}],
                "buildings": [], "zones": [],
                "elevation": {"subdivisions": 1, "is_real_dem": True, "base_asl_m": 100.0, "heights": [[0, 0], [0, 0]]}}
        conn.execute("INSERT INTO chunks VALUES (?, ?, ?, ?)",
                     (f"{self.gx}_{self.gz}", self.clat, self.clon, zlib.compress(json.dumps(cell).encode("utf-8"))))
        conn.commit()
        conn.close()
        self.addCleanup(megaworld_storage.release_pack, self.db)

    def at(self, east_m, south_m, olat, olon):
        """What a chunk whose middle is that far from the cell's middle is handed."""
        lat = self.clat - south_m / 111132.0
        lon = self.clon + east_m / (111412.0 * math.cos(math.radians(self.clat)))
        cx = (lon - olon) * 111412.0 * math.cos(math.radians(olat))
        cz = -(lat - olat) * 111132.0
        return megaworld_storage.lookup_world_pack_chunk(lat, lon, cx, cz, olat, olon, packs_dir=self.dir)

    def test_a_chunk_in_the_cell_gets_it_with_where_its_ground_belongs(self):
        olat = self.clat + 100.0 / 111132.0                                     # the anchor is 100 m north of the cell's middle
        olon = self.clon - 60.0 / (111412.0 * math.cos(math.radians(olat)))    # and 60 m west of it
        got = self.at(-60.0, -100.0, olat, olon)                               # the chunk round the anchor itself
        self.assertEqual(got["source"], "world_pack:t")
        self.assertAlmostEqual(got["elevation"]["cx"], 60.0, delta=0.5)
        self.assertAlmostEqual(got["elevation"]["cz"], 100.0, delta=0.5)
        self.assertAlmostEqual(got["roads"][0]["points"][0][0], -40.0, delta=0.5)   # the road moved with its cell
        self.assertAlmostEqual(got["roads"][0]["points"][0][1], 100.0, delta=0.5)

    def test_the_cell_next_door_is_not_handed_out_in_place_of_a_missing_one(self):
        olat, olon = self.clat, self.clon
        self.assertEqual(len(self.at(150.0, 150.0, olat, olon)["roads"]), 1)     # still inside the cell
        for east, south in ((200.0, 0.0), (0.0, 220.0), (-170.0, -170.0), (2000.0, 900.0)):
            got = self.at(east, south, olat, olon)               # the pack reaches here but has no cell: nothing is here
            self.assertTrue(got["empty_cell"], (east, south))
            self.assertEqual((got["roads"], got["buildings"], got["source"]), ([], [], "world_pack:t"))
        self.assertIsNone(self.at(9000.0, 0.0, olat, olon))      # beyond the pack's reach: not the pack's to say

    def test_an_empty_cell_is_level_ground_in_the_packs_own_grid(self):
        conn = sqlite3.connect(self.db)
        cell = {"roads": [], "buildings": [], "zones": [],
                "elevation": {"subdivisions": 2, "is_real_dem": True, "base_asl_m": 100.0,
                              "heights": [[1, 2, 3], [1, 2, 3], [1.5, 2.5, 3.5]]}}
        conn.execute("UPDATE chunks SET payload_zlib = ?", (zlib.compress(json.dumps(cell).encode("utf-8")),))
        conn.commit()
        conn.close()
        east = self.at(200.0, 30.0, self.clat, self.clon)["elevation"]           # the cell to the east of it
        self.assertEqual((east["cx"], east["cz"]), (320.0, 0.0))
        self.assertEqual(east["heights"], [[3.2, 3.2], [3.2, 3.2]])               # the level of the edge they share
        self.assertTrue(east["is_real_dem"])
        # The row to the south is not in step with this one (each row of cells is cut from its own latitude), so
        # the empty cell is put where the pack's grid has it, not a whole cell along from its neighbour.
        south = self.at(40.0, 250.0, self.clat, self.clon)["elevation"]
        _gx, _gz, lat, lon = world_pack.cell_of(self.clat - 250.0 / 111132.0, self.clon + 40.0 / (111412.0 * math.cos(math.radians(self.clat))))
        self.assertAlmostEqual(south["cx"], (lon - self.clon) * 111412.0 * math.cos(math.radians(self.clat)), places=1)
        self.assertAlmostEqual(south["cz"], 320.0, places=1)
        self.assertLessEqual(abs(south["cx"] - 40.0), 160.5)                      # the cell holds the point asked for
        self.assertEqual(south["heights"][0][0], 2.5)                             # the level of the edge they share
        far = self.at(1900.0, 0.0, self.clat, self.clon)["elevation"]
        self.assertEqual((far["cx"], far["heights"][0][0]), (1920.0, 2.2))        # further off: the cell's own mean


class GroundSpikes(unittest.TestCase):
    """The towers left in a city's elevation tiles are taken out of the ground; hills are not."""

    def test_a_tower_in_flat_ground_is_taken_out_with_the_dip_round_its_foot(self):
        rows = [[round(0.3 * math.sin(x * 0.7) + 0.2 * math.cos(z * 0.5), 1) for x in range(17)] for z in range(17)]
        calm = [list(r) for r in rows]
        for z, x, h in ((3, 8, 192.4), (2, 8, 165.2), (4, 8, 114.1), (3, 7, 102.9), (3, 9, 98.9), (1, 8, 101.5),
                        (2, 7, 90.3), (2, 9, 74.9), (3, 6, -11.3), (2, 10, -11.0), (6, 8, -13.0), (0, 8, 40.2)):
            rows[z][x] = h
        out, changed = megaworld_storage.despike_heights(rows)
        self.assertEqual(changed, 12)
        self.assertLess(max(max(r) for r in out), 1.0)
        self.assertGreater(min(min(r) for r in out), -1.0)
        self.assertEqual([out[10], out[16]], [calm[10], calm[16]])     # ground away from the tower is as it was
        self.assertEqual(megaworld_storage.despike_heights(calm), (calm, 0))

    def test_hills_and_a_ridge_are_left_as_they_are(self):
        slope = [[round(x * 9.0 + z * 4.0, 1) for x in range(17)] for z in range(17)]          # 45% and 20% grades
        self.assertEqual(megaworld_storage.despike_heights(slope)[1], 0)
        ridge = [[round(120.0 - abs(x - 8) * 10.0 + 6.0 * math.sin(z * 0.6), 1) for x in range(17)] for z in range(17)]
        self.assertEqual(megaworld_storage.despike_heights(ridge)[1], 0)

    def test_a_pack_cell_comes_out_with_clean_ground(self):
        rows = [[0.0] * 17 for _ in range(17)]
        rows[8][8], rows[8][9] = 150.0, 80.0
        cell = megaworld_storage._with_clean_ground({"elevation": {"is_real_dem": True, "heights": rows, "max_y_m": 150.0}})
        self.assertEqual((cell["elevation"]["max_y_m"], cell["elevation"]["despiked"]), (0.0, 2))
        made_up = {"elevation": {"is_real_dem": False, "heights": rows}}
        self.assertIs(megaworld_storage._with_clean_ground(made_up), made_up)


if __name__ == "__main__":
    unittest.main()

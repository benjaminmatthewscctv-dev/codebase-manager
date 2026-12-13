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
// the rules of the roads, the traffic, the people on foot and the town are files of their own, loaded before the viewer
['world-roads.js', 'world-traffic.js', 'world-people.js', 'world-town.js'].forEach((f) => require(require('path').join(require('path').dirname(process.argv[2]), f)));
const a = src.indexOf('  // ---- The rules of the town');
const b = src.indexOf('  // ---- Land and street objects read from the map');
if (a < 0 || b < a) throw new Error('the tested functions were not found in world.js');
const api = new Function(src.slice(a, b) + `; return { roadOneWay, trafficLaneOf, trafficPose, roadCentreLine, ribbonSides, pushRibbon, roadLaneLines, chunkRoadArrays,
  roadTopIndex, roadTopAt, standHeight,
  roadJunctions, lineRuns, roomSpot, pieceTagCard, nearestPiece,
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
// a side road that ends against the side of a main road (a T): both 10 m wide, with a yellow middle line
const teeRoads = [
  { id: 'main', highway: 'secondary', width_m: 10, points: [[0, 0], [50, 0], [100, 0]] },
  { id: 'side', highway: 'secondary', width_m: 10, points: [[50, 60], [50, 0]] },
];
const tee = api.chunkRoadArrays(teeRoads, flat);
// a wide road that ends against a narrow one: nothing of it may stick out past the far side of the narrow one
const wideOnNarrow = api.chunkRoadArrays([
  { id: 'lane', highway: 'residential', width_m: 7.8, points: [[0, 0], [50, 0], [100, 0]] },
  { id: 'avenue', highway: 'primary', width_m: 14, points: [[50, 60], [50, 0]] },
], flat);
// two roads that cross part of the way along both, and the same two when one of them is a bridge
const crossRoads = (more) => [
  { id: 'ew', highway: 'secondary', width_m: 10, points: [[0, 0], [100, 0]] },
  { id: 'ns', highway: 'secondary', width_m: 10, points: [[50, -50], [50, 50]], ...more },
];
const cross = api.chunkRoadArrays(crossRoads({}), flat);
// one street in two pieces, end to end in a straight line
const carriesOn = [
  { id: 'p1', highway: 'secondary', width_m: 10, points: [[0, 0], [50, 0]] },
  { id: 'p2', highway: 'secondary', width_m: 10, points: [[50, 0], [100, 0]] },
];
const onward = api.chunkRoadArrays(carriesOn, flat);
// each road stands at the height of the ground under it: the ground here rises to the east, so the side road's
// pavement stands higher than the main road's carriageway where it reaches round the corner to the west
const sloped = api.chunkRoadArrays(teeRoads, (x) => x * 0.1);
// ground that slopes across a road (8 m wide, 1.8 m of pavement each side): gently, and steeply
const across = (slope) => { const got = api.chunkRoadArrays([{ id: 'c', width_m: 8, points: [[0, 0], [100, 0]] }], (x, z) => z * slope);
  const hs = []; for (let i = 1; i < got.tar.pos.length; i += 3) hs.push(got.tar.pos[i]); return [Math.min(...hs), Math.max(...hs)]; };
const service = api.chunkRoadArrays([{ id: 's', highway: 'service', width_m: 5.6, points: [[0, 0], [60, 0]] }], flat);
const ys = []; for (let i = 1; i < hill.tar.pos.length; i += 3) ys.push(hill.tar.pos[i]);

// what is on a road stands on its top: the same road on ground that falls 5% across it, asked point by point
const r3 = (v) => (v === null ? null : Math.round(v * 1000) / 1000);
const standing = (() => {
  const ground = (x, z) => z * 0.05;
  const got = api.chunkRoadArrays([{ id: 'c', width_m: 8, points: [[0, 0], [100, 0]] }], ground);
  const index = api.roadTopIndex(got.tops);
  const at = (x, z) => ({ ground: r3(ground(x, z)), top: r3(api.roadTopAt(index, x, z)), stands: r3(api.standHeight(ground(x, z), [index], x, z)) });
  // how far the middle of each triangle of the carriageways drawn lies above what is said to be the top there
  const above = (roads, heightAt) => {
    const drawn = api.chunkRoadArrays(roads, heightAt), idx = api.roadTopIndex(drawn.tops);
    const gaps = tris(drawn.tar).map(([p, q, r]) => {
      const top = api.roadTopAt(idx, (p[0] + q[0] + r[0]) / 3, (p[2] + q[2] + r[2]) / 3);
      return top === null ? 99 : (p[1] + q[1] + r[1]) / 3 - top;
    });
    return [r3(Math.min(...gaps)), r3(Math.max(...gaps))];
  };
  const steep = api.roadTopIndex(api.chunkRoadArrays([{ id: 'c', width_m: 8, points: [[0, 0], [100, 0]] }], (x, z) => z * 0.5).tops);
  return {
    lowLane: at(50, -2), highLane: at(50, 2), lowPavement: at(50, -5), highPavement: at(50, 5.5), offTheRoad: at(50, -6.5),
    pastTheEnd: [at(-3, 0).top, at(-5, 0).top, at(-6.5, 0).top],
    farAway: r3(api.roadTopAt(index, 50, 400)),
    noRoads: r3(api.standHeight(1.25, [api.roadTopIndex([])], 3, 4)),
    groundOverTheRoad: r3(api.standHeight(2.5, [steep], 50, 5)),
    oneRoad: above([{ id: 'c', width_m: 8, points: [[0, 0], [100, 0]] }], ground),
    onAHill: above(teeRoads, (x) => x * 0.1),
    roundABend: above([bendRoad], (x, z) => x * 0.04 + z * 0.06),
    twoChunks: r3(api.standHeight(0, [api.roadTopIndex([]), index], 50, 0)),
  };
})();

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
  meets: {
    tee: api.roadJunctions(teeRoads).map((r) => ({ ends: r.ends, cuts: r.cuts })),
    cross: api.roadJunctions(crossRoads({})).map((r) => r.cuts),
    bridge: api.roadJunctions(crossRoads({ bridge: true })).map((r) => r.cuts),
    onward: api.roadJunctions(carriesOn).map((r) => ({ arms: r.ends.map((e) => e && e.arms), cuts: r.cuts })),
    alone: api.roadJunctions([{ id: 'x', width_m: 8, points: [[0, 0], [40, 0]] }])[0].ends,
  },
  tee: {
    // the yellow line of each road: there along it, gone inside the junction
    mainLine: [under(tee.mid, 20, 0), under(tee.mid, 50, 0), under(tee.mid, 80, 0)],
    sideLine: [under(tee.mid, 50, 30), under(tee.mid, 50, 4)],
    carriageway: under(tee.tar, 50, 2) && under(tee.tar, 50, 30) && under(tee.tar, 20, 0),
  },
  wideOnNarrow: {
    pastTheFarKerb: under(wideOnNarrow.tar, 50, -5.5),          // 3.9 m to the kerb of the narrow road
    pavementPastIt: under(wideOnNarrow.bed, 50, -7.5),          // 5.7 m to the far edge of its pavement
    mouth: under(wideOnNarrow.tar, 44, 5) && under(wideOnNarrow.tar, 56, 5),
  },
  cross: { lines: [under(cross.mid, 20, 0), under(cross.mid, 50, 0), under(cross.mid, 50, -30), under(cross.mid, 50, 3)] },
  onward: { line: [under(onward.mid, 25, 0), under(onward.mid, 50, 0), under(onward.mid, 75, 0)] },
  sloped: (() => {
    const top = (m, x, z) => Math.max(...tris(m).filter(([p, q, r]) => under({ pos: [...p, ...q, ...r], idx: [0, 1, 2] }, x, z)).map((t) => Math.max(t[0][1], t[1][1], t[2][1])));
    // by the kerb of the main road, in the mouth of the side road
    return { sidePavement: top(sloped.bed, 44.5, 4.5), mainCarriageway: top(sloped.tar, 44.5, 4.5) };
  })(),
  across: { gentle: across(0.05), steep: across(0.5) },
  service: { kerb: under(service.bed, 30, 3.2), noPavement: under(service.bed, 30, 3.6) },
  standing,
  runs: api.lineRuns([[0, 0], [10, 0], [20, 0], [30, 0]], [0, 1, 2, 3], [[8, 12], [29, 30]]),
  room: {
    inside: api.roomSpot({ x: 100, z: 200, w: 14, d: 12 }, { dx: 3, dz: -2, x: -5, z: 9 }),
    outside: api.roomSpot({ x: 100, z: 200, w: 14, d: 12 }, { dx: 9, dz: 0 }),
    noPlaceInside: api.roomSpot({ x: 100, z: 200, w: 14, d: 12 }, { x: 102, z: 203 }),
    noPlaceOutside: api.roomSpot({ x: 100, z: 200, w: 14, d: 12 }, { x: 40, z: 203 }),
  },
  tag: (() => {
    const tag = { kind: 'sectional_sofa', label: 'Plush L-Sectional Lounge Sofa', emoji: 'S', what: 'Seats four.', where: 'Facing the room.', rules: ['Stands free.', 'Keep 0.9 m clear in front.'] };
    const catalog = { sectional_sofa: { kind: 'sectional_sofa', label: tag.label, tag }, sofa: { kind: 'sectional_sofa', label: 'Sofa', tag } };
    const spots = [{ x: 0, z: 0, it: { id: 'a' } }, { x: 3, z: 0, it: { id: 'b' } }, { x: 9, z: 9, it: { id: 'c' } }];
    return {
      placed: api.pieceTagCard({ kind: 'sectional_sofa', label: 'Leather Reading Lounge', by: 'Atlas' }, catalog),
      plain: api.pieceTagCard({ kind: 'sectional_sofa', label: tag.label }, catalog),
      quickPick: api.pieceTagCard({ kind: 'sofa', mesh_kind: 'sectional_sofa', placed_by: 'Owner' }, catalog),
      kindOnly: api.pieceTagCard({ kind: 'sectional_sofa' }, catalog),
      unknown: api.pieceTagCard({ kind: 'hover_throne' }, catalog),
      nothing: api.pieceTagCard(null, catalog),
      near: (api.nearestPiece(spots, 2.2, 0.3, 2.4) || { it: {} }).it.id,
      tie: (api.nearestPiece(spots, 0.4, 0, 2.4) || { it: {} }).it.id,
      tooFar: api.nearestPiece(spots, 6, 5, 2.4),
    };
  })(),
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

    def test_where_roads_meet_is_worked_out_before_they_are_drawn(self):
        meets = self.out["meets"]
        main, side = meets["tee"]
        self.assertEqual(main["ends"], [None, None])                     # the main road runs on past
        self.assertEqual(side["ends"], [None, {"arms": 3, "half": 5, "verge": 1.8}])
        self.assertEqual(side["cuts"], [[60 - 6.2, 60]])                 # its lines stop short of the main road
        self.assertEqual(main["cuts"], [[50 - 6.2, 50 + 6.2]])
        self.assertEqual(meets["cross"], [[[43.8, 56.2]], [[43.8, 56.2]]])
        self.assertEqual(meets["bridge"], [[], []])                      # a bridge goes over: nothing meets
        self.assertEqual(meets["onward"], [{"arms": [None, 2], "cuts": []}, {"arms": [2, None], "cuts": []}])
        self.assertEqual(meets["alone"], [None, None])

    def test_the_painted_lines_stop_at_a_junction_and_run_on_where_a_street_carries_on(self):
        self.assertEqual(self.out["tee"]["mainLine"], [True, False, True])
        self.assertEqual(self.out["tee"]["sideLine"], [True, False])
        self.assertTrue(self.out["tee"]["carriageway"])                  # the tarmac itself has no gap
        self.assertEqual(self.out["cross"]["lines"], [True, False, True, False])
        self.assertEqual(self.out["onward"]["line"], [True, True, True])
        runs = self.out["runs"]
        self.assertEqual([r["line"][0][0] for r in runs], [0, 12])
        self.assertEqual([r["line"][-1][0] for r in runs], [8, 29])
        self.assertEqual(runs[1]["ys"], [1.2, 2, 2.9])                   # the heights are carried along with it

    def test_a_wide_road_does_not_bulge_out_past_a_narrow_one_it_ends_on(self):
        got = self.out["wideOnNarrow"]
        self.assertEqual((got["pastTheFarKerb"], got["pavementPastIt"]), (False, False))
        self.assertTrue(got["mouth"])                                    # and it is still all there where they meet

    def test_pavement_is_never_drawn_over_a_carriageway(self):
        # Where two roads meet on a slope the pavement of one does stand higher than the carriageway of the other:
        sloped = self.out["sloped"]
        self.assertGreater(sloped["sidePavement"], sloped["mainCarriageway"])
        # so it is not left to their heights. Carriageways are drawn first and mark the pixels they fill; pavement
        # is drawn after them and leaves those pixels alone.
        self.assertIn("tar.stencilWrite = true; tar.stencilRef = 1; tar.stencilFunc = THREE.AlwaysStencilFunc; tar.stencilZPass = THREE.ReplaceStencilOp;", self.src)
        self.assertIn("bed.stencilWrite = true; bed.stencilRef = 1; bed.stencilFunc = THREE.NotEqualStencilFunc;", self.src)
        self.assertIn("const ROAD_DRAW_ORDER = { tar: 1, bed: 2, mid: 3, lanes: 3 };", self.src)
        self.assertIn("mesh.renderOrder = ROAD_DRAW_ORDER[k];", self.src)

    def test_where_the_ground_slopes_across_a_road_no_grass_lies_over_its_edge(self):
        # the road stands at the highest ground across its width (5.8 m to each side: 0.29 m up on a 5% slope)
        low, high = self.out["across"]["gentle"]
        self.assertAlmostEqual(low, 0.29 + 0.205, places=3)
        self.assertAlmostEqual(high, 0.29 + 0.205, places=3)
        # but never more than 0.6 m above the ground under its middle, which the sides of the pavement cover
        low, high = self.out["across"]["steep"]
        self.assertAlmostEqual(high, 0.6 + 0.205, places=3)
        self.assertIn("pushRibbon(bed, line, ys, half + verge, ROAD_BED_LIFT_M, 0.75, capBed);", self.src)
        self.assertIn("const ROAD_BED_LIFT_M = 0.17;", self.src)

    def test_what_is_on_a_road_stands_on_its_top_and_not_on_the_ground_under_it(self):
        # Ground that falls 5% across an 8 m road: the road stands level at the highest ground across it (0.29),
        # so on its low side the ground is well under it. A car or a walker put at the height of the ground there
        # is seen sunk into the road (0.6 m in the low lane, 0.7 m on the low pavement).
        s = self.out["standing"]
        self.assertEqual(s["lowLane"], {"ground": -0.1, "top": 0.495, "stands": 0.495})
        self.assertEqual(s["highLane"], {"ground": 0.1, "top": 0.495, "stands": 0.495})
        self.assertEqual(s["lowPavement"], {"ground": -0.25, "top": 0.46, "stands": 0.46})
        self.assertEqual(s["highPavement"], {"ground": 0.275, "top": 0.46, "stands": 0.46})
        self.assertEqual(s["offTheRoad"], {"ground": -0.325, "top": None, "stands": -0.325})
        # the round patch that closes a dead end: carriageway, then pavement, then nothing
        self.assertEqual(s["pastTheEnd"], [0.495, 0.46, None])
        self.assertEqual((s["farAway"], s["noRoads"], s["twoChunks"]), (None, 1.25, 0.495))
        # where steep ground stands over the road's edge, what is there stands on the ground
        self.assertEqual(s["groundOverTheRoad"], 2.5)

    def test_the_top_that_is_stood_on_is_the_carriageway_that_is_drawn(self):
        # the middle of every triangle of the carriageways drawn, against the top that is given there: one road
        # is exactly its own top; where roads lie over one another the top is the highest, never under any of them
        s = self.out["standing"]
        self.assertEqual(s["oneRoad"], [0, 0])
        for name in ("onAHill", "roundABend"):
            low, high = s[name]
            self.assertLessEqual(high, 0.001, name)
            self.assertGreater(low, -1.5, name)

    def test_a_service_road_has_a_kerb_and_no_pavement(self):
        self.assertEqual(self.out["service"], {"kerb": True, "noPavement": False})

    def test_two_towns_are_never_drawn_on_one_another(self):
        # The browser keeps chunks from before; the PC says where the town is now. Chunks drawn for another place
        # are taken down when it does, and one that arrives late for a place the view has left is not drawn.
        self.assertIn("if (wData.geo_anchor) setGeoAnchor(wData.geo_anchor);", self.src)
        self.assertIn("const stale = Object.keys(world.loadedChunks || {}).some((ck) => !ck.startsWith(`${now}_`));", self.src)
        self.assertIn("if (!chunkIsForHere(chk)) continue;", self.src)
        self.assertIn("const ck = `${place}_${cx}_${cz}`;", self.src)

    # ---- furniture
    def test_furniture_is_drawn_inside_its_building_as_the_building_stands_in_the_view(self):
        room = self.out["room"]
        self.assertEqual(room["inside"], [103, 198])                     # from the building, not from where it was saved
        self.assertIsNone(room["outside"])
        self.assertEqual(room["noPlaceInside"], [102, 203])
        self.assertIsNone(room["noPlaceOutside"])
        self.assertIn("const room = interiorSpaceDrawn(sid);", self.src)
        self.assertIn("if (!world.earthFlyActive) {\n      const v = VENUES.find((x) => x.id === sid);", self.src)
        self.assertNotIn("items.forEach((it) => world.decorGroup.add(buildDetailedInteriorMesh(it)));", self.src)

    def test_the_tag_a_piece_carries_is_shown_to_whoever_looks_at_it(self):
        tag = self.out["tag"]
        placed = tag["placed"]
        self.assertEqual(placed["title"], "S Plush L-Sectional Lounge Sofa")
        self.assertEqual(placed["name"], "Leather Reading Lounge")              # this piece's own name
        self.assertEqual((placed["what"], placed["where"]), ("Seats four.", "Facing the room."))
        self.assertEqual(placed["rules"], ["Stands free.", "Keep 0.9 m clear in front."])
        self.assertEqual(placed["by"], "Atlas")
        self.assertEqual(tag["plain"]["name"], "")                              # not named: only what it is
        self.assertEqual(tag["quickPick"]["what"], "Seats four.")               # found by the piece it stands for
        self.assertEqual(tag["quickPick"]["by"], "Owner")
        self.assertEqual(tag["kindOnly"]["rules"], placed["rules"])             # a kind chosen, before it is placed
        self.assertIsNone(tag["unknown"])
        self.assertIsNone(tag["nothing"])
        self.assertEqual((tag["near"], tag["tie"]), ("b", "a"))                 # the piece that was walked up to
        self.assertIsNone(tag["tooFar"])
        # it is shown for a piece that is tapped, for one that is walked up to, and for a kind chosen in the strip;
        # what an agent wrote on a piece is put on the page as text, never as markup
        self.assertIn("mesh.userData.piece = it;", self.src)
        self.assertIn("tapForPieceTag(e.clientX, e.clientY);", self.src)
        self.assertIn("tapForPieceTag(up.clientX, up.clientY);", self.src)
        self.assertIn("decorKind.addEventListener('change', () => showPieceTag({ kind: decorKind.value }, true));", self.src)
        self.assertIn("nearestPiece((world.decorSpots || []).filter((s) => s.sid === world.insideBuilding.id), cam.x, cam.z, 2.4)", self.src)
        a = self.src.index("  function showPieceTag(it, pinned) {")
        body = self.src[a:self.src.index("  function pieceAtPointer(", a)]
        self.assertNotIn("innerHTML", body)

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

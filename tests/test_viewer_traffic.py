"""The rules moving cars keep in the 3D viewer (`web/world.js`, above `textHash`).

The viewer's own functions are cut out of the script and run in Node on chunks the manager makes: the roads of
the loaded chunks become one network, cars start spread along it, keep to the right-hand lane of the way they are
going, go on from one road (and one chunk) to the next, and keep their distance."""
import json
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
from cbm import earth_stream, megaworld_storage  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")

RUNNER = r"""
const fs = require('fs');
const src = fs.readFileSync(process.argv[2], 'utf8');
// the rules of the roads, the traffic, the people on foot and the town are files of their own, loaded before the viewer
['world-roads.js', 'world-traffic.js', 'world-people.js', 'world-town.js', 'world-ground.js'].forEach((f) => require(require('path').join(require('path').dirname(process.argv[2]), f)));
const a = src.indexOf('  // ---- The rules of the town');
const b = src.indexOf('  function buildVehicleMesh(');
if (a < 0 || b < a) throw new Error('the traffic functions were not found in world.js');
const api = new Function(src.slice(a, b) + `; return { clipLineToBox, trafficLaneOf, trafficAddLane, trafficExits, trafficPose,
  trafficStep, trafficRoomAhead, trafficDrive, trafficAway, planChunkTraffic, TRAFFIC_PER_CHUNK };`)();
const chunks = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
let seed = 12345;
const rand = () => { seed = (Math.imul(seed, 1103515245) + 12345) >>> 0; return seed / 4294967296; };

function load() {
  const net = { lanes: [], cells: null }, cars = [];
  chunks.forEach((chunk) => {
    const lanes = (chunk.roads || []).map((rd) => api.trafficLaneOf(chunk, rd)).filter(Boolean);
    lanes.forEach((lane) => api.trafficAddLane(net, lane));
    cars.push(...api.planChunkTraffic(lanes, 160 - cars.length));
  });
  return { net, cars };
}
// How far a point is from a lane's line, and on which side of the way a car is going (+ is its right).
function offLine(lane, pose) {
  let best = null;
  for (let i = 0; i + 1 < lane.pts.length; i++) {
    const [ax, az] = lane.pts[i], [bx, bz] = lane.pts[i + 1];
    const len2 = (bx - ax) ** 2 + (bz - az) ** 2 || 1;
    const t = Math.max(0, Math.min(1, ((pose.x - ax) * (bx - ax) + (pose.z - az) * (bz - az)) / len2));
    const qx = ax + (bx - ax) * t, qz = az + (bz - az) * t;
    const d = Math.hypot(pose.x - qx, pose.z - qz);
    if (!best || d < best.d) best = { d, qx, qz };
  }
  return { d: best.d, right: (pose.x - best.qx) * -pose.hz + (pose.z - best.qz) * pose.hx };
}

const { net, cars } = load();
const again = load();
const start = cars.map((c) => ({ id: c.id, x: c.px, z: c.pz, dir: c.dir }));
const out = {
  chunks: chunks.length, lanes: net.lanes.length, cars: cars.length,
  same: JSON.stringify(start) === JSON.stringify(again.cars.map((c) => ({ id: c.id, x: c.px, z: c.pz, dir: c.dir }))),
  perChunkMax: Math.max(...chunks.map((ch) => cars.filter((c) => c.home === ch.chunk_key).length)),
  atStart: cars.filter((c) => Math.hypot(c.px - c.lane.pts[0][0], c.pz - c.lane.pts[0][1]) < 6).length,
  bothWays: [cars.filter((c) => c.dir > 0).length, cars.filter((c) => c.dir < 0).length],
  wrongSide: 0, offRoad: 0, tooClose: 0, minGap: 1e9, looked: 0, leftChunk: 0, turned: 0, turnedBack: 0, stuck: 0, leftTown: 0, pulledOut: 0,
};
const r2 = (v) => Math.round(v * 100) / 100;
const xs = start.map((p) => p.x), zs = start.map((p) => p.z);
out.spread = [Math.max(...xs) - Math.min(...xs), Math.max(...zs) - Math.min(...zs)];
// nearest neighbour at the start: cars are not in heaps
out.nearest = Math.min(...start.map((p, i) => Math.min(...start.map((q, j) => (i === j ? 1e9 : Math.hypot(p.x - q.x, p.z - q.z))))));

// Drive every car for four minutes, a tenth of a second at a time.
const moved = cars.map(() => 0);
for (let step = 0; step < 2400; step++) {
  cars.forEach((c, i) => {
    // (a car that has driven out of the town is away for a while, then comes in again along the edge)
    if (c.off) { api.trafficAway(net, c, 0.1, rand, cars); return; }
    const x0 = c.px, z0 = c.pz;
    const pose = api.trafficDrive(net, c, cars, 0.1, rand);
    if (c.off) { out.leftTown++; return; }
    moved[i] += Math.hypot(pose.x - x0, pose.z - z0);
    if (Math.hypot(c.ox, c.oz) > 0.15 || c.arc) return;    // coming round a turn at a junction
    out.looked++;
    const o = offLine(c.lane, pose);
    if (o.d > c.lane.width / 2 + 0.05) out.offRoad++;
    if ((c.shift || 0) < -0.05) { out.pulledOut++; if (o.right < -0.6) out.wrongSide++; }   // out round something standing at the kerb
    else if (o.right < 0.9) out.wrongSide++;
  });
  for (let i = 0; i < cars.length; i++) for (let j = i + 1; j < cars.length; j++) {
    const p = cars[i], q = cars[j];
    // (two lanes going the same way are side by side: only cars in the same one are behind each other)
    if (p.off || q.off || p.arc || q.arc || p.lane !== q.lane || p.dir !== q.dir || (p.laneIdx || 0) !== (q.laneIdx || 0) || Math.hypot(p.ox, p.oz) > 0.15 || Math.hypot(q.ox, q.oz) > 0.15) continue;
    if (Math.abs((p.shift || 0) - (q.shift || 0)) > 1.8) continue;   // one of them is going round the other, which stands at the kerb
    const g = Math.abs(p.d - q.d) - ((p.long || 0) + (q.long || 0)) / 2;   // (a bus is longer than a car)
    if (g < out.minGap) { out.minGap = g; out.minGapOf = [p.id, p.kind, r2(p.shift || 0), p.stop && p.stop.kind, q.id, q.kind, r2(q.shift || 0), q.stop && q.stop.kind]; }
    if (g < 4.8) out.tooClose++;                            // a car is 4.6 m long
  }
}
out.leftChunk = cars.filter((c) => c.lane.chunkKey !== c.home).length;
out.turned = cars.filter((c) => (c.turns || 0) > 0).length;
out.turnedBack = cars.reduce((s, c) => s + (c.turnsBack || 0), 0);
out.stuck = moved.filter((m) => m < 300).length;
out.slowest = cars.map((c, i) => [Math.round(moved[i]), c.id, c.kind, c.off, c.away, c.stop && c.stop.kind, c.stop && c.stop.phase, r2(c.speed), c.lane.hw]).sort((a, b) => a[0] - b[0]).slice(0, 6);
out.kinds = cars.reduce((n, c) => { n[c.kind] = (n[c.kind] || 0) + 1; return n; }, {});

// A side road that ends on the middle of a main road, with no point of the main road there: the two are joined.
const tNet = { lanes: [], cells: null };
const one = { chunk_key: 't', source: 'world_pack:t' };
const main = api.trafficLaneOf(one, { id: 'main', highway: 'secondary', width_m: 10, points: [[0, 0], [200, 0]] });
const side = api.trafficLaneOf(one, { id: 'side', highway: 'residential', width_m: 8, points: [[80, 90], [80, 1.5]] });
const cross = api.trafficLaneOf(one, { id: 'cross', highway: 'residential', width_m: 8, points: [[150, -60], [150, 60]] });
const path = api.trafficLaneOf(one, { id: 'path', highway: 'footway', width_m: 3, points: [[0, 5], [200, 5]] });
[main, side, cross].forEach((l) => api.trafficAddLane(tNet, l));
out.junction = {
  footway: path === null,
  mainPoints: main.pts.map((p) => Math.round(p[0])),
  fromSide: api.trafficExits(tNet, side, side.pts.length - 1).map((w) => w.lane.id + (w.dir > 0 ? '+' : '-')).sort(),
  atCross: api.trafficExits(tNet, cross, 1).map((w) => w.lane.id + (w.dir > 0 ? '+' : '-')).sort(),
};
// a road that runs on past a chunk is cut at the chunk's edge
out.clip = api.clipLineToBox([[-500, 10], [0, 10], [500, 10]], -160, -160, 160, 160);
// the car coming to the end of the side road goes onto the main road, in its right-hand lane, facing along it
const car = { id: 'x', lane: side, d: side.total - 0.5, dir: 1, laneIdx: 0, speed: 5, pace: 1, ox: 0, oz: 0 };
api.trafficStep(tNet, car, 1.0, () => 0.3);
const after = api.trafficPose({ ...car, ox: 0, oz: 0 });
out.turnOnto = { lane: car.lane.id, right: offLine(car.lane, after).right, swing: Math.hypot(car.ox, car.oz) };
// at a dead end it turns round
const dead = { id: 'y', lane: side, d: 0.5, dir: -1, laneIdx: 0, speed: 5, pace: 1, ox: 0, oz: 0 };
api.trafficStep(tNet, dead, 1.0, () => 0.3);
out.deadEnd = { lane: dead.lane.id, dir: dead.dir };
// giving way: [the lower id waits for the higher, the higher for the lower crossing ahead, for an oncoming car, for one stopped ahead]
const A = { id: 'a', px: 0, pz: 0, hx: 0, hz: 1 }, B = { id: 'b', px: -6, pz: 6, hx: 1, hz: 0 };
const oncoming = { id: 'a0', px: 2, pz: 8, hx: 0, hz: -1 }, behind = { id: 'z', px: 0, pz: -6, hx: 0, hz: 1 };
out.room = [api.trafficRoomAhead(A, [A, B]), api.trafficRoomAhead(B, [A, B]), api.trafficRoomAhead(A, [A, oncoming]),
  api.trafficRoomAhead(behind, [A, behind]), api.trafficRoomAhead(A, [A, behind])];
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "needs Node to run the viewer's own code")
class ViewerTraffic(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.td = tempfile.TemporaryDirectory()
        td = Path(cls.td.name)
        with mock.patch.object(megaworld_storage, "WORLD_PACKS_DIR", td / "none"), \
                mock.patch.object(earth_stream, "CHUNKS_DIR", td / "chunks"), \
                mock.patch.object(earth_stream, "TILES_DIR", td / "tiles"), \
                mock.patch.object(earth_stream, "ENRICH_FILE", td / "enrich.json"):
            earth_stream._enrich_loaded = False
            earth_stream._enrichments = {"chunks": {}, "queue": []}
            world = {"geo_anchor": {"origin_lat": 25.765, "origin_lon": -80.1918, "city": "Miami, FL",
                                    "sector_id": "us-fl-mia"}, "buildings": [], "city_props": []}
            # the nine chunks the viewer loads round the camera
            chunks = [earth_stream.stream_chunk(world, ix=ix, iz=iz, live_osm=False)
                      for ix in (1, 2, 3) for iz in (0, 1, 2)]
        (td / "chunks.json").write_text(json.dumps(chunks), encoding="utf-8")
        (td / "run.js").write_text(RUNNER, encoding="utf-8")
        done = subprocess.run([NODE, str(td / "run.js"), str(ROOT / "web" / "world.js"), str(td / "chunks.json")],
                              capture_output=True, text=True, timeout=180)
        cls.err = done.stderr
        cls.got = json.loads(done.stdout) if done.returncode == 0 else None
        if cls.got and '-v' in sys.argv:
            print({k: v for k, v in cls.got.items() if not isinstance(v, dict)})

    @classmethod
    def tearDownClass(cls):
        cls.td.cleanup()

    def setUp(self):
        self.assertIsNotNone(self.got, self.err)

    def test_a_chunk_starts_with_a_few_cars_the_same_every_time(self):
        self.assertGreaterEqual(self.got["cars"], 30)
        self.assertLessEqual(self.got["cars"], 160)
        self.assertLessEqual(self.got["perChunkMax"], 12)
        self.assertTrue(self.got["same"])

    def test_cars_start_spread_out_and_not_at_the_start_of_their_roads(self):
        self.assertLessEqual(self.got["atStart"], self.got["cars"] * 0.05)
        self.assertGreater(min(self.got["spread"]), 700.0)                    # over all nine chunks
        self.assertGreater(self.got["nearest"], 5.0)                          # no two on one spot
        self.assertGreater(min(self.got["bothWays"]), self.got["cars"] * 0.25)

    def test_a_car_keeps_to_the_right_hand_lane_and_on_the_road(self):
        self.assertGreater(self.got["looked"], 50000)
        self.assertEqual((self.got["wrongSide"], self.got["offRoad"]), (0, 0))

    def test_cars_going_the_same_way_keep_their_distance(self):
        self.assertEqual(self.got["tooClose"], 0, self.got["minGap"])

    def test_cars_go_on_into_the_next_chunk_and_turn_at_crossings(self):
        self.assertGreater(self.got["leftChunk"], self.got["cars"] * 0.3)
        self.assertGreater(self.got["turned"], self.got["cars"] * 0.5)
        self.assertEqual(self.got["stuck"], 0)                                # four minutes on, every car has driven a long way

    def test_roads_that_meet_are_joined_and_footpaths_are_not_driven_on(self):
        j = self.got["junction"]
        self.assertTrue(j["footway"])
        self.assertEqual(j["mainPoints"], [0, 80, 150, 200])                  # a point where each road meets it
        self.assertEqual(j["fromSide"], ["t_main+", "t_main-"])
        self.assertEqual(j["atCross"], ["t_main+", "t_main-"])
        self.assertEqual(self.got["clip"], [[-160, 10], [0, 10], [160, 10]])

    def test_a_car_turns_onto_the_next_road_into_its_right_hand_lane(self):
        t = self.got["turnOnto"]
        self.assertEqual(t["lane"], "t_main")
        self.assertGreater(t["right"], 0.9)
        self.assertGreater(t["swing"], 0.5)                                   # it swings across, it does not jump
        self.assertEqual(self.got["deadEnd"], {"lane": "t_side", "dir": 1})

    def test_who_waits_for_whom(self):
        room = self.got["room"]
        self.assertEqual([room[0], room[1], room[2], room[4]], [1, 0, 1, 1])
        self.assertLess(room[3], 0.05)                                        # stopped behind the car in front


if __name__ == "__main__":
    unittest.main()

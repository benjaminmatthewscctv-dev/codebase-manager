"""A town that keeps going in the 3D viewer (`web/world.js`, "A town that keeps going").

The viewer's own functions are cut out of the script and run in Node on chunks the manager makes. Opening the view
is not a starting line: cars and people are already on their way, how many are out follows the town's own hour,
time nobody was looking is made up, drivers stop for people, and passers-by keep to the pavement and cross the
road when it is clear."""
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
const api = new Function(src.slice(a, b) + `; return { trafficLaneOf, trafficAddLane, trafficPose, trafficStep, trafficDrive, trafficAway, trafficEnter, trafficEntries, trafficSignalAt, signalPhase, signalFor, laneStops, laneAddStop, trafficSirens, trafficOnCall, trafficRooms, trafficArcPose, cityWet,
  trafficRoomForPeople, planChunkTraffic, startChunkTraffic, trafficRunOn, cityHourAt, cityShares, cityLightsOn, cityRollCall, cityLook, cityDaylight,
  cityCatchUp, planChunkPassers, startChunkPassers, passerStep, passerPose, passerEdge, passerMayCross, passersToMind,
  CITY_CATCH_UP_S, PASSER_MAX, PASSER_PER_CHUNK };`)();
const chunks = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
const dice = (seed) => () => { seed = (Math.imul(seed, 1103515245) + 12345) >>> 0; return seed / 4294967296; };

function load(seed, share) {
  // the chunks as the viewer loads them: each one's cars and people start as they are first seen
  const net = { lanes: [], cells: null }, cars = [], feet = [], line = [], rand = dice(seed);
  chunks.forEach((chunk) => {
    const lanes = (chunk.roads || []).map((rd) => api.trafficLaneOf(chunk, rd)).filter(Boolean);
    lanes.forEach((lane) => api.trafficAddLane(net, lane));
    line.push(...api.planChunkTraffic(lanes, 160 - line.length).map((c) => ({ id: c.id, x: c.px, z: c.pz })));
    cars.push(...api.startChunkTraffic(net, lanes, 160 - cars.length, { rand, share, cars, feet }));
    feet.push(...api.startChunkPassers(net, lanes, api.PASSER_MAX - feet.length, { rand, share }));
  });
  return { net, cars, feet, line, rand };
}
// How far a point is from a lane's middle line, and on which side of the way somebody is going (+ is their right).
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
const out = {};

// ---- the hour
const noon = Date.UTC(2026, 0, 1, 12, 0, 0);
out.hours = [api.cityHourAt(noon, 0), api.cityHourAt(noon, -118.25), api.cityHourAt(noon, 150), api.cityHourAt(noon + 13 * 3600000, 0)];
out.shares = { night: api.cityShares(3), rush: api.cityShares(8), lunch: api.cityShares(12.5), evening: api.cityShares(17), late: api.cityShares(23.5) };
out.sharesInRange = Array.from({ length: 96 }, (_, i) => api.cityShares(i / 4)).every((s) => s.cars > 0 && s.cars <= 1 && s.feet > 0 && s.feet <= 1);
out.lamps = ['clear', 'overcast', 'sunset', 'night', 'rain'].map((w) => api.cityLightsOn(w));

// ---- day and night
const r2 = (v) => Math.round(v * 100) / 100;
const seen = (weather, hour) => {
  const l = api.cityLook(weather, hour);
  return { day: r2(l.day), glow: r2(l.glow), lamps: l.lamps, headLamps: l.headLamps, windows: r2(l.windows), stars: r2(l.stars), moon: l.sun.moon,
    top: l.sky[0], horizon: l.sky[3], light: r2(l.sun.intensity), east: r2(l.sun.dir[0]), up: r2(l.sun.dir[1]), south: r2(l.sun.dir[2]), high: r2(l.sun.high) };
};
out.look = {
  noon: seen('clear', 12), morning: seen('clear', 8), sunrise: seen('clear', 6), sunset: seen('clear', 18), evening: seen('clear', 20), small: seen('clear', 2),
  rainNoon: seen('rain', 12), rainNight: seen('rain', 1), cloudNoon: seen('overcast', 12),
  pinnedNight: seen('night', 12), pinnedSunset: seen('sunset', 3),
  carLamps: [api.cityLightsOn('clear', 12), api.cityLightsOn('clear', 21), api.cityLightsOn('rain', 12), api.cityLightsOn('clear', 18)],
};
const everyQuarter = Array.from({ length: 97 }, (_, i) => api.cityLook('clear', i / 4));
out.look.sound = everyQuarter.every((l) => l.sky.every((c) => /^#[0-9a-f]{6}$/.test(c)) && /^#[0-9a-f]{6}$/.test(l.sun.color) && /^#[0-9a-f]{6}$/.test(l.fog.color)
  && Math.abs(Math.hypot(...l.sun.dir) - 1) < 1e-9 && l.sun.dir[1] >= 0.35 && l.windows >= 0 && l.windows <= 1 && l.stars >= 0 && l.stars <= 1
  && l.sun.intensity >= 0.44 && l.sun.intensity <= 1.33 && l.fog.density > 0.001 && l.fog.density < 0.004);
out.look.biggestStep = r2(Math.max(...everyQuarter.slice(1).map((l, i) => Math.abs(l.day - everyQuarter[i].day))));
out.look.lampHours = [everyQuarter.findIndex((l) => !l.lamps) / 4, (everyQuarter.length - 1 - everyQuarter.slice().reverse().findIndex((l) => !l.lamps)) / 4];
out.look.sameAtMidnight = JSON.stringify(api.cityLook('clear', 0)) === JSON.stringify(api.cityLook('clear', 24));

// ---- how the town is first seen
const one = load(11, 1), two = load(999, 1);
const sameSpot = (p, q) => p.filter((c, i) => Math.hypot(c.px - q[i].px, c.pz - q[i].pz) < 1).length;
out.start = {
  cars: one.cars.length, sameCarsEveryTime: one.cars.map((c) => c.id).join() === two.cars.map((c) => c.id).join(),
  whereAnotherOpeningHadThem: sameSpot(one.cars, two.cars),
  onTheStartingLine: one.cars.filter((c, i) => Math.hypot(c.px - one.line[i].x, c.pz - one.line[i].z) < 1).length,
  nearest: Math.min(...one.cars.map((p, i) => Math.min(...one.cars.map((q, j) => (i === j ? 1e9 : Math.hypot(p.px - q.px, p.pz - q.pz)))))),
  offRoad: one.cars.filter((c) => offLine(c.lane, api.trafficPose(c)).d > c.lane.width / 2 + 0.05).length,
  wrongSide: one.cars.filter((c) => offLine(c.lane, api.trafficPose(c)).right < 0.9).length,
  moving: one.cars.filter((c) => c.speed > 3).length, allOut: one.cars.every((c) => !c.off),
};
const quiet = load(11, 0.3);
out.start.outAtAQuietHour = quiet.cars.filter((c) => !c.off).length;
out.start.feetOutAtAQuietHour = quiet.feet.filter((p) => !p.off).length;

// ---- a driver and somebody in the road: one straight street, a car coming along it
const tChunk = { chunk_key: 't', source: 'world_pack:t' };
function street() {
  const net = { lanes: [], cells: null };
  const main = api.trafficLaneOf(tChunk, { id: 'main', highway: 'secondary', width_m: 10, points: [[0, 0], [400, 0]] });
  api.trafficAddLane(net, main);
  const car = { id: 'c', lane: main, d: 20, dir: 1, laneIdx: 0, pace: 1, speed: main.speed, held: 0, ox: 0, oz: 0 };
  const pose = api.trafficPose(car);
  Object.assign(car, { px: pose.x, pz: pose.z, hx: pose.hx, hz: pose.hz });
  return { net, main, car, laneZ: pose.z };
}
function drive(s, people, seconds) {
  let nearest = 1e9, slowest = 1e9, braked = false, yielded = false;
  for (let t = 0; t < seconds; t += 0.05) {
    api.trafficDrive(s.net, s.car, [s.car], 0.05, () => 0.5, people);
    people.forEach((p) => { nearest = Math.min(nearest, Math.hypot(p.x - s.car.px, p.z - s.car.pz)); });
    slowest = Math.min(slowest, s.car.speed); braked = braked || !!s.car.braking; yielded = yielded || !!s.car.yielding;
  }
  return { nearest, slowest, braked, yielded, speed: s.car.speed, x: s.car.px };
}
{
  const s = street(), inTheWay = [{ x: 150, z: s.laneZ }];
  const came = drive(s, inTheWay, 30), waited = drive(s, inTheWay, 30), went = drive(s, [], 12);
  out.inTheWay = { laneSpeed: s.main.speed, came, waited, went };
  const p = street(); out.onThePavement = drive(p, [{ x: 150, z: 5 + 0.9 }], 30);
  const o = street(); out.inTheOtherLane = drive(o, [{ x: 150, z: -s.laneZ }], 30);
  const c = street(); out.crossingFromTheOtherLane = drive(c, [{ x: 150, z: -s.laneZ, crossing: true }], 30);
  const h = street(); out.behind = drive(h, [{ x: 5, z: s.laneZ }], 10);
  // somebody the town has stood in the road (an agent, a visitor): it waits, then edges past at a crawl
  const st = street(), stander = [{ x: 150, z: st.laneZ, stays: true }];
  const first = drive(st, stander, 20);
  let fastestPassing = 0, passed = false;
  for (let t = 0; t < 25; t += 0.05) {
    api.trafficDrive(st.net, st.car, [st.car], 0.05, () => 0.5, stander);
    if (Math.abs(st.car.px - 150) < 4) fastestPassing = Math.max(fastestPassing, st.car.speed);
    passed = passed || st.car.px > 155;
  }
  out.standsInTheRoad = { first, fastestPassing, passed, after: drive(st, stander, 10).speed };
  // brake lights behind a car that is standing; none on a clear road
  const f = street(), stood = { id: 'a', px: 120, pz: f.laneZ, hx: 1, hz: 0 };
  let lit = false;                                          // (fourteen seconds: it has stopped, and is still waiting)
  for (let t = 0; t < 14; t += 0.05) { api.trafficDrive(f.net, f.car, [f.car, stood], 0.05, () => 0.5); lit = lit || !!f.car.braking; }
  const clear = street(); let litOnClear = false;
  for (let t = 0; t < 10; t += 0.05) { api.trafficDrive(clear.net, clear.car, [clear.car], 0.05, () => 0.5); litOnClear = litOnClear || !!clear.car.braking; }
  out.brakeLights = { behindAStandingCar: lit, standing: !!f.car.braking, onAClearRoad: litOnClear };
}

// ---- four minutes of the whole town: cars, people on foot, and the two minding each other
{
  const { net, cars, feet, rand } = load(7, 1);
  const town = { feet: feet.length, perChunkMax: Math.max(...chunks.map((ch) => feet.filter((p) => p.home === ch.chunk_key).length)),
    onCarriageway: 0, tooFarOut: 0, looked: 0, runOver: 0, signalWrong: 0, signalled: 0, signalStuck: 0, stoodSeen: 0, minCarToPerson: 1e9, yieldedSeen: 0 };
  const walked = feet.map(() => 0);
  for (let step = 0; step < 2400; step++) {
    const people = api.passersToMind(feet);
    cars.forEach((c) => {
      if (c.off) { api.trafficAway(net, c, 0.1, rand, cars); return; }     // out of the town for the moment
      const h0 = api.trafficPose({ ...c }), turns = c.turns || 0;          // (the way its road runs, before and after)
      api.trafficDrive(net, c, cars, 0.1, rand, people);
      if (c.off) return;
      if ((c.turns || 0) > turns) {
        const h1 = api.trafficPose({ ...c }), cross = h0.hx * h1.hz - h0.hz * h1.hx;
        if (Math.abs(cross) > 0.3) { town.signalled++; if (c.signal !== Math.sign(cross)) town.signalWrong++; }
      }
      if (c.signal && !(c.signalFor > 0)) town.signalStuck++;
      if (c.yielding) town.yieldedSeen++;
    });
    feet.forEach((p, i) => {
      const x0 = p.px, z0 = p.pz;
      const pose = api.passerStep(net, p, 0.1, rand, cars);
      walked[i] += Math.hypot(pose.x - x0, pose.z - z0);
      if ((p.wait || 0) > 0) town.stoodSeen++;
      cars.forEach((c) => {
        if (c.off || p.inside) return;                                     // (somebody on a bus, or indoors, is not in the street)
        const d = Math.hypot(c.px - pose.x, c.pz - pose.z);
        if (p.inRoad && d < town.minCarToPerson) town.minCarToPerson = d;
        if (d < 1.5 && c.speed > 1.5) town.runOver++;
      });
      if (p.inRoad || Math.hypot(p.ox, p.oz) > 0.05 || p.cross > 0 || p.visit) return;   // (nor on the way to a door or a stop)
      town.looked++;
      const o = offLine(p.lane, pose);
      if (o.d > p.lane.width / 2 + 1.8 + 0.05) town.tooFarOut++;
      // not on the carriageway of their own street, nor of any other that passes there
      if (net.lanes.some((l) => pose.x > l.box[0] - 12 && pose.x < l.box[2] + 12 && pose.z > l.box[1] - 12 && pose.z < l.box[3] + 12
        && offLine(l, pose).d < l.width / 2 - 0.05)) town.onCarriageway++;
    });
  }
  town.crossed = feet.reduce((n, p) => n + (p.crossed || 0), 0);
  town.turnedCorners = feet.reduce((n, p) => n + (p.turns || 0), 0);
  town.leastWalked = Math.min(...walked);
  town.leftChunk = feet.filter((p) => p.lane.chunkKey !== p.home).length;
  out.town = town;
}

// ---- time nobody was looking
{
  const { net, cars, feet, rand } = load(21, 1);
  const before = cars.map((c) => [c.px, c.pz]), feetBefore = feet.map((p) => [p.px, p.pz]);
  // (a frame that came a tenth of a second late is made up by a tenth of a second, not a quarter)
  const moved = (seconds) => {
    const t = load(21, 1), was = t.cars.map((c) => [c.px, c.pz]);
    const got = api.cityCatchUp(t.net, t.cars, t.feet, seconds, t.rand);
    return [got, t.cars.reduce((sum, c, i) => sum + Math.hypot(c.px - was[i][0], c.pz - was[i][1]), 0)];
  };
  const tenth = moved(0.1), quarter = moved(0.25), odd = moved(0.6);
  const made = [api.cityCatchUp(net, cars, feet, 0, rand), api.cityCatchUp(net, cars, feet, 40, rand)];
  const far = cars.map((c, i) => Math.hypot(c.px - before[i][0], c.pz - before[i][1])).sort((x, y) => x - y);
  const feetFar = feet.map((p, i) => Math.hypot(p.px - feetBefore[i][0], p.pz - feetBefore[i][1])).sort((x, y) => x - y);
  made.push(api.cityCatchUp(net, cars, feet, 86400, rand));
  out.away = { late: { made: [tenth[0], quarter[0], odd[0]], tenthOfQuarter: tenth[1] / quarter[1], oddOfQuarter: odd[1] / quarter[1] }, made, most: api.CITY_CATCH_UP_S, medianCarMoved: far[Math.floor(far.length / 2)], medianPersonMoved: feetFar[Math.floor(feetFar.length / 2)],
    offRoad: cars.filter((c) => Math.hypot(c.ox, c.oz) < 0.15 && offLine(c.lane, api.trafficPose(c)).d > c.lane.width / 2 + 0.05).length };
}

// ---- who is out follows the hour, where nobody is looking
{
  const { cars } = load(5, 1);
  const eye = { x: cars[0].px, z: cars[0].pz };
  const near = cars.filter((c) => Math.hypot(c.px - eye.x, c.pz - eye.z) < 130);
  const turnedIn = api.cityRollCall(cars, 0.3, eye, 130);
  const outNow = cars.filter((c) => !c.off).length, nearStillOut = near.every((c) => !c.off);
  const again = api.cityRollCall(cars, 0.3, eye, 130);
  const setOut = api.cityRollCall(cars, 1, eye, 130);
  out.rollCall = { cars: cars.length, near: near.length, turnedIn, outNow, nearStillOut, again, setOut, outAtRush: cars.filter((c) => !c.off).length };
}
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "needs Node to run the viewer's own code")
class ATownThatKeepsGoing(unittest.TestCase):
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
            chunks = [earth_stream.stream_chunk(world, ix=ix, iz=iz, live_osm=False)
                      for ix in (1, 2, 3) for iz in (0, 1, 2)]
        (td / "chunks.json").write_text(json.dumps(chunks), encoding="utf-8")
        (td / "run.js").write_text(RUNNER, encoding="utf-8")
        done = subprocess.run([NODE, str(td / "run.js"), str(ROOT / "web" / "world.js"), str(td / "chunks.json")],
                              capture_output=True, text=True, timeout=240)
        cls.err = done.stderr
        cls.got = json.loads(done.stdout) if done.returncode == 0 else None
        if cls.got and '-v' in sys.argv:
            print(json.dumps(cls.got, indent=1))

    @classmethod
    def tearDownClass(cls):
        cls.td.cleanup()

    def setUp(self):
        self.assertIsNotNone(self.got, self.err)

    def test_the_hour_is_the_towns_own(self):
        h = self.got["hours"]
        self.assertAlmostEqual(h[0], 12.0, places=6)
        self.assertAlmostEqual(h[1], 12.0 - 118.25 / 15, places=6)            # Los Angeles: early morning
        self.assertAlmostEqual(h[2], 22.0, places=6)                          # Sydney's side of the world: night
        self.assertAlmostEqual(h[3], 1.0, places=6)                           # and it wraps round midnight

    def test_how_many_are_out_follows_the_hour(self):
        s = self.got["shares"]
        self.assertLess(s["night"]["cars"], 0.2)
        self.assertLess(s["night"]["feet"], 0.1)
        self.assertGreater(s["rush"]["cars"], 0.95)
        self.assertGreater(s["evening"]["cars"], 0.95)
        self.assertGreater(s["lunch"]["feet"], 0.9)
        self.assertLess(s["late"]["cars"], s["evening"]["cars"])
        self.assertTrue(self.got["sharesInRange"])
        self.assertEqual(self.got["lamps"], [False, False, True, True, True])  # lamps lit at dusk, in the dark, in rain

    def test_the_sun_goes_round_by_the_towns_own_clock(self):
        k = self.got["look"]
        noon, small = k["noon"], k["small"]
        self.assertEqual((noon["day"], noon["glow"], noon["stars"], noon["moon"], noon["top"]), (1, 0, 0, False, "#0284c7"))
        self.assertGreater(noon["south"], 0.3)                                 # it stands in the south at noon, high up
        self.assertGreater(noon["up"], 0.85)
        self.assertEqual((small["day"], small["stars"], small["moon"], small["top"]), (0, 1, True, "#040712"))
        self.assertLess(small["light"], 0.5)
        # it comes up in the east and goes down in the west, low and orange both times
        self.assertGreater(k["sunrise"]["east"], 0.8)
        self.assertLess(k["sunset"]["east"], -0.8)
        self.assertGreater(k["sunrise"]["glow"], 0.85)
        self.assertGreater(k["sunset"]["glow"], 0.85)
        self.assertLess(k["sunset"]["high"], 0.1)
        self.assertGreater(k["morning"]["east"], 0.5)
        self.assertEqual(k["morning"]["day"], 1)
        # nothing jumps: no quarter of an hour changes the daylight by more than a third, and midnight meets midnight
        self.assertTrue(k["sound"])
        self.assertLess(k["biggestStep"], 0.34)
        self.assertTrue(k["sameAtMidnight"])

    def test_lamps_and_windows_are_lit_when_it_is_dark(self):
        k = self.got["look"]
        self.assertEqual((k["noon"]["lamps"], k["noon"]["headLamps"]), (False, False))
        self.assertEqual((k["evening"]["lamps"], k["evening"]["headLamps"]), (True, True))
        first_off, last_off = k["lampHours"]                                   # street lamps burn from dusk to dawn
        self.assertTrue(5.75 <= first_off <= 6.75, first_off)
        self.assertTrue(17.25 <= last_off <= 18.25, last_off)
        self.assertEqual(k["carLamps"], [False, True, True, True])              # cars: in the dark, in rain, at sunset
        # windows: lit in the evening, fewer in the small hours, next to none by day
        self.assertEqual(k["evening"]["windows"], 0.8)
        self.assertEqual(k["small"]["windows"], 0.2)
        self.assertLess(k["noon"]["windows"], 0.06)

    def test_the_weather_is_in_the_way_of_the_sun_and_can_pin_the_look(self):
        k = self.got["look"]
        rain, cloud, noon = k["rainNoon"], k["cloudNoon"], k["noon"]
        self.assertLess(rain["light"], noon["light"] * 0.6)                    # dull under rain, and still day
        self.assertEqual((rain["day"], rain["lamps"], rain["headLamps"], rain["stars"]), (1, False, True, 0))
        self.assertNotEqual(rain["top"], noon["top"])
        self.assertLess(cloud["light"], noon["light"])
        self.assertEqual((k["rainNight"]["lamps"], k["rainNight"]["stars"]), (True, 0))   # no stars through the cloud
        # "night" and "sunset" picked as the weather are looks of their own, whatever the hour
        self.assertEqual((k["pinnedNight"]["day"], k["pinnedNight"]["lamps"], k["pinnedNight"]["moon"]), (0, True, True))
        self.assertEqual((k["pinnedSunset"]["glow"], k["pinnedSunset"]["headLamps"]), (1, True))

    def test_opening_the_view_is_not_a_starting_line(self):
        st = self.got["start"]
        self.assertGreaterEqual(st["cars"], 30)
        self.assertTrue(st["sameCarsEveryTime"])                              # the same cars live in the town...
        self.assertLess(st["whereAnotherOpeningHadThem"], st["cars"] * 0.1)   # ...but no two openings find them alike
        self.assertLess(st["onTheStartingLine"], st["cars"] * 0.1)
        self.assertEqual(st["moving"], st["cars"])                            # every one is under way

    def test_cars_first_seen_are_on_the_road_in_their_lane_and_apart(self):
        st = self.got["start"]
        self.assertEqual((st["offRoad"], st["wrongSide"]), (0, 0))
        self.assertGreater(st["nearest"], 6.0)                                # no two on one spot

    def test_fewer_are_out_at_a_quiet_hour(self):
        st = self.got["start"]
        self.assertTrue(st["allOut"])
        self.assertGreater(st["outAtAQuietHour"], st["cars"] * 0.12)
        self.assertLess(st["outAtAQuietHour"], st["cars"] * 0.5)
        self.assertLess(st["feetOutAtAQuietHour"], self.got["town"]["feet"] * 0.55)

    def test_a_car_stops_for_somebody_in_its_way_and_waits(self):
        w = self.got["inTheWay"]
        self.assertGreater(w["came"]["nearest"], 2.6)                         # it stops short of them
        self.assertLess(w["came"]["speed"], 0.05)
        self.assertTrue(w["came"]["braked"] and w["came"]["yielded"])
        self.assertGreater(w["waited"]["nearest"], 2.6)                       # and does not creep on, however long
        self.assertLess(w["waited"]["speed"], 0.05)
        self.assertGreater(w["went"]["speed"], w["laneSpeed"] * 0.8)          # once they have gone, it drives on
        self.assertGreater(w["went"]["x"], 160)

    def test_a_car_edges_past_somebody_who_only_stands_in_the_road(self):
        s, speed = self.got["standsInTheRoad"], self.got["inTheWay"]["laneSpeed"]
        self.assertGreater(s["first"]["nearest"], 2.6)                        # it stops for them first, and waits
        self.assertLess(s["first"]["speed"], 0.05)
        self.assertTrue(s["passed"])                                          # then goes by,
        self.assertLessEqual(s["fastestPassing"], 1.21)                       # at a crawl,
        self.assertGreater(s["after"], speed * 0.8)                           # and drives on

    def test_a_car_does_not_stop_for_somebody_who_is_not_in_its_way(self):
        speed = self.got["inTheWay"]["laneSpeed"]
        for where in ("onThePavement", "inTheOtherLane", "behind"):
            self.assertGreater(self.got[where]["slowest"], speed * 0.95, where)
        # somebody on their way over the road is in its way, even while still in the other lane
        self.assertLess(self.got["crossingFromTheOtherLane"]["speed"], 0.05)

    def test_brake_lights_and_indicators(self):
        b = self.got["brakeLights"]
        self.assertTrue(b["behindAStandingCar"] and b["standing"])
        self.assertFalse(b["onAClearRoad"])
        t = self.got["town"]
        self.assertGreater(t["signalled"], 50)
        self.assertEqual((t["signalWrong"], t["signalStuck"]), (0, 0))        # the side it turns to; it goes off again

    def test_people_on_foot_keep_to_the_pavement(self):
        t = self.got["town"]
        self.assertGreaterEqual(t["feet"], 30)
        self.assertLessEqual(t["perChunkMax"], 10)
        self.assertGreater(t["looked"], 30000)
        self.assertEqual((t["onCarriageway"], t["tooFarOut"]), (0, 0))

    def test_people_on_foot_walk_on_stop_turn_corners_and_cross(self):
        t = self.got["town"]
        self.assertGreater(t["leastWalked"], 60.0)                            # in four minutes, even with their stops
        self.assertGreater(t["stoodSeen"], 0)
        self.assertGreater(t["turnedCorners"], t["feet"] * 0.5)
        self.assertGreater(t["crossed"], t["feet"] * 0.3)
        self.assertGreater(t["leftChunk"], 0)

    def test_nobody_on_foot_is_run_over(self):
        t = self.got["town"]
        self.assertEqual(t["runOver"], 0, t["minCarToPerson"])
        self.assertGreater(t["yieldedSeen"], 0)                               # because drivers did stop for them

    def test_time_nobody_was_looking_is_made_up(self):
        a = self.got["away"]
        self.assertEqual(a["made"], [0, 40, a["most"]])                       # a day away counts as the most made up
        self.assertEqual(a["late"]["made"], [0.1, 0.25, 0.6])                 # a late frame: just what it was late by
        self.assertTrue(0.3 < a["late"]["tenthOfQuarter"] < 0.5, a["late"])
        self.assertTrue(2.0 < a["late"]["oddOfQuarter"] < 2.8, a["late"])
        self.assertGreater(a["medianCarMoved"], 80.0)
        self.assertGreater(a["medianPersonMoved"], 10.0)
        self.assertEqual(a["offRoad"], 0)

    def test_cars_turn_in_and_set_out_where_nobody_is_looking(self):
        r = self.got["rollCall"]
        self.assertGreater(r["near"], 0)
        self.assertGreater(r["turnedIn"], 0)
        self.assertTrue(r["nearStillOut"])                                    # none vanished in front of the view
        self.assertEqual(r["again"], 0)
        self.assertGreater(r["setOut"], 0)
        self.assertGreater(r["outAtRush"], r["outNow"])


if __name__ == "__main__":
    unittest.main()

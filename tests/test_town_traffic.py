"""The rules of the road in the 3D viewer's town (`web/world.js`, above `buildVehicleMesh`).

The viewer's own functions are cut out of the script and run in Node. What is checked here:

* signals go by the clock on the wall, never show green both ways, and are the same whichever road they are asked of;
* a car stops at the line for red and goes on green; somebody on foot walks over a road while its cars are held;
* at the edge of what is loaded a car drives out of the town and one comes in along the edge; in a dead end it turns round;
* a turn is one curve from the old lane onto the new one, with no sideways jump;
* a bus calls at its stop, a van makes a delivery, a car parks when its hour is over, and what comes up behind
  goes round them when nothing is coming the other way;
* everybody makes way for a police car on a call;
* rain keeps people in and slows the cars down."""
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
const api = new Function(src.slice(a, b) + `; return { trafficLaneOf, trafficAddLane, trafficPose, trafficDrive, trafficAway, trafficEntries,
  trafficEndIsEdge, trafficSignalAt, signalPhase, signalFor, passerLight, laneStops, laneAddStop, townFittings, trafficSirens, trafficOnCall,
  cityShares, cityRollCall, cityWet, startChunkTraffic, startChunkPassers, passerStep, passersToMind, PASSER_MAX,
  laneAddPlace, lanePlaces, passerPose, passerEdge, sitPose, planChunkPassers, PASSER_GOES, townSoundMix,
  townSnapshot, townApply, townRemember, trafficCarNamed,
  SIGNAL_GREEN_S, SIGNAL_AMBER_S, SIGNAL_CLEAR_S };`)();
const chunks = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
const dice = (seed) => () => { seed = (Math.imul(seed, 1103515245) + 12345) >>> 0; return seed / 4294967296; };
const r2 = (v) => Math.round(v * 100) / 100;
const out = {};
const one = { chunk_key: 't', source: 'world_pack:t' };            // (a square of ground from -160 to 160 each way)
const road = (id, highway, width_m, points) => api.trafficLaneOf(one, { id, highway, width_m, points });
const netOf = (lanes) => { const net = { lanes: [], cells: null }; lanes.forEach((l) => api.trafficAddLane(net, l)); return net; };
function car(id, lane, d, dir, more) {
  const c = Object.assign({ id, lane, d, dir, laneIdx: 0, pace: 1, speed: lane.speed, held: 0, ox: 0, oz: 0, shift: 0, kind: 'car', long: 0 }, more || {});
  const p = api.trafficPose(c);
  return Object.assign(c, { px: p.x, pz: p.z, hx: p.hx, hz: p.hz, yaw: p.yaw });
}
const pointAt = (lane, x, z) => lane.pts.findIndex((p) => Math.hypot(p[0] - x, p[1] - z) < 0.5);
const straight = () => 0.9;                                          // (dice that never turn off at a side road)

// ---- one-way streets that stop, and pieces of road too short to start a car on
{
  const bits = { chunk_key: 't', source: 'world_pack:t' };
  const way = (id, oneway, pts) => api.trafficLaneOf(bits, { id, highway: 'secondary', width_m: 7.6, oneway, points: pts });
  const out1 = way('out1', 1, [[-100, 0], [0, 0], [160, 0]]), cross = way('cross', 0, [[0, -100], [0, 100]]);
  const net = netOf([out1, cross]);
  const c = car('c1', out1, 250, 1, { speed: 8 });
  let jump = 0, was = [c.px, c.pz];
  for (let i = 0; i < 90 && !c.off; i++) { api.trafficDrive(net, c, [c], 1 / 30, straight, [], {}); jump = Math.max(jump, Math.hypot(c.px - was[0], c.pz - was[1])); was = [c.px, c.pz]; }
  // a side street that only runs a little way and stops, one way: nobody turns into it
  const main = way('main', 0, [[-100, 50], [0, 50], [100, 50]]), stub = way('stub', 1, [[0, 50], [0, 90]]);
  const net2 = netOf([main, stub]);
  let into = 0;
  for (let k = 0; k < 40; k++) { const d = car('d' + k, main, 60, 1, {}); const rand = dice(k + 1); for (let i = 0; i < 240; i++) api.trafficDrive(net2, d, [d], 1 / 30, rand, [], {}); if (d.lane === stub) into++; }
  // two streets joined by a piece nine metres long
  const a1 = way('a1', 0, [[-100, 0], [0, 0]]), tiny = way('tiny', 0, [[0, 0], [9, 0]]), b1 = way('b1', 0, [[9, 0], [109, 0]]);
  const net3 = netOf([a1, tiny, b1]), e = car('e', a1, 60, 1, { speed: 8 });
  for (let i = 0; i < 360 && e.lane !== b1; i++) api.trafficDrive(net3, e, [e], 1 / 30, straight, [], {});
  out.ends = { off: !!c.off, left: c.leftTown || 0, jump: r2(jump), into, over: e.lane === b1, turnsBack: e.turnsBack || 0,
    started: api.startChunkTraffic(net3, [tiny], 50, { rand: dice(3) }).length, feet: api.planChunkPassers([tiny], 50).length };
}

// ---- the lights themselves
{
  const seen = { bothGo: 0, a: {}, b: {}, heldWrong: 0, flipIsOther: true };
  for (let t = 0; t < 40; t += 0.25) {
    const ph = api.signalPhase(t * 1000, false), fl = api.signalPhase(t * 1000, true);
    if (ph.a !== 'red' && ph.b !== 'red') seen.bothGo++;
    seen.a[ph.a] = (seen.a[ph.a] || 0) + 0.25; seen.b[ph.b] = (seen.b[ph.b] || 0) + 0.25;
    if (fl.a !== ph.b || fl.b !== ph.a) seen.flipIsOther = false;
    // "held" is how long until that way has green again
    if (ph.a === 'red' && api.signalPhase((t + ph.aRed + 0.01) * 1000, false).a !== 'green') seen.heldWrong++;
    if (ph.b === 'red' && api.signalPhase((t + ph.bRed + 0.01) * 1000, false).b !== 'green') seen.heldWrong++;
    if (ph.a === 'red' && ph.aRed > 0.3 && api.signalPhase((t + ph.aRed - 0.3) * 1000, false).a !== 'red') seen.heldWrong++;
  }
  const lit = (ms) => { const ph = api.signalPhase(ms, false); return ph.a + ph.b; };
  seen.sameADayLater = [1000, 16000, 19000, 23000, 37000].every((ms) => lit(ms) === lit(ms + 86400000));
  seen.times = [api.SIGNAL_GREEN_S, api.SIGNAL_AMBER_S, api.SIGNAL_CLEAR_S];
  out.lights = seen;
}

// ---- which junctions have signals
function crossing() {
  const main = road('main', 'primary', 12, [[-160, 0], [160, 0]]);
  const cross = road('cross', 'secondary', 10, [[0, -160], [0, 160]]);
  const side = road('side', 'residential', 8, [[80, 0], [80, 100]]);
  const net = netOf([main, cross, side]);
  return { net, main, cross, side };
}
{
  const { net, main, cross, side } = crossing();
  const onMain = api.trafficSignalAt(net, main, pointAt(main, 0, 0)), onCross = api.trafficSignalAt(net, cross, pointAt(cross, 0, 0));
  const back = netOf([road('a', 'residential', 8, [[-100, 0], [100, 0]]), road('b', 'residential', 8, [[0, -100], [0, 100]])]);
  const minor = netOf([road('a', 'tertiary', 9, [[-100, 0], [100, 0]]), road('b', 'residential', 8, [[0, -100], [0, 100]])]);
  const mapped = netOf([road('a', 'tertiary', 9, [[-100, 0], [100, 0]]), road('b', 'residential', 8, [[0, -100], [0, 100]])]);
  mapped.signalSpots = [[6, -5, 't']];
  const bend = netOf([road('a', 'primary', 12, [[-100, 0], [0, 0]]), road('b', 'primary', 12, [[0, 0], [100, 30]])]);
  const fit = api.townFittings(net);
  const at0 = fit.heads.filter((h) => Math.hypot(h.x, h.z) < 30);
  out.where = {
    cross: !!onMain && !!onCross, sameJunction: onMain.id === onCross.id, sameFlip: onMain.flip === onCross.flip,
    sameMainRoad: Math.abs(onMain.ax * onCross.ax + onMain.az * onCross.az) > 0.99, mainRunsEast: Math.abs(onMain.ax) > 0.99,
    arms: onMain.arms.length, alongTheRoad: api.trafficSignalAt(net, main, 0),
    tee: !!api.trafficSignalAt(net, side, 0), teeArms: api.trafficSignalAt(net, side, 0).arms.length,
    backStreets: api.trafficSignalAt(back, back.lanes[0], pointAt(back.lanes[0], 0, 0)),
    sideStreet: api.trafficSignalAt(minor, minor.lanes[0], pointAt(minor.lanes[0], 0, 0)),
    mapped: !!api.trafficSignalAt(mapped, mapped.lanes[0], pointAt(mapped.lanes[0], 0, 0)),
    bend: api.trafficSignalAt(bend, bend.lanes[0], 1),
    junctions: fit.junctions, heads: fit.heads.length, headsAtTheCross: at0.length,
    // the two heads of the main road show one set of lamps, the two of the other road the other set
    sets: [at0.filter((h) => Math.abs(h.hx) > 0.9).map((h) => h.set), at0.filter((h) => Math.abs(h.hz) > 0.9).map((h) => h.set)],
    // each head stands on the right of the traffic it is for, beside the road and before the junction
    headPlaces: at0.map((h) => [r2(h.x), r2(h.z)]).sort((p, q) => p[0] - q[0] || p[1] - q[1]),
  };
}

// the moment the main road's light goes red, and how it stands a little later
function redAt(sig, hx, hz) {
  let was = api.signalFor(sig, hx, hz, 0).light;
  for (let ms = 250; ms < 90000; ms += 250) {
    const now = api.signalFor(sig, hx, hz, ms).light;
    if (now === 'red' && was === 'amber') return ms;
    was = now;
  }
  throw new Error('the light never went red');
}

// ---- a car and a red light
{
  const { net, main } = crossing();
  const sig = api.trafficSignalAt(net, main, pointAt(main, 0, 0)), red = redAt(sig, 1, 0);
  const line = 160 - api.signalFor(sig, 1, 0, red).stop;             // how far along the main road its stop line is
  const c = car('c', main, 80, 1);
  let t = 0, furthest = 0, sawRed = false, fastestNearLine = 0;
  for (; t < 21; t += 0.05) {
    api.trafficDrive(net, c, [c], 0.05, straight, null, { ms: red + t * 1000 });
    furthest = Math.max(furthest, c.d);
    sawRed = sawRed || c.atLight === 'red';
  }
  const stood = { d: r2(c.d), speed: r2(c.speed), front: r2(c.d + 2.3), line: r2(line), braking: !!c.braking, light: c.atLight };
  for (; t < 40; t += 0.05) api.trafficDrive(net, c, [c], 0.05, straight, null, { ms: red + t * 1000 });
  // amber: one that is too near to stop goes through; one with room stops
  const amber = red - api.SIGNAL_AMBER_S * 1000;
  const near = car('n', main, line - 2.3 - 5, 1), far = car('f', main, line - 2.3 - 40, 1);
  for (let u = 0; u < 3; u += 0.05) {
    api.trafficDrive(net, near, [near], 0.05, straight, null, { ms: amber + u * 1000 });
    api.trafficDrive(net, far, [far], 0.05, straight, null, { ms: amber + u * 1000 });
  }
  for (let u = 3; u < 12; u += 0.05) api.trafficDrive(net, far, [far], 0.05, straight, null, { ms: amber + u * 1000 });
  // with no clock given nobody goes by signals (the rules as they were)
  const free = car('x', main, 80, 1);
  for (let u = 0; u < 12; u += 0.05) api.trafficDrive(net, free, [free], 0.05, straight, null);
  out.red = { stood, sawRed, furthestInRed: r2(furthest), wentOnGreen: c.d > 175 || c.lane !== main, amberNearWentThrough: near.d > 160,
    amberFarStopped: [r2(far.d + 2.3), r2(far.speed)], withNoClock: free.d > 175 };
}

// ---- somebody on foot and the lights
{
  const { net, main } = crossing();
  const i = pointAt(main, 0, 0), sig = api.trafficSignalAt(net, main, i), red = redAt(sig, 1, 0);
  const walker = () => ({ id: 'w', lane: main, d: 140, dir: 1, side: 1, keep: 0.5, pace: 1.4, cross: 0, wait: 0, wantsOver: 0, ox: 0, oz: 0 });
  const p = walker(), half = () => 0.5;
  const seen = { waitedAtLight: false, steppedOutOnTheirRed: 0, at15: 0, at35: 0 };
  for (let t = 0; t < 40; t += 0.1) {
    api.passerStep(net, p, 0.1, half, [], { ms: red + t * 1000 });
    seen.waitedAtLight = seen.waitedAtLight || !!p.atLight;
    // in the road they are walking over while its cars have green or amber
    if (p.over && api.signalFor(sig, 0, 1, red + t * 1000).light !== 'red') seen.steppedOutOnTheirRed++;
    if (Math.abs(t - 15) < 0.05) seen.at15 = r2(p.d);
    if (Math.abs(t - 35) < 0.05) seen.at35 = r2(p.d);
  }
  const q = walker();
  for (let t = 0; t < 20; t += 0.1) api.passerStep(net, q, 0.1, half, []);
  out.onFoot = Object.assign(seen, {
    kerb: r2(160 - 5 - 0.4), withNoClock: r2(q.d),
    // the questions themselves, 5 s and 25 s after the main road's light went red
    overTheOtherRoad: [api.passerLight(net, main, i, { ms: red + 5000 }, false, 7), api.passerLight(net, main, i, { ms: red + 25000 }, false, 7)],
    overTheirOwnRoad: [api.passerLight(net, main, i, { ms: red + 5000 }, true, 7), api.passerLight(net, main, i, { ms: red + 25000 }, true, 7)],
    tooLateToStart: api.passerLight(net, main, i, { ms: red + 5000 }, true, 30),
    noSignalsThere: api.passerLight(net, main, 0, { ms: red }, false, 7),
  });
}

// ---- the edge of the town, and a dead end
{
  const { net, main, side } = crossing();
  const entries = api.trafficEntries(net).map((e) => `${e.lane.id}${e.dir > 0 ? '+' : '-'}`).sort();
  const c = car('c', main, 300, 1), others = [c];
  for (let t = 0; t < 5; t += 0.05) { if (c.off) break; api.trafficDrive(net, c, others, 0.05, straight, null); }
  const left = { off: !!c.off, away: c.away > 0, leftTown: c.leftTown || 0 };
  const rollCall = api.cityRollCall([c], 1, null, 0);               // (the roll call leaves a car that is away alone)
  const rand = dice(5);
  let back = -1;
  for (let t = 0; t < 60 && back < 0; t += 0.25) if (api.trafficAway(net, c, 0.25, rand, others)) back = t;
  const edge = Math.min(160 - Math.abs(c.px), 160 - Math.abs(c.pz));
  const before = Math.hypot(c.px, c.pz);
  for (let t = 0; t < 3; t += 0.05) api.trafficDrive(net, c, others, 0.05, straight, null);
  const dead = car('d', side, side.total - 6, 1);
  for (let t = 0; t < 4; t += 0.05) api.trafficDrive(net, dead, [dead], 0.05, straight, null);
  out.edge = {
    entries, mainEnds: [api.trafficEndIsEdge(net, main, 0), api.trafficEndIsEdge(net, main, main.pts.length - 1)],
    deadEnd: api.trafficEndIsEdge(net, side, side.pts.length - 1), left, rollCall, cameBackAfter: back,
    cameIn: { off: !!c.off, nearTheEdge: r2(edge), drivesInwards: Math.hypot(c.px, c.pz) < before, count: c.cameIn || 0 },
    atTheDeadEnd: { off: !!dead.off, dir: dead.dir, turnedRound: dead.turnsBack || 0 },
  };
}

// ---- a turn is a curve
{
  const { net, main, side } = crossing();
  const c = car('c', side, 40, -1);                                  // down the side street to where it ends on the main road
  let last = { x: c.px, z: c.pz, yaw: c.yaw }, jump = 0, yawStep = 0, swing = 0, onCurve = 0, slowest = 99, offLine = 0;
  for (let t = 0; t < 14; t += 0.05) {
    const pose = api.trafficDrive(net, c, [c], 0.05, () => 0.3, null);
    if (c.off) break;                                                // (it has driven on out of the town)
    jump = Math.max(jump, Math.hypot(pose.x - last.x, pose.z - last.z) - c.speed * 0.05);
    const turn = Math.abs(Math.atan2(Math.sin(pose.yaw - last.yaw), Math.cos(pose.yaw - last.yaw)));
    yawStep = Math.max(yawStep, turn);
    swing = Math.max(swing, Math.hypot(c.ox || 0, c.oz || 0));
    if (c.arc) { onCurve++; slowest = Math.min(slowest, c.speed); offLine = Math.max(offLine, Math.min(Math.abs(pose.x - 80), Math.abs(pose.z))); }
    last = { x: pose.x, z: pose.z, yaw: pose.yaw };
  }
  out.curve = { onto: c.lane.id, turns: c.turns || 0, framesOnTheCurve: onCurve, sidewaysJump: r2(jump), mostTurnInAFrame: r2(yawStep), swing: r2(swing),
    slowest: r2(slowest), cutsTheCorner: r2(offLine),
    // afterwards: in the right-hand lane of the main road, going along it
    lane: r2(Math.abs(c.pz)), along: r2(Math.abs(c.hx)), rightOfTheWay: r2((c.pz - 0) * c.hx) };
}

// ---- the stops the town makes up: some streets have them, no bridge has
{
  const made = (bridge) => Array.from({ length: 30 }, (_v, n) => {
    const lane = road('st' + n, 'secondary', 10, [[-160, 0], [160, 0]]);
    lane.apart = bridge;
    return api.laneStops(netOf([lane]), lane).length;
  }).reduce((x, y) => x + y, 0);
  out.madeUpStops = { streets: made(false), bridges: made(true),
    marked: api.trafficLaneOf({ chunk_key: 'k', ix: 0, iz: 0 }, { id: 'b', highway: 'secondary', bridge: true, points: [[0, 0], [50, 0]] }).apart };
}

// ---- a bus at its stop, and the car behind it
function busRoad(width) {
  const lane = road('bus', 'secondary', width || 10, [[-160, 0], [160, 0]]);
  const net = netOf([lane]);
  const stop = api.laneAddStop([lane], 40, 7);                       // a shelter on the south side: for the buses going east
  return { net, lane, stop };
}
{
  const { net, lane, stop } = busRoad();
  const bus = car('bus', lane, 110, 1, { kind: 'bus', long: 6, laneIdx: 9, pace: 0.85 });
  const behind = car('c', lane, 80, 1);
  const cars = [bus, behind];
  const seen = { stood: 0, where: null, kerb: 0, doors: false, indicatedIn: false, indicatedOut: false, nearest: 99, wentRound: 0, passed: false, behindStood: 0 };
  for (let t = 0; t < 60 && !bus.off; t += 0.05) {
    cars.forEach((c) => { if (!c.off) api.trafficDrive(net, c, cars, 0.05, straight, null); });
    if (behind.off) continue;                                        // (it has driven on out of the town)
    if (bus.stop && bus.stop.phase === 'in' && bus.signal === 1) seen.indicatedIn = true;
    if (bus.stop && bus.stop.phase === 'out' && bus.signal === -1) seen.indicatedOut = true;
    if (bus.stop && bus.stop.phase === 'wait') { seen.stood += 0.05; seen.where = r2(bus.d); seen.kerb = r2(bus.shift); seen.doors = seen.doors || !!bus.doors; if (behind.d > bus.d + 8) seen.passed = true; }
    seen.nearest = Math.min(seen.nearest, Math.hypot(bus.px - behind.px, bus.pz - behind.pz));
    seen.wentRound = Math.min(seen.wentRound, behind.shift || 0);
    if (behind.speed < 0.2) seen.behindStood += 0.05;
  }
  out.bus = Object.assign(seen, { stop: stop && { d: r2(stop.d), dir: stop.dir }, stops: api.laneStops(net, lane).map((s) => [r2(s.d), s.dir]),
    stood: r2(seen.stood), nearest: r2(seen.nearest), wentRound: r2(seen.wentRound), behindStood: r2(seen.behindStood),
    after: { served: bus.served === api.laneStops(net, lane)[0].id, shift: r2(bus.shift), gone: !!bus.off, behindShift: r2(behind.shift), behindGone: !!behind.off } });
  // On a narrower road going round the bus means going over the middle. With something coming the other way,
  // the car behind waits behind the bus.
  const two = busRoad(8);
  const bus2 = car('bus', two.lane, 150, 1, { kind: 'bus', long: 6, laneIdx: 9, pace: 0.85 }), wait = car('c', two.lane, 120, 1);
  const stream = [0, 1, 2, 3, 4, 5].map((k) => car(`o${k}`, two.lane, 232 + k * 16, -1, { pace: 0.5 }));   // a line of cars coming the other way
  const all = [bus2, wait].concat(stream);
  const held = { pulledOutIntoThem: 0, stoodBehind: 0, nearestOncoming: 99 };
  for (let t = 0; t < 30; t += 0.05) {
    all.forEach((c) => { if (!c.off) api.trafficDrive(two.net, c, all, 0.05, straight, null); });
    const coming = stream.some((o) => !o.off && o.px > wait.px && o.px - wait.px < 55);
    if (bus2.stop && bus2.stop.phase === 'wait' && coming) {
      if ((wait.shift || 0) < -0.4) held.pulledOutIntoThem++;
      if (wait.speed < 0.2 && wait.d < bus2.d) held.stoodBehind += 0.05;
    }
    stream.forEach((o) => { if (!o.off) held.nearestOncoming = Math.min(held.nearestOncoming, Math.hypot(o.px - wait.px, o.pz - wait.pz)); });
  }
  out.busAndOncoming = { pulledOutIntoThem: held.pulledOutIntoThem, stoodBehind: r2(held.stoodBehind), nearestOncoming: r2(held.nearestOncoming) };
}

// ---- a delivery, and a car that parks
{
  const lane = road('res', 'residential', 9, [[-160, 0], [160, 0]]), net = netOf([lane]);
  const van = car('van', lane, 60, 1, { kind: 'van', sinceDrop: 999 }), behind = car('c', lane, 25, 1);
  const cars = [van, behind];
  const seen = { stood: 0, hazards: false, kerb: 0, wentRound: 0, nearest: 99 };
  for (let t = 0; t < 60; t += 0.05) {
    cars.forEach((c) => { if (!c.off) api.trafficDrive(net, c, cars, 0.05, straight, null); });
    if (van.stop && van.stop.kind === 'drop' && van.stop.phase === 'wait') { seen.stood += 0.05; seen.kerb = r2(van.shift); seen.hazards = seen.hazards || van.signal === 2; }
    if (!behind.off) { seen.wentRound = Math.min(seen.wentRound, behind.shift || 0); seen.nearest = Math.min(seen.nearest, Math.hypot(van.px - behind.px, van.pz - behind.pz)); }
  }
  out.van = { stood: r2(seen.stood), hazards: seen.hazards, kerb: seen.kerb, wentRound: r2(seen.wentRound), nearest: r2(seen.nearest),
    goneOn: !van.stop && (van.off || van.speed > 3), nextIn: van.nextDrop > 60 };

  const p = car('p', lane, 60, 1, { parks: true, out: 0.5 });
  const changed = [api.cityRollCall([p], 0.2, null, 0)];             // its hour is over
  for (let t = 0; t < 20; t += 0.05) api.trafficDrive(net, p, [p], 0.05, straight, null);
  const parked = { parked: !!p.parked, speed: r2(p.speed), kerb: r2(p.shift), off: !!p.off, aside: !!p.aside, d: r2(p.d) };
  for (let t = 0; t < 20; t += 0.05) api.trafficDrive(net, p, [p], 0.05, straight, null);
  const still = r2(p.d) === parked.d;
  changed.push(api.cityRollCall([p], 0.2, null, 0), api.cityRollCall([p], 0.9, null, 0));   // nothing new; then its hour comes round
  for (let t = 0; t < 12; t += 0.05) { if (p.off) break; api.trafficDrive(net, p, [p], 0.05, straight, null); }
  // one that does not park turns in out of sight, as before
  const q = car('q', lane, 60, 1, { out: 0.5 });
  out.parking = { changed, parked, still, after: { parked: !!p.parked, moving: p.off || p.speed > 3, shift: r2(p.shift) },
    othersTurnIn: [api.cityRollCall([q], 0.2, null, 0), !!q.off, !!q.parkWant] };
}

// ---- everybody makes way for a police car on a call
{
  const lane = road('sec', 'secondary', 10, [[-160, 0], [160, 0]]), net = netOf([lane]);
  const police = car('police', lane, 30, 1, { kind: 'police' });
  let call = 0;
  while (!(api.trafficOnCall(police, call) && api.trafficOnCall(police, call + 30000))) call += 1000;
  let onCallFor = 0;
  for (let ms = 0; ms < 240000; ms += 1000) if (api.trafficOnCall(police, ms)) onCallFor++;
  const ahead = car('c', lane, 90, 1), oncoming = car('o', lane, 230, -1);
  const cars = [police, ahead, oncoming];
  const seen = { madeWay: false, stoodAside: 0, oncomingMadeWay: false, policeFastest: 0, passed: false, nearest: 99, policeShift: 0 };
  for (let t = 0; t < 30; t += 0.05) {
    const town = { ms: call + t * 1000 };
    town.sirens = api.trafficSirens(cars, town.ms);
    cars.forEach((c) => { if (!c.off) api.trafficDrive(net, c, cars, 0.05, straight, null, town); });
    if (ahead.stop && ahead.stop.kind === 'yield') { seen.madeWay = true; if (ahead.aside) seen.stoodAside += 0.05; }
    if (oncoming.stop && oncoming.stop.kind === 'yield') seen.oncomingMadeWay = true;
    if (!police.off) { seen.policeFastest = Math.max(seen.policeFastest, police.speed); seen.policeShift = Math.min(seen.policeShift, police.shift || 0); }
    if (!police.off && !ahead.off && police.lane === ahead.lane && police.d > ahead.d + 6) seen.passed = true;
    if (!police.off && !ahead.off) seen.nearest = Math.min(seen.nearest, Math.hypot(police.px - ahead.px, police.pz - ahead.pz));
  }
  // off a call it is a car like any other
  const quiet = car('police', lane, 30, 1, { kind: 'police' }), other = car('c', lane, 90, 1);
  let off = 0;
  while (api.trafficOnCall(quiet, off) || api.trafficOnCall(quiet, off + 30000)) off += 1000;
  let quietYield = false;
  for (let t = 0; t < 20; t += 0.05) {
    const town = { ms: off + t * 1000 };
    town.sirens = api.trafficSirens([quiet, other], town.ms);
    [quiet, other].forEach((c) => { if (!c.off) api.trafficDrive(net, c, [quiet, other], 0.05, straight, null, town); });
    quietYield = quietYield || !!(other.stop && other.stop.kind === 'yield');
  }
  out.police = Object.assign(seen, { onCallSecondsIn240: onCallFor, stoodAside: r2(seen.stoodAside), policeFastest: r2(seen.policeFastest), limit: r2(lane.speed),
    nearest: r2(seen.nearest), policeShift: r2(seen.policeShift), goneOnAfter: ahead.off || (!ahead.stop && ahead.speed > 3), offACall: { sirens: api.trafficSirens([quiet], off).length, madeWay: quietYield } });
}

// ---- rain
{
  const lane = road('sec', 'secondary', 10, [[-160, 0], [160, 0]]), net = netOf([lane]);
  const dry = car('a', lane, 20, 1), wet = car('b', lane, 20, 1);
  for (let t = 0; t < 8; t += 0.05) { api.trafficDrive(net, dry, [dry], 0.05, straight, null, { wet: 0 }); api.trafficDrive(net, wet, [wet], 0.05, straight, null, { wet: 1 }); }
  const front = car('f', lane, 100, 1, { speed: 0, pace: 0.0001 }), d1 = car('a', lane, 40, 1), w1 = car('b', lane, 40, 1);
  for (let t = 0; t < 20; t += 0.05) { api.trafficDrive(net, d1, [d1, front], 0.05, straight, null, { wet: 0 }); api.trafficDrive(net, w1, [w1, front], 0.05, straight, null, { wet: 1 }); }
  const fine = api.cityShares(12, 'clear'), rain = api.cityShares(12, 'rain');
  out.rain = { wet: [api.cityWet('rain'), api.cityWet('clear'), api.cityWet('night')], speed: [r2(dry.speed), r2(wet.speed)],
    gapBehindAStandingCar: [r2(100 - d1.d), r2(100 - w1.d)], feet: r2(rain.feet / fine.feet), cars: r2(rain.cars / fine.cars) };
}

// ---- people with somewhere to go
{
  const street = () => { const lane = road('high', 'residential', 9, [[-160, 0], [160, 0]]); return { lane, net: netOf([lane]) }; };
  const walker = (lane, d, more) => Object.assign({ id: 'w', lane, d, dir: 1, side: 1, keep: 0.5, pace: 1.4, cross: 0, wait: 0, wantsOver: 0, ox: 0, oz: 0 }, more || {});
  const keen = () => 0.01;                                           // (dice that always say yes)
  // a shop on the south side of the street (the right of somebody walking east), its middle 16 m from the road, 6 m deep each way
  const a = street();
  const shop = api.laneAddPlace([a.lane], 0, 16, 'shop', 6);
  const tooNear = api.laneAddPlace([a.lane], 30, 5, 'bench', 0), tooFar = api.laneAddPlace([a.lane], 30, 60, 'shop', 6), pastTheEnd = api.laneAddPlace([a.lane], 200, 12, 'shop', 2);
  const p = walker(a.lane, 150);
  const seen = { furthestFromRoad: 0, inside: 0, facedTheDoor: false, facedTheRoad: false, inRoad: 0, stoodStill: true, phases: [] };
  let doorZ = null;
  for (let t = 0; t < 140; t += 0.1) {
    const pose = api.passerStep(a.net, p, 0.1, keen, []);
    seen.furthestFromRoad = Math.max(seen.furthestFromRoad, pose.z);
    if (p.visit && seen.phases[seen.phases.length - 1] !== p.visit.phase) seen.phases.push(p.visit.phase);
    if (p.visit && p.visit.phase === 'to' && pose.hz > 0.9) seen.facedTheDoor = true;
    if (p.visit && p.visit.phase === 'back' && pose.hz < -0.9) seen.facedTheRoad = true;
    if (p.inside) { seen.inside += 0.1; if (doorZ === null) doorZ = pose.z; else if (Math.abs(pose.z - doorZ) > 1e-6) seen.stoodStill = false; }
    if (p.inRoad) seen.inRoad++;
  }
  out.shop = Object.assign(seen, { place: shop && { d: r2(shop.d), side: shop.side, far: r2(shop.far), kind: shop.kind }, tooNear, tooFar, pastTheEnd,
    furthestFromRoad: r2(seen.furthestFromRoad), inside: r2(seen.inside), door: r2(doorZ), wentIn: p.wentIn || 0, backOnThePavement: r2(p.away || 0), walkedOn: p.d > 170 && !p.visit,
    // somebody on the other side of the street, or with the dice against it, walks past
    otherSide: (() => { const q = walker(a.lane, 150, { side: -1 }); for (let t = 0; t < 30; t += 0.1) api.passerStep(a.net, q, 0.1, keen, []); return !!q.wentIn || !!q.visit; })(),
    notToday: (() => { const q = walker(a.lane, 150); for (let t = 0; t < 30; t += 0.1) api.passerStep(a.net, q, 0.1, straight, []); return !!q.wentIn || !!q.visit; })(),
    chances: api.PASSER_GOES });

  // a bench: they sit a while facing the road; nobody sits in the rain, and in the rain everybody hurries
  const b = street();
  const bench = api.laneAddPlace([b.lane], 0, 8.5, 'bench', 0);
  const s = walker(b.lane, 150, { pal: true });
  const sat = { time: 0, faced: null, palBeside: null, palOnBench: null };
  for (let t = 0; t < 120; t += 0.1) {
    const pose = api.passerStep(b.net, s, 0.1, keen, []);
    if (s.sitting) { sat.time += 0.1; sat.faced = r2(pose.hz); sat.z = r2(pose.z); sat.palOnBench = [r2(Math.abs(pose.pal.x - pose.x)), r2(pose.pal.z - pose.z)]; }
  }
  const dryWalk = walker(b.lane, 20, { side: -1, pal: true }), wetWalk = walker(b.lane, 20, { side: -1 }), wetSitter = walker(b.lane, 150);
  let palSide = null;
  for (let t = 0; t < 20; t += 0.1) {
    const pose = api.passerStep(b.net, dryWalk, 0.1, straight, [], { ms: 0, wet: 0 });
    palSide = [r2(pose.pal.x - pose.x), r2(pose.pal.z - pose.z)];
    api.passerStep(b.net, wetWalk, 0.1, straight, [], { ms: 0, wet: 1 });
    api.passerStep(b.net, wetSitter, 0.1, keen, [], { ms: 0, wet: 1 });
  }
  const sit = api.sitPose();
  out.bench = { place: bench && { far: r2(bench.far), kind: bench.kind }, sat: r2(sat.time), faced: sat.faced, z: sat.z, palOnBench: sat.palOnBench,
    palWalksOnTheFarSideFromTheRoad: palSide, walked: [r2(dryWalk.d - 20), r2(wetWalk.d - 20)], satInTheRain: (wetSitter.sat || 0) + (wetSitter.sitting ? 1 : 0),
    seated: [sit.hipL > 1.2, sit.kneeL > 1.2, sit.drop > 0.3] };

  // a bus stop: they wait there, get on the bus when it stands at the stop, and get off at the next stop it calls at
  const lane = road('bus', 'secondary', 10, [[-160, 0], [160, 0]]), net = netOf([lane]);
  api.laneAddStop([lane], -80, 7); api.laneAddStop([lane], 80, 7);
  const stops = api.lanePlaces(net, lane).filter((pl) => pl.kind === 'stop').map((pl) => [r2(pl.d), pl.side]);
  const bus = car('bus', lane, 10, 1, { kind: 'bus', long: 6, laneIdx: 9, pace: 0.85 });
  const rider = walker(lane, 70, { pace: 1.4 });
  const ride = { waited: 0, on: 0, hiddenOnBus: true, withTheBus: 0, gotOffAt: null, kerb: null, stoodInRoad: 0 };
  for (let t = 0; t < 110 && !bus.off; t += 0.1) {
    api.trafficDrive(net, bus, [bus], 0.1, straight, null);
    const pose = api.passerStep(net, rider, 0.1, keen, [bus]);
    if (rider.waiting) ride.waited += 0.1;
    if (rider.visit && rider.visit.phase === 'ride') { ride.on += 0.1; ride.hiddenOnBus = ride.hiddenOnBus && !!rider.inside; ride.withTheBus = Math.max(ride.withTheBus, Math.hypot(pose.x - bus.px, pose.z - bus.pz)); }
    else if ((rider.gotOff || 0) > 0 && ride.gotOffAt === null) { ride.gotOffAt = r2(rider.d); ride.kerb = r2(pose.z); }
    if (rider.inRoad) ride.stoodInRoad++;
  }
  out.busStop = Object.assign(ride, { stops, waited: r2(ride.waited), on: r2(ride.on), withTheBus: r2(ride.withTheBus), rode: rider.rode || 0, gotOff: rider.gotOff || 0,
    walkingAgain: !rider.visit && !rider.inside, onThePavement: r2(Math.abs(api.passerPose(rider).z)) });

  // who walks with somebody, and who has an umbrella with them
  const many = [];
  chunks.forEach((chunk) => many.push(...api.planChunkPassers((chunk.roads || []).map((rd) => api.trafficLaneOf(chunk, rd)).filter(Boolean), 99)));
  out.company = { people: many.length, pairs: r2(many.filter((q) => q.pal).length / many.length), umbrellas: r2(many.filter((q) => q.brolly).length / many.length) };
}

// ---- what the town sounds like, and a horn from a car kept waiting
{
  const mix = (scene) => { const m = api.townSoundMix(scene); Object.keys(m).forEach((k) => { m[k] = Math.round(m[k] * 1000) / 1000; }); return m; };
  out.sound = {
    empty: mix({ cars: [], walkers: [], day: 1, wet: 0, birds: true }),
    nearCar: mix({ cars: [{ far: 5, speed: 10 }], walkers: [], day: 1, wet: 0, birds: true }),
    farCar: mix({ cars: [{ far: 60, speed: 10 }], walkers: [], day: 1, wet: 0, birds: true }),
    standingCar: mix({ cars: [{ far: 5, speed: 0 }], walkers: [], day: 1, wet: 0, birds: true }),
    jam: mix({ cars: Array.from({ length: 40 }, () => ({ far: 3, speed: 12 })), walkers: [], day: 1, wet: 1, birds: true }),
    wetRoad: mix({ cars: [{ far: 5, speed: 10 }], walkers: [], day: 1, wet: 1, birds: true }),
    night: mix({ cars: [], walkers: [], day: 0, wet: 0, birds: true }),
    oneWalker: mix({ cars: [], walkers: [3], day: 1, wet: 0, birds: false }),
    crowd: mix({ cars: [], walkers: [2, 4, 6, 8, 30], day: 1, wet: 0, birds: false }),
    farWalker: mix({ cars: [], walkers: [40], day: 1, wet: 0, birds: false }),
    police: [mix({ cars: [{ far: 20, speed: 14, onCall: true }], walkers: [] }).siren, mix({ cars: [{ far: 200, speed: 14, onCall: true }], walkers: [] }).siren, mix({ cars: [{ far: 20, speed: 14 }], walkers: [] }).siren],
  };
  // a car on the side street kept waiting by a stream on the main road sounds its horn once a wait
  const x = crossing();
  const waiting = car('w', x.side, 40, -1, { speed: 0 });
  const stream = [];
  for (let k = 0; k < 9; k++) stream.push(car(`s${k}`, x.main, 150 + k * 12, 1, { speed: 9 }));   // (the side street joins at 240 m)
  const all = [waiting, ...stream];
  let horns = 0, hornAt = null, heldFrom = null, t = 0;
  for (; t < 14; t += 0.1) {
    stream.forEach((c) => { if (c.lane === x.main && c.d > 258) { c.d -= 108; c.segHint = 0; } });   // round and round: it never lets up
    api.trafficDrive(x.net, waiting, all, 0.1, straight, null);
    stream.forEach((c) => api.trafficDrive(x.net, c, stream, 0.1, straight, null));
    if (waiting.held > 0 && heldFrom === null) heldFrom = t;
    if (waiting.horn) { horns++; if (hornAt === null) hornAt = r2(t - heldFrom); }
  }
  out.horn = { horns, hornAt, heldAtTheLine: r2(waiting.d) };
}

// ---- one town for every screen: two views of the same town with different dice, one leading the other
{
  const makeTown = (seed, only) => {
    const net = { lanes: [], cells: null }, cars = [], feet = [], rand = dice(seed);
    chunks.forEach((chunk, n) => {
      if (only && !only(n)) return;
      const lanes = (chunk.roads || []).map((rd) => api.trafficLaneOf(chunk, rd)).filter(Boolean);
      lanes.forEach((lane) => api.trafficAddLane(net, lane));
      cars.push(...api.startChunkTraffic(net, lanes, 160 - cars.length, { rand: dice(5), share: 1, cars, feet }));
      feet.push(...api.startChunkPassers(net, lanes, api.PASSER_MAX - feet.length, { rand: dice(6), share: 1 }));
      (chunk.buildings || []).forEach((b) => { if (!b.is_house) api.laneAddPlace(lanes, b.cx, b.cz, b.kind === 'commercial' ? 'shop' : 'door', Math.min(b.span_x, b.span_z) / 2); });
    });
    return { net, cars, feet, rand };
  };
  const base = 1700000000000;
  const stepTown = (t, step) => {
    const now = { ms: base + step * 100, wet: 0 };
    now.sirens = api.trafficSirens(t.cars, now.ms);
    const people = api.passersToMind(t.feet);
    t.cars.forEach((c) => { if (c.off) api.trafficAway(t.net, c, 0.1, t.rand, t.cars); else api.trafficDrive(t.net, c, t.cars, 0.1, t.rand, people, now); });
    t.feet.forEach((w) => { if (!w.off) api.passerStep(t.net, w, 0.1, t.rand, t.cars, now); });
  };
  const apart = (a, b) => {
    // how the two towns differ: of the cars (people) that are out in the first, how many are within 4 m in the second
    const res = { cars: 0, carsTogether: 0, carsFar: 0, people: 0, peopleTogether: 0 };
    a.cars.forEach((c, i) => { const o = b.cars[i]; if (c.off || c.px === undefined) return; res.cars++; const far = o.off || o.px === undefined ? 999 : Math.hypot(c.px - o.px, c.pz - o.pz); if (far < 4) res.carsTogether++; if (far > 30) res.carsFar++; });
    a.feet.forEach((w, i) => { const o = b.feet[i]; if (w.off || w.inside || w.px === undefined) return; res.people++; if (!o.off && o.px !== undefined && Math.hypot(w.px - o.px, w.pz - o.pz) < 4) res.peopleTogether++; });
    return res;
  };
  const lead = makeTown(31), follow = makeTown(77), alone = makeTown(77);
  const sameNames = lead.cars.every((c, i) => c.id === follow.cars[i].id) && lead.feet.every((w, i) => w.id === follow.feet[i].id);
  let sent = null, bytes = 0, applied = null, sumTogether = 0, sumCars = 0, sumPeopleTogether = 0, sumPeople = 0, windows = 0, nan = 0, movedSum = 0, applies = 0;
  for (let step = 0; step < 900; step++) {
    stepTown(lead, step); stepTown(follow, step); stepTown(alone, step);
    api.townRemember(follow.cars, step / 10);
    if (step % 20 === 0) { sent = JSON.stringify(api.townSnapshot(lead.cars, lead.feet)); bytes = Math.max(bytes, sent.length); }
    if (step % 20 === 2 && step > 200) {                        // just before it hears again: the furthest it has drifted
      const gap = apart(lead, follow);
      sumTogether += gap.carsTogether; sumCars += gap.cars; sumPeopleTogether += gap.peopleTogether; sumPeople += gap.people; windows++;
    }
    // heard a while after it was said: 0.3 s, 0.9 s, 1.5 s, 1.9 s in turn (the two views do not ask in step)
    const lag = [3, 9, 15, 19][Math.floor(step / 20) % 4];
    if (step % 20 === lag) {
      applied = api.townApply(follow.net, follow.cars, follow.feet, JSON.parse(sent), lag / 10, step / 10);
      if (step > 200) { movedSum += applied.moved; applies++; }
      follow.cars.forEach((c) => { if (!Number.isFinite(c.d) || !Number.isFinite(c.speed) || !c.lane) nan++; });
    }
  }
  const end = apart(lead, follow), endAlone = apart(lead, alone);
  // a view that has only some of the town loaded: what it has follows, the rest is not its business
  const part = makeTown(77, (n) => n < 3);
  const partGot = api.townApply(part.net, part.cars, part.feet, JSON.parse(sent), 0);
  // nonsense does no harm
  const wreck = makeTown(77, (n) => n < 2), was = wreck.cars.map((c) => [c.lane.id, c.d]);
  let threw = false, harmed = 0;
  try {
    [null, {}, { c: 'x', p: [] }, { c: [null, 5, 'row', [], [wreck.cars[0].id], [wreck.cars[0].id, 'no-such-road', 5, 1, 3, 0, 0, 0, 0],
      [wreck.cars[1].id, wreck.cars[1].lane.id, 'NaN', 7, 'fast', {}, null, 0, 0], [wreck.cars[2].id, wreck.cars[2].lane.id, 1e9, 1, 1e9, 99, 99, 0, 0, 'bus', 'wait', -5, 12, 'x', 4000, 'nowhere', 3]],
      p: [[wreck.feet[0].id], [wreck.feet[0].id, 'no-such-road', 5, 1, 1, 0, 0], [wreck.feet[1].id, wreck.feet[1].lane.id, 'x', 2, 5, 9, 0]] }].forEach((bad) => api.townApply(wreck.net, wreck.cars, wreck.feet, bad, 'soon'));
  } catch (e) { threw = String(e); }
  wreck.cars.forEach((c) => { if (!Number.isFinite(c.d) || c.d < 0 || c.d > c.lane.total || !Number.isFinite(c.speed) || c.speed > 40 || !wreck.net.lanes.includes(c.lane)) harmed++; });
  wreck.feet.forEach((w) => { if (!Number.isFinite(w.d) || !wreck.net.lanes.includes(w.lane) || Math.abs(w.side) !== 1 || Math.abs(w.dir) !== 1) harmed++; });
  for (let step = 0; step < 50; step++) stepTown(wreck, step);
  wreck.cars.forEach((c) => { if (!Number.isFinite(c.d) || !Number.isFinite(c.px)) harmed++; });
  const row = JSON.parse(sent).c[0], prow = JSON.parse(sent).p[0];
  // a view that has lost some of its cars is told which, a few at a time, and makes them again as they were
  const fresh = JSON.parse(JSON.stringify(api.townSnapshot(lead.cars, lead.feet)));
  const onRoad = new Map(fresh.c.filter((r) => !(r[7] & 1)).map((r) => [r[0], r]));
  const lost = follow.cars.filter((c) => onRoad.has(c.id)).slice(0, 10).map((c) => c.id);
  follow.cars = follow.cars.filter((c) => !lost.includes(c.id));
  const told = api.townApply(follow.net, follow.cars, follow.feet, fresh, 0);
  const made = told.lacking.map((id) => api.trafficCarNamed(follow.net, id)).filter(Boolean);
  const asItWas = made.filter((c) => { const l = lead.cars.find((q) => q.id === c.id); return l && l.classId === c.classId && l.color === c.color && l.kind === c.kind && l.pace === c.pace; }).length;
  made.forEach((c) => { c.off = true; follow.cars.push(c); });
  api.townApply(follow.net, follow.cars, follow.feet, fresh, 0);
  const inPlace = made.filter((c) => { const r = onRoad.get(c.id); return !c.off && c.lane.id === r[1] && Math.abs(c.d - r[2]) < 1; }).length;
  const again = { lost: lost.length, told: told.lacking.length, wereLost: told.lacking.every((id) => lost.includes(id)), made: made.length, asItWas, inPlace,
    noSuch: [api.trafficCarNamed(follow.net, 'no-such-road#0'), api.trafficCarNamed(follow.net, lost[0].split('#')[0] + '#999'), api.trafficCarNamed(follow.net, 'x'), api.trafficCarNamed(follow.net, null)].filter(Boolean).length };
  out.shared = { again, sameNames, cars: lead.cars.length, people: lead.feet.length, bytes, applied, nan, movedEachTime: r2(movedSum / applies),
    together: r2(sumTogether / sumCars), peopleTogether: r2(sumPeopleTogether / sumPeople), windows,
    end: { together: r2(end.carsTogether / end.cars), far: r2(end.carsFar / end.cars) },
    alone: { together: r2(endAlone.carsTogether / endAlone.cars), far: r2(endAlone.carsFar / endAlone.cars), people: r2(endAlone.peopleTogether / endAlone.people) },
    part: { cars: part.cars.length, found: partGot.cars, ofAll: JSON.parse(sent).c.length }, threw, harmed,
    rowKinds: row.map((v) => typeof v), personRowKinds: prow.map((v) => typeof v) };
}

// ---- four minutes of the whole town with its signals going
{
  const net = { lanes: [], cells: null }, cars = [], feet = [], rand = dice(21);
  chunks.forEach((chunk) => {
    const lanes = (chunk.roads || []).map((rd) => api.trafficLaneOf(chunk, rd)).filter(Boolean);
    lanes.forEach((lane) => api.trafficAddLane(net, lane));
    cars.push(...api.startChunkTraffic(net, lanes, 160 - cars.length, { rand, share: 1, cars, feet }));
    feet.push(...api.startChunkPassers(net, lanes, api.PASSER_MAX - feet.length, { rand, share: 1 }));
    (chunk.buildings || []).forEach((b) => { if (!b.is_house) api.laneAddPlace(lanes, b.cx, b.cz, b.kind === 'commercial' ? 'shop' : 'door', Math.min(b.span_x, b.span_z) / 2); });
  });
  const fit = api.townFittings(net);
  const town = { cars: cars.length, junctions: fit.junctions, heads: fit.heads.length, stops: fit.stops.length, tooClose: 0, minGap: 99, runOver: 0,
    atRed: 0, peopleAtLights: 0, madeWay: 0, busStood: 0, vanStood: 0, leftTown: 0, onCurves: 0, wentRound: 0, kinds: {} };
  const moved = cars.map(() => 0), walked = feet.map(() => 0), closeKinds = {};
  const base = 1700000000000;
  for (let step = 0; step < 2400; step++) {
    const now = { ms: base + step * 100, wet: 0 };
    now.sirens = api.trafficSirens(cars, now.ms);
    const people = api.passersToMind(feet);
    cars.forEach((c, i) => {
      if (c.off) { api.trafficAway(net, c, 0.1, rand, cars); return; }
      const x0 = c.px, z0 = c.pz;
      api.trafficDrive(net, c, cars, 0.1, rand, people, now);
      if (c.off) { town.leftTown++; return; }
      moved[i] += Math.hypot(c.px - x0, c.pz - z0);
      if (c.atLight === 'red' && c.speed < 0.3) town.atRed++;
      if (c.stop && c.stop.kind === 'yield') town.madeWay++;
      if (c.stop && c.stop.kind === 'bus' && c.stop.phase === 'wait') town.busStood++;
      if (c.stop && c.stop.kind === 'drop' && c.stop.phase === 'wait') town.vanStood++;
      if (c.arc) town.onCurves++;
      if ((c.shift || 0) < -0.4 && !c.onCall) town.wentRound++;
    });
    for (let i = 0; i < cars.length; i++) for (let j = i + 1; j < cars.length; j++) {
      const p = cars[i], q = cars[j];
      if (p.off || q.off || p.arc || q.arc || p.lane !== q.lane || p.dir !== q.dir || (p.laneIdx || 0) !== (q.laneIdx || 0) || Math.hypot(p.ox, p.oz) > 0.15 || Math.hypot(q.ox, q.oz) > 0.15) continue;
      if (Math.abs((p.shift || 0) - (q.shift || 0)) > 1.8) continue;
      const g = Math.abs(p.d - q.d) - ((p.long || 0) + (q.long || 0)) / 2;
      town.minGap = Math.min(town.minGap, g);
      if (g < 4.8) {
        town.tooClose++;
        const what = (c) => `${c.kind}${c.stop ? ':' + c.stop.kind + '-' + c.stop.phase : ''}${c.onCall ? ':call' : ''}${c.atLight ? ':' + c.atLight : ''}${c.cameInJust ? ':in' : ''} v${Math.round(c.speed)} s${r2(c.shift || 0)}`;
        const key = [what(p), what(q)].sort().join(' | ');
        closeKinds[key] = (closeKinds[key] || 0) + 1;
      }
    }
    feet.forEach((p, i) => {
      const x0 = p.px, z0 = p.pz;
      const pose = api.passerStep(net, p, 0.1, rand, cars, now);
      walked[i] += Math.hypot(pose.x - x0, pose.z - z0);
      if (p.atLight) town.peopleAtLights++;
      // (somebody who is on a bus, or indoors, is not in the street)
      if (!p.inside) cars.forEach((c) => { if (!c.off && c.speed > 1.5 && Math.hypot(c.px - pose.x, c.pz - pose.z) < 1.5) town.runOver++; });
    });
  }
  cars.forEach((c) => { town.kinds[c.kind] = (town.kinds[c.kind] || 0) + 1; });
  town.leastDriven = Math.round(Math.min(...moved)); town.leastWalked = Math.round(Math.min(...walked));
  town.crossed = feet.reduce((n, p) => n + (p.crossed || 0), 0);
  town.wentIn = feet.reduce((n, p) => n + (p.wentIn || 0), 0); town.rode = feet.reduce((n, p) => n + (p.rode || 0), 0);
  town.gotOff = feet.reduce((n, p) => n + (p.gotOff || 0), 0); town.stillOnABus = feet.filter((p) => p.visit && p.visit.phase === 'ride').length;
  town.waitedAtStops = feet.reduce((n, p) => n + (p.stoodAtStop || 0), 0);
  town.places = net.lanes.reduce((n, l) => n + (l.places || []).length, 0);
  town.minGap = r2(town.minGap);
  town.closeKinds = closeKinds;
  out.town = town;
}
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "needs Node to run the viewer's own code")
class TheRulesOfTheRoad(unittest.TestCase):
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

    def test_nobody_is_put_back_at_the_start_of_a_street_that_stops(self):
        # (they were, and a street that begins at a junction then had cars appearing on top of one another in it)
        got = self.got["ends"]
        self.assertTrue(got["off"])                                  # it drove out of the town
        self.assertEqual(got["left"], 1)
        self.assertLess(got["jump"], 1.0)                            # and was never seen to jump
        self.assertEqual(got["into"], 0)                             # no one turns into a one-way street that goes nowhere

    def test_a_short_piece_of_road_joins_the_two_it_lies_between(self):
        got = self.got["ends"]
        self.assertTrue(got["over"])
        self.assertEqual((got["turnsBack"], got["started"], got["feet"]), (0, 0, 0))

    def test_the_lights_go_by_the_clock_and_never_show_green_both_ways(self):
        s = self.got["lights"]
        self.assertEqual(s["bothGo"], 0)
        self.assertEqual(s["times"], [15, 3, 2])
        self.assertEqual(s["a"], {"green": 15, "amber": 3, "red": 22})      # of every forty seconds
        self.assertEqual(s["b"], {"green": 15, "amber": 3, "red": 22})
        self.assertEqual(s["heldWrong"], 0)
        self.assertTrue(s["flipIsOther"])                                   # a junction that starts with its other way
        self.assertTrue(s["sameADayLater"])                                 # any view, any day: the same light

    def test_a_main_road_has_signals_where_another_road_meets_it(self):
        w = self.got["where"]
        self.assertTrue(w["cross"] and w["sameJunction"] and w["sameFlip"] and w["sameMainRoad"] and w["mainRunsEast"])
        self.assertEqual((w["arms"], w["teeArms"]), (4, 3))
        self.assertTrue(w["tee"])                                           # a side street that ends on a primary road
        self.assertIsNone(w["alongTheRoad"])                                # not where nothing meets it
        self.assertIsNone(w["backStreets"])                                 # not two back streets
        self.assertIsNone(w["sideStreet"])                                  # not a tertiary road and a side street ...
        self.assertTrue(w["mapped"])                                        # ... unless the map gives a signal there
        self.assertIsNone(w["bend"])                                        # a road that just carries on is no junction

    def test_each_way_into_a_junction_has_its_signal_head(self):
        w = self.got["where"]
        self.assertEqual((w["junctions"], w["heads"], w["headsAtTheCross"]), (2, 7, 4))
        main, other = w["sets"]
        self.assertEqual(len(set(main)), 1)
        self.assertEqual(len(set(other)), 1)
        self.assertNotEqual(main[0], other[0])
        # on the right of the traffic it is for (x east, z south): coming from the west it is to the south, and so round
        self.assertEqual(w["headPlaces"], [[-9.1, 7.0], [-6.0, -10.1], [6.0, 10.1], [9.1, -7.0]])

    def test_a_car_stops_at_the_line_for_red_and_goes_on_green(self):
        r = self.got["red"]
        self.assertTrue(r["sawRed"])
        self.assertEqual(r["stood"]["speed"], 0)
        self.assertEqual(r["stood"]["light"], "red")
        self.assertTrue(r["stood"]["braking"])                              # its brake lights are on while it stands
        self.assertLessEqual(r["stood"]["front"], r["stood"]["line"] + 0.3)
        self.assertGreater(r["stood"]["front"], r["stood"]["line"] - 3.0)   # at the line, not half a street short of it
        self.assertLessEqual(r["furthestInRed"] + 2.3, r["stood"]["line"] + 0.3)
        self.assertTrue(r["wentOnGreen"])
        self.assertTrue(r["amberNearWentThrough"])                          # too near to stop: on through
        self.assertLessEqual(r["amberFarStopped"][0], r["stood"]["line"] + 0.3)
        self.assertEqual(r["amberFarStopped"][1], 0)
        self.assertTrue(r["withNoClock"])                                   # (asked without a clock, nobody goes by signals)

    def test_somebody_on_foot_walks_over_while_the_cars_are_held(self):
        f = self.got["onFoot"]
        self.assertTrue(f["waitedAtLight"])
        self.assertEqual(f["steppedOutOnTheirRed"], 0)
        self.assertLessEqual(f["at15"], f["kerb"] + 0.2)                    # still at the kerb while the other road has green
        self.assertGreater(f["at35"], 166.0)                                # and over it once its cars are held
        self.assertGreater(f["withNoClock"], 160.0)
        self.assertEqual(f["overTheOtherRoad"], [False, True])
        self.assertEqual(f["overTheirOwnRoad"], [True, False])
        self.assertFalse(f["tooLateToStart"])                               # not when the cars are held for less than the walk takes
        self.assertIsNone(f["noSignalsThere"])

    def test_at_the_edge_a_car_drives_out_and_one_comes_in(self):
        e = self.got["edge"]
        self.assertEqual(e["entries"], ["t_cross+", "t_cross-", "t_main+", "t_main-"])
        self.assertEqual(e["mainEnds"], [True, True])
        self.assertFalse(e["deadEnd"])
        self.assertEqual(e["left"], {"off": True, "away": True, "leftTown": 1})
        self.assertEqual(e["rollCall"], 0)
        self.assertGreaterEqual(e["cameBackAfter"], 5)                      # it is away for a few seconds first
        self.assertLessEqual(e["cameBackAfter"], 26)
        self.assertFalse(e["cameIn"]["off"])
        self.assertLess(e["cameIn"]["nearTheEdge"], 6.0)
        self.assertTrue(e["cameIn"]["drivesInwards"])
        self.assertEqual(e["cameIn"]["count"], 1)
        self.assertEqual(e["atTheDeadEnd"], {"off": False, "dir": -1, "turnedRound": 1})

    def test_a_turn_is_one_curve_with_no_jump(self):
        c = self.got["curve"]
        self.assertEqual((c["onto"], c["turns"]), ("t_main", 1))
        self.assertGreater(c["framesOnTheCurve"], 20)
        self.assertLess(c["sidewaysJump"], 0.12)                            # it never moves further than it drives
        self.assertLess(c["mostTurnInAFrame"], 0.12)                        # it comes round, it does not snap round
        self.assertEqual(c["swing"], 0)
        self.assertLess(c["slowest"], 7.5)                                  # slowly round the corner
        self.assertGreater(c["cutsTheCorner"], 1.0)                         # a curve, not two straight lines
        self.assertEqual(c["along"], 1)
        self.assertGreater(c["rightOfTheWay"], 0.9)                         # in the right-hand lane of the road it joined

    def test_nobody_waits_for_a_bus_on_a_bridge(self):
        made = self.got["madeUpStops"]
        self.assertGreater(made["streets"], 0)
        self.assertEqual((made["bridges"], made["marked"]), (0, True))

    def test_a_bus_calls_at_its_stop_and_the_car_behind_goes_round(self):
        b = self.got["bus"]
        self.assertEqual(b["stop"], {"d": 200, "dir": 1})
        self.assertEqual(b["stops"], [[200, 1]])
        self.assertGreaterEqual(b["stood"], 9.0)
        self.assertLessEqual(b["stood"], 17.5)
        self.assertLess(abs(b["where"] - 200), 2.0)
        self.assertGreater(b["kerb"], 0.9)                                  # pulled in to the kerb
        self.assertTrue(b["doors"] and b["indicatedIn"] and b["indicatedOut"])
        self.assertLess(b["wentRound"], -0.9)                               # the car behind pulls out round it
        self.assertTrue(b["passed"])
        self.assertGreater(b["nearest"], 2.4)
        self.assertLess(b["behindStood"], 2.0)                              # without waiting for it
        self.assertTrue(b["after"]["served"])
        self.assertLess(b["after"]["shift"], 0.3)                           # the bus is back in its lane and on its way
        self.assertTrue(b["after"]["gone"] and b["after"]["behindGone"])    # (both drove on, out of the town)
        self.assertLess(abs(b["after"]["behindShift"]), 0.3)                # and so is the car

    def test_nobody_pulls_out_into_what_is_coming(self):
        o = self.got["busAndOncoming"]
        self.assertEqual(o["pulledOutIntoThem"], 0)
        self.assertGreater(o["stoodBehind"], 1.0)
        self.assertGreater(o["nearestOncoming"], 2.4)

    def test_a_van_makes_a_delivery_with_its_hazard_lights_going(self):
        v = self.got["van"]
        self.assertGreaterEqual(v["stood"], 12.0)
        self.assertLessEqual(v["stood"], 27.0)
        self.assertTrue(v["hazards"])
        self.assertGreater(v["kerb"], 0.5)
        self.assertLess(v["wentRound"], -0.5)
        self.assertGreater(v["nearest"], 2.3)
        self.assertTrue(v["goneOn"] and v["nextIn"])

    def test_a_car_parks_at_the_kerb_when_its_hour_is_over_and_pulls_out_again(self):
        p = self.got["parking"]
        self.assertEqual(p["changed"], [1, 0, 1])
        self.assertTrue(p["parked"]["parked"] and p["parked"]["aside"])
        self.assertFalse(p["parked"]["off"])                                # it is still there to be seen
        self.assertEqual(p["parked"]["speed"], 0)
        self.assertGreater(p["parked"]["kerb"], 0.5)
        self.assertTrue(p["still"])
        self.assertFalse(p["after"]["parked"])
        self.assertTrue(p["after"]["moving"])
        self.assertLess(p["after"]["shift"], 0.3)
        self.assertEqual(p["othersTurnIn"], [1, True, False])

    def test_everybody_makes_way_for_a_police_car_on_a_call(self):
        p = self.got["police"]
        self.assertEqual(p["onCallSecondsIn240"], 40)
        self.assertTrue(p["madeWay"] and p["oncomingMadeWay"])
        self.assertGreater(p["stoodAside"], 0.5)
        self.assertTrue(p["passed"])
        self.assertGreater(p["policeFastest"], p["limit"] * 1.25)
        self.assertLess(p["policeShift"], -0.5)                             # down the middle of the road
        self.assertGreater(p["nearest"], 2.3)
        self.assertTrue(p["goneOnAfter"])
        self.assertEqual(p["offACall"], {"sirens": 0, "madeWay": False})

    def test_rain_keeps_people_in_and_slows_the_cars(self):
        r = self.got["rain"]
        self.assertEqual(r["wet"], [1, 0, 0])
        self.assertAlmostEqual(r["speed"][1] / r["speed"][0], 0.8, delta=0.02)
        self.assertGreater(r["gapBehindAStandingCar"][1], r["gapBehindAStandingCar"][0] + 1.5)   # more room in the wet
        self.assertEqual((r["feet"], r["cars"]), (0.4, 0.9))

    def test_somebody_passing_a_shop_may_go_in_and_come_out_again(self):
        s = self.got["shop"]
        self.assertEqual(s["place"], {"d": 160, "side": 1, "far": 10, "kind": "shop"})
        self.assertEqual([s["tooNear"], s["tooFar"], s["pastTheEnd"]], [None, None, None])
        self.assertEqual(s["phases"], ["to", "in", "back"])
        self.assertTrue(s["facedTheDoor"] and s["facedTheRoad"] and s["stoodStill"])
        self.assertAlmostEqual(s["door"], 9.6, delta=0.05)                  # at the door, not through the wall
        self.assertLessEqual(s["furthestFromRoad"], 9.65)
        self.assertGreaterEqual(s["inside"], 20.0)                          # out of sight for a while
        self.assertLessEqual(s["inside"], 91.0)
        self.assertEqual((s["wentIn"], s["backOnThePavement"], s["inRoad"]), (1, 0, 0))
        self.assertTrue(s["walkedOn"])                                      # and on along the street, not straight back in
        self.assertFalse(s["otherSide"] or s["notToday"])
        self.assertGreater(s["chances"]["shop"], s["chances"]["door"])

    def test_somebody_sits_on_a_bench_but_not_in_the_rain(self):
        b = self.got["bench"]
        self.assertEqual(b["place"], {"far": 8.5, "kind": "bench"})
        self.assertGreaterEqual(b["sat"], 20.0)
        self.assertLessEqual(b["sat"], 81.0)
        self.assertEqual(b["faced"], -1)                                    # facing the road
        self.assertAlmostEqual(b["z"], 7.95, delta=0.05)                    # on the seat
        self.assertEqual(b["palOnBench"], [0.7, 0])                        # whoever is with them sits beside them
        self.assertEqual(b["palWalksOnTheFarSideFromTheRoad"], [0, -0.7])   # (they walk on the north pavement: further north)
        self.assertAlmostEqual(b["walked"][1] / b["walked"][0], 1.25, delta=0.02)   # everybody hurries in the rain
        self.assertEqual(b["satInTheRain"], 0)
        self.assertEqual(b["seated"], [True, True, True])

    def test_somebody_waits_at_a_stop_and_rides_the_bus_to_the_next(self):
        s = self.got["busStop"]
        self.assertEqual(s["stops"], [[80, 1], [240, 1]])
        self.assertGreater(s["waited"], 1.0)
        self.assertEqual((s["rode"], s["gotOff"]), (1, 1))
        self.assertGreater(s["on"], 8.0)
        self.assertTrue(s["hiddenOnBus"])
        self.assertEqual(s["withTheBus"], 0)
        self.assertLess(abs(s["gotOffAt"] - 240), 2.5)                      # at the next stop along
        self.assertAlmostEqual(s["kerb"], 4.8, delta=0.1)                   # stepping down at the kerb
        self.assertEqual(s["stoodInRoad"], 0)
        self.assertTrue(s["walkingAgain"])
        self.assertGreater(s["onThePavement"], 5.0)

    def test_some_walk_in_pairs_and_most_have_an_umbrella_for_the_rain(self):
        c = self.got["company"]
        self.assertGreater(c["people"], 60)
        self.assertAlmostEqual(c["pairs"], 0.18, delta=0.08)
        self.assertAlmostEqual(c["umbrellas"], 0.7, delta=0.1)

    def test_what_the_town_sounds_like_from_where_the_view_is(self):
        s = self.got["sound"]
        quiet = s["empty"]
        self.assertEqual((quiet["engine"], quiet["tyres"], quiet["steps"], quiet["rain"], quiet["siren"]), (0, 0, 0, 0, 0))
        self.assertEqual(quiet["birds"], 1)                                  # a still morning: the birds
        self.assertGreater(s["nearCar"]["engine"], 4 * s["farCar"]["engine"])   # a car close by is much the louder
        self.assertGreater(s["farCar"]["engine"], 0)
        self.assertLess(s["standingCar"]["engine"], s["nearCar"]["engine"])  # ticking over is quieter than pulling
        self.assertLess(s["standingCar"]["pitch"], s["nearCar"]["pitch"])    # and lower
        self.assertEqual(s["standingCar"]["tyres"], 0)
        self.assertEqual((s["jam"]["engine"], s["jam"]["tyres"]), (1, 1))    # never louder than full
        self.assertGreater(s["wetRoad"]["tyres"], s["nearCar"]["tyres"])     # tyres hiss on a wet road
        self.assertEqual((s["wetRoad"]["rain"], s["wetRoad"]["birds"]), (1, 0))   # rain is heard, and no bird sings in it
        self.assertEqual(s["night"]["birds"], 0)                             # nor at night
        self.assertGreater(s["oneWalker"]["steps"], 1.0)                     # footfalls a second
        self.assertGreater(s["crowd"]["steps"], s["oneWalker"]["steps"])
        self.assertLessEqual(s["crowd"]["steps"], 3.6)                       # a crowd is not a drum roll
        self.assertGreater(s["crowd"]["stepGain"], s["oneWalker"]["stepGain"])   # the nearest is the loudest
        self.assertEqual(s["farWalker"]["steps"], 0)
        self.assertGreater(s["police"][0], 0.5)                              # a siren carries
        self.assertGreater(s["police"][0], 5 * s["police"][1])
        self.assertEqual(s["police"][2], 0)                                  # a car that is not on a call has none

    def test_a_car_kept_waiting_sounds_its_horn_once(self):
        h = self.got["horn"]
        self.assertEqual(h["horns"], 1, h)
        self.assertAlmostEqual(h["hornAt"], 5.0, delta=0.3)                  # after five seconds of being kept waiting

    def test_a_view_that_follows_shows_the_town_of_the_view_that_leads(self):
        s = self.got["shared"]
        self.assertTrue(s["sameNames"])                                     # a car has the same name in every view
        self.assertGreater(s["cars"], 80)
        # left to themselves two views drift apart: within 90 s most cars are somewhere else
        self.assertLess(s["alone"]["together"], 0.5, s)
        # told every two seconds, the following view has nearly every car where the leading one has it, even at
        # the moment it has gone longest without hearing
        self.assertGreater(s["together"], 0.9, s)
        self.assertGreater(s["end"]["together"], 0.9, s)
        self.assertLess(s["end"]["far"], 0.04, s)
        self.assertGreater(s["peopleTogether"], 0.8, s)                      # (somebody on a crossing is left to finish it)
        self.assertEqual(s["nan"], 0)
        # cars it has lost are named to it eight at a time, and come back the cars they were, where they are
        self.assertEqual(s["again"], {"lost": 10, "told": 8, "wereLost": True, "made": 8, "asItWas": 8, "inPlace": 8, "noSuch": 0})
        # what it hears is up to two seconds old: a car that has turned the corner since is not pulled back
        self.assertLess(s["movedEachTime"], 6, s)                            # (of some 170 cars and people)
        self.assertLess(s["bytes"], 24000)                                  # what is said every two seconds is small
        self.assertEqual(set(s["rowKinds"]) | set(s["personRowKinds"]), {"string", "number"})   # names and numbers only

    def test_a_view_with_less_of_the_town_loaded_follows_with_what_it_has(self):
        s = self.got["shared"]["part"]
        self.assertGreater(s["found"], 0)
        self.assertLessEqual(s["found"], s["cars"])
        self.assertLess(s["found"], s["ofAll"])

    def test_nonsense_in_place_of_a_town_does_no_harm(self):
        s = self.got["shared"]
        self.assertFalse(s["threw"], s["threw"])
        self.assertEqual(s["harmed"], 0)

    def test_four_minutes_of_the_whole_town_with_its_signals(self):
        t = self.got["town"]
        self.assertGreater(t["junctions"], 10)
        self.assertGreaterEqual(t["heads"], t["junctions"] * 3)
        self.assertGreater(t["atRed"], 500)                                 # cars stand at red lights
        self.assertGreater(t["peopleAtLights"], 100)                        # and people wait for theirs
        self.assertGreater(t["crossed"] + t["leastWalked"], 60)
        self.assertEqual(t["tooClose"], 0, t["minGap"])
        self.assertEqual(t["runOver"], 0)
        self.assertGreater(t["leastDriven"], 150)                           # nobody is stuck: signals, stops and all
        self.assertGreater(t["leftTown"], 20)
        self.assertGreater(t["onCurves"], 500)
        self.assertGreater(t["busStood"], 100)
        self.assertGreater(t["kinds"].get("bus", 0), 0)
        self.assertGreater(t["places"], 100)
        self.assertGreater(t["wentIn"], 10)                                 # people went in at doors
        self.assertEqual(t["rode"], t["gotOff"] + t["stillOnABus"])         # whoever got on a bus got off it, or is on it yet


if __name__ == "__main__":
    unittest.main()

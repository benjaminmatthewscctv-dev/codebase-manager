'use strict';
/* The town's people on foot (the 3D viewer, web/world.js): the pavements they keep to, how they cross a road and
   wait for the lights, and where they go: into a shop, onto a bench, to a bus stop and onto the bus. Plain numbers
   and lists (no three.js): the tests run these in Node. Loaded after world-traffic.js and before world.js. */
(function (root) {
  const R = root.CBMRules || (root.CBMRules = {});
  const {
    PASSER_ROADS, TRAFFIC_JOIN_M, TRAFFIC_LANE_M, laneStops, signalFor, textHash, trafficCells, trafficSignalAt,
  } = R;

  const PASSER_MAX = 64;              // people on foot in the whole loaded world

  const PASSER_PER_CHUNK = 10;        // people on foot one chunk starts with

  function passerEdge(p) {
    // how far from the middle of their road somebody walks: on its pavement (or on the kerb of a service road)
    return p.lane.width / 2 + (p.lane.hw === 'service' ? 0.5 : 1.8) * (0.25 + 0.5 * (p.keep || 0));
  }

  function passerPose(p) {
    // -> where somebody on foot is and the way they face: on the pavement beside their road, part of the way
    //    over it while they cross, or coming round a corner onto it
    const lane = p.lane, cum = lane.cum, pts = lane.pts;
    const d = Math.max(0, Math.min(lane.total, p.d));
    let i = p.segHint || 0;
    if (i > cum.length - 2 || cum[i] > d || cum[i + 1] < d) { i = 0; while (i < cum.length - 2 && cum[i + 1] < d) i++; }
    p.segHint = i;
    const segLen = Math.max(0.01, cum[i + 1] - cum[i]), f = (d - cum[i]) / segLen;
    const fx = (pts[i + 1][0] - pts[i][0]) / segLen, fz = (pts[i + 1][1] - pts[i][1]) / segLen;
    // (`away`: how far beyond their line on the pavement they are, on the way to a door or a bench)
    const off = p.side * (passerEdge(p) + (p.away || 0)) * (1 - 2 * (p.cross || 0));   // + is to the right of the way the road's points run
    const bx = pts[i][0] + (pts[i + 1][0] - pts[i][0]) * f - fz * off, bz = pts[i][1] + (pts[i + 1][1] - pts[i][1]) * f + fx * off;
    let hx = fx * p.dir, hz = fz * p.dir;
    if ((p.cross || 0) > 0) { hx = fz * p.side; hz = -fx * p.side; }   // on the way over: they face the other side
    const ol = Math.hypot(p.ox || 0, p.oz || 0);
    if (ol > 0.3) { hx = -p.ox / ol; hz = -p.oz / ol; }                // coming round a corner: they face where they walk
    if (p.visit) {
      // going to a door or a bench they face it; coming back, sitting or waiting they face the road
      const out = p.visit.phase === 'to' ? 1 : -1;
      hx = -fz * p.side * out; hz = fx * p.side * out;
    }
    const pose = { x: bx + (p.ox || 0), z: bz + (p.oz || 0), bx, bz, hx, hz, yaw: Math.atan2(hx, hz) };
    if (p.pal) {
      // whoever walks with them is beside them, on the side away from the road
      const s = (p.visit || (p.cross || 0) > 0 ? 1 : p.side * p.dir) * 0.7;
      pose.pal = { x: pose.x - hz * s, z: pose.z + hx * s };
    }
    return pose;
  }

  function passerWays(net, lane, i, every) {
    // -> the streets somebody on foot can go on along from point i of a road (a one-way street either way);
    //    with `every`, every road that passes there, whether or not people walk beside it
    const cells = trafficCells(net), p = lane.pts[i], out = [];
    const gx = Math.floor(p[0] / 8), gz = Math.floor(p[1] / 8);
    for (let ax = gx - 1; ax <= gx + 1; ax++) for (let az = gz - 1; az <= gz + 1; az++) {
      (cells.get(`${ax}_${az}`) || []).forEach((v) => {
        const o = v.lane, j = v.i;
        if (o === lane || (!every && !PASSER_ROADS[o.hw]) || Math.hypot(o.pts[j][0] - p[0], o.pts[j][1] - p[1]) > TRAFFIC_JOIN_M) return;
        [[1, j, j + 1], [-1, j, j - 1]].forEach(([dir, from, to]) => {
          if (to < 0 || to >= o.pts.length) return;
          const len = Math.abs(o.cum[to] - o.cum[from]) || 1;
          out.push({ lane: o, d: o.cum[j], dir, hx: (o.pts[to][0] - o.pts[from][0]) / len, hz: (o.pts[to][1] - o.pts[from][1]) / len });
        });
      });
    }
    return out;
  }

  function passerSpans(net, lane) {
    // -> the stretches of a street where its pavement runs over another street: [{from, to, at, end}], in order
    //    along it. `at` is the point of the street where the other one meets it; `end`: the street stops there.
    trafficCells(net);                                         // (a network that has changed forgets every road's spans)
    if (lane.spans) return lane.spans;
    const spans = [], pts = lane.pts, last = pts.length - 1;
    pts.forEach((pt, i) => {
      const k = Math.min(i, last - 1), len = Math.max(0.01, lane.cum[k + 1] - lane.cum[k]);
      const fx = (pts[k + 1][0] - pts[k][0]) / len, fz = (pts[k + 1][1] - pts[k][1]) / len;
      let half = 0;
      passerWays(net, lane, i, true).forEach((w) => {
        const skew = Math.abs(fx * w.hz - fz * w.hx);            // 1: it crosses square on; 0: it runs the same way
        if (skew < 0.3) return;                                  // the same road carrying on is nothing to walk over
        half = Math.max(half, w.lane.width / 2 / Math.max(0.5, skew));
      });
      if (!half) return;
      const from = Math.max(0, lane.cum[i] - half - 0.4), to = Math.min(lane.total, lane.cum[i] + half + 0.4);
      const prev = spans[spans.length - 1];
      if (prev && from <= prev.to) { prev.to = Math.max(prev.to, to); prev.end = prev.end || i === last; }
      else spans.push({ from, to, at: i, end: i === 0 || i === last });
    });
    lane.spans = spans;
    return spans;
  }

  function passersToMind(passers, into) {
    // -> the people on foot a driver has to mind, added to `into`: those in the road, and those rounding a corner
    const people = into || [];
    passers.forEach((p) => {
      if (p.off || p.px === undefined) return;
      if (p.inRoad) people.push({ x: p.px, z: p.pz, crossing: true });
      else if (p.atCorner) people.push({ x: p.px, z: p.pz });
    });
    return people;
  }

  function passerMayCross(p, cars) {
    // -> whether the road is clear enough to step out into: no moving car near that is coming their way
    const list = cars || [];
    for (let i = 0; i < list.length; i++) {
      const c = list[i];
      if (c.off || c.px === undefined || (c.speed || 0) < 1.5) continue;
      const dx = p.px - c.px, dz = p.pz - c.pz, dist = Math.hypot(dx, dz);
      if (dist < 24 && dx * c.hx + dz * c.hz > dist * 0.5) return false;
    }
    return true;
  }

  // ---- Somewhere to go. People on foot are not only walking past. Along a street there are places: the doors
  // of its shops and its other buildings, its benches, its bus stops. Somebody passing one may turn off the
  // pavement and go in (they are out of sight a while, and come out again), sit down on the bench a while, or
  // wait at the stop: when a bus is standing there they may get on, and they get off at a stop further along
  // its way. In the rain nobody sits, more go in, and everybody hurries. Some people walk in pairs.
  const PASSER_PLACE_REACH_M = 26;    // a door further than this from the middle of the road belongs to another street

  const PASSER_GOES = { shop: 0.3, door: 0.05, bench: 0.12, stop: 0.3 };   // the chance of stopping at a place they pass

  function laneAddPlace(lanes, x, z, kind, inset) {
    // A place at (x, z) that somebody can go to from the pavement of the street nearest to it. `inset`: how far
    // its door is from (x, z) towards the street (half the depth of a building given by its middle).
    // -> {lane, d, side, far: metres from the middle of the road to the door, kind}, or null when no street is near
    let best = PASSER_PLACE_REACH_M + (inset || 0), at = null;
    lanes.forEach((lane) => {
      if (!PASSER_ROADS[lane.hw]) return;
      for (let i = 0; i + 1 < lane.pts.length; i++) {
        const a = lane.pts[i], b = lane.pts[i + 1], sx = b[0] - a[0], sz = b[1] - a[1], len2 = sx * sx + sz * sz;
        if (len2 < 1e-9) continue;
        const f = ((x - a[0]) * sx + (z - a[1]) * sz) / len2;
        if (f < 0 || f > 1) continue;                              // (beside the road, not past its end)
        const off = Math.hypot(x - (a[0] + sx * f), z - (a[1] + sz * f));
        if (off < best) { best = off; at = { lane, d: lane.cum[i] + f * (lane.cum[i + 1] - lane.cum[i]), side: (x - a[0]) * -sz + (z - a[1]) * sx > 0 ? 1 : -1 }; }
      }
    });
    if (!at) return null;
    const far = best - (inset || 0);
    if (far < at.lane.width / 2 + 2.2) return null;                // on the kerb or in the road: nowhere to walk to
    const place = { d: at.d, side: at.side, far, kind };
    (at.lane.places = at.lane.places || []).push(place);
    at.lane.goTo = null;
    return Object.assign({ lane: at.lane }, place);
  }

  function lanePlaces(net, lane) {
    // -> the places along a street, in order along it: its doors and benches, and its bus stops
    trafficCells(net);
    if (lane.goTo) return lane.goTo;
    const all = (lane.places || []).slice();
    laneStops(net, lane).forEach((s) => all.push({ d: s.d, side: s.dir, far: lane.width / 2 + 1.4, kind: 'stop', id: s.id }));
    lane.goTo = all.sort((a, b) => a.d - b.d);
    return lane.goTo;
  }

  function passerVisit(net, p, dt, rand, cars, town) {
    // one frame of somebody who has turned off the pavement to a place: there, their time at it, and back
    const v = p.visit, place = v.place, wet = (town && town.wet) || 0;
    const reach = Math.max(0, place.far - passerEdge(p) - (place.kind === 'bench' ? 0.55 : 0.4));   // (a seat is sat on, a door is stood at)
    if (v.phase === 'to') {
      p.away = Math.min(reach, (p.away || 0) + p.pace * dt);
      if (p.away >= reach - 1e-6) {
        v.phase = 'in';
        v.t = place.kind === 'stop' ? 25 + 50 * rand() : place.kind === 'bench' ? 20 + 60 * rand() : 20 + 70 * rand();
        p.inside = place.kind === 'shop' || place.kind === 'door';
        p.sitting = place.kind === 'bench'; p.waiting = place.kind === 'stop';
        p.wentIn = (p.wentIn || 0) + (p.inside ? 1 : 0); p.sat = (p.sat || 0) + (p.sitting ? 1 : 0); p.stoodAtStop = (p.stoodAtStop || 0) + (p.waiting ? 1 : 0);
      }
    } else if (v.phase === 'in') {
      v.t -= dt;
      if (p.waiting && cars) {
        // a bus standing at this stop, with a few seconds yet before it goes: most of those waiting get on
        for (let i = 0; i < cars.length; i++) {
          const c = cars[i];
          if (c.kind !== 'bus' || c.off || !c.stop || c.stop.kind !== 'bus' || c.stop.phase !== 'wait' || c.stop.id !== place.id || c.stop.t < 2.5 || v.sawBus === c) continue;
          v.sawBus = c;
          if (rand() < 0.75) { v.phase = 'ride'; v.bus = c; v.from = place.id; v.t = 0; p.waiting = false; p.inside = true; p.rode = (p.rode || 0) + 1; }
          break;
        }
      }
      if (v.phase === 'in' && (v.t <= 0 || (p.sitting && wet))) { v.phase = 'back'; p.inside = false; p.sitting = false; p.waiting = false; }
    } else if (v.phase === 'ride') {
      // on the bus, out of sight; off at the next stop it stands at (or wherever it is after three minutes)
      const bus = v.bus;
      v.t += dt;
      const atAStop = bus.stop && bus.stop.kind === 'bus' && bus.stop.phase === 'wait' && bus.stop.id !== v.from;
      if (!bus.off && bus.lane && PASSER_ROADS[bus.lane.hw] && (atAStop || (v.t > 180 && (bus.speed || 0) < 0.5))) {
        p.lane = bus.lane; p.d = bus.d; p.side = bus.dir; p.dir = rand() < 0.5 ? 1 : -1; p.segHint = 0;
        p.cross = 0; p.over = null; p.ox = 0; p.oz = 0;
        p.away = bus.lane.width / 2 - 0.2 - passerEdge(p);         // at the kerb, by the door of the bus
        // (the stop they got off at is where they have just been: they do not turn round and wait there)
        const here = bus.stop && lanePlaces(net, bus.lane).filter((pl) => pl.kind === 'stop' && pl.id === bus.stop.id)[0];
        p.inside = false; v.phase = 'back'; v.place = here || { d: p.d, side: p.side, far: 0, kind: 'stop' };
        p.gotOff = (p.gotOff || 0) + 1;
      }
    } else {
      // back to their line on the pavement, and on along the street
      const left = Math.abs(p.away || 0), step = Math.min(left, p.pace * dt);
      p.away = (p.away || 0) - Math.sign(p.away || 0) * step;
      if (left - step < 1e-6) { p.away = 0; p.lastPlace = v.place; p.visit = null; }
    }
  }

  function passerLight(net, lane, i, town, own, need) {
    // Somebody at the kerb at point i of their street, where there are signals: may they walk?
    //  own false: over the street that meets theirs there, which they may while its cars are held;
    //  own true: over their own street, which they may while its own cars are held.
    // `need`: the seconds the walk takes; the cars must be held that long yet.
    // -> true, false, or null where there are no signals to go by
    if (!town || town.ms === undefined || i === undefined) return null;
    const sig = trafficSignalAt(net, lane, i);
    if (!sig) return null;
    const pts = lane.pts, k = Math.min(i, pts.length - 2), len = Math.max(0.01, lane.cum[k + 1] - lane.cum[k]);
    const fx = (pts[k + 1][0] - pts[k][0]) / len, fz = (pts[k + 1][1] - pts[k][1]) / len;
    const shows = own ? signalFor(sig, fx, fz, town.ms) : signalFor(sig, -fz, fx, town.ms);
    return shows.light === 'red' && shows.held >= need;
  }

  function passerStep(net, p, dt, rand, cars, town) {
    // one frame of somebody on foot -> where they are now. `town`: {ms: the time on the wall clock, which the
    // signals go by; wet} (may be left out: then nobody goes by signals)
    const done = () => {
      const pose = passerPose(p);
      p.px = pose.x; p.pz = pose.z; p.hx = pose.hx; p.hz = pose.hz; p.yaw = pose.yaw;
      // in the road (so drivers must mind them): on the way over it, walking over a side street, or cutting
      // across to a far corner
      p.inRoad = ((p.cross || 0) > 0.04 && p.cross < 0.96) || !!p.over || Math.hypot(p.ox || 0, p.oz || 0) > 2.5;
      p.atCorner = !p.inRoad && Math.hypot(p.ox || 0, p.oz || 0) > 0.6;   // rounding a corner: only in the way of a car whose line they are on
      return pose;
    };
    if (town && town.wet) dt *= 1 + 0.25 * town.wet;                // in the rain everybody hurries
    if (p.fix) {                                                    // a little off where the view that leads has them
      const step = p.fix * Math.min(1, dt * 3);
      p.d = Math.max(0.01, Math.min(p.lane.total - 0.01, p.d + step));
      p.fix = Math.abs(p.fix - step) < 0.03 ? 0 : p.fix - step;
    }
    if (p.visit) {
      passerVisit(net, p, dt, rand, cars, town);
      if (p.visit && p.visit.phase === 'ride') {                   // on a bus: they are where it is
        const bus = p.visit.bus;
        p.px = bus.px; p.pz = bus.pz; p.inRoad = false; p.atCorner = false;
        return { x: bus.px, z: bus.pz, hx: bus.hx, hz: bus.hz, yaw: Math.atan2(bus.hx, bus.hz) };
      }
      return done();
    }
    const ol = Math.hypot(p.ox || 0, p.oz || 0);
    if (((p.cross || 0) > 0 || p.over || ol > 0.5) && cars && (p.balked || 0) < 12) {
      // in the road, with a car right in front of them (one that is not standing there for their sake): they
      // hold back a moment instead of walking into it
      const fx = (p.px === undefined ? 0 : p.px) + (p.hx || 0) * 1.3, fz = (p.pz === undefined ? 0 : p.pz) + (p.hz || 0) * 1.3;
      let blocked = false;
      for (let i = 0; i < cars.length && !blocked; i++) {
        const c = cars[i];
        blocked = !c.off && c.px !== undefined && !(c.yielding && (c.speed || 0) < 0.5) && Math.abs(c.px - fx) < 3.2 && Math.abs(c.pz - fz) < 3.2 && Math.hypot(c.px - fx, c.pz - fz) < 3.2;
      }
      if (blocked) { p.balked = (p.balked || 0) + dt; return done(); }
    }
    if (!((p.cross || 0) > 0 || p.over || ol > 0.5)) p.balked = 0;
    if (ol > 0.02) {                                             // round a corner onto the next street: they walk over to it
      const step = Math.min(ol, p.pace * dt);
      p.ox -= (p.ox / ol) * step; p.oz -= (p.oz / ol) * step;
      return done();
    }
    if ((p.wait || 0) > 0) {                                     // standing a moment
      p.wait -= dt;
      if (p.wait <= 0 && p.wantsOver) {
        // at a corner with signals they go over on their light; anywhere else, when the road is clear
        const light = p.kerbAt && p.kerbAt.lane === p.lane ? passerLight(net, p.lane, p.kerbAt.i, town, true, (2 * passerEdge(p)) / (p.pace * 1.2)) : null;
        if (light === false) { p.wait = 0.9; p.atLight = true; }
        else if (light || p.wantsOver > 6 || passerMayCross(p, cars)) { p.wantsOver = 0; p.cross = 0.001; p.kerbAt = null; p.atLight = false; }
        else { p.wantsOver += 1; p.wait = 0.9; }                 // a car is coming: they look again in a moment
      }
      return done();
    }
    if ((p.cross || 0) > 0) {                                    // over the road, a little brisker than they walk
      p.cross += (p.pace * 1.2 * dt) / (2 * passerEdge(p));
      if (p.cross >= 1) { p.side = -p.side; p.cross = 0; p.crossed = (p.crossed || 0) + 1; }
      return done();
    }
    const lane = p.lane, nd = p.d + p.dir * p.pace * dt;
    // the next place ahead where this pavement runs over another street
    const spans = passerSpans(net, lane);
    let span = null;
    for (let k = 0; k < spans.length && !span; k++) {
      const s = spans[p.dir > 0 ? k : spans.length - 1 - k];
      if (p.dir > 0 ? s.to > p.d + 1e-6 : s.from < p.d - 1e-6) span = s;
    }
    const reaches = span && (p.dir > 0 ? nd >= span.from : nd <= span.to);
    if (reaches && p.over !== span) {
      // At the kerb of the street ahead: round the corner onto it, over it and straight on, or over their own street.
      const was = passerPose(p);
      const ways = passerWays(net, lane, span.at).filter((w) => w.hx * was.hx + w.hz * was.hz > -0.5);
      const roll = rand();
      let take = null;
      if (ways.length && (span.end || roll < 0.3)) {
        const weight = ways.map((w) => { const on = w.hx * was.hx + w.hz * was.hz; return span.end ? (on > 0.8 ? 3 : 1) : (on > 0.9 ? 0 : 1); });
        let pick = rand() * weight.reduce((s, w) => s + w, 0);
        for (let k = 0; k < ways.length; k++) { pick -= weight[k]; if (weight[k] > 0 && pick <= 0) { take = ways[k]; break; } }
      }
      if (take) {
        // onto the pavement of the new street that is nearer to where they stand, just past the corner
        const keep = { lane: p.lane, d: p.d, dir: p.dir, side: p.side };
        const along = Math.min(passerEdge(p), Math.max(0, take.lane.total - 1));
        p.lane = take.lane; p.dir = take.dir; p.segHint = 0;
        p.d = Math.max(0, Math.min(take.lane.total, take.d + take.dir * along));
        p.side = 1; const a = passerPose(p);
        p.side = -1; const b = passerPose(p);
        const nearA = Math.hypot(a.x - was.x, a.z - was.z) <= Math.hypot(b.x - was.x, b.z - was.z);
        const now = nearA ? a : b;
        p.side = nearA ? 1 : -1;
        p.ox = was.x - now.x; p.oz = was.z - now.z;
        if (Math.hypot(p.ox, p.oz) > 1.5 && !passerMayCross(p, cars)) {
          // that corner is over the road and a car is coming: they do not step out, they stay on their own street
          Object.assign(p, keep, { ox: 0, oz: 0, segHint: 0 });
          take = null;
        } else { p.turns = (p.turns || 0) + 1; p.over = null; p.kerbTries = 0; return done(); }
      }
      if (span.end) {                                            // their street stops here: back the way they came
        p.dir = -p.dir; p.turnsBack = (p.turnsBack || 0) + 1; p.over = null;
        if (rand() < 0.6) { p.wantsOver = 1; p.wait = 0.6; }     // along the other side of the street
        return done();
      }
      if (roll > 0.86) { p.wantsOver = 1; p.wait = 0.6; p.kerbAt = { lane, i: span.at }; return done(); }   // over their own street, here at the corner
      const light = passerLight(net, lane, span.at, town, false, (span.to - span.from) / p.pace);
      if (light === false) { p.wait = 0.9; p.atLight = true; return done(); }   // the light is against them: they wait at the kerb
      p.atLight = false;
      if (light === null && (p.kerbTries || 0) < 7 && !passerMayCross(p, cars)) {  // a car is coming: they wait at the kerb and look again
        p.kerbTries = (p.kerbTries || 0) + 1; p.wait = 0.9;
        return done();
      }
      p.kerbTries = 0; p.over = span;                            // over the street ahead and on along their own
    }
    if (p.over && !(nd >= p.over.from && nd <= p.over.to)) p.over = null;   // across
    if (nd <= 0 || nd >= lane.total) {
      // The end of this piece of the street. Where the street carries on (into the next chunk) so do they, on the
      // same pavement; where nothing leads on (the edge of what is loaded) they go back the way they came.
      const was = passerPose(p);
      const on = passerWays(net, lane, nd <= 0 ? 0 : lane.pts.length - 1).filter((w) => w.hx * was.hx + w.hz * was.hz > 0.8)[0];
      if (on) {
        p.lane = on.lane; p.d = on.d; p.dir = on.dir; p.segHint = 0; p.over = null;
        p.side = 1; const a = passerPose(p);
        p.side = -1; const b = passerPose(p);
        const nearA = Math.hypot(a.x - was.x, a.z - was.z) <= Math.hypot(b.x - was.x, b.z - was.z);
        p.side = nearA ? 1 : -1;
        p.ox = was.x - (nearA ? a : b).x; p.oz = was.z - (nearA ? a : b).z;
        return done();
      }
      p.d = Math.max(0, Math.min(lane.total, nd)); p.dir = -p.dir; p.turnsBack = (p.turnsBack || 0) + 1;
      if (rand() < 0.6) { p.wantsOver = 1; p.wait = 0.6; }
      return done();
    }
    if (!p.over) {
      // a place on their side of the street that this step takes them past: they may turn off to it
      const places = lanePlaces(net, lane), wet = (town && town.wet) || 0;
      for (let k = 0; k < places.length; k++) {
        const pl = places[k];
        if (pl.side !== p.side || (pl.d - p.d) * p.dir < 0 || (pl.d - nd) * p.dir > 0 || pl === p.lastPlace) continue;
        if ((pl.kind === 'bench' && wet) || rand() > PASSER_GOES[pl.kind] * (wet && pl.kind === 'shop' ? 2 : 1)) continue;
        p.d = pl.d; p.visit = { place: pl, phase: 'to', t: 0 };
        return done();
      }
    }
    p.d = nd;
    if (!p.over && rand() < dt * 0.012) p.wait = 2 + rand() * 6; // stops for a moment: a window, a phone, a friend
    return done();
  }

  function sitPose() {
    // -> a figure's joints when it is sitting on a bench (as `walkerPose` gives them for walking)
    return { hipL: 1.45, hipR: 1.45, kneeL: 1.5, kneeR: 1.5, shoulderL: 0.35, shoulderR: 0.35, elbowL: 0.5, elbowR: 0.5, armOut: 0.06, lean: -0.06, twist: 0, bob: 0, drop: 0.42 };
  }

  function planChunkPassers(lanes, room) {
    // -> the people on foot a chunk starts with, without their figures: spread along the pavements of its streets
    const list = [];
    lanes.forEach((lane) => {
      const per = PASSER_ROADS[lane.hw];
      if (!per || lane.total < TRAFFIC_LANE_M) return;
      const count = Math.floor(lane.total / per + textHash(lane.id + 'pn'));
      for (let k = 0; k < count; k++) {
        const id = `${lane.id}~${k}`;
        list.push({
          id, lane, d: ((k + 0.1 + 0.8 * textHash(id + 'p')) / count) * lane.total, dir: textHash(id + 'd') < 0.5 ? 1 : -1,
          side: textHash(id + 's') < 0.5 ? 1 : -1, keep: textHash(id + 'k'), pace: 1.15 + 0.5 * textHash(id + 'v'),
          cross: 0, wait: 0, wantsOver: 0, ox: 0, oz: 0, rank: textHash(id + 'r'), out: textHash(id + 't'), home: lane.chunkKey,
          pal: textHash(id + 'pal') < 0.18,                        // somebody walks with them
          brolly: textHash(id + 'umb') < 0.7,                      // they have an umbrella with them for the rain
        });
      }
    });
    list.sort((a, b) => a.rank - b.rank);
    return list.slice(0, Math.max(0, Math.min(PASSER_PER_CHUNK, room)));
  }

  function startChunkPassers(net, lanes, room, opts) {
    // -> a chunk's people on foot as they are first seen: each already some way along their walk
    const o = opts || {}, rand = o.rand || Math.random, share = o.share === undefined ? 1 : o.share;
    return planChunkPassers(lanes, room).map((p) => {
      p.off = p.out > share;
      const span = 20 + rand() * 120;
      for (let t = 0; t < span; t += 0.5) passerStep(net, p, 0.5, rand, null);
      for (let more = 0; more < 60 && (p.over || Math.hypot(p.ox || 0, p.oz || 0) > 0.5); more++) passerStep(net, p, 0.5, rand, null);
      p.ox = 0; p.oz = 0; p.cross = 0; p.wait = 0; p.wantsOver = 0; p.kerbTries = 0;
      p.visit = null; p.away = 0; p.inside = false; p.sitting = false; p.waiting = false;
      const pose = passerPose(p);
      p.px = pose.x; p.pz = pose.z; p.hx = pose.hx; p.hz = pose.hz; p.yaw = pose.yaw; p.inRoad = !!p.over;
      return p;
    });
  }

  Object.assign(R, {
    passerEdge, passerPose, passerWays, passerSpans, passersToMind, passerMayCross, laneAddPlace, lanePlaces,
    passerVisit, passerLight, passerStep, sitPose, planChunkPassers, startChunkPassers, PASSER_MAX, PASSER_PER_CHUNK,
    PASSER_PLACE_REACH_M, PASSER_GOES,
  });
})(typeof globalThis !== 'undefined' ? globalThis : this);

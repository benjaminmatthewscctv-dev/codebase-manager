'use strict';
/* The town's traffic (the 3D viewer, web/world.js): how a car keeps its lane and its distance, takes a turn as a
   curve, stops for a red light, calls at a bus stop, makes a delivery, parks, makes way for a police car, leaves
   the town at its edge and comes in again. Plain numbers and lists (no three.js): the tests run these in Node.
   Loaded after world-roads.js and before world.js. */
(function (root) {
  const R = root.CBMRules || (root.CBMRules = {});
  const {
    PASSER_ROADS, TRAFFIC_BUS_LONG_M, TRAFFIC_LANE_M, TRAFFIC_PATH_M, laneStops, signalFor, textHash, trafficEndIsEdge,
    trafficEntries, trafficExits, trafficSignalAt,
  } = R;

  const TRAFFIC_PAINTS = ['#e2e8f0', '#1e293b', '#b91c1c', '#1d4ed8', '#f59e0b', '#15803d', '#64748b', '#f8fafc', '#7c3aed', '#0f766e'];

  const TRAFFIC_CLASSES = ['electric_sedan', 'offroad_suv', 'pickup_truck', 'gt_coupe', 'cargo_van', 'electric_sedan', 'offroad_suv'];

  const TRAFFIC_MAX = 160;            // moving cars in the whole loaded world

  const TRAFFIC_PER_CHUNK = 12;       // moving cars one chunk starts with

  const TRAFFIC_TURN_MPS = 4.5;       // how fast a car takes a turn at a junction

  const TRAFFIC_CRAWL_MPS = 1.2;      // how fast it edges past somebody standing in the road: too slow to hurt them

  function trafficPose(car) {
    // -> where a car is (in the right-hand lane of the way it is going) and the way it faces
    const lane = car.lane, cum = lane.cum, pts = lane.pts;
    const d = Math.max(0, Math.min(lane.total, car.d));
    let i = car.segHint || 0;
    if (i > cum.length - 2 || cum[i] > d || cum[i + 1] < d) { i = 0; while (i < cum.length - 2 && cum[i + 1] < d) i++; }
    car.segHint = i;
    const segLen = Math.max(0.01, cum[i + 1] - cum[i]);
    const f = (d - cum[i]) / segLen;
    const ux = ((pts[i + 1][0] - pts[i][0]) / segLen) * car.dir, uz = ((pts[i + 1][1] - pts[i][1]) / segLen) * car.dir;
    // two-way: lanes counted out from the middle, on the right; one-way: lanes across the whole road
    const idx = Math.min(car.laneIdx || 0, lane.lanesEachWay - 1);
    // (`shift`: how far to the right of the middle of its lane it is: pulled in to the kerb, or out round something)
    const side = (car.mid ? 0 : lane.laneW * (lane.oneway ? idx + 0.5 - lane.lanesEachWay / 2 : 0.5 + idx)) + (car.shift || 0);
    // x is east and z is south, so the right of the way (ux, uz) is (-uz, ux)
    const bx = pts[i][0] + (pts[i + 1][0] - pts[i][0]) * f - uz * side, bz = pts[i][1] + (pts[i + 1][1] - pts[i][1]) * f + ux * side;
    return { x: bx + (car.ox || 0), z: bz + (car.oz || 0), bx, bz, hx: ux, hz: uz, yaw: Math.atan2(ux, uz) };
  }

  function trafficGoesNowhere(net, way) {
    // -> whether a way on (`trafficExits`) is along a one-way street that stops inside the town with nothing leading on
    const lane = way.lane, end = way.dir > 0 ? lane.pts.length - 1 : 0;
    return !!lane.oneway && !trafficExits(net, lane, end).length && !trafficEndIsEdge(net, lane, end);
  }

  function trafficPlanAhead(net, car, rand) {
    // -> what the car does at the point of its road it comes to next, made up once and kept until it is there:
    //    {next, atEnd, take: the road it goes onto (or null), side: 1 a turn to the right, -1 to the left, 0 none}
    const lane = car.lane, cum = lane.cum, last = cum.length - 1;
    let next;                                                   // the point of the lane the car comes to next
    if (car.dir > 0) { next = 1; while (next < last && cum[next] <= car.d + 1e-6) next++; }
    else { next = last - 1; while (next > 0 && cum[next] >= car.d - 1e-6) next--; }
    const had = car.plan;
    if (had && had.lane === lane && had.next === next && had.dir === car.dir) return had;
    const atEnd = next === 0 || next === last;
    const from = lane.pts[next - car.dir], to = lane.pts[next], len = Math.hypot(to[0] - from[0], to[1] - from[1]) || 1;
    const hx = (to[0] - from[0]) / len, hz = (to[1] - from[1]) / len;               // the way it is going as it gets there
    let ways = trafficExits(net, lane, next).filter((w) => w.hx * hx + w.hz * hz > -0.5);   // never back the way it came
    const through = ways.filter((w) => !trafficGoesNowhere(net, w));
    if (through.length || !atEnd) ways = through;               // nor into a one-way street that just stops
    let take = null;
    if (ways.length && (atEnd || rand() < 0.22)) {
      // at the end of a road: mostly straight on; passing a side road: only ever a turn (straight on is its own lane)
      const weight = ways.map((w) => { const on = w.hx * hx + w.hz * hz; return atEnd ? (on > 0.8 ? 4 : 1) : (on > 0.9 ? 0 : 1); });
      let pick = rand() * weight.reduce((s, w) => s + w, 0);
      for (let k = 0; k < ways.length; k++) { pick -= weight[k]; if (weight[k] > 0 && pick <= 0) { take = ways[k]; break; } }
    }
    // (x is east and z is south, so the right of the way it is going is (-hz, hx))
    const toRight = take ? hx * take.hz - hz * take.hx : 0;
    car.plan = { lane, next, dir: car.dir, atEnd, take, side: toRight > 0.3 ? 1 : toRight < -0.3 ? -1 : 0 };
    return car.plan;
  }

  function trafficEnter(net, car, rand, others) {
    // brings a car into the town at one of its edges, if the road is clear there -> whether it came in
    const ins = trafficEntries(net);
    if (!ins.length) return false;
    const e = ins[Math.min(ins.length - 1, Math.floor(rand() * ins.length))];
    const probe = { lane: e.lane, d: e.dir > 0 ? Math.min(3, e.lane.total) : Math.max(0, e.lane.total - 3), dir: e.dir, laneIdx: car.laneIdx || 0 };
    const at = trafficPose(probe);
    if ((others || []).some((o) => o !== car && !o.off && o.px !== undefined && Math.hypot(o.px - at.x, o.pz - at.z) < 16)) return false;
    Object.assign(car, {
      lane: e.lane, d: probe.d, dir: e.dir, off: false, away: 0, plan: null, arc: null, stop: null, aside: false, shift: 0, ox: 0, oz: 0,
      segHint: 0, held: 0, waited: 0, signal: 0, signalFor: 0, speed: e.lane.speed * (car.pace || 1),
      px: at.x, pz: at.z, hx: at.hx, hz: at.hz, yaw: at.yaw, cameIn: (car.cameIn || 0) + 1,
    });
    return true;
  }

  function trafficAway(net, car, dt, rand, others, share) {
    // a car that has driven out of the town: the time it is gone runs down, then it comes in again somewhere
    // along the edge (unless it has turned in for this hour meanwhile) -> whether it came in just now
    if (!(car.away > 0)) return false;
    car.away -= dt;
    if (car.away > 0) return false;
    car.away = 0;
    if (share !== undefined && car.out !== undefined && car.out > share) return false;
    if (trafficEnter(net, car, rand, others)) return true;
    car.away = 2;
    return false;
  }

  function trafficStep(net, car, dist, rand) {
    // moves a car `dist` metres on: along its lane, and at a junction onto the road it takes from there
    const lane = car.lane, cum = lane.cum;
    const plan = trafficPlanAhead(net, car, rand), next = plan.next, atEnd = plan.atEnd, take = plan.take;
    const nd = car.d + car.dir * dist;
    if ((cum[next] - nd) * car.dir > 0) { car.d = nd; return; }  // not there yet
    const was = trafficPose(car);
    car.plan = null;
    if (take) {
      // its indicator on the side it turns to goes on blinking while it comes round
      car.signal = plan.side; car.signalFor = plan.side ? 1.8 : 0;
      car.lane = take.lane; car.d = take.d; car.dir = take.dir; car.turns = (car.turns || 0) + 1;
      if (car.arc && car.arc.lane === take.lane) { car.segHint = 0; return; }   // it is coming round on a curve (`trafficArc`)
    }
    else if (atEnd && (lane.oneway || trafficEndIsEdge(net, lane, next))) {
      // the edge of what is loaded: it drives on out of the town (and comes in again somewhere along the edge: `trafficAway`)
      // (a one-way street it cannot turn round in is the same. It is never put back at the start of its own street:
      // that is a junction in the middle of the town, with other cars on it)
      car.d = cum[next]; car.off = true; car.away = 5 + rand() * 20; car.speed = 0; car.arc = null; car.stop = null; car.aside = false;
      car.leftTown = (car.leftTown || 0) + 1;
      return;
    }
    else if (atEnd) { car.d = cum[next]; car.dir = -car.dir; car.turnsBack = (car.turnsBack || 0) + 1; }   // nothing leads on: turn round
    else { car.d = nd; return; }
    car.segHint = 0; car.ox = 0; car.oz = 0; car.arc = null;
    const now = trafficPose(car);
    car.ox = was.x - now.x; car.oz = was.z - now.z;             // it swings across to its new lane, it does not jump there
  }

  // ---- A turn is a curve. A car that is going to turn leaves the line of its lane a little before the junction
  // and comes round onto the line of its new lane a little after it, on one curve that touches both, facing
  // along the curve all the way: to the right it cuts in close to the corner, to the left it goes wide.
  function trafficArcStart(net, car, plan, toPoint) {
    // -> the curve for the turn the car is about to make ({x0, z0, cx, cz, x2, z2, ...}), or null when there is no room for one
    const take = plan.take, lane = car.lane;
    const before = Math.min(toPoint, Math.max(4, Math.min(9, take.lane.width / 2 + 2.5)));
    const room = (take.dir > 0 ? take.lane.total - take.d : take.d) - 0.5;
    const after = Math.min(room, Math.max(4, Math.min(9, lane.width / 2 + 2.5)));
    if (after < 2 || before < 1) return null;
    const p0 = trafficPose(car);
    const p2 = trafficPose({ lane: take.lane, d: take.d + take.dir * after, dir: take.dir, laneIdx: car.laneIdx, mid: car.mid, shift: car.shift });
    // where the two lines meet is what the curve bends round; lines that do not meet ahead of both (a road that
    // just carries on, a kink) get a curve through the point half-way
    const dx = p2.x - p0.x, dz = p2.z - p0.z, cross = p0.hx * p2.hz - p0.hz * p2.hx;
    let cx = (p0.x + p2.x) / 2, cz = (p0.z + p2.z) / 2;
    if (Math.abs(cross) > 0.25) {
      const s = (dx * p2.hz - dz * p2.hx) / cross, u = -(dx * p0.hz - dz * p0.hx) / cross;
      if (s > 0.3 && u > 0.3) { cx = p0.x + p0.hx * s; cz = p0.z + p0.hz * s; }
    }
    // how far round the curve each twelfth of it is, so that the car goes round at an even pace
    const lens = [0];
    for (let k = 1, lx = p0.x, lz = p0.z; k <= 12; k++) {
      const u = k / 12, v = 1 - u, x = v * v * p0.x + 2 * v * u * cx + u * u * p2.x, z = v * v * p0.z + 2 * v * u * cz + u * u * p2.z;
      lens.push(lens[k - 1] + Math.hypot(x - lx, z - lz)); lx = x; lz = z;
    }
    return { x0: p0.x, z0: p0.z, cx, cz, x2: p2.x, z2: p2.z, before, after, lens, from: lane, d0: lane.cum[plan.next], lane: take.lane, at: take.d };
  }

  function trafficArcPose(car) {
    // -> where a car that is coming round a turn is, and the way it faces; null (and the curve is done with) once it is round
    const arc = car.arc;
    if (!arc) return null;
    let gone;
    if (car.lane === arc.from) gone = arc.before - Math.abs(arc.d0 - car.d);
    else if (car.lane === arc.lane) gone = arc.before + Math.abs(car.d - arc.at);
    else { car.arc = null; return null; }
    const t = gone / (arc.before + arc.after);
    if (t >= 1 || t < -0.05) { car.arc = null; return null; }
    const lens = arc.lens, far = Math.max(0, t) * lens[12];
    let k = 0;
    while (k < 11 && lens[k + 1] < far) k++;
    const u = (k + (far - lens[k]) / Math.max(1e-6, lens[k + 1] - lens[k])) / 12, v = 1 - u;
    const x = v * v * arc.x0 + 2 * v * u * arc.cx + u * u * arc.x2, z = v * v * arc.z0 + 2 * v * u * arc.cz + u * u * arc.z2;
    let hx = v * (arc.cx - arc.x0) + u * (arc.x2 - arc.cx), hz = v * (arc.cz - arc.z0) + u * (arc.z2 - arc.cz);
    const hl = Math.hypot(hx, hz) || 1;
    hx /= hl; hz /= hl;
    return { x, z, bx: x, bz: z, hx, hz, yaw: Math.atan2(hx, hz), round: t };
  }

  function trafficRooms(car, others, wet) {
    // -> {follow, cross, shift}. `follow`: 1 when the lane ahead is clear, down to 0 when the car must stop for
    //    the one in front of it; `cross`: 0 when one crossing just ahead goes first (the lower id goes first, so no
    //    two wait for each other); `shift`: how far out of the middle of its lane it should go (to the left: below
    //    0) to get past something standing at the kerb, when the way round is clear.
    // A car in the next lane is not in its way. Something standing at the kerb (a bus at its stop, a van, a car
    // that has made way) is driven round: by the lane beside it where that is free, over the middle of the road
    // where nothing is coming; otherwise the car waits behind it.
    // (`cap`: the speed it can still stop from, gently, in the room it has behind whatever is in front of it)
    let follow = 1, cross = 1, cap = Infinity, aside = null, asideLat = 0, asideAhead = 0, asideLong = 0;
    const behind = (room, lead) => {
      follow = Math.min(follow, Math.max(0, room / 9));
      cap = Math.min(cap, Math.sqrt(2 * 4 * Math.max(0, room)) + Math.max(0, lead || 0));
    };
    const mine = car.shift || 0, gap = 6.5 + 2 * (wet || 0);
    for (let i = 0; i < others.length; i++) {
      const o = others[i];
      if (o === car || o.off || o.px === undefined) continue;
      const dx = o.px - car.px, dz = o.pz - car.pz, extra = ((o.long || 0) + (car.long || 0)) / 2;
      if (Math.abs(dx) > 16 + extra || Math.abs(dz) > 16 + extra) continue;
      const dist = Math.hypot(dx, dz);
      if (dist > 16 + extra || dist < 0.01) continue;
      const ahead = dx * car.hx + dz * car.hz, along = car.hx * o.hx + car.hz * o.hz;
      if (along > 0.92) {
        const lat = dz * car.hx - dx * car.hz;                  // how far to the right of it the other is
        if (o.aside && ahead > -6 - extra && Math.abs(lat + mine) <= 2.45 + Math.abs(mine)) {
          // standing at the kerb, on or beside the line of its lane: to be driven round
          if (!aside || ahead < asideAhead) { aside = o; asideLat = lat + mine; asideAhead = ahead; asideLong = extra; }
          continue;
        }
        if (ahead <= 0 || Math.abs(lat) > 2.45) continue;       // behind it, or in the next lane
        behind(dist - gap - extra, (o.speed || 0) * along);
      }
      else if (ahead < dist * 0.62) continue;                   // not ahead
      else if (along > 0.5) behind(dist - gap - extra, (o.speed || 0) * along);
      else if (along > -0.5 && dist < 11 + extra && o.id < car.id && !o.aside) cross = 0;
    }
    let shift = 0;
    if (aside && asideLat > -0.5) {
      const need = Math.min(0, asideLat - 2.5);                 // its line moves this far (to the left) to clear it
      const lane = car.lane, idx = Math.min(car.laneIdx || 0, lane.lanesEachWay - 1);
      const overMiddle = !lane.oneway && lane.laneW * (0.5 + idx) + need - 1.1 < 0.1;
      let clear = true;
      for (let i = 0; i < others.length && clear; i++) {
        const o = others[i];
        if (o === car || o === aside || o.off || o.px === undefined || o.aside) continue;
        const dx = o.px - car.px, dz = o.pz - car.pz;
        if (Math.abs(dx) > 75 || Math.abs(dz) > 75) continue;
        const ahead = dx * car.hx + dz * car.hz, along = car.hx * o.hx + car.hz * o.hz, lat = dz * car.hx - dx * car.hz + mine;
        if (along > 0.7) {
          // one in the lane it would move into, beside it or coming up
          if (Math.abs(lat) > 1.9 && Math.abs(lat - need) < 2.4 && ahead > -9 - (o.speed || 0) && ahead < asideAhead + 8) clear = false;
        }
        else if (overMiddle && along < -0.7 && ahead > 0 && ahead < 70 && Math.abs(lat - need) < 4.5) clear = false;   // one coming the other way
      }
      const inWay = asideAhead > 0 && mine - need > 0.45;          // it is not over far enough to be clear of it yet
      if (clear) {
        shift = need;
        // (it comes up slowly while it moves over, and never onto it)
        if (inWay) follow = Math.min(follow, asideAhead > 6.2 + asideLong ? Math.max(0.12, (asideAhead - gap - asideLong - 1) / 9) : 0);
      }
      else if (inWay) behind(asideAhead - gap - asideLong, 0);
    }
    else if (aside && asideAhead > 0 && Math.abs(asideLat - mine) < 2.3) behind(asideAhead - gap - asideLong, 0);
    return { follow, cross, shift, cap };
  }

  function trafficRoomAhead(car, others) {
    // -> 1 when the way is clear, down to 0 when the car must stop: for the car in front of it going its way, or
    //    for one crossing just ahead that goes first (see `trafficRooms`)
    const r = trafficRooms(car, others, 0);
    return Math.min(r.follow, r.cross);
  }

  function trafficRoomForPeople(car, people, turn, tired) {
    // -> 1 when nobody is in the car's path, down to 0 when it must stop for somebody on the road ahead of it.
    //    `people`: [{x, z, crossing}], whoever is on foot. Somebody on the pavement beside the road is not in its
    //    path; somebody who is on their way over the road is, even while they are still in the next lane.
    //    `turn`: {x, z, hx, hz, dist, half} when it is about to turn at a junction `dist` ahead onto a road going
    //    (hx, hz) from there: whoever is in that road just round the corner is in its path too.
    //    `tired`: it has waited its fill for the people who stand where they are (`stays`) and no longer counts them.
    let room = 1;
    const swing = Math.hypot(car.ox || 0, car.oz || 0);            // how far it still has to come across to its new lane
    const nose = 5.5 + (car.long || 0) / 2;
    for (let i = 0; i < people.length; i++) {
      const dx = people[i].x - car.px, dz = people[i].z - car.pz;
      if (Math.abs(dx) > 40 || Math.abs(dz) > 40 || (tired && people[i].stays)) continue;
      if (swing > 0.4 && Math.hypot(dx, dz) < Math.min(4.5, 2.2 + swing)) { room = 0; continue; }   // it is moving sideways: anybody close is in its way
      if (turn) {
        const ex = people[i].x - turn.x, ez = people[i].z - turn.z, on = ex * turn.hx + ez * turn.hz;
        if (on > -1.5 && on < 14 && Math.abs(ez * turn.hx - ex * turn.hz) < turn.half + 0.6) room = Math.min(room, Math.max(0, (turn.dist + Math.max(0, on) - nose) / 13));
      }
      const ahead = dx * car.hx + dz * car.hz;
      // (for somebody crossing, the lane next to its own counts as its path too)
      const reach = TRAFFIC_PATH_M + (people[i].crossing ? ((car.lane && car.lane.laneW) || 3.5) : 0);
      if (ahead < 0.4 || ahead > 24 || Math.abs(dz * car.hx - dx * car.hz) > reach) continue;
      room = Math.min(room, Math.max(0, (ahead - nose) / 13));              // it stops with its bumper three metres short
    }
    return room;
  }

  // ---- What stands at the kerb, and what makes way.
  //  * A bus keeps to the kerb lane and calls at every stop on its way: it pulls in, stands with its doors open
  //    for a quarter of a minute, indicates and pulls out when the lane is clear.
  //  * A van makes a delivery every few minutes: it pulls in to the kerb with its hazard lights going, and goes
  //    on again a while later.
  //  * A car that is turning in for the hour does not vanish where it can be seen: it parks at the kerb, and
  //    pulls out from there when its hour comes round again (`cityRollCall`).
  //  * A police car on a call (by the clock: forty seconds in every four minutes) drives half as fast again down
  //    the middle with its lights going; everybody ahead of it on its road, either way, pulls over and stands
  //    until it is by. It goes through a red light, slowly.
  const TRAFFIC_CALL_EVERY_S = 240, TRAFFIC_CALL_FOR_S = 40;

  function trafficOnCall(car, ms) {
    const t = (Number(ms) || 0) / 1000 + textHash(`${car.id}call`) * TRAFFIC_CALL_EVERY_S;
    return ((t % TRAFFIC_CALL_EVERY_S) + TRAFFIC_CALL_EVERY_S) % TRAFFIC_CALL_EVERY_S < TRAFFIC_CALL_FOR_S;
  }

  function trafficSirens(cars, ms) {
    // -> the police cars that are out on a call at this moment
    return (cars || []).filter((c) => c.kind === 'police' && !c.off && !c.parked && c.px !== undefined && trafficOnCall(c, ms));
  }

  function trafficKerbShift(car) {
    // -> how far to the right of the middle of its lane a car stands when it is at the kerb; null when it is not
    //    in the lane next to the kerb
    const lane = car.lane;
    if (Math.min(car.laneIdx || 0, lane.lanesEachWay - 1) !== lane.lanesEachWay - 1) return null;
    return Math.max(0.2, Math.min(1.6, lane.laneW / 2 - 1.25));
  }

  function trafficMayStopHere(net, car, toPoint) {
    // -> whether this is a place to pull in to the kerb: on a street, in the kerb lane, well clear of the junctions
    //    before and behind and of any bus stop
    const lane = car.lane;
    if (!PASSER_ROADS[lane.hw] || trafficKerbShift(car) === null || car.arc || toPoint < 30) return false;
    const plan = car.plan;
    if (!plan || Math.abs(lane.cum[plan.next - car.dir] - car.d) < 22) return false;
    return laneStops(net, lane).every((s) => Math.abs(s.d - car.d) > 26);
  }

  function trafficDrive(net, car, others, dt, rand, people, town) {
    // one frame of a car: its speed for the room it has, then on along the network.
    // `town` (all of it may be left out): {ms: the time on the wall clock, which the signals and the police go by;
    // wet: 0 dry to 1 raining; sirens: `trafficSirens`}
    const tw = town || {}, wet = tw.wet || 0;
    if (car.fix) {
      // it is a little off where the view that leads has it (`townApply`): made up over the next half second
      const step = car.fix * Math.min(1, dt * 3);                // (metres on the way it is going)
      car.d = Math.max(0.01, Math.min(car.lane.total - 0.01, car.d + car.dir * step));
      car.fix = Math.abs(car.fix - step) < 0.03 ? 0 : car.fix - step;
    }
    if (car.parked) {
      // parked at the kerb for the hour: it stands there until its hour comes round again
      if (car.parkWant) {
        const at = trafficPose(car);
        car.speed = 0; car.braking = false; car.signal = 0; car.aside = true; car.yielding = false;
        car.px = at.x; car.pz = at.z; car.hx = at.hx; car.hz = at.hz;
        return at;
      }
      car.parked = false; car.stop = { kind: 'park', phase: 'out', t: 1.2 };
    }
    const rooms = trafficRooms(car, others, wet);
    // Looking ahead to the junction it is coming to: it has made up its mind which way it goes there. For a turn
    // (or to turn round where the road ends) it indicates and slows down as it gets near, and it gives way to
    // a car already coming along the road it is joining.
    const plan = trafficPlanAhead(net, car, rand), lane = car.lane;
    const toPoint = Math.abs(lane.cum[plan.next] - car.d);
    const turning = toPoint < 32 && ((plan.take && plan.side !== 0) || (plan.atEnd && !plan.take && !lane.oneway && !trafficEndIsEdge(net, lane, plan.next)));
    let turn = null, cross = rooms.cross;
    if (turning && plan.take) {
      car.signal = plan.side; car.signalFor = Math.max(car.signalFor || 0, 0.3);
      turn = { x: lane.pts[plan.next][0], z: lane.pts[plan.next][1], hx: plan.take.hx, hz: plan.take.hz, dist: toPoint, half: plan.take.lane.width / 2 };
      for (let i = 0; i < others.length; i++) {
        const o = others[i];
        if (o === car || o.off || o.aside || o.px === undefined || o.hx * turn.hx + o.hz * turn.hz < 0.7) continue;
        const ex = o.px - turn.x, ez = o.pz - turn.z, on = ex * turn.hx + ez * turn.hz;
        // one coming along that road, or one standing right where it would join
        if (((on > -26 && on < 3 && (o.speed || 0) >= 1) || (on > -7.5 && on < 8.5)) && Math.abs(ez * turn.hx - ex * turn.hz) < turn.half) {
          cross = Math.min(cross, Math.max(0, Math.min(1, (toPoint - turn.half - 2.5) / 8)));   // it waits at the edge of that road
          break;
        }
      }
    }
    car.held = cross < 0.05 ? (car.held || 0) + dt : 0;
    if (car.held > 6) { cross = Math.max(cross, 0.5); if (car.held > 7.5) car.held = 0; }      // nobody waits for ever (for another car to go first)
    // kept waiting five seconds by another car: one blast of its horn (once a wait)
    car.horn = car.held > 5 && !car.honked;
    if (car.horn) car.honked = true;
    else if (!car.held) car.honked = false;
    let room = Math.min(rooms.follow, cross);
    // the signals at the junction it is coming to
    car.onCall = car.kind === 'police' && tw.ms !== undefined && trafficOnCall(car, tw.ms);
    car.atLight = null;
    let lightCap = Infinity;
    if (tw.ms !== undefined && !car.arc) {
      for (let k = plan.next; k >= 0 && k < lane.pts.length; k += car.dir) {
        const far = Math.abs(lane.cum[k] - car.d);
        if (far > 48) break;
        const sig = trafficSignalAt(net, lane, k);
        if (!sig) continue;
        const from = lane.pts[k - car.dir], to = lane.pts[k], len = Math.hypot(to[0] - from[0], to[1] - from[1]) || 1;
        const shows = signalFor(sig, (to[0] - from[0]) / len, (to[1] - from[1]) / len, tw.ms);
        const toLine = far - shows.stop - 2.4 - (car.long || 0) / 2;           // from its front to the line
        // (on amber it stops if it can do so without braking hard; too near for that, it goes through)
        if (shows.light !== 'green' && toLine > -1.5 && (shows.light === 'red' || toLine > (car.speed * car.speed) / 9)) {
          car.atLight = shows.light;
          if (car.onCall) room = Math.min(room, 0.4);
          else lightCap = Math.sqrt(2 * 3.5 * Math.max(0, toLine - 0.4));   // the speed it can still stop from, gently, at the line
        }
        break;
      }
    }
    // For somebody walking it waits as long as it takes. For somebody who just stands in the road (`stays`: an
    // agent or a visitor the town has put there) it waits twelve seconds, then edges past at a crawl.
    const tired = (car.waited || 0) > 12;
    const forPeople = people && people.length ? trafficRoomForPeople(car, people, turn, tired) : 1;
    car.yielding = forPeople < 0.999;
    if (tired || (car.yielding && car.speed < 0.3)) car.waited = (car.waited || 0) + dt;
    else if (!car.yielding) car.waited = 0;
    if (car.waited > 22) car.waited = 0;                                     // (ten seconds at a crawl takes it well clear)
    room = Math.min(room, forPeople);

    // what it has to pull in for: a siren coming up behind it (or towards it), its stop, a delivery, the end of its hour
    let way = false;
    if (!car.onCall && tw.sirens) {
      for (let i = 0; i < tw.sirens.length && !way; i++) {
        const s = tw.sirens[i];
        if (s === car || s.off || s.px === undefined) continue;
        const dx = car.px - s.px, dz = car.pz - s.pz;
        if (Math.abs(dx) > 60 || Math.abs(dz) > 60 || Math.hypot(dx, dz) > 60) continue;
        way = dx * s.hx + dz * s.hz > -4 && Math.abs(dz * s.hx - dx * s.hz) < 9 && Math.abs(s.hx * car.hx + s.hz * car.hz) > 0.6;
      }
    }
    const kerb = trafficKerbShift(car);
    let st = car.stop;
    if (way && !(st && (st.kind === 'yield' || st.phase === 'wait'))) st = car.stop = { kind: 'yield', phase: 'in' };
    if (st && st.kind === 'yield' && !way && st.phase !== 'out') { st.phase = 'out'; st.t = 0.8; }
    if (car.kind === 'van' && car.speed > 2) car.sinceDrop = (car.sinceDrop || 0) + dt;
    let busStop = null;
    if (!st && !car.onCall && !turning) {
      if (car.kind === 'bus' && kerb !== null) {
        const stops = laneStops(net, lane);
        for (let i = 0; i < stops.length && !busStop; i++) {
          const s = stops[i], far = (s.d - car.d) * car.dir;
          if (s.dir === car.dir && s.id !== car.served && far > -1 && far < 45) busStop = s;
        }
        if (busStop) st = car.stop = { kind: 'bus', phase: 'in', at: busStop.d, id: busStop.id };
      }
      else if (car.kind === 'van' && (car.sinceDrop || 0) > (car.nextDrop === undefined ? 45 + 150 * textHash(`${car.id}drop`) : car.nextDrop) && trafficMayStopHere(net, car, toPoint)) {
        st = car.stop = { kind: 'drop', phase: 'in' };
      }
      else if (car.parks && car.parkWant && trafficMayStopHere(net, car, toPoint)) st = car.stop = { kind: 'park', phase: 'in' };
    }
    let cap = Infinity, shiftTo = rooms.shift;
    car.aside = false; car.doors = false;
    if (st) {
      const pull = kerb !== null ? kerb : Math.max(0, Math.min(1, lane.laneW / 2 - 0.75));   // (in an inner lane it only moves over within it)
      if (st.phase === 'in') {
        shiftTo = pull;
        if (st.kind === 'bus') {
          const far = (st.at - car.d) * car.dir;
          cap = Math.sqrt(2 * 2.2 * Math.max(0, far - 0.6));
          if (far < 1.6 && car.speed < 0.7) { st.phase = 'wait'; st.t = 9 + 7 * textHash(`${car.id}${st.id}dwell`); }
          else if (far < -3) { car.served = st.id; st = car.stop = null; }       // it could not get in: on to the next one
        } else {
          cap = Math.max(0, car.speed - 2.6 * dt);
          if (car.speed < 0.3 && Math.abs((car.shift || 0) - pull) < 0.3) {
            st.phase = 'wait';
            st.t = st.kind === 'drop' ? 12 + 14 * rand() : 0;
            if (st.kind === 'park') car.parked = true;
          }
        }
        if (st && st.kind !== 'drop') { car.signal = 1; car.signalFor = Math.max(car.signalFor || 0, 0.3); }
      }
      if (st && st.phase === 'wait') {
        cap = 0; shiftTo = pull; car.aside = true; car.doors = st.kind === 'bus';
        if (st.kind === 'bus' || st.kind === 'drop') { st.t -= dt; if (st.t <= 0) { st.phase = 'out'; st.t = 1.4; } }
      }
      if (st && st.phase === 'out') {
        // it indicates, looks behind it, and pulls out when nothing is coming up its lane
        st.t -= dt;
        let coming = false;
        for (let i = 0; i < others.length && !coming; i++) {
          const o = others[i];
          if (o === car || o.off || o.aside || o.px === undefined || car.hx * o.hx + car.hz * o.hz < 0.7) continue;
          const dx = o.px - car.px, dz = o.pz - car.pz, ahead = dx * car.hx + dz * car.hz, reach = ((o.long || 0) + (car.long || 0)) / 2;
          // one coming up its lane from behind, or one that is beside it or only just past it
          coming = ahead < 7.5 + reach && ahead > ((o.speed || 0) < 1 ? -5 - reach : -12 - reach - (o.speed || 0) * 1.6) && Math.abs(dz * car.hx - dx * car.hz + (car.shift || 0)) < 2.6;
        }
        if (st.t > 0 || (coming && (car.shift || 0) > 0.3 && car.speed < 1)) { cap = 0; shiftTo = pull; car.aside = true; }
        else {
          shiftTo = rooms.shift;
          if ((car.shift || 0) < 0.25) {
            if (st.kind === 'bus') car.served = st.id;
            if (st.kind === 'drop') { car.sinceDrop = 0; car.nextDrop = 70 + 170 * rand(); }
            st = car.stop = null;
          }
        }
        if (st) { car.signal = -1; car.signalFor = Math.max(car.signalFor || 0, 0.3); }
      }
      if (st && st.kind === 'drop' && st.phase !== 'out') { car.signal = 2; car.signalFor = Math.max(car.signalFor || 0, 0.3); }   // its hazard lights
    }
    if (car.onCall) {
      // down the middle of the road: the inside lane, held over towards the line
      if ((car.laneIdx || 0) > 0 && !car.arc) { car.shift = (car.shift || 0) + lane.laneW * Math.min(car.laneIdx, lane.lanesEachWay - 1); car.laneIdx = 0; }
      shiftTo = Math.min(shiftTo, -0.6);
    }

    let want = lane.speed * (car.pace || 1) * (1 - 0.2 * wet) * (car.onCall ? 1.5 : 1) * room;
    if (tired) want = Math.min(want, TRAFFIC_CRAWL_MPS);
    if (turning) want = Math.min(want, TRAFFIC_TURN_MPS + toPoint * 0.4);
    else if (car.arc || ((car.signalFor || 0) > 0 && car.signal && !st)) want = Math.min(want, TRAFFIC_TURN_MPS + 2.5);   // still coming round
    want = Math.min(want, cap, lightCap, rooms.cap);
    car.braking = want < car.speed - 0.25 || (want < 0.4 && car.speed < 0.4);   // its brake lights
    if ((car.signalFor || 0) > 0) { car.signalFor -= dt; if (car.signalFor <= 0) car.signal = 0; }
    car.speed += Math.max(-9 * dt, Math.min(3.5 * dt, want - car.speed));
    // over to the kerb, or out round something: no faster sideways than a car can go
    const slide = Math.max(0.35, 0.45 * car.speed) * dt;
    car.shift = (car.shift || 0) + Math.max(-slide, Math.min(slide, shiftTo - (car.shift || 0)));
    if (plan.take && !car.arc && toPoint <= Math.max(4, Math.min(9, plan.take.lane.width / 2 + 2.5)) && car.speed > 0.01) car.arc = trafficArcStart(net, car, plan, toPoint);
    if (car.speed > 0.01) trafficStep(net, car, car.speed * dt, rand);
    const ease = Math.exp(-dt * 2.2 * Math.min(1, car.speed / 2.5));   // (a car that is standing does not slide across)
    car.ox = (car.ox || 0) * ease; car.oz = (car.oz || 0) * ease;
    const pose = (!car.off && trafficArcPose(car)) || trafficPose(car);
    car.px = pose.x; car.pz = pose.z; car.hx = pose.hx; car.hz = pose.hz;
    return pose;
  }

  function planChunkTraffic(lanes, room) {
    // -> the cars a chunk starts with, without their meshes: spread along its roads, facing either way
    const cars = [];
    lanes.forEach((lane) => {
      const count = trafficLaneCars(lane);
      for (let k = 0; k < count; k++) cars.push(trafficCarOf(lane, k, count));
    });
    cars.sort((a, b) => a.rank - b.rank);                       // when a chunk has more than it may start with, which stay is chance
    return cars.slice(0, Math.max(0, Math.min(TRAFFIC_PER_CHUNK, room)));
  }

  function trafficLaneCars(lane) {
    // -> how many cars a road starts with
    return lane.total < TRAFFIC_LANE_M ? 0 : Math.floor(lane.total / lane.gap + textHash(lane.id + 'n'));
  }

  function trafficCarNamed(net, id) {
    // -> the car of that name as its road would have started it (not on its way yet); null when that road is not
    //    loaded or never had such a car. A view that follows makes again the cars it has lost with this.
    const name = String(id), at = name.lastIndexOf('#'), k = Number(name.slice(at + 1));
    if (at < 1 || !Number.isInteger(k) || k < 0) return null;
    const lane = net.lanes.find((l) => l.id === name.slice(0, at));
    if (!lane) return null;
    const count = trafficLaneCars(lane);
    if (k >= count) return null;
    const car = trafficCarOf(lane, k, count);
    car.out = textHash(car.id + 't');
    return car;
  }

  function trafficCarOf(lane, k, count) {
    // -> the k-th of the `count` cars a road starts with: what it is, its paint, where along the road
    const id = `${lane.id}#${k}`;
    // one in eleven on a bus route is a bus; one in twenty-five anywhere a police car
    const bus = (lane.hw === 'primary' || lane.hw === 'secondary' || lane.hw === 'tertiary') && textHash(id + 'b') < 0.09;
    const classId = bus ? 'city_bus' : textHash(id + 'k') < 0.04 ? 'police_cruiser' : TRAFFIC_CLASSES[Math.floor(textHash(id + 'c') * TRAFFIC_CLASSES.length)];
    const kind = bus ? 'bus' : classId === 'police_cruiser' ? 'police' : classId === 'cargo_van' ? 'van' : 'car';
    const car = {
      id, lane, d: ((k + 0.15 + 0.7 * textHash(id + 'p')) / count) * lane.total, dir: lane.oneway || (textHash(id + 'd') < 0.5 ? 1 : -1),
      // (a bus keeps to the lane by the kerb, whatever road it is on)
      laneIdx: bus ? 9 : Math.min(lane.lanesEachWay - 1, Math.floor(textHash(id + 'l') * Math.max(2, lane.lanesEachWay))),
      pace: (bus ? 0.84 : 0.94) + 0.12 * textHash(id + 's'), speed: lane.speed, held: 0, ox: 0, oz: 0, shift: 0,
      rank: textHash(id + 'r'), home: lane.chunkKey, classId, kind,
      long: bus ? TRAFFIC_BUS_LONG_M : 0,                      // how much longer than a car it is
      parks: kind === 'car' && textHash(id + 'park') < 0.35,  // it parks at the kerb when its hour is over (others drive off out of sight)
      color: bus ? '#f97316' : TRAFFIC_PAINTS[Math.floor(textHash(id + 'h') * TRAFFIC_PAINTS.length)],
    };
    const pose = trafficPose(car);
    car.px = pose.x; car.pz = pose.z; car.hx = pose.hx; car.hz = pose.hz; car.yaw = pose.yaw;
    return car;
  }

  function trafficRunOn(net, car, seconds, rand) {
    // puts a car where it could have got to had it been driving for `seconds` already
    let left = Math.max(0, Number(seconds) || 0), guard = 0;
    const wasOff = !!car.off;
    while (left > 0.001 && guard++ < 6000) {
      const v = Math.max(1, car.lane.speed * (car.pace || 1)), hop = Math.min(6, v * left);
      trafficStep(net, car, hop, rand);
      if (car.away > 0) {
        // it drove out of the town on the way: it has been gone a while, and is back in at the edge somewhere
        left -= car.away; car.away = 0;
        if (!trafficEnter(net, car, rand, null)) car.dir = -car.dir;
        car.off = wasOff;
      }
      left -= hop / v;
    }
    car.ox = 0; car.oz = 0; car.segHint = 0; car.signal = 0; car.signalFor = 0; car.held = 0;
    car.arc = null; car.stop = null; car.shift = 0; car.aside = false; car.plan = null;
    const pose = trafficPose(car);
    car.px = pose.x; car.pz = pose.z; car.hx = pose.hx; car.hz = pose.hz; car.yaw = pose.yaw;
    car.speed = car.lane.speed * (car.pace || 1);
    return car;
  }

  function startChunkTraffic(net, lanes, room, opts) {
    // -> a chunk's cars as they are first seen: on their way already, clear of each other and of the cars that
    //    are there (`opts.cars`) and of anybody on foot in the road (`opts.feet`), with only those that are out
    //    at this hour (`opts.share`) on the road
    const o = opts || {}, rand = o.rand || Math.random, share = o.share === undefined ? 1 : o.share;
    const there = (o.cars || []).concat((o.feet || []).filter((p) => p.inRoad && p.px !== undefined));
    return planChunkTraffic(lanes, room).map((car) => {
      car.out = textHash(car.id + 't');
      car.off = car.out > share;
      trafficRunOn(net, car, 20 + rand() * 160, rand);
      for (let tries = 0; tries < 14 && there.some((q) => Math.hypot(q.px - car.px, q.pz - car.pz) < 11); tries++) {
        trafficRunOn(net, car, 1.5 + rand() * 2, rand);
      }
      there.push(car);
      return car;
    });
  }

  Object.assign(R, {
    trafficPose, trafficPlanAhead, trafficEnter, trafficAway, trafficStep, trafficArcStart, trafficArcPose,
    trafficRooms, trafficRoomAhead, trafficRoomForPeople, trafficOnCall, trafficSirens, trafficKerbShift,
    trafficMayStopHere, trafficDrive, planChunkTraffic, trafficCarNamed, trafficRunOn, startChunkTraffic, TRAFFIC_PAINTS,
    TRAFFIC_CLASSES, TRAFFIC_MAX, TRAFFIC_PER_CHUNK, TRAFFIC_TURN_MPS, TRAFFIC_CRAWL_MPS, TRAFFIC_CALL_EVERY_S,
    TRAFFIC_CALL_FOR_S,
  });
})(typeof globalThis !== 'undefined' ? globalThis : this);

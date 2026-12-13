'use strict';
/* The town as a whole (the 3D viewer, web/world.js): its hour and its weather and what they do to the light and
   to who is out, what it sounds like from where the view is, and how two screens show the same town. Plain
   numbers and lists (no three.js): the tests run these in Node. Loaded after world-people.js and before world.js. */
(function (root) {
  const R = root.CBMRules || (root.CBMRules = {});
  const {
    PASSER_ROADS, lanePlaces, mixHex, passerStep, passersToMind, trafficAway, trafficCells, trafficDrive,
    trafficExits, trafficSirens,
  } = R;

  // ---------------------------------------------------------------- A town that keeps going
  // The town runs by the clock, not by how long the view has been open:
  //  * the hour is the town's own (worked out from where it is on the earth), and it says how many cars and how
  //    many people on foot are out: a morning and an evening rush, a quiet night;
  //  * a chunk's cars and passers-by are first seen already on their way, each somewhere it could have got to by
  //    then and never on top of one another: opening the view is not a starting line, and no two openings are alike;
  //  * time that went by while nobody was looking (another tab, the screen off) is made up when the view comes
  //    back, so the town has moved on meanwhile;
  //  * a driver sees people: a car slows and stops for anybody on the road ahead of it, and waits for them;
  //  * passers-by keep to the pavement, go round corners onto the next street, stop for a moment now and then,
  //    and cross the road when it is clear (or, once they have waited long enough, when the cars let them).
  const CITY_CARS_BY_HOUR = [0.22, 0.16, 0.14, 0.14, 0.2, 0.36, 0.62, 0.88, 1.0, 0.86, 0.74, 0.78, 0.86, 0.8, 0.76, 0.82, 0.94, 1.0, 0.92, 0.74, 0.58, 0.46, 0.36, 0.28];

  const CITY_FEET_BY_HOUR = [0.08, 0.05, 0.04, 0.04, 0.06, 0.16, 0.36, 0.66, 0.84, 0.74, 0.7, 0.86, 1.0, 0.92, 0.74, 0.78, 0.9, 1.0, 0.94, 0.8, 0.62, 0.44, 0.26, 0.14];

  const CITY_CATCH_UP_S = 90;         // the most time made up at once: by then the town is as changed as it gets

  function cityHourAt(ms, lon) {
    // -> the hour of the day (0 up to 24) by the sun at a longitude: the town's own time, wherever it is seen from
    const h = (Number(ms) || 0) / 3600000 + (Number(lon) || 0) / 15;
    return ((h % 24) + 24) % 24;
  }

  function cityShare(table, hour) {
    const h = (((Number(hour) || 0) % 24) + 24) % 24, i = Math.floor(h) % 24, f = h - Math.floor(h);
    return table[i] * (1 - f) + table[(i + 1) % 24] * f;
  }

  function cityWet(weather) {
    // -> how wet the roads are: 0 dry, 1 in the rain
    return weather === 'rain' ? 1 : 0;
  }

  function cityShares(hour, weather) {
    // -> how much of the town's traffic and of its people on foot are out at an hour (each 0 to 1). In the rain
    //    most people stay in (four in ten of those who would be out are), and a few leave the car at home.
    const wet = cityWet(weather);
    return { cars: cityShare(CITY_CARS_BY_HOUR, hour) * (1 - 0.1 * wet), feet: cityShare(CITY_FEET_BY_HOUR, hour) * (1 - 0.6 * wet) };
  }

  function cityLightsOn(weather, hour) {
    // cars drive with their lamps lit in the dark, at dusk and in the rain (with the hour given: by the town's
    // own daylight, see `cityLook`)
    if (hour !== undefined) return cityLook(weather, hour).headLamps;
    return weather === 'night' || weather === 'sunset' || weather === 'rain';
  }

  // ---- Day and night. The town's own hour says where the sun stands; the weather says what is in the way of it.
  //  * the sun is up from six to eighteen by the town's clock, low and orange for most of an hour either side of
  //    each, and it goes round by the south; by night a moon stands in its place;
  //  * the sky, the light on the town and the haze all follow: blue by day, a glow at sunrise and sunset, dark
  //    with stars at night, grey under rain or cloud at any hour;
  //  * street lamps burn from dusk to dawn, cars drive with their lamps lit then and in the rain, and windows are
  //    lit in the evening, fewer of them as the night goes on;
  //  * "sunset" and "night" picked as the weather are looks of their own, whatever the clock says.
  const CITY_SKY = {                  // the sky from the top down to the horizon
    night: ['#040712', '#0a1430', '#0e1a36', '#1e1b4b'],
    day: ['#0284c7', '#1d9bdc', '#38bdf8', '#e0f2fe'],
    glow: ['#1e1b4b', '#9d174d', '#f97316', '#fde68a'],
    dull: ['#1e293b', '#334155', '#475569', '#94a3b8'],
  };

  function cityDaylight(hour) {
    // -> {sun: how high the sun stands, -1 at midnight to 1 at noon (0 as it rises and as it sets);
    //     day: how much daylight there is, 0 to 1; glow: how much of a sunrise or a sunset, 0 to 1; hour}
    const h = (((Number(hour) || 0) % 24) + 24) % 24;
    const sun = -Math.cos((h / 24) * Math.PI * 2);
    const t = Math.max(0, Math.min(1, (sun + 0.14) / 0.36));
    return { sun, day: t * t * (3 - 2 * t), glow: Math.max(0, 1 - Math.abs(sun - 0.02) / 0.24), hour: h };
  }

  function cityLook(weather, hour) {
    // -> how the town looks at an hour in a weather: {day, glow, dull, sky: [four colours, top to horizon],
    //    sun: {color, intensity, dir: [x, y, z] towards it, moon}, hemi, fog: {color, density},
    //    lamps (street lamps lit), headLamps (cars drive with theirs lit), windows (share of windows lit), stars}
    const w = String(weather || 'clear');
    let light = cityDaylight(hour);
    if (w === 'night') light = { sun: -1, day: 0, glow: 0, hour: light.hour };
    else if (w === 'sunset') light = { sun: 0.05, day: 0.55, glow: 1, hour: 18 };
    const dull = w === 'rain' ? 1 : w === 'overcast' ? 0.8 : 0;
    const day = light.day, glow = light.glow * (1 - 0.75 * dull);
    const sky = [0, 1, 2, 3].map((i) => {
      let c = mixHex(CITY_SKY.night[i], CITY_SKY.day[i], day);
      c = mixHex(c, CITY_SKY.glow[i], glow * 0.9);
      return mixHex(c, mixHex(CITY_SKY.night[i], CITY_SKY.dull[i], 0.12 + 0.88 * day), dull * 0.9);
    });
    // x is east and z is south: the sun comes up in the east, stands in the south at noon and goes down in the west
    const a = ((light.hour - 6) / 12) * Math.PI;
    const moon = day < 0.12;
    let dir = moon ? [0.47, 0.8, 0.39] : [Math.cos(a), Math.max(0.42, Math.sin(a) * 1.25), 0.45 * Math.sin(a) + 0.12];
    const len = Math.hypot(dir[0], dir[1], dir[2]);
    dir = dir.map((v) => v / len);
    const num = (night, noon, dusk, grey) => {
      const lit = night + (noon - night) * day;
      const warm = lit + (dusk - lit) * glow;
      return warm + (night + (grey - night) * (0.15 + 0.85 * day) - warm) * dull;
    };
    const tone = (night, noon, dusk, grey) => mixHex(mixHex(mixHex(night, noon, day), dusk, glow), mixHex(night, grey, 0.15 + 0.85 * day), dull);
    const h = light.hour;
    const up = h >= 22 ? 0.8 - (h - 22) * 0.25 : h < 5 ? 0.2 : h < 8 ? 0.5 : 0.8;       // who is still up
    return {
      day, glow, dull, sky,
      // (`dir` is where the light comes from, never lower than a hand above the roofs; `around` and `high` are
      // where the sun or the moon itself stands in the sky: the way to it, and how far above the horizon, in radians)
      sun: {
        color: tone('#89b4fa', '#fff8e7', '#ff9e64', '#cbd5e1'), intensity: num(0.45, 1.32, 1.25, 0.68), dir, moon,
        around: Math.atan2(dir[0], dir[2]), high: moon ? 0.62 : Math.max(0.03, light.sun * 1.1),
      },
      hemi: num(0.36, 0.78, 0.62, 0.52),
      // how bright the whole picture is, 1 by day: a town at night is dark, with its lamps and windows left bright
      exposure: num(0.4, 1, 0.9, 0.82),
      fog: { color: tone('#0b162a', '#9fd0f5', '#d97e6a', '#475569'), density: num(0.0026, 0.0018, 0.0021, 0.0032) },
      lamps: day < 0.45, headLamps: day < 0.45 || glow > 0.5 || w === 'rain',
      windows: Math.max(0.05, (1 - day) * up), stars: Math.max(0, 1 - day * 2.2) * (1 - dull),
    };
  }

  function cityRollCall(list, share, eye, far) {
    // Who is out at this hour (cars, or people on foot): each has its own hour-share at which it comes out
    // (`out`). Nobody sets out or turns in where it would be seen (nearer than `far` to `eye`: {x, z}), and
    // nobody sets out onto somebody else. -> how many changed
    let changed = 0;
    list.forEach((c) => {
      const want = (c.out === undefined ? 0 : c.out) <= share;
      if (c.away > 0) return;                                    // out of the town at the moment (`trafficAway`)
      if (c.parks && !c.off) {
        // a car that parks: it pulls in to the kerb where it is, and pulls out from there (`trafficDrive`)
        if (!!c.parkWant === want) { c.parkWant = !want; changed++; }
        return;
      }
      if (want === !c.off) return;
      if (eye && Math.hypot(c.px - eye.x, c.pz - eye.z) < far) return;
      if (want && list.some((o) => o !== c && !o.off && Math.hypot(o.px - c.px, o.pz - c.pz) < 12)) return;
      c.off = !want;
      changed++;
    });
    return changed;
  }

  // ---- What the town sounds like from where the view is: the engines and tyres of the cars near by, the
  // footfalls of whoever is walking close to it, birds by day, the rain, a siren. (A horn is one car's, when it
  // has been kept waiting: `trafficDrive`.) The viewer makes the sounds; how loud each is, is worked out here.
  function townSoundMix(scene) {
    // scene: {cars: [{far: metres off, speed, onCall}], walkers: [how far off each person walking is], day: 0 to 1, wet: 0 to 1, birds: flying}
    // -> {engine, tyres, birds, rain, siren, stepGain: each 0 to 1; pitch: of the engines, in hertz; steps: footfalls a second}
    let engine = 0, tyres = 0, pitchSum = 0, weight = 0, siren = 0;
    (scene.cars || []).forEach((c) => {
      const near = 1 / (1 + (c.far / 14) * (c.far / 14));          // half as loud at 14 m, a tenth at 42 m
      const pull = Math.min(1, (c.speed || 0) / 12), rev = 0.3 + 0.7 * pull;   // an engine ticking over is quieter than one pulling
      engine += near * rev; tyres += near * pull * pull;
      pitchSum += near * rev * (c.speed || 0); weight += near * rev;
      if (c.onCall) siren = Math.max(siren, 1 / (1 + (c.far / 45) * (c.far / 45)));
    });
    const wet = scene.wet || 0;
    const walkers = (scene.walkers || []).filter((far) => far < 16).sort((a, b) => a - b);
    return {
      engine: Math.min(1, engine * 0.8), pitch: 48 + 5.5 * (weight ? pitchSum / weight : 0),
      tyres: Math.min(1, tyres * (0.6 + 0.6 * wet)),               // tyres hiss on a wet road
      steps: walkers.length ? 1.8 * Math.min(2, walkers.length) : 0,
      stepGain: walkers.length ? 1 / (1 + (walkers[0] / 5) * (walkers[0] / 5)) : 0,
      birds: scene.birds && !wet ? Math.max(0, Math.min(1, ((scene.day || 0) - 0.3) / 0.5)) : 0,   // they sing by day, not in the rain
      rain: wet, siren,
    };
  }

  // ---- One town for every screen. Each open view works the town out for itself, and where a car turns, how long
  // a bus stands, who goes into a shop are dice: two screens would show two different towns. So one view leads
  // (the manager says which: the one open longest) and every two seconds says where its cars and people are;
  // the others take that as where theirs are, and work out the two seconds in between themselves by the same
  // rules. A car or a person is known by its name, which is the same in every view (it is made from its road's).
  // Only what both views have loaded can agree: a car on a road this view has not loaded is left alone.
  const r1 = (v) => Math.round(v * 10) / 10, r2 = (v) => Math.round(v * 100) / 100;

  function townSnapshot(cars, passers) {
    // -> {c: a row for each car, p: a row for each person on foot}: numbers and names only
    //    car: [name, road, metres along, way, speed, lane, metres aside, 1 off + 2 parked + 4 wants to park + 8 on
    //          a turn, seconds away, stop kind, its phase, seconds left, which stop, where, the point its plan is
    //          for (-1: none), the road it will turn onto, and which way along it]
    //    person: [name, road, metres along, way, side, how far over the road, 1 off + 2 in the road (on a
    //          crossing, at a corner, on a bus) + 4 on an errand, seconds they are standing yet, and for an
    //          errand: the kind of place, where along the road it is, its phase, seconds left, metres off the pavement]
    const c = [], p = [];
    cars.forEach((car) => {
      if (!car.lane || !car.id || (car.knockTimer || 0) > 0) return;   // (one that has just been knocked off its line is where it was pushed)
      const st = car.stop, plan = car.plan && car.plan.lane === car.lane && car.plan.dir === car.dir ? car.plan : null;
      c.push([car.id, car.lane.id, r1(car.d), car.dir, r1(car.speed || 0), car.laneIdx || 0, r2(car.shift || 0),
        (car.off ? 1 : 0) + (car.parked ? 2 : 0) + (car.parkWant ? 4 : 0) + (car.arc ? 8 : 0), r1(car.away || 0),
        st ? st.kind : '', st ? st.phase : '', st ? r1(st.t || 0) : 0, st && st.id ? st.id : '', st && st.at !== undefined ? r1(st.at) : -1,
        plan ? plan.next : -1, plan && plan.take ? plan.take.lane.id : '', plan && plan.take ? plan.take.dir : 0]);
    });
    passers.forEach((w) => {
      if (!w.lane || !w.id) return;
      const v = w.visit && w.visit.phase !== 'ride' && w.visit.place && w.visit.place.kind ? w.visit : null;
      const busy = (!!w.visit && !v) || !!w.over || Math.hypot(w.ox || 0, w.oz || 0) > 0.05 || !!w.kerbAt;
      const row = [w.id, w.lane.id, r1(w.d), w.dir, w.side, r2(w.cross || 0), (w.off ? 1 : 0) + (busy ? 2 : 0) + (v ? 4 : 0), r1(w.wait || 0)];
      if (v) row.push(v.place.kind, r1(v.place.d), v.phase, r1(v.t || 0), r2(w.away || 0));
      p.push(row);
    });
    return { c, p };
  }

  function townRemember(cars, now) {
    // A view that follows keeps where each of its cars has been for the last few seconds (`now`: seconds, by any
    // clock that only goes forward). What it hears from the leading view is a second or two old, and is held
    // against where its own car was at that moment, not where it is now.
    cars.forEach((c) => {
      if (c.off || !c.lane) return;
      const was = c.was || (c.was = []);
      if (was.length && now - was[was.length - 1].t < 0.2) return;
      was.push({ t: now, lane: c.lane, d: c.d, dir: c.dir });
      if (was.length > 20) was.shift();
    });
  }

  function townWas(car, t) {
    // -> {lane, d, dir}: where a car was at time t, from what `townRemember` kept; null when that is not known
    const was = car.was;
    if (!was || !was.length || !Number.isFinite(t)) return null;
    let k = was.length - 1;
    while (k > 0 && was[k].t > t) k--;
    const a = was[k], b = was[k + 1];
    if (Math.abs(a.t - t) > 0.45 && !(b && b.t >= t)) return null;
    if (b && b.lane === a.lane && b.dir === a.dir && b.t > a.t && t > a.t) return { lane: a.lane, dir: a.dir, d: a.d + (b.d - a.d) * Math.min(1, (t - a.t) / (b.t - a.t)) };
    return b && t - a.t > b.t - t ? b : a;
  }

  function townApply(net, cars, passers, snap, age, now) {
    // puts this view's cars and people where the view that leads had them `age` seconds ago, and on by that long
    // (`now`: the time by the clock `townRemember` is given; left out, a car is held against where it is now)
    // -> {cars, people: how many were found; nudged: a little off, made up smoothly; moved: put somewhere else;
    //     ahead: on the next road already, and left there; lacking: the names of cars this view has not got}
    const out = { cars: 0, people: 0, nudged: 0, moved: 0, ahead: 0, lacking: [] };
    if (!snap || !Array.isArray(snap.c) || !Array.isArray(snap.p)) return out;
    trafficCells(net);
    const lanes = new Map(), carOf = new Map(), walkerOf = new Map();
    net.lanes.forEach((l) => lanes.set(l.id, l));
    cars.forEach((c) => carOf.set(c.id, c));
    passers.forEach((w) => walkerOf.set(w.id, w));
    const late = Math.max(0, Math.min(6, Number(age) || 0)), num = (v, d) => (Number.isFinite(Number(v)) ? Number(v) : d);
    const spot = (lane, d) => {
      // -> [x, z] of the middle of a road d metres along it
      const cum = lane.cum;
      let i = 1;
      while (i < cum.length - 1 && cum[i] < d) i++;
      const f = Math.max(0, Math.min(1, (d - cum[i - 1]) / ((cum[i] - cum[i - 1]) || 1)));
      return [lane.pts[i - 1][0] + (lane.pts[i][0] - lane.pts[i - 1][0]) * f, lane.pts[i - 1][1] + (lane.pts[i][1] - lane.pts[i - 1][1]) * f];
    };
    snap.c.forEach((row) => {
      if (!Array.isArray(row)) return;
      const car = carOf.get(row[0]), flags = num(row[7], 0);
      if (!car) {
        // A car the leading view has on a road that is loaded here, and that this view has not got (a chunk that
        // went and came back took the cars that were on it). Its name is given back, a few at a time, to be made again.
        const name = typeof row[0] === 'string' ? row[0] : '';
        if (name && !(flags & 1) && out.lacking.length < 8 && lanes.has(row[1]) && lanes.has(name.slice(0, name.lastIndexOf('#')))) out.lacking.push(name);
        return;
      }
      if ((car.knockTimer || 0) > 0) return;
      if (flags & 1) {                                            // out of the town, or in for the night
        if (!car.off || Math.abs((car.away || 0) - num(row[8], 0)) > 3) car.away = Math.max(0, num(row[8], 0) - late);
        car.off = true; car.arc = null; car.stop = null; car.fix = 0; car.speed = 0; car.aside = false;
        out.cars++;
        return;
      }
      const lane = lanes.get(row[1]), dir = num(row[3], 0);
      if (!lane || (dir !== 1 && dir !== -1) || (lane.oneway && dir !== lane.oneway)) return;   // a road this view has not loaded
      out.cars++;
      car.parkWant = !!(flags & 4);
      if (flags & 8) { if (car.off) { car.off = false; car.away = 0; } else return; }   // on a turn: where it comes out is in the next one
      const speed = Math.max(0, Math.min(40, num(row[4], 0))), parked = !!(flags & 2);
      const said = num(row[2], 0), then = car.off ? null : townWas(car, Number(now) - late);
      const d = Math.max(0.01, Math.min(lane.total - 0.01, said + dir * speed * late * (parked || row[10] === 'wait' ? 0 : 1)));
      if (then && then.lane === lane && then.dir === dir && Math.abs(said - then.d) < 25) {
        // It was on that road at that moment. However far ahead or behind it was then, it is by now: both have
        // gone on by the same rules since (braked for the same red light, turned the same corner).
        const ahead = (said - then.d) * dir;
        car.fix = Math.abs(ahead) > 0.4 ? ahead : 0;
        if (car.fix) out.nudged++;
        car.parked = parked && !!car.parked;
        if (car.lane !== lane || car.arc) return;                // (it has turned off that road since: the rest is about the road it has left)
      } else if (!then && !car.off && car.lane === lane && car.dir === dir && !car.arc && Math.abs(d - car.d) < 25) {
        car.fix = Math.abs(d - car.d) > 0.4 ? (d - car.d) * dir : 0;
        if (car.fix) out.nudged++;
        car.speed = speed;
      } else {
        // On another road, or on a turn. What was said is a second or two old: a car that has since gone round
        // the corner the leading view's car was coming to is where it should be, a moment ahead. It is left there.
        // (only when it is on, or turning onto, the road the leading view's car had made up its mind to take)
        const was = spot(lane, num(row[2], 0)), onto = car.arc ? car.arc.lane.id : car.lane.id;
        if (!car.off && row[15] && onto === row[15] && car.px !== undefined && Math.hypot(car.px - was[0], car.pz - was[1]) < 12 + lane.width + speed * (late + 0.5)) { out.ahead++; return; }
        car.lane = lane; car.d = d; car.dir = dir; car.segHint = 0; car.arc = null; car.plan = null; car.fix = 0; car.was = null;
        car.speed = speed;
        out.moved++;
      }
      car.off = false; car.away = 0; car.parked = parked;
      car.laneIdx = Math.max(0, Math.min(12, Math.round(num(row[5], 0))));
      const shift = Math.max(-6, Math.min(6, num(row[6], 0)));
      if (Math.abs((car.shift || 0) - shift) > 0.6) car.shift = shift;
      // what it is in the middle of: calling at a stop, a delivery, parking, giving way
      const kind = row[9], phase = row[10];
      if ((kind === 'bus' || kind === 'drop' || kind === 'park' || kind === 'yield') && (phase === 'in' || phase === 'wait' || phase === 'out')) {
        const st = { kind, phase };
        if (num(row[11], 0) > 0) st.t = Math.max(0, num(row[11], 0) - (phase === 'in' ? 0 : late));
        if (row[12]) st.id = String(row[12]);
        if (num(row[13], -1) >= 0) st.at = num(row[13], 0);
        if (!car.stop || car.stop.kind !== kind || car.stop.phase !== phase || Math.abs((car.stop.t || 0) - (st.t || 0)) > 1.5) car.stop = st;
      }
      else if (car.stop) car.stop = null;
      // and the turn it has made up its mind to take
      const next = Math.round(num(row[14], -1));
      if (next >= 1 - (dir < 0 ? 1 : 0) && next >= 0 && next < lane.pts.length && lane.pts[next - dir] && !(car.plan && car.plan.lane === lane && car.plan.next === next && car.plan.dir === dir && (car.plan.take ? car.plan.take.lane.id : '') === row[15])) {
        const from = lane.pts[next - dir], to = lane.pts[next], len = Math.hypot(to[0] - from[0], to[1] - from[1]) || 1;
        const hx = (to[0] - from[0]) / len, hz = (to[1] - from[1]) / len;
        const take = row[15] ? trafficExits(net, lane, next).filter((w) => w.lane.id === row[15] && w.dir === num(row[16], 0))[0] : null;
        if (!row[15] || take) {
          const toRight = take ? hx * take.hz - hz * take.hx : 0;
          car.plan = { lane, next, dir, atEnd: next === 0 || next === lane.pts.length - 1, take: take || null, side: toRight > 0.3 ? 1 : toRight < -0.3 ? -1 : 0 };
        }
      }
    });
    snap.p.forEach((row) => {
      if (!Array.isArray(row)) return;
      const w = walkerOf.get(row[0]);
      if (!w) return;
      const flags = num(row[6], 0);
      if (flags & 1) { w.off = true; out.people++; return; }
      const lane = lanes.get(row[1]), dir = num(row[3], 0), side = num(row[4], 0);
      if (!lane || !PASSER_ROADS[lane.hw] || (dir !== 1 && dir !== -1) || (side !== 1 && side !== -1)) return;
      out.people++;
      // somebody in the road (theirs or the leader's: on a crossing, at a corner, on a bus) is left to it
      const mine = (w.visit && w.visit.phase === 'ride') || !!w.over || Math.hypot(w.ox || 0, w.oz || 0) > 0.05 || !!w.kerbAt;
      const home = () => { w.visit = null; w.away = 0; w.inside = false; w.sitting = false; w.waiting = false; };
      if (w.off) { w.off = false; home(); w.over = null; w.ox = 0; w.oz = 0; }
      else if ((flags & 2) || mine) return;
      if (flags & 4) {
        // on an errand: at the same door, bench or stop, as far into it
        const kind = row[8], at = num(row[9], -1), phase = row[10];
        const place = lanePlaces(net, lane).filter((pl) => pl.kind === kind && pl.side === side && Math.abs(pl.d - at) < 0.6)[0];
        if (!place || (phase !== 'to' && phase !== 'in' && phase !== 'back')) return;
        const t = Math.max(0, num(row[11], 0) - (phase === 'in' ? late : 0));
        if (w.visit && w.visit.place === place && w.visit.phase === phase) { if (Math.abs((w.visit.t || 0) - t) > 2) w.visit.t = t; return; }
        w.lane = lane; w.d = place.d; w.dir = dir; w.side = side; w.cross = 0; w.segHint = 0; w.fix = 0; w.wait = 0; w.wantsOver = 0;
        w.visit = { place, phase, t };
        w.away = Math.max(0, Math.min(40, num(row[12], 0)));
        w.inside = phase === 'in' && (kind === 'shop' || kind === 'door'); w.sitting = phase === 'in' && kind === 'bench'; w.waiting = phase === 'in' && kind === 'stop';
        out.moved++;
        return;
      }
      if (w.visit) home();                                        // theirs is on an errand the leader's is not on
      if (!w.atLight) w.wait = Math.max(0, Math.min(10, num(row[7], 0)) - late);
      const cross = Math.max(0, Math.min(1, num(row[5], 0)));
      const d = Math.max(0.01, Math.min(lane.total - 0.01, num(row[2], 0) + dir * (w.pace || 1.3) * late * ((w.wait || 0) > 0 ? 0 : 1)));
      if (w.lane === lane && w.dir === dir && w.side === side && Math.abs(d - w.d) < 8 && Math.abs((w.cross || 0) - cross) < 0.2) {
        w.fix = Math.abs(d - w.d) > 0.3 ? d - w.d : 0;
        if (w.fix) out.nudged++;
      } else {
        // (round a corner or over the road since it was said: where they should be, a moment ahead)
        const was = spot(lane, num(row[2], 0));
        if (w.px !== undefined && Math.hypot(w.px - was[0], w.pz - was[1]) < 3 + lane.width / 2 + (w.pace || 1.3) * (late + 1)) { out.ahead++; return; }
        w.lane = lane; w.d = d; w.dir = dir; w.side = side; w.cross = cross; w.segHint = 0; w.fix = 0; w.wait = 0; w.wantsOver = 0;
        out.moved++;
      }
    });
    return out;
  }

  function cityCatchUp(net, cars, passers, seconds, rand, town) {
    // Makes up time nobody was watching: everything goes on for it, a quarter of a second at a time (and a last
    // step of what is left, so that a frame that came late is made up to the moment too).
    // `town` ({ms: the time now, wet}): the signals are gone through as they were at each moment made up.
    // -> the seconds made up (a long absence counts as CITY_CATCH_UP_S)
    const span = Math.max(0, Math.min(CITY_CATCH_UP_S, Number(seconds) || 0));
    for (let t = 0; t < span - 0.001; t += 0.25) {
      const hop = Math.min(0.25, span - t);
      const people = passersToMind(passers);
      const then = town && town.ms !== undefined ? { ms: town.ms - (span - t) * 1000, wet: town.wet || 0 } : town;
      if (then && then.ms !== undefined) then.sirens = trafficSirens(cars, then.ms);
      cars.forEach((c) => {
        if (!c.lane || c.knockTimer > 0) return;
        if (c.off) trafficAway(net, c, hop, rand, cars);
        else trafficDrive(net, c, cars, hop, rand, people, then);
      });
      passers.forEach((p) => { if (!p.off) passerStep(net, p, hop, rand, cars, then); });
    }
    return span;
  }

  Object.assign(R, {
    cityHourAt, cityShare, cityWet, cityShares, cityLightsOn, cityDaylight, cityLook, cityRollCall, townSoundMix,
    townSnapshot, townApply, townRemember, cityCatchUp, CITY_CARS_BY_HOUR, CITY_FEET_BY_HOUR, CITY_CATCH_UP_S, CITY_SKY, r1, r2,
  });
})(typeof globalThis !== 'undefined' ? globalThis : this);

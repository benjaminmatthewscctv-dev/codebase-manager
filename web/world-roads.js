'use strict';
/* The town's roads as the 3D viewer drives and walks on them (web/world.js): a road from the map made into a lane
   that can be driven, where roads meet, the edge of what is loaded, traffic signals and bus stops. Plain numbers
   and lists (no three.js): the tests run these in Node. Loaded before world.js; everything here is put in
   CBMRules, which the other rules files and the viewer take what they need from. */
(function (root) {
  const R = root.CBMRules || (root.CBMRules = {});
  // (these are in a rules file loaded after this one: they are looked up when they are called)
  const passerWays = (...args) => R.passerWays(...args);
  const trafficPose = (...args) => R.trafficPose(...args);

  function textHash(str) {
    let h = 2166136261;
    for (let i = 0; i < str.length; i++) { h ^= str.charCodeAt(i); h = Math.imul(h, 16777619); }
    h ^= h >>> 15; h = Math.imul(h, 0x2c1b3c6d); h ^= h >>> 12; h = Math.imul(h, 0x297a2d39); h ^= h >>> 15;
    return (h >>> 0) / 4294967296;
  }

  function mixHex(a, b, t) {
    // -> the colour a part of the way (t: 0..1) from a to b
    const at = (hex, i) => parseInt(hex.slice(1 + i * 2, 3 + i * 2), 16);
    return '#' + [0, 1, 2].map((i) => Math.round(at(a, i) + (at(b, i) - at(a, i)) * t).toString(16).padStart(2, '0')).join('');
  }

  // the roads cars drive on: [speed in m/s, metres of road to a car]
  const TRAFFIC_ROADS = {
    motorway: [16.0, 100], trunk: [14.5, 100], primary: [12.5, 110], secondary: [10.5, 150], tertiary: [9.5, 150],
    unclassified: [8.5, 220], residential: [7.5, 220], living_street: [4.5, 420], service: [4.5, 420],
  };

  const TRAFFIC_JOIN_M = 3.5;         // road points this close are one junction

  const TRAFFIC_LANE_M = 12;          // nobody starts out on a piece of road shorter than this

  const TRAFFIC_PATH_M = 1.9;         // somebody this near the line a car drives along is in its path

  const TRAFFIC_BUS_LONG_M = 6.0;     // a bus is this much longer than a car

  function clipLineToBox(pts, x0, z0, x1, z1) {
    // -> the longest part of a line that lies inside a box, its ends cut on the box's edge
    const runs = [];
    let run = null;
    for (let i = 0; i + 1 < pts.length; i++) {
      const ax = pts[i][0], az = pts[i][1], dx = pts[i + 1][0] - ax, dz = pts[i + 1][1] - az;
      let t0 = 0, t1 = 1, inside = true;
      const edges = [[-dx, ax - x0], [dx, x1 - ax], [-dz, az - z0], [dz, z1 - az]];
      for (let e = 0; e < 4 && inside; e++) {
        const p = edges[e][0], q = edges[e][1];
        if (p === 0) { if (q < 0) inside = false; continue; }
        const r = q / p;
        if (p < 0) { if (r > t1) inside = false; else if (r > t0) t0 = r; }
        else if (r < t0) inside = false; else if (r < t1) t1 = r;
      }
      if (!inside || t1 - t0 <= 1e-9) { run = null; continue; }
      if (!run || t0 > 0) { run = [[ax + dx * t0, az + dz * t0]]; runs.push(run); }
      run.push([ax + dx * t1, az + dz * t1]);
      if (t1 < 1) run = null;
    }
    const len = (r) => r.reduce((s, p, i) => (i ? s + Math.hypot(p[0] - r[i - 1][0], p[1] - r[i - 1][1]) : 0), 0);
    return runs.reduce((best, r) => (len(r) > len(best) ? r : best), []);
  }

  function measureLane(lane) {
    const pts = lane.pts, cum = [0];
    let x0 = pts[0][0], x1 = x0, z0 = pts[0][1], z1 = z0;
    for (let i = 1; i < pts.length; i++) {
      cum.push(cum[i - 1] + Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]));
      x0 = Math.min(x0, pts[i][0]); x1 = Math.max(x1, pts[i][0]); z0 = Math.min(z0, pts[i][1]); z1 = Math.max(z1, pts[i][1]);
    }
    lane.cum = cum; lane.total = cum[cum.length - 1]; lane.box = [x0, z0, x1, z1]; lane.exits = null; lane.spans = null; lane.sigs = null; lane.stops = null;
    return lane;
  }

  function roadOneWay(road) {
    // -> 1: one way, the way the road's points run; -1: one way, against them; 0: both ways. A motorway
    // carriageway runs one way even where the chunk does not say so (chunks from before that was kept).
    const said = Number(road.oneway);
    if (said === 1 || said === -1) return said;
    if (road.oneway === undefined || road.oneway === null) return /^motorway(_link)?$/.test(String(road.highway || '')) ? 1 : 0;
    return 0;
  }

  function trafficLaneOf(chunk, road) {
    // -> the lane cars drive along for one road of a chunk, or null when cars do not drive on it
    const hw = String(road.highway || 'residential').replace(/_link$/, '');
    const kind = TRAFFIC_ROADS[hw];
    if (!kind) return null;
    let pts = (road.points || [])
      .filter((p) => Array.isArray(p) && Number.isFinite(Number(p[0])) && Number.isFinite(Number(p[1])))
      .map((p) => [Number(p[0]), Number(p[1])]);
    const size = Number(chunk.size_m) || 320, half = size / 2;
    const cx = chunk.center ? Number(chunk.center.x) : (Number(chunk.ix) || 0) * size;
    const cz = chunk.center ? Number(chunk.center.z) : (Number(chunk.iz) || 0) * size;
    if (!String(chunk.source || '').startsWith('world_pack:')) {
      // A road fetched live runs on past the chunk, where the next chunk has it too: each keeps the part inside
      // its own square. (A pack's roads are already cut to its cells, piece joined to piece.)
      pts = clipLineToBox(pts, cx - half, cz - half, cx + half, cz + half);
    }
    const kept = [];
    pts.forEach((p) => { if (!kept.length || Math.hypot(p[0] - kept[kept.length - 1][0], p[1] - kept[kept.length - 1][1]) > 0.05) kept.push(p); });
    if (kept.length < 2) return null;
    // A one-way road (1: the way its points run, -1: against them) has all its lanes going that way. Where the
    // map gives the lanes they are used; otherwise the width says how many there are.
    const oneway = roadOneWay(road);
    const width = Math.max(oneway ? 4.2 : 5.5, Number(road.width_m) || 9.0);
    const tagged = Math.max(0, Math.min(10, Math.floor(Number(road.lanes) || 0)));
    const lanesEachWay = oneway
      ? Math.max(1, Math.min(5, tagged || (width >= 10 ? 2 : 1)))
      : Math.max(1, Math.min(4, tagged ? Math.floor(tagged / 2) : (width >= 13 ? 2 : 1)));
    const way = String(road.name || '') || String(road.id).replace(/\.\d+$/, '');
    const limit = Number(road.maxspeed_mps);
    const speed = limit >= 2 ? Math.max(3, Math.min(31, limit)) * (0.9 + 0.12 * textHash(way + 'v')) : kind[0] * (0.88 + 0.24 * textHash(way + 'v'));
    const lane = measureLane({
      id: `${chunk.chunk_key}_${road.id}`, chunkKey: chunk.chunk_key, pts: kept, hw, width, lanesEachWay, oneway,
      apart: !!(road.bridge || road.tunnel),                   // there is no ground beside it
      laneW: width / (lanesEachWay * (oneway ? 1 : 2)), speed, gap: kind[1],
      sq: [cx - half, cz - half, cx + half, cz + half],           // the square of ground it belongs to
    });
    // (a piece too short for a car to start on still joins the roads at its two ends)
    return lane.total >= 1.5 ? lane : null;
  }

  function laneAddPoints(lane, dists) {
    // puts a point on a lane at each distance along it (unless one is there already): a place a car can turn at
    let added = false;
    dists.slice().sort((a, b) => a - b).forEach((d) => {
      const cum = lane.cum;
      if (d < 1.0 || d > lane.total - 1.0) return;
      let i = 0;
      while (i < cum.length - 2 && cum[i + 1] < d) i++;
      if (d - cum[i] < 1.0 || cum[i + 1] - d < 1.0) return;
      const f = (d - cum[i]) / (cum[i + 1] - cum[i]);
      const a = lane.pts[i], b = lane.pts[i + 1];
      lane.pts.splice(i + 1, 0, [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f]);
      cum.splice(i + 1, 0, d);
      added = true;
    });
    if (added) { lane.exits = null; lane.spans = null; lane.sigs = null; lane.stops = null; }
  }

  function lanesMeet(a, b) {
    // -> [distances along a, distances along b] where two lanes cross, or where the end of one lies on the other
    const da = [], db = [];
    const pad = TRAFFIC_JOIN_M;
    if (a.box[0] > b.box[2] + pad || b.box[0] > a.box[2] + pad || a.box[1] > b.box[3] + pad || b.box[1] > a.box[3] + pad) return [da, db];
    for (let i = 0; i + 1 < a.pts.length; i++) {
      const p = a.pts[i], rx = a.pts[i + 1][0] - p[0], rz = a.pts[i + 1][1] - p[1];
      for (let j = 0; j + 1 < b.pts.length; j++) {
        const q = b.pts[j], sx = b.pts[j + 1][0] - q[0], sz = b.pts[j + 1][1] - q[1];
        const cross = rx * sz - rz * sx;
        if (Math.abs(cross) < 1e-9) continue;
        const t = ((q[0] - p[0]) * sz - (q[1] - p[1]) * sx) / cross;
        const u = ((q[0] - p[0]) * rz - (q[1] - p[1]) * rx) / cross;
        if (t < 0 || t > 1 || u < 0 || u > 1) continue;
        da.push(a.cum[i] + t * (a.cum[i + 1] - a.cum[i]));
        db.push(b.cum[j] + u * (b.cum[j + 1] - b.cum[j]));
      }
    }
    const endOn = (from, onto, out) => {
      [from.pts[0], from.pts[from.pts.length - 1]].forEach((e) => {
        let best = pad, at = -1;
        for (let j = 0; j + 1 < onto.pts.length; j++) {
          const q = onto.pts[j], sx = onto.pts[j + 1][0] - q[0], sz = onto.pts[j + 1][1] - q[1];
          const len2 = sx * sx + sz * sz;
          if (len2 < 1e-9) continue;
          const f = Math.max(0, Math.min(1, ((e[0] - q[0]) * sx + (e[1] - q[1]) * sz) / len2));
          const d = Math.hypot(e[0] - (q[0] + sx * f), e[1] - (q[1] + sz * f));
          if (d < best) { best = d; at = onto.cum[j] + f * (onto.cum[j + 1] - onto.cum[j]); }
        }
        if (at >= 0) out.push(at);
      });
    };
    endOn(a, b, db); endOn(b, a, da);
    return [da, db];
  }

  function trafficAddLane(net, lane) {
    // adds a road to the network; where it meets a road already there, both get a point at the meeting place
    const mine = [];
    net.lanes.forEach((other) => {
      const met = lanesMeet(lane, other);
      if (met[0].length) mine.push(...met[0]);
      if (met[1].length) laneAddPoints(other, met[1]);
    });
    laneAddPoints(lane, mine);
    net.lanes.push(lane);
    net.cells = null;
  }

  function trafficCells(net) {
    if (net.cells) return net.cells;
    const cells = new Map();
    net.lanes.forEach((lane) => {
      lane.exits = null; lane.spans = null; lane.sigs = null; lane.stops = null; lane.goTo = null;
      lane.pts.forEach((p, i) => {
        const key = `${Math.floor(p[0] / 8)}_${Math.floor(p[1] / 8)}`;
        if (!cells.has(key)) cells.set(key, []);
        cells.get(key).push({ lane, i });
      });
    });
    net.cells = cells;
    return cells;
  }

  function trafficExits(net, lane, i) {
    // -> the ways on from point i of a lane onto the other lanes that pass there: [{lane, d, dir, hx, hz}]
    const cells = trafficCells(net);
    if (!lane.exits) lane.exits = [];
    if (lane.exits[i]) return lane.exits[i];
    const p = lane.pts[i], out = [];
    const gx = Math.floor(p[0] / 8), gz = Math.floor(p[1] / 8);
    for (let ax = gx - 1; ax <= gx + 1; ax++) for (let az = gz - 1; az <= gz + 1; az++) {
      (cells.get(`${ax}_${az}`) || []).forEach((v) => {
        const o = v.lane, j = v.i;
        if (o === lane || Math.hypot(o.pts[j][0] - p[0], o.pts[j][1] - p[1]) > TRAFFIC_JOIN_M) return;
        [[1, j, j + 1], [-1, j, j - 1]].forEach(([dir, from, to]) => {
          if (to < 0 || to >= o.pts.length || (o.oneway && dir !== o.oneway)) return;   // never the wrong way up a one-way street
          const len = Math.abs(o.cum[to] - o.cum[from]) || 1;
          out.push({ lane: o, d: o.cum[j], dir, hx: (o.pts[to][0] - o.pts[from][0]) / len, hz: (o.pts[to][1] - o.pts[from][1]) / len });
        });
      });
    }
    lane.exits[i] = out;
    return out;
  }

  // ---- The edge of the town. Only so much of the town is loaded at a time. A two-way road that stops at the edge
  // of what is loaded does not end there: a car that gets to it drives on out of sight, and one comes in along
  // the edge a little later. (A street that stops inside the town is a dead end, and a car turns round in it.)
  function trafficSquares(net) {
    // -> the squares of ground the loaded roads belong to: [[x0, z0, x1, z1], ...]
    const cells = trafficCells(net);
    if (net.squaresFor === cells) return net.squares;
    const seen = {}, out = [];
    net.lanes.forEach((l) => { if (l.sq && !seen[l.sq.join('_')]) { seen[l.sq.join('_')] = true; out.push(l.sq); } });
    net.squares = out; net.squaresFor = cells;
    return out;
  }

  function trafficEndIsEdge(net, lane, i) {
    // -> whether point i of a lane (one of its two ends) is where the road runs out of what is loaded
    const sq = lane.sq;
    if (!sq || (i !== 0 && i !== lane.pts.length - 1)) return false;
    const p = lane.pts[i], q = lane.pts[i === 0 ? 1 : i - 1];
    if (Math.min(p[0] - sq[0], sq[2] - p[0], p[1] - sq[1], sq[3] - p[1]) > 2.5) return false;   // it stops inside its own square
    const len = Math.hypot(p[0] - q[0], p[1] - q[1]) || 1;
    const ox = p[0] + ((p[0] - q[0]) / len) * 8, oz = p[1] + ((p[1] - q[1]) / len) * 8;       // eight metres on past the end
    return !trafficSquares(net).some((s) => ox > s[0] && ox < s[2] && oz > s[1] && oz < s[3]);
  }

  function trafficEntries(net) {
    // -> the places a car can come into the town at: the ends of roads at the edge of what is loaded, each with
    //    the way in from there: [{lane, i, dir}]
    const cells = trafficCells(net);
    if (net.entriesFor === cells) return net.entries;
    const out = [];
    net.lanes.forEach((lane) => {
      [[0, 1], [lane.pts.length - 1, -1]].forEach(([i, dir]) => {
        if ((lane.oneway && dir !== lane.oneway) || trafficExits(net, lane, i).length || !trafficEndIsEdge(net, lane, i)) return;
        out.push({ lane, i, dir });
      });
    });
    net.entries = out; net.entriesFor = cells;
    return out;
  }

  // ---- Signals. Where a main road meets another road at a junction of three arms or more there are signals
  // (and wherever the map gives a signal).
  // They go by the clock on the wall, so every view of the town shows the same light at the same moment:
  // fifteen seconds of green one way, three of amber, two with everybody held, then the same the other way.
  // A car stops at the line for red (and for amber when it can), and goes on green; somebody on foot walks over
  // a road while its cars are held.
  const SIGNAL_GREEN_S = 15, SIGNAL_AMBER_S = 3, SIGNAL_CLEAR_S = 2;

  const SIGNAL_HALF_S = SIGNAL_GREEN_S + SIGNAL_AMBER_S + SIGNAL_CLEAR_S;

  // how much of a road each kind is: two roads that meet have signals when they come to five between them (a
  // primary road with any street, a secondary road with a tertiary one; not two back streets, nor a tertiary
  // road with a side street: there the lower-numbered car goes first, as anywhere)
  const SIGNAL_ROADS = { trunk: 4, primary: 4, secondary: 3, tertiary: 2, unclassified: 1, residential: 1 };

  function signalPhase(ms, flip) {
    // -> {a, b: 'green' | 'amber' | 'red' for the two ways through a junction, aRed, bRed: how many more
    //    seconds that way is held (0 when it is not)}. `flip`: this junction starts with its other way.
    const cycle = SIGNAL_HALF_S * 2;
    let t = ((((Number(ms) || 0) / 1000) % cycle) + cycle) % cycle;
    if (flip) t = (t + SIGNAL_HALF_S) % cycle;
    const of = (u) => (u < SIGNAL_GREEN_S ? 'green' : u < SIGNAL_GREEN_S + SIGNAL_AMBER_S ? 'amber' : 'red');
    const a = of(t), b = t < SIGNAL_HALF_S ? 'red' : of(t - SIGNAL_HALF_S);
    return {
      a, b,
      aRed: a === 'red' ? cycle - t : 0,
      bRed: b === 'red' ? (t < SIGNAL_HALF_S ? SIGNAL_HALF_S - t : cycle - t + SIGNAL_HALF_S) : 0,
    };
  }

  function trafficSignalAt(net, lane, i) {
    // -> the signals at point i of a lane, or null where there are none:
    //    {x, z, ax, az: the way the main road runs, flip, halfA, halfB: half the width of the main road and of
    //    the widest road that meets it}
    trafficCells(net);                                          // (a network that has changed forgets every road's signals)
    if (!lane.sigs) lane.sigs = [];
    if (lane.sigs[i] !== undefined) return lane.sigs[i];
    const pts = lane.pts, last = pts.length - 1, k = Math.min(i, last - 1);
    const len = Math.max(0.01, lane.cum[k + 1] - lane.cum[k]);
    const fx = (pts[k + 1][0] - pts[k][0]) / len, fz = (pts[k + 1][1] - pts[k][1]) / len;
    const ways = passerWays(net, lane, i, true);
    const arms = [];
    const arm = (hx, hz) => { if (!arms.some((a) => a[0] * hx + a[1] * hz > 0.9)) arms.push([hx, hz]); };
    if (i > 0) arm(-fx, -fz);
    if (i < last) arm(fx, fz);
    ways.forEach((w) => arm(w.hx, w.hz));
    const meets = ways.filter((w) => Math.abs(fx * w.hz - fz * w.hx) > 0.4);
    const mine = SIGNAL_ROADS[lane.hw] || 0, theirs = Math.max(0, ...meets.map((w) => SIGNAL_ROADS[w.lane.hw] || 0));
    const mapped = (net.signalSpots || []).some((s) => Math.hypot(s[0] - pts[i][0], s[1] - pts[i][1]) < 22);
    let sig = null;
    if (meets.length && arms.length >= 3 && mine >= 1 && theirs >= 1 && (mine + theirs >= 5 || mapped)) {
      // Every road that meets here is asked the same things, so each of them gets the same answer. The main
      // road: the bigger kind, then the wider, then by name. The junction is known by its first road by name.
      const all = [{ lane, d: lane.cum[i], at: pts[i], hx: fx, hz: fz }].concat(ways.map((w) => ({ lane: w.lane, d: w.d, at: w.lane.pts[w.lane.cum.indexOf(w.d)] || pts[i], hx: w.hx, hz: w.hz })));
      const byName = (p, q) => (p.lane.id < q.lane.id ? -1 : p.lane.id > q.lane.id ? 1 : 0);
      const first = all.slice().sort(byName)[0];
      const main = all.slice().sort((p, q) => (SIGNAL_ROADS[q.lane.hw] || 0) - (SIGNAL_ROADS[p.lane.hw] || 0) || q.lane.width - p.lane.width || byName(p, q))[0];
      const across = all.filter((c) => Math.abs(c.hx * main.hx + c.hz * main.hz) < 0.75);
      sig = {
        x: first.at[0], z: first.at[1], ax: main.hx, az: main.hz, arms,
        id: `${first.lane.id}@${Math.round(first.d)}`,
        flip: textHash(`${first.lane.id}@${Math.round(first.d)}sig`) < 0.5,
        halfA: main.lane.width / 2, halfB: Math.max(main.lane.width / 4, ...across.map((c) => c.lane.width / 2)),
      };
    }
    lane.sigs[i] = sig;
    return sig;
  }

  function signalFor(sig, hx, hz, ms) {
    // -> what a signal shows to traffic going the way (hx, hz): {light, stop: how far before the middle of the
    //    junction its line is, held: how many more seconds that way is held (0 unless it is red)}
    const ph = signalPhase(ms, sig.flip), onMain = Math.abs(hx * sig.ax + hz * sig.az) > 0.7;
    return onMain ? { light: ph.a, stop: sig.halfB + 4.5, held: ph.aRed } : { light: ph.b, stop: sig.halfA + 4.5, held: ph.bRed };
  }

  // ---- Bus stops. A bus route (a primary, secondary or tertiary road) has stops each way on some of its long
  // stretches, well clear of the junctions; a shelter the map gives is a stop too (`laneAddStop`).
  function laneStops(net, lane) {
    // -> the stops on a lane: [{d, dir, id}], `dir` being the way the buses that call there are going
    trafficCells(net);
    if (lane.stops) return lane.stops;
    const stops = (lane.given || []).map((s) => ({ d: s.d, dir: s.dir, id: `${lane.id}@${Math.round(s.d)}`, given: true }));
    // (the town makes up a stop on four in ten of the stretches a bus route has; nobody waits on a bridge)
    if (!lane.apart && (lane.hw === 'primary' || lane.hw === 'secondary' || lane.hw === 'tertiary') && lane.total >= 110 && textHash(`${lane.id}route`) < 0.4) {
      const joins = lane.pts.map((p, i) => (trafficExits(net, lane, i).length ? lane.cum[i] : -1)).filter((d) => d >= 0);
      const clear = (d) => d > 30 && d < lane.total - 30 && joins.every((j) => Math.abs(j - d) > 28) && stops.every((s) => Math.abs(s.d - d) > 40);
      [1, -1].forEach((dir) => {
        if (lane.oneway && dir !== lane.oneway) return;
        const want = lane.total * (0.3 + 0.4 * textHash(`${lane.id}stop${dir}`));
        const d = [0, 16, -16, 32, -32, 48, -48].map((by) => want + by).find(clear);
        if (d !== undefined) stops.push({ d, dir, id: `${lane.id}@${dir}` });
      });
    }
    lane.stops = stops;
    return stops;
  }

  function laneAddStop(lanes, x, z) {
    // a shelter at (x, z) is a stop on the road nearest to it (of `lanes`, within 14 m), for the buses going the
    // way that has it on their right -> {lane, d, dir}, or null when no road is that near
    let best = 14, at = null;
    lanes.forEach((lane) => {
      for (let i = 0; i + 1 < lane.pts.length; i++) {
        const a = lane.pts[i], b = lane.pts[i + 1], sx = b[0] - a[0], sz = b[1] - a[1], len2 = sx * sx + sz * sz;
        if (len2 < 1e-9) continue;
        const f = Math.max(0, Math.min(1, ((x - a[0]) * sx + (z - a[1]) * sz) / len2));
        const off = Math.hypot(x - (a[0] + sx * f), z - (a[1] + sz * f));
        // (x is east and z is south, so the right of the way (sx, sz) is (-sz, sx))
        if (off < best) { best = off; at = { lane, d: lane.cum[i] + f * (lane.cum[i + 1] - lane.cum[i]), dir: (x - a[0]) * -sz + (z - a[1]) * sx > 0 ? 1 : -1 }; }
      }
    });
    if (!at || (at.lane.oneway && at.dir !== at.lane.oneway)) return null;
    (at.lane.given = at.lane.given || []).push({ d: at.d, dir: at.dir });
    at.lane.stops = null; at.lane.goTo = null;
    return at;
  }

  function townFittings(net) {
    // -> what stands in the streets because of how the roads meet: {heads: a signal head for each road into a
    //    junction that has signals [{x, z, hx, hz: the way it faces (towards the traffic it is for), set: 0 or
    //    1, the one of the two that shows what `signalPhase(ms).a` (0) or `.b` (1) is, lineX, lineZ, lineHalf: the
    //    middle of its stop line and half its length}], stops: the bus stops the town makes up [{x, z, hx, hz: the
    //    way the bus faces there}], junctions}
    const heads = [], stops = [], seen = {};
    net.lanes.forEach((lane) => {
      lane.pts.forEach((pt, i) => {
        const sig = trafficSignalAt(net, lane, i);
        if (!sig || seen[sig.id]) return;
        seen[sig.id] = true;
        sig.arms.forEach(([hx, hz]) => {
          const onMain = Math.abs(hx * sig.ax + hz * sig.az) > 0.7;
          const stop = onMain ? sig.halfB + 4.5 : sig.halfA + 4.5, half = onMain ? sig.halfA : sig.halfB;
          // (traffic comes in along the arm, going (-hx, -hz): its right is (hz, -hx))
          heads.push({
            x: sig.x + hx * (stop - 0.4) + hz * (half + 1.0), z: sig.z + hz * (stop - 0.4) - hx * (half + 1.0), hx, hz,
            set: (onMain ? 0 : 1) ^ (sig.flip ? 1 : 0),
            lineX: sig.x + hx * stop + hz * half * 0.5, lineZ: sig.z + hz * stop - hx * half * 0.5, lineHalf: half * 0.5,
          });
        });
      });
      laneStops(net, lane).forEach((s) => {
        if (s.given) return;
        const at = trafficPose({ lane, d: s.d, dir: s.dir, mid: true });
        stops.push({ x: at.x - at.hz * (lane.width / 2 + 1.9), z: at.z + at.hx * (lane.width / 2 + 1.9), hx: at.hx, hz: at.hz, id: s.id });
      });
    });
    return { heads, stops, junctions: Object.keys(seen).length };
  }

  // the streets people walk beside: metres of street to a person (nobody walks beside a motorway or a trunk road)
  const PASSER_ROADS = { primary: 55, secondary: 60, tertiary: 70, unclassified: 100, residential: 90, living_street: 70, service: 180 };

  Object.assign(R, {
    textHash, mixHex, clipLineToBox, measureLane, roadOneWay, trafficLaneOf, laneAddPoints, lanesMeet,
    trafficAddLane, trafficCells, trafficExits, trafficSquares, trafficEndIsEdge, trafficEntries, signalPhase,
    trafficSignalAt, signalFor, laneStops, laneAddStop, townFittings, TRAFFIC_ROADS, TRAFFIC_JOIN_M, TRAFFIC_LANE_M, TRAFFIC_PATH_M,
    TRAFFIC_BUS_LONG_M, SIGNAL_GREEN_S, SIGNAL_AMBER_S, SIGNAL_CLEAR_S, SIGNAL_HALF_S, SIGNAL_ROADS, PASSER_ROADS,
  });
})(typeof globalThis !== 'undefined' ? globalThis : this);

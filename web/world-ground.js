'use strict';
/* What people stand on and what stops them (the 3D viewer, web/world.js): the ground as it is drawn, the floors of
   the buildings that can be walked into and the ramps up to their doors, the walls, and how somebody who walks by
   themself gets round them. Plain numbers and lists (no three.js): the tests run these in Node. Loaded after
   world-town.js and before world.js. */
(function (root) {
  const R = root.CBMRules || (root.CBMRules = {});

  // ---------------------------------------------------------------- The rules
  //  * Whoever stands on the ground stands on the ground that is SEEN. It is drawn as a net of flat triangles; a
  //    smooth sum of the same heights lies up to some ten centimetres off it between the net's knots, and there a
  //    foot is in the ground or in the air.
  //  * A building that can be walked into has a level floor, and it stands on the highest ground under it: no hill
  //    comes up through the floor, and where the ground falls away a ramp leads up to the door.
  //  * Whoever is on a floor stands on the floor. Nobody steps up more than STEP_UP_M at once.
  //  * Every wall is solid but for its doorway, for everybody: played or not, on foot, knocked down or driving.
  const GROUND_COVER_M = 0.03;        // how far above the bare ground what is laid on it lies (a park, paving)
  const STEP_UP_M = 0.6;
  const DOOR_WIDE_M = 4.0;            // as wide as the doorway is drawn
  const FLOOR_OVER_GROUND_M = 0.08;   // a floor's top above the highest ground under the building
  const FLOOR_OVER_SITE_M = 0.2;      // and above the height the building's parts are measured from
  const RAMP_STEEPEST = 0.45, RAMP_LONGEST_M = 9;

  // ---------------------------------------------------------------- The ground as it is drawn
  // A net is {cx, cz, size, subs, ys}: a square of `size` metres about (cx, cz), `subs` squares a side, the height of
  // each knot row by row from its low-z side. Each little square is two triangles, folded from its low-x high-z corner
  // to its high-x low-z corner, as three.js folds a plane.
  function foldHeight(h00, h10, h01, h11, u, v) {
    return u + v <= 1 ? h00 + u * (h10 - h00) + v * (h01 - h00) : h11 + (1 - u) * (h01 - h11) + (1 - v) * (h10 - h11);
  }

  function netHeight(net, x, z, clamp) {
    // -> the height of the net at a point; null off its square (`clamp`: the height of its nearest edge)
    const n = net.subs, half = net.size / 2;
    let u = ((x - net.cx + half) / net.size) * n, v = ((z - net.cz + half) / net.size) * n;
    if (!clamp && (u < -1e-6 || v < -1e-6 || u > n + 1e-6 || v > n + 1e-6)) return null;
    u = Math.max(0, Math.min(n, u)); v = Math.max(0, Math.min(n, v));
    const i = Math.min(n - 1, Math.floor(u)), j = Math.min(n - 1, Math.floor(v)), row = n + 1, at = j * row + i;
    return foldHeight(net.ys[at], net.ys[at + 1], net.ys[at + row], net.ys[at + row + 1], u - i, v - j);
  }

  function netsHeight(nets, x, z) {
    // -> the highest of the nets that lie at a point (two blocks can overlap by a hand's breadth); null where none does
    let top = null;
    for (const k in nets) {
      const net = nets[k];
      if (Math.abs(x - net.cx) > net.size / 2 + 0.01 || Math.abs(z - net.cz) > net.size / 2 + 0.01) continue;
      const y = netHeight(net, x, z);
      if (y !== null && (top === null || y > top)) top = y;
    }
    return top;
  }

  function groundUnder(x, z, w, d, heightAt) {
    // -> [lowest, highest] ground under an oblong, looked at every metre and along its edges
    const nx = Math.max(2, Math.ceil(w)), nz = Math.max(2, Math.ceil(d));
    let low = Infinity, high = -Infinity;
    for (let i = 0; i <= nx; i++) for (let j = 0; j <= nz; j++) {
      const y = heightAt(x - w / 2 + (w * i) / nx, z - d / 2 + (d * j) / nz);
      if (y < low) low = y;
      if (y > high) high = y;
    }
    return [low, high];
  }

  // ---------------------------------------------------------------- A building that can be walked into
  // {x, z, w, d, door}: its middle, its size and the side its door is on ('south' is towards high z).
  const SIDES = { south: [0, 1], north: [0, -1], east: [1, 0], west: [-1, 0] };

  function doorSide(b) { return SIDES[b.door] ? b.door : 'south'; }

  function walkInWalls(b, thick) {
    // -> its walls as [x, z, width, depth]: three whole sides, and what is left of the fourth on either side of the
    // doorway, as they are drawn
    const t = thick || 0.6, out = [], door = doorSide(b);
    Object.keys(SIDES).forEach((side) => {
      const [sx, sz] = SIDES[side], cx = b.x + (sx * b.w) / 2, cz = b.z + (sz * b.d) / 2, span = sx ? b.d : b.w;
      const put = (off, long) => out.push(sx ? [cx, cz + off, t, long] : [cx + off, cz, long, t]);
      if (side !== door) { put(0, span); return; }
      const part = Math.max(1.0, (span - DOOR_WIDE_M) / 2), off = DOOR_WIDE_M / 2 + part / 2;
      put(-off, part); put(off, part);
    });
    return out;
  }

  function doorPoint(b, out) {
    // -> the place `out` metres outside the middle of its doorway (less than nought: inside)
    const [sx, sz] = SIDES[doorSide(b)];
    return [b.x + sx * (b.w / 2 + out), b.z + sz * (b.d / 2 + out)];
  }

  function buildingSite(b, heightAt) {
    // -> {base, floor, low}: the height its parts are measured from, the top of its floor, the lowest ground under it
    const [low, high] = groundUnder(b.x, b.z, b.w + 0.4, b.d + 0.4, heightAt);
    const floor = high + FLOOR_OVER_GROUND_M;
    return { base: floor - FLOOR_OVER_SITE_M, floor, low };
  }

  function doorRamp(b, floor, heightAt) {
    // -> the ramp from the ground up to its door: {ax, az, dx, dz, long, half, y0, y1}, from (ax, az) at the wall at
    // height y0, `long` metres along (dx, dz) down to y1; null when the ground is as good as level with the floor
    const [sx, sz] = SIDES[doorSide(b)], [ax, az] = doorPoint(b, 0.2);
    let long = 0, y1 = floor;
    for (long = 0.6; long < RAMP_LONGEST_M; long += 0.3) {
      y1 = heightAt(ax + sx * long, az + sz * long);
      if (floor - y1 <= RAMP_STEEPEST * long) break;
    }
    if (floor - y1 < 0.12) return null;
    return { ax, az, dx: sx, dz: sz, long, half: DOOR_WIDE_M / 2 + 0.3, y0: floor, y1: y1 - 0.02 };
  }

  function floorsOf(b, floor, ramp, extra) {
    // -> what can be stood on there, as `floorHeight` takes it: the floor, and the ramp up to it
    const flat = { minX: b.x - b.w / 2 - 0.2, maxX: b.x + b.w / 2 + 0.2, minZ: b.z - b.d / 2 - 0.2, maxZ: b.z + b.d / 2 + 0.2, y: floor, ...(extra || {}) };
    if (!ramp) return [flat];
    // (it begins a little way in under the floor, so that there is no crack between them)
    const sx = ramp.ax - ramp.dx * 0.1, sz = ramp.az - ramp.dz * 0.1, ex = ramp.ax + ramp.dx * ramp.long, ez = ramp.az + ramp.dz * ramp.long, side = ramp.dx ? [0, ramp.half] : [ramp.half, 0];
    return [flat, {
      minX: Math.min(sx, ex) - side[0], maxX: Math.max(sx, ex) + side[0], minZ: Math.min(sz, ez) - side[1], maxZ: Math.max(sz, ez) + side[1],
      ramp, ...(extra || {}),
    }];
  }

  function floorHeight(lists, x, z) {
    // -> the height of the highest floor or ramp at a point, in lists of `floorsOf`; null where there is none
    let top = null;
    for (let i = 0; i < lists.length; i++) {
      if (!lists[i] || !lists[i].length) continue;
      solidsNear(lists[i], x, z, 0, (f) => {
        const r = f.ramp;
        const y = r ? r.y0 + (r.y1 - r.y0) * Math.max(0, Math.min(1, ((x - r.ax) * r.dx + (z - r.az) * r.dz) / r.long)) : f.y;
        if (top === null || y > top) top = y;
        return null;
      });
    }
    return top;
  }

  // ---------------------------------------------------------------- What stands in the way
  // The solid things of a town are lists of {minX, maxX, minZ, maxZ, ...}. Each list is sorted into squares once, and
  // what is added to it later is sorted in when it is next asked: a question looks at the few things near by, not at
  // the three thousand of the whole view.
  const SOLID_CELL_M = 24;
  const sorted = new WeakMap();

  function solidsNear(list, x, z, r, each) {
    // Calls `each` with every thing whose box is within `r` of the point, until it gives something back -> that.
    let ix = sorted.get(list);
    if (!ix || ix.n > list.length) { ix = { n: 0, cells: new Map() }; sorted.set(list, ix); }
    for (; ix.n < list.length; ix.n++) {
      const c = list[ix.n];
      for (let i = Math.floor(c.minX / SOLID_CELL_M); i <= Math.floor(c.maxX / SOLID_CELL_M); i++) {
        for (let j = Math.floor(c.minZ / SOLID_CELL_M); j <= Math.floor(c.maxZ / SOLID_CELL_M); j++) {
          const key = i * 65536 + j;
          if (!ix.cells.has(key)) ix.cells.set(key, []);
          ix.cells.get(key).push(c);
        }
      }
    }
    for (let i = Math.floor((x - r) / SOLID_CELL_M); i <= Math.floor((x + r) / SOLID_CELL_M); i++) {
      for (let j = Math.floor((z - r) / SOLID_CELL_M); j <= Math.floor((z + r) / SOLID_CELL_M); j++) {
        const cell = ix.cells.get(i * 65536 + j);
        if (!cell) continue;
        for (let k = 0; k < cell.length; k++) {
          const c = cell[k];
          if (x + r <= c.minX || x - r >= c.maxX || z + r <= c.minZ || z - r >= c.maxZ) continue;
          const got = each(c);
          if (got) return got;
        }
      }
    }
    return null;
  }

  function slideStep(at, dx, dz, open, most) {
    // Moves {x, z} by (dx, dz) in steps no longer than `most` metres, along a wall when it cannot go through it.
    // `open(x, z, fromX, fromZ)` says whether a place can be stepped to. -> {x, z, hitX, hitZ}: where it got to, and
    // which way it was stopped.
    const n = Math.max(1, Math.ceil(Math.hypot(dx, dz) / (most || 0.3)));
    let x = at.x, z = at.z, hitX = false, hitZ = false;
    for (let i = 0; i < n; i++) {
      if (dx) { if (open(x + dx / n, z, x, z)) x += dx / n; else hitX = true; }
      if (dz) { if (open(x, z + dz / n, x, z)) z += dz / n; else hitZ = true; }
      if ((hitX || !dx) && (hitZ || !dz)) break;
    }
    return { x, z, hitX, hitZ };
  }

  function inCarBox(c, x, z, pad) {
    // whether a point is in a parked car, `pad` metres added all round
    const s = Math.sin(c.yaw || 0), k = Math.cos(c.yaw || 0), dx = x - c.x, dz = z - c.z;
    return Math.abs(dx * s + dz * k) < 2.35 + pad && Math.abs(dx * k - dz * s) < 1.05 + pad;
  }

  // ---------------------------------------------------------------- Somebody who walks by themself
  // They go straight at where they want to be. From one room to another they go by the doors. Where something stands
  // in the way they go along it, the way that turned least, until they are nearer to where they want to be than where
  // they met it and the way is open again.
  function roomAt(rooms, x, z) {
    return rooms.find((b) => Math.abs(x - b.x) < b.w / 2 && Math.abs(z - b.z) < b.d / 2) || null;
  }

  function findWay(x, z, gx, gz, cell, half, open, step) {
    // The way on foot from (x, z) to (gx, gz) round what stands between -> [[x, z], ...], or null when there is none.
    // It looks over squares `cell` metres wide, as far as `half` metres either way; a place farther off than that is
    // made for by way of the edge. `open(x, z)`: a place can be stood on; `step(x, z, fromX, fromZ)`: it can be
    // stepped to from the one beside it.
    const n = Math.max(1, Math.ceil(half / cell)), wide = 2 * n + 1, all = wide * wide;
    const can = new Int8Array(all), cost = new Float32Array(all).fill(Infinity), from = new Int32Array(all).fill(-1), done = new Uint8Array(all);
    const px = (k) => x + ((k % wide) - n) * cell, pz = (k) => z + (Math.floor(k / wide) - n) * cell;
    const isOpen = (k) => { if (!can[k]) can[k] = open(px(k), pz(k)) ? 1 : -1; return can[k] === 1; };
    const inside = Math.abs(gx - x) <= n * cell && Math.abs(gz - z) <= n * cell;
    const heap = [], push = (k, f) => {
      let i = heap.push([f, k]) - 1;
      for (let up = (i - 1) >> 1; i > 0 && heap[up][0] > heap[i][0]; i = up, up = (i - 1) >> 1) [heap[up], heap[i]] = [heap[i], heap[up]];
    };
    const pop = () => {
      const top = heap[0], last = heap.pop();
      if (!heap.length) return top[1];
      heap[0] = last;
      for (let i = 0; ;) {
        let m = i;
        for (const c of [2 * i + 1, 2 * i + 2]) if (c < heap.length && heap[c][0] < heap[m][0]) m = c;
        if (m === i) return top[1];
        [heap[m], heap[i]] = [heap[i], heap[m]]; i = m;
      }
    };
    const start = n * wide + n;
    let end = -1;
    can[start] = 1; cost[start] = 0; push(start, 0);
    while (heap.length) {
      const k = pop();
      if (done[k]) continue;
      done[k] = 1;
      const c = k % wide, r = Math.floor(k / wide);
      if (inside ? Math.hypot(px(k) - gx, pz(k) - gz) <= cell * 0.75 : c === 0 || r === 0 || c === wide - 1 || r === wide - 1) { end = k; break; }
      for (let dr = -1; dr <= 1; dr++) {
        for (let dc = -1; dc <= 1; dc++) {
          if ((!dr && !dc) || c + dc < 0 || r + dr < 0 || c + dc >= wide || r + dr >= wide) continue;
          const to = k + dr * wide + dc;
          if (done[to] || !isOpen(to) || (dr && dc && (!isOpen(k + dc) || !isOpen(k + dr * wide)))) continue;
          const g = cost[k] + (dr && dc ? 1.4142 : 1) * cell;
          if (g >= cost[to] || !step(px(to), pz(to), px(k), pz(k))) continue;
          cost[to] = g; from[to] = k;
          push(to, g + Math.hypot(px(to) - gx, pz(to) - gz));
        }
      }
    }
    if (end < 0) return null;
    // (straight on wherever nothing is in the way: only the corners are kept)
    const way = inside ? [[gx, gz]] : [];
    for (let k = end; k !== start && k >= 0; k = from[k]) way.unshift([px(k), pz(k)]);
    const clear = (a, b) => {
      const far = Math.hypot(b[0] - a[0], b[1] - a[1]), m = Math.ceil(far / 0.25);
      for (let i = 1, was = a; i <= m; i++) {
        const at = [a[0] + ((b[0] - a[0]) * i) / m, a[1] + ((b[1] - a[1]) * i) / m];
        if (!open(at[0], at[1]) || !step(at[0], at[1], was[0], was[1])) return false;
        was = at;
      }
      return true;
    };
    const kept = [];
    for (let i = 0, at = [x, z]; i < way.length;) {
      let m = i;
      while (m + 1 < way.length && clear(at, way[m + 1])) m++;
      kept.push(at = way[m]); i = m + 1;
    }
    return kept;
  }

  function goAlong(rec, trail, step) {
    // Moves {x, z} on by `step` metres along the places of a way, dropping each from it as it is come to -> the way it
    // went, in radians, or null when there was nowhere left to go
    let way = null;
    while (step > 1e-6 && trail.length) {
      const [tx, tz] = trail[0], left = Math.hypot(tx - rec.x, tz - rec.z);
      if (left > 1e-6) way = Math.atan2(tx - rec.x, tz - rec.z);
      if (left > step) { rec.x += ((tx - rec.x) / left) * step; rec.z += ((tz - rec.z) / left) * step; break; }
      rec.x = tx; rec.z = tz; step -= left; trail.shift();
    }
    return way;
  }

  Object.assign(R, {
    foldHeight, netHeight, netsHeight, groundUnder, walkInWalls, doorPoint, buildingSite, doorRamp, floorsOf, floorHeight, solidsNear,
    slideStep, inCarBox, roomAt, findWay, goAlong, GROUND_COVER_M, STEP_UP_M, DOOR_WIDE_M, FLOOR_OVER_SITE_M,
  });
})(typeof globalThis !== 'undefined' ? globalThis : this);

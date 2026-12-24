'use strict';
/* Winter in the 3D world (the viewer, web/world.js): snow that falls all day, now in flurries and now thick, and a town
   that lies under it. On the days in WINTER_DAYS it comes and goes by itself; `?snow=1` in the address brings it on any
   other day and `?snow=0` leaves it out. The rules (when, how much, where things stand) are plain numbers that the tests
   run in Node; the drawing (`makeWinter`) is handed three.js by the viewer. Loaded after world-roads.js, before world.js. */
(function (root) {
  const R = root.CBMRules || (root.CBMRules = {});
  const { textHash, mixHex } = R;

  // ---------------------------------------------------------------- When, and how hard
  const WINTER_DAYS = [[12, 24], [12, 25]];       // month and day, by the clock of the machine the view is open on
  const SPELL_MIN = 14;                           // the snowfall changes its mind this often
  const LEAST_FALL = 0.14;                        // it never quite stops

  function winterOn(ms, asked) {
    // `asked`: the address of the page ("?snow=1")
    const say = /[?&]snow=([01])(&|$)/.exec(asked || '');
    if (say) return say[1] === '1';
    const d = new Date(ms);
    return WINTER_DAYS.some(([m, day]) => d.getMonth() + 1 === m && d.getDate() === day);
  }

  function snowfallAt(ms) {
    // -> how hard it snows, LEAST_FALL (a few flakes) to 1 (thick). Drawn by lot for each spell of the day, one running
    // into the next. By the clock, so that every screen shows the same snowfall.
    const at = ms / (SPELL_MIN * 60000), i = Math.floor(at), f = at - i, t = f * f * (3 - 2 * f);
    const spell = (n) => { const v = textHash(`snow${n}`); return v < 0.3 ? LEAST_FALL : LEAST_FALL + (1 - LEAST_FALL) * Math.min(1, (v - 0.3) / 0.6); };
    return spell(i) + (spell(i + 1) - spell(i)) * t;
  }

  function snowWind(ms) {
    // -> [x, z] in metres a second: it turns and freshens slowly, more when it snows hard
    const m = ms / 60000, way = Math.sin(m / 7.3) * 1.4 + m / 41, force = (0.4 + 0.5 * Math.sin(m / 2.9) ** 2) * (0.6 + 1.6 * snowfallAt(ms));
    return [Math.cos(way) * force, Math.sin(way) * force];
  }

  function winterWeather(weather, on) { return on && weather === 'rain' ? 'overcast' : weather; }      // what would be rain is snow

  const WINTER_SKY = ['#8ea3bd', '#a8b8cc', '#c3cfde', '#e3eaf2'];
  function winterLook(look, fall) {
    // the town's light (`cityLook`) on a day of snow: a pale sky, a softer sun and a white haze, more so the harder it falls
    const much = 0.3 + 0.6 * fall, by = much * look.day;
    const sun = { ...look.sun, intensity: look.sun.intensity * (1 - 0.45 * fall * look.day) };
    return {
      ...look, sun, sky: look.sky.map((c, i) => mixHex(c, WINTER_SKY[i], by)),
      dull: Math.max(look.dull, 0.75 * fall), stars: look.stars * (1 - fall),
      fog: { color: mixHex(mixHex(look.fog.color, '#2a3850', 0.5 * (1 - look.day)), '#d3dde8', by), density: look.fog.density * (1 + 1.5 * fall) },
    };
  }

  // ---------------------------------------------------------------- Where the trees and the snowmen stand
  function segFar(x, z, a, b) {
    const dx = b[0] - a[0], dz = b[1] - a[1], l = dx * dx + dz * dz;
    const t = l ? Math.max(0, Math.min(1, ((x - a[0]) * dx + (z - a[1]) * dz) / l)) : 0;
    return Math.hypot(x - a[0] - dx * t, z - a[1] - dz * t);
  }
  function inRing(x, z, ring) {
    let is = false;
    for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
      if ((ring[i][1] > z) !== (ring[j][1] > z) && x < ((ring[j][0] - ring[i][0]) * (z - ring[i][1])) / (ring[j][1] - ring[i][1]) + ring[i][0]) is = !is;
    }
    return is;
  }
  function nearLine(x, z, pts, gap, closed) {
    for (let i = closed ? 0 : 1; i < pts.length; i++) if (segFar(x, z, pts[(i || pts.length) - 1], pts[i]) < gap) return true;
    return false;
  }
  function winterSpots(chunk, taken) {
    // -> {trees: [[x, z, size, turn]], men: [[x, z, turn]]} for one block of the map: the same on every screen. Clear of the
    // roads and their pavements, of buildings, water and car parks, and of whatever `taken(x, z, r)` says.
    const trees = [], men = [], size = Number(chunk.size_m) || 320, c = chunk.center || {};
    const cx = Number(c.x ?? (Number(chunk.ix) || 0) * size), cz = Number(c.z ?? (Number(chunk.iz) || 0) * size);
    const key = `${chunk.ix}_${chunk.iz}`;
    const free = (x, z, r) => !(chunk.roads || []).some((d) => nearLine(x, z, d.points || [], (Number(d.width_m) || 7) / 2 + 3.2 + r, false))
      && !(chunk.waterways || []).some((d) => nearLine(x, z, d.points || [], (Number(d.width_m) || 6) / 2 + 1 + r, false))
      && !(chunk.buildings || []).some((b) => (b.footprint || []).length > 2 && (inRing(x, z, b.footprint) || nearLine(x, z, b.footprint, 1.2 + r, true)))
      && !(chunk.zones || []).some((d) => (d.kind === 'water' || d.kind === 'parking') && (d.points || []).length > 2 && inRing(x, z, d.points))
      && !trees.some((t) => Math.hypot(t[0] - x, t[1] - z) < 7) && !men.some((m) => Math.hypot(m[0] - x, m[1] - z) < 4) && !(taken && taken(x, z, r));
    for (let i = 0; i < 260 && (trees.length < 26 || men.length < 7); i++) {
      const h = (s) => textHash(`${s}${key}:${i}`), x = cx + (h('wx') - 0.5) * (size - 8), z = cz + (h('wz') - 0.5) * (size - 8);
      if (i % 5 === 4) { if (men.length < 7 && free(x, z, 0.8)) men.push([x, z, h('wt') * Math.PI * 2]); }
      else if (trees.length < 26 && free(x, z, 2)) trees.push([x, z, 0.75 + h('ws') * 0.75, h('wt') * Math.PI * 2]);
    }
    return { trees, men };
  }

  // ---------------------------------------------------------------- Drawing it
  // The snow that lies: every material out of doors is given a few lines more in its shader, which whiten what faces up.
  // One number (`uSnow`) turns it all on and off, so nothing is built twice and at 0 the town is as it always was.
  const SNOW_VERTEX_TOP = 'varying vec3 vSnowN;\nvarying vec3 vSnowP;\n';
  const SNOW_VERTEX = `
    vec4 snowP = vec4(transformed, 1.0); vec3 snowN = objectNormal;
    #ifdef USE_INSTANCING
      snowP = instanceMatrix * snowP; snowN = mat3(instanceMatrix) * snowN;
    #endif
    vSnowP = (modelMatrix * snowP).xyz; vSnowN = mat3(modelMatrix) * snowN;`;
  const SNOW_FRAGMENT_TOP = `varying vec3 vSnowN;
    varying vec3 vSnowP;
    uniform float uSnow; uniform float uSnowMuch; uniform float uSnowFrom;
    float snowHash(vec2 p) { vec3 q = fract(vec3(p.xyx) * 0.1031); q += dot(q, q.yzx + 33.33); return fract((q.x + q.y) * q.z); }
    float snowNoise(vec2 p) { vec2 i = floor(p), f = fract(p); f = f * f * (3.0 - 2.0 * f);
      return mix(mix(snowHash(i), snowHash(i + vec2(1.0, 0.0)), f.x), mix(snowHash(i + vec2(0.0, 1.0)), snowHash(i + vec2(1.0, 1.0)), f.x), f.y); }
  `;
  const SNOW_FRAGMENT = `
    float snowLies = 0.0;
    if (uSnow > 0.0) {
      float drift = snowNoise(vSnowP.xz * 0.16) * 0.6 + snowNoise(vSnowP.xz * 1.3) * 0.4;
      float up = normalize(vSnowN).y + (drift - 0.5) * 0.22;
      snowLies = uSnow * 0.96 * smoothstep(uSnowFrom, uSnowFrom + 0.28, up) * smoothstep(0.86 - uSnowMuch, 1.16 - uSnowMuch, drift);
      diffuseColor.rgb = mix(diffuseColor.rgb, mix(vec3(0.34, 0.42, 0.55), vec3(0.66, 0.70, 0.76), smoothstep(0.2, 0.8, drift)), snowLies);
    }`;

  function makeWinter({ THREE, world, heightAt, taken, small }) {
    const lies = { value: 0 }, T = 24;           // T: how many metres round the eye the flakes fall
    const w = { on: false, fall: 0, drift: [0, 0], counts: { trees: 0, men: 0 } };
    let flakes = null, group = null, looked = 0, shapes = null;
    const placed = new Map();

    function wear(mat, much, from) {
      if (!mat || !mat.isMeshStandardMaterial || !mat.userData || mat.userData.snow || mat.userData.dry) return;
      mat.userData.snow = true;
      mat.onBeforeCompile = (sh) => {
        sh.uniforms.uSnow = lies; sh.uniforms.uSnowMuch = { value: much }; sh.uniforms.uSnowFrom = { value: from };
        sh.vertexShader = SNOW_VERTEX_TOP + sh.vertexShader.replace('#include <project_vertex>', `#include <project_vertex>${SNOW_VERTEX}`);
        sh.fragmentShader = SNOW_FRAGMENT_TOP + sh.fragmentShader
          .replace('#include <color_fragment>', `#include <color_fragment>${SNOW_FRAGMENT}`)
          .replace('#include <roughnessmap_fragment>', '#include <roughnessmap_fragment>\nroughnessFactor = mix(roughnessFactor, 0.93, snowLies);')
          .replace('#include <metalnessmap_fragment>', '#include <metalnessmap_fragment>\nmetalnessFactor *= 1.0 - snowLies;');
      };
      mat.needsUpdate = true;
    }

    function dress(top) {
      if (!top) return;
      const roads = new Map();
      Object.values(world.roadMatSets || {}).forEach((s) => { roads.set(s.tar, 0.4); roads.set(s.bed, 0.75); });
      top.traverse((o) => {
        if (!o.isMesh || !o.material || Array.isArray(o.material) || o.layers.mask !== 1) return;       // (the parts of cars are on a layer of their own)
        const m = o.material;
        if (m.transparent) return;
        if (m.userData.ice) wear(m, 0.42, 0.4);                                  // water: ice with snow blown over it
        else if (roads.has(m)) wear(m, roads.get(m), 0.4);
        else wear(m, 1.2, o.isInstancedMesh ? 0.02 : 0.42);                      // (on a tree it lies on steeper places than on a roof)
      });
    }

    function makeFlakes() {
      const n = small ? 9000 : 18000, at = new Float32Array(n * 3), own = new Float32Array(n * 3);
      for (let i = 0; i < n * 3; i++) { at[i] = Math.random() * T * 2; own[i] = Math.random(); }
      const geo = new THREE.BufferGeometry();
      geo.setAttribute('position', new THREE.BufferAttribute(at, 3)); geo.setAttribute('own', new THREE.BufferAttribute(own, 3));
      const mat = new THREE.ShaderMaterial({
        transparent: true, depthWrite: false,
        uniforms: { uT: { value: 0 }, uEye: { value: new THREE.Vector3() }, uDrift: { value: new THREE.Vector2() }, uPx: { value: 800 }, uLit: { value: new THREE.Color(1, 1, 1) }, uRoom: { value: new THREE.Vector4() }, uRoomTop: { value: -1e6 } },
        vertexShader: `attribute vec3 own; uniform float uT, uPx, uRoomTop; uniform vec3 uEye; uniform vec2 uDrift; uniform vec4 uRoom; varying float vA;
          void main() {
            float box = ${(T * 2).toFixed(1)};
            vec3 p = position;
            p.y -= uT * (1.0 + own.x * 0.9);
            p.xz += uDrift + vec2(sin(uT * (0.6 + own.y) + own.z * 6.28), cos(uT * (0.5 + own.z) + own.y * 6.28)) * 0.35;
            p = mod(p - uEye, box) - box * 0.5;
            float far = length(p) / (box * 0.5);
            p += uEye;
            vec4 mv = viewMatrix * vec4(p, 1.0);
            gl_Position = projectionMatrix * mv;
            float px = (0.06 + own.y * 0.08) * uPx / max(0.4, -mv.z);
            gl_PointSize = clamp(px, 1.6, 18.0);
            vA = (1.0 - smoothstep(0.7, 1.0, far)) * smoothstep(0.4, 1.6, -mv.z) * clamp(px / 1.6, 0.45, 1.0);
            if (p.y < uRoomTop && abs(p.x - uRoom.x) < uRoom.z && abs(p.z - uRoom.y) < uRoom.w) gl_Position = vec4(2.0, 2.0, 2.0, 1.0);
          }`,
        fragmentShader: `uniform vec3 uLit; varying float vA;
          void main() { float d = length(gl_PointCoord - 0.5); gl_FragColor = vec4(uLit, vA * 0.92 * (1.0 - smoothstep(0.22, 0.5, d))); if (gl_FragColor.a < 0.02) discard; }`,
      });
      flakes = new THREE.Points(geo, mat);
      flakes.frustumCulled = false; flakes.renderOrder = 5; flakes.userData.total = n;
      world.scene.add(flakes);
    }

    function together(parts) {
      // [[shape, colour]] -> one shape that keeps their colours corner by corner: one thing to draw, not ten
      const pos = [], nor = [], col = [], c = new THREE.Color();
      parts.forEach(([geo, tone]) => {
        const g = geo.toNonIndexed(); c.set(tone);
        for (let i = 0; i < g.attributes.position.count; i++) {
          pos.push(g.attributes.position.getX(i), g.attributes.position.getY(i), g.attributes.position.getZ(i));
          nor.push(g.attributes.normal.getX(i), g.attributes.normal.getY(i), g.attributes.normal.getZ(i)); col.push(c.r, c.g, c.b);
        }
        geo.dispose(); g.dispose();
      });
      const out = new THREE.BufferGeometry();
      out.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3)); out.setAttribute('normal', new THREE.Float32BufferAttribute(nor, 3)); out.setAttribute('color', new THREE.Float32BufferAttribute(col, 3));
      return out;
    }
    function makeShapes() {
      const ball = (r, x, y, z, n) => new THREE.SphereGeometry(r, n || 12, n ? 5 : 9).translate(x, y, z), coal = '#15181d', snow = '#e8eef5';
      const s = {
        tree: together([[new THREE.CylinderGeometry(0.16, 0.22, 1.2, 6).translate(0, 0.5, 0), '#5c4028'],
          ...[[1.75, 2.6, 2.0], [1.4, 2.2, 3.4], [1.0, 1.9, 4.7], [0.6, 1.4, 5.8]].map(([r, h, y]) => [new THREE.ConeGeometry(r, h, 9).translate(0, y, 0), '#1d4d2f'])]),
        star: new THREE.OctahedronGeometry(0.24).translate(0, 6.7, 0),
        man: together([[ball(0.62, 0, 0.5, 0), snow], [ball(0.44, 0, 1.3, 0), snow], [ball(0.3, 0, 1.88, 0), snow],
          [new THREE.ConeGeometry(0.05, 0.3, 6).rotateX(Math.PI / 2).translate(0, 1.88, 0.4), '#ea580c'],
          [new THREE.CylinderGeometry(0.2, 0.22, 0.34, 10).translate(0, 2.28, 0), coal], [new THREE.CylinderGeometry(0.34, 0.34, 0.04, 12).translate(0, 2.12, 0), coal],
          [new THREE.TorusGeometry(0.28, 0.07, 6, 12).rotateX(Math.PI / 2).translate(0, 1.64, 0), '#c01f2e'],
          ...[[-0.1, 1.97, 0.28], [0.1, 1.97, 0.28], [0, 1.4, 0.43], [0, 1.2, 0.43]].map(([x, y, z]) => [ball(0.035, x, y, z, 6), coal])]),
        treeMat: new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.85 }), manMat: new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.92 }),
        gold: new THREE.MeshStandardMaterial({ color: '#fde047', emissive: '#facc15', emissiveIntensity: 1.6 }),
        lamp: new THREE.PointsMaterial({ size: 0.36, vertexColors: true, transparent: true, depthWrite: false, toneMapped: false }),
      };
      wear(s.treeMat, 1.2, 0.4);
      return s;
    }

    function place(key, chunk) {
      // the trees with their lights, and the snowmen, of one block
      if (!shapes) shapes = makeShapes();
      const spots = winterSpots(chunk, taken), g = new THREE.Group(), o = new THREE.Object3D();
      const many = (geo, mat, list, shadow) => {
        const m = new THREE.InstancedMesh(geo, mat, list.length);
        list.forEach(([x, z, size, turn], i) => { o.position.set(x, heightAt(x, z) - 0.05, z); o.rotation.set(0, turn, 0); o.scale.setScalar(size); o.updateMatrix(); m.setMatrixAt(i, o.matrix); });
        m.castShadow = !!shadow; m.receiveShadow = true; m.frustumCulled = false; g.add(m);
      };
      if (spots.trees.length) {
        many(shapes.tree, shapes.treeMat, spots.trees, true); many(shapes.star, shapes.gold, spots.trees);
        const pos = [], col = [], c = new THREE.Color(), tones = ['#ff4d4d', '#ffd24d', '#5dff8a', '#5db4ff', '#ff8af0'];
        spots.trees.forEach(([x, z, size, turn], ti) => {
          const y0 = heightAt(x, z);
          for (let k = 0; k < 44; k++) {                    // wound round it from the skirt to the top
            const up = k / 44, a = turn + k * 0.83, r = (1.85 * (1 - up) + 0.16) * size;
            pos.push(x + Math.cos(a) * r, y0 + (1.0 + up * 5.4) * size, z + Math.sin(a) * r);
            c.set(tones[(k + ti) % tones.length]); col.push(c.r, c.g, c.b);
          }
        });
        const geo = new THREE.BufferGeometry();
        geo.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3)); geo.setAttribute('color', new THREE.Float32BufferAttribute(col, 3));
        const lights = new THREE.Points(geo, shapes.lamp); lights.userData.own = true; g.add(lights);
      }
      if (spots.men.length) {
        many(shapes.man, shapes.manMat, spots.men.map(([x, z, turn]) => [x, z, 0.9, turn]), true);
      }
      g.userData = { trees: spots.trees.length, men: spots.men.length };
      group.add(g); placed.set(key, g);
    }
    function drop(key) {
      const g = placed.get(key);
      group.remove(g); placed.delete(key);
      g.children.forEach((o) => { if (o.isInstancedMesh) o.dispose(); else if (o.userData.own) o.geometry.dispose(); });
    }

    w.dress = dress;
    w.tend = (dt, now, room) => {
      // every frame, once the camera stands where it will: `room` is the room the eye is in ({x, z, w, d, top}) or null
      lies.value = w.on ? 1 : 0;
      if (!w.on) { if (flakes) flakes.visible = false; if (group) group.visible = false; return; }
      if (!flakes) { makeFlakes(); group = new THREE.Group(); world.scene.add(group); }
      const u = flakes.material.uniforms, wind = snowWind(now), day = world.look ? world.look.day : 1, box = T * 2;
      w.drift = w.drift.map((v, i) => (v + wind[i] * dt) % box);
      flakes.visible = true; flakes.geometry.setDrawRange(0, Math.round(flakes.userData.total * w.fall));
      w.time = (w.time || 0) + dt; u.uT.value = w.time; u.uDrift.value.set(w.drift[0], w.drift[1]);
      u.uEye.value.copy(world.camera.position);
      u.uPx.value = world.renderer.domElement.height / (2 * Math.tan((world.camera.fov * Math.PI) / 360));
      u.uLit.value.setRGB(0.84 + 0.16 * day, 0.88 + 0.12 * day, 0.95 + 0.05 * day);
      u.uRoomTop.value = room ? room.top : -1e6;
      if (room) u.uRoom.value.set(room.x, room.z, room.w / 2, room.d / 2);
      group.visible = true;
      if (shapes) shapes.lamp.opacity = (0.75 + 0.25 * Math.sin(now / 420)) * (1 - 0.45 * day);
      if (now - looked < 1200) return;
      looked = now;
      [world.earthGroup, world.viceBackdropGroup, world.dynamicGroup, world.propsGroup, world.horizonGroup, world.groundMesh].forEach(dress);
      if (world.carDraw) wear(world.carDraw.paintMat, 1.2, 0.7);                 // (on the flat of a car's roof and bonnet)
      const here = world.loadedChunks || {};
      [...placed.keys()].forEach((k) => { if (!here[k] || here[k] !== placed.get(k).userData.of) drop(k); });
      const next = Object.keys(here).find((k) => !placed.has(k) && here[k].userData && here[k].userData.chunkData);
      if (next) { place(next, here[next].userData.chunkData); placed.get(next).userData.of = here[next]; looked = now - 1000; }      // one block at a time
      placed.forEach((g, k) => { g.visible = here[k].visible; });
      w.counts = [...placed.values()].reduce((n, g) => ({ trees: n.trees + g.userData.trees, men: n.men + g.userData.men }), { trees: 0, men: 0 });
    };
    return w;
  }

  Object.assign(R, { WINTER_DAYS, LEAST_FALL, winterOn, snowfallAt, snowWind, winterWeather, winterLook, winterSpots, makeWinter });
  if (typeof module !== 'undefined' && module.exports) module.exports = R;
})(typeof globalThis !== 'undefined' ? globalThis : this);

'use strict';
/* Globs: luminous orbs drawn on a canvas. A glob has a bright core, broken rings that orbit it and a
   shell of particle streaks. It pulses while things are normal and throws spikes when it needs the
   user. One colour, chosen by the user and kept on this device, tints every glob.

   window.CBMGlob (exposed as CBM.glob):
     color() / setColor(css) / onColor(fn) / picker()      the theme colour
     rgb(cssColour) -> [r, g, b]
     layer(host) -> {draw(view, nodes, seconds), canvas}    orbs behind the map's SVG
     stage(host) -> {update(tasks), say(kind, id), onPick, destroy(),   the dispatcher and its agents
                     voice({caption, energy, level, speaking} | null), onHub,   a spoken conversation shown on the dispatcher
                     name(text)}                                         what the dispatcher glob is called
     avatar(size, state) -> element                          a small still glob for a chat row */
(() => {
  const KEY = 'cbm.globColor', DEFAULT = '#ff9a1f';
  const listeners = new Set();
  let theme = DEFAULT;
  try { theme = localStorage.getItem(KEY) || DEFAULT; } catch (e) { /* private window */ }
  document.documentElement.style.setProperty('--glob', theme);

  const probe = document.createElement('canvas').getContext('2d');
  const rgbCache = new Map();
  function rgb(color) {
    if (rgbCache.has(color)) return rgbCache.get(color);
    let c = color;
    if (typeof c === 'string' && c.startsWith('var(')) c = getComputedStyle(document.documentElement).getPropertyValue(c.slice(4, -1)).trim();
    probe.fillStyle = '#000'; probe.fillStyle = c || DEFAULT;
    const v = probe.fillStyle;
    let out;
    if (v[0] === '#') out = [parseInt(v.slice(1, 3), 16), parseInt(v.slice(3, 5), 16), parseInt(v.slice(5, 7), 16)];
    else { const m = v.match(/[\d.]+/g) || [255, 154, 31]; out = [Number(m[0]), Number(m[1]), Number(m[2])]; }
    rgbCache.set(color, out);
    return out;
  }
  const mix = (c, w) => [c[0] + (255 - c[0]) * w, c[1] + (255 - c[1]) * w, c[2] + (255 - c[2]) * w].map(Math.round);
  const css = (c, a) => `rgba(${c[0]},${c[1]},${c[2]},${Math.max(0, Math.min(1, a)).toFixed(3)})`;
  const calm = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  function setColor(value) {
    theme = value;
    try { localStorage.setItem(KEY, value); } catch (e) { /* not stored */ }
    document.documentElement.style.setProperty('--glob', value);
    for (const fn of listeners) { try { fn(value); } catch (e) { console.error(e); } }
  }
  function picker() {
    const input = document.createElement('input');
    input.type = 'color'; input.value = theme; input.className = 'glob-picker';
    input.title = 'Glob colour'; input.setAttribute('aria-label', 'Glob colour');
    input.addEventListener('input', () => setColor(input.value));
    return input;
  }

  function rng(seed) {
    let a = (seed >>> 0) || 1;
    return () => { a |= 0; a = (a + 0x6d2b79f5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
  }
  function seedOf(text) {
    let hsh = 2166136261;
    for (let i = 0; i < text.length; i++) { hsh ^= text.charCodeAt(i); hsh = Math.imul(hsh, 16777619); }
    return hsh >>> 0;
  }
  /* ---- the shape of one glob: a cloud of small globs linked by threads round a bright core. No rings.
     The layout is fixed per seed, so a glob keeps its character. */
  const SIZES = [10, 16, 26, 40, 60, 90];
  const models = new Map();
  const P = new Float32Array(90 * 3);  // projected nodes: x, y, nearness (0 back .. 1 front)
  function model(seed, want) {
    const M = SIZES.find((n) => n >= want) || 90, key = seed + ':' + M;
    let m = models.get(key);
    if (m) return m;
    const rnd = rng(seed ^ (M * 2654435761)), pos = new Float32Array(M * 3), size = new Float32Array(M), deep = [];
    for (let i = 0; i < M; i++) {
      const yv = 1 - (2 * (i + 0.5)) / M, rad = Math.sqrt(1 - yv * yv), th = i * 2.39996 + (rnd() - 0.5) * 0.6;
      const inner = rnd() < 0.3, d = inner ? 0.4 + rnd() * 0.35 : 0.84 + rnd() * 0.16;
      pos[i * 3] = Math.cos(th) * rad * d; pos[i * 3 + 1] = (yv + (rnd() - 0.5) * 0.1) * d; pos[i * 3 + 2] = Math.sin(th) * rad * d;
      size[i] = 0.6 + rnd() * 0.9;
      if (inner) deep.push(i);
    }
    const links = [], seen = new Set();   // threads: each node to its nearest neighbours [a, b, phase, ...]
    for (let i = 0; i < M; i++) {
      const near = [];
      for (let j = 0; j < M; j++) {
        if (j === i) continue;
        const dx = pos[i * 3] - pos[j * 3], dy = pos[i * 3 + 1] - pos[j * 3 + 1], dz = pos[i * 3 + 2] - pos[j * 3 + 2];
        near.push([dx * dx + dy * dy + dz * dz, j]);
      }
      near.sort((p, q) => p[0] - q[0]);
      for (const [, j] of near.slice(0, rnd() < 0.4 ? 3 : 2)) {
        const k = i < j ? i * 1000 + j : j * 1000 + i;
        if (!seen.has(k)) { seen.add(k); links.push(i, j, rnd()); }
      }
    }
    const spokes = [];                     // threads from the core to the inner globs [node, phase, ...]
    for (const i of deep) spokes.push(i, rnd());
    m = { M, pos, size, links, spokes, spin: (rnd() < 0.5 ? -1 : 1) * (0.1 + rnd() * 0.14), tilt: (rnd() - 0.5) * 0.8, phase: rnd() * 6.28 };
    models.set(key, m);
    return m;
  }

  /* o: {rgb, seed, energy 0..1 (how hard it pulses and how much moves along its threads),
         spike 0..1 (an even crown of spikes round the rim), dim 0..1, hollow, density} */
  function drawOrb(ctx, x, y, r, t, o) {
    if (r < 2) return;
    const c = o.rgb, hot = mix(c, 0.5), white = mix(c, 0.92);
    const energy = o.energy == null ? 0.3 : o.energy, spike = o.spike || 0, dim = o.dim == null ? 1 : o.dim;
    const hollow = !!o.hollow;
    const m = model(o.seed || 1, hollow ? 26 : Math.max(8, Math.min(90, r * (o.density || 1.5) * 0.42)));
    const R = r * (1 + (0.02 + 0.04 * energy) * Math.sin(t * (1.5 + 2.6 * energy) + m.phase));
    ctx.save();
    ctx.translate(x, y);
    ctx.globalCompositeOperation = 'lighter';
    ctx.lineCap = 'round'; ctx.lineJoin = 'round';

    // the body: a soft glow, a little brighter towards the rim. No outline.
    let g = ctx.createRadialGradient(0, 0, R * 0.05, 0, 0, R * 1.18);
    g.addColorStop(0, css(c, (hollow ? 0.04 : 0.15) * dim)); g.addColorStop(0.5, css(c, 0.06 * dim));
    g.addColorStop(0.86, css(c, (hollow ? 0.15 : 0.12) * dim)); g.addColorStop(1, css(c, 0));
    ctx.fillStyle = g; ctx.beginPath(); ctx.arc(0, 0, R * 1.18, 0, 6.2832); ctx.fill();

    // turn the cloud and project it
    const rot = t * m.spin * (1 + energy * 1.4), cr = Math.cos(rot), sr = Math.sin(rot), ct = Math.cos(m.tilt), sn = Math.sin(m.tilt);
    for (let i = 0; i < m.M; i++) {
      const px = m.pos[i * 3], py = m.pos[i * 3 + 1], pz = m.pos[i * 3 + 2];
      const x1 = px * cr + pz * sr, z1 = -px * sr + pz * cr;
      P[i * 3] = x1 * R; P[i * 3 + 1] = (py * ct - z1 * sn) * R; P[i * 3 + 2] = (py * sn + z1 * ct + 1) / 2;
    }
    const L = m.links, thin = Math.max(0.5, Math.min(1.4, R * 0.007));

    if (hollow) {
      // a container: only faint specks mark its surface, so the globs inside show through
      ctx.fillStyle = css(c, 0.3 * dim);
      ctx.beginPath();
      for (let i = 0; i < m.M; i++) { const sz = Math.max(0.5, R * 0.006) * m.size[i]; ctx.moveTo(P[i * 3] + sz, P[i * 3 + 1]); ctx.arc(P[i * 3], P[i * 3 + 1], sz, 0, 6.2832); }
      ctx.fill();
    } else {
      // threads linking the small globs: far ones faint, near ones bright
      for (let pass = 0; pass < 2; pass++) {
        ctx.beginPath();
        for (let k = 0; k < L.length; k += 3) {
          const a = L[k] * 3, b = L[k + 1] * 3;
          if (((P[a + 2] + P[b + 2]) / 2 > 0.5) !== (pass === 1)) continue;
          ctx.moveTo(P[a], P[a + 1]); ctx.lineTo(P[b], P[b + 1]);
        }
        if (pass === 1 && R > 30) { ctx.strokeStyle = css(c, 0.12 * dim); ctx.lineWidth = thin * 4; ctx.stroke(); }
        ctx.strokeStyle = css(pass ? mix(c, 0.3) : c, (pass ? 0.6 : 0.17) * dim); ctx.lineWidth = pass ? thin * 1.3 : thin;
        ctx.stroke();
      }
      ctx.beginPath();
      for (let k = 0; k < m.spokes.length; k += 2) { const a = m.spokes[k] * 3; ctx.moveTo(0, 0); ctx.lineTo(P[a], P[a + 1]); }
      ctx.strokeStyle = css(c, 0.26 * dim); ctx.lineWidth = thin; ctx.stroke();

      // movement along the threads: slow and sparse at rest, quick and everywhere while it works
      const share = 0.14 + 0.75 * energy, speed = 0.22 + 1.2 * energy, bead = Math.max(0.9, R * 0.016);
      ctx.fillStyle = css(white, 0.95 * dim);
      ctx.beginPath();
      for (let k = 0; k < L.length; k += 3) {
        const ph = L[k + 2];
        if (ph > share) continue;
        const a = L[k] * 3, b = L[k + 1] * 3, u = (t * speed * (0.6 + ph) + ph * 9) % 1;
        if ((P[a + 2] + P[b + 2]) / 2 < 0.35) continue;
        const bx = P[a] + (P[b] - P[a]) * u, by = P[a + 1] + (P[b + 1] - P[a + 1]) * u;
        ctx.moveTo(bx + bead, by); ctx.arc(bx, by, bead, 0, 6.2832);
      }
      for (let k = 0; k < m.spokes.length; k += 2) {   // out from the core
        const ph = m.spokes[k + 1];
        if (ph > share + 0.2) continue;
        const a = m.spokes[k] * 3, u = (t * speed * (0.7 + ph) + ph * 5) % 1;
        ctx.moveTo(P[a] * u + bead, P[a + 1] * u); ctx.arc(P[a] * u, P[a + 1] * u, bead, 0, 6.2832);
      }
      ctx.fill();

      // the small globs themselves: a halo, then a bright body
      for (let pass = 0; pass < 2; pass++) {
        ctx.beginPath();
        for (let i = 0; i < m.M; i++) {
          const f = P[i * 3 + 2], sz = Math.max(0.7, R * 0.02) * m.size[i] * (0.55 + 0.7 * f) * (pass ? 1 : 2.7);
          if (pass === 0 && f < 0.45) continue;
          ctx.moveTo(P[i * 3] + sz, P[i * 3 + 1]); ctx.arc(P[i * 3], P[i * 3 + 1], sz, 0, 6.2832);
        }
        ctx.fillStyle = pass ? css(mix(c, 0.6), 0.9 * dim) : css(c, 0.2 * dim);
        ctx.fill();
      }

      // core
      g = ctx.createRadialGradient(0, 0, 0, 0, 0, R * 0.6);
      g.addColorStop(0, css(c, 0.5 * dim)); g.addColorStop(0.5, css(c, 0.15 * dim)); g.addColorStop(1, css(c, 0));
      ctx.fillStyle = g; ctx.beginPath(); ctx.arc(0, 0, R * 0.6, 0, 6.2832); ctx.fill();
      const core = R * (0.2 + 0.06 * energy) * (1 + 0.08 * Math.sin(t * 5 + m.phase));
      g = ctx.createRadialGradient(0, 0, 0, 0, 0, core);
      g.addColorStop(0, css(white, 0.95 * dim)); g.addColorStop(0.4, css(hot, 0.7 * dim)); g.addColorStop(1, css(c, 0));
      ctx.fillStyle = g; ctx.beginPath(); ctx.arc(0, 0, core, 0, 6.2832); ctx.fill();
    }

    // spikes: an even crown round the rim, every spike the same, all pulsing together
    if (spike > 0.02) {
      const K = Math.max(14, Math.min(44, Math.round(R * 0.42))), step = 6.2832 / K, half = step * 0.3;
      const base = R * 1.03, len = R * (0.06 + 0.22 * spike);
      ctx.beginPath();
      for (let k = 0; k < K; k++) {
        const a = k * step;
        ctx.moveTo(Math.cos(a - half) * base, Math.sin(a - half) * base);
        ctx.lineTo(Math.cos(a) * (base + len), Math.sin(a) * (base + len));
        ctx.lineTo(Math.cos(a + half) * base, Math.sin(a + half) * base);
      }
      ctx.fillStyle = css(c, (0.14 + 0.2 * spike) * dim); ctx.fill();
      ctx.strokeStyle = css(white, (0.35 + 0.55 * spike) * dim); ctx.lineWidth = Math.max(0.8, R * 0.012); ctx.stroke();
    }
    ctx.restore();
  }

  function fit(canvas, host) {
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const w = Math.max(1, host.clientWidth), hgt = Math.max(1, host.clientHeight);
    if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(hgt * dpr)) {
      canvas.width = Math.round(w * dpr); canvas.height = Math.round(hgt * dpr);
    }
    return { dpr, w, h: hgt };
  }

  /* ---- orbs behind the map: the SVG on top keeps the labels, dots, connectors and all the input */
  function layer(host) {
    const canvas = document.createElement('canvas');
    canvas.className = 'glob-layer';
    host.prepend(canvas);
    const ctx = canvas.getContext('2d');
    const sprites = new Map();
    return {
      canvas,
      // a small glowing glob, pre-drawn once per colour; draw it with ctx.drawImage
      sprite(c) {
        const key = c.join(',');
        let sp = sprites.get(key);
        if (!sp) {
          sp = document.createElement('canvas'); sp.width = sp.height = 48;
          const sx = sp.getContext('2d'), g = sx.createRadialGradient(24, 24, 0, 24, 24, 24);
          g.addColorStop(0, css(mix(c, 0.95), 1)); g.addColorStop(0.16, css(mix(c, 0.5), 0.95)); g.addColorStop(0.42, css(c, 0.32)); g.addColorStop(1, css(c, 0));
          sx.fillStyle = g; sx.fillRect(0, 0, 48, 48);
          sprites.set(key, sp);
        }
        return sp;
      },
      // view: the SVG's pan/zoom {x, y, k}; box: the SVG viewBox size; nodes: {x, y, r, s, rgb, seed, energy, spike, dim}
      draw(view, box, nodes, t, inside) {
        const { dpr, w, h: hgt } = fit(canvas, host);
        ctx.setTransform(1, 0, 0, 1, 0, 0);
        ctx.clearRect(0, 0, canvas.width, canvas.height);
        const fitScale = Math.min(w / box.w, hgt / box.h);  // the SVG letterboxes its viewBox the same way
        const ox = (w - box.w * fitScale) / 2, oy = (hgt - box.h * fitScale) / 2;
        const k = dpr * fitScale * view.k;
        ctx.setTransform(k, 0, 0, k, dpr * (ox + view.x * fitScale), dpr * (oy + view.y * fitScale));
        const budget = Math.max(0.5, Math.min(1.6, 5200 / (nodes.reduce((n, b) => n + b.r, 0) * view.k * 1.5 + 1)));
        for (const n of nodes) drawOrb(ctx, n.x, n.y, n.r * (n.s || 1), t, { rgb: n.rgb, seed: n.seed, energy: n.energy, spike: n.spike, dim: n.dim, hollow: n.hollow, density: 1.5 * budget * Math.min(1.4, view.k) });
        if (inside) { ctx.globalCompositeOperation = 'lighter'; inside(ctx); ctx.globalAlpha = 1; ctx.globalCompositeOperation = 'source-over'; }
      },
    };
  }

  /* ---- a still glob for chat rows */
  function avatar(size, state) {
    const canvas = document.createElement('canvas');
    const dpr = Math.min(2, window.devicePixelRatio || 1), px = size || 28;
    canvas.width = canvas.height = Math.round(px * dpr);
    canvas.style.width = canvas.style.height = px + 'px';
    canvas.className = 'glob-avatar';
    const paint = () => {
      const ctx = canvas.getContext('2d');
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, px, px);
      const look = stateLook(state);
      drawOrb(ctx, px / 2, px / 2, px * (look.spike ? 0.3 : 0.38), 1.3, { rgb: look.rgb, seed: 7, energy: look.energy, spike: look.spike * 0.8, dim: look.dim, density: 3 });
    };
    paint();
    const repaint = () => { if (canvas.isConnected) paint(); else listeners.delete(repaint); };
    listeners.add(repaint);
    return canvas;
  }
  function stateLook(state) {
    const base = rgb(theme);
    if (state === 'done') return { rgb: rgb('var(--fresh)'), energy: 0.15, spike: 0, dim: 0.85 };
    if (state === 'failed') return { rgb: rgb('var(--danger)'), energy: 0.1, spike: 0, dim: 0.7 };
    if (state === 'attention') return { rgb: mix(base, 0.25), energy: 0.9, spike: 1, dim: 1 };
    if (state === 'working') return { rgb: base, energy: 0.85, spike: 0, dim: 1 };
    return { rgb: base, energy: 0.3, spike: 0, dim: 0.9 };
  }

  /* ---- the dispatcher and the agents it sends out */
  const LOOK = { planning: 'working', queued: 'working', running: 'working', needs_approval: 'attention', done: 'done',
                 failed: 'failed', cancelled: 'failed', denied: 'failed' };
  const EXEC = { claude: 'Claude', gemini: 'Gemini', local: 'Local model', manager: 'The manager' }; // manager: an overwrite, which no agent runs
  function stage(host) {
    host.classList.add('glob-stage');
    const canvas = document.createElement('canvas');
    const swatch = picker();
    host.replaceChildren(canvas, swatch);
    const ctx = canvas.getContext('2d');
    const st = { tasks: [], agents: new Map(), heard: 0, bursts: new Map(), onPick: null, alive: true, hit: [],
                 voice: null, onHub: null, hub: null, level: 0, clock: null, last: 0 };
    const now = () => performance.now() / 1000;

    function place() {
      const { w, h: hgt } = fit(canvas, host);
      const narrow = w < 520;
      const hub = { x: w * (narrow ? 0.2 : 0.2), y: hgt * 0.47, r: Math.min(hgt * 0.27, narrow ? 44 : 66) };
      const list = [...st.agents.values()].sort((a, b) => a.born - b.born).slice(-6);
      // agents sit in one column, or two when there are many, each with room for its two label lines
      const cols = list.length > 3 ? 2 : 1, rows = Math.ceil(list.length / cols) || 1, rowH = hgt / rows;
      const r = Math.max(11, Math.min(narrow ? 24 : 36, rowH / 2 - 19));
      list.forEach((a, i) => {
        const col = i % cols, row = Math.floor(i / cols);
        a.tx = w * (cols === 2 ? (narrow ? 0.56 : 0.54) + col * (narrow ? 0.3 : 0.27) : (narrow ? 0.72 : 0.64)) + (row % 2 ? 14 : -14) * (cols === 1 ? 1 : 0);
        a.ty = rowH * (row + 0.5) - 13;
        a.r = r;
        if (a.x == null) { a.x = hub.x; a.y = hub.y; }   // a new agent glob grows out of the dispatcher
      });
      return { w, hgt, hub, list };
    }

    function strand(a, b, t, c, strength, flow) {
      const dx = b.x - a.x, dy = b.y - a.y, d = Math.hypot(dx, dy) || 1;
      const ux = dx / d, uy = dy / d;
      const sx = a.x + ux * a.r * 0.9, sy = a.y + uy * a.r * 0.9, ex = b.x - ux * b.r * 0.9, ey = b.y - uy * b.r * 0.9;
      const bend = Math.sin(t * 0.9 + a.r + b.y * 0.02) * d * 0.06;
      const cx = (sx + ex) / 2 - uy * (d * 0.12 + bend), cy = (sy + ey) / 2 + ux * (d * 0.12 + bend);
      ctx.save(); ctx.globalCompositeOperation = 'lighter'; ctx.lineCap = 'round';
      for (const [wid, alpha] of [[5, 0.08], [2.2, 0.22], [0.9, 0.7]]) {
        ctx.strokeStyle = css(wid < 1 ? mix(c, 0.7) : c, alpha * strength); ctx.lineWidth = wid;
        ctx.beginPath(); ctx.moveTo(sx, sy); ctx.quadraticCurveTo(cx, cy, ex, ey); ctx.stroke();
      }
      if (flow) {  // beads travel the way the work is going: out to the agent, or back to the dispatcher
        for (let i = 0; i < 4; i++) {
          let p = ((t * 0.55 * Math.abs(flow) + i / 4) % 1 + 1) % 1;
          if (flow < 0) p = 1 - p;
          const q = 1 - p;
          const bx = q * q * sx + 2 * q * p * cx + p * p * ex, by = q * q * sy + 2 * q * p * cy + p * p * ey;
          const g = ctx.createRadialGradient(bx, by, 0, bx, by, 6);
          g.addColorStop(0, css(mix(c, 0.9), 0.95 * strength)); g.addColorStop(1, css(c, 0));
          ctx.fillStyle = g; ctx.beginPath(); ctx.arc(bx, by, 6, 0, 6.2832); ctx.fill();
        }
      }
      ctx.restore();
    }

    function label(text, x, y, size, alpha, maxW) {
      ctx.font = `${size}px system-ui, "Segoe UI", sans-serif`;
      let s = text;
      while (s.length > 4 && ctx.measureText(s).width > maxW) s = s.slice(0, -2);
      if (s !== text) s = s.slice(0, -1) + '…';
      ctx.fillStyle = `rgba(236,228,216,${alpha})`; ctx.textAlign = 'center';
      ctx.fillText(s, x, y);
    }

    function frame() {
      if (!st.alive || !host.isConnected) { st.alive = false; return; }
      const t = now(), { w, hgt, hub, list } = place(), dpr = Math.min(2, window.devicePixelRatio || 1);
      const base = rgb(theme);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, hgt);
      const waiting = list.some((a) => a.task.state === 'needs_approval');
      const thinking = list.some((a) => a.task.state === 'planning');
      const heardAge = t - st.heard;
      // A conversation: the dispatcher's own clock runs faster and it swells a little as the sound gets louder,
      // so its movement follows the voice without the jumps a changing energy would give.
      const v = st.voice, dt = Math.max(0, Math.min(0.1, t - (st.last || t)));
      st.last = t;
      const loud = v ? (v.speaking ? 0.3 + 0.3 * Math.abs(Math.sin(t * 6.1) * Math.sin(t * 2.3)) : Math.max(0, Math.min(1, v.level || 0))) : 0;
      st.level += (loud - st.level) * 0.22;
      st.clock = (st.clock == null ? t : st.clock) + dt * (1 + 2.6 * st.level);
      st.hub = hub;

      if (heardAge < 1.4) {  // the user's words arriving
        const p = heardAge / 1.4;
        strand({ x: -10, y: hub.y + 30, r: 0 }, hub, t, mix(base, 0.3), 1 - p * 0.6, 2.2);
      }
      st.hit = [];
      for (const a of list) {
        a.x += (a.tx - a.x) * 0.08; a.y += (a.ty - a.y) * 0.08;
        const look = stateLook(LOOK[a.task.state] || 'idle');
        const burst = st.bursts.get(a.task.id);
        const burstAmt = burst ? Math.max(0, 1 - (t - burst) / 1.2) : 0;
        const active = ['planning', 'queued', 'running'].includes(a.task.state);
        const fade = a.gone ? Math.max(0, 1 - (t - a.gone) / 1.5) : 1;
        strand(hub, a, t, a.task.state === 'needs_approval' ? mix(base, 0.45) : look.rgb,
          (active ? 0.9 : a.task.state === 'needs_approval' ? 0.8 : 0.3) * fade, active ? 1 : a.task.state === 'needs_approval' ? -0.8 : 0);
        const spike = Math.max(look.spike * (0.6 + 0.4 * Math.sin(t * 4)), burstAmt);
        drawOrb(ctx, a.x, a.y, a.r * (1 + burstAmt * 0.25), t, { rgb: look.rgb, seed: seedOf(a.task.id), energy: look.energy, spike, dim: look.dim * fade, density: 2.2 });
        const who = (EXEC[a.task.executor] || 'Agent') + (a.task.project ? ' · ' + a.task.project : '');
        label(who, a.x, a.y + a.r + 15, 11.5, 0.92 * fade, w * 0.3);
        label(a.task.status || a.task.state, a.x, a.y + a.r + 29, 10.5, 0.6 * fade, w * 0.3);
        st.hit.push({ id: a.task.id, x: a.x, y: a.y, r: a.r + 10 });
      }
      drawOrb(ctx, hub.x, hub.y, hub.r * (1 + 0.1 * st.level), st.clock, { rgb: waiting ? mix(base, 0.2) : base, seed: 3,
        energy: v && v.energy != null ? v.energy : thinking || heardAge < 2 ? 0.95 : list.some((a) => a.task.state === 'running') ? 0.6 : 0.3,
        spike: waiting ? 0.55 + 0.35 * Math.sin(t * 4) : 0, density: 2.4 });
      label(st.name || 'Dispatcher', hub.x, hub.y + hub.r + 18, 12.5, 0.95, w * 0.34);
      label(v && v.caption ? v.caption : waiting ? 'needs your decision' : thinking ? 'planning' : list.some((a) => a.task.state === 'running') ? 'agents at work' : 'ready',
        hub.x, hub.y + hub.r + 33, 10.5, 0.6, w * 0.34);
      for (const [id, a] of st.agents) if (a.gone && t - a.gone > 1.5) st.agents.delete(id);
      if (!calm()) requestAnimationFrame(frame); else setTimeout(frame, 400);
    }

    canvas.addEventListener('click', (ev) => {
      const box = canvas.getBoundingClientRect(), x = ev.clientX - box.left, y = ev.clientY - box.top;
      const hit = st.hit.find((p) => Math.hypot(p.x - x, p.y - y) <= p.r);
      if (hit) { if (st.onPick) st.onPick(hit.id); return; }
      if (st.onHub && onHubAt(x, y)) st.onHub();
    });
    const onHubAt = (x, y) => !!st.hub && Math.hypot(st.hub.x - x, st.hub.y - y) <= st.hub.r + 8;
    canvas.addEventListener('mousemove', (ev) => {
      const box = canvas.getBoundingClientRect(), x = ev.clientX - box.left, y = ev.clientY - box.top;
      canvas.style.cursor = st.hit.some((p) => Math.hypot(p.x - x, p.y - y) <= p.r) || (st.onHub && onHubAt(x, y)) ? 'pointer' : 'default';
    });
    requestAnimationFrame(frame);

    const api = {
      // Every task that is in flight, plus those that finished in the last two minutes, gets a glob.
      update(tasks) {
        st.tasks = tasks || [];
        const t = now(), wall = Date.now() / 1000, keep = new Set();
        for (const task of st.tasks) {
          const active = ['planning', 'needs_approval', 'queued', 'running'].includes(task.state);
          if (!active && wall - (task.updated || 0) > 120) continue;
          keep.add(task.id);
          const a = st.agents.get(task.id);
          if (a) { a.task = task; a.gone = null; } else st.agents.set(task.id, { task, born: task.created || task.updated || wall, x: null, y: null, gone: null });
        }
        for (const [id, a] of st.agents) if (!keep.has(id) && !a.gone) a.gone = t;
      },
      say(kind, id) {
        if (kind === 'heard') st.heard = now();
        else if (id) st.bursts.set(id, now());
      },
      set onPick(fn) { st.onPick = fn; },
      get onPick() { return st.onPick; },
      // A spoken conversation: a caption under the dispatcher, how lively it is, and the sound level (0..1) it follows.
      // speaking: it moves as if it were talking. null puts it back to showing the tasks.
      voice(v) { st.voice = v && typeof v === 'object' ? v : null; },
      // What the dispatcher glob is called: the name its persona was given. Empty puts "Dispatcher" back.
      name(text) { st.name = typeof text === 'string' ? text.trim() : ''; },
      set onHub(fn) { st.onHub = typeof fn === 'function' ? fn : null; },  // the dispatcher glob was tapped
      get onHub() { return st.onHub; },
      destroy() { st.alive = false; },
    };
    return api;
  }

  window.CBMGlob = { color: () => theme, setColor, onColor: (fn) => { listeners.add(fn); return () => listeners.delete(fn); }, picker, rgb, mix, css,
                     seedOf, drawOrb, layer, stage, avatar };
})();

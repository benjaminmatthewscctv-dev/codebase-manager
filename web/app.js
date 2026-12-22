'use strict';
/* Codebase Manager front end. No dependencies. All text reaches the page through
   textContent (never innerHTML): symbol names and agent notes are untrusted. */

const SVGNS = 'http://www.w3.org/2000/svg';
const $ = (sel, root = document) => root.querySelector(sel);

function build(el, attrs, kids) {
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k === 'class') el.setAttribute('class', v);
    else if (k === 'text') el.textContent = v;
    else el.setAttribute(k, v === true ? '' : v);
  }
  for (const kid of kids.flat(Infinity)) {
    if (kid == null || kid === false) continue;
    el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  }
  return el;
}
const h = (tag, attrs, ...kids) => build(document.createElement(tag), attrs, kids);
const sv = (tag, attrs, ...kids) => build(document.createElementNS(SVGNS, tag), attrs, kids);

const S = {
  ws: null, P: null, route: { m: '', x: {}, w: '', p: '', f: '', s: '', file: '', fn: '' }, view: 'map', color: 'theme',
  sel: null, drawer: false, model: '', pos: {}, listFilter: 'all', listText: '', sig: '',
};
const STATE_LABEL = { fresh: 'notes current', stale: 'notes out of date', unmapped: 'no notes yet', partial: 'partly mapped' };
const CAT_COLORS = ['#3b7dd8', '#c2553f', '#2a9d8f', '#8a63d2', '#c98a00', '#d1498b', '#4f9d3a', '#5f6caf', '#b5651d',
  '#2f8fa8', '#a8456b', '#6b8e23', '#7a6f9b', '#c0703c', '#4a7c89', '#8c8c8c'];
const CATS = ['firmware', 'hardware-driver', 'protocol-comms', 'server-api', 'data-pipeline', 'ui', 'mobile-app', 'ml-vision',
  'storage', 'build-deploy', 'tooling-scripts', 'tests', 'config', 'docs-examples', 'vendor-third-party', 'other'];
const catColor = (c) => CAT_COLORS[Math.max(0, CATS.indexOf(c))];
const cssVar = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();

async function api(path, body) {
  const r = await fetch(path, body ? {
    method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CBM': '1' }, body: JSON.stringify(body),
  } : undefined);
  // Not every refusal is the manager's own JSON: over the website the front door answers "Not found" as plain text
  // for an address it does not pass on. That is said in words, not as a failure to read the reply.
  let j = null;
  try { j = await r.json(); } catch (e) { j = null; }
  if (!r.ok) throw new Error((j && j.error) || (r.status === 404 ? 'That is not available over this route' : r.statusText || `The PC answered ${r.status}`));
  if (j === null) throw new Error('The PC sent something this page cannot read');
  return j;
}

let toastTimer;
function toast(msg) {
  const t = $('#toast');
  t.textContent = msg; t.hidden = false;
  clearTimeout(toastTimer); toastTimer = setTimeout(() => { t.hidden = true; }, 3500);
}
function ago(ts) {
  if (!ts) return 'never';
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 90) return 'just now';
  if (s < 5400) return Math.round(s / 60) + ' min ago';
  if (s < 129600) return Math.round(s / 3600) + ' h ago';
  return Math.round(s / 86400) + ' days ago';
}
const num = (n) => (n || 0).toLocaleString();
const base = (p) => p.split('/').pop();

/* ---------------------------------------------------------------- routing */
function readHash() {
  const q = new URLSearchParams(location.hash.slice(1)), x = {};
  for (const [k, v] of q) if (k.startsWith('x.')) x[k.slice(2)] = v;
  return { m: q.get('m') || '', x, w: q.get('w') || '', p: q.get('p') || '', f: q.get('f') || '', s: q.get('s') || '', file: q.get('file') || '', fn: q.get('fn') || '' };
}
function hashFor(r) {
  const q = new URLSearchParams();
  for (const k of ['m', 'w', 'p', 'f', 's', 'file', 'fn']) if (r[k]) q.set(k, r[k]);
  for (const [k, v] of Object.entries(r.x || {})) if (v != null && v !== '') q.set('x.' + k, String(v));
  return '#' + q.toString();
}
function go(r) {
  const target = hashFor(r);
  if (location.hash === target || (!location.hash && target === '#')) onRoute(); else location.hash = target;
}
const fnKey = (fi, si) => { const f = S.P.files[fi]; const s = f.sy[si]; return `${f.p}|${s.n}|${s.l}`; };
function resolveFn(key) {
  const [path, name, line] = key.split('|');
  const fi = S.P.fileIdx.get(path);
  if (fi == null) return null;
  let best = null;
  S.P.files[fi].sy.forEach((s, si) => {
    if (s.n !== name) return;
    const d = Math.abs(s.l - Number(line));
    if (!best || d < best.d) best = { fi, si, d };
  });
  return best;
}

async function loadProject(name) {
  const P = await api('/api/project?name=' + encodeURIComponent(name));
  P.secOf = [];
  P.sections.forEach((sec, i) => sec.files.forEach((fi) => { P.secOf[fi] = i; }));
  P.secIdx = new Map(P.sections.map((s, i) => [s.id, i]));
  P.fileIdx = new Map(P.files.map((f, i) => [f.p, i]));
  P.callsFrom = new Map(); P.callsTo = new Map();
  const push = (m, k, v) => { if (!m.has(k)) m.set(k, []); m.get(k).push(v); };
  for (const [a, b, c, d] of P.edges.calls) { push(P.callsFrom, a + ':' + b, [c, d]); push(P.callsTo, c + ':' + d, [a, b]); }
  S.P = P;
}

async function onRoute() {
  S.route = readHash();
  S.popNext = true;
  S.sel = null;
  try {
    if (S.route.p) { if (!S.P || S.P.name !== S.route.p) await loadProject(S.route.p); } else S.P = null;
  } catch (e) { S.P = null; toast(e.message); }
  render();
}

/* ---------------------------------------------------------------- model helpers */
const secDir = (id) => { const d = id.replace(/ \[tests\]$/, ''); return d === '.' ? '' : d; };
const inFocus = (d, focus) => !focus || d === focus || d.startsWith(focus + '/');

function nodesAt(focus) {
  const P = S.P, groups = new Map();
  P.sections.forEach((sec, i) => {
    const d = secDir(sec.id);
    if (!inFocus(d, focus)) return;
    let key;
    if (d === focus) key = 'sec:' + i;
    else key = 'grp:' + (focus ? focus + '/' : '') + (focus ? d.slice(focus.length + 1) : d).split('/')[0];
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(i);
  });
  const nodes = [];
  for (const [key, secs] of groups) {
    if (secs.length === 1) {
      const sec = P.sections[secs[0]];
      const d = secDir(sec.id);
      let label = focus ? sec.id.slice(focus.length + (d === focus ? 0 : 1)) : sec.id;
      if (d === focus) label = (base(focus) || P.name) + (sec.id.endsWith('[tests]') ? ' [tests]' : ' (files here)');
      nodes.push({ id: 's' + secs[0], type: 'section', sec: secs[0], secs, label, files: sec.files.length, fns: sec.fns });
    } else {
      const path = key.slice(4);
      nodes.push({
        id: key, type: 'group', path, secs, label: base(path) + '/',
        files: secs.reduce((n, i) => n + P.sections[i].files.length, 0), fns: secs.reduce((n, i) => n + P.sections[i].fns, 0),
      });
    }
  }
  for (const n of nodes) { n.state = groupState(n.secs); n.cat = groupCat(n.secs); }
  nodes.sort((a, b) => b.fns - a.fns);
  return nodes;
}
function groupState(secs) {
  const st = secs.map((i) => S.P.sections[i].state);
  if (st.includes('stale')) return 'stale';
  if (st.every((x) => x === 'fresh')) return 'fresh';
  return st.includes('fresh') ? 'partial' : 'unmapped';
}
function groupCat(secs) {
  const count = {};
  for (const i of secs) { const c = S.P.sections[i].card; if (c) count[c.category] = (count[c.category] || 0) + 1; }
  return Object.keys(count).sort((a, b) => count[b] - count[a])[0] || null;
}
function nodeColor(n) {
  if (S.color === 'category') return n.cat ? catColor(n.cat) : cssVar('--unmapped');
  if (S.color === 'state' || !window.CBMGlob) return cssVar('--' + n.state);
  return window.CBMGlob.color();
}
// Projects that have a dispatcher task waiting for the user's decision: their globs throw spikes.
function pendingProjects() {
  const out = new Set();
  for (const t of (S.ws && S.ws.dispatch && S.ws.dispatch.tasks) || []) if (t.state === 'needs_approval' && t.project) out.add(t.project);
  return out;
}
function linksAmong(nodes) {
  const owner = new Map();
  for (const n of nodes) for (const i of n.secs) owner.set(i, n.id);
  const agg = new Map();
  for (const [a, b, im, ca, ht] of S.P.links) {
    const na = owner.get(a), nb = owner.get(b);
    if (!na || !nb || na === nb) continue;
    const k = na + '\u0000' + nb;
    const e = agg.get(k) || { a: na, b: nb, im: 0, ca: 0, ht: 0 };
    e.im += im; e.ca += ca; e.ht += ht; agg.set(k, e);
  }
  return [...agg.values()].map((e) => ({ ...e, w: e.im + e.ca + e.ht, title: edgeTitle(e) }));
}
const edgeTitle = (e) => [e.im && `${e.im} imports`, e.ca && `${e.ca} calls`, e.ht && `${e.ht} HTTP routes`].filter(Boolean).join(', ');
function needing(secs, staleOnly) {
  return secs.map((i) => S.P.sections[i]).filter((s) => s.state === 'stale' || (!staleOnly && s.state === 'unmapped')).map((s) => s.id);
}

/* ---------------------------------------------------------------- graph */
function layout(nodes, edges, w, h, key) {
  const saved = S.pos[key] || (S.pos[key] = {});
  const fresh = nodes.filter((n) => !saved[n.id]);
  nodes.forEach((n, i) => {
    if (saved[n.id]) { n.x = saved[n.id].x; n.y = saved[n.id].y; return; }
    if (nodes.length === 1) { n.x = w / 2; n.y = h / 2; return; }
    const a = (2 * Math.PI * i) / nodes.length;
    n.x = w / 2 + Math.cos(a) * w * 0.3; n.y = h / 2 + Math.sin(a) * h * 0.3;
  });
  if (fresh.length && nodes.length > 1) {
    const k = Math.sqrt((w * h) / nodes.length) * 0.8;
    const byId = new Map(nodes.map((n) => [n.id, n]));
    const maxW = Math.max(1, ...edges.map((e) => e.w));
    for (let it = 0; it < 260; it++) {
      const temp = k * 0.6 * (1 - it / 260) + 0.5;
      for (const n of nodes) { n.dx = 0; n.dy = 0; }
      for (let i = 0; i < nodes.length; i++) for (let j = i + 1; j < nodes.length; j++) {
        const a = nodes[i], b = nodes[j];
        let dx = a.x - b.x, dy = a.y - b.y;
        let d = Math.hypot(dx, dy) || 0.01;
        const f = (k * k) / d;
        dx = (dx / d) * f; dy = (dy / d) * f;
        a.dx += dx; a.dy += dy; b.dx -= dx; b.dy -= dy;
      }
      for (const e of edges) {
        const a = byId.get(e.a), b = byId.get(e.b);
        if (!a || !b) continue;
        const dx = a.x - b.x, dy = a.y - b.y, d = Math.hypot(dx, dy) || 0.01;
        const f = ((d * d) / k) * (0.35 + 0.65 * Math.log1p(e.w) / Math.log1p(maxW));
        a.dx -= (dx / d) * f; a.dy -= (dy / d) * f; b.dx += (dx / d) * f; b.dy += (dy / d) * f;
      }
      for (const n of nodes) {
        n.dx += (w / 2 - n.x) * 0.06 * (k / 60); n.dy += (h / 2 - n.y) * 0.09 * (k / 60);
        const d = Math.hypot(n.dx, n.dy) || 0.01, m = Math.min(d, temp);
        n.x += (n.dx / d) * m; n.y += (n.dy / d) * m;
      }
    }
    // Fit to the canvas with a margin.
    const xs = nodes.map((n) => n.x), ys = nodes.map((n) => n.y);
    const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
    const sx = (w - 150) / Math.max(1, x1 - x0), sy = (h - 110) / Math.max(1, y1 - y0);
    for (const n of nodes) { n.x = 75 + (n.x - x0) * sx; n.y = 45 + (n.y - y0) * sy; }
  }
  for (const n of nodes) saved[n.id] = { x: n.x, y: n.y };
}

function drawGraph(host, nodes, edges, opt) {
  host.replaceChildren();
  const w = Math.max(320, host.clientWidth), ht = Math.max(260, host.clientHeight);
  if (!opt.fixed) layout(nodes, edges, w, ht, opt.key);
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const maxF = Math.max(1, ...nodes.map((n) => n.size || 0));
  for (const n of nodes) n.r = n.fixedR || 7 + 17 * Math.sqrt((n.size || 0) / maxF);
  const maxW = Math.max(1, ...edges.map((e) => e.w));
  const svg = sv('svg', { viewBox: `0 0 ${w} ${ht}` });
  svg.append(sv('defs', {}, sv('marker', { id: 'arr', viewBox: '0 0 10 10', refX: 9, refY: 5, markerWidth: 7, markerHeight: 7, orient: 'auto-start-reverse' },
    sv('path', { d: 'M0,1 L9,5 L0,9 z', fill: 'context-stroke' }))));
  const vp = sv('g', {});
  svg.append(vp);
  const view = S.pos[opt.key + ':view'] || (S.pos[opt.key + ':view'] = { x: 0, y: 0, k: 1 });
  const applyView = () => vp.setAttribute('transform', `translate(${view.x},${view.y}) scale(${view.k})`);
  applyView();

  const edgeEls = edges.filter((e) => byId.has(e.a) && byId.has(e.b)).map((e) => {
    const el = sv('line', { class: 'edge', 'stroke-width': (0.8 + 3.2 * Math.log1p(e.w) / Math.log1p(maxW)).toFixed(2), 'marker-end': 'url(#arr)' },
      sv('title', { text: `${byId.get(e.a).label} → ${byId.get(e.b).label}: ${e.title}` }));
    vp.append(el);
    return { e, el };
  });
  const place = () => {
    for (const { e, el } of edgeEls) {
      const a = byId.get(e.a), b = byId.get(e.b);
      const dx = b.x - a.x, dy = b.y - a.y, d = Math.hypot(dx, dy) || 1;
      el.setAttribute('x1', a.x + (dx / d) * a.r); el.setAttribute('y1', a.y + (dy / d) * a.r);
      el.setAttribute('x2', b.x - (dx / d) * (b.r + 3)); el.setAttribute('y2', b.y - (dy / d) * (b.r + 3));
    }
    for (const n of nodes) n.el.setAttribute('transform', `translate(${n.x},${n.y})`);
  };
  const highlight = (id) => {
    for (const { e, el } of edgeEls) {
      el.classList.toggle('out', id != null && e.a === id);
      el.classList.toggle('in', id != null && e.b === id);
      el.classList.toggle('dim', id != null && e.a !== id && e.b !== id);
    }
    const near = new Set([id]);
    for (const { e } of edgeEls) { if (e.a === id) near.add(e.b); if (e.b === id) near.add(e.a); }
    for (const n of nodes) n.el.classList.toggle('dim', id != null && !near.has(n.id));
  };
  let moved = false, panned = false;
  for (const n of nodes) {
    n.el = sv('g', { class: `node ${n.type || ''}${n.faded ? ' faded' : ''}${opt.selected === n.id ? ' sel' : ''}` },
      sv('title', { text: n.title || n.label }),
      sv('circle', { class: 'body', r: n.r, fill: n.color }),
      sv('text', { y: n.r + 13, text: n.label.length > 26 ? n.label.slice(0, 25) + '…' : n.label }),
      n.sub ? sv('text', { class: 'sub', y: n.r + 25, text: n.sub }) : null);
    n.el.addEventListener('mouseenter', () => highlight(n.id));
    n.el.addEventListener('mouseleave', () => highlight(opt.selected && byId.has(opt.selected) ? opt.selected : null));
    n.el.addEventListener('click', (ev) => { ev.stopPropagation(); if (!moved) opt.onSelect && opt.onSelect(n); });
    n.el.addEventListener('dblclick', (ev) => { ev.stopPropagation(); opt.onOpen && opt.onOpen(n); });
    n.el.addEventListener('pointerdown', (ev) => {
      ev.stopPropagation(); moved = false;
      const sx = ev.clientX, sy = ev.clientY, ox = n.x, oy = n.y;
      const mv = (m) => {
        if (Math.abs(m.clientX - sx) + Math.abs(m.clientY - sy) > 4) moved = true;
        const scale = (svg.viewBox.baseVal.width / svg.clientWidth) / view.k;
        n.x = ox + (m.clientX - sx) * scale; n.y = oy + (m.clientY - sy) * scale;
        if (S.pos[opt.key]) S.pos[opt.key][n.id] = { x: n.x, y: n.y };
        place();
      };
      const up = () => { window.removeEventListener('pointermove', mv); window.removeEventListener('pointerup', up); };
      window.addEventListener('pointermove', mv); window.addEventListener('pointerup', up);
    });
    vp.append(n.el);
  }
  place();
  if (opt.selected && byId.has(opt.selected)) highlight(opt.selected);

  svg.addEventListener('pointerdown', (ev) => {
    const sx = ev.clientX, sy = ev.clientY, ox = view.x, oy = view.y;
    const scale = svg.viewBox.baseVal.width / svg.clientWidth;
    svg.classList.add('panning');
    panned = false;
    const mv = (m) => {
      if (Math.abs(m.clientX - sx) + Math.abs(m.clientY - sy) > 4) panned = true;
      view.x = ox + (m.clientX - sx) * scale; view.y = oy + (m.clientY - sy) * scale; applyView();
    };
    const up = () => { svg.classList.remove('panning'); window.removeEventListener('pointermove', mv); window.removeEventListener('pointerup', up); };
    window.addEventListener('pointermove', mv); window.addEventListener('pointerup', up);
  });
  svg.addEventListener('wheel', (ev) => {
    ev.preventDefault();
    const rect = svg.getBoundingClientRect(), scale = svg.viewBox.baseVal.width / rect.width;
    const px = (ev.clientX - rect.left) * scale, py = (ev.clientY - rect.top) * scale;
    const k = Math.min(4, Math.max(0.3, view.k * (ev.deltaY < 0 ? 1.15 : 0.87)));
    view.x = px - ((px - view.x) / view.k) * k; view.y = py - ((py - view.y) / view.k) * k; view.k = k;
    applyView();
  }, { passive: false });
  svg.addEventListener('click', () => { if (!panned && opt.selected) opt.onSelect && opt.onSelect(null); });
  host.append(svg);
}

/* ---------------------------------------------------------------- top bar, sidebar */
function renderTop() {
  renderTabs();
  const r = S.route, c = $('#crumbs');
  const parts = [];
  const link = (text, route) => h('a', { href: hashFor(route), text });
  const sep = () => h('span', { class: 'sep', text: '›' });
  if (r.p) {
    parts.push(link('Workspace', { w: '1' }), sep());
    const trail = [];
    trail.push([r.p, { p: r.p }]);
    const focus = r.s ? secDir(r.s) : r.f;
    if (focus) {
      let acc = '';
      for (const seg of focus.split('/')) { acc = acc ? acc + '/' + seg : seg; trail.push([seg, { p: r.p, f: acc }]); }
    }
    if (r.s) trail.push([r.s.endsWith('[tests]') ? 'tests' : 'files', { p: r.p, s: r.s }]);
    if (r.fn) trail.push([r.fn.split('|')[1], r]);
    trail.forEach(([text, route], i) => {
      if (i === trail.length - 1) parts.push(h('span', { class: 'cur', text }));
      else parts.push(link(text, route), sep());
    });
  }
  if (!r.p && r.w) parts.push(link('Ball', {}), sep(), h('span', { class: 'cur', text: 'Workspace' }));
  c.replaceChildren(...parts);
  const busy = S.ws ? S.ws.busy : 0;
  $('#agentsBtn').replaceChildren('Agents', busy ? h('span', { class: 'badge', text: busy }) : '');
}

function meter(p) {
  const total = Math.max(1, p.fresh + p.stale + p.unmapped);
  return h('div', { class: 'meter', title: `${p.fresh} current, ${p.stale} out of date, ${p.unmapped} without notes` },
    h('i', { style: `width:${(100 * p.fresh) / total}%;background:var(--fresh)` }),
    h('i', { style: `width:${(100 * p.stale) / total}%;background:var(--stale)` }));
}

function renderSidebar() {
  const box = $('#projects');
  if (!S.ws) { box.replaceChildren(h('div', { class: 'sidehead', text: 'Loading…' })); return; }
  const rows = S.ws.projects.filter((p) => p.files > 0).sort((a, b) => b.fns - a.fns).map((p) =>
    h('div', { class: 'proj' + (S.route.p === p.name ? ' on' : ''), onclick: () => go({ p: p.name }) },
      h('div', { class: 'name', text: p.name }),
      h('div', { class: 'meta', text: `${num(p.files)} files · ${num(p.fns)} functions` + (p.stale ? ` · ${p.stale} stale` : '') }),
      meter(p)));
  const empty = S.ws.projects.filter((p) => !p.files).map((p) => p.name);
  box.replaceChildren(h('div', { class: 'sidehead', text: 'Projects' }), ...rows,
    empty.length ? h('div', { class: 'sidehead', title: empty.join(', '), text: `${empty.length} folders without source` }) : null);
}

/* ---------------------------------------------------------------- main views */
/* ---------------------------------------------------------------- bubbles */
// A pannable, zoomable SVG stage. `st.panned` tells a click from the end of a drag.
function stage(host, key) {
  host.replaceChildren();
  const w = Math.max(320, host.clientWidth), ht = Math.max(260, host.clientHeight);
  const svg = sv('svg', { viewBox: `0 0 ${w} ${ht}` });
  const vp = sv('g', {});
  svg.append(vp);
  const view = S.pos[key + ':view'] || (S.pos[key + ':view'] = { x: 0, y: 0, k: 1 });
  const apply = () => vp.setAttribute('transform', `translate(${view.x},${view.y}) scale(${view.k})`);
  apply();
  const st = { svg, vp, w, ht, view, panned: false };
  // One finger (or the mouse) pans; two fingers pinch to zoom about their midpoint.
  const touches = new Map();
  let pinch = null;
  const spot = (cx, cy) => {
    const rect = svg.getBoundingClientRect(), scale = svg.viewBox.baseVal.width / rect.width;
    return [(cx - rect.left) * scale, (cy - rect.top) * scale];
  };
  svg.addEventListener('pointerdown', (ev) => {
    touches.set(ev.pointerId, { x: ev.clientX, y: ev.clientY });
    const sx = ev.clientX, sy = ev.clientY, ox = view.x, oy = view.y, id = ev.pointerId;
    const scale = svg.viewBox.baseVal.width / svg.clientWidth;
    st.panned = false;
    if (touches.size === 2) {
      const [p, q] = [...touches.values()];
      pinch = { d: Math.hypot(p.x - q.x, p.y - q.y) || 1, k: view.k };
    }
    const mv = (m) => {
      if (m.pointerId !== id) return;
      touches.set(id, { x: m.clientX, y: m.clientY });
      if (pinch && touches.size >= 2) {
        const [p, q] = [...touches.values()];
        const [px, py] = spot((p.x + q.x) / 2, (p.y + q.y) / 2);
        const k = Math.min(5, Math.max(0.3, pinch.k * (Math.hypot(p.x - q.x, p.y - q.y) / pinch.d)));
        view.x = px - ((px - view.x) / view.k) * k; view.y = py - ((py - view.y) / view.k) * k; view.k = k;
        st.panned = true; apply();
        return;
      }
      if (Math.abs(m.clientX - sx) + Math.abs(m.clientY - sy) > 4) { st.panned = true; svg.classList.add('panning'); }
      view.x = ox + (m.clientX - sx) * scale; view.y = oy + (m.clientY - sy) * scale; apply();
    };
    const up = (m) => {
      if (m.pointerId !== id) return;
      touches.delete(id);
      if (touches.size < 2) pinch = null;
      svg.classList.remove('panning');
      window.removeEventListener('pointermove', mv); window.removeEventListener('pointerup', up); window.removeEventListener('pointercancel', up);
    };
    window.addEventListener('pointermove', mv); window.addEventListener('pointerup', up); window.addEventListener('pointercancel', up);
  });
  svg.addEventListener('wheel', (ev) => {
    ev.preventDefault();
    const rect = svg.getBoundingClientRect(), scale = svg.viewBox.baseVal.width / rect.width;
    const px = (ev.clientX - rect.left) * scale, py = (ev.clientY - rect.top) * scale;
    const k = Math.min(5, Math.max(0.3, view.k * (ev.deltaY < 0 ? 1.15 : 0.87)));
    view.x = px - ((px - view.x) / view.k) * k; view.y = py - ((py - view.y) / view.k) * k; view.k = k;
    apply();
  }, { passive: false });
  host.append(svg);
  return st;
}

// Size bubbles by weight and settle them: linked bubbles pull together, none overlap.
function packBubbles(nodes, links, w, h, key, opt) {
  const round = opt.round, PAD = opt.pad == null ? 30 : opt.pad;
  const R = Math.min(w, h) / 2 - 14;
  const area = (opt.fill || 0.3) * (round ? Math.PI * R * R : w * h);
  const total = nodes.reduce((n, b) => n + b.weight, 0) || 1;
  const rmax = Math.min(w, h) * (nodes.length < 3 ? 0.24 : 0.3);
  for (const b of nodes) b.r = Math.max(opt.minR || 14, Math.min(rmax, Math.sqrt(((b.weight / total) * area) / Math.PI)));
  const saved = S.pos[key] || (S.pos[key] = {});
  const settle = nodes.some((b) => !saved[b.id]);
  nodes.forEach((b, i) => {
    if (saved[b.id]) { b.x = saved[b.id].x; b.y = saved[b.id].y; return; }
    const a = i * 2.39996, d = Math.sqrt((i + 0.5) / nodes.length);
    b.x = w / 2 + Math.cos(a) * d * w * 0.36; b.y = h / 2 + Math.sin(a) * d * h * 0.36;
  });
  if (settle && nodes.length > 1) {
    const byId = new Map(nodes.map((b) => [b.id, b]));
    const maxW = Math.max(1, ...links.map((l) => l.w));
    for (let it = 0; it < 340; it++) {
      const alpha = 1 - it / 340;
      for (const b of nodes) { b.x += (w / 2 - b.x) * 0.014 * alpha; b.y += (h / 2 - b.y) * 0.022 * alpha; }
      for (const l of links) {
        const a = byId.get(l.a), b = byId.get(l.b);
        if (!a || !b) continue;
        const dx = b.x - a.x, dy = b.y - a.y, d = Math.hypot(dx, dy) || 0.01;
        const f = ((d - (a.r + b.r + PAD + 16)) / d) * 0.045 * alpha * (0.3 + (0.7 * Math.log1p(l.w)) / Math.log1p(maxW));
        a.x += dx * f; a.y += dy * f; b.x -= dx * f; b.y -= dy * f;
      }
      for (let pass = 0; pass < 3; pass++) {
        for (let i = 0; i < nodes.length; i++) for (let j = i + 1; j < nodes.length; j++) {
          const a = nodes[i], b = nodes[j];
          let dx = b.x - a.x, dy = b.y - a.y, d = Math.hypot(dx, dy);
          if (d < 0.01) { dx = 0.5 - ((i * 7 + j) % 10) / 10; dy = 0.5 - ((i + j * 3) % 10) / 10; d = Math.hypot(dx, dy) || 1; }
          const min = a.r + b.r + PAD;
          if (d >= min) continue;
          const push = (min - d) / 2;
          a.x -= (dx / d) * push; a.y -= (dy / d) * push; b.x += (dx / d) * push; b.y += (dy / d) * push;
        }
        for (const b of nodes) {
          if (round) {
            const dx = b.x - w / 2, dy = b.y - h / 2, d = Math.hypot(dx, dy), lim = Math.max(0, R - b.r - 6);
            if (d > lim) { b.x = w / 2 + (dx / (d || 1)) * lim; b.y = h / 2 + (dy / (d || 1)) * lim; }
          } else {
            b.x = Math.max(b.r + 8, Math.min(w - b.r - 8, b.x)); b.y = Math.max(b.r + 8, Math.min(h - b.r - PAD, b.y));
          }
        }
      }
    }
  }
  for (const b of nodes) saved[b.id] = { x: b.x, y: b.y };
}

// Pick the functions drawn inside each bubble (those with the most calls to other bubbles first)
// and the call connectors between them.
function functionDots(nodes, nodeOf) {
  const P = S.P, cross = [], within = [], degX = new Map(), degI = new Map();
  const inc = (m, k) => m.set(k, (m.get(k) || 0) + 1);
  for (const [a, b, c, d] of P.edges.calls) {
    const na = nodeOf(a), nb = nodeOf(c);
    if (!na || !nb) continue;
    const ka = a + ':' + b, kb = c + ':' + d;
    if (na !== nb) { cross.push([ka, kb]); inc(degX, ka); inc(degX, kb); } else { within.push([ka, kb]); inc(degI, ka); inc(degI, kb); }
  }
  const byNode = new Map(nodes.map((n) => [n.id, []]));
  const seen = new Set();
  const add = (key, x) => {
    if (seen.has(key)) return;
    const list = byNode.get(nodeOf(Number(key.split(':')[0])));
    if (!list) return;
    seen.add(key); list.push({ key, x, i: degI.get(key) || 0 });
  };
  for (const [k, v] of degX) add(k, v);
  for (const k of degI.keys()) add(k, 0);
  const shown = new Map();
  for (const n of nodes) {
    const cap = Math.max(4, Math.min(70, Math.round((n.r * n.r) / 105)));
    const list = byNode.get(n.id).sort((p, q) => q.x - p.x || q.i - p.i);
    const linked = list.filter((c) => c.x > 0).slice(0, cap);
    const filler = n.faded ? [] : list.filter((c) => c.x === 0).slice(0, Math.max(0, cap - linked.length));
    n.dots = linked.concat(filler).map((c, k, arr) => {
      const [fi, si] = c.key.split(':').map(Number);
      const rr = Math.max(0, n.r - 8) * Math.sqrt((k + 0.5) / arr.length), ang = k * 2.39996;
      return { key: c.key, fi, si, ox: Math.cos(ang) * rr, oy: Math.sin(ang) * rr, node: n };
    });
    n.hidden = n.faded ? 0 : Math.max(0, list.length - n.dots.length);
    for (const d of n.dots) shown.set(d.key, d);
  }
  // Connectors between bubbles first, then the calls inside each bubble.
  const between = new Set(), inside = new Set();
  for (const [ka, kb] of cross) if (shown.has(ka) && shown.has(kb)) between.add(ka + '>' + kb);
  for (const [ka, kb] of within) if (ka !== kb && shown.has(ka) && shown.has(kb)) inside.add(ka + '>' + kb);
  const picked = [...between].slice(0, 800);
  const edges = picked.concat([...inside].slice(0, Math.max(0, 1400 - picked.length))).map((k) => k.split('>'));
  return { shown, edges, between: picked.length };
}

/* Bubbles (components) with function dots inside and call connectors between the dots.
   Bubbles are soft: they breathe, wobble when touched, squash when thrown and push each other aside.
   Connectors of a bubble with a running task flow in the direction of the call.
   opt: key, nodeOf(fileIndex) -> bubble id, selected, selFn, active (ids with a running task),
        onSelect(node|null), onOpen(node), onFn(dot, open) */
function drawBubbles(host, nodes, links, opt) {
  const st = stage(host, opt.key);
  const G = window.CBMGlob || null, orb = G ? G.layer(host) : null;
  host.classList.toggle('orb', !!orb);
  packBubbles(nodes, links, st.w, st.ht, opt.key, opt);
  const byId = new Map(nodes.map((n) => [n.id, n]));
  for (const n of nodes) {
    n.rgb = G ? G.rgb(n.color) : null;
    n.seed = G ? G.seedOf(String(n.id)) : 1;
    n.dim = n.faded ? 0.42 : n.state === 'unmapped' ? 0.55 : 1;
    n.hot = G ? G.css(G.mix(n.rgb, 0.55), 1) : n.color;
  }
  const { shown, edges, between } = opt.nodeOf ? functionDots(nodes, opt.nodeOf) : { shown: new Map(), edges: [], between: 0 };
  for (const n of nodes) { if (!n.dots) n.dots = []; n.hollow = n.dots.length > 0; }
  const calm = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const gLinks = sv('g', {}), gBubbles = sv('g', {}), gEdges = sv('g', {}), gDots = sv('g', {});
  const tip = sv('text', { class: 'tip', 'text-anchor': 'middle' });
  if (opt.round) st.vp.append(sv('circle', { class: 'shell', cx: st.w / 2, cy: st.ht / 2, r: Math.min(st.w, st.ht) / 2 - 8 }));
  st.vp.append(gLinks, gBubbles, gEdges, gDots, tip);

  const maxW = Math.max(1, ...links.map((l) => l.w));
  const linkEls = links.filter((l) => byId.has(l.a) && byId.has(l.b)).map((l) => {
    const el = sv('line', { class: 'blink', 'stroke-width': (1.5 + (7 * Math.log1p(l.w)) / Math.log1p(maxW)).toFixed(1) },
      sv('title', { text: `${byId.get(l.a).label} → ${byId.get(l.b).label}: ${l.title}` }));
    gLinks.append(el);
    return { l, el };
  });
  const edgeEls = edges.map(([ka, kb]) => {
    const el = sv('path', { class: 'fedge' });
    gEdges.append(el);
    return { a: shown.get(ka), b: shown.get(kb), el };
  });

  let sel = opt.selected || null, selFn = opt.selFn || null, last = { id: null, t: 0 }, hover = null;
  let active = new Set(opt.active || []), alert = new Set();
  const tapped = (id, single, twice) => {
    const now = performance.now();
    if (last.id === id && now - last.t < 380) { last = { id: null, t: 0 }; twice(); } else { last = { id, t: now }; single(); }
  };
  const placeLines = () => {
    for (const { l, el } of linkEls) {
      const a = byId.get(l.a), b = byId.get(l.b);
      el.setAttribute('x1', a.x); el.setAttribute('y1', a.y); el.setAttribute('x2', b.x); el.setAttribute('y2', b.y);
    }
    for (const e of edgeEls) {
      const ax = e.a.node.x + e.a.ox * e.a.node.s, ay = e.a.node.y + e.a.oy * e.a.node.s;
      const bx = e.b.node.x + e.b.ox * e.b.node.s, by = e.b.node.y + e.b.oy * e.b.node.s;
      e.p = [ax, ay, (ax + bx) / 2 - (by - ay) * 0.14, (ay + by) / 2 + (bx - ax) * 0.14, bx, by];
      e.el.setAttribute('d', `M${ax.toFixed(1)},${ay.toFixed(1)} Q${e.p[2].toFixed(1)},${e.p[3].toFixed(1)} ${bx.toFixed(1)},${by.toFixed(1)}`);
    }
  };
  const placeDots = (n) => {
    for (const d of n.dots) { d.el.setAttribute('cx', n.x + d.ox * n.s); d.el.setAttribute('cy', n.y + d.oy * n.s); }
  };
  // focus: {fn: dot key} or {node: bubble id} or null
  const paint = (focus) => {
    focus = focus || hover || (selFn && shown.has(selFn) ? { fn: selFn } : sel ? { node: sel } : null);
    const near = new Set();
    for (const e of edgeEls) {
      const out = focus && (focus.fn ? e.a.key === focus.fn : e.a.node.id === focus.node);
      const inn = focus && (focus.fn ? e.b.key === focus.fn : e.b.node.id === focus.node);
      const flow = active.has(e.a.node.id) || active.has(e.b.node.id);
      e.el.setAttribute('class', 'fedge' + (out ? ' out' : inn ? ' in' : focus ? ' dim' : '') + (flow ? ' flow' : ''));
      e.off = !!focus && !out && !inn; e.flow = flow; e.lit = out || inn;
      if (out || inn) { near.add(e.a.key); near.add(e.b.key); }
    }
    for (const d of shown.values()) {
      const on = !focus || near.has(d.key) || d.key === focus.fn || d.node.id === focus.node;
      d.el.setAttribute('class', 'fdot' + (on ? '' : ' dim') + (d.key === selFn ? ' sel' : ''));
      d.off = !on;
    }
    for (const { l, el } of linkEls) {
      el.setAttribute('class', 'blink' + (focus && focus.node && (l.a === focus.node || l.b === focus.node) ? ' hot' : '')
        + (active.has(l.a) || active.has(l.b) ? ' flow' : ''));
    }
    for (const n of nodes) { n.el.classList.toggle('sel', n.id === sel); n.el.classList.toggle('live', active.has(n.id)); }
  };
  const showTip = (d) => {
    if (!d) { tip.textContent = ''; return; }
    tip.textContent = symLabel(d.fi, d.si) + '  ·  ' + base(S.P.files[d.fi].p);
    tip.setAttribute('x', d.node.x + d.ox); tip.setAttribute('y', d.node.y + d.oy - 9);
  };

  nodes.forEach((n, i) => {
    const inside = !n.dots.length && n.r >= 36;
    const cut = (t, m) => (t.length > m ? t.slice(0, m - 1) + '…' : t);
    const room = inside ? Math.max(6, Math.floor((n.r * 2 - 10) / 6.4)) : 28;
    Object.assign(n, { hx: n.x, hy: n.y, vx: 0, vy: 0, s: calm || !opt.pop ? 1 : 0.2, sv: 0, goal: 1, phase: i * 1.7, held: false });
    n.skin = sv('g', { class: 'squish' },
      sv('circle', { class: 'skin', r: n.r, fill: n.color, stroke: n.color }),
      n.frac != null ? sv('circle', { class: 'cover', r: n.r + 4, stroke: cssVar('--fresh'), 'stroke-dasharray': `${(2 * Math.PI * (n.r + 4) * n.frac).toFixed(1)} 9999`, transform: 'rotate(-90)' }) : null);
    n.el = sv('g', { class: `bubble ${n.type || ''}${n.faded ? ' faded' : ''}` },
      sv('title', { text: n.title || n.label }), n.skin,
      sv('text', { class: 'name', y: inside ? -1 : n.r + 14, text: cut(n.label, room) }),
      n.sub ? sv('text', { class: 'sub', y: inside ? 14 : n.r + 26, text: inside ? cut(n.sub, room + 4) : n.sub }) : null,
      n.hidden ? sv('text', { class: 'sub more', y: -n.r - 5, text: `+${n.hidden} more functions` }) : null);
    let moved = false;
    n.el.addEventListener('mouseenter', () => { n.goal = 1.06; hover = { node: n.id }; paint(null); });
    n.el.addEventListener('mouseleave', () => { if (!n.held) n.goal = 1; hover = null; paint(null); });
    n.el.addEventListener('click', (ev) => {
      ev.stopPropagation();
      if (moved) return;
      n.sv += 0.05;
      tapped('b' + n.id, () => { sel = n.id; selFn = null; paint(null); opt.onSelect && opt.onSelect(n); }, () => opt.onOpen && opt.onOpen(n));
    });
    n.el.addEventListener('pointerdown', (ev) => {
      ev.stopPropagation(); moved = false;
      n.held = true; n.goal = 0.94;
      const sx = ev.clientX, sy = ev.clientY, ox = n.x, oy = n.y;
      let px = n.x, py = n.y;
      const mv = (m) => {
        if (Math.abs(m.clientX - sx) + Math.abs(m.clientY - sy) > 4) moved = true;
        const scale = (st.svg.viewBox.baseVal.width / st.svg.clientWidth) / st.view.k;
        px = n.x; py = n.y;
        n.x = ox + (m.clientX - sx) * scale; n.y = oy + (m.clientY - sy) * scale;
        n.vx = n.x - px; n.vy = n.y - py;
      };
      const up = () => {
        window.removeEventListener('pointermove', mv); window.removeEventListener('pointerup', up);
        n.held = false; n.goal = 1; n.sv += 0.04; n.hx = n.x; n.hy = n.y;
        S.pos[opt.key][n.id] = { x: n.x, y: n.y };
      };
      window.addEventListener('pointermove', mv); window.addEventListener('pointerup', up);
    });
    gBubbles.append(n.el);
    for (const d of n.dots) {
      d.el = sv('circle', { class: 'fdot', r: orb ? 3 : 3.6, fill: n.hot, stroke: orb ? n.color : null }, sv('title', { text: `${symLabel(d.fi, d.si)}\n${S.P.files[d.fi].p}:${S.P.files[d.fi].sy[d.si].l}` }));
      d.el.addEventListener('mouseenter', () => { hover = { fn: d.key }; paint(null); showTip(d); });
      d.el.addEventListener('mouseleave', () => { hover = null; paint(null); showTip(null); });
      d.el.addEventListener('pointerdown', (ev) => ev.stopPropagation());
      d.el.addEventListener('click', (ev) => {
        ev.stopPropagation();
        tapped('d' + d.key, () => { selFn = d.key; sel = null; paint(null); opt.onFn && opt.onFn(d, false); }, () => opt.onFn && opt.onFn(d, true));
      });
      gDots.append(d.el);
    }
  });

  // Soft-body step: spring home, push overlapping neighbours aside, squash along the direction of travel.
  const step = (t) => {
    let linesDirty = false;
    for (const n of nodes) {
      if (calm) { n.s = n.goal; n.sv = 0; } else { n.sv += (n.goal - n.s) * 0.16; n.sv *= 0.74; n.s += n.sv; }
      if (!n.held) { n.vx += (n.hx - n.x) * 0.07; n.vy += (n.hy - n.y) * 0.07; }
    }
    for (let i = 0; i < nodes.length; i++) for (let j = i + 1; j < nodes.length; j++) {
      const a = nodes[i], b = nodes[j];
      const dx = b.x - a.x, dy = b.y - a.y, d = Math.hypot(dx, dy) || 0.01;
      const overlap = a.r * a.s + b.r * b.s + 5 - d;
      if (overlap <= 0) continue;
      const f = overlap * 0.11, ux = dx / d, uy = dy / d;
      if (!a.held) { a.vx -= ux * f * (b.held ? 2 : 1); a.vy -= uy * f * (b.held ? 2 : 1); }
      if (!b.held) { b.vx += ux * f * (a.held ? 2 : 1); b.vy += uy * f * (a.held ? 2 : 1); }
      a.sv -= Math.min(0.012, overlap * 0.0006); b.sv -= Math.min(0.012, overlap * 0.0006);
    }
    for (const n of nodes) {
      if (!n.held) {
        n.vx *= 0.76; n.vy *= 0.76;
        if (Math.abs(n.vx) + Math.abs(n.vy) < 0.02 && Math.abs(n.hx - n.x) + Math.abs(n.hy - n.y) < 0.05) { n.vx = 0; n.vy = 0; n.x = n.hx; n.y = n.hy; }
        n.x += n.vx; n.y += n.vy;
      }
      const speed = Math.hypot(n.vx, n.vy);
      const busy = n.held || speed > 0 || Math.abs(n.goal - n.s) > 0.002 || Math.abs(n.sv) > 0.002;
      const stretch = calm ? 0 : Math.min(0.2, speed * 0.018);
      const k = n.s * (calm ? 1 : 1 + 0.012 * Math.sin(t * 0.0016 + n.phase));
      const ang = (Math.atan2(n.vy, n.vx) * 180) / Math.PI;
      n.skin.setAttribute('transform', stretch > 0.004
        ? `rotate(${ang.toFixed(1)}) scale(${(k * (1 + stretch)).toFixed(4)},${(k * (1 - stretch)).toFixed(4)}) rotate(${(-ang).toFixed(1)})`
        : `scale(${k.toFixed(4)})`);
      if (busy || n.fresh !== false) {
        n.el.setAttribute('transform', `translate(${n.x.toFixed(2)},${n.y.toFixed(2)})`);
        placeDots(n);
        linesDirty = true; n.fresh = false;
      }
      // how the glob behaves: calm pulse, harder while a task runs, spikes while it waits for the user
      n.energy = active.has(n.id) ? 0.9 : (hover && hover.node === n.id) || n.id === sel ? 0.6 : 0.26;
      n.spike = alert.has(n.id) ? 0.55 + 0.35 * Math.sin(t * 0.004) : 0;
    }
    if (linesDirty) placeLines();
    if (orb) {
      const sec = calm ? 1.3 : t / 1000;
      orb.draw(st.view, { w: st.w, h: st.ht }, nodes, sec, (ctx) => {
        // globs inside the globs: one for each function, and one riding each connection
        for (const e of edgeEls) {
          if (!e.p) continue;
          const u = e.flow ? ((sec * 0.55 + (e.p[0] * 0.013) % 1) % 1) : 0.5, v = 1 - u, k = e.flow || e.lit ? 4.5 : 2.6;
          const x = v * v * e.p[0] + 2 * v * u * e.p[2] + u * u * e.p[4], y = v * v * e.p[1] + 2 * v * u * e.p[3] + u * u * e.p[5];
          ctx.globalAlpha = e.off ? 0.06 : e.flow || e.lit ? 1 : 0.5;
          ctx.drawImage(orb.sprite(e.a.node.rgb), x - k, y - k, k * 2, k * 2);
        }
        for (const n of nodes) {
          const sp = orb.sprite(n.rgb);
          for (const d of n.dots) {
            const k = d.key === selFn ? 11 : 7.5;
            ctx.globalAlpha = d.off ? 0.16 : 1;
            ctx.drawImage(sp, n.x + d.ox * n.s - k, n.y + d.oy * n.s - k, k * 2, k * 2);
          }
        }
      });
    }
  };
  const frame = (t) => {
    if (!st.svg.isConnected) return;  // the view was replaced
    if (!document.hidden) step(t);
    requestAnimationFrame(frame);
  };
  step(0); paint(null);
  requestAnimationFrame(frame);

  st.svg.addEventListener('click', () => {
    if (st.panned || (!sel && !selFn)) return;
    sel = null; selFn = null; paint(null); opt.onSelect && opt.onSelect(null);
  });
  return {
    functions: shown.size, connectors: edges.length, between,
    setActive(ids) {
      const next = new Set(ids);
      if (next.size === active.size && [...next].every((x) => active.has(x))) return;
      active = next; paint(null);
    },
    setAlert(ids) { alert = new Set(ids); },
  };
}

/* Which projects and sections have a task running on this PC right now: notes agents, dispatcher
   tasks, and files that changed in the last couple of minutes. */
function activity() {
  const out = { projects: new Set(), secs: new Map() };
  const ws = S.ws;
  if (!ws) return out;
  const add = (p, sec) => {
    if (!p) return;
    out.projects.add(p);
    if (!out.secs.has(p)) out.secs.set(p, new Set());
    out.secs.get(p).add(sec == null ? '*' : sec);
  };
  for (const j of ws.jobs || []) if (j.state === 'running' || j.state === 'queued') add(j.project, j.section);
  for (const a of ws.active || []) add(a.project, a.section);
  for (const a of (ws.dispatch && ws.dispatch.active) || []) add(a.project, a.section);
  for (const c of ws.changes || []) {
    if ((ws.now || Date.now() / 1000) - c.t > 150) continue;
    if (S.P && S.P.name === c.project) {
      let any = false;
      for (const f of [...c.modified, ...c.added]) {
        const fi = S.P.fileIdx.get(f);
        if (fi != null) { add(c.project, S.P.sections[S.P.secOf[fi]].id); any = true; }
      }
      if (!any) add(c.project);
    } else add(c.project);
  }
  return out;
}
const liveSections = (act) => (S.P && act.secs.get(S.P.name)) || new Set();
// Re-evaluated after every poll so lines start and stop flowing without redrawing the map.
function watchLive(ctl, compute, alerts) {
  S.live = { ctl, compute, alerts };
  ctl.setActive(compute());
  if (alerts) ctl.setAlert(alerts());
}

/* ---------------------------------------------------------------- workspace: the ball, then its projects */
function wsSig() {
  return S.ws ? S.ws.projects.map((p) => [p.name, p.files, p.fns, p.fresh, p.stale].join(':')).join('|') + '|' + (S.route.w || '') : '';
}

function renderWorkspace() {
  const main = $('#main');
  if (!S.ws) { main.replaceChildren(h('div', { class: 'empty', text: 'Loading the index…' })); return; }
  S.wsDrawn = wsSig();
  const ps = S.ws.projects.filter((p) => p.files > 0).sort((a, b) => b.fns - a.fns);
  const sum = (k) => ps.reduce((n, p) => n + (p[k] || 0), 0);
  const canvas = h('div', { class: 'canvas' });
  if (!S.route.w) {
    main.replaceChildren(h('div', { class: 'toolbar' }, h('span', { class: 'hint', text: 'This ball holds every project in the workspace. Select it to open it.' })), canvas);
    const st = stage(canvas, 'ws-ball');
    const G = window.CBMGlob || null, orb = G ? G.layer(canvas) : null;
    canvas.classList.toggle('orb', !!orb);
    const r = Math.min(st.w, st.ht) * (orb ? 0.3 : 0.33);
    if (!orb) {
      st.svg.prepend(sv('defs', {}, sv('radialGradient', { id: 'ballg', cx: '36%', cy: '30%', r: '75%' },
        sv('stop', { offset: '0%', 'stop-color': cssVar('--accent'), 'stop-opacity': 0.55 }),
        sv('stop', { offset: '100%', 'stop-color': cssVar('--accent'), 'stop-opacity': 0.12 }))));
    }
    const ty = orb ? r + 34 : -6;
    st.vp.append(sv('g', { class: 'ball', transform: `translate(${st.w / 2},${st.ht / 2 - (orb ? 26 : 0)})`, onclick: () => { if (!st.panned) go({ w: '1' }); } },
      sv('title', { text: 'Open the workspace' }),
      sv('circle', { class: 'ballskin', r: orb ? r * 1.05 : r, fill: orb ? 'transparent' : 'url(#ballg)' }),
      sv('text', { class: 'balltitle', y: ty, text: base(S.ws.root.replace(/\\/g, '/')) || S.ws.root }),
      sv('text', { class: 'ballsub', y: ty + 24, text: `${ps.length} projects · ${num(sum('files'))} files · ${num(sum('fns'))} functions` }),
      sv('text', { class: 'ballsub', y: ty + 44, text: `${num(sum('fresh'))} of ${num(sum('sections'))} sections have current notes` })));
    if (orb) {
      const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      const node = { x: st.w / 2, y: st.ht / 2 - 26, r, s: 1, rgb: G.rgb(G.color()), seed: 11, energy: 0.45, spike: 0, dim: 1 };
      const tick = (t) => {
        if (!st.svg.isConnected) return;
        node.spike = pendingProjects().size ? 0.5 + 0.3 * Math.sin(t * 0.004) : 0;
        node.energy = S.ws && S.ws.dispatch && S.ws.dispatch.running ? 0.9 : 0.45;
        orb.draw(st.view, { w: st.w, h: st.ht }, [node], still ? 1.3 : t / 1000);
        requestAnimationFrame(tick);
      };
      tick(0);
    }
    return;
  }
  const nodes = ps.map((p, i) => ({
    id: p.name, type: 'project', label: p.name, weight: p.fns ** 0.72 + 30,
    color: S.color === 'theme' && window.CBMGlob ? window.CBMGlob.color() : CAT_COLORS[i % CAT_COLORS.length],
    sub: `${num(p.files)} files · ${num(p.fns)} fns`, frac: p.sections ? p.fresh / p.sections : 0,
    title: `${p.name}\n${num(p.files)} files, ${num(p.fns)} functions, ${num(p.sections)} sections\nnotes: ${p.fresh} current, ${p.stale} out of date, ${p.unmapped} missing`,
  }));
  main.replaceChildren(h('div', { class: 'toolbar' },
    h('span', { class: 'hint', text: 'Each glob is a project, sized by its functions. Select one to open its map.' }),
    window.CBMGlob ? window.CBMGlob.picker() : null,
    h('div', { class: 'legend' }, h('span', { text: window.CBMGlob ? 'movement on the threads = a task is running; spikes = waiting for you' : 'green arc = share of sections with current notes' }))), canvas);
  const pop = S.popNext; S.popNext = false;
  const ctl = drawBubbles(canvas, nodes, [], { key: 'ws2', round: true, fill: 0.4, pad: 26, minR: 24, pop, onSelect: (n) => n && go({ p: n.id }), onOpen: (n) => go({ p: n.id }) });
  watchLive(ctl, () => [...activity().projects], () => [...pendingProjects()]);
}

function toolbar(extra) {
  const seg = (items, cur, set) => h('div', { class: 'seg' }, ...items.map(([v, label]) =>
    h('button', { class: cur === v ? 'on' : '', text: label, onclick: () => { set(v); render(); } })));
  const legend = S.color === 'state'
    ? [['fresh', 'notes current'], ['stale', 'out of date'], ['partial', 'partly mapped'], ['unmapped', 'no notes']].map(([k, l]) =>
      h('span', {}, h('i', { class: 'dot', style: `background:var(--${k})` }), l))
    : S.color === 'category' ? [h('span', { text: 'colour = category from the notes; grey = no notes' })]
      : [h('span', { text: 'bright = notes current; dim = no notes yet; spikes = waiting for you' })];
  legend.push(h('span', {}, h('i', { class: 'dot', style: 'background:var(--accent)' }), 'calls out'), h('span', {}, h('i', { class: 'dot', style: 'background:var(--stale)' }), 'called by'));
  return h('div', { class: 'toolbar' },
    !S.route.s && !S.route.fn ? seg([['map', 'Map'], ['list', 'List']], S.view, (v) => { S.view = v; }) : null,
    seg([['theme', 'Glob colour'], ['state', 'By status'], ['category', 'By category']], S.color, (v) => { S.color = v; }),
    S.color === 'theme' && window.CBMGlob ? window.CBMGlob.picker() : null,
    extra || null,
    h('div', { class: 'legend' }, ...legend));
}

function selectFn(d, open) {
  if (open) return go({ p: S.P.name, fn: fnKey(d.fi, d.si) });
  S.sel = { type: 'fn', fi: d.fi, si: d.si };
  renderDetail();
}

function renderProjectMap() {
  const main = $('#main'), focus = S.route.f;
  const nodes = nodesAt(focus);
  if (!nodes.length) {
    main.replaceChildren(toolbar(), h('div', { class: 'empty', text: 'No source files here.' }));
    return;
  }
  const owner = new Map();
  for (const n of nodes) {
    for (const i of n.secs) owner.set(i, n.id);
    n.weight = n.fns + 6; n.color = nodeColor(n);
    n.sub = n.type === 'group' ? `${n.secs.length} sections · ${num(n.fns)} fns` : `${n.files} files · ${num(n.fns)} fns`;
    n.title = `${n.type === 'group' ? n.path : S.P.sections[n.sec].id}\n${n.sub}\n${STATE_LABEL[n.state]}`;
  }
  const canvas = h('div', { class: 'canvas' });
  const info = h('span', { class: 'hint' });
  main.replaceChildren(toolbar(info), canvas);
  const drawn = drawBubbles(canvas, nodes, linksAmong(nodes), {
    key: `${S.P.name}|${focus}`, fill: 0.3, selected: S.sel && S.sel.nodeId,
    selFn: S.sel && S.sel.type === 'fn' ? S.sel.fi + ':' + S.sel.si : null,
    nodeOf: (fi) => owner.get(S.P.secOf[fi]),
    onSelect: (n) => { S.sel = n ? { type: n.type, nodeId: n.id, sec: n.sec, path: n.path, secs: n.secs } : null; renderDetail(); },
    onOpen: (n) => (n.type === 'group' ? go({ p: S.P.name, f: n.path }) : go({ p: S.P.name, s: S.P.sections[n.sec].id })),
    onFn: selectFn,
  });
  watchLive(drawn, () => {
    const live = liveSections(activity());
    if (!live.size) return [];
    return nodes.filter((n) => live.has('*') || n.secs.some((i) => live.has(S.P.sections[i].id))).map((n) => n.id);
  }, () => (pendingProjects().has(S.P.name) ? nodes.map((n) => n.id) : []));
  info.textContent = `${nodes.length} components · ${drawn.functions} functions as dots · ${drawn.connectors} call connectors, ${drawn.between} between components. `
    + 'Select a bubble or dot to inspect it; select it again to open it.';
}

function refreshSelection() {
  document.querySelectorAll('.node.sel').forEach((el) => el.classList.remove('sel'));
  renderDetail();
  if (!S.route.s && !S.route.fn && S.view === 'list') renderList();
}

function renderList() {
  const main = $('#main'), focus = S.route.f, P = S.P;
  const text = S.listText.toLowerCase();
  const rows = P.sections.map((sec, i) => ({ sec, i })).filter(({ sec }) => inFocus(secDir(sec.id), focus))
    .filter(({ sec }) => S.listFilter === 'all' || (S.listFilter === 'needs' ? sec.state !== 'fresh' : sec.state === S.listFilter))
    .filter(({ sec }) => !text || sec.id.toLowerCase().includes(text) || (sec.card && (sec.card.purpose + ' ' + sec.card.category + ' ' + sec.card.tags.join(' ')).toLowerCase().includes(text)));
  const filter = h('input', { class: 'filter', type: 'search', placeholder: 'Filter sections…', value: S.listText,
    oninput: (e) => { S.listText = e.target.value; renderList(); const f = $('.filter'); f.focus(); f.setSelectionRange(f.value.length, f.value.length); } });
  const pick = h('select', { onchange: (e) => { S.listFilter = e.target.value; renderList(); } },
    ...[['all', 'All sections'], ['needs', 'Needs notes'], ['stale', 'Out of date'], ['unmapped', 'No notes'], ['fresh', 'Current']]
      .map(([v, l]) => h('option', { value: v, selected: S.listFilter === v, text: l })));
  const need = rows.filter(({ sec }) => sec.state !== 'fresh').map(({ sec }) => sec.id);
  const send = h('button', { class: 'small', disabled: !need.length, text: `Send agents to ${need.length} shown`,
    onclick: () => sendAgents(need, 'needed') });
  const body = rows.map(({ sec, i }) => h('tr', { class: S.sel && S.sel.sec === i ? 'rowsel' : '',
    onclick: () => { S.sel = { type: 'section', sec: i, nodeId: 's' + i, secs: [i] }; refreshSelection(); },
    ondblclick: () => go({ p: P.name, s: sec.id }) },
    h('td', {}, h('i', { class: 'dot', title: STATE_LABEL[sec.state], style: `background:var(--${sec.state})` })),
    h('td', { class: 'mono', text: sec.id }),
    h('td', {}, sec.card ? h('span', { class: 'chip cat', style: `background:${catColor(sec.card.category)}`, text: sec.card.category }) : ''),
    h('td', { class: 'purpose', text: sec.card ? sec.card.purpose : '' }),
    h('td', { class: 'num', text: sec.files.length }), h('td', { class: 'num', text: num(sec.fns) }),
    h('td', { class: 'num', text: sec.card ? ago(sec.card.updated) : '' })));
  main.replaceChildren(toolbar(h('span', {}, filter, ' ', pick, ' ', send)),
    h('div', { class: 'tablewrap' }, h('table', {},
      h('thead', {}, h('tr', {}, ...['', 'Section', 'Category', 'Purpose', 'Files', 'Functions', 'Notes written'].map((t) => h('th', { text: t })))),
      h('tbody', {}, ...body))));
}

function renderSectionView() {
  const main = $('#main'), P = S.P;
  const sidx = P.secIdx.get(S.route.s);
  if (sidx == null) { main.replaceChildren(h('div', { class: 'empty', text: 'This section no longer exists. It may have been moved or deleted.' })); return; }
  const sec = P.sections[sidx];
  const inSec = new Set(sec.files);
  const color = nodeColor({ state: sec.state, cat: sec.card && sec.card.category });
  const nodes = sec.files.map((fi) => {
    const f = P.files[fi], fns = f.sy.filter((s) => s.k === 'fn' || s.k === 'method').length;
    return { id: 'f' + fi, type: 'file', fi, label: base(f.p), weight: fns + 4, color,
      sub: `${fns} fns · ${f.lines} lines`, title: `${f.p}\n${fns} functions, ${f.lines} lines` };
  });
  // Connectors that touch this section, file to file, or file to another section.
  const agg = new Map();
  const end = (fi) => (inSec.has(fi) ? 'f' + fi : 's' + P.secOf[fi]);
  const touch = (a, b, kind) => {
    if (!inSec.has(a) && !inSec.has(b)) return;
    const ea = end(a), eb = end(b);
    if (ea === eb) return;
    const k = ea + '\u0000' + eb, e = agg.get(k) || { a: ea, b: eb, im: 0, ca: 0, ht: 0 };
    e[kind]++; agg.set(k, e);
  };
  for (const [a, b] of P.edges.imports) touch(a, b, 'im');
  for (const [a, , b] of P.edges.calls) touch(a, b, 'ca');
  for (const [a, b] of P.edges.http) touch(a, b, 'ht');
  const weight = new Map();
  for (const e of agg.values()) for (const id of [e.a, e.b]) if (id[0] === 's') weight.set(id, (weight.get(id) || 0) + e.im + e.ca + e.ht);
  const far = new Set([...weight.keys()].sort((a, b) => weight.get(b) - weight.get(a)).slice(0, 12));
  const maxFile = Math.max(4, ...nodes.map((n) => n.weight));
  for (const id of far) {
    const o = P.sections[Number(id.slice(1))];
    nodes.push({ id, type: 'section', sec: Number(id.slice(1)), label: o.id, faded: true, color: cssVar('--unmapped'),
      weight: Math.min(maxFile * 0.6, 4 + weight.get(id) / 3), sub: 'other section', title: `${o.id}\nAnother section. Select it twice to open it.` });
  }
  const shown = new Set(nodes.map((n) => n.id));
  const links = [...agg.values()].filter((e) => shown.has(e.a) && shown.has(e.b)).map((e) => ({ ...e, w: e.im + e.ca + e.ht, title: edgeTitle(e) }));
  const canvas = h('div', { class: 'canvas' });
  const info = h('span', { class: 'hint' });
  main.replaceChildren(toolbar(info), canvas);
  const drawn = drawBubbles(canvas, nodes, links, {
    key: `${P.name}|sec|${sec.id}`, fill: 0.3, selected: S.sel && S.sel.nodeId,
    selFn: S.sel && S.sel.type === 'fn' ? S.sel.fi + ':' + S.sel.si : null,
    nodeOf: (fi) => { const id = end(fi); return shown.has(id) ? id : undefined; },
    onSelect: (n) => {
      if (!n) S.sel = null;
      else if (n.type === 'file') S.sel = { type: 'file', fi: n.fi, nodeId: n.id };
      else S.sel = { type: 'section', sec: n.sec, nodeId: n.id, secs: [n.sec] };
      renderDetail();
    },
    onOpen: (n) => { if (n.type === 'section') go({ p: P.name, s: P.sections[n.sec].id }); },
    onFn: selectFn,
  });
  watchLive(drawn, () => {
    const live = liveSections(activity());
    if (!live.size) return [];
    const here = live.has('*') || live.has(sec.id);
    return nodes.filter((n) => (n.type === 'file' ? here : live.has(P.sections[n.sec].id))).map((n) => n.id);
  }, () => (pendingProjects().has(P.name) ? nodes.filter((n) => n.type === 'file').map((n) => n.id) : []));
  info.textContent = `${sec.files.length} files · ${drawn.functions} functions as dots · ${drawn.connectors} call connectors, ${drawn.between} between bubbles. `
    + 'Grey bubbles are other sections this one connects to.';
}

const symLabel = (fi, si) => { const s = S.P.files[fi].sy[si]; return s.k === 'module' ? base(S.P.files[fi].p) + ' (top level)' : (s.p ? s.p + '.' : '') + s.n; };

function renderFnView() {
  const main = $('#main'), P = S.P;
  const hit = resolveFn(S.route.fn);
  if (!hit) { main.replaceChildren(h('div', { class: 'empty', text: 'This function is no longer in the index. It may have been renamed or removed.' })); return; }
  const { fi, si } = hit;
  const callers = P.callsTo.get(fi + ':' + si) || [], callees = P.callsFrom.get(fi + ':' + si) || [];
  const canvas = h('div', { class: 'canvas' });
  main.replaceChildren(toolbar(h('span', { class: 'hint', text: `${callers.length} callers on the left, ${callees.length} functions it calls on the right. Click one to move there.` })), canvas);
  const w = Math.max(320, canvas.clientWidth), ht = Math.max(260, canvas.clientHeight);
  const CAP = 28, nodes = [], edges = [];
  const col = (list, x, side) => {
    const shownList = list.slice(0, CAP);
    shownList.forEach(([a, b], i) => {
      const id = side + a + ':' + b;
      nodes.push({ id, type: 'fn', fi: a, si: b, x, y: (ht * (i + 1)) / (shownList.length + 1), fixedR: 8, label: symLabel(a, b),
        sub: base(P.files[a].p), color: P.secOf[a] === P.secOf[fi] ? cssVar('--accent') : cssVar('--unmapped'),
        title: `${P.files[a].p}:${P.files[a].sy[b].l}\n${P.files[a].sy[b].s}` });
      edges.push(side === 'in' ? { a: id, b: 'self', w: 1, title: 'calls' } : { a: 'self', b: id, w: 1, title: 'calls' });
    });
  };
  col(callers, w * 0.16, 'in'); col(callees, w * 0.84, 'out');
  nodes.push({ id: 'self', type: 'fn', fi, si, x: w / 2, y: ht / 2, fixedR: 16, label: symLabel(fi, si), sub: base(P.files[fi].p), color: cssVar('--fresh') });
  drawGraph(canvas, nodes, edges, {
    key: `${P.name}|fn|${S.route.fn}`, fixed: true, selected: 'self',
    onSelect: (n) => { if (n && n.id !== 'self' && P.files[n.fi].sy[n.si].k !== 'module') go({ p: P.name, fn: fnKey(n.fi, n.si) }); },
    onOpen: () => {},
  });
}

/* ---------------------------------------------------------------- detail panel */
function fnRow(fi, si, summary) {
  const s = S.P.files[fi].sy[si];
  if (s.k === 'module') return h('div', { class: 'fn' }, h('span', { class: 'ln', text: '' }), h('span', { class: 'sm', text: `${S.P.files[fi].p} (top-level code)` }));
  return h('div', { class: 'fn', style: `padding-left:${Math.min(3, s.d) * 12}px`, title: s.s, onclick: () => go({ p: S.P.name, fn: fnKey(fi, si) }) },
    h('span', { class: 'ln', text: s.l }),
    h('span', {}, h('span', { class: 'nm', text: (s.k === 'class' ? 'class ' : '') + s.n }), summary ? h('div', { class: 'sm', text: summary }) : null));
}

function notesBlock(card) {
  if (!card) return h('div', { class: 'notes' }, h('p', { class: 'sub', text: 'No notes yet. Send an agent to read this section and describe it.' }));
  return h('div', { class: 'notes' },
    h('p', {}, h('span', { class: 'chip cat', style: `background:${catColor(card.category)}`, text: card.category }),
      ...card.tags.map((t) => h('span', { class: 'chip', text: t }))),
    h('p', { text: card.purpose }),
    card.connectors && card.connectors.length ? h('ul', { class: 'list' }, ...card.connectors.map((c) => h('li', {}, h('b', { text: c.target + ': ' }), c.how))) : null,
    card.gotchas && card.gotchas.length ? h('div', { class: 'warn' }, ...card.gotchas.map((g) => h('div', { text: '• ' + g }))) : null,
    h('div', { class: 'by', text: `Written ${ago(card.updated)} by ${card.model}` + (card.cost_usd ? ` · $${card.cost_usd.toFixed(3)}` : '') }));
}

function connectorLists(secs) {
  const P = S.P, mine = new Set(secs), out = new Map(), inc = new Map();
  for (const [a, b, im, ca, ht] of P.links) {
    if (mine.has(a) === mine.has(b)) continue;
    const m = mine.has(a) ? out : inc, other = mine.has(a) ? b : a;
    const e = m.get(other) || { im: 0, ca: 0, ht: 0 };
    e.im += im; e.ca += ca; e.ht += ht; m.set(other, e);
  }
  const rows = (m) => [...m.entries()].sort((x, y) => (y[1].im + y[1].ca + y[1].ht) - (x[1].im + x[1].ca + x[1].ht)).slice(0, 25)
    .map(([i, e]) => h('li', {}, h('a', { href: hashFor({ p: P.name, s: P.sections[i].id }), text: P.sections[i].id }), ' ',
      h('span', { class: 'cnt', text: edgeTitle(e) })));
  return [
    h('h4', { text: `Uses (${out.size})` }), out.size ? h('ul', { class: 'list' }, ...rows(out)) : h('div', { class: 'sub', text: 'Nothing outside itself.' }),
    h('h4', { text: `Used by (${inc.size})` }), inc.size ? h('ul', { class: 'list' }, ...rows(inc)) : h('div', { class: 'sub', text: 'Nothing found by static analysis.' }),
  ];
}

function agentActions(ids, staleIds, single) {
  const can = S.ws && S.ws.claude;
  const out = [];
  if (single) {
    const sec = S.P.sections[S.P.secIdx.get(ids[0])];
    const label = sec.state === 'fresh' ? 'Rewrite notes' : sec.state === 'stale' ? 'Send agent to update notes' : 'Send agent to write notes';
    out.push(h('button', { class: sec.state === 'fresh' ? '' : 'primary', disabled: !can, text: label, onclick: () => sendAgents(ids, 'force') }));
  } else {
    out.push(h('button', { class: 'primary', disabled: !can || !ids.length, text: `Send agents to ${ids.length} sections needing notes`, onclick: () => sendAgents(ids, 'needed') }));
    if (staleIds.length && staleIds.length !== ids.length) out.push(h('button', { disabled: !can, text: `Only the ${staleIds.length} out of date`, onclick: () => sendAgents(staleIds, 'stale') }));
  }
  if (!can) out.push(h('span', { class: 'sub', text: "The 'claude' command is not on PATH, so agents cannot run from here." }));
  return h('div', { class: 'actions' }, ...out);
}

function sectionDetail(sidx) {
  const P = S.P, sec = P.sections[sidx];
  const summaries = new Map((sec.card ? sec.card.functions : []).map((f) => [f.name.split('.').pop(), f.summary]));
  const ext = [...new Set(sec.files.flatMap((fi) => P.files[fi].ext))].sort();
  const files = sec.files.map((fi) => {
    const f = P.files[fi];
    return h('div', {},
      h('div', { class: 'filehead', onclick: () => { S.sel = { type: 'file', fi, nodeId: 'f' + fi }; if (S.route.s !== sec.id) go({ p: P.name, s: sec.id, file: f.p }); else refreshSelection(); } },
        base(f.p), ' ', h('span', { class: 'sub', text: `${f.lines} lines` + (f.skip ? ` · not parsed (${f.skip})` : '') })),
      ...f.sy.map((s, si) => (s.k === 'module' ? null : fnRow(fi, si, summaries.get(s.n)))).slice(0, 60),
      f.sy.length > 60 ? h('div', { class: 'sub', text: `… ${f.sy.length - 60} more; open the file to see all` }) : null);
  });
  return [
    h('h2', { text: sec.id === '.' ? P.name + ' (top folder)' : sec.id }),
    h('div', { class: 'sub' }, h('span', { class: 'pill ' + sec.state, text: STATE_LABEL[sec.state] }), ` ${sec.files.length} files · ${num(sec.fns)} functions · ${num(sec.lines)} lines · ${sec.langs.join(', ')}`),
    sec.state === 'stale' ? h('div', { class: 'warn' }, h('b', { text: 'Changed since the notes were written: ' }), sec.changed.slice(0, 12).join(', ') + (sec.changed.length > 12 ? ` and ${sec.changed.length - 12} more` : '')) : null,
    notesBlock(sec.card),
    agentActions([sec.id], [], true),
    S.route.s !== sec.id ? h('div', { class: 'actions' }, h('a', { href: hashFor({ p: P.name, s: sec.id }), text: 'Open this section →' })) : null,
    ...connectorLists([sidx]),
    ext.length ? h('h4', { text: 'External dependencies' }) : null,
    ext.length ? h('div', {}, ...ext.slice(0, 40).map((e) => h('span', { class: 'chip', text: e }))) : null,
    h('h4', { text: 'Files and functions' }), ...files.slice(0, 80),
    files.length > 80 ? h('div', { class: 'sub', text: `… ${files.length - 80} more files` }) : null,
  ];
}

function groupDetail(path, secs, title) {
  const P = S.P;
  const count = { fresh: 0, stale: 0, unmapped: 0 };
  for (const i of secs) count[P.sections[i].state]++;
  const kids = secs.map((i) => P.sections[i]).sort((a, b) => b.fns - a.fns).slice(0, 60).map((sec) => h('li', {},
    h('i', { class: 'dot', title: STATE_LABEL[sec.state], style: `background:var(--${sec.state})` }),
    h('a', { href: hashFor({ p: P.name, s: sec.id }), text: sec.id }), ' ',
    h('span', { class: 'cnt', text: `${sec.files.length} files, ${num(sec.fns)} fns` }),
    sec.card ? h('div', { class: 'sub', text: sec.card.purpose }) : null));
  return [
    h('h2', { text: title }),
    h('div', { class: 'sub', text: `${secs.length} sections · ${num(secs.reduce((n, i) => n + P.sections[i].files.length, 0))} files · ${num(secs.reduce((n, i) => n + P.sections[i].fns, 0))} functions` }),
    h('div', { class: 'sub', style: 'margin-top:6px' },
      h('span', { class: 'pill fresh', text: `${count.fresh} current` }), ' ', h('span', { class: 'pill stale', text: `${count.stale} out of date` }), ' ',
      h('span', { class: 'pill unmapped', text: `${count.unmapped} no notes` })),
    agentActions(needing(secs, false), needing(secs, true), false),
    path != null && S.route.f !== path ? h('div', { class: 'actions' }, h('a', { href: hashFor({ p: P.name, f: path }), text: 'Open this folder →' })) : null,
    ...connectorLists(secs),
    h('h4', { text: 'Sections' }), h('ul', { class: 'list' }, ...kids),
    secs.length > 60 ? h('div', { class: 'sub', text: `… ${secs.length - 60} more` }) : null,
  ];
}

function fileDetail(fi) {
  const P = S.P, f = P.files[fi];
  const imports = P.edges.imports.filter(([a]) => a === fi).map(([, b]) => b);
  const importedBy = P.edges.imports.filter(([, b]) => b === fi).map(([a]) => a);
  const sec = P.sections[P.secOf[fi]];
  const summaries = new Map((sec.card ? sec.card.functions : []).map((x) => [x.name.split('.').pop(), x.summary]));
  const fileLink = (i) => h('li', {}, h('a', { href: hashFor({ p: P.name, s: P.sections[P.secOf[i]].id, file: P.files[i].p }), text: P.files[i].p }));
  return [
    h('h2', { text: base(f.p) }),
    h('div', { class: 'sub mono', text: f.p }),
    h('div', { class: 'sub', text: `${f.lang} · ${f.lines} lines` + (f.skip ? ` · not parsed: ${f.skip}` : '') }),
    f.sens ? h('div', { class: 'warn', text: 'This file may hold credentials. Its contents are never shown here or sent to an agent.' }) : null,
    f.routes.length ? h('h4', { text: 'HTTP routes defined here' }) : null,
    f.routes.length ? h('div', {}, ...f.routes.slice(0, 40).map((r) => h('span', { class: 'chip mono', text: r }))) : null,
    h('h4', { text: `Functions (${f.sy.filter((s) => s.k !== 'module').length})` }),
    ...f.sy.map((s, si) => (s.k === 'module' ? null : fnRow(fi, si, summaries.get(s.n)))),
    h('h4', { text: `Imports (${imports.length})` }), h('ul', { class: 'list' }, ...imports.slice(0, 40).map(fileLink)),
    h('h4', { text: `Imported by (${importedBy.length})` }), h('ul', { class: 'list' }, ...importedBy.slice(0, 40).map(fileLink)),
    f.ext.length ? h('h4', { text: 'External dependencies' }) : null,
    f.ext.length ? h('div', {}, ...f.ext.map((e) => h('span', { class: 'chip', text: e }))) : null,
  ];
}

function fnDetail(fi, si) {
  const P = S.P, f = P.files[fi], s = f.sy[si];
  const callers = P.callsTo.get(fi + ':' + si) || [], callees = P.callsFrom.get(fi + ':' + si) || [];
  const sec = P.sections[P.secOf[fi]];
  const note = sec.card && sec.card.functions.find((x) => x.name.split('.').pop() === s.n);
  const src = h('pre', { class: 'src' }, h('span', { class: 'l', text: 'Loading source…' }));
  api(`/api/source?project=${encodeURIComponent(P.name)}&file=${encodeURIComponent(f.p)}&line=${s.l}&end=${s.e}`).then((r) => {
    src.replaceChildren(...r.lines.map((ln, i) => h('span', { class: 'l' }, h('i', { text: r.start + i }), ln)));
  }).catch((e) => { src.replaceChildren(h('span', { class: 'l', text: 'Could not load the source: ' + e.message })); });
  const row = ([a, b]) => fnRow(a, b, P.files[a].p);
  return [
    h('h2', { text: (s.p ? s.p + '.' : '') + s.n }),
    h('div', { class: 'sub mono', text: `${f.p}:${s.l}-${s.e}` }),
    h('div', { class: 'sub' }, `${s.k} in `, h('a', { href: hashFor({ p: P.name, s: sec.id }), text: sec.id })),
    s.s ? h('div', { class: 'sig', text: s.s }) : null,
    note ? h('div', { class: 'notes' }, h('p', { style: 'margin:0', text: note.summary })) : null,
    h('h4', { text: `Called by (${callers.length})` }), ...(callers.length ? callers.slice(0, 80).map(row) : [h('div', { class: 'sub', text: 'No callers found by static analysis. It may be an entry point, a callback, or called dynamically.' })]),
    h('h4', { text: `Calls (${callees.length})` }), ...(callees.length ? callees.slice(0, 80).map(row) : [h('div', { class: 'sub', text: 'Calls nothing else in this project.' })]),
    h('h4', { text: 'Source' }), src,
  ];
}

function projectDetail() {
  const P = S.P, all = P.sections.map((_, i) => i);
  const ext = Object.entries(P.ext).slice(0, 30);
  return [
    ...groupDetail(null, all, P.name),
    ext.length ? h('h4', { text: 'Most used external dependencies' }) : null,
    ext.length ? h('div', {}, ...ext.map(([e, n]) => h('span', { class: 'chip', text: `${e} ×${n}` }))) : null,
  ];
}

function renderDetail() {
  const box = $('#detail');
  let kids;
  if (!S.P) {
    kids = [];
  } else if (S.sel && S.sel.type === 'fn') kids = fnDetail(S.sel.fi, S.sel.si);
  else if (S.sel && S.sel.type === 'file') kids = fileDetail(S.sel.fi);
  else if (S.sel && S.sel.type === 'section') kids = sectionDetail(S.sel.sec);
  else if (S.sel && S.sel.type === 'group') kids = groupDetail(S.sel.path, S.sel.secs, S.sel.path + '/');
  else if (S.route.fn) { const hit = resolveFn(S.route.fn); kids = hit ? fnDetail(hit.fi, hit.si) : []; }
  else if (S.route.s && S.P.secIdx.has(S.route.s)) kids = sectionDetail(S.P.secIdx.get(S.route.s));
  else if (S.route.f) kids = groupDetail(S.route.f, S.P.sections.map((s, i) => (inFocus(secDir(s.id), S.route.f) ? i : -1)).filter((i) => i >= 0), S.route.f + '/');
  else kids = projectDetail();
  box.replaceChildren(...kids.filter(Boolean));
  box.scrollTop = 0;
}

/* ---------------------------------------------------------------- agents drawer */
async function sendAgents(ids, mode) {
  if (!ids.length) return;
  const model = S.model || S.ws.model;
  if (ids.length > 3 && !confirm(`Send ${ids.length} agents using the "${model}" model?\n\nEach reads one section and writes its notes. Each run is capped at $${S.ws.budget}.`)) return;
  try {
    const r = await api('/api/agents', { project: S.P.name, sections: ids, mode, model });
    if (!r.ok) throw new Error(r.error);
    toast(r.queued ? `${r.queued} agent${r.queued > 1 ? 's' : ''} queued` : 'Those sections already have agents running or current notes');
    S.drawer = true;
    await poll();
  } catch (e) { toast('Could not send agents: ' + e.message); }
}

function renderDrawer() {
  const d = $('#drawer');
  d.hidden = !S.drawer;
  if (!S.drawer || !S.ws) return;
  const jobs = S.ws.jobs || [];
  const models = h('select', { title: 'Model used for new agents', onchange: (e) => { S.model = e.target.value; } },
    ...['haiku', 'sonnet', 'opus'].map((m) => h('option', { value: m, selected: (S.model || S.ws.model) === m, text: m })));
  const jobRows = jobs.map((j) => {
    const secs = j.ended && j.started ? Math.round(j.ended - j.started) + 's' : j.started ? Math.round(Date.now() / 1000 - j.started) + 's' : '';
    return h('div', { class: 'job' },
      h('span', { class: 'st ' + j.state, text: j.state }),
      h('a', { class: 'what', href: hashFor({ p: j.project, s: j.section }), text: `${j.project} / ${j.section}` }),
      h('span', { class: 'info' }, [j.model, secs, j.cost_usd ? '$' + j.cost_usd.toFixed(3) : ''].filter(Boolean).join(' · '), ' ',
        j.state === 'queued' || j.state === 'running' ? h('button', { class: 'small', text: 'Cancel', onclick: () => api('/api/agents/cancel', { id: j.id }).then(poll) }) : null),
      j.error ? h('div', { class: 'errtxt', text: j.error }) : null);
  });
  const changes = (S.ws.changes || []).map((c) => h('div', { class: 'change' },
    h('a', { href: hashFor({ p: c.project }), text: c.project }), ' ',
    h('span', { text: [c.modified.length && `${c.modified.length} modified`, c.added.length && `${c.added.length} added`, c.removed.length && `${c.removed.length} removed`].filter(Boolean).join(', ') }),
    h('div', { class: 'when', text: ago(c.t) + ' · ' + [...c.modified, ...c.added].slice(0, 3).join(', ') })));
  d.replaceChildren(
    h('div', { class: 'col' },
      h('div', { class: 'drawhead' }, h('h3', { text: 'Agent runs' }), h('span', { class: 'sub', text: 'model' }), models,
        S.ws.busy ? h('button', { class: 'small', text: 'Cancel all', onclick: () => api('/api/agents/cancel', { all: true }).then(poll) }) : null,
        h('span', { class: 'spacer' }), h('button', { class: 'small', text: 'Close', onclick: () => { S.drawer = false; renderDrawer(); } })),
      S.ws.blocked ? h('div', { class: 'err', text: S.ws.blocked }) : null,
      jobRows.length ? jobRows : h('div', { class: 'sub', text: 'No agents have run since the manager started. Select a section or folder and send one.' })),
    h('div', { class: 'col' },
      h('div', { class: 'drawhead' }, h('h3', { text: 'Recent code changes' }),
        h('span', { class: 'sub', text: S.ws.watch > 0 ? `checked every ${S.ws.watch}s` : 'automatic checking is off' })),
      changes.length ? changes : h('div', { class: 'sub', text: 'No file changes detected since the first index.' })));
}

/* ---------------------------------------------------------------- search */
let searchTimer;
function wireSearch() {
  const input = $('#search'), box = $('#results');
  const close = () => { box.hidden = true; };
  input.addEventListener('input', () => {
    clearTimeout(searchTimer);
    const q = input.value.trim();
    if (q.length < 2) return close();
    searchTimer = setTimeout(async () => {
      try {
        const rows = await api('/api/search?q=' + encodeURIComponent(q));
        box.replaceChildren(...(rows.length ? rows.map((r) => h('div', { class: 'row', onclick: () => { close(); input.value = ''; go({ p: r.project, fn: `${r.file}|${r.name}|${r.line}` }); } },
          h('div', { class: 'mono', text: (r.parent ? r.parent + '.' : '') + r.name }),
          h('div', { class: 'where', text: `${r.project}/${r.file}:${r.line}` }))) : [h('div', { class: 'row where', text: 'No function or class with that name.' })]));
        box.hidden = false;
      } catch (e) { toast(e.message); }
    }, 180);
  });
  input.addEventListener('keydown', (e) => { if (e.key === 'Escape') { close(); input.blur(); } });
  document.addEventListener('click', (e) => { if (!$('#searchbox').contains(e.target)) close(); });
}

/* ---------------------------------------------------------------- render + polling */
function render() {
  renderTop();
  const mode = S.route.m ? Modes[S.route.m] : null;
  document.body.dataset.mode = S.route.m || 'map';
  $('#layout').classList.toggle('modal', !!S.route.m);
  if (S.route.m) {
    const main = $('#main'), detail = $('#detail');
    main.replaceChildren(); detail.replaceChildren();
    S.live = null;
    if (!mode) main.append(h('div', { class: 'empty', text: 'That view is not available in this build of the manager.' }));
    else {
      try { mode.render(main, detail); } catch (e) {
        console.error(e);
        main.replaceChildren(h('div', { class: 'empty', text: 'This view failed to open: ' + e.message }));
      }
    }
    renderDrawer();
    return;
  }
  renderSidebar();
  if (!S.P) renderWorkspace();
  else if (S.route.fn) renderFnView();
  else if (S.route.s) {
    if (S.route.file && !S.sel && S.P.fileIdx.has(S.route.file)) { const fi = S.P.fileIdx.get(S.route.file); S.sel = { type: 'file', fi, nodeId: 'f' + fi }; }
    renderSectionView();
  } else if (S.view === 'list') renderList();
  else renderProjectMap();
  renderDetail(); renderDrawer();
}

function projSig() {
  const p = S.ws && S.route.p && S.ws.projects.find((x) => x.name === S.route.p);
  return p ? [p.generated, p.fresh, p.stale, p.unmapped].join('|') : '';
}

let polling = false;
async function poll() {
  if (polling) return;                    // the PC is slow to answer: asked again when it has, not on top of it
  polling = true;
  try {
    S.ws = await api('/api/state');
  } catch (e) { return; } finally { polling = false; }
  const sig = projSig();
  if (S.P && sig && S.sig && sig !== S.sig) {
    S.sig = sig;
    try { await loadProject(S.route.p); } catch (e) { return; }
    const keep = S.sel;
    render();
    if (keep && keep.type !== 'file' && keep.type !== 'fn') { S.sel = keep; renderDetail(); }
    afterPoll();
    return;
  }
  S.sig = sig;
  renderTop(); renderSidebar(); renderDrawer();
  if (!S.route.m && !S.P && !S.route.p && S.wsDrawn !== wsSig()) renderWorkspace();
  afterPoll();
}

/* ---------------------------------------------------------------- module tabs (search, dispatcher, studio) */
const Modes = {};
const MODE_ORDER = ['office', 'world', 'dispatch', 'toolbox', 'crew', 'search', 'studio'];
const PRIMARY_MODES = ['office', 'world', 'dispatch', 'toolbox', 'crew'];
const PRIMARY_LABELS = { office: 'Office', world: '3D World', dispatch: 'Chat', toolbox: 'Toolbox', crew: 'Agents' };

// Inside the Dispatch app the phone can run a language model by itself (the app's "Offline" screen).
let nativeOffline = null;
let nativeApp = null;
function detectNative() {
  const n = window.CBMNative;
  if (!n || typeof n.info !== 'function') { nativeApp = false; nativeOffline = false; return; }
  try {
    const info = JSON.parse(n.info() || '{}');
    if (info.app) {
      nativeApp = true;
      nativeOffline = info.offline === true;
      document.body.classList.add('native-app');
    }
  } catch (e) { nativeApp = false; nativeOffline = false; }
}
function hasNativeOffline() {
  if (nativeOffline === null) detectNative();
  return nativeOffline === true;
}

let tabsSig = null, closeMore = null;
document.addEventListener('click', () => { if (closeMore) closeMore(); });
function renderTabs() {
  if (nativeApp === null) detectNative();
  const box = $('#tabs');
  if (!box) return;
  // Called at every look at the PC: the tabs are only made again when something on them has changed.
  const sig = JSON.stringify([S.route.m || '', !!S.ws, hasNativeOffline(), Object.keys(Modes).map((id) => {
    let n = 0;
    try { n = Modes[id].badge ? Modes[id].badge(S.ws) : 0; } catch (e) { n = 0; }
    return [id, Modes[id].label, n];
  })]);
  if (sig === tabsSig && box.firstChild) return;
  tabsSig = sig;
  const ids = Object.keys(Modes).sort((a, b) => (MODE_ORDER.indexOf(a) + 99) % 99 - (MODE_ORDER.indexOf(b) + 99) % 99);
  if (!ids.length) { box.replaceChildren(); return; }
  const tab = (id, label, on, badge) => h('button', { class: 'tab' + (on ? ' on' : ''), onclick: () => (id ? CBM.setMode(id) : go({ w: S.ws ? '1' : '' })) },
    label, badge ? h('span', { class: 'badge', text: badge }) : null);

  const primary = PRIMARY_MODES.filter((id) => Modes[id]).map((id) => {
    let badge = 0;
    try { badge = Modes[id].badge ? Modes[id].badge(S.ws) : 0; } catch (e) { badge = 0; }
    return tab(id, PRIMARY_LABELS[id] || Modes[id].label || id, S.route.m === id, badge);
  });

  // Secondary developer / utility views tucked cleanly into a "⋯ More" menu
  const secondaryIds = ids.filter((id) => !PRIMARY_MODES.includes(id));
  const inMore = !S.route.m || secondaryIds.includes(S.route.m);
  const moreMenu = h('div', { class: 'nav-more-menu', hidden: true },
    h('button', { class: !S.route.m ? 'on' : '', onclick: () => { moreMenu.hidden = true; go({ w: S.ws ? '1' : '' }); } }, 'Code Map'),
    ...secondaryIds.map((id) => h('button', { class: S.route.m === id ? 'on' : '',
      onclick: () => { moreMenu.hidden = true; CBM.setMode(id); } }, Modes[id].label || id)),
    h('button', { onclick: () => { moreMenu.hidden = true; const b = $('#reindex'); if (b) b.click(); } }, 'Re-index Workspace'),
    h('button', { onclick: () => { moreMenu.hidden = true; const b = $('#agentsBtn'); if (b) b.click(); } }, 'Agent Runs Drawer'),
    hasNativeOffline() ? h('button', { onclick: () => { moreMenu.hidden = true; try { window.CBMNative.offline(); } catch (e) {} } }, 'Offline AI') : null);
  const moreBtn = h('button', { class: 'tab' + (inMore ? ' on' : ''), onclick: (e) => {
    e.stopPropagation();
    moreMenu.hidden = !moreMenu.hidden;
  } }, '⋯ More');
  const moreWrap = h('div', { class: 'nav-more' }, moreBtn, moreMenu);
  closeMore = () => { moreMenu.hidden = true; };

  box.replaceChildren(...primary, moreWrap);
}

function afterPoll() {
  for (const id of Object.keys(Modes)) {
    if (Modes[id].always) { try { Modes[id].always(S.ws); } catch (e) { console.error(e); } }
  }
  const cur = S.route.m ? Modes[S.route.m] : null;
  // (a drawing nobody is looking at is not fetched and drawn again: see `restWhenHidden` where a mode is registered)
  if (cur && cur.poll && !(cur.restWhenHidden && document.hidden)) { try { cur.poll(S.ws); } catch (e) { console.error(e); } }
  if (S.live && $('#main svg')) { S.live.ctl.setActive(S.live.compute()); if (S.live.alerts) S.live.ctl.setAlert(S.live.alerts()); }
  renderTabs();
}

function loadModules() {
  const names = (S.ws && S.ws.modules) || [];
  // Most modules are server-side only. The PC says which have a script or a stylesheet; one that does not say
  // (an older manager) is asked for both, as before.
  const files = S.ws && S.ws.module_files;
  const has = (n, kind) => !files || (files[n] || []).includes(kind);
  return Promise.all(names.map((n) => new Promise((done) => {
    if (has(n, 'css') && !document.querySelector(`link[href="/${n}.css"]`)) {
      document.head.append(h('link', { rel: 'stylesheet', href: `/${n}.css` }));
    }
    if (!has(n, 'js')) { done(); return; }
    const tag = h('script', { src: `/${n}.js` });
    tag.onload = done; tag.onerror = done;
    document.body.append(tag);
  })));
}

window.CBM = {
  h, sv, api, toast, S, num, ago, base, go, hashFor,
  glob: window.CBMGlob || null,
  async apiRaw(path, blob) {
    const r = await fetch(path, { method: 'POST', headers: { 'X-CBM': '1', 'Content-Type': blob.type || 'application/octet-stream' }, body: blob });
    const j = await r.json();
    if (!r.ok) throw new Error(j.error || r.statusText);
    return j;
  },
  openProject: (name) => go({ p: name }),
  openSection: (project, section) => go({ p: project, s: section }),
  openFunction: (project, file, name, line) => go({ p: project, fn: `${file}|${name}|${line}` }),
  setMode: (id, params) => go({ m: id, x: params || {} }),
  params: () => ({ ...S.route.x }),
  dock: $('#dock'),
  registerMode(id, mode) { Modes[id] = mode; renderTabs(); },
};

$('#reindex').addEventListener('click', async (e) => {
  e.target.disabled = true; e.target.textContent = 'Indexing…';
  try {
    const r = await api('/api/reindex', {});
    const n = r.changes.reduce((t, c) => t + c.added.length + c.modified.length + c.removed.length, 0);
    toast(n ? `${n} changed file${n > 1 ? 's' : ''} picked up` : 'No changes since the last index');
    await poll();
  } catch (err) { toast('Re-index failed: ' + err.message); }
  e.target.disabled = false; e.target.textContent = 'Re-index';
});
$('#agentsBtn').addEventListener('click', () => { S.drawer = !S.drawer; renderDrawer(); });
window.addEventListener('hashchange', onRoute);
// The map is laid out in pixels, so it is redrawn at the new size. A tab (Dispatcher, Search, Studio) is laid out by
// CSS and must NOT be rebuilt: on a phone the keyboard opening is a resize, and rebuilding the page then takes the text
// box away from under the keyboard, which closes it. A tab that needs to know can register a resize() hook.
window.addEventListener('resize', () => {
  clearTimeout(window.__rs);
  window.__rs = setTimeout(() => {
    if (!S.route.m) return render();
    const mode = Modes[S.route.m];
    if (mode && mode.resize) { try { mode.resize(); } catch (e) { console.error(e); } }
  }, 200);
});
wireSearch();
if (window.CBMGlob) window.CBMGlob.onColor(() => { if (!S.route.m) render(); });
(async () => { await poll(); await loadModules(); if (!location.hash && Modes.office) location.hash = '#m=office'; await onRoute(); S.sig = projSig(); afterPoll(); setInterval(poll, 3000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) poll(); }); })();

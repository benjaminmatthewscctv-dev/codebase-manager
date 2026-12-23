'use strict';
/* The 3D world on the owner's other machine: a view, with nothing to press that changes anything (cbm/world_window.py).
   It stands in for app.js: world.js draws the town through the same small set of helpers, but here the only things that
   reach the PC are two reads, the town's state and the blocks of the map. Everything else is answered on the spot. */
(function () {
  const VIEW_ONLY = { ok: false, error: 'This is a view of the world. Changes are made on the PC.' };
  const AT_ONCE = 3;                     // blocks asked for at the same time

  function h(tag, attrs, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
      else if (k === 'text') el.textContent = v;
      else el.setAttribute(k, v === true ? '' : v);
    }
    for (const kid of kids.flat(Infinity)) {
      if (kid == null || kid === false) continue;
      el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
    }
    return el;
  }

  function makeApi(read, heard) {
    let have = '';
    async function state() {
      const r = await read(`/state?have=${have}`);
      const w = r.world || {};
      (w.visitors || []).forEach((v) => { v.owner_handle = 'visitor'; });
      (w.builder_squad || []).forEach((v) => { v.owner_handle = 'builder'; });   // whose agent it is stays on the PC
      if (r.steady) have = r.steady;
      heard(r);
      return r;
    }
    async function blocks(body) {
      // the PC is asked block by block, nearest first; one that has not changed comes back without its contents
      const coords = (body.coords || []).slice(0, 25), known = body.known_digests || {};
      const got = new Array(coords.length);
      const marks = {};                                        // "ix_iz" -> the digest of what is already on show
      Object.entries(known).forEach(([key, digest]) => { marks[key.split('_').slice(-2).join('_')] = digest; });
      let next = 0, failed = 0;
      await Promise.all(Array.from({ length: AT_ONCE }, async () => {
        while (next < coords.length) {
          const i = next++, [ix, iz] = coords[i];
          try { got[i] = await read(`/chunk?ix=${ix}&iz=${iz}&digest=${marks[`${ix}_${iz}`] || ''}`); } catch (e) { failed++; }
        }
      }));
      if (coords.length && failed === coords.length) throw new Error('The PC is not answering');
      const here = got.filter((c) => c && c.ok);
      return { ok: true, chunks: here.filter((c) => !c.unchanged), unchanged: here.filter((c) => c.unchanged).map((c) => c.chunk_key), map_ready: false };
    }
    return async (path, body) => {
      const p = String(path).split('?')[0];
      if (!body && (p === '/api/world/state' || p === '/api/office')) return state();
      if (p === '/api/world-hub/chunk-batch') return blocks(body || {});
      return { ...VIEW_ONLY };
    };
  }

  if (typeof module !== 'undefined' && module.exports) { module.exports = { makeApi }; return; }

  const $ = (id) => document.getElementById(id);
  async function read(path) {
    const r = await fetch(path);
    if (!r.ok) { const e = new Error('The PC is not answering'); say(''); throw e; }
    return r.json();
  }
  let toastTimer = 0, lastHeard = 0, place = '';
  function toast(msg) {
    const t = $('toast'); t.textContent = msg; t.hidden = false;
    clearTimeout(toastTimer); toastTimer = setTimeout(() => { t.hidden = true; }, 3500);
  }
  function say(text) { if ($('said').textContent !== text && text) $('said').textContent = text; }
  const api = makeApi(read, (r) => {
    lastHeard = Date.now();
    const at = r.world && r.world.geo_anchor;
    if (at && at.city) place = at.city.split(',').slice(0, 1).concat(at.city.split(',').slice(-2, -1)).join(',');
    say(place ? `${place} · view only` : 'View only');
  });
  setInterval(() => { if (lastHeard && Date.now() - lastHeard > 15000) say('The main PC is not answering. This is the last it sent.'); }, 3000);

  window.CBM = { h, api, toast, registerMode() {}, setMode() {}, sharpLeast: 0.5 };   // (a small machine: the town may be drawn at half the screen's dots; words stay sharp)
  // keys that open things only the PC can do (talk, interact, wardrobe)
  window.addEventListener('keydown', (e) => { if (['t', 'f', 'o'].includes(e.key.toLowerCase())) e.stopImmediatePropagation(); });
  $('back').onclick = () => { location.href = 'http://127.0.0.1:8145/'; };

  window.addEventListener('DOMContentLoaded', async () => {
    const W = window.CBMWorld;
    if (!W) { say('This browser cannot draw the 3D world.'); return; }
    let first = null;
    while (!first) {
      try { first = await api('/api/world/state'); } catch (e) { say('The main PC is not answering. Trying again…'); await new Promise((ok) => setTimeout(ok, 4000)); }
    }
    const stage = W.mount(first), top = stage.firstElementChild;
    top.classList.add('view-hide');                            // the PC's own bar: this page has a shorter one
    const button = (test) => [...top.querySelectorAll('button')].find(test);
    const camera = top.querySelector('button'), grid = button((b) => /grid/i.test(b.title));
    $('camera').onclick = () => { camera.click(); $('camera').textContent = `Camera ${camera.textContent.trim()}`; };
    if (grid) $('grid').onclick = () => { grid.click(); $('grid').setAttribute('aria-pressed', String($('grid').getAttribute('aria-pressed') !== 'true')); };
    else $('grid').hidden = true;
    [...stage.querySelectorAll('button')].filter((b) => ['💬', '✨', '💬 Talk'].includes(b.textContent.trim())).forEach((b) => b.classList.add('view-hide'));
    [...stage.lastElementChild.children].filter((d) => d.querySelector('select')).forEach((d) => d.classList.add('view-hide'));   // furnishing a room
    $('world').append(stage);
  });
})();

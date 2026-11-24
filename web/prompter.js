// Full-screen teleprompter, served by the manager so it opens on every route the dashboard does. It asks the studio
// for the director's state once a second through /api/studio/call (the studio's own prompter page needs a socket to
// the studio's port). Same keys as that page: space or → next, ← prev, m mark, r record, f mirror, t transcript;
// a tap on the right or left part of the screen moves a beat.
(() => {
  'use strict';
  const $ = (s) => document.querySelector(s);
  const POLL_MS = 1000;
  let st = null, seenAt = 0, sending = false, lost = 0, note = '', noteUntil = 0;

  async function studio(path, body) {
    const r = body === undefined
      ? await fetch('/api/studio/call?path=' + encodeURIComponent(path), { cache: 'no-store' })
      : await fetch('/api/studio/call', { method: 'POST', headers: { 'X-CBM': '1', 'Content-Type': 'application/json' },
        body: JSON.stringify({ path, method: 'POST', body }) });
    let j = null;
    try { j = await r.json(); } catch (e) { /* not JSON */ }
    if (!r.ok) throw Object.assign(new Error((j && j.error) || 'HTTP ' + r.status), { status: r.status });
    return j || {};
  }

  const fmt = (s) => Math.floor(s / 60) + ':' + String(Math.floor(s % 60)).padStart(2, '0');
  const isState = (x) => !!x && typeof x === 'object' && Array.isArray(x.beats);

  // What the screen shows for a director state; kept apart from the page so it can be tested.
  function view(d, elapsedExtra) {
    const beats = d.beats || [], i = d.current_beat || 0, b = d.beat || beats[i] || null, nb = beats[i + 1];
    const tx = Array.isArray(d.transcript) && d.transcript.length ? d.transcript[d.transcript.length - 1] : null;
    return {
      episode: d.episode ? 'episode ' + d.episode : 'no episode',
      title: b ? 'beat ' + (i + 1) + '/' + beats.length + ' · ' + (b.title || '') + ' · ' + (b.shot || '') : '',
      current: b ? (b.prompt || '') : 'no plan loaded',
      next: nb ? 'next: ' + (nb.title || '') : (b ? 'last beat' : ''),
      rec: d.recording ? 'REC ' + fmt((d.recording.elapsed_s || 0) + (elapsedExtra || 0)) : '',
      heard: tx ? String(tx.text || '') : '',
    };
  }

  function render() {
    if (!st) return;
    const v = view(st, (Date.now() - seenAt) / 1000);
    $('#ep').textContent = Date.now() < noteUntil ? note : (lost > 2 ? 'studio not answering…' : v.episode);
    $('#ep').className = lost > 2 || Date.now() < noteUntil ? 'warn' : '';
    $('#title').textContent = v.title;
    $('#cur').textContent = v.current;
    $('#next').textContent = v.next;
    $('#tx').textContent = v.heard;
    const rec = $('#rec');
    if (rec.dataset.t !== v.rec) {
      rec.dataset.t = v.rec;
      rec.textContent = '';
      if (v.rec) {
        const wrap = document.createElement('span'), dot = document.createElement('span');
        wrap.className = 'rec'; dot.className = 'dot';
        wrap.append(dot, v.rec);
        rec.append(wrap);
      }
    }
  }

  const take = (d) => { st = d; seenAt = Date.now(); lost = 0; render(); };
  const say = (text) => { note = text; noteUntil = Date.now() + 2500; render(); };

  async function poll() {
    if (document.hidden || sending) return;
    try {
      const d = await studio('/api/director');
      if (isState(d) && !sending) take(d);
    } catch (e) {
      lost += 1;
      if (!st) $('#cur').textContent = e.status === 401 || e.status === 403 ? 'Not signed in: open the dashboard first.'
        : 'The studio is not answering.';
      else render();
    }
  }

  async function send(path, body, done) {
    if (sending) return;
    sending = true;
    try {
      const out = await studio(path, body);
      if (isState(out)) take(out);
      if (done) say(done);
    } catch (e) { say(e.message || 'failed'); }
    sending = false;
    poll();
  }

  const next = () => send('/api/director/beat', { delta: 1, origin: 'prompter' });
  const prev = () => send('/api/director/beat', { delta: -1, origin: 'prompter' });
  const mark = () => send('/api/director/mark', { kind: 'mark', text: '', origin: 'prompter' }, 'marked');
  const rec = () => send('/api/director/record', { action: st && st.recording ? 'stop' : 'start', origin: 'prompter' });
  const mirror = () => document.body.classList.toggle('mirror');
  const transcript = () => document.body.classList.toggle('show-tx');

  if (typeof module !== 'undefined' && module.exports) { module.exports = { view, fmt, isState }; return; }

  document.addEventListener('keydown', (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.key === ' ' || e.key === 'ArrowRight') { e.preventDefault(); next(); }
    else if (e.key === 'ArrowLeft') prev();
    else if (e.key === 'm') mark();
    else if (e.key === 'r') rec();
    else if (e.key === 'f') mirror();
    else if (e.key === 't') transcript();
  });
  document.addEventListener('click', (e) => {
    if (e.target.closest('.top')) return;
    if (e.clientX > innerWidth * 0.6) next();
    else if (e.clientX < innerWidth * 0.4) prev();
  });
  // A pressed button gives the keyboard back, so space is always "next" and never a second press of the button.
  const button = (id, fn) => { $(id).onclick = (e) => { e.currentTarget.blur(); fn(); }; };
  button('#mark', mark); button('#flip', mirror); button('#txb', transcript);
  // Opened in the same window (the phone app does that): offer the way back.
  if (history.length > 1) { $('#back').hidden = false; $('#back').onclick = () => history.back(); }

  // Keep the screen on while the prompter is up, where the browser allows it (https pages).
  let lock = null;
  const awake = async () => {
    try { if (navigator.wakeLock && !document.hidden) lock = await navigator.wakeLock.request('screen'); } catch (e) { lock = null; }
  };
  document.addEventListener('visibilitychange', () => { if (!document.hidden) { awake(); poll(); } });
  awake();

  poll();
  setInterval(poll, POLL_MS);
  setInterval(() => { if (st && (st.recording || Date.now() < noteUntil + 1000)) render(); }, 500);
})();

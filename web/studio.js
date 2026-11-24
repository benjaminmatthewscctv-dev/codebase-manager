// Studio tab: the Scrapwired Studio console, with the studio's own five views (Live, Plan, Takes, Editor, Devices).
// JSON calls go through /api/studio/call; raw bodies (the WHEP offer, a file uploaded as a take) through
// /api/studio/raw; take files, proxies, renders, the prompter and HLS are loaded straight from the studio's port.
(() => {
  const { h } = CBM;
  // DOM methods turn a null argument into the text "null"; drop empty children first.
  const put = (el, ...kids) => el.replaceChildren(...kids.flat(Infinity).filter((k) => k != null && k !== false));
  const VIEWS = [['live', 'LIVE'], ['plan', 'PLAN'], ['takes', 'TAKES'], ['editor', 'EDITOR'], ['devices', 'DEVICES']];
  const SHOTS = ['a-cam', 'bench', 'pov', 'phone', 'screen', 'broll'];
  const STYLES = [['build', 'build / install'], ['teardown', 'teardown / reverse engineering'],
    ['challenge', 'BLE takeover challenge'], ['update', 'project update']];
  const T = { st: null, dir: null, ep: undefined, full: null, sources: null, srcHold: 0, obsOver: null,
              takes: [], jobs: [], episodes: null, markers: [], tx: [], txLive: false,
              cut: null, cutVer: 0, cutDirty: false, meta: null, planNotes: null, planEditing: false,
              selTake: null, selJob: null, proxySrc: null, upState: '',
              wsOk: false, whepEver: false, busy: {}, lastSlow: 0, recAt: 0, view: 'live', focus: null, blurAt: 0 };
  const els = {}, V = {}, sigs = new WeakMap(), tiles = new Map();
  let sock = null, retry = 0, takeTimer = 0, built = false;

  const enc = encodeURIComponent;
  const call = (path, method, body) => CBM.api('/api/studio/call', { path, method: method || 'POST', body: body || {} });
  const get = (path) => CBM.api('/api/studio/call?path=' + enc(path));
  // One JSON line naming the studio route and content type, then the body itself.
  const rawPost = (path, type, body) => fetch('/api/studio/raw', { method: 'POST',
    headers: { 'X-CBM': '1', 'Content-Type': 'application/octet-stream' },
    body: new Blob([JSON.stringify({ path, type }) + '\n', body]) });
  const alive = () => !!(els.main && els.main.isConnected);
  const online = () => !!(T.st && T.st.online);
  const port = () => {
    const st = T.st || {};
    if (st.port) return st.port;
    try { return +new URL(st.url).port || 8200; } catch (e) { return 8200; }
  };
  // Videos and downloads come through the manager, which passes them on as they arrive: the same address and
  // sign-in as this page, so they also load on the home-network and internet routes.
  const mediaUrl = (path, tag) => '/api/studio/media?path=' + enc(path) + (tag ? '&v=' + enc(tag) : '');
  // The studio's own console is on its own port, in plain http: reachable from this PC and over Tailscale only.
  const own = (path) => 'http://' + location.hostname + ':' + port() + path;
  const ownReachable = () => location.protocol === 'http:';
  // A file of any size, sent straight through the manager to the studio (cbm/studio.py, _upload).
  const sendFile = (query, file, onProgress) => new Promise((done, fail) => {
    const x = new XMLHttpRequest();
    x.open('POST', '/api/studio/upload?' + query);
    x.setRequestHeader('X-CBM', '1');
    x.setRequestHeader('Content-Type', file.type || 'application/octet-stream');
    x.upload.onprogress = (e) => { if (e.lengthComputable) onProgress(e.loaded, e.total); };
    x.onload = () => {
      let j = {};
      try { j = JSON.parse(x.responseText); } catch (e) { /* not JSON */ }
      done({ ok: x.status >= 200 && x.status < 300, status: x.status, json: j });
    };
    x.onerror = () => fail(new Error('the connection was lost'));
    x.onabort = () => fail(new Error('stopped'));
    x.send(file);
  });

  // Rebuild part of the page only when the data it shows has changed, so taps and scrolling survive the 3 s poll.
  function region(el, key, build) {
    const s = typeof key === 'string' ? key : JSON.stringify(key);
    if (sigs.get(el) === s) return false;
    sigs.set(el, s);
    put(el, build());
    return true;
  }

  async function act(key, fn, okMsg) {
    if (T.busy[key]) return undefined;
    T.busy[key] = true; draw();
    try {
      const r = await fn();
      if (okMsg) CBM.toast(typeof okMsg === 'function' ? okMsg(r) : okMsg);
      await refresh(true);
      return r;
    } catch (e) { CBM.toast('Studio: ' + (e.message || e)); return undefined; }
    finally { delete T.busy[key]; draw(); }
  }

  // ---- formatting
  const fmtT = (s) => (s == null ? '' : Math.floor(s / 60) + ':' + String(Math.floor(s % 60)).padStart(2, '0'));
  const fmtB = (b) => (b == null ? '' : b > 1e9 ? (b / 1e9).toFixed(2) + ' GB' : (b / 1e6).toFixed(1) + ' MB');
  const clock = (t) => (t ? new Date(t * 1000).toLocaleTimeString() : '');
  const since = (s) => {
    if (s == null || isNaN(s)) return '';
    s = Math.max(0, Math.round(s));
    if (s < 120) return s + 's ago';
    if (s < 5400) return Math.round(s / 60) + ' min ago';
    if (s < 129600) return Math.round(s / 3600) + ' h ago';
    return Math.round(s / 86400) + ' days ago';
  };
  const fileOf = (p) => String(p || '').split(/[\\/]/).pop();
  const card = (title, extras, ...kids) => h('div', { class: 'st-box' },
    h('div', { class: 'st-sec' }, h('span', { text: title }), extras ? h('span', { class: 'st-row st-wrap st-extras' }, extras) : null), kids);
  const chk = (input, label) => h('label', { class: 'st-chk' }, input, ' ' + label);
  const chip = (name, ok, detail, off) => h('span', { class: 'st-chip ' + (off ? 'off' : ok ? 'ok' : 'bad'), title: detail || '' }, h('i'), name);
  const okText = (ok, text) => h('span', { class: ok ? 'st-ok' : 'st-bad', text });

  // ---- data
  function resetEpisode() {
    T.takes = []; T.jobs = []; T.markers = []; T.tx = []; T.txLive = false;
    T.cut = null; T.cutVer++; T.cutDirty = false; T.meta = null; T.planNotes = null; T.planEditing = false;
    T.selTake = null; T.selJob = null; T.lastSlow = 0;
    if (els.takeVideo) { els.takeVideo.removeAttribute('src'); els.takeVideo.load(); }
  }

  function setDir(d) {
    if (!d || typeof d !== 'object') return;
    T.dir = d;
    T.recAt = d.recording ? performance.now() : 0;
    const ep = d.episode || null;
    if (ep !== T.ep) { if (T.ep !== undefined) resetEpisode(); T.ep = ep; }
  }

  // st: the studio's /api/status payload. live: it came from the studio's websocket just now.
  function applyFull(st, live) {
    if (!st || typeof st !== 'object') return;
    T.full = st;
    if ((live || !T.wsOk) && Date.now() > T.srcHold && Array.isArray(st.sources)) T.sources = st.sources;
    if (live) setDir(st.director);
  }

  // The manager keeps the studio's last status; a manager not yet restarted with this module's server side has
  // no copy, so ask the studio itself (slower: it probes OBS and the AI services).
  const loadFull = () => CBM.api('/api/studio/status').then((r) => r.studio || get('/api/status'))
    .then((st) => applyFull(st, false)).catch(() => {});
  const loadMarkers = () => get('/api/director/markers').then((r) => { T.markers = r.markers || []; }).catch(() => {});
  const loadEpisodes = () => get('/api/episodes').then((r) => { T.episodes = r.episodes || []; }).catch(() => {});
  const loadTakes = () => get('/api/takes?trashed=' + (els.trashed && els.trashed.checked ? 1 : 0))
    .then((r) => { T.takes = r.takes || []; }).catch(() => {});
  function loadPlanNotes() {
    const ep = T.ep;
    if (!ep) { T.planNotes = null; return Promise.resolve(); }
    return get('/api/episodes/' + enc(ep) + '/plan').then((r) => { if (T.ep === ep) T.planNotes = r; }).catch(() => {});
  }
  function loadJobs() {
    const ep = T.ep;
    if (!ep) { T.jobs = []; return Promise.resolve(); }
    return get('/api/jobs?episode=' + enc(ep)).then((r) => { if (T.ep === ep) T.jobs = r.jobs || []; }).catch(() => {});
  }
  function loadCut() {
    const ep = T.ep;
    if (!ep || T.cutDirty) return Promise.resolve();
    return get('/api/editor/cut?episode=' + enc(ep)).then((r) => {
      if (T.ep !== ep || T.cutDirty || JSON.stringify(r) === JSON.stringify(T.cut)) return;
      T.cut = r; T.cutVer++;
    }).catch(() => {});
  }
  function loadMeta() {
    const ep = T.ep;
    if (!ep) return Promise.resolve();
    return get('/api/editor/metadata?episode=' + enc(ep)).then((r) => { if (T.ep === ep) T.meta = r; }).catch(() => {});
  }

  async function refresh(all) {
    if (!online()) return;
    const jobs = [get('/api/director').then(setDir).catch(() => {})];
    if (all || Date.now() - T.lastSlow > 6000) {
      T.lastSlow = Date.now();
      jobs.push(loadFull());
      if (T.view === 'live') jobs.push(loadMarkers());
      if (T.view === 'plan') jobs.push(loadEpisodes(), loadPlanNotes());
      if (T.view === 'takes') jobs.push(loadTakes());
      if (T.view === 'editor') jobs.push(loadJobs(), loadCut(), loadMeta());
    }
    await Promise.all(jobs);
    draw();
  }

  // ---- the studio's websocket, used directly on the PC itself; other devices poll through the proxy
  function closeSocket() {
    const s = sock;
    sock = null; T.wsOk = false;
    if (s) { s.onclose = null; try { s.close(); } catch (e) { /* already closed */ } }
  }

  function openSocket() {
    if (!['127.0.0.1', 'localhost'].includes(location.hostname) || !window.WebSocket || sock) return;
    let s;
    try { s = new WebSocket('ws://' + location.hostname + ':' + port() + '/ws'); } catch (e) { return; }
    sock = s;
    s.onopen = () => { T.wsOk = true; retry = 0; draw(); };
    s.onmessage = (ev) => {
      let m; try { m = JSON.parse(ev.data); } catch (e) { return; }
      if (!m || typeof m !== 'object') return;
      if (m.type === 'hello') applyFull(m.status, true);
      else if (m.type === 'director') setDir(m.state);
      else if (m.type === 'transcript' && m.entry) { T.tx.push(m.entry); if (T.tx.length > 60) T.tx.splice(0, T.tx.length - 60); T.txLive = true; }
      else if (m.type === 'sources' && Array.isArray(m.sources)) { T.sources = m.sources; T.srcHold = 0; }
      else if (m.type === 'marker') { loadMarkers().then(draw); return; }
      else if (m.type === 'job' && m.job) {
        if (m.job.episode !== T.ep) return;
        const i = T.jobs.findIndex((j) => j.id === m.job.id);
        if (i >= 0) T.jobs[i] = m.job; else T.jobs.unshift(m.job);
        if (m.job.status === 'done' || m.job.status === 'error') Promise.all([loadCut(), loadMeta()]).then(draw);
      } else if (m.type === 'take') { clearTimeout(takeTimer); takeTimer = setTimeout(() => loadTakes().then(draw), 400); return; }
      else if (m.type === 'device' && m.device && T.full) {
        const list = (T.full.devices = T.full.devices || []);
        const i = list.findIndex((x) => x.id === m.device.id);
        if (i >= 0) list[i] = m.device; else list.push(m.device);
      } else return;
      draw();
    };
    s.onclose = () => {
      if (sock === s) { sock = null; T.wsOk = false; }
      draw();
      if (alive()) setTimeout(() => { if (alive() && online() && !sock) openSocket(); }, Math.min(30000, 2000 * (++retry)));
    };
    s.onerror = () => { try { s.close(); } catch (e) { /* ignore */ } };
  }

  // ---- header
  function svc() {
    const s = (T.st && T.st.services) || {};
    const o = s.obs || {};
    return [
      chip('MediaMTX', s.mediamtx && s.mediamtx.ok, s.mediamtx && s.mediamtx.live && s.mediamtx.live.length ? 'live: ' + s.mediamtx.live.join(', ') : 'no live sources'),
      chip('OBS', o.connected, o.error || o.scene || '', o.enabled === false),
      chip('LLM', s.llm && s.llm.ok, (s.llm && (s.llm.model || s.llm.error)) || ''),
      chip('STT', s.stt && s.stt.ok, (s.stt && (s.stt.model || s.stt.error)) || ''),
    ];
  }

  async function startStudio() {
    T.busy.start = true; draw();
    try {
      const r = await CBM.api('/api/studio/start', {});
      CBM.toast(r.message || 'Starting the studio...');
    } catch (e) { CBM.toast('Studio: ' + (e.message || e)); }
    setTimeout(() => { delete T.busy.start; draw(); }, 8000);
  }

  function drawHead() {
    const st = T.st, on = online(), d = T.dir || {}, f = T.full || {};
    region(els.head, [on, !!st, st && st.error, st && st.services, T.wsOk, !!T.busy.start, d.episode, f.disk, f.public_host, f.port], () => {
      const kids = [
        h('span', { class: 'st-state ' + (on ? 'on' : 'off'), text: on ? 'Studio online' : 'Studio offline' }),
        on ? svc() : null,
        T.wsOk ? h('span', { class: 'st-live', text: 'live' }) : null,
        on ? h('span', { class: 'chip', text: d.episode ? 'episode: ' + d.episode : 'no episode' }) : null,
        on && f.disk && f.disk.free_gb ? h('span', { class: 'chip', text: 'D: ' + f.disk.free_gb + ' GB free' }) : null,
        on && f.public_host ? h('span', { class: 'sub', text: f.public_host + ':' + (f.port || port()) }) : null,
      ];
      if (st && !on) {
        kids.push(h('button', { class: 'st-btn primary', text: 'Start studio', disabled: T.busy.start ? true : null, onclick: startStudio }));
        kids.push(h('div', { class: 'st-cmd' }, h('span', { class: 'sub', text: st.error ? 'Not reachable: ' + st.error : 'Not reachable.' }),
          h('code', { text: 'powershell -ExecutionPolicy Bypass -File "D:\\salavage\\scrapwired-studio\\scripts\\run.ps1"' })));
      } else if (!st) kids.push(h('span', { class: 'sub', text: 'Waiting for status...' }));
      return kids;
    });
    els.bar.querySelectorAll('button').forEach((b) => b.classList.toggle('on', b.dataset.v === T.view));
  }

  // ---- LIVE: multiview. WHEP straight into a <video>, reconnecting on drop; or MediaMTX's own HLS page in a frame.
  async function startWhep(video, name, conn) {
    const pc = new RTCPeerConnection();
    video._pc = pc;
    let retried = false;
    const say = (t) => { if (video._pc === pc) conn.textContent = t; };
    say(' · connecting');
    pc.addTransceiver('video', { direction: 'recvonly' });
    pc.addTransceiver('audio', { direction: 'recvonly' });
    pc.ontrack = (e) => {
      const st = e.streams && e.streams[0];
      if (st) { if (video.srcObject !== st) video.srcObject = st; }
      else { if (!video.srcObject) video.srcObject = new MediaStream(); video.srcObject.addTrack(e.track); }
      video.play().catch(() => {});
    };
    let slow = 0;
    const again = (noPath) => {    // noPath: the offer was answered but no connection followed
      if (retried || video._pc !== pc) return;
      retried = true;
      clearTimeout(slow);
      try { pc.close(); } catch (e) { /* already closed */ }
      if (noPath === true && whepFailed()) return;
      say(' · reconnecting');
      setTimeout(() => {
        if (video._pc !== pc) return;
        if (video.isConnected) startWhep(video, name, conn).catch(() => {});
        else video._dead = true; // the tab was left; the tile is rebuilt when it shows again
      }, 2500);
    };
    try {
      await pc.setLocalDescription(await pc.createOffer());
      await new Promise((done) => {
        if (pc.iceGatheringState === 'complete') { done(); return; }
        const t = setTimeout(done, 1500);
        pc.addEventListener('icegatheringstatechange', () => { if (pc.iceGatheringState === 'complete') { clearTimeout(t); done(); } });
      });
      const res = await rawPost('/api/whep/' + enc(name), 'application/sdp', pc.localDescription.sdp);
      if (!res.ok) throw new Error('WHEP ' + res.status);
      await pc.setRemoteDescription({ type: 'answer', sdp: await res.text() });
      const up = () => { T.whepEver = true; clearTimeout(slow); say(''); };
      pc.onconnectionstatechange = () => {
        if (pc.connectionState === 'connected') up();
        if (['failed', 'disconnected', 'closed'].includes(pc.connectionState)) again(pc.connectionState === 'failed');
      };
      if (pc.connectionState === 'connected') up();
      else slow = setTimeout(() => again(true), 9000); // the browser itself takes far longer to give up
    } catch (e) { console.warn('whep', name, e); again(); }
  }

  // The stream server's own HLS player page for one source, through the manager (see cbm/studio.py, _hls).
  const hlsPage = (name) => (/^[A-Za-z0-9_-]{1,64}$/.test(name) ? '/api/studio/hls/' + name + '/?cookieCheck=1' : null);

  // WebRTC needs a direct path between this device and the stream server, which the internet route does not give.
  // When it has never connected on this page, the live view changes to HLS by itself.
  function whepFailed() {
    if (T.whepEver || els.hls.checked) return false;
    els.hls.checked = true;
    CBM.toast('Live view changed to HLS: WebRTC could not connect from here');
    stopMultiview(); drawMultiview();
    return true;
  }

  function makeTile(s, hls) {
    const u = s.urls || {}, conn = h('span', { class: 'st-conn' });
    let media, vid = null;
    if (!s.live) media = h('div', { class: 'st-camoff' }, 'publish to', h('code', { text: u.publish_srt || '' }));
    else if (hls) {
      const src = hlsPage(s.name);
      media = src ? h('iframe', { src, allow: 'autoplay; fullscreen', title: s.name }) : h('div', { class: 'st-camoff', text: 'this stream name cannot be played over HLS' });
    } else if (!window.RTCPeerConnection) media = h('div', { class: 'st-camoff', text: 'This browser has no WebRTC: tick "HLS instead of WebRTC".' });
    else if (!/^[A-Za-z0-9_-]+$/.test(s.name)) media = h('div', { class: 'st-camoff', text: 'this stream name cannot be played over WHEP' });
    else {
      vid = h('video', { autoplay: true, playsinline: true, title: s.name });
      vid.muted = true; // the attribute alone does not mute a script-created element, and autoplay needs it
      vid.addEventListener('playing', () => { if (conn.textContent === ' · connecting') conn.textContent = ''; });
      media = vid;
    }
    const el = h('div', { class: 'st-cam' + (s.live ? '' : ' dead') }, media,
      h('span', { class: 'st-lbl' + (s.live ? ' live' : '') }, (s.label || s.name) + ' ',
        s.label && s.label !== s.name ? h('span', { class: 'st-camname', text: '(' + s.name + ') ' }) : null,
        s.live ? '● LIVE' : 'offline', conn));
    if (vid) startWhep(vid, s.name, conn).catch(() => {});
    return { el, vid };
  }

  function closeTile(t) {
    if (t.vid) {
      const pc = t.vid._pc;
      t.vid._pc = null;
      try { if (pc) pc.close(); } catch (e) { /* already closed */ }
      t.vid.srcObject = null;
    }
    t.el.remove();
  }

  function stopMultiview() { tiles.forEach(closeTile); tiles.clear(); }

  function drawMultiview() {
    const on = online();
    const srcs = on && T.sources ? T.sources.filter((s) => s && s.name && s.kind !== 'local') : [];
    const note = !on ? 'studio offline' : !T.sources ? 'loading sources…' : !srcs.length ? 'no sources configured' : '';
    els.mvNote.textContent = note; els.mvNote.hidden = !note;
    const want = new Set(srcs.map((s) => s.name));
    tiles.forEach((t, name) => { if (!want.has(name)) { closeTile(t); tiles.delete(name); } });
    const hls = els.hls.checked;
    const order = srcs.map((s) => {
      const u = s.urls || {};
      const sig = [hls ? 'h' : 'w', s.live ? 1 : 0, s.label, port(), u.publish_srt, u.read_hls].join('|');
      let t = tiles.get(s.name);
      if (!t || t.sig !== sig || (t.vid && t.vid._dead)) {
        if (t) closeTile(t);
        t = makeTile(s, hls); t.sig = sig; tiles.set(s.name, t);
      }
      return t.el;
    });
    // Only one tile is rebuilt when one source changes; the others keep playing.
    order.forEach((el, i) => { if (els.mv.children[i] !== el) els.mv.insertBefore(el, els.mv.children[i] || null); });
  }

  function refreshSources() {
    act('src', async () => {
      const r = await get('/api/sources');
      T.sources = r.sources || []; T.srcHold = Date.now() + 8000;
      stopMultiview(); // like the original's refresh: every live tile reconnects
    });
  }

  // ---- LIVE: director
  const beat = (delta) => act('beat', () => call('/api/director/beat', 'POST', { delta }));
  const gotoBeat = (index) => act('beat', () => call('/api/director/beat', 'POST', { index }));
  const mark = (kind, text) => act('mk' + kind, () => call('/api/director/mark', 'POST', { kind, text: text || '' }), kind + ' marked');
  function toggleRec() {
    const rec = !!(T.dir && T.dir.recording);
    act('rec', () => call('/api/director/record', 'POST', { action: rec ? 'stop' : 'start' }));
  }
  function markNote() {
    const v = els.note.value.trim();
    if (!v) { els.note.focus(); return; }
    act('mknote', async () => { await call('/api/director/mark', 'POST', { kind: 'note', text: v }); els.note.value = ''; }, 'note marked');
  }

  function drawRecState() {
    const r = T.dir && T.dir.recording;
    let text = 'idle';
    if (r) {
      const el = (r.elapsed_s || 0) + (T.recAt ? (performance.now() - T.recAt) / 1000 : 0);
      text = 'REC ' + fmtT(el) + ' · ' + (r.sources || []).join(', ') + (r.obs ? ' + OBS' : '');
    }
    if (els.recState.textContent !== text) els.recState.textContent = text;
    els.recState.className = 'st-recstate' + (r ? ' on' : '');
  }

  function buildLive() {
    els.hls = h('input', { type: 'checkbox', onchange: () => { stopMultiview(); drawMultiview(); } });
    els.mv = h('div', { class: 'st-mv' });
    els.mvNote = h('div', { class: 'sub' });
    els.mvRefresh = h('button', { class: 'st-btn sm', text: 'refresh', onclick: refreshSources });
    els.auto = h('input', { type: 'checkbox', onchange: (e) => { const v = e.target.checked; act('auto', () => call('/api/director/auto_advance', 'POST', { enabled: v })); } });
    els.prompterLink = h('a', { class: 'st-btn sm st-a', target: '_blank', rel: 'noopener', text: 'full-screen prompter' });
    els.prompter = h('div', { class: 'st-prompter' });
    els.prev = h('button', { class: 'st-btn', text: '◀ prev', onclick: () => beat(-1) });
    els.next = h('button', { class: 'st-btn primary', text: 'next beat ▶', onclick: () => beat(1) });
    els.beats = h('div', { class: 'st-strip' });
    els.recState = h('span', { class: 'st-recstate', text: 'idle' });
    els.rec = h('button', { class: 'st-big rec', text: '● REC', onclick: toggleRec });
    const mk = (label, kind, big) => h('button', { class: big ? 'st-big' : 'st-btn', text: label, onclick: () => mark(kind) });
    els.marks = [mk('★ mark', 'mark', true), mk('✗ bad', 'bad', true), mk('✓ good', 'good'), mk('✂ cut', 'cut')];
    els.note = h('input', { class: 'st-in', placeholder: 'note for this moment', maxlength: 300,
      onkeydown: (e) => { if (e.key === 'Enter') markNote(); } });
    els.noteBtn = h('button', { class: 'st-btn', text: 'note…', onclick: markNote });
    els.framing = h('div', { class: 'st-framing' });
    els.dirErr = h('div', { class: 'err', hidden: true });
    els.transcript = h('div', { class: 'st-transcript' });
    els.markers = h('div', { class: 'st-markers' });
    V.live = {
      main: h('div', { class: 'st-col' },
        card('Multiview', [els.mvRefresh, chk(els.hls, 'HLS instead of WebRTC')], els.mvNote, els.mv),
        card('Teleprompter', [chk(els.auto, 'auto-advance'), els.prompterLink], els.prompter,
          h('div', { class: 'st-row st-wrap' }, els.prev, els.next, els.beats))),
      side: h('div', { class: 'st-col' },
        card('Record', [els.recState],
          h('div', { class: 'st-row st-wrap st-recrow' }, els.rec, els.marks),
          h('div', { class: 'st-row' }, els.note, els.noteBtn),
          h('div', { class: 'sub', text: 'Voice on the primary mic: “studio mark that”, “studio bad take”, “studio next beat”, “studio cut”, “studio action”.' }),
          els.framing, els.dirErr),
        card('Live transcript', null, els.transcript),
        card('Markers', null, els.markers)),
    };
  }

  function drawLive() {
    const d = T.dir || {}, on = online(), dis = !on || !d.episode, beats = d.beats || [], rec = d.recording;
    drawMultiview();
    els.mvRefresh.disabled = !on || !!T.busy.src;
    els.prompterLink.href = '/prompter.html';
    if (!T.busy.auto) els.auto.checked = !!d.auto_advance;
    els.auto.disabled = !on;
    const b = d.beat, nb = beats[(d.current_beat || 0) + 1];
    region(els.prompter, [d.current_beat, beats.length, b, nb && [nb.title, nb.prompt]], () => (b ? [
      h('div', { class: 'st-ptitle' }, 'beat ' + ((d.current_beat || 0) + 1) + '/' + beats.length + ' · ' + (b.title || '') + ' · ', h('span', { class: 'sub', text: b.shot || '' })),
      h('div', { class: 'st-pcur', text: b.prompt || '' }),
      nb ? h('div', { class: 'st-pnext', text: 'next: ' + (nb.title || '') + ' — ' + String(nb.prompt || '').slice(0, 160) + '…' }) : null,
    ] : h('div', { class: 'st-ptitle', text: 'no plan yet — PLAN tab' })));
    region(els.beats, [d.coverage, d.current_beat, beats.map((x) => x.title), dis], () => (d.coverage || []).map((c) => h('button', {
      class: 'st-beatno' + (c.beat === d.current_beat ? ' cur' : '') + (c.covered ? ' cov' : '') + (c.marked ? ' mark' : ''),
      title: ((beats[c.beat] || {}).title || '') + ' · ' + c.takes + ' takes', text: String(c.beat + 1),
      disabled: dis ? true : null, onclick: () => gotoBeat(c.beat) })));
    els.prev.disabled = els.next.disabled = dis || !beats.length;
    els.rec.textContent = rec ? '■ STOP' : '● REC';
    els.rec.className = 'st-big ' + (rec ? 'stop' : 'rec');
    els.rec.disabled = dis || !!T.busy.rec;
    els.marks.forEach((m) => { m.disabled = dis; });
    els.note.disabled = els.noteBtn.disabled = dis;
    drawRecState();
    region(els.framing, d.framing || {}, () => Object.entries(d.framing || {}).map(([k, v]) => h('div', {}, h('b', { text: k }), ': ',
      okText(v && v.ok, v && v.ok ? 'framing ok' : (v && v.issue) || 'check framing'), v && v.suggest ? ' · ' + v.suggest : '')));
    els.dirErr.textContent = d.error || ''; els.dirErr.hidden = !d.error;
    const tx = T.txLive ? T.tx : (d.transcript || []);
    if (region(els.transcript, tx.map((e) => [e.t, e.text]), () => (tx.length ? tx.map((e) => h('div', {}, h('span', { class: 'st-t', text: clock(e.t) }), e.text || ''))
      : h('div', { class: 'sub', text: 'waiting for the mic stream…' })))) els.transcript.scrollTop = els.transcript.scrollHeight;
    const ms = T.markers.slice(-25).reverse();
    region(els.markers, ms, () => (ms.length ? ms.map((m) => h('div', {}, h('span', { class: 'st-t', text: clock(m.t) }), h('b', { text: m.kind || '' }),
      ' b' + ((m.beat == null ? 0 : m.beat) + 1) + (m.offset_s != null ? ' @' + fmtT(m.offset_s) : '') + ' ' + (m.text || '') + ' ',
      h('span', { class: 'sub', text: m.origin || '' }))) : h('span', { class: 'sub', text: 'none yet' })));
  }

  // ---- PLAN
  function newEpisode() {
    const name = els.epNew.value.trim(), topic = els.epTopic.value.trim();
    if (!name) { CBM.toast('give the episode a name'); return; }
    act('newep', async () => {
      await call('/api/episodes', 'POST', topic ? { name, topic } : { name });
      els.epNew.value = ''; els.epTopic.value = '';
    }, 'episode created');
  }

  function genPlan() {
    const idea = els.idea.value.trim();
    if (!idea) { CBM.toast('describe the video first'); return; }
    if (!(T.dir && T.dir.episode)) { CBM.toast('create/select an episode first'); return; }
    act('gen', async () => {
      await call('/api/director/plan', 'POST', { idea, style: els.style.value, beats: parseInt(els.nBeats.value, 10) || null });
      T.planEditing = false;
    }, 'plan ready');
  }

  function renumber() {
    els.planBeats.querySelectorAll('.st-pn').forEach((n, i) => { n.textContent = String(i + 1); });
  }

  function beatCard(b) {
    const shot = b.shot || 'a-cam';
    // a generated plan may name a shot that is not in the list; keep it selectable instead of silently changing it
    const shots = SHOTS.includes(shot) ? SHOTS : [shot].concat(SHOTS);
    const el = h('div', { class: 'st-pbeat' },
      h('div', { class: 'st-row' }, h('b', { class: 'st-pn mono' }),
        h('input', { class: 'st-in st-b-title', value: b.title || '', placeholder: 'title', maxlength: 120 }),
        h('select', { class: 'st-sel st-b-shot' }, shots.map((s) => h('option', { value: s, text: s, selected: s === shot ? true : null }))),
        h('button', { class: 'st-btn sm', text: '✕', title: 'remove this beat', onclick: () => { el.remove(); T.planEditing = true; renumber(); drawPlanHint(); } })),
      h('textarea', { class: 'st-in st-b-prompt', rows: 3, placeholder: 'what to say', maxlength: 1200 }, b.prompt || ''),
      h('input', { class: 'st-in st-b-kw', value: (b.keywords || []).join(', '), placeholder: 'keywords' }));
    el._broll = b.broll || ''; // not editable here; sent back so saving does not erase it
    return el;
  }

  function addBeat() {
    els.planBeats.querySelectorAll('.st-pempty').forEach((n) => n.remove());
    els.planBeats.append(beatCard({}));
    T.planEditing = true; renumber(); drawPlanHint();
  }

  function savePlan() {
    const ep = T.dir && T.dir.episode;
    if (!ep) { CBM.toast('create/select an episode first'); return; }
    // only what was edited here is sent: an untouched (or not yet loaded) list must never replace the plan
    if (!T.planEditing) { CBM.toast('no edits to save'); return; }
    const beats = [...els.planBeats.querySelectorAll('.st-pbeat')].map((c) => ({
      title: c.querySelector('.st-b-title').value, shot: c.querySelector('.st-b-shot').value,
      prompt: c.querySelector('.st-b-prompt').value,
      keywords: c.querySelector('.st-b-kw').value.split(',').map((s) => s.trim()).filter(Boolean), broll: c._broll || '' }));
    act('saveplan', async () => {
      await call('/api/episodes/' + enc(ep) + '/plan', 'PUT', { beats });
      T.planEditing = false;
    }, 'plan saved');
  }

  function drawPlanHint() {
    region(els.planHint, [T.planEditing], () => (T.planEditing ? [h('span', { class: 'st-bad', text: 'unsaved edits' }),
      h('button', { class: 'st-btn sm', text: 'discard edits', onclick: () => { T.planEditing = false; sigs.delete(els.planBeats); draw(); } })] : null));
  }

  function buildPlan() {
    els.epSel = h('select', { class: 'st-sel', onchange: (e) => {
      const v = e.target.value;
      e.target.blur();
      if (v && v !== (T.dir || {}).episode) act('ep', () => call('/api/episodes/select', 'POST', { name: v }));
    } });
    els.epNew = h('input', { class: 'st-in', placeholder: 'new episode name (e.g. bimo-battery)', maxlength: 80,
      onkeydown: (e) => { if (e.key === 'Enter') newEpisode(); } });
    els.epTopic = h('input', { class: 'st-in', placeholder: 'topic (optional)', maxlength: 200 });
    els.epCreate = h('button', { class: 'st-btn', text: 'create', onclick: newEpisode });
    els.idea = h('textarea', { class: 'st-in', rows: 4,
      placeholder: 'What is this video? e.g. Installing the 15 Ah LiFePO4 pack in BiMO, wiring the BMS, first drive test.' });
    els.style = h('select', { class: 'st-sel' }, STYLES.map(([v, t]) => h('option', { value: v, text: t })));
    els.nBeats = h('input', { class: 'st-in st-num', type: 'number', min: 5, max: 20, placeholder: 'beats' });
    els.gen = h('button', { class: 'st-btn primary', text: '✨ generate beats', onclick: genPlan });
    els.savePlan = h('button', { class: 'st-btn', text: 'save edits', onclick: savePlan });
    els.planMeta = h('div', { class: 'sub' });
    els.planNotes = h('div', { class: 'st-notes' });
    els.planBeats = h('div', { class: 'st-pbeats', oninput: () => { if (!T.planEditing) { T.planEditing = true; drawPlanHint(); } } });
    els.planHint = h('span', { class: 'st-row' });
    els.addBeat = h('button', { class: 'st-btn sm', text: '+ beat', onclick: addBeat });
    V.plan = {
      main: h('div', { class: 'st-col' },
        card('Episode', null,
          h('div', { class: 'st-row' }, els.epSel),
          h('div', { class: 'st-row st-wrap' }, els.epNew, els.epTopic, els.epCreate)),
        card('Generate the plan', null, els.idea,
          h('div', { class: 'st-row st-wrap' }, els.style, els.nBeats, els.gen, els.savePlan),
          h('div', { class: 'sub', text: 'Generating replaces the current plan.' }),
          els.planMeta, els.planNotes)),
      side: h('div', { class: 'st-col' },
        card('Beats', [h('span', { class: 'sub', text: 'edit inline, then “save edits”' })], els.planBeats,
          h('div', { class: 'st-row st-wrap' }, els.addBeat, els.planHint))),
    };
  }

  function drawPlanView() {
    const d = T.dir || {}, on = online(), beats = d.beats || [], cur = d.episode || '';
    const eps = T.episodes || (T.full && T.full.episodes) || [];
    if (document.activeElement !== els.epSel) {
      if (region(els.epSel, [eps.map((e) => [e.name, e.status]), cur], () => [
        cur && eps.some((e) => e.name === cur) ? null : h('option', { value: '', text: cur || (eps.length ? 'choose an episode' : 'no episodes yet') }),
        eps.map((e) => h('option', { value: e.name, text: e.name + ' · ' + (e.status || '') })),
      ]) || els.epSel.value !== cur) els.epSel.value = eps.some((e) => e.name === cur) ? cur : '';
    }
    els.epSel.disabled = !on || !!T.busy.ep;
    els.epCreate.disabled = !on || !!T.busy.newep;
    els.gen.disabled = !on || !!T.busy.gen;
    els.gen.textContent = T.busy.gen ? 'thinking…' : '✨ generate beats';
    els.savePlan.disabled = !on || !cur || !!T.busy.saveplan;
    els.addBeat.disabled = !on || !cur;
    els.planMeta.textContent = beats.length ? beats.length + ' beats · topic: ' + (d.topic || '') : cur ? 'no beats yet' : 'create/select an episode first';
    const n = T.planNotes || {};
    region(els.planNotes, [n.title, n.hook, n.thumbnail_ideas, n.description], () => [
      n.title ? h('div', {}, h('b', { text: 'Title ' }), String(n.title)) : null,
      n.hook ? h('div', {}, h('b', { text: 'Hook ' }), String(n.hook)) : null,
      Array.isArray(n.thumbnail_ideas) && n.thumbnail_ideas.length ? h('div', {}, h('b', { text: 'Thumbnail ideas ' }), n.thumbnail_ideas.join(' · ')) : null,
      n.description ? h('div', { class: 'st-pre' }, h('b', { text: 'Description ' }), String(n.description)) : null,
    ]);
    if (!T.planEditing && region(els.planBeats, [cur, beats], () => (beats.length ? beats.map(beatCard)
      : h('div', { class: 'sub st-pempty', text: cur ? 'no plan yet: generate one, or add beats by hand' : 'create/select an episode first' })))) renumber();
    drawPlanHint();
  }

  // ---- TAKES
  const patchTake = (id, body) => act('t' + id, () => call('/api/takes/' + id, 'PATCH', body));

  function playTake(id) {
    const t = T.takes.find((x) => x.id === id);
    if (!t) return;
    T.selTake = id;
    els.takeVideo.src = mediaUrl('/api/takes/' + id + '/file');
    els.takeVideo.play().catch(() => {});
    draw();
  }

  async function uploadTake() {
    const f = els.upFile.files && els.upFile.files[0];
    const say = (t) => { T.upState = t; els.upState.textContent = t; };
    if (!f) { say('choose a file first'); return; }
    if (T.busy.up) return;
    const src = els.upSrc.value.trim() || 'upload';
    const ext = f.name.includes('.') ? f.name.split('.').pop() : 'mp4';
    T.busy.up = true; say('uploading…'); draw();
    try {
      let shown = 0;
      const r = await sendFile('source=' + enc(src) + '&name=' + enc(f.name) + '&ext=' + enc(ext), f, (got, all) => {
        const pct = Math.floor(got * 100 / all);
        if (pct !== shown) { shown = pct; say(pct < 100 ? 'uploading… ' + pct + '% of ' + fmtB(all) : 'sent; the studio is checking the file…'); }
      });
      const j = r.json;
      say(r.ok ? 'done' + (j.name ? ': ' + j.name : '') : 'failed' + (j.error ? ': ' + j.error : ' (HTTP ' + r.status + ')'));
      if (r.ok) els.upFile.value = '';
    } catch (e) { say('failed: ' + (e.message || e)); }
    delete T.busy.up;
    await loadTakes();
    draw();
  }

  function buildTakes() {
    els.trashed = h('input', { type: 'checkbox', onchange: () => loadTakes().then(draw) });
    els.takesRefresh = h('button', { class: 'st-btn sm', text: 'refresh', onclick: () => loadTakes().then(draw) });
    els.takes = h('ul', { class: 'st-list' });
    els.takeVideo = h('video', { class: 'st-video', controls: true, playsinline: true, preload: 'metadata' });
    els.takeInfo = h('div', { class: 'sub' });
    els.upFile = h('input', { class: 'st-file', type: 'file', accept: 'video/*,audio/*' });
    els.upSrc = h('input', { class: 'st-in', placeholder: 'source (fold7, glasses…)', maxlength: 40 });
    els.upBtn = h('button', { class: 'st-btn sm', text: 'upload', onclick: uploadTake });
    els.upState = h('div', { class: 'sub' });
    els.upOwn = h('a', { target: '_blank', rel: 'noopener', text: 'the studio\'s own page' });
    V.takes = {
      main: h('div', { class: 'st-col' },
        card('Takes', [chk(els.trashed, 'show trashed'), els.takesRefresh], els.takes)),
      side: h('div', { class: 'st-col' },
        card('Preview', null, els.takeVideo, els.takeInfo),
        card('Upload a file as a take', null, els.upFile, h('div', { class: 'st-row' }, els.upSrc, els.upBtn), els.upState,
          els.upOwnLine = h('div', { class: 'sub' }, 'Any size: the file goes straight through to the studio. Also on ', els.upOwn, '.'))),
    };
  }

  function drawTakesView() {
    const on = online(), busy = Object.keys(T.busy).filter((k) => k[0] === 't');
    const rows = T.takes.slice().sort((a, b) => (b.started || 0) - (a.started || 0) || b.id - a.id);
    region(els.takes, [rows, T.selTake, on, busy], () => (rows.length ? rows.map((t) => {
      const meta = t.meta || {}, off = !on || T.busy['t' + t.id] ? true : null;
      return h('li', { class: 'st-take' + (t.trashed ? ' gone' : '') + (t.id === T.selTake ? ' sel' : '') },
        h('div', { class: 'st-tt' },
          h('span', {}, h('b', { class: 'mono', text: '#' + t.id }), ' ' + (t.star ? '★ ' : '') + (t.source || ''),
            h('span', { class: 'sub', text: ' ' + (t.role || '') + ' · take ' + t.take_no })),
          h('span', { class: 'sub', text: ['beat ' + (t.beat != null ? t.beat + 1 : '—'), fmtT(t.dur), fmtB(t.size)].filter(Boolean).join(' · ') })),
        t.note ? h('div', { text: t.note }) : null,
        t.transcript ? h('div', { class: 'sub', text: String(t.transcript).slice(0, 140) }) : null,
        meta.iso_pending ? h('div', { class: 'st-warn', text: 'ISO pending' }) : null,
        meta.iso_missing ? h('div', { class: 'st-bad', text: 'ISO missing' }) : null,
        h('div', { class: 'st-row st-wrap' },
          h('button', { class: 'st-btn sm', text: '▶', title: 'play in the preview', disabled: t.playable ? null : true, onclick: () => playTake(t.id) }),
          h('button', { class: 'st-btn sm' + (t.star ? ' on' : ''), text: '★', title: t.star ? 'remove the star' : 'star', disabled: off, onclick: () => patchTake(t.id, { star: t.star ? 0 : 1 }) }),
          h('button', { class: 'st-btn sm' + (t.keep ? ' on' : ''), text: t.keep ? 'keep' : 'skip', title: 'keep in the cut', disabled: off, onclick: () => patchTake(t.id, { keep: t.keep ? 0 : 1 }) }),
          h('button', { class: 'st-btn sm', text: t.trashed ? 'restore' : '🗑', title: t.trashed ? 'restore' : 'trash', disabled: off, onclick: () => patchTake(t.id, { trashed: t.trashed ? 0 : 1 }) })));
    }) : h('li', { class: 'sub', text: 'no takes yet' })));
    const sel = T.takes.find((x) => x.id === T.selTake);
    els.takeInfo.textContent = sel ? sel.name + ' · ' + sel.path : '';
    els.upBtn.disabled = !on || !!T.busy.up;
    els.upOwn.href = own('/'); els.upOwnLine.hidden = !ownReachable();
  }

  // ---- EDITOR
  function job(kind, extra) {
    const ep = T.dir && T.dir.episode;
    if (!ep) { CBM.toast('create/select an episode first'); return; }
    act('ed' + kind, () => call('/api/editor/' + kind, 'POST', Object.assign({ episode: ep }, extra || {})), (j) => kind + ' queued (' + ((j && j.id) || '?') + ')');
  }

  function saveCutAndRender() {
    const ep = T.dir && T.dir.episode;
    if (!ep || !T.cut || !(T.cut.clips || []).length) { CBM.toast('run a rough cut first'); return; }
    act('edcut', async () => {
      await call('/api/editor/render', 'POST', { episode: ep, cut: T.cut });
      T.cutDirty = false;
    }, 'render queued');
  }

  function cutInput(i, key) {
    return h('input', { class: 'st-in st-num', type: 'number', step: '0.1', value: T.cut.clips[i][key], 'aria-label': key + ' seconds',
      onchange: (e) => {
        const v = parseFloat(e.target.value);
        if (isNaN(v)) { e.target.value = T.cut.clips[i][key]; return; }
        T.cut.clips[i][key] = v; T.cutDirty = true; drawCutFoot();
      } });
  }

  function drawCutFoot() {
    const clips = (T.cut && T.cut.clips) || [];
    const total = T.cutDirty ? clips.reduce((n, c) => n + Math.max(0, (c.out || 0) - (c.in || 0)), 0) : T.cut && T.cut.total_s;
    els.cutTotal.textContent = (total ? 'total ' + fmtT(total) : '') + (T.cutDirty ? ' · unsaved edits' : '');
    els.cutSave.disabled = !online() || !T.ep || !clips.length || !!T.busy.edcut;
    els.cutReload.hidden = !T.cutDirty;
  }

  function buildEditor() {
    const jb = (label, kind, extra, cls) => [h('button', { class: 'st-btn ' + (cls || ''), text: label, onclick: () => job(kind, extra) }), kind];
    els.jobBtns = [jb('📝 transcribe all takes', 'transcribe'), jb('✂ rough cut + proxy', 'rough_cut'),
      jb('🏷 titles & description', 'titles'), jb('render 1080p', 'render', { height: 1080 })];
    els.jobs = h('div', { class: 'st-scroll' });
    els.jobLog = h('pre', { class: 'st-log', hidden: true });
    els.cut = h('div', { class: 'st-scroll' });
    els.cutSave = h('button', { class: 'st-btn sm', text: 'save cut + render proxy', onclick: saveCutAndRender });
    els.cutReload = h('button', { class: 'st-btn sm', text: 'discard edits', hidden: true,
      onclick: () => { T.cutDirty = false; loadCut().then(draw); } });
    els.cutTotal = h('span', { class: 'sub' });
    els.proxy = h('video', { class: 'st-video', controls: true, playsinline: true, preload: 'metadata' });
    els.links = h('div', { class: 'st-row st-wrap' });
    els.meta = h('div', { class: 'st-notes' });
    V.editor = {
      main: h('div', { class: 'st-col' },
        card('Editor jobs', null, h('div', { class: 'st-row st-wrap' }, els.jobBtns.map((x) => x[0])), els.jobs, els.jobLog),
        card('Cut list', [h('span', { class: 'sub', text: 'in/out seconds inside each take; edit then re-render' })], els.cut,
          h('div', { class: 'st-row st-wrap' }, els.cutSave, els.cutReload, els.cutTotal))),
      side: h('div', { class: 'st-col' },
        card('Proxy', null, els.proxy, els.links),
        card('Metadata', null, els.meta)),
    };
  }

  function drawEditor() {
    const d = T.dir || {}, ep = d.episode, dis = !online() || !ep;
    els.jobBtns.forEach(([b, kind]) => { b.disabled = dis || !!T.busy['ed' + kind]; });
    const sel = T.jobs.find((j) => j.id === T.selJob) || T.jobs[0];
    region(els.jobs, [T.jobs.map((j) => [j.id, j.kind, j.status, j.progress, j.result]), sel && sel.id, ep], () => h('table', { class: 'st-table' },
      h('thead', {}, h('tr', {}, ['job', 'status', 'progress', 'result'].map((t) => h('th', { text: t })))),
      h('tbody', {}, T.jobs.length ? T.jobs.map((j) => {
        const pct = Math.round((j.progress || 0) * 100);
        return h('tr', { class: 'st-jobrow ' + (j.status || '') + (sel && sel.id === j.id ? ' sel' : ''), title: 'show this job\'s log',
          onclick: () => { T.selJob = j.id; draw(); } },
          h('td', {}, j.kind || '', h('div', { class: 'sub mono', text: j.id || '' })),
          h('td', { class: 'st-jst', text: j.status || '' }),
          h('td', {}, pct + '%', j.status === 'running' || j.status === 'queued' ? h('div', { class: 'st-bar' }, h('i', { style: 'width:' + pct + '%' })) : null),
          h('td', { class: 'mono st-any', text: JSON.stringify(j.result || {}).slice(0, 120) }));
      }) : h('tr', {}, h('td', { colspan: 4, class: 'sub', text: ep ? 'no jobs yet' : 'create/select an episode first' })))));
    const log = sel ? String(sel.log || '') : '';
    if (els.jobLog.textContent !== log) { els.jobLog.textContent = log; els.jobLog.scrollTop = els.jobLog.scrollHeight; }
    els.jobLog.hidden = !log;

    const clips = (T.cut && T.cut.clips) || [];
    region(els.cut, 'v' + T.cutVer, () => [h('table', { class: 'st-table' },
      h('thead', {}, h('tr', {}, ['#', 'beat', 'take', 'in', 'out', 'why'].map((t) => h('th', { text: t })))),
      h('tbody', {}, clips.length ? clips.map((c, i) => h('tr', {},
        h('td', { text: String(i + 1) }), h('td', { text: String((c.beat == null ? 0 : c.beat) + 1) }),
        h('td', { class: 'mono' }, String(c.take_id), ' ', h('span', { class: 'sub st-any', text: fileOf(c.path) })),
        h('td', {}, cutInput(i, 'in')), h('td', {}, cutInput(i, 'out')),
        h('td', { class: 'sub', text: c.why || '' })))
        : h('tr', {}, h('td', { colspan: 6, class: 'sub', text: 'run a rough cut first' })))),
      T.cut && T.cut.notes ? h('div', { class: 'sub', text: 'Editor notes: ' + T.cut.notes }) : null]);
    drawCutFoot();

    let src = null;
    const links = [];
    for (const j of T.jobs) {
      if (j.status !== 'done' || !j.result || !ep) continue;
      for (const k of ['proxy', 'render', 'fcpxml', 'edl']) {
        const fn = typeof j.result[k] === 'string' ? fileOf(j.result[k]) : '';
        if (!fn) continue;
        const file = '/api/editor/render/' + enc(ep) + '/' + enc(fn), url = mediaUrl(file);
        if (!links.some((l) => l.url === url)) links.push({ k, fn, url });
        if ((k === 'proxy' || k === 'render') && !src) src = mediaUrl(file, j.id); // a re-render keeps the file name
      }
    }
    if (src !== T.proxySrc) {
      T.proxySrc = src;
      if (src) els.proxy.src = src; else { els.proxy.removeAttribute('src'); els.proxy.load(); }
    }
    region(els.links, links, () => links.map((l) => h('a', { class: 'st-btn sm st-a', href: l.url, target: '_blank', rel: 'noopener', text: l.k + ': ' + l.fn })));
    const md = T.meta || {};
    region(els.meta, md, () => (Array.isArray(md.titles) ? [
      h('b', { text: 'Titles' }), h('ul', { class: 'st-ul' }, md.titles.map((t) => h('li', { text: String(t) }))),
      h('b', { text: 'Chapters' }), h('div', { class: 'mono' }, (md.chapters || []).map((c) => h('div', { text: (c.t || '') + ' ' + (c.title || '') }))),
      h('b', { text: 'Description' }), h('div', { class: 'st-pre', text: md.description || '' }),
      h('div', {}, h('b', { text: 'Tags ' }), h('span', { class: 'sub', text: (md.tags || []).join(', ') })),
      Array.isArray(md.thumbnail_text) && md.thumbnail_text.length ? h('div', {}, h('b', { text: 'Thumbnail text ' }), h('span', { class: 'sub', text: md.thumbnail_text.join(' · ') })) : null,
    ] : h('span', { class: 'sub', text: 'run “titles & description”' })));
  }

  // ---- DEVICES
  function obsSync() {
    act('obssync', () => call('/api/obs/sources/sync', 'POST', {}), (r) => 'OBS: ' + ((r && r.sources) || []).join(', ') + ' in scene ' + ((r && r.scene) || ''));
  }

  function setScene(name) {
    act('scene', async () => {
      await call('/api/obs/scene', 'POST', { name });
      // the manager's cached status lags a few seconds; show the studio's own answer until it catches up
      T.obsOver = { obs: await get('/api/obs'), until: Date.now() + 8000 };
    });
  }

  function buildDevices() {
    els.srcTable = h('div', { class: 'st-scroll' });
    els.devTable = h('div', { class: 'st-scroll' });
    els.obsSync = h('button', { class: 'st-btn sm', text: 'create media sources in OBS', onclick: obsSync });
    els.obsInfo = h('div', {});
    els.obsScenes = h('div', { class: 'st-row st-wrap' });
    els.ai = h('div', { class: 'mono st-any' });
    V.devices = {
      main: h('div', { class: 'st-col' },
        card('Sources & publish URLs', [h('span', { class: 'sub', text: 'give these to the device' })], els.srcTable),
        card('Devices seen', null, els.devTable)),
      side: h('div', { class: 'st-col' },
        card('OBS', [els.obsSync], els.obsInfo, els.obsScenes),
        card('AI', null, els.ai)),
    };
  }

  function drawDevices() {
    const f = T.full || {}, on = online(), srcs = T.sources || [];
    region(els.srcTable, srcs, () => h('table', { class: 'st-table' },
      h('thead', {}, h('tr', {}, ['name', 'role', 'live', 'publish (SRT, Tailscale)', 'publish (LAN)'].map((t) => h('th', { text: t })))),
      h('tbody', {}, srcs.length ? srcs.map((s) => h('tr', {},
        h('td', {}, h('b', { text: s.name || '' }), h('div', { class: 'sub', text: s.label || '' })),
        h('td', { text: s.role || '' }),
        h('td', {}, s.live ? [okText(true, '● live'), ' ', h('span', { class: 'sub', text: (s.tracks || []).join(',') })] : h('span', { class: 'sub', text: '—' })),
        h('td', { class: 'mono st-any' }, s.kind === 'local' ? h('span', { class: 'sub', text: 'OBS local source' }) : (s.urls || {}).publish_srt || ''),
        h('td', { class: 'mono st-any', text: s.kind === 'local' ? '' : (s.urls_lan || {}).publish_srt || '' })))
        : h('tr', {}, h('td', { colspan: 5, class: 'sub', text: T.sources ? 'no sources configured' : 'loading sources…' })))));
    const devs = f.devices || [];
    region(els.devTable, [devs, Math.round((f.time || 0) / 5)], () => h('table', { class: 'st-table' },
      h('thead', {}, h('tr', {}, ['id', 'kind', 'online', 'last seen', 'info'].map((t) => h('th', { text: t })))),
      h('tbody', {}, devs.length ? devs.map((x) => h('tr', {},
        h('td', { class: 'st-any', text: x.id || '' }), h('td', { text: x.kind || '' }),
        h('td', {}, x.online ? okText(true, 'online') : h('span', { class: 'sub', text: 'offline' })),
        h('td', { class: 'sub', text: x.last_seen ? since((f.time || Date.now() / 1000) - x.last_seen) : '' }),
        h('td', { class: 'mono st-any', text: JSON.stringify(x.info || {}).slice(0, 160) })))
        : h('tr', {}, h('td', { colspan: 5, class: 'sub', text: 'no devices seen yet' })))));
    if (T.obsOver && Date.now() > T.obsOver.until) T.obsOver = null;
    const o = (T.obsOver && T.obsOver.obs) || f.obs || {};
    els.obsSync.disabled = !on || !!T.busy.obssync;
    region(els.obsInfo, [o, !!T.full], () => (!T.full ? h('span', { class: 'sub', text: 'waiting for status…' }) : !o.enabled ? 'disabled in studio.yaml' : o.connected
      ? ['connected · OBS ' + (o.version || '') + ' · scene ', h('b', { text: o.scene || '' }), ' · ',
        o.recording ? okText(false, 'recording ' + (o.record_timecode || '')) : 'not recording']
      : [okText(false, 'not connected'), ' ' + (o.error || '') + ' — OBS › Tools › WebSocket Server Settings']));
    region(els.obsScenes, [o.scenes, o.scene, on, !!T.busy.scene], () => (o.scenes || []).map((s) => h('button', {
      class: 'st-btn sm' + (s === o.scene ? ' primary' : ''), text: s, disabled: !on || T.busy.scene ? true : null, onclick: () => setScene(s) })));
    const l = f.llm || {}, s = f.stt || {};
    region(els.ai, [l.ok, l.endpoint, l.model, l.vision_model, l.error, s.ok, s.kind, s.endpoint, s.model, s.error], () => (T.full ? [
      h('div', {}, 'LLM ' + (l.endpoint || '') + ' · ' + (l.model || '') + (l.vision_model ? ' · vision ' + l.vision_model : ''),
        l.ok ? null : [' · ', okText(false, l.error || 'not reachable')]),
      h('div', {}, 'STT ' + (s.kind || '') + ' ' + (s.endpoint || '') + ' · ' + (s.model || ''),
        s.ok ? null : [' · ', okText(false, s.error || 'not reachable')]),
    ] : h('span', { class: 'sub', text: 'waiting for status…' })));
  }

  // ---- shell
  function build() {
    if (built) return;
    built = true;
    els.head = h('div', { class: 'st-head' });
    els.bar = h('div', { class: 'seg st-views' }, VIEWS.map(([id, label]) => h('button', { 'data-v': id, text: label,
      onclick: () => CBM.setMode('studio', { view: id }) })));
    els.body = h('div', { class: 'st-body' });
    els.main = h('div', { class: 'st-root st-main' }, els.head, els.bar, els.body);
    els.side = h('div', { class: 'st-root st-side' });
    buildLive(); buildPlan(); buildTakes(); buildEditor(); buildDevices();
    for (const root of [els.main, els.side]) {
      root.addEventListener('focusin', (e) => { T.focus = e.target; T.blurAt = 0; });
      root.addEventListener('focusout', () => { T.blurAt = performance.now(); });
    }
    setInterval(() => { if (alive() && T.view === 'live' && T.dir && T.dir.recording) drawRecState(); }, 1000);
  }

  const DRAW = { live: drawLive, plan: drawPlanView, takes: drawTakesView, editor: drawEditor, devices: drawDevices };
  function draw() {
    if (!built || !alive()) return;
    drawHead();
    DRAW[T.view]();
  }

  function leave() {
    stopMultiview();
    closeSocket();
    for (const v of [els.takeVideo, els.proxy]) { try { v.pause(); } catch (e) { /* not playing */ } }
  }

  CBM.registerMode('studio', {
    label: 'Studio',
    badge: (ws) => (ws && ws.studio && ws.studio.recording ? 1 : 0),
    render(main, detail) {
      build();
      const want = CBM.params().view;
      const view = Object.prototype.hasOwnProperty.call(DRAW, want) ? want : 'live';
      const same = view === T.view && els.body.firstChild === V[view].main;
      T.view = view;
      main.replaceChildren(els.main);
      detail.replaceChildren(els.side);
      if (!same) { put(els.body, V[view].main); put(els.side, V[view].side); }
      if (view !== 'live') stopMultiview();
      // The app re-renders on window resize (a phone's keyboard opening); give the field its focus back.
      const f = T.focus;
      if (same && f && f.isConnected && /^(INPUT|TEXTAREA|SELECT)$/.test(f.tagName) && document.activeElement !== f
        && (!T.blurAt || performance.now() - T.blurAt < 150)) { try { f.focus({ preventScroll: true }); } catch (e) { /* ignore */ } }
      const ws = CBM.S && CBM.S.ws;
      T.st = (ws && ws.studio) || T.st;
      T.lastSlow = 0;
      draw();
      if (online()) { openSocket(); refresh(true); }
    },
    poll(ws) {
      T.st = (ws && ws.studio) || null;
      if (online()) { if (!sock) openSocket(); refresh(false); } else { T.dir = null; }
      draw();
    },
    // runs after every poll in every tab: stop streams and the socket once this tab is no longer showing
    always() { if (built && !alive() && (tiles.size || sock)) leave(); },
  });
})();

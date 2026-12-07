'use strict';
/* Dispatch Office: Claude Code-style dashboard + live 2D 4-agent animated office workspace.
   Shows what's running, what's idle (max 4 concurrent agents), active chats, and an office where
   agents move between desks, coffee lounge, whiteboard, and conference table while talking. */
(function () {
  const CBM = window.CBM;
  if (!CBM) return;
  const h = CBM.h;

  const MAX_AGENTS = 4;
  const EXEC_COLOR = { claude: '#d97757', gemini: '#58a6ff', local: '#3fb950', lounge: '#a371f7', idle: '#7d8590', owner: '#e3b341' };
  const AGENT_NAMES = ['Atlas', 'Nova', 'Koda', 'Vega'];
  const AGENT_ROLES = [
    'Market Scout & Opportunity Analyst',
    'Product & Technical Architect',
    'Growth & Monetization Strategist',
    'Risk & Execution Lead',
  ];

  // Floorplan normalized coordinates (0..1 x 0..1) so canvas scales cleanly to any width
  const DESKS = [
    { x: 0.24, y: 0.27, seatX: 0.24, seatY: 0.35, label: 'Desk 1' },
    { x: 0.72, y: 0.27, seatX: 0.72, seatY: 0.35, label: 'Desk 2' },
    { x: 0.24, y: 0.75, seatX: 0.24, seatY: 0.67, label: 'Desk 3' },
    { x: 0.72, y: 0.75, seatX: 0.72, seatY: 0.67, label: 'Desk 4' },
  ];
  const HUDDLE = [
    { x: 0.44, y: 0.47 }, { x: 0.56, y: 0.47 }, { x: 0.44, y: 0.57 }, { x: 0.56, y: 0.57 },
  ];
  const LOUNGE = [
    { x: 0.89, y: 0.32 }, { x: 0.91, y: 0.48 }, { x: 0.88, y: 0.64 }, { x: 0.50, y: 0.16 },
  ];

  const st = {
    data: null, err: '', main: null, detail: null, selected: 1,
    cmdText: '', noteText: '', huddleUntil: 0, raf: 0, lastFrame: 0,
    canvas: null, ctx: null, localComms: [], seenMsgIds: new Set(),
    activeLink: null, // {fromIdx, toIdx, until}
    agents: Array.from({ length: MAX_AGENTS }, (_, i) => ({
      slot: i + 1,
      name: AGENT_NAMES[i],
      role: AGENT_ROLES[i],
      x: DESKS[i].seatX, y: DESKS[i].seatY,
      tx: DESKS[i].seatX, ty: DESKS[i].seatY,
      wanderAt: Date.now() + 2000 + i * 1700,
      bubble: '', bubbleUntil: 0,
      phase: i * 1.4,
      lastStatus: '',
    })),
  };

  function fmtTime(ts) {
    const d = new Date((ts || Date.now() / 1000) * 1000);
    return d.toTimeString().slice(0, 8);
  }
  function elapsed(ts) {
    if (!ts) return '';
    const s = Math.max(0, Math.round(Date.now() / 1000 - ts));
    return s < 60 ? `${s}s` : s < 3600 ? `${Math.floor(s / 60)}m ${s % 60}s` : `${(s / 3600).toFixed(1)}h`;
  }
  function pushComms(from, to, text, executor) {
    st.localComms.unshift({ at: Date.now() / 1000, from, to, text, executor: executor || 'idle' });
    if (st.localComms.length > 24) st.localComms.length = 24;
  }

  async function fetchOffice() {
    try {
      st.data = await CBM.api('/api/office');
      st.err = '';
      syncAgentsFromData();
    } catch (e) {
      st.err = e.message || 'Could not reach /api/office';
    }
    paint();
  }

  function syncAgentsFromData() {
    if (!st.data || !st.data.slots) return;
    const now = Date.now();
    st.data.slots.forEach((s, i) => {
      const a = st.agents[i];
      if (!a) return;
      if (s.role) a.role = s.role;
      if (s.state !== 'idle') {
        if (s.status && s.status !== a.lastStatus) {
          a.lastStatus = s.status;
          a.bubble = s.state === 'approval' ? 'Need your OK!' : s.status.slice(0, 44);
          a.bubbleUntil = now + 5500;
        }
      } else {
        a.lastStatus = '';
      }
    });
    // Drive real speech bubbles & agent-to-agent talk arcs from live backend lounge messages
    const comms = (st.data.comms || []).slice().reverse();
    for (const m of comms) {
      if (!m.id || st.seenMsgIds.has(m.id)) continue;
      st.seenMsgIds.add(m.id);
      if (st.seenMsgIds.size > 120) {
        const first = st.seenMsgIds.values().next().value;
        st.seenMsgIds.delete(first);
      }
      if ((m.kind === 'lounge' || m.kind === 'research') && (now / 1000 - (m.at || 0)) < 120) {
        const fromIdx = m.from_slot ? m.from_slot - 1 : AGENT_NAMES.indexOf(m.from);
        const toIdx = AGENT_NAMES.indexOf(m.to);
        if (fromIdx >= 0 && st.agents[fromIdx]) {
          st.agents[fromIdx].bubble = (m.kind === 'research' ? '🔎 ' : '') + (m.text || '').slice(0, 44);
          st.agents[fromIdx].bubbleUntil = now + 9000;
          if (toIdx >= 0 && toIdx !== fromIdx) {
            st.activeLink = { fromIdx, toIdx, until: now + 9000 };
          }
        }
      }
    }
  }

  async function quickDispatch() {
    const text = st.cmdText.trim();
    if (!text) return;
    st.cmdText = '';
    const inp = st.main && st.main.querySelector('.of-cmd input');
    if (inp) inp.value = '';
    try {
      const r = await CBM.api('/api/dispatch/submit', { text, source: 'text' });
      CBM.toast('Dispatched: ' + (r.id || 'queued'));
      pushComms('Owner', 'Office', `❯ ${text}`, 'owner');
      await fetchOffice();
    } catch (e) {
      CBM.toast(e.message || 'Could not dispatch');
    }
  }

  async function sendNote() {
    const text = st.noteText.trim();
    if (!text) return;
    st.noteText = '';
    const inp = st.detail && st.detail.querySelector('.of-comms-in input');
    if (inp) inp.value = '';
    try {
      await CBM.api('/api/office/note', { text });
      const idle = st.agents.find((_, i) => !st.data || st.data.slots[i].state === 'idle');
      if (idle) { idle.bubble = 'Thinking on that…'; idle.bubbleUntil = Date.now() + 5000; }
      await fetchOffice();
      setTimeout(fetchOffice, 3500);
    } catch (e) { CBM.toast(e.message); }
  }

  async function toggleLounge() {
    try {
      const r = await CBM.api('/api/office/lounge', { action: 'toggle' });
      CBM.toast(r.enabled ? 'Downtime Lounge & Research ON' : 'Downtime Lounge paused');
      await fetchOffice();
    } catch (e) { CBM.toast(e.message); }
  }

  async function triggerBrainstorm(opts) {
    st.huddleUntil = Date.now() + 14000;
    try {
      await CBM.api('/api/office/lounge', Object.assign({ action: 'brainstorm' }, opts || {}));
      CBM.toast('Idle agents huddling to brainstorm & research…');
      const idle = st.agents.find((_, i) => !st.data || st.data.slots[i].state === 'idle');
      if (idle) { idle.bubble = 'Gathering at the table…'; idle.bubbleUntil = Date.now() + 5000; }
      setTimeout(fetchOffice, 3000);
      setTimeout(fetchOffice, 7500);
    } catch (e) { CBM.toast(e.message); }
  }

  async function dispatchIdea(idea) {
    const prompt = `Build or validate this researched money-making opportunity: "${idea.title}". `
      + `Summary: ${idea.summary}. Monetization: ${idea.model} (${idea.est_revenue}). `
      + (idea.next_step ? `First step: ${idea.next_step}.` : '');
    try {
      const r = await CBM.api('/api/dispatch/submit', { text: prompt, source: 'text' });
      CBM.toast(`Dispatched "${idea.title}" (${r.id || 'queued'})`);
      await fetchOffice();
    } catch (e) { CBM.toast(e.message || 'Could not dispatch idea'); }
  }

  async function dismissIdea(id) {
    try {
      await CBM.api('/api/office/lounge', { action: 'dismiss', idea_id: id });
      await fetchOffice();
    } catch (e) { CBM.toast(e.message); }
  }

  /* ---------------------------------------------------------------- 2D Office Simulation & Renderer */
  function stepSim(dt) {
    const now = Date.now();
    const slots = (st.data && st.data.slots) || [];
    const huddling = now < st.huddleUntil;

    // Group active assignment IDs so collaborating agents can huddle briefly
    const assignCounts = {};
    slots.forEach((s) => { if (s.assignment_id) assignCounts[s.assignment_id] = (assignCounts[s.assignment_id] || 0) + 1; });

    st.agents.forEach((a, i) => {
      const s = slots[i] || { state: 'idle' };
      a.phase += dt * (s.state !== 'idle' ? 4.2 : 2.0);
      if (s.state !== 'idle' && !huddling) {
        a.tx = DESKS[i].seatX;
        a.ty = DESKS[i].seatY;
      } else if (huddling && s.state === 'idle') {
        a.tx = HUDDLE[i].x;
        a.ty = HUDDLE[i].y;
      } else if (huddling && s.state !== 'idle') {
        // Active agents stay at desk unless they share an assignment
        if (s.assignment_id && assignCounts[s.assignment_id] > 1) {
          a.tx = HUDDLE[i].x; a.ty = HUDDLE[i].y;
        } else {
          a.tx = DESKS[i].seatX; a.ty = DESKS[i].seatY;
        }
      } else if (now >= a.wanderAt) {
        // When Downtime Lounge is active, idle agents gravitate toward the huddle table & whiteboard
        const loungeOn = !!(st.data && st.data.lounge && st.data.lounge.enabled);
        const spots = loungeOn
          ? [HUDDLE[i], HUDDLE[i], { x: 0.48 + (i - 1.5) * 0.05, y: 0.16 }, LOUNGE[i], DESKS[i]]
          : [LOUNGE[i], HUDDLE[i], DESKS[i], { x: 0.48 + (i - 1.5) * 0.05, y: 0.16 }];
        const pick = spots[Math.floor(Math.random() * spots.length)];
        a.tx = pick.seatX || pick.x;
        a.ty = pick.seatY || pick.y;
        a.wanderAt = now + 5500 + Math.random() * 6500;
      }
      const dx = a.tx - a.x, dy = a.ty - a.y;
      const dist = Math.hypot(dx, dy);
      const speed = 0.22 * dt;
      if (dist > 0.004) {
        const step = Math.min(dist, speed);
        a.x += (dx / dist) * step;
        a.y += (dy / dist) * step;
        a.walking = true;
      } else {
        a.x = a.tx; a.y = a.ty;
        a.walking = false;
      }
    });
  }

  function roundRect(ctx, x, y, w, hh, r) {
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.arcTo(x + w, y, x + w, y + hh, r);
    ctx.arcTo(x + w, y + hh, x, y + hh, r);
    ctx.arcTo(x, y + hh, x, y, r);
    ctx.arcTo(x, y, x + w, y, r);
    ctx.closePath();
  }

  function drawOffice() {
    const cv = st.canvas, ctx = st.ctx;
    if (!cv || !ctx || !cv.isConnected) return;
    const dpr = window.devicePixelRatio || 1;
    const rect = cv.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    if (cv.width !== Math.round(rect.width * dpr) || cv.height !== Math.round(rect.height * dpr)) {
      cv.width = Math.round(rect.width * dpr);
      cv.height = Math.round(rect.height * dpr);
    }
    const W = rect.width, H = rect.height;
    ctx.save();
    ctx.scale(dpr, dpr);

    // 1. Floor background + subtle architectural grid
    ctx.fillStyle = '#0d1016';
    ctx.fillRect(0, 0, W, H);
    ctx.strokeStyle = 'rgba(255,255,255,0.035)';
    ctx.lineWidth = 1;
    for (let gx = 28; gx < W; gx += 28) { ctx.beginPath(); ctx.moveTo(gx, 0); ctx.lineTo(gx, H); ctx.stroke(); }
    for (let gy = 28; gy < H; gy += 28) { ctx.beginPath(); ctx.moveTo(0, gy); ctx.lineTo(W, gy); ctx.stroke(); }

    // Room perimeter walls
    ctx.strokeStyle = '#262d3a';
    ctx.lineWidth = 2;
    roundRect(ctx, 10, 10, W - 20, H - 20, 10);
    ctx.stroke();

    const sum = (st.data && st.data.summary) || { running: 0, idle: MAX_AGENTS, queued: 0, desk_running: false };
    const slots = (st.data && st.data.slots) || [];
    const now = Date.now();

    // 2. Whiteboard (top center)
    const wbW = Math.min(200, W * 0.24), wbX = W * 0.5 - wbW / 2;
    ctx.fillStyle = '#181e28';
    roundRect(ctx, wbX, 14, wbW, 28, 5);
    ctx.fill();
    ctx.strokeStyle = '#333d4f'; ctx.lineWidth = 1; ctx.stroke();
    ctx.fillStyle = '#d97757';
    ctx.font = '600 10.5px ui-monospace, Consolas, monospace';
    ctx.textAlign = 'center';
    ctx.fillText(`❯ RUN ${sum.running}/4 · IDLE ${sum.idle} · Q ${sum.queued}`, W * 0.5, 32);

    // 3. Server Rack & Virtual Desk Wall (left wall)
    ctx.fillStyle = '#141922';
    roundRect(ctx, 18, H * 0.36, 36, H * 0.28, 5);
    ctx.fill();
    ctx.strokeStyle = '#2a3342'; ctx.stroke();
    for (let r = 0; r < 4; r++) {
      const ry = H * 0.39 + r * (H * 0.055);
      ctx.fillStyle = '#1e2532';
      ctx.fillRect(23, ry, 26, 10);
      const on = sum.desk_running && slots.some((s) => s.desk_slot === r + 1);
      ctx.fillStyle = on ? '#3fb950' : sum.desk_running ? '#58a6ff' : '#3d4554';
      ctx.beginPath(); ctx.arc(28, ry + 5, 2.5, 0, Math.PI * 2); ctx.fill();
    }
    ctx.fillStyle = '#6e7887'; ctx.font = '9.5px ui-monospace, monospace'; ctx.textAlign = 'center';
    ctx.fillText('DESK', 36, H * 0.68);

    // 4. Coffee Bar & Lounge (right side)
    const lgX = W * 0.84, lgW = W * 0.135;
    ctx.fillStyle = 'rgba(217, 119, 87, 0.06)';
    roundRect(ctx, lgX, H * 0.22, lgW, H * 0.56, 8);
    ctx.fill();
    ctx.strokeStyle = 'rgba(217, 119, 87, 0.22)'; ctx.stroke();
    // Espresso counter
    ctx.fillStyle = '#2a221d';
    roundRect(ctx, lgX + 8, H * 0.26, lgW - 16, 20, 4); ctx.fill();
    ctx.fillStyle = '#d97757'; ctx.font = '600 9.5px ui-monospace, monospace'; ctx.textAlign = 'center';
    ctx.fillText('☕ COFFEE', lgX + lgW / 2, H * 0.26 + 13);
    // Lounge sofa
    ctx.fillStyle = '#1e2430';
    roundRect(ctx, lgX + 10, H * 0.56, lgW - 20, 34, 6); ctx.fill();
    ctx.strokeStyle = '#333d4f'; ctx.stroke();
    ctx.fillStyle = '#7d8590'; ctx.font = '9px ui-monospace, monospace';
    ctx.fillText('LOUNGE', lgX + lgW / 2, H * 0.56 + 21);

    // 5. Center Conference / Huddle Table
    ctx.fillStyle = now < st.huddleUntil ? 'rgba(217, 119, 87, 0.14)' : '#181c24';
    ctx.strokeStyle = now < st.huddleUntil ? '#d97757' : '#2d3545';
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.ellipse(W * 0.5, H * 0.52, Math.min(72, W * 0.085), 26, 0, 0, Math.PI * 2);
    ctx.fill(); ctx.stroke();
    ctx.fillStyle = now < st.huddleUntil ? '#d97757' : '#6e7887';
    ctx.font = '600 9.5px ui-monospace, monospace'; ctx.textAlign = 'center';
    ctx.fillText(now < st.huddleUntil ? 'HUDDLE' : 'TABLE', W * 0.5, H * 0.52 + 3);

    // 6. Four Agent Desks (Max 4 Concurrent)
    DESKS.forEach((d, i) => {
      const s = slots[i] || { state: 'idle' };
      const dx = d.x * W, dy = d.y * H;
      const dw = Math.min(138, W * 0.165), dh = 42;
      const busy = s.state !== 'idle';
      const sel = st.selected === i + 1;

      // Desk surface
      ctx.fillStyle = sel ? '#24201f' : '#1b1f29';
      ctx.strokeStyle = sel ? '#d97757' : busy ? (EXEC_COLOR[s.executor] || '#3fb950') : '#2c3444';
      ctx.lineWidth = sel ? 2 : 1.2;
      roundRect(ctx, dx - dw / 2, dy - dh / 2, dw, dh, 7);
      ctx.fill(); ctx.stroke();

      // Dual monitors on desk
      const mw = dw * 0.34;
      for (const off of [-mw * 0.62, mw * 0.62]) {
        ctx.fillStyle = busy ? '#0f1722' : '#101319';
        roundRect(ctx, dx + off - mw / 2, dy - 12, mw, 16, 3);
        ctx.fill();
        ctx.strokeStyle = busy ? (EXEC_COLOR[s.executor] || '#3fb950') : '#29303e';
        ctx.lineWidth = 1; ctx.stroke();
        if (busy) {
          // Animated code lines on monitor
          const tick = Math.floor(now / 260 + i * 3) % 3;
          ctx.fillStyle = EXEC_COLOR[s.executor] || '#3fb950';
          for (let l = 0; l < 3; l++) {
            const lw = (mw - 8) * (0.45 + ((l + tick) % 3) * 0.22);
            ctx.fillRect(dx + off - mw / 2 + 4, dy - 9 + l * 4, lw, 2);
          }
        }
      }

      // Desk nameplate
      ctx.fillStyle = busy ? '#e6e8ec' : '#7d8590';
      ctx.font = '600 10px ui-monospace, monospace'; ctx.textAlign = 'center';
      const tag = busy ? `${d.label} · ${s.executor || 'local'}` : `${d.label} · idle`;
      ctx.fillText(tag, dx, dy + 15);
    });

    // 6.5 Active Inter-Agent Conversation Arc (who is talking to whom)
    if (st.activeLink && now < st.activeLink.until) {
      const a1 = st.agents[st.activeLink.fromIdx], a2 = st.agents[st.activeLink.toIdx];
      if (a1 && a2) {
        ctx.save();
        ctx.strokeStyle = 'rgba(163, 113, 247, 0.55)';
        ctx.lineWidth = 1.6;
        ctx.setLineDash([5, 4]);
        ctx.beginPath();
        ctx.moveTo(a1.x * W, a1.y * H);
        ctx.lineTo(a2.x * W, a2.y * H);
        ctx.stroke();
        ctx.restore();
      }
    }

    // 7. Draw the 4 Agents (sorted by Y for clean overlap)
    const order = st.agents.map((a, i) => ({ a, s: slots[i] || { state: 'idle' }, i })).sort((p, q) => p.a.y - q.a.y);
    order.forEach(({ a, s, i }) => {
      const ax = a.x * W, ay = a.y * H;
      const bob = a.walking ? Math.sin(a.phase * 2.5) * 2.5 : Math.sin(a.phase) * 0.8;
      const color = s.state === 'idle' ? EXEC_COLOR.idle : (EXEC_COLOR[s.executor] || EXEC_COLOR.local);

      // Soft floor shadow
      ctx.fillStyle = 'rgba(0,0,0,0.45)';
      ctx.beginPath(); ctx.ellipse(ax, ay + 12, 11, 4.5, 0, 0, Math.PI * 2); ctx.fill();

      // Active / Approval pulse halo
      if (s.state !== 'idle') {
        const pulse = 15 + Math.sin(now / 280 + i) * 2.5;
        ctx.strokeStyle = s.state === 'approval' ? '#e3b341' : color;
        ctx.globalAlpha = 0.45;
        ctx.lineWidth = 2;
        ctx.beginPath(); ctx.arc(ax, ay + bob, pulse, 0, Math.PI * 2); ctx.stroke();
        ctx.globalAlpha = 1;
      }

      // Agent body (hoodie) + head
      ctx.fillStyle = color;
      roundRect(ctx, ax - 9, ay - 2 + bob, 18, 13, 5); ctx.fill();
      ctx.fillStyle = '#f1d7c4';
      ctx.beginPath(); ctx.arc(ax, ay - 7 + bob, 6.5, 0, Math.PI * 2); ctx.fill();
      // Eyes
      ctx.fillStyle = '#13161c';
      ctx.fillRect(ax - 3, ay - 8 + bob, 1.8, 2);
      ctx.fillRect(ax + 1.2, ay - 8 + bob, 1.8, 2);

      // Name label underneath
      ctx.fillStyle = st.selected === a.slot ? '#d97757' : '#cfd6e0';
      ctx.font = '600 10px ui-monospace, monospace'; ctx.textAlign = 'center';
      ctx.fillText(a.name, ax, ay + 23);
    });

    // 8. Speech Bubbles (drawn on top so they are always readable)
    order.forEach(({ a, s }) => {
      if (!a.bubble || now > a.bubbleUntil) return;
      const ax = a.x * W, ay = a.y * H - 24;
      ctx.font = '11px ui-monospace, Consolas, monospace';
      const text = a.bubble.length > 42 ? a.bubble.slice(0, 41) + '…' : a.bubble;
      const tw = ctx.measureText(text).width + 16;
      const bx = Math.max(16, Math.min(W - tw - 16, ax - tw / 2));
      const by = Math.max(14, ay - 22);
      ctx.fillStyle = 'rgba(20, 24, 32, 0.96)';
      ctx.strokeStyle = s.state === 'approval' ? '#e3b341' : (s.state !== 'idle' ? '#d97757' : '#3a4456');
      ctx.lineWidth = 1.2;
      roundRect(ctx, bx, by, tw, 22, 6);
      ctx.fill(); ctx.stroke();
      ctx.fillStyle = '#e6e8ec';
      ctx.textAlign = 'left';
      ctx.fillText(text, bx + 8, by + 14.5);
    });

    ctx.restore();
  }

  function loop(ts) {
    if (!st.canvas || !st.canvas.isConnected || CBM.S.route.m !== 'office') {
      st.raf = 0; return;
    }
    const dt = Math.min(0.08, st.lastFrame ? (ts - st.lastFrame) / 1000 : 0.016);
    st.lastFrame = ts;
    stepSim(dt);
    drawOffice();
    st.raf = requestAnimationFrame(loop);
  }

  function onCanvasClick(e) {
    const cv = st.canvas;
    if (!cv) return;
    const r = cv.getBoundingClientRect();
    const nx = (e.clientX - r.left) / r.width;
    const ny = (e.clientY - r.top) / r.height;
    // Check agents first, then desks
    let hit = 0, best = 0.08;
    st.agents.forEach((a) => {
      const d = Math.hypot(a.x - nx, a.y - ny);
      if (d < best) { best = d; hit = a.slot; }
    });
    if (!hit) {
      DESKS.forEach((d, i) => {
        if (Math.abs(d.x - nx) < 0.1 && Math.abs(d.y - ny) < 0.09) hit = i + 1;
      });
    }
    if (hit) {
      st.selected = hit;
      paint();
    }
  }

  /* ---------------------------------------------------------------- UI Rendering */
  function renderCommsRows(mergedComms) {
    return mergedComms.length ? mergedComms.map((m) => h('div', { class: 'of-msg' },
      h('span', { class: 'ts', text: `[${fmtTime(m.at)}]` }),
      m.kind === 'research' ? h('span', { class: 'tag', text: 'web' }) : null,
      h('span', { class: 'who ' + (m.executor || ''), text: `${m.from}→${m.to}: ` }),
      h('span', { text: m.text }))) : [h('div', { class: 'of-empty', text: 'Waiting for office activity…' })];
  }

  function paintDetail() {
    if (!st.detail || !st.detail.isConnected) return;
    const slots = (st.data && st.data.slots) || [];
    const s = slots[st.selected - 1] || { slot: st.selected, state: 'idle', title: 'Idle · Ready for work', status: 'Standing by' };
    const agent = st.agents[st.selected - 1] || st.agents[0];
    const mergedComms = [...st.localComms, ...((st.data && st.data.comms) || [])]
      .sort((a, b) => (b.at || 0) - (a.at || 0)).slice(0, 28);

    // If the user is actively typing in the Office Comms input, only update the message log in place
    // so the input box never loses focus or drops characters on background polls.
    const activeEl = document.activeElement;
    if (activeEl && st.detail.contains(activeEl) && (activeEl.tagName === 'INPUT' || activeEl.tagName === 'TEXTAREA')) {
      const log = st.detail.querySelector('.of-comms-log');
      if (log) log.replaceChildren(...renderCommsRows(mergedComms));
      return;
    }

    st.detail.replaceChildren(h('div', { class: 'of-side' },
      h('div', {},
        h('h3', { text: `❯ ${agent.name} · Desk ${s.slot}` }),
        h('div', { class: 'of-inspect' },
          h('div', { class: 'of-card-top' },
            h('span', { class: 'of-pill ' + (s.state === 'approval' ? 'warn' : s.state !== 'idle' ? 'run' : ''), text: s.state }),
            s.executor ? h('span', { class: 'of-pill accent', text: s.executor + (s.model ? ' · ' + s.model : '') }) : null,
            s.compute ? h('span', { class: 'of-pill', text: s.compute.toUpperCase() }) : null,
            s.desk_slot ? h('span', { class: 'of-pill', text: `VM :${s.desk_slot}` }) : null),
          h('div', { class: 'of-card-title', style: 'margin-top:6px', text: s.title }),
          h('div', { class: 'of-card-sub', text: s.status + (s.started ? ` · ${elapsed(s.started)}` : '') }),
          s.project ? h('div', { class: 'of-card-sub mono', text: 'project: ' + s.project }) : null,
          h('div', { class: 'of-card-acts' },
            s.task_id ? h('button', { class: 'small primary', onclick: () => CBM.setMode('dispatch', { view: 'tasks', task: s.task_id }) },
              s.state === 'approval' ? 'Review & Approve' : 'Open Task') : null,
            s.desk_slot ? h('button', { class: 'small', onclick: () => CBM.setMode('crew', { view: 'desk' }) }, `View Desk :${s.desk_slot}`) : null,
            s.task_id ? h('button', { class: 'small', onclick: async () => {
              try { await CBM.api('/api/supervisor/checkin', { id: s.task_id }); CBM.toast('Qwen 4 Supervisor check-in queued'); } catch (e) { CBM.toast(e.message); }
            } }, 'Qwen 4 Check-in') : null,
            s.task_id ? h('button', { class: 'small', onclick: async () => {
              try { await CBM.api('/api/dispatch/cancel', { id: s.task_id }); CBM.toast('Stopped'); fetchOffice(); } catch (e) { CBM.toast(e.message); }
            } }, 'Stop') : null,
            !s.task_id ? h('button', { class: 'small', onclick: () => {
              const inp = st.main && st.main.querySelector('.of-cmd input');
              if (inp) inp.focus();
            } }, 'Assign work') : null))),
      h('div', { style: 'flex:1;display:flex;flex-direction:column;min-height:0' },
        h('h3', { text: '❯ Office Comms' }),
        h('div', { class: 'of-comms' },
          h('div', { class: 'of-comms-log' }, ...renderCommsRows(mergedComms)),
          h('div', { class: 'of-comms-in' },
            h('input', { value: st.noteText, placeholder: 'Broadcast to office…',
              oninput: (e) => { st.noteText = e.target.value; },
              onkeydown: (e) => { if (e.key === 'Enter') sendNote(); } }),
            h('button', { class: 'small', onclick: sendNote }, 'Say'))))));
  }

  function paint() {
    if (!st.main || !st.main.isConnected || CBM.S.route.m !== 'office') return;
    // Keep focus if user is actively typing in command or comms input
    const activeEl = document.activeElement;
    const typingMain = activeEl && st.main.contains(activeEl) && (activeEl.tagName === 'INPUT' || activeEl.tagName === 'TEXTAREA');
    const typingDetail = activeEl && st.detail && st.detail.contains(activeEl) && (activeEl.tagName === 'INPUT' || activeEl.tagName === 'TEXTAREA');
    if (typingMain || typingDetail) { paintDetail(); return; }

    const d = st.data || { slots: [], queued: [], chats: [], lounge: { enabled: true, ideas: [] }, summary: { running: 0, idle: MAX_AGENTS, queued: 0, approvals: 0, chats: 0, ideas: 0 } };
    const sum = d.summary || {};
    const lounge = d.lounge || { enabled: true, busy: false, ideas: [] };
    const slots = d.slots || [];
    const runningSlots = slots.filter((s) => s.state !== 'idle');
    const idleSlots = slots.filter((s) => s.state === 'idle');

    if (!st.canvas) {
      st.canvas = h('canvas', { class: 'of-canvas', title: 'Click any agent or desk to inspect' });
      st.canvas.addEventListener('click', onCanvasClick);
      st.ctx = st.canvas.getContext('2d');
    }

    const bar = h('div', { class: 'of-bar' },
      h('div', { class: 'of-cmd' },
        h('span', { class: 'of-prompt', text: '❯' }),
        h('input', { value: st.cmdText, placeholder: 'Dispatch a task to the office (Enter to run)…',
          oninput: (e) => { st.cmdText = e.target.value; },
          onkeydown: (e) => { if (e.key === 'Enter') quickDispatch(); } }),
        h('button', { class: 'small primary', onclick: quickDispatch }, 'Run')),
      h('div', { class: 'of-stats' },
        h('span', { class: 'of-pill ' + (sum.running ? 'run' : '') }, h('span', { class: 'of-dot' }), `${sum.running || 0}/${MAX_AGENTS} running`),
        h('span', { class: 'of-pill' }, `${sum.idle ?? MAX_AGENTS} idle`),
        sum.approvals ? h('span', { class: 'of-pill warn' }, `${sum.approvals} approval`) : null,
        h('span', { class: 'of-pill accent' }, `${(lounge.ideas || []).length} ideas`),
        h('button', { class: 'small', onclick: toggleLounge }, lounge.enabled ? 'Lounge: ON' : 'Lounge: OFF'),
        h('button', { class: 'small', onclick: () => triggerBrainstorm() }, lounge.busy ? 'Researching…' : 'Brainstorm'),
        h('button', { class: 'small', onclick: () => CBM.setMode('crew', { view: 'desk' }) }, sum.desk_running ? 'Desk: ON' : 'Desk')));

    const stage = h('section', { class: 'of-stage' },
      h('div', { class: 'of-stage-head' },
        h('span', {}, h('b', { text: '❯ AGENT OFFICE' }), ' · max 4 concurrent workstations · click an agent to inspect'),
        h('div', { class: 'of-stage-acts' },
          h('span', { text: sum.web ? 'web: on' : 'web: off' }),
          h('span', { text: `level ${sum.level ?? 0}` }))),
      st.canvas,
      h('div', { class: 'of-legend' },
        h('span', { class: 'of-leg' }, h('span', { class: 'of-swatch', style: `background:${EXEC_COLOR.claude}` }), 'Claude'),
        h('span', { class: 'of-leg' }, h('span', { class: 'of-swatch', style: `background:${EXEC_COLOR.gemini}` }), 'Gemini'),
        h('span', { class: 'of-leg' }, h('span', { class: 'of-swatch', style: `background:${EXEC_COLOR.local}` }), 'Local / Ollama'),
        h('span', { class: 'of-leg' }, h('span', { class: 'of-swatch', style: `background:${EXEC_COLOR.idle}` }), 'Idle / Lounge')));

    const runningCol = h('section', { class: 'of-col' },
      h('div', { class: 'of-col-head' }, h('span', { text: 'Running' }), h('span', { text: `${runningSlots.length}/${MAX_AGENTS}` })),
      runningSlots.length ? runningSlots.map((s) => h('div', { class: 'of-card' + (st.selected === s.slot ? ' sel' : ''),
        onclick: () => { st.selected = s.slot; paint(); } },
        h('div', { class: 'of-card-top' },
          h('span', { class: 'of-pill ' + (s.state === 'approval' ? 'warn' : 'run'), text: `Desk ${s.slot}` }),
          h('span', { class: 'of-pill accent', text: s.executor || 'local' }),
          h('span', { style: 'margin-left:auto;color:var(--muted)', text: elapsed(s.started) })),
        h('div', { class: 'of-card-title', text: s.title }),
        h('div', { class: 'of-card-sub', text: s.status }),
        h('div', { class: 'of-card-acts' },
          h('button', { class: 'small', onclick: (e) => { e.stopPropagation(); CBM.setMode('dispatch', { view: 'tasks', task: s.task_id }); } },
            s.state === 'approval' ? 'Approve' : 'Open'),
          s.desk_slot ? h('button', { class: 'small', onclick: (e) => { e.stopPropagation(); CBM.setMode('crew', { view: 'desk' }); } }, `VM :${s.desk_slot}`) : null)))
        : h('div', { class: 'of-empty', text: 'All 4 desks are clear. Type a command above to start an agent.' }));

    const idleCol = h('section', { class: 'of-col' },
      h('div', { class: 'of-col-head' }, h('span', { text: 'Idle & Queue' }), h('span', { text: `${idleSlots.length} open` })),
      idleSlots.map((s) => h('div', { class: 'of-card' + (st.selected === s.slot ? ' sel' : ''),
        onclick: () => { st.selected = s.slot; paint(); } },
        h('div', { class: 'of-card-top' },
          h('span', { class: 'of-pill', text: `Desk ${s.slot}` }),
          h('span', { style: 'color:var(--muted)', text: AGENT_NAMES[s.slot - 1] })),
        h('div', { class: 'of-card-sub', text: `${s.role || AGENT_ROLES[s.slot - 1]} · ${lounge.enabled ? 'coordinating in lounge' : 'standing by'}` }))),
      (d.queued || []).map((q) => h('div', { class: 'of-card', onclick: () => CBM.setMode('dispatch', { view: 'tasks', task: q.task_id }) },
        h('div', { class: 'of-card-top' }, h('span', { class: 'of-pill warn', text: 'queued' })),
        h('div', { class: 'of-card-title', text: q.title }))));

    const chatsCol = h('section', { class: 'of-col' },
      h('div', { class: 'of-col-head' }, h('span', { text: 'Active Chats' }), h('span', { text: String((d.chats || []).length) })),
      (d.chats || []).length ? d.chats.map((c) => h('div', { class: 'of-card',
        onclick: () => CBM.setMode('dispatch', c.task_id ? { view: 'tasks', task: c.task_id } : {}) },
        h('div', { class: 'of-card-top' },
          h('span', { class: 'of-pill ' + (c.active ? 'run' : ''), text: c.active ? 'active' : (c.state || 'chat') }),
          h('span', { style: 'margin-left:auto;color:var(--muted)', text: CBM.ago(c.at) })),
        h('div', { class: 'of-card-title', text: c.title }),
        c.preview ? h('div', { class: 'of-card-sub', text: c.preview }) : null))
        : h('div', { class: 'of-empty', text: 'No active chats yet.' }));

    const ideas = lounge.ideas || [];
    const ideasBoard = h('section', { class: 'of-ideas' },
      h('div', { class: 'of-col-head' },
        h('span', { text: '❯ Downtime Venture & Money Research' }),
        h('div', { style: 'display:flex;gap:6px;align-items:center' },
          h('span', { text: lounge.busy ? 'agents researching…' : `${ideas.length} opportunities` }),
          h('button', { class: 'small', onclick: () => triggerBrainstorm() }, 'New Research'))),
      ideas.length ? h('div', { class: 'of-ideas-grid' }, ideas.map((idea) => h('div', { class: 'of-card' },
        h('div', { class: 'of-card-top' },
          h('span', { class: 'of-pill accent', text: idea.proposed_by || 'Team' }),
          h('span', { class: 'of-pill ' + (idea.effort === 'low' ? 'run' : idea.effort === 'high' ? 'warn' : ''), text: `${idea.effort || 'medium'} effort` }),
          h('span', { style: 'margin-left:auto;color:var(--fresh);font-weight:600', text: idea.est_revenue || '' })),
        h('div', { class: 'of-card-title', text: idea.title }),
        h('div', { class: 'of-card-sub', text: idea.summary }),
        h('div', { class: 'of-idea-meta' },
          h('span', { text: `model: ${idea.model || 'TBD'}` }),
          idea.votes > 1 ? h('span', { text: `· refined ×${idea.votes}` }) : null),
        idea.next_step ? h('div', { class: 'of-idea-next', text: `next: ${idea.next_step}` }) : null,
        (idea.sources || []).length ? h('div', { class: 'of-idea-srcs' },
          idea.sources.map((src) => h('a', { href: src.url, target: '_blank', rel: 'noopener noreferrer', text: `↗ ${(src.title || src.url).slice(0, 36)}` }))) : null,
        h('div', { class: 'of-card-acts' },
          h('button', { class: 'small primary', onclick: () => dispatchIdea(idea) }, 'Dispatch to Build'),
          h('button', { class: 'small', onclick: () => triggerBrainstorm({ idea_id: idea.id }) }, 'Discuss'),
          h('button', { class: 'small', onclick: () => dismissIdea(idea.id) }, 'Dismiss')))))
        : h('div', { class: 'of-empty', text: 'Idle agents are warming up in the lounge. Click Brainstorm or wait a moment for researched opportunities.' }));

    st.main.replaceChildren(h('div', { class: 'of-wrap' },
      bar,
      st.err ? h('div', { class: 'of-pill warn', text: st.err }) : null,
      stage,
      ideasBoard,
      h('div', { class: 'of-grid' }, runningCol, idleCol, chatsCol)));

    paintDetail();
    if (!st.raf) st.raf = requestAnimationFrame(loop);
  }

  CBM.registerMode('office', {
    label: 'Office',
    badge: (ws) => (ws && ws.office ? ws.office.running || 0 : 0),
    render(main, detail) {
      st.main = main;
      st.detail = detail;
      paint();
      fetchOffice();
    },
    poll() {
      if (CBM.S.route.m === 'office') fetchOffice();
    },
    resize() { drawOffice(); },
  });
})();

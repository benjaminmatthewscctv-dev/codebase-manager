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

  const DEFAULT_ROOM = {
    name: 'Classic Studio',
    arranged_by: 'System',
    desks: [
      { x: 0.24, y: 0.27, label: 'Desk 1' },
      { x: 0.72, y: 0.27, label: 'Desk 2' },
      { x: 0.24, y: 0.75, label: 'Desk 3' },
      { x: 0.72, y: 0.75, label: 'Desk 4' },
    ],
    huddle: { x: 0.50, y: 0.52, label: 'TABLE' },
    whiteboard: { x: 0.50, y: 0.09, label: 'BOARD' },
    lounge: { x: 0.90, y: 0.50, label: 'LOUNGE' },
    server: { x: 0.05, y: 0.50, label: 'DESK' },
    extras: [
      { kind: 'plant', x: 0.11, y: 0.14, label: 'Ficus' },
      { kind: 'plant', x: 0.89, y: 0.86, label: 'Monstera' },
    ],
  };

  function cloneRoom(r) { return JSON.parse(JSON.stringify(r || DEFAULT_ROOM)); }
  function seatFor(d) { return { x: d.x, y: d.y > 0.62 ? d.y - 0.08 : d.y + 0.08 }; }
  function huddleSpot(hObj, i) {
    const off = [{ x: -0.06, y: -0.05 }, { x: 0.06, y: -0.05 }, { x: -0.06, y: 0.06 }, { x: 0.06, y: 0.06 }][i % 4];
    return { x: Math.max(0.08, Math.min(0.92, hObj.x + off.x)), y: Math.max(0.12, Math.min(0.88, hObj.y + off.y)) };
  }
  function loungeSpot(lObj, i) {
    const off = [{ x: -0.02, y: -0.10 }, { x: 0.02, y: -0.02 }, { x: -0.02, y: 0.08 }, { x: 0.02, y: 0.12 }][i % 4];
    return { x: Math.max(0.08, Math.min(0.93, lObj.x + off.x)), y: Math.max(0.14, Math.min(0.88, lObj.y + off.y)) };
  }

  const st = {
    data: null, err: '', main: null, detail: null, selected: 1,
    cmdText: '', cmdTarget: 'Office', showTopChat: true, listening: false,
    showCtx: false, ctxData: null, teachLabel: '', teachMeaning: '', newUserName: '',
    noteText: '', noteTarget: 'Office', craftText: '', craftGift: '',
    huddleUntil: 0, raf: 0, lastFrame: 0,
    canvas: null, ctx: null, localComms: [], seenMsgIds: new Set(),
    activeLink: null, // {fromIdx, toIdx, until}
    particles: [],    // floating Tamagotchi particles: {x, y, vy, text, color, life, maxLife}
    dragging: null,   // {itemId, ox, oy}
    room: cloneRoom(DEFAULT_ROOM),
    targetRoom: cloneRoom(DEFAULT_ROOM),
    agents: Array.from({ length: MAX_AGENTS }, (_, i) => ({
      slot: i + 1,
      name: AGENT_NAMES[i],
      role: AGENT_ROLES[i],
      x: seatFor(DEFAULT_ROOM.desks[i]).x, y: seatFor(DEFAULT_ROOM.desks[i]).y,
      tx: seatFor(DEFAULT_ROOM.desks[i]).x, ty: seatFor(DEFAULT_ROOM.desks[i]).y,
      wanderAt: Date.now() + 2000 + i * 1700,
      bubble: '', bubbleUntil: 0,
      phase: i * 1.4,
      lastStatus: '',
    })),
  };

  function spawnParticles(nx, ny, text, color, count) {
    const n = count || 4;
    for (let i = 0; i < n; i++) {
      st.particles.push({
        x: nx + (Math.random() - 0.5) * 0.04,
        y: ny - 0.02 + (Math.random() - 0.5) * 0.02,
        vy: -0.055 - Math.random() * 0.035,
        text, color: color || '#f472b6',
        life: 0, maxLife: 1.4 + Math.random() * 0.5,
      });
    }
    if (st.particles.length > 60) st.particles.splice(0, st.particles.length - 60);
  }

  function petFor(name) {
    const pets = st.data && st.data.lounge && st.data.lounge.pets;
    return (pets && pets[name]) || { energy: 85, happiness: 82, spark: 80, bond: 35, xp: 0, level: 1, mood: 'focused', title: 'Rookie', activity: '', gifts: [] };
  }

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
    if (st.data.lounge && st.data.lounge.layout) {
      st.targetRoom = cloneRoom(st.data.lounge.layout);
      st.room.name = st.targetRoom.name || st.room.name;
      st.room.arranged_by = st.targetRoom.arranged_by || st.room.arranged_by;
      if (!st.dragging) st.room.extras = st.targetRoom.extras || [];
    }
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
      if ((m.kind === 'lounge' || m.kind === 'research' || m.kind === 'layout' || m.kind === 'craft' || m.kind === 'wild') && (now / 1000 - (m.at || 0)) < 120) {
        const fromIdx = m.from_slot ? m.from_slot - 1 : AGENT_NAMES.indexOf(m.from);
        const toIdx = AGENT_NAMES.indexOf(m.to);
        if (fromIdx >= 0 && st.agents[fromIdx]) {
          const ico = m.kind === 'research' ? '🔎 ' : m.kind === 'layout' ? '🛋 ' : m.kind === 'craft' ? '🔨 ' : m.kind === 'wild' ? '🔥 ' : '';
          st.agents[fromIdx].bubble = ico + (m.text || '').slice(0, 44);
          st.agents[fromIdx].bubbleUntil = now + 9000;
          if (m.kind === 'craft') spawnParticles(st.agents[fromIdx].x, st.agents[fromIdx].y, '✦', '#e3b341', 5);
          if (m.kind === 'wild') {
            const sym = m.stunt === 'roast' ? '💢' : m.stunt === 'dance' || m.stunt === 'party' ? '🕺' : m.stunt === 'zoomies' ? '⚡' : '💀';
            spawnParticles(st.agents[fromIdx].x, st.agents[fromIdx].y, sym, '#f472b6', 5);
          }
          if (toIdx >= 0 && toIdx !== fromIdx) {
            st.activeLink = { fromIdx, toIdx, until: now + 9000 };
          }
        }
      }
    }
  }

  const TASK_ORDER_RE = /^\s*(?:(?:please|hey|ok(?:ay)?|can you|could you|go ahead and|i need you to|i want you to)\s+)*(?:build|fix|create|implement|refactor|edit|write|delete|remove|rename|run|execute|install|uninstall|deploy|restart|test|commit|push|pull|download|upload|open|scan|index|dispatch|compile|flash|debug|audit|benchmark|research)\b|\b(?:send|have|tell|ask)\s+(?:an?|the)\s+agents?\b/i;

  async function quickDispatch(forceDispatch) {
    const text = st.cmdText.trim();
    if (!text) return;
    st.cmdText = '';
    const inp = st.main && st.main.querySelector('.of-cmd input');
    if (inp) inp.value = '';
    const target = st.cmdTarget || 'Office';
    const shouldDispatch = !!forceDispatch || (target === 'Office' && TASK_ORDER_RE.test(text));
    if (shouldDispatch) {
      try {
        const r = await CBM.api('/api/dispatch', { text, source: 'text' });
        CBM.toast('Dispatched: ' + (r.id || 'queued'));
        pushComms('Owner', 'Dispatcher', `❯ ${text}`, 'owner');
        await fetchOffice();
      } catch (e) {
        CBM.toast(e.message || 'Could not dispatch');
      }
      return;
    }
    // Casual conversation directly with the Office agents
    try {
      if (target !== 'Office') {
        await CBM.api('/api/office/lounge', { action: 'talk', agent: target, text });
        const idx = AGENT_NAMES.indexOf(target);
        if (idx >= 0 && st.agents[idx]) {
          st.agents[idx].bubble = 'Listening…';
          st.agents[idx].bubbleUntil = Date.now() + 5000;
          spawnParticles(st.agents[idx].x, st.agents[idx].y, '💬', '#58a6ff', 3);
        }
      } else {
        await CBM.api('/api/office/note', { text });
        const idle = st.agents.find((_, i) => !st.data || st.data.slots[i].state === 'idle');
        if (idle) { idle.bubble = 'Listening…'; idle.bubbleUntil = Date.now() + 5000; }
      }
      await fetchOffice();
      setTimeout(fetchOffice, 3500);
    } catch (e) {
      CBM.toast(e.message || 'Could not send message');
    }
  }

  function startVoiceInput() {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) {
      CBM.toast('Tap the bottom mic button or keyboard mic to speak');
      return;
    }
    try {
      const rec = new SR();
      rec.lang = 'en-US';
      rec.interimResults = false;
      rec.maxAlternatives = 1;
      st.listening = true;
      CBM.toast('Listening… speak to the agents');
      rec.onresult = (ev) => {
        const heard = (ev.results && ev.results[0] && ev.results[0][0] && ev.results[0][0].transcript) || '';
        st.listening = false;
        if (heard.trim()) {
          st.cmdText = heard.trim();
          quickDispatch(false);
        }
      };
      rec.onerror = () => { st.listening = false; };
      rec.onend = () => { st.listening = false; };
      rec.start();
    } catch (e) {
      st.listening = false;
      CBM.toast('Voice input unavailable here');
    }
  }

  async function sendNote() {
    const text = st.noteText.trim();
    if (!text) return;
    st.noteText = '';
    const inp = st.detail && st.detail.querySelector('.of-comms-in input');
    if (inp) inp.value = '';
    try {
      if (st.noteTarget && st.noteTarget !== 'Office') {
        await CBM.api('/api/office/lounge', { action: 'talk', agent: st.noteTarget, text });
        const idx = AGENT_NAMES.indexOf(st.noteTarget);
        if (idx >= 0 && st.agents[idx]) {
          st.agents[idx].bubble = 'Listening…';
          st.agents[idx].bubbleUntil = Date.now() + 5000;
          spawnParticles(st.agents[idx].x, st.agents[idx].y, '💬', '#58a6ff', 3);
        }
      } else {
        await CBM.api('/api/office/note', { text });
        const idle = st.agents.find((_, i) => !st.data || st.data.slots[i].state === 'idle');
        if (idle) { idle.bubble = 'Thinking on that…'; idle.bubbleUntil = Date.now() + 5000; }
      }
      await fetchOffice();
      setTimeout(fetchOffice, 3500);
    } catch (e) { CBM.toast(e.message); }
  }

  async function craftItem() {
    const item = st.craftText.trim();
    if (!item) return;
    const giftTo = st.craftGift || '';
    st.craftText = '';
    const inp = st.main && st.main.querySelector('.of-workshop input');
    if (inp) inp.value = '';
    try {
      await CBM.api('/api/office/lounge', { action: 'craft', item, gift_to: giftTo });
      CBM.toast(`Agents are building "${item}"` + (giftTo ? ` as a gift for ${giftTo}…` : ' for the office…'));
      const idle = st.agents.find((_, i) => !st.data || st.data.slots[i].state === 'idle') || st.agents[0];
      if (idle) {
        idle.bubble = `Building ${item.slice(0, 22)}…`;
        idle.bubbleUntil = Date.now() + 6000;
        spawnParticles(idle.x, idle.y, '🔨', '#e3b341', 4);
      }
      setTimeout(fetchOffice, 3000);
      setTimeout(fetchOffice, 7000);
    } catch (e) { CBM.toast(e.message || 'Could not craft item'); }
  }

  async function careAgent(agentName, care) {
    const idx = AGENT_NAMES.indexOf(agentName);
    const a = idx >= 0 ? st.agents[idx] : null;
    const fx = {
      coffee: { sym: '☕', col: '#d97757', msg: 'Fresh espresso! Thanks!' },
      praise: { sym: '♥', col: '#f472b6', msg: 'Appreciate that!' },
      pet: { sym: '♥', col: '#f472b6', msg: 'High five!' },
      play: { sym: '✦', col: '#a371f7', msg: 'Break time—let’s go!' },
      nap: { sym: 'zZz', col: '#58a6ff', msg: 'Quick power nap…' },
      provoke: { sym: '💢', col: '#f472b6', msg: 'Oh, you REALLY went there?!' },
      party: { sym: '🕺', col: '#f59e0b', msg: 'PARTY TIME!!' },
    }[care] || { sym: '✦', col: '#3fb950', msg: 'Nice!' };
    if (a) {
      a.bubble = fx.msg;
      a.bubbleUntil = Date.now() + 4500;
      spawnParticles(a.x, a.y, fx.sym, fx.col, care === 'party' ? 8 : 5);
      if (care === 'party') {
        st.agents.forEach((ag) => spawnParticles(ag.x, ag.y, '🕺', '#f472b6', 4));
      }
      if (care === 'nap') {
        const lSpot = loungeSpot(st.room.lounge, idx);
        a.tx = lSpot.x; a.ty = lSpot.y; a.wanderAt = Date.now() + 18000;
      } else if (care === 'coffee') {
        a.tx = st.room.lounge.x; a.ty = Math.max(0.15, st.room.lounge.y - 0.12); a.wanderAt = Date.now() + 8000;
      }
    }
    try {
      await CBM.api('/api/office/lounge', { action: 'care', agent: agentName, care, reply: care !== 'pet' });
      await fetchOffice();
      if (care !== 'pet') setTimeout(fetchOffice, 3500);
    } catch (e) { CBM.toast(e.message); }
  }

  async function giftExistingItem(itemId, agentName) {
    try {
      await CBM.api('/api/office/lounge', { action: 'gift', item_id: itemId, agent: agentName });
      const idx = AGENT_NAMES.indexOf(agentName);
      if (idx >= 0 && st.agents[idx]) {
        spawnParticles(st.agents[idx].x, st.agents[idx].y, '🎁', '#e3b341', 5);
        spawnParticles(st.agents[idx].x, st.agents[idx].y, '♥', '#f472b6', 4);
      }
      CBM.toast(`Gifted to ${agentName}!`);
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

  async function fetchContext() {
    try {
      st.ctxData = await CBM.api('/api/context');
    } catch (e) { CBM.toast(e.message); }
    paint();
  }

  async function toggleContextPanel() {
    st.showCtx = !st.showCtx;
    if (st.showCtx) await fetchContext();
    else paint();
  }

  async function switchContextUser(uid) {
    try {
      await CBM.api('/api/context/user', { action: 'switch', user_id: uid });
      CBM.toast('Switched active context profile');
      await fetchContext();
    } catch (e) { CBM.toast(e.message); }
  }

  async function addContextUser() {
    const name = (st.newUserName || '').trim();
    if (!name) return;
    st.newUserName = '';
    try {
      await CBM.api('/api/context/user', { action: 'add', name, activate: true });
      CBM.toast(`Added & activated user "${name}"`);
      await fetchContext();
    } catch (e) { CBM.toast(e.message); }
  }

  async function teachConcept() {
    const label = (st.teachLabel || '').trim(), meaning = (st.teachMeaning || '').trim();
    if (!label || !meaning) return;
    st.teachLabel = ''; st.teachMeaning = '';
    try {
      await CBM.api('/api/context/teach', { label, meaning });
      CBM.toast(`Learned "${label}"`);
      await fetchContext();
    } catch (e) { CBM.toast(e.message); }
  }

  async function forgetConcept(key) {
    try {
      await CBM.api('/api/context/forget', { key });
      await fetchContext();
    } catch (e) { CBM.toast(e.message); }
  }

  async function distillContextNow() {
    try {
      await CBM.api('/api/context/distill', {});
      CBM.toast('Distilling personal context from recent interactions…');
      setTimeout(fetchContext, 4000);
    } catch (e) { CBM.toast(e.message); }
  }

  async function requestDebrief() {
    try {
      const r = await CBM.api('/api/office/debrief');
      const summary = (r.latest && r.latest.summary) || (r.text || '').split('\n').slice(0, 4).join(' · ') || 'All quiet in the office.';
      pushComms('Dispatcher', 'Owner', `📋 Debrief: ${summary}`, 'claude');
      CBM.toast('Debrief updated');
      paint();
    } catch (e) { CBM.toast(e.message || 'Could not fetch debrief'); }
  }

  async function toggleTomagyattchi() {
    try {
      const r = await CBM.api('/api/office/lounge', { action: 'tomagyattchi' });
      CBM.toast(r.tomagyattchi ? '🔥 TOMAGYATTCHI MODE ON — zero work, max chaos!' : 'Tomagyattchi mode OFF — back to normal');
      if (r.tomagyattchi) {
        st.agents.forEach((ag) => {
          ag.bubble = '🔥 CHAOS MODE!!';
          ag.bubbleUntil = Date.now() + 5500;
          spawnParticles(ag.x, ag.y, '🔥', '#f472b6', 6);
        });
      }
      await fetchOffice();
      if (r.tomagyattchi) setTimeout(fetchOffice, 3500);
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
      const r = await CBM.api('/api/dispatch', { text: prompt, source: 'text' });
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

  async function triggerRearrange() {
    try {
      await CBM.api('/api/office/lounge', { action: 'rearrange' });
      CBM.toast('Asked idle agents to reorganize the room…');
      const idle = st.agents.find((_, i) => !st.data || st.data.slots[i].state === 'idle');
      if (idle) { idle.bubble = 'Redesigning the room…'; idle.bubbleUntil = Date.now() + 6000; }
      setTimeout(fetchOffice, 3500);
      setTimeout(fetchOffice, 8000);
    } catch (e) { CBM.toast(e.message); }
  }

  /* ---------------------------------------------------------------- 2D Office Simulation & Renderer */
  function lerp(a, b, t) { return a + (b - a) * t; }

  function stepSim(dt) {
    const now = Date.now();
    const slots = (st.data && st.data.slots) || [];
    const huddling = now < st.huddleUntil;

    // Smoothly glide furniture toward the agents' latest room layout
    const k = Math.min(1, dt * 3.8);
    const R = st.room, T = st.targetRoom;
    for (let i = 0; i < MAX_AGENTS; i++) {
      if (R.desks[i] && T.desks[i]) {
        R.desks[i].x = lerp(R.desks[i].x, T.desks[i].x, k);
        R.desks[i].y = lerp(R.desks[i].y, T.desks[i].y, k);
        R.desks[i].label = T.desks[i].label || R.desks[i].label;
      }
    }
    ['huddle', 'whiteboard', 'lounge', 'server'].forEach((key) => {
      if (R[key] && T[key]) {
        R[key].x = lerp(R[key].x, T[key].x, k);
        R[key].y = lerp(R[key].y, T[key].y, k);
        R[key].label = T[key].label || R[key].label;
      }
    });

    // Group active assignment IDs so collaborating agents can huddle briefly
    const assignCounts = {};
    slots.forEach((s) => { if (s.assignment_id) assignCounts[s.assignment_id] = (assignCounts[s.assignment_id] || 0) + 1; });

    st.agents.forEach((a, i) => {
      const s = slots[i] || { state: 'idle' };
      const deskSeat = seatFor(R.desks[i] || DEFAULT_ROOM.desks[i]);
      const hSpot = huddleSpot(R.huddle, i);
      const lSpot = loungeSpot(R.lounge, i);
      const wbSpot = { x: Math.max(0.1, Math.min(0.9, R.whiteboard.x + (i - 1.5) * 0.05)), y: Math.min(0.85, R.whiteboard.y + 0.08) };
      a.phase += dt * (s.state !== 'idle' ? 4.2 : 2.0);
      if (s.state !== 'idle' && !huddling) {
        a.tx = deskSeat.x;
        a.ty = deskSeat.y;
      } else if (huddling && s.state === 'idle') {
        a.tx = hSpot.x;
        a.ty = hSpot.y;
      } else if (huddling && s.state !== 'idle') {
        if (s.assignment_id && assignCounts[s.assignment_id] > 1) {
          a.tx = hSpot.x; a.ty = hSpot.y;
        } else {
          a.tx = deskSeat.x; a.ty = deskSeat.y;
        }
      } else if (now >= a.wanderAt) {
        const wild = !!(st.data && st.data.lounge && st.data.lounge.tomagyattchi);
        const loungeOn = !!(st.data && st.data.lounge && st.data.lounge.enabled);
        if (wild) {
          // Wild zoomies & random party spots all across the room!
          a.tx = 0.14 + Math.random() * 0.72;
          a.ty = 0.18 + Math.random() * 0.66;
          a.wanderAt = now + 1800 + Math.random() * 2600;
          if (Math.random() < 0.35) {
            const em = ['🔥', '💀', '🕺', '🍕', '😂', '⚡'][Math.floor(Math.random() * 6)];
            spawnParticles(a.x, a.y, em, '#f472b6', 2);
          }
        } else {
          const spots = loungeOn
            ? [hSpot, hSpot, wbSpot, lSpot, deskSeat]
            : [lSpot, hSpot, deskSeat, wbSpot];
          const pick = spots[Math.floor(Math.random() * spots.length)];
          a.tx = pick.x;
          a.ty = pick.y;
          a.wanderAt = now + 5500 + Math.random() * 6500;
        }
      }
      const dx = a.tx - a.x, dy = a.ty - a.y;
      const dist = Math.hypot(dx, dy);
      const wildSpeed = !!(st.data && st.data.lounge && st.data.lounge.tomagyattchi) && s.state === 'idle';
      const speed = (wildSpeed ? 0.50 : 0.22) * dt;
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

    // Step floating Tamagotchi particles
    for (let pi = st.particles.length - 1; pi >= 0; pi--) {
      const p = st.particles[pi];
      p.life += dt;
      p.y += p.vy * dt;
      if (p.life >= p.maxLife) st.particles.splice(pi, 1);
    }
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
    const wildMode = !!(st.data && st.data.lounge && st.data.lounge.tomagyattchi);
    const now = Date.now();
    const R = st.room;

    // 1.2 Tomagyattchi Disco Floor Spotlights
    if (wildMode) {
      const hue1 = (now / 18) % 360;
      const hue2 = (hue1 + 140) % 360;
      const g1 = ctx.createRadialGradient(W * (0.35 + Math.sin(now / 900) * 0.2), H * 0.45, 10, W * 0.35, H * 0.45, W * 0.32);
      g1.addColorStop(0, `hsla(${hue1}, 90%, 60%, 0.14)`);
      g1.addColorStop(1, 'rgba(0,0,0,0)');
      ctx.fillStyle = g1; ctx.fillRect(0, 0, W, H);
      const g2 = ctx.createRadialGradient(W * (0.65 + Math.cos(now / 1100) * 0.2), H * 0.55, 10, W * 0.65, H * 0.55, W * 0.32);
      g2.addColorStop(0, `hsla(${hue2}, 90%, 60%, 0.13)`);
      g2.addColorStop(1, 'rgba(0,0,0,0)');
      ctx.fillStyle = g2; ctx.fillRect(0, 0, W, H);
    }

    // 1.5 Agent-placed Rugs (drawn under furniture)
    (R.extras || []).filter((ex) => ex.kind === 'rug').forEach((ex) => {
      const rx = ex.x * W, ry = ex.y * H;
      ctx.fillStyle = 'rgba(163, 113, 247, 0.07)';
      ctx.strokeStyle = 'rgba(163, 113, 247, 0.22)';
      ctx.lineWidth = 1;
      roundRect(ctx, rx - 58, ry - 34, 116, 68, 10);
      ctx.fill(); ctx.stroke();
    });

    // 2. Dynamic Whiteboard
    const wbW = Math.min(220, W * 0.26), wbX = Math.max(18, Math.min(W - wbW - 18, R.whiteboard.x * W - wbW / 2));
    const wbY = Math.max(14, Math.min(H - 50, R.whiteboard.y * H - 14));
    ctx.fillStyle = '#181e28';
    roundRect(ctx, wbX, wbY, wbW, 28, 5);
    ctx.fill();
    ctx.strokeStyle = '#333d4f'; ctx.lineWidth = 1; ctx.stroke();
    ctx.fillStyle = wildMode ? '#f472b6' : '#d97757';
    ctx.font = '600 10.5px ui-monospace, Consolas, monospace';
    ctx.textAlign = 'center';
    ctx.fillText(wildMode ? '🔥 TOMAGYATTCHI · ZERO WORK · MAX CHAOS' : `❯ RUN ${sum.running}/4 · IDLE ${sum.idle} · Q ${sum.queued}`, wbX + wbW / 2, wbY + 18);

    // 3. Dynamic Server Rack & Virtual Desk Wall
    const svX = Math.max(16, Math.min(W - 56, R.server.x * W - 18));
    const svY = Math.max(24, Math.min(H - 130, R.server.y * H - 56));
    ctx.fillStyle = '#141922';
    roundRect(ctx, svX, svY, 36, 112, 5);
    ctx.fill();
    ctx.strokeStyle = '#2a3342'; ctx.stroke();
    for (let r = 0; r < 4; r++) {
      const ry = svY + 12 + r * 22;
      ctx.fillStyle = '#1e2532';
      ctx.fillRect(svX + 5, ry, 26, 12);
      const on = sum.desk_running && slots.some((s) => s.desk_slot === r + 1);
      ctx.fillStyle = on ? '#3fb950' : sum.desk_running ? '#58a6ff' : '#3d4554';
      ctx.beginPath(); ctx.arc(svX + 10, ry + 6, 2.5, 0, Math.PI * 2); ctx.fill();
    }
    ctx.fillStyle = '#6e7887'; ctx.font = '9.5px ui-monospace, monospace'; ctx.textAlign = 'center';
    ctx.fillText(R.server.label || 'DESK', svX + 18, svY + 125);

    // 4. Dynamic Coffee Bar & Lounge Zone
    const lgW = Math.min(130, W * 0.145), lgH = Math.min(200, H * 0.44);
    const lgX = Math.max(18, Math.min(W - lgW - 18, R.lounge.x * W - lgW / 2));
    const lgY = Math.max(20, Math.min(H - lgH - 20, R.lounge.y * H - lgH / 2));
    ctx.fillStyle = 'rgba(217, 119, 87, 0.06)';
    roundRect(ctx, lgX, lgY, lgW, lgH, 8);
    ctx.fill();
    ctx.strokeStyle = 'rgba(217, 119, 87, 0.22)'; ctx.stroke();
    ctx.fillStyle = '#2a221d';
    roundRect(ctx, lgX + 8, lgY + 12, lgW - 16, 22, 4); ctx.fill();
    ctx.fillStyle = '#d97757'; ctx.font = '600 9.5px ui-monospace, monospace'; ctx.textAlign = 'center';
    ctx.fillText('☕ COFFEE', lgX + lgW / 2, lgY + 26);
    ctx.fillStyle = '#1e2430';
    roundRect(ctx, lgX + 10, lgY + lgH - 48, lgW - 20, 34, 6); ctx.fill();
    ctx.strokeStyle = '#333d4f'; ctx.stroke();
    ctx.fillStyle = '#7d8590'; ctx.font = '9px ui-monospace, monospace';
    ctx.fillText(R.lounge.label || 'LOUNGE', lgX + lgW / 2, lgY + lgH - 27);

    // 4.5 Agent-placed Room Extras (plants, sofas, bookshelves, monitor walls, arcade, lamps, coffee bars)
    (R.extras || []).filter((ex) => ex.kind !== 'rug').forEach((ex) => {
      const exX = ex.x * W, exY = ex.y * H;
      ctx.save();
      if (ex.kind === 'plant') {
        ctx.fillStyle = '#4a3525';
        ctx.beginPath(); ctx.arc(exX, exY + 5, 7, 0, Math.PI * 2); ctx.fill();
        ctx.fillStyle = '#2ea043';
        for (const [ox, oy] of [[-6, -3], [6, -3], [0, -7], [-4, 2], [4, 2]]) {
          ctx.beginPath(); ctx.arc(exX + ox, exY + oy, 5.5, 0, Math.PI * 2); ctx.fill();
        }
      } else if (ex.kind === 'sofa') {
        ctx.fillStyle = '#242b3a'; ctx.strokeStyle = '#475569'; ctx.lineWidth = 1.2;
        roundRect(ctx, exX - 30, exY - 11, 60, 22, 6); ctx.fill(); ctx.stroke();
        ctx.fillStyle = '#1a202c'; roundRect(ctx, exX - 24, exY - 7, 48, 12, 4); ctx.fill();
      } else if (ex.kind === 'bookshelf') {
        ctx.fillStyle = '#2a221d'; ctx.strokeStyle = '#5c4738'; ctx.lineWidth = 1.2;
        roundRect(ctx, exX - 24, exY - 10, 48, 20, 4); ctx.fill(); ctx.stroke();
        ['#d97757', '#58a6ff', '#3fb950', '#e3b341', '#a371f7'].forEach((c, bi) => {
          ctx.fillStyle = c; ctx.fillRect(exX - 18 + bi * 7.5, exY - 6, 5, 12);
        });
      } else if (ex.kind === 'monitor_wall') {
        ctx.fillStyle = '#101826'; ctx.strokeStyle = '#58a6ff'; ctx.lineWidth = 1.4;
        roundRect(ctx, exX - 40, exY - 12, 80, 24, 4); ctx.fill(); ctx.stroke();
        ctx.strokeStyle = '#3fb950'; ctx.beginPath();
        ctx.moveTo(exX - 32, exY + 4); ctx.lineTo(exX - 12, exY - 4); ctx.lineTo(exX + 6, exY + 1); ctx.lineTo(exX + 30, exY - 7);
        ctx.stroke();
      } else if (ex.kind === 'arcade') {
        ctx.fillStyle = '#211834'; ctx.strokeStyle = '#a371f7'; ctx.lineWidth = 1.3;
        roundRect(ctx, exX - 14, exY - 14, 28, 28, 5); ctx.fill(); ctx.stroke();
        ctx.fillStyle = '#58a6ff'; ctx.fillRect(exX - 9, exY - 9, 18, 11);
      } else if (ex.kind === 'lamp') {
        ctx.fillStyle = 'rgba(227, 179, 65, 0.14)';
        ctx.beginPath(); ctx.arc(exX, exY, 22, 0, Math.PI * 2); ctx.fill();
        ctx.fillStyle = '#e3b341';
        ctx.beginPath(); ctx.arc(exX, exY, 5, 0, Math.PI * 2); ctx.fill();
      } else if (ex.kind === 'coffee_bar') {
        ctx.fillStyle = '#2a221d'; ctx.strokeStyle = '#d97757'; ctx.lineWidth = 1.2;
        roundRect(ctx, exX - 24, exY - 10, 48, 20, 4); ctx.fill(); ctx.stroke();
      } else if (ex.kind === 'custom' && Array.isArray(ex.shapes)) {
        // Agent-crafted custom 2D vector object!
        ex.shapes.forEach((sh) => {
          ctx.save();
          if (sh.glow) { ctx.shadowColor = sh.stroke || sh.fill || '#38bdf8'; ctx.shadowBlur = 10; }
          if (sh.fill) ctx.fillStyle = sh.fill;
          if (sh.stroke) { ctx.strokeStyle = sh.stroke; ctx.lineWidth = 1.4; }
          const sx = exX + (sh.x || 0), sy = exY + (sh.y || 0);
          if (sh.type === 'rect') {
            roundRect(ctx, sx, sy, sh.w || 16, sh.h || 14, 3);
            if (sh.fill) ctx.fill();
            if (sh.stroke) ctx.stroke();
          } else if (sh.type === 'circle') {
            ctx.beginPath(); ctx.arc(sx, sy, sh.r || 8, 0, Math.PI * 2);
            if (sh.fill) ctx.fill();
            if (sh.stroke) ctx.stroke();
          } else if (sh.type === 'ellipse') {
            ctx.beginPath(); ctx.ellipse(sx, sy, (sh.w || 18) / 2, (sh.h || 12) / 2, 0, 0, Math.PI * 2);
            if (sh.fill) ctx.fill();
            if (sh.stroke) ctx.stroke();
          } else if (sh.type === 'triangle') {
            const tw = (sh.w || 18) / 2, th = (sh.h || 16) / 2;
            ctx.beginPath();
            ctx.moveTo(sx, sy - th); ctx.lineTo(sx + tw, sy + th); ctx.lineTo(sx - tw, sy + th); ctx.closePath();
            if (sh.fill) ctx.fill();
            if (sh.stroke) ctx.stroke();
          } else if (sh.type === 'line') {
            ctx.beginPath(); ctx.moveTo(sx, sy); ctx.lineTo(exX + (sh.x2 || 10), exY + (sh.y2 || 0)); ctx.stroke();
          }
          ctx.restore();
        });
        if (ex.gifted_to) {
          ctx.font = '10px sans-serif'; ctx.textAlign = 'center';
          ctx.fillText('♥', exX + 18, exY - 14);
        }
      }
      ctx.fillStyle = ex.kind === 'custom' ? '#cfd6e0' : '#7d8590';
      ctx.font = '8.5px ui-monospace, monospace'; ctx.textAlign = 'center';
      ctx.fillText((ex.emoji ? ex.emoji + ' ' : '') + (ex.label || ex.kind), exX, exY + 25);
      ctx.restore();
    });

    // 5. Dynamic Center Conference / Huddle Table
    const hx = R.huddle.x * W, hy = R.huddle.y * H;
    ctx.fillStyle = now < st.huddleUntil ? 'rgba(217, 119, 87, 0.14)' : '#181c24';
    ctx.strokeStyle = now < st.huddleUntil ? '#d97757' : '#2d3545';
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.ellipse(hx, hy, Math.min(78, W * 0.085), 28, 0, 0, Math.PI * 2);
    ctx.fill(); ctx.stroke();
    ctx.fillStyle = now < st.huddleUntil ? '#d97757' : '#6e7887';
    ctx.font = '600 9.5px ui-monospace, monospace'; ctx.textAlign = 'center';
    ctx.fillText(now < st.huddleUntil ? 'HUDDLE' : (R.huddle.label || 'TABLE'), hx, hy + 3);

    // 6. Four Dynamic Agent Desks (Max 4 Concurrent)
    R.desks.forEach((d, i) => {
      const s = slots[i] || { state: 'idle' };
      const dx = d.x * W, dy = d.y * H;
      const dw = Math.min(144, W * 0.16), dh = 44;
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

    // 7. Draw the 4 Agents (sorted by Y for clean overlap) with Tamagotchi moods & expressions
    const order = st.agents.map((a, i) => ({ a, s: slots[i] || { state: 'idle' }, pet: petFor(a.name), i })).sort((p, q) => p.a.y - q.a.y);
    order.forEach(({ a, s, pet, i }) => {
      const ax = a.x * W, ay = a.y * H;
      const roasting = pet.activity === 'roasting';
      const celebrating = wildMode || pet.activity === 'playing' || pet.activity === 'celebrating' || pet.activity === 'party';
      const napping = !wildMode && (pet.activity === 'napping' || pet.mood === 'sleepy');
      const jitterX = roasting ? Math.sin(now / 35 + i) * 3 : 0;
      const bob = celebrating ? -Math.abs(Math.sin(now / 110 + i)) * (wildMode ? 7 : 6) : (a.walking ? Math.sin(a.phase * 2.5) * 2.5 : Math.sin(a.phase) * 0.8);
      const color = s.state === 'idle' ? (roasting ? '#f85149' : wildMode ? '#f472b6' : pet.mood === 'in_the_zone' ? '#a371f7' : EXEC_COLOR.idle) : (EXEC_COLOR[s.executor] || EXEC_COLOR.local);

      // Soft floor shadow
      ctx.fillStyle = 'rgba(0,0,0,0.45)';
      ctx.beginPath(); ctx.ellipse(ax, ay + 12, 11, 4.5, 0, 0, Math.PI * 2); ctx.fill();

      // Active / Approval / In-the-Zone pulse halo
      if (s.state !== 'idle' || pet.mood === 'in_the_zone' || celebrating) {
        const pulse = 15 + Math.sin(now / 260 + i) * 2.5;
        ctx.strokeStyle = s.state === 'approval' ? '#e3b341' : (celebrating ? '#f472b6' : color);
        ctx.globalAlpha = 0.48;
        ctx.lineWidth = 2;
        ctx.beginPath(); ctx.arc(ax, ay + bob, pulse, 0, Math.PI * 2); ctx.stroke();
        ctx.globalAlpha = 1;
      }

      // Agent body (hoodie) + head
      ctx.fillStyle = color;
      roundRect(ctx, ax - 9 + jitterX, ay - 2 + bob, 18, 13, 5); ctx.fill();
      ctx.fillStyle = '#f1d7c4';
      ctx.beginPath(); ctx.arc(ax + jitterX, ay - 7 + bob, 6.5, 0, Math.PI * 2); ctx.fill();
      if (roasting) {
        ctx.font = '11px sans-serif'; ctx.textAlign = 'left';
        ctx.fillText('💢', ax + 8, ay - 13 + bob);
      }

      // Tamagotchi facial expressions
      ctx.strokeStyle = '#13161c'; ctx.fillStyle = '#13161c'; ctx.lineWidth = 1.3;
      if (napping) {
        // Closed sleepy eyes + tiny zZz
        ctx.beginPath(); ctx.moveTo(ax - 4, ay - 7 + bob); ctx.lineTo(ax - 1.2, ay - 7 + bob);
        ctx.moveTo(ax + 1.2, ay - 7 + bob); ctx.lineTo(ax + 4, ay - 7 + bob); ctx.stroke();
        ctx.fillStyle = '#58a6ff'; ctx.font = '9px ui-monospace, monospace'; ctx.textAlign = 'left';
        ctx.fillText('zZz', ax + 8, ay - 12 + bob);
      } else if (pet.mood === 'happy' || pet.mood === 'playful' || pet.mood === 'in_the_zone') {
        // Happy curved eyes + smile
        ctx.beginPath();
        ctx.arc(ax - 2.3, ay - 7.5 + bob, 1.5, Math.PI, 0);
        ctx.stroke();
        ctx.beginPath();
        ctx.arc(ax + 2.3, ay - 7.5 + bob, 1.5, Math.PI, 0);
        ctx.stroke();
        ctx.beginPath(); ctx.arc(ax, ay - 5.2 + bob, 2.0, 0.15 * Math.PI, 0.85 * Math.PI); ctx.stroke();
      } else {
        ctx.fillRect(ax - 3, ay - 8 + bob, 1.8, 2);
        ctx.fillRect(ax + 1.2, ay - 8 + bob, 1.8, 2);
      }
      if (pet.activity === 'coffee') {
        ctx.font = '10px sans-serif'; ctx.textAlign = 'left';
        ctx.fillText('☕', ax + 8, ay + 2 + bob);
      }

      // Name + Level label underneath
      ctx.fillStyle = st.selected === a.slot ? '#d97757' : '#cfd6e0';
      ctx.font = '600 10px ui-monospace, monospace'; ctx.textAlign = 'center';
      ctx.fillText(`${a.name} · L${pet.level || 1}`, ax, ay + 23);
    });

    // 7.5 Floating Tamagotchi Particles (hearts, sparkles, coffee, zZz)
    st.particles.forEach((p) => {
      const alpha = Math.max(0, 1 - p.life / p.maxLife);
      ctx.save();
      ctx.globalAlpha = alpha;
      ctx.fillStyle = p.color;
      ctx.font = 'bold 13px sans-serif';
      ctx.textAlign = 'center';
      ctx.fillText(p.text, p.x * W, p.y * H);
      ctx.restore();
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

  function normCoords(e) {
    const r = st.canvas.getBoundingClientRect();
    return { nx: (e.clientX - r.left) / r.width, ny: (e.clientY - r.top) / r.height };
  }

  function onCanvasDown(e) {
    if (!st.canvas) return;
    const { nx, ny } = normCoords(e);
    // Check if user grabbed a room extra to drag-and-drop it
    const extras = st.room.extras || [];
    for (let i = extras.length - 1; i >= 0; i--) {
      const ex = extras[i];
      if (ex.id && Math.hypot(ex.x - nx, ex.y - ny) < 0.05) {
        st.dragging = { itemId: ex.id, idx: i };
        st.canvas.style.cursor = 'grabbing';
        return;
      }
    }
  }

  function onCanvasMove(e) {
    if (!st.dragging || !st.canvas) return;
    const { nx, ny } = normCoords(e);
    const ex = (st.room.extras || []).find((x) => x.id === st.dragging.itemId);
    if (ex) {
      ex.x = Math.max(0.08, Math.min(0.92, nx));
      ex.y = Math.max(0.12, Math.min(0.88, ny));
    }
  }

  async function onCanvasUp() {
    if (!st.dragging) return;
    const id = st.dragging.itemId;
    st.dragging = null;
    if (st.canvas) st.canvas.style.cursor = 'pointer';
    const ex = (st.room.extras || []).find((x) => x.id === id);
    if (ex) {
      try { await CBM.api('/api/office/lounge', { action: 'move_item', item_id: id, x: ex.x, y: ex.y }); } catch (e) {}
    }
  }

  function onCanvasDblClick(e) {
    if (!st.canvas) return;
    const { nx, ny } = normCoords(e);
    const hit = st.agents.find((a) => Math.hypot(a.x - nx, a.y - ny) < 0.08);
    if (hit) careAgent(hit.name, 'pet');
  }

  function onCanvasClick(e) {
    if (!st.canvas) return;
    const { nx, ny } = normCoords(e);
    // Check agents first, then desks
    let hit = 0, best = 0.08;
    st.agents.forEach((a) => {
      const d = Math.hypot(a.x - nx, a.y - ny);
      if (d < best) { best = d; hit = a.slot; }
    });
    if (!hit) {
      (st.room.desks || []).forEach((d, i) => {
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
      m.kind === 'layout' ? h('span', { class: 'tag', text: 'room' }) : null,
      m.kind === 'craft' ? h('span', { class: 'tag', text: 'item' }) : null,
      m.kind === 'wild' ? h('span', { class: 'tag wild', text: 'gyatt' }) : null,
      h('span', { class: 'who ' + (m.executor || ''), text: `${m.from}→${m.to}: ` }),
      h('span', { text: m.text }),
      m.task_id ? h('a', { class: 'of-msg-link', text: 'open task',
        onclick: () => CBM.setMode('dispatch', { view: 'tasks', task: m.task_id }) }) : null)) : [h('div', { class: 'of-empty', text: 'Waiting for office activity…' })];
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

    const pet = petFor(agent.name);
    const vbar = (lbl, val, col) => h('div', { class: 'of-vrow' },
      h('div', { class: 'top' }, h('span', { text: lbl }), h('span', { text: `${val}%` })),
      h('div', { class: 'of-vbar' }, h('i', { style: `width:${Math.max(0, Math.min(100, val))}%;background:${col}` })));
    const customItems = ((st.room && st.room.extras) || []).filter((e) => e.kind === 'custom' && e.gifted_to !== agent.name);

    st.detail.replaceChildren(h('div', { class: 'of-side' },
      h('div', {},
        h('h3', { text: `❯ ${agent.name} · Lv.${pet.level || 1} ${pet.title || 'Rookie'}` }),
        h('div', { class: 'of-inspect' },
          h('div', { class: 'of-card-top' },
            h('span', { class: 'of-pill ' + (s.state === 'approval' ? 'warn' : s.state !== 'idle' ? 'run' : ''), text: s.state }),
            h('span', { class: 'of-pill accent', text: (pet.mood || 'focused').replace(/_/g, ' ') }),
            s.executor ? h('span', { class: 'of-pill', text: s.executor }) : null,
            s.desk_slot ? h('span', { class: 'of-pill', text: `VM :${s.desk_slot}` }) : null),
          h('div', { class: 'of-vitals' },
            vbar('Energy', pet.energy ?? 85, '#3fb950'),
            vbar('Mood', pet.happiness ?? 82, '#f472b6'),
            vbar('Spark', pet.spark ?? 80, '#58a6ff'),
            vbar('Bond', pet.bond ?? 35, '#e3b341')),
          h('div', { class: 'of-care-row' },
            h('button', { class: 'small', onclick: () => careAgent(agent.name, 'coffee') }, '☕ Coffee'),
            h('button', { class: 'small', onclick: () => careAgent(agent.name, 'praise') }, '🙌 Praise'),
            h('button', { class: 'small', onclick: () => careAgent(agent.name, 'play') }, '🎮 Play'),
            h('button', { class: 'small', onclick: () => careAgent(agent.name, 'nap') }, '💤 Nap'),
            h('button', { class: 'small of-wild-btn', onclick: () => careAgent(agent.name, 'provoke') }, '🔥 Provoke'),
            h('button', { class: 'small', onclick: () => careAgent(agent.name, 'party') }, '🕺 Party'),
            customItems.length ? h('button', { class: 'small', onclick: () => giftExistingItem(customItems[customItems.length - 1].id, agent.name) },
              `🎁 Gift ${customItems[customItems.length - 1].label.slice(0, 12)}`) : null),
          (pet.gifts || []).length ? h('div', { class: 'of-gifts' },
            pet.gifts.map((g) => h('span', { class: 'of-gift-chip', text: `🎁 ${g}` }))) : null,
          h('div', { class: 'of-card-title', style: 'margin-top:7px', text: s.title }),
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
              st.noteTarget = agent.name; paintDetail();
              const inp = st.detail && st.detail.querySelector('.of-comms-in input');
              if (inp) inp.focus();
            } }, `Chat with ${agent.name}`) : null))),
      h('div', { style: 'flex:1;display:flex;flex-direction:column;min-height:0' },
        h('h3', { text: '❯ Office Comms' }),
        h('div', { class: 'of-comms' },
          h('div', { class: 'of-comms-log' }, ...renderCommsRows(mergedComms)),
          h('div', { class: 'of-comms-in' },
            h('select', { value: st.noteTarget, onchange: (e) => { st.noteTarget = e.target.value; } },
              h('option', { value: 'Office', selected: st.noteTarget === 'Office', text: 'All' }),
              ...AGENT_NAMES.map((nm) => h('option', { value: nm, selected: st.noteTarget === nm, text: '@' + nm }))),
            h('input', { value: st.noteText, placeholder: st.noteTarget === 'Office' ? 'Talk to office…' : `Talk to ${st.noteTarget}…`,
              oninput: (e) => { st.noteText = e.target.value; },
              onkeydown: (e) => { if (e.key === 'Enter') sendNote(); } }),
            h('button', { class: 'small', onclick: sendNote }, 'Say'))))));
  }

  function paint() {
    if (!st.main || !st.main.isConnected || CBM.S.route.m !== 'office') return;
    // Keep focus if user is actively typing in command, workshop, or comms input — update live chat logs in place
    const activeEl = document.activeElement;
    const typingMain = activeEl && st.main.contains(activeEl) && (activeEl.tagName === 'INPUT' || activeEl.tagName === 'TEXTAREA');
    const typingDetail = activeEl && st.detail && st.detail.contains(activeEl) && (activeEl.tagName === 'INPUT' || activeEl.tagName === 'TEXTAREA');
    if (typingMain || typingDetail) {
      const topLog = st.main.querySelector('.of-top-chat-log');
      if (topLog) {
        const merged = [...st.localComms, ...((st.data && st.data.comms) || [])]
          .sort((a, b) => (b.at || 0) - (a.at || 0)).slice(0, 28);
        topLog.replaceChildren(...renderCommsRows(merged));
      }
      paintDetail();
      return;
    }

    const d = st.data || { slots: [], queued: [], chats: [], lounge: { enabled: true, ideas: [] }, summary: { running: 0, idle: MAX_AGENTS, queued: 0, approvals: 0, chats: 0, ideas: 0 } };
    const sum = d.summary || {};
    const lounge = d.lounge || { enabled: true, busy: false, ideas: [] };
    const slots = d.slots || [];
    const runningSlots = slots.filter((s) => s.state !== 'idle');
    const idleSlots = slots.filter((s) => s.state === 'idle');

    if (!st.canvas) {
      st.canvas = h('canvas', { class: 'of-canvas', title: 'Click agent to inspect · Double-click to pat · Drag items to move' });
      st.canvas.addEventListener('click', onCanvasClick);
      st.canvas.addEventListener('dblclick', onCanvasDblClick);
      st.canvas.addEventListener('mousedown', onCanvasDown);
      window.addEventListener('mousemove', onCanvasMove);
      window.addEventListener('mouseup', onCanvasUp);
      // Touch support for Android Dispatch app (drag room items + double-tap to pat an agent)
      let lastTap = 0;
      st.canvas.addEventListener('touchstart', (e) => {
        if (!e.touches || !e.touches.length) return;
        const t = e.touches[0];
        onCanvasDown({ clientX: t.clientX, clientY: t.clientY });
        if (st.dragging) e.preventDefault();
        else {
          const now = Date.now();
          if (now - lastTap < 320) onCanvasDblClick({ clientX: t.clientX, clientY: t.clientY });
          lastTap = now;
        }
      }, { passive: false });
      st.canvas.addEventListener('touchmove', (e) => {
        if (!st.dragging || !e.touches || !e.touches.length) return;
        e.preventDefault();
        const t = e.touches[0];
        onCanvasMove({ clientX: t.clientX, clientY: t.clientY });
      }, { passive: false });
      st.canvas.addEventListener('touchend', () => { if (st.dragging) onCanvasUp(); });
      st.ctx = st.canvas.getContext('2d');
    }

    const bar = h('div', { class: 'of-bar' },
      h('div', { class: 'of-cmd' },
        h('span', { class: 'of-prompt', text: '❯' }),
        h('select', { value: st.cmdTarget, title: 'Choose who to talk to (or All for auto chat/dispatch)',
          onchange: (e) => { st.cmdTarget = e.target.value; } },
          h('option', { value: 'Office', selected: st.cmdTarget === 'Office', text: 'All' }),
          ...AGENT_NAMES.map((nm) => h('option', { value: nm, selected: st.cmdTarget === nm, text: '@' + nm }))),
        h('input', { value: st.cmdText, placeholder: st.cmdTarget === 'Office'
            ? 'Chat with the agents or dispatch a task (Enter to send)…'
            : `Chat directly with ${st.cmdTarget} (Enter to send)…`,
          oninput: (e) => { st.cmdText = e.target.value; },
          onkeydown: (e) => { if (e.key === 'Enter') quickDispatch(false); } }),
        h('button', { class: 'small', title: 'Speak to agents', onclick: startVoiceInput }, '🎙'),
        h('button', { class: 'small', title: 'Chat or auto-dispatch if actionable', onclick: () => quickDispatch(false) }, 'Send'),
        h('button', { class: 'small primary', title: 'Force-dispatch as an agent job', onclick: () => quickDispatch(true) }, 'Dispatch')),
      h('div', { class: 'of-stats' },
        h('span', { class: 'of-pill ' + (sum.running ? 'run' : '') }, h('span', { class: 'of-dot' }), `${sum.running || 0}/${MAX_AGENTS} running`),
        h('span', { class: 'of-pill' }, `${sum.idle ?? MAX_AGENTS} idle`),
        sum.approvals ? h('span', { class: 'of-pill warn' }, `${sum.approvals} approval`) : null,
        h('span', { class: 'of-pill accent' }, `${(lounge.ideas || []).length} ideas`),
        h('button', { class: 'small', onclick: toggleLounge }, lounge.enabled ? 'Lounge: ON' : 'Lounge: OFF'),
        h('button', { class: 'small of-wild-btn' + (lounge.tomagyattchi ? ' on' : ''), onclick: toggleTomagyattchi },
          lounge.tomagyattchi ? '🔥 Tomagyattchi: ON' : '🔥 Tomagyattchi'),
        h('button', { class: 'small', onclick: () => triggerBrainstorm() }, lounge.busy ? 'Researching…' : 'Brainstorm'),
        h('button', { class: 'small', title: 'Personal Context Engine & User Profiles', onclick: toggleContextPanel },
          `🧠 ${(st.ctxData && st.ctxData.profile && st.ctxData.profile.name) || 'Context'}`),
        h('button', { class: 'small', onclick: () => CBM.setMode('crew', { view: 'desk' }) }, sum.desk_running ? 'Desk: ON' : 'Desk')));

    const topComms = [...st.localComms, ...((d.comms) || [])]
      .sort((a, b) => (b.at || 0) - (a.at || 0)).slice(0, 28);
    const topChat = h('section', { class: 'of-top-chat' + (st.showTopChat ? '' : ' collapsed') },
      h('div', { class: 'of-top-chat-head' },
        h('span', { text: lounge.tomagyattchi ? '🔥 LIVE AGENT CHAT · TOMAGYATTCHI' : '❯ LIVE AGENT CHAT · casual talk or auto-dispatch' }),
        h('div', { style: 'display:flex;gap:6px;align-items:center' },
          h('button', { class: 'small', title: 'Get a live Dispatcher debrief of agent activities & ideas', onclick: requestDebrief }, '📋 Debrief'),
          h('button', { class: 'small', onclick: () => { st.showTopChat = !st.showTopChat; paint(); } }, st.showTopChat ? 'Hide' : 'Show'))),
      h('div', { class: 'of-top-chat-log' }, ...renderCommsRows(topComms)));

    const curLayout = (lounge && lounge.layout) || st.room || DEFAULT_ROOM;
    const stage = h('section', { class: 'of-stage' + (lounge.tomagyattchi ? ' wild' : '') },
      h('div', { class: 'of-stage-head' },
        h('span', {},
          h('b', { text: '❯ AGENT OFFICE' }),
          ` · ${curLayout.name || 'Classic Studio'}` + (curLayout.arranged_by && curLayout.arranged_by !== 'System' ? ` (arranged by ${curLayout.arranged_by})` : '')),
        h('div', { class: 'of-stage-acts' },
          h('button', { class: 'small', onclick: triggerRearrange }, 'Rearrange'),
          h('span', { text: sum.web ? 'web: on' : 'web: off' }),
          h('span', { text: `level ${sum.level ?? 0}` }))),
      st.canvas,
      h('div', { class: 'of-workshop' },
        h('span', { class: 'lbl', text: '🔨 Workshop:' }),
        h('input', { value: st.craftText, placeholder: 'Type any object to build (e.g. neon fish tank, bonsai, lava lamp, mini hoop)…',
          oninput: (e) => { st.craftText = e.target.value; },
          onkeydown: (e) => { if (e.key === 'Enter') craftItem(); } }),
        h('select', { value: st.craftGift, onchange: (e) => { st.craftGift = e.target.value; } },
          h('option', { value: '', selected: !st.craftGift, text: 'Place in Room' }),
          ...AGENT_NAMES.map((nm) => h('option', { value: nm, selected: st.craftGift === nm, text: `Gift to ${nm}` }))),
        h('button', { class: 'small primary', onclick: craftItem }, 'Build & Give')),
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

    const ctxPanel = st.showCtx ? (() => {
      const cd = st.ctxData || { active_user: 'owner', users: [{ id: 'owner', name: 'Owner' }], profile: { name: 'Owner', concepts: [], preferences: [] } };
      const prof = cd.profile || { name: 'Owner', concepts: [], preferences: [] };
      return h('section', { class: 'of-ctx-panel' },
        h('div', { class: 'of-col-head' },
          h('span', { text: `🧠 Personal Context Engine · ${prof.name}` }),
          h('div', { style: 'display:flex;gap:6px;align-items:center' },
            h('button', { class: 'small', onclick: distillContextNow }, 'Learn Now'),
            h('button', { class: 'small', onclick: toggleContextPanel }, 'Close'))),
        h('div', { class: 'of-ctx-row' },
          h('span', { class: 'mono', style: 'color:var(--muted)', text: 'User:' }),
          h('select', { value: cd.active_user, onchange: (e) => switchContextUser(e.target.value) },
            ...(cd.users || []).map((u) => h('option', { value: u.id, selected: u.id === cd.active_user, text: `${u.name} (${u.id})` }))),
          h('input', { value: st.newUserName, placeholder: 'Add new user name…', style: 'width:160px',
            oninput: (e) => { st.newUserName = e.target.value; },
            onkeydown: (e) => { if (e.key === 'Enter') addContextUser(); } }),
          h('button', { class: 'small', onclick: addContextUser }, '+ Add User')),
        h('div', { class: 'of-ctx-row' },
          h('input', { value: st.teachLabel, placeholder: 'Shorthand / concept (e.g. the deck)…', style: 'flex:1 1 150px',
            oninput: (e) => { st.teachLabel = e.target.value; } }),
          h('input', { value: st.teachMeaning, placeholder: 'What I mean when I say this…', style: 'flex:2 1 220px',
            oninput: (e) => { st.teachMeaning = e.target.value; },
            onkeydown: (e) => { if (e.key === 'Enter') teachConcept(); } }),
          h('button', { class: 'small primary', onclick: teachConcept }, 'Teach')),
        (prof.concepts || []).length ? h('div', { class: 'of-ctx-list' },
          prof.concepts.slice(0, 12).map((c) => h('div', { class: 'of-ctx-chip' },
            h('div', { class: 'top' },
              h('span', { class: 'of-pill accent', text: c.label }),
              h('span', { style: 'color:var(--muted)', text: `${c.kind} · ×${c.mentions || 1}` }),
              h('button', { class: 'del', title: 'Forget', onclick: () => forgetConcept(c.key) }, '×')),
            h('div', { style: 'color:var(--muted)', text: c.meaning }))))
          : h('div', { class: 'of-empty', text: 'No concepts learned yet — just talk normally or teach a shorthand above.' }));
    })() : null;

    st.main.replaceChildren(h('div', { class: 'of-wrap' },
      bar,
      ctxPanel,
      topChat,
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

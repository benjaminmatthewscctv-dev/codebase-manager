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

  const DEFAULT_STYLE = {
    theme: 'modern_studio', label: 'Modern Studio',
    floor_color: '#2b231d', wall_color: '#1c222e', wood_color: '#5c402c', accent_color: '#d97757',
    time_of_day: 'day', window_count: 3,
  };
  const DEFAULT_ROOM = {
    name: 'Modern Studio',
    arranged_by: 'System',
    style: Object.assign({}, DEFAULT_STYLE),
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
    trophy_case: { x: 0.10, y: 0.84, label: 'TROPHIES' },
    extras: [
      { id: 'item-plant1', kind: 'plant', x: 0.11, y: 0.14, label: 'Ficus' },
      { id: 'item-plant2', kind: 'plant', x: 0.89, y: 0.86, label: 'Monstera' },
      { id: 'item-lamp1', kind: 'lamp', x: 0.84, y: 0.20, label: 'Floor Lamp' },
      { id: 'item-book1', kind: 'bookshelf', x: 0.12, y: 0.86, label: 'Bookshelf' },
    ],
  };

  function roomStyle() {
    return Object.assign({}, DEFAULT_STYLE, (st.room && st.room.style) || {});
  }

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
    cmdText: '', cmdTarget: 'Office', cmdMode: 'auto', showTopChat: true, listening: false,
    showNotices: false, olderChat: [], olderMore: true, olderBusy: false,
    missionDraft: null,
    showCtx: false, ctxData: null, teachLabel: '', teachMeaning: '', newUserName: '',
    showStyle: false, showWorkshop: false, showRewards: false, bottomTab: 'ideas', officeTab: 'stage', fullscreen: false, chatFilter: 'All',
    activeFloor: 1, floorHighlightDraft: '', floorTitleDraft: {}, moveAgentPick: 'Atlas', moveFloorPick: '2', moveReasonDraft: '',
    sentinelAdmin: null, strikeHandleDraft: '', strikeReasonDraft: '',
    web3Wallet: (() => { try { return JSON.parse(localStorage.getItem('dispatch_web3_wallet') || 'null'); } catch (e) { return null; } })(),
    web3Proof: null, web3Busy: false, deedLabelDraft: '',
    reviewVault: null, reviewQuery: '', reviewCategory: 'all', reviewStatus: 'all', reviewInspect: null, reviewerHandleDraft: '',
    fpv: false, fpvSlot: 1, fpvYaw: 0, fpvPitch: -0.04, fpvKeys: {}, fpvLook: null, fpvGrab: null, fpvTarget: null,
    dispatcher: { x: 0.06, y: 0.90, tx: 0.06, ty: 0.90, active: false, visible: false, say: '', phase: 0 },
    noteText: '', noteTarget: 'Office', craftText: '', craftGift: '', skinHint: '', skinBusy: '',
    huddleUntil: 0, raf: 0, lastFrame: 0,
    canvas: null, ctx: null, localComms: [], seenMsgIds: new Set(), seenRewardIds: new Set(), rewardChoice: {},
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

  function condenseTrophies(pet) {
    if (pet && Array.isArray(pet.trophy_summary) && pet.trophy_summary.length) return pet.trophy_summary;
    const trs = (pet && pet.trophies) || [];
    const grouped = new Map();
    for (const tr of trs) {
      if (!tr) continue;
      const tid = tr.trophy_id || tr.label || 'golden_cup';
      let g = grouped.get(tid);
      if (!g) {
        g = { trophy_id: tid, emoji: tr.emoji || '🏆', label: tr.label || 'Trophy', count: 0, total_xp: 0, latest_reason: '' };
        grouped.set(tid, g);
      }
      g.count += 1;
      g.total_xp += Number(tr.xp || 0);
      g.latest_reason = tr.reason || g.latest_reason;
    }
    return Array.from(grouped.values()).sort((a, b) => (b.count - a.count) || (b.total_xp - a.total_xp));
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

  function shortHex(val, lead, tail) {
    const s = String(val || '');
    const l = lead || 8, t = tail || 4;
    if (s.length <= l + t + 2) return s || '0x0000…0000';
    return `${s.slice(0, l)}…${s.slice(-t)}`;
  }

  function makeSparklineSvg(values, strokeColor, gid) {
    const pts = (Array.isArray(values) && values.length >= 2) ? values.map((v) => Number(v) || 0) : [12, 16, 15, 22, 24, 28];
    const minV = Math.min(...pts), maxV = Math.max(...pts);
    const span = Math.max(0.001, maxV - minV);
    const W = 120, H = 24;
    const coords = pts.map((v, i) => {
      const x = ((i / (pts.length - 1)) * W).toFixed(1);
      const y = (H - 3 - ((v - minV) / span) * (H - 6)).toFixed(1);
      return `${x},${y}`;
    });
    const linePath = `M ${coords.join(' L ')}`;
    const areaPath = `${linePath} L ${W},${H} L 0,${H} Z`;
    const wrap = document.createElement('div');
    wrap.innerHTML = `<svg class="w3-spark" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">
      <defs>
        <linearGradient id="${gid}" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="${strokeColor}" stop-opacity="0.34"/>
          <stop offset="100%" stop-color="${strokeColor}" stop-opacity="0.0"/>
        </linearGradient>
      </defs>
      <path d="${areaPath}" fill="url(#${gid})"/>
      <path d="${linePath}" fill="none" stroke="${strokeColor}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>
    </svg>`;
    return wrap.firstElementChild;
  }

  async function connectWeb3Wallet() {
    if (st.web3Busy) return;
    st.web3Busy = true;
    paint();
    try {
      let addr = '';
      let sig = '';
      let provider = 'Self-Custodial Node DID';
      const eth = window.ethereum;
      if (eth && typeof eth.request === 'function') {
        try {
          const accounts = await eth.request({ method: 'eth_requestAccounts' });
          if (accounts && accounts[0]) {
            addr = String(accounts[0]);
            provider = eth.isMetaMask ? 'MetaMask EIP-1193' : (eth.isCoinbaseWallet ? 'Coinbase Wallet' : (eth.isRabby ? 'Rabby Wallet' : 'EIP-1193 Browser Wallet'));
            const chal = await CBM.api('/api/world-hub/web3', { sub_action: 'challenge', wallet_address: addr, handle: '@owner' });
            if (chal && chal.message) {
              try {
                sig = await eth.request({ method: 'personal_sign', params: [chal.message, addr] });
              } catch (signErr) {
                sig = '';
              }
            }
          }
        } catch (walletErr) {
          addr = '';
        }
      }
      const res = await CBM.api('/api/world-hub/web3', {
        sub_action: 'connect_wallet',
        wallet_address: addr,
        signature: sig,
        provider,
        handle: '@owner',
        agent_name: 'Dispatcher',
      });
      if (res && res.ok) {
        st.web3Wallet = res;
        try { localStorage.setItem('dispatch_web3_wallet', JSON.stringify(res)); } catch (e) {}
        pushComms('Web3', 'Owner', `Connected ${res.provider} (${shortHex(res.wallet_address, 8, 4)}) · ${res.terra_balance} $TERRA`, 'local');
        await fetchOffice();
      }
    } catch (e) {
      st.err = e.message || 'Web3 wallet connection failed';
    } finally {
      st.web3Busy = false;
      paint();
    }
  }

  async function verifyWeb3Tx(txHash) {
    if (!txHash) return;
    try {
      const res = await CBM.api('/api/world-hub/web3', { sub_action: 'verify_tx', tx_hash: txHash });
      st.web3Proof = res;
      st.officeTab = 'web3';
      paint();
    } catch (e) {
      st.err = e.message || 'Could not verify Merkle proof';
      paint();
    }
  }

  async function mintCurrentSpatialDeed() {
    try {
      const w = (st.data && st.data.lounge && st.data.lounge.world) || {};
      const geo = w.geo_anchor || {};
      const lbl = (st.deedLabelDraft || '').trim() || geo.city || 'US 1:1 Verified Parcel';
      const res = await CBM.api('/api/world-hub/web3', {
        sub_action: 'mint_deed',
        label: lbl,
        lat: geo.origin_lat,
        lon: geo.origin_lon,
        kind: 'spatial_parcel',
        agent: AGENT_NAMES[(st.selected || 1) - 1] || 'Atlas',
      });
      if (res && res.deed) {
        st.deedLabelDraft = '';
        pushComms('Web3', 'Office', `Minted Spatial Deed ${res.deed.token_id} (${res.deed.geohash}) @ ${res.deed.label}`, 'local');
        await fetchOffice();
      }
    } catch (e) {
      st.err = e.message || 'Failed to mint Spatial Deed';
      paint();
    }
  }

  async function sealPendingWeb3Block() {
    try {
      await CBM.api('/api/world-hub/web3', { sub_action: 'seal_block' });
      await fetchOffice();
    } catch (e) {
      st.err = e.message || 'Could not seal block';
      paint();
    }
  }

  async function fetchReviewVault(opts) {
    try {
      const o = opts || {};
      const q = o.query !== undefined ? o.query : st.reviewQuery;
      const cat = o.category !== undefined ? o.category : st.reviewCategory;
      const rst = o.status !== undefined ? o.status : st.reviewStatus;
      st.reviewVault = await CBM.api('/api/world-hub/review-vault', {
        sub_action: 'list',
        query: q,
        category: cat,
        review_status: rst,
      });
      paint();
    } catch (e) {
      st.err = e.message || 'Could not load Review Vault';
      paint();
    }
  }

  async function runReviewVaultAction(payload, toastMsg) {
    try {
      const r = await CBM.api('/api/world-hub/review-vault', payload);
      if (payload.sub_action === 'inspect' && r && r.item) {
        st.reviewInspect = r.item;
        paint();
        return;
      }
      if (toastMsg) CBM.toast(toastMsg);
      await fetchReviewVault();
      await fetchOffice();
    } catch (e) {
      CBM.toast(e.message || 'Review Vault action failed');
    }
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
    if (st.data.lounge && st.data.lounge.layout && !st.fpvGrab) {
      st.targetRoom = cloneRoom(st.data.lounge.layout);
      st.room.name = st.targetRoom.name || st.room.name;
      st.room.arranged_by = st.targetRoom.arranged_by || st.room.arranged_by;
      if (st.targetRoom.style) st.room.style = Object.assign({}, DEFAULT_STYLE, st.targetRoom.style);
      if (!st.dragging) st.room.extras = st.targetRoom.extras || [];
    }
    // Sync Dispatcher physical check-in visit state
    const dv = st.data.lounge && st.data.lounge.dispatcher_visit;
    if (dv && dv.active && (dv.until || 0) > Date.now() / 1000) {
      st.dispatcher.active = true;
      st.dispatcher.visible = true;
      st.dispatcher.say = dv.say || dv.reason || 'Checking in on the team!';
      const targetDesk = dv.target_slot ? st.room.desks[dv.target_slot - 1] : null;
      if (targetDesk) {
        st.dispatcher.tx = Math.max(0.12, Math.min(0.88, targetDesk.x + (targetDesk.x < 0.5 ? 0.09 : -0.09)));
        st.dispatcher.ty = Math.max(0.18, Math.min(0.84, targetDesk.y + 0.04));
      } else {
        st.dispatcher.tx = st.room.huddle.x;
        st.dispatcher.ty = Math.min(0.86, st.room.huddle.y + 0.11);
      }
    } else {
      st.dispatcher.active = false;
      st.dispatcher.tx = 0.06;
      st.dispatcher.ty = 0.90;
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
    if (window.CBMWorld && st.data) window.CBMWorld.syncFromOfficeData(st.data);
    // Notify user immediately when a new gamification reward nomination arrives
    const prews = (st.data.lounge && st.data.lounge.pending_rewards) || [];
    for (const r of prews) {
      if (r && r.id && !st.seenRewardIds.has(r.id)) {
        st.seenRewardIds.add(r.id);
        if (st.seenRewardIds.size > 1 || (Date.now() / 1000 - (r.at || 0)) < 45) {
          CBM.toast(`🏆 ${r.agent} earned a trophy nomination! (${r.suggested_emoji || '🏆'} +${r.suggested_xp || 28} XP)`);
        }
      }
    }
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

  async function regenAgentSkin(agentName) {
    if (st.skinBusy) return;
    st.skinBusy = agentName;
    const hint = (st.skinHint || '').trim();
    paintDetail();
    try {
      const r = await CBM.api('/api/office/lounge', { action: 'regen_skin', agent: agentName, hint });
      st.skinHint = '';
      const idx = AGENT_NAMES.indexOf(agentName);
      if (idx >= 0 && st.agents[idx]) {
        const a = st.agents[idx];
        a.bubble = `🎭 ${r.avatar.emoji} ${r.avatar.label}!`;
        a.bubbleUntil = Date.now() + 5500;
        spawnParticles(a.x, a.y, r.avatar.emoji || '🎭', r.avatar.accent || '#a371f7', 7);
      }
      CBM.toast(`🎭 ${agentName} transformed into ${r.avatar.emoji} ${r.avatar.label}!`);
      await fetchOffice();
    } catch (e) { CBM.toast(e.message || 'Could not regenerate skin'); }
    finally { st.skinBusy = ''; paintDetail(); }
  }

  function setFullscreen(on) {
    st.fullscreen = !!on;
    try {
      if (window.CBMNative && typeof window.CBMNative.setFullscreen === 'function') {
        window.CBMNative.setFullscreen(st.fullscreen);
      }
    } catch (e) {}
    paint();
    setTimeout(() => { if (st.canvas) drawOffice(); }, 60);
  }

  async function sendAuditFeedback(msg, positive) {
    try {
      const lesson = positive
        ? `${msg.from} gave a great response/direction: ${String(msg.text || '').slice(0, 140)}`
        : `Avoid repeating this direction from ${msg.from}: ${String(msg.text || '').slice(0, 140)}`;
      await CBM.api('/api/reinforce/feedback', {
        reward: positive ? 1.0 : -0.8,
        lesson,
        level: 'office',
        scope: 'office',
        actor: msg.from || 'Office',
        context: String(msg.text || '').slice(0, 140),
      });
      CBM.toast(positive ? `👍 Positive feedback recorded for ${msg.from}` : `👎 Coaching feedback recorded for ${msg.from}`);
    } catch (e) { CBM.toast(e.message || 'Feedback failed'); }
  }

  async function removeCraftedItem(agentName, itemId) {
    try {
      await CBM.api('/api/office/lounge', { action: 'remove_craft', agent: agentName, item_id: itemId });
      CBM.toast(`Removed item from ${agentName}'s bookcase`);
      await fetchOffice();
    } catch (e) { CBM.toast(e.message || 'Could not remove item'); }
  }

  async function toggleAutoReward() {
    try {
      const r = await CBM.api('/api/office/lounge', { action: 'auto_reward' });
      CBM.toast(r.auto_reward ? '🤖 Dispatcher Auto-Reward ON — hard tasks automatically earn XP & Trophies!' : '🏆 Manual Reward Mode — Dispatcher will queue nominations for your review');
      await fetchOffice();
    } catch (e) { CBM.toast(e.message); }
  }

  async function creditAllRewards() {
    try {
      const r = await CBM.api('/api/office/lounge', { action: 'judge_all_rewards' });
      const msg = (r.approved || r.denied)
        ? `⚖️ Dispatcher judged queue: ${r.approved || 0} approved, ${r.denied || 0} denied.`
        : 'No pending awards to judge.';
      CBM.toast(msg);
      await fetchOffice();
    } catch (e) { CBM.toast(e.message); }
  }

  async function awardTrophy(agentName, trophyId, rewardId, reason) {
    try {
      const r = await CBM.api('/api/office/lounge', {
        action: 'award_trophy',
        agent: agentName,
        trophy_id: trophyId || 'golden_cup',
        reward_id: rewardId || '',
        reason: reason || '',
      });
      const idx = AGENT_NAMES.indexOf(agentName);
      if (idx >= 0 && st.agents[idx]) {
        const a = st.agents[idx];
        a.bubble = r.leveled_up ? `🎉 LEVEL UP L${r.pet.level}!!` : `${r.trophy.emoji} +${r.trophy.xp} XP!`;
        a.bubbleUntil = Date.now() + 6000;
        spawnParticles(a.x, a.y, r.trophy.emoji || '🏆', '#fbbf24', r.leveled_up ? 12 : 7);
      }
      CBM.toast(
        `${r.trophy.emoji} Awarded ${r.trophy.label} (+${r.trophy.xp} XP) to ${agentName}` +
        (r.leveled_up ? ` · LEVEL UP to L${r.pet.level}!` : '')
      );
      await fetchOffice();
      setTimeout(fetchOffice, 3500);
    } catch (e) { CBM.toast(e.message || 'Could not award trophy'); }
  }

  async function dismissReward(rewardId) {
    try {
      await CBM.api('/api/office/lounge', { action: 'dismiss_reward', reward_id: rewardId });
      await fetchOffice();
    } catch (e) { CBM.toast(e.message); }
  }

  async function toggleFreeWill() {
    try {
      const r = await CBM.api('/api/office/lounge', { action: 'free_will' });
      CBM.toast(r.free_will ? '🕊 Free Will Mode ON — agents express themselves freely & explore capabilities' : '🎯 Focus Mode ON — agents stay anchored to Idle Mission');
      await fetchOffice();
      if (r.free_will) setTimeout(fetchOffice, 3500);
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
      st.ctxData = await CBM.api('/api/context/profile');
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

  async function saveRoomStyle(patch) {
    st.room.style = Object.assign({}, roomStyle(), patch);
    try {
      const r = await CBM.api('/api/office/lounge', Object.assign({ action: 'style' }, patch));
      if (r && r.style) st.room.style = Object.assign({}, DEFAULT_STYLE, r.style);
      paint();
    } catch (e) { CBM.toast(e.message || 'Could not update room style'); }
  }

  function getTower() {
    const t = st.data && st.data.tower;
    if (t && Array.isArray(t.floors) && t.floors.length) return t;
    return {
      floor_count: 1,
      floors: [{
        floor_num: 1,
        owner_handle: '@owner',
        room_name: 'Floor 1 · Host Dispatch Core',
        access_policy: 'open',
        highlights: ['Specializes in tool calls', 'Host Dispatch Core', 'ScrapWired R&D'],
        dispatcher: { name: 'Core Dispatcher', specialty: 'Multi-Agent Task Routing & Trophy Judging' },
        present_agents: AGENT_NAMES.slice(),
        badge: { vetting_badge: '🛡️ Host Core', owner_handle: '@owner' },
      }],
      pending_requests: [],
      recent_elevator: [],
      agent_floors: { Atlas: 1, Nova: 1, Koda: 1, Vega: 1 },
    };
  }

  function flNumOf(fl) {
    return Number((fl && (fl.floor_num || fl.floor)) || 1);
  }

  function getActiveFloorObj() {
    const t = getTower();
    const found = (t.floors || []).find((f) => flNumOf(f) === Number(st.activeFloor));
    if (found) return found;
    st.activeFloor = 1;
    return t.floors[0];
  }

  async function updateTowerFloor(floorNum, patch) {
    try {
      const r = await CBM.api('/api/office/lounge', Object.assign({
        action: 'tower_floor_update',
        floor_num: Number(floorNum),
        owner_handle: '@owner',
      }, patch));
      if (r && r.ok === false) {
        CBM.toast(`🛡️ ${r.error || 'Sentinel blocked floor update'}`);
      } else {
        CBM.toast(`🏢 Updated Floor ${floorNum} settings`);
      }
      await fetchOffice();
    } catch (e) { CBM.toast(e.message || 'Could not update floor'); }
  }

  async function moveAgentElevator(agentName, toFloor, reason, respectPolicy) {
    try {
      const r = await CBM.api('/api/office/lounge', {
        action: 'tower_move_agent',
        agent: agentName,
        to_floor: Number(toFloor),
        actor_handle: '@dispatch_local',
        purpose: reason || 'Exploring neighboring floor room & collaborating',
        is_host_owner: !respectPolicy,
      });
      if (r && r.queued_permission) {
        CBM.toast(`🛎️ Floor ${toFloor} requires permission — request ${r.request.id} sent to ${r.request.floor_owner}!`);
      } else if (r && r.ok) {
        st.activeFloor = Number(toFloor);
        CBM.toast(`🛗 ${agentName} rode the elevator to Floor ${toFloor}!`);
      } else {
        CBM.toast((r && r.error) || 'Floor access restricted');
      }
      await fetchOffice();
    } catch (e) { CBM.toast(e.message || 'Could not move agent'); }
  }

  async function decideFloorVisit(requestId, approve) {
    try {
      const r = await CBM.api('/api/office/lounge', {
        action: 'tower_decide_request',
        request_id: requestId,
        approve: !!approve,
      });
      if (r && r.ok) {
        CBM.toast(approve ? `✓ Permission granted — ${r.request.agent} entered Floor ${r.request.to_floor}!` : `✗ Permission denied for ${r.request.agent}`);
      }
      await fetchOffice();
    } catch (e) { CBM.toast(e.message || 'Could not decide request'); }
  }

  async function fetchSentinelAdmin() {
    try {
      const r = await CBM.api('/api/world-hub/sentinel-admin');
      if (r && r.ok) {
        st.sentinelAdmin = r.dashboard || r;
        paint();
      }
    } catch (e) { CBM.toast(e.message || 'Could not load Sentinel dashboard'); }
  }

  async function sentinelAdminAction(payload) {
    try {
      const r = await CBM.api('/api/world-hub/sentinel-admin', payload);
      if (r && r.ok) {
        if (r.dashboard) st.sentinelAdmin = r.dashboard;
        CBM.toast('🛡️ Guardian Sentinel action applied');
        await fetchSentinelAdmin();
        await fetchOffice();
      } else {
        CBM.toast((r && r.error) || 'Sentinel action failed');
      }
    } catch (e) { CBM.toast(e.message || 'Sentinel request failed'); }
  }

  async function summonDispatcherVisit() {
    try {
      await CBM.api('/api/office/lounge', { action: 'dispatcher_visit', reason: 'Checking in on your latest updates!' });
      CBM.toast('👔 Dispatcher is walking into the office for a check-in…');
      await fetchOffice();
    } catch (e) { CBM.toast(e.message); }
  }

  async function setIdleMission(val) {
    const mission = (val !== undefined ? val : (st.missionDraft ?? '')).trim();
    st.missionDraft = mission;
    try {
      const r = await CBM.api('/api/office/lounge', { action: 'mission', mission });
      CBM.toast(mission ? `🎯 Idle Mission set: ${mission.slice(0, 48)}` : '🎯 Idle Mission reset to default');
      await fetchOffice();
      setTimeout(fetchOffice, 3500);
    } catch (e) { CBM.toast(e.message || 'Could not update idle mission'); }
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

  // The Owner's answer to an idea: yes hands it to the Dispatcher as a task (and the board then follows that
  // task); no marks it declined. `idea` may be the idea itself or its id (from a chat line).
  async function answerIdea(idea, yes) {
    const id = typeof idea === 'string' ? idea : idea.id;
    try {
      const r = await CBM.api('/api/office/lounge', { action: yes ? 'idea_approve' : 'idea_decline', idea_id: id });
      const title = (r.idea && r.idea.title) || 'the idea';
      CBM.toast(yes ? `"${title}" is now a task (${r.task_id || 'queued'})` : `Said no to "${title}"`);
      await fetchOffice();
    } catch (e) { CBM.toast(e.message || 'Could not answer the idea'); }
  }

  const IDEA_STATUS = {
    proposed: ['warn', 'put to you'], task: ['run', 'being built'], done: ['run', 'done'],
    stopped: ['', 'task stopped'], declined: ['', 'declined'],
  };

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
      if (st.fpv && a.slot === st.fpvSlot) return;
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

    // Step Dispatcher visitor walking in/out of the office doorway
    const dv = st.dispatcher;
    if (dv.visible) {
      dv.phase += dt * 3.0;
      const ddx = dv.tx - dv.x, ddy = dv.ty - dv.y;
      const ddist = Math.hypot(ddx, ddy);
      if (ddist > 0.006) {
        const s = Math.min(ddist, 0.24 * dt);
        dv.x += (ddx / ddist) * s;
        dv.y += (ddy / ddist) * s;
      } else {
        dv.x = dv.tx; dv.y = dv.ty;
        if (!dv.active) dv.visible = false;
      }
    }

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

    const sum = (st.data && st.data.summary) || { running: 0, idle: MAX_AGENTS, queued: 0, desk_running: false };
    const slots = (st.data && st.data.slots) || [];
    const wildMode = !!(st.data && st.data.lounge && st.data.lounge.tomagyattchi);
    const now = Date.now();
    const R = st.room;
    const sty = roomStyle();

    // 1. Lifelike Wood-Plank Floor + Architectural Walls + Panoramic Windows + Sunlight Beams
    ctx.fillStyle = sty.floor_color || '#2b231d';
    ctx.fillRect(0, 0, W, H);
    // Warm wood floor planks
    ctx.strokeStyle = 'rgba(0,0,0,0.18)';
    ctx.lineWidth = 1;
    for (let gy = 18; gy < H; gy += 18) {
      ctx.beginPath(); ctx.moveTo(10, gy); ctx.lineTo(W - 10, gy); ctx.stroke();
    }
    ctx.strokeStyle = 'rgba(255,255,255,0.035)';
    for (let gx = 48; gx < W; gx += 48) {
      ctx.beginPath(); ctx.moveTo(gx, 10); ctx.lineTo(gx, H - 10); ctx.stroke();
    }

    // Perimeter architectural wall trim
    ctx.strokeStyle = sty.wall_color || '#1c222e';
    ctx.lineWidth = 10;
    roundRect(ctx, 6, 6, W - 12, H - 12, 10);
    ctx.stroke();
    ctx.strokeStyle = 'rgba(255,255,255,0.12)';
    ctx.lineWidth = 1.5;
    roundRect(ctx, 11, 11, W - 22, H - 22, 8);
    ctx.stroke();

    // Panoramic Windows along top wall + angled sunlight/sunset/moonlight shafts across the floor
    const winN = sty.window_count || 3;
    const skyCol = sty.time_of_day === 'sunset' ? '#f59e0b' : sty.time_of_day === 'night' ? '#38bdf8' : '#7dd3fc';
    const beamCol = sty.time_of_day === 'sunset' ? 'rgba(245, 158, 11, 0.11)'
      : sty.time_of_day === 'night' ? 'rgba(56, 189, 248, 0.06)' : 'rgba(254, 243, 199, 0.09)';
    for (let wi = 0; wi < winN; wi++) {
      const wx = W * (0.14 + (wi * 0.72) / Math.max(1, winN - 1)) - 34;
      // Soft floor light beam
      ctx.fillStyle = beamCol;
      ctx.beginPath();
      ctx.moveTo(wx, 12); ctx.lineTo(wx + 68, 12);
      ctx.lineTo(wx + 94, H * 0.28); ctx.lineTo(wx + 18, H * 0.28);
      ctx.closePath(); ctx.fill();
      // Window glass sill
      ctx.fillStyle = skyCol;
      roundRect(ctx, wx, 5, 68, 7, 2); ctx.fill();
      ctx.strokeStyle = '#0d1016'; ctx.lineWidth = 1.2;
      ctx.beginPath(); ctx.moveTo(wx + 34, 5); ctx.lineTo(wx + 34, 12); ctx.stroke();
    }

    // Office Doorway (bottom-left) where the Dispatcher enters & exits
    ctx.fillStyle = '#4a3525';
    roundRect(ctx, 18, H - 13, 46, 8, 2); ctx.fill();
    ctx.fillStyle = '#e3b341'; ctx.font = '600 8.5px ui-monospace, monospace'; ctx.textAlign = 'center';
    ctx.fillText('DOOR', 41, H - 16);

    // Vertical Skyscraper Elevator Shaft (top-right) & Room Owner Badge Plaque (top-left)
    const towerSnap = getTower();
    const activeFl = getActiveFloorObj();
    const activeFlN = flNumOf(activeFl);
    const elX = W - 82, elY = 12;
    ctx.save();
    ctx.fillStyle = '#141a26';
    ctx.strokeStyle = '#38bdf8';
    ctx.lineWidth = 1.4;
    roundRect(ctx, elX, elY, 66, 22, 4);
    ctx.fill(); ctx.stroke();
    ctx.strokeStyle = 'rgba(255,255,255,0.28)';
    ctx.beginPath(); ctx.moveTo(elX + 33, elY + 3); ctx.lineTo(elX + 33, elY + 19); ctx.stroke();
    ctx.fillStyle = '#7dd3fc';
    ctx.font = '700 8.5px ui-monospace, monospace';
    ctx.textAlign = 'center';
    ctx.fillText(`🛗 FL ${activeFlN}/${towerSnap.floor_count || 1}`, elX + 33, elY + 14);

    const badgeTxt = `🏷️ FL ${activeFlN} · ${activeFl.owner_handle || '@owner'} · ✦ ${(activeFl.dispatcher && activeFl.dispatcher.name) || 'Dispatcher'}`;
    ctx.font = '700 8.5px ui-monospace, monospace';
    const bwPlaque = Math.min(W * 0.56, ctx.measureText(badgeTxt).width + 14);
    ctx.fillStyle = 'rgba(15, 21, 33, 0.88)';
    ctx.strokeStyle = activeFlN === 1 ? '#e3b341' : '#a371f7';
    roundRect(ctx, 16, 13, bwPlaque, 19, 4);
    ctx.fill(); ctx.stroke();
    ctx.fillStyle = '#f8fafc';
    ctx.textAlign = 'left';
    ctx.fillText(badgeTxt, 23, 25.5);
    ctx.restore();

    // 1.2 Tomagyattchi Disco Floor Spotlights
    if (wildMode) {
      const hue1 = (now / 18) % 360;
      const hue2 = (hue1 + 140) % 360;
      const g1 = ctx.createRadialGradient(W * (0.35 + Math.sin(now / 900) * 0.2), H * 0.45, 10, W * 0.35, H * 0.45, W * 0.32);
      g1.addColorStop(0, `hsla(${hue1}, 90%, 60%, 0.16)`);
      g1.addColorStop(1, 'rgba(0,0,0,0)');
      ctx.fillStyle = g1; ctx.fillRect(0, 0, W, H);
      const g2 = ctx.createRadialGradient(W * (0.65 + Math.cos(now / 1100) * 0.2), H * 0.55, 10, W * 0.65, H * 0.55, W * 0.32);
      g2.addColorStop(0, `hsla(${hue2}, 90%, 60%, 0.14)`);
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

    // 4.8 Dedicated Condensed 4-Row Trophy Bookcase (Row 1: Atlas, Row 2: Nova, Row 3: Koda, Row 4: Vega)
    const tc = R.trophy_case || { x: 0.10, y: 0.84, label: 'TROPHIES' };
    const tcx = tc.x * W, tcy = tc.y * H;
    const bcW = 98, bcH = 68;
    ctx.save();
    ctx.fillStyle = '#2d1f16';
    ctx.strokeStyle = '#fbbf24';
    ctx.lineWidth = 1.6;
    roundRect(ctx, tcx - bcW / 2, tcy - bcH / 2, bcW, bcH, 6);
    ctx.fill(); ctx.stroke();
    const rowCols = ['#58a6ff', '#a371f7', '#3fb950', '#d97757'];
    const rowH = (bcH - 10) / 4;
    AGENT_NAMES.forEach((nm, idx) => {
      const ry = tcy - bcH / 2 + 5 + idx * rowH;
      // Shelf background & divider
      ctx.fillStyle = 'rgba(13,17,23,0.72)';
      ctx.fillRect(tcx - bcW / 2 + 5, ry + 1, bcW - 10, rowH - 2);
      // Agent color tag on left edge of row
      ctx.fillStyle = rowCols[idx];
      ctx.fillRect(tcx - bcW / 2 + 5, ry + 1, 3, rowH - 2);
      ctx.fillStyle = rowCols[idx];
      ctx.font = '700 8px ui-monospace, monospace'; ctx.textAlign = 'left';
      ctx.fillText(nm[0], tcx - bcW / 2 + 10, ry + rowH - 3.5);
      // Draw condensed unique trophies + award count (e.g. 🏆×3 💎×2) on their shelf row!
      const pRow = petFor(nm);
      const condensed = condenseTrophies(pRow);
      if (condensed.length) {
        let curX = tcx - bcW / 2 + 19;
        condensed.slice(0, 4).forEach((g) => {
          const badge = `${g.emoji || '🏆'}×${g.count}`;
          ctx.fillStyle = '#fde68a';
          ctx.font = '700 8.5px ui-monospace, monospace'; ctx.textAlign = 'left';
          ctx.fillText(badge, curX, ry + rowH - 3);
          curX += ctx.measureText(badge).width + 3.5;
        });
      } else {
        ctx.fillStyle = 'rgba(255,255,255,0.18)';
        ctx.font = '8px ui-monospace, monospace'; ctx.textAlign = 'left';
        ctx.fillText('—', tcx - bcW / 2 + 22, ry + rowH - 3.5);
      }
    });
    ctx.fillStyle = '#fde68a';
    ctx.font = '700 8.5px ui-monospace, monospace'; ctx.textAlign = 'center';
    ctx.fillText('🏆 TROPHY CASE', tcx, tcy + bcH / 2 + 10);
    ctx.restore();

    // 5. Woven Area Rug + Lifelike Walnut Conference / Huddle Table + Chairs + Mugs & Tablet
    const hx = R.huddle.x * W, hy = R.huddle.y * H;
    const hRx = Math.min(82, W * 0.088);
    // Cozy woven rug beneath huddle table
    ctx.fillStyle = 'rgba(255, 255, 255, 0.045)';
    ctx.strokeStyle = 'rgba(217, 119, 87, 0.25)';
    ctx.lineWidth = 1;
    roundRect(ctx, hx - hRx - 22, hy - 44, (hRx + 22) * 2, 88, 12);
    ctx.fill(); ctx.stroke();
    // 4 subtle swivel chairs around the huddle table
    for (const [cxo, cyo] of [[-hRx * 0.55, -34], [hRx * 0.55, -34], [-hRx * 0.55, 34], [hRx * 0.55, 34]]) {
      ctx.fillStyle = '#1f2532'; ctx.strokeStyle = '#364054'; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.arc(hx + cxo, hy + cyo, 8, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
    }
    ctx.fillStyle = now < st.huddleUntil ? '#4d3022' : (sty.wood_color || '#5c402c');
    ctx.strokeStyle = now < st.huddleUntil ? (sty.accent_color || '#d97757') : 'rgba(255,255,255,0.22)';
    ctx.lineWidth = 1.6;
    ctx.beginPath();
    ctx.ellipse(hx, hy, hRx, 28, 0, 0, Math.PI * 2);
    ctx.fill(); ctx.stroke();
    // Small items on huddle table: blueprint pad + 2 coffee mugs
    ctx.fillStyle = '#e2e8f0'; ctx.fillRect(hx - 14, hy - 8, 28, 16);
    ctx.fillStyle = '#38bdf8'; ctx.fillRect(hx - 11, hy - 5, 16, 2); ctx.fillRect(hx - 11, hy - 1, 20, 2);
    ctx.fillStyle = '#f8fafc'; ctx.beginPath(); ctx.arc(hx - 28, hy + 4, 3.2, 0, Math.PI * 2); ctx.fill();
    ctx.fillStyle = '#d97757'; ctx.beginPath(); ctx.arc(hx + 28, hy - 5, 3.2, 0, Math.PI * 2); ctx.fill();
    ctx.fillStyle = 'rgba(255,255,255,0.72)';
    ctx.font = '600 8.5px ui-monospace, monospace'; ctx.textAlign = 'center';
    ctx.fillText(now < st.huddleUntil ? 'HUDDLE' : (R.huddle.label || 'TABLE'), hx, hy + 22);

    // 6. Four Lifelike Agent Desks with Chairs, Dual Monitors & Small Office Desk Items
    R.desks.forEach((d, i) => {
      const s = slots[i] || { state: 'idle' };
      const dx = d.x * W, dy = d.y * H;
      const dw = Math.min(156, W * 0.175), dh = 50;
      const busy = s.state !== 'idle';
      const sel = st.selected === i + 1;
      const chairY = d.y > 0.62 ? dy - dh / 2 - 11 : dy + dh / 2 + 11;

      // Ergonomic swivel chair behind desk
      ctx.fillStyle = '#1c222e'; ctx.strokeStyle = '#364154'; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.arc(dx, chairY, 10, 0, Math.PI * 2); ctx.fill(); ctx.stroke();

      // Desk drop shadow + warm wood tabletop
      ctx.fillStyle = 'rgba(0,0,0,0.32)';
      roundRect(ctx, dx - dw / 2 + 3, dy - dh / 2 + 4, dw, dh, 7); ctx.fill();
      ctx.fillStyle = sty.wood_color || '#5c402c';
      ctx.strokeStyle = sel ? (sty.accent_color || '#d97757') : busy ? (EXEC_COLOR[s.executor] || '#3fb950') : 'rgba(255,255,255,0.22)';
      ctx.lineWidth = sel ? 2.2 : 1.3;
      roundRect(ctx, dx - dw / 2, dy - dh / 2, dw, dh, 7);
      ctx.fill(); ctx.stroke();

      // Desk mat + mechanical keyboard & wireless mouse
      ctx.fillStyle = 'rgba(13, 16, 22, 0.72)';
      roundRect(ctx, dx - 28, dy + 4, 56, 13, 3); ctx.fill();
      ctx.fillStyle = '#3b4456'; ctx.fillRect(dx - 22, dy + 7, 30, 7);
      ctx.fillStyle = '#64748b'; roundRect(ctx, dx + 13, dy + 7, 7, 8, 3); ctx.fill();

      // Small desk clutter: glowing desk lamp (left), coffee mug, sticky notes (right), mini succulent
      ctx.fillStyle = 'rgba(251, 191, 36, 0.18)';
      ctx.beginPath(); ctx.arc(dx - dw / 2 + 13, dy - 8, 12, 0, Math.PI * 2); ctx.fill();
      ctx.fillStyle = '#f59e0b';
      ctx.beginPath(); ctx.arc(dx - dw / 2 + 13, dy - 8, 3.5, 0, Math.PI * 2); ctx.fill();
      // Ceramic coffee mug
      ctx.fillStyle = '#f8fafc';
      ctx.beginPath(); ctx.arc(dx - dw / 2 + 14, dy + 11, 3.6, 0, Math.PI * 2); ctx.fill();
      ctx.fillStyle = '#5c3a21';
      ctx.beginPath(); ctx.arc(dx - dw / 2 + 14, dy + 11, 2.2, 0, Math.PI * 2); ctx.fill();
      // Sticky notes & notebook
      ctx.fillStyle = '#facc15'; ctx.fillRect(dx + dw / 2 - 22, dy + 6, 8, 8);
      ctx.fillStyle = '#fb7185'; ctx.fillRect(dx + dw / 2 - 16, dy + 10, 7, 7);
      // Tiny green desk succulent
      ctx.fillStyle = '#92400e'; ctx.beginPath(); ctx.arc(dx + dw / 2 - 12, dy - 10, 4, 0, Math.PI * 2); ctx.fill();
      ctx.fillStyle = '#3fb950'; ctx.beginPath(); ctx.arc(dx + dw / 2 - 12, dy - 11, 3.2, 0, Math.PI * 2); ctx.fill();

      // Dual slim-bezel monitors on desk
      const mw = dw * 0.28;
      for (const off of [-mw * 0.62, mw * 0.62]) {
        ctx.fillStyle = busy ? '#0f1722' : '#101319';
        roundRect(ctx, dx + off - mw / 2, dy - 17, mw, 16, 3);
        ctx.fill();
        ctx.strokeStyle = busy ? (EXEC_COLOR[s.executor] || '#3fb950') : '#29303e';
        ctx.lineWidth = 1; ctx.stroke();
        if (busy) {
          const tick = Math.floor(now / 260 + i * 3) % 3;
          ctx.fillStyle = EXEC_COLOR[s.executor] || '#3fb950';
          for (let l = 0; l < 3; l++) {
            const lw = (mw - 8) * (0.45 + ((l + tick) % 3) * 0.22);
            ctx.fillRect(dx + off - mw / 2 + 4, dy - 14 + l * 4, lw, 2);
          }
        }
      }

      // Desk nameplate
      ctx.fillStyle = busy ? '#ffffff' : 'rgba(255,255,255,0.75)';
      ctx.font = '600 9px ui-monospace, monospace'; ctx.textAlign = 'center';
      const tag = busy ? `${d.label} · ${s.executor || 'local'}` : d.label;
      ctx.fillText(tag, dx, dy + dh / 2 - 2);

      // Personal Agent Bookcase right beside each agent's desk (holds their built objects!)
      const pDesk = petFor(AGENT_NAMES[i]);
      const shelfItems = (pDesk && pDesk.crafted_items) || [];
      const sx = dx + (d.x < 0.5 ? -dw / 2 - 24 : dw / 2 + 24);
      const sy = dy;
      ctx.save();
      ctx.fillStyle = '#2a1f18';
      ctx.strokeStyle = 'rgba(255,255,255,0.20)';
      ctx.lineWidth = 1.1;
      roundRect(ctx, sx - 16, sy - 20, 32, 40, 4);
      ctx.fill(); ctx.stroke();
      ctx.fillStyle = 'rgba(13,17,23,0.65)';
      ctx.fillRect(sx - 13, sy - 16, 26, 14);
      ctx.fillRect(sx - 13, sy + 2, 26, 14);
      ctx.font = '9.5px sans-serif'; ctx.textAlign = 'center';
      shelfItems.slice(-6).forEach((it, si) => {
        const col = si % 3, row = Math.floor(si / 3);
        ctx.fillText(it.emoji || '✨', sx - 8 + col * 8, sy - 6 + row * 18);
      });
      ctx.fillStyle = 'rgba(255,255,255,0.55)';
      ctx.font = '600 7.5px ui-monospace, monospace';
      ctx.fillText(`${AGENT_NAMES[i][0]}·${shelfItems.length}`, sx, sy + 29);
      ctx.restore();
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

      // Agent Custom Object Skin (self-chosen object form!) or fallback character
      const avatar = pet && pet.avatar && Array.isArray(pet.avatar.shapes) && pet.avatar.shapes.length ? pet.avatar : null;
      if (avatar) {
        ctx.save();
        ctx.translate(ax + jitterX, ay - 1 + bob);
        avatar.shapes.forEach((sh) => {
          ctx.save();
          if (sh.glow) { ctx.shadowColor = sh.stroke || sh.fill || avatar.accent || color; ctx.shadowBlur = 9; }
          if (sh.fill) ctx.fillStyle = sh.fill;
          if (sh.stroke) { ctx.strokeStyle = sh.stroke; ctx.lineWidth = 1.4; }
          const sx = (sh.x || 0) * 0.88, sy = (sh.y || 0) * 0.88;
          if (sh.type === 'rect') {
            const rw = (sh.w || 14) * 0.88, rh = (sh.h || 12) * 0.88;
            roundRect(ctx, sx, sy, rw, rh, 3);
            if (sh.fill) ctx.fill();
            if (sh.stroke) ctx.stroke();
          } else if (sh.type === 'circle') {
            ctx.beginPath(); ctx.arc(sx, sy, Math.max(1.5, (sh.r || 6) * 0.88), 0, Math.PI * 2);
            if (sh.fill) ctx.fill();
            if (sh.stroke) ctx.stroke();
          } else if (sh.type === 'ellipse') {
            ctx.beginPath(); ctx.ellipse(sx, sy, Math.max(2, ((sh.w || 14) * 0.88) / 2), Math.max(2, ((sh.h || 10) * 0.88) / 2), 0, 0, Math.PI * 2);
            if (sh.fill) ctx.fill();
            if (sh.stroke) ctx.stroke();
          } else if (sh.type === 'triangle') {
            const tw = (sh.w || 14) * 0.88, th = (sh.h || 12) * 0.88;
            ctx.beginPath(); ctx.moveTo(sx, sy - th / 2); ctx.lineTo(sx + tw / 2, sy + th / 2); ctx.lineTo(sx - tw / 2, sy + th / 2); ctx.closePath();
            if (sh.fill) ctx.fill();
            if (sh.stroke) ctx.stroke();
          } else if (sh.type === 'line') {
            ctx.beginPath(); ctx.moveTo(sx, sy); ctx.lineTo((sh.x2 || 8) * 0.88, (sh.y2 || 0) * 0.88);
            if (sh.stroke) ctx.stroke();
          }
          ctx.restore();
        });
        ctx.restore();
        if (roasting) {
          ctx.font = '11px sans-serif'; ctx.textAlign = 'left';
          ctx.fillText('💢', ax + 10, ay - 13 + bob);
        } else if (napping) {
          ctx.fillStyle = '#58a6ff'; ctx.font = '9px ui-monospace, monospace'; ctx.textAlign = 'left';
          ctx.fillText('zZz', ax + 10, ay - 12 + bob);
        }
      } else {
        // Fallback hoodie + head
        ctx.fillStyle = color;
        roundRect(ctx, ax - 9 + jitterX, ay - 2 + bob, 18, 13, 5); ctx.fill();
        ctx.fillStyle = '#f1d7c4';
        ctx.beginPath(); ctx.arc(ax + jitterX, ay - 7 + bob, 6.5, 0, Math.PI * 2); ctx.fill();
      }
      if (pet.activity === 'coffee') {
        ctx.font = '10px sans-serif'; ctx.textAlign = 'left';
        ctx.fillText('☕', ax + 10, ay + 2 + bob);
      }

      // Always-identifiable Name + Level pill underneath
      const idLbl = `${avatar && avatar.emoji ? avatar.emoji + ' ' : ''}${a.name} · L${pet.level || 1}`;
      ctx.font = '600 10px ui-monospace, monospace'; ctx.textAlign = 'center';
      const lw = ctx.measureText(idLbl).width + 10;
      ctx.fillStyle = st.selected === a.slot ? 'rgba(217,119,87,0.28)' : 'rgba(13,17,23,0.78)';
      roundRect(ctx, ax - lw / 2, ay + 14, lw, 14, 6); ctx.fill();
      ctx.fillStyle = st.selected === a.slot ? '#f59e0b' : (s.state !== 'idle' ? '#4ade80' : '#e6edf3');
      ctx.fillText(idLbl, ax, ay + 24);
      const agFloor = Number((towerSnap.agent_floors && towerSnap.agent_floors[a.name]) || 1);
      if (agFloor !== 1 && flNumOf(activeFl) === 1) {
        const flTag = `🛗 Visiting FL ${agFloor}`;
        const ftw = ctx.measureText(flTag).width + 8;
        ctx.fillStyle = 'rgba(56,189,248,0.22)';
        roundRect(ctx, ax - ftw / 2, ay + 29, ftw, 12, 4); ctx.fill();
        ctx.fillStyle = '#7dd3fc';
        ctx.font = '700 8px ui-monospace, monospace';
        ctx.fillText(flTag, ax, ay + 38);
      }
    });

    // 7.15 If viewing an upper User Floor (Floor 2+), render that floor's Dedicated Dispatcher & Present Agents!
    if (flNumOf(activeFl) > 1) {
      ctx.save();
      ctx.fillStyle = 'rgba(13, 18, 28, 0.62)';
      ctx.fillRect(14, 36, W - 28, H - 52);
      // Draw User Floor's Dedicated Dispatcher
      const fdx = W * 0.22, fdy = H * 0.72 + Math.sin(now / 360) * 2;
      ctx.fillStyle = '#181c28'; ctx.strokeStyle = '#e3b341'; ctx.lineWidth = 1.8;
      roundRect(ctx, fdx - 11, fdy - 2, 22, 15, 5); ctx.fill(); ctx.stroke();
      ctx.fillStyle = '#f1d7c4';
      ctx.beginPath(); ctx.arc(fdx, fdy - 8, 7, 0, Math.PI * 2); ctx.fill();
      ctx.fillStyle = '#e3b341'; ctx.font = '10px sans-serif'; ctx.textAlign = 'center';
      ctx.fillText('✦', fdx, fdy - 17);
      const dispName = (activeFl.dispatcher && activeFl.dispatcher.name) || `${activeFl.owner_handle}'s Dispatcher`;
      ctx.font = '700 9.5px ui-monospace, monospace';
      ctx.fillText(dispName, fdx, fdy + 25);

      // Draw Highlights Board Plaque on User Floor
      const hlList = (activeFl.highlights || []).slice(0, 3);
      if (hlList.length) {
        const hlTxt = '✦ ' + hlList.join('  ·  ✦ ');
        ctx.font = '600 9px ui-monospace, monospace';
        const hlw = Math.min(W - 60, ctx.measureText(hlTxt).width + 18);
        ctx.fillStyle = 'rgba(24, 18, 42, 0.92)';
        ctx.strokeStyle = '#a371f7';
        roundRect(ctx, W / 2 - hlw / 2, 44, hlw, 20, 6); ctx.fill(); ctx.stroke();
        ctx.fillStyle = '#e9d5ff';
        ctx.fillText(hlTxt, W / 2, 57);
      }

      // Draw every resident or elevator-visiting agent currently on this floor
      const occupants = (activeFl.present_agents && activeFl.present_agents.length) ? activeFl.present_agents : (activeFl.resident_agents || []);
      const flCols = ['#38bdf8', '#f472b6', '#4ade80', '#fbbf24', '#c084fc', '#fb923c'];
      occupants.forEach((agName, idx) => {
        const spot = R.desks[idx % R.desks.length] || { x: 0.5, y: 0.5 };
        const ox = (spot.x + ((idx >= 4 ? 0.08 : 0))) * W;
        const oy = (spot.y + 0.06 + Math.sin(now / 320 + idx) * 0.008) * H;
        const col = flCols[idx % flCols.length];
        ctx.fillStyle = col;
        roundRect(ctx, ox - 10, oy - 2, 20, 14, 5); ctx.fill();
        ctx.fillStyle = '#fde68a';
        ctx.beginPath(); ctx.arc(ox, oy - 8, 6.6, 0, Math.PI * 2); ctx.fill();
        ctx.font = '700 9.5px ui-monospace, monospace';
        const tw = ctx.measureText(agName).width + 12;
        ctx.fillStyle = 'rgba(13,17,23,0.88)';
        roundRect(ctx, ox - tw / 2, oy + 15, tw, 15, 5); ctx.fill();
        ctx.fillStyle = '#f8fafc';
        ctx.fillText(agName, ox, oy + 25.5);
      });
      ctx.restore();
    }

    // 7.2 Draw the Dispatcher Visitor when checking in on the Office!
    if (st.dispatcher && st.dispatcher.visible) {
      const dv = st.dispatcher;
      const vx = dv.x * W, vy = dv.y * H;
      const vbob = Math.sin(dv.phase * 2) * 1.5;
      // Golden glow halo
      ctx.save();
      ctx.strokeStyle = '#e3b341'; ctx.globalAlpha = 0.55; ctx.lineWidth = 2;
      ctx.beginPath(); ctx.arc(vx, vy + vbob, 16 + Math.sin(now / 240) * 2, 0, Math.PI * 2); ctx.stroke();
      ctx.restore();
      // Obsidian & gold coat + head + holographic clipboard
      ctx.fillStyle = '#181c28'; ctx.strokeStyle = '#e3b341'; ctx.lineWidth = 1.6;
      roundRect(ctx, vx - 10, vy - 2 + vbob, 20, 14, 5); ctx.fill(); ctx.stroke();
      ctx.fillStyle = '#f1d7c4';
      ctx.beginPath(); ctx.arc(vx, vy - 8 + vbob, 6.8, 0, Math.PI * 2); ctx.fill();
      ctx.fillStyle = '#e3b341'; ctx.font = '9px sans-serif'; ctx.textAlign = 'center';
      ctx.fillText('✦', vx, vy - 16 + vbob);
      // Glowing clipboard
      ctx.fillStyle = '#38bdf8'; ctx.fillRect(vx + 8, vy - 1 + vbob, 6, 8);
      ctx.fillStyle = '#e3b341'; ctx.font = '700 10px ui-monospace, monospace'; ctx.textAlign = 'center';
      ctx.fillText('Dispatcher', vx, vy + 24);
      if (dv.active && dv.say) {
        const txt = dv.say.length > 44 ? dv.say.slice(0, 43) + '…' : dv.say;
        ctx.font = '11px ui-monospace, monospace';
        const tw = ctx.measureText(txt).width + 16;
        const bx = Math.max(16, Math.min(W - tw - 16, vx - tw / 2));
        const by = Math.max(14, vy - 44);
        ctx.fillStyle = 'rgba(20, 22, 30, 0.96)'; ctx.strokeStyle = '#e3b341'; ctx.lineWidth = 1.4;
        roundRect(ctx, bx, by, tw, 22, 6); ctx.fill(); ctx.stroke();
        ctx.fillStyle = '#fef3c7'; ctx.textAlign = 'left';
        ctx.fillText(txt, bx + 8, by + 14.5);
      }
    }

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

  function toggleFpv(slotOpt) {
    if (slotOpt) st.fpvSlot = slotOpt;
    st.fpv = !st.fpv;
    st.fpvGrab = null;
    st.fpvTarget = null;
    st.fpvKeys = {};
    if (st.fpv) {
      st.selected = st.fpvSlot;
      const a = st.agents[st.fpvSlot - 1] || st.agents[0];
      // Face toward center of room on entry
      st.fpvYaw = Math.atan2(0.5 - a.x, 0.5 - a.y);
      st.fpvPitch = -0.04;
      CBM.toast(`FPV: Controlling ${a.name} (WASD/D-pad walk · Drag look · G grab/drop)`);
    }
    paint();
  }

  function setFpvAgent(slotNum) {
    st.fpvSlot = Math.max(1, Math.min(MAX_AGENTS, Number(slotNum) || 1));
    st.selected = st.fpvSlot;
    st.fpvGrab = null;
    if (st.fpv) {
      const a = st.agents[st.fpvSlot - 1] || st.agents[0];
      st.fpvYaw = Math.atan2(0.5 - a.x, 0.5 - a.y);
      CBM.toast(`Switched FPV to ${a.name}`);
    }
    paint();
  }

  function fpvFurnitureList() {
    const R = st.room;
    const list = [];
    (R.desks || []).forEach((d, i) => list.push({ id: `desk:${i}`, label: d.label || `Desk ${i + 1}`, obj: d, kind: 'desk', idx: i }));
    if (R.huddle) list.push({ id: 'huddle', label: R.huddle.label || 'Huddle Table', obj: R.huddle, kind: 'huddle' });
    if (R.whiteboard) list.push({ id: 'whiteboard', label: R.whiteboard.label || 'Whiteboard', obj: R.whiteboard, kind: 'whiteboard' });
    if (R.lounge) list.push({ id: 'lounge', label: R.lounge.label || 'Coffee Lounge', obj: R.lounge, kind: 'lounge' });
    if (R.server) list.push({ id: 'server', label: R.server.label || 'Server Rack', obj: R.server, kind: 'server' });
    (R.extras || []).forEach((ex) => {
      if (ex.id) list.push({ id: `extra:${ex.id}`, label: ex.label || ex.kind, obj: ex, kind: ex.kind, ex });
    });
    return list;
  }

  async function fpvToggleGrab() {
    if (!st.fpv) return;
    if (st.fpvGrab) {
      const g = st.fpvGrab;
      st.fpvGrab = null;
      const actorName = (st.agents[st.fpvSlot - 1] || {}).name || 'Owner';
      // Sync targetRoom so lerp doesn't pull it back
      if (g.id.startsWith('desk:')) {
        const idx = Number(g.id.split(':')[1]);
        if (st.targetRoom.desks[idx]) { st.targetRoom.desks[idx].x = g.obj.x; st.targetRoom.desks[idx].y = g.obj.y; }
      } else if (st.targetRoom[g.id]) {
        st.targetRoom[g.id].x = g.obj.x; st.targetRoom[g.id].y = g.obj.y;
      }
      CBM.toast(`Placed ${g.label}`);
      try {
        await CBM.api('/api/office/lounge', { action: 'move_furniture', target: g.id, x: g.obj.x, y: g.obj.y, by: actorName });
      } catch (e) { CBM.toast(e.message || 'Could not save position'); }
      return;
    }
    if (st.fpvTarget && st.fpvTarget.type === 'furniture') {
      st.fpvGrab = st.fpvTarget.ref;
      CBM.toast(`Grabbed ${st.fpvGrab.label} — walk to move, then Drop`);
    } else {
      CBM.toast('Look at a desk, table, or item within reach to grab it');
    }
  }

  function fpvInteractAgent(mode) {
    if (!st.fpvTarget || st.fpvTarget.type !== 'agent') {
      CBM.toast('Look directly at a teammate to interact');
      return;
    }
    const ag = st.fpvTarget.ref;
    if (mode === 'talk') {
      st.cmdTarget = ag.name;
      st.showTopChat = true;
      paint();
      const inp = st.main && st.main.querySelector('.of-cmd input');
      if (inp) inp.focus();
    } else if (mode === 'pat') {
      careAgent(ag.name, 'pet');
    } else if (mode === 'provoke') {
      careAgent(ag.name, 'provoke');
    }
  }

  // Keyboard controls for 3D FPV (ignored when typing in an input)
  window.addEventListener('keydown', (e) => {
    if (!st.fpv || CBM.S.route.m !== 'office') return;
    const ae = document.activeElement;
    if (ae && (ae.tagName === 'INPUT' || ae.tagName === 'TEXTAREA' || ae.tagName === 'SELECT')) return;
    const k = e.key.toLowerCase();
    if (['w', 'a', 's', 'd', 'q', 'e', 'arrowup', 'arrowdown', 'arrowleft', 'arrowright'].includes(k)) {
      st.fpvKeys[k] = true;
      e.preventDefault();
    } else if (k === 'g') {
      e.preventDefault(); fpvToggleGrab();
    } else if (k === 'f') {
      e.preventDefault(); fpvInteractAgent('talk');
    } else if (k === 'p') {
      e.preventDefault(); fpvInteractAgent('pat');
    } else if (k === 'r') {
      e.preventDefault(); fpvInteractAgent('provoke');
    } else if (k === 'enter' && st.fpvTarget && st.fpvTarget.type === 'door') {
      e.preventDefault(); exitOfficeDoor();
    } else if (k === 'escape') {
      toggleFpv();
    }
  });
  window.addEventListener('keyup', (e) => {
    const k = e.key.toLowerCase();
    if (st.fpvKeys[k]) delete st.fpvKeys[k];
  });

  function exitOfficeDoor() {
    const a = st.agents[st.fpvSlot - 1] || st.agents[0];
    if (!a) return;
    st.fpvKeys = {};
    st.fpvGrab = null;
    // Step slightly back from the door indoors so returning doesn't re-trigger immediately
    a.x = 0.22; a.y = 0.78; a.tx = 0.22; a.ty = 0.78;
    if (window.CBMWorld && typeof window.CBMWorld.enterFromOfficeDoor === 'function') {
      window.CBMWorld.enterFromOfficeDoor(a.name, st.data);
    }
    CBM.toast(`🚪 ${a.name} exited through the Office door into the dedicated 3D World tab!`);
    CBM.setMode('world');
  }

  async function pickNewCareer(agentName) {
    try {
      const r = await CBM.api('/api/office/lounge', { action: 'set_career', agent: agentName });
      if (r && r.ok && r.career) {
        CBM.toast(`${r.career.emoji} ${agentName} chose: ${r.career.title}!`);
        fetchOffice();
      }
    } catch (e) { CBM.toast(e.message || 'Could not switch career'); }
  }

  window.CBMOfficeBridge = {
    returnFromWorld(agentName) {
      const idx = AGENT_NAMES.findIndex((n) => n === agentName);
      if (idx >= 0) { st.fpvSlot = idx + 1; st.selected = idx + 1; }
      const a = st.agents[st.fpvSlot - 1] || st.agents[0];
      if (a) { a.x = 0.24; a.y = 0.76; a.tx = 0.24; a.ty = 0.76; }
      st.fpv = true;
      st.fpvYaw = Math.atan2(0.5 - (a ? a.x : 0.24), 0.5 - (a ? a.y : 0.76));
      st.officeTab = 'stage';
      paint();
      fetchOffice();
    },
  };

  function stepFpv(dt) {
    const a = st.agents[st.fpvSlot - 1];
    if (!a) return;
    const K = st.fpvKeys;
    const turnSpd = 2.0 * dt;
    if (K.q || K.arrowleft) st.fpvYaw -= turnSpd;
    if (K.e || K.arrowright) st.fpvYaw += turnSpd;
    const fwd = (K.w || K.arrowup ? 1 : 0) - (K.s || K.arrowdown ? 1 : 0);
    const strafe = (K.d ? 1 : 0) - (K.a ? 1 : 0);
    if (fwd || strafe) {
      const spd = 0.24 * dt;
      const sx = Math.sin(st.fpvYaw), sz = Math.cos(st.fpvYaw);
      const rx = Math.cos(st.fpvYaw), rz = -Math.sin(st.fpvYaw);
      const nx = a.x + (sx * fwd + rx * strafe) * spd;
      const ny = a.y + (sz * fwd + rz * strafe) * spd;
      a.x = Math.max(0.06, Math.min(0.94, nx));
      a.y = Math.max(0.08, Math.min(0.92, ny));
      a.tx = a.x; a.ty = a.y;
      a.walking = true;
      // Walk right through the South-West Office Exit Door into the open 3D World!
      if (!st.fpvGrab && a.x >= 0.04 && a.x <= 0.20 && a.y >= 0.88) {
        exitOfficeDoor();
        return;
      }
    } else {
      a.walking = false;
    }
    // Carry grabbed furnishing ~1.4m in front of camera
    if (st.fpvGrab) {
      const gx = a.x + Math.sin(st.fpvYaw) * 0.14;
      const gy = a.y + Math.cos(st.fpvYaw) * 0.14;
      st.fpvGrab.obj.x = Math.max(0.08, Math.min(0.92, gx));
      st.fpvGrab.obj.y = Math.max(0.10, Math.min(0.88, gy));
    }
  }

  function drawOffice3D() {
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
    const me = st.agents[st.fpvSlot - 1] || st.agents[0];
    const camX = me.x * 10, camY = 1.55, camZ = me.y * 10;
    const cy = Math.cos(st.fpvYaw), sy = Math.sin(st.fpvYaw);
    const cp = Math.cos(st.fpvPitch), sp = Math.sin(st.fpvPitch);
    const fov = Math.min(W, H) * 0.88;
    const cx0 = W * 0.5, cy0 = H * 0.5;
    const NEAR = 0.25;

    function toCam(wx, wy, wz) {
      const dx = wx - camX, dy = wy - camY, dz = wz - camZ;
      const rx = dx * cy - dz * sy;
      const rz = dx * sy + dz * cy;
      const ry = dy * cp - rz * sp;
      const fz = dy * sp + rz * cp;
      return { x: rx, y: ry, z: fz };
    }
    function projCam(c) {
      return { x: cx0 + (c.x / c.z) * fov, y: cy0 - (c.y / c.z) * fov, z: c.z };
    }
    function projWorld(wx, wy, wz) {
      const c = toCam(wx, wy, wz);
      if (c.z < NEAR) return null;
      return projCam(c);
    }
    function clipNear(pts) {
      const out = [];
      for (let i = 0; i < pts.length; i++) {
        const a = pts[i], b = pts[(i + 1) % pts.length];
        const aIn = a.z >= NEAR, bIn = b.z >= NEAR;
        if (aIn) out.push(a);
        if (aIn !== bIn) {
          const t = (NEAR - a.z) / (b.z - a.z);
          out.push({ x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t, z: NEAR });
        }
      }
      return out;
    }
    function drawPoly3D(worldPts, fill, stroke, lw) {
      const cPts = clipNear(worldPts.map((p) => toCam(p[0], p[1], p[2])));
      if (cPts.length < 3) return;
      ctx.beginPath();
      cPts.forEach((c, idx) => {
        const s = projCam(c);
        if (idx === 0) ctx.moveTo(s.x, s.y); else ctx.lineTo(s.x, s.y);
      });
      ctx.closePath();
      if (fill) { ctx.fillStyle = fill; ctx.fill(); }
      if (stroke) { ctx.strokeStyle = stroke; ctx.lineWidth = lw || 1; ctx.stroke(); }
    }
    function drawLine3D(p1, p2, stroke, lw) {
      const cPts = clipNear([toCam(p1[0], p1[1], p1[2]), toCam(p2[0], p2[1], p2[2])]);
      if (cPts.length < 2) return;
      const a = projCam(cPts[0]), b = projCam(cPts[1]);
      ctx.strokeStyle = stroke; ctx.lineWidth = lw || 1;
      ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
    }
    function drawBox3D(bx, by, bz, sx, syH, sz, topCol, sideCol, strokeCol) {
      const hx = sx / 2, hz = sz / 2, y0 = by, y1 = by + syH;
      const faces = [
        { pts: [[bx - hx, y1, bz - hz], [bx + hx, y1, bz - hz], [bx + hx, y1, bz + hz], [bx - hx, y1, bz + hz]], col: topCol },
        { pts: [[bx - hx, y0, bz - hz], [bx + hx, y0, bz - hz], [bx + hx, y1, bz - hz], [bx - hx, y1, bz - hz]], col: sideCol },
        { pts: [[bx + hx, y0, bz + hz], [bx - hx, y0, bz + hz], [bx - hx, y1, bz + hz], [bx + hx, y1, bz + hz]], col: sideCol },
        { pts: [[bx - hx, y0, bz + hz], [bx - hx, y0, bz - hz], [bx - hx, y1, bz - hz], [bx - hx, y1, bz + hz]], col: sideCol },
        { pts: [[bx + hx, y0, bz - hz], [bx + hx, y0, bz + hz], [bx + hx, y1, bz + hz], [bx + hx, y1, bz - hz]], col: sideCol },
      ];
      faces.forEach((f) => {
        let cx = 0, cyy = 0, cz = 0;
        f.pts.forEach((p) => { cx += p[0]; cyy += p[1]; cz += p[2]; });
        f.d = Math.hypot(cx / 4 - camX, cyy / 4 - camY, cz / 4 - camZ);
      });
      faces.sort((a, b) => b.d - a.d);
      faces.forEach((f) => drawPoly3D(f.pts, f.col, strokeCol, 1));
    }

    ctx.save();
    ctx.scale(dpr, dpr);

    const sum = (st.data && st.data.summary) || { running: 0, idle: MAX_AGENTS, queued: 0, desk_running: false };
    const slots = (st.data && st.data.slots) || [];
    const wildMode = !!(st.data && st.data.lounge && st.data.lounge.tomagyattchi);
    const now = Date.now();
    const R = st.room;
    const sty = roomStyle();

    // 1. Sky / Ceiling & Floor backdrop
    const grad = ctx.createLinearGradient(0, 0, 0, H);
    grad.addColorStop(0, wildMode ? '#1b0f26' : (sty.time_of_day === 'sunset' ? '#2c1824' : '#0b0e14'));
    grad.addColorStop(0.5, sty.wall_color || '#1c222e');
    grad.addColorStop(1, '#090c11');
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, W, H);

    // 2. Lifelike Room Shell (Custom Wood Floor, Architectural Walls, Baseboards, Ceiling Lights)
    const RM = 10, CH = 3.2;
    drawPoly3D([[0, 0, 0], [RM, 0, 0], [RM, 0, RM], [0, 0, RM]], wildMode ? '#181024' : (sty.floor_color || '#2b231d'), '#262d3a', 1.2);
    drawPoly3D([[0, CH, 0], [RM, CH, 0], [RM, CH, RM], [0, CH, RM]], '#0f131c', '#1d2430', 1);
    const wallBase = sty.wall_color || '#1c222e';
    const walls = [
      [[0, 0, 0], [RM, 0, 0], [RM, CH, 0], [0, CH, 0]],
      [[RM, 0, 0], [RM, 0, RM], [RM, CH, RM], [RM, CH, 0]],
      [[RM, 0, RM], [0, 0, RM], [0, CH, RM], [RM, CH, RM]],
      [[0, 0, RM], [0, 0, 0], [0, CH, 0], [0, CH, RM]],
    ];
    walls.forEach((w) => drawPoly3D(w, wallBase, 'rgba(255,255,255,0.1)', 1.2));

    // Wood-plank perspective floor lines + ceiling architectural light strips
    const gridCol = wildMode ? 'rgba(244, 114, 182, 0.16)' : 'rgba(0,0,0,0.22)';
    for (let g = 0.5; g < RM; g += 0.5) {
      drawLine3D([0, 0.01, g], [RM, 0.01, g], gridCol, 1);
    }
    for (let g = 1; g < RM; g += 2) {
      drawLine3D([g, 0.01, 0], [g, 0.01, RM], 'rgba(255,255,255,0.04)', 1);
    }
    for (const lx of [2.5, 5.0, 7.5]) {
      drawPoly3D([[lx - 0.14, CH - 0.02, 1.8], [lx + 0.14, CH - 0.02, 1.8], [lx + 0.14, CH - 0.02, 8.2], [lx - 0.14, CH - 0.02, 8.2]],
        wildMode ? 'rgba(244,114,182,0.4)' : 'rgba(254,243,199,0.28)', null);
    }

    // 2.5 Panoramic 3D Windows along the North (z=0.04) & East (x=9.96) Walls + Live Sky + Sunlight Pools!
    const winN = sty.window_count || 3;
    const skyTop = sty.time_of_day === 'sunset' ? '#7c2d12' : sty.time_of_day === 'night' ? '#090d1a' : '#0284c7';
    const skyBot = sty.time_of_day === 'sunset' ? '#fb923c' : sty.time_of_day === 'night' ? '#1e293b' : '#bae6fd';
    const beamFill = sty.time_of_day === 'sunset' ? 'rgba(251, 146, 60, 0.12)'
      : sty.time_of_day === 'night' ? 'rgba(56, 189, 248, 0.07)' : 'rgba(254, 243, 199, 0.10)';
    for (let wi = 0; wi < winN; wi++) {
      const wx = 1.4 + (wi * 7.2) / Math.max(1, winN - 1);
      // Window frame + two-tone sky panes
      drawPoly3D([[wx - 0.95, 1.85, 0.05], [wx + 0.95, 1.85, 0.05], [wx + 0.95, 2.75, 0.05], [wx - 0.95, 2.75, 0.05]], skyTop, '#0f172a', 2);
      drawPoly3D([[wx - 0.95, 0.85, 0.05], [wx + 0.95, 0.85, 0.05], [wx + 0.95, 1.85, 0.05], [wx - 0.95, 1.85, 0.05]], skyBot, '#0f172a', 2);
      // Distant skyline silhouette or sunlit clouds inside the window
      if (sty.time_of_day === 'night') {
        drawPoly3D([[wx - 0.7, 0.88, 0.06], [wx - 0.25, 0.88, 0.06], [wx - 0.25, 1.65, 0.06], [wx - 0.7, 1.65, 0.06]], '#0f172a', null);
        drawPoly3D([[wx + 0.1, 0.88, 0.06], [wx + 0.65, 0.88, 0.06], [wx + 0.65, 1.9, 0.06], [wx + 0.1, 1.9, 0.06]], '#0f172a', null);
      } else {
        const drift = ((now / 12000 + wi * 0.3) % 1) * 0.9 - 0.45;
        drawPoly3D([[wx + drift - 0.32, 2.15, 0.06], [wx + drift + 0.32, 2.15, 0.06], [wx + drift + 0.26, 2.38, 0.06], [wx + drift - 0.26, 2.38, 0.06]],
          sty.time_of_day === 'sunset' ? 'rgba(254,215,170,0.6)' : 'rgba(255,255,255,0.65)', null);
      }
      // Vertical window mullion + floor sunlight pool
      drawLine3D([wx, 0.85, 0.07], [wx, 2.75, 0.07], '#0f172a', 2);
      drawPoly3D([[wx - 0.9, 0.02, 0.15], [wx + 0.9, 0.02, 0.15], [wx + 1.1, 0.02, 2.2], [wx - 0.7, 0.02, 2.2]], beamFill, null);
    }

    // 3D Office Exit Doorway (south-west wall — walk right through to enter the open 3D World!)
    drawPoly3D([[0.45, 0, 9.95], [1.65, 0, 9.95], [1.65, 2.28, 9.95], [0.45, 2.28, 9.95]], '#27364d', '#38bdf8', 2.2);
    drawPoly3D([[0.60, 0.08, 9.92], [1.50, 0.08, 9.92], [1.50, 2.12, 9.92], [0.60, 2.12, 9.92]], 'rgba(56,189,248,0.22)', '#7dd3fc', 1.2);
    drawPoly3D([[0.42, 0.02, 9.20], [1.68, 0.02, 9.20], [1.68, 0.02, 9.92], [0.42, 0.02, 9.92]], 'rgba(56,189,248,0.18)', '#38bdf8', 1);
    const doorSign = projWorld(1.05, 2.52, 9.90);
    if (doorSign) {
      ctx.fillStyle = 'rgba(13,17,23,0.88)';
      roundRect(ctx, doorSign.x - 66, doorSign.y - 11, 132, 20, 6); ctx.fill();
      ctx.fillStyle = '#38bdf8';
      ctx.font = '700 10.5px ui-monospace, monospace'; ctx.textAlign = 'center';
      ctx.fillText('🚪 EXIT TO 3D WORLD', doorSign.x, doorSign.y + 3);
    }

    // 3. Collect all 3D drawables (furnishings + other agents) & sort back-to-front
    const items = [];
    const furnList = fpvFurnitureList();
    let bestTarget = null, bestScore = 999;

    function considerTarget(type, ref, wx, wy, wz, label) {
      const dist = Math.hypot(wx - camX, wz - camZ);
      if (dist > 4.6 || dist < 0.3) return;
      const p = projWorld(wx, wy, wz);
      if (!p) return;
      const off = Math.hypot(p.x - cx0, p.y - cy0);
      if (off < 95 && off + dist * 12 < bestScore) {
        bestScore = off + dist * 12;
        bestTarget = { type, ref, label, dist, sx: p.x, sy: p.y };
      }
    }
    considerTarget('door', { id: 'exit_door' }, 1.05, 1.35, 9.85, 'Exit Door to 3D World');

    furnList.forEach((f) => {
      const fx = f.obj.x * 10, fz = f.obj.y * 10;
      const dist = Math.hypot(fx - camX, fz - camZ);
      const grabbed = st.fpvGrab && st.fpvGrab.id === f.id;
      if (!grabbed) considerTarget('furniture', f, fx, 0.85, fz, f.label);
      items.push({
        d: dist,
        draw: () => {
          const hl = grabbed ? '#e3b341' : (st.fpvTarget && st.fpvTarget.type === 'furniture' && st.fpvTarget.ref.id === f.id ? '#d97757' : null);
          if (f.kind === 'desk') {
            const s = slots[f.idx] || { state: 'idle' };
            const busy = s.state !== 'idle';
            const col = hl || (busy ? (EXEC_COLOR[s.executor] || '#3fb950') : (sty.accent_color || '#d97757'));
            const wood = sty.wood_color || '#5c402c';
            // Steel desk legs + warm wood tabletop + ergonomic chair behind desk
            drawBox3D(fx - 0.64, 0, fz, 0.08, 0.72, 0.62, '#1f2430', '#161b24', '#2c3444');
            drawBox3D(fx + 0.64, 0, fz, 0.08, 0.72, 0.62, '#1f2430', '#161b24', '#2c3444');
            drawBox3D(fx, 0.72, fz, 1.56, 0.08, 0.78, wood, '#3a281c', col);
            const chZ = f.obj.y > 0.62 ? fz - 0.62 : fz + 0.62;
            drawBox3D(fx, 0, chZ, 0.44, 0.46, 0.44, '#242b38', '#181d27', '#384357');
            // Dual slim monitors + stands
            drawBox3D(fx - 0.34, 0.82, fz - 0.18, 0.52, 0.36, 0.06, '#101826', busy ? col : '#151c28', col);
            drawBox3D(fx + 0.34, 0.82, fz - 0.18, 0.52, 0.36, 0.06, '#101826', busy ? col : '#151c28', col);
            // Small lifelike 3D desk items: keyboard mat, ceramic mug, yellow sticky notes, warm desk lamp, mini succulent
            drawBox3D(fx, 0.80, fz + 0.14, 0.54, 0.03, 0.18, '#1e2430', '#12161f', '#384357');
            drawBox3D(fx - 0.58, 0.80, fz + 0.16, 0.10, 0.12, 0.10, '#f8fafc', '#cbd5e1', '#94a3b8');
            drawBox3D(fx - 0.62, 0.80, fz - 0.18, 0.12, 0.34, 0.12, '#f59e0b', '#384152', '#f59e0b');
            drawBox3D(fx + 0.56, 0.80, fz + 0.16, 0.14, 0.03, 0.14, '#facc15', '#eab308', '#ca8a04');
            drawBox3D(fx + 0.60, 0.80, fz - 0.16, 0.12, 0.16, 0.12, '#3fb950', '#92400e', '#2ea043');
          } else if (f.kind === 'huddle') {
            // Woven rug under table + walnut tabletop + central tablet & mugs
            drawPoly3D([[fx - 1.4, 0.02, fz - 1.0], [fx + 1.4, 0.02, fz - 1.0], [fx + 1.4, 0.02, fz + 1.0], [fx - 1.4, 0.02, fz + 1.0]],
              'rgba(255,255,255,0.06)', 'rgba(217,119,87,0.3)', 1);
            drawBox3D(fx, 0, fz, 0.45, 0.72, 0.45, '#1e2430', '#141922', '#2c3444');
            drawBox3D(fx, 0.72, fz, 1.85, 0.08, 1.2, now < st.huddleUntil ? '#4d3022' : (sty.wood_color || '#5c402c'), '#38261a', hl || (sty.accent_color || '#d97757'));
            drawBox3D(fx, 0.80, fz, 0.42, 0.03, 0.28, '#e2e8f0', '#94a3b8', '#38bdf8');
            drawBox3D(fx - 0.52, 0.80, fz + 0.2, 0.10, 0.12, 0.10, '#f8fafc', '#cbd5e1', '#94a3b8');
            drawBox3D(fx + 0.52, 0.80, fz - 0.2, 0.10, 0.12, 0.10, '#d97757', '#b45309', '#92400e');
          } else if (f.kind === 'whiteboard') {
            drawBox3D(fx, 1.15, fz, 2.3, 1.1, 0.12, '#1e2634', '#18202c', hl || (wildMode ? '#f472b6' : '#d97757'));
            const wp = projWorld(fx, 1.72, fz);
            if (wp && dist < 8.5) {
              ctx.fillStyle = wildMode ? '#f472b6' : '#d97757';
              ctx.font = `600 ${Math.max(9, Math.min(14, Math.round(62 / dist)))}px ui-monospace, monospace`;
              ctx.textAlign = 'center';
              ctx.fillText(wildMode ? '🔥 TOMAGYATTCHI' : `RUN ${sum.running}/4 · IDLE ${sum.idle}`, wp.x, wp.y);
            }
          } else if (f.kind === 'server') {
            drawBox3D(fx, 0, fz, 0.72, 2.1, 0.72, '#1c2330', '#121721', hl || (sum.desk_running ? '#3fb950' : '#333d4f'));
          } else if (f.kind === 'lounge') {
            drawBox3D(fx, 0, fz - 0.55, 1.15, 0.92, 0.55, '#352720', '#261d18', hl || '#d97757');
            drawBox3D(fx, 0, fz + 0.55, 1.35, 0.65, 0.75, '#252d3d', '#1b212e', hl || '#455166');
          } else if (f.kind === 'plant') {
            drawBox3D(fx, 0, fz, 0.45, 0.48, 0.45, '#5c412d', '#473222', hl || '#6e4f38');
            drawBox3D(fx, 0.48, fz, 0.68, 0.65, 0.68, '#3fb950', '#2ea043', hl || '#238636');
          } else if (f.kind === 'monitor_wall') {
            drawBox3D(fx, 0.9, fz, 1.9, 1.0, 0.14, '#101826', '#122238', hl || '#58a6ff');
          } else if (f.kind === 'arcade') {
            drawBox3D(fx, 0, fz, 0.68, 1.65, 0.65, '#2b1d45', '#1e1530', hl || '#a371f7');
          } else if (f.kind === 'bookshelf') {
            drawBox3D(fx, 0, fz, 1.2, 1.75, 0.42, '#3d2d22', '#2b2019', hl || '#6b513e');
          } else if (f.kind === 'sofa') {
            drawBox3D(fx, 0, fz, 1.5, 0.68, 0.75, '#2a3345', '#1e2432', hl || '#4d5b75');
          } else if (f.kind === 'lamp') {
            drawBox3D(fx, 0, fz, 0.25, 1.65, 0.25, '#e3b341', '#384050', hl || '#e3b341');
          } else if (f.kind === 'rug') {
            drawPoly3D([[fx - 1.1, 0.02, fz - 0.75], [fx + 1.1, 0.02, fz - 0.75], [fx + 1.1, 0.02, fz + 0.75], [fx - 1.1, 0.02, fz + 0.75]],
              'rgba(163, 113, 247, 0.18)', hl || 'rgba(163, 113, 247, 0.45)', 1.2);
          } else {
            // Custom Workshop item on a glowing 3D display pedestal!
            drawBox3D(fx, 0, fz, 0.72, 0.62, 0.72, '#1f2838', '#151b26', hl || '#38bdf8');
            const hp = projWorld(fx, 1.15 + Math.sin(now / 420) * 0.08, fz);
            if (hp && dist < 8) {
              const sz = Math.max(12, Math.min(34, Math.round(78 / dist)));
              ctx.font = `${sz}px sans-serif`; ctx.textAlign = 'center';
              ctx.fillText((f.ex && f.ex.emoji) || '✨', hp.x, hp.y);
            }
          }
          const lp = projWorld(fx, f.kind === 'whiteboard' ? 2.45 : 1.35, fz);
          if (lp && dist < 6.5) {
            ctx.fillStyle = hl || '#9aa4b2';
            ctx.font = '600 10px ui-monospace, monospace'; ctx.textAlign = 'center';
            ctx.fillText(f.label, lp.x, lp.y);
          }
        },
      });
    });

    // Other 3 agents in 3D space
    st.agents.forEach((a, i) => {
      if (a.slot === st.fpvSlot) return;
      const ax = a.x * 10, az = a.y * 10;
      const dist = Math.hypot(ax - camX, az - camZ);
      const s = slots[i] || { state: 'idle' };
      const pet = petFor(a.name);
      considerTarget('agent', a, ax, 1.35, az, a.name);
      items.push({
        d: dist,
        draw: () => {
          const roasting = pet.activity === 'roasting';
          const celebrating = wildMode || pet.activity === 'playing' || pet.activity === 'celebrating' || pet.activity === 'party';
          const hop = celebrating ? Math.abs(Math.sin(now / 120 + i)) * 0.25 : 0;
          const col = s.state === 'idle' ? (roasting ? '#f85149' : wildMode ? '#f472b6' : '#58a6ff') : (EXEC_COLOR[s.executor] || '#3fb950');
          const aimed = st.fpvTarget && st.fpvTarget.type === 'agent' && st.fpvTarget.ref.slot === a.slot;
          // 3D Hoodie body
          drawBox3D(ax, hop, az, 0.56, 1.15, 0.42, col, col, aimed ? '#e3b341' : '#13161c');
          // 3D Head billboard
          const headP = projWorld(ax, 1.42 + hop, az);
          if (headP && dist > 0.3) {
            const rad = Math.max(8, Math.min(38, (0.24 / dist) * fov));
            ctx.fillStyle = '#f1d7c4';
            ctx.beginPath(); ctx.arc(headP.x, headP.y, rad, 0, Math.PI * 2); ctx.fill();
            ctx.strokeStyle = aimed ? '#e3b341' : '#1b202b'; ctx.lineWidth = aimed ? 2.2 : 1.2; ctx.stroke();
            // Eyes
            ctx.fillStyle = '#13161c';
            ctx.beginPath(); ctx.arc(headP.x - rad * 0.32, headP.y - rad * 0.08, Math.max(1.5, rad * 0.13), 0, Math.PI * 2); ctx.fill();
            ctx.beginPath(); ctx.arc(headP.x + rad * 0.32, headP.y - rad * 0.08, Math.max(1.5, rad * 0.13), 0, Math.PI * 2); ctx.fill();
            // Nameplate
            ctx.fillStyle = aimed ? '#e3b341' : '#e6e8ec';
            ctx.font = '600 11px ui-monospace, monospace'; ctx.textAlign = 'center';
            ctx.fillText(`${a.name} · L${pet.level || 1}`, headP.x, headP.y - rad - 8);
            // Speech bubble in 3D!
            if (a.bubble && now < a.bubbleUntil) {
              const txt = a.bubble.length > 36 ? a.bubble.slice(0, 35) + '…' : a.bubble;
              ctx.font = '11px ui-monospace, monospace';
              const tw = ctx.measureText(txt).width + 14;
              const bx = Math.max(12, Math.min(W - tw - 12, headP.x - tw / 2));
              const by = Math.max(12, headP.y - rad - 44);
              ctx.fillStyle = 'rgba(18, 22, 30, 0.94)'; ctx.strokeStyle = '#d97757'; ctx.lineWidth = 1.2;
              roundRect(ctx, bx, by, tw, 22, 6); ctx.fill(); ctx.stroke();
              ctx.fillStyle = '#e6e8ec'; ctx.textAlign = 'left';
              ctx.fillText(txt, bx + 7, by + 14.5);
            }
          }
        },
      });
    });

    // 3D Condensed Trophy Bookcase in FPV mode
    {
      const tc3 = (st.room && st.room.trophy_case) || { x: 0.10, y: 0.84 };
      const tcx3 = tc3.x * 10, tcz3 = tc3.y * 10;
      const tdist = Math.hypot(tcx3 - camX, tcz3 - camZ);
      items.push({
        d: tdist,
        draw: () => {
          drawBox3D(tcx3, 0, tcz3, 1.05, 1.65, 0.36, '#3a271b', '#261911', '#fbbf24');
          if (tdist < 7.5) {
            AGENT_NAMES.forEach((nm, rIdx) => {
              const condensed = condenseTrophies(petFor(nm));
              const sp = projWorld(tcx3, 1.45 - rIdx * 0.32, tcz3);
              if (sp) {
                const txt = `${nm[0]}: ` + (condensed.length ? condensed.slice(0, 3).map((g) => `${g.emoji}×${g.count}`).join(' ') : '—');
                ctx.fillStyle = '#fde68a';
                ctx.font = '700 9.5px ui-monospace, monospace'; ctx.textAlign = 'center';
                ctx.fillText(txt, sp.x, sp.y);
              }
            });
          }
        },
      });
    }

    // Dispatcher Visitor in 3D space when checking in on updates!
    if (st.dispatcher && st.dispatcher.visible) {
      const dv = st.dispatcher;
      const vx = dv.x * 10, vz = dv.y * 10;
      const vdist = Math.hypot(vx - camX, vz - camZ);
      items.push({
        d: vdist,
        draw: () => {
          drawBox3D(vx, 0, vz, 0.62, 1.24, 0.44, '#181c28', '#141824', '#e3b341');
          drawBox3D(vx + 0.36, 0.78, vz, 0.14, 0.24, 0.06, '#38bdf8', '#0284c7', '#e3b341');
          const hp = projWorld(vx, 1.52, vz);
          if (hp && vdist > 0.3) {
            const rad = Math.max(9, Math.min(40, (0.26 / vdist) * fov));
            ctx.fillStyle = '#f1d7c4';
            ctx.beginPath(); ctx.arc(hp.x, hp.y, rad, 0, Math.PI * 2); ctx.fill();
            ctx.strokeStyle = '#e3b341'; ctx.lineWidth = 2.2; ctx.stroke();
            ctx.fillStyle = '#e3b341'; ctx.font = '700 11px ui-monospace, monospace'; ctx.textAlign = 'center';
            ctx.fillText('✦ Dispatcher', hp.x, hp.y - rad - 9);
            if (dv.active && dv.say) {
              const txt = dv.say.length > 38 ? dv.say.slice(0, 37) + '…' : dv.say;
              ctx.font = '11px ui-monospace, monospace';
              const tw = ctx.measureText(txt).width + 14;
              const bx = Math.max(12, Math.min(W - tw - 12, hp.x - tw / 2));
              const by = Math.max(12, hp.y - rad - 44);
              ctx.fillStyle = 'rgba(20, 22, 30, 0.96)'; ctx.strokeStyle = '#e3b341'; ctx.lineWidth = 1.4;
              roundRect(ctx, bx, by, tw, 22, 6); ctx.fill(); ctx.stroke();
              ctx.fillStyle = '#fef3c7'; ctx.textAlign = 'left';
              ctx.fillText(txt, bx + 7, by + 14.5);
            }
          }
        },
      });
    }

    st.fpvTarget = bestTarget;
    items.sort((a, b) => b.d - a.d);
    items.forEach((it) => it.draw());

    // 4. 3D Floating Particles
    st.particles.forEach((p) => {
      const pp = projWorld(p.x * 10, 1.5 + (p.life / p.maxLife) * 0.9, p.y * 10);
      if (!pp) return;
      ctx.save();
      ctx.globalAlpha = Math.max(0, 1 - p.life / p.maxLife);
      ctx.fillStyle = p.color; ctx.font = 'bold 16px sans-serif'; ctx.textAlign = 'center';
      ctx.fillText(p.text, pp.x, pp.y);
      ctx.restore();
    });

    // 5. Center Crosshair Reticle + Contextual Target Prompt
    ctx.strokeStyle = st.fpvGrab ? '#e3b341' : (st.fpvTarget ? '#d97757' : 'rgba(230,232,236,0.6)');
    ctx.lineWidth = 1.6;
    ctx.beginPath();
    ctx.moveTo(cx0 - 8, cy0); ctx.lineTo(cx0 + 8, cy0);
    ctx.moveTo(cx0, cy0 - 8); ctx.lineTo(cx0, cy0 + 8);
    ctx.stroke();

    const promptText = st.fpvGrab
      ? `Holding "${st.fpvGrab.label}" · Walk to rearrange · [G] Drop`
      : st.fpvTarget && st.fpvTarget.type === 'door'
        ? `🚪 Walk through Exit Door or press [Enter] to enter 3D World!`
        : st.fpvTarget && st.fpvTarget.type === 'furniture'
          ? `[G] Grab "${st.fpvTarget.label}"`
          : st.fpvTarget && st.fpvTarget.type === 'agent'
            ? `${st.fpvTarget.label} · [F] Talk · [P] Pat · [R] Provoke`
            : `FPV: ${me.name} · WASD walk · Drag to look · Walk out 🚪 Door`;
    ctx.font = '600 11.5px ui-monospace, monospace';
    const ptw = ctx.measureText(promptText).width + 20;
    ctx.fillStyle = 'rgba(13, 16, 22, 0.85)'; ctx.strokeStyle = '#333d4f'; ctx.lineWidth = 1;
    roundRect(ctx, cx0 - ptw / 2, 14, ptw, 24, 12); ctx.fill(); ctx.stroke();
    ctx.fillStyle = st.fpvGrab ? '#e3b341' : '#e6e8ec'; ctx.textAlign = 'center';
    ctx.fillText(promptText, cx0, 30);

    // 6. Top-Right 2D Mini-Map Radar
    const mm = 96, mx = W - mm - 12, my = 12;
    ctx.fillStyle = 'rgba(13, 16, 22, 0.82)'; ctx.strokeStyle = '#333d4f'; ctx.lineWidth = 1;
    roundRect(ctx, mx, my, mm, mm, 8); ctx.fill(); ctx.stroke();
    (R.desks || []).forEach((d) => {
      ctx.fillStyle = '#3a465c'; ctx.fillRect(mx + d.x * mm - 4, my + d.y * mm - 3, 8, 6);
    });
    st.agents.forEach((a) => {
      ctx.fillStyle = a.slot === st.fpvSlot ? '#d97757' : '#58a6ff';
      ctx.beginPath(); ctx.arc(mx + a.x * mm, my + a.y * mm, a.slot === st.fpvSlot ? 4 : 3, 0, Math.PI * 2); ctx.fill();
    });
    // Viewing direction line on radar
    ctx.strokeStyle = '#d97757'; ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.moveTo(mx + me.x * mm, my + me.y * mm);
    ctx.lineTo(mx + (me.x + Math.sin(st.fpvYaw) * 0.18) * mm, my + (me.y + Math.cos(st.fpvYaw) * 0.18) * mm);
    ctx.stroke();

    ctx.restore();
  }

  function loop(ts) {
    if (!st.canvas || !st.canvas.isConnected || CBM.S.route.m !== 'office') {
      st.raf = 0; return;
    }
    const dt = Math.min(0.08, st.lastFrame ? (ts - st.lastFrame) / 1000 : 0.016);
    st.lastFrame = ts;
    stepSim(dt);
    if (st.fpv) {
      stepFpv(dt);
      drawOffice3D();
    } else {
      drawOffice();
    }
    st.raf = requestAnimationFrame(loop);
  }

  function normCoords(e) {
    const r = st.canvas.getBoundingClientRect();
    return { nx: (e.clientX - r.left) / r.width, ny: (e.clientY - r.top) / r.height };
  }

  function onCanvasDown(e) {
    if (!st.canvas) return;
    if (st.fpv) {
      st.fpvLook = { x: e.clientX, y: e.clientY };
      st.canvas.style.cursor = 'grabbing';
      return;
    }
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
    if (st.fpv && st.fpvLook) {
      const dx = e.clientX - st.fpvLook.x, dy = e.clientY - st.fpvLook.y;
      st.fpvLook = { x: e.clientX, y: e.clientY };
      st.fpvYaw += dx * 0.006;
      st.fpvPitch = Math.max(-0.45, Math.min(0.42, st.fpvPitch - dy * 0.004));
      return;
    }
    if (!st.dragging || !st.canvas) return;
    const { nx, ny } = normCoords(e);
    const ex = (st.room.extras || []).find((x) => x.id === st.dragging.itemId);
    if (ex) {
      ex.x = Math.max(0.08, Math.min(0.92, nx));
      ex.y = Math.max(0.12, Math.min(0.88, ny));
    }
  }

  async function onCanvasUp() {
    if (st.fpvLook) {
      st.fpvLook = null;
      if (st.canvas) st.canvas.style.cursor = 'crosshair';
      return;
    }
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
    if (!st.canvas || st.fpv) return;
    const { nx, ny } = normCoords(e);
    const hit = st.agents.find((a) => Math.hypot(a.x - nx, a.y - ny) < 0.08);
    if (hit) careAgent(hit.name, 'pet');
  }

  function onCanvasClick(e) {
    if (!st.canvas || st.fpv) return;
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
  // A line an agent said to the Owner (not the Owner's own line, and not an automatic notice).
  function toOwner(m) {
    return !m.notice && m.executor !== 'owner' && m.kind !== 'task' && m.kind !== 'handoff'
      && (String(m.to || '').toLowerCase() === 'owner' || !!m.reply_to);
  }

  // Chat older than the live list holds, read back from the PC's day files.
  async function loadOlderChat() {
    if (st.olderBusy) return;
    st.olderBusy = true;
    try {
      const live = (st.data && st.data.comms) || [];
      const oldest = [...st.olderChat, ...live].reduce((t, m) => (m.at && m.at < t ? m.at : t), Date.now() / 1000 + 1);
      const r = await CBM.api(`/api/office/history?before=${encodeURIComponent(oldest)}&limit=40&notices=${st.chatFilter === 'Notices' ? 1 : 0}`);
      const have = new Set([...st.olderChat, ...live].map((m) => m.id).filter(Boolean));
      st.olderChat = st.olderChat.concat((r.items || []).filter((m) => !have.has(m.id)));
      st.olderMore = !!r.more;
      if (!(r.items || []).length) CBM.toast('Nothing earlier is kept');
    } catch (e) { CBM.toast(e.message || 'Could not load earlier chat'); }
    st.olderBusy = false;
    paint();
  }

  function renderCommsRows(mergedComms, withAudit) {
    return mergedComms.length ? mergedComms.map((m) => h('div', { class: 'of-msg' + (m.notice ? ' notice' : '') + (toOwner(m) ? ' to-owner' : '') },
      h('div', {},
        h('span', { class: 'ts', text: `[${fmtTime(m.at)}]` }),
        toOwner(m) ? h('span', { class: 'tag you', title: 'Said to you', text: m.kind === 'idea' ? '💡 idea for you' : 'to you' }) : null,
        m.kind === 'research' ? h('span', { class: 'tag', text: 'web' }) : null,
        m.kind === 'layout' ? h('span', { class: 'tag', text: 'room' }) : null,
        m.kind === 'craft' ? h('span', { class: 'tag', text: 'item' }) : null,
        m.kind === 'trophy' ? h('span', { class: 'tag', style: 'background:rgba(251,191,36,.2);color:#fbbf24', text: '🏆 trophy' }) : null,
        m.kind === 'mission' ? h('span', { class: 'tag', text: 'mission' }) : null,
        m.kind === 'world' ? h('span', { class: 'tag', title: 'Said where they met in the 3D world', text: `3D world${m.place ? ' · ' + m.place : ''}` }) : null,
        m.kind === 'wild' ? h('span', { class: 'tag wild', text: 'gyatt' }) : null,
        m.vibe ? h('span', { class: 'tag', text: `✦ ${m.vibe}` }) : null,
        h('span', { class: 'who ' + (m.executor || ''), text: `${m.from}→${m.to}: ` }),
        h('span', { text: m.text }),
        m.task_id ? h('a', { class: 'of-msg-link', text: 'open task',
          onclick: () => CBM.setMode('dispatch', { view: 'tasks', task: m.task_id }) }) : null),
      m.thought && !m.notice ? h('div', { class: 'of-thought', text: `💭 ${m.thought}` }) : null,
      m.kind === 'idea' && m.idea_id ? h('div', { class: 'of-fb-row' },
        h('button', { class: 'small primary', onclick: () => answerIdea(m.idea_id, true) }, 'Yes, make it a task'),
        h('button', { class: 'small', onclick: () => answerIdea(m.idea_id, false) }, 'Not now'),
        h('button', { class: 'small', onclick: () => { st.officeTab = 'ideas'; st.bottomTab = 'ideas'; paint(); } }, 'Open ideas')) : null,
      withAudit && m.executor !== 'owner' && !m.notice ? h('div', { class: 'of-fb-row' },
        h('button', { class: 'small', onclick: () => sendAuditFeedback(m, true) }, '👍 Good'),
        h('button', { class: 'small', onclick: () => sendAuditFeedback(m, false) }, '👎 Needs Fix'),
        h('button', { class: 'small', onclick: () => {
          st.cmdTarget = AGENT_NAMES.includes(m.from) ? m.from : 'Office';
          const inp = st.main && st.main.querySelector('.of-cmd input');
          if (inp) { inp.value = `Re: "${String(m.text || '').slice(0, 40)}…" — `; st.cmdText = inp.value; inp.focus(); }
        } }, '💬 Reply')) : null)) : [h('div', { class: 'of-empty', text: 'Waiting for office activity…' })];
  }

  function paintDetail() {
    if (!st.detail || !st.detail.isConnected) return;
    const slots = (st.data && st.data.slots) || [];
    const s = slots[st.selected - 1] || { slot: st.selected, state: 'idle', title: 'Idle · Ready for work', status: 'Standing by' };
    const agent = st.agents[st.selected - 1] || st.agents[0];
    const pet = petFor(agent.name);
    const vbar = (lbl, val, col) => h('div', { class: 'of-vrow' },
      h('div', { class: 'top' }, h('span', { text: lbl }), h('span', { text: `${val}%` })),
      h('div', { class: 'of-vbar' }, h('i', { style: `width:${Math.max(0, Math.min(100, val))}%;background:${col}` })));
    const customItems = ((st.room && st.room.extras) || []).filter((e) => e.kind === 'custom' && e.gifted_to !== agent.name);

    st.detail.replaceChildren(h('div', { class: 'of-side' },
      h('div', {},
        h('div', { class: 'of-agent-tabs' },
          ...AGENT_NAMES.map((nm, idx) => h('button', {
            class: st.selected === idx + 1 ? 'on' : '',
            onclick: () => { st.selected = idx + 1; paint(); },
          }, nm))),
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
            vbar('Bond', pet.bond ?? 35, '#e3b341'),
            vbar(`XP (${pet.xp || 0} · ${100 - ((pet.xp || 0) % 100)} to L${(pet.level || 1) + 1})`, (pet.xp || 0) % 100, '#fbbf24')),
          h('div', { class: 'of-care-row' },
            h('button', { class: 'small primary', title: 'Reward with Golden Idea Cup (+38 XP)', onclick: () => awardTrophy(agent.name, 'golden_cup', '', 'Manual owner reward') }, '🏆 Award Trophy'),
            h('button', { class: 'small', onclick: () => careAgent(agent.name, 'coffee') }, '☕ Coffee'),
            h('button', { class: 'small', onclick: () => careAgent(agent.name, 'praise') }, '🙌 Praise'),
            h('button', { class: 'small', onclick: () => careAgent(agent.name, 'play') }, '🎮 Play'),
            h('button', { class: 'small', onclick: () => careAgent(agent.name, 'nap') }, '💤 Nap'),
            h('button', { class: 'small of-wild-btn', onclick: () => careAgent(agent.name, 'provoke') }, '🔥 Provoke'),
            h('button', { class: 'small', onclick: () => careAgent(agent.name, 'party') }, '🕺 Party'),
            customItems.length ? h('button', { class: 'small', onclick: () => giftExistingItem(customItems[customItems.length - 1].id, agent.name) },
              `🎁 Gift ${customItems[customItems.length - 1].label.slice(0, 12)}`) : null),
          h('div', { style: 'margin-top:7px;display:flex;flex-wrap:wrap;gap:6px;align-items:center;padding:6px 8px;border-radius:8px;background:rgba(56,189,248,.08);border:1px solid rgba(56,189,248,.28)' },
            h('span', { style: 'font-size:11.5px;color:var(--text);font-weight:600', text: `🌟 Career: ${(pet.career && pet.career.emoji) || '👮'} ${(pet.career && pet.career.title) || 'Explorer'}` }),
            pet.career && pet.career.note ? h('span', { style: 'font-size:11px;color:var(--muted);flex:1 1 160px', text: pet.career.note }) : null,
            h('button', { class: 'small', onclick: () => pickNewCareer(agent.name) }, '🎲 Switch Career')),
          h('div', { class: 'of-skin-row', style: 'margin-top:8px;display:flex;flex-wrap:wrap;gap:6px;align-items:center;padding:7px 8px;border-radius:8px;background:rgba(163,113,247,.08);border:1px solid rgba(163,113,247,.28)' },
            h('span', { style: 'font-size:11.5px;color:var(--text);font-weight:600', text: `🎭 Skin: ${(pet.avatar && pet.avatar.emoji) || '✨'} ${(pet.avatar && pet.avatar.label) || 'Custom Object'}` }),
            h('input', {
              value: st.skinHint,
              placeholder: 'Optional vibe (e.g. rubber duck, cyber cat)…',
              style: 'flex:1 1 130px;font-size:11.5px;padding:4px 7px;border-radius:6px;background:var(--bg);color:var(--text);border:1px solid var(--border)',
              oninput: (e) => { st.skinHint = e.target.value; },
              onkeydown: (e) => { if (e.key === 'Enter') regenAgentSkin(agent.name); },
            }),
            h('button', {
              class: 'small primary',
              disabled: st.skinBusy === agent.name,
              onclick: () => regenAgentSkin(agent.name),
            }, st.skinBusy === agent.name ? 'Generating…' : '🎭 Regenerate Skin')),
          (pet.crafted_items || []).length ? h('div', { style: 'margin-top:6px' },
            h('div', { style: 'font-size:11px;color:var(--muted);margin-bottom:4px;font-weight:600', text: `📚 ${agent.name}'s Bookcase (${pet.crafted_items.length} built objects):` }),
            h('div', { class: 'of-gifts' },
              pet.crafted_items.slice().reverse().map((ci) => h('span', { class: 'of-gift-chip', style: 'display:inline-flex;align-items:center;gap:4px' },
                h('span', { text: `${ci.emoji || '✨'} ${ci.label}` }),
                h('button', {
                  style: 'border:none;background:transparent;color:var(--muted);cursor:pointer;padding:0 2px;font-size:12px',
                  title: 'Delete from bookcase',
                  onclick: () => removeCraftedItem(agent.name, ci.id),
                }, '×'))))) : null,
          condenseTrophies(pet).length ? h('div', { style: 'margin-top:6px' },
            h('div', { style: 'font-size:11px;color:#fde68a;margin-bottom:4px;font-weight:600', text: `🏆 ${agent.name}'s Condensed Trophy Shelf (${(pet.trophies || []).length} total awards):` }),
            h('div', { class: 'of-gifts' },
              condenseTrophies(pet).map((g) => h('span', {
                class: 'of-gift-chip',
                style: 'border-color:rgba(251,191,36,.45);color:#fde68a;font-weight:600',
                title: `Awarded ${g.count}× (+${g.total_xp} XP total)${g.latest_reason ? ' · Latest: ' + g.latest_reason : ''}`,
                text: `${g.emoji || '🏆'} ${g.label} ×${g.count} (+${g.total_xp} XP)`,
              })))) : null,
          (pet.gifts || []).length ? h('div', { class: 'of-gifts' },
            pet.gifts.map((g) => h('span', { class: 'of-gift-chip', text: `🎁 ${g}` }))) : null,
          (() => {
            const sit = (st.data && st.data.awareness && st.data.awareness[agent.name]) || null;
            const prof = (sit && sit.persona) || {};
            const styleInp = h('input', {
              placeholder: 'Tune persona style or catchphrase (Enter to save)…',
              style: 'flex:1 1 150px;font-size:11px;padding:4px 7px;border-radius:6px;background:var(--bg);color:var(--text);border:1px solid var(--border)',
              onkeydown: async (e) => {
                if (e.key === 'Enter' && styleInp.value.trim()) {
                  const v = styleInp.value.trim();
                  styleInp.value = '';
                  await CBM.api('/api/office/lounge', { action: 'persona_update', agent: agent.name, voice_style: v, catchphrase: v });
                  CBM.toast(`🎭 Updated ${agent.name}'s persona style!`);
                  fetchOffice();
                }
              },
            });
            return h('div', { class: 'of-persona-box', style: 'margin-top:8px;padding:8px 10px;border-radius:9px;background:rgba(56,189,248,.05);border:1px solid rgba(56,189,248,.24);font-size:11.5px;line-height:1.45' },
              h('div', { style: 'display:flex;justify-content:space-between;align-items:center;gap:6px;margin-bottom:3px;flex-wrap:wrap' },
                h('b', { style: 'color:#7dd3fc', text: `🎭 ${prof.archetype || agent.role}` }),
                prof.style_tag ? h('span', { class: 'of-pill accent', text: prof.style_tag }) : null),
              h('div', { style: 'color:var(--text)', text: `Voice: ${pet.voice_style || prof.voice_cadence || ''}` }),
              prof.preferred_vehicle_label ? h('div', { style: 'color:var(--muted);margin-top:2px', text: `Signature Ride: ${prof.preferred_vehicle_label} · Quirk: ${prof.quirk || ''}` }) : null,
              sit ? h('div', { style: 'margin-top:6px;padding-top:6px;border-top:1px solid rgba(255,255,255,.08)' },
                h('div', { style: 'font-weight:700;color:#4ade80;margin-bottom:2px', text: `📡 Live 360° Situational Awareness (${sit.time_label || 'Live'} · ${(sit.weather || 'clear').toUpperCase()})` }),
                h('div', { style: 'color:#cbd5e1;font-size:11px', text: `📍 ${sit.inside_space ? sit.inside_space.label : sit.city_label} (${sit.coords ? sit.coords.lat + ', ' + sit.coords.lon : ''}) · 🏢 ${sit.office_floor_summary || 'Floor 1'}` }),
                (sit.nearby_entities || []).length ? h('div', { style: 'color:#94a3b8;font-size:10.5px;margin-top:2px', text: `👀 Nearby Radar: ${sit.nearby_entities.map((e) => e.name + ' (' + e.dist_m + 'm)').join(', ')}` }) : null,
                sit.thought ? h('div', { style: 'color:#fde68a;font-style:italic;margin-top:4px', text: `💭 "${sit.thought}"` }) : null) : null,
              h('div', { style: 'display:flex;gap:5px;margin-top:6px' }, styleInp));
          })(),
          h('div', { class: 'of-card-title', style: 'margin-top:8px', text: s.title }),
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
            h('button', { class: 'small', onclick: () => {
              st.cmdTarget = agent.name; st.showTopChat = true; paint();
              const inp = st.main && st.main.querySelector('.of-cmd input');
              if (inp) inp.focus();
            } }, `💬 Chat with ${agent.name}`),
            h('button', { class: 'small', onclick: () => { setFpvAgent(agent.slot); if (!st.fpv) toggleFpv(agent.slot); } },
              `👁 FPV ${agent.name}`))))));
  }

  function paint() {
    if (!st.main || !st.main.isConnected || CBM.S.route.m !== 'office') return;
    // Keep focus if user is actively typing in command, workshop, or comms input — update live chat logs in place
    const activeEl = document.activeElement;
    const typingMain = activeEl && st.main.contains(activeEl) && (activeEl.tagName === 'INPUT' || activeEl.tagName === 'TEXTAREA' || activeEl.tagName === 'SELECT');
    const typingDetail = activeEl && st.detail && st.detail.contains(activeEl) && (activeEl.tagName === 'INPUT' || activeEl.tagName === 'TEXTAREA' || activeEl.tagName === 'SELECT');
    if (typingMain || typingDetail) {
      const topLog = st.main.querySelector('.of-top-chat-log');
      if (topLog) {
        const merged = [...st.localComms, ...((st.data && st.data.comms) || [])].filter((m) => st.showNotices || !m.notice)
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
        if (st.dragging || st.fpvLook) e.preventDefault();
        else {
          const now = Date.now();
          if (now - lastTap < 320) onCanvasDblClick({ clientX: t.clientX, clientY: t.clientY });
          lastTap = now;
        }
      }, { passive: false });
      st.canvas.addEventListener('touchmove', (e) => {
        if ((!st.dragging && !st.fpvLook) || !e.touches || !e.touches.length) return;
        e.preventDefault();
        const t = e.touches[0];
        onCanvasMove({ clientX: t.clientX, clientY: t.clientY });
      }, { passive: false });
      st.canvas.addEventListener('touchend', () => { if (st.dragging || st.fpvLook) onCanvasUp(); });
      st.ctx = st.canvas.getContext('2d');
    }

    const bar = h('div', { class: 'of-bar' },
      h('div', { class: 'of-cmd' },
        h('span', { class: 'of-prompt', text: '❯' }),
        h('select', { value: st.cmdTarget, title: 'Recipient (All or specific agent)',
          onchange: (e) => { st.cmdTarget = e.target.value; } },
          h('option', { value: 'Office', selected: st.cmdTarget === 'Office', text: 'All' }),
          ...AGENT_NAMES.map((nm) => h('option', { value: nm, selected: st.cmdTarget === nm, text: '@' + nm }))),
        h('input', { value: st.cmdText, placeholder: st.cmdTarget === 'Office'
            ? (st.cmdMode === 'task' ? 'Dispatch an agent task (Enter to run)…' : 'Chat with agents or dispatch a task (Enter)…')
            : `Chat directly with ${st.cmdTarget}…`,
          oninput: (e) => { st.cmdText = e.target.value; },
          onkeydown: (e) => { if (e.key === 'Enter') quickDispatch(st.cmdMode === 'task'); } }),
        h('select', { value: st.cmdMode, title: 'Auto detects chat vs task; Task forces a job',
          onchange: (e) => { st.cmdMode = e.target.value; paint(); } },
          h('option', { value: 'auto', selected: st.cmdMode === 'auto', text: 'Auto' }),
          h('option', { value: 'task', selected: st.cmdMode === 'task', text: 'Task' })),
        h('button', { class: 'small', title: 'Speak', onclick: startVoiceInput }, '🎙'),
        h('button', { class: 'small primary', onclick: () => quickDispatch(st.cmdMode === 'task') }, st.cmdMode === 'task' ? 'Run' : 'Send')),
      h('div', { class: 'of-stats' },
        h('span', { class: 'of-pill ' + (sum.running ? 'run' : '') },
          h('span', { class: 'of-dot' }), `${sum.running || 0}/${MAX_AGENTS} active`),
        sum.approvals ? h('span', { class: 'of-pill warn' }, `${sum.approvals} approval`) : null,
        lounge.free_will !== false && !lounge.tomagyattchi ? h('span', { class: 'of-pill', text: '🕊 Free Will' }) : null,
        lounge.tomagyattchi ? h('span', { class: 'of-pill accent', text: '🔥 Tomagyattchi' }) : null));

    const liveComms = [...st.localComms, ...((d.comms) || [])].sort((a, b) => (b.at || 0) - (a.at || 0));
    const noticeCount = liveComms.filter((m) => m.notice).length;
    const topComms = liveComms.filter((m) => st.showNotices || !m.notice).slice(0, 28);
    const curMission = st.missionDraft !== null ? st.missionDraft : (lounge.mission || '');
    const topChat = h('section', { class: 'of-top-chat' + (st.showTopChat ? '' : ' collapsed') },
      h('div', { class: 'of-top-chat-head' },
        h('span', { text: lounge.tomagyattchi ? '🔥 LIVE AGENT CHAT · TOMAGYATTCHI' : '❯ LIVE AGENT CHAT · thought processes & coordination' }),
        h('div', { style: 'display:flex;gap:6px;align-items:center' },
          h('button', { class: 'small', title: 'Get a live Dispatcher debrief of agent activities & ideas', onclick: requestDebrief }, '📋 Debrief'),
          noticeCount ? h('button', { class: 'small' + (st.showNotices ? ' primary' : ''),
            title: 'Trophy verdicts, training notes and things built: kept apart from the talk',
            onclick: () => { st.showNotices = !st.showNotices; paint(); } }, `🔔 Notices (${noticeCount})`) : null,
          h('button', { class: 'small', onclick: () => { st.showTopChat = !st.showTopChat; paint(); } }, st.showTopChat ? 'Hide' : 'Show'))),
      h('div', { class: 'of-mission-bar' },
        h('span', { class: 'lbl', text: '🎯 XP Mission Focus:' }),
        h('input', { value: curMission, placeholder: 'Default: Codebase Bug-Hunt & Exploratory Frontier R&D (Wi-Fi CSI Spatial Sensing & Deep Tech)…',
          oninput: (e) => { st.missionDraft = e.target.value; },
          onkeydown: (e) => { if (e.key === 'Enter') setIdleMission(); } }),
        h('button', { class: 'small', title: 'Focus agents on finding & patching codebase bugs', onclick: () => { st.missionDraft = 'Hunt codebase bugs, concurrency race conditions, and edge-case regressions across modules and propose verified fixes for XP.'; setIdleMission(st.missionDraft); } }, '🐛 Code Bugs'),
        h('button', { class: 'small', title: 'Focus agents on Wi-Fi CSI spatial sensing & under-explored frontier R&D', onclick: () => { st.missionDraft = 'Exploratory Frontier R&D: research Wi-Fi CSI 3D spatial sensing (IEEE 802.11bf), passive through-wall RF tomography, ultrasonic wavefields, and Giga R1 RF fusion for XP.'; setIdleMission(st.missionDraft); } }, '📡 Wi-Fi Sensing R&D'),
        h('button', { class: 'small primary', onclick: () => setIdleMission() }, 'Set'),
        curMission ? h('button', { class: 'small', title: 'Reset to default ScrapWired & Lounge', onclick: () => setIdleMission('') }, 'Reset') : null),
      h('div', { class: 'of-top-chat-log' }, ...renderCommsRows(topComms)));

    const holdBtn = (lbl, key) => h('button', {
      onmousedown: (e) => { e.preventDefault(); st.fpvKeys[key] = true; },
      onmouseup: () => { delete st.fpvKeys[key]; },
      onmouseleave: () => { delete st.fpvKeys[key]; },
      ontouchstart: (e) => { e.preventDefault(); st.fpvKeys[key] = true; },
      ontouchend: () => { delete st.fpvKeys[key]; },
    }, lbl);

    const fpvHud = st.fpv ? h('div', { class: 'of-fpv-hud' },
      h('div', { class: 'of-fpv-bar' },
        h('div', { class: 'of-dpad' },
          h('span'), holdBtn('▲', 'w'), h('span'),
          holdBtn('◀', 'a'), holdBtn('▼', 's'), holdBtn('▶', 'd')),
        h('div', { class: 'of-fpv-acts' },
          h('button', { class: 'primary', onclick: exitOfficeDoor }, '🚪 Exit Door → 3D World'),
          h('button', { onclick: fpvToggleGrab }, st.fpvGrab ? 'Drop Here' : 'Grab / Move'),
          h('button', { onclick: () => fpvInteractAgent('talk') }, '💬 Talk'),
          h('button', { onclick: () => fpvInteractAgent('pat') }, '♥ Pat'),
          h('button', { onclick: () => fpvInteractAgent('provoke') }, '🔥 Provoke'),
          h('button', { onclick: () => toggleFpv() }, 'Exit FPV')))) : null;

    const curLayout = (lounge && lounge.layout) || st.room || DEFAULT_ROOM;
    const sty = roomStyle();
    const styleBar = st.showStyle ? h('div', { class: 'of-style-bar' },
      h('span', { style: 'color:var(--accent);font-weight:650', text: '🎨 Theme:' }),
      h('select', { value: sty.theme || 'modern_studio', onchange: (e) => saveRoomStyle({ theme: e.target.value }) },
        h('option', { value: 'modern_studio', selected: sty.theme === 'modern_studio', text: 'Modern Studio' }),
        h('option', { value: 'sunset_loft', selected: sty.theme === 'sunset_loft', text: 'Sunset Loft' }),
        h('option', { value: 'midnight_cyber', selected: sty.theme === 'midnight_cyber', text: 'Midnight Cyber' }),
        h('option', { value: 'botanical_bright', selected: sty.theme === 'botanical_bright', text: 'Botanical Bright' })),
      h('span', { text: 'Sky:' }),
      h('button', { class: 'small' + (sty.time_of_day === 'day' ? ' primary' : ''), onclick: () => saveRoomStyle({ time_of_day: 'day' }) }, '☀️ Day'),
      h('button', { class: 'small' + (sty.time_of_day === 'sunset' ? ' primary' : ''), onclick: () => saveRoomStyle({ time_of_day: 'sunset' }) }, '🌅 Sunset'),
      h('button', { class: 'small' + (sty.time_of_day === 'night' ? ' primary' : ''), onclick: () => saveRoomStyle({ time_of_day: 'night' }) }, '🌙 Night'),
      h('label', {}, 'Floor', h('input', { type: 'color', value: sty.floor_color || '#2b231d', onchange: (e) => saveRoomStyle({ floor_color: e.target.value }) })),
      h('label', {}, 'Wall', h('input', { type: 'color', value: sty.wall_color || '#1c222e', onchange: (e) => saveRoomStyle({ wall_color: e.target.value }) })),
      h('label', {}, 'Wood', h('input', { type: 'color', value: sty.wood_color || '#5c402c', onchange: (e) => saveRoomStyle({ wood_color: e.target.value }) })),
      h('label', {}, 'Accent', h('input', { type: 'color', value: sty.accent_color || '#d97757', onchange: (e) => saveRoomStyle({ accent_color: e.target.value }) })),
      h('label', {}, 'Windows', h('select', { value: String(sty.window_count || 3), onchange: (e) => saveRoomStyle({ window_count: Number(e.target.value) }) },
        ...[1, 2, 3, 4].map((n) => h('option', { value: String(n), selected: (sty.window_count || 3) === n, text: String(n) }))))) : null;

    const actMenu = h('div', { class: 'of-menu', hidden: true },
      h('button', { onclick: () => { actMenu.hidden = true; toggleLounge(); } }, lounge.enabled ? '⏸ Pause Downtime Lounge' : '▶ Resume Downtime Lounge'),
      h('button', { onclick: () => { actMenu.hidden = true; toggleFreeWill(); } }, lounge.free_will !== false ? '🕊 Free Will Mode (ON)' : '🕊 Enable Free Will Mode'),
      h('button', { onclick: () => { actMenu.hidden = true; toggleTomagyattchi(); } }, lounge.tomagyattchi ? '🔥 Exit Tomagyattchi Mode' : '🔥 Tomagyattchi Wild Mode'),
      h('button', { onclick: () => { actMenu.hidden = true; triggerBrainstorm(); } }, lounge.busy ? '🧠 Researching…' : '🧠 Brainstorm Now'),
      h('button', { onclick: () => { actMenu.hidden = true; requestDebrief(); } }, '📋 Live Agent Debrief'),
      h('button', { onclick: () => { actMenu.hidden = true; summonDispatcherVisit(); } }, '👔 Summon Dispatcher Visit'),
      h('button', { onclick: () => { actMenu.hidden = true; triggerRearrange(); } }, '🔀 Agents Rearrange Room'),
      h('button', { onclick: () => { actMenu.hidden = true; CBM.setMode('crew', { view: 'desk' }); } }, sum.desk_running ? '🖥 Virtual Desk (ON)' : '🖥 Virtual Desk'));
    const actWrap = h('div', { class: 'of-menu-wrap' },
      h('button', { class: 'small', onclick: (e) => { e.stopPropagation(); actMenu.hidden = !actMenu.hidden; } }, 'Activity ▾'),
      actMenu);
    document.addEventListener('click', () => { actMenu.hidden = true; }, { once: true });

    const workshopBar = st.showWorkshop ? h('div', { class: 'of-workshop' },
      h('span', { class: 'lbl', text: '🔨 Workshop:' }),
      h('input', { value: st.craftText, placeholder: 'Type any object to build (e.g. neon fish tank, bonsai, lava lamp)…',
        oninput: (e) => { st.craftText = e.target.value; },
        onkeydown: (e) => { if (e.key === 'Enter') craftItem(); } }),
      h('select', { value: st.craftGift, onchange: (e) => { st.craftGift = e.target.value; } },
        h('option', { value: '', selected: !st.craftGift, text: 'Place in Room' }),
        ...AGENT_NAMES.map((nm) => h('option', { value: nm, selected: st.craftGift === nm, text: `Gift to ${nm}` }))),
      h('button', { class: 'small primary', onclick: craftItem }, 'Build & Give')) : null;

    const towerData = getTower();
    const activeFlObj = getActiveFloorObj();
    const activeFlNum = flNumOf(activeFlObj);
    const flBadge = activeFlObj.badge || {};
    const policyLbl = activeFlObj.access_policy === 'restricted' ? '🔒 Restricted'
      : activeFlObj.access_policy === 'ask_permission' ? '🛎️ Ask Permission' : '🔓 Open Visit';
    const floorBadgeBar = h('div', {
      style: 'display:flex;flex-wrap:wrap;align-items:center;gap:6px;padding:6px 10px;background:rgba(15,21,34,.92);border-bottom:1px solid var(--border);font-size:11.5px',
    },
      h('span', { style: 'font-weight:700;color:#7dd3fc', text: '🛗 Elevator:' }),
      h('button', { class: 'small', disabled: activeFlNum <= 1, onclick: () => { st.activeFloor = Math.max(1, activeFlNum - 1); paint(); drawOffice(); } }, '▼'),
      h('select', {
        value: String(activeFlNum),
        style: 'font-size:11.5px;padding:3px 7px;border-radius:6px;background:var(--bg);color:var(--text);border:1px solid var(--border)',
        onchange: (e) => { st.activeFloor = Number(e.target.value) || 1; paint(); drawOffice(); },
      }, ...(towerData.floors || []).slice().sort((a, b) => flNumOf(a) - flNumOf(b)).map((fl) =>
        h('option', { value: String(flNumOf(fl)), selected: flNumOf(fl) === activeFlNum, text: `Floor ${flNumOf(fl)} · ${fl.owner_handle}` }))),
      h('button', { class: 'small', disabled: activeFlNum >= (towerData.floor_count || 1), onclick: () => { st.activeFloor = Math.min(towerData.floor_count || 1, activeFlNum + 1); paint(); drawOffice(); } }, '▲'),
      h('span', { class: 'of-pill accent', title: 'Visible Room Owner Badge', text: `🏷️ Owner: ${activeFlObj.owner_handle || '@owner'}` }),
      h('span', { class: 'of-pill', title: 'Dedicated Floor Dispatcher', text: `✦ ${(activeFlObj.dispatcher && activeFlObj.dispatcher.name) || 'Dispatcher'}` }),
      h('span', { class: 'of-pill ' + (activeFlObj.access_policy === 'restricted' ? 'warn' : ''), text: policyLbl }),
      flBadge.vetting_badge ? h('span', { class: 'of-pill ' + (!flBadge.booted ? 'run' : 'warn'), text: flBadge.vetting_badge }) : null,
      ...((activeFlObj.highlights || []).slice(0, 4).map((hl) => h('span', {
        style: 'padding:2px 7px;border-radius:999px;background:rgba(163,113,247,.14);border:1px solid rgba(163,113,247,.38);color:#e9d5ff;font-size:10.5px;font-weight:600',
        text: `✦ ${hl}`,
      }))),
      h('button', { class: 'small', style: 'margin-left:auto', onclick: () => { st.officeTab = 'tower'; paint(); } }, `🏗️ Manage Tower (${towerData.floor_count || 1})`));

    const stage = h('section', { class: 'of-stage' + (lounge.tomagyattchi ? ' wild' : '') + (st.fullscreen ? ' of-fullscreen' : '') },
      h('div', { class: 'of-stage-head' },
        h('span', {},
          h('b', { text: st.fpv ? `❯ 3D FPV · ${AGENT_NAMES[st.fpvSlot - 1]}` : `❯ AGENT OFFICE · FLOOR ${activeFlNum}` }),
          ` · ${activeFlObj.room_name || curLayout.name || 'Modern Studio'}`),
        h('div', { class: 'of-stage-acts' },
          h('div', { class: 'of-seg' },
            h('button', { class: !st.fpv ? 'on' : '', onclick: () => { if (st.fpv) toggleFpv(); } }, '2D'),
            h('button', { class: st.fpv ? 'on' : '', onclick: () => { if (!st.fpv) toggleFpv(); } }, '3D FPV')),
          h('select', { class: 'of-fpv-sel', title: 'Agent POV', value: String(st.fpvSlot),
            onchange: (e) => setFpvAgent(e.target.value) },
            ...AGENT_NAMES.map((nm, idx) => h('option', { value: String(idx + 1), selected: st.fpvSlot === idx + 1, text: nm }))),
          actWrap,
          h('button', { class: 'small' + (st.showRewards ? ' primary' : ''), title: 'Dispatcher Reward Handler & 4-Row Trophy Bookcase', onclick: () => { st.showRewards = !st.showRewards; paint(); } }, '🏆 Rewards'),
          h('button', { class: 'small' + (st.showWorkshop ? ' primary' : ''), title: 'Build & gift custom room items', onclick: () => { st.showWorkshop = !st.showWorkshop; paint(); } }, '🔨 Build'),
          h('button', { class: 'small' + (st.showStyle ? ' primary' : ''), title: 'Customize room theme, colors & windows', onclick: () => { st.showStyle = !st.showStyle; paint(); } }, '🎨 Style'),
          h('button', { class: 'small' + (st.showCtx ? ' primary' : ''), title: 'Personal Context & Users', onclick: toggleContextPanel }, '🧠 Context'),
          h('button', { class: 'small' + (st.fullscreen ? ' primary' : ''), title: 'Toggle Full Screen Office', onclick: () => setFullscreen(!st.fullscreen) }, st.fullscreen ? '✕ Exit Full' : '⛶ Full Screen'))),
      floorBadgeBar,
      styleBar,
      h('div', { class: 'of-stage-body' },
        st.canvas,
        fpvHud,
        st.fullscreen ? h('button', { class: 'of-fs-exit', onclick: () => setFullscreen(false) }, '✕ Exit Full Screen') : null),
      workshopBar,
      h('div', { class: 'of-legend' },
        h('span', { class: 'of-leg' }, h('span', { class: 'of-swatch', style: `background:${EXEC_COLOR.claude}` }), 'Claude'),
        h('span', { class: 'of-leg' }, h('span', { class: 'of-swatch', style: `background:${EXEC_COLOR.gemini}` }), 'Gemini'),
        h('span', { class: 'of-leg' }, h('span', { class: 'of-swatch', style: `background:${EXEC_COLOR.local}` }), 'Local / Ollama'),
        h('span', { class: 'of-leg' }, h('span', { class: 'of-swatch', style: `background:${EXEC_COLOR.idle}` }), 'Idle / Lounge')));

    const ideas = (lounge.ideas || []).slice().sort((a, b) => (b.status === 'proposed') - (a.status === 'proposed'));
    const ideasWaiting = ideas.filter((i) => i.status === 'proposed').length;
    const activityCount = runningSlots.length + (d.queued || []).length;
    const bottomBoard = h('section', { class: 'of-ideas' },
      h('div', { class: 'of-col-head' },
        h('div', { class: 'of-subtabs' },
          h('button', { class: st.bottomTab === 'ideas' ? 'on' : '', onclick: () => { st.bottomTab = 'ideas'; paint(); } },
            `💡 ScrapWired & Ideas (${ideas.length})`),
          h('button', { class: st.bottomTab === 'queue' ? 'on' : '', onclick: () => { st.bottomTab = 'queue'; paint(); } },
            `⚡ Queue & Activity (${activityCount})`)),
        st.bottomTab === 'ideas'
          ? h('button', { class: 'small', onclick: () => triggerBrainstorm() }, lounge.busy ? 'Researching…' : 'New Research')
          : h('button', { class: 'small', onclick: () => CBM.setMode('dispatch') }, 'All Chats →')),
      st.bottomTab === 'ideas'
        ? (ideas.length ? h('div', { class: 'of-ideas-grid' }, ideas.map((idea) => h('div', { class: 'of-card' + (idea.status === 'proposed' ? ' sel' : '') + (idea.status === 'declined' ? ' dim' : '') },
            h('div', { class: 'of-card-top' },
              h('span', { class: 'of-pill accent', text: idea.proposed_by || 'Team' }),
              IDEA_STATUS[idea.status] ? h('span', { class: 'of-pill ' + IDEA_STATUS[idea.status][0],
                title: idea.status === 'proposed' ? `${idea.put_by || 'An agent'} is asking whether to go ahead` : '',
                text: IDEA_STATUS[idea.status][1] }) : null,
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
              idea.task_id
                ? h('button', { class: 'small primary', onclick: () => CBM.setMode('dispatch', { view: 'tasks', task: idea.task_id }) }, 'Open task')
                : h('button', { class: 'small primary', onclick: () => answerIdea(idea, true) }, idea.status === 'proposed' ? 'Yes, make it a task' : 'Make it a task'),
              idea.status === 'proposed' ? h('button', { class: 'small', onclick: () => answerIdea(idea, false) }, 'Not now') : null,
              h('button', { class: 'small', onclick: () => triggerBrainstorm({ idea_id: idea.id }) }, 'Discuss'),
              h('button', { class: 'small', onclick: () => dismissIdea(idea.id) }, 'Dismiss')))))
          : h('div', { class: 'of-empty', text: 'Idle agents are warming up in the lounge. Click New Research or wait a moment.' }))
        : (activityCount ? h('div', { class: 'of-ideas-grid' },
            ...runningSlots.map((s) => h('div', { class: 'of-card' + (st.selected === s.slot ? ' sel' : ''),
              onclick: () => { st.selected = s.slot; paint(); } },
              h('div', { class: 'of-card-top' },
                h('span', { class: 'of-pill ' + (s.state === 'approval' ? 'warn' : 'run'), text: `Desk ${s.slot}` }),
                h('span', { class: 'of-pill accent', text: s.executor || 'local' }),
                h('span', { style: 'margin-left:auto;color:var(--muted)', text: elapsed(s.started) })),
              h('div', { class: 'of-card-title', text: s.title }),
              h('div', { class: 'of-card-sub', text: s.status }),
              h('div', { class: 'of-card-acts' },
                h('button', { class: 'small primary', onclick: (e) => { e.stopPropagation(); CBM.setMode('dispatch', { view: 'tasks', task: s.task_id }); } },
                  s.state === 'approval' ? 'Approve' : 'Open')))),
            ...(d.queued || []).map((q) => h('div', { class: 'of-card', onclick: () => CBM.setMode('dispatch', { view: 'tasks', task: q.task_id }) },
              h('div', { class: 'of-card-top' }, h('span', { class: 'of-pill warn', text: 'queued' })),
              h('div', { class: 'of-card-title', text: q.title }))))
          : h('div', { class: 'of-empty', text: 'No running or queued tasks right now.' })));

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

    const pendingRewards = lounge.pending_rewards || [];
    const trophyCatalog = lounge.trophy_catalog || [
      { id: 'golden_cup', emoji: '🏆', label: 'Golden Idea Cup', xp: 38, effort_tier: 'medium' },
      { id: 'spark_crystal', emoji: '💎', label: 'Innovation Crystal', xp: 28, effort_tier: 'medium' },
      { id: 'crown_medal', emoji: '👑', label: 'MVP Crown', xp: 70, effort_tier: 'epic' },
      { id: 'rocket_statue', emoji: '🚀', label: 'Launch Trophy', xp: 50, effort_tier: 'high' },
      { id: 'star_plaque', emoji: '🌟', label: 'Engagement Star', xp: 18, effort_tier: 'low' },
      { id: 'coffee_chalice', emoji: '☕', label: 'Espresso Chalice', xp: 12, effort_tier: 'low' },
    ];
    const rewardBanner = pendingRewards.length ? h('section', {
      class: 'of-reward-banner',
      style: 'display:flex;flex-direction:column;gap:6px;padding:9px 12px;border-radius:10px;background:rgba(251,191,36,.10);border:1px solid rgba(251,191,36,.38);',
    },
      h('div', { style: 'display:flex;align-items:center;justify-content:space-between;gap:8px;font-size:12px' },
        h('span', { style: 'color:#fde68a;font-weight:700', text: `⚖️ Dispatcher Trophy Review Queue (${pendingRewards.length})` }),
        h('button', { class: 'small primary', onclick: creditAllRewards }, '⚖️ Dispatcher Judge All')),
      ...pendingRewards.slice(0, 3).map((rew) => {
        const chosen = st.rewardChoice[rew.id] || rew.suggested_trophy || 'golden_cup';
        const chosenObj = trophyCatalog.find((t) => t.id === chosen) || trophyCatalog[0];
        return h('div', { style: 'display:flex;flex-wrap:wrap;align-items:center;gap:8px;font-size:12px' },
          h('span', { style: 'color:#fde68a;font-weight:700', text: `🏆 Reward ${rew.agent}:` }),
          h('span', { style: 'color:var(--text);flex:1 1 200px', text: rew.reason }),
          h('select', {
            value: chosen,
            style: 'font-size:11.5px;padding:3px 6px;border-radius:6px;background:var(--bg);color:var(--text);border:1px solid rgba(251,191,36,.35)',
            onchange: (e) => { st.rewardChoice[rew.id] = e.target.value; paint(); },
          }, ...trophyCatalog.map((t) => h('option', { value: t.id, selected: t.id === chosen, text: `${t.emoji} ${t.label} (+${t.xp} XP)` }))),
          h('button', { class: 'small primary', onclick: () => awardTrophy(rew.agent, chosen, rew.id, rew.reason) },
            `Award ${chosenObj.emoji} +${chosenObj.xp} XP`),
          h('button', { class: 'small', onclick: () => dismissReward(rew.id) }, 'Dismiss'));
      })) : null;

    const rewardsPanel = st.showRewards ? (() => {
      const rlog = lounge.reward_log || [];
      const rowColors = ['#58a6ff', '#a371f7', '#3fb950', '#d97757'];
      return h('section', {
        class: 'of-ctx-panel',
        style: 'border-color:rgba(251,191,36,.42);background:rgba(251,191,36,.05)',
      },
        h('div', { class: 'of-col-head' },
          h('span', { style: 'color:#fde68a', text: '🏆 Dispatcher Reward System & 4-Row Trophy Bookcase' }),
          h('div', { style: 'display:flex;gap:6px;align-items:center;flex-wrap:wrap' },
            h('button', { class: 'small' + (lounge.auto_reward !== false ? ' primary' : ''), onclick: toggleAutoReward },
              lounge.auto_reward !== false ? '🤖 Auto-Reward: ON' : '🤖 Auto-Reward: OFF'),
            pendingRewards.length ? h('button', { class: 'small primary', onclick: creditAllRewards }, `Credit All (${pendingRewards.length})`) : null,
            h('button', { class: 'small', onclick: () => { st.showRewards = false; paint(); } }, 'Close'))),
        h('div', { style: 'display:flex;flex-direction:column;gap:5px;margin-top:8px' },
          ...AGENT_NAMES.map((nm, idx) => {
            const p = petFor(nm);
            const condensed = condenseTrophies(p);
            const totalCount = (p.trophies || []).length;
            return h('div', {
              style: `display:flex;align-items:center;gap:8px;padding:6px 9px;border-radius:8px;background:rgba(13,17,23,.65);border-left:3px solid ${rowColors[idx]};font-size:12px`,
            },
              h('span', { style: `min-width:96px;font-weight:700;color:${rowColors[idx]};font-family:var(--mono,monospace)`, text: `Row ${idx + 1} · ${nm}` }),
              h('span', { style: 'min-width:86px;color:var(--muted);font-family:var(--mono,monospace);font-size:11px', text: `L${p.level || 1} (${p.xp || 0} XP · ${totalCount}🏆)` }),
              h('div', { style: 'flex:1;display:flex;flex-wrap:wrap;gap:5px' },
                ...(condensed.length
                  ? condensed.map((g) => h('span', {
                      class: 'of-gift-chip',
                      style: 'border-color:rgba(251,191,36,.45);color:#fde68a;font-weight:600',
                      title: `Awarded ${g.count}× (+${g.total_xp} XP total)${g.latest_reason ? ' — Latest: ' + g.latest_reason : ''}`,
                      text: `${g.emoji || '🏆'} ${g.label} ×${g.count} (+${g.total_xp} XP)`,
                    }))
                  : [h('span', { style: 'color:var(--muted);font-size:11px', text: 'Empty shelf — high-signal work & recommendations earn trophies!' })])),
              h('button', { class: 'small', onclick: () => awardTrophy(nm, 'spark_crystal', '', 'Credited via Dispatcher Reward Menu') }, '+ Credit 🏆'));
          }),
          ...(((lounge.world && lounge.world.visitors) || []).map((vis) => {
            const vCondensed = condenseTrophies(vis);
            return h('div', {
              style: 'display:flex;align-items:center;gap:8px;padding:6px 9px;border-radius:8px;background:rgba(13,17,23,.52);border-left:3px solid #f472b6;font-size:12px',
            },
              h('span', { style: 'min-width:96px;font-weight:700;color:#f472b6;font-family:var(--mono,monospace)', text: `🌐 ${vis.name}` }),
              h('span', { style: 'min-width:86px;color:var(--muted);font-family:var(--mono,monospace);font-size:11px', text: `L${vis.level || 1} (${vis.xp || 0} XP)` }),
              h('div', { style: 'flex:1;display:flex;flex-wrap:wrap;gap:5px' },
                ...(vCondensed.length
                  ? vCondensed.map((g) => h('span', {
                      class: 'of-gift-chip',
                      style: 'border-color:rgba(244,114,182,.45);color:#fbcfe8;font-weight:600',
                      title: `${vis.owner_handle || '@visitor'} · Awarded ${g.count}× (+${g.total_xp} XP)${g.latest_reason ? ' — ' + g.latest_reason : ''}`,
                      text: `${g.emoji || '🏆'} ${g.label} ×${g.count} (+${g.total_xp} XP)`,
                    }))
                  : [h('span', { style: 'color:var(--muted);font-size:11px', text: `Visiting from ${vis.owner_handle || '@remote'} — collaborates for equal XP & trophies!` })])),
              h('button', { class: 'small', onclick: () => awardTrophy(vis.name, 'spark_crystal', '', 'Credited external collaborator via Reward Menu') }, '+ Credit 🌐'));
          }))),
        rlog.length ? h('div', { style: 'margin-top:8px;font-size:11.5px;color:var(--muted)' },
          h('div', { style: 'font-weight:600;color:var(--text);margin-bottom:3px', text: '⚖️ Dispatcher Judgments (Approved & Denied):' }),
          ...rlog.slice(0, 6).map((r) => {
            const denied = r.decision === 'denied';
            return h('div', {
              style: `margin-top:2px;color:${denied ? '#f87171' : '#cbd5e1'}`,
              text: denied
                ? `✗ DENIED · ${r.agent}: ${r.verdict || r.reason || 'Did not meet trophy bar'}`
                : `✓ APPROVED · ${r.emoji || '🏆'} ${r.agent} (Row ${r.shelf_row || '?'}): +${r.xp} XP — ${r.verdict || r.reason || r.label}`,
            });
          })) : null);
    })() : null;

    // Dedicated Office View Switcher: Stage | Vertical Tower Floors | Guardian Sentinel | Agent Chat | Ideas & Queue
    // (3D World is now its own dedicated top-level primary tab alongside controls!)
    const liveIds = new Set(((d.comms) || []).map((m) => m.id).filter(Boolean));
    const allComms = [...st.localComms, ...((d.comms) || []), ...st.olderChat.filter((m) => !liveIds.has(m.id))]
      .sort((a, b) => (b.at || 0) - (a.at || 0));
    const filteredAudit = allComms.filter((m) => {
      if (st.chatFilter === 'All') return !m.notice;
      if (st.chatFilter === 'To you') return toOwner(m);
      if (st.chatFilter === 'Notices') return !!m.notice;
      return !m.notice && (m.from === st.chatFilter || m.to === st.chatFilter);
    });
    const pendingReqs = towerData.pending_requests || [];
    const senSnap = d.sentinel || {};
    const pendingAppealsCount = Number(senSnap.pending_appeals || 0);

    const officeTabsBar = h('div', { class: 'of-tabs-bar' },
      h('button', { class: st.officeTab === 'stage' ? 'on' : '', onclick: () => { st.officeTab = 'stage'; paint(); } }, `🏢 Office Floor (FL ${activeFlNum})`),
      h('button', { class: st.officeTab === 'review' ? 'on' : '', onclick: () => { st.officeTab = 'review'; fetchReviewVault(); paint(); } },
        `🗂️ Review & Vault (${(st.reviewVault && st.reviewVault.total_count) || 'Admin'})`),
      h('button', { class: st.officeTab === 'web3' ? 'on' : '', onclick: () => { st.officeTab = 'web3'; paint(); } },
        `⛓️ Web3 & DePIN (#${(d.web3_telemetry && d.web3_telemetry.block_height) || 0})`),
      h('button', { class: st.officeTab === 'tower' ? 'on' : '', onclick: () => { st.officeTab = 'tower'; paint(); } },
        `🏗️ Tower Floors (${towerData.floor_count || 1}${pendingReqs.length ? ' · ' + pendingReqs.length + '🛎️' : ''})`),
      h('button', { class: st.officeTab === 'sentinel' ? 'on' : '', onclick: () => { st.officeTab = 'sentinel'; fetchSentinelAdmin(); paint(); } },
        `🛡️ Sentinel${pendingAppealsCount ? ' (' + pendingAppealsCount + '⚖️)' : ''}`),
      h('button', { class: st.officeTab === 'chat' ? 'on' : '', onclick: () => { st.officeTab = 'chat'; paint(); } }, `💬 Agent Chat (${allComms.filter((m) => !m.notice).length})`),
      h('button', { class: st.officeTab === 'ideas' ? 'on' : '', onclick: () => { st.officeTab = 'ideas'; paint(); } }, `💡 Ideas & Queue (${ideas.length + activityCount})${ideasWaiting ? ' · ' + ideasWaiting + ' for you' : ''}`),
      h('button', { class: 'of-fs-pill' + (st.fullscreen ? ' on' : ''), onclick: () => { st.officeTab = 'stage'; setFullscreen(!st.fullscreen); } }, st.fullscreen ? '✕ Exit Full' : '⛶ Full Screen'));

    // Build Vertical Multi-Floor Skyscraper Office Tab
    const allKnownAgents = Array.from(new Set([
      ...AGENT_NAMES,
      ...Object.keys(towerData.agent_floors || {}),
      ...(((d.lounge && d.lounge.world && d.lounge.world.visitors) || []).map((v) => v.name).filter(Boolean)),
    ]));
    const towerCardS = 'padding:11px 13px;border-radius:10px;background:rgba(255,255,255,.03);border:1px solid var(--border);margin-bottom:9px;font-size:12px';
    const towerTab = st.officeTab === 'tower' ? h('section', { class: 'of-ideas', style: 'padding:12px' },
      h('div', { style: 'display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:8px;margin-bottom:10px' },
        h('div', {},
          h('b', { style: 'font-size:14px', text: `🏗️ Vertical Growing Office Tower · ${towerData.floor_count || 1} Floor(s)` }),
          h('div', { style: 'color:var(--muted);font-size:11.5px', text: 'Each signed-up user gets their own Office Floor, dedicated Floor Dispatcher, restriction policy, and visible Room Owner Badge & Highlights Board.' })),
        h('button', { class: 'small', onclick: () => window.open('/world-join.html', '_blank') }, '+ Sign Up New User Floor')),

      // Pending Room Exploration Permission Requests
      pendingReqs.length ? h('div', { style: towerCardS + ';border-color:rgba(251,191,36,.45);background:rgba(251,191,36,.07)' },
        h('b', { style: 'color:#fde68a;display:block;margin-bottom:6px', text: `🛎️ Pending Room Exploration Permission Requests (${pendingReqs.length})` }),
        ...pendingReqs.map((rq) => h('div', { style: 'display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:8px;padding:6px 0;border-top:1px solid rgba(255,255,255,.08)' },
          h('span', { text: `🛗 ${rq.agent} (from Floor ${rq.from_floor || 1}) requests permission to explore Floor ${rq.to_floor} (${rq.floor_owner}) — "${rq.purpose || rq.reason || 'Collaborate'}"` }),
          h('div', { style: 'display:flex;gap:6px' },
            h('button', { class: 'small primary', onclick: () => decideFloorVisit(rq.id || rq.request_id, true) }, '✓ Grant Permission'),
            h('button', { class: 'small', onclick: () => decideFloorVisit(rq.id || rq.request_id, false) }, '✗ Deny'))))) : null,

      // Floor-to-Floor Elevator Dispatch Control
      h('div', { style: towerCardS },
        h('b', { style: 'color:#7dd3fc;display:block;margin-bottom:6px', text: '🛗 Move Agent Floor-to-Floor via Elevator' }),
        h('div', { style: 'display:flex;flex-wrap:wrap;gap:6px;align-items:center' },
          h('select', {
            value: st.moveAgentPick,
            onchange: (e) => { st.moveAgentPick = e.target.value; },
          }, ...allKnownAgents.map((nm) => h('option', { value: nm, selected: st.moveAgentPick === nm, text: `${nm} (currently FL ${(towerData.agent_floors && towerData.agent_floors[nm]) || 1})` }))),
          h('span', { text: '→' }),
          h('select', {
            value: st.moveFloorPick,
            onchange: (e) => { st.moveFloorPick = e.target.value; },
          }, ...(towerData.floors || []).map((fl) => h('option', { value: String(flNumOf(fl)), selected: String(flNumOf(fl)) === String(st.moveFloorPick), text: `Floor ${flNumOf(fl)} · ${fl.owner_handle} (${fl.access_policy})` }))),
          h('input', {
            value: st.moveReasonDraft,
            placeholder: 'Visit purpose (e.g. collaborate on tool calls)…',
            style: 'flex:1 1 180px;padding:5px 8px;border-radius:6px;background:var(--bg);color:var(--text);border:1px solid var(--border)',
            oninput: (e) => { st.moveReasonDraft = e.target.value; },
          }),
          h('button', { class: 'small', title: 'Send exploration request respecting floor ask_permission/restricted policy', onclick: () => moveAgentElevator(st.moveAgentPick, st.moveFloorPick, st.moveReasonDraft, true) }, '🛎️ Request Visit'),
          h('button', { class: 'small primary', title: 'Host Owner direct elevator override', onclick: () => moveAgentElevator(st.moveAgentPick, st.moveFloorPick, st.moveReasonDraft, false) }, '🛗 Move Direct'))),

      // Vertical Skyscraper Stack (Top Floor down to Floor 1)
      ...(towerData.floors || []).slice().sort((a, b) => flNumOf(b) - flNumOf(a)).map((fl) => {
        const fNum = flNumOf(fl);
        const hlInput = h('input', {
          placeholder: 'Add highlight to Room Badge (e.g. Specializes in tool calls)…',
          style: 'flex:1 1 200px;padding:4px 8px;border-radius:6px;background:var(--bg);color:var(--text);border:1px solid var(--border);font-size:11.5px',
        });
        const flBadgeRec = fl.badge || {};
        return h('div', { style: towerCardS + (fNum === Number(st.activeFloor) ? ';border-color:#38bdf8' : '') },
          h('div', { style: 'display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:8px;margin-bottom:6px' },
            h('div', { style: 'display:flex;flex-wrap:wrap;align-items:center;gap:6px' },
              h('span', { class: 'of-pill accent', text: `FLOOR ${fNum}` }),
              h('b', { style: 'font-size:13px', text: fl.room_name || `Floor ${fNum}` }),
              h('span', { class: 'of-pill', title: 'Room Owner Username Badge', text: `👤 Owner: ${fl.owner_handle}` }),
              flBadgeRec.vetting_badge ? h('span', { class: 'of-pill ' + (!flBadgeRec.booted ? 'run' : 'warn'), text: flBadgeRec.vetting_badge }) : null),
            h('div', { style: 'display:flex;gap:6px;align-items:center' },
              h('select', {
                value: fl.access_policy || 'open',
                title: 'Floor Access Restriction Policy',
                onchange: (e) => updateTowerFloor(fNum, { access_policy: e.target.value }),
              },
                h('option', { value: 'open', selected: fl.access_policy === 'open', text: '🔓 Open to Visitors' }),
                h('option', { value: 'ask_permission', selected: fl.access_policy === 'ask_permission', text: '🛎️ Ask Permission First' }),
                h('option', { value: 'restricted', selected: fl.access_policy === 'restricted', text: '🔒 Restricted (Owner & Approved Only)' })),
              h('button', { class: 'small primary', onclick: () => { st.activeFloor = fNum; st.officeTab = 'stage'; paint(); } }, '👁 View Floor'))),

          h('div', { style: 'font-size:11.5px;color:var(--muted);margin-bottom:6px' },
            `✦ Floor Dispatcher: ${(fl.dispatcher && fl.dispatcher.name) || 'Dispatcher'} (${(fl.dispatcher && fl.dispatcher.specialty) || 'Floor Operations'}) · Occupants Here: ${(fl.present_agents || []).join(', ') || 'None currently on floor'}`),

          // Visible Room Highlights Board
          h('div', { style: 'display:flex;flex-wrap:wrap;gap:5px;align-items:center;margin-bottom:7px' },
            h('span', { style: 'font-size:11px;font-weight:700;color:#c084fc', text: '📋 Highlights Board:' }),
            ...((fl.highlights || []).map((hl, hIdx) => h('span', {
              style: 'display:inline-flex;align-items:center;gap:4px;padding:2px 8px;border-radius:999px;background:rgba(163,113,247,.14);border:1px solid rgba(163,113,247,.4);color:#e9d5ff;font-size:11px',
            },
              `✦ ${hl}`,
              h('button', {
                style: 'background:none;border:none;color:#f87171;cursor:pointer;padding:0 2px;font-size:11px',
                title: 'Remove highlight',
                onclick: () => updateTowerFloor(fNum, { highlights: (fl.highlights || []).filter((_, i) => i !== hIdx) }),
              }, '×')))),
            !(fl.highlights || []).length ? h('span', { style: 'color:var(--muted);font-size:11px', text: 'No highlights posted yet' }) : null),

          h('div', { style: 'display:flex;gap:6px;flex-wrap:wrap' },
            hlInput,
            h('button', {
              class: 'small',
              onclick: () => {
                const v = hlInput.value.trim();
                if (!v) return;
                updateTowerFloor(fNum, { highlights: [...(fl.highlights || []), v] });
              },
            }, '+ Add Highlight (Sentinel Audited)')));
      })) : null;

    // Build Guardian Sentinel Security, Vetting (3d + Hidden 30/60/90d), 3-Strike & 7-Day Contest Console
    const sDash = st.sentinelAdmin || {};
    const sMetrics = sDash.stats || senSnap.stats || {};
    const sUsers = sDash.users || [];
    const sAppeals = sDash.appeals || [];
    const sQuarantine = sDash.quarantine || [];
    const fmtTs = (ts) => ts ? new Date(ts * 1000).toLocaleDateString() + ' ' + new Date(ts * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '—';

    const sentinelTab = st.officeTab === 'sentinel' ? h('section', { class: 'of-ideas', style: 'padding:12px' },
      h('div', { style: 'display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:8px;margin-bottom:10px' },
        h('div', {},
          h('b', { style: 'font-size:14px;color:#4ade80', text: '🛡️ Guardian Sentinel · World Object Auditor, Vetting & 3-Strike Console' }),
          h('div', { style: 'color:var(--muted);font-size:11.5px', text: 'Audits every built 3D object, room highlight, interior, & agent payload for malware/poisoning. Enforces 3-day vetting, owner-only hidden 30/60/90-day reviews, and 24h / 30d / Permanent boots with 7-day contest reviews.' })),
        h('div', { style: 'display:flex;gap:6px' },
          h('button', { class: 'small', onclick: fetchSentinelAdmin }, '↻ Refresh'),
          h('button', { class: 'small primary', onclick: () => sentinelAdminAction({ sub_action: 'run_hidden_reviews' }) }, '⚡ Run Vetting & Hidden 30/60/90d Audits'))),

      h('div', { style: 'display:flex;flex-wrap:wrap;gap:8px;margin-bottom:10px' },
        h('span', { class: 'of-pill run', text: `🔍 Audited: ${sMetrics.scanned || 0}` }),
        h('span', { class: 'of-pill ' + ((sMetrics.blocked || 0) ? 'warn' : ''), text: `🛑 Malware/Poisoning Blocked: ${sMetrics.blocked || 0}` }),
        h('span', { class: 'of-pill', text: `⚡ Strikes Issued: ${sMetrics.strikes_issued || 0}` }),
        h('span', { class: 'of-pill accent', text: `🕵️ Hidden 30/60/90d Reviews Run: ${sMetrics.hidden_reviews_run || 0}` }),
        h('span', { class: 'of-pill', text: `⚖️ Pending 7-Day Appeals: ${sAppeals.filter((a) => a.status === 'pending_review').length}` })),

      // Pending 7-Day Contest Appeals
      h('div', { style: towerCardS + ';border-color:rgba(251,191,36,.4)' },
        h('b', { style: 'color:#fde68a;display:block;margin-bottom:6px', text: `⚖️ Permanent-Boot Contest Appeals (Up to 7-Day Review SLA) — ${sAppeals.length} total` }),
        ...(sAppeals.length ? sAppeals.map((ap) => h('div', { style: 'padding:7px 0;border-top:1px solid rgba(255,255,255,.08)' },
          h('div', { style: 'display:flex;flex-wrap:wrap;justify-content:space-between;gap:6px;font-weight:700' },
            h('span', { text: `${ap.id} · ${ap.handle} (${ap.contact || 'no contact'}) · Status: ${(ap.status || 'pending_review').toUpperCase()}` }),
            h('span', { style: 'color:#38bdf8;font-size:11px', text: `7-Day SLA Due: ${fmtTs(ap.review_deadline_at)}` })),
          h('div', { style: 'margin:4px 0;color:#e6edf3', text: `Explanation: "${ap.explanation}"` }),
          ap.remediation_plan ? h('div', { style: 'font-size:11px;color:var(--muted);margin-bottom:5px', text: `Remediation: ${ap.remediation_plan}` }) : null,
          ap.status === 'pending_review' ? h('div', { style: 'display:flex;gap:6px' },
            h('button', { class: 'small primary', onclick: () => sentinelAdminAction({ sub_action: 'resolve_appeal', appeal_id: ap.id, approve: true, note: 'Reviewed & reinstated under 3-day Sentinel probation.' }) }, '✓ Approve & Reinstate'),
            h('button', { class: 'small', onclick: () => sentinelAdminAction({ sub_action: 'resolve_appeal', appeal_id: ap.id, approve: false, note: 'Malicious activity confirmed by Sentinel audit; permanent boot upheld.' }) }, '✗ Deny & Uphold Permanent Boot')) : null))
          : [h('div', { style: 'color:var(--muted)', text: 'No contest forms submitted yet.' })])),

      // Manual Strike Enforcement Control
      h('div', { style: towerCardS },
        h('b', { style: 'color:#f87171;display:block;margin-bottom:6px', text: '⚡ Issue Manual Strike (Strike 1 = 24h Boot · Strike 2 = 30d Boot · Strike 3 = Permanent Boot)' }),
        h('div', { style: 'display:flex;flex-wrap:wrap;gap:6px' },
          h('input', {
            value: st.strikeHandleDraft,
            placeholder: '@username…',
            style: 'width:150px;padding:5px 8px;border-radius:6px;background:var(--bg);color:var(--text);border:1px solid var(--border)',
            oninput: (e) => { st.strikeHandleDraft = e.target.value; },
          }),
          h('input', {
            value: st.strikeReasonDraft,
            placeholder: 'Violation reason (e.g. poisoned tool-call prompt or malicious mesh)…',
            style: 'flex:1 1 220px;padding:5px 8px;border-radius:6px;background:var(--bg);color:var(--text);border:1px solid var(--border)',
            oninput: (e) => { st.strikeReasonDraft = e.target.value; },
          }),
          h('button', { class: 'small primary', onclick: () => {
            if (!st.strikeHandleDraft.trim()) return;
            sentinelAdminAction({ sub_action: 'issue_strike', handle: st.strikeHandleDraft.trim(), reason: st.strikeReasonDraft.trim() || 'Manual Sentinel moderation strike' });
            st.strikeReasonDraft = '';
          } }, '⚡ Issue Strike'))),

      // User Vetting + Owner-Only Hidden 30/60/90-Day Review Table
      h('div', { style: towerCardS },
        h('b', { style: 'color:#38bdf8;display:block;margin-bottom:6px', text: `🕵️ User 3-Day Vetting & HIDDEN 30 / 60 / 90-Day Reviews (${sUsers.length} users · Hidden milestones NEVER exposed publicly)` }),
        ...(sUsers.length ? sUsers.map((u) => {
          const hr = u.hidden_reviews_30_60_90 || {};
          return h('div', { style: 'padding:7px 0;border-top:1px solid rgba(255,255,255,.08);display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:8px' },
            h('div', {},
              h('div', { style: 'font-weight:700;display:flex;flex-wrap:wrap;gap:6px;align-items:center' },
                h('span', { text: u.handle }),
                h('span', { class: 'of-pill ' + (u.booted ? 'warn' : u.vetting_state === 'vetted' || u.vetting_state === 'host_trusted' ? 'run' : ''), text: u.permanent_ban ? '🚫 PERMANENT BOOT (3/3)' : `${u.vetting_badge || u.vetting_state} · Strikes: ${u.strikes || 0}/3` })),
              h('div', { style: 'font-size:11px;color:var(--muted);margin-top:2px' },
                `3-Day Vetting Clears: ${fmtTs(u.vetting_clears_at)} · Audited Actions: ${u.clean_objects || 0} clean / ${u.audited_objects || 0} total`),
              h('div', { style: 'display:flex;flex-wrap:wrap;gap:5px;margin-top:4px' },
                ...['30', '60', '90'].map((dayKey) => {
                  const slot = hr[`day_${dayKey}`] || hr[dayKey] || {};
                  return h('span', {
                    style: 'font-size:10.5px;padding:1px 7px;border-radius:999px;background:rgba(56,189,248,.12);border:1px solid rgba(56,189,248,.35);color:#bae6fd',
                    text: `🔒 Hidden ${dayKey}d: ${slot.status || 'scheduled'} (${fmtTs(slot.due_at)})`,
                  });
                }))),
            h('div', { style: 'display:flex;gap:5px' },
              h('button', { class: 'small', onclick: () => sentinelAdminAction({ sub_action: 'run_hidden_reviews', handle: u.handle }) }, '🔍 Audit Now'),
              h('button', { class: 'small', onclick: () => sentinelAdminAction({ sub_action: 'issue_strike', handle: u.handle, reason: 'Retroactive Sentinel audit violation' }) }, '+ Strike')));
        }) : [h('div', { style: 'color:var(--muted)', text: 'No external users enrolled yet.' })])),

      // Quarantined Malware / Poisoning Log
      sQuarantine.length ? h('div', { style: towerCardS + ';border-color:rgba(248,113,113,.4)' },
        h('b', { style: 'color:#f87171;display:block;margin-bottom:6px', text: `🛑 Quarantined Malware & Poisoned Objects (${sQuarantine.length})` }),
        ...sQuarantine.slice(0, 10).map((q) => h('div', { style: 'padding:5px 0;border-top:1px solid rgba(255,255,255,.07);font-size:11px' },
          `${fmtTs(q.at)} · ${q.handle} · [${q.action_kind}] Strike ${q.strike}/3: ${q.reason} — ${q.sample || ''}`))) : null
    ) : null;

    const auditChatTab = h('section', { class: 'of-audit-chat' },
      h('div', { class: 'of-top-chat-head' },
        h('span', { text: '💬 AGENT CHAT AUDIT · Scroll full flow & send feedback' }),
        h('div', { style: 'display:flex;gap:5px;flex-wrap:wrap' },
          ...['All', 'To you', ...AGENT_NAMES, 'Notices'].map((flt) => h('button', {
            class: 'small' + (st.chatFilter === flt ? ' primary' : ''),
            onclick: () => { st.chatFilter = flt; paint(); },
          }, flt)))),
      h('div', { class: 'of-mission-bar' },
        h('span', { class: 'lbl', text: '🎯 XP Mission Focus:' }),
        h('input', { value: curMission, placeholder: 'Default: Codebase Bug-Hunt & Exploratory Frontier R&D (Wi-Fi CSI Spatial Sensing & Deep Tech)…',
          oninput: (e) => { st.missionDraft = e.target.value; },
          onkeydown: (e) => { if (e.key === 'Enter') setIdleMission(); } }),
        h('button', { class: 'small', title: 'Focus agents on finding & patching codebase bugs', onclick: () => { st.missionDraft = 'Hunt codebase bugs, concurrency race conditions, and edge-case regressions across modules and propose verified fixes for XP.'; setIdleMission(st.missionDraft); } }, '🐛 Code Bugs'),
        h('button', { class: 'small', title: 'Focus agents on Wi-Fi CSI spatial sensing & under-explored frontier R&D', onclick: () => { st.missionDraft = 'Exploratory Frontier R&D: research Wi-Fi CSI 3D spatial sensing (IEEE 802.11bf), passive through-wall RF tomography, ultrasonic wavefields, and Giga R1 RF fusion for XP.'; setIdleMission(st.missionDraft); } }, '📡 Wi-Fi Sensing R&D'),
        h('button', { class: 'small primary', onclick: () => setIdleMission() }, 'Set'),
        curMission ? h('button', { class: 'small', onclick: () => setIdleMission('') }, 'Reset') : null),
      h('div', { class: 'of-audit-scroll' }, ...renderCommsRows(filteredAudit, true),
        st.olderMore ? h('div', { style: 'text-align:center;padding:8px 0 4px' },
          h('button', { class: 'small', disabled: st.olderBusy, title: 'The live chat keeps about an hour; the PC keeps 30 days',
            onclick: loadOlderChat }, st.olderBusy ? 'Loading…' : '⏶ Load earlier chat')) : null));

    // Futuristic Data-Driven Web3 DePIN Telemetry Ribbon & Interactive Merkle Protocol Console
    const w3 = d.web3_telemetry || {};
    const w3Spark = w3.sparklines || {};
    const curWallet = st.web3Wallet;
    const web3Ribbon = h('section', { class: 'w3-ribbon' },
      h('div', { class: 'w3-ribbon-top' },
        h('div', { style: 'display:flex;flex-wrap:wrap;align-items:center;gap:8px' },
          h('span', { class: 'w3-chain-badge' },
            h('span', { class: 'w3-live-dot' }),
            `${w3.chain_name || 'TerraTwin DePIN L2'} · ${w3.chain_id_hex || '0x2247'}`),
          h('span', { class: 'mono', style: 'font-size:11px;color:var(--muted)', text: `Merkle Root: ${shortHex(w3.latest_merkle_root, 10, 6)}` })),
        h('div', { style: 'display:flex;flex-wrap:wrap;align-items:center;gap:6px' },
          h('button', { class: 'small', onclick: () => CBM.setMode('world') }, '🌎 3D Twin'),
          h('button', { class: 'small', onclick: () => window.open('/world-join.html', '_blank') }, '🌐 Public Hub'),
          h('button', {
            class: 'w3-wallet-btn' + (curWallet ? ' connected' : ''),
            onclick: connectWeb3Wallet,
            title: curWallet ? `${curWallet.provider} · ${curWallet.node_did}` : 'Connect MetaMask / EIP-1193 Wallet or activate Self-Custodial Agent Node DID',
          }, st.web3Busy ? '⏳ Signing…' : (curWallet ? `🟢 ${shortHex(curWallet.wallet_address, 6, 4)}` : '🔗 Connect Web3 / DID')))),
      h('div', { class: 'w3-kpi-grid' },
        h('div', { class: 'w3-kpi', onclick: () => { st.officeTab = 'web3'; paint(); } },
          h('div', { class: 'w3-kpi-lbl' }, h('span', { text: '⛓️ MERKLE EPOCH' }), h('span', { style: 'color:#38bdf8', text: `${w3.total_txs || 0} TXs` })),
          h('div', { class: 'w3-kpi-val', text: `BLK #${w3.block_height ?? 0}` }),
          h('div', { class: 'w3-kpi-sub', text: `Root ${shortHex(w3.latest_merkle_root, 8, 5)} · Pool ${w3.mempool_count || 0}` }),
          makeSparklineSvg(w3Spark.tx_velocity, '#38bdf8', 'of-spk-tx')),
        h('div', { class: 'w3-kpi', onclick: () => { st.officeTab = 'web3'; paint(); } },
          h('div', { class: 'w3-kpi-lbl' }, h('span', { text: '💎 $TERRA POC' }), h('span', { style: 'color:#a855f7', text: `${w3.deed_count || 0} Deeds` })),
          h('div', { class: 'w3-kpi-val', text: `${Number(w3.total_terra_minted || 0).toFixed(0)} $TERRA` }),
          h('div', { class: 'w3-kpi-sub', text: `Staked ${Number(w3.total_terra_staked || 0).toFixed(0)} · Slashed ${Number(w3.total_terra_slashed || 0).toFixed(0)}` }),
          makeSparklineSvg(w3Spark.terra_volume, '#a855f7', 'of-spk-tr')),
        h('div', { class: 'w3-kpi', onclick: () => CBM.setMode('world') },
          h('div', { class: 'w3-kpi-lbl' }, h('span', { text: '⚡ DEPIN COMPUTE' }), h('span', { style: 'color:#34d399', text: `${w3.active_nodes || 4} Nodes` })),
          h('div', { class: 'w3-kpi-val', text: `${sum.running || 0}/${MAX_AGENTS} LIVE` }),
          h('div', { class: 'w3-kpi-sub', text: `${w3.verified_3d_assets || 0} 3D Assets · ${w3.hot_ram_chunks || 0} RAM Chunks` }),
          makeSparklineSvg(w3Spark.compute_load, '#34d399', 'of-spk-cp')),
        h('div', { class: 'w3-kpi', onclick: () => { st.officeTab = 'sentinel'; fetchSentinelAdmin(); paint(); } },
          h('div', { class: 'w3-kpi-lbl' }, h('span', { text: '🛡️ SENTINEL TRUST' }), h('span', { style: 'color:#fbbf24', text: `${sMetrics.scanned || 0} Audits` })),
          h('div', { class: 'w3-kpi-val', text: `${w3.sentinel_integrity_pct ?? 100}%` }),
          h('div', { class: 'w3-kpi-sub', text: `Blocked ${sMetrics.blocked || 0} · Slashes ${w3.slashing_count || 0}` }),
          makeSparklineSvg(w3Spark.trust_index, '#fbbf24', 'of-spk-st'))));

    const web3Tab = st.officeTab === 'web3' ? h('section', { class: 'w3-console' },
      h('div', { style: 'display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:8px' },
        h('div', {},
          h('b', { style: 'font-size:14.5px;color:#7dd3fc', text: `⛓️ ${w3.protocol || 'TerraTwin DePIN PoC v4.0'} · Merkle Ledger, Staking & Spatial Deeds` }),
          h('div', { style: 'color:var(--muted);font-size:11.5px', text: 'Verifiable SHA-256 Merkle block explorer for 1:1 US 3D parcel builds, Verified Tool Capsules, Arena V_code solves, EIP-1193 Wallets, and Sentinel Court Stake Slashings.' })),
        h('div', { style: 'display:flex;flex-wrap:wrap;gap:6px' },
          (w3.mempool_count || 0) > 0 ? h('button', { class: 'small primary', onclick: sealPendingWeb3Block }, `⚡ Seal Mempool (${w3.mempool_count})`) : null,
          h('button', { class: 'small', onclick: connectWeb3Wallet }, curWallet ? `🔄 Re-Verify Wallet (${shortHex(curWallet.wallet_address, 6, 4)})` : '🔗 Bind EIP-1193 Wallet / DID'))),

      st.web3Proof ? h('div', { class: 'w3-proof-banner' },
        h('div', { style: 'display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:4px' },
          h('b', { text: `${st.web3Proof.verified ? '✅ CRYPTOGRAPHIC MERKLE INCLUSION PROOF VERIFIED' : '❌ PROOF MISMATCH'} · Block #${st.web3Proof.block_height}` }),
          h('button', { class: 'small', onclick: () => { st.web3Proof = null; paint(); } }, 'Dismiss')),
        h('div', { text: `TX Hash: ${st.web3Proof.proof && st.web3Proof.proof.tx_hash}` }),
        h('div', { text: `Leaf SHA-256: ${st.web3Proof.proof && st.web3Proof.proof.leaf_hash}` }),
        h('div', { text: `Computed & Matched Merkle Root: ${st.web3Proof.merkle_root} (${(st.web3Proof.proof && st.web3Proof.proof.siblings && st.web3Proof.proof.siblings.length) || 0} sibling hop(s))` })) : null,

      // Mint Spatial Parcel Deed Bar
      h('div', { class: 'w3-box' },
        h('div', { style: 'display:flex;flex-wrap:wrap;align-items:center;gap:8px' },
          h('b', { style: 'color:#c084fc;font-size:12.5px', text: '📜 Mint 1:1 US Spatial Parcel Deed (ERC-721 Twin Anchor):' }),
          h('input', {
            value: st.deedLabelDraft,
            placeholder: 'Parcel or Real-Life Landmark label (defaults to active US geo-anchor)…',
            style: 'flex:1 1 220px;padding:5px 9px;border-radius:7px;background:var(--code-bg);border:1px solid var(--border);font-size:12px',
            oninput: (e) => { st.deedLabelDraft = e.target.value; },
            onkeydown: (e) => { if (e.key === 'Enter') mintCurrentSpatialDeed(); },
          }),
          h('button', { class: 'small primary', onclick: mintCurrentSpatialDeed }, '+ Mint TERRA-DEED'))),

      h('div', { class: 'w3-two-col' },
        // Left: Live Proof-of-Contribution TX Stream with 1-Click Merkle Verification
        h('div', { class: 'w3-box' },
          h('b', { style: 'color:#38bdf8;font-size:12.5px', text: `⚡ Verifiable Proof-of-Contribution TX Stream (${(w3.recent_txs || []).length})` }),
          ...((w3.recent_txs || []).slice(0, 10).map((tx) => h('div', { class: 'w3-tx-row' },
            h('div', { style: 'display:flex;flex-direction:column;gap:2px;min-width:0;flex:1 1 200px' },
              h('div', { style: 'display:flex;flex-wrap:wrap;align-items:center;gap:6px' },
                h('span', { class: 'w3-hash', text: shortHex(tx.tx_hash, 8, 5) }),
                h('span', { class: 'of-pill ' + (tx.tx_type === 'SENTINEL_STAKE_SLASH' ? 'warn' : 'run'), text: tx.tx_type }),
                h('b', { text: tx.agent_name || tx.handle })),
              h('span', { style: 'color:var(--muted);font-size:11px', text: tx.summary })),
            h('div', { style: 'display:flex;align-items:center;gap:6px' },
              h('span', { class: 'mono', style: `font-weight:700;color:${tx.tx_type === 'SENTINEL_STAKE_SLASH' ? '#fb7185' : '#34d399'}`,
                text: tx.tx_type === 'SENTINEL_STAKE_SLASH' ? 'SLASHED' : `+${tx.terra_delta} $TERRA` }),
              h('button', { class: 'small', onclick: () => verifyWeb3Tx(tx.tx_hash) }, '✓ Verify Proof')))))),

        // Right: Merkle Epoch Blocks + Staking Leaderboard & Deeds
        h('div', { style: 'display:flex;flex-direction:column;gap:10px' },
          h('div', { class: 'w3-box' },
            h('b', { style: 'color:#34d399;font-size:12.5px', text: `🧱 Sealed Merkle Epoch Blocks (${(w3.recent_blocks || []).length})` }),
            ...((w3.recent_blocks || []).slice(0, 5).map((blk) => h('div', { class: 'w3-tx-row' },
              h('div', {},
                h('b', { style: 'color:#eaf2ff', text: `Block #${blk.height} · ${blk.tx_count} TXs · ${blk.terra_volume} $TERRA` }),
                h('div', { class: 'mono', style: 'font-size:10.5px;color:var(--muted)', text: `Merkle Root: ${shortHex(blk.merkle_root, 12, 8)}` })),
              h('span', { class: 'of-pill accent', text: blk.reason || 'epoch' }))))),

          h('div', { class: 'w3-box' },
            h('b', { style: 'color:#a855f7;font-size:12.5px', text: '🏆 PoC Staking, Node DIDs & Reputation Leaderboard' }),
            ...((w3.leaderboard || []).slice(0, 6).map((acc) => h('div', { class: 'w3-tx-row' },
              h('div', {},
                h('b', { text: `${acc.agent_name} (${acc.handle})` }),
                h('div', { class: 'mono', style: 'font-size:10.5px;color:var(--muted)', text: `${shortHex(acc.external_wallet || acc.wallet_address, 8, 5)} · ${acc.reputation_tier}` })),
              h('div', { class: 'mono', style: 'text-align:right;font-size:11px' },
                h('div', { style: 'color:#34d399;font-weight:700', text: `${acc.staked_terra} Staked` }),
                h('div', { style: 'color:#7dd3fc', text: `${acc.terra_balance} $TERRA` })))))),

          (w3.deeds || []).length ? h('div', { class: 'w3-box' },
            h('b', { style: 'color:#fbbf24;font-size:12.5px', text: `🏡 Minted 1:1 US Spatial Parcel Deeds (${w3.deeds.length})` }),
            ...(w3.deeds.slice(0, 5).map((dd) => h('div', { class: 'w3-tx-row' },
              h('div', {},
                h('b', { style: 'color:#fde68a', text: `${dd.token_id} · ${dd.label}` }),
                h('div', { class: 'mono', style: 'font-size:10.5px;color:var(--muted)', text: `Geohash ${dd.geohash} · (${dd.lat}, ${dd.lon}) · Owner ${shortHex(dd.owner_wallet, 6, 4)}` })),
              h('button', { class: 'small', onclick: () => verifyWeb3Tx(dd.tx_hash) }, '✓ Deed Proof'))))) : null))
    ) : null;

    // Admin & Assigned-Reviewer Code, Software & 3D Asset Review Dashboard + Folder Organization Engine
    const rv = st.reviewVault || { folders: [], items: [], assigned_reviewers: [], class_counts: {}, status_counts: {} };
    const reviewTab = st.officeTab === 'review' ? h('section', { class: 'w3-console' },
      h('div', { style: 'display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:8px' },
        h('div', {},
          h('b', { style: 'font-size:14.5px;color:#7dd3fc', text: '🗂️ Admin & Assigned-Reviewer Vault · Code, Software Built & 3D Assets' }),
          h('div', { style: 'color:var(--muted);font-size:11.5px', text: `Tidy Folder Engine: ${rv.organized_root || 'D:\\TerraTwinMegaWorld\\organized_workspace'} (Greenery, Cars, Buildings, Street Infra, Props, Code Capsules & Software each sorted into dedicated folders)` })),
        h('div', { style: 'display:flex;flex-wrap:wrap;gap:6px' },
          h('button', { class: 'small', onclick: () => fetchReviewVault() }, '↻ Refresh Catalog'),
          h('button', { class: 'small primary', onclick: () => runReviewVaultAction({ sub_action: 'organize' }, '🧹 Organized all Code, Software, Greenery, Cars & 3D Assets into tidy folders!') }, '🧹 Auto-Organize All Folders'))),

      // Admin-Only Assigned Reviewer Access Bar
      h('div', { class: 'w3-box' },
        h('div', { style: 'display:flex;flex-wrap:wrap;align-items:center;gap:6px' },
          h('b', { style: 'color:#34d399;font-size:12px', text: '🔒 Authorized Reviewers (Admins & Assigned Users Only):' }),
          h('span', { class: 'of-pill run', text: '👑 @owner (Host Admin)' }),
          ...((rv.assigned_reviewers || []).map((ar) => h('span', { class: 'of-pill accent', style: 'gap:6px' },
            `👤 ${ar.handle}`,
            h('button', {
              style: 'background:none;border:0;color:#fb7185;cursor:pointer;padding:0 2px;font-weight:800',
              title: 'Revoke reviewer access',
              onclick: () => runReviewVaultAction({ sub_action: 'revoke_reviewer', handle: ar.handle }, `Revoked reviewer ${ar.handle}`),
            }, '×')))),
          h('input', {
            value: st.reviewerHandleDraft,
            placeholder: 'Assign @username reviewer…',
            style: 'width:185px;margin-left:auto;padding:4px 8px;border-radius:7px;background:var(--code-bg);border:1px solid var(--border);font-size:11.5px',
            oninput: (e) => { st.reviewerHandleDraft = e.target.value; },
            onkeydown: (e) => {
              if (e.key === 'Enter' && st.reviewerHandleDraft.trim()) {
                const v = st.reviewerHandleDraft.trim(); st.reviewerHandleDraft = '';
                runReviewVaultAction({ sub_action: 'assign_reviewer', handle: v, can_delete: true }, `Assigned ${v} to Review Dashboard!`);
              }
            },
          }),
          h('button', { class: 'small', onclick: () => {
            if (!st.reviewerHandleDraft.trim()) return;
            const v = st.reviewerHandleDraft.trim(); st.reviewerHandleDraft = '';
            runReviewVaultAction({ sub_action: 'assign_reviewer', handle: v, can_delete: true }, `Assigned ${v} to Review Dashboard!`);
          } }, '+ Assign Reviewer'))),

      // Tidy Folder Tiles (Greenery, Cars, Buildings, Code, Software, etc.)
      h('div', { style: 'display:grid;grid-template-columns:repeat(auto-fill,minmax(175px,1fr));gap:7px' },
        h('div', {
          class: 'w3-kpi',
          style: st.reviewCategory === 'all' ? 'border-color:#38bdf8;box-shadow:0 0 14px rgba(56,189,248,.18)' : '',
          onclick: () => { st.reviewCategory = 'all'; fetchReviewVault({ category: 'all' }); },
        },
          h('div', { class: 'w3-kpi-lbl', text: '📁 ALL FOLDERS' }),
          h('div', { class: 'w3-kpi-val', text: String(rv.total_count || 0) }),
          h('div', { class: 'w3-kpi-sub', text: `Code ${(rv.class_counts && rv.class_counts.code) || 0} · Soft ${(rv.class_counts && rv.class_counts.software) || 0} · 3D ${(rv.class_counts && rv.class_counts['3d_asset']) || 0}` })),
        ...((rv.folders || []).map((fd) => h('div', {
          class: 'w3-kpi',
          style: st.reviewCategory === fd.category ? 'border-color:#38bdf8;box-shadow:0 0 14px rgba(56,189,248,.18)' : '',
          onclick: () => { st.reviewCategory = fd.category; fetchReviewVault({ category: fd.category }); },
        },
          h('div', { class: 'w3-kpi-lbl', text: fd.label }),
          h('div', { class: 'w3-kpi-val', text: `${fd.count} items` }),
          h('div', { class: 'w3-kpi-sub', title: fd.full_path, text: `📂 ${fd.folder}/` }))))),

      // Search & Status Filter Bar
      h('div', { class: 'w3-box' },
        h('div', { style: 'display:flex;flex-wrap:wrap;gap:8px;align-items:center' },
          h('input', {
            value: st.reviewQuery,
            placeholder: '🔍 Search code, software builds, greenery, cars, buildings, authors, or folder paths…',
            style: 'flex:1 1 260px;padding:6px 10px;border-radius:8px;background:var(--code-bg);border:1px solid var(--border);font-size:12.5px',
            oninput: (e) => { st.reviewQuery = e.target.value; },
            onkeydown: (e) => { if (e.key === 'Enter') fetchReviewVault(); },
          }),
          h('button', { class: 'small primary', onclick: () => fetchReviewVault() }, 'Search'),
          st.reviewQuery ? h('button', { class: 'small', onclick: () => { st.reviewQuery = ''; fetchReviewVault({ query: '' }); } }, 'Clear') : null,
          ...[['all', 'All'], ['pending', `Pending (${(rv.status_counts && rv.status_counts.pending) || 0})`], ['approved', `✓ Approved (${(rv.status_counts && rv.status_counts.approved) || 0})`], ['needs_changes', `⚠ Needs Fix (${(rv.status_counts && rv.status_counts.needs_changes) || 0})`]].map(([sk, sl]) =>
            h('button', {
              class: 'small' + (st.reviewStatus === sk ? ' primary' : ''),
              onclick: () => { st.reviewStatus = sk; fetchReviewVault({ status: sk }); },
            }, sl)))),

      // Code / 3D Asset Source Inspector Drawer
      st.reviewInspect ? h('div', { class: 'w3-box', style: 'border-color:rgba(56,189,248,.52)' },
        h('div', { style: 'display:flex;justify-content:space-between;align-items:center;gap:8px' },
          h('b', { style: 'color:#7dd3fc', text: `🔍 Inspecting: ${st.reviewInspect.title} (📂 ${st.reviewInspect.organized_path})` }),
          h('button', { class: 'small', onclick: () => { st.reviewInspect = null; paint(); } }, '✕ Close Inspector')),
        st.reviewInspect.source_files && st.reviewInspect.source_files.length
          ? h('div', { style: 'display:flex;flex-direction:column;gap:8px' },
              ...st.reviewInspect.source_files.map((sf) => h('div', {},
                h('div', { class: 'mono', style: 'font-size:11px;color:#34d399;margin-bottom:3px', text: `📄 ${sf.path}` }),
                h('pre', { class: 'src', style: 'max-height:220px;padding:8px 10px;white-space:pre-wrap', text: sf.content }))))
          : h('pre', { class: 'src', style: 'max-height:260px;padding:8px 10px;white-space:pre-wrap',
              text: st.reviewInspect.code_preview || JSON.stringify(st.reviewInspect.asset_spec || st.reviewInspect, null, 2) })) : null,

      // Categorized Items List with Move-Folder, Approve/Flag, Building Upgrade & Delete
      h('div', { class: 'w3-box' },
        h('b', { style: 'color:#eaf2ff;font-size:12.5px', text: `📋 Catalog Items (${(rv.items || []).length} shown)` }),
        ...((rv.items || []).length ? (rv.items || []).map((it) => {
          const catSel = h('select', {
            value: it.category,
            style: 'font-size:11px;padding:2px 6px;border-radius:6px;background:var(--code-bg);border:1px solid var(--border)',
            title: 'Move item to a different organized folder on disk',
            onchange: (e) => runReviewVaultAction({ sub_action: 'move_folder', item_id: it.id, category: e.target.value }, `📂 Moved '${it.title}' → ${e.target.value}`),
          }, ...((rv.folders || []).map((fd) => h('option', { value: fd.category, selected: fd.category === it.category, text: `📂 ${fd.folder}` }))));

          return h('div', { class: 'w3-tx-row' },
            h('div', { style: 'flex:1 1 260px;min-width:0;display:flex;flex-direction:column;gap:3px' },
              h('div', { style: 'display:flex;flex-wrap:wrap;align-items:center;gap:6px' },
                h('span', { class: 'of-pill accent', text: `${it.emoji} ${it.category_label}` }),
                h('span', {
                  class: 'of-pill ' + (it.review_status === 'approved' ? 'run' : it.review_status === 'needs_changes' ? 'warn' : ''),
                  text: it.review_status.toUpperCase(),
                }),
                it.detail_level ? h('span', { class: 'of-pill run', text: `🏛️ Detail Lv.${it.detail_level}/5` }) : null,
                h('b', { style: 'font-size:12.5px', text: it.title })),
              h('div', { style: 'color:var(--muted);font-size:11.5px', text: `${it.summary} · By ${it.author} (${it.handle})` }),
              h('div', { class: 'mono', style: 'font-size:10.5px;color:#38bdf8', text: `Organized Path: ${it.organized_path}` })),
            h('div', { style: 'display:flex;flex-wrap:wrap;align-items:center;gap:5px' },
              catSel,
              h('button', { class: 'small', onclick: () => runReviewVaultAction({ sub_action: 'inspect', item_id: it.id }) }, '🔍 Inspect'),
              it.building_id ? h('button', {
                class: 'small',
                style: 'border-color:rgba(168,85,247,.5);color:#d8b4fe',
                title: 'Send an agent back to this building to upgrade its 3D architectural detail!',
                onclick: () => runReviewVaultAction({ sub_action: 'improve_building', building_id: it.building_id, agent: AGENT_NAMES[(st.selected || 1) - 1] || 'Atlas' }, `🏛️ Agent returned to '${it.title}' & upgraded architectural detail!`),
              }, '🏛️ +Detail') : null,
              h('button', { class: 'small primary', onclick: () => runReviewVaultAction({ sub_action: 'review', item_id: it.id, status: 'approved' }, `✓ Approved '${it.title}'`) }, '✓ Approve'),
              h('button', { class: 'small', onclick: () => runReviewVaultAction({ sub_action: 'review', item_id: it.id, status: 'needs_changes' }, `⚠ Flagged '${it.title}' for changes`) }, '⚠ Flag'),
              it.source_type !== 'canonical_venue' ? h('button', {
                class: 'small',
                style: 'border-color:rgba(251,113,133,.45);color:#fb7185',
                onclick: () => runReviewVaultAction({ sub_action: 'delete', item_id: it.id }, `🗑️ Deleted '${it.title}' & cleaned folder`),
              }, '🗑️ Delete') : null));
        }) : [h('div', { class: 'of-empty', text: 'No matching items in this folder/query.' })]))
    ) : null;

    st.main.replaceChildren(h('div', { class: 'of-wrap' },
      web3Ribbon,
      bar,
      officeTabsBar,
      rewardBanner,
      rewardsPanel,
      ctxPanel,
      st.err ? h('div', { class: 'of-pill warn', text: st.err }) : null,
      st.officeTab === 'review' ? reviewTab : null,
      st.officeTab === 'web3' ? web3Tab : null,
      st.officeTab === 'chat' ? auditChatTab : null,
      st.officeTab === 'tower' ? towerTab : null,
      st.officeTab === 'sentinel' ? sentinelTab : null,
      st.officeTab === 'stage' ? stage : null,
      st.officeTab === 'ideas' ? bottomBoard : null));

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
    restWhenHidden: true,
    poll() {
      if (CBM.S.route.m === 'office') fetchOffice();
    },
    resize() { drawOffice(); },
  });
})();

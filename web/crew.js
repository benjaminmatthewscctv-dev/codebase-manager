'use strict';
/* Agents tab: the control plane for the dispatcher's agents, at the PC and in the phone app.

   The views of what cbm/crew.py answers:
     Overview  how many jobs run against how many may, what waits, and what the PC has room for
     Assignments  one large job (build an application, say) that the dispatcher plans, hands out in parts to several
               agents, has checked against what was asked, and fixes until the check finds it complete (cbm/assign.py)
     Services  what the features stand on (Ollama, the voice and the ears, the studio, the front door), whether each
               answers, and a button that starts one again (cbm/services.py). Pressed at the PC or over Tailscale
     Schedules a job the manager files by itself: at set times, or every so often for research that keeps going
               (cbm/schedule.py). Made and changed at the PC or over Tailscale
     Desk      the agents' own machine (cbm/desk.py): a Linux computer in WSL with a screen, a browser and a disk of
               its own, closed off from this PC. Local agents are given it only when you switch it on; here you
               watch its screen, share folders with it and allow programs in it. At the PC or over Tailscale
     Social    the social sites local agents may read in a Chrome of their own, signed in by you (cbm/social.py).
               Switched, and signed in to, at the PC only
     Jobs      every job that is planning, waiting, running or asking for approval, and the last ones that ended
     Rules     standing approvals: the record of what you were asked and answered, and the rules made from it.
               A rule is switched on at the PC only; any device may pause or remove one
     Limits    your own ceiling for all agents together and for each kind; "Auto" hands one back to the measurement
     Models    which local model each kind of job gets and why, a model you settle for a kind, and what the
               Hugging Face Hub has that would do better (a download is a job that waits for your approval)
     Video     one workflow for an episode of Scrapwired Studio: transcribe, rough cut, the studio's titles, then an
               agent drafts the YouTube package. The draft is yours to edit and copy. Nothing is uploaded from here.

   Everything is read on any route the manager answers; limits and models change at the PC or over Tailscale only.
   Approving a job stays in the Dispatcher tab, where the fingerprint and the plan are.
   Talks only to window.CBM, /api/crew* and four /api/dispatch routes. All text goes through CBM.h / textContent. */
(function () {
  const CBM = window.CBM;
  if (!CBM) return;
  const h = CBM.h;
  const enc = encodeURIComponent;

  const TABS = [['overview', 'Overview'], ['services', 'Services'], ['assign', 'Assignments'], ['schedule', 'Schedules'], ['practice', 'Practice'], ['harness', 'Harness'], ['desk', 'Desk'], ['social', 'Social'], ['jobs', 'Jobs'], ['rules', 'Rules'], ['limits', 'Limits'], ['models', 'Models'], ['video', 'Video']];
  const SLOT = { total: 'All agents', claude: 'Claude', gemini: 'Gemini', local: 'Local models' };
  const SLOT_SAYS = {
    total: 'Agents of every kind together. Each one is a process with its tools: about two processor threads and 2 GB.',
    claude: 'Claude Code agents. Your account\'s own rate limit is the real ceiling.',
    gemini: 'Gemini agents. Your account\'s own rate limit is the real ceiling.',
    local: 'Jobs on a model in Ollama. One model answers this many requests side by side; jobs on another model take turns.',
  };
  const KIND = { quick: 'Quick answers', general: 'General work', code: 'Code', reasoning: 'Reasoning', vision: 'Pictures', writing: 'Writing and video' };
  const KIND_SAYS = {
    quick: 'Short questions: whatever is already loaded answers at once.', general: 'Everything that is none of the others.',
    code: 'Work on files in a room, and anything about code.', reasoning: 'Why, compare, plan, review.',
    vision: 'A job with an image, photo or screenshot in it.', writing: 'Titles, descriptions, scripts and notes for a video.',
  };
  const STATE = { planning: 'planning', queued: 'waiting for a slot', running: 'running', needs_approval: 'needs your approval',
    done: 'done', failed: 'failed', cancelled: 'cancelled', denied: 'denied' };
  const AGENT = { claude: 'Claude', gemini: 'Gemini', local: 'Local model', manager: 'The manager', dispatcher: 'Answered directly' };
  const DRAFT = [['description', 'Description', 12], ['chapters', 'Chapters', 6], ['tags', 'Tags', 3], ['thumbnail', 'Thumbnail text', 3],
    ['pinned', 'Pinned comment', 3], ['shorts', 'Ideas for Shorts', 4]];
  const LISTS = ['tags', 'thumbnail', 'shorts'];

  const st = { tab: 'overview', ov: null, models: null, video: null, err: '', denied: false, main: null, busy: false, at: 0,
    confirm: null, episode: '', steps: null, notes: '', executor: '', access: 'read', form: null, formOf: '', dirty: false, hubBusy: '',
    assign: null, aForm: { goal: '', name: '', project: '', space: 'workroom', executor: '', rounds: 0, budget: 0, hold: false }, aOpen: {},
    practice: null, pForm: { model: '', minutes: 0, kinds: null },
    harness: null, hForm: { who: '', editor: '', minutes: 0, kinds: null },
    schedule: null, sForm: null, sOpen: {}, social: null, services: null,
    desk: null, dForm: { text: '', hide: true, url: '', path: '', name: '', write: false, pkg: '' }, dShot: null, dImg: null, dBusy: false, dSlot: 1, dLive: true, dStreamUrl: '', dDrag: null, progs: null, top: null };

  /* ---------------------------------------------------------------- small helpers */
  const pill = (text, tone) => h('span', { class: 'cr-pill' + (tone ? ' ' + tone : ''), text });
  const none = (text) => h('div', { class: 'cr-none', text });
  const box = (title, ...kids) => h('section', { class: 'cr-box' }, title ? h('h3', { text: title }) : null, kids);
  const gb = (n) => (n ? (n / 1073741824).toFixed(1) + ' GB' : '?');
  function since(ts) {
    if (!ts) return '';
    const s = Math.max(0, Date.now() / 1000 - ts);
    if (s < 90) return Math.round(s) + ' s';
    if (s < 5400) return Math.round(s / 60) + ' min';
    return (s / 3600).toFixed(1) + ' h';
  }
  const tone = (state) => ({ running: 'ok', done: 'ok', needs_approval: 'warn', queued: 'warn', planning: '', failed: 'bad', denied: 'bad', stopped: 'warn', skipped: '' }[state] || '');
  const openTask = (id) => CBM.setMode('dispatch', { view: 'tasks', task: id });

  class NotHere extends Error {}
  async function pc(path, body) {
    let r;
    try {
      r = await fetch(path, body ? { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CBM': '1' }, body: JSON.stringify(body) } : undefined);
    } catch (e) { throw new Error('the PC could not be reached'); }
    let j = null;
    try { j = await r.json(); } catch (e) { j = null; }
    if (r.status === 404 && !(j && j.error)) throw new NotHere();   // the website's front door does not pass this tab
    if (!r.ok) throw new Error((j && j.error) || `the PC answered ${r.status}`);
    if (!j || typeof j !== 'object') throw new Error('the PC sent something this page cannot read');
    return j;
  }

  /* ---------------------------------------------------------------- loading */
  async function load(force) {
    if (st.busy) return;
    const lively = st.ov && ((st.ov.jobs || []).length || (st.ov.video.flows || []).length || (st.ov.assign || []).length || (st.practice && st.practice.running) || (st.harness && st.harness.running)
      || (st.tab === 'schedule' && st.schedule && st.schedule.items.some((i) => i.live))
      || (st.tab === 'services' && st.services && st.services.down)
      || (st.tab === 'desk' && ((st.desk && st.desk.running) || (st.progs && (st.progs.asks.length || st.progs.running)) || (st.top && st.top.session))));
    if (!force && Date.now() - st.at < (lively ? 2500 : 8000)) return;
    st.busy = true;
    try {
      st.ov = await pc('/api/crew');
      if (st.tab === 'models' && (force || !st.models)) st.models = await pc('/api/crew/models');
      if (st.tab === 'video') await loadVideo();
      if (st.tab === 'assign') st.assign = await pc('/api/crew/assign');
      if (st.tab === 'practice') st.practice = await pc('/api/crew/practice');
      if (st.tab === 'harness') st.harness = await pc('/api/crew/harness');
      if (st.tab === 'schedule') st.schedule = await pc('/api/crew/schedule');
      if (st.tab === 'social') st.social = await pc('/api/crew/social');
      if (st.tab === 'desk') { st.desk = await pc('/api/crew/desk'); st.progs = await pc('/api/crew/programs'); st.top = await pc('/api/crew/desktop'); await deskLook(); }
      if (st.tab === 'services') st.services = await pc('/api/crew/services' + (force ? '?fresh=1' : ''));
      st.err = ''; st.denied = false;
    } catch (e) {
      if (e instanceof NotHere) { st.denied = true; st.ov = null; } else st.err = e.message;
    }
    st.at = Date.now(); st.busy = false;
    paint(!force);
  }
  async function loadVideo() {
    const v = await pc('/api/crew/video' + (st.episode ? '?episode=' + enc(st.episode) : ''));
    st.video = v;
    if (!st.episode && v.episode) st.episode = v.episode;
    if (!st.steps) st.steps = v.steps.map((s) => s.key);
    const d = v.draft, key = d ? `${d.episode}|${d.at}|${d.edited || 0}` : '';
    if (d && !st.dirty && st.formOf !== key) {            // a new draft arrived, or another device saved one
      const f = d.fields || {};
      st.form = { title: f.title || '', titles: f.titles || [] };
      for (const [k] of DRAFT) st.form[k] = LISTS.includes(k) ? (f[k] || []).join(k === 'tags' ? ', ' : '\n') : (f[k] || '');
      st.formOf = key;
    }
    if (!d && !st.dirty) { st.form = null; st.formOf = ''; }
  }
  async function act(fn, done) {
    try { const r = await fn(); if (done) CBM.toast(typeof done === 'function' ? done(r) : done); } catch (e) {
      CBM.toast(e instanceof NotHere ? 'That is not available over this route' : e.message);
    }
    await load(true);
  }

  /* ---------------------------------------------------------------- confirm, in the page (a WebView has no dialogs) */
  function ask(text, yes, fn) { st.confirm = { text, yes, fn }; paint(); }
  function confirmSheet() {
    const c = st.confirm;
    if (!c) return null;
    const close = () => { st.confirm = null; paint(); };
    return h('div', { class: 'cr-confirm', role: 'alertdialog', 'aria-label': c.text },
      h('div', { text: c.text }),
      h('div', { class: 'cr-acts' }, h('button', { class: 'primary', onclick: () => { close(); c.fn(); } }, c.yes), h('button', { onclick: close }, 'Not now')));
  }
  function typing(main) {
    const a = document.activeElement;
    return !!(a && main.contains(a) && /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName));
  }

  /* ---------------------------------------------------------------- overview */
  function meter(key, l) {
    const full = l.active >= l.value;
    return h('div', { class: 'cr-meter' + (full ? ' full' : '') },
      h('div', { class: 'cr-mhead' }, h('span', { text: SLOT[key] }), h('b', { text: `${l.active} of ${l.value}` })),
      h('div', { class: 'cr-bar', role: 'img', 'aria-label': `${l.active} of ${l.value} running` },
        h('i', { style: `width:${Math.min(100, l.value ? (100 * l.active) / l.value : 0)}%` })),
      h('div', { class: 'cr-sub', text: l.auto ? 'automatic' : l.mine ? 'set by you here' : 'set in config.json' }));
  }
  function jobRow(j, full) {
    const live = !['done', 'failed', 'cancelled', 'denied'].includes(j.state);
    const who = AGENT[j.executor] || (j.state === 'planning' ? 'Being planned' : 'No agent yet');
    return h('div', { class: 'cr-row' },
      h('div', { class: 'cr-line' }, pill(j.waiting ? 'waiting for a slot' : STATE[j.state] || j.state, j.waiting ? 'warn' : tone(j.state)),
        h('b', { text: who }), j.model && j.model !== 'pull' ? h('span', { class: 'mono', text: ' ' + j.model }) : null,
        j.kind && KIND[j.kind] ? pill(KIND[j.kind]) : null,
        h('span', { class: 'cr-time', text: live ? (j.started ? 'running ' + since(j.started) : 'asked ' + since(j.created) + ' ago') : since(j.ended) + ' ago' })),
      h('div', { class: 'cr-text', text: j.text }),
      full || live ? h('div', { class: 'cr-sub', text: j.status || '' }) : null,
      h('div', { class: 'cr-acts' },
        h('button', { class: 'small', onclick: () => openTask(j.id) }, j.state === 'needs_approval' ? 'Review and approve' : 'Open'),
        live ? h('button', { class: 'small danger', onclick: () => ask('Stop this job? ' + j.text.slice(0, 90), 'Stop it',
          () => act(() => pc('/api/dispatch/cancel', { id: j.id }), 'Stopped')) }, 'Stop') : null));
  }
  /* What agents may reach: the internet (switched here, at the PC), and the two settings that stay in the Dispatcher. */
  const PC_SAYS = { off: 'Off: no agent can act on the real PC', ask: 'On: each such job waits for your approval', auto: 'On and automatic: such jobs run without asking' };
  function accessBox(o) {
    const c = o.control, on = !!c.web;
    const flip = () => ask(on ? 'Switch the internet off for agents? Jobs that only read, and jobs in the workroom, will no longer search or open web pages.'
      : 'Switch the internet on for agents? They will be able to search and read pages on the public internet.', on ? 'Switch it off' : 'Switch it on',
    () => act(() => pc('/api/crew/internet', { on: !on }), on ? 'The internet is off for agents' : 'The internet is on for agents'));
    return box('What agents may reach',
      h('div', { class: 'cr-row' },
        h('div', { class: 'cr-line' }, h('b', { text: 'The internet' }), pill(on ? 'on' : 'off', on ? 'ok' : 'warn')),
        h('div', { class: 'cr-sub', text: on ? 'Agents search the internet and read pages on it, at every level of access. Addresses on this PC, your home network and your tailnet are refused. Every search and page is in the audit log.'
          : 'Agents that only read, and agents in the workroom, cannot search or open web pages. A job with control of the real PC can still reach the internet through its commands.' }),
        c.web_can_change ? h('div', { class: 'cr-acts' }, h('button', { class: 'small', onclick: flip }, on ? 'Switch it off' : 'Switch it on'))
          : h('div', { class: 'cr-sub', text: 'Switched on and off at the PC, on this page.' })),
      h('div', { class: 'cr-row' },
        h('div', { class: 'cr-line' }, h('b', { text: 'This PC itself' }), pill(c.pc_control === 'off' ? 'off' : c.pc_control === 'auto' ? 'automatic' : 'asks you', c.pc_control === 'off' ? 'warn' : 'ok')),
        h('div', { class: 'cr-sub', text: `${PC_SAYS[c.pc_control] || ''}. Control level ${c.level}. The level is set in the Dispatcher's Settings, at the PC or in the phone app over Tailscale; control of this PC is set at the PC only.` }),
        h('div', { class: 'cr-sub', text: 'An agent that finds its access too small says so in its report. The job is then filed again with more: workroom follows your control level, and control of this PC waits for your approval unless a rule of yours covers it.' })),
      rulesLine(o.rules));
  }
  function rulesLine(v) {
    if (!v) return null;
    const on = v.rules.filter((i) => i.rule.state === 'on').length, offered = v.rules.filter((i) => i.rule.state === 'offered').length;
    return h('div', { class: 'cr-row' },
      h('div', { class: 'cr-line' }, h('b', { text: 'Standing approvals' }), pill(v.mode === 'off' ? 'off' : `${on} rule${on === 1 ? '' : 's'} on`, v.mode !== 'off' && on ? 'ok' : ''),
        offered ? pill(`${offered} offered`, 'warn') : null),
      h('div', { class: 'cr-sub', text: v.mode === 'off' ? 'No rule approves anything: you are asked every time.'
        : `What you approve ${v.after} times in a row is ${v.mode === 'offer' ? 'offered as a rule' : 'approved for you from then on'}.` }),
      h('div', { class: 'cr-acts' }, h('button', { class: 'small', onclick: () => { st.tab = 'rules'; paint(); } }, 'Show the rules')));
  }
  function hotRamSummaryBox(o) {
    const rc = o.ram_cache;
    if (!rc || !rc.settings) return null;
    const s = rc.settings, t1 = rc.tier1_storage || {}, t2 = rc.tier2_hot_ram || {}, t3 = rc.tier3_gpu_vram || {}, stt = rc.stats || {};
    const flow = (o.machine && o.machine.flow) || {};
    const gate = flow.gate || {};
    const ms = o.model_scout || {}, mss = ms.settings || {};
    return box('3-Tier Memory (D:\\ Storage → Hot CPU RAM → GPU VRAM) & Dispatcher Flow',
      h('div', { class: 'cr-line' },
        pill(s.enabled ? `Hot RAM: ${t2.pinned_gb || 0} / ${t2.budget_gb || 24} GB pinned` : 'Hot RAM Cache: off', s.enabled ? 'ok' : 'warn'),
        pill(s.max_agent_flow ? 'Max-Agent Flow: ON' : 'Max-Agent Flow: standard (12)', s.max_agent_flow ? 'ok' : ''),
        pill(mss.auto_pull ? `Auto-Pull Scout: ON (${(ms.dossiers || []).length} dossiers)` : 'Model Scout: ask first', mss.auto_pull ? 'ok' : ''),
        gate.active_model ? pill(`VRAM Active: ${gate.active_model} (${gate.inside}/${t3.parallel_slots || 1})`, 'ok') : null,
        (t2.warming || []).length ? pill(`Warming: ${t2.warming[0]}`, 'warn') : null),
      h('div', { class: 'cr-sub', text: `Tier 1 Storage: ${t1.primary_root || 'D:\\ollama\\models'} (${t1.d_free_gb || '?'} GB free on D:\\) · Tier 2 Hot CPU RAM: ${t2.pinned_count || 0} model(s) pinned (${t2.ram_free_gb || '?'} GB free of ${t2.ram_total_gb || '?'} GB) · Tier 3 GPU VRAM: ${t3.card || 'GPU'} (${t3.vram_total_gb || '?'} GB, ${t3.parallel_slots || 1} parallel VRAM slot(s)) · Hot-RAM Hits: ${stt.ram_hits || 0}` }),
      h('div', { class: 'cr-acts' },
        o.can_change ? h('button', { class: 'small' + (s.enabled && s.max_agent_flow ? '' : ' primary'), onclick: () => act(() => pc('/api/crew/ram-cache', { enabled: true, max_agent_flow: true, action: 'warm_auto' }), 'Enabled Hot-RAM Cache & Max-Agent Dispatcher Flow') }, s.enabled && s.max_agent_flow ? 'Re-Warm Top Roster in CPU RAM' : 'Enable Hot-RAM + Max-Agent Flow') : null,
        h('button', { class: 'small', onclick: () => { st.tab = 'models'; paint(); load(true); } }, 'Manage Hot-RAM Models'),
        h('button', { class: 'small', onclick: () => { st.tab = 'limits'; paint(); } }, 'Agent Ceilings')));
  }

  function overview() {
    const o = st.ov, m = o.machine, v = m.vram || {};
    const needs = o.jobs.filter((j) => j.state === 'needs_approval').length;
    const flows = o.video.flows || [];
    return [
      h('div', { class: 'cr-meters' }, Object.keys(SLOT).map((k) => meter(k, o.limits[k]))),
      hotRamSummaryBox(o),
      (o.services_down || []).length ? h('div', { class: 'cr-warn' }, h('b', { text: 'Not running: ' + o.services_down.map((s) => s.name).join(', ') + '. ' }),
        h('button', { class: 'small', onclick: () => { st.tab = 'services'; paint(); load(true); } }, 'Show and restart')) : null,
      o.waiting ? h('div', { class: 'cr-warn', text: `${o.waiting} job(s) are waiting for a free slot. They start by themselves, oldest first.` }) : null,
      needs ? h('div', { class: 'cr-warn' }, h('b', { text: `${needs} job(s) need your approval. ` }),
        h('button', { class: 'small', onclick: () => { st.tab = 'jobs'; paint(); } }, 'Show them')) : null,
      box('Running now', o.jobs.length ? o.jobs.slice(0, 6).map((j) => jobRow(j)) : none('No agent is working.'),
        o.jobs.length > 6 ? h('button', { class: 'small', onclick: () => { st.tab = 'jobs'; paint(); } }, `All ${o.jobs.length}`) : null),
      flows.length ? box('Video workflows', flows.map((f) => flowBox(f, true))) : null,
      (o.assign || []).length ? box('Assignments in progress', o.assign.map((a) => h('div', { class: 'cr-row' },
        h('div', { class: 'cr-line' }, pill(A_STATE[a.state] || a.state, A_TONE[a.state]), h('b', { text: a.name }),
          h('span', { class: 'cr-time', text: 'started ' + since(a.started) + ' ago' })),
        h('div', { class: 'cr-sub', text: a.note || '' }))),
        h('div', { class: 'cr-acts' }, h('button', { class: 'small', onclick: () => { st.tab = 'assign'; paint(); load(true); } }, 'Open Assignments'))) : null,
      accessBox(o),
      box('This PC',
        h('div', { class: 'cr-facts' },
          h('div', {}, h('b', { text: String(m.threads) }), ' processor threads'),
          h('div', {}, h('b', { text: gb(m.memory.ram_free) }), ' RAM free of ' + gb(m.memory.ram_total)),
          h('div', {}, h('b', { text: v.total ? gb(v.budget) : '?' }), ' of graphics memory a local model can plan on'),
          h('div', {}, h('b', { text: String(m.ollama.parallel) }), ' request(s) at a time for one model in Ollama')),
        h('details', {}, h('summary', { text: 'The full measurement' }), h('pre', { class: 'cr-pre', text: (m.lines || []).join('\n') }))),
    ];
  }

  /* ---------------------------------------------------------------- jobs */
  function jobs() {
    const o = st.ov;
    return [
      box('Planning, waiting and running', o.jobs.length ? o.jobs.map((j) => jobRow(j, true)) : none('Nothing is in flight.')),
      box('Ended lately', o.recent.length ? o.recent.map((j) => jobRow(j, true)) : none('Nothing has run yet.')),
      h('div', { class: 'cr-acts' }, h('button', { class: 'primary', onclick: () => CBM.setMode('dispatch') }, 'Send a job in the Dispatcher')),
    ];
  }

  /* ---------------------------------------------------------------- rules: standing approvals */
  const SCOPE_SAYS = { workroom: 'Workroom', overwrite: 'Overwrites an original', machine: 'Controls this PC' };
  const MODE_BTN = { auto: 'Make rules by itself', offer: 'Offer them to me first', off: 'Off' };
  const MODE_DONE = { auto: 'Rules are made from your approvals', offer: 'Rules are offered to you first', off: 'No rule approves anything now' };
  const times = (n) => `${n} time${n === 1 ? '' : 's'}`;
  const setRule = (key, action, done) => act(() => pc('/api/crew/rules', { key, action }), done);
  const always = (it) => `Approve this for you from now on, without asking? ${it.label}.`
    + (it.scope === 'machine' ? ' While such a job runs, its agent has full control of this PC.' : it.scope === 'overwrite' ? ' Every replaced file is backed up first.' : '');
  function ruleRow(it, can) {
    const r = it.rule, on = r.state === 'on';
    const from = r.by === 'your approvals' ? `Made from ${r.after} approvals in a row` : 'Switched on by you at the PC';
    const now = on ? (r.used ? `Used ${times(r.used)}, last ${since(r.last_used)} ago.` : 'Not used yet.')
      : r.state === 'offered' ? 'It approves nothing until it is switched on.' : `Paused${r.why ? ' (' + r.why + ')' : ''}: you are asked again.`;
    return h('div', { class: 'cr-row' },
      h('div', { class: 'cr-line' }, pill(on ? 'approves for you' : r.state, on ? 'ok' : 'warn'),
        pill(SCOPE_SAYS[it.scope] || it.scope, it.scope === 'machine' ? 'bad' : ''), h('span', { class: 'mono', text: r.id })),
      h('div', { class: 'cr-text', text: it.label }),
      h('div', { class: 'cr-sub', text: `${from}, ${since(r.at)} ago. ${now}` }),
      h('div', { class: 'cr-acts' },
        on ? h('button', { class: 'small', onclick: () => setRule(it.key, 'pause', 'Paused: you are asked again') }, 'Pause')
          : h('button', { class: 'small primary', disabled: can ? null : true, onclick: () => ask(always(it), 'Switch it on', () => setRule(it.key, 'on', 'The rule is on')) }, 'Switch on'),
        h('button', { class: 'small danger', onclick: () => ask(`Remove this rule? You are asked each time again, and it is not made again by itself. ${it.label}`, 'Remove it',
          () => setRule(it.key, 'remove', 'Rule removed')) }, 'Remove'),
        r.last_task ? h('button', { class: 'small', onclick: () => openTask(r.last_task) }, 'Last job it approved') : null));
  }
  function recordRow(it, v) {
    const what = v.mode === 'offer' ? 'offers a rule' : 'makes a rule';
    const next = it.quiet ? 'You removed its rule, so none is made again by itself.' : v.mode === 'off' ? ''
      : it.left <= 1 ? `The next approval ${what}.` : `${it.left} more in a row and the dispatcher ${what}.`;
    return h('div', { class: 'cr-row' },
      h('div', { class: 'cr-line' }, pill(SCOPE_SAYS[it.scope] || it.scope, it.scope === 'machine' ? 'bad' : ''),
        h('span', { class: 'cr-time', text: 'last asked ' + since(it.last) + ' ago' })),
      h('div', { class: 'cr-text', text: it.label }),
      h('div', { class: 'cr-sub', text: `Asked ${times(it.asked)}: approved ${it.approved}, denied ${it.denied}. ${it.streak} in a row now. ${next}` }),
      h('div', { class: 'cr-acts' },
        v.can_change ? h('button', { class: 'small', onclick: () => ask(always(it), 'Always approve', () => setRule(it.key, 'on', 'The rule is on')) }, 'Always approve') : null,
        it.last_task ? h('button', { class: 'small', onclick: () => openTask(it.last_task) }, 'Last job') : null,
        h('button', { class: 'small', onclick: () => ask(`Forget this line of the record? Its count starts again from nothing. ${it.label}`, 'Forget it', () => setRule(it.key, 'forget', 'Forgotten')) }, 'Forget')));
  }
  function rules() {
    const v = st.ov.rules, can = v.can_change;
    const after = (n) => act(() => pc('/api/crew/rules', { after: n }), `A rule after ${n} approvals in a row`);
    return [
      box('Standing approvals',
        h('p', { class: 'cr-sub', text: 'The dispatcher keeps a record of every job that waited for you and what you answered. '
          + (v.mode === 'off' ? 'Rules are switched off: you are asked every time, and the record is still kept.'
            : `When you have approved the same thing ${v.after} times in a row, with no "no" in between, it ${v.mode === 'offer' ? 'offers a rule here for you to switch on' : 'makes a rule and approves that thing for you from then on'}.`)
          + ' Every approval a rule gives is written on the job and in the audit log.' }),
        h('div', { class: 'cr-acts' }, ['auto', 'offer', 'off'].map((m) => h('button', { class: v.mode === m ? 'primary' : '', disabled: can ? null : true,
          'aria-pressed': v.mode === m ? 'true' : 'false', onclick: () => (m === v.mode ? null : act(() => pc('/api/crew/rules', { mode: m }), MODE_DONE[m])) }, MODE_BTN[m]))),
        h('div', { class: 'cr-step' },
          h('button', { 'aria-label': 'One approval fewer', disabled: !can || v.after <= 2 ? true : null, onclick: () => after(v.after - 1) }, '−'),
          h('output', { text: String(v.after) }),
          h('button', { 'aria-label': 'One approval more', disabled: !can || v.after >= 10 ? true : null, onclick: () => after(v.after + 1) }, '+'),
          h('span', { class: 'cr-sub', text: 'approvals in a row' })),
        can ? null : h('div', { class: 'cr-sub', text: 'How rules are made, and switching one on, is done at the PC. From here a rule can be paused or removed.' })),
      box(`Rules (${v.rules.length})`, v.rules.length ? v.rules.map((it) => ruleRow(it, can))
        : none('No rule yet. One appears here when you have approved the same thing often enough.')),
      box('What you have been asked', v.record.length ? v.record.map((it) => recordRow(it, v)) : none('Nothing has waited for your approval since the record began.')),
      box('What counts as the same thing',
        h('p', { class: 'cr-sub', text: 'Work in the workroom, and overwriting an original with its workroom copy: one rule for each project. A model download: one rule. A named step of a workflow, such as the Video workflow\'s drafting agent: one rule.' }),
        h('p', { class: 'cr-sub', text: 'A job with control of this PC: one rule for each request, word for word, and for each kind of agent. Such a job is not confined once it runs, so a rule for "jobs like this one" would be the same as switching control of this PC to automatic. That switch is in the Dispatcher\'s Settings.' }),
        h('p', { class: 'cr-sub', text: 'No rule ever covers an administrator command (your fingerprint, every time), a job nobody asked for, control of this PC while that is switched off, or more than a phone could approve by hand. Saying no to something a rule covers pauses that rule.' })),
    ];
  }

  /* ---------------------------------------------------------------- limits */
  function setLimit(key, value) {
    const label = SLOT[key].toLowerCase();
    return act(() => pc('/api/crew/limits', { [key]: value }), value === 'auto' ? `${SLOT[key]}: back to automatic` : `${SLOT[key]}: ${value} at once`).then(() => label);
  }
  function limits() {
    const o = st.ov, can = o.can_change;
    const rc = o.ram_cache || {}, rcs = rc.settings || {};
    const flowOn = !!rcs.max_agent_flow;
    return [
      can ? null : h('div', { class: 'cr-warn', text: 'Limits are changed at the PC or over Tailscale. Here they can be read.' }),
      box('Dispatcher Max-Agent Flow & Hot-RAM Cohort Scheduler',
        h('div', { class: 'cr-line' },
          h('b', { text: 'Max-Agent Flow' }),
          pill(flowOn ? 'on (up to 32 agents)' : 'standard (up to 12 agents)', flowOn ? 'ok' : '')),
        h('div', { class: 'cr-sub', text: 'When switched on, the Dispatcher unlocks hardware-scaled agent ceilings (up to 32 total agents), batches local agents sharing the active GPU VRAM model into parallel slots to prevent VRAM ping-pong swaps, routes lightweight tasks to bounded CPU overflow lanes, and pre-warms the next queued model from D:\\ into Hot CPU RAM.' }),
        can ? h('div', { class: 'cr-acts' },
          h('button', { class: flowOn ? '' : 'primary', onclick: () => act(() => pc('/api/crew/ram-cache', { max_agent_flow: !flowOn, ...(flowOn ? {} : { enabled: true }) }), flowOn ? 'Max-Agent Flow switched back to standard' : 'Max-Agent Flow switched on') },
            flowOn ? 'Switch back to standard (12)' : 'Switch on Max-Agent Flow')) : null),
      box('How many jobs may run at once', Object.keys(SLOT).map((k) => {
        const l = o.limits[k];
        return h('div', { class: 'cr-row' },
          h('div', { class: 'cr-line' }, h('b', { text: SLOT[k] }), pill(l.auto ? 'automatic' : l.mine ? 'set by you' : 'config.json', l.auto ? '' : 'ok')),
          h('div', { class: 'cr-sub', text: SLOT_SAYS[k] }),
          h('div', { class: 'cr-step' },
            h('button', { 'aria-label': `One fewer ${SLOT[k]}`, disabled: !can || l.value <= 1 ? true : null, onclick: () => setLimit(k, l.value - 1) }, '−'),
            h('output', { text: String(l.value) }),
            h('button', { 'aria-label': `One more ${SLOT[k]}`, disabled: !can || l.value >= l.max ? true : null, onclick: () => setLimit(k, l.value + 1) }, '+'),
            h('button', { class: 'small', disabled: !can || !l.mine ? true : null, onclick: () => setLimit(k, 'auto') }, 'Auto'),
            h('span', { class: 'cr-sub', text: `${l.active} running now · at most ${l.max}` })),
          h('div', { class: 'cr-sub', text: l.why ? 'Now: ' + l.why : '' }));
      })),
      box('What this does not change',
        h('p', { class: 'cr-sub', text: `The control level (now ${o.control.level}) and control of the real PC (now "${o.control.pc_control}") decide what an agent may touch. The level is set in the Dispatcher's Settings, at the PC or in the phone app over Tailscale; control of the real PC is set at the PC only.` }),
        h('p', { class: 'cr-sub', text: 'How many requests Ollama answers side by side is OLLAMA_NUM_PARALLEL, set at the PC; the local limit can be lowered below it here, not raised above it.' })),
    ];
  }

  /* ---------------------------------------------------------------- models */
  function pin(kind, model) {
    return act(async () => { st.models = await pc('/api/crew/models', { kind, model: model || null }); },
      model ? `${KIND[kind]}: always ${model}` : `${KIND[kind]}: chosen automatically again`);
  }
  async function lookHub(kind) {
    st.hubBusy = kind; paint();
    try { await pc('/api/dispatch/models/hub?kind=' + enc(kind) + '&fresh=1'); } catch (e) { CBM.toast(e.message); }
    st.hubBusy = '';
    await load(true);
  }
  function download(item, kind) {
    ask(`Ask for ${item.name} (${gb(item.size)}) to be downloaded into Ollama? It becomes a job that waits for your approval.`, 'Ask for it',
      () => act(() => pc('/api/dispatch/models/pull', { repo: item.repo, quant: item.quant, why: `Asked for on the Agents page for ${kind} jobs: ${item.why}.` }),
        (t) => `Filed as ${t.id}. Approve it in the Dispatcher.`));
  }
  function ramCacheModelsBox(m) {
    const rc = m.ram_cache;
    if (!rc || !rc.settings) return null;
    const can = m.can_change, s = rc.settings, t1 = rc.tier1_storage || {}, t2 = rc.tier2_hot_ram || {}, t3 = rc.tier3_gpu_vram || {}, stt = rc.stats || {};
    const items = rc.models || [];
    const setRc = (patch, msg) => act(async () => {
      const updated = await pc('/api/crew/ram-cache', patch);
      if (st.models) st.models.ram_cache = updated;
      return updated;
    }, msg);
    return box('D:\\ Storage → Hot CPU RAM Cache → GPU VRAM Execution',
      h('div', { class: 'cr-line' },
        pill(t1.on_d_drive ? `D:\\ Storage (${t1.d_free_gb || '?'} GB free)` : (t1.primary_root || 'Model Storage'), t1.on_d_drive ? 'ok' : 'warn'),
        pill(`Hot CPU RAM: ${t2.pinned_gb || 0} / ${t2.budget_gb || 24} GB`, s.enabled ? 'ok' : ''),
        pill(`GPU VRAM: ${t3.vram_total_gb || '?'} GB (${t3.card || 'GPU'})`, 'ok'),
        stt.last_warm_mb_s ? pill(`Last Warm: ${stt.last_warm_mb_s} MB/s`, '') : null),
      h('p', { class: 'cr-sub', text: 'Models stay stored on D:\\, pin hot in your 64 GB CPU RAM via read-only memory maps (zero disk wait), and execute 100% inside GPU VRAM when working. When a different model cohort waits in line, the finished model can release VRAM while remaining hot in CPU RAM.' }),
      can ? h('div', { class: 'cr-acts' },
        h('button', { class: s.enabled ? '' : 'primary', onclick: () => setRc({ enabled: !s.enabled }, s.enabled ? 'Hot-RAM Cache switched off' : 'Hot-RAM Cache switched on') }, s.enabled ? 'Pause Hot-RAM Cache' : 'Enable Hot-RAM Cache'),
        h('button', { class: 'small primary', onclick: () => setRc({ enabled: true, action: 'warm_auto' }, (r) => `Pinned ${(r.op && r.op.pinned_gb) || t2.pinned_gb} GB in Hot CPU RAM`) }, '⚡ Auto-Warm Top Roster into CPU RAM'),
        h('button', { class: 'small', onclick: () => setRc({ vram_handoff: !s.vram_handoff }, s.vram_handoff ? 'Cohort VRAM auto-evict off' : 'Cohort VRAM auto-evict on') }, s.vram_handoff ? 'VRAM Auto-Handoff: ON' : 'VRAM Auto-Handoff: OFF'),
        t2.pinned_count ? h('button', { class: 'small', onclick: () => setRc({ action: 'unpin_all' }, 'Released all Hot-RAM mappings') }, 'Release All RAM Pins') : null) : null,
      can ? h('div', { class: 'cr-step' },
        h('button', { 'aria-label': '4 GB less Hot RAM budget', disabled: s.budget_gb <= 4 ? true : null, onclick: () => setRc({ budget_gb: Math.max(4, s.budget_gb - 4) }, `Hot CPU RAM budget: ${Math.max(4, s.budget_gb - 4)} GB`) }, '−'),
        h('output', { text: `${s.budget_gb} GB` }),
        h('button', { 'aria-label': '4 GB more Hot RAM budget', disabled: s.budget_gb >= 44 ? true : null, onclick: () => setRc({ budget_gb: Math.min(44, s.budget_gb + 4) }, `Hot CPU RAM budget: ${Math.min(44, s.budget_gb + 4)} GB`) }, '+'),
        h('span', { class: 'cr-sub', text: `Hot CPU RAM budget (${t2.ram_free_gb || '?'} GB currently free of ${t2.ram_total_gb || '?'} GB; reserves >=${t2.min_free_ram_gb || 10} GB free)` })) : null,
      items.slice(0, 18).map((it) => h('div', { class: 'cr-row' },
        h('div', { class: 'cr-line' },
          h('b', { class: 'mono', text: it.name }),
          pill(`${it.size_gb} GB`, ''),
          it.on_d_drive ? pill('D:\\', 'ok') : null,
          it.in_vram ? pill(`🔥 In GPU VRAM (${it.vram_pct}%)`, 'ok') : null,
          it.in_hot_ram ? pill(`📌 Hot CPU RAM${it.mb_per_s ? ' · ' + it.mb_per_s + ' MB/s' : ''}`, 'ok') : (it.warming ? pill('Warming…', 'warn') : null),
          it.fits_vram ? pill(`100% VRAM Fit (≤${it.max_vram_slots || 1} slots)`, '') : pill('Exceeds 16 GB VRAM', 'warn')),
        it.blob_path ? h('div', { class: 'cr-sub mono', text: it.blob_path }) : null,
        can ? h('div', { class: 'cr-acts' },
          it.in_hot_ram
            ? h('button', { class: 'small', onclick: () => setRc({ action: 'unpin', model: it.name }, `Unpinned ${it.name} from CPU RAM`) }, 'Unpin from RAM')
            : h('button', { class: 'small primary', disabled: it.size_gb > s.budget_gb ? true : null, onclick: () => setRc({ enabled: true, action: 'pin', model: it.name }, (r) => `Pinned ${it.name} in Hot CPU RAM (${(r.op && r.op.mb_per_s) || '?'} MB/s)`) }, '📌 Pin in Hot CPU RAM'),
          it.registered_in_ollama && it.fits_vram && !it.in_vram
            ? h('button', { class: 'small', onclick: () => setRc({ action: 'load_vram', model: it.name }, (r) => `Loaded ${it.name} into GPU VRAM in ${(r.op && r.op.vram_load_ms) || '?'} ms`) }, '🚀 Load to GPU VRAM')
            : null,
          it.in_vram
            ? h('button', { class: 'small', onclick: () => setRc({ action: 'evict_vram', model: it.name }, `Evicted ${it.name} from GPU VRAM (kept hot in CPU RAM)`) }, '⤵ Evict VRAM → Keep in RAM')
            : null) : null)));
  }

  function modelScoutBox(m) {
    const ms = m.model_scout;
    if (!ms || !ms.settings) return null;
    const can = m.can_change, s = ms.settings;
    const cands = ms.candidates || {};
    const dossiers = ms.dossiers || [];
    const setMs = (patch, msg) => act(async () => {
      const updated = await pc('/api/crew/model-scout', patch);
      if (st.models) st.models.model_scout = updated;
      return updated;
    }, msg);

    const renderCand = (c, trLabel) => h('div', { class: 'cr-row' },
      h('div', { class: 'cr-line' },
        pill(trLabel, 'ok'),
        h('b', { class: 'mono', text: `${c.repo}:${c.quant}` }),
        pill(`${c.params}B${c.is_moe ? ' MoE (' + c.active_params_b + 'B active)' : ''}`, 'ok'),
        pill(`${c.size_gb} GB · ${c.parallel_vram_slots} VRAM Agent Slots`, ''),
        pill(`Pareto ${c.pareto_score} (${c.pareto_gain >= 0 ? '+' : ''}${c.pareto_gain})`, c.pareto_gain >= s.min_pareto_gain ? 'ok' : '')),
      h('div', { class: 'cr-sub', text: c.why || '' }),
      Object.keys(c.benchmarks || {}).length
        ? h('div', { class: 'cr-sub', text: 'Web Benchmarks: ' + Object.entries(c.benchmarks).map(([k, v]) => `${k}: ${v}%`).join(' · ') })
        : null,
      (c.review_highlights || []).length
        ? h('div', { class: 'cr-sub', text: 'Web Review: "' + c.review_highlights[0].slice(0, 210) + '"' })
        : null,
      can ? h('div', { class: 'cr-acts' },
        h('button', {
          class: 'small primary',
          onclick: () => setMs({ action: 'pull_candidate', repo: c.repo, quant: c.quant, track: c.track, why: c.why },
            (r) => s.auto_pull ? `Auto-pulling ${c.name} onto D:\\ (${r.task && r.task.id})` : `Queued pull ${r.task && r.task.id} for approval`),
        }, s.auto_pull ? '⬇️ Auto-Pull onto D:\\ & Warm RAM' : '⬇️ File Pull Job')) : null);

    return box('Coding & Groundbreaking Research Model Scout (Web Reviews, Max-Params × Max-Agents & Auto-Pull)',
      h('div', { class: 'cr-line' },
        pill(s.auto_pull ? 'Auto-Pull Upgrades: ON' : 'Auto-Pull: Ask First', s.auto_pull ? 'ok' : 'warn'),
        pill(s.share_with_agents ? 'Agent Intelligence Briefings: ON' : 'Agent Briefings: OFF', s.share_with_agents ? 'ok' : ''),
        ms.last_scout_at ? pill(`Last Scouted: ${since(ms.last_scout_at)} ago`, '') : pill('Not scouted yet', 'warn'),
        ms.busy ? pill('Scouting Web & Hugging Face…', 'warn') : null),
      h('p', { class: 'cr-sub', text: 'Scouts Hugging Face + public web reviews/benchmarks for newer Coding (SWE-bench, LiveCodeBench, tool-calling) and Groundbreaking Research (GPQA, AIME, STEM, MoE 30B-A3B) GGUF models that maximize BOTH total parameters and parallel GPU VRAM agent slots on D:\\. Researched strengths & performance dossiers are injected directly into your agents.' }),
      can ? h('div', { class: 'cr-acts' },
        h('button', { class: 'primary', disabled: ms.busy ? true : null, onclick: () => setMs({ action: 'scout_now', fresh_web: true }, (r) => `Scouted web & Hub (${((r.triggered_pulls || []).length)} auto-pull(s) triggered)`) },
          ms.busy ? 'Scouting Web & Hub…' : '🔍 Scout Web Reviews & Check Upgrades Now'),
        h('button', { class: 'small', onclick: () => setMs({ auto_pull: !s.auto_pull }, s.auto_pull ? 'Auto-pull switched to Ask First' : 'Auto-pull switched ON for Coding & Research upgrades') },
          s.auto_pull ? 'Auto-Pull: ON (Click for Ask First)' : 'Switch ON Auto-Pull'),
        h('button', { class: 'small', onclick: () => setMs({ share_with_agents: !s.share_with_agents }, s.share_with_agents ? 'Stopped injecting dossiers into agent briefs' : 'Sharing web model dossiers with all agents') },
          s.share_with_agents ? 'Feed Dossiers to Agents: ON' : 'Feed Dossiers to Agents: OFF')) : null,
      ms.last_error ? h('div', { class: 'cr-sub bad', text: ms.last_error }) : null,
      ((cands.coding || []).length || (cands.frontier_research || []).length)
        ? h('div', {},
            h('div', { class: 'cr-sub', style: 'margin-top:8px;font-weight:700', text: 'Top Pareto-Ranked Upgrades Found on Hugging Face (100% GPU VRAM Fit):' }),
            ...(cands.coding || []).slice(0, 2).map((c) => renderCand(c, '💻 Coding')),
            ...(cands.frontier_research || []).slice(0, 2).map((c) => renderCand(c, '📡 Frontier Research')))
        : h('div', { class: 'cr-sub', text: 'Click "Scout Web Reviews & Check Upgrades Now" to scan Hugging Face & public benchmark reviews for Coding and Frontier Research upgrades.' }),
      dossiers.length
        ? h('details', { style: 'margin-top:8px' },
            h('summary', { text: `Web-Researched Model Intelligence Dossiers Shared With Agents (${dossiers.length})` }),
            dossiers.slice(0, 12).map((d) => {
              const par = d.pareto || {};
              const bStr = Object.entries(d.benchmarks || {}).map(([k, v]) => `${k} ${v}%`).join(' · ');
              return h('div', { class: 'cr-row' },
                h('div', { class: 'cr-line' },
                  h('b', { class: 'mono', text: d.model }),
                  pill(`${par.total_params_b || '?'}B${par.is_moe ? ' MoE' : ''}`, 'ok'),
                  pill(`${par.parallel_vram_slots || 0} VRAM Slots`, ''),
                  pill(`Pareto ${par.pareto_score || 0}`, '')),
                h('div', { class: 'cr-sub', text: 'Strengths: ' + ((d.strengths || []).join('; ') || 'General agentic work') }),
                bStr ? h('div', { class: 'cr-sub', text: 'Benchmarks: ' + bStr }) : null,
                (d.caveats || []).length ? h('div', { class: 'cr-sub', text: 'Agent Hint: ' + d.caveats[0] }) : null,
                (d.review_highlights || []).length ? h('div', { class: 'cr-sub', text: 'Web Review: "' + d.review_highlights[0].slice(0, 200) + '"' }) : null);
            }))
        : null);
  }

  function models() {
    const m = st.models;
    if (!m) return [none('Asking Ollama what is installed…')];
    const can = m.can_change, picks = m.picks || {};
    const out = [can ? null : h('div', { class: 'cr-warn', text: 'Models are chosen at the PC or over Tailscale. Here the choices can be read.' })];
    if (!m.local.available) out.push(h('div', { class: 'cr-warn', text: 'No local model can be used right now: ' + (m.local.why || 'Ollama is not answering') + '.' }));
    if (picks.error) out.push(h('div', { class: 'cr-warn', text: 'The choice could not be worked out: ' + picks.error }));
    const rcBox = ramCacheModelsBox(m);
    if (rcBox) out.push(rcBox);
    const msBox = modelScoutBox(m);
    if (msBox) out.push(msBox);
    out.push(box('How a local model is chosen',
      h('div', { class: 'cr-acts' },
        h('button', { class: m.mode !== 'fixed' ? 'primary' : '', disabled: can ? null : true, onclick: () => act(async () => { st.models = await pc('/api/crew/models', { mode: 'auto' }); }, 'The best installed model for each kind of job') }, 'Best for the job'),
        h('button', { class: m.mode === 'fixed' ? 'primary' : '', disabled: can ? null : true, onclick: () => act(async () => { st.models = await pc('/api/crew/models', { mode: 'fixed' }); }, 'Always the configured local model') }, 'Always the same one')),
      h('p', { class: 'cr-sub', text: 'Best for the job: the highest-scoring installed model for that kind of work that fits on the graphics card. A rule of thumb from names and sizes, not a benchmark.' })));
    out.push(box('Which model does what', m.kinds.map((k) => {
      const p = picks[k] || {}, pinned = m.pins[k];
      const hub = (m.hub.looked[k === 'writing' ? 'general' : k] || {});
      const offers = (hub.items || []).filter((i) => !m.hub.declined.includes(i.repo));
      return h('div', { class: 'cr-row' },
        h('div', { class: 'cr-line' }, h('b', { text: KIND[k] }), h('span', { class: 'mono', text: ' ' + (p.model || 'none') }),
          pinned ? pill(pinned.mine ? 'settled by you' : 'settled in config.json', 'ok') : null, p.fits === false ? pill('does not fit the card', 'bad') : null),
        h('div', { class: 'cr-sub', text: KIND_SAYS[k] + (p.why ? ' Chosen because: ' + p.why + '.' : '') }),
        p.warning ? h('div', { class: 'cr-sub bad', text: p.warning }) : null,
        h('div', { class: 'cr-form' },
          h('select', { class: 'cr-sel', 'aria-label': `Model for ${KIND[k]}`, disabled: can ? null : true, onchange: (e) => pin(k, e.target.value) },
            h('option', { value: '', selected: pinned && pinned.mine ? null : true, text: 'Choose automatically' }),
            m.installed.map((i) => h('option', { value: i.name, selected: pinned && pinned.mine && pinned.model === i.name ? true : null,
              text: `${i.name} (${gb(i.size)}${i.caps.includes('tools') ? '' : ', cannot use tools'})` })))),
        offers.length ? h('div', { class: 'cr-offers' }, h('div', { class: 'cr-sub', text: 'On Hugging Face, would do better:' }),
          offers.slice(0, 3).map((i) => h('div', { class: 'cr-offer' },
            h('span', { class: 'mono', text: i.repo }), h('span', { class: 'cr-sub', text: ` ${gb(i.size)} · ${i.why}` }),
            m.hub.offered[i.repo] ? h('button', { class: 'small', onclick: () => openTask(m.hub.offered[i.repo].task) }, 'Offered: open')
              : h('button', { class: 'small', disabled: can ? null : true, onclick: () => download(i, k) }, 'Download…')))) : null,
        h('div', { class: 'cr-acts' }, h('button', { class: 'small', disabled: st.hubBusy ? true : null, onclick: () => lookHub(k === 'writing' ? 'general' : k) },
          st.hubBusy === (k === 'writing' ? 'general' : k) ? 'Looking…' : hub.at ? 'Look at the Hub again' : 'Look at the Hub'),
          hub.error ? h('span', { class: 'cr-sub bad', text: hub.error }) : hub.at ? h('span', { class: 'cr-sub', text: `looked ${since(hub.at)} ago` + (offers.length ? '' : ': nothing better that fits') }) : null));
    })));
    out.push(box('About downloads',
      h('p', { class: 'cr-sub', text: `A download is a job on the real PC${m.pc_control === 'off' ? ' (control of the PC is switched off, so none can be asked for now)' : ''}. Ollama fetches the model file itself and nothing from it is run. You approve each one in the Dispatcher; an offer the dispatcher makes by itself always waits for you, at every control level.` })));
    return out;
  }

  /* ---------------------------------------------------------------- video */
  function flowBox(f, brief) {
    const running = f.state === 'running';
    return h('div', { class: 'cr-flow' },
      h('div', { class: 'cr-line' }, pill(f.state, tone(f.state)), h('b', { text: f.episode }),
        h('span', { class: 'cr-time', text: running ? 'started ' + since(f.started) + ' ago' : since(f.ended) + ' ago' })),
      h('ol', { class: 'cr-steps' }, f.steps.map((s) => h('li', { class: s.state },
        h('span', { class: 'cr-dot', 'aria-hidden': 'true' }), h('span', { text: s.label }),
        h('span', { class: 'cr-sub', text: ' ' + (s.state === 'waiting' ? 'waiting' : s.state === 'skipped' ? 'not run' : s.detail || s.state) }),
        s.task ? h('button', { class: 'small' + (/^Waiting for approval/.test(s.detail || '') && s.state === 'running' ? ' primary' : ''), onclick: () => openTask(s.task) },
          /^Waiting for approval/.test(s.detail || '') && s.state === 'running' ? 'Review and approve' : 'Open the job') : null))),
      f.error && !brief ? h('div', { class: 'cr-sub bad', text: f.error }) : null,
      running ? h('div', { class: 'cr-acts' }, h('button', { class: 'small danger', onclick: () => ask(`Stop the workflow for ${f.episode}? A job the studio has started is finished by the studio.`, 'Stop it',
        () => act(() => pc('/api/crew/video/stop', { id: f.id }), 'Stopping after this step')) }, 'Stop')) : null);
  }
  async function copy(text, what) {
    try { await navigator.clipboard.writeText(text); CBM.toast(what + ' copied'); return; } catch (e) { /* older WebView: the long way */ }
    const t = h('textarea', { class: 'cr-offscreen', 'aria-hidden': 'true' });
    t.value = text; document.body.append(t); t.select();
    let ok = false;
    try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
    t.remove();
    CBM.toast(ok ? what + ' copied' : 'Could not copy: select the text and copy it by hand');
  }
  function fieldsOut() {
    const f = st.form, out = { title: f.title, titles: f.titles };
    for (const [k] of DRAFT) out[k] = LISTS.includes(k) ? f[k].split(k === 'tags' ? ',' : '\n').map((x) => x.trim()).filter(Boolean) : f[k];
    return out;
  }
  function saveDraft() {
    return act(async () => { await pc('/api/crew/video/draft', { episode: st.episode, fields: fieldsOut() }); st.dirty = false; st.formOf = ''; }, 'Draft saved on the PC');
  }
  function draftBox(v) {
    const f = st.form, d = v.draft, lim = v.limits;
    if (!f) return box('YouTube draft', none('No draft yet for this episode. Run the workflow with "Draft the YouTube package" ticked.'));
    // A counter that follows the typing without the box being drawn again (which would take the keyboard away).
    const tick = {};
    const counter = (key, n, max) => {
      const el = h('span', { class: 'cr-count' + (n > max ? ' bad' : ''), text: `${n} / ${max}` });
      tick[key] = (value) => {
        const len = key === 'tags' ? tagLength(value) : value.length;
        el.textContent = `${len} / ${max}`; el.classList.toggle('bad', len > max);
      };
      return el;
    };
    const edit = (key, value) => { st.form[key] = value; st.dirty = true; };
    const tagLength = (value) => value.split(',').map((x) => x.trim()).filter(Boolean).join(',').length;
    return box('YouTube draft',
      h('div', { class: 'cr-sub', text: (d ? `Drafted by ${d.agent || 'an agent'} ${since(d.at)} ago` + (d.edited ? `, edited ${since(d.edited)} ago` : '') + '. ' : '')
        + 'Check every fact against the video: the agent only knows what was said on camera. Nothing is uploaded from here; copy each part into YouTube Studio yourself.' }),
      d && d.headings === false ? h('div', { class: 'cr-warn', text: 'The agent answered without the headings, so its whole answer is in the description. Sort it by hand, or run the draft step again.' }) : null,
      f.titles.length ? h('div', { class: 'cr-titles', role: 'radiogroup', 'aria-label': 'Suggested titles' }, f.titles.map((t) => h('button', {
        class: 'cr-title' + (t === f.title ? ' on' : ''), role: 'radio', 'aria-checked': t === f.title ? 'true' : 'false', onclick: () => { edit('title', t.slice(0, lim.title)); paint(); } }, t))) : null,
      h('label', { class: 'cr-lab' }, h('span', {}, 'Title ', counter('title', f.title.length, lim.title)),
        h('input', { class: 'cr-in', value: f.title, maxlength: 200, oninput: (e) => { edit('title', e.target.value); tick.title(e.target.value); } })),
      h('div', { class: 'cr-acts' }, h('button', { class: 'small', onclick: () => copy(st.form.title, 'Title') }, 'Copy title')),
      DRAFT.map(([key, label, rows]) => h('div', {},
        h('label', { class: 'cr-lab' }, h('span', {}, label + ' ', key === 'description' ? counter(key, f[key].length, lim.description) : key === 'tags' ? counter(key, tagLength(f[key]), lim.tags) : null,
          key === 'tags' ? h('span', { class: 'cr-sub', text: ' separated by commas' }) : null),
          h('textarea', { class: 'cr-ta', rows, oninput: (e) => { edit(key, e.target.value); if (tick[key]) tick[key](e.target.value); } }, f[key])),
        h('div', { class: 'cr-acts' }, h('button', { class: 'small', onclick: () => copy(st.form[key], label) }, 'Copy ' + label.toLowerCase())))),
      h('div', { class: 'cr-acts' },
        h('button', { class: 'primary', onclick: saveDraft }, 'Save my edits'),
        st.dirty ? h('button', { onclick: () => { st.dirty = false; st.formOf = ''; load(true); } }, 'Discard my edits') : null));
  }
  function accessPick(v) {
    const a = v.access || { choices: [] }, now = a.choices.find((c) => c.key === (st.access || 'read') && !c.off) || a.choices[0];
    if (!now) return null;
    if (st.access && now.key !== st.access) st.access = now.key;
    return h('label', { class: 'cr-lab' }, h('span', { text: 'What the drafting agent may do' }),
      h('select', { class: 'cr-sel', onchange: (e) => { st.access = e.target.value; paint(); } },
        a.choices.map((c) => h('option', { value: c.key, selected: c.key === now.key ? true : null, disabled: c.off ? true : null, text: c.label + (c.off ? ` (${c.off})` : '') }))),
      h('span', { class: 'cr-sub', text: now.text + (now.key === 'read' ? (a.web ? '' : ' The internet is switched off, so it will not search.') + ' If that is too little the agent says so, and you are asked.'
        : now.key === 'machine' ? (a.pc_control === 'auto' ? ' Control of the PC is automatic at your control level, so it starts without asking.' : ' The step waits until you approve the job in the Dispatcher.') : '') }));
  }
  function video() {
    const v = st.video;
    if (!v) return [none('Asking the studio…')];
    const out = [];
    if (!v.studio.online) {
      out.push(h('div', { class: 'cr-warn' }, h('div', {}, h('b', { text: 'Scrapwired Studio is not running.' })),
        h('p', { text: 'The takes and what was said in them are in the studio, so a workflow cannot start until it is up. Drafts made earlier are still here.' }),
        h('div', { class: 'cr-acts' }, h('button', { class: 'primary', onclick: () => CBM.setMode('studio') }, 'Open the Studio tab'))));
      if (v.drafts.length) out.push(box('Drafts on the PC', v.drafts.map((d) => h('div', { class: 'cr-row' },
        h('div', { class: 'cr-line' }, h('b', { text: d.episode }), h('span', { class: 'cr-time', text: since(d.edited || d.at) + ' ago' })),
        h('div', { class: 'cr-sub', text: d.title }),
        h('div', { class: 'cr-acts' }, h('button', { class: 'small', onclick: () => { st.episode = d.episode; st.dirty = false; st.formOf = ''; load(true); } }, 'Open'))))));
      if (st.form) out.push(draftBox(v));
      return out;
    }
    const running = (v.flows || []).find((f) => f.state === 'running');
    const fx = v.facts;
    out.push(box('Episode',
      h('div', { class: 'cr-form' }, h('select', { class: 'cr-sel', 'aria-label': 'Episode', onchange: (e) => { st.episode = e.target.value; st.dirty = false; st.formOf = ''; st.form = null; load(true); } },
        v.episodes.length ? v.episodes.map((e) => h('option', { value: e.name, selected: e.name === v.episode ? true : null, text: e.name + (e.name === v.current ? ' (current)' : '') }))
          : h('option', { value: '', text: 'The studio has no episodes yet' }))),
      fx ? h('div', { class: 'cr-facts' },
        h('div', {}, h('b', { text: String(fx.takes) }), ' takes'), h('div', {}, h('b', { text: String(fx.transcribed) }), ' with a transcript'),
        h('div', {}, h('b', { text: String(fx.clips) }), ' clips in the rough cut'),
        h('div', {}, h('b', { text: fx.seconds ? `${Math.floor(fx.seconds / 60)}:${String(fx.seconds % 60).padStart(2, '0')}` : 'none' }), ' cut length')) : null,
      v.studio.error ? h('div', { class: 'cr-sub bad', text: v.studio.error }) : null));
    out.push(box('Workflow',
      h('div', { class: 'cr-checks' }, v.steps.map((s) => h('label', { class: 'cr-check' },
        h('input', { type: 'checkbox', checked: st.steps.includes(s.key) ? true : null, onchange: (e) => { st.steps = v.steps.map((x) => x.key).filter((k) => (k === s.key ? e.target.checked : st.steps.includes(k))); } }),
        h('span', {}, s.label, h('span', { class: 'cr-sub', text: s.by === 'agent' ? ' · an agent, through the dispatcher' : ' · the studio' }))))),
      h('label', { class: 'cr-lab' }, h('span', { text: 'Anything the agent should know (optional)' }),
        h('input', { class: 'cr-in', value: st.notes, maxlength: 600, placeholder: 'e.g. mention the fuse, keep it under 12 minutes', oninput: (e) => { st.notes = e.target.value; } })),
      h('label', { class: 'cr-lab' }, h('span', { text: 'Who drafts' }),
        h('select', { class: 'cr-sel', onchange: (e) => { st.executor = e.target.value; } },
          [['', 'The dispatcher decides'], ['local', 'A local model (stays on this PC)'], ['claude', 'Claude'], ['gemini', 'Gemini']].map(([val, t]) => h('option', { value: val, selected: st.executor === val ? true : null, text: t })))),
      accessPick(v),
      h('div', { class: 'cr-acts' }, h('button', { class: 'primary', disabled: running || !v.episode || !st.steps.length ? true : null,
        onclick: () => act(() => pc('/api/crew/video/run', { episode: v.episode, steps: st.steps, notes: st.notes, executor: st.executor || undefined, access: st.access || 'read' }), 'Workflow started') },
        running ? 'A workflow is running' : 'Run the workflow')),
      h('p', { class: 'cr-sub', text: 'Rendering the finished 1080p file, and uploading, are not part of this: render from the Studio tab\'s Edit view when the cut is right.' })));
    if ((v.flows || []).length) out.push(box('Runs for this episode', v.flows.map((f) => flowBox(f))));
    out.push(draftBox(v));
    return out;
  }

  /* ---------------------------------------------------------------- assignments: one large job, done in parts */
  const A_STATE = { running: 'working', planned: 'waits for your go-ahead', done: 'finished', open: 'not complete yet', failed: 'failed', stopped: 'stopped' };
  const A_TONE = { running: 'ok', planned: 'warn', done: 'ok', open: 'warn', failed: 'bad', stopped: 'warn' };
  const A_GO = { planned: 'Go ahead', open: 'Give it another round', failed: 'Try again from there', stopped: 'Continue' };
  const money = (n) => '$' + (Number(n) || 0).toFixed(2);
  const aPost = (path, body, done) => act(() => pc('/api/crew/assign/' + path, body), done);
  const flip = (key, now) => { st.aOpen[key] = !now; paint(); };
  function partRow(p) {
    const asks = p.state === 'running' && /^Waiting for approval/.test(p.detail || '');
    const word = p.state === 'waiting' ? (p.detail || (p.after.length ? 'after part ' + p.after.join(', ') : 'next')) : (p.detail || p.state);
    return h('li', { class: p.state },
      h('span', { class: 'cr-dot', 'aria-hidden': 'true' }),
      h('span', {}, h('b', { text: `${p.n}. ${p.label}` }), p.kind === 'plan' || p.kind === 'check' ? '' : ': ' + p.title),
      h('span', { class: 'cr-sub', text: ' ' + word + (p.agent && p.state === 'done' ? ' · ' + p.agent : '') + (p.cost ? ' · ' + money(p.cost) : '') }),
      p.task ? h('button', { class: 'small' + (asks ? ' primary' : ''), onclick: () => openTask(p.task) },
        asks ? 'Review and approve' : p.state === 'done' ? 'Its report' : 'Open the job') : null);
  }
  function assignBox(a, v) {
    const live = a.state === 'running', held = a.state === 'planned';
    const shown = st.aOpen[a.id] !== undefined ? st.aOpen[a.id] : (live || held);
    const told = st.aOpen[a.id + ':r'] !== undefined ? st.aOpen[a.id + ':r'] : a.state === 'done';
    const work = (a.parts || []).filter((p) => p.kind !== 'plan' && p.kind !== 'check');
    const doneN = work.filter((p) => p.state === 'done').length;
    const savable = !a.project && (a.room || (a.space === 'desk' && a.desk_workspace)) && !a.saved && !live && !held;
    const facts = [work.length ? `${doneN} of ${work.length} parts done` : 'not planned yet', `check ${Math.min(a.round, a.rounds)} of at most ${a.rounds}`,
      `${money(a.spent)} of ${money(a.budget)} spent`, a.project ? 'work on ' + a.project : 'something new',
      a.space === 'desk' ? 'built in the desk' : null].filter(Boolean);
    return h('div', { class: 'cr-flow' },
      h('div', { class: 'cr-line' }, pill(A_STATE[a.state] || a.state, A_TONE[a.state]), h('b', { text: a.name }),
        h('span', { class: 'cr-time', text: live ? 'started ' + since(a.started) + ' ago' : a.ended ? since(a.ended) + ' ago' : '' })),
      h('div', { class: 'cr-sub' + (a.state === 'failed' ? ' bad' : ''), text: a.note || '' }),
      h('div', { class: 'cr-sub', text: facts.join(' · ') }),
      (a.open || []).length ? h('div', { class: 'cr-sub', text: 'Still to do: ' + a.open.join('; ') }) : null,
      a.room ? h('div', { class: 'cr-sub' }, 'Where it is: ', h('span', { class: 'mono', text: a.room.work })) : null,
      a.space === 'desk' && a.desk_workspace ? h('div', { class: 'cr-sub' }, 'Where it is: ', h('span', { class: 'mono', text: `/home/agent/spaces/${a.desk_workspace}` }), ' (in the desk)') : null,
      a.saved ? h('div', { class: 'cr-sub' }, `Saved as a project (${a.saved.files} files): `, h('span', { class: 'mono', text: a.saved.path })) : null,
      a.result && told ? h('pre', { class: 'cr-pre', text: a.result }) : null,
      shown ? h('ol', { class: 'cr-steps' }, (a.parts || []).map(partRow)) : null,
      shown && a.planned_by && a.planned_by !== 'the planner' ? h('div', { class: 'cr-sub', text: 'Planned by ' + a.planned_by + '.' }) : null,
      savable && !v.can_save ? h('div', { class: 'cr-sub', text: 'It can be saved as a project of its own at the PC or over Tailscale.' }) : null,
      h('div', { class: 'cr-acts' },
        A_GO[a.state] ? h('button', { class: 'small primary', onclick: () => aPost('continue', { id: a.id }, 'Going on') }, A_GO[a.state]) : null,
        h('button', { class: 'small', onclick: () => flip(a.id, shown) }, shown ? 'Hide the parts' : `Show the ${(a.parts || []).length} parts`),
        a.result ? h('button', { class: 'small', onclick: () => flip(a.id + ':r', told) }, told ? 'Hide the summary' : a.state === 'done' ? 'What was made' : 'What the last check said') : null,
        a.room ? h('button', { class: 'small', onclick: () => CBM.setMode('workroom') }, 'Open the Workroom') : null,
        a.space === 'desk' ? h('button', { class: 'small', onclick: () => { st.tab = 'desk'; paint(); load(true); } }, 'Open the Desk') : null,
        savable && v.can_save ? h('button', { class: 'small', onclick: () => ask(`Copy what was built into a new folder in ${v.save_to}? Nothing is written over a folder that exists, and the ${a.space === 'desk' ? 'desk folder' : 'room'} stays as it is.`, 'Save it',
          () => aPost('save', { id: a.id }, (r) => 'Saved to ' + ((r.saved || {}).path || 'the PC'))) }, 'Save as a project') : null,
        live || held ? h('button', { class: 'small danger', onclick: () => ask(`Stop the assignment "${a.name}"? The part that is running is stopped; what is done is kept, and it can be continued.`, 'Stop it',
          () => aPost('stop', { id: a.id }, 'Stopping')) }, 'Stop') : null,
        !live ? h('button', { class: 'small danger', onclick: () => ask(`Remove "${a.name}" from this list? Its notes are deleted. Its room and anything saved are left alone.`, 'Remove it',
          () => aPost('remove', { id: a.id }, 'Removed')) }, 'Remove') : null));
  }
  function startAssign(v) {
    const f = st.aForm;
    if (f.goal.trim().length < 12) { CBM.toast('Say what you want made or done, in a sentence or more'); return; }
    act(async () => {
      const r = await pc('/api/crew/assign/start', { goal: f.goal, name: f.name || undefined, project: f.project || undefined,
        space: f.space || 'workroom', executor: f.space === 'desk' ? 'local' : (f.executor || undefined),
        rounds: Number(f.rounds), budget: Number(f.budget), hold: !!f.hold });
      st.aForm = { ...f, goal: '', name: '' };
      st.aOpen[r.id] = true;
      return r;
    }, 'The dispatcher has the assignment');
  }
  function assign() {
    const v = st.assign;
    if (!v) return [none('Loading…')];
    const f = st.aForm, lim = v.limits;
    if (!f.rounds) f.rounds = lim.rounds[2];
    if (!f.budget) f.budget = lim.budget[2];
    const items = v.items || [], running = items.filter((a) => a.state === 'running').length, full = running >= lim.running;
    const live = items.filter((a) => a.state === 'running' || a.state === 'planned'), over = items.filter((a) => !live.includes(a));
    const opt = (val, text, now) => h('option', { value: String(val), selected: String(now) === String(val) ? true : null, text });
    const rounds = [];
    for (let n = lim.rounds[0]; n <= lim.rounds[1]; n++) rounds.push(n);
    const gate = v.level >= 1 ? `At your control level (${v.level}) a part that builds starts without asking.`
      : 'At control level 0 each part that builds waits for your approval in the Dispatcher.';
    return [
      box('Give the dispatcher an assignment',
        h('p', { class: 'cr-sub', text: 'Say what you want made or done. The dispatcher plans it, sends agents out for the research, the design, the building, the testing and the write-up, has the result checked against what you asked, and fixes what is missing until the check finds it complete.' }),
        h('label', { class: 'cr-lab' }, h('span', { text: 'What do you want?' }),
          h('textarea', { class: 'cr-ta', rows: 5, maxlength: lim.goal, placeholder: 'e.g. Build a small web app that keeps the parts inventory of my workshop: add, search, a low-stock list. It runs on this PC.',
            oninput: (e) => { f.goal = e.target.value; } }, f.goal)),
        h('label', { class: 'cr-lab' }, h('span', {}, 'A short name ', h('span', { class: 'cr-sub', text: '(optional)' })),
          h('input', { class: 'cr-in', value: f.name, maxlength: lim.name, placeholder: 'e.g. Parts inventory', oninput: (e) => { f.name = e.target.value; } })),
        h('label', { class: 'cr-lab' }, h('span', { text: 'What it works on' }),
          h('select', { class: 'cr-sel', onchange: (e) => { f.project = e.target.value; } },
            opt('', 'Something new, in a space of its own', f.project), (v.projects || []).map((p) => opt(p, 'The project ' + p + ' (on an isolated copy)', f.project)))),
        h('label', { class: 'cr-lab' }, h('span', { text: 'Where it builds and tests' }),
          h('select', { class: 'cr-sel', onchange: (e) => { f.space = e.target.value; if (f.space === 'desk') f.executor = 'local'; paint(); } },
            opt('workroom', 'Windows workroom (sealed copy on this PC)', f.space || 'workroom'),
            h('option', { value: 'desk', selected: f.space === 'desk' ? true : null, disabled: v.desk_ready ? null : true,
              text: v.desk_ready ? 'The Desk (isolated Linux virtual desktop & browser, local models)' : 'The Desk (switch on in Agents → Desk first)' })),
          f.space === 'desk' ? h('span', { class: 'cr-sub', text: 'Runs on local models inside an isolated virtual desktop in the Desk so agents can start servers, launch GUI apps, and test them in Chromium. Nothing on Windows is changed until you Save as a project.' }) : null),
        h('label', { class: 'cr-lab' }, h('span', { text: 'Who does the work' }),
          h('select', { class: 'cr-sel', disabled: f.space === 'desk' ? true : null, onchange: (e) => { f.executor = e.target.value; } },
            [['', 'The dispatcher decides'], ['claude', 'Claude'], ['gemini', 'Gemini'], ['local', 'Local models (stays on this PC)']].map(([val, t]) => opt(val, t, f.space === 'desk' ? 'local' : f.executor)))),
        h('label', { class: 'cr-lab' }, h('span', { text: 'How often it may be checked' }),
          h('select', { class: 'cr-sel', onchange: (e) => { f.rounds = Number(e.target.value); } },
            rounds.map((n) => opt(n, n === 1 ? 'Once: no fixing afterwards' : `${n} times: up to ${n - 1} round${n > 2 ? 's' : ''} of fixes`, f.rounds))),
          h('span', { class: 'cr-sub', text: 'When the last check still finds something missing it stops and tells you what, and you can give it another round.' })),
        h('label', { class: 'cr-lab' }, h('span', { text: 'Spending limit' }),
          h('select', { class: 'cr-sel', onchange: (e) => { f.budget = Number(e.target.value); } },
            [2, 5, 10, 20, 50, 100].filter((n) => n >= lim.budget[0] && n <= lim.budget[1]).map((n) => opt(n, '$' + n, f.budget))),
          h('span', { class: 'cr-sub', text: 'Counted from what Claude reports for each part. Local models cost nothing. At the limit it stops and asks you.' })),
        h('label', { class: 'cr-check' }, h('input', { type: 'checkbox', checked: f.hold ? true : null, onchange: (e) => { f.hold = e.target.checked; } }),
          h('span', { text: 'Show me the plan and wait for my go-ahead before any work starts' })),
        h('div', { class: 'cr-acts' }, h('button', { class: 'primary', disabled: full ? true : null, onclick: () => startAssign(v) },
          full ? `${lim.running} assignments are running` : 'Hand it to the dispatcher')),
        h('p', { class: 'cr-sub', text: 'Each part is an ordinary job. Parts that find things out only read' + (v.web ? ' and search the internet' : ' (the internet is switched off)')
          + '. Parts that build work in a workroom, sealed from the rest of the PC. ' + gate + ' No part is given control of the PC; an agent that needs it says so, and you are asked.' })),
      box('In progress', live.length ? live.map((a) => assignBox(a, v)) : none('No assignment is being worked on.')),
      over.length ? box('Ended', over.map((a) => assignBox(a, v))) : null,
    ];
  }

  /* ---------------------------------------------------------------- practice */
  const P_OUT = { pass: ['passed', 'ok'], fail: ['failed', 'bad'], void: ['not counted', ''] };
  const share = (c) => (c && c[1] ? Math.round(100 * c[0] / c[1]) + '%' : '');
  const outOf = (c) => (c && c[1] ? `${c[0]} of ${c[1]}` : 'none yet');
  function practiceSession(v) {
    const s = v.session, f = st.pForm, lim = v.limits.minutes;
    const pick = (val, text, now) => h('option', { value: String(val), selected: String(now) === String(val) ? true : null, text });
    if (v.running) {
      const left = Math.max(0, Math.round((s.started + s.minutes * 60 - Date.now() / 1000) / 60));
      return box('A session is running',
        h('div', { class: 'cr-line' }, pill('running', 'ok'), h('b', { text: s.note || '' }), h('span', { class: 'cr-time', text: left + ' min left' })),
        h('div', { class: 'cr-sub', text: `${s.done} job${s.done === 1 ? '' : 's'} done, ${s.passed} passed` + (s.void ? `, ${s.void} not counted` : '')
          + ' · ' + (s.model || 'the model the dispatcher picks') }),
        h('div', { class: 'cr-acts' },
          s.now && s.now.task ? h('button', { class: 'small', onclick: () => openTask(s.now.task) }, 'Open the job') : null,
          h('button', { class: 'small danger', disabled: v.can_start ? null : true,
            onclick: () => act(() => pc('/api/crew/practice/stop', {}), 'Stopping') }, 'Stop')));
    }
    if (!f.minutes) f.minutes = lim[2];
    if (!f.kinds) f.kinds = Object.keys(v.kinds).filter((k) => v.kinds[k].jobs && k !== 'research');   // research reaches the internet: only when ticked
    const blocked = !v.can_start ? 'Practice is started at the PC or over Tailscale.'
      : v.level < 1 ? 'At control level 0 every job in the workroom waits for you, so practice does not run. It runs at level 1 and above.' : '';
    return box('Start a session',
      s ? h('div', { class: 'cr-sub', text: `Last session: ${s.done} job${s.done === 1 ? '' : 's'}, ${s.passed} passed. ${s.note || ''}` }) : null,
      h('label', { class: 'cr-lab' }, h('span', { text: 'Which local model practises' }),
        h('select', { class: 'cr-sel', onchange: (e) => { f.model = e.target.value; } },
          pick('', 'The one the dispatcher picks for each job', f.model), (v.models || []).map((m) => pick(m, m, f.model)))),
      h('label', { class: 'cr-lab' }, h('span', { text: 'For how long' }),
        h('select', { class: 'cr-sel', onchange: (e) => { f.minutes = Number(e.target.value); } },
          [15, 30, 60, 120, 240].filter((n) => n >= lim[0] && n <= lim[1]).map((n) => pick(n, n + ' minutes', f.minutes)))),
      h('div', { class: 'cr-lab' }, h('span', { text: 'Kinds of job' }),
        h('div', { class: 'cr-checks' }, Object.keys(v.kinds).map((k) => {
          const kind = v.kinds[k], off = !kind.jobs || (k === 'research' && !v.web);
          return h('label', { class: 'cr-check' },
            h('input', { type: 'checkbox', checked: !off && f.kinds.includes(k) ? true : null, disabled: off ? true : null,
              onchange: (e) => { f.kinds = e.target.checked ? f.kinds.concat(k) : f.kinds.filter((x) => x !== k); } }),
            h('span', {}, kind.label + ' ', h('span', { class: 'cr-sub', text: !kind.jobs ? '(no jobs of this kind yet)'
              : k === 'research' && !v.web ? '(needs the internet switched on)' : k === 'research' ? `(${kind.jobs} question${kind.jobs === 1 ? '' : 's'}; searches the internet, one a minute at most)`
              : `(${kind.jobs} job${kind.jobs === 1 ? '' : 's'}, ${kind.scope === 'workroom' ? 'in a sealed room' : 'reading only'})` })));
        }))),
      h('div', { class: 'cr-acts' }, h('button', { class: 'primary', disabled: blocked || !f.kinds.length ? true : null,
        onclick: () => act(() => pc('/api/crew/practice/start', { model: f.model || undefined, minutes: f.minutes, kinds: f.kinds }), 'Practice has started') }, 'Start practising')),
      h('p', { class: 'cr-sub', text: blocked || 'One job at a time, on a local model, each in a room of its own that is thrown away afterwards. A program checks each result; the agent\'s own report is not believed. Practice waits while a job of yours or an assignment runs, and a practice job that is running then gives way.' }));
  }
  function practice() {
    const v = st.practice;
    if (!v) return [none('Loading…')];
    const kinds = Object.keys(v.kinds).filter((k) => v.kinds[k].jobs);
    const table = v.table.length ? h('div', { class: 'cr-scroll' }, h('table', { class: 'cr-table' },
      h('thead', {}, h('tr', {}, h('th', { text: 'Model' }), kinds.map((k) => h('th', { text: v.kinds[k].label })), h('th', { text: 'All' }), h('th', { text: 'A job takes' }))),
      h('tbody', {}, v.table.map((m) => h('tr', {}, h('th', { text: m.model }),
        kinds.map((k) => { const c = m.kinds[k]; return h('td', {}, c ? [h('b', { text: share(c) }), h('span', { class: 'cr-sub', text: ' ' + outOf(c) })] : h('span', { class: 'cr-sub', text: 'none yet' })); }),
        h('td', {}, h('b', { text: share(m.all) }), h('span', { class: 'cr-sub', text: ' ' + outOf(m.all) })),
        h('td', { text: m.seconds < 90 ? m.seconds + ' s' : Math.round(m.seconds / 60) + ' min' })))))) : none('Nothing has been practised yet.');
    const jobRow = (j) => {
      const cells = Object.keys(j.by_model);
      const flat = cells.some((m) => j.by_model[m][1] >= 3 && (j.by_model[m][0] === 0 || j.by_model[m][0] === j.by_model[m][1]));
      return h('div', { class: 'cr-row' },
        h('div', { class: 'cr-line' }, pill(v.kinds[j.kind].label), h('span', { text: j.title }),
          flat ? h('span', { class: 'cr-sub', text: '(always or never passed by one model: tells little)' }) : null),
        cells.length ? h('div', { class: 'cr-sub', text: cells.map((m) => `${m}: ${outOf(j.by_model[m])}`).join(' · ') }) : null);
    };
    return [
      practiceSession(v),
      box('Passed, by model and kind of job', table,
        v.table.length ? h('p', { class: 'cr-sub', text: `${v.attempts} attempt${v.attempts === 1 ? '' : 's'} counted. A cell with only a few attempts says little: between two models, a difference of 20 points on fewer than about 30 attempts each is within chance.` }) : null),
      box('Latest attempts', v.recent.length ? v.recent.map((r) => h('div', { class: 'cr-row' },
        h('div', { class: 'cr-line' }, pill(P_OUT[r.outcome][0], P_OUT[r.outcome][1]), h('span', { text: r.title }),
          h('span', { class: 'cr-time', text: since(r.at) + ' ago' })),
        h('div', { class: 'cr-sub', text: [r.model || 'no model', r.seconds + ' s', r.why, r.unrun ? 'a step was only written out, never run' : '', r.no_change ? 'it changed no file' : ''].filter(Boolean).join(' · ') }),
        r.task ? h('div', { class: 'cr-acts' }, h('button', { class: 'small', onclick: () => openTask(r.task) }, 'Its report')) : null)) : none('No attempt yet.')),
      box('', h('details', {}, h('summary', { text: `The ${v.jobs.length} practice jobs` }), v.jobs.map(jobRow))),
    ];
  }

  /* ---------------------------------------------------------------- harness (working notes, the Harness² method) */
  const H_OUT = { kept: ['kept', 'ok'], 'not kept': ['not kept', ''], 'passed already': ['passed already', 'ok'], 'no edit': ['no edit', ''], dropped: ['dropped', ''], void: ['not run', 'bad'] };
  const H_RUN = { base: 'as they are', inv: 'how-it-works edit', dom: 'practitioner edit', final: 'composed' };
  const trialSays = (t) => (t ? `Trial: passed ${t.with} of ${t.each} attempts with these notes, ${t.without} of ${t.each} with the notes in use before`
    + (t.held_out ? ', on jobs they were not written from.' : '. There were too few other jobs, so the jobs they were written from are among them.') : '');
  const asksSay = (s) => (s && s.asks ? `, the editor was asked ${s.asks} time${s.asks === 1 ? '' : 's'}`
    + (s.ask_usd ? ` (Claude Code counts that as $${Number(s.ask_usd).toFixed(2)} of your plan)` : '') : '');
  function harnessSession(v) {
    const s = v.session, f = st.hForm, lim = v.limits.minutes;
    const pick = (val, text, now, off) => h('option', { value: String(val), selected: String(now) === String(val) ? true : null, disabled: off ? true : null, text });
    if (v.running) {
      const left = Math.max(0, Math.round((s.started + s.minutes * 60 - Date.now() / 1000) / 60));
      return box('A session is running',
        h('div', { class: 'cr-line' }, pill('running', 'ok'), h('b', { text: s.note || '' }), h('span', { class: 'cr-time', text: left + ' min left' })),
        h('div', { class: 'cr-sub', text: `${s.key} · editor ${s.editor} · ${s.steps} step${s.steps === 1 ? '' : 's'}, ${s.kept} edit${s.kept === 1 ? '' : 's'} kept, ${s.done} run${s.done === 1 ? '' : 's'}${asksSay(s)}` }),
        h('div', { class: 'cr-acts' },
          s.now && s.now.task ? h('button', { class: 'small', onclick: () => openTask(s.now.task) }, 'Open the job') : null,
          h('button', { class: 'small danger', disabled: v.can_start ? null : true,
            onclick: () => act(() => pc('/api/crew/harness/stop', {}), 'Stopping') }, 'Stop')));
    }
    if (!f.minutes) f.minutes = lim[2];
    if (!f.kinds) f.kinds = Object.keys(v.kinds);
    if (!f.who && v.models.length) { const m = v.models.find((x) => !x.off); f.who = m ? m.executor + '|' + m.model : ''; }
    const who = v.models.find((m) => m.executor + '|' + m.model === f.who);
    const blocked = !v.can_start ? 'A session is started at the PC or over Tailscale.'
      : v.level < 1 ? 'At control level 0 every job in the workroom waits for you, so the practice this needs does not run. It runs at level 1 and above.'
        : v.practice_running ? 'A practice session is running. Stop it first.' : '';
    return box('Start a session',
      s ? h('div', { class: 'cr-sub', text: `Last session (${s.key}): ${s.steps} step${s.steps === 1 ? '' : 's'}, ${s.kept} edit${s.kept === 1 ? '' : 's'} kept${asksSay(s)}. ${s.note || ''}` }) : null,
      h('label', { class: 'cr-lab' }, h('span', { text: 'Whose notes are worked on' }),
        h('select', { class: 'cr-sel', onchange: (e) => { f.who = e.target.value; f.editor = ''; paint(); } },
          v.models.map((m) => pick(m.executor + '|' + m.model, m.label + (m.off ? ' (not available now)' : m.costs ? ' · uses your plan' : ''), f.who, m.off)))),
      h('label', { class: 'cr-lab' }, h('span', { text: 'Who edits the notes' }),
        h('select', { class: 'cr-sel', onchange: (e) => { f.editor = e.target.value; } },
          pick('', who && who.executor === 'local' ? 'The same local model' : 'Claude Code', f.editor), v.editors.map((m) => pick(m.id, m.label, f.editor)))),
      h('label', { class: 'cr-lab' }, h('span', { text: 'For how long' }),
        h('select', { class: 'cr-sel', onchange: (e) => { f.minutes = Number(e.target.value); } },
          [30, 60, 90, 120, 240, 480].filter((n) => n >= lim[0] && n <= lim[1]).map((n) => pick(n, n + ' minutes', f.minutes)))),
      h('div', { class: 'cr-lab' }, h('span', { text: 'Kinds of practice job' }),
        h('div', { class: 'cr-checks' }, Object.keys(v.kinds).map((k) => h('label', { class: 'cr-check' },
          h('input', { type: 'checkbox', checked: f.kinds.includes(k) ? true : null,
            onchange: (e) => { f.kinds = e.target.checked ? f.kinds.concat(k) : f.kinds.filter((x) => x !== k); } }),
          h('span', { text: v.kinds[k] }))))),
      who && who.costs ? h('p', { class: 'cr-sub bad', text: 'This model is not on this PC. Every run in the session is a job on your plan with it: about four runs for each practice job that fails, and a trial of several dozen runs if an edit is kept.' }) : null,
      h('div', { class: 'cr-acts' }, h('button', { class: 'primary', disabled: blocked || !f.who || !f.kinds.length ? true : null,
        onclick: () => { const [executor, model] = f.who.split('|'); act(() => pc('/api/crew/harness/start', { executor, model, editor: f.editor || undefined, minutes: f.minutes, kinds: f.kinds }), 'The session has started'); } }, 'Start')),
      h('p', { class: 'cr-sub', text: blocked || 'A practice job is run with the notes as they are. If it fails, an editor proposes two edits from what the run shows, each is tried on the same job, and what held up is composed and run once more. An edit is kept only if the job then passes twice. After a round of all the jobs, the notes are tried against the ones in use and offered to you only if they clearly do better.' }));
  }
  function harness() {
    const v = st.harness;
    if (!v) return [none('Loading…')];
    const offers = v.keys.filter((k) => k.offer);
    const sw = (key, body, done) => act(() => pc('/api/crew/harness/switch', Object.assign({ key }, body)), done);
    const stepRow = (x) => (x.what === 'trial'
      ? h('div', { class: 'cr-row' },
        h('div', { class: 'cr-line' }, pill(x.won ? 'trial won' : 'trial: no gain', x.won ? 'ok' : ''), h('span', { text: x.key }), h('span', { class: 'cr-time', text: since(x.at) + ' ago' })),
        h('div', { class: 'cr-sub', text: trialSays(x) }))
      : h('div', { class: 'cr-row' },
        h('div', { class: 'cr-line' }, pill((H_OUT[x.outcome] || [x.outcome])[0], (H_OUT[x.outcome] || [])[1]), h('span', { text: x.title }), h('span', { class: 'cr-time', text: since(x.at) + ' ago' })),
        h('div', { class: 'cr-sub', text: [x.key, x.runs.map((r) => `${H_RUN[r.label] || r.label}: ${r.outcome === 'pass' ? 'passed' : r.outcome === 'fail' ? 'failed' : 'not counted'}`).join(', '), x.note].filter(Boolean).join(' · ') }),
        (x.edits || []).filter((e) => e.how === 'edited' && e.why.length).map((e) => h('div', { class: 'cr-sub', text: `${e.role === 'compose' ? 'Composer' : 'Editor'}: ${e.why.map((n) => n.change + (n.moment ? ' (from: ' + n.moment + ')' : '')).join('; ')}` })),
        (x.edits || []).filter((e) => e.how === 'refused' && e.wrong).map((e) => h('div', { class: 'cr-sub', text: `An edit from the ${e.role === 'compose' ? 'composer' : 'editor'} was not taken: ${e.wrong}.` })),
        x.runs.length ? h('div', { class: 'cr-acts' }, x.runs.filter((r) => r.task).map((r) => h('button', { class: 'small', onclick: () => openTask(r.task) }, 'Run: ' + (H_RUN[r.label] || r.label)))) : null));
    return [
      offers.length ? box('Notes waiting for your decision', offers.map((k) => h('div', { class: 'cr-row' },
        h('div', { class: 'cr-line' }, pill('offered', 'warn'), h('b', { text: k.key })),
        h('div', { class: 'cr-pre', text: k.offer.text }),
        h('div', { class: 'cr-sub', text: trialSays(k.offer.trial) }),
        h('div', { class: 'cr-acts' },
          h('button', { class: 'primary', disabled: v.can_start ? null : true, onclick: () => sw(k.key, { on: true }, 'These notes now go into that model\'s code jobs') }, 'Switch on'),
          h('button', { class: 'small', disabled: v.can_start ? null : true, onclick: () => sw(k.key, { decline: true }, 'Declined') }, 'Decline')),
        v.can_start ? null : h('div', { class: 'cr-sub', text: 'Notes are switched at the PC or over Tailscale.' })))) : null,
      harnessSession(v),
      box('Notes by model', v.keys.length ? v.keys.map((k) => h('div', { class: 'cr-row' },
        h('div', { class: 'cr-line' }, pill(k.on ? 'in use' : 'none in use', k.on ? 'ok' : ''), h('b', { text: k.key }),
          k.on ? h('span', { class: 'cr-time', text: 'switched on ' + since(k.on.at) + ' ago' }) : null),
        k.on ? h('div', { class: 'cr-pre', text: k.on.text }) : null,
        k.on && k.on.trial ? h('div', { class: 'cr-sub', text: trialSays(k.on.trial) }) : null,
        k.work ? h('details', {}, h('summary', { text: 'Being worked on, not in use' + (k.trial_due ? ' (its trial is next)' : '') }), h('div', { class: 'cr-pre', text: k.work.text || '(empty)' })) : null,
        !k.on && !k.work && k.last_trial && !k.last_trial.won ? h('div', { class: 'cr-sub', text: 'Last trial showed no clear gain, so nothing was offered. ' + trialSays(k.last_trial) }) : null,
        k.on ? h('div', { class: 'cr-acts' }, h('button', { class: 'small danger', disabled: v.can_start ? null : true, onclick: () => sw(k.key, {}, 'Switched off') }, 'Switch off')) : null))
        : none('No notes yet. They come from sessions; none are in any job until you switch them on.')),
      box('Latest steps', v.steps.length ? v.steps.map(stepRow) : none('No step yet.')),
      v.lessons.length ? box('', h('details', {}, h('summary', { text: `Lessons the editors left for later editing (${v.lessons.length})` }),
        v.lessons.map((x) => h('div', { class: 'cr-row' }, h('div', { class: 'cr-line' }, pill(x.confidence || 'lesson'), h('span', { text: 'When ' + x.cue })),
          h('div', { class: 'cr-sub', text: `${x.lesson} · evidence: ${x.evidence} · ${x.key}` }))))) : null,
      h('p', { class: 'cr-sub', text: `This is the method of Harness² (Google Research, 2026) built into the manager: its own program is not installed. Only three parts of plain advice can be edited (how to work, using the tools, things to remember; ${v.limits.caps.local} characters for a local model). The rules of a job are written after the notes by the manager, and no editor can change them.` }),
    ];
  }

  /* ---------------------------------------------------------------- services */
  const SV_STATE = { up: ['running', 'ok'], down: ['not running', 'bad'], restarting: ['restarting', 'warn'] };
  function services() {
    const v = st.services;
    if (!v) return [none('Loading…')];
    const down = v.services.filter((s) => s.state !== 'up'), mine = down.filter((s) => s.can_restart && s.state === 'down');
    const go = (body, done) => act(() => pc('/api/crew/services/restart', body), done);
    const why = v.can_restart ? '' : 'A service is restarted at the PC, or in the phone app with Tailscale on.';
    const row = (s) => {
      const [label, tn] = SV_STATE[s.state] || [s.state, ''];
      return h('div', { class: 'cr-row' },
        h('div', { class: 'cr-line' }, pill(label, tn), h('b', { text: s.name }),
          h('span', { class: 'cr-time', text: s.since ? 'for ' + since(s.since) : '' })),
        h('div', { class: 'cr-sub', text: s.for }),
        s.state === 'down' && s.why ? h('div', { class: 'cr-text', text: s.why.charAt(0).toUpperCase() + s.why.slice(1) + '.' }) : null,
        s.job && s.job.note ? h('div', { class: 'cr-sub', text: (s.job.state === 'failed' ? 'The last restart did not work: ' : '') + s.job.note }) : null,
        s.state === 'down' && !s.can_restart && s.how ? h('div', { class: 'cr-sub', text: s.how }) : null,
        !s.can_restart ? null : h('div', { class: 'cr-acts' },
          s.state === 'down' ? h('button', { class: 'primary', disabled: why ? true : null, onclick: () => go({ key: s.key }, `Restarting ${s.name}`) }, 'Restart it')
            : s.state === 'restarting' ? h('button', { class: 'small', disabled: true }, 'Restarting…')
              : s.only_down ? null : h('button', { class: 'small', disabled: why ? true : null,
                onclick: () => ask(`${s.name} is answering. Restart it anyway? Whatever uses it right now is cut off for a moment.`, 'Restart it',
                  () => go({ key: s.key, force: true }, `Restarting ${s.name}`)) }, 'Restart it anyway')));
    };
    return [
      down.length ? h('div', { class: 'cr-warn' }, h('b', { text: `${down.length} of ${v.services.length} are not running. ` }),
        mine.length > 1 ? h('button', { class: 'small', disabled: why ? true : null, onclick: () => go({ all: true }, 'Restarting what is down') }, `Restart all ${mine.length} that can be`) : null,
        why ? h('div', { class: 'cr-sub', text: why }) : null)
        : h('div', { class: 'cr-none', text: 'Everything the dispatcher and its agents stand on is answering.' }),
      box('Services', v.services.map(row),
        h('p', { class: 'cr-sub', text: `Checked every half minute, and before a job starts. A job that cannot run without a service that is down waits for it, for up to ${Math.round(v.hold_s / 60)} minutes, and starts by itself when it is back. A restart is the service's own start-up, run again: a port is never taken from another program, and nothing here needs administrator rights.` })),
      box('Your own switches', v.features.map((f) => h('div', { class: 'cr-row' },
        h('div', { class: 'cr-line' }, pill(f.on ? 'on' : 'off', f.on ? 'ok' : 'warn'), h('b', { text: f.name })),
        h('div', { class: 'cr-sub', text: f.text + ' Switched under ' + f.where }))),
        h('p', { class: 'cr-sub', text: 'These are yours to switch. No agent can change one, and the dispatcher cannot either.' })),
    ];
  }

  /* ---------------------------------------------------------------- schedules */
  const EVERY = [[10, '10 minutes'], [15, '15 minutes'], [30, '30 minutes'], [60, 'hour'], [120, '2 hours'], [180, '3 hours'],
    [360, '6 hours'], [720, '12 hours'], [1440, 'day']];
  const S_RUN = { running: ['running', 'ok'], waiting: ['waiting for your approval', 'warn'], done: ['done', 'ok'], failed: ['failed', 'bad'],
    cancelled: ['stopped', 'warn'], denied: ['denied', 'bad'], lost: ['lost', 'bad'] };
  const S_ACCESS = { read: 'Read and research only: it changes nothing', workroom: 'Work in a room of its own, kept from run to run' };
  const S_AGENT = { local: 'A local model on this PC', auto: 'Whichever agent the dispatcher picks (Claude and Gemini cost money)' };
  const clock = (ts) => (ts ? new Date(ts * 1000).toLocaleString([], { weekday: 'short', hour: '2-digit', minute: '2-digit' }) : '');
  const opt = (val, text, now) => h('option', { value: String(val), selected: String(now) === String(val) ? true : null, text });
  const check = (on, text, fn, off) => h('label', { class: 'cr-check' },
    h('input', { type: 'checkbox', checked: on ? true : null, disabled: off ? true : null, onchange: (e) => fn(e.target.checked) }), h('span', { text }));
  function blankSchedule(v) {
    return { id: '', name: '', brief: '', type: 'every', minutes: 60, from: '', to: '', times: '08:00', days: [0, 1, 2, 3, 4, 5, 6], access: 'read',
      agent: 'local', model: '', per_day: v.limits.per_day[2], budget_day: v.limits.budget_day[2], carry: true, web: true, tell: false };
  }
  function editSchedule(s) {
    const w = s.when;
    st.sForm = { id: s.id, name: s.name, brief: s.brief, type: w.type, minutes: w.minutes || 60, from: w.from || '', to: w.to || '',
      times: (w.times || ['08:00']).join(', '), days: w.days.slice(), access: s.access, agent: s.agent, model: s.model || '', per_day: s.per_day,
      budget_day: s.budget_day, carry: s.carry, web: s.web, tell: s.tell };
    paint();
  }
  function scheduleBody(f) {
    const when = f.type === 'at' ? { type: 'at', times: f.times.split(/[,;\s]+/).filter(Boolean), days: f.days }
      : { type: 'every', minutes: f.minutes, days: f.days, ...(f.from && f.to ? { from: f.from, to: f.to } : {}) };
    return { ...(f.id ? { id: f.id } : {}), name: f.name, brief: f.brief, when, access: f.access, agent: f.agent, model: f.agent === 'local' ? f.model : '',
      per_day: f.per_day, budget_day: f.budget_day, carry: f.carry, web: f.web, tell: f.tell };
  }
  function scheduleForm(v) {
    if (!st.sForm) st.sForm = blankSchedule(v);
    const f = st.sForm, lim = v.limits, set = (k, val, again) => { f[k] = val; if (again) paint(); };
    const save = () => act(async () => { await pc('/api/crew/schedule/save', scheduleBody(f)); st.sForm = null; }, f.id ? 'Changed' : 'The schedule is made');
    const why = !v.can_change ? 'A schedule is made and changed at the PC or over Tailscale.' : '';
    return box(f.id ? 'Change this schedule' : 'A new schedule',
      h('label', { class: 'cr-lab' }, h('span', { text: 'Name' }),
        h('input', { class: 'cr-in', value: f.name, maxlength: lim.name, placeholder: 'e.g. Armor 8 Pro watch', oninput: (e) => set('name', e.target.value) })),
      h('label', { class: 'cr-lab' }, h('span', { text: 'What the agent does each time' }),
        h('textarea', { class: 'cr-ta', rows: 4, maxlength: lim.brief[1], placeholder: 'e.g. Search for what is new about the Ulefone Armor 8 Pro: firmware, known faults, prices. Say what changed since last time.',
          oninput: (e) => set('brief', e.target.value) }, f.brief)),
      h('label', { class: 'cr-lab' }, h('span', { text: 'When' }),
        h('select', { class: 'cr-sel', onchange: (e) => set('type', e.target.value, true) },
          opt('every', 'Every so often: it keeps going', f.type), opt('at', 'At set times of day', f.type))),
      f.type === 'every' ? [
        h('label', { class: 'cr-lab' }, h('span', { text: 'Every' }),
          h('select', { class: 'cr-sel', onchange: (e) => set('minutes', Number(e.target.value)) },
            EVERY.filter(([m]) => m >= lim.every[0] && m <= lim.every[1]).map(([m, text]) => opt(m, text, f.minutes)))),
        h('div', { class: 'cr-lab' }, h('span', {}, 'Only between ', h('span', { class: 'cr-sub', text: '(leave both empty for all day and night)' })),
          h('div', { class: 'cr-line' },
            h('input', { class: 'cr-in', type: 'time', value: f.from, 'aria-label': 'From', onchange: (e) => set('from', e.target.value) }), h('span', { text: 'and' }),
            h('input', { class: 'cr-in', type: 'time', value: f.to, 'aria-label': 'To', onchange: (e) => set('to', e.target.value) }))),
      ] : h('label', { class: 'cr-lab' }, h('span', {}, 'Times of day ', h('span', { class: 'cr-sub', text: `(up to ${lim.times}, as 07:30, 18:00)` })),
        h('input', { class: 'cr-in', value: f.times, maxlength: 60, placeholder: '07:30, 18:00', oninput: (e) => set('times', e.target.value) })),
      h('div', { class: 'cr-lab' }, h('span', { text: 'On these days' }),
        h('div', { class: 'cr-line' }, v.days.map((d, i) => check(f.days.includes(i), d.slice(0, 3), (on) => set('days', on ? f.days.concat(i).sort() : f.days.filter((x) => x !== i)))))),
      h('label', { class: 'cr-lab' }, h('span', { text: 'What it may do' }),
        h('select', { class: 'cr-sel', onchange: (e) => set('access', e.target.value) }, Object.keys(v.access).map((a) => opt(a, S_ACCESS[a] || v.access[a], f.access)))),
      h('label', { class: 'cr-lab' }, h('span', { text: 'Who does it' }),
        h('select', { class: 'cr-sel', onchange: (e) => set('agent', e.target.value, true) }, Object.keys(v.agents).map((a) => opt(a, S_AGENT[a] || v.agents[a], f.agent)))),
      f.agent === 'local' ? h('label', { class: 'cr-lab' }, h('span', { text: 'Which local model' }),
        h('select', { class: 'cr-sel', onchange: (e) => set('model', e.target.value) },
          opt('', 'The one the dispatcher picks', f.model), (v.models || []).map((m) => opt(m, m, f.model))))
        : h('label', { class: 'cr-lab' }, h('span', {}, 'Spend at most, a day ', h('span', { class: 'cr-sub', text: '(US dollars; when it is reached the runs are skipped until tomorrow)' })),
          h('input', { class: 'cr-in', type: 'number', min: lim.budget_day[0], max: lim.budget_day[1], step: 0.5, value: f.budget_day,
            oninput: (e) => set('budget_day', Number(e.target.value)) })),
      h('label', { class: 'cr-lab' }, h('span', { text: 'Runs a day, at most' }),
        h('input', { class: 'cr-in', type: 'number', min: lim.per_day[0], max: lim.per_day[1], step: 1, value: f.per_day,
          oninput: (e) => set('per_day', Math.round(Number(e.target.value))) })),
      h('div', { class: 'cr-checks' },
        check(f.carry, 'Hand each run the notes of the runs before it, so it can say what is new', (on) => set('carry', on)),
        check(f.web, 'It needs the internet (a run is skipped while the internet is switched off)', (on) => set('web', on)),
        check(f.tell, 'Tell me each result: said aloud and put into the conversation', (on) => set('tell', on))),
      h('div', { class: 'cr-acts' },
        h('button', { class: 'primary', disabled: why ? true : null, onclick: save }, f.id ? 'Save the change' : 'Make the schedule'),
        f.id ? h('button', { onclick: () => { st.sForm = null; paint(); } }, 'Leave it as it was') : null),
      h('p', { class: 'cr-sub', text: why || 'Each run is one ordinary job: it takes a slot, passes the same approvals and is in the audit log. A schedule never acts on the real PC. A run is not started while the one before it is still going, and a run that was due while the manager was off is not made up for.'
        + (v.level < 1 ? ' At control level 0 a run that works in a room waits for your approval each time.' : '')
        + (v.web ? '' : ' The internet is switched off for agents right now.') }));
  }
  function scheduleRow(s, v) {
    const last = s.runs[0], shown = st.sOpen[s.id];
    const go = (path, body, done) => act(() => pc('/api/crew/schedule/' + path, { id: s.id, ...body }), done);
    const off = v.can_change ? null : true;
    const run = (r, whole) => {
      const [label, tn] = S_RUN[r.state] || [r.state, ''];
      return h('div', { class: 'cr-row' },
        h('div', { class: 'cr-line' }, pill(label, tn), r.new === true ? pill('something new', 'ok') : r.new === false ? pill('nothing new') : null,
          h('span', { class: 'cr-time', text: clock(r.at) })),
        r.result ? h('div', { class: 'cr-text', text: whole ? r.result : r.result.slice(0, 400) + (r.result.length > 400 ? '…' : '') }) : null,
        h('div', { class: 'cr-sub', text: [r.agent, r.seconds ? r.seconds + ' s' : '', r.cost ? '$' + Number(r.cost).toFixed(2) : '', r.why].filter(Boolean).join(' · ') }),
        r.task ? h('div', { class: 'cr-acts' }, h('button', { class: 'small', onclick: () => openTask(r.task) }, r.state === 'waiting' ? 'Review and approve' : 'Open the job')) : null);
    };
    return h('div', { class: 'cr-row' },
      h('div', { class: 'cr-line' }, pill(s.on ? 'on' : 'off', s.on ? 'ok' : 'warn'), h('b', { text: s.name }), s.live ? pill('running now', 'ok') : null,
        h('span', { class: 'cr-time', text: s.on && s.next_at ? 'next ' + clock(s.next_at) : '' })),
      h('div', { class: 'cr-sub', text: [s.when_words, s.access === 'workroom' ? 'works in its own room' : 'reads only',
        s.agent === 'local' ? (s.model || 'a local model') : 'any agent, up to $' + Number(s.budget_day).toFixed(2) + ' a day',
        `${s.count} run${s.count === 1 ? '' : 's'}` + (s.skipped ? `, ${s.skipped} skipped` : ''), s.tell ? 'tells you' : ''].filter(Boolean).join(' · ') }),
      h('div', { class: 'cr-text', text: s.brief }),
      s.note ? h('div', { class: 'cr-sub', text: s.note }) : null,
      last ? run(last, true) : null,
      shown ? s.runs.slice(1).map((r) => run(r, false)) : null,
      h('div', { class: 'cr-acts' },
        h('button', { class: 'small', disabled: off || s.live ? true : null, onclick: () => go('run', {}, 'Started') }, 'Run it now'),
        h('button', { class: 'small', disabled: off, onclick: () => go('switch', { on: !s.on }, s.on ? 'Switched off' : 'Switched on') }, s.on ? 'Switch it off' : 'Switch it on'),
        h('button', { class: 'small', disabled: off, onclick: () => editSchedule(s) }, 'Change'),
        s.runs.length > 1 ? h('button', { class: 'small', onclick: () => { st.sOpen[s.id] = !shown; paint(); } }, shown ? 'Hide earlier runs' : `Earlier runs (${s.runs.length - 1})`) : null,
        h('button', { class: 'small danger', disabled: off, onclick: () => ask(`Remove the schedule "${s.name}"? Its notes from earlier runs go with it, and a run that is going is stopped.`, 'Remove it',
          () => go('remove', {}, 'Removed')) }, 'Remove')));
  }
  function schedule() {
    const v = st.schedule;
    if (!v) return [none('Loading…')];
    return [
      box('Schedules', v.items.length ? v.items.map((s) => scheduleRow(s, v)) : none('No schedule yet. Make one below: research that keeps going every so often, or a job at set times of day.')),
      v.items.length >= v.limits.max && !(st.sForm && st.sForm.id) ? none(`There are ${v.limits.max} schedules, which is the most there can be.`) : scheduleForm(v),
    ];
  }

  /* ---------------------------------------------------------------- social sites */
  const SO_LAST = { read: 'read', 'sign-in': 'asked to sign in', 'asked for a person': 'asked whether a person is there', 'led away': 'led to another site', failed: 'the browser failed' };
  function social() {
    const v = st.social;
    if (!v) return [none('Loading…')];
    const web = !!(st.ov && st.ov.control && st.ov.control.web), can = v.can_change;
    const send = (body, done) => act(() => pc('/api/crew/social', body), done);
    const flip = () => (v.on ? send({ on: false }, 'Social sites are off for agents')
      : ask('Switch social sites on for local agents? They will be able to search and read the sites you tick below, in a Chrome of their own, as whoever you sign in there. They can only read. A site\'s rules may not allow reading by a program, and a site can limit an account it thinks is run by one.',
        'Switch it on', () => send({ on: true }, 'Social sites are on')));
    const site = (s) => h('div', { class: 'cr-row' },
      h('div', { class: 'cr-line' }, pill(s.on ? 'on' : 'off', s.on && v.on ? 'ok' : ''), h('b', { text: s.name }),
        s.paused_min ? pill(`left alone for ${s.paused_min} min`, 'warn') : null,
        h('span', { class: 'cr-time', text: s.today ? `${s.today} page${s.today === 1 ? '' : 's'} today` : '' })),
      s.last ? h('div', { class: 'cr-sub', text: `Last page ${since(s.last.at)} ago: ${SO_LAST[s.last.outcome] || s.last.outcome}.`
        + (s.last.outcome === 'sign-in' ? ' Open it and sign in, if you want agents to read it.' : '')
        + (s.last.outcome === 'asked for a person' ? ' Nothing was done about that. You can open the site and answer it yourself.' : '') }) : null,
      can ? h('div', { class: 'cr-acts' },
        h('button', { class: 'small', onclick: () => send({ site: s.key, site_on: !s.on }, s.on ? `${s.name} is off` : `${s.name} is on`) }, s.on ? 'Switch it off' : 'Switch it on'),
        h('button', { class: 'small', disabled: v.chrome ? null : true, onclick: () => act(() => pc('/api/crew/social/signin', { site: s.key }), 'Opened in the agents\' Chrome. Sign in there yourself.') }, 'Open it to sign in')) : null);
    return [
      box('Social sites, read in the agents\' own Chrome',
        h('div', { class: 'cr-row' },
          h('div', { class: 'cr-line' }, h('b', { text: 'Reading social sites' }), pill(v.on ? 'on' : 'off', v.on ? 'ok' : 'warn'), v.window ? pill('its window is open') : null),
          h('div', { class: 'cr-sub', text: 'A second Google Chrome with a profile of its own: none of your own Chrome\'s sign-ins, history or passwords are in it. You sign in there yourself to the sites you choose; nothing here ever types a password. Local agents then get two tools, search a site and read a page, and nothing else: they cannot post, like, follow, message or change anything.' }),
          !v.chrome ? h('div', { class: 'cr-warn', text: 'Google Chrome was not found on this PC.' }) : null,
          v.on && !web ? h('div', { class: 'cr-warn', text: 'The internet is switched off for agents (Overview), so these tools are not handed out right now.' }) : null,
          can ? h('div', { class: 'cr-acts' }, h('button', { class: 'small', onclick: flip }, v.on ? 'Switch it off' : 'Switch it on'),
            v.window ? h('button', { class: 'small', onclick: () => act(() => pc('/api/crew/social/close', {}), 'Closed') }, 'Close its window') : null)
            : h('div', { class: 'cr-sub', text: 'Switched on and off, and signed in to, at the PC.' }))),
      box('Sites', v.sites.map(site)),
      box('How fast it reads',
        h('label', { class: 'cr-lab' }, h('span', { text: 'Wait between two pages of one site' }),
          h('select', { class: 'cr-sel', disabled: can ? null : true, onchange: (e) => send({ gap_s: Number(e.target.value) }, 'Saved') },
            [4, 8, 15, 30, 60, 120].filter((n) => n >= v.limits.gap_s[0] && n <= v.limits.gap_s[1]).concat([4, 8, 15, 30, 60, 120].includes(v.gap_s) ? [] : [v.gap_s]).sort((a, b) => a - b)
              .map((n) => opt(n, n + ' seconds', v.gap_s)))),
        h('label', { class: 'cr-lab' }, h('span', { text: 'Pages of one site in a day, at most' }),
          h('select', { class: 'cr-sel', disabled: can ? null : true, onchange: (e) => send({ per_day: Number(e.target.value) }, 'Saved') },
            [20, 60, 120, 300, 600].filter((n) => n <= v.limits.per_day[1]).concat([20, 60, 120, 300, 600].includes(v.per_day) ? [] : [v.per_day]).sort((a, b) => a - b)
              .map((n) => opt(n, String(n), v.per_day)))),
        h('p', { class: 'cr-sub', text: 'Only local models get these tools, so what a signed-in page shows stays on this PC. Messages, notifications, settings, account and sign-in pages are never opened. A site that asks whether a person is there is left alone for half an hour; nothing here tries to get past such a check. Every page that is opened is in the audit log.' })),
    ];
  }

  /* ---------------------------------------------------------------- the desk (the agents' own machine) */
  const D_TOOL = { desk_run: 'ran a command', desk_read_file: 'read a file', desk_write_file: 'wrote a file', desk_browser: 'used the browser',
    desk_screen: 'used the screen', desk_transfer: 'copied files', desk_install: 'asked for a program' };
  const D_KEYS = [['Return', 'Enter'], ['Tab', 'Tab'], ['Escape', 'Esc'], ['BackSpace', 'Backspace'], ['Page_Down', 'Page down'], ['Page_Up', 'Page up'],
    ['alt+Left', 'Back'], ['ctrl+a', 'Select all'], ['ctrl+w', 'Close tab']];
  const D_KEYMAP = { Enter: 'Return', Backspace: 'BackSpace', Escape: 'Escape', Tab: 'Tab', Delete: 'Delete',
    ArrowUp: 'Up', ArrowDown: 'Down', ArrowLeft: 'Left', ArrowRight: 'Right', Home: 'Home', End: 'End',
    PageUp: 'Page_Up', PageDown: 'Page_Down', ' ': 'space' };
  function stopDeskStream() {
    if (st.dStreamUrl && st.dImg) st.dImg.removeAttribute('src');
    st.dStreamUrl = '';
  }
  function imgXY(e) {
    const r = st.dImg.getBoundingClientRect();
    if (!r.width || !r.height) return null;
    const s = (st.dShot && st.dShot.size) || [st.dImg.naturalWidth || 1280, st.dImg.naturalHeight || 800];
    return [Math.max(0, Math.round(((e.clientX - r.left) * s[0]) / r.width)),
      Math.max(0, Math.round(((e.clientY - r.top) * s[1]) / r.height))];
  }
  async function deskLook(force) {
    const v = st.desk;
    if (st.tab !== 'desk' || !v || !v.running || !v.can_change) { st.dShot = null; stopDeskStream(); return; }
    if (st.dLive && !force && st.dShot && st.dShot.slot === st.dSlot && !st.dShot.error) return;
    if (st.dBusy) return;
    st.dBusy = true;
    try {
      const slot = st.dSlot || 1;
      const r = await pc('/api/crew/desk/screen?slot=' + enc(slot));
      st.dShot = r.running && r.picture ? r : (r.error ? { error: r.error, slot } : null);
      if (st.dShot && st.dShot.picture) {
        st.dShot.src = `data:image/${r.fmt === 'png' ? 'png' : 'jpeg'};base64,${r.picture}`;
        if (st.dImg && !st.dLive) st.dImg.src = st.dShot.src;
      }
    } catch (e) { st.dShot = { error: e.message, slot: st.dSlot }; }
    st.dBusy = false;
  }
  async function deskTouch(body, wait) {
    try {
      await pc('/api/crew/desk/touch', { slot: st.dSlot || 1, ...body });
      if (!st.dLive) {
        await new Promise((ok) => setTimeout(ok, wait || 400));
        await deskLook(true);
        paint(true);
      }
    } catch (e) { CBM.toast(e instanceof NotHere ? 'That is not available over this route' : e.message); }
  }
  function deskScreen(v) {
    const f = st.dForm, shot = st.dShot;
    const sessions = v.sessions || [];
    const bySlot = {};
    sessions.forEach((s) => { bySlot[s.slot] = s; });
    const maxSlot = Math.max(v.slots || 1, ...sessions.map((s) => s.slot), st.dSlot || 1);
    if (st.dSlot > maxSlot) st.dSlot = 1;
    if (!st.dImg) {
      st.dImg = h('img', { class: 'cr-desk', tabindex: '0', alt: 'Virtual desktop screen. Click to focus for keyboard, right-click, drag, or scroll.' });
      st.dImg.addEventListener('mousedown', (e) => {
        if (e.button !== 0) return;
        st.dImg.focus();
        const pt = imgXY(e);
        if (pt) st.dDrag = { x: pt[0], y: pt[1], dragged: false };
      });
      st.dImg.addEventListener('mouseup', (e) => {
        if (e.button !== 0 || !st.dDrag) return;
        const pt = imgXY(e), d = st.dDrag;
        st.dDrag = null;
        if (pt && Math.hypot(pt[0] - d.x, pt[1] - d.y) > 8) {
          st.dDrag = { dragged: true };
          deskTouch({ drag: [d.x, d.y, pt[0], pt[1]] });
        }
      });
      st.dImg.addEventListener('click', (e) => {
        if (st.dDrag && st.dDrag.dragged) { st.dDrag = null; return; }
        st.dImg.focus();
        const pt = imgXY(e);
        if (pt) deskTouch({ click: pt });
      });
      st.dImg.addEventListener('dblclick', (e) => {
        const pt = imgXY(e);
        if (pt) deskTouch({ click: pt, double: true });
      });
      st.dImg.addEventListener('contextmenu', (e) => {
        e.preventDefault();
        const pt = imgXY(e);
        if (pt) deskTouch({ click: pt, button: 3 });
      });
      st.dImg.addEventListener('wheel', (e) => {
        e.preventDefault();
        deskTouch({ scroll: e.deltaY > 0 ? -3 : 3 });
      }, { passive: false });
      st.dImg.addEventListener('keydown', (e) => {
        if (e.key === 'Shift' || e.key === 'Control' || e.key === 'Alt' || e.key === 'Meta') return;
        e.preventDefault();
        if (e.ctrlKey || e.altKey) {
          const k = D_KEYMAP[e.key] || (e.key.length === 1 ? e.key.toLowerCase() : e.key);
          const pref = (e.ctrlKey ? 'ctrl+' : '') + (e.altKey ? 'alt+' : '');
          deskTouch({ keys: pref + k });
        } else if (D_KEYMAP[e.key]) {
          deskTouch({ keys: D_KEYMAP[e.key] });
        } else if (e.key.length === 1) {
          deskTouch({ text: e.key });
        }
      });
      st.dImg.addEventListener('error', () => {
        if (st.dLive) { st.dLive = false; stopDeskStream(); deskLook(true).then(() => paint(true)); }
      });
    }
    const wantStream = st.dLive ? `/api/crew/desk/stream?slot=${enc(st.dSlot || 1)}` : '';
    if (st.dLive) {
      if (st.dStreamUrl !== wantStream) { st.dStreamUrl = wantStream; st.dImg.src = wantStream; }
    } else {
      stopDeskStream();
      if (shot && shot.src && st.dImg.getAttribute('src') !== shot.src) st.dImg.src = shot.src;
    }
    const pickSlot = (n) => {
      st.dSlot = n;
      st.dShot = null;
      stopDeskStream();
      paint();
      deskLook(true).then(() => paint(true));
    };
    const slotBtns = [];
    for (let n = 1; n <= maxSlot; n++) {
      const s = bySlot[n];
      const lbl = n === 1 ? (s ? `:1 · ${s.workspace || s.task}` : ':1 Primary') : (s ? `:${n} · ${s.workspace || s.task}` : `:${n} Idle`);
      slotBtns.push(h('button', { class: 'cr-chip' + (st.dSlot === n ? ' on' : ''), onclick: () => pickSlot(n) }, lbl));
    }
    const curSess = bySlot[st.dSlot];
    const send = () => { const t = f.text; if (!t) return; f.text = ''; deskTouch({ text: t }); paint(); };
    const go = () => { const u = f.url.trim(); if (!u) return; f.url = ''; deskTouch({ url: u }, 1500); paint(); };
    return box(`Virtual desktop :${st.dSlot}` + (curSess ? ` (${curSess.workspace || curSess.task})` : ''),
      h('div', { class: 'cr-slots' }, slotBtns,
        h('button', { class: 'small', onclick: () => { st.dLive = !st.dLive; if (!st.dLive) { stopDeskStream(); deskLook(true); } paint(); } },
          st.dLive ? 'Pause live stream' : 'Resume live stream'),
        !st.dLive ? h('button', { class: 'small', onclick: () => deskLook(true).then(() => paint(true)) }, 'Refresh picture') : null,
        curSess ? h('button', { class: 'small', onclick: () => openTask(curSess.task) }, 'Open its job') : null),
      st.dLive || (shot && shot.picture) ? st.dImg : none(shot && shot.error ? 'The screen could not be read: ' + shot.error : 'Waiting for the first picture…'),
      h('div', { class: 'cr-sub', text: (shot && shot.size ? `${shot.size[0]} by ${shot.size[1]}. ` : '')
        + (shot && (shot.windows || []).length ? 'Windows: ' + shot.windows.map((w) => w.title).join(' · ') + '. ' : '')
        + 'Click the screen to focus it for direct keyboard typing, right-click, drag, or scroll.' }),
      h('div', { class: 'cr-form' },
        h('input', { class: 'cr-in cr-grow', value: f.url, placeholder: 'Open a page in its browser: https://… or http://127.0.0.1:PORT', 'aria-label': 'Address to open in the desk\'s browser',
          oninput: (e) => { f.url = e.target.value; }, onkeydown: (e) => { if (e.key === 'Enter') go(); } }),
        h('button', { class: 'small', onclick: go }, 'Open')),
      h('div', { class: 'cr-form' },
        h('input', { class: 'cr-in cr-grow', type: f.hide ? 'password' : 'text', autocomplete: 'new-password', value: f.text, placeholder: 'Type into the desk (what you type is not logged)', 'aria-label': 'Text to type into the desk',
          oninput: (e) => { f.text = e.target.value; }, onkeydown: (e) => { if (e.key === 'Enter') send(); } }),
        h('button', { class: 'small', onclick: send }, 'Type it')),
      check(f.hide, 'Hide what I type here', (on) => { f.hide = on; paint(); }),
      h('div', { class: 'cr-acts' }, D_KEYS.map(([keys, label]) => h('button', { class: 'small', onclick: () => deskTouch({ keys }) }, label))),
      h('p', { class: 'cr-sub bad', text: 'Whatever you sign in to in slot :1\'s browser is the agents\' to use from then on: a job on :1 can act on that site as you. Sign in there only to accounts you mean agents to have.' }));
  }
  /* Windows itself: one program at a time by the dispatcher's judgement, the real desktop by fingerprint only */
  const SEV_TONE = { low: 'ok', medium: '', high: 'warn', critical: 'bad' };
  const SAY = [['judge', 'The dispatcher decides'], ['ask', 'Always ask me'], ['allow', 'Allow without asking'], ['never', 'Never']];
  const PLACE = { job: 'the job\'s own folder', windows: 'the Windows folder', programs: 'Program Files', user: 'your user folder', other: 'another folder' };
  function onWindows() {
    const p = st.progs, t = st.top;
    if (!p || !t) return [];
    if (!p.windows) return [box('Windows programs and the desktop', none('These need Windows.'))];
    const can = p.can_set, off = p.pc === 'off';
    const why = can ? '' : 'Changed at the PC, or in the phone app with Tailscale on.';
    const setP = (body, done) => act(() => pc('/api/crew/programs', body), done);
    const answer = (id, say, done) => act(() => pc('/api/crew/programs/answer', { id, say }), done);
    const setT = (body, done) => act(() => pc('/api/crew/desktop', body), done);
    const flipP = () => (p.on ? setP({ on: false }, 'Program access is off')
      : ask('Switch program access on? A local agent working in a workroom can then ask for one Windows program at a time, outside the seal. The dispatcher weighs each request: reading and reporting it allows by itself, anything that can change this PC waits for your answer here, and shells and system tools are always refused. A program that is allowed runs as you.', 'Switch it on', () => setP({ on: true }, 'Program access is on')));
    const flipT = () => (t.on ? setT({ on: false }, 'Desktop control is off')
      : ask('Switch desktop control on? A local agent can then ask for this PC\'s real screen, mouse and keyboard. Nothing is given by this switch alone: every single time, the request comes to your phone and you approve it with your fingerprint, for a few minutes and for that one job.', 'Switch it on', () => setT({ on: true }, 'Desktop control is on')));
    const left = (a) => Math.max(0, Math.round(a.exp - Date.now() / 1000));
    const s = t.session;
    return [
      p.asks.length ? h('div', { class: 'cr-warn' }, h('b', { text: p.asks.length === 1 ? 'An agent is waiting for your answer' : `${p.asks.length} requests are waiting for your answer` }),
        p.asks.map((a) => h('div', { class: 'cr-row' },
          h('div', { class: 'cr-line' }, pill(a.severity, SEV_TONE[a.severity]), h('b', { text: a.program }), h('span', { class: 'cr-time', text: `${left(a)} s left` })),
          h('div', { class: 'mono', text: [a.program].concat(a.arguments || []).join(' ') }),
          h('div', { class: 'cr-sub', text: `${a.path}, in ${PLACE[(a.facts || {}).place] || 'a folder'}` + ((a.facts || {}).company ? `. The file says it is from ${a.facts.company}.` : '.') }),
          h('div', { class: 'cr-sub', text: `Weighed as ${a.severity} by ${a.by}: ${a.why}.` }),
          h('div', { class: 'cr-sub', text: `The agent says: ${a.reason}` + (a.text ? ` (job: ${a.text})` : '') }),
          h('div', { class: 'cr-acts' },
            h('button', { class: 'small primary', disabled: can ? null : true, title: why, onclick: () => answer(a.id, 'allow', 'Allowed for this job') }, 'Allow for this job'),
            a.set ? h('button', { class: 'small', disabled: can ? null : true, title: why, onclick: () => answer(a.id, 'allow_set', 'Allowed for this job') }, `Allow all of "${p.set_titles[a.set]}" for this job`) : null,
            h('button', { class: 'small', disabled: can ? null : true, title: why, onclick: () => answer(a.id, 'refuse', 'Refused') }, 'Refuse'),
            h('button', { class: 'small', onclick: () => openTask(a.task) }, 'The job'))))) : null,
      box('Windows programs for agents',
        h('div', { class: 'cr-line' }, pill(p.on ? 'on: agents can ask' : 'off: no agent is given a program', p.on ? 'ok' : ''),
          off ? pill('PC control is off, so nothing is run', 'warn') : null,
          p.running ? pill(`${p.running} job${p.running === 1 ? '' : 's'} with a program open`, '') : null),
        h('div', { class: 'cr-sub', text: 'A job in a workroom runs its commands sealed, which some real tools do not survive (adb, a flashing tool, a program with a window). With this on, a local agent can ask for one Windows program with its exact arguments, and the dispatcher weighs how serious that is.' }),
        h('ul', { class: 'cr-sub' },
          h('li', { text: 'Low (reads and reports): allowed.' }),
          h('li', { text: 'Medium (changes only the job\'s own folder): allowed when it fits your task, or from the Trusted level up; otherwise you are asked.' }),
          h('li', { text: 'High (can change this PC or a device, install, reach other machines, or run the agent\'s own code as you): you are asked, here. Only with PC control on automatic is it run without asking.' }),
          h('li', { text: 'Critical (a shell, a script host, the registry, services, accounts, another agent): always refused. That takes a job with control of the PC, or your fingerprint.' }),
          h('li', { text: 'At the Review everything level you are asked for every one.' })),
        h('div', { class: 'cr-acts' }, h('button', { class: 'small' + (p.on ? '' : ' primary'), disabled: can ? null : true, title: why, onclick: flipP }, p.on ? 'Switch it off' : 'Switch it on')),
        h('details', {}, h('summary', { text: 'Program sets, and your own word on each' }),
          p.sets.map((g) => h('div', { class: 'cr-row' },
            h('div', { class: 'cr-line' }, h('b', { text: g.title }),
              h('select', { class: 'cr-sel', 'aria-label': `Your word on ${g.title}`, disabled: can ? null : true, onchange: (e) => setP({ rule: { name: 'set:' + g.key, say: e.target.value } }, 'Saved') },
                SAY.map(([v, label]) => h('option', { value: v, selected: g.rule === v ? true : null, text: label })))),
            h('div', { class: 'cr-sub', text: g.programs.map((x) => `${x.name} (${x.severity}${x.here ? '' : ', not on this PC'}${x.rule ? ', yours: ' + x.rule : ''})`).join(', ') }))),
          h('p', { class: 'cr-sub', text: 'The severity in brackets is what applies when the arguments say nothing more; "git status" is low although git is high. A program that is in no set is weighed by the dispatcher\'s local model, which can raise what the rules say and never lower it. "Allow without asking" never covers a critical request.' })),
        p.recent.length ? h('details', { open: true }, h('summary', { text: 'What the dispatcher decided' }), p.recent.map((r) => h('div', { class: 'cr-row' },
          h('div', { class: 'cr-line' }, pill(r.outcome, /refused|not answered/.test(r.outcome) ? 'warn' : 'ok'), pill(r.severity, SEV_TONE[r.severity]),
            h('span', { class: 'mono', text: `${r.program} ${r.args}` }), h('span', { class: 'cr-time', text: since(r.t) + ' ago' })),
          h('div', { class: 'cr-sub', text: `${r.why} (by ${r.by})` })))) : null,
        h('p', { class: 'cr-sub', text: 'This is a judgement, not a cage: a program that is let through runs as you, outside the seal. What it starts is ended with the job, and it cannot approve anything in this manager. Every request and every answer is in the audit log.' })),
      s ? h('div', { class: 'cr-warn' }, h('b', { text: 'An agent holds this PC\'s desktop right now' }),
        h('div', { class: 'cr-sub', text: `Approved with your fingerprint (key ${s.key}) for ${s.minutes} min. It ends in ${Math.max(0, Math.round((s.until - Date.now() / 1000) / 60 * 10) / 10)} min, when the job ends, when you press Stop, or (once it has acted) when you move the mouse. ${s.actions} look${s.actions === 1 ? '' : 's'} and actions so far. The agent said: ${s.reason}` }),
        h('div', { class: 'cr-acts' }, h('button', { class: 'small primary', onclick: () => act(() => pc('/api/crew/desktop/stop', {}), 'The desktop is yours again') }, 'Stop: take the desktop back'),
          h('button', { class: 'small', onclick: () => openTask(s.task) }, 'The job'))) : null,
      box('This PC\'s real desktop',
        h('div', { class: 'cr-line' }, pill(t.on ? 'on: agents can ask, your fingerprint decides' : 'off: no agent can ask', t.on ? 'ok' : ''),
          t.ready ? pill('fingerprint ready', 'ok') : pill('fingerprint not ready', 'warn'), off ? pill('PC control is off, so it is not given', 'warn') : null),
        t.ready ? null : h('div', { class: 'cr-sub bad', text: `Nothing can be approved yet: ${t.why}.` }),
        h('div', { class: 'cr-sub', text: 'Seeing the windows on your screen and using your mouse and keyboard is everything you can do at this PC, so no setting and no judgement of the dispatcher\'s gives it away. An agent asks; the request comes to your phone; it is given only when you approve that one request with your fingerprint, for the minutes written in it, to that one job.' }),
        h('div', { class: 'cr-form' },
          h('button', { class: 'small' + (t.on ? '' : ' primary'), disabled: can ? null : true, title: why, onclick: flipT }, t.on ? 'Switch it off' : 'Switch it on'),
          h('label', { class: 'cr-sub' }, 'At most ',
            h('select', { class: 'cr-sel', 'aria-label': 'Longest time for one approval', disabled: can ? null : true, onchange: (e) => setT({ minutes: Number(e.target.value) }, 'Saved') },
              [1, 2, 5, 10, 15, 20, 30].map((m) => h('option', { value: m, selected: t.minutes === m ? true : null, text: `${m} min` }))), ' for one approval')),
        t.recent.length ? h('details', {}, h('summary', { text: `What agents did on the desktop (${t.recent.length})` }), t.recent.map((r) => h('div', { class: 'cr-row' },
          h('div', { class: 'cr-line' }, h('span', { class: 'mono', text: r.what }), h('span', { class: 'cr-time', text: since(r.t) + ' ago' }))))) : null,
        t.last ? h('div', { class: 'cr-sub', text: `The last time it was held, it ended because ${t.last.why} (${since(t.last.t)} ago, after ${t.last.actions} looks and actions).` }) : null,
        h('p', { class: 'cr-sub', text: 'While an agent holds the desktop: it works in one window at a time and only while that window is in front; password fields are never read or typed into; password managers, Windows\' own security prompts and this manager\'s pages are closed to it; Windows itself keeps it out of programs running as administrator; and this PC\'s own page of the manager can stop it and change nothing else, so it cannot approve its own work in your browser. Your phone still can. The agent is shown text (the windows and what is in them), not pictures. Every look and action is in the audit log.' })),
    ];
  }

  function desk() {
    const v = st.desk;
    if (!v) return [none('Loading…')];
    const f = st.dForm, can = v.can_change;
    const why = can ? '' : 'The desk is switched, started, shared with and looked at from the PC, or in the phone app with Tailscale on.';
    if (!v.exists) {
      return [box('The agents\' machine has not been made yet',
        h('p', { text: 'It is made once, at the PC, with: python cbm.py desk setup' }),
        h('p', { class: 'cr-sub', text: `That downloads Debian for WSL from Microsoft and the programs from Debian (about 280 MB), and puts the machine in ${v.dir}. Its disk grows as it is used, up to ${v.cap_gb} GB.` })), ...onWindows()];
    }
    const flip = () => (v.on
      ? ask('Switch the desk off? Agents are no longer given it and the machine is stopped. What is in it stays.', 'Switch it off', () => act(() => pc('/api/crew/desk', { on: false }), 'The desk is off'))
      : ask('Switch the desk on? Every job a local model runs is then given a Linux computer of its own with a browser. Inside that machine it may download and run programs without asking; it cannot reach this PC, your home network or your tailnet.', 'Switch it on',
        () => act(() => pc('/api/crew/desk', { on: true }), 'The desk is on')));
    const power = (body, done) => act(() => pc('/api/crew/desk/power', body), done);
    const bad = v.checks.filter((c) => !c.ok);
    const used = v.disk ? v.disk.used : 0, cap = v.cap_gb * 1073741824;
    const share = (body, done) => act(async () => { await pc('/api/crew/desk/share', body); if (!body.remove) { f.path = ''; f.name = ''; f.write = false; } }, done);
    const app = (pkg, allow, done) => act(async () => { await pc('/api/crew/desk/app', { package: pkg, allow }); f.pkg = ''; }, done);
    return [
      bad.length ? h('div', { class: 'cr-warn' }, h('b', { text: 'The machine is not closed off as it should be, so no agent is given it.' }),
        bad.map((c) => h('div', { class: 'cr-sub bad', text: c.text }))) : null,
      box('The agents\' own machine',
        h('div', { class: 'cr-line' }, pill(v.on ? 'on: local agents are given it' : 'off: no agent is given it', v.on ? 'ok' : ''),
          pill(v.running ? 'running' : 'stopped', v.running ? 'ok' : ''),
          v.running ? pill(v.net === 'on' ? 'internet open' : 'internet closed', v.net === 'on' ? '' : 'warn') : null,
          pill(`${(v.sessions || []).length} / ${v.slots || 1} virtual desktop${(v.slots || 1) === 1 ? '' : 's'} busy`, (v.sessions || []).length ? 'ok' : ''),
          v.holder ? h('span', { class: 'cr-time', text: 'active for ' + since(v.holder.since) }) : null),
        h('div', { class: 'cr-sub', text: 'A Linux computer inside this PC with its own disk, isolated virtual desktops (:1..:N), and per-agent browser profiles. Local agents can run commands, build apps, start dev servers, and operate web pages or GUI windows there without reaching your drives, Windows programs, or networks.' }),
        (v.sessions || []).length ? h('div', { class: 'cr-acts' }, (v.sessions || []).map((s) => h('button', { class: 'small',
          onclick: () => { st.dSlot = s.slot; st.dShot = null; stopDeskStream(); paint(); deskLook(true).then(() => paint(true)); } },
          `View :${s.slot} (${s.workspace || s.task})`))) : null,
        h('div', { class: 'cr-form' },
          h('label', { class: 'cr-sub' }, 'Concurrent virtual desktops: ',
            h('select', { class: 'cr-sel', style: 'width:auto;display:inline-block', 'aria-label': 'Concurrent virtual desktops', disabled: can ? null : true,
              onchange: (e) => act(() => pc('/api/crew/desk', { slots: Number(e.target.value) }), 'Saved') },
              Array.from({ length: v.max_slots || 8 }, (_, i) => i + 1).map((n) => h('option', { value: n, selected: (v.slots || 4) === n ? true : null, text: String(n) }))))),
        h('div', { class: 'cr-acts' },
          h('button', { class: v.on ? 'small danger' : 'primary', disabled: can ? null : true, onclick: flip }, v.on ? 'Switch off' : 'Switch on'),
          v.running ? h('button', { class: 'small', disabled: can ? null : true, onclick: () => power({ stop: true }, 'The machine is stopped') }, 'Stop the machine')
            : h('button', { class: 'small', disabled: can ? null : true, onclick: () => power({ start: true }, 'The machine is running') }, 'Start it to look'),
          v.holder ? h('button', { class: 'small', onclick: () => openTask(v.holder.task) }, 'Open the job') : null),
        why ? h('div', { class: 'cr-sub', text: why }) : null,
        v.web ? null : h('div', { class: 'cr-sub', text: 'The internet is switched off for agents (Overview), so external sites are blocked (local servers on 127.0.0.1 inside the desk still work).' }),
        h('div', { class: 'cr-sub', text: `Starting takes a few seconds: the lock-down is checked every time. It stops by itself ${v.idle_min} minutes after nobody used or watched it.` })),
      v.running && can ? deskScreen(v) : null,
      box('Closed off', v.checks.length ? v.checks.map((c) => h('div', { class: 'cr-line' }, pill(c.ok ? 'ok' : 'not so', c.ok ? 'ok' : 'bad'), h('span', { text: c.text })))
        : none('Checked each time the machine is started. It has not been started since the manager was.'),
        v.cgroup ? h('div', { class: 'cr-sub', text: `Resource limits active (cgroup v2): ${v.cgroup}` }) : null,
        v.checked ? h('div', { class: 'cr-sub', text: `Checked ${since(v.checked)} ago, from inside the machine as the agents' own user. If one of these fails, the desk is handed to nobody.` }) : null),
      box('Its disk',
        h('div', { class: 'cr-mhead' }, h('span', { text: v.dir }), h('b', { text: v.disk ? `${gb(used)} of ${v.cap_gb} GB` : `up to ${v.cap_gb} GB` })),
        h('div', { class: 'cr-bar', role: 'img', 'aria-label': `${gb(used)} used of ${v.cap_gb} GB` }, h('i', { style: `width:${Math.min(100, (100 * used) / cap)}%` })),
        h('div', { class: 'cr-sub', text: `The file on D: is ${gb(v.file_bytes)} now and grows as the machine is used, never past ${v.cap_gb} GB. Nothing of the agents\' is stored anywhere else.` })),
      box('Folders shared with the desk',
        v.shares.length ? v.shares.map((s) => h('div', { class: 'cr-row' },
          h('div', { class: 'cr-line' }, pill(s.write ? 'copies in, results out' : 'copies in only', s.write ? 'warn' : ''), h('b', { text: s.name }), h('span', { class: 'mono', text: s.path })),
          h('div', { class: 'cr-acts' },
            h('button', { class: 'small', disabled: can ? null : true, onclick: () => share({ path: s.path, name: s.name, write: !s.write }, 'Changed') }, s.write ? 'Stop taking results' : 'Also take results'),
            h('button', { class: 'small danger', disabled: can ? null : true, onclick: () => share({ remove: s.id }, 'No longer shared') }, 'Stop sharing'))))
          : none('None. An agent in the desk has no file of yours.'),
        h('label', { class: 'cr-lab' }, h('span', { text: 'Share a folder' }),
          h('input', { class: 'cr-in', value: f.path, placeholder: 'Its full path, e.g. D:\\Projects\\notes', oninput: (e) => { f.path = e.target.value; } })),
        h('label', { class: 'cr-lab' }, h('span', { text: 'The name agents know it by' }),
          h('input', { class: 'cr-in', value: f.name, maxlength: 40, placeholder: 'Left empty: the folder\'s own name', oninput: (e) => { f.name = e.target.value; } })),
        check(f.write, 'Agents may also deliver results into it', (on) => { f.write = on; }),
        h('div', { class: 'cr-acts' }, h('button', { class: 'primary', disabled: can ? null : true, onclick: () => share({ path: f.path, name: f.name, write: f.write }, 'Shared') }, 'Share it')),
        h('p', { class: 'cr-sub', text: `A shared folder is never attached to the machine. An agent asks for a copy of it, or of a part (at most ${v.limits.files} files and ${v.limits.gb} GB at a time); files and folders whose names say they hold a way in (password, secret, token, key, .env and the like) are left behind. That goes by the name only, so share folders that hold no such thing under an ordinary name. Results come back only into a new folder under "${v.out_folder}" in a folder you marked for it: nothing that is there is ever changed or written over, and each file is marked as come from the internet. A whole drive, Windows' own folders and the manager's data cannot be shared.` })),
      box('Programs in the desk',
        v.asked.length ? v.asked.map((a) => h('div', { class: 'cr-row' },
          h('div', { class: 'cr-line' }, pill('asked for', 'warn'), h('b', { class: 'mono', text: a.package }), h('span', { class: 'cr-time', text: since(a.at) + ' ago' })),
          h('div', { class: 'cr-sub', text: 'The agent\'s reason: ' + a.reason }),
          h('div', { class: 'cr-acts' },
            h('button', { class: 'primary', disabled: can ? null : true, onclick: () => app(a.package, true, `${a.package} is allowed`) }, 'Allow it'),
            h('button', { class: 'small', disabled: can ? null : true, onclick: () => app(a.package, false, 'Declined') }, 'Decline'),
            a.task ? h('button', { class: 'small', onclick: () => openTask(a.task) }, 'The job') : null))) : null,
        v.allowed.length ? h('div', { class: 'cr-row' }, h('div', { class: 'cr-sub', text: 'Allowed by you' }),
          v.allowed.map((p) => h('div', { class: 'cr-offer' }, h('span', { class: 'mono', text: p }),
            h('button', { class: 'small', disabled: can ? null : true, onclick: () => app(p, false, `${p} is no longer allowed`) }, 'No longer')))) : null,
        h('div', { class: 'cr-form' },
          h('input', { class: 'cr-in cr-grow', value: f.pkg, placeholder: 'Allow a program by its Debian package name, e.g. nodejs', 'aria-label': 'Debian package name', oninput: (e) => { f.pkg = e.target.value; } }),
          h('button', { class: 'small', disabled: can ? null : true, onclick: () => app(f.pkg.trim().toLowerCase(), true, 'Allowed') }, 'Allow')),
        h('details', {}, h('summary', { text: `Already in it (${v.base.length})` }), h('div', { class: 'cr-sub', text: v.base.join(', ') })),
        h('p', { class: 'cr-sub', text: 'Agents have no administrator rights in the desk. A program from Debian\'s collection is installed by the manager, and only if its name is on your list; the first job that asks for it then gets it. An allowed name stays allowed after the program is in. In its own home an agent can still download and run things (a Python package, a script): that is what the machine is for, and why it is closed off.' })),
      box('What agents did there', v.recent.length ? v.recent.map((r) => h('div', { class: 'cr-row' },
        h('div', { class: 'cr-line' }, r.slot ? pill(':' + r.slot) : null, pill(r.refused ? 'refused' : D_TOOL[r.tool] || r.tool, r.refused ? 'warn' : ''), h('span', { class: 'mono', text: r.what }), h('span', { class: 'cr-time', text: since(r.at) + ' ago' })),
        h('div', { class: 'cr-acts' }, h('button', { class: 'small', onclick: () => openTask(r.task) }, 'The job'))))
        : none('Nothing since the manager was started. Every use is also in the audit log.')),
      h('p', { class: 'cr-sub', text: `Only local models are given the desk, so what its screens and browsers show stays on this PC. Claude and Gemini jobs do not get it. Up to ${v.slots || 1} local jobs can run side by side, each on its own virtual desktop, browser profile and folder. The desk cannot reach Windows. What agents may do on Windows itself is below.` }),
      ...onWindows(),
    ];
  }

  /* ---------------------------------------------------------------- the frame */
  const VIEWS = { overview, services, assign, schedule, practice, harness, desk, social, jobs, rules, limits, models, video };
  function paint(soft) {
    const main = st.main;
    if (!main || !main.isConnected || CBM.S.route.m !== 'crew') { stopDeskStream(); return; }
    if (st.tab !== 'desk') stopDeskStream();
    if (soft && (st.confirm || typing(main))) return;
    const y = main.scrollTop;
    const head = h('div', { class: 'cr-head' }, h('h2', { text: 'Agents' }), h('button', { onclick: () => load(true) }, 'Refresh'));
    let body;
    if (st.denied) {
      body = [h('div', { class: 'cr-warn' }, h('div', {}, h('b', { text: 'This tab is not handed out over your website address.' })),
        h('p', { text: 'Turn Tailscale on, or use home Wi-Fi. The app switches by itself within a few seconds and loads the page again.' }),
        h('div', { class: 'cr-acts' }, h('button', { class: 'primary', onclick: () => load(true) }, 'Try again')))];
    } else if (!st.ov) {
      body = [none(st.err ? 'Could not load: ' + st.err : 'Loading…')];
    } else {
      const badge = { desk: (st.ov.asks || 0) + (st.ov.desktop_held ? 1 : 0), services: (st.ov.services_down || []).length, schedule: st.ov.schedules || 0, jobs: st.ov.jobs.length, video: (st.ov.video.flows || []).length, assign: (st.ov.assign || []).length,
        rules: ((st.ov.rules || {}).rules || []).filter((i) => i.rule.state === 'offered').length };
      body = [h('div', { class: 'cr-chips' }, TABS.map(([id, label]) => h('button', { class: 'cr-chip' + (st.tab === id ? ' on' : ''),
        onclick: () => { if (id !== 'desk') stopDeskStream(); st.tab = id; paint(); load(true); } }, label, badge[id] ? h('span', { class: 'badge', text: badge[id] }) : null))),
        st.err ? h('div', { class: 'cr-warn', text: 'Last refresh failed: ' + st.err }) : null, VIEWS[st.tab]()];
    }
    main.replaceChildren(h('div', { class: 'cr-main' }, head, body, confirmSheet()));
    main.scrollTop = y;
  }

  CBM.registerMode('crew', {
    label: 'Agents',
    badge: (ws) => (ws && ws.crew ? (ws.crew.running || 0) + (ws.crew.waiting || 0) + (ws.crew.workflows || 0) : 0),
    render(main, detail) {
      st.main = main;
      const x = CBM.params ? CBM.params() : {};
      if (x.view && VIEWS[x.view]) st.tab = x.view;
      detail.replaceChildren();
      paint();
      load(true);
    },
    poll() { load(false); },
  });
})();

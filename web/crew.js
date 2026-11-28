'use strict';
/* Agents tab: the control plane for the dispatcher's agents, at the PC and in the phone app.

   Five views of what cbm/crew.py answers:
     Overview  how many jobs run against how many may, what waits, and what the PC has room for
     Jobs      every job that is planning, waiting, running or asking for approval, and the last ones that ended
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

  const TABS = [['overview', 'Overview'], ['jobs', 'Jobs'], ['limits', 'Limits'], ['models', 'Models'], ['video', 'Video']];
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
    confirm: null, episode: '', steps: null, notes: '', executor: '', access: 'read', form: null, formOf: '', dirty: false, hubBusy: '' };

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
    const lively = st.ov && ((st.ov.jobs || []).length || (st.ov.video.flows || []).length);
    if (!force && Date.now() - st.at < (lively ? 2500 : 8000)) return;
    st.busy = true;
    try {
      st.ov = await pc('/api/crew');
      if (st.tab === 'models' && (force || !st.models)) st.models = await pc('/api/crew/models');
      if (st.tab === 'video') await loadVideo();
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
        h('div', { class: 'cr-sub', text: `${PC_SAYS[c.pc_control] || ''}. Control level ${c.level}. Both are set at the PC, in the Dispatcher's Settings, and nowhere else.` }),
        h('div', { class: 'cr-sub', text: 'An agent that finds its access too small says so in its report. The job is then filed again with more: workroom follows your control level, and control of this PC always waits for your approval.' })));
  }
  function overview() {
    const o = st.ov, m = o.machine, v = m.vram || {};
    const needs = o.jobs.filter((j) => j.state === 'needs_approval').length;
    const flows = o.video.flows || [];
    return [
      h('div', { class: 'cr-meters' }, Object.keys(SLOT).map((k) => meter(k, o.limits[k]))),
      o.waiting ? h('div', { class: 'cr-warn', text: `${o.waiting} job(s) are waiting for a free slot. They start by themselves, oldest first.` }) : null,
      needs ? h('div', { class: 'cr-warn' }, h('b', { text: `${needs} job(s) need your approval. ` }),
        h('button', { class: 'small', onclick: () => { st.tab = 'jobs'; paint(); } }, 'Show them')) : null,
      box('Running now', o.jobs.length ? o.jobs.slice(0, 6).map((j) => jobRow(j)) : none('No agent is working.'),
        o.jobs.length > 6 ? h('button', { class: 'small', onclick: () => { st.tab = 'jobs'; paint(); } }, `All ${o.jobs.length}`) : null),
      flows.length ? box('Video workflows', flows.map((f) => flowBox(f, true))) : null,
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

  /* ---------------------------------------------------------------- limits */
  function setLimit(key, value) {
    const label = SLOT[key].toLowerCase();
    return act(() => pc('/api/crew/limits', { [key]: value }), value === 'auto' ? `${SLOT[key]}: back to automatic` : `${SLOT[key]}: ${value} at once`).then(() => label);
  }
  function limits() {
    const o = st.ov, can = o.can_change;
    return [
      can ? null : h('div', { class: 'cr-warn', text: 'Limits are changed at the PC or over Tailscale. Here they can be read.' }),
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
        h('p', { class: 'cr-sub', text: `The control level (now ${o.control.level}) and control of the real PC (now "${o.control.pc_control}") decide what an agent may touch. They are set at the PC, in the Dispatcher's Settings, and nowhere else.` }),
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
  function models() {
    const m = st.models;
    if (!m) return [none('Asking Ollama what is installed…')];
    const can = m.can_change, picks = m.picks || {};
    const out = [can ? null : h('div', { class: 'cr-warn', text: 'Models are chosen at the PC or over Tailscale. Here the choices can be read.' })];
    if (!m.local.available) out.push(h('div', { class: 'cr-warn', text: 'No local model can be used right now: ' + (m.local.why || 'Ollama is not answering') + '.' }));
    if (picks.error) out.push(h('div', { class: 'cr-warn', text: 'The choice could not be worked out: ' + picks.error }));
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

  /* ---------------------------------------------------------------- the frame */
  const VIEWS = { overview, jobs, limits, models, video };
  function paint(soft) {
    const main = st.main;
    if (!main || !main.isConnected || CBM.S.route.m !== 'crew') return;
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
      const badge = { jobs: st.ov.jobs.length, video: (st.ov.video.flows || []).length };
      body = [h('div', { class: 'cr-chips' }, TABS.map(([id, label]) => h('button', { class: 'cr-chip' + (st.tab === id ? ' on' : ''),
        onclick: () => { st.tab = id; paint(); load(true); } }, label, badge[id] ? h('span', { class: 'badge', text: badge[id] }) : null))),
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
      detail.replaceChildren(h('div', { class: 'cr-side' }, h('h2', { text: 'How this works' }),
        h('p', { text: 'The dispatcher runs agents of three kinds: Claude, Gemini and local models in Ollama. Each kind has a limit, and all of them together have one. A job over the limit waits and starts by itself.' }),
        h('p', { text: 'Limits and model choices are changed at the PC or over Tailscale. What an agent may touch is the control level, which is set at the PC only.' }),
        h('p', { text: 'The video workflow asks the studio to transcribe and cut, then has an agent draft the YouTube text. You publish; nothing is uploaded from here.' })));
      paint();
      load(true);
    },
    poll() { load(false); },
  });
})();

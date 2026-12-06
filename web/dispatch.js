'use strict';
/* Dispatcher mode: speak or type a task, allow (or not) how far the job may reach, watch it run, review what it
   changed in its workroom copy, and check the audit log. A task that waits for approval is put to you as a consent
   prompt over whichever tab is showing; the control level (Settings) decides what waits. The Workroom view itself is
   drawn by web/workroom.js. An administrator command is never allowed from this page: its prompt says where it is
   approved (the phone app, with a fingerprint) and what it shows comes from web/elevate.js.
   Talks only to window.CBM and the /api/dispatch, /api/workroom, /api/elevate and /api/remote endpoints.
   All text reaches the page through CBM.h / textContent, never innerHTML. */
(function () {
  const W = typeof window !== 'undefined' ? window : null;
  const CBM = W && W.CBM;

  /* ---------------------------------------------------------------- pure logic (also loaded by a node test) */
  const STATES = {
    planning: { label: 'Planning', glyph: '…', active: true },
    needs_approval: { label: 'Needs approval', glyph: '!', active: true },
    queued: { label: 'Queued', glyph: '·', active: true },
    running: { label: 'Running', glyph: '', active: true },
    done: { label: 'Done', glyph: '✓', active: false },
    failed: { label: 'Failed', glyph: '✕', active: false },
    cancelled: { label: 'Cancelled', glyph: '–', active: false },
    denied: { label: 'Denied', glyph: '⊘', active: false },
  };
  const isState = (s) => Object.prototype.hasOwnProperty.call(STATES, s);
  const stateInfo = (s) => (isState(s) ? STATES[s] : { label: s ? String(s) : 'Unknown', glyph: '?', active: false });
  const stateClass = (s) => 'dp-s-' + (isState(s) ? s : 'unknown');

  // How far a job may reach, smallest first. "project" and "drive" are the scopes of an earlier version: tasks in the
  // history may still carry them. They are named, and nothing that needs them is offered.
  // "admin" (one command run with administrator rights) stands outside the order: no control level gives it, no phone's
  // limit applies to it and nothing on this page can allow it. It is approved with a fingerprint in the phone app.
  const SCOPE_ORDER = ['read', 'workroom', 'overwrite', 'machine'];
  const SCOPE_NAME = { read: 'Read only', workroom: 'Workroom', overwrite: 'Overwrite an original', machine: 'Control of this PC',
    admin: 'Administrator command', project: 'One project (old)', drive: 'One drive (old)' };
  const isAdmin = (plan) => !!plan && plan.scope === 'admin';
  const scopeRank = (s) => SCOPE_ORDER.indexOf(s);
  const scopeName = (s) => (Object.prototype.hasOwnProperty.call(SCOPE_NAME, s) ? SCOPE_NAME[s] : s ? String(s) : '');
  const oldScope = (s) => s === 'project' || s === 'drive';
  function scopePhrase(scope, target) {
    if (scope === 'read') return 'read only';
    if (scope === 'workroom') return target ? String(target) : 'a workroom copy';
    if (scope === 'overwrite') return target ? 'overwrite ' + target : 'overwrite an original';
    if (scope === 'machine') return 'control of this PC';
    if (scope === 'admin') return 'administrator command';
    if (scope === 'project') return 'one project (old)';
    if (scope === 'drive') return 'one drive (old)';
    return scope ? String(scope) : '';
  }
  // The last folder of a path: how a folder is named aloud, where a whole path would be noise.
  const folderName = (path) => { const parts = String(path == null ? '' : path).split(/[\\/]+/).filter(Boolean); return parts.length ? parts[parts.length - 1] : ''; };
  // An approval may give what was asked for or something narrower, never more. An overwrite is allowed as it is or not at all.
  const narrowerScopes = (scope) => (scope === 'machine' ? ['workroom', 'read'] : scope === 'workroom' ? ['read'] : []);
  const ALLOWS = {
    read: 'The agent may look and answer. It changes nothing.',
    workroom: 'The agent works on a copy in a room of its own and runs commands sealed there. The original is never touched.',
    overwrite: 'The manager copies what changed in the room back over the original. Every replaced file is backed up first.',
    machine: 'An agent acts on the real PC: it may run any command and change any file.',
  };
  const ALLOW_LABEL = { read: 'Allow reading', workroom: 'Allow the workroom', overwrite: 'Allow the overwrite', machine: 'Allow control of this PC' };
  const INSTEAD = { read: 'Read only instead', workroom: 'Workroom only instead' };
  // The approvals offered for a plan: what it asked for first, then anything narrower. remoteMax caps what a phone may
  // approve; pcControl 'off' means nothing may act on the real PC. A plan with an old or unknown scope gets none.
  function approvalChoices(plan, remoteMax, isRemote, pcControl) {
    const asked = plan && plan.scope;
    if (scopeRank(asked) < 1) return [];
    const cap = isRemote ? scopeRank(remoteMax) : -1;
    return [asked, ...narrowerScopes(asked)].map((scope) => {
      const requested = scope === asked;
      const atPc = !!isRemote && cap >= 0 && scopeRank(scope) > cap;
      const off = scope === 'machine' && pcControl === 'off';
      return {
        scope, requested, narrower: !requested, label: requested ? ALLOW_LABEL[scope] : INSTEAD[scope], allows: ALLOWS[scope], atPc, disabled: atPc || off,
        why: atPc ? `This has to be approved at the PC. From a phone the most you may approve is: ${scopeName(remoteMax).toLowerCase()}.`
          : off ? 'Control of this PC is switched off, so this cannot be allowed. It is switched on in Settings, under Control level.' : '',
      };
    });
  }

  /* ---- control level: how much runs without asking */
  const LEVEL_NAMES = ['Review everything', 'Workroom', 'Trusted', 'Full control'];
  const PC_LABEL = { off: 'Off', ask: 'Ask me each time', auto: 'Automatic' };
  const PC_TEXT = {
    off: 'Agents cannot act on the real PC. A job that would need it is refused.',
    ask: 'A job that needs the real PC waits for you every time, and asks twice before it starts.',
    auto: 'Agents act on the real PC without asking: any command, any file.',
  };
  const validLevel = (v) => (typeof v === 'number' && v >= 0 && v <= 3 && Math.floor(v) === v ? v : null);
  // {level, name, text} for a level, from what the PC reported (settings.levels) or the built-in names.
  function levelInfo(level, levels) {
    const n = validLevel(level);
    if (n == null) return { level: null, name: '', text: '' };
    const rec = (Array.isArray(levels) ? levels : []).find((x) => x && x.level === n) || {};
    return { level: n, name: rec.name ? String(rec.name) : LEVEL_NAMES[n], text: rec.text ? String(rec.text) : '' };
  }
  // The chip in the Dispatcher's header: "Level 1 · Workroom", with control of the PC named when it is on. tone colours it.
  function levelChip(level, levels, pc) {
    const info = levelInfo(level, levels);
    if (info.level == null) return { text: '', tone: '', title: '' };
    const text = `Level ${info.level} · ${info.name}` + (pc === 'ask' ? ' · PC control asks' : pc === 'auto' ? ' · PC control automatic' : '');
    return { text, tone: info.level >= 3 || pc === 'auto' ? 'high' : info.level === 2 || pc === 'ask' ? 'mid' : 'calm', title: 'Control level: what runs without asking you. Opens the setting.' };
  }
  // What runs on its own right now, one row per scope, from the settings the PC reported.
  function autoLines(s) {
    s = s || {};
    const auto = s.auto && typeof s.auto === 'object' ? s.auto : {}, scopes = Array.isArray(s.scopes) && s.scopes.length ? s.scopes : SCOPE_ORDER;
    const rows = scopes.filter((k) => scopeRank(k) >= 0).map((k) => {
      const off = k === 'machine' && (s.pc_control == null || s.pc_control === 'off');
      const on = !off && (k === 'read' || !!auto[k]); // reading and answering never waits
      return { scope: k, name: SCOPE_NAME[k], auto: on, off, text: off ? 'switched off' : on ? 'runs on its own' : 'waits for you' };
    });
    // An administrator command is listed when the PC knows of them: it never runs on its own, whatever the level says.
    if (scopes.includes('admin')) rows.push({ scope: 'admin', name: SCOPE_NAME.admin, auto: false, off: false, text: 'always needs your fingerprint' });
    return rows;
  }
  // Does a change of the control level, or of PC control, need a second look before it is saved?
  // At the PC only level 3 is asked about once more; from a phone every step up is (remote: true).
  const levelNeedsConfirm = (from, to, remote) => (to === 3 && from !== 3) || (!!remote && Number.isInteger(from) && to > from);
  // What stepping up to a level means, for the question asked before it is saved.
  const LEVEL_ASK = {
    1: 'Work in the workroom then runs without asking you first: agents change copies and test them sealed. Overwriting an original still waits for you.',
    2: 'Overwriting an original with its workroom copy then runs without asking you first. Every replaced file is backed up.',
    3: 'Everything is then approved automatically: work in the workroom and overwriting your originals both run without asking you first.',
  };
  // Whether this page may change the level: at the PC always; on a phone when the PC says the route allows it.
  const levelEditable = (isRemote, settings) => !isRemote || !!(settings && settings.level_can_change === true);
  const pcNeedsConfirm = (from, to) => to === 'auto' && from !== 'auto';

  /* ---- the consent prompt: one waiting task at a time, the one that has waited longest first */
  // tasks: the live list, newest first. skip: ids set aside ("Decide later") or just decided here.
  function consentQueue(tasks, skip) {
    const out = [];
    for (const t of tasks || []) if (t && t.id && t.state === 'needs_approval' && !(skip && skip.has(t.id))) out.push(t.id);
    return out.reverse();
  }
  const consentPick = (queue, current) => (current && (queue || []).includes(current) ? current : (queue && queue[0]) || '');
  const consentTone = (scope) => (scope === 'admin' ? 'admin' : scope === 'machine' ? 'machine' : scope === 'overwrite' ? 'overwrite' : scope === 'workroom' ? 'workroom' : 'other');
  function consentTitle(plan) {
    const p = plan || {};
    if (p.scope === 'admin') return 'Run this as administrator on this PC?';
    if (p.scope === 'overwrite') return `Allow the Dispatcher to overwrite files in ${p.target || 'the original folder'}?`;
    if (p.scope === 'workroom') return `Allow the Dispatcher to work in ${p.target || 'a workroom copy'}?`;
    if (p.scope === 'machine') return 'Allow the Dispatcher to control this PC?';
    if (oldScope(p.scope)) return 'This task asks for a kind of access that is no longer given';
    return 'Allow the Dispatcher to go ahead with this task?';
  }
  // Who asked and how. you: how this device's own tasks are signed ('local', or 'device:Name').
  function askedBy(task, you) {
    const t = task || {}, plan = t.plan || {}, actor = t.actor ? String(t.actor) : '';
    // loose: an admin request that belongs to no task. Nobody typed or said it: an agent asked in the middle of its job, or the command line did.
    const who = !actor ? '' : you && actor === you && !t.loose ? (actor === 'local' ? 'You, at the PC' : 'You, from this device')
      : actor === 'local' ? 'Asked at the PC' : 'Asked ' + actorText(actor);
    const how = t.loose ? 'by an agent in the middle of its job, or from the command line'
      : plan.scope === 'overwrite' && plan.router === 'asked directly' ? 'with the Overwrite button in the Workroom' : t.source === 'voice' ? 'spoken' : 'typed';
    return [who, how].filter(Boolean).join(' · ');
  }
  // Everything the prompt says about one waiting task. ctx: {remoteMax, isRemote, pcControl, level, levels, you}.
  function consentView(task, ctx) {
    const t = task || {}, p = t.plan || {}, c = ctx || {}, scope = p.scope, tone = consentTone(scope);
    const choices = approvalChoices(p, c.remoteMax, c.isRemote, c.pcControl);
    const main = choices.find((x) => x.requested) || null, alts = choices.filter((x) => x.narrower);
    const copyOf = p.project ? `a workroom copy of ${p.project}` : 'a scratch room';
    const lead = scope === 'workroom' ? (p.project ? `An agent works on a copy of ${p.project}, in a room of its own, and runs commands sealed there. Your original is not touched.`
      : 'An agent works in an empty room of its own and runs commands sealed there. Nothing of yours is touched.')
      : scope === 'overwrite' ? 'The manager copies the changed files from the room over your original. Every replaced file is backed up first. No agent runs.'
        : scope === 'machine' ? 'An agent acts on your real PC, outside the workroom. It may run any command and change any file; nothing holds it to one folder.'
          : scope === 'admin' ? 'One command runs on your real PC with administrator rights. It runs once, exactly as written below, and only after you approve it on your phone with your fingerprint.'
            : oldScope(scope) ? `It was planned for "${scopeName(scope).replace(' (old)', '')}" access, which an earlier version gave. It cannot be allowed as it is: choose "Don't allow", then run it again so that it is planned for the workroom.`
              : '';
    const where = scope === 'workroom' ? (p.project ? `In ${copyOf}.${p.cwd ? ' The original stays as it is: ' + p.cwd : ''}` : 'In a scratch room: an empty folder of its own in the workroom.')
      : scope === 'overwrite' ? (p.target || '') + (p.room_name ? ` (from the room "${p.room_name}")` : '')
        : scope === 'machine' ? 'This PC itself, not a copy' + (p.cwd ? '. It starts in ' + p.cwd : '')
          : scope === 'admin' ? 'This PC itself, with administrator rights' + (p.cwd ? '. It starts in ' + p.cwd : '')
            : p.target ? String(p.target) : '';
    const runBy = p.executor === 'manager' ? 'The manager itself. No agent and no model.'
      : scope === 'admin' ? EXEC_NAME.helper + '. It runs this one command and nothing else: no agent and no model.'
        : [EXEC_NAME[p.executor] || (p.executor ? String(p.executor) : ''), p.model ? `(${p.model})` : ''].filter(Boolean).join(' ');
    const lv = levelInfo(c.level, c.levels);
    // The level would have let this run by itself, yet it waits: it came from a phone and asks for more than a phone may approve.
    const byLevel = lv.level != null && ((scope === 'workroom' && lv.level >= 1) || (scope === 'overwrite' && lv.level >= 2) || (scope === 'machine' && c.pcControl === 'auto'));
    const levelLine = scope === 'admin' ? 'No control level approves this. It always needs your fingerprint.'
      : lv.level == null ? '' : `Level ${lv.level} · ${lv.name}.` + (!main ? '' : !byLevel ? ' At this level it waits for you.'
      : t.actor && t.actor !== 'local' ? ' It was sent from a phone and asks for more than a phone may approve, so it waits for you all the same.'
        : ' It was planned while a stricter setting was in force, so it still waits for you.');
    const rows = [['What will be done', p.summary ? String(p.summary) : t.text ? String(t.text) : ''], ['Where', where], ['Who asked', askedBy(t, c.you)],
      ['Why', p.reason ? String(p.reason) : ''], ['Done by', runBy], ['Control level', levelLine]].filter((r) => r[1]);
    // An admin command has no choices at all (approvalChoices gives none): the page never offers to allow it.
    return { id: t.id, scope, tone, title: consentTitle(p), lead, rows, main, alts, old: oldScope(scope), confirm: scope === 'machine', admin: scope === 'admin',
      atPc: !!(main && main.atPc), blocked: main && main.disabled ? main.why : '' };
  }

  const DOCK_KEEP = 600; // seconds a finished task stays in the dock
  function dockTasks(tasks, now) {
    // a practice job (practice.py) is the manager's own exercise: it is in the job list, never in the dock
    // a schedule's run (schedule.py) is in the dock while it runs or waits for approval; once over it is on the Schedules page
    const keep = (tasks || []).filter((t) => t && t.id && !t.practice
      && (stateInfo(t.state).active || (!t.schedule && now - (t.updated || 0) <= DOCK_KEEP)));
    const first = (t) => (t.state === 'needs_approval' ? 0 : 1);
    return keep.map((t, i) => [t, i]).sort((a, b) => first(a[0]) - first(b[0]) || a[1] - b[1]).map((x) => x[0]);
  }

  // What the dock says when something the features stand on is down (cbm/services.py); '' when all is well.
  function downNote(services) {
    const down = (services || []).filter((s) => s && s.name);
    if (!down.length) return '';
    const busy = down.every((s) => s.state === 'restarting');
    return (busy ? 'Restarting: ' : 'Not running: ') + down.map((s) => s.name).join(', ') + (busy ? '' : ' · Restart');
  }

  const pad = (n) => String(n).padStart(2, '0');
  function clock(t) {
    const d = new Date(t * 1000);
    return t == null || isNaN(d) ? '' : `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
  }
  function stamp(t) {
    const d = new Date(t * 1000);
    return t == null || isNaN(d) ? '' : `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${clock(t)}`;
  }
  function duration(s) {
    s = Math.max(0, Math.round(s || 0));
    if (s < 60) return s + ' s';
    if (s < 3600) return `${Math.floor(s / 60)} min ${s % 60} s`;
    return `${Math.floor(s / 3600)} h ${Math.floor((s % 3600) / 60)} min`;
  }
  const money = (v) => (typeof v === 'number' && isFinite(v) ? '$' + (v < 1 ? v.toFixed(3) : v.toFixed(2)) : '');
  function truncate(text, n) {
    text = String(text == null ? '' : text).replace(/\s+/g, ' ').trim();
    return text.length > n ? text.slice(0, n - 1).trimEnd() + '…' : text;
  }
  function actorText(actor) {
    if (!actor) return '';
    if (actor === 'local') return 'at the PC';
    return String(actor).startsWith('device:') ? 'from ' + (String(actor).slice(7) || 'a phone') : String(actor);
  }
  // What was approved and by whom. An approval the control level gave by itself says so.
  // "fingerprint key 4750-6556 (device:Pixel)", as an admin task's grant names who approved -> "fingerprint key 4750-6556, sent from Pixel"
  function fingerprintBy(by) {
    const m = /^fingerprint key (\S+)(?: \((.*)\))?$/.exec(String(by == null ? '' : by));
    if (!m) return by ? String(by) : '';
    const from = !m[2] ? '' : m[2] === 'local' ? 'this PC' : m[2].startsWith('device:') ? m[2].slice(7) || 'a phone' : m[2];
    return `fingerprint key ${m[1]}` + (from ? `, sent from ${from}` : '');
  }
  function grantText(grant) {
    if (!grant) return '';
    if (grant.scope === 'admin') return grant.by ? 'with ' + fingerprintBy(grant.by) : 'with your fingerprint';
    const what = scopePhrase(grant.scope, grant.target);
    return grant.auto ? `${what}, automatically by ${grant.by || 'the control level'}` : [what, actorText(grant.by)].filter(Boolean).join(', ');
  }
  // The scopes a finished task may be run again with. An overwrite is asked again as it was; control of the PC is
  // offered only while it is switched on.
  function rerunScopes(plan, pcControl) {
    if (plan && (plan.executor === 'manager' || plan.scope === 'overwrite' || plan.scope === 'admin')) return []; // an admin command is asked again as it was
    return ['read', 'workroom'].concat(pcControl && pcControl !== 'off' ? ['machine'] : []);
  }

  const KIND_LABEL = { plan: 'plan', approval: 'approval', tool: 'tool', say: 'agent', status: 'status', error: 'error', done: 'done' };
  const EVENT_CAP = 300; // the task endpoint returns at most this many events
  function summariseEvents(events) {
    const counts = {};
    for (const e of events || []) counts[e.kind] = (counts[e.kind] || 0) + 1;
    const total = (events || []).length;
    const part = (k, one, many) => (counts[k] ? `${counts[k]} ${counts[k] === 1 ? one : many}` : '');
    const parts = [part('tool', 'tool call', 'tool calls'), part('say', 'message', 'messages'), part('error', 'error', 'errors')].filter(Boolean);
    const head = total >= EVENT_CAP ? `Latest ${total} events` : `${total} event${total === 1 ? '' : 's'}`;
    return { total, counts, line: total ? head + (parts.length ? ': ' + parts.join(', ') : '') : 'No events yet' };
  }
  const eventKey = (e) => `${e.t}|${e.kind}|${e.text}`;

  function summaryOf(task) {
    const p = task.plan || {}, out = {};
    const src = { id: task.id, text: task.text, state: task.state, status: task.status, updated: task.updated, source: task.source,
      actor: task.actor, scope: p.scope, target: p.target, executor: p.executor, project: p.project };
    for (const k of Object.keys(src)) if (src[k] != null) out[k] = src[k];
    return out;
  }
  // Just-created tasks first, then the live list in server order, then older ones.
  function mergeTasks(live, extras, older) {
    const out = [], seen = new Set();
    const add = (t) => { if (t && t.id && !seen.has(t.id)) { seen.add(t.id); out.push(t); } };
    const liveIds = new Set((live || []).map((t) => t.id));
    for (const t of extras || []) if (!liveIds.has(t.id)) add(t);
    for (const t of live || []) add(t);
    for (const t of older || []) add(t);
    return out;
  }

  // A task the dispatcher answered itself, with no agent.
  const isDirect = (plan) => !!plan && (plan.kind === 'reply' || plan.executor === 'dispatcher');
  // An overwrite: the manager copies the files itself. No agent and no model.
  const byManager = (plan) => !!plan && (plan.executor === 'manager' || plan.scope === 'overwrite');
  // The one who speaks and answers is the persona, under the name it was given. The tab and the mode stay "Dispatcher".
  function personaName(ws) {
    const n = ws && ws.persona && typeof ws.persona.name === 'string' ? ws.persona.name.trim() : '';
    return n || 'Dispatcher';
  }
  const execLabel = (id, name) => (id === 'dispatcher' ? name || 'Dispatcher' : id === 'manager' ? 'the manager' : id === 'helper' ? 'the elevation helper' : id ? String(id) : '');
  // The opening sentences of a report, without marks that should not be read aloud: what is said in place of all of it.
  function shortSpeech(text, max) {
    text = String(text == null ? '' : text).replace(/```[\s\S]*?```/g, ' ').replace(/https?:\/\/\S+/g, ' ')
      .replace(/^\s*(?:[#>]+|[-*•]|\d+[.)])\s+/gm, '').replace(/[*`]+/g, '').replace(/\s+/g, ' ').trim();
    max = max || 240;
    if (text.length <= max) return text;
    const head = text.slice(0, max + 1);
    let cut = -1;
    for (let i = 0; i < head.length - 1; i++) if ('.!?'.includes(head[i]) && head[i + 1] === ' ') cut = i + 1;
    return cut >= max * 0.35 ? head.slice(0, cut) : truncate(text, max);
  }
  // What is said aloud. A direct reply is spoken whole; an agent's report is cut to its opening.
  // Approval is never taken by voice: the sentence says where it is given.
  function speechFor(kind, task) {
    task = task || {};
    const plan = task.plan || {};
    if (kind === 'accepted') return 'Task accepted.';
    if (kind === 'working') return 'Working on it.';
    if (kind === 'goodbye') return 'Goodbye.';
    if (kind === 'approval') {
      const scope = task.scope || plan.scope, target = task.target || plan.target, name = plan.room_name || folderName(target);
      if (scope === 'admin') { // approved in the phone app with a fingerprint: never on this screen, and never by voice
        const todo = shortSpeech(plan.summary, 160);
        return `An administrator command is waiting${todo ? ', to do this: ' + todo : '.'}${todo && !/[.!?]$/.test(todo) ? '.' : ''} It needs your fingerprint on your phone.`;
      }
      // Said aloud, so a folder is named and its whole path is not read out.
      const what = scope === 'overwrite' ? 'overwriting the original' + (name ? ' of ' + name : '') : scope === 'workroom' ? 'work in ' + (target || 'a workroom copy')
        : scopePhrase(scope, target);
      const why = scope === 'overwrite' ? '' : shortSpeech(plan.summary, 160); // an overwrite's summary is the sentence above, with the path in it
      return `Your approval is needed${what ? ' for ' + what : ''}${why ? ', to do this: ' + why : '.'}${why && !/[.!?]$/.test(why) ? '.' : ''} You can allow it or not on the screen.`;
    }
    if (kind === 'finished') {
      if (isDirect(plan) && task.result) return shortSpeech(task.result, 1200);
      if (task.spoken) return shortSpeech(task.spoken, 1200); // the agent's report as the persona says it: said whole, in place of the cut report
      const brief = shortSpeech(task.result, 260) || truncate(task.status, 160);
      return 'Task finished.' + (brief ? ' ' + brief : '');
    }
    if (kind === 'failed') {
      const tail = shortSpeech(task.error, 160) || truncate(task.status, 160);
      return (isDirect(plan) ? 'That did not work.' : 'Task failed.') + (tail ? ' ' + tail : '');
    }
    if (kind === 'denied') return 'That was denied, so nothing ran.';
    if (kind === 'cancelled') return 'That was cancelled.';
    return '';
  }
  const SAY_KIND = { needs_approval: 'approval', done: 'finished', failed: 'failed', denied: 'denied', cancelled: 'cancelled' };
  // What to say for a task as it stands now; '' while it is still being planned or is running.
  const spokenFor = (task) => (task && SAY_KIND[task.state] ? speechFor(SAY_KIND[task.state], task) : '');
  // Which state changes to say aloud. prev is null on the first poll, which only records states.
  // "accepted" is said when an agent takes the task on, so a question the dispatcher answers itself is not announced twice.
  function transitions(prev, tasks, isMine) {
    const next = Object.assign({}, prev || {}), say = [];
    for (const t of tasks || []) {
      const was = next[t.id];
      next[t.id] = t.state;
      if (!prev || was === t.state || !isMine(t.id)) continue;
      if (t.state === 'needs_approval') say.push({ kind: 'approval', task: t });
      else if (t.state === 'done') say.push({ kind: 'finished', task: t });
      else if (t.state === 'failed') say.push({ kind: 'failed', task: t });
      else if ((t.state === 'queued' || t.state === 'running') && (was === undefined || was === 'planning')) say.push({ kind: 'accepted', task: t });
    }
    return { next, say };
  }
  // What is said when an agent takes a task on: the persona's own acknowledgement when it gave one, the stock sentence
  // otherwise. Never both.
  const ackSpeech = (task, stock) => (task && task.say ? shortSpeech(task.say, 600) : speechFor(stock || 'working'));
  const GOING = ['planning', 'queued', 'running'];
  // The face that goes with the persona's line a task shows now: its acknowledgement while the task is going, its reply or
  // its spoken report once it is done. '' when what is shown is not the persona's own line.
  function lineMood(task) {
    if (!task || !task.mood) return '';
    if (task.state === 'done') return (isDirect(task.plan) ? task.result : task.spoken) ? String(task.mood) : '';
    return GOING.includes(task.state) && task.say ? String(task.mood) : '';
  }
  // How lively the dispatcher glob is for each face: livelier when it is happy, calmer when it is sad or worried.
  const MOOD_ENERGY = { content: 0.45, happy: 0.8, laughing: 0.95, excited: 1, curious: 0.65, proud: 0.7, surprised: 0.85, wink: 0.7, love: 0.65,
    focused: 0.55, skeptical: 0.45, confused: 0.5, worried: 0.28, sad: 0.18 };
  const moodEnergy = (mood, base) => (Object.prototype.hasOwnProperty.call(MOOD_ENERGY, mood) ? MOOD_ENERGY[mood] : base == null ? 0.5 : base);
  // What stage().voice() is given while a line is shown or spoken: the mood word as the caption, and its energy.
  function moodLook(mood, base, speaking, level) {
    const known = Object.prototype.hasOwnProperty.call(MOOD_ENERGY, mood);
    return { caption: known ? String(mood) : base && base.caption ? base.caption : '', energy: moodEnergy(mood, base && base.energy), level: level || 0, speaking: !!speaking };
  }
  // How long a line that is only shown keeps its face on the glob: about the time it takes to read.
  const lingerMs = (text) => Math.max(3000, Math.min(12000, 1500 + 55 * String(text == null ? '' : text).length));
  // The promise's value, or null when it fails or takes longer than ms.
  function within(promise, ms) {
    return new Promise((done) => {
      const timer = setTimeout(() => done(null), ms);
      Promise.resolve(promise).then((v) => { clearTimeout(timer); done(v == null ? null : v); }, () => { clearTimeout(timer); done(null); });
    });
  }
  // Words that end a spoken conversation when they are all that was said. name: what the persona is called, which may follow them.
  const closingWords = (s) => String(s == null ? '' : s).toLowerCase().replace(/[’‘]/g, "'").replace(/[^a-z' ]+/g, ' ').replace(/\s+/g, ' ').trim();
  function isClosing(text, name) {
    const said = closingWords(text), who = closingWords(name).replace(/'/g, '');
    return new RegExp("^(?:(?:ok|okay|alright|right|thanks|thank you|no|nope|no thanks|no thank you) )*(?:stop listening|good ?bye|bye(?: bye)?|that'?s all|that is all"
      + "|that will be all|end (?:the |this )?conversation|we are done|we're done|i'?m done|i am done)(?: (?:for now|for today|thanks|thank you|then|bmo|dispatcher"
      + (who ? '|' + who : '') + '))*$').test(said);
  }

  const REC_TYPES = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/wav'];
  const pickMime = (supported) => REC_TYPES.find((t) => { try { return supported(t); } catch (e) { return false; } }) || '';
  const baseMime = (t) => String(t || '').split(';')[0].trim().toLowerCase() || 'audio/webm';
  // What to do after a SpeechRecognition error code.
  function srAction(code) {
    if (code === 'aborted') return 'ignore';
    if (code === 'no-speech') return 'retry';
    if (code === 'audio-capture') return 'stop';
    return 'fallback';
  }
  const INSECURE = 'Browsers only open the microphone on https or localhost pages, and this page is neither. Type the task instead.';
  function micError(name, secure) {
    if (secure === false) return INSECURE;
    if (['NotAllowedError', 'PermissionDeniedError', 'SecurityError', 'not-allowed', 'service-not-allowed'].includes(name)) {
      return 'The microphone is blocked for this page. Allow it in the site settings (the icon beside the address), or in the app\'s permissions on a phone, then tap the microphone again.';
    }
    if (['NotFoundError', 'DevicesNotFoundError', 'audio-capture'].includes(name)) return 'No microphone was found on this device.';
    if (['NotReadableError', 'TrackStartError'].includes(name)) return 'The microphone is in use by another program.';
    return `The microphone could not be started (${name || 'unknown error'}).`;
  }
  function rms(bytes) {
    let s = 0;
    for (let i = 0; i < bytes.length; i++) { const v = (bytes[i] - 128) / 128; s += v * v; }
    return bytes.length ? Math.sqrt(s / bytes.length) : 0;
  }
  // step(level, nowMs) -> true once speech has been heard and then quietMs of silence followed.
  function silenceTracker(quietMs) {
    let noise = 0, n = 0, spoke = false, quietAt = 0;
    return function step(level, now) {
      if (n < 4) { noise += level; n++; return false; } // the first samples set the noise floor
      const threshold = Math.min(0.08, Math.max(0.025, (noise / 4) * 2.5));
      if (level > threshold) { spoke = true; quietAt = 0; return false; }
      if (!spoke) return false;
      if (!quietAt) quietAt = now;
      return now - quietAt >= quietMs;
    };
  }

  // tools: for local models, the ones that can use tools (work in the workroom); the others are marked as answering only.
  function modelOptions(models, tools) {
    const list = (Array.isArray(models) ? models : []).map((m) => (m && typeof m === 'object'
      ? { id: String(m.id || m.name || ''), label: String(m.label || m.name || m.id || '') }
      : { id: String(m == null ? '' : m), label: String(m == null ? '' : m) })).filter((m) => m.id);
    if (!Array.isArray(tools)) return list;
    return list.map((m) => (tools.includes(m.id) ? m : { id: m.id, label: m.label + ' (answers only)' }));
  }

  // Audit entries: read the documented fields, tolerate common spellings of the rest.
  function auditEntry(e) {
    e = e && typeof e === 'object' ? e : {};
    const pick = (...keys) => { for (const k of keys) if (e[k] != null) return e[k]; return null; };
    let t = pick('t', 'ts', 'time', 'at');
    if (typeof t === 'string') { const ms = Date.parse(t); t = isNaN(ms) ? Number(t) : ms / 1000; }
    const known = ['seq', 't', 'ts', 'time', 'at', 'type', 'kind', 'event', 'task', 'task_id', 'actor', 'data', 'hash', 'prev', 'prev_hash'];
    let data = e.data;
    if (data === undefined) { data = {}; for (const k of Object.keys(e)) if (!known.includes(k)) data[k] = e[k]; }
    const seq = e.seq == null ? NaN : Number(e.seq);
    return {
      seq: Number.isFinite(seq) ? seq : null, t: typeof t === 'number' && isFinite(t) ? t : null,
      type: String(pick('type', 'kind', 'event') || ''), task: String(pick('task', 'task_id') || ''), actor: String(pick('actor') || ''),
      data, hash: String(pick('hash') || ''), prev: String(pick('prev', 'prev_hash') || ''),
    };
  }
  function valueText(v) {
    if (v == null) return '';
    if (typeof v === 'string') return v;
    if (typeof v === 'number' || typeof v === 'boolean') return String(v);
    if (Array.isArray(v) && v.every((x) => x == null || typeof x !== 'object')) return v.join(', ');
    try { return JSON.stringify(v); } catch (e) { return String(v); }
  }
  function dataLines(data) {
    if (data == null || data === '') return [];
    if (typeof data !== 'object' || Array.isArray(data)) return [['', valueText(data)]];
    return Object.keys(data).filter((k) => data[k] != null && data[k] !== '').map((k) => [k.replace(/_/g, ' '), valueText(data[k])]);
  }
  const auditText = (data, max) => truncate(dataLines(data).map(([k, v]) => (k ? k + ': ' + v : v)).join(' · '), max);

  /* ---- chat: each task is one exchange between the user and the dispatcher */
  // Does the cached full task need fetching again? s is its summary in the live list, if it is there.
  function needsRefresh(s, t) {
    if (!s) return stateInfo(t.state).active;
    return s.state !== t.state || s.status !== t.status || Math.abs((s.updated || 0) - (t.updated || 0)) >= 1;
  }
  // The same for a chat row, except that a finished task is not fetched again over its status wording alone.
  function chatStale(s, t) {
    if (s && s.state === t.state && !stateInfo(t.state).active && Math.abs((s.updated || 0) - (t.updated || 0)) < 1) return false;
    return needsRefresh(s, t);
  }
  // Cost and turns belong to an agent's run; a direct reply has neither, and nor has a copy the manager makes itself
  // or a command the elevation helper runs.
  function taskFacts(t) {
    const direct = isDirect(t.plan) || byManager(t.plan) || isAdmin(t.plan);
    return [!direct && money(t.cost_usd) ? 'Cost ' + money(t.cost_usd) : '', !direct && t.turns != null ? `${t.turns} turn${t.turns === 1 ? '' : 's'}` : '',
      t.started && t.ended ? 'took ' + duration(t.ended - t.started) : ''].filter(Boolean);
  }
  // Clock time for today, date and time for other days.
  function when(t, now) {
    const d = new Date(t * 1000);
    if (t == null || isNaN(d)) return '';
    const n = new Date((now == null ? Date.now() / 1000 : now) * 1000), hm = `${pad(d.getHours())}:${pad(d.getMinutes())}`;
    const today = d.getFullYear() === n.getFullYear() && d.getMonth() === n.getMonth() && d.getDate() === n.getDate();
    return today ? hm : `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${hm}`;
  }
  function clip(text, maxChars, maxLines) {
    text = String(text == null ? '' : text);
    const lines = text.split('\n');
    let out = lines.length > maxLines ? lines.slice(0, maxLines).join('\n') : text;
    if (out.length > maxChars) out = out.slice(0, maxChars);
    return out.length < text.length ? { text: out.trimEnd() + '…', cut: true } : { text, cut: false };
  }
  const atBottom = (scrollHeight, scrollTop, clientHeight, slack) => scrollHeight - scrollTop - clientHeight <= (slack == null ? 40 : slack);
  // Whether the conversation keeps following its end after a scroll event. Reaching the end starts it, moving up stops it;
  // anything else (the box was resized, or the content grew, before the event arrived) leaves it as it was.
  function stickAfter(stick, prevTop, top, scrollHeight, clientHeight) {
    if (atBottom(scrollHeight, top, clientHeight)) return true;
    return top < prevTop - 2 ? false : stick;
  }

  const AVATAR = { planning: 'working', queued: 'working', running: 'working', needs_approval: 'attention', done: 'done', failed: 'failed' };
  const avatarState = (state) => AVATAR[state] || 'idle';
  const EXEC_NAME = { claude: 'Claude Code', gemini: 'Gemini', local: 'the local model', helper: 'The elevation helper' };
  const ADMIN_VERB = { planning: "I'm going to ask to run", needs_approval: 'I want to run', queued: "I'm running", running: "I'm running", denied: 'I wanted to run',
    failed: 'I asked to run', cancelled: 'I was going to run' };
  const SEND_VERB = { planning: "I'm going to send", needs_approval: 'I want to send', queued: "I'm sending", running: "I'm sending", denied: 'I wanted to send' };
  const COPY_VERB = { planning: "I'm going to copy", needs_approval: 'I want to copy', queued: "I'm copying", running: "I'm copying", denied: 'I wanted to copy',
    failed: 'I tried to copy', cancelled: 'I was going to copy' };
  // The plan in plain words. A grant, once given, says how far the agent may really reach.
  function planSentence(plan, grant, state) {
    if (!plan || isDirect(plan)) return ''; // nobody was sent: the answer itself is all there is to show
    const summary = String(plan.summary == null ? '' : plan.summary).trim();
    if (byManager(plan)) { // an overwrite: nobody is sent, the manager copies the files; the summary says how many
      return `${COPY_VERB[state] || 'I copied'} what changed in the workroom copy${plan.room_name ? ' of ' + plan.room_name : ''} over ${plan.target || 'the original'}.`
        + (summary ? ' The plan: ' + summary : '');
    }
    if (isAdmin(plan)) { // one command, run by the elevation helper: nobody is sent
      return `${ADMIN_VERB[state] || 'I ran'} one command as administrator on this PC.`
        + (state === 'needs_approval' || state === 'planning' ? ' It runs only after you approve it on your phone with your fingerprint.' : '') + (summary ? ' The plan: ' + summary : '');
    }
    const who = (EXEC_NAME[plan.executor] || (plan.executor ? String(plan.executor) : 'an agent')) + (plan.model ? ` (${plan.model})` : '');
    const scope = grant && grant.scope ? grant.scope : plan.scope, target = grant && grant.scope ? grant.target : plan.target;
    const verb = SEND_VERB[state] || 'I sent';
    let line;
    if (scope === 'workroom') {
      line = `${verb} ${who} to work in ${plan.project ? 'a workroom copy of ' + plan.project : target || 'a scratch room'}.`;
    } else {
      let access = '';
      if (scope === 'read') access = 'read-only access';
      else if (scope === 'machine') access = 'control of this PC';
      else if (scope === 'project') access = 'access to change files in ' + (target && target !== plan.project ? 'the ' + target + ' project' : plan.project ? 'that project' : 'one project');
      else if (scope === 'drive') access = 'access to change files anywhere on ' + (target ? 'drive ' + target : 'one drive');
      else if (scope) access = String(scope) + ' access';
      line = `${verb} ${who}${plan.project ? ' into ' + plan.project : ''}${access ? ' with ' + access : ''}.`;
    }
    return summary ? line + ' The plan: ' + summary : line;
  }
  // What a chat row is built from: the full task when it is cached, the newer state from its summary laid over it.
  function chatTask(s, full) {
    if (!full) return Object.assign({}, s, { partial: true });
    // A state the cached task has not reached yet: what came of it (the result, the persona's words) is still to be fetched.
    if (s && (s.updated || 0) > (full.updated || 0)) return Object.assign({}, full, { state: s.state, status: s.status, updated: s.updated }, s.state !== full.state ? { partial: true } : null);
    return full;
  }
  const PLANNING_LINE = 'Working out who should do this…';
  // One exchange: the user's message, then what the dispatcher says back in the task's current state.
  function exchangeOf(t, now) {
    t = t || {};
    const state = t.state, status = String(t.status == null ? '' : t.status).trim();
    const plan = t.plan || (t.executor || t.scope ? { executor: t.executor, project: t.project, scope: t.scope, target: t.target } : null);
    const from = t.actor && t.actor !== 'local' ? actorText(t.actor) : '';
    const x = { id: t.id, state, avatar: avatarState(state), plan: planSentence(plan, t.grant, state), ask: false, live: '', activity: false, end: null,
      me: { text: t.text ? String(t.text) : '(no text)', how: t.source === 'voice' ? 'spoken' : 'typed',
        meta: [(t.source === 'voice' ? 'Spoken' : 'Typed') + (from ? ' ' + from : ''), when(t.created, now)].filter(Boolean).join(' · ') } };
    const direct = isDirect(plan), result = t.result ? String(t.result) : '';
    const facts = direct ? '' : taskFacts(t).join(' · ');
    x.direct = direct;
    x.service = t.service && t.service.key ? t.service : null; // the service this job waits for, or failed for want of
    x.admin = isAdmin(plan); // its result is a command's output, shown as it was printed
    // The room an agent worked in, once the task has ended: its changes can be reviewed and copied to the original from there.
    x.room = t.room && t.room.id && !stateInfo(state).active ? t.room : null;
    // The persona's own lines: what it said when it put an agent on the job, and the face that goes with what it says now.
    x.say = t.say ? String(t.say) : '';
    x.mood = lineMood(t);
    if (state === 'planning') x.live = x.service && status ? status : PLANNING_LINE; // held for a service: it says which
    else if (state === 'needs_approval') { if (t.plan) x.ask = true; else x.live = 'Your approval is needed. Loading the details…'; }
    else if (state === 'queued' || state === 'running') { x.live = status || (state === 'queued' ? 'Waiting to start…' : 'Working…'); x.activity = true; }
    else if (state === 'done') {
      // spoken: the agent's report as the persona says it; the written report (text) stays reachable under it.
      // chat: the line this answer is rated by. persona: the bubble is the persona's own line.
      const spoken = !direct && t.spoken ? String(t.spoken) : '';
      x.end = { tone: 'done', note: result || spoken ? '' : t.partial ? (direct ? 'Answered.' : status || 'Finished.') : direct ? 'There was no answer to give.' : 'The agent finished without a written report.',
        error: '', text: result, facts, rerun: false, spoken, chat: rateId(t), persona: !!(spoken || (direct && result)) };
    } else if (state === 'failed') {
      // An admin command's failure comes from the PC as a clause ("nobody approved it … in time, so nothing was run"): made a sentence.
      const why = String(t.error || status || ''), said = x.admin && why ? why.charAt(0).toUpperCase() + why.slice(1) + (/[.!?]$/.test(why) ? '' : '.') : why;
      x.end = { tone: 'failed', note: 'That did not work.', error: said, text: result, facts, rerun: true };
    } else if (state === 'cancelled') {
      x.end = { tone: 'cancelled', note: 'This was cancelled before it finished.', error: '', text: result, facts, rerun: true };
    } else if (state === 'denied') {
      x.end = { tone: 'denied', note: x.admin ? 'This was not allowed, so nothing was run.' : 'Approval was denied, so nothing ran.', error: '', text: '', facts: '', rerun: true };
    } else x.live = status || stateInfo(state).label;
    return x;
  }
  // Oldest first. The server lists newest first; once every row's creation time is known, that decides.
  function chatOrder(newestFirst, createdOf) {
    const rows = (newestFirst || []).slice().reverse(), keys = rows.map(createdOf);
    if (!keys.every((k) => typeof k === 'number' && isFinite(k))) return rows;
    return rows.map((t, i) => [t, keys[i], i]).sort((a, b) => a[1] - b[1] || a[2] - b[2]).map((r) => r[0]);
  }

  /* ---- the persona: rating its lines, its settings, what it knows, and the pack for BiMo */
  // The persona line a task's answer is rated by: its direct reply, or its spoken report. '' when there is nothing to rate.
  function rateId(task) {
    if (!task || task.state !== 'done' || !task.chat) return '';
    return (isDirect(task.plan) ? task.result : task.spoken) ? String(task.chat) : '';
  }
  // How a line stands: the two toggles, and what the "Not like that" form holds.
  function rateOf(line) {
    line = line || {};
    return { good: line.rating === 'good', bad: line.rating === 'bad', better: line.better ? String(line.better) : '', lesson: line.lesson ? String(line.lesson) : '' };
  }
  // "Good" is a toggle: tapping it again takes the rating back.
  const goodBody = (id, line) => ({ id, rating: line && line.rating === 'good' ? null : 'good' });
  // Saving the "Not like that" form. Both fields are optional: with neither, the line is only marked. A correction that was
  // emptied is cleared; a rule is sent only when it is new, because each one sent is added to the rules.
  function feedbackBody(id, line, form) {
    const now = rateOf(line), f = form || {};
    const better = String(f.better == null ? '' : f.better).trim().slice(0, 1500);
    const lesson = String(f.lesson == null ? '' : f.lesson).replace(/\s+/g, ' ').trim().slice(0, 240);
    const body = { id, rating: 'bad' };
    if (better !== now.better) body.better = better;
    if (lesson && lesson !== now.lesson) body.lesson = lesson;
    return body;
  }
  const feedbackNote = (r) => (r && r.rule_added ? 'Noted, and added to its rules.' : 'Noted.');
  // "12 exchanges, 4 marked good, 1 corrected, 5 things known, 2 rules", from the persona's counts or from a pack it built.
  function personaCounts(c) {
    c = c && typeof c === 'object' ? c : {};
    const n = (v) => (typeof v === 'number' && isFinite(v) && v > 0 ? Math.round(v) : 0), some = (k, one, many) => `${k} ${k === 1 ? one : many}`;
    return [some(n(c.exchanges), 'exchange', 'exchanges'), `${n(c.good != null ? c.good : c.liked)} marked good`, `${n(c.corrected)} corrected`,
      some(n(c.facts) + n(c.notes), 'thing known', 'things known'), some(n(c.rules), 'rule', 'rules')].join(', ');
  }
  const MAX_RULES = 30;
  const ruleText = (v) => String(v == null ? '' : v).replace(/\s+/g, ' ').trim().slice(0, 240);
  const cleanRules = (list) => { const out = []; for (const r of (Array.isArray(list) ? list : []).map(ruleText)) if (r && !out.includes(r)) out.push(r); return out; };
  // The list with one more rule; the same list when the rule is empty, already there, or there is no room.
  function addRule(rules, text) {
    const list = cleanRules(rules), rule = ruleText(text);
    return !rule || list.includes(rule) || list.length >= MAX_RULES ? list : list.concat(rule);
  }
  // What Save sends: only the fields of the persona that differ from what the PC holds. {} when nothing changed.
  // An emptied character or style means "the default", so it only counts when the default is not what is set now.
  function cardPatch(card, draft, defaults) {
    card = card || {}; draft = draft || {}; defaults = defaults || {};
    const out = {}, text = (v) => String(v == null ? '' : v).trim(), name = (v) => text(v).replace(/\s+/g, ' ');
    for (const k of ['name', 'owner_name']) if (k in draft && name(draft[k]) !== name(card[k])) out[k] = name(draft[k]);
    for (const k of ['character', 'style']) {
      if (!(k in draft)) continue;
      const want = text(draft[k]);
      if ((want || text(defaults[k])) !== text(card[k])) out[k] = want;
    }
    for (const k of ['wit', 'initiative', 'temperature']) {
      const v = draft[k];
      if (typeof v === 'number' && isFinite(v) && Math.abs(v - (typeof card[k] === 'number' ? card[k] : 0)) > 0.004) out[k] = Math.round(v * 100) / 100;
    }
    if ('length' in draft && draft.length && draft.length !== card.length) out.length = draft.length;
    for (const k of ['learn', 'greet', 'report']) if (k in draft && !!draft[k] !== !!card[k]) out[k] = !!draft[k];
    if (Array.isArray(draft.rules)) {
      const rules = cleanRules(draft.rules);
      if (JSON.stringify(rules) !== JSON.stringify(cleanRules(card.rules))) out.rules = rules;
    }
    return out;
  }
  // Why a change cannot be sent at all, in a sentence; '' when it can. The PC checks the rest and answers in a sentence too.
  const cardProblem = (patch) => (patch && 'name' in patch && !patch.name ? 'Give it a name: 1 to 24 letters, digits or spaces.' : '');
  const levelText = (v, max) => { const p = v / (max || 1); return `${p < 0.34 ? 'low' : p < 0.67 ? 'medium' : 'high'} (${v.toFixed(2)})`; };
  // The four lines it keeps about its owner, as the page names them to the reader.
  const OWNER_LINES = [['traits', 'Your personality'], ['style', 'How you talk'], ['habits', 'Your habits'], ['hobbies', 'Your interests']];
  const itemsOf = (v) => (Array.isArray(v) ? v.filter((x) => typeof x === 'string' && x.trim()) : []);
  const ownerEmpty = (o) => !o || (OWNER_LINES.every(([k]) => !String(o[k] == null ? '' : o[k]).trim()) && !itemsOf(o.facts).length && !itemsOf(o.notes).length);
  function ownerPatch(owner, draft) {
    owner = owner || {}; draft = draft || {};
    const out = {}, line = (v) => String(v == null ? '' : v).replace(/\s+/g, ' ').trim().slice(0, 240);
    for (const [k] of OWNER_LINES) if (k in draft && line(draft[k]) !== line(owner[k])) out[k] = line(draft[k]);
    return out;
  }
  // The newest reply or spoken report for each task: how a rating already given is found again after a reload.
  function linesByTask(lines) {
    const out = new Map();
    for (const l of lines || []) {
      if (!l || !l.task || (l.kind !== 'reply' && l.kind !== 'report')) continue;
      const old = out.get(l.task);
      if (!old || (l.t || 0) >= (old.t || 0)) out.set(l.task, l);
    }
    return out;
  }
  const LINE_KIND = { ack: 'Acknowledgement', report: 'Report on a task', greet: 'Greeting' };
  // One line of the conversation log as the review list shows it: the corrected words when there are some, marked as such.
  function lineView(line, now) {
    line = line || {};
    const reply = line.reply ? String(line.reply) : '', better = line.better ? String(line.better) : '';
    return { you: line.user ? String(line.user) : '', text: better || reply, corrected: !!better, original: better && reply !== better ? reply : '',
      lesson: line.lesson ? String(line.lesson) : '',
      meta: [when(line.t, now), LINE_KIND[line.kind] || '', line.source === 'voice' ? 'spoken' : line.source === 'text' ? 'typed' : '', line.mood ? String(line.mood) : '']
        .filter(Boolean).join(' · ') };
  }
  const GREETS_SHOWN = 4;
  // The chat's rows, oldest first: the exchanges, with the persona's greetings set between them by time. A greeting from
  // before the oldest exchange shown is left out.
  function chatRows(ordered, greets, createdOf) {
    const rows = (ordered || []).slice(), times = rows.map(createdOf), isNum = (v) => typeof v === 'number' && isFinite(v);
    const known = times.filter(isNum), from = known.length ? Math.min(...known) : -Infinity;
    const gs = (greets || []).filter((g) => g && g.id && g.kind === 'greet' && g.reply && isNum(g.t) && g.t >= from).sort((a, b) => a.t - b.t).slice(-GREETS_SHOWN);
    const out = [];
    let gi = 0;
    rows.forEach((t, i) => {
      while (gi < gs.length && isNum(times[i]) && gs[gi].t < times[i]) out.push({ id: gs[gi].id, greet: gs[gi++] });
      out.push(t);
    });
    while (gi < gs.length) out.push({ id: gs[gi].id, greet: gs[gi++] });
    return out;
  }

  /* ---- voice learning: the settings page puts what the PC measured into plain words */
  // The speech service names a voice by language, then f or m, then a name: bm_george.
  const VOICE_LANG = { a: 'American English', b: 'British English', e: 'Spanish', f: 'French', h: 'Hindi', i: 'Italian', j: 'Japanese',
    p: 'Portuguese', z: 'Chinese' };
  function voiceName(id) {
    const m = /^([a-z])([fm])_(.+)$/.exec(String(id || ''));
    if (!m) return String(id || '');
    return m[3].charAt(0).toUpperCase() + m[3].slice(1) + (m[2] === 'f' ? ' (female)' : ' (male)');
  }
  // [{label, voices: [{id, name}]}]: English first, then the other languages by name, the voices in each by name.
  function voiceGroups(voices) {
    const groups = new Map();
    for (const id of Array.isArray(voices) ? voices : []) {
      const m = /^([a-z])[fm]_.+$/.exec(String(id || '')), label = (m && VOICE_LANG[m[1]]) || 'Other voices';
      if (!id) continue;
      if (!groups.has(label)) groups.set(label, []);
      groups.get(label).push({ id: String(id), name: voiceName(id) });
    }
    const rank = (l) => (l === 'British English' ? 0 : l === 'American English' ? 1 : l === 'Other voices' ? 3 : 2);
    return [...groups.entries()].sort((a, b) => rank(a[0]) - rank(b[0]) || a[0].localeCompare(b[0]))
      .map(([label, list]) => ({ label, voices: list.sort((a, b) => a.name.localeCompare(b.name)) }));
  }
  // Was the recogniser unsure about this recording?
  const unsure = (u) => !!u && ((typeof u.logprob === 'number' && u.logprob < -0.6) || (typeof u.no_speech === 'number' && u.no_speech > 0.4));
  // The measured part of the learned profile as [label, sentence] rows. Fields that are missing leave their row out.
  function profileLines(p) {
    if (!p || typeof p !== 'object') return [];
    const num = (v) => (typeof v === 'number' && isFinite(v) ? String(Math.round(v)) : '');
    const pace = p.pace || {}, gap = p.pauses || {}, lv = p.level || {}, pitch = p.pitch || {}, rec = p.recogniser || {}, out = [];
    if (num(pace.wpm)) {
      out.push(['Pace', `About ${num(pace.wpm)} words a minute` + (num(pace.articulation_wpm) && num(pace.articulation_wpm) !== num(pace.wpm) ? `, or ${num(pace.articulation_wpm)} when the pauses are left out.` : '.')]);
    }
    if (num(gap.median_ms)) {
      out.push(['Pauses', `A pause inside a sentence usually lasts about ${num(gap.median_ms)} ms` + (num(gap.p95_ms) ? `, and the long ones about ${num(gap.p95_ms)} ms.` : '.')]);
    }
    if (num(lv.speech_db)) {
      const snr = typeof lv.snr_db === 'number' && isFinite(lv.snr_db) ? lv.snr_db : null;
      out.push(['Loudness and background', `Your voice comes in at ${num(lv.speech_db)} dB` + (num(lv.noise_db) ? ` and the room at ${num(lv.noise_db)} dB` : '')
        + (snr == null ? '.' : `${num(lv.noise_db) ? ':' : ','} ${num(snr)} dB ${num(lv.noise_db) ? 'apart' : 'above the background'}, which is ${snr >= 25 ? 'clear' : snr >= 15 ? 'good enough' : 'noisy'}.`)
        + (lv.clipped_pct > 0 ? ` ${lv.clipped_pct}% of the sound was too loud for the microphone.` : '')]);
    }
    if (num(pitch.median_hz)) {
      out.push(['Pitch', `Around ${num(pitch.median_hz)} Hz` + (num(pitch.low_hz) && num(pitch.high_hz) ? `, moving between ${num(pitch.low_hz)} and ${num(pitch.high_hz)} Hz.` : '.')]);
    }
    if (typeof rec.low_confidence_pct === 'number' || typeof rec.corrected_pct === 'number') {
      const low = rec.low_confidence_pct, fix = rec.corrected_pct;
      out.push(['How sure the recogniser was', [typeof low === 'number' ? (low > 0 ? `It was unsure about ${num(low)}% of the recordings.` : 'It was sure about every recording.') : '',
        typeof fix === 'number' ? (fix > 0 ? `${num(fix)}% needed their words corrected.` : 'None needed correcting.') : ''].filter(Boolean).join(' ')]);
    }
    return out;
  }

  const pure = { STATES, stateInfo, stateClass, SCOPE_ORDER, SCOPE_NAME, scopeRank, scopeName, oldScope, scopePhrase, folderName, narrowerScopes, approvalChoices,
    LEVEL_NAMES, PC_LABEL, levelInfo, levelChip, autoLines, levelNeedsConfirm, pcNeedsConfirm, LEVEL_ASK, levelEditable, consentQueue, consentPick, consentTone, consentTitle, askedBy,
    consentView, byManager, rerunScopes, grantText, fingerprintBy, isAdmin, dockTasks, downNote, clock, stamp, duration,
    money, truncate, actorText, summariseEvents, eventKey, summaryOf, mergeTasks, speechFor, transitions, pickMime, baseMime, srAction, micError,
    rms, silenceTracker, modelOptions, auditEntry, valueText, dataLines, auditText, needsRefresh, chatStale, taskFacts, when, clip, atBottom,
    avatarState, planSentence, chatTask, exchangeOf, chatOrder, PLANNING_LINE, stickAfter,
    isDirect, execLabel, shortSpeech, spokenFor, isClosing, voiceName, voiceGroups, unsure, profileLines,
    personaName, ackSpeech, lineMood, MOOD_ENERGY, moodEnergy, moodLook, lingerMs, within, rateId, rateOf, goodBody, feedbackBody, feedbackNote,
    personaCounts, addRule, cardPatch, cardProblem, levelText, OWNER_LINES, ownerEmpty, ownerPatch, linesByTask, lineView, chatRows };
  if (typeof module === 'object' && module && module.exports) module.exports = pure;
  if (!CBM || typeof CBM.registerMode !== 'function') return;

  /* ---------------------------------------------------------------- state */
  const h = CBM.h, sv = CBM.sv;
  const isRemote = !['127.0.0.1', 'localhost', '[::1]', '::1'].includes(location.hostname);
  const VIEWS = [['chat', 'Chat'], ['tasks', 'Tasks'], ['workroom', 'Workroom'], ['audit', 'Audit log'], ['settings', 'Settings']];
  const AUDIT_PAGE = 200, AUDIT_TASK_LIMIT = 1000;
  const CHAT_MAX = 25, CHAT_KNOWN = 60, CHAT_FETCHES = 4; // exchanges shown, summaries remembered, task requests at once
  const nowS = () => Date.now() / 1000;

  function load(key, fallback) {
    try { const v = JSON.parse(localStorage.getItem(key)); return v == null ? fallback : v; } catch (e) { return fallback; }
  }
  function save(key, value) {
    try { localStorage.setItem(key, JSON.stringify(value)); } catch (e) { /* storage blocked: the choice lasts until reload */ }
  }
  const stored = load('cbm.dispatch.prefs', {});
  const prefs = Object.assign({ executor: '', models: {}, autoSend: false, speak: null, engine: 'auto' },
    stored && typeof stored === 'object' && !Array.isArray(stored) ? stored : {});
  if (!prefs.models || typeof prefs.models !== 'object') prefs.models = {};
  const savePrefs = () => save('cbm.dispatch.prefs', prefs);
  const storedMine = load('cbm.dispatch.mine', []);
  const mine = new Set(Array.isArray(storedMine) ? storedMine : []); // tasks sent from this device: these get spoken replies
  function addMine(id) { mine.add(id); save('cbm.dispatch.mine', [...mine].slice(-60)); }

  const st = {
    root: null, side: null, el: { src: 'text', clip: null, heardText: '' }, cel: { src: 'text', clip: null, heardText: '' }, view: 'chat', sel: '', task: null, taskErr: '', taskBusy: false, fast: 0,
    extras: [], cards: new Map(),
    older: null, olderBusy: false, olderErr: '', models: null, modelsErr: '', modelsAt: 0, modelsBusy: false, server: null, serverBusy: false,
    sending: false, sendErr: '', act: '', actId: '', actErr: '', confirmMachine: '', rerunScope: '', promptOpen: false,
    chat: { known: [], shown: [], full: new Map(), created: new Map(), busy: new Set(), queue: [], err: new Map(), rows: new Map(), open: new Set(),
      wide: new Set(), listed: false, listBusy: false, listAt: 0, stick: true, top: 0, timer: 0, stage: null, stageBad: false, jump: '',
      mood: '', moodTimer: 0, moodTalking: false,
      sessionSince: (() => { try { return Number(W.localStorage && W.localStorage.getItem('dp_session_since') || 0); } catch (e) { return 0; } })(),
      sessionMode: 'current', focusTask: '', sessOpen: false },
    feedKeys: [], feedTask: '', feedStick: true, prev: null, dockRow: null, dockNote: null, dockItems: new Map(), pop: null,
    focus: null, scroll: 0, wantDetail: false, scopeWant: null, scopeBusy: false, serverAt: 0,
    audit: { map: new Map(), head: null, task: null, type: '', busy: false, err: '', token: 0, loaded: false, exhausted: false, capped: false,
      open: new Set(), verify: null, verifying: false, verifyErr: '', seen: '', barTasks: '' },
    remote: { info: null, err: '', busy: false, confirm: '', revoking: '', pairName: '', pairing: false, pairErr: '', paired: null },
    // voice learning (Settings): what the PC reports, the recordings listed for review, and the buttons in flight
    talk: { info: null, err: '', busy: false, at: 0, saving: false, saveErr: '', voiceWant: null, testing: false, items: [], more: false, listed: false,
      listBusy: false, listErr: '', rows: new Map(), edits: new Map(), acting: new Map(), rowErr: new Map(), confirmDel: '', delTimer: 0, playing: '',
      audio: null, built: null, building: false, buildErr: '', erase: false, erasing: false, eraseErr: '' },
    // the persona: what the PC reports, the unsaved changes to it (draft, own), every line known with its rating (lines,
    // byTask), the rating forms that are open (forms), and the list under "What it said" (said)
    persona: { info: null, err: '', busy: false, at: 0, draft: {}, gen: 0, saving: false, saveErr: '', reset: false, ruleText: '',
      own: {}, ownSaving: false, ownErr: '', noteText: '', noteBusy: false, confirmRm: '', rmTimer: 0, rmBusy: '', threadBusy: false,
      forget: '', forgetting: false, forgetErr: '', built: null, building: false, buildErr: '',
      lines: new Map(), byTask: null, linesAt: 0, linesBusy: false, forms: new Map(),
      said: { open: false, ids: [], total: 0, more: false, listed: false, busy: false, err: '', rows: new Map() } },
    nameShown: '', wantTalk: false,
    // control level (Settings): the change being saved (want), the one waiting for a second look (confirm), and where the chip leads
    level: { want: null, pcWant: null, confirm: null, busy: false, wantShow: false },
    // the Workroom view: its panel (made by web/workroom.js once that has loaded) and the room that is open
    wr: { panel: null, room: '', hooked: false, asking: '', askErr: '', askId: '' },
    // administrator commands: whether web/elevate.js has been hooked, and its section in Settings
    admin: { hooked: false, panel: null },
    // the consent prompt: the task it shows (id, task), tasks set aside with "Decide later" (later) or just decided here
    // (decided), the tasks whose arrival at "needs approval" is being waited for (watch), and the dialog's own parts
    consent: { id: '', task: null, err: '', busy: false, later: new Set(), decided: new Map(), watch: new Map(), confirm: false, armAt: 0, fresh: false, box: null,
      el: null, back: null, prev: null, room: null, roomErr: '', roomFor: '', roomAt: 0, roomBusy: false, files: null, waiting: 0, n: 0 },
  };
  const storedLater = (() => { try { return JSON.parse(sessionStorage.getItem('cbm.dispatch.later')); } catch (e) { return null; } })();
  if (Array.isArray(storedLater)) for (const id of storedLater.slice(-40)) st.consent.later.add(String(id));
  const saveLater = () => { try { sessionStorage.setItem('cbm.dispatch.later', JSON.stringify([...st.consent.later].slice(-40))); } catch (e) { /* lasts until reload */ } };
  // Tasks sent from this page since it loaded, and those whose being taken on has been said aloud: the persona's own
  // acknowledgement is spoken once, and never together with "Working on it." or "Task accepted.".
  const sentHere = new Set(), acked = new Set(), lineSeen = new Set();
  const voice = { engine: '', phase: 'idle', interim: '', note: '', err: '', srFailed: false, talkFailed: false, cancel: false, rec: null, recorder: null,
    ctx: null, meter: 0, cap: 0, stt: '' };
  // A spoken conversation: listen, send, wait, speak, listen again. phase: off | greeting | listening | thinking | speaking; mic is
  // what the microphone reports while listening. own: tasks this loop sent -> 'wait' while it waits for them, 'late' once it
  // stopped waiting, otherwise the state it has already spoken. pending: things to say at the next break in the listening,
  // each {text, mood}. mood: the face that goes with what is being spoken now.
  const convo = { on: false, phase: 'off', mic: '', spoke: false, token: 0, note: '', bad: false, heard: '', level: 0, look: null, own: new Map(),
    pending: [], interrupt: false, skip: false, mood: '' };

  const dstate = () => (CBM.S && CBM.S.ws && CBM.S.ws.dispatch) || null;
  // The persona as the shared poll reports it ({name, greet}); null on a server without one.
  const persona = () => (CBM.S && CBM.S.ws && CBM.S.ws.persona) || null;
  const pname = () => personaName(CBM.S && CBM.S.ws);
  const toWhom = () => (persona() ? pname() : 'the dispatcher');
  const liveTasks = () => { const d = dstate(); return d && Array.isArray(d.tasks) ? d.tasks : []; };
  const show = (el, on) => el.classList.toggle('dp-hide', !on);
  // The Tasks view and the Chat view each have a composer (st.el and st.cel hold the same parts) and both show the selected task.
  const cmp = () => (st.view === 'chat' ? st.cel : st.el);
  const cmps = () => [st.el, st.cel].filter((c) => c.mic);
  const taskView = () => st.view === 'tasks' || st.view === 'chat';
  const home = () => (st.view === 'chat' ? 'chat' : 'tasks');

  function go(view, task, room) {
    const p = {};
    if (view && view !== 'chat') p.view = view;
    if (task) p.task = String(task);
    if (room && view === 'workroom') p.room = String(room);
    CBM.setMode('dispatch', p);
  }
  // web/workroom.js (the rooms, their changed files and the diffs) loads on its own: looked up when it is needed.
  const wrLib = () => { const w = CBM.workroom; return w && typeof w.panel === 'function' && w.pure ? w : null; };
  const goRoom = (id) => go('workroom', st.sel, id);
  // web/elevate.js (administrator commands, approved by fingerprint in the phone app) loads on its own too.
  const elLib = () => { const e = CBM.elevate; return e && typeof e.need === 'function' && e.pure ? e : null; };
  // An admin request that belongs to no task is put to you by its own id (a-…); a task's id starts with t-.
  const looseId = (id) => /^a-/.test(String(id || ''));
  const looseTask = (id) => { const lib = elLib(), r = lib ? lib.request(id) : null; return r ? lib.pure.looseTask(r) : null; };
  // The control level and the state of PC control, as the shared poll reports them (the settings fill in until it has).
  // Right after the settings were read or saved they are the newer of the two, until the next poll has caught up.
  const serverFresh = () => !!st.server && Date.now() - (st.serverAt || 0) < 4000;
  const levelNow = () => {
    const d = dstate(), mine = st.server ? validLevel(st.server.level) : null, polled = d ? validLevel(d.level) : null;
    return serverFresh() && mine != null ? mine : polled != null ? polled : mine;
  };
  // What the PC reports as "pc_control" in the settings is the choice as it was made; automatic counts as ask below level 3.
  const pcNow = () => {
    const d = dstate(), s = st.server, mine = s && PC_LABEL[s.pc_control] ? (s.pc_control === 'auto' && validLevel(s.level) != null && s.level < 3 ? 'ask' : s.pc_control) : '';
    const polled = d && PC_LABEL[d.pc_control] ? d.pc_control : '';
    return (serverFresh() && mine) || polled || mine || 'off';
  };
  const levelsNow = () => (st.server && Array.isArray(st.server.levels) ? st.server.levels : null);
  const maxScopeNow = () => { const d = dstate(); return (d && d.remote_max_scope) || (st.server && st.server.remote_max_scope) || ''; };
  // Rebuild a block only when what it shows has changed, so polls do not disturb open controls.
  function fill(el, sig, build) {
    if (el._sig === sig) return;
    el._sig = sig;
    el.replaceChildren(...[].concat(build()).filter((k) => k != null && k !== false && k !== ''));
  }
  // fill(), for a block with controls in it: the one that had the keyboard focus (found again by its data-k) gets it back.
  function fillKeep(el, sig, build) {
    if (el._sig === sig) return;
    // A control that is switched off while its change is saved cannot take the focus: it is given back on the next rebuild.
    const at = document.activeElement, held = at && at.getAttribute && el.contains(at) ? at.getAttribute('data-k') : '';
    const key = held || (el._key && (!at || at === document.body) ? el._key : '');
    // In a text box the place being typed at is kept too (a checkbox or a slider has none, and reading it there throws).
    let caret = null;
    try { if (held && typeof at.selectionStart === 'number') caret = [at.selectionStart, at.selectionEnd]; } catch (e) { caret = null; }
    fill(el, sig, build);
    const again = key ? [...el.querySelectorAll('[data-k]')].find((n) => n.getAttribute('data-k') === key) : null;
    el._key = again && again.disabled ? key : '';
    if (again && !again.disabled && again.focus) {
      try {
        again.focus({ preventScroll: true });
        if (caret && again !== at && typeof again.value === 'string' && again.value.length >= caret[1]) again.setSelectionRange(caret[0], caret[1]);
      } catch (e) { /* not focusable any more */ }
    }
  }
  // Keep one element per item id, in order, updating in place.
  function keyed(box, map, items, make, update) {
    const live = new Set();
    let prev = null;
    for (const item of items) {
      live.add(item.id);
      let rec = map.get(item.id);
      if (!rec) { rec = make(item); map.set(item.id, rec); }
      update(rec, item);
      const want = prev ? prev.nextSibling : box.firstChild;
      if (rec.el !== want) box.insertBefore(rec.el, want);
      prev = rec.el;
    }
    for (const [id, rec] of map) if (!live.has(id)) { rec.el.remove(); map.delete(id); }
  }
  async function copyText(text, done) {
    let ok = false;
    try { if (navigator.clipboard && W.isSecureContext) { await navigator.clipboard.writeText(text); ok = true; } } catch (e) { ok = false; }
    if (!ok) {
      const ta = h('textarea', { class: 'dp-copybuf', readonly: true, 'aria-hidden': 'true' });
      ta.value = text; document.body.append(ta); ta.select();
      try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
      ta.remove();
    }
    CBM.toast(ok ? done : 'Could not copy. Select the text and copy it by hand.');
  }
  function reveal(target) {
    const r = target.getBoundingClientRect();
    if (r.top > W.innerHeight * 0.6 || r.bottom < 0) target.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  /* ---------------------------------------------------------------- voice */
  const SR = W.SpeechRecognition || W.webkitSpeechRecognition;
  const canRecord = () => !!(W.MediaRecorder && navigator.mediaDevices && navigator.mediaDevices.getUserMedia);
  const browserSpeech = () => !!(W.speechSynthesis && W.SpeechSynthesisUtterance);
  const speakOn = () => (prefs.speak != null ? !!prefs.speak : true); // per device, on until switched off
  // web/talk.js (hearing and speaking through BMO's engines on the PC) loads on its own: looked up when it is needed.
  const talkLib = () => { const t = CBM.talk; return t && typeof t.listen === 'function' && typeof t.can === 'function' ? t : null; };
  function talkCan() {
    const t = talkLib();
    if (t) { try { const c = t.can(); if (c && typeof c === 'object') return c; } catch (e) { console.error(e); } }
    return { listen: '', speak: false, why: '' };
  }
  const canSpeak = () => !!talkCan().speak || browserSpeech();
  const learning = () => !!(CBM.S && CBM.S.ws && CBM.S.ws.talk && CBM.S.ws.talk.learn);

  // CBM.talk first: it is the recogniser BMO uses and it feeds voice learning. The older ways stay for when it cannot listen.
  function chooseEngine() {
    const talk = talkCan();
    if (talk.listen && !voice.talkFailed) return { engine: 'talk', why: '' };
    if (SR && prefs.engine !== 'server' && !voice.srFailed) return { engine: 'browser', why: '' };
    if (canRecord()) return { engine: 'server', why: '' };
    if (SR && !voice.srFailed) return { engine: 'browser', why: '' }; // the PC was asked for, but this page cannot record
    return { engine: 'none', why: talk.why || (W.isSecureContext === false ? INSECURE : 'This browser cannot capture audio. Type the task instead.') };
  }
  // Say something aloud: in BMO's voice through CBM.talk, which falls back to the browser's voice and then the app's.
  // Without talk.js the browser's own voice is used. Resolves when the speech is over.
  function sayText(text) {
    if (!text) return Promise.resolve();
    const t = talkLib();
    if (t && typeof t.speak === 'function') {
      if (voice.phase !== 'idle' && voice.engine !== 'talk') return Promise.resolve(); // another recorder has the microphone open
      try { return Promise.resolve(t.speak(text)).catch(() => {}); } catch (e) { return Promise.resolve(); }
    }
    if (!browserSpeech() || voice.phase !== 'idle') return Promise.resolve();
    try {
      const u = new W.SpeechSynthesisUtterance(text);
      u.lang = navigator.language || 'en-US';
      W.speechSynthesis.speak(u);
    } catch (e) { /* speech output failed: the same status is on screen */ }
    return Promise.resolve();
  }
  function hushAll() {
    const t = talkLib();
    if (t && typeof t.hush === 'function') { try { t.hush(); } catch (e) { console.error(e); } }
    try { if (W.speechSynthesis) W.speechSynthesis.cancel(); } catch (e) { /* nothing was being spoken */ }
  }
  const dropVoice = (el) => { el.src = 'text'; el.clip = null; el.heardText = ''; };

  function toggleListening() {
    if (convo.on) return convoMic();
    if (voice.phase === 'transcribing') return;
    if (voice.phase !== 'idle') return stopListening();
    voice.err = ''; voice.note = ''; voice.interim = '';
    hushAll();
    const plan = chooseEngine();
    voice.engine = plan.engine;
    if (plan.engine === 'talk') startTalk();
    else if (plan.engine === 'browser') startBrowser();
    else if (plan.engine === 'server') startRecorder();
    else { voice.err = plan.why; updateVoice(); }
  }
  // One recording through CBM.talk. It stops by itself after a pause; the recording stays on the PC while learning is on.
  async function startTalk() {
    const t = talkLib();
    voice.phase = 'starting'; updateVoice();
    let r = null, err = null;
    try {
      r = await t.listen({ autoStop: true, silenceMs: 1800, maxS: 60,
        onState: (s) => { if (s === 'starting' || s === 'listening' || s === 'transcribing') { voice.phase = s; updateVoice(); } },
        onLevel: (v) => { for (const c of cmps()) c.mic.style.setProperty('--dp-level', v.toFixed(2)); } });
    } catch (e) { err = e || new Error('unknown error'); }
    voice.phase = 'idle';
    for (const c of cmps()) c.mic.style.removeProperty('--dp-level');
    if (convo.on) return updateVoice(); // a conversation took the microphone over
    if (r) {
      voice.stt = r.engine || '';
      if (r.text) return gotText(r.text, r);
      voice.note = 'No words were recognised. Tap the microphone and try again.';
    } else if (err.code === 'no_speech') voice.note = 'Nothing was heard. Tap the microphone and try again.';
    else if (err.code === 'unavailable' && (SR || canRecord())) {
      voice.talkFailed = true; // the next tap uses the browser's own recognition or a plain recording
      voice.err = (err.message || 'The microphone could not be used.') + ' Tap the microphone to try another way.';
    } else if (err.code !== 'cancelled') voice.err = err.message || 'Listening did not work.';
    updateVoice();
  }
  function stopListening() {
    if (voice.engine === 'talk' && voice.phase !== 'idle') {
      const t = talkLib();
      if (t) { if (voice.phase === 'starting') t.cancel(); else t.stop(); }
      return;
    }
    if (voice.rec) { try { voice.rec.stop(); } catch (e) { /* already stopped */ } return; }
    if (voice.recorder) { if (voice.recorder.state !== 'inactive') voice.recorder.stop(); return; }
    if (voice.phase === 'starting') { voice.cancel = true; voice.phase = 'idle'; updateVoice(); }
  }

  function startBrowser() {
    let rec, fin = '', heard = '', code = '';
    try { rec = new SR(); } catch (e) { return srFail('unavailable'); }
    rec.lang = navigator.language || 'en-US';
    rec.interimResults = true; rec.continuous = false; rec.maxAlternatives = 1;
    rec.onstart = () => { voice.phase = 'listening'; updateVoice(); };
    rec.onresult = (ev) => {
      let f = '', rest = '';
      for (let i = 0; i < ev.results.length; i++) {
        const r = ev.results[i], txt = r[0] ? r[0].transcript : '';
        if (r.isFinal) f += txt; else rest += txt;
      }
      fin = f.trim(); heard = (f + ' ' + rest).replace(/\s+/g, ' ').trim();
      voice.interim = heard; updateVoice();
    };
    rec.onerror = (ev) => { code = ev.error || 'error'; };
    rec.onend = () => {
      voice.rec = null; voice.phase = 'idle'; voice.interim = '';
      const text = fin || heard;
      if (text) return gotText(text);
      const next = code ? srAction(code) : 'retry';
      if (next === 'fallback') return srFail(code);
      if (next === 'stop') voice.err = micError(code, W.isSecureContext);
      else if (next === 'retry') voice.note = 'Nothing was heard. Tap the microphone and try again.';
      updateVoice();
    };
    voice.rec = rec; voice.phase = 'starting'; updateVoice();
    try { rec.start(); } catch (e) { voice.rec = null; voice.phase = 'idle'; srFail('could not start'); }
  }
  // The browser's recognition did not work: record instead and let the PC transcribe.
  function srFail(code) {
    if (canRecord()) {
      voice.srFailed = true; voice.engine = 'server';
      voice.note = `This browser's speech recognition did not work (${code}), so this PC will transcribe a recording instead. Speak now.`;
      return startRecorder();
    }
    voice.err = code === 'not-allowed' || code === 'service-not-allowed' ? micError(code, W.isSecureContext)
      : `This browser's speech recognition did not work (${code}), and this page cannot record audio for the PC to transcribe. Type the task instead.`;
    updateVoice();
  }

  const stopTracks = (stream) => { for (const t of stream.getTracks()) t.stop(); };
  async function startRecorder() {
    voice.phase = 'starting'; voice.cancel = false; updateVoice();
    let stream;
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); } catch (e) {
      const name = e && e.name;
      if (name === 'NotAllowedError' || name === 'SecurityError') voice.srFailed = false; // a permission problem, not a recognition one
      voice.phase = 'idle'; voice.note = ''; voice.err = micError(name, W.isSecureContext);
      return updateVoice();
    }
    if (voice.cancel) { stopTracks(stream); voice.phase = 'idle'; return updateVoice(); }
    const chunks = [];
    try {
      const mime = pickMime((t) => W.MediaRecorder.isTypeSupported(t));
      const recorder = mime ? new W.MediaRecorder(stream, { mimeType: mime }) : new W.MediaRecorder(stream);
      recorder.ondataavailable = (e) => { if (e.data && e.data.size) chunks.push(e.data); };
      recorder.onstop = () => {
        stopMeter(); stopTracks(stream); voice.recorder = null;
        if (!chunks.length) {
          voice.phase = 'idle'; voice.note = 'Nothing was recorded. Tap the microphone and try again.';
          return updateVoice();
        }
        transcribe(new Blob(chunks, { type: baseMime(recorder.mimeType || mime) }));
      };
      recorder.start();
      voice.recorder = recorder;
    } catch (e) {
      stopTracks(stream);
      voice.recorder = null; voice.phase = 'idle'; voice.note = ''; voice.err = micError(e && e.name, W.isSecureContext);
      return updateVoice();
    }
    voice.phase = 'listening';
    startMeter(stream);
    updateVoice();
  }
  // Level ring on the button, stop after a pause in speech, and a hard stop after a minute.
  function startMeter(stream) {
    voice.cap = setTimeout(stopListening, 60000);
    const AC = W.AudioContext || W.webkitAudioContext;
    if (!AC) return;
    try {
      const ctx = new AC(), an = ctx.createAnalyser(), buf = new Uint8Array(1024), quiet = silenceTracker(1800);
      an.fftSize = 1024;
      ctx.createMediaStreamSource(stream).connect(an);
      if (ctx.state === 'suspended' && ctx.resume) ctx.resume().catch(() => {});
      voice.ctx = ctx;
      voice.meter = setInterval(() => {
        an.getByteTimeDomainData(buf);
        const level = rms(buf);
        for (const c of cmps()) c.mic.style.setProperty('--dp-level', Math.min(1, level * 6).toFixed(2));
        if (quiet(level, Date.now())) stopListening();
      }, 100);
    } catch (e) { /* no level meter here: the stop button and the one-minute limit still apply */ }
  }
  function stopMeter() {
    clearInterval(voice.meter); clearTimeout(voice.cap);
    voice.meter = 0; voice.cap = 0;
    if (voice.ctx) { try { voice.ctx.close(); } catch (e) { /* already closed */ } voice.ctx = null; }
    for (const c of cmps()) c.mic.style.removeProperty('--dp-level');
  }
  async function transcribe(blob) {
    voice.phase = 'transcribing'; voice.note = ''; updateVoice();
    try {
      const r = await CBM.apiRaw('/api/dispatch/stt', blob);
      voice.stt = r && r.engine ? String(r.engine) : '';
      voice.phase = 'idle';
      const text = r && r.text ? String(r.text).trim() : '';
      if (text) return gotText(text);
      voice.note = 'No words were recognised. Tap the microphone and try again.';
    } catch (e) {
      voice.phase = 'idle'; voice.err = 'The PC could not transcribe the recording: ' + e.message;
    }
    updateVoice();
  }
  // rec: what CBM.talk answered, when the words came from it.
  function gotText(text, rec) {
    const c = cmp(), box = c.text, cur = box.value.trim();
    box.value = cur ? cur + ' ' + text : text;
    c.src = 'voice'; st.sendErr = ''; voice.note = '';
    // The recording and the recogniser's exact words go with the message, so that the PC can learn from what you change.
    // Words added to text that was already in the box do not match one recording any more, so then they are left out.
    c.clip = rec && !cur ? rec.clip || null : null;
    c.heardText = rec && !cur ? text : '';
    updateVoice(); updateCompose(); growText();
    if (prefs.autoSend) send();
  }

  function engineLine(engine) {
    if (engine === 'talk') {
      return "Voice: recorded here, recognised by BMO's hearing on the PC" + (voice.stt ? ` (${voice.stt})` : '')
        + (learning() ? '. Recordings are kept on the PC to learn your voice' : '');
    }
    if (engine === 'browser') return "Voice: this browser's speech recognition";
    if (engine === 'server') return 'Voice: recorded here, transcribed on the PC' + (voice.stt ? ` (${voice.stt})` : '');
    return 'Voice is not available here';
  }
  function updateVoice() {
    const plan = chooseEngine();
    const engine = voice.phase === 'idle' ? plan.engine : voice.engine;
    const label = { idle: 'Tap to speak', starting: 'Starting…', listening: 'Listening… tap to stop', transcribing: 'Transcribing…' }[voice.phase];
    const err = voice.err || (engine === 'none' ? plan.why : '');
    // During a conversation the microphone button shows what the conversation is doing, and steps in for it:
    // tap while it speaks to cut in, tap while it listens to send what was said so far.
    const view = convoView(), phase = convo.on ? ({ starting: 'starting', listening: 'listening', transcribing: 'transcribing' }[view] || 'idle') : voice.phase;
    for (const el of cmps()) {
      el.mic.className = 'dp-mic' + (phase === 'listening' ? ' dp-live' : phase !== 'idle' ? ' dp-wait' : '') + (engine === 'none' ? ' dp-off' : '');
      el.mic.disabled = phase === 'transcribing' || engine === 'none' || view === 'thinking' || view === 'greeting';
      el.mic.setAttribute('aria-label', view === 'speaking' ? 'Stop speaking and listen' : convo.on ? 'Send what was said so far'
        : phase === 'listening' || phase === 'starting' ? 'Stop listening' : 'Speak a task');
      el.mic.setAttribute('aria-pressed', String(phase === 'listening'));
      el.micLabel.textContent = engine === 'none' ? 'No microphone' : label;
      el.engine.textContent = engineLine(engine);
      el.heard.textContent = voice.interim || voice.note;
      el.voiceErr.textContent = err; show(el.voiceErr, err);
      if (el.bar) el.bar.setAttribute('data-voice', voice.phase); // the chat bar shows the microphone's label only while it is in use
    }
    chatStick();
  }

  /* ---------------------------------------------------------------- compose */
  function executors() {
    if (st.models && Array.isArray(st.models.executors)) return st.models.executors.filter((e) => e && e.id);
    return [['claude', 'Claude'], ['gemini', 'Gemini'], ['local', 'Local']].map(([id, label]) => ({ id, label, available: true, why: '', models: [] }));
  }
  function chosenExecutor() {
    const want = prefs.executor || (st.server && st.server.executor) || 'auto';
    const e = executors().find((x) => x.id === want);
    return e && e.available !== false ? want : 'auto';
  }
  function chosenModel(exec) {
    const e = executors().find((x) => x.id === exec), model = e ? prefs.models[exec] || '' : '';
    return model && modelOptions(e.models, e.tools).some((m) => m.id === model) ? model : '';
  }
  function setExecutor(id) {
    prefs.executor = id; savePrefs(); renderPickers();
    // At the PC the choice is also the dispatcher's default; a phone keeps it to itself.
    if (!isRemote) CBM.api('/api/dispatch/settings', { executor: id }).catch((e) => CBM.toast('Could not save the default executor: ' + e.message));
  }
  function renderPickers() {
    const list = executors(), cur = chosenExecutor(), ex = list.find((e) => e.id === cur);
    const models = ex ? modelOptions(ex.models, ex.tools) : [], model = chosenModel(cur), router = st.models && st.models.router;
    const opt = (id, label, off, why) => h('button', { type: 'button', role: 'radio', 'aria-checked': String(cur === id), class: cur === id ? 'on' : '',
      disabled: off, title: off ? why : null, text: label, onclick: () => setExecutor(id) });
    fill(st.el.pickers, JSON.stringify([list, cur, model, st.modelsBusy && !st.models, st.modelsErr, router]), () => [
      h('div', { class: 'dp-pickrow' },
        h('div', { class: 'seg dp-exec', role: 'radiogroup', 'aria-label': 'Who runs the task' },
          opt('auto', 'Auto', false, ''), ...list.map((e) => opt(e.id, e.label || e.id, e.available === false, e.why))),
        h('select', { class: 'dp-model', 'aria-label': 'Model', disabled: cur === 'auto' || !models.length,
          onchange: (ev) => setModel(cur, ev.target.value) },
          cur === 'auto' ? h('option', { value: '', text: 'Model: chosen for you' })
            : [h('option', { value: '', selected: !model, text: models.length ? 'Default model' : 'Default model (none listed)' }),
              ...models.map((m) => h('option', { value: m.id, selected: m.id === model, text: m.label }))])),
      ...list.filter((e) => e.available === false).map((e) => h('div', { class: 'sub dp-why', text: `${e.label || e.id} is unavailable: ${e.why || 'no reason given'}` })),
      st.modelsBusy && !st.models ? h('div', { class: 'sub', text: 'Checking which executors are available…' }) : null,
      st.modelsErr ? h('div', { class: 'sub dp-why' }, 'Could not check which executors are available: ' + st.modelsErr + ' ',
        h('button', { type: 'button', class: 'small', text: 'Retry', onclick: () => loadModels(true) })) : null,
      cur === 'auto' && router ? h('div', { class: 'sub', text: `Auto: ${router} plans the task and picks who runs it.` }) : null,
    ]);
    // The chat bar's compact form of the same two choices. Rebuilding must not take the keyboard focus away.
    const who = st.cel.who, held = [...who.childNodes].indexOf(document.activeElement);
    fill(who, JSON.stringify([list, cur, model]), () => [
      h('span', { class: 'dp-wholabel', text: 'Run by' }),
      h('select', { class: 'dp-whosel', 'aria-label': 'Who should do the work', onchange: (ev) => setExecutor(ev.target.value) },
        h('option', { value: 'auto', selected: cur === 'auto', text: 'Auto' }),
        ...list.map((e) => h('option', { value: e.id, selected: cur === e.id, disabled: e.available === false,
          text: (e.label || e.id) + (e.available === false ? ' (unavailable)' : '') }))),
      cur !== 'auto' && models.length ? h('select', { class: 'dp-whosel', 'aria-label': 'Model', onchange: (ev) => setModel(cur, ev.target.value) },
        h('option', { value: '', selected: !model, text: 'Default model' }),
        ...models.map((m) => h('option', { value: m.id, selected: m.id === model, text: m.label }))) : null,
    ]);
    const again = held >= 0 ? who.childNodes[held] : null;
    if (again && again !== document.activeElement && again.focus) again.focus();
  }
  function setModel(exec, id) { prefs.models[exec] = id; savePrefs(); renderPickers(); }
  function updateCompose() {
    for (const el of cmps()) {
      const has = !!el.text.value.trim();
      el.send.disabled = !has || st.sending;
      el.send.textContent = st.sending ? 'Sending…' : 'Send';
      if (el.clear) el.clear.disabled = st.sending || (!has && !voice.interim && !voice.note);
      if (el.auto) el.auto.checked = !!prefs.autoSend;
      el.review.textContent = el.src === 'voice' && has ? 'Heard by voice. Check the text, then Send.' : '';
      el.sendErr.textContent = st.sendErr; show(el.sendErr, st.sendErr);
    }
    chatStick();
  }
  function clearText() {
    st.el.text.value = ''; dropVoice(st.el); st.sendErr = ''; voice.interim = ''; voice.note = ''; voice.err = '';
    updateCompose(); updateVoice();
  }
  function adopt(task) {
    addMine(task.id); sentHere.add(task.id);
    st.extras = [summaryOf(task), ...st.extras.filter((t) => t.id !== task.id)].slice(0, 10);
    st.task = task;
    chatKeep(task);
  }
  // A task was just created from this page: open it in the view it was sent from. What becomes of it is said aloud as
  // it happens (see announce), so nothing is said here.
  function sent(task) {
    adopt(task);
    if (st.view === 'chat') { st.chat.stick = true; glob('say', 'heard'); }
    go(home(), task.id);
  }
  // heard: what CBM.talk answered when the words began as a recording ({text, clip}). It is sent along even if the
  // words were changed afterwards, because the difference is what the PC learns from.
  function dispatchBody(text, source, heard) {
    const exec = chosenExecutor(), model = exec === 'auto' ? '' : chosenModel(exec);
    const body = { text, source, executor: exec };
    if (model) body.model = model;
    if (source === 'voice' && heard && heard.text) { body.heard = heard.text; if (heard.clip) body.clip = heard.clip; }
    return body;
  }
  async function send() {
    const el = cmp(), text = el.text.value.trim();
    if (!text || st.sending) return;
    const body = dispatchBody(text, el.src, { text: el.heardText, clip: el.clip });
    st.sending = true; st.sendErr = ''; updateCompose();
    try {
      const task = await CBM.api('/api/dispatch', body);
      if (el.text.value.trim() === text) { el.text.value = ''; growText(); }
      if (!el.text.value.trim() || body.heard) dropVoice(el); // the recording went with this message, not with the next
      voice.interim = ''; voice.note = '';
      st.sending = false;
      if (st.chat.sessionMode === 'task') { st.chat.sessionMode = 'current'; st.chat.focusTask = ''; }
      sent(task);
    } catch (e) {
      st.sending = false; st.sendErr = 'The dispatcher did not take the task: ' + e.message;
    }
    updateCompose(); updateVoice(); renderList();
  }

  /* ---------------------------------------------------------------- task list */
  function tasksNow() {
    const live = liveTasks(), ids = new Set(live.map((t) => t.id)), t = st.task;
    st.extras = st.extras.filter((x) => !ids.has(x.id));
    const all = mergeTasks(live, st.extras, st.older || []);
    // The open task is refreshed more often than the list: show its newer state on its card.
    return t ? all.map((s) => (s.id === t.id && (t.updated || 0) >= (s.updated || 0) ? Object.assign({}, s, summaryOf(t)) : s)) : all;
  }
  function openTask(id) {
    if (st.view === 'tasks' && st.sel === id) return reveal(st.side);
    st.wantDetail = true; go('tasks', id);
  }
  function makeCard(t) {
    const r = { pill: h('span', { class: 'dp-pill' }), age: h('span', { class: 'dp-age' }), text: h('div', { class: 'dp-cardtext' }),
      status: h('div', { class: 'dp-cardstatus' }), meta: h('div', { class: 'dp-cardmeta' }), sig: '' };
    r.el = h('div', { class: 'dp-card', role: 'button', tabindex: '0', onclick: () => openTask(t.id),
      onkeydown: (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openTask(t.id); } } },
      h('div', { class: 'dp-cardtop' }, r.pill, r.age), r.text, r.status, r.meta);
    return r;
  }
  function updateCard(r, t) {
    const on = st.sel === t.id, age = CBM.ago(t.updated), who = pname();
    const sig = JSON.stringify([t.state, t.text, t.status, t.executor, t.scope, t.target, t.source, t.actor, age, on, who]);
    if (r.sig === sig) return;
    r.sig = sig;
    r.el.className = 'dp-card ' + stateClass(t.state) + (on ? ' on' : '');
    r.el.setAttribute('aria-pressed', String(on));
    r.pill.className = 'dp-pill ' + stateClass(t.state);
    r.pill.textContent = stateInfo(t.state).label;
    r.age.textContent = age;
    r.text.textContent = t.text || '(no text)';
    r.status.textContent = t.status || '';
    const direct = t.executor === 'dispatcher', scope = direct ? '' : scopePhrase(t.scope, t.target); // a direct reply reaches nothing
    r.meta.replaceChildren(...[execLabel(t.executor, who), scope, t.source === 'voice' ? 'spoken' : 'typed', t.actor && t.actor !== 'local' ? actorText(t.actor) : '']
      .filter(Boolean).map((text) => h('span', { class: 'chip', text })));
  }
  // Why there may be nothing to list: still loading, no dispatcher on this server, or a problem it reported.
  function serviceNote() {
    const d = dstate();
    if (!CBM.S || !CBM.S.ws) return { info: 'Loading tasks…', bad: false };
    if (!d) return { info: 'This server has no dispatcher service running, so tasks cannot be sent from here.', bad: true };
    if (d.error) return { info: 'The dispatcher reported a problem: ' + d.error, bad: true };
    return { info: '', bad: false };
  }
  function renderList() {
    const el = st.el, all = tasksNow();
    let { info, bad } = serviceNote();
    if (!info && !all.length) info = 'No tasks yet. Speak or type one above.';
    el.listInfo.textContent = info;
    el.listInfo.className = (bad ? 'err' : 'sub dp-empty') + (info ? '' : ' dp-hide');
    keyed(el.list, st.cards, all, makeCard, updateCard);
    const liveN = liveTasks().length;
    fill(el.more, JSON.stringify([liveN >= 20, st.older ? all.length : -1, st.olderBusy, st.olderErr]), () => {
      if (st.older) return [h('div', { class: 'sub', text: `Showing ${all.length} tasks.` })];
      if (liveN < 20) return [];
      return [h('button', { type: 'button', disabled: st.olderBusy, text: st.olderBusy ? 'Loading…' : 'Show older tasks', onclick: loadOlder }),
        st.olderErr ? h('div', { class: 'err', text: 'Could not load older tasks: ' + st.olderErr }) : null];
    });
  }
  async function loadOlder() {
    if (st.olderBusy) return;
    st.olderBusy = true; st.olderErr = ''; renderList();
    try {
      const r = await CBM.api('/api/dispatch/tasks?limit=200');
      st.older = Array.isArray(r) ? r : (r && Array.isArray(r.tasks) ? r.tasks : []);
    } catch (e) { st.olderErr = e.message; }
    st.olderBusy = false; renderList();
  }

  /* ---------------------------------------------------------------- selected task */
  async function loadTask() {
    const id = st.sel;
    if (!id || st.taskBusy) return;
    st.taskBusy = true;
    try {
      const t = await CBM.api('/api/dispatch/task?id=' + encodeURIComponent(id));
      // An approve or cancel may have answered while this was in flight: keep the newer copy.
      if (st.sel === id && !(st.task && st.task.id === id && (st.task.updated || 0) > (t.updated || 0))) st.task = t;
      if (st.sel === id) st.taskErr = '';
      chatKeep(t);
    } catch (e) { if (st.sel === id) st.taskErr = e.message; }
    st.taskBusy = false;
    if (st.sel !== id) return loadTask();
    if (st.root.isConnected) { renderList(); renderDetail(); renderChat(); }
    if (!st.taskErr) scheduleFast();
  }
  // About once a second while the open task is being planned or is running; the shared poll covers the rest.
  function scheduleFast() {
    clearTimeout(st.fast); st.fast = 0;
    const t = st.task;
    if (!st.root || !st.root.isConnected || !taskView() || !t || t.id !== st.sel || (t.state !== 'planning' && t.state !== 'running')) return;
    st.fast = setTimeout(() => {
      st.fast = 0;
      if (!st.root.isConnected) return; // another mode is showing now
      if (document.hidden) scheduleFast(); else loadTask();
    }, 1000);
  }
  function refreshSelected() {
    if (!taskView() || !st.sel || st.taskBusy || st.fast) return;
    const t = st.task && st.task.id === st.sel ? st.task : null;
    if (!t) { if (!st.taskErr) loadTask(); return; }
    if (needsRefresh(liveTasks().find((x) => x.id === st.sel), t) || st.taskErr) loadTask();
  }
  // The selected task's panel and the chat both show a task's state and its controls.
  function paintTask() { renderDetail(); renderChat(); }
  // An approve, a deny or a cancel shows in the task's panel, in the chat and in the consent prompt. The prompt can be
  // up on any tab, so the Dispatcher's own parts are painted only once they exist.
  async function act(name, path, body, after) {
    if (st.act) return;
    st.act = name; st.actId = body.id; st.actErr = '';
    if (st.root) paintTask();
    paintConsent();
    try { after(await CBM.api(path, body)); } catch (e) { st.actErr = e.message; }
    st.act = '';
    if (st.root) { renderList(); paintTask(); scheduleFast(); chatFast(); }
    consentTick();
  }
  const keepTask = (task) => { st.confirmMachine = ''; if (task && task.id === st.sel) st.task = task; chatKeep(task); };
  // Decided here: the prompt moves on at once, without waiting for the next poll to say so.
  const decided = (task) => { keepTask(task); if (task && task.id) { st.consent.decided.set(task.id, Date.now()); st.consent.watch.delete(task.id); } };
  const approve = (t, scope) => act('approve', '/api/dispatch/approve', { id: t.id, scope }, (task) => { decided(task); glob('say', 'approved', t.id); });
  const deny = (t) => {
    const lib = elLib();
    if (lib && isAdmin(t.plan) && t.plan.request) lib.quiet(t.plan.request); // refused here: no need to be told so again
    return act('deny', '/api/dispatch/deny', { id: t.id }, (task) => { decided(task); glob('say', 'denied', t.id); });
  };
  // An admin request with no task is refused at its own address.
  const denyLoose = (id) => {
    const lib = elLib();
    if (!lib) return;
    lib.quiet(id);
    return act('deny', '/api/elevate/deny', { id }, (r) => { st.consent.decided.set(id, Date.now()); lib.keep(r); });
  };
  const cancel = (t) => act('cancel', '/api/dispatch/cancel', { id: t.id }, keepTask);
  // A service a job waits for is started again from the job itself: one fixed recipe on the PC (cbm/services.py),
  // taken at the PC or over Tailscale. The job starts by itself when the service answers.
  async function restartService(svc) {
    if (st.svcBusy) return;
    st.svcBusy = svc.key;
    if (st.root) paintTask();
    try {
      await CBM.api('/api/crew/services/restart', { key: svc.key });
      CBM.toast('Restarting ' + svc.name + '. A job that waits for it starts when it is back.');
    } catch (e) { CBM.toast(/\b404\b|not found/i.test(e.message) ? 'A service is restarted at the PC or with Tailscale on.' : e.message); }
    st.svcBusy = '';
    if (st.root) { paintTask(); scheduleFast(); }
  }
  const serviceButton = (svc) => h('button', { type: 'button', class: 'primary', 'data-k': 'service', disabled: !!st.svcBusy,
    text: st.svcBusy === svc.key ? 'Restarting…' : 'Restart ' + svc.name, onclick: (e) => { e.stopPropagation(); restartService(svc); } });
  const rerun = (t, scope = st.rerunScope) => act('rerun', '/api/dispatch/rerun', scope ? { id: t.id, scope } : { id: t.id }, sent);
  const errBox = (t) => (st.actErr && st.actId === t.id ? h('div', { class: 'err', role: 'alert', text: 'That did not work: ' + st.actErr }) : null);

  // The approval box a waiting task keeps in the list and in the chat: what was asked for, anything narrower, and
  // "Don't allow". Control of the PC takes a second tap; a phone is held to the scope set at the PC. The consent prompt
  // asks the same question over the whole page (see paintConsent); "Decide later" there leaves this box to answer it.
  // Repaint what shows an admin request whenever it is read again, and read a task again once its request has moved on
  // (approved on the phone, refused there, or out of time).
  function hookElevate() {
    const lib = elLib(), a = st.admin;
    if (!lib || a.hooked) return lib;
    a.hooked = true;
    const movedOn = (t) => { const r = t && isAdmin(t.plan) && t.state === 'needs_approval' && !t.loose ? lib.request(t.plan.request) : null; return !!r && r.state !== 'waiting'; };
    lib.on(() => {
      const c = st.consent;
      if (movedOn(c.task) && !c.busy) consentLoad();
      if (st.root && st.root.isConnected && taskView()) { if (movedOn(st.task) && !st.taskBusy) loadTask(); paintTask(); }
      consentSoon();
    });
    return lib;
  }
  // What an admin task's prompt, and its box in the list and the chat, say: the command as the phone will sign it, how
  // long is left, and which way of answering applies on this device (see web/elevate.js). Without that file there is
  // still nothing here that allows it.
  function adminAsk(t) {
    const lib = hookElevate(), p = t.plan || {};
    if (lib) return lib.pure.askView(t, p.request ? lib.need(p.request, 2500) : undefined, lib.ctx());
    return { rid: p.request || '', known: false, state: '', command: p.command == null ? '' : String(p.command), differs: false, reason: p.reason ? String(p.reason) : '',
      cwd: p.cwd || '', host: '', exp: null, left: null, expired: false,
      variant: { kind: 'elsewhere', approve: false, deny: true, again: false, nokey: false, text: 'Approve this in the Dispatch app on your phone with your fingerprint.' } };
  }
  const adminSig = (a) => [a.rid, a.known, a.state, a.command, a.differs, a.reason, a.exp, a.expired, a.variant.kind, a.variant.text, a.variant.nokey, !!elLib()];
  const adminCommand = (text) => { const lib = elLib(); return lib ? lib.commandNode(text) : h('pre', { class: 'dp-pre', text: text || '(no command)' }); };
  const ADMIN_DIFFERS = 'This is the command your phone will sign and the PC will run. It is not the same as the one in the task\'s plan.';
  function adminBox(t) {
    const a = adminAsk(t), v = a.variant, lib = elLib(), busy = !!st.act, mine = st.actId === t.id;
    return [h('div', { class: 'dp-approve dp-tone-admin' },
      h('h4', { text: 'Your fingerprint is needed' }),
      h('p', { class: 'dp-ask', text: consentTitle(t.plan) }),
      adminCommand(a.command),
      a.differs ? h('div', { class: 'warn', text: ADMIN_DIFFERS }) : null,
      a.reason ? h('p', { class: 'dp-askwhy', text: a.reason }) : null,
      a.expired ? null : h('p', { class: 'el-time' }, 'Time left: ', a.exp != null && lib ? lib.countdownNode(a.exp, () => { if (st.root && st.root.isConnected && taskView()) paintTask(); })
        : h('span', { class: 'sub', text: 'checking…' })),
      h('p', { class: 'el-where el-where-' + v.kind, text: v.text }),
      h('div', { class: 'dp-btnrow' },
        v.approve ? h('button', { type: 'button', class: 'primary el-approve', disabled: busy || !a.rid, text: 'Approve with fingerprint', onclick: () => lib.approve(a.rid) }) : null,
        v.again ? h('button', { type: 'button', class: 'primary', disabled: busy, text: st.act === 'rerun' && mine ? 'Asking…' : 'Ask again', onclick: () => rerun(t, '') }) : null,
        v.deny ? h('button', { type: 'button', disabled: busy, text: st.act === 'deny' && mine ? 'Closing…' : 'Don\'t allow', onclick: () => deny(t) }) : null,
        v.nokey ? h('button', { type: 'button', class: 'small', text: 'Fingerprint key on this phone', onclick: () => lib.keyScreen() }) : null,
        h('button', { type: 'button', class: 'small', text: 'Show this as a prompt', onclick: () => openConsent(t.id) })),
      h('p', { class: 'sub', text: 'Nothing on this page can approve it, and nor can your voice. "Don\'t allow" closes the task as denied; you can ask again later.' }),
      errBox(t))];
  }
  function approveSig(t) {
    const p = t.plan, need = t.state === 'needs_approval';
    if (need && isAdmin(p)) return [t.id, 'admin', adminSig(adminAsk(t)), st.act, st.actId === t.id ? st.actErr : ''];
    return [t.id, need, need && p ? [p.scope, p.target, p.project, p.cwd, p.reason, p.room_name] : 0, maxScopeNow(), pcNow(), st.confirmMachine === t.id, st.act,
      need && st.actId === t.id ? st.actErr : ''];
  }
  function approvalBox(t) {
    const p = t.plan || {}, busy = !!st.act;
    if (t.state !== 'needs_approval') return [];
    if (isAdmin(p)) return adminBox(t);
    if (st.confirmMachine === t.id) {
      return [h('div', { class: 'dp-approve dp-confirm' },
        h('h4', { text: 'Allow control of this PC?' }),
        h('p', { text: 'This lets an agent act on your real PC, outside the workroom: any command, any file. Nothing holds it to one folder.' }),
        h('div', { class: 'dp-btnrow' },
          h('button', { type: 'button', class: 'dp-danger', disabled: busy, text: st.act === 'approve' ? 'Allowing…' : 'Yes, allow control of this PC', onclick: () => approve(t, 'machine') }),
          h('button', { type: 'button', disabled: busy, text: 'Go back', onclick: () => { st.confirmMachine = ''; paintTask(); } })),
        errBox(t))];
    }
    const choices = approvalChoices(p, maxScopeNow(), isRemote, pcNow()), view = consentView(t, consentCtx());
    return [h('div', { class: 'dp-approve dp-tone-' + view.tone },
      h('h4', { text: 'Your approval is needed' }),
      h('p', { class: 'dp-ask', text: view.title }),
      p.reason && !view.old ? h('p', { class: 'dp-askwhy', text: p.reason }) : null,
      h('p', { class: 'sub', text: view.old ? view.lead
        : 'Nothing runs until you choose.' + (choices.length > 1 ? ' You may allow less than was asked for, never more.' : '') }),
      ...choices.map((c) => h('div', { class: 'dp-choice' + (c.requested ? ' dp-req' : '') },
        h('button', { type: 'button', class: c.requested ? 'primary' : '', disabled: c.disabled || busy, text: st.act === 'approve' && st.actId === t.id && c.requested ? 'Allowing…' : c.label,
          onclick: () => { if (c.scope === 'machine') { st.confirmMachine = t.id; paintTask(); } else approve(t, c.scope); } }),
        h('div', { class: 'dp-allows' }, c.requested ? h('span', { class: 'dp-tag', text: 'asked for' }) : null, c.allows,
          c.narrower ? ' This is less than was asked for, so the agent may not be able to finish.' : ''),
        c.why ? h('div', { class: 'warn', text: c.why }) : null)),
      h('div', { class: 'dp-choice' },
        h('button', { type: 'button', disabled: busy, text: st.act === 'deny' && st.actId === t.id ? 'Closing…' : 'Don\'t allow', onclick: () => deny(t) }),
        h('div', { class: 'dp-allows', text: 'Nothing runs. The task is closed as denied; you can run it again later.' })),
      h('div', { class: 'dp-btnrow' },
        h('button', { type: 'button', class: 'small', text: p.scope === 'overwrite' ? 'Review the files first' : 'Show this as a prompt', onclick: () => openConsent(t.id) })),
      errBox(t))];
  }

  /* ---------------------------------------------------------------- consent prompt (every tab)
     A task that waits for approval is put to you as a dialog over the whole page, on the PC and on a phone alike: one
     task at a time, the longest-waiting first. It is answered with a tap or a key press, never by voice. */
  const consentCtx = () => ({ remoteMax: maxScopeNow(), isRemote, pcControl: pcNow(), level: levelNow(), levels: levelsNow(), you: (CBM.S && CBM.S.ws && CBM.S.ws.you) || (isRemote ? '' : 'local') });
  const ARM_MS = 600; // a prompt that has just appeared ignores taps for this long, so one meant for the page under it allows nothing
  function consentSkip() {
    const c = st.consent, skip = new Set(c.later);
    for (const id of c.decided.keys()) skip.add(id);
    return skip;
  }
  // Put a task that was set aside back at the front and show its prompt now.
  function openConsent(id) {
    const c = st.consent;
    c.later.delete(id); c.decided.delete(id); saveLater();
    if (c.id !== id) consentShow(id);
    consentTick();
  }
  function consentLater() {
    const c = st.consent;
    if (!c.id) return;
    c.later.add(c.id); saveLater();
    consentTick();
  }
  function consentShow(id) {
    const c = st.consent, cached = id ? st.chat.full.get(id) : null;
    c.id = id; c.err = ''; c.confirm = false; c.room = null; c.roomErr = ''; c.roomFor = ''; c.roomAt = 0;
    c.task = looseId(id) ? looseTask(id) : cached && cached.state === 'needs_approval' && cached.plan ? cached : null;
    c.armAt = Date.now() + ARM_MS;
    c.fresh = true; // a new question: the keyboard starts on the prompt itself, never on a button left focused by the last one
    if (st.actId !== id) st.actErr = '';
    if (id) consentLoad();
  }
  async function consentLoad() {
    const c = st.consent, id = c.id;
    if (!id || c.busy) return;
    if (looseId(id)) { // an admin request with no task: web/elevate.js reads it, and says so when it has (see hookElevate)
      const lib = hookElevate();
      if (lib) lib.need(id, 0);
      c.task = looseTask(id);
      return;
    }
    c.busy = true;
    try {
      const t = await CBM.api('/api/dispatch/task?id=' + encodeURIComponent(id));
      chatKeep(t);
      if (c.id === id) { c.task = t; c.err = ''; if (t.state !== 'needs_approval') { c.decided.set(id, Date.now()); c.watch.delete(id); } }
    } catch (e) { if (c.id === id) c.err = e.message; }
    c.busy = false;
    if (c.id !== id) return consentLoad();
    consentTick();
  }
  // An overwrite lists the files it would copy: read from the room, again every few seconds while the prompt is up.
  async function consentRoom() {
    const c = st.consent, t = c.task, rid = t && t.plan && t.plan.scope === 'overwrite' ? t.plan.room : '';
    if (!rid || c.roomBusy || (c.roomFor === rid && Date.now() - c.roomAt < 8000)) return;
    c.roomBusy = true;
    const id = c.id, still = () => c.id === id && !!c.task && !!c.task.plan && c.task.plan.room === rid; // the task may have been read again meanwhile
    let v = null, err = '';
    try { v = await CBM.api('/api/workroom/room?id=' + encodeURIComponent(rid)); } catch (e) { err = e.message; }
    c.roomBusy = false;
    if (still()) { if (v) { c.room = v; c.roomErr = ''; } else c.roomErr = err; c.roomFor = rid; c.roomAt = Date.now(); }
    paintConsent();
  }
  // Follow a task that was just asked for from here until it waits for approval (or turns out not to need any), so its
  // prompt comes up at once and is not left to the next poll.
  function consentWatch(task, note) {
    const c = st.consent;
    if (!task || !task.id || c.watch.has(task.id)) return;
    const w = { tries: 0, task: null }; // task: set once it waits for approval, until the shared poll lists it too
    c.watch.set(task.id, w);
    const step = async () => {
      let t = null;
      if (c.watch.get(task.id) !== w) return;
      try { t = await CBM.api('/api/dispatch/task?id=' + encodeURIComponent(task.id)); chatKeep(t); } catch (e) { t = null; }
      if (c.watch.get(task.id) !== w) return;
      if (t && t.state !== 'planning') {
        if (t.state === 'needs_approval') { w.task = t; c.later.delete(t.id); saveLater(); consentTick(); }
        else { c.watch.delete(task.id); if (note) note(t); }
        if (st.root && st.root.isConnected) { renderList(); paintTask(); }
        return;
      }
      if (++w.tries > 40) { c.watch.delete(task.id); return; }
      setTimeout(step, 700);
    };
    setTimeout(step, 350);
  }
  // The tasks that wait, as far as this page knows: the shared poll's list, and any just seen by consentWatch that the
  // poll has not reported yet.
  function waitingTasks() {
    const c = st.consent, live = liveTasks(), byId = new Map(live.map((t) => [t.id, t])), extra = [];
    for (const [id, w] of c.watch) {
      if (!w.task) continue;
      if (byId.has(id)) c.watch.delete(id); else extra.push(summaryOf(w.task));
    }
    // A task this page follows closely (the open one, one just sent from here) can be seen to wait before the poll says so.
    for (const t of st.chat.full.values()) {
      if (t.state !== 'needs_approval' || c.watch.has(t.id)) continue;
      const s = byId.get(t.id);
      if (s ? s.state !== 'needs_approval' && (t.updated || 0) > (s.updated || 0) : sentHere.has(t.id)) extra.push(summaryOf(t));
    }
    return extra.concat(live.filter((t) => !extra.some((x) => x.id === t.id)), looseWaiting());
  }
  // Admin requests that belong to no task (an agent asked in the middle of its job, or the command line did) wait for
  // the same prompt. They are put last here, so that they are asked about first: each lives five minutes, and whoever
  // asked is waiting on it. A request that a task's prompt already shows is not asked about twice.
  function looseWaiting() {
    const lib = hookElevate();
    if (!lib) return [];
    const taken = new Set();
    for (const t of st.chat.full.values()) if (t.plan && t.plan.request) taken.add(t.plan.request);
    return lib.loose(taken).map((r) => ({ id: r.id, state: 'needs_approval', loose: true })).reverse();
  }
  let consentTimer = 0;
  const consentSoon = () => { if (!consentTimer) consentTimer = setTimeout(() => { consentTimer = 0; consentTick(); }, 0); };
  // Called on every poll and after every answer: which task the prompt shows, if any.
  function consentTick() {
    const c = st.consent, d = dstate();
    if (d && Array.isArray(d.tasks)) {
      // A task set aside or decided is forgotten once the list shows that it no longer waits.
      const waiting = new Set(d.tasks.filter((t) => t.state === 'needs_approval').map((t) => t.id)), known = new Set(d.tasks.map((t) => t.id));
      let changed = false;
      for (const id of [...c.later]) if (known.has(id) && !waiting.has(id)) { c.later.delete(id); changed = true; }
      if (changed) saveLater();
      for (const [id, at] of [...c.decided]) if ((known.has(id) && !waiting.has(id)) || Date.now() - at > 20000) c.decided.delete(id);
    }
    const ev = CBM.S && CBM.S.ws && CBM.S.ws.elevate;
    if (ev && Array.isArray(ev.waiting)) { // the same for an admin request that was set aside: forgotten once it no longer waits
      const gone = [...c.later].filter((id) => looseId(id) && !ev.waiting.includes(id));
      for (const id of gone) c.later.delete(id);
      if (gone.length) saveLater();
    }
    const all = waitingTasks(), queue = consentQueue(all, consentSkip()), next = consentPick(queue, c.id);
    c.waiting = queue.length; c.n = queue.indexOf(next) + 1;
    if (next !== c.id) consentShow(next);
    else if (next && c.task && !c.busy) {
      const s = all.find((t) => t.id === next);
      if (s && !s.loose && needsRefresh(s, c.task)) consentLoad();
    }
    paintConsent();
  }
  function consentFocusables() {
    const c = st.consent;
    return c.box ? [...c.box.querySelectorAll('button, summary, [tabindex="0"]')].filter((n) => !n.disabled && n.offsetParent !== null) : [];
  }
  function consentKeys(e) {
    const c = st.consent;
    if (!c.box) return;
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); if (!st.act) consentLater(); return; }
    if (e.key !== 'Tab') return;
    const list = consentFocusables(), at = document.activeElement, i = list.indexOf(at);
    if (!list.length) { e.preventDefault(); c.box.focus(); return; }
    if (e.shiftKey && (i <= 0)) { e.preventDefault(); list[list.length - 1].focus(); }
    else if (!e.shiftKey && (i === -1 || i === list.length - 1)) { e.preventDefault(); list[0].focus(); }
  }
  // The keyboard stays inside the prompt while it is up: focus that lands on the page under it is brought back.
  function consentHold(e) {
    const c = st.consent;
    if (c.box && e.target && e.target.nodeType === 1 && !c.box.contains(e.target)) { try { c.box.focus({ preventScroll: true }); } catch (err) { /* gone */ } }
  }
  function consentOpen() {
    const c = st.consent;
    if (c.back) return;
    const icon = sv('svg', { class: 'dp-uac-shield', viewBox: '0 0 24 24', 'aria-hidden': 'true' },
      sv('path', { d: 'M12 2.5 4.5 5.4v6.1c0 4.6 3 8.4 7.5 10 4.5-1.6 7.5-5.4 7.5-10V5.4z' }), sv('path', { class: 'dp-uac-mark', d: 'M12 7.5v5.5M12 16.2v.3' }));
    c.el = { band: h('div', { class: 'dp-uac-band' }), bandText: h('span', { class: 'dp-uac-bandtext' }), count: h('span', { class: 'dp-uac-count' }),
      title: h('h2', { class: 'dp-uac-title', id: 'dp-uac-title' }), lead: h('p', { class: 'dp-uac-lead', id: 'dp-uac-lead' }), rows: h('div', { class: 'dp-uac-rows' }),
      files: h('div', { class: 'dp-uac-files' }), notes: h('div', { class: 'dp-uac-notes' }), foot: h('div', { class: 'dp-uac-foot' }) };
    // An administrator command wears a fingerprint in place of the shield (which of the two shows is the stylesheet's doing).
    const print = sv('svg', { class: 'dp-uac-print', viewBox: '0 0 24 24', 'aria-hidden': 'true' },
      sv('path', { d: 'M6.3 8.3a7.3 7.3 0 0 1 11.4 0' }), sv('path', { d: 'M4.6 15.2c.5-1.4.6-2.6.6-3.6a6.8 6.8 0 0 1 13.6 0c0 1.9-.2 3.6-.6 5.2' }),
      sv('path', { d: 'M7.9 19.6c.9-2.6 1.1-5.2 1.1-8a3 3 0 0 1 6 0c0 3.2-.3 6-1.2 8.7' }), sv('path', { d: 'M12 11.8c0 3.4-.4 6.4-1.4 9.2' }));
    c.el.band.append(icon, print, c.el.bandText, c.el.count);
    c.el.body = h('div', { class: 'dp-uac-body' }, c.el.title, c.el.lead, c.el.rows, c.el.files, c.el.notes);
    c.box = h('div', { class: 'dp-uac', role: 'alertdialog', 'aria-modal': 'true', 'aria-labelledby': 'dp-uac-title', 'aria-describedby': 'dp-uac-lead', tabindex: '-1' },
      c.el.band, c.el.body, c.el.foot);
    c.back = h('div', { class: 'dp-uac-back' }, c.box);
    c.prev = document.activeElement && document.activeElement !== document.body ? document.activeElement : null;
    document.body.append(c.back);
    document.body.classList.add('dp-uac-open');
    document.addEventListener('keydown', consentKeys, true);
    document.addEventListener('focusin', consentHold, true);
    closePop();
    try { c.box.focus({ preventScroll: true }); } catch (e) { /* not focusable */ }
  }
  function consentClose() {
    const c = st.consent, prev = c.prev;
    if (!c.back) return;
    document.removeEventListener('keydown', consentKeys, true);
    document.removeEventListener('focusin', consentHold, true);
    c.back.remove(); c.back = null; c.box = null; c.el = null; c.files = null; c.prev = null;
    document.body.classList.remove('dp-uac-open');
    if (prev && prev.isConnected && prev.focus) { try { prev.focus({ preventScroll: true }); } catch (e) { /* not focusable any more */ } }
  }
  // A tap or a key press on Allow counts only once the prompt has been up for a moment.
  const armed = () => Date.now() >= st.consent.armAt;
  // A new question: the reading starts at the top, and the keyboard on the prompt itself.
  function consentFresh() {
    const c = st.consent, el = c.el;
    if (!c.fresh) return;
    c.fresh = false; el.foot._key = ''; el.body.scrollTop = 0;
    if (c.box.contains(document.activeElement) || document.activeElement === document.body || !document.activeElement) { try { c.box.focus({ preventScroll: true }); } catch (e) { /* not focusable */ } }
  }
  // The prompt for an administrator command: the most serious one, with a look of its own. Nothing in it allows the
  // command. In the phone app one button opens the app's own fingerprint screen; anywhere else it says where to go.
  // t is the waiting task, or an admin request with no task in the same shape (t.loose).
  function paintAdmin(t) {
    const c = st.consent, el = c.el, lib = elLib(), busy = !!st.act, mine = st.actId === t.id;
    const view = consentView(t, consentCtx()), a = adminAsk(t), v = a.variant;
    const where = t.loose && v.kind === 'expired' ? 'This request has expired, so nothing was run. Whoever asked for it can ask again.' : v.text;
    c.box.setAttribute('data-tone', 'admin');
    c.back.setAttribute('data-tone', 'admin');
    fill(el.bandText, 'admin', () => ['An administrator command needs your fingerprint']);
    fill(el.count, c.n + '/' + c.waiting, () => (c.waiting > 1 ? [`${c.n} of ${c.waiting} waiting`] : []));
    fill(el.title, 'admin|' + view.title, () => [view.title]);
    fill(el.lead, 'admin|' + view.lead, () => [view.lead]);
    // The command, how long is left and where it is approved come first: on a phone the rest is a scroll away.
    fill(el.rows, JSON.stringify(['admin', t.id, view.rows, t.text, !!t.loose, adminSig(a), where]), () => [
      h('div', { class: 'el-cmdbox' }, h('span', { class: 'dp-uac-k', text: 'The command' }), adminCommand(a.command)),
      a.differs ? h('div', { class: 'warn', text: ADMIN_DIFFERS }) : null,
      h('div', { class: 'el-time' }, h('span', { class: 'dp-uac-k', text: 'Time left' }),
        a.expired ? h('span', { class: 'el-left el-gone', text: 'Expired' }) : a.exp != null && lib ? lib.countdownNode(a.exp, paintConsent) : h('span', { class: 'sub', text: 'Checking…' })),
      h('div', { class: 'el-where el-where-' + v.kind, role: 'note', text: where }),
      t.loose || !t.text ? null : h('div', { class: 'dp-uac-said' }, h('span', { class: 'dp-uac-k', text: t.source === 'voice' ? 'You said' : 'You wrote' }),
        h('span', { class: 'dp-uac-quote', text: t.text })),
      h('dl', { class: 'dp-kv dp-uac-kv' }, view.rows.map(([k, val]) => [h('dt', { text: k }), h('dd', { text: val })]))]);
    fill(el.files, '', () => []);
    fill(el.notes, JSON.stringify(['admin', mine ? st.actErr : '', c.err]), () => [
      c.err ? h('div', { class: 'warn', text: 'Could not refresh this task: ' + c.err }) : null,
      st.actErr && mine ? h('div', { class: 'err', role: 'alert', text: 'That did not work: ' + st.actErr }) : null]);
    fillKeep(el.foot, JSON.stringify(['admin', t.id, v.kind, v.approve, v.deny, v.again, v.nokey, !!t.loose, a.rid, busy, mine ? st.act : '']), () => {
      const no = () => { if (!armed() || st.act) return; if (t.loose) denyLoose(t.id); else deny(t); };
      // Asked again: the request that ran out is set aside, so the prompt moves on to the new one when it comes.
      const again = () => { if (!armed() || st.act) return; c.later.add(t.id); saveLater(); rerun(t, ''); };
      const main = [
        v.approve ? h('button', { type: 'button', class: 'dp-uac-allow', 'data-k': 'finger', disabled: busy || !a.rid, text: 'Approve with fingerprint',
          title: 'Opens the app\'s own screen, which shows the command again and asks for your fingerprint', onclick: () => { if (armed() && !st.act) lib.approve(a.rid); } }) : null,
        v.again && !t.loose ? h('button', { type: 'button', class: 'dp-uac-allow', 'data-k': 'again', disabled: busy, text: mine && st.act === 'rerun' ? 'Asking…' : 'Ask again', onclick: again }) : null,
        v.deny ? h('button', { type: 'button', class: 'dp-uac-deny', 'data-k': 'deny', disabled: busy, text: mine && st.act === 'deny' ? 'Closing…' : 'Don\'t allow', onclick: no }) : null].filter(Boolean);
      return [main.length ? h('div', { class: 'dp-uac-main' }, ...main) : null,
        h('div', { class: 'dp-uac-quiet' },
          v.nokey ? h('button', { type: 'button', class: 'dp-uac-link', 'data-k': 'key', disabled: busy, text: 'Fingerprint key on this phone', onclick: () => lib.keyScreen() }) : null,
          h('button', { type: 'button', class: 'dp-uac-link', 'data-k': 'later', disabled: busy,
            title: t.loose ? 'Closes this and leaves the request waiting: it is listed in Settings, under Administrator commands (Esc)' : 'Closes this and leaves the task waiting in the list (Esc)',
            text: v.kind === 'expired' || v.kind === 'over' ? 'Close' : 'Decide later', onclick: consentLater }))];
    });
  }
  function paintConsent() {
    const c = st.consent;
    if (!c.id) return consentClose();
    consentOpen();
    if (looseId(c.id)) c.task = looseTask(c.id) || c.task; // an admin request with no task: as web/elevate.js last read it
    const el = c.el, t = c.task && c.task.id === c.id ? c.task : null, busy = !!st.act;
    if (!t) {
      c.box.setAttribute('data-tone', 'other');
      fill(el.bandText, 'load', () => ['Your approval is needed']);
      fill(el.count, String(c.waiting), () => (c.waiting > 1 ? [`${c.n} of ${c.waiting} waiting`] : []));
      fill(el.title, 'load|' + c.err, () => [c.err ? 'This task could not be loaded' : 'Loading what is being asked…']);
      fill(el.lead, 'load|' + c.err, () => [c.err ? c.err : '']);
      fill(el.rows, 'load', () => []); fill(el.files, 'load', () => []); fill(el.notes, 'load', () => []);
      fill(el.foot, 'load|' + c.err + '|' + c.busy, () => [h('div', { class: 'dp-uac-quiet' },
        c.err ? h('button', { type: 'button', class: 'dp-uac-link', disabled: c.busy, text: 'Try again', onclick: () => { c.err = ''; consentLoad(); paintConsent(); } }) : null,
        h('button', { type: 'button', class: 'dp-uac-link', text: 'Decide later', onclick: consentLater }))]);
      return;
    }
    if (isAdmin(t.plan)) { paintAdmin(t); return consentFresh(); }
    const p = t.plan || {}, view = consentView(t, consentCtx()), lib = wrLib(), over = view.scope === 'overwrite';
    if (over) consentRoom();
    // The room changed after the overwrite was asked for: the manager would copy nothing, so there is nothing to allow.
    const stale = over && c.room && p.digest && c.room.digest && c.room.digest !== p.digest;
    const gone = over && c.room && c.room.state && c.room.state !== 'open';
    const blocked = view.blocked || (stale ? 'The room has changed since this was asked, so nothing would be copied. Choose "Don\'t allow", then ask again from the Workroom to see what would be copied now.' : '')
      || (gone ? 'The room this would copy from has been deleted, so there is nothing to copy.' : '');
    c.box.setAttribute('data-tone', view.tone);
    c.back.setAttribute('data-tone', view.tone);
    fill(el.bandText, view.tone, () => [view.tone === 'machine' ? 'Control of this PC is being asked for' : view.tone === 'overwrite' ? 'An original would be overwritten'
      : view.tone === 'workroom' ? 'Work in the workroom' : 'Your approval is needed']);
    fill(el.count, c.n + '/' + c.waiting, () => (c.waiting > 1 ? [`${c.n} of ${c.waiting} waiting`] : []));
    fill(el.title, view.title + '|' + c.confirm, () => [c.confirm ? 'Are you sure? This is control of your real PC.' : view.title]);
    fill(el.lead, view.lead + '|' + c.confirm, () => [view.lead]);
    fill(el.rows, JSON.stringify([view.rows, t.text, c.confirm]), () => [
      h('div', { class: 'dp-uac-said' }, h('span', { class: 'dp-uac-k', text: t.source === 'voice' ? 'You said' : p.router === 'asked directly' ? 'The request' : 'You wrote' }),
        h('span', { class: 'dp-uac-quote', text: t.text || '(no text)' })),
      h('dl', { class: 'dp-kv dp-uac-kv' }, view.rows.map(([k, v]) => [h('dt', { text: k }), h('dd', { text: v })]))]);

    // An overwrite: every file it would touch, each opening its diff. The list is the room's own, read just now.
    if (over) {
      if (!c.files && lib) c.files = lib.files({ fate: true });
      const counts = lib ? lib.pure.outcomeText(lib.pure.planOutcome(p.files)) : '';
      fill(el.files, JSON.stringify([t.id, !!c.room, c.roomErr, counts, !!c.files, !!lib || p.prompt]), () => [
        h('h3', { class: 'dp-uac-h', text: 'The files' }),
        counts ? h('p', { class: 'dp-uac-counts', text: counts.replace(/^An overwrite would/, 'Allowing this would') }) : null,
        c.roomErr ? h('div', { class: 'warn', text: 'The list of files could not be read from the room: ' + c.roomErr }) : null,
        c.files ? (c.room ? c.files.el : (c.roomErr ? null : h('div', { class: 'sub', text: 'Reading the files from the room…' })))
          : h('pre', { class: 'dp-pre', text: p.prompt || '(no files listed)' }),
        c.files && c.room ? h('p', { class: 'sub', text: 'Tap a file to see what would change in it.' }) : null]);
      if (c.files && c.room) c.files.update(c.room.state === 'open' ? c.room : null);
    } else fill(el.files, '', () => []);

    fill(el.notes, JSON.stringify([blocked, view.atPc, st.actId === t.id ? st.actErr : '', c.err]), () => [
      blocked ? h('div', { class: 'warn dp-uac-atpc', role: 'note', text: blocked }) : null,
      c.err ? h('div', { class: 'warn', text: 'Could not refresh this task: ' + c.err }) : null,
      st.actErr && st.actId === t.id ? h('div', { class: 'err', role: 'alert', text: 'That did not work: ' + st.actErr }) : null]);

    const mine = st.actId === t.id, canAllow = !!view.main && !blocked;
    fillKeep(el.foot, JSON.stringify([t.id, view.tone, canAllow, view.alts, c.confirm, busy, mine ? st.act : '', over && !!p.room && !!lib]), () => {
      // Control of the PC is asked twice: the first tap only brings up the second question, with the keyboard on "Go back".
      const allow = (scope) => {
        if (!armed() || st.act) return;
        if (scope === 'machine' && !c.confirm) { c.confirm = true; c.armAt = Date.now() + ARM_MS; paintConsent(); focusConsent('back'); return; }
        approve(t, scope);
      };
      const no = () => { if (armed() && !st.act) deny(t); };
      if (c.confirm) {
        return [h('div', { class: 'dp-uac-main' },
          h('button', { type: 'button', class: 'dp-uac-allow', 'data-k': 'yes', disabled: busy, text: mine && st.act === 'approve' ? 'Allowing…' : 'Yes, allow control of this PC', onclick: () => allow('machine') }),
          h('button', { type: 'button', class: 'dp-uac-deny', 'data-k': 'back', disabled: busy, text: 'Go back', onclick: () => { c.confirm = false; paintConsent(); focusConsent('deny'); } }))];
      }
      return [h('div', { class: 'dp-uac-main' },
        canAllow ? h('button', { type: 'button', class: 'dp-uac-allow', 'data-k': 'allow', disabled: busy, text: mine && st.act === 'approve' ? 'Allowing…' : 'Allow', onclick: () => allow(view.main.scope) }) : null,
        h('button', { type: 'button', class: 'dp-uac-deny', 'data-k': 'deny', disabled: busy, text: mine && st.act === 'deny' ? 'Closing…' : 'Don\'t allow', onclick: no })),
      h('div', { class: 'dp-uac-quiet' },
        ...view.alts.map((a) => h('button', { type: 'button', class: 'dp-uac-link', 'data-k': 'alt-' + a.scope, disabled: busy || a.disabled, title: a.disabled ? a.why : a.allows,
          text: a.label, onclick: () => allow(a.scope) })),
        over && p.room && lib ? h('button', { type: 'button', class: 'dp-uac-link', 'data-k': 'room', disabled: busy, title: 'Sets this aside and opens the room, where single files can be settled first',
          text: 'Open the room', onclick: () => { consentLater(); goRoom(p.room); } }) : null,
        h('button', { type: 'button', class: 'dp-uac-link', 'data-k': 'later', disabled: busy, title: 'Closes this and leaves the task waiting in the list (Esc)', text: 'Decide later', onclick: consentLater }))];
    });
    consentFresh();
  }
  function focusConsent(key) {
    const c = st.consent, n = c.box ? c.box.querySelector(`[data-k="${key}"]`) : null;
    if (n && !n.disabled) { try { n.focus({ preventScroll: true }); } catch (e) { /* not focusable */ } }
  }

  /* ---------------------------------------------------------------- the room a task worked in */
  // An overwrite was asked for, from a room or from the task that worked in it. It is a task like any other: its prompt
  // comes up as soon as it waits, and at a level that approves it by itself one line says that it is under way.
  function applied(task) {
    if (!task || !task.id) return;
    addMine(task.id); sentHere.add(task.id);
    st.extras = [summaryOf(task), ...st.extras.filter((t) => t.id !== task.id)].slice(0, 10);
    chatKeep(task);
    consentWatch(task, (t) => {
      if (t.state === 'failed') CBM.toast('The overwrite could not be set up: ' + truncate(t.error || t.status, 150));
      else if (t.grant && t.grant.auto) CBM.toast(`Approved by ${t.grant.by}: the overwrite ${t.state === 'done' ? 'is done' : 'is under way'}`);
      const lib = wrLib();
      if (lib) lib.reload();
    });
    if (st.root && st.root.isConnected) { renderList(); renderChat(); }
  }
  async function askOverwrite(roomId, taskId) {
    const w = st.wr;
    if (w.asking) return;
    w.asking = roomId; w.askErr = ''; w.askId = taskId || ''; paintTask();
    try { applied(await CBM.api('/api/workroom/apply', { id: roomId })); } catch (e) { w.askErr = e.message; }
    w.asking = ''; paintTask();
  }
  // Repaint what shows a room whenever the workroom is read again.
  function hookRooms() {
    const lib = wrLib(), w = st.wr;
    if (!lib || w.hooked) return lib;
    w.hooked = true;
    lib.on(() => { if (st.root && st.root.isConnected && taskView()) paintTask(); });
    return lib;
  }
  function roomSig(t) {
    const r = t.room, w = st.wr;
    if (!r || !r.id) return 0;
    const lib = hookRooms();
    if (lib) lib.load(15000); // asked for on every repaint; read again at most every 15 seconds
    const live = lib ? lib.room(r.id) : undefined;
    return [t.id, t.state, r, live === undefined ? 1 : live === null ? 0 : [live.counts, live.conflicts, live.busy, live.source], !!lib, w.asking, w.askId === t.id ? w.askErr : ''];
  }
  // What a task shows about its room: what the job left there, as the task recorded it, and what can be done with the
  // room as it stands now (later jobs and overwrites change it; it may have been deleted).
  function roomNodes(t) {
    const lib = wrLib(), r = t.room, w = st.wr;
    if (!lib || !r || !r.id) return [];
    const P = lib.pure, going = stateInfo(t.state).active, live = lib.room(r.id), now = live || r;
    const out = [h('div', { class: 'dp-roomline', text: P.workedLine(r, going) })];
    if (live === null) { out.push(h('div', { class: 'sub', text: 'That room has since been deleted.' })); return out; }
    const then = P.countsOf(r), cur = live ? P.countsOf(live) : null;
    if (!going && then && cur && JSON.stringify(then) !== JSON.stringify(cur)) {
      out.push(h('div', { class: 'sub', text: `The room has moved on since: it now holds ${P.countsText(cur)}.` }));
    }
    const can = !going && P.canOverwrite(now);
    out.push(h('div', { class: 'dp-btnrow' },
      h('button', { type: 'button', class: 'small', text: going ? 'Open the room' : 'Review changes', onclick: () => goRoom(r.id) }),
      can ? h('button', { type: 'button', class: 'small', disabled: !!w.asking, title: 'Asks first: you see every file and decide before anything is copied',
        text: w.asking === r.id ? 'Asking…' : 'Overwrite the original…', onclick: () => askOverwrite(r.id, t.id) }) : null));
    if (w.askErr && w.askId === t.id) out.push(h('div', { class: 'err', role: 'alert', text: 'The overwrite could not be asked for: ' + w.askErr }));
    return out;
  }

  function closeTask() { go(st.view, ''); reveal(st.root); }
  function altContent() {
    if (st.view === 'audit') {
      return [h('h2', { text: 'About the audit log' }),
        h('p', { text: 'The dispatcher writes each step of handling a request to this log as it happens. Select an entry to see everything recorded with it.' }),
        h('p', { text: 'Verify integrity re-checks the whole log. A pass shows that no entry was altered or removed since it was written.' }),
        h('p', { class: 'sub', text: 'A pass cannot show that the whole file was not swapped for a different one. To be able to tell, copy the head hash and the number of entries somewhere outside this PC after a check, and compare them later.' })];
    }
    if (st.view === 'settings') {
      return [h('h2', { text: 'About the control level' }),
        h('p', { text: 'The control level sets how much the Dispatcher may do without asking you. At every level, reading and answering runs on its own, and whatever waits is put to you as a prompt on the screen.' }),
        h('p', { class: 'sub', text: 'Control of this PC is separate: it lets an agent act on the real PC instead of a copy. "Ask me each time" is available at every level; "Automatic" is available at level 3.' }),
        h('h2', { text: 'About remote use' }),
        h('p', { text: 'A paired phone sees this same dashboard over Tailscale. It can send tasks, watch them and approve them, up to the scope you allow here.' }),
        h('p', { class: 'sub', text: 'Pairing and revoking are done only at the PC. The control level is changed at the PC, or in the phone app while it is connected over Tailscale. "Voice on this device" is kept on each device.' }),
        h('h2', { text: 'About administrator commands' }),
        h('p', { text: 'Some things need administrator rights on this PC. Such a command is never run on trust: it is shown to you, and the PC runs it once, exactly as shown, only after your phone has signed it with a key that your fingerprint unlocks.' }),
        h('p', { class: 'sub', text: 'The key stays inside your phone and is enrolled at the PC by hand. This page holds no key: it can show a command and refuse it, never approve it.' }),
        h('h2', { text: 'About the persona' }),
        h('p', { text: `${pname()} is the character that answers you: it talks with you itself, and puts an agent on the job when work is needed. You give it its name and its personality, and it remembers what it learns about you as you talk.` }),
        h('p', { text: 'Rating what it says is how you teach it. "Good" keeps a reply as an example of what you want. "Not like that" lets you write what it should have said, and a rule for it to follow from now on.' }),
        h('p', { class: 'sub', text: 'The persona pack holds the character, what it knows about you, its rules and the conversations it can learn from, so that the same character can be given to BiMo.' }),
        h('h2', { text: 'About voice learning' }),
        h('p', { text: 'The dispatcher hears you and speaks with the same engines BMO uses, and both run on this PC. While "Learn from my voice" is on, what you say into the microphone here is kept with the words that were recognised.' }),
        h('p', { text: 'Checking those words is how you teach it: play a recording, fix the words if they are wrong, and press Enter. The bundle for BMO holds the recordings, their words and what was measured about how you speak.' }),
        h('p', { class: 'sub', text: 'Recordings stay on this PC. They are never sent to an online service.' })];
    }
    if (st.sel) {
      if (st.taskErr) {
        return [h('h2', { text: 'Task ' + st.sel }), h('div', { class: 'err', text: 'Could not load this task: ' + st.taskErr }),
          h('div', { class: 'dp-btnrow' }, h('button', { type: 'button', text: 'Try again', onclick: () => { st.taskErr = ''; renderDetail(); loadTask(); } }),
            h('button', { type: 'button', text: 'Close', onclick: closeTask }))];
      }
      return [h('div', { class: 'sub', text: 'Loading task…' })];
    }
    if (st.view === 'workroom') {
      return [h('h2', { text: 'About the workroom' }),
        h('p', { text: 'A job that changes files does not touch your project. It gets a room: a copy of the project in the workroom\'s folder. The agent changes the copy, and the commands it runs are sealed in that room: they can read what they need and write nowhere else.' }),
        h('p', { text: 'Open a room to see what changed in it, file by file, with the lines that were added and removed. A file you do not want changed can be put back as the original has it.' }),
        h('p', {}, h('b', { text: 'Overwrite the original' }), ' copies the room\'s changed files over your project. It always asks first and shows every file. Each file it replaces is backed up before it is replaced.'),
        h('p', { class: 'sub', text: 'A conflict is a file that changed in the original after the copy was made. An overwrite leaves it alone until you say which version to keep. Files deleted in a room stay in the original.' })];
    }
    return [h('h2', { text: 'How the Dispatcher works' }),
      h('p', { text: 'Say or type what you want done. The dispatcher plans the task, picks a project and who runs it, and works out how far the job needs to reach.' }),
      h('p', { text: 'There are four reaches, smallest first:' }),
      h('ul', { class: 'list' },
        h('li', {}, h('b', { text: 'Read only: ' }), 'look and answer. This never asks.'),
        h('li', {}, h('b', { text: 'Workroom: ' }), 'an agent works on a copy of the project in a room of its own and runs commands sealed there. The original is never touched.'),
        h('li', {}, h('b', { text: 'Overwrite an original: ' }), 'copy what changed in a room back over the original. Every replaced file is backed up first.'),
        h('li', {}, h('b', { text: 'Control of this PC: ' }), 'an agent acts on the real PC. This is off unless you switch it on.')),
      h('p', { text: 'The control level, in Settings, decides which of these run on their own and which wait for you. When one waits, a prompt asks you on the screen: nothing is ever allowed by voice.' }),
      h('p', {}, h('b', { text: 'An administrator command ' }), 'stands apart from these: one command run with administrator rights on this PC. It always waits, and it is approved only in the Dispatch app on your phone, with your fingerprint.'),
      h('p', { class: 'sub', text: 'Progress shows here and in the strip at the bottom of every tab. Every step is written to the audit log.' })];
  }

  // who: the name to put on the line when it was not the agent that spoke but the persona, acknowledging the task.
  function eventRow(e, who) {
    const kind = KIND_LABEL[e.kind] ? e.kind : 'other';
    const row = h('div', { class: 'dp-ev dp-ev-' + kind, onclick: () => { if (!String(W.getSelection ? W.getSelection() : '')) row.classList.toggle('dp-open'); } },
      h('span', { class: 'dp-evt mono', text: clock(e.t) }),
      h('span', { class: 'dp-evk', text: who || KIND_LABEL[e.kind] || String(e.kind || 'event') }),
      h('span', { class: 'dp-evx', text: e.text == null ? '' : String(e.text) }));
    return row;
  }
  // Append new events; follow the end unless the user has scrolled up. m remembers what its box shows
  // (feedKeys, feedTask, feedStick): st for the selected task's feed, a chat row for its own.
  function feedInto(box, m, t) {
    const evs = Array.isArray(t.events) ? t.events : [], old = m.feedKeys;
    const keys = evs.map(eventKey), same = m.feedTask === t.id;
    if (same && !keys.length && !old.length && box.firstChild) return; // still nothing to show
    let start = 0;
    if (same && old.length && old.length <= keys.length && keys[0] === old[0] && keys[old.length - 1] === old[old.length - 1]) start = old.length;
    else box.replaceChildren();
    for (let i = start; i < evs.length; i++) box.append(eventRow(evs[i], evs[i].kind === 'say' && t.say && evs[i].text === t.say ? pname() : ''));
    if (!evs.length) box.append(h('div', { class: 'sub dp-evnone', text: 'Nothing has happened yet.' }));
    const grew = start < evs.length;
    m.feedKeys = keys; m.feedTask = t.id;
    if (grew && m.feedStick) box.scrollTop = box.scrollHeight;
  }

  function renderDetail() {
    const el = st.el, t = taskView() && st.task && st.task.id === st.sel ? st.task : null;
    show(el.dTask, !!t); show(el.dAlt, !t);
    if (!t) return fill(el.dAlt, JSON.stringify([taskView() ? 'tasks' : st.view, taskView() ? st.sel : '', st.taskErr, st.view === 'settings' ? pname() : '']), altContent);
    const info = stateInfo(t.state), p = t.plan, need = t.state === 'needs_approval', busy = !!st.act;
    const ran = t.started ? (t.ended || nowS()) - t.started : null;
    const row = (k, v) => (v == null || v === '' ? null : [h('dt', { text: k }), h('dd', {}, v)]);

    fill(el.dHead, JSON.stringify([t.id, t.state, t.text, t.status, t.source, t.actor, t.created, ran == null ? -1 : Math.round(ran), st.taskErr]), () => [
      h('div', { class: 'dp-dtop' }, h('span', { class: 'dp-pill ' + stateClass(t.state), text: info.label }), h('span', { class: 'sub mono', text: t.id }),
        h('span', { class: 'spacer' }), h('button', { type: 'button', class: 'small', text: 'Close', onclick: closeTask })),
      h('h2', { class: 'dp-dtext', text: t.text || '(no text)' }),
      h('div', { class: 'dp-dstatus', text: t.status || '' }),
      h('div', { class: 'sub', text: [t.source === 'voice' ? 'Spoken' : 'Typed', actorText(t.actor), t.created ? 'sent ' + CBM.ago(t.created) : '',
        ran != null ? (t.ended ? 'ran for ' : 'running for ') + duration(ran) : ''].filter(Boolean).join(' · ') }),
      st.taskErr ? h('div', { class: 'warn', text: 'Could not refresh this task: ' + st.taskErr }) : null,
    ]);

    const who = pname();
    fill(el.dPlan, JSON.stringify([t.id, p, t.grant, t.state === 'planning', who, isAdmin(p) && !!elLib()]), () => {
      if (!p) return [h('h4', { text: 'Plan' }), h('div', { class: 'sub', text: t.state === 'planning' ? 'The dispatcher is working out what this task needs…' : 'No plan was made for this task.' })];
      if (isAdmin(p)) { // one command for the elevation helper: shown whole, with who approved it and with which key
        return [h('h4', { text: 'Plan' }),
          p.summary ? h('div', { class: 'dp-summary', text: p.summary }) : null,
          h('dl', { class: 'dp-kv' }, row('Run by', EXEC_NAME.helper), row('Scope asked', scopeName(p.scope)), row('Why', p.reason), row('Folder', p.cwd), row('Planned by', p.router),
            t.grant ? row('Approved', [grantText(t.grant), CBM.ago(t.grant.at)].filter(Boolean).join(', ')) : null),
          h('h4', { text: 'The command' }), adminCommand(p.command)];
      }
      const asked = scopeName(p.scope) + (['workroom', 'overwrite'].includes(p.scope) && p.target ? ' (' + p.target + ')' : '');
      const manager = byManager(p); // an overwrite: the manager copies the files itself, so there is no agent and no model to name
      if (isDirect(p)) { // answered by the persona itself: no agent, no scope, no brief
        return [h('h4', { text: 'Plan' }),
          h('div', { class: 'dp-summary', text: `${who} answered this itself. No agent was sent and nothing on the PC was changed.` }),
          h('dl', { class: 'dp-kv' }, row('Answered by', [who, p.model].filter(Boolean).join(' · ')))];
      }
      return [h('h4', { text: 'Plan' }),
        p.summary ? h('div', { class: 'dp-summary', text: p.summary }) : null,
        h('dl', { class: 'dp-kv' },
          row('Project', p.project ? h('a', { href: '#', text: p.project, title: 'Open this project in the map',
            onclick: (e) => { e.preventDefault(); CBM.openProject(p.project); } }) : 'none'),
          row('Run by', manager ? 'The manager' : [p.executor, p.model].filter(Boolean).join(' · ')),
          row('Scope asked', asked), row('Why', p.reason), row('Folder', p.cwd), row('Planned by', p.router),
          t.grant ? row('Approved', [grantText(t.grant), CBM.ago(t.grant.at)].filter(Boolean).join(', ')) : null),
        h('details', { class: 'dp-prompt', open: st.promptOpen, ontoggle: (e) => { st.promptOpen = e.target.open; } },
          h('summary', { text: manager ? 'Files to copy' : 'Brief given to the agent' }), h('pre', { class: 'dp-pre', text: p.prompt || '(empty)' }))];
    });

    fill(el.dApprove, JSON.stringify(approveSig(t)), () => approvalBox(t));
    fill(el.dRoom, JSON.stringify(roomSig(t)), () => { const kids = roomNodes(t); return kids.length ? [h('h4', { text: 'Workroom' }), ...kids] : []; });

    const sum = summariseEvents(t.events);
    fill(el.dFeedHead, sum.line, () => [h('h4', { text: 'Activity' }), h('div', { class: 'sub', text: sum.line })]);
    feedInto(el.feed, st, t);

    const told = !isDirect(p) && t.state === 'done' && t.spoken ? String(t.spoken) : '';
    // An admin command: what the helper reported about the run (exit code, whether it really had administrator rights).
    const adm = isAdmin(p), alib = adm ? hookElevate() : null, areq = alib && p.request && !need && t.state !== 'planning' ? alib.need(p.request, 2500) : null;
    fill(el.dResult, JSON.stringify([t.id, t.result, t.error, t.cost_usd, t.turns, t.started, t.ended, t.state, isDirect(p), told, told ? who : '',
      adm ? [t.grant, areq ? [areq.state, areq.error, areq.result] : 0] : 0]), () => {
      if (adm) return adminResult(t, areq, told, who);
      const facts = taskFacts(t);
      const blank = t.state === 'done' && !t.result && !t.error;
      if (!t.result && !t.error && !facts.length && !blank) return [];
      return [h('h4', { text: 'Result' }),
        t.error ? h('div', { class: 'err', text: t.error }) : null,
        told ? h('div', { class: 'dp-told' }, h('span', { class: 'sub', text: `As ${who} put it: ` }), told) : null,
        t.result ? h('div', { class: 'dp-result', text: t.result }) : null,
        blank ? h('div', { class: 'sub', text: isDirect(p) ? 'There was no answer to give.' : 'The agent finished without a written report.' }) : null,
        facts.length ? h('div', { class: 'sub dp-facts', text: facts.join(' · ') }) : null];
    });

    const direct = isDirect(p), copies = byManager(p), scopes = rerunScopes(p, pcNow());
    if (st.rerunScope && !scopes.includes(st.rerunScope)) st.rerunScope = '';
    // Whether the level lets the chosen scope start by itself: said under the picker, so "Run again" holds no surprise.
    const lv = levelNow(), runsAlone = st.rerunScope === 'read' || (st.rerunScope === 'workroom' && lv != null && lv >= 1) || (st.rerunScope === 'machine' && pcNow() === 'auto');
    fill(el.dActions, JSON.stringify([t.id, t.state, st.act, need || st.actId !== t.id ? '' : st.actErr, st.rerunScope, direct, copies, scopes, runsAlone, adm, t.service ? t.service.key : '', st.svcBusy || '']), () => {
      const out = [];
      if (t.service && t.service.can_restart) out.push(serviceButton(t.service));
      if (['planning', 'queued', 'running'].includes(t.state)) {
        out.push(h('button', { type: 'button', disabled: busy, text: st.act === 'cancel' ? 'Cancelling…' : 'Cancel task', onclick: () => cancel(t) }));
      }
      if (!info.active && (direct || copies || adm)) { // nothing to choose: a reply reached nothing, and an overwrite or an admin command is asked again as it was
        out.push(h('button', { type: 'button', disabled: busy, text: st.act === 'rerun' ? 'Asking…' : 'Ask again', onclick: () => rerun(t, '') }));
      } else if (!info.active) {
        out.push(h('select', { 'aria-label': 'Scope for the new run', disabled: busy, onchange: (e) => { st.rerunScope = e.target.value; renderDetail(); } },
          h('option', { value: '', selected: !st.rerunScope, text: 'Scope: plan it again' }),
          ...scopes.map((s) => h('option', { value: s, selected: st.rerunScope === s, text: 'Scope: ' + SCOPE_NAME[s].toLowerCase() }))),
        h('button', { type: 'button', class: 'primary', disabled: busy, text: st.act === 'rerun' ? 'Starting…' : 'Run again', onclick: () => rerun(t) }));
      }
      return [h('div', { class: 'dp-btnrow' }, ...out, h('button', { type: 'button', text: 'Show in audit log', onclick: () => go('audit', t.id) })),
        !info.active && !direct && !copies && !adm && st.rerunScope && !runsAlone ? h('div', { class: 'sub', text: 'The new run will wait for your approval before it starts.' }) : null,
        !info.active && adm ? h('div', { class: 'sub', text: 'Asking again files a new request, which waits for your fingerprint on your phone.' }) : null,
        !info.active && copies ? h('div', { class: 'sub', text: 'Asking again looks at the room as it is now, and waits for your approval unless the control level gives it.' }) : null,
        need ? null : errBox(t)];
    });
  }

  // What came of an administrator command: who approved it and with which key, then what the command printed, as it
  // was printed. A command that never ran says so in plain words. req: its request, when the PC still has it.
  function adminResult(t, req, told, who) {
    const s = t.state, res = req && req.result ? req.result : null, lib = elLib(), out = [];
    const say = (text) => out.push(h('div', { class: 'el-outcome', text }));
    if (s === 'planning' || s === 'needs_approval' || s === 'queued') return [];
    out.push(h('h4', { text: 'Result' }));
    if (t.grant) out.push(h('div', { class: 'el-approved', text: 'Approved ' + grantText(t.grant) + '.' }));
    if (s === 'running') say('The elevation helper is running the command now.');
    else if (s === 'denied') say('This was not allowed, so nothing was run.');
    else if (s === 'cancelled') say(t.started ? 'This was cancelled after the command had been started.' : 'This was cancelled before it was approved, so nothing was run.');
    else if (s === 'failed') out.push(h('div', { class: 'err', text: (lib ? lib.pure.sentence(t.error) : String(t.error || '')) || 'The command failed.' }));
    if (told) out.push(h('div', { class: 'dp-told' }, h('span', { class: 'sub', text: `As ${who} put it: ` }), told));
    if (t.result) {
      out.push(h('div', { class: 'sub', text: s === 'done' ? 'What the command printed:' : 'What it printed:' }),
        h('pre', { class: 'dp-pre el-out', tabindex: '0', 'aria-label': 'What the command printed', text: t.result }));
    }
    const facts = [res && typeof res.exit === 'number' ? 'Exit code ' + res.exit : '', t.started && t.ended ? 'took ' + duration(t.ended - t.started) : ''].filter(Boolean);
    if (facts.length) out.push(h('div', { class: 'sub dp-facts', text: facts.join(' · ') }));
    if (res && res.elevated === false) out.push(h('div', { class: 'warn', text: 'The elevation helper ran this without administrator rights.' }));
    return out;
  }

  /* ---------------------------------------------------------------- chat */
  const RESULT_CHARS = 1400, RESULT_LINES = 16; // a longer report is folded until asked for
  const chatShowing = () => !!st.root && st.root.isConnected && st.view === 'chat';
  // The glob stage is optional: without web/glob.js, or if it throws, the chat works the same.
  function glob(method, ...args) {
    const s = st.chat.stage;
    if (!s || typeof s[method] !== 'function') return;
    try { s[method](...args); } catch (e) { console.error(e); }
  }
  function stageOn() {
    const ch = st.chat, host = st.el.stage, ok = !!(CBM.glob && typeof CBM.glob.stage === 'function') && !ch.stageBad;
    show(host, ok);
    if (!ok || ch.stage || !host.isConnected) return;
    try {
      ch.stage = CBM.glob.stage(host) || null;
      if (ch.stage) { ch.stage.onPick = (id) => pickTask(id, true); ch.stage.onHub = hubTap; }
    } catch (e) { console.error(e); ch.stage = null; }
    if (!ch.stage) { ch.stageBad = true; host.replaceChildren(); show(host, false); }
    else { glob('name', pname()); paintConvo(); }
  }
  // The persona's name, wherever the page has written it into something that is not rebuilt on every poll.
  function paintName() {
    const name = pname(), c = st.cel;
    if (!c.text || st.nameShown === name) return;
    st.nameShown = name;
    c.text.placeholder = 'Message ' + toWhom(); c.text.setAttribute('aria-label', 'Message ' + toWhom());
    st.el.talk.setAttribute('aria-label', 'Conversation with ' + toWhom());
    glob('name', name);
  }
  // The face that goes with a line, on the dispatcher glob: for as long as the line is spoken (talking), or for about the
  // time it takes to read when it is only shown. A conversation shows its own (see paintConvo).
  function moodOn(mood, ms, talking) {
    const ch = st.chat;
    clearTimeout(ch.moodTimer); ch.moodTimer = 0;
    ch.mood = mood || ''; ch.moodTalking = !!(mood && talking);
    if (ch.mood && ms) ch.moodTimer = setTimeout(() => moodOn(''), ms);
    if (st.cel.talkBtn) paintConvo();
  }
  // Say one of the persona's lines aloud outside a conversation, with its face on the glob while it is spoken.
  async function speakLine(text, mood) {
    if (!text) return;
    if (!mood) return sayText(text);
    const began = Date.now();
    moodOn(mood, 90000, true);
    await sayText(text);
    if (st.chat.mood !== mood || !st.chat.moodTalking) return; // another line has taken over
    // A voice that cannot tell when it has finished answers at once: the face then stays for about as long as the reading takes.
    if (Date.now() - began < 600) moodOn(mood, lingerMs(text), false); else moodOn('');
  }
  // A full task came in. For one sent from this page: speak the persona's acknowledgement once, as soon as it is there,
  // and put the face of a new line on the glob.
  function noticeTask(task) {
    const id = task.id;
    if (!sentHere.has(id)) return;
    const waited = convo.own.get(id) === 'wait'; // the conversation is waiting on this task and speaks for it itself
    if (task.say && GOING.includes(task.state) && !acked.has(id) && !waited) {
      acked.add(id);
      if (convo.on) convoSay(ackSpeech(task), lineMood(task)); else if (speakOn() && canSpeak()) speakLine(ackSpeech(task), lineMood(task));
    }
    const mood = lineMood(task), key = id + (task.state === 'done' ? ':end' : ':say');
    if (!mood || lineSeen.has(key)) return;
    lineSeen.add(key);
    if (!convo.on && !st.chat.moodTalking) moodOn(mood, lingerMs(task.state === 'done' ? (isDirect(task.plan) ? task.result : task.spoken) : task.say), false);
  }
  function stageOff() {
    const ch = st.chat;
    if (!ch.stage) return;
    glob('destroy'); ch.stage = null;
    st.el.stage.replaceChildren(); // the next stage starts from an empty host
  }

  function chatKeep(task) {
    const ch = st.chat;
    if (!task || !task.id) return;
    const old = ch.full.get(task.id);
    if (!old || (task.updated || 0) >= (old.updated || 0)) ch.full.set(task.id, task);
    if (typeof task.created === 'number') ch.created.set(task.id, task.created);
    if (task.state === 'needs_approval' && (!old || old.state !== 'needs_approval')) consentSoon(); // its prompt comes up now, not at the next poll
    noticeTask(task);
  }
  // Newest first: the live list, tasks just sent from here and the older ones loaded once, each with the freshest state known.
  function chatTasks() {
    const ch = st.chat, all = mergeTasks(liveTasks(), st.extras, ch.known);
    ch.known = all.slice(0, CHAT_KNOWN);
    const ids = new Set(ch.known.map((t) => t.id));
    for (const m of [ch.full, ch.created, ch.err]) for (const id of [...m.keys()]) if (!ids.has(id)) m.delete(id);
    ch.shown = all.slice(0, CHAT_MAX).map((s) => {
      const f = ch.full.get(s.id), out = f && (f.updated || 0) >= (s.updated || 0) ? Object.assign({}, s, summaryOf(f)) : Object.assign({}, s);
      if (ch.created.has(s.id)) out.created = ch.created.get(s.id);
      return out;
    });
    return ch.shown;
  }
  async function chatLoadList() {
    const ch = st.chat;
    if (ch.listed || ch.listBusy || Date.now() - ch.listAt < 10000) return;
    ch.listBusy = true; ch.listAt = Date.now();
    try {
      const r = await CBM.api('/api/dispatch/tasks?limit=' + CHAT_MAX);
      ch.known = mergeTasks(ch.known, [], Array.isArray(r) ? r : (r && Array.isArray(r.tasks) ? r.tasks : []));
      ch.listed = true;
    } catch (e) { /* the live list still fills the conversation; this is asked for again later */ }
    ch.listBusy = false;
    if (chatShowing()) { renderChat(); chatRefresh(); chatFast(); }
  }
  // Full tasks are fetched a few at a time and cached; only rows whose task has moved on are fetched again.
  function chatWant(id) {
    const ch = st.chat;
    if (!ch.busy.has(id) && !ch.queue.includes(id)) ch.queue.push(id);
  }
  function chatPump() {
    const ch = st.chat;
    while (ch.busy.size < CHAT_FETCHES && ch.queue.length) chatFetch(ch.queue.shift());
  }
  async function chatFetch(id) {
    const ch = st.chat;
    ch.busy.add(id);
    try { chatKeep(await CBM.api('/api/dispatch/task?id=' + encodeURIComponent(id))); ch.err.delete(id); } catch (e) {
      const was = ch.err.get(id);
      ch.err.set(id, { text: e.message, at: Date.now(), n: was ? was.n + 1 : 1 });
    }
    ch.busy.delete(id);
    if (!chatShowing()) { ch.queue.length = 0; return; }
    renderChat(); chatPump(); chatFast();
  }
  function chatRefresh() {
    const ch = st.chat, live = new Map(liveTasks().map((t) => [t.id, t])), now = Date.now();
    if (!ch.listed) chatLoadList();
    for (const s of ch.shown) {
      if (s.id === st.sel) continue; // the selected task is kept fresh by loadTask, which feeds the same cache
      const bad = ch.err.get(s.id), f = ch.full.get(s.id);
      if (bad && now - bad.at < Math.min(60000, 10000 * bad.n)) continue;
      if (!f || chatStale(live.get(s.id), f)) chatWant(s.id);
    }
    chatPump();
  }
  // Rows that are being planned or are running are fetched again every second and a half, as the selected task is by scheduleFast.
  function chatFast() {
    const ch = st.chat;
    clearTimeout(ch.timer); ch.timer = 0;
    if (!chatShowing()) return;
    const hot = ch.shown.filter((s) => s.id !== st.sel && (s.state === 'planning' || s.state === 'running')).map((s) => s.id);
    if (!hot.length) return;
    ch.timer = setTimeout(() => {
      ch.timer = 0;
      if (!chatShowing()) return;
      if (!document.hidden) { for (const id of hot) if (!ch.err.has(id)) chatWant(id); chatPump(); }
      if (!ch.busy.size) chatFast(); // otherwise the answers start the next round
    }, 1500);
  }

  function pickTask(id, jump) {
    id = id == null ? '' : String(id);
    if (!id) return;
    if (st.sel === id) { if (jump) showTurn(id); return reveal(st.side); }
    st.wantDetail = true; st.chat.jump = jump ? id : '';
    go('chat', id);
  }
  function turnClick(e, id) {
    const at = e.target;
    if (at && at.closest && at.closest('button, a, select, input, textarea, summary, label, .dp-feed, .dp-rate')) return; // a control inside the row was used
    if (String(W.getSelection ? W.getSelection() : '')) return; // text is being selected
    pickTask(id, false);
  }
  // Bring a row into the conversation's own scroll area.
  function showTurn(id) {
    const ch = st.chat, rec = ch.rows.get(id), box = st.el.talk;
    if (!rec) return;
    const b = box.getBoundingClientRect(), r = rec.el.getBoundingClientRect();
    if (r.top >= b.top && r.bottom <= b.bottom) return;
    box.scrollTop += r.top - b.top - 8;
    ch.top = box.scrollTop; ch.stick = atBottom(box.scrollHeight, box.scrollTop, box.clientHeight);
  }
  function chatStick() {
    const box = st.el.talk;
    if (!box || st.view !== 'chat' || !st.chat.stick) return;
    box.scrollTop = box.scrollHeight;
    st.chat.top = box.scrollTop;
  }
  // Nodes that were detached and put back, or hidden and shown, come back scrolled to the top.
  function chatRestore() {
    const ch = st.chat, box = st.el.talk;
    growText();
    box.scrollTop = ch.stick ? box.scrollHeight : ch.top;
    ch.top = box.scrollTop;
    for (const r of ch.rows.values()) if (r.feed && r.feedStick && ch.open.has(r.id)) r.feed.scrollTop = r.feed.scrollHeight;
  }
  function growText() {
    const ta = st.cel.text;
    if (!ta) return;
    ta.style.height = 'auto';
    const need = ta.scrollHeight;
    ta.style.height = need ? Math.min(need + 2, 150) + 'px' : ''; // 0 while the view is hidden
    chatStick();
  }
  // On a phone the page scrolls, so the chat is given the height left between the header and the dock.
  function chatSize() {
    const main = st.root.parentNode;
    if (!main || !main.getBoundingClientRect) return;
    const px = Math.round(main.getBoundingClientRect().top + (W.scrollY || 0) + ((CBM.dock && CBM.dock.offsetHeight) || 0)) + 'px';
    if (st.root._chrome !== px) { st.root._chrome = px; st.root.style.setProperty('--dp-chrome', px); }
  }

  function avatarNode(state) {
    let node = null;
    if (CBM.glob && typeof CBM.glob.avatar === 'function') { try { node = CBM.glob.avatar(26, state); } catch (e) { node = null; } }
    return h('span', { class: 'dp-av dp-av-' + state, 'aria-hidden': 'true' }, node && node.nodeType ? node : h('span', { class: 'dp-avdot' }));
  }
  // One reply from the dispatcher: its glob, then a gel bubble.
  const aiRow = (state, cls, ...kids) => h('div', { class: 'dp-ai' }, avatarNode(state), h('div', { class: 'dp-gel dp-gel-ai' + (cls ? ' ' + cls : '') }, ...kids));

  /* ---- the persona's lines: loaded once for the ratings they carry, and rated from under each line */
  function keepLine(line) {
    const p = st.persona;
    if (!line || !line.id) return;
    p.lines.set(line.id, line);
    p.byTask = null; // worked out again when a task next asks for its line
  }
  // The newest lines, for the ratings the lines on screen already have and for the greetings among them.
  async function loadLines(force) {
    const p = st.persona;
    if (!persona() || p.linesBusy || (!force && Date.now() - p.linesAt < 30000)) return;
    p.linesBusy = true; p.linesAt = Date.now();
    try {
      const r = await CBM.api('/api/persona/lines?limit=120');
      for (const line of (r && Array.isArray(r.lines) ? r.lines : []).slice().reverse()) keepLine(line);
    } catch (e) { /* the lines show unrated until this answers; it is asked for again later */ }
    p.linesBusy = false;
    paintLines();
  }
  // The line that answered a task: by the id the task names, or the newest reply or report recorded for it.
  function lineFor(id, taskId) {
    const p = st.persona;
    if (!p.byTask) p.byTask = linesByTask([...p.lines.values()]);
    return (id && p.lines.get(id)) || (taskId && p.byTask.get(taskId)) || null;
  }
  function formOf(id) {
    const p = st.persona;
    let f = p.forms.get(id);
    if (!f) { f = { open: false, better: '', lesson: '', busy: false, err: '', note: '', timer: 0 }; p.forms.set(id, f); }
    return f;
  }
  // Ratings show in the chat and under "What it said" in Settings: repaint whichever is on screen.
  function paintLines() {
    if (!st.root || !st.root.isConnected) return;
    if (st.view === 'chat') renderChat(); else if (st.view === 'settings') renderSaid();
  }
  // done: the form was saved, so it closes and one line says so.
  async function sendFeedback(id, body, done) {
    const p = st.persona, f = formOf(id);
    if (f.busy) return;
    clearTimeout(f.timer);
    f.busy = true; f.err = ''; f.note = ''; paintLines();
    try {
      const r = await CBM.api('/api/persona/feedback', body);
      if (r && r.line && r.line.id) keepLine(r.line);
      if (r && Array.isArray(r.rules) && p.info && p.info.card) p.info.card.rules = r.rules;
      if (done) {
        f.open = false; f.note = feedbackNote(r);
        f.timer = setTimeout(() => { f.note = ''; paintLines(); }, 6000);
      }
      p.at = 0; // its counts have changed: Settings asks for them again
    } catch (e) { f.err = 'That was not saved: ' + e.message; }
    f.busy = false; paintLines();
  }
  const rateGood = (id) => { const f = formOf(id); f.open = false; sendFeedback(id, goodBody(id, st.persona.lines.get(id)), false); };
  function rateOpen(id) {
    const f = formOf(id), now = rateOf(st.persona.lines.get(id));
    if (f.busy) return;
    f.open = !f.open; f.err = ''; f.note = '';
    if (f.open) { f.better = now.better; f.lesson = now.lesson; }
    paintLines();
  }
  const rateSave = (id) => sendFeedback(id, feedbackBody(id, st.persona.lines.get(id), formOf(id)), true);
  const rateClear = (id) => { formOf(id).open = false; sendFeedback(id, { id, rating: null }, false); };
  // What sits under one of the persona's lines: who said it and with what face, then "Good" and "Not like that" when the
  // line can be rated (id). The form opens in place. Typing in it rebuilds nothing, so the keyboard stays where it is.
  // listed: the line is a row under "What it said", which shows a correction in full.
  function paintRate(box, id, who, listed) {
    const p = st.persona, f = id ? p.forms.get(id) || null : null, now = rateOf(id ? p.lines.get(id) : null);
    const open = !!(f && f.open), busy = !!(f && f.busy);
    fillKeep(box, JSON.stringify([id, who, now, open, busy, f ? [f.err, f.note] : 0]), () => {
      const out = [h('div', { class: 'dp-raterow' },
        who ? h('span', { class: 'dp-ratewho', text: who }) : null,
        id ? h('button', { type: 'button', class: 'dp-ratebtn' + (now.good ? ' on dp-good' : ''), 'data-k': 'good', 'aria-pressed': String(now.good), disabled: busy,
          title: now.good ? 'Marked as good. Tap to take that back.' : 'This is the kind of answer you want', text: 'Good', onclick: () => rateGood(id) }) : null,
        id ? h('button', { type: 'button', class: 'dp-ratebtn' + (now.bad ? ' on dp-bad' : ''), 'data-k': 'bad', 'aria-pressed': String(now.bad), 'aria-expanded': String(open),
          disabled: busy, title: now.bad ? 'Marked as not what you want. Tap to change what you wrote.' : 'Say what it should have said, or what should change',
          text: 'Not like that', onclick: () => rateOpen(id) }) : null,
        now.better && !open && !listed ? h('span', { class: 'dp-ratetag', text: 'corrected' }) : null, // the list under "What it said" shows the correction itself
        f && f.note ? h('span', { class: 'dp-ratenote', role: 'status', text: f.note }) : null)];
      if (open) {
        const keys = (e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); rateSave(id); } };
        out.push(h('div', { class: 'dp-rateform' },
          h('label', { class: 'dp-ratefield' }, h('span', { text: 'What should it have said?' }),
            h('textarea', { class: 'dp-input dp-ratetext', rows: '2', maxlength: '1500', 'data-k': 'better', disabled: busy, text: f.better,
              oninput: (e) => { f.better = e.target.value; }, onkeydown: keys })),
          h('label', { class: 'dp-ratefield' }, h('span', { text: 'What should change from now on?' }),
            h('input', { type: 'text', class: 'dp-input', maxlength: '240', 'data-k': 'lesson', disabled: busy, value: f.lesson, autocomplete: 'off', enterkeyhint: 'done',
              placeholder: 'One sentence. It becomes a rule it follows.',
              oninput: (e) => { f.lesson = e.target.value; },
              onkeydown: (e) => { if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); rateSave(id); } } })),
          h('div', { class: 'sub', text: 'Both are optional. Save with neither only marks this as not what you want.' }),
          h('div', { class: 'dp-btnrow' },
            h('button', { type: 'button', class: 'small primary', 'data-k': 'save', disabled: busy, text: busy ? 'Saving…' : 'Save', onclick: () => rateSave(id) }),
            h('button', { type: 'button', class: 'small', 'data-k': 'cancel', disabled: busy, text: 'Cancel', onclick: () => rateOpen(id) }),
            now.bad ? h('button', { type: 'button', class: 'small', 'data-k': 'clear', disabled: busy, text: 'Take the rating back', onclick: () => rateClear(id) }) : null)));
      }
      if (f && f.err) out.push(h('div', { class: 'err', role: 'alert', text: f.err }));
      return out;
    });
  }

  // A greeting is the persona's own line with no task behind it: one bubble, and the same rating under it.
  function makeGreet(s) {
    const r = { id: s.id, greet: true, sig: '' };
    r.slot = h('div', { class: 'dp-slot' });
    r.rate = h('div', { class: 'dp-rate' });
    r.el = h('div', { class: 'dp-turn dp-greet' }, r.slot, r.rate);
    return r;
  }
  function updateGreet(r, s) {
    const line = st.persona.lines.get(s.id) || s.greet;
    fill(r.slot, String(line.reply || ''), () => [aiRow('idle', '', h('div', { class: 'dp-geltext', text: String(line.reply || '') }))]);
    paintRate(r.rate, s.id, [pname(), line.mood, when(line.t, nowS())].filter(Boolean).join(' · '));
  }

  function makeTurn(s) {
    if (s.greet) return makeGreet(s);
    const id = s.id, ch = st.chat, r = { id, feedKeys: [], feedTask: '', feedStick: true, meSig: '', avState: '' };
    r.meText = h('div', { class: 'dp-geltext' });
    r.meMeta = h('div', { class: 'dp-turnmeta' });
    r.me = h('div', { class: 'dp-me' },
      h('div', { class: 'dp-gel dp-gel-me', role: 'button', tabindex: '0', title: 'Show this task in full',
        onkeydown: (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pickTask(id, false); } } }, r.meText), r.meMeta);
    r.say = h('div', { class: 'dp-slot' });
    r.plan = h('div', { class: 'dp-slot' });
    r.ask = h('div', { class: 'dp-slot' });
    r.liveAv = h('span', { class: 'dp-avslot' });
    r.liveText = h('span', { class: 'dp-livetext' });
    r.toggle = h('button', { type: 'button', class: 'small dp-acttoggle', 'aria-expanded': 'false',
      onclick: () => { if (ch.open.has(id)) ch.open.delete(id); else ch.open.add(id); r.feedStick = true; renderChat(); } });
    r.feed = h('div', { class: 'dp-feed dp-chatfeed dp-hide', tabindex: '0', 'aria-label': 'Activity',
      onscroll: () => { if (r.feed.isConnected) r.feedStick = atBottom(r.feed.scrollHeight, r.feed.scrollTop, r.feed.clientHeight, 30); } });
    r.live = h('div', { class: 'dp-ai dp-hide' }, r.liveAv,
      h('div', { class: 'dp-gel dp-gel-ai dp-gel-live' },
        h('div', { class: 'dp-liverow' }, h('span', { class: 'dp-dots', 'aria-hidden': 'true' }, h('i', {}), h('i', {}), h('i', {})), r.liveText),
        r.toggle, r.feed));
    r.svc = h('div', { class: 'dp-slot' });
    r.live.lastChild.appendChild(r.svc);
    r.end = h('div', { class: 'dp-slot' });
    r.rate = h('div', { class: 'dp-rate dp-hide' });
    r.note = h('div', { class: 'dp-turnnote dp-hide' });
    r.el = h('div', { class: 'dp-turn', 'data-task': id, onclick: (e) => turnClick(e, id) }, r.me, r.say, r.plan, r.ask, r.live, r.end, r.rate, r.note);
    return r;
  }
  function updateTurn(r, s) {
    if (r.greet) return updateGreet(r, s);
    const ch = st.chat, id = s.id, t = chatTask(s, ch.full.get(id)), x = exchangeOf(t, nowS()), on = st.sel === id, who = pname();
    r.el.className = 'dp-turn ' + stateClass(t.state) + (on ? ' on' : '');
    const meSig = x.me.text + '\n' + x.me.meta;
    if (r.meSig !== meSig) { r.meSig = meSig; r.meText.textContent = x.me.text; r.meMeta.textContent = x.me.meta; }

    // What the persona said when it put an agent on the job: its own line, ahead of the plan.
    fill(r.say, JSON.stringify([x.say, x.avatar, who]), () => (x.say
      ? [aiRow(x.avatar, '', h('div', { class: 'dp-geltext', text: x.say })), h('div', { class: 'dp-linewho', text: who })] : []));

    fill(r.plan, JSON.stringify([x.plan, x.avatar]), () => (x.plan ? [aiRow(x.avatar, '', h('div', { class: 'dp-geltext', text: x.plan }))] : []));
    fill(r.ask, JSON.stringify(x.ask ? [approveSig(t), x.avatar] : 0), () => (x.ask ? [aiRow(x.avatar, 'dp-gel-ask', ...approvalBox(t))] : []));

    // One line that is rewritten as the status changes; the event feed opens under it on request.
    show(r.live, !!x.live);
    if (x.live) {
      const open = x.activity && ch.open.has(id);
      if (r.liveText.textContent !== x.live) r.liveText.textContent = x.live;
      if (r.avState !== x.avatar) { r.avState = x.avatar; r.liveAv.replaceChildren(avatarNode(x.avatar)); }
      show(r.toggle, x.activity); show(r.feed, open);
      r.live.classList.toggle('dp-wide', open);
      r.toggle.textContent = open ? 'Hide activity' : 'Show activity';
      r.toggle.setAttribute('aria-expanded', String(open));
      if (open) feedInto(r.feed, r, t);
      const sv = x.service && x.service.can_restart ? x.service : null;
      fill(r.svc, JSON.stringify([sv ? sv.key : '', st.svcBusy || '']), () => (sv ? [h('div', { class: 'dp-btnrow' }, serviceButton(sv))] : []));
    }

    const e = x.end;
    const okBy = e && x.admin && t.grant ? 'Approved ' + grantText(t.grant) + '.' : '';
    fill(r.end, JSON.stringify(e ? [e, x.avatar, ch.wide.has(id), st.actId === id ? [st.act, st.actErr] : !!st.act, x.room ? roomSig(t) : 0, okBy, x.service ? x.service.key : '', st.svcBusy || ''] : 0), () => {
      if (!e) return [];
      const wide = ch.wide.has(id), folded = clip(e.text, RESULT_CHARS, RESULT_LINES), kids = [];
      if (e.note) kids.push(h('div', { class: 'dp-endnote', text: e.note }));
      if (e.error) kids.push(h('div', { class: 'dp-enderr', text: e.error }));
      const unfold = () => { if (wide) ch.wide.delete(id); else ch.wide.add(id); ch.stick = false; ch.top = st.el.talk.scrollTop; renderChat(); };
      if (e.spoken) {
        // The report as the persona says it; what the agent wrote opens under it.
        kids.push(h('div', { class: 'dp-geltext', text: e.spoken }));
        if (e.text) {
          const what = x.admin ? 'what the command printed' : 'the written report';
          kids.push(h('button', { type: 'button', class: 'small', 'aria-expanded': String(wide), text: (wide ? 'Hide ' : 'Show ') + what, onclick: unfold }));
          if (wide) kids.push(h('div', { class: 'dp-geltext dp-report' + (x.admin ? ' el-out' : ''), text: e.text }));
        }
      } else {
        if (e.text) kids.push(h('div', { class: 'dp-geltext' + (x.admin ? ' el-out' : ''), text: wide ? e.text : folded.text }));
        if (folded.cut) kids.push(h('button', { type: 'button', class: 'small', 'aria-expanded': String(wide), text: wide ? 'Show less' : 'Show all of it', onclick: unfold }));
      }
      if (okBy) kids.push(h('div', { class: 'dp-turnmeta', text: okBy }));
      if (e.facts) kids.push(h('div', { class: 'dp-turnmeta', text: e.facts }));
      if (x.room) { const room = roomNodes(t); if (room.length) kids.push(h('div', { class: 'dp-turnroom' }, ...room)); }
      if (e.rerun) {
        kids.push(h('div', { class: 'dp-btnrow' }, x.service && x.service.can_restart ? serviceButton(x.service) : null, h('button', { type: 'button', disabled: !!st.act,
          // the scope picker belongs to the selected task's panel, so it applies only to that task
          text: st.act === 'rerun' && st.actId === id ? (x.admin ? 'Asking…' : 'Starting…') : x.admin ? 'Ask again' : 'Run again', onclick: () => rerun(t, x.admin ? '' : st.sel === id ? st.rerunScope : '') })));
        const err = errBox(t);
        if (err) kids.push(err);
      }
      return [aiRow(x.avatar, 'dp-gel-' + e.tone, ...kids)];
    });

    // Under the persona's own answer: its name, the face it made, and the rating. The rating a line already has comes from
    // the lines the PC keeps, so it is still there after a reload.
    const own = !!(e && e.persona), line = own ? lineFor(e.chat, id) : null;
    show(r.rate, own);
    if (own) paintRate(r.rate, e.chat || (line ? line.id : ''), [who, x.mood || (line && line.mood) || ''].filter(Boolean).join(' · '));

    const bad = ch.full.has(id) ? null : ch.err.get(id);
    r.note.textContent = bad ? 'Could not load the details of this task: ' + bad.text : '';
    show(r.note, !!bad);
  }
  async function startNewSession() {
    const ch = st.chat;
    let since = Date.now() / 1000;
    try {
      const r = await CBM.api('/api/dispatch/new_session', {});
      if (r && r.since) since = r.since;
    } catch (e) {
      try { takePersona(await CBM.api('/api/persona/thread', {})); } catch (e2) { /* persona may be off */ }
    }
    ch.sessionSince = since;
    try { if (W.localStorage) W.localStorage.setItem('dp_session_since', String(since)); } catch (e) { /* private mode */ }
    ch.sessionMode = 'current';
    ch.focusTask = '';
    ch.stick = true;
    renderChat();
    if (st.cel && st.cel.text) st.cel.text.focus();
    CBM.toast('New session started — conversation context reset so projects do not mix.');
  }
  async function deleteChat(id, ev) {
    if (ev) ev.stopPropagation();
    try {
      await CBM.api('/api/dispatch/delete', { id });
      const ch = st.chat;
      ch.known = ch.known.filter((t) => t.id !== id);
      ch.shown = ch.shown.filter((t) => t.id !== id);
      ch.full.delete(id); ch.created.delete(id); ch.err.delete(id);
      st.extras = (st.extras || []).filter((t) => t.id !== id);
      if (CBM.S.ws && CBM.S.ws.dispatch && Array.isArray(CBM.S.ws.dispatch.tasks)) {
        CBM.S.ws.dispatch.tasks = CBM.S.ws.dispatch.tasks.filter((t) => t.id !== id);
      }
      if (ch.focusTask === id) { ch.focusTask = ''; ch.sessionMode = 'current'; }
      if (st.selected === id) { st.selected = ''; st.detail = null; }
      renderChat(); renderList(); renderDetail();
      CBM.toast('Chat deleted');
    } catch (e) { CBM.toast(e.message || 'Could not delete chat'); }
  }
  function renderChatSessions(allShown) {
    const box = st.el && st.el.sessList, ch = st.chat;
    if (!box) return;
    const srvSince = Number((CBM.S.ws && CBM.S.ws.dispatch && CBM.S.ws.dispatch.session_since) || 0);
    if (srvSince > ch.sessionSince) {
      ch.sessionSince = srvSince;
      try { if (W.localStorage) W.localStorage.setItem('dp_session_since', String(srvSince)); } catch (e) { /* ignore */ }
    }
    if (st.el.sessCur) st.el.sessCur.classList.toggle('on', ch.sessionMode === 'current');
    if (st.el.sessAll) st.el.sessAll.classList.toggle('on', ch.sessionMode === 'all');
    if (st.el.sessToggle) st.el.sessToggle.textContent = `History (${allShown.length})`;
    if (st.el.sess) st.el.sess.classList.toggle('open', !!ch.sessOpen);
    const items = allShown.slice(0, 40);
    if (!items.length) {
      box.replaceChildren(h('div', { class: 'dp-sempty', text: 'No prior requests yet.' }));
      return;
    }
    box.replaceChildren(...items.map((t) => {
      const sel = ch.sessionMode === 'task' && ch.focusTask === t.id;
      const live = t.state === 'running' || t.state === 'planning' || t.state === 'queued';
      const dotCls = t.state === 'running' || t.state === 'planning' ? 'run'
        : t.state === 'needs_approval' ? 'warn' : t.state === 'failed' || t.state === 'denied' ? 'bad' : 'done';
      return h('div', { class: 'dp-srow' + (sel ? ' on' : '') },
        h('button', { type: 'button', class: 'dp-sitem',
          onclick: () => {
            ch.sessionMode = 'task'; ch.focusTask = t.id; ch.sessOpen = false; ch.stick = true;
            open(t.id); renderChat();
          } },
        h('span', { class: 'dp-sdot ' + dotCls, 'aria-hidden': 'true' }),
        h('span', { class: 'dp-sbody' },
          h('span', { class: 'dp-stitle', text: truncate(t.text || t.id, 54) }),
          h('span', { class: 'dp-smeta', text: [t.executor || 'local', CBM.ago(t.created || t.updated)].filter(Boolean).join(' · ') }))),
        !live ? h('button', { type: 'button', class: 'dp-sdel', title: 'Delete this chat', 'aria-label': 'Delete this chat',
          onclick: (ev) => deleteChat(t.id, ev) }, '×') : null);
    }));
  }
  function renderChat() {
    if (!st.root || st.view !== 'chat') return;
    const ch = st.chat, el = st.el, allShown = chatTasks();
    renderChatSessions(allShown);
    let shown = allShown;
    let lines = [...st.persona.lines.values()];
    if (ch.sessionMode === 'task' && ch.focusTask) {
      shown = allShown.filter((t) => t.id === ch.focusTask);
      lines = lines.filter((l) => l.task === ch.focusTask);
    } else if (ch.sessionMode === 'current' && ch.sessionSince > 0) {
      shown = allShown.filter((t) => (t.created || t.updated || 0) >= ch.sessionSince - 1);
      lines = lines.filter((l) => (l.at || 0) >= ch.sessionSince - 1);
    }
    let { info, bad } = serviceNote();
    const rows = chatRows(chatOrder(shown, (t) => t.created), lines, (t) => t.created);
    if (!info && !rows.length) {
      info = ch.sessionMode === 'current' && ch.sessionSince > 0
        ? 'New session ready. Type a message below, or pick any prior request from the sidebar.'
        : 'Nothing here yet. Type a message below, or tap the microphone and say it. '
          + (persona() ? `${pname()} answers, or picks who should do it and reports back here.` : 'The dispatcher picks who should do it and reports back here.');
    }
    el.talkNote.textContent = info;
    el.talkNote.className = (bad ? 'err' : 'dp-talknote') + (info ? '' : ' dp-hide');
    paintName();
    keyed(el.turns, ch.rows, rows, makeTurn, updateTurn);
    glob('update', shown.filter((t) => t.executor !== 'dispatcher')); // a direct reply sent no agent, so it gets no agent glob
    chatStick();
  }

  /* ---------------------------------------------------------------- conversation (Chat view): talk, hear the answer, talk again */
  const QUIET_NOTE = 'I stopped listening. Tap Talk to carry on.';
  const GREET_WAIT_MS = 6000; // an opening line that takes longer than this is not waited for
  const CONVO_CAPTION = { greeting: 'getting ready', starting: 'opening the microphone', listening: 'listening to you', transcribing: 'working out your words',
    thinking: 'thinking', speaking: 'speaking' };
  const CONVO_ENERGY = { greeting: 0.6, starting: 0.4, listening: 0.5, transcribing: 0.95, thinking: 0.95, speaking: 0.7 };
  // What the conversation is doing right now, as one word; 'off' when there is none.
  function convoView() {
    if (!convo.on) return 'off';
    if (convo.phase !== 'listening') return convo.phase;
    return convo.mic === 'starting' || convo.mic === 'transcribing' ? convo.mic : 'listening';
  }
  // The chat bar and the dispatcher glob both say plainly what is going on.
  function paintConvo() {
    const c = st.cel;
    if (!c.talkBtn) return;
    const can = talkCan(), view = convoView();
    c.bar.setAttribute('data-convo', view);
    c.talkLabel.textContent = convo.on ? 'End conversation' : 'Talk';
    c.talkBtn.classList.toggle('on', convo.on);
    c.talkBtn.setAttribute('aria-pressed', String(convo.on));
    c.talkBtn.title = convo.on ? 'Stop listening and speaking (Esc)'
      : can.listen ? `Talk with ${toWhom()}: it listens, answers aloud, then listens again` : can.why || 'Talking is not available here.';
    show(c.barge, view === 'speaking');
    c.convo.textContent = { greeting: 'One moment…', starting: 'Opening the microphone…', listening: convo.spoke ? 'Listening…' : 'Listening. Speak when you are ready.',
      transcribing: 'Working out what you said…', thinking: 'Thinking…', speaking: 'Speaking…' }[view] || '';
    const said = convo.heard && (view === 'thinking' || view === 'speaking') ? `You said: "${truncate(convo.heard, 140)}"` : '';
    c.convoNote.textContent = convo.on ? said : convo.note;
    c.convoNote.className = 'dp-convonote' + (!convo.on && convo.bad ? ' dp-bad' : '');
    // The glob says what the conversation is doing; while one of the persona's lines is spoken it shows the face that goes
    // with it instead. Outside a conversation it shows the face of a line that has just been shown or is being said.
    const base = { caption: CONVO_CAPTION[view], energy: CONVO_ENERGY[view] }, ch = st.chat;
    if (convo.on) {
      convo.look = view === 'speaking' && convo.mood ? moodLook(convo.mood, base, true, 0)
        : { caption: base.caption, energy: base.energy, level: view === 'listening' ? convo.level : 0, speaking: view === 'speaking' };
    } else convo.look = ch.mood ? moodLook(ch.mood, { caption: '', energy: 0.5 }, ch.moodTalking, 0) : null;
    if (convo.look && !convo.look.caption) convo.look = null; // a face the glob has no word for: it goes on showing the tasks
    glob('voice', convo.look);
    updateVoice();
  }
  function convoLevel(v) {
    convo.level = v;
    if (convo.look && convoView() === 'listening') convo.look.level = v; // the glob reads this object on every frame
    st.cel.mic.style.setProperty('--dp-level', v.toFixed(2));
  }
  function convoStart() {
    if (convo.on) return;
    const lib = talkLib(), can = talkCan();
    if (!lib || !can.listen) {
      convo.note = can.why || 'Talking is not available on this page. Typing still works.'; convo.bad = true;
      return paintConvo();
    }
    if (voice.phase !== 'idle') { // a single recording is open: the conversation takes over from it
      if (voice.engine === 'talk') lib.cancel(); else stopListening();
    }
    hushAll();
    convo.on = true; convo.note = ''; convo.bad = false; convo.heard = ''; convo.pending = []; convo.interrupt = false; convo.skip = false; convo.mood = '';
    voice.err = ''; voice.note = '';
    moodOn(''); // the conversation shows its own faces from here on
    convoOpen(++convo.token);
  }
  // The start of a conversation, and only the start: the persona may open with a line of its own. It is asked for one and
  // waited for a few seconds; a line that comes in time is shown and spoken before the listening begins. Cutting in and
  // listening again never come through here, so they are never greeted.
  async function convoOpen(token) {
    const live = () => convo.on && convo.token === token, p = persona();
    if (p && p.greet) {
      convo.phase = 'greeting'; paintConvo();
      const g = await within(CBM.api('/api/persona/greet', {}), GREET_WAIT_MS);
      if (!live()) return;
      const text = g && typeof g.text === 'string' ? g.text.trim() : '';
      if (text) {
        if (g.id) keepLine({ id: String(g.id), t: nowS(), kind: 'greet', task: null, user: null, reply: text, mood: g.mood || null, rating: null, better: null, lesson: null });
        st.chat.stick = true; renderChat();
        await convoSpeak(shortSpeech(text, 600), live, g.mood);
        if (!live()) return;
      }
    }
    convoLoop(token);
  }
  // note: a quiet line left in the chat bar; bad: show it as a problem.
  function convoEnd(note, bad) {
    if (!convo.on) return;
    convo.on = false; convo.token++; convo.phase = 'off'; convo.mic = ''; convo.spoke = false; convo.level = 0; convo.pending = []; convo.mood = '';
    convo.note = note || ''; convo.bad = !!bad;
    for (const [id, v] of convo.own) if (v === 'wait') convo.own.set(id, 'late'); // announce() says how those end, if replies are spoken aloud
    const lib = talkLib();
    if (lib) { try { lib.cancel(); lib.hush(); } catch (e) { console.error(e); } }
    if (st.cel.mic) st.cel.mic.style.removeProperty('--dp-level');
    paintConvo();
  }
  // Stop the speech and listen at once.
  function convoBarge() {
    if (!convo.on || convo.phase !== 'speaking') return;
    convo.skip = true; // whatever else was waiting to be said waits for the next break
    hushAll();         // the loop is waiting on this speech: it goes on to listening
  }
  // The microphone button during a conversation: cut in while it speaks, send now while it listens.
  function convoMic() {
    const lib = talkLib();
    if (convo.phase === 'speaking') convoBarge();
    else if (convo.phase === 'listening' && lib && convo.mic === 'listening') lib.stop();
  }
  // The dispatcher glob was tapped: start talking, or cut in while it speaks.
  function hubTap() {
    if (!convo.on) convoStart(); else convoBarge();
  }
  // The phone app's own microphone button. True tells the app the page dealt with it; on anything else the app opens
  // Android's own speech dialog, which is the right thing when this page cannot listen.
  function micButton() {
    if (convo.on) { if (convo.phase === 'speaking') convoBarge(); else convoEnd(''); return true; }
    if (!talkCan().listen) return false;
    if (chatShowing()) convoStart();
    else { st.wantTalk = true; CBM.setMode('dispatch'); } // open the chat first; render() starts the conversation
    return true;
  }
  let micHooked = false;
  function hookTalk() {
    const lib = talkLib();
    if (micHooked || !lib || typeof lib.on !== 'function') return;
    micHooked = true;
    lib.on('mic_button', micButton);
  }
  // Something to say that the loop did not ask for (a task from earlier finished, say). Speech and recording never
  // overlap: if nobody is speaking yet the listening is paused for it, otherwise it waits for the next break.
  // mood: the face that goes with the words, when they are the persona's own line.
  function convoSay(text, mood) {
    if (!text) return;
    convo.pending.push({ text, mood: mood || '' });
    const lib = talkLib(), s = lib && typeof lib.state === 'function' ? lib.state() : null;
    if (convo.phase === 'listening' && s && (s.phase === 'starting' || s.phase === 'listening') && !s.speech) { convo.interrupt = true; lib.cancel(); }
  }
  async function convoSpeak(text, live, mood) {
    if (!text || !live()) return;
    convo.mood = mood || ''; convo.phase = 'speaking'; paintConvo();
    await sayText(text);
    if (live()) convo.mood = '';
  }
  // Wait until a task stops being planned or run, for at most ms. Answers the task as it then stands. The persona saying
  // that an agent is being put on the job ends the wait too: the work will take a while, and that line is what to say now.
  async function settled(id, ms, live) {
    const until = Date.now() + ms;
    let t = null;
    while (live()) {
      try {
        t = await CBM.api('/api/dispatch/task?id=' + encodeURIComponent(id));
        chatKeep(t);
        if (st.sel === id && !(st.task && st.task.id === id && (st.task.updated || 0) > (t.updated || 0))) st.task = t;
        if (st.root.isConnected) { renderChat(); renderDetail(); }
        if (!GOING.includes(t.state) || t.say) return t;
      } catch (e) { /* asked again below */ }
      if (Date.now() >= until) break;
      await new Promise((done) => setTimeout(done, 500));
    }
    return t;
  }
  async function convoLoop(token) {
    const lib = talkLib(), live = () => convo.on && convo.token === token;
    while (live()) {
      if (convo.pending.length && !convo.skip) {
        const due = convo.pending.splice(0);
        await convoSpeak(due.map((d) => d.text).join(' '), live, due[due.length - 1].mood);
        if (!live()) return;
      }
      convo.skip = false; convo.interrupt = false; convo.level = 0; convo.mic = 'starting'; convo.spoke = false;
      convo.phase = 'listening'; paintConvo();
      let r = null, err = null;
      try {
        r = await lib.listen({ autoStop: true, silenceMs: 1300, maxS: 30,
          onState: (s) => { if (!live() || s === 'idle') return; if (s === 'speech') convo.spoke = true; else convo.mic = s; paintConvo(); },
          onLevel: (v) => { if (live()) convoLevel(v); } });
      } catch (e) { err = e || new Error('The microphone stopped.'); }
      if (!live()) return;
      st.cel.mic.style.removeProperty('--dp-level');
      if (err) {
        if (err.code === 'cancelled' && (convo.interrupt || convo.pending.length)) continue; // paused to say something
        if (err.code === 'cancelled' || err.code === 'no_speech') return convoEnd(QUIET_NOTE); // cancelled here: the app stopped by itself
        return convoEnd(err.message || 'The microphone stopped.', true);
      }
      const text = String(r.text || '').trim();
      if (!text) return convoEnd(QUIET_NOTE);
      convo.heard = text;
      if (isClosing(text, pname())) { // said to the page, not to the dispatcher: nothing is sent
        await convoSpeak(speechFor('goodbye'), live);
        if (live()) convoEnd('');
        return;
      }
      convo.phase = 'thinking'; paintConvo();
      let task = null;
      try { task = await CBM.api('/api/dispatch', dispatchBody(text, 'voice', r)); } catch (e) {
        if (live()) convoEnd('The dispatcher did not take that: ' + e.message, true);
        return;
      }
      convo.own.set(task.id, live() ? 'wait' : 'late');
      sent(task);
      if (!live()) return;
      const t = await settled(task.id, 8000, live);
      if (!live()) return; // convoEnd has marked the task 'late'
      const going = !t || GOING.includes(t.state);
      convo.own.set(task.id, going ? 'late' : t.state);
      // Still running: say so once and listen again; announce() speaks the outcome when it comes. What is said is the
      // persona's own acknowledgement when it gave one, "Working on it." when it did not: never both, now or later.
      // Approval is asked for aloud and given on the screen, never by voice.
      if (going) acked.add(task.id);
      await convoSpeak(going ? ackSpeech(t) : spokenFor(t), live, lineMood(t));
    }
  }

  /* ---------------------------------------------------------------- audit log */
  const taskSig =() => liveTasks().map((t) => `${t.id}:${t.state}:${t.updated}`).join('|');
  function auditUrl(task, after, limit) {
    return '/api/dispatch/audit?limit=' + limit + (task ? '&task=' + encodeURIComponent(task) : '') + (after != null ? '&after=' + after : '');
  }
  // mode: 'reset' (newest page), 'newer' (entries after the newest loaded), 'older' (the page before the oldest loaded)
  async function auditLoad(mode) {
    const a = st.audit, task = st.sel;
    if (a.task !== task || !a.loaded) mode = 'reset';
    if (mode !== 'reset' && a.busy) return;
    const token = ++a.token;
    if (mode === 'reset') { a.map = new Map(); a.open = new Set(); a.exhausted = false; a.capped = false; a.loaded = false; a.task = task; }
    a.busy = true; a.err = ''; a.seen = taskSig(); renderAudit();
    const take = (r) => {
      let added = 0;
      for (const e of (r && Array.isArray(r.entries) ? r.entries : []).map(auditEntry)) {
        if (e.seq == null) continue;
        if (!a.map.has(e.seq)) added++;
        a.map.set(e.seq, e);
      }
      if (r && r.head) a.head = r.head;
      return added;
    };
    const seqs = () => [...a.map.keys()];
    try {
      if (task) {
        // One task has few entries: ask for them all, or only those after the newest already shown.
        const after = mode === 'newer' && a.map.size ? Math.max(...seqs()) : null;
        const r = await CBM.api(auditUrl(task, after, AUDIT_TASK_LIMIT));
        if (token !== a.token) return;
        take(r);
        if (mode === 'reset') a.capped = Array.isArray(r.entries) && r.entries.length >= AUDIT_TASK_LIMIT;
      } else if (mode === 'older') {
        // The page just before the oldest entry shown. The last page starts at the beginning of the log;
        // "before" there is a hint for servers that answer after=0 with the newest entries instead.
        const lowest = Math.min(...seqs()), after = lowest - 1 - AUDIT_PAGE;
        const r = await CBM.api(after > 0 ? auditUrl('', after, AUDIT_PAGE) : auditUrl('', 0, Math.max(1, lowest - 1)) + '&before=' + lowest);
        if (token !== a.token) return;
        if (!take(r) || after <= 0) a.exhausted = true;
      } else {
        let after = mode === 'newer' && a.map.size ? Math.max(...seqs()) : null;
        if (after == null) {
          // Find the head first, then ask for the page that ends at it: the same page whichever way the server orders.
          const first = await CBM.api(auditUrl('', null, 1));
          if (token !== a.token) return;
          if (first && first.head) a.head = first.head;
          after =a.head && Number.isFinite(Number(a.head.seq)) ? Math.max(0, Number(a.head.seq) - AUDIT_PAGE) : 0;
        }
        for (let page = 0; page < 6; page++) {
          const r = await CBM.api(auditUrl('', after, AUDIT_PAGE));
          if (token !== a.token) return;
          const got = Array.isArray(r.entries) ? r.entries.length : 0;
          if (!take(r) || got < AUDIT_PAGE) break;
          after = Math.max(...seqs());
          if (a.head && after >= Number(a.head.seq)) break;
        }
      }
      a.loaded = true;
    } catch (e) { if (token === a.token) a.err = e.message; }
    if (token === a.token) { a.busy = false; renderAudit(); }
  }
  async function verifyLog() {
    const a = st.audit;
    if (a.verifying) return;
    a.verifying = true; a.verifyErr = ''; renderAudit();
    try {
      const r = await CBM.api('/api/dispatch/audit/verify');
      a.verify = { ok: !!r.ok, entries: r.entries, first_bad: r.first_bad, head: r.head == null ? '' : String(r.head), at: nowS() };
    } catch (e) { a.verifyErr = e.message; }
    a.verifying = false; renderAudit();
  }
  function auditRow(e) {
    const a = st.audit, more = h('div', { class: 'dp-aumore' });
    const head = h('button', { type: 'button', class: 'dp-auhead', 'aria-expanded': String(a.open.has(e.seq)) },
      h('span', { class: 'dp-autime mono', text: stamp(e.t) || '#' + e.seq }),
      h('span', { class: 'chip dp-autype', text: e.type || 'entry' }),
      h('span', { class: 'dp-auwho', text: [e.task, actorText(e.actor)].filter(Boolean).join(' · ') }),
      h('span', { class: 'dp-autext', text: auditText(e.data, 180) }));
    const row = h('div', { class: 'dp-au' }, head, more);
    const paint = () => {
      const open = a.open.has(e.seq);
      row.classList.toggle('dp-open', open);
      head.setAttribute('aria-expanded', String(open));
      if (!open || more.firstChild) return;
      const line = (k, v) => (v === '' || v == null ? null : [h('dt', { text: k }), h('dd', { text: String(v) })]);
      more.append(h('dl', { class: 'dp-kv' }, line('Entry', '#' + e.seq), line('Time', stamp(e.t)), line('Type', e.type), line('Actor', e.actor),
        ...dataLines(e.data).map(([k, v]) => line(k || 'data', v)), line('Hash', e.hash), line('Previous hash', e.prev)));
      if (e.task) more.append(h('button', { type: 'button', class: 'small', text: 'Open task ' + e.task, onclick: () => { st.wantDetail = true; go('tasks', e.task); } }));
    };
    head.addEventListener('click', () => { if (a.open.has(e.seq)) a.open.delete(e.seq); else a.open.add(e.seq); paint(); });
    paint();
    return row;
  }
  function renderAudit() {
    const el = st.el, a = st.audit;
    const all = [...a.map.values()].sort((x, y) => y.seq - x.seq);
    const types = [...new Set(all.map((e) => e.type).filter(Boolean))].sort();
    if (a.type && !types.includes(a.type)) types.push(a.type);
    const shown = a.type ? all.filter((e) => e.type === a.type) : all;
    // Do not rebuild the pickers under the user's finger just because the task list changed.
    if (!el.auditBar.contains(document.activeElement)) {
      const opts = tasksNow().map((t) => [t.id, truncate(t.text, 44)]);
      if (st.sel && !opts.some((o) => o[0] === st.sel)) opts.unshift([st.sel, '']);
      a.barTasks = JSON.stringify(opts);
    }
    fill(el.auditBar, JSON.stringify([a.barTasks, st.sel, a.type, types, a.busy, a.verifying]), () => [
      h('select', { 'aria-label': 'Show entries for', onchange: (e) => go('audit', e.target.value) },
        h('option', { value: '', selected: !st.sel, text: 'All tasks' }),
        ...JSON.parse(a.barTasks || '[]').map(([id, text]) => h('option', { value: id, selected: id === st.sel, text: text ? `${id}  ${text}` : id }))),
      h('select', { 'aria-label': 'Show entries of type', onchange: (e) => { a.type = e.target.value; renderAudit(); } },
        h('option', { value: '', selected: !a.type, text: 'All types' }), ...types.map((t) => h('option', { value: t, selected: t === a.type, text: t }))),
      h('button', { type: 'button', disabled: a.busy, text: a.busy ? 'Loading…' : 'Refresh', onclick: () => auditLoad(a.err ? 'reset' : 'newer') }),
      h('button', { type: 'button', class: 'primary', disabled: a.verifying, text: a.verifying ? 'Verifying…' : 'Verify integrity', onclick: verifyLog }),
    ]);

    const v = a.verify;
    fill(el.verify, JSON.stringify([v, a.verifyErr]), () => {
      const out = [];
      const hash = () => (v.head ? h('div', { class: 'dp-hash' }, h('span', { class: 'sub', text: 'Head hash' }), h('code', { class: 'dp-hashval', text: v.head }),
        h('button', { type: 'button', class: 'small', text: 'Copy', onclick: () => copyText(v.head, 'Head hash copied') })) : null);
      if (a.verifyErr) out.push(h('div', { class: 'err', role: 'alert', text: 'The check could not be run: ' + a.verifyErr }));
      else if (v && v.ok) {
        out.push(h('div', { class: 'dp-verify dp-ok' }, h('b', { text: 'The log is intact. ' }),
          `All ${CBM.num(v.entries)} entries check out (checked at ${clock(v.at)}).`, hash()));
      } else if (v) {
        out.push(h('div', { class: 'err', role: 'alert' }, h('b', { text: 'The log does not check out. ' }),
          (v.first_bad != null ? `The first entry that fails is #${v.first_bad}: it, or one before it, was altered or removed. ` : '')
          + `${CBM.num(v.entries)} entries were read (checked at ${clock(v.at)}).`, hash()));
      }
      out.push(h('p', { class: 'sub dp-proof', text: 'What the check proves: no entry was altered or removed since it was written. What it cannot prove: that the whole file was not replaced. For that, compare the head hash with a copy you keep somewhere else.' }));
      return out;
    });

    let info = '';
    if (a.err) info = 'Could not load the log: ' + a.err;
    else if (!a.loaded) info = 'Loading the log…';
    else if (!all.length) info = st.sel ? 'No log entries for this task.' : 'The log is empty.';
    else if (!shown.length) info = 'No loaded entries of that type.';
    else {
      info = `${CBM.num(shown.length)} entr${shown.length === 1 ? 'y' : 'ies'}, newest first`
        + (a.type || st.sel ? ' (filtered)' : '') + (a.head && a.head.seq != null ? ` · the log's newest entry is #${a.head.seq}` : '')
        + (a.capped ? ` · only ${AUDIT_TASK_LIMIT} entries are shown for this task` : '');
    }
    el.auditInfo.textContent = info;
    el.auditInfo.className = a.err ? 'err' : 'sub';

    fill(el.auditList, JSON.stringify([a.task, a.type, all.length, all.length ? all[0].seq : 0, all.length ? all[all.length - 1].seq : 0]), () => shown.map(auditRow));
    const lowest = all.length ? all[all.length - 1].seq : 0;
    fill(el.auditMore, JSON.stringify([!st.sel && a.loaded && lowest > 1, a.exhausted, a.busy]), () => {
      if (st.sel || !a.loaded || lowest <= 1) return [];
      if (a.exhausted) return [h('div', { class: 'sub', text: `No more entries could be loaded; the oldest one shown is #${lowest}.` })];
      return [h('button', { type: 'button', disabled: a.busy, text: a.busy ? 'Loading…' : 'Load older entries', onclick: () => auditLoad('older') })];
    });
  }

  /* ---------------------------------------------------------------- settings */
  async function loadModels(force) {
    if (st.modelsBusy || (!force && st.models && Date.now() - st.modelsAt < 60000)) return;
    st.modelsBusy = true; renderPickers();
    try { st.models = await CBM.api('/api/dispatch/models'); st.modelsErr = ''; st.modelsAt = Date.now(); } catch (e) { st.modelsErr = e.message; }
    st.modelsBusy = false; renderPickers();
  }
  async function loadServer() {
    if (st.serverBusy) return;
    st.serverBusy = true;
    try { const r = await CBM.api('/api/dispatch/settings'); st.server = r && typeof r === 'object' ? r : {}; st.serverAt = Date.now(); } catch (e) { /* defaults apply; saving reports its own errors */ }
    st.serverBusy = false; renderPickers(); renderSettings(); renderNav();
  }
  async function saveServer(patch) {
    try { await CBM.api('/api/dispatch/settings', patch); await loadServer(); return true; } catch (e) {
      CBM.toast('Could not save the setting: ' + e.message);
      return false;
    }
  }
  async function loadRemote() {
    const r = st.remote;
    if (r.busy) return;
    r.busy = true; renderSettings();
    try { r.info = await CBM.api('/api/remote'); r.err = ''; } catch (e) { r.err = e.message; }
    r.busy = false; renderSettings();
  }
  async function pairPhone() {
    const r = st.remote;
    if (r.pairing) return;
    r.pairing = true; r.pairErr = ''; renderSettings();
    try {
      const res = await CBM.api('/api/remote/pair', { name: r.pairName.trim() });
      if (!res || !res.url) throw new Error('the server did not return a pairing link');
      r.paired = { name: (res.device && res.device.name) || r.pairName.trim() || 'phone', url: String(res.url) };
      r.pairName = '';
    } catch (e) { r.pairErr = e.message; }
    r.pairing = false; renderSettings(); loadRemote();
  }
  async function revoke(dev) {
    const r = st.remote;
    r.revoking = dev.id; renderSettings();
    try { await CBM.api('/api/remote/revoke', { id: dev.id }); CBM.toast(`${dev.name || 'The device'} can no longer connect`); } catch (e) {
      CBM.toast('Could not revoke the device: ' + e.message);
    }
    r.revoking = ''; r.confirm = '';
    await loadRemote();
  }
  function setSpeak(on) {
    prefs.speak = on; savePrefs(); renderSettings();
    if (!on && !convo.on) hushAll();
    if (!isRemote) saveServer({ speak: on });
  }

  /* ---- voice learning: the engines, what was learned, the recordings to check, the bundle for BMO */
  async function loadTalk(force) {
    const tk = st.talk;
    if (tk.busy || (!force && Date.now() - tk.at < 5000)) return;
    tk.busy = true; tk.at = Date.now();
    try { const r = await CBM.api('/api/talk/state'); tk.info = r && typeof r === 'object' ? r : null; tk.err = ''; } catch (e) { tk.err = e.message; }
    tk.busy = false; tk.at = Date.now();
    if (st.view === 'settings') renderSettings();
  }
  async function saveTalk(patch) {
    const tk = st.talk;
    if (isRemote || tk.saving) return;
    tk.saving = true; tk.saveErr = ''; renderSettings();
    try { const r = await CBM.api('/api/talk/settings', patch); if (r && typeof r === 'object') tk.info = r; tk.at = Date.now(); } catch (e) {
      tk.saveErr = e.message;
      if ('voice' in patch) tk.voiceWant = null;
    }
    tk.saving = false; renderSettings();
  }
  async function testVoice() {
    const tk = st.talk, lib = talkLib();
    if (tk.testing) return hushAll();
    hushAll();
    tk.testing = true; renderSettings();
    let r = null;
    try { r = lib ? await lib.speak('Hello. This is the voice you will hear when we talk.') : null; } catch (e) { r = null; }
    tk.testing = false; renderSettings();
    if (!r || (!r.ok && !r.hushed)) CBM.toast('The voice could not be played on this device.');
    else if (r.ok && r.how !== 'pc') CBM.toast("BMO's voice did not answer, so this device's own voice was used.");
  }
  async function loadClips(more) {
    const tk = st.talk;
    if (tk.listBusy) return;
    tk.listBusy = true; tk.listErr = ''; renderSettings();
    try {
      const last = more && tk.items.length ? tk.items[tk.items.length - 1].t : null;
      const r = await CBM.api('/api/talk/utterances?limit=30' + (last ? '&before=' + encodeURIComponent(last) : ''));
      const got = (r && Array.isArray(r.items) ? r.items : []).filter((u) => u && u.id);
      const have = new Set(more ? tk.items.map((u) => u.id) : []);
      tk.items = more ? tk.items.concat(got.filter((u) => !have.has(u.id))) : got;
      tk.more = !!(r && r.more); tk.listed = true;
    } catch (e) { tk.listErr = e.message; }
    tk.listBusy = false; renderSettings();
  }
  // "Correct as written" marks the words as checked; changed words are saved as the correction (which also checks them).
  async function saveClip(id) {
    const tk = st.talk, u = tk.items.find((x) => x.id === id);
    if (!u || tk.acting.has(id)) return;
    const words = tk.edits.has(id) ? tk.edits.get(id).replace(/\s+/g, ' ').trim() : String(u.text || '');
    if (!words) { tk.rowErr.set(id, 'The words cannot be empty. Delete the recording instead.'); return renderClips(); }
    const changed = words !== String(u.text || '');
    if (!changed && u.verified) { tk.edits.delete(id); return renderClips(); }
    tk.acting.set(id, 'save'); tk.rowErr.delete(id); renderClips();
    try {
      const got = await CBM.api('/api/talk/utterance', changed ? { id, text: words } : { id, verified: true });
      if (got && got.id === id) Object.assign(u, got);
      tk.edits.delete(id);
    } catch (e) { tk.rowErr.set(id, 'Could not save: ' + e.message); }
    tk.acting.delete(id); renderClips(); loadTalk(true);
  }
  // The first tap asks, the second (within a few seconds) deletes.
  async function deleteClip(id) {
    const tk = st.talk;
    if (tk.acting.has(id)) return;
    clearTimeout(tk.delTimer);
    if (tk.confirmDel !== id) {
      tk.confirmDel = id;
      tk.delTimer = setTimeout(() => { tk.confirmDel = ''; if (st.view === 'settings') renderClips(); }, 5000);
      return renderClips();
    }
    tk.confirmDel = '';
    if (tk.playing === id) stopClip();
    tk.acting.set(id, 'delete'); tk.rowErr.delete(id); renderClips();
    try {
      await CBM.api('/api/talk/utterance', { id, delete: true });
      tk.items = tk.items.filter((x) => x.id !== id); tk.edits.delete(id);
    } catch (e) { tk.rowErr.set(id, 'Could not delete: ' + e.message); }
    tk.acting.delete(id); renderClips(); loadTalk(true);
  }
  function stopClip() {
    const tk = st.talk;
    if (tk.audio) { const a = tk.audio; tk.audio = null; a.onended = a.onerror = null; try { a.pause(); } catch (e) { /* not playing */ } }
    if (tk.playing) { tk.playing = ''; if (st.view === 'settings') renderClips(); }
  }
  function playClip(id) {
    const tk = st.talk, same = tk.playing === id;
    stopClip();
    if (same || !W.Audio) return;
    hushAll();
    const a = new W.Audio('/api/talk/clip?id=' + encodeURIComponent(id));
    const over = (bad) => {
      if (tk.audio !== a) return;
      tk.audio = null; tk.playing = '';
      if (bad) tk.rowErr.set(id, 'The recording could not be played.');
      if (st.view === 'settings') renderClips();
    };
    a.onended = () => over(false); a.onerror = () => over(true);
    tk.audio = a; tk.playing = id; tk.rowErr.delete(id); renderClips();
    try { const pr = a.play(); if (pr && pr.catch) pr.catch(() => over(true)); } catch (e) { over(true); }
  }
  async function buildBundle() {
    const tk = st.talk;
    if (tk.building || isRemote) return;
    tk.building = true; tk.buildErr = ''; renderSettings();
    try { tk.built = await CBM.api('/api/talk/bundle', {}); } catch (e) { tk.buildErr = e.message; }
    tk.building = false; renderSettings(); loadTalk(true);
  }
  // Only reached from the second, explicit confirmation.
  async function eraseAll() {
    const tk = st.talk;
    if (tk.erasing || isRemote || !tk.erase) return;
    tk.erasing = true; tk.eraseErr = ''; renderSettings();
    try {
      await CBM.api('/api/talk/forget', { confirm: 'erase' });
      stopClip();
      tk.erase = false; tk.items = []; tk.more = false; tk.edits.clear(); tk.rowErr.clear(); tk.built = null;
      CBM.toast('Every recording was erased');
    } catch (e) { tk.eraseErr = e.message; }
    tk.erasing = false; renderSettings(); loadTalk(true); loadClips(false);
  }
  function makeClip(u) {
    const tk = st.talk, id = u.id, r = { id, sig: '' };
    r.play = h('button', { type: 'button', class: 'small dp-clipplay', onclick: () => playClip(id) });
    r.meta = h('div', { class: 'dp-clipmeta' });
    r.heard = h('div', { class: 'dp-clipheard' });
    r.input = h('input', { type: 'text', class: 'dp-input dp-clipwords', maxlength: '2000', autocomplete: 'off', spellcheck: 'true', enterkeyhint: 'done',
      'aria-label': 'The words that were said', title: 'Enter saves',
      oninput: () => { tk.edits.set(id, r.input.value); tk.rowErr.delete(id); renderClips(); },
      onkeydown: (e) => { if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); saveClip(id); } } });
    r.ok = h('button', { type: 'button', class: 'small', onclick: () => saveClip(id) });
    r.del = h('button', { type: 'button', class: 'small', onclick: () => deleteClip(id) });
    r.err = h('div', { class: 'err dp-hide', role: 'alert' });
    r.el = h('div', { class: 'dp-clip' }, h('div', { class: 'dp-cliptop' }, r.play, r.meta), r.heard,
      h('div', { class: 'dp-cliprow' }, r.input, r.ok, r.del), r.err);
    return r;
  }
  function updateClip(r, u) {
    const tk = st.talk, id = u.id, text = String(u.text || ''), typed = tk.edits.get(id);
    const changed = typed != null && typed.replace(/\s+/g, ' ').trim() !== text, doing = tk.acting.get(id) || '', bad = tk.rowErr.get(id) || '';
    if (typed == null && r.input.value !== text) r.input.value = text; // never written over while it is being edited
    const sig = JSON.stringify([u, changed, doing, bad, tk.playing === id, tk.confirmDel === id, when(u.t, nowS())]);
    if (r.sig === sig) return;
    r.sig = sig;
    const shaky = unsure(u), who = u.actor && u.actor !== 'local' ? actorText(u.actor) : '';
    r.el.className = 'dp-clip' + (shaky && !u.verified ? ' dp-shaky' : '') + (u.verified ? ' dp-checked' : '');
    r.play.textContent = tk.playing === id ? 'Stop' : 'Play';
    r.play.disabled = !u.has_clip;
    r.play.title = u.has_clip ? 'Play this recording' : 'The sound of this one was not kept';
    r.play.setAttribute('aria-label', (tk.playing === id ? 'Stop playing' : 'Play') + ' the recording: ' + truncate(text, 60));
    r.meta.replaceChildren(...[
      h('span', { class: 'sub', text: [when(u.t, nowS()), typeof u.seconds === 'number' ? u.seconds.toFixed(1) + ' s' : '', who].filter(Boolean).join(' · ') }),
      u.verified ? h('span', { class: 'dp-pill dp-s-done', text: u.corrected ? 'Checked and corrected' : 'Checked' }) : null,
      shaky ? h('span', { class: 'dp-pill dp-s-needs_approval', title: 'The recogniser was not confident about these words', text: 'Recogniser unsure' }) : null,
    ].filter(Boolean));
    const heard = String(u.heard || '');
    r.heard.textContent = heard && heard !== text ? 'Heard as: ' + heard : '';
    r.ok.textContent = doing === 'save' ? 'Saving…' : changed ? 'Save correction' : u.verified ? 'Checked' : 'Correct as written';
    r.ok.className = 'small' + (changed || !u.verified ? ' primary' : '');
    r.ok.disabled = !!doing || (!changed && !!u.verified);
    r.ok.title = changed ? 'Save these words as what was really said' : 'The words are right as they stand';
    r.del.textContent = doing === 'delete' ? 'Deleting…' : tk.confirmDel === id ? 'Yes, delete it' : 'Delete';
    r.del.className = 'small' + (tk.confirmDel === id ? ' dp-danger' : '');
    r.del.disabled = !!doing;
    r.del.setAttribute('aria-label', (tk.confirmDel === id ? 'Yes, delete' : 'Delete') + ' the recording: ' + truncate(text, 60));
    r.input.disabled = doing === 'delete';
    r.err.textContent = bad; show(r.err, bad);
  }
  function renderClips() {
    const el = st.el, tk = st.talk;
    if (!el.clipList) return;
    const todo = tk.items.filter((u) => !u.verified).length;
    fill(el.clipHead, JSON.stringify([tk.items.length, todo, tk.listBusy, tk.listErr, tk.listed, tk.more]), () => [
      h('div', { class: 'dp-sethead' }, h('h3', { text: 'Check what was heard' }), h('span', { class: 'spacer' }),
        h('button', { type: 'button', class: 'small', disabled: tk.listBusy, text: tk.listBusy ? 'Loading…' : 'Refresh', onclick: () => loadClips(false) })),
      h('div', { class: 'sub', text: 'Play a recording and read the words. If they are right, press "Correct as written". If not, fix them and press Enter. Each one you check teaches the recogniser how you speak.' }),
      tk.listErr ? h('div', { class: 'err', role: 'alert', text: 'Could not load the recordings: ' + tk.listErr }) : null,
      !tk.listed && !tk.listErr ? h('div', { class: 'sub', text: 'Loading the recordings…' }) : null,
      tk.listed && !tk.items.length ? h('div', { class: 'sub dp-empty', text: 'No recordings yet. With "Learn from my voice" on, each thing you say into the microphone here is listed for checking.' }) : null,
      tk.items.length ? h('div', { class: 'sub', text: `${tk.items.length}${tk.more ? ' newest' : ''} recording${tk.items.length === 1 ? '' : 's'}, newest first. ${todo ? todo + ' still to check.' : 'All of them are checked.'}` }) : null,
    ]);
    keyed(el.clipList, tk.rows, tk.items, makeClip, updateClip);
    fill(el.clipMore, JSON.stringify([tk.more, tk.listBusy]), () => (tk.more
      ? [h('button', { type: 'button', disabled: tk.listBusy, text: tk.listBusy ? 'Loading…' : 'Show more', onclick: () => loadClips(true) })] : []));
  }
  function renderTalk(check) {
    const el = st.el, tk = st.talk, info = tk.info, live = CBM.S && CBM.S.ws && CBM.S.ws.talk;
    const tts = (info && info.tts) || {}, stt = (info && info.stt) || {}, counts = (info && info.counts) || {};
    const hears = live && typeof live.stt === 'boolean' ? live.stt : !!stt.ok, speaks = live && typeof live.tts === 'boolean' ? live.tts : !!tts.ok;
    const voices = Array.isArray(tts.voices) ? tts.voices : [], speed = typeof tts.speed === 'number' ? tts.speed : 1;
    const chosen = typeof tts.chosen === 'string' ? tts.chosen : tts.voice; // '' = BMO's own default voice
    const voiceNow = tk.voiceWant != null ? tk.voiceWant : voices.includes(chosen) ? chosen : '';
    const off = isRemote || tk.saving;
    const engine = (ok, name, detail, down) => h('div', { class: 'dp-engrow' },
      h('span', { class: 'dp-pill ' + (ok ? 'dp-s-done' : 'dp-s-failed'), text: ok ? 'Answering' : 'Not answering' }),
      h('span', {}, name, detail && ok ? h('span', { class: 'sub', text: ' ' + detail }) : null, ok ? null : h('span', { class: 'sub', text: ' ' + down })));

    fillKeep(el.setTalk, JSON.stringify([!!info, info && [info.learn, info.quick, tts, stt, counts], hears, speaks, tk.err, tk.busy && !info, tk.saving, tk.saveErr,
      voiceNow, tk.testing, isRemote, canSpeak()]), () => {
      const out = [h('div', { class: 'dp-sethead' }, h('h3', { text: 'Voice learning' }), h('span', { class: 'spacer' }),
        h('button', { type: 'button', class: 'small', 'data-k': 'refresh', disabled: tk.busy, text: 'Refresh', onclick: () => { loadTalk(true); loadClips(false); } }))];
      if (tk.err) out.push(h('div', { class: 'err', text: 'Could not read the voice settings: ' + tk.err }));
      if (!info) { if (!tk.err) out.push(h('div', { class: 'sub', text: 'Checking…' })); return out; }
      out.push(engine(hears, "BMO's hearing", stt.engine ? `(${stt.engine})` : '', 'The microphone here will not work until it is running again on the PC.'),
        engine(speaks, "BMO's voice", '', "Replies are spoken in this device's own voice until it is running again on the PC."));
      if (isRemote) out.push(h('div', { class: 'sub', text: 'These settings are shown as they are set on the PC. They can only be changed there.' }));
      out.push(
        check('Learn from my voice', !!info.learn, (on) => saveTalk({ learn: on }), off, 'keeps what you say into the microphone, with its words, on this PC', 'learn'),
        check('Quick answers from the local model', !!info.quick, (on) => saveTalk({ quick: on }), off,
          'a question that needs no agent is answered in a few seconds by the model on this PC', 'quick'),
        h('label', { class: 'dp-field' }, h('span', { text: 'Voice' }),
          h('select', { 'data-k': 'voice', disabled: off, onchange: (e) => { tk.voiceWant = e.target.value; saveTalk({ voice: e.target.value }); } },
            h('option', { value: '', selected: voiceNow === '', text: "BMO's own voice" }),
            ...voiceGroups(voices).map((g) => h('optgroup', { label: g.label },
              ...g.voices.map((v) => h('option', { value: v.id, selected: v.id === voiceNow, text: v.name })))))),
        h('label', { class: 'dp-field' }, h('span', { text: 'Speed' }),
          h('input', { type: 'range', class: 'dp-range', 'data-k': 'speed', min: '0.7', max: '1.4', step: '0.05', value: String(speed), disabled: off,
            'aria-label': 'How fast the voice speaks',
            oninput: (e) => { const lab = e.target.nextSibling; if (lab) lab.textContent = speedText(Number(e.target.value)); },
            onchange: (e) => saveTalk({ speed: Number(e.target.value) }) }),
          h('span', { class: 'sub dp-speed', text: speedText(speed) })),
        h('div', { class: 'dp-btnrow' },
          h('button', { type: 'button', 'data-k': 'test', disabled: !canSpeak(), text: tk.testing ? 'Stop' : 'Test voice', onclick: testVoice }),
          tk.saving ? h('span', { class: 'sub', text: 'Saving…' }) : null));
      if (tk.saveErr) out.push(h('div', { class: 'err', role: 'alert', text: 'Could not save the setting: ' + tk.saveErr }));
      return out;
    });

    const prof = info && info.profile && typeof info.profile === 'object' ? info.profile : null;
    fill(el.setLearned, JSON.stringify([!!info, prof, counts, info && info.learn, Math.floor(Date.now() / 60000)]), () => {
      if (!info) return [];
      const out = [h('h3', { text: 'What was learned about how you speak' })];
      const list = (v) => (Array.isArray(v) ? v.filter((x) => x != null && x !== '') : []);
      const chips = (title, items) => (items.length ? [h('h4', { text: title }), h('div', { class: 'dp-chips' }, ...items.map((text) => h('span', { class: 'chip', text })))] : []);
      const kept = counts.utterances || 0;
      if (!prof) {
        out.push(h('div', { class: 'sub', text: kept ? `Nothing learned yet. ${kept} recording${kept === 1 ? ' is' : 's are'} kept: check their words below and the picture builds up.`
          : info.learn ? 'Nothing learned yet. Use the microphone or Talk in the chat a few times, then come back here.'
            : 'Nothing learned yet, and learning is switched off, so nothing you say is being kept.' }));
        return out;
      }
      out.push(h('div', { class: 'sub', text: [`From ${prof.utterances != null ? prof.utterances : kept} recording${(prof.utterances != null ? prof.utterances : kept) === 1 ? '' : 's'}`
        + (typeof prof.speech_minutes === 'number' ? ` (${prof.speech_minutes} minute${prof.speech_minutes === 1 ? '' : 's'} of speech)` : ''),
        counts.verified != null ? `${counts.verified} checked` : '', counts.typed ? `${counts.typed} typed messages also count towards the wording` : '',
        prof.updated ? 'updated ' + CBM.ago(prof.updated) : ''].filter(Boolean).join(' · ') }));
      const rows = profileLines(prof);
      if (rows.length) out.push(h('dl', { class: 'dp-kv' }, ...rows.map(([k, v]) => [h('dt', { text: k }), h('dd', { text: v })])));
      const fixes = list(prof.corrections).filter((c) => c && c.heard && c.meant);
      out.push(...chips('Words it gets wrong (heard, then what you meant)', fixes.map((c) => `${c.heard} → ${c.meant}` + (c.count > 1 ? ` (${c.count} times)` : ''))),
        ...chips('Words and names you use', list(prof.terms).map(String)),
        ...chips('How you usually begin', list(prof.style && prof.style.openers).map(String)));
      const advice = list(prof.advice).map(String);
      if (advice.length) out.push(h('h4', { text: 'Advice for BMO' }), h('ul', { class: 'list dp-advice' }, ...advice.map((text) => h('li', { text }))));
      return out;
    });

    renderClips();

    const last = tk.built || (info && info.bundle) || null;
    fill(el.setBundle, JSON.stringify([!!info, last, tk.building, tk.buildErr, tk.erase, tk.erasing, tk.eraseErr, isRemote, counts.utterances, Math.floor(Date.now() / 60000)]), () => {
      if (!info) return [];
      const out = [h('h3', { text: 'Bundle for BMO' }),
        h('div', { class: 'sub', text: 'A folder on this PC with the recordings, their words, what was learned and a note on how to use them, ready to be given to BMO.' })];
      if (isRemote) out.push(h('div', { class: 'sub', text: 'The bundle is built, and recordings are erased, only at the PC.' }));
      else out.push(h('div', { class: 'dp-btnrow' }, h('button', { type: 'button', class: 'primary', disabled: tk.building, text: tk.building ? 'Building…' : 'Build the bundle for BMO', onclick: buildBundle })));
      if (tk.buildErr) out.push(h('div', { class: 'err', role: 'alert', text: 'The bundle could not be built: ' + tk.buildErr }));
      if (last && last.dir) {
        const notes = Array.isArray(last.notes) ? last.notes.filter(Boolean).map(String) : [];
        out.push(h('div', { class: 'dp-bundle' },
          h('div', {}, h('b', { text: tk.built ? 'The bundle is ready. ' : 'The last bundle' + (last.built ? ', built ' + CBM.ago(last.built) + '. ' : '. ') }),
            `${last.utterances} recording${last.utterances === 1 ? '' : 's'} (${last.verified} checked)` + (typeof last.minutes === 'number' ? `, ${last.minutes} minute${last.minutes === 1 ? '' : 's'} of speech.` : '.')),
          h('div', { class: 'dp-hash' }, h('span', { class: 'sub', text: 'Folder' }), h('code', { class: 'dp-hashval', text: last.dir }),
            h('button', { type: 'button', class: 'small', text: 'Copy', onclick: () => copyText(last.dir, 'Folder path copied') })),
          last.zip ? h('div', { class: 'dp-hash' }, h('span', { class: 'sub', text: 'Zip file' }), h('code', { class: 'dp-hashval', text: last.zip })) : null,
          last.persona && typeof last.persona === 'object'
            ? h('div', { text: `The persona pack is inside it, in the persona folder: ${personaCounts(last.persona)}.` }) : null,
          notes.length ? h('ul', { class: 'list dp-advice' }, ...notes.map((text) => h('li', { text }))) : null));
      } else if (!isRemote) out.push(h('div', { class: 'sub', text: 'No bundle has been built yet.' }));
      if (!isRemote) {
        out.push(h('h4', { text: 'Start again' }));
        if (!tk.erase) {
          out.push(h('div', { class: 'dp-btnrow' }, h('button', { type: 'button', disabled: !counts.utterances, text: 'Erase every recording', onclick: () => { tk.erase = true; tk.eraseErr = ''; renderSettings(); } }),
            counts.utterances ? null : h('span', { class: 'sub', text: 'There is nothing to erase.' })));
        } else {
          out.push(h('div', { class: 'dp-approve dp-confirm' },
            h('h4', { text: 'Erase every recording?' }),
            h('p', { text: `This removes all ${counts.utterances || 0} recordings of your voice from this PC, with their words and everything learned from them. It cannot be undone. Bundles already built are not touched.` }),
            h('div', { class: 'dp-btnrow' },
              h('button', { type: 'button', class: 'dp-danger', disabled: tk.erasing, text: tk.erasing ? 'Erasing…' : 'Yes, erase them all', onclick: eraseAll }),
              h('button', { type: 'button', disabled: tk.erasing, text: 'Keep them', onclick: () => { tk.erase = false; renderSettings(); } })),
            tk.eraseErr ? h('div', { class: 'err', role: 'alert', text: 'Nothing was erased: ' + tk.eraseErr }) : null));
        }
      }
      return out;
    });
  }
  /* ---- the persona (Settings): its character, what it knows about you, what it said, and the pack for BiMo */
  const READ_ONLY = 'These settings are shown as they are set on the PC. They can only be changed there.';
  function takePersona(r) {
    const p = st.persona;
    if (!r || typeof r !== 'object' || !r.card) return;
    p.info = r; p.err = ''; p.at = Date.now();
    // The name and the greeting are also in the shared poll, which is a few seconds behind: show the change at once.
    if (CBM.S && CBM.S.ws && CBM.S.ws.persona) { CBM.S.ws.persona.name = r.card.name; CBM.S.ws.persona.greet = !!r.card.greet; }
    paintName();
  }
  async function loadPersona(force) {
    const p = st.persona;
    if (p.busy || (!force && Date.now() - p.at < 5000)) return;
    p.busy = true; p.at = Date.now();
    try { takePersona(await CBM.api('/api/persona/state')); } catch (e) { p.err = e.message; }
    p.busy = false; p.at = Date.now();
    if (st.view === 'settings') renderSettings();
  }
  // What Save would send now. A rule still sitting in the "add a rule" box counts: it is not lost by pressing Save first.
  function personaPatch() {
    const p = st.persona, card = (p.info && p.info.card) || {}, d = Object.assign({}, p.draft);
    if (p.ruleText.trim()) d.rules = addRule(Array.isArray(d.rules) ? d.rules : card.rules, p.ruleText);
    return cardPatch(card, d, p.info && p.info.defaults);
  }
  // Typing changes no more than the Save button: the fields are never rebuilt under the keyboard.
  function paintPersonaSave() {
    const p = st.persona, el = st.el, dirty = Object.keys(personaPatch()).length > 0;
    if (el.personaSave) { el.personaSave.disabled = !dirty || p.saving || isRemote; el.personaSave.textContent = p.saving ? 'Saving…' : 'Save'; }
    if (el.personaDrop) el.personaDrop.disabled = !dirty || p.saving;
    if (el.personaDirty) el.personaDirty.textContent = dirty && !p.saving ? 'Not saved yet.' : '';
    const own = Object.keys(ownerPatch(p.info && p.info.owner, p.own)).length > 0;
    if (el.ownSave) { el.ownSave.disabled = !own || p.ownSaving || isRemote; el.ownSave.textContent = p.ownSaving ? 'Saving…' : 'Save'; }
    if (el.ownDirty) el.ownDirty.textContent = own && !p.ownSaving ? 'Not saved yet.' : '';
  }
  async function savePersona() {
    const p = st.persona, patch = personaPatch();
    if (isRemote || p.saving || !Object.keys(patch).length) return;
    const bad = cardProblem(patch);
    if (bad) { p.saveErr = bad; return renderSettings(); }
    p.saving = true; p.saveErr = ''; renderSettings();
    try {
      takePersona(await CBM.api('/api/persona/card', patch));
      p.draft = {}; p.ruleText = ''; p.gen++;
      CBM.toast('Saved');
    } catch (e) { p.saveErr = e.message; }
    p.saving = false; renderSettings();
  }
  function dropPersona() { const p = st.persona; p.draft = {}; p.ruleText = ''; p.saveErr = ''; p.gen++; renderSettings(); }
  // Only reached from the confirmation.
  async function resetPersona() {
    const p = st.persona;
    if (isRemote || p.saving || !p.reset) return;
    p.saving = true; p.saveErr = ''; renderSettings();
    try {
      takePersona(await CBM.api('/api/persona/card', { reset: true }));
      p.draft = {}; p.ruleText = ''; p.reset = false; p.gen++;
      CBM.toast('It is back to the default character');
    } catch (e) { p.saveErr = e.message; }
    p.saving = false; renderSettings();
  }
  // One change to what it knows about you: the four lines, a note added, or one thing removed.
  async function saveOwner(body, flag, after) {
    const p = st.persona;
    if (isRemote || p[flag]) return;
    p[flag] = flag === 'rmBusy' ? p.confirmRm : true; p.ownErr = ''; renderSettings();
    try { takePersona(await CBM.api('/api/persona/owner', body)); after(); } catch (e) { p.ownErr = e.message; }
    p[flag] = flag === 'rmBusy' ? '' : false; renderSettings();
  }
  const saveOwnLines = () => {
    const p = st.persona, patch = ownerPatch(p.info && p.info.owner, p.own);
    if (Object.keys(patch).length) saveOwner(patch, 'ownSaving', () => { p.own = {}; p.gen++; CBM.toast('Saved'); });
  };
  const addNote = () => {
    const p = st.persona, note = p.noteText.replace(/\s+/g, ' ').trim();
    if (note) saveOwner({ add_note: note }, 'noteBusy', () => { p.noteText = ''; p.gen++; });
  };
  // The first tap asks, the second (within a few seconds) removes.
  function removeKnown(list, text) {
    const p = st.persona, key = list + '\n' + text;
    if (p.rmBusy) return;
    clearTimeout(p.rmTimer);
    if (p.confirmRm !== key) {
      p.confirmRm = key;
      p.rmTimer = setTimeout(() => { p.confirmRm = ''; if (st.view === 'settings') renderSettings(); }, 5000);
      return renderSettings();
    }
    saveOwner({ remove: { list, text } }, 'rmBusy', () => { p.confirmRm = ''; });
  }
  async function freshThread() {
    const p = st.persona;
    if (p.threadBusy) return;
    p.threadBusy = true; p.ownErr = ''; renderSettings();
    try { takePersona(await CBM.api('/api/persona/thread', {})); CBM.toast('A fresh conversation has started. Nothing was erased.'); } catch (e) { p.ownErr = e.message; }
    p.threadBusy = false; renderSettings();
  }
  // Only reached from the confirmation that says what will be lost.
  async function forgetPersona() {
    const p = st.persona, what = p.forget;
    if (isRemote || p.forgetting || (what !== 'memory' && what !== 'chat')) return;
    p.forgetting = true; p.forgetErr = ''; renderSettings();
    try {
      takePersona(await CBM.api('/api/persona/forget', { confirm: 'erase', what }));
      p.forget = '';
      if (what === 'memory') { p.own = {}; p.noteText = ''; p.gen++; } else {
        p.lines.clear(); p.byTask = null; p.forms.clear(); p.linesAt = 0;
        Object.assign(p.said, { ids: [], total: 0, more: false, listed: false, err: '' });
        if (p.said.open) loadSaid(false);
      }
      CBM.toast(what === 'memory' ? 'It has forgotten what it knew about you' : 'The conversation log was erased');
    } catch (e) { p.forgetErr = e.message; }
    p.forgetting = false; renderSettings();
  }
  async function buildPack() {
    const p = st.persona;
    if (p.building || isRemote) return;
    p.building = true; p.buildErr = ''; renderSettings();
    try { p.built = await CBM.api('/api/persona/pack', {}); } catch (e) { p.buildErr = e.message; }
    p.building = false; renderSettings(); loadPersona(true);
  }
  // "What it said": the newest lines, then older ones a page at a time.
  async function loadSaid(more) {
    const p = st.persona, sd = p.said;
    if (sd.busy) return;
    sd.busy = true; sd.err = ''; renderSaid();
    try {
      const last = more && sd.ids.length ? p.lines.get(sd.ids[sd.ids.length - 1]) : null;
      const r = await CBM.api('/api/persona/lines?limit=40' + (last && last.t != null ? '&before=' + encodeURIComponent(last.t) : ''));
      const got = (r && Array.isArray(r.lines) ? r.lines : []).filter((l) => l && l.id);
      for (const line of got) keepLine(line);
      const have = new Set(last ? sd.ids : []);
      sd.ids = (last ? sd.ids : []).concat(got.map((l) => l.id).filter((id) => !have.has(id)));
      // total counts the lines up to the page asked for, so on the first page it is all of them
      const total = r && typeof r.total === 'number' ? r.total : got.length;
      if (!last) sd.total = total;
      sd.more = total > got.length; sd.listed = true;
    } catch (e) { sd.err = e.message; }
    sd.busy = false; renderSaid();
  }
  function toggleSaid() {
    const sd = st.persona.said;
    sd.open = !sd.open;
    if (sd.open) loadSaid(false);
    renderSaid();
  }
  function makeSaid(line) {
    const r = { id: line.id, sig: '' };
    r.body = h('div', { class: 'dp-saidbody' });
    r.rate = h('div', { class: 'dp-rate' });
    r.el = h('div', { class: 'dp-said' }, r.body, r.rate);
    return r;
  }
  function updateSaid(r, line) {
    const v = lineView(line, nowS()), who = pname();
    fill(r.body, JSON.stringify([v, who]), () => [
      h('div', { class: 'sub', text: v.meta }),
      v.you ? h('div', { class: 'dp-saidline' }, h('span', { class: 'dp-saidwho', text: 'You' }), h('span', { class: 'dp-saidtext', text: v.you })) : null,
      h('div', { class: 'dp-saidline' }, h('span', { class: 'dp-saidwho', title: who, text: who }),
        h('span', { class: 'dp-saidtext' }, v.text, v.corrected ? h('span', { class: 'dp-pill dp-s-needs_approval dp-saidpill', text: 'Corrected by you' }) : null)),
      v.original ? h('div', { class: 'dp-saidwas', text: 'What it said: ' + v.original }) : null,
      v.lesson ? h('div', { class: 'dp-saidwas', text: 'The rule you gave it: ' + v.lesson }) : null,
    ]);
    r.el.className = 'dp-said' + (line.rating === 'good' ? ' dp-checked' : line.rating === 'bad' ? ' dp-shaky' : '');
    paintRate(r.rate, line.id, '', true);
  }
  function renderSaid() {
    const el = st.el, p = st.persona, sd = p.said;
    if (!el.saidList) return;
    const items = sd.open ? sd.ids.map((id) => p.lines.get(id)).filter(Boolean) : [];
    fill(el.saidHead, JSON.stringify([sd.open, items.length, sd.total, sd.busy, sd.err, sd.listed]), () => {
      const out = [h('div', { class: 'dp-sethead' }, h('h3', { text: 'What it said' }), h('span', { class: 'spacer' }),
        sd.open ? h('button', { type: 'button', class: 'small', disabled: sd.busy, text: sd.busy ? 'Loading…' : 'Refresh', onclick: () => loadSaid(false) }) : null,
        h('button', { type: 'button', class: 'small', 'aria-expanded': String(sd.open), text: sd.open ? 'Hide' : 'Show', onclick: toggleSaid })),
      h('div', { class: 'sub', text: 'Every line it has said, newest first, with what you said before it. Rate them here as you would in the chat: what you mark as good, and what you correct, is what it learns from.' })];
      if (!sd.open) return out;
      if (sd.err) out.push(h('div', { class: 'err', role: 'alert', text: 'Could not load the lines: ' + sd.err }));
      if (!sd.listed && !sd.err) out.push(h('div', { class: 'sub', text: 'Loading…' }));
      if (sd.listed && !items.length) out.push(h('div', { class: 'sub dp-empty', text: 'It has not said anything yet.' }));
      if (items.length) out.push(h('div', { class: 'sub', text: items.length < sd.total ? `The newest ${items.length} of ${sd.total} lines.` : `${items.length} line${items.length === 1 ? '' : 's'}.` }));
      return out;
    });
    keyed(el.saidList, sd.rows, items, makeSaid, updateSaid);
    fill(el.saidMore, JSON.stringify([sd.open && sd.more, sd.busy]), () => (sd.open && sd.more
      ? [h('button', { type: 'button', disabled: sd.busy, text: sd.busy ? 'Loading…' : 'Load more', onclick: () => loadSaid(true) })] : []));
  }
  function renderPersona(check) {
    const el = st.el, p = st.persona, info = p.info;
    if (!el.personaBody) return;
    const has = !!(persona() || info); // a server without a persona shows none of this
    show(el.setPersona, has); show(el.setSaid, has);
    if (!has) return;
    const card = (info && info.card) || {}, defaults = (info && info.defaults) || {}, d = p.draft, off = isRemote || p.saving;
    const val = (k) => (k in d ? d[k] : card[k]);
    const rules = cleanRules(Array.isArray(d.rules) ? d.rules : card.rules);
    const lengths = info && Array.isArray(info.lengths) && info.lengths.length ? info.lengths : ['short', 'medium', 'long'];
    const set = (k, v) => { d[k] = v; p.saveErr = ''; paintPersonaSave(); };
    const slider = (k, label, max, hint) => {
      const v = typeof val(k) === 'number' ? val(k) : 0;
      return h('label', { class: 'dp-field' }, h('span', { class: 'dp-fieldname', text: label }),
        h('input', { type: 'range', class: 'dp-range', 'data-k': k, min: '0', max: String(max), step: '0.05', value: String(v), disabled: off, 'aria-label': `${label}: ${hint}`,
          oninput: (e) => { const n = Number(e.target.value), lab = e.target.nextSibling; if (lab) lab.textContent = levelText(n, max); set(k, n); } }),
        h('span', { class: 'sub dp-speed', text: levelText(v, max) }), h('span', { class: 'sub dp-fieldhint', text: hint }));
    };

    fillKeep(el.personaBody, JSON.stringify([!!info, card, defaults, lengths, p.err, p.busy && !info, p.saving, p.saveErr, p.gen, rules, p.reset, isRemote]), () => {
      const out = [h('div', { class: 'dp-sethead' }, h('h3', { text: 'Persona' }), h('span', { class: 'spacer' }),
        h('button', { type: 'button', class: 'small', 'data-k': 'refresh', disabled: p.busy, text: 'Refresh', onclick: () => loadPersona(true) }))];
      if (p.err) out.push(h('div', { class: 'err', text: 'Could not read the persona: ' + p.err }));
      if (!info) { if (!p.err) out.push(h('div', { class: 'sub', text: 'Checking…' })); return out; }
      out.push(h('div', { class: 'sub', text: 'The character that answers you in the chat and aloud. It is the one that speaks; the agents it sends do the work.' }));
      if (isRemote) out.push(h('div', { class: 'sub', text: READ_ONLY }));
      out.push(
        h('label', { class: 'dp-field' }, h('span', { class: 'dp-fieldname', text: 'Name' }),
          h('input', { type: 'text', class: 'dp-input dp-short', 'data-k': 'name', maxlength: '24', autocomplete: 'off', disabled: off, value: String(val('name') || ''),
            oninput: (e) => set('name', e.target.value) })),
        h('label', { class: 'dp-field dp-stack' }, h('span', { class: 'dp-fieldname', text: 'Character' }),
          h('textarea', { class: 'dp-input dp-area', 'data-k': 'character', rows: '5', maxlength: '2500', disabled: off, text: String(val('character') || ''),
            placeholder: defaults.character ? 'Left empty, it goes back to the default character.' : null, oninput: (e) => set('character', e.target.value) }),
          h('span', { class: 'sub', text: 'Describe the personality only. What it is, a dispatcher here or a robot for BiMo, is added separately, so this text goes to BiMo unchanged.' })),
        h('label', { class: 'dp-field dp-stack' }, h('span', { class: 'dp-fieldname', text: 'How it talks' }),
          h('textarea', { class: 'dp-input dp-area', 'data-k': 'style', rows: '4', maxlength: '1500', disabled: off, text: String(val('style') || ''),
            placeholder: defaults.style ? 'Left empty, it goes back to the default way of talking.' : null, oninput: (e) => set('style', e.target.value) })),
        h('label', { class: 'dp-field' }, h('span', { class: 'dp-fieldname', text: 'What it calls you' }),
          h('input', { type: 'text', class: 'dp-input dp-short', 'data-k': 'owner_name', maxlength: '24', autocomplete: 'off', disabled: off, placeholder: 'Optional',
            value: String(val('owner_name') || ''), oninput: (e) => set('owner_name', e.target.value) })),
        slider('wit', 'Wit', 1, 'how much it jokes'),
        slider('initiative', 'Initiative', 1, 'how often it asks you something back'),
        slider('temperature', 'Variety', 1.5, 'how much its wording changes from one answer to the next'),
        h('label', { class: 'dp-field' }, h('span', { class: 'dp-fieldname', text: 'Reply length' }),
          h('select', { 'data-k': 'length', disabled: off, onchange: (e) => set('length', e.target.value) },
            ...lengths.map((l) => h('option', { value: l, selected: l === val('length'), text: l.charAt(0).toUpperCase() + l.slice(1) })))),
        check('Learn from conversations', !!val('learn'), (on) => set('learn', on), off, 'so that what you say to it can teach it, and it picks up things about you', 'learn'),
        check('Greet me when I start talking', !!val('greet'), (on) => set('greet', on), off, 'with a line of its own, when you tap Talk', 'greet'),
        check("Say agents' reports in its own words", !!val('report'), (on) => set('report', on), off, 'with the written report still there in the chat, under what it says', 'report'));

      out.push(h('h4', { text: `Rules it follows (${rules.length})` }));
      if (!rules.length) out.push(h('div', { class: 'sub', text: 'None yet. A rule is one sentence it follows every time, such as "Never read file paths aloud."' }));
      else {
        out.push(h('ul', { class: 'list dp-items' }, ...rules.map((rule, i) => h('li', { class: 'dp-item' }, h('span', { class: 'dp-itemtext', text: rule }),
          isRemote ? null : h('button', { type: 'button', class: 'small', 'data-k': 'rule-' + i, disabled: off, 'aria-label': 'Remove the rule: ' + truncate(rule, 60), text: 'Remove',
            onclick: () => { d.rules = rules.filter((x) => x !== rule); p.saveErr = ''; renderSettings(); } })))));
      }
      if (!isRemote) {
        const add = () => {
          const next = addRule(rules, p.ruleText);
          if (next.length === rules.length) { if (p.ruleText.trim()) p.saveErr = rules.length >= MAX_RULES ? `It can follow at most ${MAX_RULES} rules. Remove one first.` : 'It already follows that rule.'; }
          else { d.rules = next; p.saveErr = ''; }
          p.ruleText = ''; p.gen++; renderSettings();
        };
        out.push(h('div', { class: 'dp-pairform' },
          h('input', { type: 'text', class: 'dp-input', 'data-k': 'rule', maxlength: '240', autocomplete: 'off', disabled: off, placeholder: 'A new rule, in one sentence', 'aria-label': 'A new rule',
            value: p.ruleText, oninput: (e) => { p.ruleText = e.target.value; paintPersonaSave(); }, onkeydown: (e) => { if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); add(); } } }),
          h('button', { type: 'button', 'data-k': 'ruleadd', disabled: off, text: 'Add rule', onclick: add })));
        el.personaSave = h('button', { type: 'button', class: 'primary', 'data-k': 'save', text: 'Save', onclick: savePersona });
        el.personaDrop = h('button', { type: 'button', 'data-k': 'drop', text: 'Discard changes', onclick: dropPersona });
        el.personaDirty = h('span', { class: 'sub', 'aria-live': 'polite' });
        out.push(h('div', { class: 'dp-btnrow' }, el.personaSave, el.personaDrop, el.personaDirty));
        if (p.saveErr) out.push(h('div', { class: 'err', role: 'alert', text: 'Not saved: ' + p.saveErr }));
        if (!p.reset) {
          out.push(h('div', { class: 'dp-btnrow' }, h('button', { type: 'button', 'data-k': 'reset', disabled: off, text: 'Back to the default character',
            onclick: () => { p.reset = true; p.saveErr = ''; renderSettings(); } })));
        } else {
          out.push(h('div', { class: 'dp-approve dp-confirm' },
            h('h4', { text: 'Go back to the default character?' }),
            h('p', { text: `Its name, its character, how it talks, what it calls you, the three sliders, the reply length and the three switches all go back to how they started, and ${rules.length ? (rules.length === 1 ? 'the 1 rule' : `all ${rules.length} rules`) + ' it follows' : 'any rules it follows'} are removed. What it knows about you and what it said are kept.` }),
            h('div', { class: 'dp-btnrow' },
              h('button', { type: 'button', class: 'dp-danger', 'data-k': 'reset-yes', disabled: p.saving, text: p.saving ? 'Going back…' : 'Yes, go back to the default', onclick: resetPersona }),
              h('button', { type: 'button', 'data-k': 'reset-no', disabled: p.saving, text: 'Keep it as it is', onclick: () => { p.reset = false; renderSettings(); } }))));
        }
      } else el.personaSave = el.personaDrop = el.personaDirty = null;
      return out;
    });
    const brain = info && info.brain;
    fill(el.personaFoot, JSON.stringify([brain && brain.how]), () => (brain && brain.how ? [h('div', { class: 'sub', text: 'Answers come from: ' + brain.how }) ] : []));

    const owner = (info && info.owner) || {}, counts = (info && info.counts) || {}, thread = (info && info.thread) || {};
    const facts = itemsOf(owner.facts), notes = itemsOf(owner.notes), empty = ownerEmpty(owner), who = pname();
    fillKeep(el.setOwner, JSON.stringify([!!info, owner, thread.since, counts.lines, isRemote, p.ownSaving, p.noteBusy, p.ownErr, p.gen, p.confirmRm, p.rmBusy, p.threadBusy,
      p.forget, p.forgetting, p.forgetErr, who, Math.floor(Date.now() / 60000)]), () => {
      if (!info) return [];
      const out = [h('h3', { text: 'What it knows about you' }),
        h('div', { class: 'sub', text: `${who} builds this up from what you say to it while "Learn from conversations" is on, and uses it when it answers. It is kept on this PC.` })];
      if (empty) out.push(h('div', { class: 'sub dp-empty', text: 'Nothing yet. It fills in as you talk.' }));
      if (isRemote) {
        const rows = OWNER_LINES.filter(([k]) => String(owner[k] || '').trim());
        if (rows.length) out.push(h('dl', { class: 'dp-kv' }, ...rows.map(([k, label]) => [h('dt', { text: label }), h('dd', { text: String(owner[k]) })])));
      } else {
        const busy = p.ownSaving;
        out.push(...OWNER_LINES.map(([k, label]) => h('label', { class: 'dp-field' }, h('span', { class: 'dp-fieldname', text: label }),
          h('input', { type: 'text', class: 'dp-input', 'data-k': 'own-' + k, maxlength: '240', autocomplete: 'off', disabled: busy, value: String(k in p.own ? p.own[k] : owner[k] || ''),
            placeholder: 'Nothing yet', oninput: (e) => { p.own[k] = e.target.value; p.ownErr = ''; paintPersonaSave(); },
            onkeydown: (e) => { if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); saveOwnLines(); } } }))));
        el.ownSave = h('button', { type: 'button', class: 'primary', 'data-k': 'own-save', text: 'Save', onclick: saveOwnLines });
        el.ownDirty = h('span', { class: 'sub', 'aria-live': 'polite' });
        out.push(h('div', { class: 'dp-btnrow' }, el.ownSave, el.ownDirty));
      }
      const group = (title, list, items) => {
        if (!items.length) return;
        out.push(h('h4', { text: `${title} (${items.length})` }), h('ul', { class: 'list dp-items' }, ...items.map((text, i) => {
          const key = list + '\n' + text, asking = p.confirmRm === key, going = p.rmBusy === key;
          return h('li', { class: 'dp-item' }, h('span', { class: 'dp-itemtext', text }),
            isRemote ? null : h('button', { type: 'button', class: 'small' + (asking ? ' dp-danger' : ''), 'data-k': `${list}-${i}`, disabled: !!p.rmBusy,
              'aria-label': (asking ? 'Yes, remove: ' : 'Remove: ') + truncate(text, 60), text: going ? 'Removing…' : asking ? 'Yes, remove it' : 'Remove', onclick: () => removeKnown(list, text) }));
        })));
      };
      group('Things it remembers', 'facts', facts);
      group('Things you told it', 'notes', notes);
      if (!isRemote) {
        out.push(h('div', { class: 'dp-pairform' },
          h('input', { type: 'text', class: 'dp-input', 'data-k': 'note', maxlength: '200', autocomplete: 'off', disabled: p.noteBusy, placeholder: 'Tell it something, in a sentence',
            'aria-label': 'Tell it something', value: p.noteText, oninput: (e) => { p.noteText = e.target.value; },
            onkeydown: (e) => { if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); addNote(); } } }),
          h('button', { type: 'button', 'data-k': 'noteadd', disabled: p.noteBusy, text: p.noteBusy ? 'Telling it…' : 'Tell it', onclick: addNote })));
      } else out.push(h('div', { class: 'sub', text: 'This is shown as it is kept on the PC. It can only be changed there.' }));
      if (p.ownErr) out.push(h('div', { class: 'err', role: 'alert', text: 'That did not work: ' + p.ownErr }));

      out.push(h('h4', { text: 'The conversation' }),
        h('div', { class: 'sub', text: (thread.since ? `The conversation it is following started ${CBM.ago(thread.since)}. ` : '')
          + 'A fresh conversation makes it stop looking back at the earlier lines. Nothing is erased, and it keeps what it knows about you.' }));
      const ask = p.forget;
      if (!ask) {
        out.push(h('div', { class: 'dp-btnrow' },
          h('button', { type: 'button', 'data-k': 'thread', disabled: p.threadBusy, text: p.threadBusy ? 'Starting…' : 'Start a fresh conversation', onclick: freshThread }),
          isRemote ? null : h('button', { type: 'button', 'data-k': 'forget-memory', disabled: empty, title: empty ? 'There is nothing to forget.' : null, text: 'Forget what it knows about me',
            onclick: () => { p.forget = 'memory'; p.forgetErr = ''; renderSettings(); } }),
          isRemote ? null : h('button', { type: 'button', 'data-k': 'forget-chat', disabled: !counts.lines, title: counts.lines ? null : 'The log is empty.', text: 'Erase the conversation log',
            onclick: () => { p.forget = 'chat'; p.forgetErr = ''; renderSettings(); } })));
      } else if (!isRemote) {
        const known = facts.length + notes.length, n = counts.lines || 0;
        out.push(h('div', { class: 'dp-approve dp-confirm' },
          h('h4', { text: ask === 'memory' ? 'Forget what it knows about you?' : 'Erase the conversation log?' }),
          h('p', { text: ask === 'memory'
            ? `This erases the four lines about you and ${known === 1 ? 'the 1 thing' : `all ${known} things`} it remembers or was told. It cannot be undone. Its character, its rules and the conversation log are kept, and it starts learning about you again from the next thing you say.`
            : `This erases ${n === 1 ? 'the 1 line' : `all ${n} lines`} it has said, with what you said to it, every rating and every correction, so it has nothing left to learn from, and it starts a fresh conversation. It cannot be undone. Its character, its rules, what it knows about you and packs already built are kept. The tasks in the chat stay; only their ratings go.` }),
          h('div', { class: 'dp-btnrow' },
            h('button', { type: 'button', class: 'dp-danger', 'data-k': 'forget-yes', disabled: p.forgetting, text: p.forgetting ? 'Erasing…' : ask === 'memory' ? 'Yes, forget it' : 'Yes, erase the log', onclick: forgetPersona }),
            h('button', { type: 'button', 'data-k': 'forget-no', disabled: p.forgetting, text: 'Keep it', onclick: () => { p.forget = ''; renderSettings(); } })),
          p.forgetErr ? h('div', { class: 'err', role: 'alert', text: 'Nothing was erased: ' + p.forgetErr }) : null));
      }
      return out;
    });

    renderSaid();

    const last = p.built || (info && info.last_pack) || null;
    fill(el.setPack, JSON.stringify([!!info, counts, last, p.building, p.buildErr, isRemote, Math.floor(Date.now() / 60000)]), () => {
      if (!info) return [];
      const out = [h('h3', { text: 'Persona pack for BiMo' }),
        h('div', { class: 'sub', text: 'A folder on this PC with its character, what it knows about you, its rules and the conversations it can learn from, ready to be given to BiMo.' }),
        h('div', { text: `So far: ${personaCounts(counts)}.` })];
      if (isRemote) out.push(h('div', { class: 'sub', text: 'The pack is built only at the PC.' }));
      else out.push(h('div', { class: 'dp-btnrow' }, h('button', { type: 'button', class: 'primary', disabled: p.building, text: p.building ? 'Building…' : 'Build persona pack', onclick: buildPack })));
      if (p.buildErr) out.push(h('div', { class: 'err', role: 'alert', text: 'The pack could not be built: ' + p.buildErr }));
      if (last && last.dir) {
        const notes = Array.isArray(last.notes) ? last.notes.filter(Boolean).map(String) : [];
        out.push(h('div', { class: 'dp-bundle' },
          h('div', {}, h('b', { text: p.built ? 'The pack is ready. ' : 'The last pack' + (last.built ? ', built ' + CBM.ago(last.built) + '. ' : '. ') }), `It holds ${personaCounts(last)}.`),
          h('div', { class: 'dp-hash' }, h('span', { class: 'sub', text: 'Folder' }), h('code', { class: 'dp-hashval', text: last.dir }),
            h('button', { type: 'button', class: 'small', text: 'Copy', onclick: () => copyText(last.dir, 'Folder path copied') })),
          last.zip ? h('div', { class: 'dp-hash' }, h('span', { class: 'sub', text: 'Zip file' }), h('code', { class: 'dp-hashval', text: last.zip }),
            h('button', { type: 'button', class: 'small', text: 'Copy', onclick: () => copyText(last.zip, 'Zip file path copied') })) : null,
          notes.length ? h('ul', { class: 'list dp-advice' }, ...notes.map((text) => h('li', { text }))) : null));
      } else if (!isRemote) out.push(h('div', { class: 'sub', text: 'No pack has been built yet.' }));
      out.push(h('div', { class: 'sub', text: 'The voice bundle for BMO, further down this page, includes this same pack.' }));
      return out;
    });
    paintPersonaSave();
  }
  const speedText = (v) => (Math.abs(v - 1) < 0.01 ? 'normal' : v < 1 ? `slower (${v.toFixed(2)})` : `faster (${v.toFixed(2)})`);
  async function setMaxScope(value) {
    st.scopeWant = { v: value, until: Date.now() + 8000 }; st.scopeBusy = true; renderSettings();
    if (!await saveServer({ remote_max_scope: value })) st.scopeWant = null;
    st.scopeBusy = false; renderSettings();
  }

  /* ---- control level: one slider for the level and one for control of this PC. The level is changed at the PC,
     and in the phone app while it is connected over Tailscale (the PC says so: level_can_change). Control of
     this PC is changed at the PC only. */
  async function saveLevel(patch) {
    const L = st.level;
    if (L.busy) return;
    L.confirm = null; L.busy = true;
    if ('level' in patch) L.want = patch.level;
    if ('pc_control' in patch) L.pcWant = patch.pc_control;
    renderSettings();
    await saveServer(patch); // reads the settings back, which is what the sliders then show
    L.busy = false; L.want = null; L.pcWant = null;
    renderSettings(); renderNav(); consentTick();
  }
  // Level 3, and automatic control of the PC, are asked about once more before they are saved.
  function pickLevel(v) {
    const L = st.level, now = levelNow();
    if (L.busy || validLevel(v) == null || !levelEditable(isRemote, st.server)) return;
    if (v === now) L.confirm = null;
    else if (levelNeedsConfirm(now, v, isRemote)) L.confirm = { kind: 'level', v };
    else return saveLevel({ level: v });
    renderSettings();
  }
  function pickPc(v) {
    const L = st.level, now = pcNow();
    if (L.busy || !PC_LABEL[v] || isRemote) return;
    if (v === now) L.confirm = null;
    else if (pcNeedsConfirm(now, v)) L.confirm = { kind: 'pc', v };
    else return saveLevel({ pc_control: v });
    renderSettings();
  }
  function showLevel() {
    st.level.wantShow = true;
    if (st.view === 'settings') { st.level.wantShow = false; revealLevel(); } else go('settings', st.sel);
  }
  function revealLevel() {
    const box = st.el.setLevel, at = box.querySelector('[data-k="level"]');
    box.scrollIntoView({ block: 'start' });
    if (at && !at.disabled) { try { at.focus({ preventScroll: true }); } catch (e) { /* not focusable */ } }
  }
  function renderLevel() {
    const el = st.el, L = st.level, s = st.server, levels = levelsNow();
    const lv = L.want != null ? L.want : levelNow(), pc = L.pcWant || pcNow();
    const asked = L.confirm, shown = asked && asked.kind === 'level' ? asked.v : lv, pcShown = asked && asked.kind === 'pc' ? asked.v : pc;
    const choices = s && Array.isArray(s.pc_control_choices) ? s.pc_control_choices.filter((c) => PC_LABEL[c]) : [];
    const canLevel = levelEditable(isRemote, s), via = (s && s.route) || '';
    fillKeep(el.setLevel, JSON.stringify([isRemote, canLevel, via, lv, pc, asked, L.busy, s ? [s.levels, s.auto, choices, s.scopes] : 0]), () => {
      const out = [h('h3', { text: 'Control level' })];
      if (lv == null) { out.push(h('div', { class: 'sub', text: 'Checking…' })); return out; }
      const info = levelInfo(shown, levels), levelLine = (i) => `Level ${i.level} · ${i.name}`;
      const rows = autoLines(Object.assign({}, s, { pc_control: pc }));
      const autoBox = [h('h4', { text: 'What runs on its own now' }),
        h('ul', { class: 'dp-autolist' }, rows.map((r) => h('li', { class: r.off ? 'dp-auto-off' : r.auto ? 'dp-auto-on' : 'dp-auto-wait' },
          h('span', { class: 'dp-autodot', 'aria-hidden': 'true' }), h('b', { text: r.name }), h('span', { class: 'dp-autotext', text: r.text })))),
        h('div', { class: 'sub', text: 'A job sent from a paired phone never runs on its own above the highest scope a phone may approve.' })];
      if (!canLevel) { // a phone that is not on Tailscale: read-only
        const over = { lan: 'the home network', web: 'the website address' }[via];
        out.push(h('div', {}, h('b', { text: levelLine(info) })),
          info.text ? h('div', { text: info.text }) : null,
          h('div', { class: 'sub', 'data-k': 'lvl-why', text: `The level is changed at the PC, or in this app over Tailscale.${over ? ` This phone is connected over ${over}: turn Tailscale on and it can be changed here.` : ''}` }),
          h('div', {}, h('b', { text: 'Control of this PC: ' }), `${PC_LABEL[pc]}. ${PC_TEXT[pc]}`),
          ...autoBox);
        return out;
      }
      if (isRemote) out.push(h('div', { class: 'sub', 'data-k': 'lvl-why', text: 'This phone is connected over Tailscale, so the level can be changed here. Stepping up is asked about once more.' }));
      const name = h('b', { class: 'dp-lvlname', text: levelLine(info) }), text = h('div', { class: 'dp-lvltext', text: info.text });
      out.push(h('div', { class: 'dp-lvl' },
        h('input', { type: 'range', class: 'dp-range dp-lvlrange', min: '0', max: '3', step: '1', value: String(shown), 'data-k': 'level', disabled: L.busy,
          'aria-label': 'Control level', 'aria-valuetext': levelLine(info),
          // While the slider moves only the words follow it; the level is saved when it is let go.
          oninput: (e) => { const i = levelInfo(Number(e.target.value), levels); name.textContent = levelLine(i); text.textContent = i.text; e.target.setAttribute('aria-valuetext', levelLine(i)); },
          onchange: (e) => pickLevel(Number(e.target.value)) }),
        h('div', { class: 'dp-lvlticks' }, [0, 1, 2, 3].map((n) => { const i = levelInfo(n, levels); return h('button', { type: 'button', class: 'dp-lvltick' + (n === shown ? ' on' : ''),
          style: `--p:${n / 3}`, 'data-k': 'tick' + n, disabled: L.busy, 'aria-label': levelLine(i), 'aria-pressed': String(n === shown), title: i.text, onclick: () => pickLevel(n) },
        h('span', { class: 'dp-lvln', text: String(n) }), h('span', { class: 'dp-lvlt', text: i.name })); }))),
      h('div', { class: 'dp-lvlnow' }, name, L.busy && L.want != null ? h('span', { class: 'sub', text: ' · saving…' }) : null), text);
      if (asked && asked.kind === 'level') {
        const to = levelInfo(asked.v, levels);
        out.push(h('div', { class: 'dp-approve dp-confirm' },
          h('h4', { text: `Switch to level ${to.level}, ${to.name}?` }),
          h('p', { text: LEVEL_ASK[asked.v] || to.text }),
          asked.v === 3 ? h('p', { class: 'sub', text: isRemote ? 'Control of this PC keeps its own switch, which is changed at the PC only: it stays as it is.'
            : 'Control of this PC keeps its own switch. Set to automatic at this level, agents would act on the real PC without asking as well.' }) : null,
          h('div', { class: 'dp-btnrow' },
            h('button', { type: 'button', class: 'dp-danger', 'data-k': 'lvl-yes', disabled: L.busy, text: `Yes, switch to ${to.name}`, onclick: () => saveLevel({ level: asked.v }) }),
            h('button', { type: 'button', 'data-k': 'lvl-no', disabled: L.busy, text: `Stay at level ${lv}`, onclick: () => { L.confirm = null; renderSettings(); } }))));
      }
      out.push(...autoBox, h('h4', { text: 'Control of this PC' }));
      if (isRemote) {
        out.push(h('div', {}, h('b', { text: PC_LABEL[pc] + '. ' }), PC_TEXT[pc]), h('div', { class: 'sub', text: 'This one is changed at the PC only.' }));
      } else if (choices.length > 1) {
        const pcName = h('b', { class: 'dp-lvlname', text: PC_LABEL[pcShown] }), pcText = h('div', { class: 'dp-lvltext', text: PC_TEXT[pcShown] });
        out.push(h('div', { class: 'dp-lvl dp-lvl-pc' },
          h('input', { type: 'range', class: 'dp-range dp-lvlrange', min: '0', max: String(choices.length - 1), step: '1', value: String(Math.max(0, choices.indexOf(pcShown))), 'data-k': 'pc',
            disabled: L.busy, 'aria-label': 'Control of this PC', 'aria-valuetext': PC_LABEL[pcShown],
            oninput: (e) => { const c = choices[Number(e.target.value)]; pcName.textContent = PC_LABEL[c]; pcText.textContent = PC_TEXT[c]; e.target.setAttribute('aria-valuetext', PC_LABEL[c]); },
            onchange: (e) => pickPc(choices[Number(e.target.value)]) }),
          h('div', { class: 'dp-lvlticks' }, choices.map((c, i) => h('button', { type: 'button', class: 'dp-lvltick' + (c === pcShown ? ' on' : ''),
            style: `--p:${i / (choices.length - 1)}`, 'data-k': 'pc-' + c, disabled: L.busy,
            'aria-pressed': String(c === pcShown), title: PC_TEXT[c], onclick: () => pickPc(c) }, h('span', { class: 'dp-lvlt dp-lvlt-pc', text: PC_LABEL[c] }))))),
        h('div', { class: 'dp-lvlnow' }, pcName, L.busy && L.pcWant ? h('span', { class: 'sub', text: ' · saving…' }) : null), pcText);
        if (asked && asked.kind === 'pc') {
          out.push(h('div', { class: 'dp-approve dp-confirm' },
            h('h4', { text: 'Let agents control this PC without asking?' }),
            h('p', { text: 'A job that needs the real PC would then start at once: any command, any file, with nothing waiting for you and no copy in between.' }),
            h('div', { class: 'dp-btnrow' },
              h('button', { type: 'button', class: 'dp-danger', 'data-k': 'pc-yes', disabled: L.busy, text: 'Yes, make it automatic', onclick: () => saveLevel({ pc_control: 'auto' }) }),
              h('button', { type: 'button', 'data-k': 'pc-no', disabled: L.busy, text: pc === 'ask' ? 'Keep asking me' : 'Leave it off', onclick: () => { L.confirm = null; renderSettings(); } }))));
        }
      } else {
        out.push(h('div', {}, h('b', { text: PC_LABEL[pc] + '. ' }), PC_TEXT[pc]));
      }
      return out;
    });
  }
  function renderSettings() {
    const el = st.el, r = st.remote, d = dstate(), info = r.info;
    // off: true switches the box off; a sentence switches it off and is shown as the reason. key: finds the box again after a rebuild.
    const check = (label, on, set, off, note, key) => h('label', { class: 'dp-check' },
      h('input', { type: 'checkbox', checked: on, disabled: !!off, 'data-k': key || null, onchange: (e) => set(e.target.checked) }),
      h('span', {}, label, note ? h('span', { class: 'sub', text: ' ' + note }) : null, off && off !== true ? h('span', { class: 'sub', text: ' ' + off }) : null));

    fill(el.setRemote, JSON.stringify([info, r.err, r.busy && !info, r.confirm, r.revoking, Math.floor(Date.now() / 60000)]), () => {
      const out = [h('div', { class: 'dp-sethead' }, h('h3', { text: 'Remote access' }), h('span', { class: 'spacer' }),
        h('button', { type: 'button', class: 'small', disabled: r.busy, text: 'Refresh', onclick: loadRemote }))];
      if (r.err) out.push(h('div', { class: 'err', text: 'Could not read the remote access status: ' + r.err }));
      if (!info) { if (!r.err) out.push(h('div', { class: 'sub', text: 'Checking…' })); return out; }
      const addr = info.host && info.host !== 'tailscale' ? info.host : info.ip;
      if (!info.enabled) {
        out.push(h('div', { class: 'warn', text: 'Remote access is off, so phones cannot connect. It is switched on in the manager\'s config.json ("remote": {"enabled": true}) and takes effect when the manager is restarted.' }));
      } else if (!addr) {
        out.push(h('div', { class: 'warn', text: 'Remote access is on, but this PC has no Tailscale address right now. Check that Tailscale is running and connected.' }));
      } else {
        out.push(h('div', {}, h('span', { class: 'dp-pill dp-s-done', text: 'On' }), ' Paired phones reach this dashboard at ',
          h('code', { class: 'dp-hashval', text: `http://${addr}:${info.port}` }), ' over Tailscale.'));
      }
      // The same dashboard on the home network, encrypted with this PC's own certificate (the app insists on it).
      const lan = info.enabled && info.lan_info && info.lan_info.enabled ? info.lan_info : null;
      if (lan && lan.listening) {
        const at = Array.isArray(lan.addresses) && lan.addresses.length ? `https://${lan.addresses[0]}:${lan.port}` : `port ${lan.port}`;
        out.push(h('div', {}, h('span', { class: 'dp-pill dp-s-done', text: 'On' }), ' On your home network the Dispatch app reaches it at ',
          h('code', { class: 'dp-hashval', text: at }), ', encrypted. The app learns this address by itself while it is connected over Tailscale.'));
        if (!isRemote && lan.firewall) out.push(h('div', { class: 'sub', text: `Windows Firewall has to allow it once: run ${lan.firewall} at the PC. The rule opens it only on networks marked Private.` }));
      } else if (lan) {
        out.push(h('div', { class: 'warn', text: 'Home-network access is switched on but is not listening' + (lan.error ? ': ' + lan.error : '.') }));
      }
      // And from anywhere: Tailscale Funnel publishes it at a public https address, encrypted up to this PC.
      const web = info.enabled && info.web_info && info.web_info.enabled ? info.web_info : null;
      if (web && web.listening && web.url) {
        out.push(h('div', {}, h('span', { class: 'dp-pill dp-s-done', text: 'On' }), ' From anywhere on the internet at ',
          h('code', { class: 'dp-hashval', text: web.url }), ', through Tailscale Funnel. Only paired devices get an answer. Link to this address from your website.'));
      } else if (web && web.listening) {
        out.push(h('div', { class: 'warn', text: `Web access is ready on this PC, but Tailscale Funnel is not publishing it yet.${isRemote ? '' : ' Run ' + web.script + ' at the PC to switch it on.'}` }));
      } else if (web) {
        out.push(h('div', { class: 'warn', text: 'Web access is switched on but is not listening' + (web.error ? ': ' + web.error : '.') }));
      }
      if (isRemote) out.push(h('div', { class: 'sub', text: 'You are viewing this from a paired device. Devices are paired and revoked at the PC.' }));
      const devs = Array.isArray(info.devices) ? info.devices : [];
      out.push(h('h4', { text: `Paired devices (${devs.length})` }));
      if (!devs.length) out.push(h('div', { class: 'sub', text: 'No device is paired.' }));
      for (const dev of devs) {
        const asking = r.confirm === dev.id, going = r.revoking === dev.id;
        out.push(h('div', { class: 'dp-dev' },
          h('div', { class: 'dp-devname' }, h('b', { text: dev.name || dev.id }),
            h('div', { class: 'sub', text: `paired ${CBM.ago(dev.created)} · ${dev.last_seen ? 'last seen ' + CBM.ago(dev.last_seen) : 'never connected'}` })),
          isRemote ? null : asking
            ? h('div', { class: 'dp-btnrow' },
              h('button', { type: 'button', class: 'dp-danger', disabled: going, text: going ? 'Revoking…' : 'Yes, revoke', onclick: () => revoke(dev) }),
              h('button', { type: 'button', disabled: going, text: 'Keep', onclick: () => { r.confirm = ''; renderSettings(); } }))
            : h('button', { type: 'button', text: 'Revoke', onclick: () => { r.confirm = dev.id; renderSettings(); } })));
      }
      return out;
    });

    const ready = !!(info && info.enabled && ((info.host && info.host !== 'tailscale') || info.ip));
    fill(el.setPair, JSON.stringify([isRemote, !!info, ready, r.pairing, r.pairErr, r.paired]), () => {
      if (isRemote) return [];
      const out = [h('h3', { text: 'Pair a phone' })];
      if (r.paired) {
        out.push(h('div', { class: 'dp-paired' },
          h('div', {}, h('b', { text: `Pairing link for ${r.paired.name}. ` }), 'It is shown only this once.'),
          h('code', { class: 'dp-url', text: r.paired.url }),
          h('div', { class: 'dp-btnrow' }, h('button', { type: 'button', class: 'primary', text: 'Copy link', onclick: () => copyText(r.paired.url, 'Pairing link copied') }),
            h('button', { type: 'button', text: 'Done', onclick: () => { r.paired = null; renderSettings(); } })),
          h('div', { class: 'sub', text: 'Open it in the Android app or in the phone\'s browser. The phone must be signed in to the same Tailscale network. Treat the link like a password: whoever opens it becomes that device until you revoke it.' })));
        return out;
      }
      if (info && !ready) { out.push(h('div', { class: 'sub', text: 'A phone can be paired once remote access is on and this PC has a Tailscale address.' })); return out; }
      const submit = () => pairPhone();
      out.push(h('div', { class: 'dp-pairform' },
        h('input', { type: 'text', class: 'dp-input', maxlength: '40', placeholder: 'Name for the phone, e.g. Pixel', 'aria-label': 'Name for the phone', value: r.pairName,
          autocomplete: 'off', oninput: (e) => { r.pairName = e.target.value; }, onkeydown: (e) => { if (e.key === 'Enter') submit(); } }),
        h('button', { type: 'button', class: 'primary', disabled: r.pairing || !info, text: r.pairing ? 'Pairing…' : 'Pair a phone', onclick: submit })),
      h('div', { class: 'sub', text: 'Creates a one-time link that lets that phone open this dashboard.' }));
      if (r.pairErr) out.push(h('div', { class: 'err', role: 'alert', text: 'Pairing failed: ' + r.pairErr }));
      return out;
    });

    if (st.scopeWant && (Date.now() > st.scopeWant.until || (d && d.remote_max_scope === st.scopeWant.v))) st.scopeWant = null;
    const max = (st.scopeWant && st.scopeWant.v) || (d && d.remote_max_scope) || (st.server && st.server.remote_max_scope) || '';
    const phoneScopes = ['workroom', 'overwrite', 'machine'];
    fill(el.setScope, JSON.stringify([max, isRemote, st.scopeBusy]), () => [
      h('h3', { text: 'Highest scope a phone may approve' }),
      isRemote ? h('div', {}, h('b', { text: scopeName(max) || 'Not known' }), h('span', { class: 'sub', text: ' · this is changed at the PC' }))
        : h('select', { 'aria-label': 'Highest scope a phone may approve', disabled: st.scopeBusy, onchange: (e) => { if (e.target.value) setMaxScope(e.target.value); } },
          phoneScopes.includes(max) ? null : h('option', { value: '', selected: true, text: max ? scopeName(max) : 'Not known' }),
          ...phoneScopes.map((s) => h('option', { value: s, selected: s === max, text: SCOPE_NAME[s] }))),
      h('div', { class: 'sub', text: 'A task that needs more than this waits until it is allowed at the PC itself. From a phone it is always possible not to allow a task.'
        + (max === 'machine' ? ' Control of this PC can only be allowed while it is switched on, under Control level.' : '') }),
    ]);
    renderLevel();
    // Administrator commands: the section is drawn by web/elevate.js, which loads on its own.
    const alib = hookElevate();
    if (alib) {
      if (!st.admin.panel) st.admin.panel = alib.settings(el.setAdmin, { copy: copyText, review: openConsent, openTask: (id) => { st.wantDetail = true; go('tasks', id); } });
      st.admin.panel.poll();
    }

    const plan = chooseEngine();
    fillKeep(el.setVoice, JSON.stringify([speakOn(), prefs.autoSend, prefs.engine, canSpeak(), plan, voice.stt, learning(), toWhom()]), () => [
      h('h3', { text: 'Voice on this device' }),
      check('Speak replies aloud', speakOn() && canSpeak(), setSpeak, canSpeak() ? '' : 'This browser has no speech output.',
        `in BMO's voice: ${persona() ? pname() + "'s" : "the dispatcher's"} own answers, and when a task is taken on, needs approval, finishes or fails`, 'speak'),
      check('Send as soon as I stop speaking', !!prefs.autoSend, (on) => { prefs.autoSend = on; savePrefs(); updateCompose(); renderSettings(); }, '',
        'skips the review step', 'auto'),
      // CBM.talk hears through BMO's recogniser whenever it can; the choice below only matters when it cannot.
      plan.engine === 'talk' ? null : h('label', { class: 'dp-field' }, h('span', { text: 'Speech to text' }),
        h('select', { 'data-k': 'engine', onchange: (e) => { prefs.engine = e.target.value; voice.srFailed = false; savePrefs(); updateVoice(); renderSettings(); } },
          ...[['auto', 'Automatic'], ['browser', "This browser's recognition"], ['server', 'Record here, transcribe on the PC']]
            .map(([v, l]) => h('option', { value: v, selected: prefs.engine === v, text: l })))),
      h('div', { class: 'sub', text: 'In use now: ' + engineLine(plan.engine).replace(/^Voice: /, '') + (plan.why ? '. ' + plan.why : '') }),
      h('div', { class: 'sub', text: 'Talk, in the chat, holds a spoken conversation and always answers aloud. Nothing is ever allowed by voice: that is always a tap on the screen.' }),
    ]);
    renderPersona(check);
    renderTalk(check);
  }

  /* ---------------------------------------------------------------- dock (every mode) */
  // From any tab: open the task in the chat, at its exchange, with its full detail beside it.
  function openFromDock(id) { closePop(); st.wantDetail = true; st.chat.jump = id; go('chat', id); }
  function closePop() {
    if (st.pop) { st.pop.box.remove(); st.pop = null; }
  }
  function fillPop() {
    const p = st.pop;
    if (!p) return;
    const t = liveTasks().find((x) => x.id === p.id);
    if (!t || !p.anchor.isConnected) return closePop();
    const sv = t.service && t.service.can_restart ? t.service : null; // the service it waits for: restarted from here too
    fill(p.box, JSON.stringify([t.state, t.status, t.text, CBM.ago(t.updated), sv ? sv.key : '', st.svcBusy || '']), () => [
      h('div', { class: 'dp-poptop' }, h('span', { class: 'dp-pill ' + stateClass(t.state), text: stateInfo(t.state).label }), h('span', { class: 'sub', text: CBM.ago(t.updated) })),
      h('div', { class: 'dp-poptask', text: t.text || '' }),
      h('div', { class: 'dp-popstatus', text: t.status || '' }),
      h('div', { class: 'dp-btnrow' },
        t.state === 'needs_approval' ? h('button', { type: 'button', class: 'primary', text: 'Review and decide', onclick: () => { closePop(); openConsent(t.id); } }) : null,
        sv ? serviceButton(sv) : null,
        h('button', { type: 'button', class: t.state === 'needs_approval' || sv ? '' : 'primary', text: 'Open task', onclick: () => openFromDock(t.id) }),
        h('button', { type: 'button', text: 'Close', onclick: closePop })),
    ]);
    const dock = CBM.dock.getBoundingClientRect(), at = p.anchor.getBoundingClientRect();
    p.box.style.bottom = Math.max(8, W.innerHeight - dock.top + 8) + 'px';
    p.box.style.left = Math.max(8, Math.min(at.left, W.innerWidth - p.box.offsetWidth - 8)) + 'px';
  }
  function togglePop(id, anchor) {
    const same = st.pop && st.pop.id === id;
    closePop();
    if (same) return;
    const box = h('div', { class: 'dp-pop', role: 'dialog', 'aria-label': 'Task status' });
    document.body.append(box);
    st.pop = { id, box, anchor };
    fillPop();
  }
  function makeBubble(t) {
    const r = { orb: h('span', { class: 'dp-orb', 'aria-hidden': 'true' }), sig: '' };
    r.open = h('button', { type: 'button', class: 'dp-orbbtn', onclick: () => openFromDock(t.id) }, r.orb);
    r.text = h('button', { type: 'button', class: 'dp-bubtext', 'aria-haspopup': 'dialog', onclick: () => togglePop(t.id, r.el) });
    r.el = h('div', { class: 'dp-bub' }, r.open, r.text);
    return r;
  }
  function updateBubble(r, t) {
    const sig = `${t.state}|${t.status}|${t.text}`;
    if (r.sig === sig) return;
    r.sig = sig;
    const info = stateInfo(t.state);
    r.el.className = 'dp-bub ' + stateClass(t.state);
    r.orb.textContent = info.glyph;
    r.open.setAttribute('aria-label', `${info.label}: ${truncate(t.text, 80)}. Open this task.`);
    r.open.title = `${info.label}: ${truncate(t.text, 120)}`;
    r.text.textContent = t.status || info.label;
    r.text.setAttribute('aria-label', `${info.label}. ${truncate(t.status, 120)} Show the full status.`);
  }
  function renderDock(d) {
    const dock = CBM.dock;
    if (!dock || !dock.nodeType) return;
    if (!st.dockRow || st.dockRow.parentNode !== dock) {
      st.dockRow = st.dockRow || h('div', { class: 'dp-dockrow' });
      st.dockNote = st.dockNote || h('button', { type: 'button', class: 'dp-docknote', onclick: () => go('chat', '') });
      dock.classList.add('dp-dock');
      dock.hidden = false;
      dock.replaceChildren(st.dockNote, st.dockRow);
    }
    const items = d && Array.isArray(d.tasks) ? dockTasks(d.tasks, nowS()) : [];
    keyed(st.dockRow, st.dockItems, items, makeBubble, updateBubble);
    // a service that is down is said here on every tab; the line opens the page with its restart button
    if (!st.dockSvc) st.dockSvc = h('button', { type: 'button', class: 'dp-docknote dp-docksvc', onclick: () => CBM.setMode('crew', { view: 'services' }) });
    if (st.dockSvc.parentNode !== dock) dock.insertBefore(st.dockSvc, st.dockRow);
    const svcNote = downNote(d && d.services);
    if (st.dockSvc.textContent !== svcNote) st.dockSvc.textContent = svcNote;
    show(st.dockSvc, svcNote);
    let note = '';
    if (!d) note = 'Dispatcher: not running';
    else if (d.error) note = 'Dispatcher problem: ' + truncate(d.error, 90);
    else if (!items.length) note = 'Dispatcher: no active tasks';
    st.dockNote.textContent = note;
    show(st.dockNote, note);
    fillPop();
  }
  function announce(d) {
    if (!d || !Array.isArray(d.tasks)) return;
    const r = transitions(st.prev, d.tasks, (id) => mine.has(id));
    st.prev = r.next;
    for (const s of r.say) outcome(s.kind, s.task);
  }
  // Say what became of a task sent from this device. In a conversation the loop speaks for the task it is waiting on;
  // everything else is queued so that speech and recording never overlap.
  async function outcome(kind, s) {
    const own = convo.own.get(s.id);
    if (own === 'wait' || own === s.state || (own && kind === 'accepted')) return;
    if (!convo.on && !(speakOn() && canSpeak())) return;
    if (kind === 'accepted' && acked.has(s.id)) return; // the persona has already said, in its own words, that it is on it
    // The list holds no result, plan or line of the persona's: the words to say come from the full task.
    let t = s, full = null;
    try { full = await CBM.api('/api/dispatch/task?id=' + encodeURIComponent(s.id)); chatKeep(full); if (full.state === s.state) t = full; } catch (e) { t = s; }
    if (full && chatShowing()) renderChat(); // what is about to be said is on the screen as it is said
    const now = convo.own.get(s.id);
    if (now === 'wait' || now === s.state) return; // the conversation got to it first
    let text = speechFor(kind, t), mood = kind === 'finished' ? lineMood(t) : '';
    if (kind === 'accepted') {
      if (acked.has(s.id)) return; // said while the task was being fetched
      acked.add(s.id);
      text = ackSpeech(full, 'accepted'); mood = full && full.say ? String(full.mood || '') : '';
    }
    if (convo.on) convoSay(text, mood); else if (speakOn()) speakLine(text, mood);
  }

  /* ---------------------------------------------------------------- mode hooks */
  function ensureDom() {
    if (st.root) return;
    const el = st.el;
    const icon = (cls, ...kids) => sv('svg', { class: 'dp-ic ' + cls, viewBox: '0 0 24 24', 'aria-hidden': 'true' }, ...kids);
    el.nav = h('div', { class: 'seg dp-nav', role: 'tablist', 'aria-label': 'Dispatcher views' });
    const micButton = () => h('button', { type: 'button', class: 'dp-mic', onclick: toggleListening },
      icon('dp-ic-mic', sv('rect', { x: 9, y: 2.5, width: 6, height: 11.5, rx: 3 }), sv('path', { d: 'M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21M8.5 21h7' })),
      icon('dp-ic-stop', sv('rect', { x: 6.5, y: 6.5, width: 11, height: 11, rx: 2 })));
    el.mic = micButton();
    el.micLabel = h('div', { class: 'dp-miclabel' });
    el.engine = h('div', { class: 'sub dp-engine' });
    el.heard = h('div', { class: 'dp-heard', 'aria-live': 'polite' });
    el.voiceErr = h('div', { class: 'err dp-hide', role: 'alert' });
    el.text = h('textarea', { class: 'dp-text', rows: '3', placeholder: 'Tell the dispatcher what to do', 'aria-label': 'Tell the dispatcher what to do',
      title: 'Ctrl+Enter sends',
      oninput: () => { if (!el.text.value.trim()) dropVoice(el); st.sendErr = ''; updateCompose(); },
      onkeydown: (e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); send(); } } });
    el.pickers = h('div', { class: 'dp-pickers' });
    el.send = h('button', { type: 'button', class: 'primary dp-send', text: 'Send', onclick: () => send() });
    el.clear = h('button', { type: 'button', text: 'Clear', onclick: clearText });
    el.auto = h('input', { type: 'checkbox', onchange: (e) => { prefs.autoSend = e.target.checked; savePrefs(); renderSettings(); } });
    el.review = h('div', { class: 'sub dp-review', 'aria-live': 'polite' });
    el.sendErr = h('div', { class: 'err dp-hide', role: 'alert' });
    el.listInfo = h('div', { class: 'sub dp-empty' });
    el.list = h('div', { class: 'dp-list' });
    el.more = h('div', { class: 'dp-more' });
    el.view_tasks = h('div', { class: 'dp-view' },
      h('div', { class: 'dp-compose' },
        h('div', { class: 'dp-speak' }, h('div', { class: 'dp-micwrap' }, el.mic, el.micLabel),
          h('div', { class: 'dp-saybox' }, el.text, el.heard, el.review)),
        el.engine, el.voiceErr, el.pickers,
        h('div', { class: 'dp-sendrow' }, el.send, el.clear, h('label', { class: 'dp-check dp-autosend' }, el.auto, h('span', { text: 'Send as soon as I stop speaking' }))),
        el.sendErr),
      h('h3', { class: 'dp-listhead', text: 'Tasks' }), el.listInfo, el.list, el.more);

    el.auditBar = h('div', { class: 'dp-aubar' });
    el.verify = h('div', { class: 'dp-verifybox' });
    el.auditInfo = h('div', { class: 'sub' });
    el.auditList = h('div', { class: 'dp-aulist' });
    el.auditMore = h('div', { class: 'dp-more' });
    el.view_audit = h('div', { class: 'dp-view dp-hide' }, el.auditBar, el.verify, el.auditInfo, el.auditList, el.auditMore);

    el.setLevel = h('section', { class: 'dp-set dp-setlevel' });
    el.setAdmin = h('section', { class: 'dp-set el-set' });
    el.setRemote = h('section', { class: 'dp-set' });
    el.setPair = h('section', { class: 'dp-set' });
    el.setScope = h('section', { class: 'dp-set' });
    el.setVoice = h('section', { class: 'dp-set' });
    el.setTalk = h('section', { class: 'dp-set' });
    el.setLearned = h('section', { class: 'dp-set' });
    el.clipHead = h('div', { class: 'dp-cliphead' });
    el.clipList = h('div', { class: 'dp-cliplist' });
    el.clipMore = h('div', { class: 'dp-more' });
    el.setReview = h('section', { class: 'dp-set' }, el.clipHead, el.clipList, el.clipMore);
    el.setBundle = h('section', { class: 'dp-set' });
    // the persona: its character (the fields, then the line that says where its answers come from), what it knows about
    // you, the lines it said, and the pack for BiMo
    el.personaBody = h('div', { class: 'dp-setpart' });
    el.personaFoot = h('div', { class: 'dp-setpart' });
    el.setPersona = h('section', { class: 'dp-set dp-hide' }, el.personaBody, el.personaFoot);
    el.setOwner = h('section', { class: 'dp-set' });
    el.saidHead = h('div', { class: 'dp-cliphead' });
    el.saidList = h('div', { class: 'dp-cliplist' });
    el.saidMore = h('div', { class: 'dp-more' });
    el.setSaid = h('section', { class: 'dp-set dp-hide' }, el.saidHead, el.saidList, el.saidMore);
    el.setPack = h('section', { class: 'dp-set' });
    el.view_settings = h('div', { class: 'dp-view dp-hide' }, el.setLevel, el.setAdmin, el.setRemote, el.setPair, el.setScope, el.setVoice, el.setPersona, el.setOwner, el.setPack, el.setSaid,
      el.setTalk, el.setLearned, el.setReview, el.setBundle);
    // Workroom: the panel itself is made by web/workroom.js (see wrShow)
    el.view_workroom = h('div', { class: 'dp-view dp-hide' });

    // Chat: the glob stage, the conversation in its own scroll area, and a composer made of the same parts as the one above.
    const c = st.cel, ch = st.chat;
    c.mic = micButton();
    c.micLabel = h('span', { class: 'dp-miclabel' });
    c.engine = h('span', { class: 'dp-engine' });
    c.heard = h('span', { class: 'dp-heard', 'aria-live': 'polite' });
    c.review = h('span', { class: 'dp-review', 'aria-live': 'polite' });
    c.voiceErr = h('div', { class: 'err dp-hide', role: 'alert' });
    c.sendErr = h('div', { class: 'err dp-hide', role: 'alert' });
    c.text = h('textarea', { class: 'dp-ctext', rows: '1', placeholder: 'Message the dispatcher', 'aria-label': 'Message the dispatcher',
      title: 'Enter sends, Shift+Enter starts a new line', enterkeyhint: 'send',
      oninput: () => { if (!c.text.value.trim()) dropVoice(c); st.sendErr = ''; updateCompose(); growText(); },
      onkeydown: (e) => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && e.keyCode !== 229) { e.preventDefault(); send(); } } });
    c.send = h('button', { type: 'button', class: 'primary dp-csend', text: 'Send', onclick: () => send() });
    c.who = h('div', { class: 'dp-who' });
    c.convo = h('span', { class: 'dp-convo', role: 'status' });
    c.convoNote = h('span', { class: 'dp-convonote' });
    c.talkLabel = h('span', { text: 'Talk' });
    c.talkBtn = h('button', { type: 'button', class: 'dp-talkbtn', 'aria-pressed': 'false', onclick: () => (convo.on ? convoEnd('') : convoStart()) },
      icon('dp-ic-talk', sv('path', { d: 'M4 5.5h16v10.5h-8.5L7 20v-4H4z' })), c.talkLabel);
    c.barge = h('button', { type: 'button', class: 'dp-barge dp-hide', text: 'Stop and listen', title: 'Stop the speech and listen to you now', onclick: convoBarge });
    c.bar = h('div', { class: 'dp-chatbar', 'data-voice': 'idle', 'data-convo': 'off' },
      h('div', { class: 'dp-cline' }, c.convo, c.convoNote, c.micLabel, c.heard, c.review, c.engine), c.voiceErr, c.sendErr,
      h('div', { class: 'dp-crow' }, c.text, c.mic, c.send),
      h('div', { class: 'dp-cfoot' }, c.who, c.barge, c.talkBtn, h('span', { class: 'dp-chint', text: 'Enter sends · Shift+Enter starts a new line' })));
    el.stage = h('div', { class: 'dp-stage dp-hide' });
    el.talkNote = h('div', { class: 'dp-talknote dp-hide' });
    el.turns = h('div', { class: 'dp-turns' });
    el.talk = h('div', { class: 'dp-talk', role: 'log', 'aria-relevant': 'additions', 'aria-label': 'Conversation with the dispatcher', tabindex: '0',
      onscroll: () => {
        if (!chatShowing()) return; // a hidden or detached box reports 0, which is not where the user left it
        const top = el.talk.scrollTop;
        ch.stick = stickAfter(ch.stick, ch.top, top, el.talk.scrollHeight, el.talk.clientHeight); ch.top = top;
      } }, el.talkNote, el.turns);
    // The composer growing, the keyboard opening or the window changing size all resize the conversation: keep its end in view.
    if (W.ResizeObserver) new W.ResizeObserver(() => chatStick()).observe(el.talk);
    el.sessCur = h('button', { type: 'button', class: 'dp-sfilt on', text: 'Current',
      onclick: () => { ch.sessionMode = 'current'; ch.focusTask = ''; ch.stick = true; renderChat(); } });
    el.sessAll = h('button', { type: 'button', class: 'dp-sfilt', text: 'All',
      onclick: () => { ch.sessionMode = 'all'; ch.focusTask = ''; ch.stick = true; renderChat(); } });
    el.sessToggle = h('button', { type: 'button', class: 'small dp-stoggle', text: 'History',
      onclick: () => { ch.sessOpen = !ch.sessOpen; renderChatSessions(chatTasks()); } });
    el.sessList = h('div', { class: 'dp-slist', role: 'list', 'aria-label': 'Prior requests' });
    el.sess = h('aside', { class: 'dp-csess', 'aria-label': 'Sessions and prior requests' },
      h('div', { class: 'dp-shead' },
        h('button', { type: 'button', class: 'primary dp-newbtn', text: '+ New session', onclick: startNewSession }),
        el.sessToggle),
      h('div', { class: 'dp-sbar' }, el.sessCur, el.sessAll),
      el.sessList);
    el.cmain = h('div', { class: 'dp-cmain' }, el.stage, el.talk, c.bar);
    el.view_chat = h('div', { class: 'dp-view dp-chat dp-hide' }, el.sess, el.cmain);

    // The header: the views, and the control level as a chip that opens its setting.
    el.chipBox = h('div', { class: 'dp-chipbox' });
    el.head = h('div', { class: 'dp-head' }, el.nav, el.chipBox);
    st.root = h('div', { class: 'dp-root' }, el.head, el.view_chat, el.view_tasks, el.view_workroom, el.view_audit, el.view_settings);

    el.dHead = h('div', { class: 'dp-dhead' });
    el.dPlan = h('div', {});
    el.dApprove = h('div', {});
    el.dRoom = h('div', { class: 'dp-droom' });
    el.dFeedHead = h('div', {});
    el.feed = h('div', { class: 'dp-feed', tabindex: '0', 'aria-label': 'Activity', onscroll: () => { st.feedStick = el.feed.scrollHeight - el.feed.scrollTop - el.feed.clientHeight < 30; } });
    el.dResult = h('div', {});
    el.dActions = h('div', { class: 'dp-dactions' });
    el.dTask = h('div', { class: 'dp-hide' }, el.dHead, el.dPlan, el.dApprove, el.dRoom, el.dFeedHead, el.feed, el.dResult, el.dActions);
    el.dAlt = h('div', {});
    st.side = h('div', { class: 'dp-side' }, el.dTask, el.dAlt);

    // Remember which of our inputs had focus, so a re-attach after a parameter change can give it back.
    st.root.addEventListener('focusin', (e) => { st.focus = e.target; });
    st.root.addEventListener('focusout', () => { if (st.root.isConnected) st.focus = null; });
    st.root.addEventListener('scroll', () => { if (st.root.isConnected) st.scroll = st.root.scrollTop; });
  }
  function renderNav() {
    const d = dstate(), pending = (d && d.pending) || 0;
    if (!st.root) return;
    fill(st.el.nav, st.view + '|' + pending + '|' + st.sel + '|' + st.wr.room, () => VIEWS.map(([id, label]) => h('button', { type: 'button', role: 'tab', class: st.view === id ? 'on' : '',
      'aria-selected': String(st.view === id), onclick: () => go(id, st.sel, st.wr.room) }, label, id === 'tasks' && pending ? h('span', { class: 'badge', text: pending }) : null)));
    const chip = levelChip(levelNow(), levelsNow(), pcNow());
    fill(st.el.chipBox, JSON.stringify(chip), () => (chip.text ? [h('button', { type: 'button', class: 'dp-lvlchip dp-lvl-' + chip.tone, title: chip.title, onclick: showLevel },
      h('span', { class: 'dp-lvldot', 'aria-hidden': 'true' }), chip.text)] : []));
  }
  // The Workroom view. Its panel comes from web/workroom.js, which loads on its own.
  function wrShow() {
    const lib = hookRooms(), w = st.wr, host = st.el.view_workroom;
    if (!lib) return fill(host, 'none', () => [h('div', { class: 'sub dp-empty', text: 'The workroom has not loaded yet.' })]);
    if (!w.panel) {
      w.panel = lib.panel({ isRemote, open: goRoom, applied, openTask: (id) => { st.wantDetail = true; go('tasks', id); } });
      host._sig = null; host.replaceChildren(w.panel.el);
    }
    w.panel.show(w.room);
  }
  function renderAll() {
    renderNav(); paintName(); paintConvo(); updateCompose(); renderPickers(); renderList(); renderDetail(); renderChat();
    if (st.view === 'audit') renderAudit();
    if (st.view === 'settings') renderSettings();
    if (st.view === 'workroom') wrShow();
  }
  function render(main, detail) {
    ensureDom();
    const el = st.el, attach = st.root.parentNode !== main;
    // The host empties the centre area before every render: put the same nodes back so typed text survives.
    if (attach) {
      const back = st.focus;
      main.replaceChildren(st.root);
      if (back && back.isConnected && document.activeElement !== back) { try { back.focus({ preventScroll: true }); } catch (e) { /* not focusable any more */ } }
    }
    if (detail && st.side.parentNode !== detail) detail.replaceChildren(st.side);
    const p = CBM.params() || {};
    const view = VIEWS.some((v) => v[0] === p.view) ? p.view : 'chat';
    const sel = p.task ? String(p.task) : '';
    if (sel !== st.sel) {
      st.sel = sel; st.taskErr = ''; st.actErr = ''; st.confirmMachine = ''; st.promptOpen = false; st.rerunScope = ''; st.feedStick = true;
      if (st.task && st.task.id !== sel) st.task = null;
      if (!st.task && sel && st.chat.full.has(sel)) st.task = st.chat.full.get(sel); // the chat already holds it: show that until it is fetched again
    }
    if (view !== 'settings') { st.remote.paired = null; st.level.confirm = null; } // a pairing link is shown once; a half-made change of level is dropped
    if (view === 'workroom') st.wr.room = p.room ? String(p.room) : ''; // remembered while another view shows, so the tab leads back to it
    const shown = view !== st.view || attach, entered = view !== st.view;
    if (view !== st.view) st.scroll = 0;
    st.view = view;
    st.root.classList.toggle('dp-chatmode', view === 'chat');
    for (const [id] of VIEWS) show(el['view_' + id], id === view);
    hookTalk();
    if (view !== 'chat' && convo.on) convoEnd(''); // its controls are in the chat: no open microphone without them
    if (view === 'chat') { chatSize(); stageOn(); } else stageOff();
    loadModels(false);
    if (!st.server) loadServer();
    if (taskView() && sel) loadTask();
    if (view === 'audit') auditLoad('newer');
    if (view === 'settings') {
      loadRemote(); if (st.server) loadServer(); loadTalk(true); if (shown || !st.talk.listed) loadClips(false);
      if (persona()) { loadPersona(true); if (st.persona.said.open && entered) loadSaid(false); }
    } else stopClip();
    if (view === 'chat') loadLines(entered); // ratings given under "What it said" show here on the way back
    renderAll();
    if (attach) { // re-attached nodes come back scrolled to the top
      st.root.scrollTop = st.scroll;
      if (st.feedStick) el.feed.scrollTop = el.feed.scrollHeight;
    }
    if (view === 'chat') {
      if (shown) chatRestore();
      if (st.chat.jump) { showTurn(st.chat.jump); st.chat.jump = ''; }
      chatRefresh(); chatFast();
    }
    scheduleFast();
    if (st.wantDetail) { st.wantDetail = false; if (taskView() && sel) reveal(st.side); }
    if (st.wantTalk) { st.wantTalk = false; if (view === 'chat') convoStart(); }
    if (st.level.wantShow) { st.level.wantShow = false; if (view === 'settings') revealLevel(); }
    if (view === 'workroom' && entered) st.root.scrollTop = 0;
  }
  // The window changed size (on a phone: the keyboard opened or closed). Nothing is rebuilt, so the text box keeps its
  // focus; only the measured height and the scroll positions are brought up to date.
  function resize() {
    if (!st.root || !st.root.isConnected) return;
    if (st.view === 'chat') { chatSize(); chatStick(); }
    const at = document.activeElement;
    if (at && at !== document.body && st.root.contains(at) && at.scrollIntoView) {
      const r = at.getBoundingClientRect();
      if (r.bottom > W.innerHeight || r.top < 0) at.scrollIntoView({ block: 'nearest' });
    }
  }
  function poll() {
    if (!st.root || !st.root.isConnected) return;
    renderNav(); renderList(); paintName();
    if (taskView()) {
      refreshSelected(); renderDetail();
      if (st.view === 'chat') { chatSize(); renderChat(); chatRefresh(); if (!st.chat.timer && !st.chat.busy.size) chatFast(); if (!st.persona.linesAt) loadLines(false); }
    } else if (st.view === 'audit') {
      const a = st.audit;
      if (a.loaded && !a.busy && !a.err && taskSig() !== a.seen) auditLoad('newer'); else renderAudit();
    } else if (st.view === 'workroom') {
      if (st.wr.panel) st.wr.panel.poll(); else wrShow();
    } else {
      if (Date.now() - st.talk.at > 20000) loadTalk(false);
      if (persona() && Date.now() - st.persona.at > 20000) loadPersona(false);
      renderSettings();
    }
  }
  function always(ws) {
    const d = (ws && ws.dispatch) || null;
    hookTalk();
    announce(d);
    renderDock(d);
    const alib = hookElevate();
    if (alib) alib.tick(); // which admin requests wait, and what became of those that did
    consentTick(); // a task that waits for approval is asked about on whichever tab is showing
    // The level or the phone's limit was changed somewhere else (a second window at the PC): read the settings again.
    if (st.root && st.server && d && !st.serverBusy && !st.level.busy && !st.scopeBusy && !serverFresh()
      && ((validLevel(d.level) != null && d.level !== st.server.level) || (d.remote_max_scope && d.remote_max_scope !== st.server.remote_max_scope))) loadServer();
    if (convo.on && !chatShowing()) convoEnd(''); // another tab is showing: no open microphone without its controls
    if (st.chat.stage && !chatShowing()) stageOff(); // another tab is showing: stop the animation
  }

  document.addEventListener('pointerdown', (e) => {
    if (st.root && !st.root.contains(e.target)) st.focus = null;
    if (st.pop && !st.pop.box.contains(e.target) && !st.pop.anchor.contains(e.target)) closePop();
  }, true);
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') { closePop(); if (convo.on) convoEnd(''); } });
  document.addEventListener('visibilitychange', () => { if (document.hidden && convo.on) convoEnd('I stopped listening because the page went out of sight. Tap Talk to carry on.'); });

  CBM.registerMode('dispatch', {
    label: 'Dispatcher', render, poll, always, resize,
    badge: (ws) => (ws && ws.dispatch && ws.dispatch.pending) || 0,
  });
  // The script loads after the first poll: fill the dock now instead of waiting for the next one.
  if (CBM.S && CBM.S.ws) always(CBM.S.ws);
})();

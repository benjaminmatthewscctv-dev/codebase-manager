'use strict';
/* Administrator commands, approved with your fingerprint on your phone. The PC files a request; the phone's own app
   shows it and signs it after a fingerprint; an elevated helper on the PC runs exactly that command, once. This page
   can never approve one: it shows what is waiting, says where to approve it, lets you refuse, and shows what came of
   it. It has no tab of its own: the Dispatcher (web/dispatch.js) puts a waiting request to you in its consent prompt
   and shows the section this file draws in its Settings. Talks only to window.CBM, /api/elevate/* and, inside the
   phone app, window.CBMNative. All text reaches the page through CBM.h / textContent, never innerHTML.

   window.CBM.elevate:
     pure                    the helpers below, which web/tests/elevate.test.js also loads
     bridge()             -> window.CBMNative when the app offers its fingerprint screens, else null
     phone()              -> what the app says about this phone's key ({supported, why, has_key, code}); null outside it
     ctx()                -> what a prompt is worked out from: {bridge, phone, ready, why, now}
     request(id)          -> a request as it was last read; undefined while it is not known
     need(id, maxAgeMs)   -> the same, and it is read (again) when it is not known or is older than that
     keep(request)           take a request that an answer brought (after "Don't allow")
     quiet(id)               this page decided it: say nothing when it moves on
     loose(taken)         -> waiting requests that belong to no task, oldest first
     tick()                  called on every poll: learn what waits, and what became of what waited
     load(maxAgeMs), reload() -> promise of /api/elevate/state (cached)
     on(fn)               -> function that unsubscribes; fn runs whenever a request or the state was read
     approve(id)             open the app's consent screen for a request (the fingerprint is asked for there)
     keyScreen()             open the app's "Fingerprint key" screen
     commandNode(text)    -> the command, in full, as a block that wraps
     countdownNode(exp, onExpire) -> "4 min 05 s", counting down by itself
     settings(host, opts) -> {poll(), render()}: fills the Settings section "Administrator commands"
                             opts: {copy(text, done), openTask(taskId), review(requestOrTaskId), later(id)} */
(function () {
  const W = typeof window !== 'undefined' ? window : null;
  const CBM = W && W.CBM;

  /* ---------------------------------------------------------------- pure logic (also loaded by a node test) */
  const isNum = (v) => typeof v === 'number' && isFinite(v);
  const pad = (n) => String(n).padStart(2, '0');
  const text = (v) => (v == null ? '' : String(v));
  // A reason the PC gives starts in lower case and has no full stop: made into a sentence.
  const clause = (s) => { s = text(s).trim(); return s ? s + (/[.!?]$/.test(s) ? '' : '.') : ''; };
  const sentence = (s) => { s = clause(s); return s ? s.charAt(0).toUpperCase() + s.slice(1) : ''; };
  const STATES = {
    waiting: { label: 'Waiting for your fingerprint', tone: 'needs_approval' },
    running: { label: 'Running', tone: 'running' },
    done: { label: 'Done', tone: 'done' },
    failed: { label: 'Failed', tone: 'failed' },
    denied: { label: 'Not allowed', tone: 'denied' },
    expired: { label: 'Expired', tone: 'cancelled' },
  };
  const stateInfo = (s) => (Object.prototype.hasOwnProperty.call(STATES, s) ? STATES[s] : { label: s ? String(s) : 'Unknown', tone: 'unknown' });

  // Inside the phone app, and a version of it that has the fingerprint screens?
  const hasBridge = (native) => !!native && typeof native.adminPrompt === 'function';
  // A key's number, as the phone shows it and as it is typed at the PC: groups of four digits ("1234-5678-9012-3456";
  // a key enrolled by an earlier version has two groups).
  const CODE = /^\d{4}(?:-\d{4}){1,3}$/;
  // What CBMNative.adminInfo() answered (a JSON string): {supported, why, has_key, code}. null when it cannot be read.
  function phoneInfo(raw) {
    let v = raw;
    if (typeof raw === 'string') { try { v = JSON.parse(raw); } catch (e) { return null; } }
    if (!v || typeof v !== 'object' || Array.isArray(v)) return null;
    return { supported: !!v.supported, why: text(v.why).trim(), has_key: !!v.has_key, code: CODE.test(text(v.code)) ? String(v.code) : '' };
  }
  // The text the phone will sign, read back. null when it cannot be read or is not version 1: the app shows nothing
  // approvable then, and nor does this page.
  function signedFields(req) {
    if (!req || typeof req.signed !== 'string') return null;
    let v;
    try { v = JSON.parse(req.signed); } catch (e) { return null; }
    return v && typeof v === 'object' && !Array.isArray(v) && v.v === 1 && typeof v.command === 'string' && v.command ? v : null;
  }
  // How long a request has left. exp and now are Unix seconds. left is null when the end is not known.
  function countdown(exp, now) {
    if (!isNum(exp) || !isNum(now)) return { left: null, expired: false, soon: false, text: '' };
    const left = Math.ceil(exp - now);
    if (left <= 0) return { left: 0, expired: true, soon: false, text: 'Expired' };
    const m = Math.floor(left / 60), s = left % 60;
    return { left, expired: false, soon: left <= 60, text: m ? `${m} min ${pad(s)} s` : `${s} s` };
  }
  // Where an answer came from: the device that sent it, as the PC recorded it.
  function sender(actor) {
    actor = text(actor);
    if (!actor) return '';
    if (actor === 'local') return 'this PC';
    return actor.startsWith('device:') ? actor.slice(7) || 'a phone' : actor;
  }
  // "Approved with fingerprint key 4750-6556, sent from Pixel"
  function approvedLine(key, by) {
    if (!key) return '';
    const from = sender(by);
    return `Approved with fingerprint key ${key}` + (from ? `, sent from ${from}` : '');
  }
  // The same from a task's grant ({by: "fingerprint key 4750-6556 (device:Pixel)"}); '' when it is not such a grant.
  function grantLine(grant) {
    const by = grant && grant.by != null ? String(grant.by) : '';
    const m = /^fingerprint key (\S+)(?: \((.*)\))?$/.exec(by);
    return m ? approvedLine(m[1], m[2]) : by && /fingerprint/i.test(by) ? 'Approved with ' + by : '';
  }

  const APPROVE_ON_PHONE = 'Approve this in the Dispatch app on your phone with your fingerprint.';
  // Which prompt applies. c: {state (of the request), expired, unreadable, bridge, phone, ready, why}.
  //   over        the request is no longer waiting                     expired     its time has passed: ask again
  //   unreadable  what the phone would sign cannot be read             notready    the PC cannot take an approval now
  //   unsupported in the app, on a phone that cannot do it             fingerprint in the app: "Approve with fingerprint"
  //   elsewhere   the PC's browser, a phone's browser, an older app: said plainly where it is approved
  // approve: only ever true in the app, and it only opens the app's own screen. Nothing on this page approves.
  function promptVariant(c) {
    c = c || {};
    const v = (kind, approve, deny, line) => ({ kind, approve, deny, again: kind === 'expired', nokey: false, text: line });
    if (c.state && c.state !== 'waiting' && c.state !== 'expired') return v('over', false, false, stateInfo(c.state).label + '.');
    if (c.expired || c.state === 'expired') return v('expired', false, false, 'This request has expired, so nothing was run. Ask again to get a new one.');
    if (c.unreadable) return v('unreadable', false, true, 'What your phone would sign could not be read, so this cannot be approved. Choose "Don\'t allow", then ask again.');
    if (c.ready === false) return v('notready', false, true, c.why ? 'This cannot be approved right now: ' + clause(c.why) : 'This cannot be approved right now. Checking what is missing…');
    if (c.bridge) {
      const ph = c.phone || null;
      if (ph && ph.supported === false) return v('unsupported', false, true, 'This phone cannot approve it' + (ph.why ? ': ' + clause(ph.why) : '.'));
      const out = v('fingerprint', true, true, 'Read the command. It runs only after you approve it with your fingerprint.');
      if (ph && ph.has_key === false) { out.nokey = true; out.text = 'This phone has no fingerprint key yet. Set one up and enrol it at the PC before you approve.'; }
      return out;
    }
    return v('elsewhere', false, true, APPROVE_ON_PHONE);
  }
  // Everything a prompt says about one waiting admin command. task: the dispatcher task (or looseTask(request)); req: its
  // request as last read, undefined while it is not known. ctx: {bridge, phone, ready, why, now}.
  // The command and the rest are read from the text the phone will sign whenever that can be read.
  function askView(task, req, ctx) {
    const t = task || {}, p = t.plan || {}, c = ctx || {}, s = signedFields(req), r = req || null;
    const pick = (k) => (s && s[k] != null ? s[k] : r && r[k] != null ? r[k] : p[k] != null ? p[k] : '');
    const planned = p.command != null ? String(p.command) : '';
    const command = String(pick('command')), exp = s && isNum(s.exp) ? s.exp : r && isNum(r.exp) ? r.exp : null;
    const cd = countdown(exp, c.now), state = r ? text(r.state) : '';
    const variant = promptVariant({ state: state || 'waiting', expired: cd.expired, unreadable: !!r && !s, bridge: !!c.bridge, phone: c.phone, ready: c.ready, why: c.why });
    const grant = isGrant({ kind: r && r.kind, command });
    if (grant && variant.kind === 'fingerprint' && !variant.nokey) variant.text = GRANT_READ;
    return { grant, rid: text(p.request) || (r ? text(r.id) : ''), known: !!r, state, command, differs: !!(s && planned && planned !== s.command),
      reason: String(pick('reason')), cwd: String(pick('cwd')), host: s && s.host ? String(s.host) : r && r.host ? String(r.host) : '',
      exp, left: cd.left, expired: variant.kind === 'expired', variant };
  }
  // Waiting requests that belong to no task (an agent asked in the middle of a job, or the command line did): these get
  // a prompt of their own. waiting: the ids the PC lists; requestOf(id): the request as last read, if it was;
  // taken: request ids that a task's prompt already shows. -> {show: oldest first, fetch: ids still to be read}
  function looseRequests(waiting, requestOf, taken) {
    const show = [], fetch = [];
    for (const id of Array.isArray(waiting) ? waiting : []) {
      if (!id || (taken && taken.has(id))) continue;
      const r = requestOf(id);
      if (!r) fetch.push(id);
      else if (r.task == null && r.state === 'waiting') show.push(r);
    }
    show.sort((a, b) => (a.created || 0) - (b.created || 0));
    return { show, fetch };
  }
  // A request with no task, in the shape the Dispatcher's consent prompt takes a task in.
  function looseTask(req) {
    if (!req || !req.id) return null;
    const s = signedFields(req) || req;
    return { id: req.id, loose: true, state: req.state === 'waiting' ? 'needs_approval' : text(req.state), text: '', source: 'text', actor: text(req.asked_by),
      created: req.created, updated: req.updated,
      plan: { scope: 'admin', executor: 'helper', model: 'admin', target: 'this PC, as administrator', command: text(s.command), reason: text(s.reason), cwd: text(s.cwd),
        request: req.id, summary: '' } };
  }
  // A request that is a grant, not a command: an agent asking for this PC's real desktop (cbm/desktop.py). Its
  // "command" is the one line you read and sign; nothing is run.
  const isGrant = (req) => !!req && (req.kind === 'desktop' || /^# DESKTOP CONTROL/.test(text(req.command)));
  const GRANT_READ = 'This is not a command. Approving gives an agent this PC\'s screen, mouse and keyboard for the time written below. Approve it only if you want that now.';
  // What became of a request, in a sentence.
  function outcomeLine(req) {
    const r = req || {}, ok = approvedLine(r.key, r.approved_by), exit = r.result && isNum(r.result.exit) ? r.result.exit : isNum(r.exit) ? r.exit : null;
    if (r.state === 'waiting') return 'Waiting for your fingerprint on your phone.';
    if (isGrant(r) && r.state === 'done') return (ok ? ok + '. ' : '') + 'The desktop was given to that job for the time written in the request.';
    if (isGrant(r) && r.state === 'expired') return 'Nobody approved it in time, so the desktop was not given.';
    if (r.state === 'running') return (ok ? ok + '. ' : '') + 'The command is running now.';
    if (r.state === 'done') return (ok ? ok + '. ' : '') + 'The command ran and finished' + (exit != null ? ` (exit code ${exit}).` : '.');
    if (r.state === 'failed') return (ok ? ok + '. ' : '') + (sentence(r.error) || 'The command failed.');
    if (r.state === 'denied') {
      const m = /^not allowed by (.+)$/.exec(text(r.error)), from = m ? sender(m[1]) : '';
      return `Not allowed${from ? ' from ' + from : ''}, so nothing was run.`;
    }
    if (r.state === 'expired') return 'Nobody approved it in time, so nothing was run.';
    return '';
  }
  // What to tell you when a request that was waiting (or running) here moves on. '' when there is nothing to say.
  function toastFor(prev, req) {
    const r = req || {};
    if (!prev || prev === r.state) return '';
    if (isGrant(r)) {
      if (prev !== 'waiting') return '';
      return r.state === 'done' ? 'Approved with your fingerprint. The agent has this PC\'s desktop for the time you signed.'
        : r.state === 'denied' ? 'Desktop control was not allowed. Nothing was given.'
          : r.state === 'expired' ? 'The request for the desktop expired. Nothing was given.' : '';
    }
    const failed = 'The administrator command failed' + (r.error ? ': ' + r.error : '') + '.';
    if (prev === 'waiting') {
      if (r.state === 'running') return 'Approved with your fingerprint. The administrator command is running.';
      if (r.state === 'done') return 'Approved with your fingerprint. The administrator command has finished.';
      if (r.state === 'failed') return failed;
      if (r.state === 'denied') return 'The administrator command was not allowed. Nothing was run.';
      if (r.state === 'expired') return 'The administrator command expired before it was approved. Nothing was run.';
    }
    // A task says what came of its own command; a request with no task has only this.
    if (prev === 'running' && r.task == null) {
      if (r.state === 'done') return 'The administrator command has finished.';
      if (r.state === 'failed') return failed;
    }
    return '';
  }
  // Whether admin commands can be approved right now, from the shared poll's short answer and the full state.
  // script: the file to run at the PC when something is missing, as the reason names it.
  function readiness(poll, state) {
    const s = state || null, p = poll || null;
    if (!s && !p) return { known: false, ready: false, why: '', script: '', unelevated: false };
    const ready = s ? !!s.ready : !!p.ready, why = !ready && s ? text(s.why) : '';
    let script = '';
    if (!ready && s) script = [s.install, s.enrol].find((x) => x && why.includes(x)) || (!s.helper ? text(s.install) : !(s.keys || []).length ? text(s.enrol) : '');
    return { known: true, ready, why, script, unelevated: !!s && !!s.helper && s.elevated === false };
  }
  // What to say about this phone's own key. info: phoneInfo(); keys: enrolled at the PC; pending: the key waiting there.
  function phoneLine(info, keys, pending) {
    if (!info) return { tone: 'unknown', text: 'The app did not say whether this phone has a fingerprint key.' };
    if (!info.supported) return { tone: 'bad', text: 'Fingerprint approval is not available on this phone' + (info.why ? ': ' + clause(info.why) : '.') };
    if (!info.has_key) return { tone: 'none', text: 'This phone has no fingerprint key yet. Make one with the button below, then enrol it at the PC.' };
    const code = info.code, named = code ? `This phone's key ${code}` : "This phone's key";
    if (code && (keys || []).some((k) => k && k.code === code)) return { tone: 'ok', text: `${named} is enrolled at this PC, so it can approve administrator commands.` };
    if (code && pending && pending.code === code) return { tone: 'wait', text: `${named} is waiting to be enrolled at the PC.` };
    return { tone: 'none', text: `${named} is not enrolled at this PC yet. Offer it with the button below, then enrol it at the PC.` };
  }
  // One request as the list in Settings shows it.
  function requestRow(req) {
    const r = req || {}, info = stateInfo(r.state);
    return { id: text(r.id), command: text(r.command), label: info.label, tone: info.tone, line: outcomeLine(r),
      asked: r.task ? 'for task ' + r.task : 'asked outside a task, by an agent at work or from the command line',
      task: r.task ? String(r.task) : '', waiting: r.state === 'waiting', when: isNum(r.created) ? r.created : null };
  }

  const pure = { STATES, stateInfo, hasBridge, phoneInfo, signedFields, countdown, sender, approvedLine, grantLine, APPROVE_ON_PHONE, promptVariant, askView,
    looseRequests, looseTask, outcomeLine, toastFor, readiness, phoneLine, requestRow, sentence, clause };
  if (typeof module === 'object' && module && module.exports) module.exports = pure;
  if (!CBM || typeof CBM.h !== 'function') return;

  /* ---------------------------------------------------------------- what the PC reports */
  const h = CBM.h;
  const cache = { state: null, at: 0, err: '', busy: null, req: new Map(), seen: new Map(), hush: new Set(), skew: 0, info: null, infoAt: 0 };
  const listeners = new Set();
  function emit() { for (const fn of [...listeners]) { try { fn(); } catch (e) { console.error(e); } } }
  const pollState = () => (CBM.S && CBM.S.ws && CBM.S.ws.elevate && typeof CBM.S.ws.elevate === 'object' ? CBM.S.ws.elevate : null);
  const waitingIds = () => { const p = pollState(); return p && Array.isArray(p.waiting) ? p.waiting : null; };
  // The PC's clock, in Unix seconds: a request ends by that clock, and a phone's may be off.
  const now = () => (Date.now() + cache.skew) / 1000;
  async function get(path) {
    const t0 = Date.now(), r = await fetch(path), t1 = Date.now();
    const j = await r.json();
    const d = Date.parse(r.headers.get('Date') || '');
    // The header counts whole seconds, so only a clear difference is taken; a small one is left alone.
    if (!isNaN(d)) { const off = d + 500 - (t0 + t1) / 2; cache.skew = Math.abs(off) > 3000 ? off : 0; }
    if (!r.ok) { const e = new Error((j && j.error) || r.statusText); e.status = r.status; throw e; }
    return j;
  }
  function load(maxAge) {
    if (cache.busy) return cache.busy;
    if ((cache.state || cache.err) && Date.now() - cache.at < Math.max(1500, maxAge == null ? 6000 : maxAge)) return Promise.resolve(cache.state);
    cache.busy = get('/api/elevate/state').then((s) => { cache.state = s && typeof s === 'object' ? s : null; cache.err = ''; }, (e) => { cache.err = e.message; })
      .then(() => { cache.busy = null; cache.at = Date.now(); emit(); return cache.state; });
    return cache.busy;
  }
  const reload = () => { cache.at = 0; return load(0); };

  function entry(id) {
    let e = cache.req.get(id);
    if (!e) {
      e = { r: undefined, at: 0, busy: false, err: '', gone: false };
      cache.req.set(id, e);
      if (cache.req.size > 80) { // forget the oldest requests that are over
        for (const [k, x] of cache.req) { if (cache.req.size <= 60) break; if (x !== e && !x.busy && x.r && x.r.state !== 'waiting' && x.r.state !== 'running') cache.req.delete(k); }
      }
    }
    return e;
  }
  // Store a request that was just read, and say so when one that waited here has moved on.
  function take(r) {
    if (!r || !r.id) return;
    const e = entry(r.id), prev = cache.seen.get(r.id);
    e.r = r; e.at = Date.now(); e.err = ''; e.gone = false;
    if (r.state === 'waiting') { cache.seen.set(r.id, 'waiting'); return; }
    if (!prev || prev === r.state) return;
    const msg = cache.hush.has(r.id) ? '' : toastFor(prev, r); // refused on this page: you know already
    if (msg) CBM.toast(msg);
    if (r.state === 'running') cache.seen.set(r.id, 'running'); else cache.seen.delete(r.id);
    cache.at = 0; // the list in Settings is out of date now
  }
  async function read(id, e) {
    e.busy = true;
    try { take(await get('/api/elevate/request?id=' + encodeURIComponent(id))); }
    catch (err) { e.err = err.message; e.at = Date.now(); if (err.status === 404) { e.gone = true; cache.seen.delete(id); } }
    e.busy = false;
    emit();
  }
  const request = (id) => { const e = id ? cache.req.get(id) : null; return e ? e.r : undefined; };
  function need(id, maxAge) {
    if (!id) return undefined;
    const e = entry(id), live = !e.r || e.r.state === 'waiting' || e.r.state === 'running';
    if (!e.busy && !e.gone && (!e.at || (live && Date.now() - e.at > (maxAge == null ? 2500 : maxAge)))) read(id, e);
    return e.r;
  }
  function keep(r) { take(r); emit(); }
  const quiet = (id) => { if (id) cache.hush.add(id); if (cache.hush.size > 40) cache.hush.delete(cache.hush.values().next().value); };
  function loose(taken) {
    const out = looseRequests(waitingIds() || [], request, taken);
    for (const id of out.fetch) need(id);
    return out.show;
  }
  function tick() {
    const w = waitingIds();
    if (!w) return;
    for (const id of w) need(id, 20000); // learn what waits; a prompt that shows one reads it more often
    for (const [id, was] of cache.seen) if (!w.includes(id)) need(id, was === 'waiting' ? 0 : 2500); // it moved on: read what became of it
  }

  /* ---------------------------------------------------------------- the phone app */
  const bridge = () => (hasBridge(W.CBMNative) ? W.CBMNative : null);
  function phone() {
    const b = bridge();
    if (!b || typeof b.adminInfo !== 'function') return null;
    if (Date.now() - cache.infoAt > 4000) {
      cache.infoAt = Date.now();
      try { cache.info = phoneInfo(b.adminInfo()); } catch (e) { cache.info = null; }
    }
    return cache.info;
  }
  function ctx() {
    const p = pollState(), s = cache.state, b = bridge();
    const ready = p ? p.ready !== false : s ? s.ready !== false : null;
    if (ready === false) load(8000); // the reason is in the full state
    return { bridge: !!b, phone: b ? phone() : null, ready, why: ready === false && s && !s.ready ? text(s.why) : '', now: now() };
  }
  // Both only open a screen of the app. The fingerprint, and the signature it releases, never pass through this page.
  function approve(id) {
    const b = bridge();
    if (!b || !id) return false;
    try { b.adminPrompt(String(id)); cache.infoAt = 0; return true; } catch (e) { CBM.toast('The app could not open its fingerprint screen: ' + e.message); return false; }
  }
  function keyScreen() {
    const b = bridge();
    if (!b || typeof b.adminKey !== 'function') return false;
    try { b.adminKey(); cache.infoAt = 0; return true; } catch (e) { CBM.toast('The app could not open its Fingerprint key screen: ' + e.message); return false; }
  }

  /* ---------------------------------------------------------------- shared parts */
  // The whole command, wrapped, never cut: a long one scrolls inside its box.
  const commandNode = (cmd) => h('pre', { class: 'el-cmd', tabindex: '0', 'aria-label': 'The command', text: text(cmd) || '(no command)' });
  // Counts down by itself for as long as it is on the page. onExpire runs once, when the time passes while it is shown.
  function countdownNode(exp, onExpire) {
    const el = h('span', { class: 'el-left', role: 'timer' });
    let timer = 0;
    const paint = () => { const c = countdown(exp, now()); el.textContent = c.text; el.classList.toggle('el-soon', c.soon); el.classList.toggle('el-gone', c.expired); return c; };
    if (!paint().expired) {
      timer = setInterval(() => {
        if (!el.isConnected) { clearInterval(timer); return; }
        if (paint().expired) { clearInterval(timer); if (onExpire) { try { onExpire(); } catch (e) { console.error(e); } } }
      }, 1000);
    }
    return el;
  }
  // Rebuild a block only when what it shows has changed. The control that had the keyboard focus (found again by its
  // data-k) gets it back.
  function fill(el, sig, build) {
    if (el._sig === sig) return;
    el._sig = sig;
    const at = document.activeElement, key = at && at.getAttribute && el.contains(at) ? at.getAttribute('data-k') : '';
    el.replaceChildren(...[].concat(build()).filter((k) => k != null && k !== false && k !== ''));
    const again = key ? [...el.querySelectorAll('[data-k]')].find((n) => n.getAttribute('data-k') === key) : null;
    if (again && !again.disabled) { try { again.focus({ preventScroll: true }); } catch (e) { /* not focusable any more */ } }
  }
  const pill = (tone, label) => h('span', { class: 'dp-pill dp-s-' + tone, text: label });

  /* ---------------------------------------------------------------- Settings: "Administrator commands" */
  function settings(host, opts) {
    opts = opts || {};
    const path = (p, done) => [h('code', { class: 'dp-hashval el-path', text: p }),
      opts.copy ? h('button', { type: 'button', class: 'small', 'data-k': 'copy:' + p, text: 'Copy', onclick: () => opts.copy(p, done || 'Path copied') }) : null];
    const keyRow = (k, when) => h('div', { class: 'el-key' }, h('b', { class: 'el-keyname', text: k.name || 'Unnamed key' }), h('code', { class: 'el-code', text: k.code || '' }),
      h('span', { class: 'sub', text: when }));

    function build() {
      const p = pollState(), s = cache.state, b = bridge(), rd = readiness(p, s);
      const out = [h('div', { class: 'dp-sethead' }, h('h3', { text: 'Administrator commands' }), h('span', { class: 'spacer' }),
        h('button', { type: 'button', class: 'small', 'data-k': 'el-refresh', text: 'Refresh', onclick: () => { reload().then(render); render(); } })),
      h('div', { text: 'A command that needs administrator rights on this PC is shown to you first. It runs once, exactly as shown, after you approve it on your phone with your fingerprint.' }),
      h('div', { class: 'sub', text: 'Nothing here can be approved without the fingerprint: not from this page, not by voice, and not by any control level.' })];
      if (cache.err) out.push(h('div', { class: 'err', text: 'Could not read the state of administrator commands: ' + cache.err }));
      if (!s) { if (!cache.err) out.push(h('div', { class: 'sub', text: 'Checking…' })); return out; }

      if (rd.ready) out.push(h('div', { class: 'el-ready' }, pill('done', 'Ready'), ' An administrator command can be asked for now, and approved with your fingerprint.'));
      else {
        out.push(h('div', { class: 'warn el-ready' }, h('b', { text: 'Not ready. ' }), sentence(rd.why) || 'Something is missing on this PC.'));
        if (rd.script) out.push(h('div', { class: 'dp-hash' }, h('span', { class: 'sub', text: 'Run this at the PC' }), ...path(rd.script)));
      }
      if (rd.unelevated) out.push(h('div', { class: 'warn', text: 'The elevation helper is running without administrator rights, so a command it runs does not have them either.' }));

      const keys = Array.isArray(s.keys) ? s.keys : [], pend = s.pending_key && typeof s.pending_key === 'object' ? s.pending_key : null;
      out.push(h('h4', { text: `Enrolled fingerprint keys (${keys.length})` }));
      if (!keys.length) out.push(h('div', { class: 'sub', text: 'No fingerprint key is enrolled yet. A key is made in the Dispatch app on your phone, under Fingerprint key, and then enrolled at the PC.' }));
      for (const k of keys) out.push(keyRow(k, k.added ? 'enrolled ' + CBM.ago(k.added) : ''));
      if (pend) {
        out.push(h('div', { class: 'el-pending' },
          h('h4', { text: 'A key waiting to be enrolled' }),
          keyRow(pend, pend.at ? 'offered ' + CBM.ago(pend.at) : ''),
          h('div', { class: 'el-run' }, 'Run ', ...path(s.enrol || 'D:\\_migration\\RUN-9-ENROL-FINGERPRINT-KEY.cmd'), ' at the PC and type the number your phone shows.'),
          h('div', { class: 'sub', text: 'Until that is done, this key can approve nothing.' })));
      }

      if (b) {
        const line = phoneLine(phone(), keys, pend);
        out.push(h('h4', { text: 'This phone' }), h('div', { class: 'el-phone el-phone-' + line.tone, text: line.text }),
          h('div', { class: 'dp-btnrow' }, h('button', { type: 'button', 'data-k': 'el-key', text: 'Fingerprint key on this phone', onclick: () => { keyScreen(); setTimeout(() => { reload().then(render); }, 1500); } })));
      }

      const reqs = (Array.isArray(s.requests) ? s.requests : []).slice(0, 10);
      out.push(h('h4', { text: 'Last requests' }));
      if (!reqs.length) out.push(h('div', { class: 'sub', text: 'No administrator command has been asked for yet.' }));
      for (const r of reqs) {
        const row = requestRow(r);
        out.push(h('div', { class: 'el-req' },
          h('div', { class: 'el-reqtop' }, pill(row.tone, row.label), h('span', { class: 'sub', text: [row.when ? 'asked ' + CBM.ago(row.when) : '', row.asked].filter(Boolean).join(' · ') })),
          commandNode(row.command),
          row.line ? h('div', { class: 'el-reqline', text: row.line }) : null,
          (row.waiting && opts.review) || (row.task && opts.openTask) ? h('div', { class: 'dp-btnrow' },
            row.waiting && opts.review ? h('button', { type: 'button', class: 'small', 'data-k': 'rev:' + row.id, text: 'Review and decide', onclick: () => opts.review(row.task || row.id) }) : null,
            row.task && opts.openTask ? h('button', { type: 'button', class: 'small', 'data-k': 'task:' + row.id, text: 'Show the task', onclick: () => opts.openTask(row.task) }) : null) : null));
      }
      return out;
    }
    function render() {
      if (!host.isConnected) return;
      const p = pollState(), s = cache.state, b = bridge();
      // A PC without this feature reports nothing about it: the section stays empty, and so out of sight.
      if (!p && !s && !cache.err) return fill(host, 'none', () => []);
      fill(host, JSON.stringify([s ? [s.helper, s.elevated, s.ready, s.why, s.keys, s.pending_key, s.install, s.enrol, (s.requests || []).slice(0, 10)] : 0, p ? p.ready : null,
        cache.err, !!b, b ? phone() : 0, Math.floor(Date.now() / 60000)]), build);
    }
    // On the shared poll while Settings shows: read again when the PC lists something new, and every few seconds otherwise.
    function poll() {
      const w = waitingIds(), sig = w ? w.join(',') : '';
      if (sig !== poll.sig) { poll.sig = sig; cache.at = 0; }
      if (pollState() || cache.state) load(6000).then(render);
      render();
    }
    poll.sig = '';
    listeners.add(render);
    return { poll, render };
  }

  CBM.elevate = { pure, bridge, phone, ctx, request, need, keep, quiet, loose, tick, load, reload, approve, keyScreen, commandNode, countdownNode, settings, now,
    on: (fn) => { listeners.add(fn); return () => listeners.delete(fn); } };
})();

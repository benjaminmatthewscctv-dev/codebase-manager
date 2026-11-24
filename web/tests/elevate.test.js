'use strict';
// Administrator commands approved by fingerprint: which prompt applies on which device, the countdown, which waiting
// requests get a prompt of their own, and the sentences that say what came of one. Then the Dispatcher's own part:
// how an admin task is named, asked about and spoken of, and that nothing in it is ever offered to be allowed.
const test = require('node:test');
const assert = require('node:assert/strict');
const E = require('../elevate.js');
const D = require('../dispatch.js');

const SIGNED = '{"asked_by":"local","command":"Restart-Service Spooler","cwd":"D:\\\\x","exp":1795013900,"host":"LAPTOP-R4UVUE36","id":"a-1f2e3d4c",'
  + '"nonce":"00112233445566778899aabbccddeeff","reason":"The print queue is stuck.","task":"t-abc123","timeout":600,"v":1}';
const waiting = { id: 'a-1f2e3d4c', state: 'waiting', signed: SIGNED, command: 'Restart-Service Spooler', cwd: 'D:\\x', reason: 'The print queue is stuck.', task: 't-abc123',
  asked_by: 'local', host: 'LAPTOP-R4UVUE36', exp: 1795013900, timeout: 600, created: 1795013600, updated: 1795013600, key: null, approved_by: null, error: null, result: null };
const adminPlan = { scope: 'admin', executor: 'helper', model: 'admin', target: 'this PC, as administrator', command: 'Restart-Service Spooler', request: 'a-1f2e3d4c',
  summary: 'Restart the print spooler service', reason: 'The print queue is stuck.', cwd: 'D:\\x', project: null, router: 'claude:haiku' };
const adminTask = { id: 't-abc123', state: 'needs_approval', text: 'Restart the print spooler as admin', source: 'text', actor: 'local', plan: adminPlan };
const phoneOk = { supported: true, why: '', has_key: true, code: '4750-6556' };
const inApp = { bridge: true, phone: phoneOk, ready: true, why: '', now: 1795013655 };
const atPc = { bridge: false, phone: null, ready: true, why: '', now: 1795013655 };

test('the bridge: only an app that offers the fingerprint screens counts, and what it says about the phone is read with care', () => {
  assert.equal(E.hasBridge({ adminPrompt() {}, adminKey() {}, adminInfo() {} }), true);
  assert.equal(E.hasBridge({ speak() {} }), false);                     // an older app: the bridge is there, the fingerprint screens are not
  assert.equal(E.hasBridge({ adminPrompt: 'yes' }), false);
  assert.equal(E.hasBridge(undefined), false);
  assert.deepEqual(E.phoneInfo('{"supported": true, "why": "", "has_key": true, "code": "4750-6556"}'), phoneOk);
  assert.deepEqual(E.phoneInfo('{"supported": false, "why": "no fingerprint is set up on this phone", "has_key": false, "code": null}'),
    { supported: false, why: 'no fingerprint is set up on this phone', has_key: false, code: '' });
  assert.equal(E.phoneInfo('{"supported": true, "has_key": true, "code": "<b>1</b>"}').code, '');   // not a code: not shown as one
  // a key's number is four groups of four digits; a key from an earlier version shows two
  assert.equal(E.phoneInfo('{"supported": true, "has_key": true, "code": "1234-5678-9012-3456"}').code, '1234-5678-9012-3456');
  assert.equal(E.phoneInfo('{"supported": true, "has_key": true, "code": "1234-5678-9012-345"}').code, '');
  assert.equal(E.phoneInfo('{"supported": true, "has_key": true, "code": "1234567890123456"}').code, '');
  assert.equal(E.phoneInfo('not json'), null);
  assert.equal(E.phoneInfo('[1]'), null);
  assert.equal(E.phoneInfo(null), null);
});

test('the countdown: minutes and seconds, the last minute marked, and "Expired" from the second it ends', () => {
  assert.deepEqual(E.countdown(1795013900, 1795013655), { left: 245, expired: false, soon: false, text: '4 min 05 s' });
  assert.equal(E.countdown(1795013900, 1795013600).text, '5 min 00 s');
  assert.equal(E.countdown(1795013900, 1795013839.2).text, '1 min 01 s');
  assert.deepEqual(E.countdown(1795013900, 1795013840), { left: 60, expired: false, soon: true, text: '1 min 00 s' });
  assert.deepEqual(E.countdown(1795013900, 1795013841), { left: 59, expired: false, soon: true, text: '59 s' });
  assert.equal(E.countdown(1795013900, 1795013899.5).text, '1 s');     // part of a second still counts as one
  assert.deepEqual(E.countdown(1795013900, 1795013900), { left: 0, expired: true, soon: false, text: 'Expired' });
  assert.equal(E.countdown(1795013900, 1795099999).expired, true);
  assert.deepEqual(E.countdown(null, 1795013655), { left: null, expired: false, soon: false, text: '' });   // not known yet: nothing is claimed
  assert.equal(E.countdown('1795013900', 1795013655).text, '');
});

test('which prompt applies: a fingerprint button only inside the app, and nowhere a way to allow it on the page', () => {
  const kind = (c) => E.promptVariant(c).kind;
  // inside the phone app, with its fingerprint screens
  const app = E.promptVariant({ state: 'waiting', bridge: true, phone: phoneOk, ready: true });
  assert.deepEqual([app.kind, app.approve, app.deny, app.again, app.nokey], ['fingerprint', true, true, false, false]);
  // the PC's browser, a phone's browser, an older app
  const pc = E.promptVariant({ state: 'waiting', bridge: false, ready: true });
  assert.deepEqual([pc.kind, pc.approve, pc.deny], ['elsewhere', false, true]);
  assert.equal(pc.text, 'Approve this in the Dispatch app on your phone with your fingerprint.');
  assert.equal(E.promptVariant({}).kind, 'elsewhere');
  assert.equal(E.promptVariant(null).approve, false);
  // the PC cannot take an approval now: its reason is shown instead, in the app too
  const why = 'the elevation helper is not running on this PC (it is installed with D:\\_migration\\RUN-8-INSTALL-DISPATCH-ELEVATION.cmd)';
  for (const bridge of [false, true]) {
    const nr = E.promptVariant({ state: 'waiting', bridge, phone: phoneOk, ready: false, why });
    assert.deepEqual([nr.kind, nr.approve, nr.deny], ['notready', false, true]);
    assert.equal(nr.text, 'This cannot be approved right now: ' + why + '.');
  }
  assert.match(E.promptVariant({ ready: false, why: '' }).text, /^This cannot be approved right now\. Checking/);
  assert.equal(kind({ ready: null, bridge: false }), 'elsewhere');     // readiness not known yet is not "not ready"
  // its time has passed: nothing to approve or refuse, only to ask again
  const late = E.promptVariant({ state: 'waiting', expired: true, bridge: true, phone: phoneOk, ready: true });
  assert.deepEqual([late.kind, late.approve, late.deny, late.again], ['expired', false, false, true]);
  assert.equal(kind({ state: 'expired', bridge: true }), 'expired');
  assert.equal(kind({ state: 'waiting', expired: true, ready: false, why }), 'expired');
  // it is no longer waiting
  for (const state of ['running', 'done', 'failed', 'denied']) {
    const over = E.promptVariant({ state, bridge: true, phone: phoneOk, ready: true });
    assert.deepEqual([over.kind, over.approve, over.deny], ['over', false, false], state);
  }
  // a phone that cannot do it, and one that has no key yet
  const cannot = E.promptVariant({ state: 'waiting', bridge: true, phone: { supported: false, why: 'this phone has no strong fingerprint sensor', has_key: false, code: '' }, ready: true });
  assert.deepEqual([cannot.kind, cannot.approve, cannot.deny], ['unsupported', false, true]);
  assert.equal(cannot.text, 'This phone cannot approve it: this phone has no strong fingerprint sensor.');
  const nokey = E.promptVariant({ state: 'waiting', bridge: true, phone: { supported: true, why: '', has_key: false, code: '' }, ready: true });
  assert.deepEqual([nokey.kind, nokey.approve, nokey.nokey], ['fingerprint', true, true]);
  assert.equal(E.promptVariant({ state: 'waiting', bridge: true, phone: null, ready: true }).kind, 'fingerprint');   // the app said nothing: its own screen will
  // what the phone would sign cannot be read: nothing is offered for approval
  assert.deepEqual([kind({ state: 'waiting', unreadable: true, bridge: true, phone: phoneOk, ready: true }), E.promptVariant({ unreadable: true, bridge: true }).approve], ['unreadable', false]);
  // every wording speaks to the owner and never says "allow it on the screen"
  for (const c of [{}, { bridge: true }, { ready: false, why }, { expired: true }, { unreadable: true }, { state: 'done' }]) {
    assert.ok(!/allow it|\bhe\b|\bhis\b|\bhim\b/i.test(E.promptVariant(c).text), E.promptVariant(c).text);
  }
});

test('what the prompt shows is read from the text the phone will sign', () => {
  assert.equal(E.signedFields(waiting).command, 'Restart-Service Spooler');
  assert.equal(E.signedFields({ signed: '{"v":2,"command":"x"}' }), null);     // a version this page does not know
  assert.equal(E.signedFields({ signed: '{"v":1}' }), null);
  assert.equal(E.signedFields({ signed: 'nonsense' }), null);
  assert.equal(E.signedFields({}), null);

  const v = E.askView(adminTask, waiting, inApp);
  assert.deepEqual([v.rid, v.known, v.state, v.command, v.reason, v.cwd, v.host, v.exp, v.left, v.expired, v.differs],
    ['a-1f2e3d4c', true, 'waiting', 'Restart-Service Spooler', 'The print queue is stuck.', 'D:\\x', 'LAPTOP-R4UVUE36', 1795013900, 245, false, false]);
  assert.equal(v.variant.kind, 'fingerprint');
  assert.equal(E.askView(adminTask, waiting, atPc).variant.kind, 'elsewhere');
  // the request has not been read yet: the plan's command is shown, no time is claimed, and it is not called expired
  const early = E.askView(adminTask, undefined, atPc);
  assert.deepEqual([early.known, early.command, early.exp, early.left, early.expired, early.variant.kind], [false, 'Restart-Service Spooler', null, null, false, 'elsewhere']);
  // the time has passed by the PC's clock
  const late = E.askView(adminTask, waiting, Object.assign({}, inApp, { now: 1795013901 }));
  assert.deepEqual([late.expired, late.left, late.variant.kind, late.variant.approve, late.variant.again], [true, 0, 'expired', false, true]);
  // the PC already says so
  assert.equal(E.askView(adminTask, Object.assign({}, waiting, { state: 'expired' }), inApp).variant.kind, 'expired');
  assert.equal(E.askView(adminTask, Object.assign({}, waiting, { state: 'running' }), inApp).variant.kind, 'over');
  // the plan and the signed text disagree: the signed command is the one shown, and the difference is flagged
  const odd = E.askView(Object.assign({}, adminTask, { plan: Object.assign({}, adminPlan, { command: 'Get-Date' }) }), waiting, inApp);
  assert.deepEqual([odd.command, odd.differs], ['Restart-Service Spooler', true]);
  // the signed text cannot be read: no fingerprint button, even in the app
  const broken = E.askView(adminTask, Object.assign({}, waiting, { signed: '{"v":3}' }), inApp);
  assert.deepEqual([broken.variant.kind, broken.variant.approve, broken.command], ['unreadable', false, 'Restart-Service Spooler']);
  // not ready
  const nr = E.askView(adminTask, waiting, { bridge: false, ready: false, why: 'no fingerprint key is enrolled yet', now: 1795013655 });
  assert.deepEqual([nr.variant.kind, nr.variant.text], ['notready', 'This cannot be approved right now: no fingerprint key is enrolled yet.']);
});

test('requests with no task get a prompt of their own; a request that a task shows does not get a second one', () => {
  const loose1 = Object.assign({}, waiting, { id: 'a-00000001', task: null, created: 50 }), loose2 = Object.assign({}, waiting, { id: 'a-00000002', task: null, created: 40 });
  const ofTask = Object.assign({}, waiting, { id: 'a-00000003', task: 't-abc123', created: 30 });
  const over = Object.assign({}, waiting, { id: 'a-00000004', task: null, state: 'denied', created: 20 });
  const known = new Map([loose1, loose2, ofTask, over].map((r) => [r.id, r]));
  const pick = (ids, taken) => { const r = E.looseRequests(ids, (id) => known.get(id), taken); return [r.show.map((x) => x.id), r.fetch]; };
  assert.deepEqual(pick(['a-00000001', 'a-00000002', 'a-00000003', 'a-00000004'], new Set()), [['a-00000002', 'a-00000001'], []]);   // oldest first
  assert.deepEqual(pick(['a-00000003'], new Set()), [[], []]);                                 // it has a task: that task's prompt shows it
  assert.deepEqual(pick(['a-00000001', 'a-00000009'], new Set()), [['a-00000001'], ['a-00000009']]);   // not read yet: fetched, not guessed at
  assert.deepEqual(pick(['a-00000001', 'a-00000009'], new Set(['a-00000009', 'a-00000001'])), [[], []]);  // already shown by a task's prompt
  assert.deepEqual(pick([], new Set()), [[], []]);
  assert.deepEqual(pick(null, null), [[], []]);

  // in the shape the consent prompt takes a task in, read from the signed text
  const t = E.looseTask(Object.assign({}, waiting, { task: null, command: 'something else' }));
  assert.deepEqual([t.id, t.loose, t.state, t.actor, t.plan.scope, t.plan.executor, t.plan.command, t.plan.request, t.plan.reason, t.plan.cwd],
    ['a-1f2e3d4c', true, 'needs_approval', 'local', 'admin', 'helper', 'Restart-Service Spooler', 'a-1f2e3d4c', 'The print queue is stuck.', 'D:\\x']);
  assert.equal(E.looseTask(null), null);
  // the Dispatcher's prompt says who asked without claiming it was typed or said
  assert.equal(D.askedBy(t, 'local'), 'Asked at the PC · by an agent in the middle of its job, or from the command line');
  const view = D.consentView(t, { you: 'local', level: 1 });
  assert.deepEqual([view.tone, view.admin, view.main, view.alts], ['admin', true, null, []]);
  assert.ok(!view.rows.some((r) => r[0] === 'What will be done'));     // there is no summary: the command itself is shown
});

test('what came of a request, in plain words', () => {
  const ran = Object.assign({}, waiting, { state: 'done', key: '4750-6556', approved_by: 'device:Pixel', result: { exit: 0, output: '2026\r\n', seconds: 0.3, elevated: true } });
  assert.equal(E.approvedLine('4750-6556', 'device:Pixel'), 'Approved with fingerprint key 4750-6556, sent from Pixel');
  assert.equal(E.approvedLine('4750-6556', 'local'), 'Approved with fingerprint key 4750-6556, sent from this PC');
  assert.equal(E.approvedLine('4750-6556', ''), 'Approved with fingerprint key 4750-6556');
  assert.equal(E.approvedLine('1234-5678-9012-3456', 'device:Pixel'), 'Approved with fingerprint key 1234-5678-9012-3456, sent from Pixel');
  assert.equal(E.grantLine({ scope: 'admin', by: 'fingerprint key 1234-5678-9012-3456 (device:Pixel)' }), 'Approved with fingerprint key 1234-5678-9012-3456, sent from Pixel');
  assert.equal(D.grantText({ scope: 'admin', by: 'fingerprint key 1234-5678-9012-3456 (device:Pixel)' }), 'with fingerprint key 1234-5678-9012-3456, sent from Pixel');
  assert.equal(E.approvedLine(null, 'local'), '');
  assert.equal(E.grantLine({ scope: 'admin', by: 'fingerprint key 4750-6556 (device:Pixel)' }), 'Approved with fingerprint key 4750-6556, sent from Pixel');
  assert.equal(E.grantLine({ scope: 'workroom', by: 'local' }), '');
  assert.equal(E.outcomeLine(waiting), 'Waiting for your fingerprint on your phone.');
  assert.equal(E.outcomeLine(Object.assign({}, ran, { state: 'running', result: null })), 'Approved with fingerprint key 4750-6556, sent from Pixel. The command is running now.');
  assert.equal(E.outcomeLine(ran), 'Approved with fingerprint key 4750-6556, sent from Pixel. The command ran and finished (exit code 0).');
  assert.equal(E.outcomeLine(Object.assign({}, ran, { result: undefined, exit: 0 })), 'Approved with fingerprint key 4750-6556, sent from Pixel. The command ran and finished (exit code 0).');   // a summary row
  assert.equal(E.outcomeLine(Object.assign({}, ran, { state: 'failed', error: 'the command ended with exit code 1' })),
    'Approved with fingerprint key 4750-6556, sent from Pixel. The command ended with exit code 1.');
  assert.equal(E.outcomeLine(Object.assign({}, waiting, { state: 'denied', error: 'not allowed by device:Pixel' })), 'Not allowed from Pixel, so nothing was run.');
  assert.equal(E.outcomeLine(Object.assign({}, waiting, { state: 'denied', error: 'not allowed by local' })), 'Not allowed from this PC, so nothing was run.');
  assert.equal(E.outcomeLine(Object.assign({}, waiting, { state: 'denied' })), 'Not allowed, so nothing was run.');
  assert.equal(E.outcomeLine(Object.assign({}, waiting, { state: 'expired', error: 'nobody approved it within the time allowed' })), 'Nobody approved it in time, so nothing was run.');
  assert.equal(E.outcomeLine(null), '');
  assert.deepEqual([E.stateInfo('waiting').label, E.stateInfo('denied').label, E.stateInfo('expired').label, E.stateInfo('odd').label, E.stateInfo('').label],
    ['Waiting for your fingerprint', 'Not allowed', 'Expired', 'odd', 'Unknown']);

  // said once when a request that waited here moves on; a task speaks for its own command after that
  assert.equal(E.toastFor('waiting', Object.assign({}, ran, { state: 'running' })), 'Approved with your fingerprint. The administrator command is running.');
  assert.equal(E.toastFor('waiting', Object.assign({}, waiting, { state: 'denied' })), 'The administrator command was not allowed. Nothing was run.');
  assert.equal(E.toastFor('waiting', Object.assign({}, waiting, { state: 'expired' })), 'The administrator command expired before it was approved. Nothing was run.');
  assert.equal(E.toastFor('waiting', waiting), '');
  assert.equal(E.toastFor('', ran), '');
  assert.equal(E.toastFor('running', ran), '');                                                       // it has a task
  assert.equal(E.toastFor('running', Object.assign({}, ran, { task: null })), 'The administrator command has finished.');
  assert.equal(E.toastFor('running', Object.assign({}, ran, { task: null, state: 'failed', error: 'the command ended with exit code 3' })),
    'The administrator command failed: the command ended with exit code 3.');

  const row = E.requestRow(Object.assign({}, ran, { result: undefined, exit: 0 }));
  assert.deepEqual([row.id, row.command, row.label, row.tone, row.task, row.waiting, row.when, row.asked], ['a-1f2e3d4c', 'Restart-Service Spooler', 'Done', 'done', 't-abc123', false, 1795013600, 'for task t-abc123']);
  assert.match(E.requestRow(Object.assign({}, waiting, { task: null })).asked, /^asked outside a task/);
  assert.equal(E.requestRow(waiting).waiting, true);
});

test('Settings: whether it is ready, which script is missing, and what to say about this phone', () => {
  const state = { helper: true, elevated: true, ready: true, why: '', keys: [{ name: 'Pixel', code: '4750-6556', added: 1795013000 }], pending_key: null, waiting: [],
    install: 'D:\\_migration\\RUN-8-INSTALL-DISPATCH-ELEVATION.cmd', enrol: 'D:\\_migration\\RUN-9-ENROL-FINGERPRINT-KEY.cmd', requests: [] };
  assert.deepEqual(E.readiness({ ready: true }, state), { known: true, ready: true, why: '', script: '', unelevated: false });
  assert.deepEqual(E.readiness(null, null), { known: false, ready: false, why: '', script: '', unelevated: false });
  assert.equal(E.readiness({ ready: false }, null).ready, false);
  const noHelper = Object.assign({}, state, { helper: false, elevated: false, ready: false, keys: [],
    why: 'the elevation helper is not running on this PC (it is installed with D:\\_migration\\RUN-8-INSTALL-DISPATCH-ELEVATION.cmd)' });
  assert.deepEqual([E.readiness({ ready: false }, noHelper).ready, E.readiness({ ready: false }, noHelper).script], [false, state.install]);
  const noKey = Object.assign({}, state, { ready: false, keys: [],
    why: 'no fingerprint key is enrolled yet: set one up in the Dispatch app under Fingerprint key, then run D:\\_migration\\RUN-9-ENROL-FINGERPRINT-KEY.cmd at the PC' });
  assert.equal(E.readiness({ ready: false }, noKey).script, state.enrol);
  assert.equal(E.readiness({ ready: false }, Object.assign({}, noKey, { why: 'no fingerprint key is enrolled yet' })).script, state.enrol);   // not named: worked out
  assert.equal(E.readiness({ ready: false }, Object.assign({}, state, { ready: false, elevated: false, why: 'the elevation helper is running without administrator rights' })).script, '');
  assert.equal(E.readiness({ ready: true }, Object.assign({}, state, { elevated: false })).unelevated, true);
  assert.equal(E.sentence('the elevation helper is not running'), 'The elevation helper is not running.');
  assert.equal(E.sentence(''), '');

  const line = (info, keys, pending) => { const l = E.phoneLine(info, keys, pending); return [l.tone, l.text]; };
  assert.deepEqual(line(phoneOk, state.keys, null), ['ok', "This phone's key 4750-6556 is enrolled at this PC, so it can approve administrator commands."]);
  assert.deepEqual(line(phoneOk, [], { name: 'Pixel', code: '4750-6556', at: 1 }), ['wait', "This phone's key 4750-6556 is waiting to be enrolled at the PC."]);
  assert.equal(line(phoneOk, [{ name: 'Old', code: '1111-2222' }], null)[0], 'none');
  const long = { supported: true, why: '', has_key: true, code: '1234-5678-9012-3456' };
  assert.deepEqual(line(long, [{ name: 'Pixel', code: '1234-5678-9012-3456' }], null), ['ok', "This phone's key 1234-5678-9012-3456 is enrolled at this PC, so it can approve administrator commands."]);
  assert.deepEqual(line(long, state.keys, null), ['none', "This phone's key 1234-5678-9012-3456 is not enrolled at this PC yet. Offer it with the button below, then enrol it at the PC."]);
  assert.deepEqual(line({ supported: true, why: '', has_key: false, code: '' }, state.keys, null)[0], 'none');
  assert.deepEqual(line({ supported: false, why: 'Android 8 is too old for this', has_key: false, code: '' }, [], null), ['bad', 'Fingerprint approval is not available on this phone: Android 8 is too old for this.']);
  assert.equal(line(null, [], null)[0], 'unknown');
});

/* ---- the Dispatcher's side (web/dispatch.js) */
test('an admin task is named as one, and nothing about it is ever offered to be allowed on the page', () => {
  assert.equal(D.scopeName('admin'), 'Administrator command');
  assert.equal(D.SCOPE_NAME.admin, 'Administrator command');
  assert.equal(D.scopePhrase('admin', 'this PC, as administrator'), 'administrator command');
  assert.equal(D.execLabel('helper'), 'the elevation helper');
  assert.equal(D.isAdmin(adminPlan), true);
  assert.equal(D.isAdmin({ scope: 'machine' }), false);
  assert.equal(D.isAdmin(null), false);
  // no choice at all: not from the PC, not from a phone, not at any level, not with PC control automatic
  for (const args of [[adminPlan], [adminPlan, 'machine', false, 'auto'], [adminPlan, 'machine', true, 'auto'], [adminPlan, 'workroom', true, 'off']]) assert.deepEqual(D.approvalChoices(...args), []);
  for (const level of [0, 1, 2, 3]) {
    const v = D.consentView(adminTask, { remoteMax: 'machine', isRemote: false, pcControl: 'auto', level, you: 'local' });
    assert.deepEqual([v.tone, v.admin, v.main, v.alts, v.confirm, v.blocked], ['admin', true, null, [], false, ''], 'level ' + level);
    assert.equal(v.title, 'Run this as administrator on this PC?');
    assert.deepEqual(v.rows.find((r) => r[0] === 'Control level'), ['Control level', 'No control level approves this. It always needs your fingerprint.']);
  }
  const v = D.consentView(adminTask, { level: 1, you: 'local' });
  assert.deepEqual(v.rows.map((r) => r[0]), ['What will be done', 'Where', 'Who asked', 'Why', 'Done by', 'Control level']);
  assert.deepEqual(v.rows.find((r) => r[0] === 'Who asked'), ['Who asked', 'You, at the PC · typed']);
  assert.deepEqual(v.rows.find((r) => r[0] === 'Why'), ['Why', 'The print queue is stuck.']);
  assert.match(v.rows.find((r) => r[0] === 'Done by')[1], /^The elevation helper\./);
  assert.match(v.rows.find((r) => r[0] === 'Where')[1], /administrator rights\. It starts in D:\\x$/);
  assert.match(v.lead, /only after you approve it on your phone with your fingerprint/);
  assert.equal(D.consentTone('admin'), 'admin');
  assert.notEqual(D.consentTone('admin'), D.consentTone('machine'));
  // it is asked again as it was: no other scope is offered for the new run
  assert.deepEqual(D.rerunScopes(adminPlan, 'auto'), []);
  // the list of what runs on its own names it when the PC knows of it, and never as running on its own
  const rows = D.autoLines({ level: 3, pc_control: 'auto', auto: { read: true, workroom: true, overwrite: true, machine: true, admin: true }, scopes: ['read', 'workroom', 'overwrite', 'machine', 'admin'] });
  assert.deepEqual(rows[rows.length - 1], { scope: 'admin', name: 'Administrator command', auto: false, off: false, text: 'always needs your fingerprint' });
  assert.equal(D.autoLines({ level: 1, scopes: ['read', 'workroom', 'overwrite', 'machine'] }).some((r) => r.scope === 'admin'), false);   // an older PC
});

test('an admin task waiting: said aloud as needing your fingerprint on your phone, never as something to allow on the screen', () => {
  const said = D.speechFor('approval', adminTask);
  assert.equal(said, 'An administrator command is waiting, to do this: Restart the print spooler service. It needs your fingerprint on your phone.');
  assert.ok(!/allow|on the screen/i.test(said));
  assert.equal(D.spokenFor(adminTask), said);
  // from the list, where only the scope is known
  assert.equal(D.speechFor('approval', { id: 't-abc123', state: 'needs_approval', scope: 'admin', target: 'this PC, as administrator' }),
    'An administrator command is waiting. It needs your fingerprint on your phone.');
  // the others are still answered on the screen
  assert.match(D.speechFor('approval', { plan: { scope: 'workroom', target: 'a workroom copy of wr-demo' } }), /You can allow it or not on the screen\.$/);
  assert.equal(D.transitions({ 't-abc123': 'planning' }, [adminTask], () => true).say[0].kind, 'approval');
});

test('an admin task in the chat and in its panel: what is run, who approved it with which key, and what came of it', () => {
  assert.equal(D.planSentence(adminPlan, null, 'needs_approval'),
    'I want to run one command as administrator on this PC. It runs only after you approve it on your phone with your fingerprint. The plan: Restart the print spooler service');
  assert.equal(D.planSentence(adminPlan, null, 'running'), "I'm running one command as administrator on this PC. The plan: Restart the print spooler service");
  assert.equal(D.planSentence(adminPlan, null, 'done'), 'I ran one command as administrator on this PC. The plan: Restart the print spooler service');
  assert.equal(D.planSentence(adminPlan, null, 'denied'), 'I wanted to run one command as administrator on this PC. The plan: Restart the print spooler service');
  assert.equal(D.planSentence(adminPlan, null, 'failed'), 'I asked to run one command as administrator on this PC. The plan: Restart the print spooler service');

  const grant = { scope: 'admin', target: 'this PC, as administrator', at: 1795013700, by: 'fingerprint key 4750-6556 (device:Pixel)' };
  assert.equal(D.grantText(grant), 'with fingerprint key 4750-6556, sent from Pixel');
  assert.equal(D.grantText({ scope: 'admin', by: 'fingerprint key 4750-6556 (local)' }), 'with fingerprint key 4750-6556, sent from this PC');
  assert.equal(D.grantText({ scope: 'admin' }), 'with your fingerprint');
  assert.equal(D.fingerprintBy('someone'), 'someone');

  const done = Object.assign({}, adminTask, { state: 'done', status: 'Done in 0 s', grant, result: 'Status   Name\n------   ----\nRunning  Spooler', cost_usd: 0.0, turns: null, started: 10, ended: 11 });
  const x = D.exchangeOf(done, 20);
  assert.deepEqual([x.admin, x.ask, x.end.tone, x.end.text, x.end.rerun], [true, false, 'done', done.result, false]);
  assert.deepEqual(D.taskFacts(done), ['took 1 s']);                    // a command has no cost and no turns
  assert.equal(D.exchangeOf(adminTask, 20).ask, true);
  const denied = D.exchangeOf(Object.assign({}, adminTask, { state: 'denied', status: 'Denied by local; nothing was run' }), 20);
  assert.deepEqual([denied.end.tone, denied.end.note, denied.end.rerun], ['denied', 'This was not allowed, so nothing was run.', true]);
  assert.equal(D.exchangeOf({ id: 't-9', state: 'denied', plan: workPlanLike() }, 20).end.note, 'Approval was denied, so nothing ran.');   // other tasks keep their wording
  const expired = D.exchangeOf(Object.assign({}, adminTask, { state: 'failed', error: 'nobody approved it with a fingerprint in time, so nothing was run' }), 20);
  assert.deepEqual([expired.end.tone, expired.end.error, expired.end.rerun], ['failed', 'Nobody approved it with a fingerprint in time, so nothing was run.', true]);
});
function workPlanLike() { return { executor: 'claude', model: 'sonnet', scope: 'workroom', target: 'a workroom copy of wr-demo', project: 'wr-demo' }; }

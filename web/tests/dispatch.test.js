'use strict';
// The Dispatcher tab's pure helpers that the spoken conversation and the voice learning settings rely on.
const test = require('node:test');
const assert = require('node:assert/strict');
const D = require('../dispatch.js');

const reply = { id: 't-1', state: 'done', status: 'Answered', text: 'What is seven times eight?', source: 'voice', created: 100, started: 100, ended: 104,
  cost_usd: null, turns: 1, result: 'Seven times eight is fifty-six. Is there anything else you would like to know?',
  plan: { kind: 'reply', executor: 'dispatcher', scope: 'read', target: '', model: 'ollama:guardian:latest', summary: 'Answered directly' } };
const agent = { id: 't-2', state: 'done', status: 'Finished in 3 turns', text: 'List the tests', source: 'text', created: 100, started: 101, ended: 161, cost_usd: 0.0123, turns: 3,
  result: '**Found 3 test files.**\n- web/tests/talk.test.js\n- web/tests/dispatch.test.js\nSee https://example.com/x for more. ' + 'More detail follows here. '.repeat(30),
  plan: { executor: 'claude', model: 'haiku', scope: 'read', target: '', project: 'codebase-manager', summary: 'List the test files.' } };

test('isDirect and execLabel know the dispatcher as an executor', () => {
  assert.equal(D.isDirect(reply.plan), true);
  assert.equal(D.isDirect({ executor: 'dispatcher' }), true);
  assert.equal(D.isDirect({ kind: 'reply' }), true);
  assert.equal(D.isDirect(agent.plan), false);
  assert.equal(D.isDirect(null), false);
  assert.equal(D.execLabel('dispatcher'), 'Dispatcher');
  assert.equal(D.execLabel('claude'), 'claude');
  assert.equal(D.execLabel(undefined), '');
});

test('a direct reply shows no plan sentence, no cost and no turns', () => {
  assert.equal(D.planSentence(reply.plan, null, 'done'), '');
  assert.deepEqual(D.taskFacts(reply), ['took 4 s']);
  assert.deepEqual(D.taskFacts(agent), ['Cost $0.012', '3 turns', 'took 1 min 0 s']);
  const x = D.exchangeOf(reply, 200);
  assert.equal(x.plan, '');
  assert.equal(x.direct, true);
  assert.equal(x.end.text, reply.result);
  assert.equal(x.end.facts, '');
  assert.equal(x.end.rerun, false);
  assert.equal(x.me.how, 'spoken');
  // from the list alone (no plan yet), the executor is enough
  const partial = D.exchangeOf(D.chatTask({ id: 't-1', state: 'done', status: 'Answered', executor: 'dispatcher', scope: 'read', target: '' }, null), 200);
  assert.equal(partial.plan, '');
  assert.equal(partial.end.note, 'Answered.');
  const empty = D.exchangeOf(Object.assign({}, reply, { result: '' }), 200);
  assert.equal(empty.end.note, 'There was no answer to give.');
  // an agent's task is unchanged
  const y = D.exchangeOf(agent, 200);
  assert.match(y.plan, /^I sent Claude Code \(haiku\) into codebase-manager with read-only access\./);
  assert.equal(y.end.facts, 'Cost $0.012 · 3 turns · took 1 min 0 s');
  assert.equal(D.summaryOf(reply).executor, 'dispatcher');
});

test('shortSpeech keeps the opening sentences and drops marks that should not be read aloud', () => {
  assert.equal(D.shortSpeech('Hello there.', 100), 'Hello there.');
  const s = D.shortSpeech(agent.result, 120);
  assert.ok(s.length <= 120, s);
  assert.ok(s.startsWith('Found 3 test files.'), s);
  assert.ok(!/[*`]|https?:/.test(s), s);
  assert.ok(/[.!?]$/.test(s), 'ends at a sentence end: ' + s);
  const run = D.shortSpeech('word '.repeat(100), 50);
  assert.ok(run.length <= 50 && run.endsWith('…'));
  assert.equal(D.shortSpeech(null, 50), '');
});

test('speechFor: a direct reply is spoken whole, an agent report is shortened', () => {
  assert.equal(D.speechFor('finished', reply), reply.result);
  const a = D.speechFor('finished', agent);
  assert.ok(a.startsWith('Task finished. Found 3 test files.'), a);
  assert.ok(a.length < 300, a);
  assert.equal(D.speechFor('finished', { id: 't', state: 'done', status: 'Finished in 2 turns' }), 'Task finished. Finished in 2 turns');
  assert.equal(D.speechFor('working'), 'Working on it.');
  assert.equal(D.speechFor('goodbye'), 'Goodbye.');
  assert.equal(D.speechFor('accepted', agent), 'Task accepted.');
  assert.equal(D.speechFor('failed', { state: 'failed', error: 'The model did not answer.', plan: { executor: 'claude' } }), 'Task failed. The model did not answer.');
  assert.equal(D.speechFor('failed', { state: 'failed', status: 'No answer', plan: reply.plan }), 'That did not work. No answer');
  assert.equal(D.speechFor('nonsense', reply), '');
});

test('speechFor: approval is asked for aloud and given on the screen', () => {
  const t = { state: 'needs_approval', plan: { executor: 'claude', scope: 'workroom', target: 'a workroom copy of codebase-manager', project: 'codebase-manager',
    summary: 'Add a hello comment at the top of cbm.py' } };
  const s = D.speechFor('approval', t);
  assert.equal(s, 'Your approval is needed for work in a workroom copy of codebase-manager, to do this: Add a hello comment at the top of cbm.py. You can allow it or not on the screen.');
  assert.equal(D.speechFor('approval', { scope: 'machine' }), 'Your approval is needed for control of this PC. You can allow it or not on the screen.');
  assert.equal(D.speechFor('approval', {}), 'Your approval is needed. You can allow it or not on the screen.');
  assert.equal(D.spokenFor(t), s);
  // an overwrite names the folder, not its whole path, and does not read the summary (which holds the path) aloud
  const over = { state: 'needs_approval', plan: { executor: 'manager', model: 'copy', scope: 'overwrite', target: 'D:\\salavage\\wr-demo', room_name: 'wr-demo',
    summary: 'Overwrite D:\\salavage\\wr-demo with the workroom copy: 1 file(s) replaced, 1 added' } };
  assert.equal(D.speechFor('approval', over), 'Your approval is needed for overwriting the original of wr-demo. You can allow it or not on the screen.');
  assert.equal(D.speechFor('approval', { scope: 'overwrite', target: 'D:/x/gauge/' }), 'Your approval is needed for overwriting the original of gauge. You can allow it or not on the screen.');
  // a task from before the scopes were renamed is still named
  assert.equal(D.speechFor('approval', { scope: 'project', target: 'codebase-manager' }), 'Your approval is needed for one project (old). You can allow it or not on the screen.');
  assert.ok(!/approve by voice|say yes/i.test(s));
});

/* ---- scopes, the control level and the consent prompt */
const workPlan = { executor: 'claude', model: 'sonnet', scope: 'workroom', target: 'a workroom copy of wr-demo', project: 'wr-demo', cwd: 'D:\\salavage\\wr-demo',
  summary: 'Add a multiply function to calc.py', reason: 'It changes a file.', router: 'claude:haiku' };
const overPlan = { executor: 'manager', model: 'copy', scope: 'overwrite', target: 'D:\\salavage\\wr-demo', project: 'wr-demo', cwd: 'D:\\salavage\\wr-demo', room: 'r-0a1b2c',
  room_name: 'wr-demo', digest: 'abc', files: { modified: 1, added: 1, conflicts: 1, deleted: 1 }, router: 'asked directly',
  summary: 'Overwrite D:\\salavage\\wr-demo with the workroom copy: 1 file(s) replaced, 1 added', reason: 'Every replaced file is backed up first.',
  prompt: 'modified: calc.py\nadded: tests/test_subtract.py' };
const pcPlan = { executor: 'claude', model: 'sonnet', scope: 'machine', target: 'this PC', project: null, cwd: 'D:\\', summary: 'Restart the print spooler service',
  reason: 'A service of the real PC has to be restarted.' };

test('scopes: the four of today, in order, and the two old ones by name only', () => {
  assert.deepEqual(D.SCOPE_ORDER, ['read', 'workroom', 'overwrite', 'machine']);
  assert.deepEqual(['read', 'workroom', 'overwrite', 'machine'].map(D.scopeName), ['Read only', 'Workroom', 'Overwrite an original', 'Control of this PC']);
  assert.equal(D.scopeName('project'), 'One project (old)');
  assert.equal(D.scopeName('drive'), 'One drive (old)');
  assert.equal(D.scopeName('constructor'), 'constructor');
  assert.equal(D.scopeName(undefined), '');
  assert.ok(D.scopeRank('read') < D.scopeRank('workroom') && D.scopeRank('workroom') < D.scopeRank('overwrite') && D.scopeRank('overwrite') < D.scopeRank('machine'));
  assert.equal(D.scopeRank('project'), -1);
  assert.equal(D.scopeRank('drive'), -1);
  assert.equal(D.oldScope('project') && D.oldScope('drive'), true);
  assert.equal(D.oldScope('workroom'), false);
  assert.equal(D.scopePhrase('read'), 'read only');
  assert.equal(D.scopePhrase('workroom', 'a workroom copy of wr-demo'), 'a workroom copy of wr-demo');
  assert.equal(D.scopePhrase('workroom'), 'a workroom copy');
  assert.equal(D.scopePhrase('overwrite', 'D:\\salavage\\wr-demo'), 'overwrite D:\\salavage\\wr-demo');
  assert.equal(D.scopePhrase('machine', 'this PC'), 'control of this PC');
  assert.equal(D.scopePhrase('project', 'gauge'), 'one project (old)');
  assert.equal(D.scopePhrase('drive', 'D:'), 'one drive (old)');
  assert.equal(D.scopePhrase(''), '');
  assert.equal(D.folderName('D:\\salavage\\wr-demo'), 'wr-demo');
  assert.equal(D.folderName('D:/a/b/'), 'b');
  assert.equal(D.folderName(null), '');
});

test('approvalChoices: what was asked for, or something narrower, never more', () => {
  const scopes = (plan, ...rest) => D.approvalChoices(plan, ...rest).map((c) => c.scope);
  assert.deepEqual(scopes(workPlan), ['workroom', 'read']);
  assert.deepEqual(scopes(pcPlan, 'overwrite', false, 'ask'), ['machine', 'workroom', 'read']);
  assert.deepEqual(scopes(overPlan), ['overwrite']);                        // allowed as it is, or not at all
  assert.deepEqual(scopes({ scope: 'read' }), []);                          // reading never asks
  assert.deepEqual(scopes({ scope: 'project', target: 'gauge' }), []);      // an old scope: nothing is offered
  assert.deepEqual(scopes({ scope: 'drive', target: 'D:' }), []);
  assert.deepEqual(scopes(null), []);
  assert.deepEqual(D.narrowerScopes('overwrite'), []);
  const [main, alt] = D.approvalChoices(workPlan, 'overwrite', false, 'off');
  assert.deepEqual([main.requested, main.narrower, main.disabled, main.label], [true, false, false, 'Allow the workroom']);
  assert.deepEqual([alt.requested, alt.narrower, alt.disabled, alt.label], [false, true, false, 'Read only instead']);
  assert.match(main.allows, /copy/);
  assert.equal(D.approvalChoices(pcPlan, 'machine', false, 'ask')[1].label, 'Workroom only instead');
});

test('approvalChoices: a phone is held to the scope set at the PC, and control of the PC to its switch', () => {
  const onPhone = D.approvalChoices(overPlan, 'workroom', true, 'off');
  assert.equal(onPhone[0].disabled, true);
  assert.equal(onPhone[0].atPc, true);
  assert.match(onPhone[0].why, /has to be approved at the PC/);
  assert.match(onPhone[0].why, /workroom/);
  assert.equal(D.approvalChoices(overPlan, 'overwrite', true, 'off')[0].disabled, false);
  assert.equal(D.approvalChoices(overPlan, 'workroom', false, 'off')[0].disabled, false);   // the limit is for phones only
  const pc = D.approvalChoices(pcPlan, 'overwrite', true, 'ask');
  assert.deepEqual(pc.map((c) => [c.scope, c.disabled]), [['machine', true], ['workroom', false], ['read', false]]);
  assert.deepEqual(D.approvalChoices(pcPlan, 'machine', true, 'ask').map((c) => c.disabled), [false, false, false]);
  const off = D.approvalChoices(pcPlan, 'machine', false, 'off');
  assert.equal(off[0].disabled, true);
  assert.equal(off[0].atPc, false);
  assert.match(off[0].why, /switched off/);
  assert.equal(off[1].disabled, false);
  // a phone whose limit is not known yet is not blocked here: the PC refuses what it must
  assert.equal(D.approvalChoices(overPlan, '', true, 'off')[0].disabled, false);
});

test('control level: its name, the chip and what runs on its own', () => {
  const levels = [{ level: 0, name: 'Review everything', text: 'Zero.' }, { level: 1, name: 'Workroom', text: 'One.' }, { level: 2, name: 'Trusted', text: 'Two.' },
    { level: 3, name: 'Full control', text: 'Three.' }];
  assert.deepEqual(D.levelInfo(1, levels), { level: 1, name: 'Workroom', text: 'One.' });
  assert.deepEqual(D.levelInfo(2, null), { level: 2, name: 'Trusted', text: '' });     // the names are known before the settings are read
  assert.deepEqual(D.levelInfo(7, levels), { level: null, name: '', text: '' });
  assert.deepEqual(D.levelInfo('1', levels), { level: null, name: '', text: '' });
  assert.deepEqual(D.levelInfo(true, levels), { level: null, name: '', text: '' });
  assert.deepEqual(D.LEVEL_NAMES, ['Review everything', 'Workroom', 'Trusted', 'Full control']);
  assert.deepEqual([D.levelChip(1, levels, 'off').text, D.levelChip(1, levels, 'off').tone], ['Level 1 · Workroom', 'calm']);
  assert.deepEqual([D.levelChip(0, null, 'off').text, D.levelChip(0, null, 'off').tone], ['Level 0 · Review everything', 'calm']);
  assert.deepEqual([D.levelChip(2, levels, 'off').text, D.levelChip(2, levels, 'off').tone], ['Level 2 · Trusted', 'mid']);
  assert.deepEqual([D.levelChip(2, levels, 'ask').text, D.levelChip(2, levels, 'ask').tone], ['Level 2 · Trusted · PC control asks', 'mid']);
  assert.deepEqual([D.levelChip(3, levels, 'auto').text, D.levelChip(3, levels, 'auto').tone], ['Level 3 · Full control · PC control automatic', 'high']);
  assert.equal(D.levelChip(3, levels, 'off').tone, 'high');
  assert.equal(D.levelChip(null, levels, 'off').text, '');
  assert.deepEqual(D.PC_LABEL, { off: 'Off', ask: 'Ask me each time', auto: 'Automatic' });
  const s1 = { level: 1, pc_control: 'off', auto: { read: true, workroom: true, overwrite: false, machine: false }, scopes: ['read', 'workroom', 'overwrite', 'machine'] };
  assert.deepEqual(D.autoLines(s1).map((r) => [r.name, r.text]), [['Read only', 'runs on its own'], ['Workroom', 'runs on its own'],
    ['Overwrite an original', 'waits for you'], ['Control of this PC', 'switched off']]);
  const s3 = { level: 3, pc_control: 'auto', auto: { read: true, workroom: true, overwrite: true, machine: true }, scopes: s1.scopes };
  assert.deepEqual(D.autoLines(s3).map((r) => r.text), ['runs on its own', 'runs on its own', 'runs on its own', 'runs on its own']);
  assert.deepEqual(D.autoLines(Object.assign({}, s3, { pc_control: 'ask', auto: Object.assign({}, s3.auto, { machine: false }) })).map((r) => r.text)[3], 'waits for you');
  assert.deepEqual(D.autoLines({ auto: { machine: true }, pc_control: 'off' }).map((r) => [r.scope, r.auto])[3], ['machine', false]);  // off wins
  assert.deepEqual(D.autoLines(null).map((r) => r.text), ['runs on its own', 'waits for you', 'waits for you', 'switched off']);   // reading never waits
  // level 3 and automatic control of the PC are asked about once more; nothing else is
  assert.deepEqual([[1, 3], [2, 3], [3, 3], [1, 2], [3, 0], [0, 1]].map(([a, b]) => D.levelNeedsConfirm(a, b)), [true, true, false, false, false, false]);
  assert.deepEqual([['off', 'auto'], ['ask', 'auto'], ['auto', 'auto'], ['off', 'ask'], ['auto', 'off']].map(([a, b]) => D.pcNeedsConfirm(a, b)), [true, true, false, false, false]);
  // from a phone every step up is asked about, and no step down is
  assert.deepEqual([[1, 3], [1, 2], [0, 1], [2, 3], [3, 3], [2, 2], [3, 0], [2, 1]].map(([a, b]) => D.levelNeedsConfirm(a, b, true)), [true, true, true, true, false, false, false, false]);
  assert.deepEqual([1, 2, 3].map((n) => typeof D.LEVEL_ASK[n]), ['string', 'string', 'string']);
  // the PC always changes the level; a phone only when the PC says its route may (Tailscale)
  assert.deepEqual([[false, null], [false, { level_can_change: false }], [true, { level_can_change: true }], [true, { level_can_change: false }], [true, {}], [true, null], [true, { level_can_change: 'yes' }]]
    .map(([remote, s]) => D.levelEditable(remote, s)), [true, true, true, false, false, false, false]);
});

test('the consent prompt takes the waiting tasks one at a time, the longest-waiting first', () => {
  const live = [{ id: 't-4', state: 'needs_approval' }, { id: 't-3', state: 'running' }, { id: 't-2', state: 'needs_approval' }, { id: 't-1', state: 'needs_approval' }];
  assert.deepEqual(D.consentQueue(live, null), ['t-1', 't-2', 't-4']);
  assert.deepEqual(D.consentQueue(live, new Set(['t-1'])), ['t-2', 't-4']);              // "Decide later" sets one aside
  assert.deepEqual(D.consentQueue(live, new Set(['t-1', 't-2', 't-4'])), []);
  assert.deepEqual(D.consentQueue(null, null), []);
  assert.equal(D.consentPick(['t-1', 't-2'], ''), 't-1');
  assert.equal(D.consentPick(['t-1', 't-2'], 't-2'), 't-2');                             // the one on screen stays while it still waits
  assert.equal(D.consentPick(['t-2'], 't-1'), 't-2');                                    // decided: the next one comes up
  assert.equal(D.consentPick([], 't-1'), '');
  assert.equal(D.consentPick(null, ''), '');
});

test('consentView: the question, where, who asked, and the choices, by what is asked', () => {
  const ctx = { remoteMax: 'overwrite', isRemote: false, pcControl: 'ask', level: 0, levels: null, you: 'local' };
  const rows = (v) => Object.fromEntries(v.rows);
  const w = D.consentView({ id: 't-1', text: 'add multiply', source: 'voice', actor: 'local', plan: workPlan }, ctx);
  assert.equal(w.title, 'Allow the Dispatcher to work in a workroom copy of wr-demo?');
  assert.equal(w.tone, 'workroom');
  assert.equal(w.lead, 'An agent works on a copy of wr-demo, in a room of its own, and runs commands sealed there. Your original is not touched.');
  assert.match(w.lead, /original is not touched/);
  assert.equal(rows(w)['What will be done'], 'Add a multiply function to calc.py');
  assert.match(rows(w).Where, /workroom copy of wr-demo.*D:\\salavage\\wr-demo/);
  assert.equal(rows(w)['Who asked'], 'You, at the PC · spoken');
  assert.equal(rows(w).Why, 'It changes a file.');
  assert.equal(rows(w)['Done by'], 'Claude Code (sonnet)');
  assert.equal(rows(w)['Control level'], 'Level 0 · Review everything. At this level it waits for you.');
  assert.deepEqual([w.main.scope, w.alts.map((a) => a.label), w.confirm, w.blocked, w.old], ['workroom', ['Read only instead'], false, '', false]);

  const o = D.consentView({ id: 't-2', text: 'Overwrite the original of wr-demo with the workroom copy', source: 'text', actor: 'local', plan: overPlan }, Object.assign({}, ctx, { level: 1 }));
  assert.equal(o.title, 'Allow the Dispatcher to overwrite files in D:\\salavage\\wr-demo?');
  assert.equal(o.tone, 'overwrite');
  assert.equal(rows(o).Where, 'D:\\salavage\\wr-demo (from the room "wr-demo")');
  assert.equal(rows(o)['Who asked'], 'You, at the PC · with the Overwrite button in the Workroom');
  assert.equal(rows(o)['Done by'], 'The manager itself. No agent and no model.');
  assert.deepEqual([o.main.scope, o.alts, o.confirm], ['overwrite', [], false]);   // allow or not: nothing in between

  const m = D.consentView({ id: 't-3', text: 'restart the print spooler service', source: 'text', actor: 'device:Pixel', plan: pcPlan }, Object.assign({}, ctx, { level: 2 }));
  assert.equal(m.title, 'Allow the Dispatcher to control this PC?');
  assert.equal(m.tone, 'machine');
  assert.equal(m.confirm, true);                                                   // asked twice
  assert.equal(rows(m)['Who asked'], 'Asked from Pixel · typed');
  assert.match(rows(m).Where, /^This PC itself, not a copy/);
  assert.deepEqual(m.alts.map((a) => a.label), ['Workroom only instead', 'Read only instead']);

  // on a phone, above what a phone may approve: no Allow, the reason, and the narrower choices that are within the limit
  const phone = D.consentView({ id: 't-3', actor: 'device:Pixel', plan: pcPlan }, { remoteMax: 'workroom', isRemote: true, pcControl: 'ask', level: 2, you: 'device:Pixel' });
  assert.equal(phone.atPc, true);
  assert.match(phone.blocked, /has to be approved at the PC/);
  assert.deepEqual(phone.alts.map((a) => [a.scope, a.disabled]), [['workroom', false], ['read', false]]);
  assert.equal(rows(phone)['Who asked'], 'You, from this device · typed');
  const phoneOver = D.consentView({ id: 't-2', actor: 'local', plan: overPlan }, { remoteMax: 'workroom', isRemote: true, pcControl: 'off', level: 1, you: 'device:Pixel' });
  assert.equal(phoneOver.atPc, true);
  assert.equal(rows(phoneOver)['Who asked'], 'Asked at the PC · with the Overwrite button in the Workroom');
  // the level would have let it run, but it came from a phone and asks for more than a phone may approve
  const held = D.consentView({ id: 't-2', actor: 'device:Pixel', plan: Object.assign({}, overPlan, { router: 'claude:haiku' }) },
    { remoteMax: 'workroom', isRemote: false, pcControl: 'off', level: 2, you: 'local' });
  assert.match(rows(held)['Control level'], /^Level 2 · Trusted\. It was sent from a phone/);
  assert.equal(held.blocked, '');
  // the level was raised after the task was planned: it still waits, and the line does not claim otherwise
  assert.equal(rows(D.consentView({ id: 't-1', actor: 'local', plan: workPlan }, Object.assign({}, ctx, { level: 1 })))['Control level'],
    'Level 1 · Workroom. It was planned while a stricter setting was in force, so it still waits for you.');
  assert.match(D.consentView({ id: 't-1', actor: 'local', plan: Object.assign({}, workPlan, { project: null, target: 'a scratch room' }) }, ctx).lead, /empty room of its own/);

  // control of the PC was switched off after the task was planned
  assert.match(D.consentView({ id: 't-3', plan: pcPlan }, Object.assign({}, ctx, { pcControl: 'off' })).blocked, /switched off/);
  // a task from before the scopes were renamed: named, with nothing to allow
  const old = D.consentView({ id: 't-0', text: 'x', plan: { scope: 'project', target: 'gauge', executor: 'claude', summary: 'Change a file' } }, ctx);
  assert.deepEqual([old.old, old.main, old.alts, old.tone], [true, null, [], 'other']);
  assert.match(old.lead, /One project/);
  assert.match(old.title, /no longer given/);
  for (const v of [w, o, m, phone, old]) for (const [, text] of v.rows) assert.ok(!/undefined|null|\b(he|his|him)\b/.test(text), text);
  assert.equal(D.consentTitle(null), 'Allow the Dispatcher to go ahead with this task?');
  assert.deepEqual(['workroom', 'overwrite', 'machine', 'read', 'project', undefined].map(D.consentTone), ['workroom', 'overwrite', 'machine', 'other', 'other', 'other']);
});

test('an overwrite is the work of the manager: no agent, no model, no cost', () => {
  assert.equal(D.byManager(overPlan), true);
  assert.equal(D.byManager(workPlan), false);
  assert.equal(D.byManager(null), false);
  assert.equal(D.execLabel('manager'), 'the manager');
  const done = { id: 't-9', state: 'done', text: 'Overwrite the original of wr-demo with the workroom copy', plan: overPlan, started: 10, ended: 12, cost_usd: 0, turns: null,
    result: 'Copied 2 file(s).', grant: { scope: 'overwrite', target: overPlan.target, by: 'local', at: 9 } };
  assert.deepEqual(D.taskFacts(done), ['took 2 s']);
  assert.equal(D.planSentence(overPlan, done.grant, 'done'),
    'I copied what changed in the workroom copy of wr-demo over D:\\salavage\\wr-demo. The plan: ' + overPlan.summary);
  assert.match(D.planSentence(overPlan, null, 'needs_approval'), /^I want to copy what changed in the workroom copy of wr-demo over /);
  assert.match(D.planSentence(overPlan, null, 'failed'), /^I tried to copy /);
  assert.ok(!/copy\)|manager \(/.test(D.planSentence(overPlan, null, 'running')));   // the model "copy" is never shown
  const x = D.exchangeOf(done, 100);
  assert.equal(x.end.facts, 'took 2 s');
  assert.deepEqual(D.rerunScopes(overPlan, 'ask'), []);                             // asked again as it was
  assert.deepEqual(D.rerunScopes(workPlan, 'off'), ['read', 'workroom']);
  assert.deepEqual(D.rerunScopes(workPlan, 'ask'), ['read', 'workroom', 'machine']);
  assert.deepEqual(D.rerunScopes(null, undefined), ['read', 'workroom']);
});

test('planSentence and grantText speak of the workroom and of who approved', () => {
  assert.equal(D.planSentence(workPlan, null, 'needs_approval'), 'I want to send Claude Code (sonnet) to work in a workroom copy of wr-demo. The plan: Add a multiply function to calc.py');
  assert.match(D.planSentence(Object.assign({}, workPlan, { project: null, target: 'a scratch room' }), null, 'running'), /^I'm sending Claude Code \(sonnet\) to work in a scratch room\./);
  // approved for less than was asked: the grant decides what is said
  assert.match(D.planSentence(workPlan, { scope: 'read', target: 'wr-demo' }, 'done'), /^I sent Claude Code \(sonnet\) into wr-demo with read-only access\./);
  assert.match(D.planSentence(pcPlan, null, 'needs_approval'), /^I want to send Claude Code \(sonnet\) with control of this PC\./);
  assert.match(D.planSentence({ executor: 'claude', scope: 'project', target: 'gauge', project: 'gauge' }, null, 'done'), /with access to change files in that project\.$/);
  assert.equal(D.grantText({ scope: 'workroom', target: 'a workroom copy of wr-demo', by: 'control level 1', at: 5, auto: true }), 'a workroom copy of wr-demo, automatically by control level 1');
  assert.equal(D.grantText({ scope: 'overwrite', target: 'D:\\x', by: 'local', at: 5 }), 'overwrite D:\\x, at the PC');
  assert.equal(D.grantText({ scope: 'workroom', target: 'a scratch room', by: 'device:Pixel', at: 5 }), 'a scratch room, from Pixel');
  assert.equal(D.grantText(null), '');
});

test('exchangeOf hands on the room a task worked in, once the task has ended', () => {
  const room = { id: 'r-0a1b2c', name: 'wr-demo', source: 'D:\\salavage\\wr-demo', work: 'D:\\w\\wr-demo', counts: { added: 1, modified: 2, deleted: 0 }, conflicts: 0 };
  const base = { id: 't-5', text: 'add multiply', source: 'text', created: 1, plan: workPlan, room };
  assert.deepEqual(D.exchangeOf(Object.assign({}, base, { state: 'done', result: 'Done.' }), 9).room, room);
  assert.deepEqual(D.exchangeOf(Object.assign({}, base, { state: 'failed', error: 'x' }), 9).room, room);
  assert.equal(D.exchangeOf(Object.assign({}, base, { state: 'running' }), 9).room, null);
  assert.equal(D.exchangeOf(Object.assign({}, base, { state: 'done', room: null }), 9).room, null);
  assert.equal(D.exchangeOf(reply, 200).room, null);
});

test('spokenFor follows the state and says nothing while a task is still going', () => {
  assert.equal(D.spokenFor(reply), reply.result);
  for (const state of ['planning', 'queued', 'running']) assert.equal(D.spokenFor({ state }), '');
  assert.equal(D.spokenFor({ state: 'denied' }), 'That was denied, so nothing ran.');
  assert.equal(D.spokenFor({ state: 'cancelled' }), 'That was cancelled.');
  assert.equal(D.spokenFor(null), '');
});

test('transitions: what is said aloud as tasks move on', () => {
  const mine = () => true;
  const first = D.transitions(null, [{ id: 'a', state: 'planning' }], mine);
  assert.deepEqual(first.say, []);                         // the first poll only records
  let r = D.transitions(first.next, [{ id: 'a', state: 'running' }, { id: 'b', state: 'done' }, { id: 'c', state: 'planning' }], mine);
  assert.deepEqual(r.say.map((s) => [s.kind, s.task.id]), [['accepted', 'a'], ['finished', 'b']]);
  r = D.transitions(r.next, [{ id: 'a', state: 'needs_approval' }, { id: 'b', state: 'done' }, { id: 'c', state: 'done' }], mine);
  assert.deepEqual(r.say.map((s) => [s.kind, s.task.id]), [['approval', 'a'], ['finished', 'c']]); // a reply goes straight to finished
  r = D.transitions(r.next, [{ id: 'a', state: 'queued' }], mine);
  assert.deepEqual(r.say, []);                             // approved on the screen: nothing to announce
  r = D.transitions(r.next, [{ id: 'a', state: 'running' }], mine);
  assert.deepEqual(r.say, []);
  r = D.transitions(r.next, [{ id: 'a', state: 'failed' }], mine);
  assert.deepEqual(r.say.map((s) => s.kind), ['failed']);
  assert.deepEqual(D.transitions({ a: 'planning' }, [{ id: 'a', state: 'done' }], () => false).say, []); // somebody else's task
});

test('isClosing: only a closing phrase said on its own ends the conversation', () => {
  for (const yes of ['Stop listening.', 'goodbye', 'Good bye!', 'Bye bye', "That's all.", 'Thats all', 'That is all for now', 'Thanks, that is all for now.',
    'End conversation', 'OK, end the conversation', 'Okay goodbye BMO', "that’s all, thank you", 'No thanks, that will be all.']) {
    assert.equal(D.isClosing(yes), true, yes);
  }
  for (const no of ['', 'Hello', 'Say goodbye to the old config file', 'Stop listening to port 8099 and restart it', 'Is that all the tests?',
    'What is nine times six?', 'by the way', 'approve', 'yes']) {
    assert.equal(D.isClosing(no), false, no);
  }
});

test('voiceGroups sorts the voices by language and name', () => {
  const g = D.voiceGroups(['af_sky', 'bm_george', 'af_alloy', 'bf_emma', 'zm_yunxi', 'jf_alpha', 'custom', '', null]);
  assert.deepEqual(g.map((x) => x.label), ['British English', 'American English', 'Chinese', 'Japanese', 'Other voices']);
  assert.deepEqual(g[0].voices, [{ id: 'bf_emma', name: 'Emma (female)' }, { id: 'bm_george', name: 'George (male)' }]);
  assert.deepEqual(g[1].voices.map((v) => v.id), ['af_alloy', 'af_sky']);
  assert.deepEqual(g[4].voices, [{ id: 'custom', name: 'custom' }]);
  assert.deepEqual(D.voiceGroups(null), []);
  assert.equal(D.voiceName('am_santa'), 'Santa (male)');
});

test('unsure marks recordings the recogniser doubted', () => {
  assert.equal(D.unsure({ logprob: -0.61, no_speech: 0 }), true);
  assert.equal(D.unsure({ logprob: -0.1, no_speech: 0.41 }), true);
  assert.equal(D.unsure({ logprob: -0.6, no_speech: 0.4 }), false);
  assert.equal(D.unsure({ logprob: null, no_speech: null }), false);
  assert.equal(D.unsure(null), false);
});

test('profileLines puts the measurements in plain words and never prints a missing value', () => {
  const full = { pace: { wpm: 160, articulation_wpm: 174 }, pauses: { median_ms: 220, p95_ms: 400 }, level: { speech_db: -20.2, noise_db: -67.6, snr_db: 47.3, clipped_pct: 0 },
    pitch: { median_hz: 143, low_hz: 122, high_hz: 170 }, recogniser: { mean_logprob: -0.08, low_confidence_pct: 0, corrected_pct: 25 } };
  const rows = D.profileLines(full);
  assert.deepEqual(rows.map((r) => r[0]), ['Pace', 'Pauses', 'Loudness and background', 'Pitch', 'How sure the recogniser was']);
  assert.equal(rows[0][1], 'About 160 words a minute, or 174 when the pauses are left out.');
  assert.equal(rows[1][1], 'A pause inside a sentence usually lasts about 220 ms, and the long ones about 400 ms.');
  assert.equal(rows[2][1], 'Your voice comes in at -20 dB and the room at -68 dB: 47 dB apart, which is clear.');
  assert.equal(rows[3][1], 'Around 143 Hz, moving between 122 and 170 Hz.');
  assert.equal(rows[4][1], 'It was sure about every recording. 25% needed their words corrected.');
  assert.deepEqual(D.profileLines(null), []);
  assert.deepEqual(D.profileLines({}), []);
  const part = D.profileLines({ pace: { wpm: 120 }, level: { speech_db: -38, snr_db: 9, clipped_pct: 2.5 }, recogniser: { low_confidence_pct: 40 } });
  assert.deepEqual(part, [['Pace', 'About 120 words a minute.'],
    ['Loudness and background', 'Your voice comes in at -38 dB, 9 dB above the background, which is noisy. 2.5% of the sound was too loud for the microphone.'],
    ['How sure the recogniser was', 'It was unsure about 40% of the recordings.']]);
  for (const [, text] of rows.concat(part)) assert.ok(!/undefined|null|NaN/.test(text), text);
});

/* ---- the persona: its name, what is said for a task, the face on the glob, ratings, settings and the pack */
const sent = { id: 't-3', state: 'planning', status: 'Planning', text: 'Look at the gauge firmware', source: 'voice', created: 300, plan: null,
  say: "Right, I'll get someone to look at the gauge firmware.", spoken: null, mood: 'focused', chat: null };
const told = Object.assign({}, agent, { say: sent.say, spoken: 'Three test files turned up, and nothing was changed.', mood: 'proud', chat: 'c-0000aaaa' });
const answered = Object.assign({}, reply, { mood: 'happy', chat: 'c-0000bbbb', say: null, spoken: null });

test('the persona gives its name to the one who answers; the fallback is Dispatcher', () => {
  assert.equal(D.personaName({ persona: { name: 'Dispatch', greet: true } }), 'Dispatch');
  assert.equal(D.personaName({ persona: { name: '  ' } }), 'Dispatcher');
  assert.equal(D.personaName({}), 'Dispatcher');
  assert.equal(D.personaName(null), 'Dispatcher');
  assert.equal(D.execLabel('dispatcher', 'Biscuit'), 'Biscuit');
  assert.equal(D.execLabel('dispatcher', ''), 'Dispatcher');
  assert.equal(D.execLabel('claude', 'Biscuit'), 'claude');
});

test('the acknowledgement replaces the stock sentence, and is never said with it', () => {
  assert.equal(D.ackSpeech(sent), sent.say);
  assert.equal(D.ackSpeech(sent, 'accepted'), sent.say);
  assert.equal(D.ackSpeech({ id: 't', state: 'running', say: null }), 'Working on it.');
  assert.equal(D.ackSpeech({ id: 't', state: 'running' }, 'accepted'), 'Task accepted.');
  assert.equal(D.ackSpeech(null), 'Working on it.');
  assert.equal(D.spokenFor(sent), '');                       // nothing else is said while it is still going
  const x = D.exchangeOf(sent, 400);
  assert.equal(x.say, sent.say);
  assert.equal(x.mood, 'focused');
  assert.equal(x.live, D.PLANNING_LINE);
  assert.equal(D.exchangeOf(agent, 200).say, '');
});

test('an agent report is spoken in the words of the persona when it has them', () => {
  assert.equal(D.speechFor('finished', told), told.spoken);
  assert.equal(D.spokenFor(told), told.spoken);
  assert.ok(D.speechFor('finished', agent).startsWith('Task finished.'));   // none: the cut report, as before
  assert.equal(D.speechFor('finished', answered), reply.result);            // a direct reply is still its own words
  const x = D.exchangeOf(told, 200);
  assert.equal(x.end.spoken, told.spoken);
  assert.equal(x.end.text, agent.result);                    // the written report stays reachable
  assert.equal(x.end.chat, 'c-0000aaaa');
  assert.equal(x.end.persona, true);
  assert.equal(x.end.note, '');
  assert.equal(x.mood, 'proud');
  const y = D.exchangeOf(answered, 200);
  assert.deepEqual([y.end.spoken, y.end.chat, y.end.persona, y.mood], ['', 'c-0000bbbb', true, 'happy']);
  const z = D.exchangeOf(agent, 200);
  assert.deepEqual([z.end.spoken, z.end.chat, z.end.persona, z.mood], ['', '', false, '']);
  // approval is unchanged: asked for aloud, given on the screen
  assert.match(D.spokenFor(Object.assign({}, told, { state: 'needs_approval', spoken: null })), /^Your approval is needed/);
});

test('rateId: only a line the persona really said can be rated', () => {
  assert.equal(D.rateId(answered), 'c-0000bbbb');
  assert.equal(D.rateId(told), 'c-0000aaaa');
  assert.equal(D.rateId(Object.assign({}, told, { spoken: null })), '');     // a report it did not put in its own words
  assert.equal(D.rateId(Object.assign({}, answered, { chat: null })), '');
  assert.equal(D.rateId(Object.assign({}, sent, { chat: 'c-1' })), '');      // not finished
  assert.equal(D.rateId(null), '');
});

test('mood: the face follows the line shown, livelier when happy and calmer when sad', () => {
  assert.equal(D.lineMood(sent), 'focused');
  assert.equal(D.lineMood(told), 'proud');
  assert.equal(D.lineMood(answered), 'happy');
  assert.equal(D.lineMood(Object.assign({}, told, { spoken: null })), '');
  assert.equal(D.lineMood(Object.assign({}, sent, { state: 'needs_approval' })), '');
  assert.equal(D.lineMood(Object.assign({}, sent, { say: null })), '');
  assert.equal(D.lineMood(null), '');
  for (const lively of ['happy', 'laughing', 'excited']) assert.ok(D.moodEnergy(lively) > D.moodEnergy('content'), lively);
  for (const calm of ['sad', 'worried']) assert.ok(D.moodEnergy(calm) < D.moodEnergy('content'), calm);
  for (const m of ['content', 'happy', 'laughing', 'excited', 'curious', 'proud', 'surprised', 'wink', 'love', 'focused', 'skeptical', 'confused', 'worried', 'sad']) {
    const e = D.moodEnergy(m);
    assert.ok(e > 0 && e <= 1, m);
  }
  assert.equal(D.moodEnergy('grumpy', 0.7), 0.7);
  assert.equal(D.moodEnergy('grumpy'), 0.5);
  assert.deepEqual(D.moodLook('curious', { caption: 'speaking', energy: 0.7 }, true, 0), { caption: 'curious', energy: D.MOOD_ENERGY.curious, level: 0, speaking: true });
  assert.deepEqual(D.moodLook('grumpy', { caption: 'speaking', energy: 0.7 }, true), { caption: 'speaking', energy: 0.7, level: 0, speaking: true });
  assert.equal(D.moodLook('', null).caption, '');
  assert.equal(D.lingerMs(''), 3000);
  assert.equal(D.lingerMs('x'.repeat(100)), 7000);
  assert.equal(D.lingerMs('x'.repeat(5000)), 12000);
});

test('within: a greeting that is late, or fails, is not waited for', async () => {
  assert.deepEqual(await D.within(Promise.resolve({ text: 'Morning!' }), 50), { text: 'Morning!' });
  assert.equal(await D.within(new Promise((done) => setTimeout(() => done({ text: 'late' }), 80)), 10), null);
  assert.equal(await D.within(Promise.reject(new Error('down')), 50), null);
  assert.equal(await D.within(Promise.resolve(undefined), 50), null);
});

test('isClosing also takes the name of the persona after the closing words', () => {
  assert.equal(D.isClosing('Goodbye Dispatch', 'Dispatch'), true);
  assert.equal(D.isClosing("That's all, thanks Mr. Biscuit.", 'Mr. Biscuit'), true);
  assert.equal(D.isClosing('Goodbye Dispatch'), false);
  assert.equal(D.isClosing('Dispatch, what is nine times six?', 'Dispatch'), false);
  assert.equal(D.isClosing('goodbye dispatcher', 'Dispatch'), true);
  assert.equal(D.isClosing('goodbye', ''), true);
});

test('rating a line: the toggles, and what the "Not like that" form sends', () => {
  assert.deepEqual(D.rateOf(null), { good: false, bad: false, better: '', lesson: '' });
  assert.deepEqual(D.rateOf({ rating: 'bad', better: 'Say less.', lesson: null }), { good: false, bad: true, better: 'Say less.', lesson: '' });
  assert.deepEqual(D.goodBody('c-1', { rating: null }), { id: 'c-1', rating: 'good' });
  assert.deepEqual(D.goodBody('c-1', { rating: 'bad' }), { id: 'c-1', rating: 'good' });
  assert.deepEqual(D.goodBody('c-1', { rating: 'good' }), { id: 'c-1', rating: null });   // tapped again: taken back
  assert.deepEqual(D.goodBody('c-1', undefined), { id: 'c-1', rating: 'good' });
  // both fields are optional
  assert.deepEqual(D.feedbackBody('c-1', { rating: null }, { better: '', lesson: '' }), { id: 'c-1', rating: 'bad' });
  assert.deepEqual(D.feedbackBody('c-1', { rating: 'good' }, { better: '  Shorter.  ', lesson: ' Never   read paths aloud. ' }),
    { id: 'c-1', rating: 'bad', better: 'Shorter.', lesson: 'Never read paths aloud.' });
  // opened again: only what changed is sent, a rule is not added twice, an emptied correction is cleared
  const was = { rating: 'bad', better: 'Shorter.', lesson: 'Never read paths aloud.' };
  assert.deepEqual(D.feedbackBody('c-1', was, { better: 'Shorter.', lesson: 'Never read paths aloud.' }), { id: 'c-1', rating: 'bad' });
  assert.deepEqual(D.feedbackBody('c-1', was, { better: '', lesson: '' }), { id: 'c-1', rating: 'bad', better: '' });
  assert.equal(D.feedbackBody('c-1', null, { lesson: 'x'.repeat(300) }).lesson.length, 240);
  assert.equal(D.feedbackNote({ rule_added: true }), 'Noted, and added to its rules.');
  assert.equal(D.feedbackNote({ rule_added: false }), 'Noted.');
  assert.equal(D.feedbackNote(null), 'Noted.');
});

test('linesByTask finds the line that answered each task; lineView shows a correction as one', () => {
  const lines = [
    { id: 'c-4', t: 40, kind: 'report', task: 't-2', reply: 'Done.', rating: 'good' },
    { id: 'c-3', t: 30, kind: 'ack', task: 't-2', reply: 'On it.' },
    { id: 'c-2', t: 20, kind: 'reply', task: 't-1', user: 'Hi', reply: 'Hello there, you.', better: 'Hello.', lesson: 'Be brief.', rating: 'bad', mood: 'happy', source: 'voice' },
    { id: 'c-1', t: 10, kind: 'greet', task: null, reply: 'Morning!' }];
  const by = D.linesByTask(lines);
  assert.deepEqual([...by.keys()].sort(), ['t-1', 't-2']);
  assert.equal(by.get('t-2').id, 'c-4');                     // the report, not the acknowledgement
  assert.equal(D.linesByTask(null).size, 0);
  const v = D.lineView(lines[2], 20);
  assert.deepEqual([v.you, v.text, v.corrected, v.original, v.lesson], ['Hi', 'Hello.', true, 'Hello there, you.', 'Be brief.']);
  assert.match(v.meta, / · spoken · happy$/);
  const g = D.lineView(lines[3], 10);
  assert.deepEqual([g.you, g.text, g.corrected, g.original], ['', 'Morning!', false, '']);
  assert.match(g.meta, /Greeting/);
  assert.match(D.lineView(lines[1], 30).meta, /Acknowledgement/);
  assert.equal(D.lineView(null).text, '');
});

test('chatRows sets the greetings between the exchanges by time', () => {
  const tasks = [{ id: 't-1', created: 100 }, { id: 't-2', created: 200 }];
  const greets = [{ id: 'c-9', kind: 'greet', t: 250, reply: 'Back again!' }, { id: 'c-8', kind: 'greet', t: 150, reply: 'Morning!' },
    { id: 'c-7', kind: 'greet', t: 50, reply: 'Too old' }, { id: 'c-6', kind: 'reply', t: 160, reply: 'not a greeting' }, { id: 'c-5', kind: 'greet', t: 170, reply: '' }];
  const ids = (rows) => rows.map((r) => r.id);
  assert.deepEqual(ids(D.chatRows(tasks, greets, (t) => t.created)), ['t-1', 'c-8', 't-2', 'c-9']);
  assert.equal(D.chatRows(tasks, greets, (t) => t.created)[1].greet.reply, 'Morning!');
  assert.deepEqual(ids(D.chatRows(tasks, [], (t) => t.created)), ['t-1', 't-2']);
  assert.deepEqual(ids(D.chatRows([], greets, (t) => t.created)), ['c-7', 'c-8', 'c-9']);   // nothing else yet: the greeting stands alone
  // creation times not known yet: the exchanges keep their order and the greetings follow them
  assert.deepEqual(ids(D.chatRows([{ id: 't-1' }, { id: 't-2' }], greets, (t) => t.created)), ['t-1', 't-2', 'c-7', 'c-8', 'c-9']);
  const many = Array.from({ length: 9 }, (_, i) => ({ id: 'c-' + i, kind: 'greet', t: 300 + i, reply: 'Hi' }));
  assert.equal(D.chatRows(tasks, many, (t) => t.created).filter((r) => r.greet).length, 4);
});

test('cardPatch: Save sends only what changed', () => {
  const defaults = { name: 'Dispatch', character: 'Sunny.', style: 'Plain.' };
  const card = { name: 'Dispatch', character: 'Sunny.', style: 'Plain.', owner_name: '', wit: 0.7, initiative: 0.5, temperature: 0.7, length: 'short',
    rules: ['Be brief.'], learn: true, greet: true, report: true };
  assert.deepEqual(D.cardPatch(card, {}, defaults), {});
  assert.deepEqual(D.cardPatch(card, { name: 'Dispatch ', character: 'Sunny.', wit: 0.7, length: 'short', learn: true, rules: ['Be brief.'] }, defaults), {});
  assert.deepEqual(D.cardPatch(card, { name: '  Mister   Biscuit ', owner_name: 'Ben', wit: 0.35, temperature: 1.2000001, length: 'long', greet: false }, defaults),
    { name: 'Mister Biscuit', owner_name: 'Ben', wit: 0.35, temperature: 1.2, length: 'long', greet: false });
  // an emptied character means the default: nothing to save when the default is already set, '' when it is not
  assert.deepEqual(D.cardPatch(card, { character: '  ' }, defaults), {});
  assert.deepEqual(D.cardPatch(Object.assign({}, card, { character: 'Grumpy.' }), { character: '' }, defaults), { character: '' });
  assert.deepEqual(D.cardPatch(card, { rules: ['Be brief.', '  Never   read paths aloud. ', 'Be brief.', ''] }, defaults), { rules: ['Be brief.', 'Never read paths aloud.'] });
  assert.deepEqual(D.cardPatch(card, { rules: [] }, defaults), { rules: [] });
  assert.deepEqual(D.cardPatch(null, null), {});
  assert.equal(D.cardProblem({ name: '' }), 'Give it a name: 1 to 24 letters, digits or spaces.');
  assert.equal(D.cardProblem({ name: 'Biscuit' }), '');
  assert.equal(D.cardProblem({ wit: 0.2 }), '');
});

test('addRule keeps the rules distinct and within the limit', () => {
  assert.deepEqual(D.addRule(['Be brief.'], '  Never   read paths aloud. '), ['Be brief.', 'Never read paths aloud.']);
  assert.deepEqual(D.addRule(['Be brief.'], 'Be brief.'), ['Be brief.']);
  assert.deepEqual(D.addRule(null, ''), []);
  const full = Array.from({ length: 30 }, (_, i) => 'Rule ' + i);
  assert.equal(D.addRule(full, 'One more').length, 30);
  assert.equal(D.addRule([], 'x'.repeat(400))[0].length, 240);
  assert.equal(D.levelText(0.2, 1), 'low (0.20)');
  assert.equal(D.levelText(0.75, 1.5), 'medium (0.75)');
  assert.equal(D.levelText(1.5, 1.5), 'high (1.50)');
});

test('what it knows about you: empty until something is known, and only changed lines are saved', () => {
  assert.equal(D.ownerEmpty({ traits: '', style: '', habits: '', hobbies: '', facts: [], notes: [] }), true);
  assert.equal(D.ownerEmpty(null), true);
  assert.equal(D.ownerEmpty({ traits: ' ', facts: [''] }), true);
  assert.equal(D.ownerEmpty({ traits: '', facts: ['The owner has a dog called Biscuit'] }), false);
  assert.equal(D.ownerEmpty({ hobbies: 'Electronics', facts: [], notes: [] }), false);
  assert.equal(D.ownerEmpty({ notes: ['I am left-handed'] }), false);
  assert.deepEqual(D.OWNER_LINES.map((l) => l[0]), ['traits', 'style', 'habits', 'hobbies']);
  for (const [, label] of D.OWNER_LINES) assert.ok(!/\b(he|his|him|she|her)\b/i.test(label), label);
  const owner = { traits: 'Dry humour', style: '', habits: '', hobbies: '' };
  assert.deepEqual(D.ownerPatch(owner, {}), {});
  assert.deepEqual(D.ownerPatch(owner, { traits: 'Dry humour ', style: '' }), {});
  assert.deepEqual(D.ownerPatch(owner, { traits: '', hobbies: '  Baking   bread ' }), { traits: '', hobbies: 'Baking bread' });
});

test('personaCounts puts the counts in one sentence', () => {
  assert.equal(D.personaCounts({ lines: 30, exchanges: 12, good: 4, bad: 2, corrected: 1, trainable: 10, facts: 3, notes: 2, rules: 2 }),
    '12 exchanges, 4 marked good, 1 corrected, 5 things known, 2 rules');
  // a pack names the same things a little differently
  assert.equal(D.personaCounts({ exchanges: 1, conversations: 1, liked: 1, corrected: 0, facts: 1, rules: 1 }), '1 exchange, 1 marked good, 0 corrected, 1 thing known, 1 rule');
  assert.equal(D.personaCounts(null), '0 exchanges, 0 marked good, 0 corrected, 0 things known, 0 rules');
  assert.ok(!/undefined|null|NaN/.test(D.personaCounts({ exchanges: 'x', good: null })));
});

test('local models that cannot use tools are marked in the model list', () => {
  assert.deepEqual(D.modelOptions(['a:latest', 'b:latest'], ['a:latest']),
    [{ id: 'a:latest', label: 'a:latest' }, { id: 'b:latest', label: 'b:latest (answers only)' }]);
  // an executor that says nothing about tools (Claude, Gemini, an older manager) is listed as before
  assert.deepEqual(D.modelOptions(['haiku', 'sonnet']), [{ id: 'haiku', label: 'haiku' }, { id: 'sonnet', label: 'sonnet' }]);
  assert.deepEqual(D.modelOptions(['a'], []), [{ id: 'a', label: 'a (answers only)' }]);
});

test('PC control "ask" works at level 0 and level 1 without unlocking automatic overwrites', () => {
  const levels = [{ level: 0, name: 'Review everything', text: 'Zero.' }, { level: 1, name: 'Workroom', text: 'One.' }];
  assert.deepEqual([D.levelChip(1, levels, 'ask').text, D.levelChip(1, levels, 'ask').tone], ['Level 1 · Workroom · PC control asks', 'mid']);
  const s1Ask = { level: 1, pc_control: 'ask', auto: { read: true, workroom: true, overwrite: false, machine: false }, scopes: ['read', 'workroom', 'overwrite', 'machine'] };
  assert.deepEqual(D.autoLines(s1Ask).map((r) => [r.scope, r.text]), [['read', 'runs on its own'], ['workroom', 'runs on its own'],
    ['overwrite', 'waits for you'], ['machine', 'waits for you']]);
  const v = D.consentView({ id: 't-pc', text: 'restart spooler', source: 'text', actor: 'device:Phone', plan: pcPlan },
    { remoteMax: 'machine', isRemote: true, pcControl: 'ask', level: 1, levels, you: 'device:Phone' });
  assert.equal(v.blocked, '');
  assert.equal(v.main.disabled, false);
  assert.equal(v.confirm, true);
});

test('the dock keeps a schedule\'s run only while it is going or waiting for approval', () => {
  const now = 10000;
  const tasks = [
    { id: 't-a', state: 'done', updated: now - 60 },                              // an ordinary job that just ended
    { id: 't-b', state: 'done', updated: now - 60, schedule: 'Armor watch' },      // a schedule's run that just ended
    { id: 't-c', state: 'running', updated: now - 5, schedule: 'Armor watch' },
    { id: 't-d', state: 'needs_approval', updated: now - 900, schedule: 'Nightly build' },
    { id: 't-e', state: 'running', updated: now - 5, practice: true },
    { id: 't-f', state: 'done', updated: now - 5000 },
  ];
  assert.deepEqual(D.dockTasks(tasks, now).map((t) => t.id), ['t-d', 't-a', 't-c']);
});

test('the dock says which services are down, and nothing when all is well', () => {
  assert.equal(D.downNote([]), '');
  assert.equal(D.downNote(undefined), '');
  assert.equal(D.downNote([{ key: 'ollama', name: 'Ollama', state: 'down' }, { key: 'tts', name: 'The voice (Kokoro)', state: 'restarting' }]),
    'Not running: Ollama, The voice (Kokoro) · Restart');
  assert.equal(D.downNote([{ key: 'tts', name: 'The voice (Kokoro)', state: 'restarting' }]), 'Restarting: The voice (Kokoro)');
});

'use strict';
// The Workroom panel's pure helpers: counts, what an overwrite would do, what can be done to a file, the seal's line,
// and the rows of a diff.
const test = require('node:test');
const assert = require('node:assert/strict');
const R = require('../workroom.js');

const summary = { id: 'r-0a1b2c', name: 'wr-demo', project: 'wr-demo', source: 'D:\\salavage\\wr-demo', state: 'open', busy: false,
  counts: { added: 1, modified: 2, deleted: 1 }, conflicts: 1 };
const view = Object.assign({}, summary, { digest: 'abc', changes: {
  added: [{ path: 'tests/test_subtract.py', size: 85, conflict: false, sensitive: false }],
  modified: [{ path: 'NOTES.md', size: 28, conflict: true, sensitive: false }, { path: 'calc.py', size: 128, conflict: false, sensitive: false }],
  deleted: [{ path: 'README.md', size: 98, conflict: false, sensitive: false }] }, more: { added: 0, modified: 0, deleted: 0 } });

test('counts: in words, as marks, and not at all while they are not known', () => {
  assert.deepEqual(R.countsOf(summary), { modified: 2, added: 1, deleted: 1 });
  assert.equal(R.countsOf({ counts: null }), null);
  assert.equal(R.countsOf(null), null);
  assert.deepEqual(R.countsOf({ counts: { added: '3', modified: -1 } }), { modified: 0, added: 0, deleted: 0 });
  assert.equal(R.countsText(R.countsOf(summary)), '2 modified, 1 added, 1 deleted');
  assert.equal(R.countsText({ added: 0, modified: 0, deleted: 0 }), 'no changes');
  assert.equal(R.countsText({ added: 3 }), '3 added');
  assert.equal(R.countsText(null), '');
  assert.deepEqual(R.countsMarks(R.countsOf(summary)).map((m) => m.text), ['+1', '~2', '−1']);
  assert.deepEqual(R.countsMarks({ added: 0, modified: 4, deleted: 0 }).map((m) => [m.kind, m.text, m.label]), [['modified', '~4', '4 modified']]);
  assert.deepEqual(R.countsMarks(null), []);
});

test('an overwrite is offered only when there is an original, nobody is working there and something would be copied', () => {
  assert.equal(R.copyable(summary), 2);                                            // 3 changed, 1 of them in conflict
  assert.equal(R.canOverwrite(summary), true);
  assert.equal(R.canOverwrite(Object.assign({}, summary, { source: null })), false);          // the scratch room
  assert.equal(R.canOverwrite(Object.assign({}, summary, { busy: true })), false);            // an agent is working in it
  assert.equal(R.canOverwrite(Object.assign({}, summary, { state: 'discarded' })), false);
  assert.equal(R.canOverwrite(Object.assign({}, summary, { counts: { added: 0, modified: 1, deleted: 4 }, conflicts: 1 })), false);   // only a conflict and deletions
  assert.equal(R.canOverwrite(Object.assign({}, summary, { counts: { added: 0, modified: 0, deleted: 2 }, conflicts: 0 })), false);   // deletions are never copied
  assert.equal(R.canOverwrite(Object.assign({}, summary, { counts: null })), false);
  assert.equal(R.canOverwrite(null), false);
  // what a task recorded about its room has no state: an original and something to copy are enough
  assert.equal(R.canOverwrite({ id: 'r-1', name: 'x', source: 'D:\\x', counts: { added: 1, modified: 0, deleted: 0 }, conflicts: 0 }), true);
});

test('workedLine: what a task says about the room it worked in', () => {
  assert.equal(R.workedLine({ name: 'X', source: 'D:\\X', counts: { added: 1, modified: 2, deleted: 0 }, conflicts: 0 }), 'Worked in the workroom copy of X: 2 modified, 1 added.');
  assert.equal(R.workedLine(summary), 'Worked in the workroom copy of wr-demo: 2 modified, 1 added, 1 deleted (1 conflict).');
  assert.equal(R.workedLine({ name: 'X', source: 'D:\\X', counts: { added: 0, modified: 0, deleted: 0 } }), 'Worked in the workroom copy of X: no changes.');
  assert.equal(R.workedLine({ name: 'X', source: 'D:\\X' }, true), 'Working in the workroom copy of X.');
  assert.equal(R.workedLine({ name: 'X', source: 'D:\\X' }, false), 'Worked in the workroom copy of X.');     // the counts did not arrive
  assert.equal(R.workedLine({ name: 'scratch', source: null, counts: { added: 2, modified: 0, deleted: 0 } }), 'Worked in a scratch room: 2 added.');
  assert.equal(R.workedLine(null), '');
});

test('outcomeOf: a conflict is held back and a deletion stays in the original', () => {
  assert.deepEqual(R.outcomeOf(view), { replace: 1, add: 1, held: 1, stay: 1 });
  assert.deepEqual(R.outcomeOf(summary), { replace: 1, add: 1, held: 1, stay: 1 });           // without the lists, a conflict counts against the modified files
  const addConflict = Object.assign({}, view, { changes: Object.assign({}, view.changes, {
    added: [{ path: 'new.py', size: 1, conflict: true }], modified: view.changes.modified.map((f) => Object.assign({}, f, { conflict: false })) }) });
  assert.deepEqual(R.outcomeOf(addConflict), { replace: 2, add: 0, held: 1, stay: 1 });
  assert.deepEqual(R.outcomeOf({ counts: { added: 2, modified: 1, deleted: 0 }, conflicts: 3 }), { replace: 0, add: 0, held: 3, stay: 0 });
  assert.deepEqual(R.outcomeOf({ counts: { added: 1, modified: 0, deleted: 0 }, conflicts: 9 }), { replace: 0, add: 0, held: 1, stay: 0 });   // never below nothing
  assert.deepEqual(R.outcomeOf(null), { replace: 0, add: 0, held: 0, stay: 0 });
  assert.equal(R.outcomeText(R.outcomeOf(view)), 'An overwrite would replace 1 file and add 1 new file in the original. Every replaced file is backed up first. '
    + '1 file is held back because the original changed after the copy was made. 1 file deleted in the room stays in the original.');
  assert.equal(R.outcomeText({ replace: 0, add: 3, held: 0, stay: 0 }), 'An overwrite would add 3 new files in the original.');
  assert.equal(R.outcomeText({ replace: 2, add: 0, held: 2, stay: 3 }), 'An overwrite would replace 2 files in the original. Every replaced file is backed up first. '
    + '2 files are held back because the original changed after the copy was made. 3 files deleted in the room stay in the original.');
  assert.equal(R.outcomeText({ replace: 0, add: 0, held: 2, stay: 0 }), 'Nothing can be copied to the original: every changed file is held back. '
    + '2 files are held back because the original changed after the copy was made.');
  assert.equal(R.outcomeText({ replace: 0, add: 0, held: 0, stay: 0 }), 'There is nothing to copy to the original.');
  assert.equal(R.outcomeText(null), '');
  // the counts an overwrite task was planned with already leave the conflicts out
  assert.deepEqual(R.planOutcome({ modified: 1, added: 1, conflicts: 1, deleted: 1 }), { replace: 1, add: 1, held: 1, stay: 1 });
  assert.equal(R.planOutcome(null), null);
});

test('fileActions and fateOf: what can be done to a file, and what an overwrite does with it', () => {
  const [conflict, plain] = view.changes.modified;
  assert.deepEqual(R.fileActions('modified', plain, view), ['undo']);
  assert.deepEqual(R.fileActions('deleted', view.changes.deleted[0], view), ['undo']);
  assert.deepEqual(R.fileActions('added', view.changes.added[0], view), []);
  assert.deepEqual(R.fileActions('modified', conflict, view), ['original', 'room']);
  assert.deepEqual(R.fileActions('added', { path: 'x', conflict: true }, view), ['original', 'room']);
  assert.deepEqual(R.fileActions('modified', plain, Object.assign({}, view, { source: null })), []);       // a scratch room has no original
  assert.deepEqual(R.fileActions('modified', plain, Object.assign({}, view, { state: 'discarded' })), []);
  assert.deepEqual(R.fileActions('modified', plain, null), []);
  assert.equal(R.fateOf('modified', plain), 'replaces the original');
  assert.equal(R.fateOf('added', view.changes.added[0]), 'new file');
  assert.equal(R.fateOf('deleted', view.changes.deleted[0]), 'stays in the original');
  assert.equal(R.fateOf('modified', conflict), 'left alone: the original changed too');
});

test('sealLine says in one line whether commands are sealed in', () => {
  assert.deepEqual(R.sealLine({ ok: true, why: 'sealed commands can write inside a room and nowhere else', checked: 1 }),
    { tone: 'ok', text: 'The seal works: sealed commands can write inside a room and nowhere else.' });
  const bad = R.sealLine({ ok: false, why: 'a sealed command wrote outside its room.' });
  assert.equal(bad.tone, 'bad');
  assert.equal(bad.text, 'The seal is not working: a sealed command wrote outside its room. Agents can still change files in their rooms, but cannot run commands there.');
  assert.deepEqual(R.sealLine({ ok: null, why: 'not tested yet' }), { tone: 'unknown', text: 'The seal has not been tested yet.' });
  assert.equal(R.sealLine(null).tone, 'unknown');
  assert.equal(R.sealLine({ ok: true }).text, 'The seal works.');
});

test('diffRows: added lines, removed lines, the hunk marks and the two file names', () => {
  const text = ['--- original/calc.py', '+++ workroom/calc.py', '@@ -1,3 +1,4 @@', ' def add(a, b):', '-    return a - b', '+    return a + b', '', '+--- not a header',
    '--- a line that starts with two more dashes'].join('\n');
  assert.deepEqual(R.diffRows(text).map((r) => r.kind), ['head', 'head', 'hunk', 'ctx', 'del', 'add', 'ctx', 'add', 'del']);
  assert.equal(R.diffRows(text)[4].text, '-    return a - b');
  assert.deepEqual(R.diffRows(''), []);
  assert.deepEqual(R.diffRows(null), []);
  assert.deepEqual(R.diffRows('+only').map((r) => r.kind), ['add']);
});

test('sizes, who, and a past overwrite in plain words', () => {
  assert.deepEqual([0, 85, 1023, 1024, 1536, 20480, 1048576, 5 * 1048576, 3 * 1073741824].map(R.sizeText), ['0 B', '85 B', '1023 B', '1.0 KB', '1.5 KB', '20 KB', '1.0 MB', '5.0 MB', '3.0 GB']);
  assert.equal(R.sizeText(undefined), '');
  assert.equal(R.sizeText(-1), '');
  assert.equal(R.whoText('local'), 'at the PC');
  assert.equal(R.whoText('device:Pixel'), 'from Pixel');
  assert.equal(R.whoText('control level 2'), 'by control level 2');
  assert.equal(R.whoText(null), '');
  assert.equal(R.historyLine({ at: 1, by: 'local', written: 2, replaced: 1, kept_conflicts: 1, failed: 0, left_deleted: 1, backup: 'D:\\b' }),
    '2 files copied (1 replaced, 1 new), 1 held back, 1 deleted file left in the original');
  assert.equal(R.historyLine({ written: 1, replaced: 1, kept_conflicts: 0, failed: 2, left_deleted: 0 }), '1 file copied (1 replaced, 0 new), 2 could not be copied');
  assert.equal(R.historyLine({ written: 0, failed: 1 }), 'nothing was copied, 1 could not be copied');
  assert.equal(R.historyLine(null), 'nothing was copied');
  for (const text of [R.outcomeText(R.outcomeOf(view)), R.workedLine(summary), R.historyLine({ written: 2 })]) assert.ok(!/undefined|null|NaN/.test(text), text);
});

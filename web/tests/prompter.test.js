'use strict';
// Run with: node --test web/tests/
const test = require('node:test');
const assert = require('node:assert/strict');
const P = require('../prompter.js');

const beats = [{ title: 'Cold open', shot: 'wide', prompt: 'Say hello.' }, { title: 'The board', shot: 'macro', prompt: 'Show the fault.' }];

test('view: the current beat, the next one and the episode', () => {
  const v = P.view({ episode: 'ep-12', beats, current_beat: 0, beat: beats[0], recording: null, transcript: [] });
  assert.equal(v.episode, 'episode ep-12');
  assert.equal(v.title, 'beat 1/2 · Cold open · wide');
  assert.equal(v.current, 'Say hello.');
  assert.equal(v.next, 'next: The board');
  assert.equal(v.rec, '');
  assert.equal(v.heard, '');
});

test('view: the last beat, a recording clock that runs between polls, and the last line heard', () => {
  const v = P.view({ episode: 'ep-12', beats, current_beat: 1, beat: beats[1], recording: { elapsed_s: 59 },
    transcript: [{ t: 1, text: 'first' }, { t: 2, text: 'last line' }] }, 2.4);
  assert.equal(v.next, 'last beat');
  assert.equal(v.rec, 'REC 1:01');
  assert.equal(v.heard, 'last line');
});

test('view: no plan and no episode, and a state without its "beat" field', () => {
  const none = P.view({ episode: null, beats: [], current_beat: 0, beat: null });
  assert.deepEqual([none.episode, none.title, none.current, none.next], ['no episode', '', 'no plan loaded', '']);
  assert.equal(P.view({ episode: 'x', beats, current_beat: 1 }).current, 'Show the fault.');
});

test('isState tells a director state from other replies', () => {
  assert.equal(P.isState({ beats: [] }), true);
  assert.equal(P.isState({ ok: true }), false);
  assert.equal(P.isState(null), false);
  assert.equal(P.fmt(125.9), '2:05');
});

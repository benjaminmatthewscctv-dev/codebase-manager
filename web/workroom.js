'use strict';
/* Workroom: the rooms agents work in (each one a copy of a project), what changed in a room, and each file's diff.
   It has no tab of its own: the Dispatcher tab shows the panel (web/dispatch.js) and its consent prompt uses the
   same file list. Talks only to window.CBM and /api/workroom/*. All text reaches the page through CBM.h /
   textContent, never innerHTML.

   window.CBM.workroom:
     panel(opts) -> {el, show(roomId), poll(), refresh()}      the Workroom view: rooms, one open room, its files
                    opts: {isRemote, open(roomId), applied(task), openTask(taskId)}
     files(opts) -> {el, update(roomView)}                      a room's changed files; a file opens its diff
                    opts: {fate: true}   say what an overwrite would do with each file instead of offering to settle it
                          {settled(view)} called with the room after a file was settled
     load(maxAgeMs) -> promise of /api/workroom/state (cached)  room(id) -> its summary; null when it is not open;
     reload()       -> the same, read again now                 undefined while the state is not known yet
     on(fn)         -> function that unsubscribes; fn runs whenever the cached state changes
     pure           the helpers below, which web/tests/workroom.test.js also loads */
(function () {
  const W = typeof window !== 'undefined' ? window : null;
  const CBM = W && W.CBM;

  /* ---------------------------------------------------------------- pure logic (also loaded by a node test) */
  const KINDS = ['modified', 'added', 'deleted'];
  const KIND_NAME = { modified: 'Modified', added: 'Added', deleted: 'Deleted' };
  const MARK = { added: '+', modified: '~', deleted: '−' };
  const n0 = (v) => (typeof v === 'number' && isFinite(v) && v > 0 ? Math.floor(v) : 0);
  const plural = (n, one, many) => `${n} ${n === 1 ? one : many || one + 's'}`;

  // A room's counts as three whole numbers; null when they are not known (an agent is still working, or they could not be read).
  function countsOf(room) {
    const c = room && room.counts;
    return c && typeof c === 'object' ? { modified: n0(c.modified), added: n0(c.added), deleted: n0(c.deleted) } : null;
  }
  function countsText(counts) {
    if (!counts) return '';
    const parts = KINDS.filter((k) => n0(counts[k])).map((k) => `${n0(counts[k])} ${k}`);
    return parts.length ? parts.join(', ') : 'no changes';
  }
  // +added ~modified −deleted, leaving out what is zero.
  function countsMarks(counts) {
    if (!counts) return [];
    return ['added', 'modified', 'deleted'].filter((k) => n0(counts[k])).map((k) => ({ kind: k, text: MARK[k] + n0(counts[k]), label: `${n0(counts[k])} ${k}` }));
  }
  // How many files an overwrite would copy: added and modified ones whose original has not changed meanwhile.
  function copyable(room) {
    const c = countsOf(room);
    return c ? Math.max(0, c.added + c.modified - n0(room.conflicts)) : 0;
  }
  // "Overwrite the original…" is offered only when there is an original, nobody is working in the room and something would be copied.
  function canOverwrite(room) {
    return !!(room && room.source && (room.state == null || room.state === 'open') && !room.busy && copyable(room) > 0);
  }
  // The line a task shows about the room it worked in. going: the task has not finished yet.
  function workedLine(room, going) {
    if (!room) return '';
    const where = room.source ? 'the workroom copy of ' + (room.name || 'the project') : 'a scratch room';
    const c = countsOf(room);
    if (going || !c) return `${going ? 'Working' : 'Worked'} in ${where}.`;
    const held = n0(room.conflicts);
    return `Worked in ${where}: ${countsText(c)}${held ? ` (${plural(held, 'conflict')})` : ''}.`;
  }
  // What an overwrite would do with a room as it stands. A file in conflict (its original changed after the copy was
  // made) is held back; a file deleted in the room stays in the original.
  function outcomeOf(room) {
    const c = countsOf(room) || { modified: 0, added: 0, deleted: 0 }, ch = (room && room.changes) || {};
    const heldIn = (k) => (Array.isArray(ch[k]) ? ch[k].filter((f) => f && f.conflict).length : 0);
    const held = Math.min(n0(room && room.conflicts), c.added + c.modified);
    let heldAdd = Math.min(c.added, heldIn('added'), held);
    const heldMod = Math.min(c.modified, held - heldAdd);
    heldAdd = held - heldMod; // whatever the lists did not place (they are cut at a few hundred files)
    return { replace: c.modified - heldMod, add: c.added - heldAdd, held, stay: c.deleted };
  }
  function outcomeText(o) {
    if (!o) return '';
    const out = [];
    if (o.replace + o.add === 0) {
      out.push(o.held ? 'Nothing can be copied to the original: every changed file is held back.' : 'There is nothing to copy to the original.');
    } else {
      out.push('An overwrite would ' + [o.replace ? `replace ${plural(o.replace, 'file')}` : '', o.add ? `add ${plural(o.add, 'new file')}` : ''].filter(Boolean).join(' and ')
        + ' in the original.' + (o.replace ? ' Every replaced file is backed up first.' : ''));
    }
    if (o.held) out.push(`${plural(o.held, 'file')} ${o.held === 1 ? 'is' : 'are'} held back because the original changed after the copy was made.`);
    if (o.stay) out.push(`${plural(o.stay, 'file')} deleted in the room ${o.stay === 1 ? 'stays' : 'stay'} in the original.`);
    return out.join(' ');
  }
  // The same, from the counts an overwrite task was planned with ({modified, added, conflicts, deleted}; conflicts are already left out of the first two).
  const planOutcome = (files) => (files && typeof files === 'object'
    ? { replace: n0(files.modified), add: n0(files.added), held: n0(files.conflicts), stay: n0(files.deleted) } : null);
  // What an overwrite does with one file.
  function fateOf(kind, file) {
    if (file && file.conflict) return 'left alone: the original changed too';
    if (kind === 'modified') return 'replaces the original';
    if (kind === 'added') return 'new file';
    if (kind === 'deleted') return 'stays in the original';
    return '';
  }
  // What can be done to one changed file by hand. A conflict is settled one way or the other; a modified or deleted
  // file can be put back as the original has it. A scratch room has no original, so nothing is offered.
  function fileActions(kind, file, room) {
    if (!room || !room.source || (room.state != null && room.state !== 'open')) return [];
    if (file && file.conflict) return ['original', 'room'];
    return kind === 'modified' || kind === 'deleted' ? ['undo'] : [];
  }
  const ACTION = {
    undo: { keep: 'original', label: 'Undo this file', title: 'Put the original\'s version of this file back into the room' },
    original: { keep: 'original', label: 'Keep the original\'s version', title: 'Drop the room\'s change: the room gets the original as it is now' },
    room: { keep: 'room', label: 'Use the room\'s version', title: 'Accept the original as it is now as the starting point, so an overwrite may replace it with the room\'s version' },
  };
  function sealLine(seal) {
    const why = seal && seal.why ? String(seal.why).trim().replace(/\.$/, '') : '';
    if (seal && seal.ok === true) return { tone: 'ok', text: 'The seal works' + (why ? ': ' + why + '.' : '.') };
    if (seal && seal.ok === false) {
      return { tone: 'bad', text: 'The seal is not working' + (why ? ': ' + why + '.' : '.') + ' Agents can still change files in their rooms, but cannot run commands there.' };
    }
    return { tone: 'unknown', text: 'The seal has not been tested yet.' };
  }
  // A unified diff as rows, each with its kind: head (the two file names), hunk (@@), add, del or ctx.
  function diffRows(text) {
    text = String(text == null ? '' : text);
    if (!text) return [];
    let inHunk = false;
    return text.split('\n').map((line) => {
      let kind = 'ctx';
      if (line.startsWith('@@')) { kind = 'hunk'; inHunk = true; }
      else if (!inHunk && (line.startsWith('---') || line.startsWith('+++'))) kind = 'head';
      else if (line.startsWith('+')) kind = 'add';
      else if (line.startsWith('-')) kind = 'del';
      return { kind, text: line };
    });
  }
  function sizeText(n) {
    if (typeof n !== 'number' || !isFinite(n) || n < 0) return '';
    if (n < 1024) return n + ' B';
    if (n < 1048576) return (n / 1024).toFixed(n < 10240 ? 1 : 0) + ' KB';
    if (n < 1073741824) return (n / 1048576).toFixed(n < 10485760 ? 1 : 0) + ' MB';
    return (n / 1073741824).toFixed(1) + ' GB';
  }
  function whoText(by) {
    by = String(by == null ? '' : by);
    if (!by) return '';
    if (by === 'local') return 'at the PC';
    if (by.startsWith('device:')) return 'from ' + (by.slice(7) || 'a phone');
    return 'by ' + by; // "control level 2"
  }
  // One past overwrite in plain words.
  function historyLine(rec) {
    rec = rec || {};
    const written = n0(rec.written), replaced = Math.min(written, n0(rec.replaced));
    const parts = [written ? `${plural(written, 'file')} copied (${replaced} replaced, ${written - replaced} new)` : 'nothing was copied'];
    if (n0(rec.kept_conflicts)) parts.push(`${n0(rec.kept_conflicts)} held back`);
    if (n0(rec.failed)) parts.push(`${n0(rec.failed)} could not be copied`);
    if (n0(rec.left_deleted)) parts.push(`${plural(n0(rec.left_deleted), 'deleted file')} left in the original`);
    return parts.join(', ');
  }

  const pure = { KINDS, KIND_NAME, countsOf, countsText, countsMarks, copyable, canOverwrite, workedLine, outcomeOf, outcomeText, planOutcome, fateOf,
    fileActions, sealLine, diffRows, sizeText, whoText, historyLine };
  if (typeof module === 'object' && module && module.exports) module.exports = pure;
  if (!CBM || typeof CBM.h !== 'function') return;

  /* ---------------------------------------------------------------- shared state: what the PC reports about the workroom */
  const h = CBM.h, api = CBM.api;
  const show = (el, on) => el.classList.toggle('dp-hide', !on);
  const cache = { state: null, at: 0, err: '', busy: null };
  const listeners = new Set();
  function emit() { for (const fn of [...listeners]) { try { fn(cache.state); } catch (e) { console.error(e); } } }
  function setState(r) { cache.state = r && typeof r === 'object' ? r : null; cache.err = ''; cache.at = Date.now(); emit(); }
  function load(maxAge) {
    if (cache.busy) return cache.busy;
    // A failed read counts as an answer too, so a caller that asks again from a repaint does not ask without end.
    if ((cache.state || cache.err) && Date.now() - cache.at < Math.max(1500, maxAge == null ? 5000 : maxAge)) return Promise.resolve(cache.state);
    cache.busy = api('/api/workroom/state').then(setState, (e) => { cache.err = e.message; cache.at = Date.now(); emit(); })
      .then(() => { cache.busy = null; return cache.state; });
    return cache.busy;
  }
  function room(id) {
    if (!cache.state) return undefined;
    return (Array.isArray(cache.state.rooms) ? cache.state.rooms : []).find((r) => r && r.id === id) || null;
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
  function marksNode(counts, conflicts) {
    const marks = countsMarks(counts), held = n0(conflicts);
    if (!counts) return h('span', { class: 'wr-marks' }, h('span', { class: 'wr-mk', text: 'not counted yet' }));
    return h('span', { class: 'wr-marks' },
      marks.length ? marks.map((m) => h('span', { class: 'wr-mk wr-mk-' + m.kind, title: m.label, 'aria-label': m.label, text: m.text })) : h('span', { class: 'wr-mk', text: 'no changes' }),
      held ? h('span', { class: 'wr-mk wr-mk-conflict', text: plural(held, 'conflict') }) : null);
  }
  const busyPill = () => h('span', { class: 'dp-pill dp-s-running wr-busy', text: 'agent working' });

  /* ---------------------------------------------------------------- one file's diff */
  function diffNode(d) {
    const rows = diffRows(d && d.diff), out = [];
    if (d && d.note) out.push(h('div', { class: 'sub wr-diffnote', text: d.note }));
    if (rows.length) {
      out.push(h('pre', { class: 'wr-diff', tabindex: '0', 'aria-label': 'What changed in ' + ((d && d.path) || 'this file') },
        ...rows.map((r) => h('span', { class: 'wr-l wr-l-' + r.kind, text: r.text || ' ' }))));
    }
    if (d && d.truncated) out.push(h('div', { class: 'sub wr-diffnote', text: 'This diff is long: only its beginning is shown.' }));
    if (!out.length) out.push(h('div', { class: 'sub wr-diffnote', text: 'There is nothing to show for this file.' }));
    return h('div', { class: 'wr-diffbox' }, ...out);
  }

  /* ---------------------------------------------------------------- a room's changed files */
  function files(opts) {
    opts = opts || {};
    const s = { view: null, open: '', diffs: new Map(), acting: '', err: '', errPath: '' };
    const el = h('div', { class: 'wr-files' });

    async function loadDiff(path) {
      const v = s.view, rec = { busy: true, d: null, err: '' };
      if (!v) return;
      s.diffs.set(path, rec); paint();
      try { rec.d = await api(`/api/workroom/diff?id=${encodeURIComponent(v.id)}&path=${encodeURIComponent(path)}`); } catch (e) { rec.err = e.message; }
      rec.busy = false;
      if (s.diffs.get(path) === rec) paint();
    }
    function toggle(path) {
      s.open = s.open === path ? '' : path;
      if (s.open && !s.diffs.has(path)) loadDiff(path); else paint();
    }
    async function settle(path, keep) {
      const v = s.view;
      if (s.acting || !v) return;
      s.acting = path + '|' + keep; s.err = ''; s.errPath = ''; paint();
      let next = null;
      try { next = await api('/api/workroom/settle', { id: v.id, path, keep }); } catch (e) { s.err = e.message; s.errPath = path; }
      s.acting = '';
      if (next && opts.settled) opts.settled(next); else if (next) update(next); else paint();
    }
    function fileRow(kind, f, v) {
      const open = s.open === f.path, rec = s.diffs.get(f.path), acts = opts.fate ? [] : fileActions(kind, f, v), held = !!s.acting || !!v.busy;
      return h('div', { class: `wr-file wr-${kind}${open ? ' on' : ''}${f.conflict ? ' wr-conflict' : ''}` },
        h('button', { type: 'button', class: 'wr-filebtn', 'aria-expanded': String(open), 'data-k': 'f:' + f.path,
          title: open ? 'Hide what changed' : 'Show what changed in this file', onclick: () => toggle(f.path) },
          h('span', { class: 'wr-mark', 'aria-hidden': 'true', text: MARK[kind] }),
          h('span', { class: 'wr-path mono', text: f.path }),
          h('span', { class: 'wr-size', text: sizeText(f.size) })),
        f.conflict || f.sensitive || opts.fate ? h('div', { class: 'wr-tags' },
          opts.fate ? h('span', { class: 'wr-tag' + (f.conflict ? ' wr-tag-conflict' : ''), text: fateOf(kind, f) }) : null,
          f.conflict && !opts.fate ? h('span', { class: 'wr-tag wr-tag-conflict', text: 'conflict: the original changed after the copy was made' }) : null,
          f.sensitive ? h('span', { class: 'wr-tag', text: 'may hold credentials: its contents are not shown' }) : null) : null,
        acts.length ? h('div', { class: 'wr-acts' }, acts.map((a) => {
          const going = s.acting === f.path + '|' + ACTION[a].keep;
          return h('button', { type: 'button', class: 'small', disabled: held, 'data-k': a + ':' + f.path, title: ACTION[a].title, text: going ? 'Working…' : ACTION[a].label,
            onclick: () => settle(f.path, ACTION[a].keep) });
        })) : null,
        s.err && s.errPath === f.path ? h('div', { class: 'err', role: 'alert', text: 'That did not work: ' + s.err }) : null,
        open ? (!rec || rec.busy ? h('div', { class: 'sub wr-diffnote', text: 'Loading what changed…' })
          : rec.err ? h('div', { class: 'err', text: 'Could not load what changed: ' + rec.err }) : diffNode(rec.d)) : null);
    }
    function paint() {
      const v = s.view;
      fill(el, JSON.stringify([v ? [v.id, v.digest, v.changes, v.more, v.busy, v.source, v.state] : 0, s.open, [...s.diffs].map(([k, r]) => [k, r.busy, r.err, !!r.d]), s.acting, s.err, s.errPath]), () => {
        if (!v) return [];
        const out = [];
        for (const kind of KINDS) {
          const list = (v.changes && Array.isArray(v.changes[kind]) ? v.changes[kind] : []), more = n0(v.more && v.more[kind]);
          if (!list.length && !more) continue;
          out.push(h('h4', { class: 'wr-kind', text: `${KIND_NAME[kind]} (${list.length + more})` }));
          for (const f of list) out.push(fileRow(kind, f, v));
          if (more) out.push(h('div', { class: 'sub', text: `and ${plural(more, 'more file')} not listed here.` }));
        }
        if (!out.length) out.push(h('div', { class: 'sub', text: 'Nothing in this room differs from the copy as it was made.' }));
        return out;
      });
    }
    function update(view) {
      const same = !!view && !!s.view && view.id === s.view.id;
      if (!same) { s.diffs.clear(); s.open = ''; s.err = ''; s.errPath = ''; }
      else if (String(view.digest || '') !== String(s.view.digest || '')) {
        // The room changed: what was shown may be out of date. The open file is fetched again if it is still listed.
        s.diffs.clear();
        const listed = KINDS.some((k) => ((view.changes && view.changes[k]) || []).some((f) => f.path === s.open));
        if (!listed) s.open = '';
      }
      s.view = view || null;
      if (s.view && s.open && !s.diffs.has(s.open)) loadDiff(s.open); else paint();
    }
    return { el, update };
  }

  /* ---------------------------------------------------------------- the Workroom view */
  function panel(opts) {
    opts = opts || {};
    const s = { id: '', view: null, viewErr: '', viewBusy: false, viewAt: 0, confirm: false, acting: '', actErr: '', sealing: false, sealErr: '' };
    const el = { head: h('div', { class: 'wr-head' }), list: h('div', { class: 'wr-list' }), closed: h('div', { class: 'wr-closed' }),
      top: h('div', { class: 'wr-top' }), actions: h('div', { class: 'wr-actions' }), filesHead: h('h3', { class: 'wr-fileshead', text: 'Changed files' }),
      extra: h('div', { class: 'wr-extra' }) };
    const list = files({ settled: (v) => { takeView(v); cache.at = 0; load(0).then(render); render(); } });
    el.room = h('section', { class: 'wr-open dp-hide' }, el.top, el.actions, el.filesHead, list.el, el.extra);
    const root = h('div', { class: 'wr-panel' }, el.head, el.list, el.closed, el.room);
    const go = (id) => { if (opts.open) opts.open(id || ''); else showRoom(id); };

    function takeView(v) {
      s.view = v && typeof v === 'object' ? v : null; s.viewErr = '';
      list.update(s.view && s.view.state === 'open' ? s.view : null);
    }
    async function loadView() {
      const id = s.id;
      if (!id || s.viewBusy) return;
      s.viewBusy = true;
      try { const v = await api('/api/workroom/room?id=' + encodeURIComponent(id)); if (s.id === id) takeView(v); } catch (e) { if (s.id === id) s.viewErr = e.message; }
      s.viewBusy = false; s.viewAt = Date.now();
      if (s.id !== id) return loadView();
      render();
    }
    function refresh() { cache.at = 0; load(0).then(render); if (s.id) loadView(); render(); }
    async function testSeal() {
      if (s.sealing) return;
      s.sealing = true; s.sealErr = ''; render();
      try {
        const r = await api('/api/workroom/seal', {});
        if (cache.state && r && typeof r === 'object') { cache.state.seal = r; emit(); }
      } catch (e) { s.sealErr = e.message; }
      s.sealing = false; render();
    }
    async function overwrite() {
      if (s.acting) return;
      s.acting = 'apply'; s.actErr = ''; render();
      try { const task = await api('/api/workroom/apply', { id: s.id }); if (opts.applied) opts.applied(task); } catch (e) { s.actErr = 'The overwrite could not be asked for: ' + e.message; }
      s.acting = ''; render();
    }
    async function discard() {
      const id = s.id, name = (s.view && s.view.name) || 'room';
      if (s.acting) return;
      s.acting = 'discard'; s.actErr = ''; render();
      let done = false;
      try { setState(await api('/api/workroom/discard', { id })); done = true; } catch (e) { s.actErr = 'The room was not deleted: ' + e.message; }
      s.acting = ''; s.confirm = false;
      if (done) { CBM.toast(`The room "${name}" was deleted`); if (s.id === id) go(''); }
      render();
    }

    function renderHead() {
      const st = cache.state, open = !!s.id;
      fill(el.head, JSON.stringify([open, st ? [st.root, st.seal] : 0, cache.err, s.sealing, s.sealErr, !!opts.isRemote, Math.floor(Date.now() / 60000)]), () => {
        if (open) return [];
        const out = [h('div', { class: 'wr-bar' }, h('h3', { text: 'Workroom' }), h('span', { class: 'spacer' }),
          h('button', { type: 'button', class: 'small', 'data-k': 'refresh', text: 'Refresh', onclick: refresh }))];
        if (cache.err) out.push(h('div', { class: 'err', text: 'Could not read the workroom: ' + cache.err }));
        if (!st) { if (!cache.err) out.push(h('div', { class: 'sub', text: 'Loading…' })); return out; }
        const seal = sealLine(st.seal);
        out.push(h('div', { class: 'wr-seal wr-seal-' + seal.tone },
          h('span', { class: 'wr-dot', 'aria-hidden': 'true' }),
          h('span', { class: 'wr-sealtext' }, seal.text, st.seal && st.seal.checked ? h('span', { class: 'sub', text: ` Tested ${CBM.ago(st.seal.checked)}.` }) : null),
          opts.isRemote ? null : h('button', { type: 'button', class: 'small', 'data-k': 'seal', disabled: s.sealing, text: s.sealing ? 'Testing…' : 'Test again', onclick: testSeal })));
        if (s.sealErr) out.push(h('div', { class: 'err', role: 'alert', text: 'The seal could not be tested: ' + s.sealErr }));
        if (st.root) out.push(h('div', { class: 'wr-root' }, h('span', { class: 'sub', text: 'Folder of the workroom: ' }), h('code', { class: 'wr-code', text: st.root })));
        return out;
      });
    }
    function roomCard(r) {
      const key = (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); go(r.id); } };
      return h('div', { class: 'wr-room' + (r.busy ? ' wr-working' : ''), role: 'button', tabindex: '0', 'data-k': 'room:' + r.id, title: 'Open this room', onclick: () => go(r.id), onkeydown: key },
        h('div', { class: 'wr-roomtop' }, h('b', { class: 'wr-name', text: r.name || r.id }), r.name ? h('span', { class: 'wr-id mono', text: r.id }) : null,
          marksNode(countsOf(r), r.conflicts), r.busy ? busyPill() : null,
          h('span', { class: 'wr-age', text: 'used ' + CBM.ago(r.updated) })),
        h('div', { class: 'wr-src' }, r.source ? ['Original: ', h('span', { class: 'mono', text: r.source })] : 'Scratch room: it has no original'));
    }
    function renderList() {
      const st = cache.state, rooms = st && Array.isArray(st.rooms) ? st.rooms : [], closed = st && Array.isArray(st.closed) ? st.closed : [];
      fill(el.list, JSON.stringify([!!st, rooms, Math.floor(Date.now() / 60000)]), () => {
        if (!st) return [];
        if (!rooms.length) {
          return [h('div', { class: 'wr-empty' },
            h('p', { text: 'The workroom is where agents do their work: each job gets a room with a copy of the project, and its commands run sealed inside that room.' }),
            h('p', { text: 'Your originals stay as they are until you choose to overwrite one with a room\'s copy. No room is open yet: the first job that changes files opens one here.' }))];
        }
        return [h('h4', { text: `Rooms (${rooms.length})` }), ...rooms.map(roomCard)];
      });
      fill(el.closed, JSON.stringify(closed.map((r) => [r.id, r.name, r.source, r.updated])), () => (closed.length ? [h('details', { class: 'wr-fold' },
        h('summary', { text: `Rooms deleted earlier (${closed.length})` }),
        ...closed.map((r) => h('div', { class: 'wr-past' }, h('b', { text: r.name || r.id }), h('span', { class: 'sub', text: ` · ${r.source || 'scratch room'} · last used ${CBM.ago(r.updated)}` }))),
        h('div', { class: 'sub', text: 'Their folders are gone. The records, and the backups of files that overwrites replaced, are kept.' }))] : []));
    }
    function renderRoom() {
      const v = s.view, back = h('button', { type: 'button', class: 'small', 'data-k': 'back', text: 'All rooms', onclick: () => go('') });
      const openRoom = !!v && v.state === 'open';
      fill(el.top, JSON.stringify([s.id, v ? [v.id, v.name, v.state, v.source, v.work, v.counts, v.conflicts, v.busy, v.created, v.updated, v.by, v.files, v.bytes, v.skipped] : 0, s.viewErr,
        Math.floor(Date.now() / 60000)]), () => {
        if (!v) {
          return [h('div', { class: 'wr-bar' }, back),
            s.viewErr ? h('div', { class: 'err', text: 'Could not open this room: ' + s.viewErr }) : h('div', { class: 'sub', text: 'Opening the room…' }),
            s.viewErr ? h('div', { class: 'dp-btnrow' }, h('button', { type: 'button', 'data-k': 'retry', text: 'Try again', onclick: () => { s.viewErr = ''; render(); loadView(); } })) : null];
        }
        const row = (k, val) => (val == null || val === '' ? null : [h('dt', { text: k }), h('dd', {}, val)]);
        return [h('div', { class: 'wr-bar' }, back, h('h3', { class: 'wr-title', text: v.name || v.id }), v.name ? h('span', { class: 'wr-id mono', text: v.id }) : null,
          openRoom ? marksNode(countsOf(v), v.conflicts) : null, v.busy ? busyPill() : null),
          s.viewErr ? h('div', { class: 'warn', text: 'Could not refresh this room: ' + s.viewErr }) : null,
          openRoom ? null : h('div', { class: 'warn', text: 'This room has been deleted. Its record, and the backups of files that overwrites replaced, are kept.' }),
          h('dl', { class: 'dp-kv wr-kv' },
            row('Original', v.source ? h('span', { class: 'mono', text: v.source }) : 'None: this is a scratch room'),
            openRoom ? row('The copy', h('span', { class: 'mono', text: v.work || v.dir })) : null,
            row('Made', [CBM.ago(v.created), whoText(v.by)].filter(Boolean).join(', ')),
            row('Last used', CBM.ago(v.updated)),
            openRoom ? row('Holds', [plural(n0(v.files), 'file'), sizeText(v.bytes), n0(v.skipped) ? `${plural(n0(v.skipped), 'folder or file', 'folders or files')} not copied in` : ''].filter(Boolean).join(' · ')) : null)];
      });

      const o = openRoom ? outcomeOf(v) : null, can = openRoom && canOverwrite(v);
      fill(el.actions, JSON.stringify([s.id, openRoom, o, can, openRoom && [v.source, v.busy], s.confirm, s.acting, s.actErr]), () => {
        if (!openRoom) return [];
        const out = [];
        if (v.busy) out.push(h('div', { class: 'warn', text: 'An agent is working in this room now, so what you see may still change. Files can be settled, and the room overwritten or deleted, once it has finished.' }));
        out.push(h('div', { class: 'wr-outcome', text: v.source ? outcomeText(o) : 'A scratch room has no original, so there is nothing to overwrite. What was made here stays in the copy\'s folder.' }));
        if (s.confirm) {
          out.push(h('div', { class: 'dp-approve dp-confirm' },
            h('h4', { text: 'Delete this room?' }),
            h('p', { text: 'The room\'s folder is deleted. Work in it that has not been copied to the original is lost.' + (v.source ? ' The original is not touched.' : '') }),
            h('p', { class: 'sub', text: 'The record of the room, and the backups of files that earlier overwrites replaced, are kept.' }),
            h('div', { class: 'dp-btnrow' },
              h('button', { type: 'button', class: 'dp-danger', 'data-k': 'del-yes', disabled: !!s.acting, text: s.acting === 'discard' ? 'Deleting…' : 'Yes, delete the room', onclick: discard }),
              h('button', { type: 'button', 'data-k': 'del-no', disabled: !!s.acting, text: 'Keep it', onclick: () => { s.confirm = false; render(); } }))));
        } else {
          out.push(h('div', { class: 'dp-btnrow' },
            can ? h('button', { type: 'button', class: 'primary', 'data-k': 'apply', disabled: !!s.acting, text: s.acting === 'apply' ? 'Asking…' : 'Overwrite the original…',
              title: 'Asks first: you see every file and decide before anything is copied', onclick: overwrite }) : null,
            h('button', { type: 'button', 'data-k': 'del', disabled: !!s.acting || !!v.busy, text: 'Delete this room', onclick: () => { s.confirm = true; s.actErr = ''; render(); } })));
        }
        if (s.actErr) out.push(h('div', { class: 'err', role: 'alert', text: s.actErr }));
        return out;
      });

      show(el.filesHead, openRoom); show(list.el, openRoom);
      const skipped = v && Array.isArray(v.skipped_list) ? v.skipped_list : [], hist = v && Array.isArray(v.history) ? v.history : [];
      fill(el.extra, JSON.stringify([s.id, skipped, v ? v.skipped : 0, hist, Math.floor(Date.now() / 60000)]), () => {
        const out = [];
        if (skipped.length) {
          out.push(h('details', { class: 'wr-fold' }, h('summary', { text: `Not copied into the room (${Math.max(skipped.length, n0(v.skipped))})` }),
            h('div', { class: 'sub', text: 'Build output, vendored code, tool folders and very large files are left out of a room. Agents read them from the original.' }),
            h('div', { class: 'wr-skipped mono', text: skipped.join('\n') })));
        }
        if (hist.length) {
          out.push(h('h3', { class: 'wr-fileshead', text: 'Past overwrites' }));
          for (const rec of hist.slice().reverse()) {
            out.push(h('div', { class: 'wr-hist' },
              h('div', {}, h('b', { text: CBM.ago(rec.at) }), ` · ${historyLine(rec)}`, rec.by ? ` · approved ${whoText(rec.by)}` : ''),
              rec.backup ? h('div', { class: 'wr-src' }, 'Backups of the replaced files: ', h('span', { class: 'mono', text: rec.backup })) : null,
              rec.task && opts.openTask ? h('button', { type: 'button', class: 'small', 'data-k': 'task:' + rec.task + ':' + rec.at, text: 'Show the task', onclick: () => opts.openTask(rec.task) }) : null));
          }
        }
        return out;
      });
    }
    function render() {
      const open = !!s.id;
      show(el.list, !open); show(el.closed, !open); show(el.room, open);
      renderHead();
      if (open) renderRoom(); else renderList();
    }
    function showRoom(id) {
      id = id ? String(id) : '';
      if (id !== s.id) {
        s.id = id; s.view = null; s.viewErr = ''; s.confirm = false; s.actErr = ''; list.update(null);
        if (id) loadView();
      }
      load(3000).then(render);
      render();
    }
    // Called on the shared poll while the view is on screen: a room an agent is working in is read again more often.
    function poll() {
      const now = Date.now();
      if (!cache.busy && now - cache.at > 6000) load(0).then(render);
      if (s.id && !s.viewBusy && !s.acting && now - s.viewAt > (s.view && s.view.busy ? 4000 : 9000)) loadView();
      render();
    }
    return { el: root, show: showRoom, poll, refresh };
  }

  const reload = () => { cache.at = 0; return load(0); };
  CBM.workroom = { pure, panel, files, load, reload, room, on: (fn) => { listeners.add(fn); return () => listeners.delete(fn); } };
})();

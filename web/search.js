'use strict';
/* Search tab: ranked search over sections, files, functions, routes and dependencies; connections of the
   selected result; and a context bundle for an AI model. All text reaches the page through CBM.h / textContent. */
(() => {
  const { h } = CBM;
  const KINDS = [['section', 'Sections'], ['file', 'Files'], ['function', 'Functions'], ['route', 'Routes'],
    ['dependency', 'Dependencies']];
  const BUDGETS = [['8000', '8k chars'], ['24000', '24k chars'], ['60000', '60k chars']];
  const st = {
    q: '', project: '', kinds: new Set(KINDS.map((k) => k[0])), budget: '24000', results: null, error: '',
    busy: false, sel: null, conns: null, connErr: '', ctx: null, ctxErr: '', ctxBusy: false,
    seq: 0, cseq: 0, xseq: 0, timer: null, main: null, detail: null, ui: {},
  };

  const enc = encodeURIComponent;
  const where = (r) => r.file ? r.file + (r.line ? ':' + r.line : '') : (r.kind === 'section' ? r.name : r.section || '');
  const plain = (name) => String(name || '').split('.').pop();

  function openInMap(r) {
    if (r.kind === 'function' && r.file) CBM.openFunction(r.project, r.file, plain(r.name), r.line);
    else if (r.section != null && r.kind !== 'dependency') CBM.openSection(r.project, r.section);
    else CBM.openProject(r.project);
  }

  // ---------------------------------------------------------------- data
  function schedule(delay) {
    clearTimeout(st.timer);
    st.timer = setTimeout(run, delay);
  }

  async function run() {
    const q = st.q.trim();
    const mine = ++st.seq;
    st.sel = null; st.conns = null; st.connErr = '';
    if (!q) {
      st.results = null; st.error = ''; st.busy = false; st.ctx = null; st.ctxErr = ''; st.ctxBusy = false;
      st.cseq++;
      paint();
      return;
    }
    st.busy = true; st.error = '';
    paint();
    const kinds = st.kinds.size && st.kinds.size < KINDS.length ? '&kind=' + enc([...st.kinds].join(',')) : '';
    try {
      const r = await CBM.api(`/api/find?q=${enc(q)}&project=${enc(st.project)}${kinds}&limit=60`);
      if (mine !== st.seq) return;
      st.results = r.results || [];
    } catch (e) {
      if (mine !== st.seq) return;
      st.results = []; st.error = e.message;
    }
    st.busy = false;
    paint();
    loadContext();
  }

  async function loadContext() {
    const q = st.q.trim();
    const mine = ++st.cseq;
    if (!q) return;
    st.ctxBusy = true; st.ctxErr = '';
    paintDetail();
    try {
      const c = await CBM.api(`/api/context?q=${enc(q)}&project=${enc(st.project)}&budget=${enc(st.budget)}`);
      if (mine !== st.cseq) return;
      st.ctx = c;
    } catch (e) {
      if (mine !== st.cseq) return;
      st.ctx = null; st.ctxErr = e.message;
    }
    st.ctxBusy = false;
    paintDetail();
  }

  async function select(r) {
    st.sel = r; st.conns = null; st.connErr = '';
    const mine = ++st.xseq;
    paint();
    if (r.kind === 'dependency') return;
    const target = r.kind === 'function' ? r.name : r.kind === 'section' ? r.name : r.file;
    try {
      const c = await CBM.api(`/api/connections?project=${enc(r.project)}&target=${enc(target)}`);
      if (mine !== st.xseq) return;
      st.conns = c;
    } catch (e) {
      if (mine !== st.xseq) return;
      st.connErr = e.message;
    }
    paintDetail();
  }

  // ---------------------------------------------------------------- results
  function resultRow(r) {
    const on = st.sel && st.sel.kind === r.kind && st.sel.project === r.project && st.sel.name === r.name
      && st.sel.file === r.file && st.sel.line === r.line;
    return h('li', { class: 'sr-row' + (on ? ' on' : '') },
      h('button', { class: 'sr-hit', type: 'button', onclick: () => select(r) },
        h('span', { class: 'sr-name', text: r.kind === 'section' && r.name === '.' ? '(project root)' : r.name }),
        h('span', { class: 'sr-loc', text: r.project + ' · ' + where(r) }),
        r.why ? h('span', { class: 'sr-why', text: r.why }) : null,
        r.kind === 'section' && r.detail ? h('span', { class: 'sr-note', text: r.detail }) : null),
      h('button', { class: 'small sr-open', type: 'button', title: 'Open in the map', onclick: () => openInMap(r), text: 'Map' }));
  }

  function paintResults() {
    const box = st.ui.results;
    if (!box) return;
    box.replaceChildren();
    if (st.busy && !st.results) { box.append(h('p', { class: 'sub', text: 'Searching…' })); return; }
    if (st.error) { box.append(h('p', { class: 'err', text: st.error })); return; }
    if (!st.q.trim()) {
      box.append(h('p', { class: 'sub', text: 'Type a function, file, folder or a description such as "where is the GPS parsing". Results are ranked across every project.' }));
      return;
    }
    if (!st.results) return;
    if (!st.results.length) { box.append(h('p', { class: 'sub', text: 'No matches.' })); return; }
    for (const [kind, label] of KINDS) {
      const rows = st.results.filter((r) => r.kind === kind);
      if (!rows.length) continue;
      box.append(h('div', { class: 'sr-group' }, h('h4', { text: `${label} (${rows.length})` }),
        h('ul', { class: 'list sr-list' }, rows.map(resultRow))));
    }
  }

  // ---------------------------------------------------------------- detail panel
  function refList(title, rows, fmt) {
    if (!rows || !rows.length) return null;
    const cap = 30;
    return h('div', { class: 'sr-refs' }, h('h5', { text: `${title} (${rows.length})` }),
      h('ul', { class: 'list' }, rows.slice(0, cap).map(fmt), rows.length > cap
        ? h('li', { class: 'sub', text: `… ${rows.length - cap} more` }) : null));
  }

  function fnRef(r) {
    const item = { kind: 'function', project: r.project, section: r.section, file: r.file, name: r.name, line: r.line };
    return h('li', { class: 'sr-ref' },
      h('button', { class: 'sr-link', type: 'button', onclick: () => select(item) },
        h('b', { text: r.name }), h('span', { class: 'sr-loc', text: ' ' + r.file + ':' + r.line })),
      h('button', { class: 'small sr-open', type: 'button', onclick: () => openInMap(item), text: 'Map' }));
  }

  function fileRef(r) {
    const item = { kind: 'file', project: r.project, section: r.section, file: r.file, name: r.file.split('/').pop(), line: null };
    return h('li', { class: 'sr-ref' },
      h('button', { class: 'sr-link', type: 'button', onclick: () => select(item) },
        h('span', { text: r.file }), r.route ? h('span', { class: 'sr-loc', text: ' ' + r.route }) : null),
      h('button', { class: 'small sr-open', type: 'button', onclick: () => openInMap(item), text: 'Map' }));
  }

  function secRef(project, r) {
    const item = { kind: 'section', project, section: r.section, file: null, name: r.section, line: null };
    return h('li', { class: 'sr-ref' },
      h('button', { class: 'sr-link', type: 'button', onclick: () => select(item) },
        h('span', { text: r.section }),
        h('span', { class: 'sr-loc', text: ` imports ${r.imports}, calls ${r.calls}, http ${r.http}` })),
      h('button', { class: 'small sr-open', type: 'button', onclick: () => openInMap(item), text: 'Map' }));
  }

  function textList(title, arr) {
    return arr && arr.length ? h('div', { class: 'sr-refs' }, h('h5', { text: title }),
      h('p', { class: 'sr-plain', text: arr.slice(0, 40).join(', ') })) : null;
  }

  function connectionsBox() {
    const box = h('section', { class: 'sr-box' }, h('h3', { text: 'Connections' }));
    const r = st.sel;
    if (!r) {
      box.append(h('p', { class: 'sub', text: 'Select a result to see what calls it, what it calls, and what it imports.' }));
      return box;
    }
    box.append(h('div', { class: 'sr-selhead' },
      h('div', {}, h('b', { text: r.name }), h('div', { class: 'sr-loc', text: r.project + ' · ' + where(r) })),
      h('button', { class: 'small', type: 'button', onclick: () => openInMap(r), text: 'Open in map' })));
    if (r.kind === 'dependency') {
      box.append(h('p', { class: 'sub', text: r.detail || 'External dependency.' }));
      return box;
    }
    if (st.connErr) { box.append(h('p', { class: 'err', text: st.connErr })); return box; }
    if (!st.conns) { box.append(h('p', { class: 'sub', text: 'Loading…' })); return box; }
    const ms = st.conns.matches || [];
    if (!ms.length) box.append(h('p', { class: 'sub', text: st.conns.error || 'No connections found.' }));
    for (const m of ms) {
      if (ms.length > 1 && m.kind === 'function') box.append(h('div', { class: 'sr-loc', text: `${m.file}:${m.line}` }));
      if (m.kind === 'function') {
        box.append(m.signature ? h('code', { class: 'sr-sig', text: m.signature }) : null,
          refList('Called by', m.callers, fnRef), refList('Calls', m.callees, fnRef), textList('Routes in file', m.routes));
        if (!m.callers.length && !m.callees.length) box.append(h('p', { class: 'sub', text: 'No calls linked to or from this function.' }));
      } else if (m.kind === 'file') {
        box.append(refList('Imports', m.imports, fileRef), refList('Imported by', m.imported_by, fileRef),
          refList('Calls routes in', m.calls_routes_in, fileRef), refList('Served to', m.called_over_http_by, fileRef),
          textList('Defines routes', m.routes), textList('Requests', m.requests), textList('External', m.external));
        if (!m.imports.length && !m.imported_by.length) box.append(h('p', { class: 'sub', text: 'No linked imports.' }));
      } else {
        box.append(refList('Uses', m.uses, (x) => secRef(m.project, x)), refList('Used by', m.used_by, (x) => secRef(m.project, x)),
          textList('Routes', m.routes), textList('External', m.external));
      }
    }
    return box;
  }

  async function copy(text, btn) {
    try {
      await navigator.clipboard.writeText(text);
    } catch (e) {
      const ta = h('textarea', { style: 'position:fixed;opacity:0' });
      ta.value = text;
      document.body.append(ta);
      ta.select();
      try { document.execCommand('copy'); } catch (e2) { CBM.toast('Copy failed'); ta.remove(); return; }
      ta.remove();
    }
    btn.textContent = 'Copied';
    setTimeout(() => { btn.textContent = 'Copy'; }, 1500);
  }

  function contextBox() {
    const box = h('section', { class: 'sr-box' }, h('h3', { text: 'Context for a model' }));
    if (!st.q.trim()) {
      box.append(h('p', { class: 'sub', text: 'Search for a task to build a bundle of notes, function source and file paths to paste into a model prompt.' }));
      return box;
    }
    const sel = h('select', { class: 'sr-budget', 'aria-label': 'Bundle size', onchange: (e) => { st.budget = e.target.value; loadContext(); } },
      BUDGETS.map(([v, l]) => h('option', { value: v, selected: v === st.budget ? true : null, text: l })));
    const c = st.ctx;
    const btn = h('button', { class: 'primary', type: 'button', disabled: c ? null : true, text: 'Copy' });
    if (c) btn.addEventListener('click', () => copy(c.text, btn));
    box.append(h('div', { class: 'sr-ctxbar' }, sel, btn,
      h('span', { class: 'sub', text: st.ctxBusy ? 'Building…' : c ? `${CBM.num(c.chars)} chars` : '' })));
    if (st.ctxErr) { box.append(h('p', { class: 'err', text: st.ctxErr })); return box; }
    if (!c) return box;
    const pulled = [];
    if (c.sections.length) pulled.push(h('div', {}, h('b', { text: `${c.sections.length} sections: ` }),
      c.sections.map((s) => s.project + '/' + s.section).join(', ')));
    if (c.functions.length) pulled.push(h('div', {}, h('b', { text: `${c.functions.length} functions: ` }),
      c.functions.map((f) => f.name).join(', ')));
    if (c.files.length) pulled.push(h('div', {}, h('b', { text: `${c.files.length} files listed` })));
    box.append(h('div', { class: 'sr-pulled sub' }, pulled), h('pre', { class: 'sr-ctxtext', text: c.text }));
    return box;
  }

  function paintDetail() {
    if (!st.detail) return;
    st.detail.replaceChildren(h('div', { class: 'sr-detail' }, connectionsBox(), contextBox()));
  }

  function paint() {
    paintResults();
    paintDetail();
  }

  // ---------------------------------------------------------------- layout
  function chips() {
    return h('div', { class: 'sr-chips' }, KINDS.map(([k, label]) => {
      const b = h('button', { class: 'sr-chip' + (st.kinds.has(k) ? ' on' : ''), type: 'button', 'aria-pressed': st.kinds.has(k) ? 'true' : 'false',
        text: label, onclick: () => {
          if (st.kinds.has(k)) { if (st.kinds.size > 1) st.kinds.delete(k); } else st.kinds.add(k);
          for (const el of b.parentNode.children) {
            const on = st.kinds.has(KINDS[[...b.parentNode.children].indexOf(el)][0]);
            el.classList.toggle('on', on);
            el.setAttribute('aria-pressed', on ? 'true' : 'false');
          }
          schedule(0);
        } });
      return b;
    }));
  }

  function projectSelect() {
    const names = ((CBM.S.ws && CBM.S.ws.projects) || []).map((p) => p.name);
    return h('select', { class: 'sr-project', 'aria-label': 'Project filter', onchange: (e) => { st.project = e.target.value; schedule(0); } },
      h('option', { value: '', text: 'All projects' }),
      names.map((n) => h('option', { value: n, selected: n === st.project ? true : null, text: n })));
  }

  CBM.registerMode('search', {
    label: 'Search',
    render(main, detail) {
      const p = CBM.params() || {};
      if (p.q != null && p.q !== st.q && !st.main) st.q = p.q;
      st.main = main; st.detail = detail;
      const input = h('input', { class: 'sr-q', type: 'search', placeholder: 'Search functions, files, folders, or describe what you need', value: st.q,
        autocomplete: 'off', spellcheck: 'false', 'aria-label': 'Search query',
        oninput: (e) => { st.q = e.target.value; schedule(250); },
        onkeydown: (e) => { if (e.key === 'Enter') schedule(0); } });
      st.ui.results = h('div', { class: 'sr-results' });
      main.replaceChildren(h('div', { class: 'sr-main' },
        h('div', { class: 'sr-bar' }, input, projectSelect()), chips(), st.ui.results));
      paint();
      if (st.q.trim() && st.results == null && !st.busy) schedule(0);
      if (!('ontouchstart' in window)) input.focus();
    },
  });
})();

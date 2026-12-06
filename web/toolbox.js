'use strict';
/* Toolbox Agent, Permission Broker Queue, Working Memory & Connections/MCP Manager */
(function () {
  const CBM = window.CBM;
  if (!CBM) return;
  const h = CBM.h;

  const FEATS = [
    ['internet_api', 'Internet APIs', 'Outbound HTTP requests (http_request) with SSRF protection + Toolbox severity gating.'],
    ['device_access', 'Full Device Access', 'Direct PC file writes (write_pc_file) & Windows app launches (run_pc_app) gated by approval.'],
    ['coding_platforms', 'Coding Platforms (GitHub)', 'GitHub REST API (repos, issues, PRs) using your locally stored token.'],
    ['mcp_client', 'MCP Client Servers', 'Connect external/local MCP servers (stdio or HTTP) so agents can call their tools.'],
  ];

  const st = {
    tb: null, ig: null, main: null, detail: null, err: '',
    notes: {}, ghTok: '',
    mcp: { name: '', transport: 'stdio', command: '', args: '', url: '' },
  };

  async function load() {
    try {
      const [tb, ig] = await Promise.all([CBM.api('/api/toolbox'), CBM.api('/api/integrations')]);
      st.tb = tb; st.ig = ig; st.err = '';
    } catch (e) {
      st.err = e.message || 'Could not load Toolbox';
    }
    paint();
  }

  async function answer(id, decision) {
    try {
      await CBM.api('/api/toolbox/answer', { id, decision, note: st.notes[id] || '' });
      delete st.notes[id];
      CBM.toast('Recorded: ' + decision);
      await load();
    } catch (e) { CBM.toast(e.message); }
  }

  async function toggleFeat(key, on) {
    try {
      st.ig = await CBM.api('/api/integrations/toggle', { [key]: on });
      CBM.toast(`${key}: ${on ? 'ON' : 'OFF'}`);
      paint();
    } catch (e) { CBM.toast(e.message); }
  }

  async function saveGhToken(remove) {
    try {
      st.ig = await CBM.api('/api/integrations/secret', { key: 'github_token', value: remove ? '' : st.ghTok, remove: !!remove });
      st.ghTok = '';
      CBM.toast(remove ? 'GitHub token cleared' : 'GitHub token saved locally');
      paint();
    } catch (e) { CBM.toast(e.message); }
  }

  async function saveMcp() {
    const f = st.mcp;
    try {
      st.ig = await CBM.api('/api/integrations/mcp', {
        name: f.name, transport: f.transport, command: f.command, args: f.args, url: f.url, enabled: true,
      });
      st.mcp = { name: '', transport: 'stdio', command: '', args: '', url: '' };
      CBM.toast('MCP server saved');
      paint();
    } catch (e) { CBM.toast(e.message); }
  }

  async function discoverMcp(name) {
    try {
      const r = await CBM.api('/api/integrations/mcp/discover', { name });
      CBM.toast(`Discovered ${(r.tools || []).length} tool(s) on ${name}`);
      await load();
    } catch (e) { CBM.toast(e.message); }
  }

  async function removeMcp(name) {
    try {
      st.ig = await CBM.api('/api/integrations/mcp', { name, remove: true });
      CBM.toast('Removed MCP server ' + name);
      paint();
    } catch (e) { CBM.toast(e.message); }
  }

  async function removeRule(pattern) {
    try {
      await CBM.api('/api/toolbox/rule', { pattern, remove: true });
      CBM.toast('Rule removed');
      await load();
    } catch (e) { CBM.toast(e.message); }
  }

  function paint() {
    if (!st.main || !st.main.isConnected || CBM.S.route.m !== 'toolbox') return;
    const activeEl = document.activeElement;
    if (activeEl && st.main.contains(activeEl) && (activeEl.tagName === 'INPUT' || activeEl.tagName === 'SELECT')) return;

    const tb = st.tb || { pending: [], memory: [], rules: [], can_answer: false };
    const ig = st.ig || { features: {}, mcp_servers: [], can_change: false, github_token_set: false };
    const dis = ig.can_change ? null : true;

    const queueBox = h('section', { class: 'tb-box' },
      h('h3', { text: `❯ Permission Queue (${tb.pending.length} waiting)` }),
      tb.pending.length ? tb.pending.map((p) => {
        const a = p.assessment || {};
        const crit = (a.score || 0) >= 75;
        return h('div', { class: 'tb-req' },
          h('div', { class: 'tb-line' },
            h('span', { class: 'tb-sev ' + (a.tier || 'high'), text: `${a.score ?? '?'}/100 · ${(a.tier || 'high').toUpperCase()}` }),
            h('b', { class: 'mono', text: `${p.tool} ${p.target || ''}` }),
            h('span', { class: 'tb-sub', style: 'margin-left:auto', text: `agent: ${p.agent} · ${CBM.ago(p.at)}` })),
          h('div', { class: 'tb-sub', text: `Agent's reason: "${p.why || '(none)'}"` }),
          p.expected_effect ? h('div', { class: 'tb-sub', text: `Expected effect: ${p.expected_effect}` }) : null,
          h('div', { class: 'tb-insight' },
            h('b', { text: `Toolbox Agent (${a.by || 'rules'}): ` }),
            h('span', { text: a.insight || a.summary || '' }),
            (a.risks || []).length ? h('div', { class: 'tb-sub', text: 'Risks: ' + a.risks.join(' · ') }) : null,
            a.precedent ? h('div', { class: 'tb-sub', text: 'Working memory: ' + a.precedent.summary }) : null),
          h('div', { class: 'tb-form' },
            h('input', { class: 'tb-in', value: st.notes[p.id] || '', placeholder: 'Optional note to agent & working memory (e.g. "use D:\\Exports")',
              oninput: (e) => { st.notes[p.id] = e.target.value; } })),
          h('div', { class: 'tb-acts' },
            h('button', { class: 'small primary', disabled: tb.can_answer ? null : true, onclick: () => answer(p.id, 'allow_once') }, 'Allow once'),
            h('button', { class: 'small', disabled: tb.can_answer ? null : true, onclick: () => answer(p.id, 'allow_job') }, 'Allow for job'),
            !crit ? h('button', { class: 'small', disabled: tb.can_answer ? null : true, onclick: () => answer(p.id, 'always') }, 'Always allow') : null,
            h('button', { class: 'small danger', disabled: tb.can_answer ? null : true, onclick: () => answer(p.id, 'reject') }, 'Reject'),
            h('button', { class: 'small danger', disabled: tb.can_answer ? null : true, onclick: () => answer(p.id, 'never') }, 'Never allow')));
      }) : h('div', { class: 'tb-sub', text: 'No tool requests waiting for approval right now. Low-severity read/discovery calls run automatically.' }));

    const featBox = h('section', { class: 'tb-box' },
      h('h3', { text: '❯ Connections & Capabilities (Opt-In)' }),
      h('div', { class: 'tb-grid' }, FEATS.map(([key, title, desc]) => {
        const on = !!ig.features[key];
        return h('div', { class: 'tb-card' + (on ? ' on' : '') },
          h('div', { class: 'tb-line' },
            h('b', { text: title }),
            h('span', { class: 'tb-sev ' + (on ? 'low' : 'medium'), style: 'margin-left:auto', text: on ? 'ON' : 'OFF' })),
          h('div', { class: 'tb-sub', text: desc }),
          h('div', { class: 'tb-acts' },
            h('button', { class: 'small' + (on ? '' : ' primary'), disabled: dis, onclick: () => toggleFeat(key, !on) }, on ? 'Disable' : 'Enable')));
      })),
      h('div', { class: 'tb-row', style: 'margin-top:10px' },
        h('div', { class: 'tb-line' },
          h('b', { text: 'GitHub Personal Access Token' }),
          h('span', { class: 'tb-sev ' + (ig.github_token_set ? 'low' : 'medium'), text: ig.github_token_set ? 'configured' : 'not set' })),
        h('div', { class: 'tb-form' },
          h('input', { class: 'tb-in', type: 'password', autocomplete: 'new-password', value: st.ghTok,
            placeholder: 'ghp_... (stored locally in data/integrations/secrets.json, never shown back)',
            oninput: (e) => { st.ghTok = e.target.value; } }),
          h('button', { class: 'small primary', disabled: dis, onclick: () => saveGhToken(false) }, 'Save token'),
          ig.github_token_set ? h('button', { class: 'small danger', disabled: dis, onclick: () => saveGhToken(true) }, 'Clear') : null)));

    const mcpBox = h('section', { class: 'tb-box' },
      h('h3', { text: `❯ MCP Client Servers (${(ig.mcp_servers || []).length})` }),
      (ig.mcp_servers || []).length ? ig.mcp_servers.map((s) => h('div', { class: 'tb-row' },
        h('div', { class: 'tb-line' },
          h('b', { class: 'mono', text: s.name }),
          h('span', { class: 'tb-sev ' + (s.enabled ? 'low' : 'medium'), text: s.transport }),
          h('span', { class: 'tb-sub mono', text: s.transport === 'stdio' ? `${s.command} ${(s.args || []).join(' ')}` : s.url })),
        h('div', { class: 'tb-sub', text: (s.tools || []).length ? 'Tools: ' + s.tools.map((t) => t.name).join(', ') : 'Click Discover Tools to inspect capabilities.' }),
        h('div', { class: 'tb-acts' },
          h('button', { class: 'small', disabled: dis, onclick: () => discoverMcp(s.name) }, 'Discover Tools'),
          h('button', { class: 'small danger', disabled: dis, onclick: () => removeMcp(s.name) }, 'Remove'))))
        : h('div', { class: 'tb-sub', text: 'No external MCP servers added yet. Add any local stdio or HTTP MCP server below.' }),
      h('div', { class: 'tb-form' },
        h('input', { class: 'tb-in', value: st.mcp.name, placeholder: 'Name (e.g. github, calendar)', oninput: (e) => { st.mcp.name = e.target.value; } }),
        h('select', { class: 'tb-in', style: 'flex:0 0 110px', onchange: (e) => { st.mcp.transport = e.target.value; paint(); } },
          h('option', { value: 'stdio', selected: st.mcp.transport === 'stdio' ? true : null, text: 'stdio' }),
          h('option', { value: 'http', selected: st.mcp.transport === 'http' ? true : null, text: 'http' })),
        st.mcp.transport === 'stdio'
          ? [h('input', { class: 'tb-in', value: st.mcp.command, placeholder: 'Command (e.g. npx or python)', oninput: (e) => { st.mcp.command = e.target.value; } }),
             h('input', { class: 'tb-in', value: st.mcp.args, placeholder: 'Args (space-separated)', oninput: (e) => { st.mcp.args = e.target.value; } })]
          : h('input', { class: 'tb-in', value: st.mcp.url, placeholder: 'MCP HTTP URL (https://...)', oninput: (e) => { st.mcp.url = e.target.value; } }),
        h('button', { class: 'small primary', disabled: dis, onclick: saveMcp }, 'Add MCP Server')));

    const memBox = h('section', { class: 'tb-box' },
      h('h3', { text: `❯ Working Memory (${tb.memory.length} recent) & Standing Rules (${tb.rules.length})` }),
      tb.rules.length ? tb.rules.map((r) => h('div', { class: 'tb-row' },
        h('div', { class: 'tb-line' },
          h('span', { class: 'tb-sev ' + (r.decision === 'always' ? 'low' : 'critical'), text: r.decision }),
          h('span', { class: 'mono', text: r.pattern }),
          r.note ? h('span', { class: 'tb-sub', text: `— ${r.note}` }) : null,
          h('button', { class: 'small danger', style: 'margin-left:auto', disabled: tb.can_answer ? null : true, onclick: () => removeRule(r.pattern) }, 'Remove')))) : null,
      tb.memory.length ? tb.memory.slice(0, 15).map((m) => h('div', { class: 'tb-row' },
        h('div', { class: 'tb-line' },
          h('span', { class: 'tb-sev ' + (m.tier || 'low'), text: `${m.score}/100` }),
          h('b', { class: 'mono', text: `${m.tool} ${m.target || ''}` }),
          h('span', { class: 'tb-sub', text: `→ ${m.decision} (${m.decided_by})` }),
          h('span', { class: 'tb-sub', style: 'margin-left:auto', text: CBM.ago(m.at) })),
        m.user_note ? h('div', { class: 'tb-sub', text: `Note: "${m.user_note}"` }) : null))
        : h('div', { class: 'tb-sub', text: 'No decisions recorded in working memory yet.' }));

    st.main.replaceChildren(h('div', { class: 'tb-wrap' },
      st.err ? h('div', { class: 'tb-sev critical', text: st.err }) : null,
      queueBox, featBox, mcpBox, memBox));

    if (st.detail && st.detail.isConnected) {
      st.detail.replaceChildren(h('div', { class: 'cr-side' },
        h('h2', { text: 'Toolbox Security Model' }),
        h('p', { text: 'Every privileged tool call (host PC writes, Windows apps, external APIs, GitHub, and MCP servers) is scored 0–100 by deterministic rules plus the resident local Ollama Toolbox Agent.' }),
        h('p', { text: 'The Toolbox Agent can raise severity when arguments look risky, but can never lower it below the deterministic floor. Critical actions (75–100) always require explicit human approval.' }),
        h('p', { text: 'Every approval, rejection, and note is saved to Working Memory so the Dispatcher and agents learn your preferences and never nag repeatedly.' })));
    }
  }

  CBM.registerMode('toolbox', {
    label: 'Toolbox',
    badge: (ws) => (ws && ws.toolbox ? ws.toolbox.pending || 0 : 0),
    render(main, detail) {
      st.main = main; st.detail = detail;
      paint();
      load();
    },
    poll() {
      if (CBM.S.route.m === 'toolbox') load();
    },
  });
})();

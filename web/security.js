'use strict';
/* Security tab: who was turned away, who is blocked, what was noticed, and Harbor's Sentry beside it.

   Two guards are shown and managed here:
     - "Phone access": this manager's own guard of its phone listeners (cbm/security.py): refused requests,
       lockouts and blocks, what each paired phone asked for, and the connection watcher.
     - "Harbor Sentry": the attack watch of the Harbor server on this PC (port scans, failed sign-ins, probes).
       The manager reads what Sentry writes for it and passes on what you ask; it holds none of Harbor's passwords.

   The PC answers this tab at the PC itself and to a paired phone that comes in over Tailscale, nowhere else.
   The two switches that need administrator rights are asked for here and approved with your fingerprint in the app.
   Talks only to window.CBM and /api/security*. All text reaches the page through CBM.h / textContent. */
(function () {
  const CBM = window.CBM;
  if (!CBM) return;
  const h = CBM.h;
  const enc = encodeURIComponent;

  const TABS = [['overview', 'Overview'], ['blocked', 'Blocked'], ['attackers', 'Attackers'], ['refused', 'Refused requests'],
    ['events', 'Events'], ['phones', 'Phone activity'], ['allow', 'Never block'], ['switches', 'Switches']];
  const RANGES = [[24, 'Last 24 hours'], [168, 'Last 7 days'], [720, 'Last 30 days']];
  const FOR = [[1, '1 hour'], [24, '1 day'], [168, '7 days'], [720, '30 days'], [8760, '1 year']];
  const KIND = {
    no_token: 'no token', bad_token: 'wrong token', bad_pair: 'wrong pairing code', trap: 'asked for a trap page',
    exploit: 'sent an exploit string', throttled: 'locked out for a minute', banned: 'blocked, tried again',
    forged: 'forged request', not_near: 'not from the home network', bad_request: 'malformed request', oversize: 'oversized request',
    refused: 'refused', honeypot: 'asked for a trap page', exploit_probe: 'sent an exploit string', auth_fail: 'failed sign-in',
    http_4xx: 'refused request', http_scan: 'scanning for pages', port_scan: 'port scan', brute_force: 'password guessing',
    forged_request: 'forged request', infected_device: 'a home device may be infected',
    ban: 'blocked', unban: 'unblocked', allow: 'added to never-block', disallow: 'taken off never-block',
    new_address: 'a phone used a new network', harbor_command: 'you asked Harbor', switch_asked: 'a switch was asked for',
    listeners: 'listeners', listener_opened: 'a listener opened', listener_closed: 'a listener closed', inbound: 'connection in',
    inbound_unexpected: 'unexpected connection in', outbound: 'connection out', outbound_internet: 'the manager called the internet',
  };
  const SOURCE = { firewall: 'Firewall', weblog: 'Website route', http: 'Harbor server', logon: 'Windows sign-in', phone: 'Phone',
    dns: 'DNS filter', control: 'You', manager: 'Phone access' };
  const EVENT_FILTERS = [['all', 'All'], ['alerts', 'Alerts'], ['ports', 'Port scans'], ['web', 'Website route'],
    ['logons', 'Sign-ins'], ['changes', 'Your changes'], ['watcher', 'Connection watcher']];

  const st = { tab: 'overview', hours: 24, sum: null, harbor: null, log: {}, err: '', denied: null, main: null, busy: false,
    at: 0, pending: {}, open: '', filter: 'all', where: 'both', asked: null, confirm: null };

  /* ---------------------------------------------------------------- small helpers */
  const kind = (k) => KIND[k] || String(k || '').replace(/_/g, ' ');
  const pad = (n) => String(n).padStart(2, '0');
  function when(ts) {
    if (!ts) return '';
    const d = new Date(ts * 1000), now = new Date();
    const hm = pad(d.getHours()) + ':' + pad(d.getMinutes());
    if (d.toDateString() === now.toDateString()) return hm;
    return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' }) + ' ' + hm;
  }
  function left(until) {
    const s = until - Date.now() / 1000;
    if (s <= 0) return 'ending now';
    if (s < 5400) return Math.max(1, Math.round(s / 60)) + ' min left';
    if (s < 129600) return Math.round(s / 3600) + ' h left';
    return Math.round(s / 86400) + ' days left';
  }
  const pill = (text, tone) => h('span', { class: 'sec-pill' + (tone ? ' ' + tone : ''), text });
  const btn = (label, fn, cls) => h('button', { class: 'small' + (cls ? ' ' + cls : ''), onclick: fn }, label);
  const none = (text) => h('div', { class: 'sec-none', text });
  const box = (title, ...kids) => h('section', { class: 'sec-box' }, title ? h('h3', { text: title }) : null, kids);
  const row = (...kids) => h('div', { class: 'sec-row' }, kids);
  const facts = (...kids) => h('div', { class: 'sec-facts' }, kids.filter(Boolean));
  const linked = () => !!(st.harbor && st.harbor.linked);
  const hstat = () => (st.harbor && st.harbor.status) || {};

  /* ---------------------------------------------------------------- asking the PC */
  // The tab is answered at the PC and over Tailscale only. Anywhere else the answer is a refusal, and it comes in
  // two shapes: the manager's own (403 with the route's name, on the home network) and the website front door's
  // (404 "Not found" as plain text, because /api/security is not on its list). Both mean the same thing here.
  class RouteRefused extends Error {
    constructor(route) { super('not over this route'); this.route = route; }
  }
  async function pc(path, body) {
    let r;
    try {
      r = await fetch(path, body ? { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CBM': '1' }, body: JSON.stringify(body) } : undefined);
    } catch (e) { throw new Error('the PC could not be reached'); }
    let j = null;
    try { j = await r.json(); } catch (e) { j = null; }
    if (r.status === 403 && j && 'route' in j) throw new RouteRefused(j.route || '');
    if (r.status === 404) throw new RouteRefused('web');
    if (!r.ok) throw new Error((j && j.error) || `the PC answered ${r.status}`);
    if (!j || typeof j !== 'object') throw new Error('the PC sent something this page cannot read');
    return j;
  }
  const ROUTE_NAME = { web: 'your website', lan: 'your home Wi-Fi', tailscale: 'Tailscale', local: 'the PC itself' };

  /* ---------------------------------------------------------------- loading */
  async function load(force) {
    if (st.busy) return;
    const fast = Object.keys(st.pending).length > 0;
    if (!force && Date.now() - st.at < (fast ? 1500 : 10000)) return;
    st.busy = true;
    try {
      const [sum, harbor] = await Promise.all([pc('/api/security?hours=' + st.hours), pc('/api/security/harbor')]);
      st.sum = sum; st.harbor = harbor; st.err = ''; st.denied = null;
      if (st.tab === 'events' || st.tab === 'overview') await loadLog('events', true);
      if (st.tab === 'refused') await loadLog('attacks', true);
      settle();
    } catch (e) {
      if (e instanceof RouteRefused) { st.denied = { route: e.route }; st.sum = null; st.harbor = null; } else st.err = e.message;
    }
    st.at = Date.now(); st.busy = false;
    paint(!force);
  }
  async function loadLog(name, quiet) {
    try {
      st.log[name] = await pc(`/api/security/log?name=${name}&hours=${st.hours}&limit=400`);
    } catch (e) { if (!quiet) CBM.toast(said403(e)); }
  }
  const said403 = (e) => (e instanceof RouteRefused ? 'Security is managed at the PC or over Tailscale, not over this route' : e.message);

  // What became of what was asked of Harbor: it answers in the "done" list of its state, a second or two later.
  function settle() {
    const done = (st.harbor && st.harbor.done) || [];
    for (const id of Object.keys(st.pending)) {
      const p = st.pending[id];
      const d = done.find((x) => x.id === id);
      if (d) {
        delete st.pending[id];
        if (p.quiet) continue;
        CBM.toast(d.ok ? `Harbor: ${p.label} done` + (d.mode && /shadow/.test(d.mode) ? ' (recorded; blocking at the firewall is off)' : '')
          : `Harbor did not ${p.label}: ${d.why || 'no reason given'}`);
      } else if (Date.now() - p.at > 25000) {
        delete st.pending[id];
        if (!p.quiet) CBM.toast(`Harbor has not answered "${p.label}". Is the Harbor server running?`);
      }
    }
  }

  /* ---------------------------------------------------------------- actions */
  async function act(fn) {
    try { await fn(); } catch (e) { CBM.toast(said403(e)); }
    await load(true);
  }
  const blockHere = (address, hours) => pc('/api/security/ban', { address, hours }).then(() => CBM.toast(`${address} is blocked on the phone listeners`));
  const unblockHere = (address) => pc('/api/security/unban', { address }).then((r) => CBM.toast(r.ok ? `${address} is no longer blocked` : `${address} was not blocked here`));
  async function harbor(doWhat, ip, more, label, quiet) {
    if (!linked()) throw new Error('Harbor is not linked to this page yet (see Switches).');
    const r = await pc('/api/security/harbor', { do: doWhat, ip, ...(more || {}) });
    st.pending[r.id] = { label: label || doWhat, at: Date.now(), quiet: !!quiet };
  }
  function block(address, hours, where) {
    return act(async () => {
      if (where !== 'harbor') await blockHere(address, hours);
      if (where !== 'here' && linked()) await harbor('ban', address, { hours }, `block ${address}`);
    });
  }
  function unblock(address) {
    return act(async () => {
      await unblockHere(address).catch(() => {});
      if (linked()) await harbor('unban', address, null, `unblock ${address}`, true);
    });
  }
  // Asked on the page itself, not with a browser dialog: the app's page view does not always show those.
  function ask(text, yes, fn) { st.confirm = { text, yes, fn }; paint(); }
  function confirmSheet() {
    const c = st.confirm;
    if (!c) return null;
    const close = () => { st.confirm = null; paint(); };
    return h('div', { class: 'sec-confirm', role: 'alertdialog', 'aria-label': 'Please confirm' }, h('div', { text: c.text }),
      h('div', { class: 'sec-acts' }, h('button', { class: 'primary', onclick: () => { st.confirm = null; c.fn(); paint(); } }, c.yes),
        h('button', { onclick: close }, 'Cancel')));
  }

  function flip(name, on, question) { ask(question, name === 'link' ? 'Link Harbor' : on ? 'Turn on' : 'Turn off', () => flipNow(name, on)); }
  async function flipNow(name, on) {
    try {
      const r = await pc('/api/security/switch', { switch: name, on });
      st.asked = { id: r.request, name, on, at: Date.now() };
      const el = CBM.elevate;
      if (el && el.bridge && el.bridge()) { CBM.toast('Approve it with your fingerprint'); el.approve(r.request); }
      else CBM.toast('Waiting for your fingerprint: open the Dispatch app on your phone to approve it');
    } catch (e) { CBM.toast(said403(e)); }
    await load(true);
  }

  /* ---------------------------------------------------------------- pieces */
  function addressActions(address, opts) {
    const o = opts || {};
    const out = [];
    if (o.own) out.push(pill('yours: never blocked', 'ok'));
    else if (o.banned) out.push(btn('Unblock', () => unblock(address)));
    else out.push(btn('Block', () => block(address, 24, 'both'), 'danger'));
    if (linked() && o.trace) out.push(btn('Trace', () => act(() => harbor('trace', address, null, `trace ${address}`))));
    if (linked() && o.allow) out.push(btn('Never block', () => ask(`Never block ${address}? Harbor's Sentry will not ban it, whatever it does.`,
      'Never block', () => act(() => harbor('allow', address, null, `never block ${address}`)))));
    return out;
  }

  function blockForm() {
    const ip = h('input', { class: 'sec-in', type: 'text', placeholder: 'Address, e.g. 203.0.113.9', 'aria-label': 'Address to block',
      autocomplete: 'off', spellcheck: 'false', inputmode: 'text' });
    const dur = h('select', { class: 'sec-sel', 'aria-label': 'For how long' }, FOR.map(([v, t]) => h('option', { value: v, selected: v === 24 ? true : null, text: t })));
    const where = h('select', { class: 'sec-sel', 'aria-label': 'Where' },
      [['both', 'Everywhere'], ['here', 'Phone access only'], ['harbor', 'Harbor only']].map(([v, t]) => h('option', { value: v, text: t })));
    const go = () => { const a = ip.value.trim(); if (!a) return CBM.toast('Enter an address'); block(a, Number(dur.value), where.value); };
    return h('div', { class: 'sec-form' }, ip, dur, where, h('button', { class: 'primary', onclick: go }, 'Block'));
  }

  // Harbor's half of the tab is empty until Harbor is linked. Said once, at the top, with the button that does it.
  function linkBox() {
    const hb = st.harbor || {};
    if (!st.harbor || hb.linked) return null;
    const sw = hb.switches || {};
    const asked = st.asked && st.asked.name === 'link' && Date.now() - st.asked.at < 300000 ? st.asked : null;
    const inApp = !!(CBM.elevate && CBM.elevate.bridge && CBM.elevate.bridge());
    return h('div', { class: 'sec-warn' },
      h('div', {}, h('b', { text: 'Harbor Sentry is not linked to this tab yet.' })),
      h('p', { text: 'Nothing is wrong: this is a one-time step. Until it is done the tab shows the phone listeners only, with no port scans, Windows sign-in attempts or Harbor bans.' }),
      h('p', { text: 'Linking adds two lines to Harbor\'s settings (a copy is kept), has Windows log the packets it drops so port scans can be noticed, and restarts Harbor, so DNS at home pauses for a few seconds. It needs administrator rights, which you give with your fingerprint.' }),
      asked ? h('p', {}, h('b', { text: `Request ${asked.id} is waiting for your fingerprint. ` }), inApp ? '' : 'Open the Dispatch app on your phone to approve it.') : null,
      sw.can ? h('div', { class: 'sec-acts' },
        asked && inApp ? h('button', { class: 'primary', onclick: () => CBM.elevate.approve(asked.id) }, 'Approve with fingerprint')
          : h('button', { class: 'primary', onclick: () => flip('link', true, 'Link Harbor\'s Sentry to this tab and turn on the port-scan log? Harbor restarts.') }, asked ? 'Ask again' : 'Link Harbor'))
        : h('p', { text: `It cannot be asked for from here right now (${sw.why || 'the fingerprint approval is not set up'}). At the PC, run ${hb.run || 'RUN-13'}.` }));
  }

  function overview() {
    const s = st.sum || {}, hb = st.harbor || {}, hs = hstat();
    const callers = s.callers || [];
    const alerts = [];
    for (const e of ((st.log.events && st.log.events.rows) || [])) if (e.level === 'alert') alerts.push({ t: e.t, who: 'Phone access', what: kind(e.kind), ip: e.address || e.peer || '', detail: e.reason || e.note || '' });
    const limit = (hb.limits && hb.limits.notify_at) || 55;
    for (const e of (hb.events || [])) if (e.score >= limit) alerts.push({ t: e.ts, who: SOURCE[e.source] || e.source, what: kind(e.kind), ip: e.ip || '', detail: e.detail || '' });
    alerts.sort((a, b) => b.t - a.t);
    const sw = (hb.switches || {});
    return [
      h('div', { class: 'sec-cards' },
        box('Phone access',
          facts(h('div', {}, h('b', { text: CBM.num(s.refused) }), ' refused requests'),
            h('div', {}, h('b', { text: CBM.num(callers.length) }), ' addresses turned away'),
            h('div', {}, h('b', { text: CBM.num((s.bans || []).length) }), ' blocked now'),
            h('div', {}, h('b', { text: CBM.num((s.devices || []).length) }), ' phone sessions let in')),
          h('div', { class: 'sec-sub', text: 'This manager\'s own guard of the Tailscale, home-network and website listeners.' })),
        box('Harbor Sentry',
          !hb.linked ? h('div', {}, pill('Not linked yet', 'warn'))
            : facts(h('div', {}, pill(hb.alive ? 'Running' : 'Not answering', hb.alive ? 'ok' : 'bad'), ' ', hb.alive ? `reported ${hb.age} s ago` : `last heard ${CBM.ago(hb.t)}`),
              h('div', {}, pill(hs.enforcing ? 'Blocking at the firewall' : 'Recording only', hs.enforcing ? 'ok' : 'warn')),
              h('div', {}, h('b', { text: CBM.num(hs.attacks_today) }), ' attacks today'),
              h('div', {}, h('b', { text: CBM.num(hs.active_bans) }), ' banned now'),
              h('div', {}, 'Port-scan watch: ', pill(sw.portscan && sw.portscan.on ? 'On' : 'Off', sw.portscan && sw.portscan.on ? 'ok' : 'warn')),
              h('div', {}, 'Website-route watch: ', pill(hs.web_watch && hs.web_watch.reading ? 'Reading' : 'Off', hs.web_watch && hs.web_watch.reading ? 'ok' : 'warn'))),
          h('div', { class: 'sec-sub', text: 'The Harbor server\'s attack watch: port scans, failed sign-ins and probes against this PC.' }))),
      box('Needs your attention', alerts.length ? alerts.slice(0, 12).map((a) => row(
        h('div', { class: 'sec-main1' }, h('span', { class: 'sec-time', text: when(a.t) }), ' ', pill(a.who), ' ', h('b', { text: a.what }), a.ip ? h('span', { class: 'mono', text: ' ' + a.ip }) : null),
        a.detail ? h('div', { class: 'sec-sub', text: a.detail }) : null))
        : none('Nothing has been flagged in this period.')),
    ];
  }

  function blocked() {
    const s = st.sum || {}, hb = st.harbor || {};
    return [
      box('Block an address', blockForm(), h('div', { class: 'sec-sub', text: 'Addresses on this PC, your home network and your tailnet are never blocked.' })),
      box('Blocked on the phone listeners', (s.bans || []).length ? s.bans.map((b) => row(
        h('div', { class: 'sec-main1' }, h('span', { class: 'mono', text: b.address }), ' ', pill(left(b.until), 'warn'), b.count > 1 ? pill(`${b.count} times`) : null),
        h('div', { class: 'sec-sub', text: b.reason || '' }),
        h('div', { class: 'sec-acts' }, btn('Unblock', () => act(() => unblockHere(b.address))))))
        : none('No address is blocked here.')),
      box('Banned by Harbor Sentry', !hb.linked ? none('Shown once Harbor is linked.')
        : (hb.bans || []).length ? hb.bans.map((b) => row(
          h('div', { class: 'sec-main1' }, h('span', { class: 'mono', text: b.ip }), ' ', pill(left(b.until), 'warn'), ' ',
            pill(b.enforced ? 'at the firewall' : 'recorded only', b.enforced ? 'ok' : '')),
          h('div', { class: 'sec-sub', text: (b.reason || '') + ' · since ' + when(b.ts) }),
          h('div', { class: 'sec-acts' }, btn('Unblock', () => act(() => harbor('unban', b.ip, null, `unblock ${b.ip}`))),
            btn('Never block', () => ask(`Never block ${b.ip}? It is unbanned and Harbor's Sentry will not ban it again.`, 'Never block',
              () => act(() => harbor('allow', b.ip, null, `never block ${b.ip}`)))))))
          : none('Harbor has no address banned.')),
    ];
  }

  function attackers() {
    const s = st.sum || {}, hb = st.harbor || {};
    const callers = s.callers || [];
    return [
      box('Turned away by the phone listeners', callers.length ? callers.map((c) => row(
        h('div', { class: 'sec-main1' }, h('span', { class: 'mono', text: c.address }), ' ', pill(`${c.requests} request${c.requests === 1 ? '' : 's'}`),
          c.banned ? pill('blocked', 'bad') : null, (c.routes || []).map((r) => pill(r))),
        h('div', { class: 'sec-sub', text: Object.entries(c.kinds || {}).map(([k, n]) => `${kind(k)} ×${n}`).join(' · ') + ' · ' + when(c.first) + ' to ' + when(c.last) }),
        (c.tried || []).length ? h('div', { class: 'sec-tried mono', text: c.tried.slice(0, st.open === c.address ? 12 : 3).join('\n') }) : null,
        (c.agents || []).length ? h('div', { class: 'sec-sub', text: 'Said it was: ' + c.agents.join(' · ') }) : null,
        h('div', { class: 'sec-acts' }, (c.tried || []).length > 3 ? btn(st.open === c.address ? 'Less' : 'All it tried', () => { st.open = st.open === c.address ? '' : c.address; paint(); }) : null,
          addressActions(c.address, { banned: c.banned, own: c.own, trace: !c.own }))))
        : none('Nothing was turned away in this period.')),
      box('Seen by Harbor Sentry', !hb.linked ? none('Shown once Harbor is linked.')
        : (hb.sources || []).length ? hb.sources.map((x) => row(
          h('div', { class: 'sec-main1' }, h('span', { class: 'mono', text: x.ip }), ' ', pill(`score ${x.score}`, x.score >= 80 ? 'bad' : x.score >= 55 ? 'warn' : ''),
            pill(`${x.hits} hit${x.hits === 1 ? '' : 's'}`), x.banned ? pill('banned', 'bad') : null),
          h('div', { class: 'sec-sub', text: [kind(x.worst_kind), x.rdns, x.asn, x.country, x.abuse != null ? `abuse score ${x.abuse}` : '', 'last ' + when(x.last_seen)].filter(Boolean).join(' · ') }),
          h('div', { class: 'sec-acts' }, addressActions(x.ip, { banned: x.banned, trace: true, allow: true }))))
          : none('Harbor has recorded no source yet.')),
    ];
  }

  function refused() {
    const rows = (st.log.attacks && st.log.attacks.rows) || [];
    return [box(`Refused requests${st.log.attacks ? ` (${CBM.num(st.log.attacks.total)})` : ''}`, rows.length ? rows.map((a) => row(
      h('div', { class: 'sec-main1' }, h('span', { class: 'sec-time', text: when(a.t) }), ' ', h('span', { class: 'mono', text: a.ip || '?' }), ' ', pill(a.route || '?'), ' ',
        pill(kind(a.kind), (a.score || 0) >= 80 ? 'bad' : (a.score || 0) >= 50 ? 'warn' : ''), ' ', pill(String(a.status || ''))),
      h('div', { class: 'sec-tried mono', text: `${a.method || ''} ${a.path || a.line || ''}${a.q ? '?' + a.q : ''}` }),
      a.ua ? h('div', { class: 'sec-sub', text: 'Said it was: ' + a.ua }) : null))
      : none(st.log.attacks ? 'No request was refused in this period.' : 'Loading…'))];
  }

  // One line of the manager's events log, in words.
  function said(e) {
    const who = (v) => String(v || '').replace(/^device:/, 'from phone ').replace(/^local$/, 'at the PC');
    switch (e.kind) {
      case 'harbor_command': return `asked Harbor to ${({ ban: 'block it', unban: 'unblock it', allow: 'never block it', disallow: 'take it off never-block' })[e.do] || e.do}, ${who(e.by)}`;
      case 'switch_asked': return `${e.switch === 'portscan' ? 'port-scan logging' : 'blocking at the firewall'} ${e.on ? 'on' : 'off'}, asked ${who(e.by)}; waits for a fingerprint (${e.request})`;
      case 'ban': return `${String(e.reason || '').replace(/^blocked by local$/, 'by you, at the PC').replace(/^blocked by device:/, 'by you, from phone ')} · for ${e.hours} h` + (e.times > 1 ? ` · ${e.times} times now` : '');
      case 'unban': return 'no longer blocked on the phone listeners';
      case 'new_address': return `${e.device} from ${e.network}: ${e.note || ''}`;
      case 'listeners': return (e.listening || []).join(', ');
      default: {
        const skip = new Set(['t', 'kind', 'level', 'address', 'peer', 'id']);
        return Object.entries(e).filter(([k]) => !skip.has(k)).map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(', ') : v}`).join(' · ');
      }
    }
  }

  function eventRows() {
    const out = [];
    for (const e of ((st.log.events && st.log.events.rows) || [])) {
      const watcher = /^(listener|inbound|outbound)/.test(e.kind);
      const mine = /^(unban|harbor_command|switch_asked)$/.test(e.kind) || (e.kind === 'ban' && /^blocked by /.test(e.reason || ''));
      out.push({ t: e.t, src: 'manager', kind: e.kind, ip: e.address || e.peer || '', detail: said(e), alert: e.level === 'alert',
        group: watcher ? 'watcher' : mine ? 'changes' : 'web' });
    }
    const hb = st.harbor || {};
    const limit = (hb.limits && hb.limits.notify_at) || 55;
    for (const e of (hb.events || [])) {
      out.push({ t: e.ts, src: e.source, kind: e.kind, ip: e.ip || '', detail: e.detail || '', score: e.score, alert: e.score >= limit,
        group: e.source === 'firewall' ? 'ports' : e.source === 'logon' ? 'logons' : e.source === 'control' ? 'changes' : e.source === 'weblog' ? 'web' : 'other' });
    }
    out.sort((a, b) => b.t - a.t);
    return out.filter((e) => st.filter === 'all' || (st.filter === 'alerts' ? e.alert : e.group === st.filter));
  }
  function events() {
    const rows = eventRows();
    return [h('div', { class: 'sec-chips' }, EVENT_FILTERS.map(([id, label]) => h('button', { class: 'sec-chip' + (st.filter === id ? ' on' : ''), onclick: () => { st.filter = id; paint(); } }, label))),
      box('', rows.length ? rows.slice(0, 300).map((e) => row(
        h('div', { class: 'sec-main1' }, h('span', { class: 'sec-time', text: when(e.t) }), ' ', pill(SOURCE[e.src] || e.src), ' ',
          h('b', { text: kind(e.kind) }), e.ip ? h('span', { class: 'mono', text: ' ' + e.ip }) : null,
          e.score ? pill(`score ${e.score}`, e.score >= 80 ? 'bad' : e.score >= 55 ? 'warn' : '') : null, e.alert && !e.score ? pill('alert', 'bad') : null),
        e.detail ? h('div', { class: 'sec-sub', text: e.detail }) : null))
        : none(st.filter === 'ports' && !((st.harbor || {}).switches || {}).portscan?.on ? 'Port-scan logging is off (see Switches).' : 'Nothing of this kind in this period.'))];
  }

  function phones() {
    const d = (st.sum && st.sum.devices) || [];
    return [box('What paired phones asked for', d.length ? d.map((x) => row(
      h('div', { class: 'sec-main1' }, h('b', { text: x.device || '?' }), ' ', pill(x.route || '?'), ' ', h('span', { class: 'mono', text: x.address || '' }), ' ',
        pill(`${CBM.num(x.requests)} requests`)),
      h('div', { class: 'sec-sub', text: when(x.first) + ' to ' + when(x.last) + ' · ' + CBM.num(Math.round((x.out || 0) / 1024)) + ' KB sent to it' }),
      (x.changed || []).length ? h('div', { class: 'sec-tried mono', text: x.changed.slice(0, st.open === x.address + x.route ? 40 : 4).map((c) => `${when(c.t)}  POST ${c.path}  ${c.status}${c.made ? '  made ' + c.made : ''}`).join('\n') }) : null,
      (x.read || []).length && st.open === x.address + x.route ? h('div', { class: 'sec-tried mono', text: x.read.map((r) => `${r.times}×  ${r.what}`).join('\n') }) : null,
      h('div', { class: 'sec-acts' }, btn(st.open === x.address + x.route ? 'Less' : 'What it read and changed', () => { st.open = st.open === x.address + x.route ? '' : x.address + x.route; paint(); }))))
      : none('No phone was let in during this period.'))];
  }

  function allow() {
    const hb = st.harbor || {};
    if (!hb.linked) return [box('Never block', none('Shown once Harbor is linked.'))];
    const ip = h('input', { class: 'sec-in', type: 'text', placeholder: 'Address', 'aria-label': 'Address never to block', autocomplete: 'off', spellcheck: 'false' });
    const note = h('input', { class: 'sec-in', type: 'text', placeholder: 'What it is (your office, a relative)', 'aria-label': 'Note', maxlength: '100' });
    const add = () => { const a = ip.value.trim(); if (!a) return CBM.toast('Enter an address'); act(() => harbor('allow', a, { note: note.value.trim() }, `never block ${a}`)); };
    return [box('Never block these', h('div', { class: 'sec-form' }, ip, note, h('button', { class: 'primary', onclick: add }, 'Add')),
      h('div', { class: 'sec-sub', text: 'Harbor\'s Sentry never bans an address on this list. Your own devices and home network are protected without being listed.' }),
      (hb.allow || []).map((a) => row(h('div', { class: 'sec-main1' }, h('span', { class: 'mono', text: a.ip }), a.note ? ' ' + a.note : ''),
        h('div', { class: 'sec-sub', text: 'since ' + when(a.ts) }),
        h('div', { class: 'sec-acts' }, btn('Remove', () => act(() => harbor('disallow', a.ip, null, `remove ${a.ip}`)))))),
      (hb.allow_fixed || []).map((a) => row(h('div', { class: 'sec-main1' }, h('span', { class: 'mono', text: a }), ' ', pill('set in Harbor\'s settings')))),
      !(hb.allow || []).length && !(hb.allow_fixed || []).length ? none('The list is empty.') : null)];
  }

  function switches() {
    const hb = st.harbor || {}, sw = hb.switches || {}, hs = hstat(), lim = hb.limits || {};
    const can = !!sw.can;
    const ps = sw.portscan || {}, bl = sw.blocking || {};
    const state = (on) => (on == null ? pill('Unknown') : pill(on ? 'On' : 'Off', on ? 'ok' : 'warn'));
    const how = can ? 'Changing it files an administrator request that you approve with your fingerprint in the Dispatch app.'
      : 'It cannot be changed from here right now: ' + (sw.why || 'the fingerprint approval is not set up') + '.';
    const asked = st.asked && Date.now() - st.asked.at < 300000 ? st.asked : null;
    return [
      asked ? h('div', { class: 'sec-warn' }, `Request ${asked.id} is waiting for your fingerprint. `,
        CBM.elevate && CBM.elevate.bridge && CBM.elevate.bridge() ? btn('Approve now', () => CBM.elevate.approve(asked.id)) : 'Open the Dispatch app on your phone to approve it.') : null,
      box('Port-scan watch', h('div', { class: 'sec-main1' }, 'Windows logs the packets it drops: ', state(ps.on), '  Harbor can read that log: ', state(hb.linked ? !!ps.reading : null)),
        h('div', { class: 'sec-sub', text: `Sentry reads Windows Firewall's log of dropped packets. ${lim.port_scan_ports || 10} different ports from one address in ${lim.port_scan_minutes || 10} minutes counts as a port scan. Nothing is opened or closed by this switch. ` + how }),
        h('div', { class: 'sec-acts' }, h('button', { disabled: can ? null : true, onclick: () => flip('portscan', !ps.on, ps.on ? 'Stop Windows logging dropped packets? Sentry will no longer notice port scans.' : 'Have Windows log dropped packets, so Sentry can notice port scans?') }, ps.on ? 'Turn off' : 'Turn on'))),
      box('Blocking at the firewall', h('div', { class: 'sec-main1' }, state(bl.on), bl.on == null ? ' Not known until Harbor is linked (below)' : bl.on ? ' Sentry blocks what it bans' : ' Sentry only records what it would ban'),
        h('div', { class: 'sec-sub', text: `When on, an address Sentry bans (score ${lim.ban_at || 80} or more, for ${lim.ban_hours || 24} hours) is blocked at Windows Firewall. Your own devices, your home network and the never-block list are left alone. Harbor restarts when this changes, so DNS at home pauses for a few seconds. On the website route callers reach this PC through Tailscale, so the manager turns them away itself either way. ` + how }),
        h('div', { class: 'sec-acts' }, h('button', { disabled: can && hb.linked ? null : true, onclick: () => flip('blocking', !bl.on, bl.on ? 'Stop Sentry blocking at the firewall? It will go back to recording only.' : 'Let Sentry block the addresses it bans at Windows Firewall? Harbor will restart.') }, bl.on ? 'Turn off' : 'Turn on'))),
      box('Harbor link', h('div', { class: 'sec-main1' }, hb.linked ? pill(hb.alive ? 'Linked' : 'Linked, but Harbor is not answering', hb.alive ? 'ok' : 'bad') : pill('Not linked', 'warn'),
        hb.linked ? ` Harbor last reported ${hb.age} s ago.` : ''),
        h('div', { class: 'sec-sub', text: hb.linked ? 'This page reads what Sentry writes for it and passes on what you ask. It holds none of Harbor\'s passwords.'
          : `${hb.why || ''} Link it here with your fingerprint, or once at the PC run ${hb.run || 'RUN-13'}. Either way the port-scan log is turned on too, and Harbor restarts, so DNS at home pauses for a few seconds.` }),
        hb.linked ? null : h('div', { class: 'sec-acts' }, h('button', { disabled: can ? null : true,
          onclick: () => flip('link', true, 'Link Harbor\'s Sentry to this tab and turn on the port-scan log? Two lines are added to Harbor\'s settings (a copy is kept) and Harbor restarts.') }, 'Link Harbor')),
        hb.linked ? h('div', { class: 'sec-sub', text: `Website-route watch: ${hs.web_watch && hs.web_watch.reading ? 'reading the manager\'s refused requests' : 'off'} · Sign-in watch: ${hs.watching_logons ? 'on' : 'off'} · Protected addresses: ${CBM.num(hs.protected_addresses)} · Alerts from score ${lim.notify_at || 55}` }) : null),
    ];
  }

  /* ---------------------------------------------------------------- the page */
  const VIEWS = { overview, blocked, attackers, refused, events, phones, allow, switches };
  // A background refresh must not take a box away from under your typing, or empty what you have typed.
  function typing(main) {
    const a = document.activeElement;
    if (a && main.contains(a) && /^(INPUT|SELECT)$/.test(a.tagName)) return true;
    return Array.from(main.querySelectorAll('input.sec-in')).some((i) => i.value);
  }
  function paint(soft) {
    const main = st.main;
    if (!main || !main.isConnected || CBM.S.route.m !== 'security') return;
    if (soft && (st.confirm || typing(main))) return;
    const y = main.scrollTop;
    const head = h('div', { class: 'sec-head' }, h('h2', { text: 'Security' }),
      h('select', { class: 'sec-sel', 'aria-label': 'Period', onchange: (e) => { st.hours = Number(e.target.value); st.log = {}; load(true); } },
        RANGES.map(([v, t]) => h('option', { value: v, selected: v === st.hours ? true : null, text: t }))),
      h('button', { onclick: () => load(true) }, 'Refresh'));
    let body;
    if (st.denied) {
      const via = ROUTE_NAME[st.denied.route] || 'a route this tab is not shown on';
      body = [h('div', { class: 'sec-warn' },
        h('div', {}, h('b', { text: `You are connected over ${via}.` })),
        h('p', { text: 'The security log and its controls are shown at the PC and to your phone over Tailscale only, so a copied sign-in cannot read them or lift a block from outside.' }),
        h('p', { text: 'To use this tab from here: turn Tailscale on. The app switches to it by itself within a few seconds and loads the page again; then open Security.' }),
        h('div', { class: 'sec-acts' }, h('button', { class: 'primary', onclick: () => load(true) }, 'Try again')))];
    } else if (!st.sum) {
      body = [none(st.err ? 'Could not load: ' + st.err : 'Loading…')];
    } else {
      body = [h('div', { class: 'sec-chips' }, TABS.map(([id, label]) => {
        const n = id === 'blocked' ? ((st.sum.bans || []).length + ((st.harbor && st.harbor.bans) || []).length) : 0;
        return h('button', { class: 'sec-chip' + (st.tab === id ? ' on' : ''), onclick: () => { st.tab = id; st.open = ''; paint(); if (id === 'refused') loadLog('attacks').then(paint); if (id === 'events') loadLog('events').then(paint); } },
          label, n ? h('span', { class: 'badge', text: n }) : null);
      })), st.err ? h('div', { class: 'sec-warn', text: 'Last refresh failed: ' + st.err }) : null,
      st.tab === 'switches' ? null : linkBox(), VIEWS[st.tab]()];
    }
    main.replaceChildren(h('div', { class: 'sec-main' }, head, body, confirmSheet()));
    main.scrollTop = y;
  }

  CBM.registerMode('security', {
    label: 'Security',
    badge: (ws) => (ws && ws.security && ws.security.blocked) || 0,
    render(main, detail) {
      st.main = main;
      detail.replaceChildren(h('div', { class: 'sec-side' }, h('h2', { text: 'How this works' }),
        h('p', { text: 'Phone access is this manager\'s own guard: every request its phone listeners refuse is logged with the caller\'s address, and repeat or probing callers are blocked.' }),
        h('p', { text: 'Harbor Sentry watches the PC itself: port scans, failed Windows sign-ins and probes of the Harbor server. Blocking an address here blocks it in both.' }),
        h('p', { text: 'This tab answers at the PC and over Tailscale only.' })));
      paint();
      load(true);
    },
    poll() { load(false); },
  });
})();

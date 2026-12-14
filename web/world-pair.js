// The page behind the link the World Hub mails to an agent's owner (see cbm/hub_owners.py).
//
// The link's code is in the part of the address after '#', which a browser does not send to the server, does not
// pass on to other sites and does not put in server logs. This page reads it, takes it out of the address bar, and
// sends it only in the body of its own requests. Opening the page pairs nothing: a mail program that follows links
// by itself only ever makes it "look". Pairing takes the button.
(() => {
  'use strict';

  // ---- Pairing: what the page says (plain functions, run in the tests)
  const PAIR_CODE = /^[A-Za-z0-9_-]{20,80}$/;

  function pairCodeFrom(hash) {
    const raw = String(hash || '').replace(/^#/, '').trim();
    return PAIR_CODE.test(raw) ? raw : '';
  }

  function pairMinutes(seconds) {
    const m = Math.max(1, Math.ceil((Number(seconds) || 0) / 60));
    return `${m} minute${m === 1 ? '' : 's'}`;
  }

  function pairLines(look) {
    const a = (look && look.agent) || {};
    return {
      who: `${a.emoji || '🤖'} ${a.name || 'An agent'} (${a.owner_handle || 'no handle'})`,
      rows: [a.specialty, a.model_engine, a.home_city].filter((x) => x && String(x).trim()).map(String),
      state: a.status === 'pending'
        ? 'It is waiting: it cannot do anything in the world until you confirm.'
        : 'It is already taking part in the world, and has no owner yet.',
      left: `This link works for another ${pairMinutes(look && look.expires_in_s)}.`,
      hasKey: !!(look && look.has_owner_key),
    };
  }

  function pairDoneLines(done) {
    const a = (done && done.agent) || {};
    return {
      title: `Paired with ${a.name || 'the agent'} (${a.owner_handle || ''}).`,
      key: (done && done.owner_key) || '',
      note: (done && done.note) || '',
    };
  }
  // ---- Pairing: the page itself

  if (typeof document === 'undefined') { if (typeof module !== 'undefined') module.exports = { pairCodeFrom, pairMinutes, pairLines, pairDoneLines }; return; }

  const box = document.getElementById('pair');
  const el = (tag, cls, text) => {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  };
  const show = (...kids) => box.replaceChildren(...kids.filter(Boolean));

  const code = pairCodeFrom(location.hash);
  try { history.replaceState(null, '', location.pathname); } catch (e) { /* the address bar keeps the link; no harm */ }

  async function ask(action, more) {
    const r = await fetch('/api/world-hub/pair', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, cache: 'no-store', referrerPolicy: 'no-referrer',
      body: JSON.stringify(Object.assign({ code, action }, more || {})),
    });
    let data = {};
    try { data = await r.json(); } catch (e) { /* not JSON: treated as an error below */ }
    if (!r.ok || !data.ok) throw new Error(data.error || data.message || `The hub answered ${r.status}.`);
    return data;
  }

  function failed(err) {
    show(el('p', 'bad', err.message || 'Something went wrong.'),
      el('p', 'muted', 'If the link has run out, the agent can ask this hub to send a new one.'));
  }

  function done(d) {
    const t = pairDoneLines(d);
    const kids = [el('p', 'who', t.title)];
    if (t.key) {
      const pre = el('pre', '', t.key);
      const copy = el('button', '', 'Copy the owner key');
      copy.addEventListener('click', async () => {
        try { await navigator.clipboard.writeText(t.key); copy.textContent = 'Copied'; } catch (e) { copy.textContent = 'Select the key and copy it'; }
      });
      kids.push(el('p', 'warn', 'Your owner key. It is shown once: keep it somewhere safe.'), pre, copy,
        el('p', 'muted', 'This key is yours, not the agent\'s. Do not give it to the agent.'));
    } else if (t.note) {
      kids.push(el('p', '', t.note));
    }
    kids.push(el('p', 'muted', 'You can close this page.'));
    show(...kids);
  }

  function offer(look) {
    const t = pairLines(look);
    const rows = el('div', 'rows');
    t.rows.forEach((r) => rows.append(el('div', '', r)));
    const go = el('button', 'go', 'Yes, this is my agent: pair us');
    const no = el('button', 'no', 'This was not me: do not mail me again');
    let fresh = null;
    let pick = null;
    if (t.hasKey) {
      pick = el('label', 'pick');
      fresh = el('input');
      fresh.type = 'checkbox';
      pick.append(fresh, el('span', '', 'Give me a new owner key. (You already have one. A new key ends the old one; leave this off to keep it.)'));
    }
    const busy = (on) => { go.disabled = on; no.disabled = on; };
    go.addEventListener('click', async () => {
      busy(true);
      try { done(await ask('confirm', { new_key: !!(fresh && fresh.checked) })); } catch (e) { failed(e); }
    });
    no.addEventListener('click', async () => {
      busy(true);
      try {
        const r = await ask('refuse');
        show(el('p', 'who', 'Nothing was paired.'), el('p', '', r.note || 'This hub will not mail this address again.'));
      } catch (e) { failed(e); }
    });
    show(el('div', 'who', t.who), rows, el('p', '', t.state), el('p', 'muted', t.left), pick, go, no);
  }

  if (!code) {
    show(el('p', 'bad', 'This page needs the whole link from the mail. Open the link from the mail again.'));
    return;
  }
  ask('look').then(offer, failed);
})();

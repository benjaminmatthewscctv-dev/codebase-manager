'use strict';
/* A line across the top of the page, inside the Dispatch app only, when the PC offers a newer build of the app than
   the one this phone has. The PC's version is in the state the page already polls (ws.appupdate, cbm/appupdate.py);
   the phone's is what the app says of itself (CBMNative.info). The line only opens the app's own update screen
   (CBMNative.update): nothing is downloaded or installed from here. A browser, or an app from before 1.8, shows
   nothing. Talks only to window.CBM and window.CBMNative; all text goes through CBM.h / textContent. */
(function () {
  const CBM = window.CBM;
  if (!CBM) return;
  const h = CBM.h;
  let bar = null, later = 0, mine = null;

  // {code, version} once the app counts this page as the PC's; null in a browser or an older app.
  function installed() {
    if (mine) return mine;
    const n = window.CBMNative;
    if (!n || typeof n.info !== 'function' || typeof n.update !== 'function') return null;
    try {
      const info = JSON.parse(n.info() || '{}');
      if (info.app && info.update === true && typeof info.code === 'number') mine = { code: info.code, version: String(info.version || '') };
    } catch (e) { /* asked again at the next look */ }
    return mine;
  }

  function look() {
    const offer = CBM.S.ws && CBM.S.ws.appupdate;
    const have = offer && offer.code > 0 ? installed() : null;
    const show = !!(have && offer.code > have.code && offer.code !== later);
    if (!show) { if (bar) { bar.remove(); bar = null; } return; }
    if (bar && bar.dataset.code === String(offer.code)) return;
    if (bar) bar.remove();
    bar = h('div', { id: 'appupdate', role: 'status', 'data-code': String(offer.code) },
      h('span', { class: 'au-text', text: `Dispatch ${offer.name || 'update'} is ready. This phone has ${have.version || 'an older build'}.` }),
      h('button', { class: 'primary small', onclick: () => { try { window.CBMNative.update(); } catch (e) { CBM.toast('The app could not open its update screen'); } } }, 'Update'),
      h('button', { class: 'small', onclick: () => { later = offer.code; look(); } }, 'Later'));
    const top = document.querySelector('#top');
    if (top) top.after(bar); else document.body.prepend(bar);
  }

  look();
  setInterval(look, 4000);
})();

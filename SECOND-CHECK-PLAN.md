# Second check for the website route: plan

Written 2026-11-25. Nothing in this plan is built yet.

## The gap it closes

Today one secret decides everything: the paired phone's token. Whoever has a copy of it is the phone, on
any route. The PC keeps only a fingerprint of the token, and the app keeps it sealed by the phone's secure
hardware, but two copies are weaker than that:

- the pairing link (`/pair?t=...`) carries the token in its address, and
- the app hands the token to its built-in browser as a cookie, which sits in the app's private storage.

## The second check: a key that cannot leave the phone

The phone makes a signing key inside its secure hardware (the same kind of key the fingerprint approvals
use, `AdminKey.kt`, but one that signs without asking for a fingerprint). The private half cannot be copied
off the phone by the app or anything else. The PC learns the public half.

On the website route a token alone then opens nothing. The phone must first prove it holds the key:

1. The app asks the PC for a one-time number (`GET /api/remote/challenge`; good for 60 seconds, usable once).
2. The app signs that number, the device's ID and the address it is talking to, and sends the signature
   (`POST /api/remote/session`).
3. The PC checks the signature with `p256.verify` (already in the manager) and hands back a session pass:
   random, kept on the PC only as a fingerprint and only in memory, good for 12 hours, and tied to the
   network the phone was on (the same /24 or /48 grouping the security log uses).
4. Every other request on the website route needs the token and a live pass. Without one the answer is 428
   ("prove it first"), which the app tells apart from 401 ("this PC no longer knows you").

When the pass runs out, the phone changes network or the manager restarts, the app proves itself again
without you doing anything. It costs two short requests.

What a thief would need afterwards: the phone itself, unlocked. A copied token is useless on the website
route, and so is a copied token plus a copied pass from another network.

**A copied token becomes a tripwire.** A valid token with no proof, or with a wrong signature, is the mark
of a stolen token. It goes in the attack log as its own kind (`no_proof`, `bad_proof`), raises an alert
event, and Harbor's Sentry scores it at the top of its scale once Harbor reads the log.

## Getting the key trusted

A thief holding the token must not be able to add a key of their own, so:

- The app can offer its key only over Tailscale or the home network, never over the website route.
- The key does nothing until you confirm it at the PC: Dispatcher, Settings, Devices shows "phone wants to
  add a key 1234-5678-9012-3456", the app shows the same number, and you press Confirm on the PC's own page.
  Once per phone. A phone cannot confirm a key, and neither can an agent.
- Revoking a device removes its key with it. Pairing anew means confirming a new key.

## What changes, and where

| Where | Change |
| --- | --- |
| `cbm/remote.py` | Each device record gains its public key and a waiting key. Challenge store, session store, `prove()`, `session_ok()`. Setting `remote.web_proof`: `off`, `watch` or `require`. |
| `cbm/server.py` | `_actor`: on the website route, after the token, the pass is checked. Three new routes: offer a key (private routes only), challenge, session. Confirming a key: the PC's own page only. |
| `cbm/security.py` | New kinds `no_proof` and `bad_proof`, events `key_offered`, `key_confirmed`, `session_opened`. Each accepted line says whether it carried a pass. |
| `web/dispatch.js` | Settings, Devices: the waiting key with its number and a Confirm button (shown at the PC only). On 428 the page asks the app to prove itself and tries once more. |
| App: new `DeviceKey.kt` | The key (StrongBox when the phone has one, usable only while the phone is unlocked). |
| App: `Api.kt`, `Link.kt` | Send the pass on the website route; on 428 prove and send once more; prove again when the network changes. |
| App: `MainActivity.kt` | Give the built-in browser the pass as a second cookie, beside the token. |
| Web Guardian proxy | Let the two new paths through, keep the pass and the signature out of the proxy's log, two more front-door tests. |
| `README.md`, notes | The new section and a `cbm.py sync`. |

The app goes to version 1.8. Older versions keep working until `require` is switched on.

## Switching it on without locking yourself out

1. **PC side, switched off.** The manager can take keys, challenges and sessions but asks nothing of
   anyone. Tested on a throwaway copy, as the security log was.
2. **App 1.8, and `watch`.** You install the app, it offers its key over Tailscale or home Wi-Fi, you confirm
   the number at the PC. The manager now writes in the access log whether each website-route request came
   with a pass, and refuses nothing.
3. **`require`.** After a few days in which every website-route request from the phone carried a pass, you
   set `require` at the PC (it is a setting only the PC can change). Before the restart that applies it, the
   phone is confirmed to reach the PC over Tailscale, as agreed for anything that narrows phone access.
   Undo: set it back to `watch`.

## What it does not cover

- **The phone itself in the wrong hands, unlocked.** The stronger variant below covers that.
- **A browser on the website route.** A browser has no such key, so after `require` only the app works
  there. Tailscale and the home network are unaffected.
- **The home network.** A copied token still works from inside your Wi-Fi. The same check can be required
  there later with one more setting.
- **The PC itself being taken over**, which is a different defence (the Web Guardian's split).

## Decisions that are yours

1. **Silent key or fingerprint?** Recommended: the silent key above. The stronger variant asks for a
   fingerprint to open each website session (every 12 hours, or each time the app starts). It also covers
   an unlocked phone in the wrong hands, but the background watcher for approvals could then not use the
   website route once a session had run out.
2. **Who builds it, and when.** The app, `server.py` and the proxy are being changed by the Web Guardian
   build. Its plan already has device tokens at step 3 (expiry, rotation, token ID in logs), where this fits.
   The PC side can be built first, switched off, without touching what that build has live.

## Testing

- Unit tests for the challenge (single use, expiry, wrong device), the signature check (wrong key, altered
  text, replay) and the pass (expiry, other network, other device, manager restart).
- End to end on the throwaway copy with a test key made on the PC: `off`, `watch` and `require`; a "stolen"
  token with no key gets 428 and an alert; key offered over the website route is refused; a phone cannot
  confirm a key.
- App unit tests for the 428 path (prove once, send once more, never loop).
- On the real phone, by you: steps 2 and 3 above.

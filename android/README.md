# Dispatch: Android companion for Codebase Manager

A native shell around the PC's own phone-sized pages (Dispatcher, Map, Studio), plus what a web page cannot do on a
phone: a bottom bar, the microphone and a voice so you can talk with the Dispatcher, and alerts when a task needs
approval. The phone reaches the PC over Tailscale at `http://100.x.y.z:8766`, and since 1.5 also over your home
network or a website when the PC offers those, choosing between them by itself.

Package `com.cyberdeck.dispatch`. Kotlin, one module, no Java or Kotlin libraries (Android framework and Kotlin
stdlib only; JUnit and org.json for the unit tests). Since 1.7 it carries one native library, the model engine
behind the Offline screen (llama.cpp). Current version: **4.1** (versionCode 26). The sections below describe
4.1 and then the versions up to 1.9; what 2.0 to 4.0 added is in the commit history.

## Version 4.1: hearing back from the agents

What changed on 12 December 2026, on the phone and on the PC (`cbm/office.py`, "The agents' chat as the Owner
hears it" in `tests/test_office_chat.py`).

- **The assistant's Office mode shows the reply.** Holding the home button and speaking to the Office posted the
  line and then said only "sent". It now waits for the agent's answer (up to about 70 seconds) and shows it. The
  PC marks the answer with the id of the line it answers (`reply_to`), so the phone shows the answer to this
  line and not whatever was said last (`OfficeChat.reply`).
- **An alert when an agent speaks to you.** The watcher already asks the PC for its state every few seconds; that
  state now lists what agents said to the Owner (`office.to_owner`): an answer to one of your lines, an idea put
  to you, and now and then a question. Each new one is a notification on its own channel ("Agents talking to
  you", off-able in Android's settings), at most three at a time, and none while the app is open. The first look
  after an update records what is there and alerts for nothing.
- **Speak to one agent.** The widget's quick chat has a picker (Everyone, Atlas, Nova, Koda, Vega) for Office
  chat. From anywhere else, starting the line with a name ("Nova, how is the shader?") does the same on the PC.
- **A pairing link shared to a fresh install is kept.** Sharing the link to the app before it was paired opened
  the pairing screen with the field empty. The link is now carried through (`PairActivity.intentFor`), and an
  error left from an earlier attempt is cleared when a new link is pasted or shared. Shared text now arrives at
  a screen of its own that shows nothing and passes it on (`ShareActivity`): when it arrived at the main screen,
  Android took a second share for the launch it already had and delivered nothing, so a new link shared after
  the first had expired never reached the field. Opening the app from its icon brings an open pairing screen
  forward as it is.
- **The build recipe runs again.** A call that needs Android 10 was made without a version check
  (`DispatchAssistSession.kt`), which lint reports as an error and which stopped `lintDebug`.

Tested: 187 unit tests (12 new: `OfficeChatTest`, `PairShareTest`), lint with 0 errors. On the emulator
(API 36, unpaired): 4.1 installs over 4.0; a link shared to a fresh install fills the field; a second link
shared while "Can't reach the PC" shows replaces the first and clears the error; the icon keeps the field. The
paired parts (the assistant's reply, the alert, the agent picker) were not run on a device.

## Version 1.9: the desktop by fingerprint, and programs an agent asks for

The PC's dispatcher learnt two things on 4 December 2026 (`cbm/programs.py`, `cbm/desktop.py`; the PC's README,
"Windows programs by the dispatcher's judgement, the real desktop by fingerprint"). The pages for both are the PC's
own and needed no app update. What 1.9 adds is the native part.

- **A desktop request is not shown as a command.** An agent that asks for the PC's screen, mouse and keyboard is
  allowed the same way as an admin command: with this phone's fingerprint key. Until 1.8 the consent screen titled
  it "Run this as administrator on <PC>?", which is not what it is. Now the screen reads "Let an agent use the
  desktop of <PC>?", the text is labelled "What you would allow", there is no Folder row, the fingerprint dialog is
  titled "Allow desktop control", and the end reads "Allowed", with how it ends (the time runs out, the job ends,
  Stop under Agents, Desk, or you move the mouse at the PC) in place of an exit code.
- **How the app tells the two apart** (`AdminRequest.grantOf`): from the text that is signed, never from another
  field of the PC's reply. The command has to be the one line the PC writes for it, beginning
  `# DESKTOP CONTROL, NOT A COMMAND: `, with no line end, tab or hidden character anywhere in it. A command that
  begins with that line and carries more on a second line is shown as a command, with the usual wording.
- **A program an agent asks for.** When the dispatcher leaves a program to you (severity high, or your word on its
  set is "ask"), the request waits five minutes under Agents, Desk. With "Watch for approvals and answers" on, the
  phone now says "An agent asks to use a program on your PC". Tapping it opens the page on Agents, Desk
  (`MainActivity.ACTION_OPEN_DESK`, the fixed place `#m=crew&x.view=desk`), where the program, its arguments and
  the dispatcher's reasons are, and where you answer. The alert has no answer button. `/api/state` carries only
  the ids of the waiting requests (`crew.asks`), so the alert does not name the program; the PC answers a reply
  only at the PC or over Tailscale, as before.
- **The watcher's line** counts them too ("1 program request is waiting for your answer"), and the fingerprint
  alert now says "A request is waiting for your fingerprint", since it may be either kind.
- **Tests.** `AdminRequestTest.kt` (three new cases: a desktop request is read as one, a command never is, more
  lines or hidden characters take the wording away) and `ProgramAskTest.kt`; 175 unit tests pass and lint finds
  nothing. Signed with the same debug key as 1.8 (checked with `apksigner`), so it installs over 1.8.
- **Not run on a phone.** Built, unit-tested and linted on the PC. Not seen on a device: the new wording on the
  consent screen, the program alert and where its tap lands, and the first update from the PC itself (1.8 to 1.9
  is the first build offered that way).

## Version 1.8: updates from the PC

Until now a new build reached the phone as a file you copied over, or over adb. From 1.8 on the PC offers it and
the app fetches it. 1.8 itself still has to be installed the old way once, because 1.7 has no updater.

- **Publishing a build (at the PC).** `python cbm.py app publish android\Dispatch-1.9.apk --notes "what is new"`.
  The manager reads the version out of the APK itself, refuses a file that is not this app or not newer than the
  build on offer, and keeps a copy in `data\app` with its size and SHA-256 (`cbm/appupdate.py`). `cbm.py app`
  shows what is on offer, `cbm.py app withdraw` takes it back. There is no route for publishing: it can only be
  done at the PC.
- **How the phone hears of it.** The version on offer is part of `/api/state`, which the watcher asks for every
  15 seconds and the page polls anyway, so nothing more is sent. With "Watch for approvals and answers" on, a
  notification says "Dispatch 1.9 is ready" (once per build). With the app open, a line across the top of the page
  says the same, with **Update** and **Later**. **More > Check for an update** opens the screen at any time.
- **The update screen** (`UpdateActivity.kt`) asks the PC what it offers and shows the version, the size, the
  route and the publisher's note. Nothing is downloaded until you press **Download and install**. The file comes
  from the PC over the route in use (`GET /api/app/apk`), into the app's own cache.
- **What is checked before Android is asked to install it** (`Update.judge`): the file's SHA-256 is the one the PC
  named before the download; it is this app (`com.cyberdeck.dispatch`); it is newer than the build installed; and
  it is signed with the same key as the build installed. A file that fails is deleted and the screen says which
  check it failed. Where Android will not name a file's signers the app leaves that check to the installer.
- **Android has the last word.** The app hands the file to Android's installer (a `PackageInstaller` session),
  which checks the signature itself and asks you to confirm. The first time it also asks you to allow Dispatch to
  install apps. The app does not ask for installs without confirmation, although Android would allow it for an app
  updating itself: with the signing key on the same PC as the manager, your tap is the check that is left if the
  PC is ever taken over. The app closes while it is replaced; the pairing, the fingerprint key and the settings
  are kept.
- **What a page can do.** Open the update screen (`CBMNative.update()`), nothing else. `CBMNative.info()` now also
  says which build is installed (`code`, `version`, `update: true`), which is how the page knows whether to show
  its line.
- **New permission.** `REQUEST_INSTALL_PACKAGES`, which only lets the app hand a file to the installer.
- **Routes.** Tailscale and home Wi-Fi (held to the PC's certificate). The manager also answers on the website
  route, but the front door there (the Web Guardian's proxy) passes on only the addresses on its list
  (`D:\salavage\web-guardian\config\routes.dispatcher.json`), and `/api/app/latest` and `/api/app/apk` are not on
  it: over the website the phone still hears that a build is ready (that is in `/api/state`), and the update
  screen then says to turn Tailscale on or use home Wi-Fi. Every download is in the PC's security log
  (`access.jsonl`) with the phone, the route and the size.
- **Tests.** `UpdateTest.kt` (what the PC's offer must look like, each refusal of `judge`) and three download
  cases in `ApiTest.kt`; on the PC `tests/test_app_update.py`. The 1.7 and 1.8 builds are signed with the same
  debug key (checked with `apksigner`), so 1.8 installs over 1.7.
- **Not run on a phone.** Built, unit-tested and linted on the PC; the routes were run end to end against a
  test copy of the manager with the real 1.8 file. Not seen on a device: the update screen itself, Android's
  confirmation, the notification, and an install from 1.8 to a later build (there is no later build yet).

## Version 1.7: Offline, a language model on the phone itself

When the PC is out of reach there was nothing to talk to. Now the phone can run a language model by itself, with
no PC and no network: the **Offline** screen (`LocalAiActivity.kt`).

- **How to open it.** Three ways. The PC's page has an **Offline** tab in its top row, after Studio, when it is
  shown inside this app. **More > Offline model** opens it whenever the phone is paired. The "Can't reach your PC"
  screen and the pairing screen each have a **Use the offline model** button, so it works with no PC at all.
- **Choosing a model.** **Choose a model file** opens Android's own file picker; choose any GGUF model file on the
  phone (in Downloads, say). It is loaded straight from the file Android hands over: the app asks for no storage
  permission and makes no copy. A model chosen once is listed under **Used before** and loads with one tap; press
  and hold takes it off the list (the file is not touched). GGUF files put in
  `Android/data/com.cyberdeck.dispatch/files/models` (over USB or adb) are listed too.
- **Chatting.** Type, press **Send**; the reply appears as it is written. **Stop** ends a reply early. The line
  under the title shows how fast the last reply was read and written. **New chat** clears the conversation,
  **Change model** goes back to the list. A reasoning model's working (between `<think>` and `</think>`) is not
  shown, only its answer; while it is still working the bubble says "Thinking...".
- **What stays on the phone.** Everything. The screen uses no network, no pairing and nothing of the PC. The page
  can only ask for the screen to be opened (`CBMNative.offline()`): nothing from the page goes into it and the page
  is told nothing of what is said there. The conversation is not saved; it is gone when the screen is left, and
  the model is let go from memory then too. The keyboard is asked not to learn from what is typed.
- **Settings for each phone** (`DeviceProfile`, measured with llama-bench in `D:\salavage\pocket-ai\bench`): the
  Galaxy Z Fold 7 uses 6 threads, the Ulefone Armor 8 Pro 4 threads held to its four fast cores; any other phone
  gets a rule of thumb. The APK carries seven builds of the engine and picks the one that suits the processor.
- **A model too large for memory** is run from storage instead of being refused. A model that fits (up to about
  half the phone's memory) is copied into memory in the arrangement the fast code wants. A larger one is left in
  its file and read from flash storage as each part is needed; nothing is written to storage. The screen says so
  when it happens. It is very slow: measured on the Fold 7, a 9 GB model wrote one token about every 9 seconds
  (a 4 GB model that fits writes 14 a second). Loading such a model the ordinary way is what must not happen: it
  filled the Fold's memory and swap and made the whole phone struggle until it was stopped.
- **Where the engine comes from.** Not from this folder. The native bridge (`pocketai.cpp`), its Kotlin front
  (`dev.pocketai.engine`) and llama.cpp are built from the Pocket AI project, named by `pocketAiDir` in
  `gradle.properties` (`D:\salavage\pocket-ai`): `android/engine` and `llama.cpp` there. The Pocket AI app is built
  from the same engine, so there is one copy of it.
- **Limits.** 64-bit ARM phones only: the APK now holds native code for `arm64-v8a` and will not install on
  anything else. The APK grew from 1 MB to 6.5 MB. Text only: no pictures, no voice, no documents. The chat
  template is one of llama.cpp's built-in ones (ChatML when the model's own is not known to it). Heat slows both
  phones within a minute or so of steady writing. Keep the screen on the app while it writes: what Android does to
  a reply when you switch away has not been tried.
- **What has been run on a phone** (Galaxy Z Fold 7, 2026-11-24, driven over adb). The Offline tab shows in the
  page's top row and opens the screen; so does More > Offline model. The right engine build was chosen
  (`android_armv8.6_1`). A 1.1 GB model was chosen through Android's picker and loaded from the file it handed
  over in 1.6 seconds, it answered a question (10 tokens read at 57 a second, 901 written at 35 a second, its
  working hidden), and it was listed under "Used before" afterwards. The two ways of holding a model (in memory,
  from storage) were measured on the same phone with llama-bench. **Not yet seen on a phone:** a model too large
  for memory loaded from inside the app (the engine setting it uses was measured with llama-bench only), the
  buttons on the "Can't reach your PC" and pairing screens, Stop in the middle of a reply, and anything at all on
  the Armor 8 Pro.
- **Finding a model in the picker.** A file copied to the phone over adb did not show in the picker's Downloads
  list (Android had not indexed it). It showed when reached through the phone's own storage in the picker's side
  list, in a folder of its own (`AI-models`).
- **Tests.** `LocalAiTest.kt`: the "Used before" list, text that arrives split in the middle of a character,
  hiding a model's working, whether a model fits in memory, and the settings chosen for each phone.

## Version 1.6: choosing a file for the page

A file box on the PC's page did nothing in the app: a WebView has no file picker unless the app gives it one.
Now it has. The one file box there is today is Studio's "Upload a file as a take".

- **What happens.** Tapping the box opens Android's own file picker (on some phones, first a choice between
  apps such as Gallery and My Files). It offers the kinds of file the box asks for; Studio's asks for video and
  audio. The file you choose is handed to the page, which uploads it to the PC as it would in a browser.
  Cancelling the picker leaves the box empty.
- **Which page gets a picker.** Only the PC's own page, at an address checked in this run of the app, the same
  rule as for the microphone and the bridge. The page is asked again when the picker closes; if it is no longer
  the PC's, the choice is dropped.
- **No new permission.** The app does not ask for access to your storage. Android lets it read the one file you
  chose and nothing else, for as long as the app's screen lives. The app keeps no copy.
- **The kinds of file** come from the box's own `accept` list when every entry is a plain type (`video/*`,
  `audio/mpeg`); a list with file endings in it (`.mp4`), an odd one or none means every kind (`FilePick.kt`,
  with `FilePickTest.kt`).
- **Limits.** Keep the app on screen while a large file uploads: what Android does to an upload when the screen
  turns off or you switch away has not been tried. If the route changes mid-upload (leaving home Wi-Fi, say) the
  page is loaded again and the upload is lost; choose the file again. There is no camera option in the picker:
  the box is for files that already exist.
- **Not run on a phone.** Built, unit-tested and linted on the PC. That the picker opens, that the chosen file
  reaches the page with its name and size, and that a large upload runs to the end from inside the app have not
  been seen on a device. First thing to try: Studio, Takes, tap the file box, choose a short video, press upload.

## Version 1.5: more than one way to reach the PC

Until now the app knew one address: the PC's Tailscale address. The PC can now be reached three ways, the app picks
one that works, and it switches by itself when the phone's network changes.

| Route | Shown as | What it is |
| --- | --- | --- |
| The home network | Home Wi-Fi | `https://<the PC's address at home>:8768`, encrypted with a certificate the PC made for itself |
| Tailscale | Tailscale | `http://100.x.y.z:8766`, as before; Tailscale encrypts it |
| A website | Your website | ordinary `https://` to a site that passes requests on to the PC. The PC does not offer one yet, so this route has never been tried |

### What it does

- **Learning the routes.** The app asks the PC for them (`GET /api/remote/routes`) on whichever route it is using.
  Pairing is unchanged and still happens over Tailscale, so the first list always arrives that way. A PC whose
  manager has no such list answers 404: the app then has the one paired address, and looks and behaves as 1.4 did
  (no route is named anywhere, the same connecting and offline screens, the same seven seconds to answer). What
  differs: that one extra question each time a route is chosen, and three error messages that now also mention
  home Wi-Fi.
- **Choosing.** The home network first, but only while the phone is on Wi-Fi or Ethernet; then Tailscale; then the
  website. A route works if the PC answers `GET /api/remote/routes` on it. The PC lists every home address it has
  and most are dead from where the phone is, so they are all asked at once and get about a second and a half
  together. Tailscale is asked at the same moment (four seconds), so when home does not answer its reply is already
  there. The website is asked only when nothing else answered. Within a kind, the address that worked last time is
  preferred, so two addresses that both work do not take turns.
- **When.** When the app starts, each time it comes back to the front, when the phone's network changes (Wi-Fi
  coming or going, mobile data, a VPN going up or down), and when two calls running have failed on the route in use.
- **Everything follows.** The page, the watcher, the fingerprint screens and speech all send through the one route
  in use (`Link.kt`). When it changes while the page is up, the page is loaded again from the new address at the
  same place (the same tab and task), with a short message saying which route it is now. Text you were typing into
  the page is not kept across that.
- **Where you see it.** **More** has a line such as "Route: Home Wi-Fi (192.168.1.30:8768)". The watcher's ongoing
  notification names the route in the small line beside the app's name. When no route works, the offline screen
  lists what was tried and how each ended: no answer; something answered but could not show that it is your PC; it
  did not accept this phone; not tried because the phone is not on Wi-Fi. With the offline screen up, the app
  connects by itself as soon as a route answers after a change of network.

### The trust rules, in plain words

These are the point of the version. Each is kept in one place in the code, named here.

- **The token never travels in the clear, except inside Tailscale.** Plain `http://` is used only to a tailnet
  address (`100.64.0.0/10`, a `*.ts.net` name, Tailscale's IPv6 prefix). `Api.kt` checks this for every single
  request, whoever asked for it, and sends nothing otherwise. An address has to be written the plain way to count
  (`100.064.0.1` does not).
- **At home, the PC proves itself with its own certificate and nothing else.** The PC tells the phone the SHA-256
  of its certificate (the pin). On a home address the app accepts a connection only if the certificate the server
  shows is exactly that one (`PinnedTls.kt`). No certificate authority is asked and the name in the certificate is
  not looked at, because the PC's address changes; the pin is the whole check. If it does not match, the
  connection ends inside the TLS handshake, before any part of a request (the path, the token) has been sent; that
  address counts as unreachable, and plain http is never tried in its place.
- **That exception is made one connection at a time.** The pinned check is set on the one connection that needs it.
  The app's defaults are not changed, so every other https connection is checked the ordinary way.
- **A home address has to be a home address.** `10.x`, `172.16` to `172.31`, `192.168.x`, an IPv6 unique-local
  address, or a `.local` name; anything else the PC lists as a home route is ignored. No public certificate
  authority issues certificates for such addresses, so nothing but the pinned certificate can ever be accepted for
  one, in the app's own calls and in the page alike.
- **The website is ordinary https**: the system's certificate authorities and the name check, nothing special.
- **The route list and the pin are replaced only by the PC, over a route that was itself checked**: Tailscale, a
  home connection that passed the pin stored at that moment, or the website (`Routes.mayStore`). Nothing a page
  says, no link and no unchecked connection can change them. What is stored is checked again every time it is read.
- **The page obeys the same pin.** A WebView cannot vouch for a self-made certificate, so it asks the app
  (`onReceivedSslError`). The answer is yes only when the address is exactly one of the stored home addresses and
  the certificate shown is the pinned one. Every other certificate error, anywhere, ends that request. When the pin
  changes, the WebView is made to forget what it was told before.
- **The token cookie sits at one address.** Before the page is loaded the WebView is given `cbm_token` for the
  address in use (marked Secure on https) and it is taken away from every address that had it before. It is never
  set for an address that was not checked first.
- **"The PC's page" means a page at a checked address.** The bridge (`window.CBMNative`), the page's microphone
  permission and the page's place in the bottom bar work only for a page whose address is a route the app has
  chosen in this run, after the PC answered on it with this phone's token. A route that is merely stored does not
  count, and nothing else does. Plain http to another port of the PC (Studio's media) is allowed only at its
  tailnet address.
- **A refusal has to come from the PC.** When no route works, "This phone is no longer paired" is shown (and the
  watcher stops) only if the PC itself turned the token down at its Tailscale or home address. A website that
  answers 401 while nothing else answers counts as unreachable, unless the website is the address the phone was
  paired with. Once a route is in use, a 401 on it is believed, as before.

Fingerprint approval is untouched: the same strict reading of the signed text, the same screen, the same key. Only
the address its calls go to is now the route in use. The signature is checked by the helper on the PC, not by the
connection, so a route can carry an approval but cannot make one.

### What the phone stores

Beside the pairing, in the same private preferences (not in any backup): the PC's route list as it sent it, the pin,
the address that worked last, and which address the WebView holds the cookie for. None of these is a secret (the
token is, and stays encrypted as before). All of it is removed by **Forget this PC** and by pairing again.

### Limits

- **Not run on a phone, and not against a live PC.** See "What is and is not verified". The website route is built
  to the contract and has never met a website.
- **Studio's video on Home Wi-Fi.** The page asks for its media at `http://<the PC>:8200`. From a page loaded over
  https that is plain http to a home address, which the WebView and the app both refuse, so video will not play on
  the home route until the PC serves it over https too. On Tailscale it plays as before.
- **The app cannot tell your Wi-Fi from any other.** On someone else's Wi-Fi the home addresses are still asked
  (about a second and a half, at start and on coming to the front) before Tailscale is used. The pin makes that
  safe: another machine at one of those addresses is sent nothing.
- **Names ending in `.local`** are looked up only by recent Android versions (12 and newer, going by Android's own
  notes; not checked here). The PC's numeric addresses are the ones that matter; if the PC's address at home
  changes, the phone learns the new one the next time it reaches the PC at all.
- **If the PC makes itself a new certificate**, Home Wi-Fi stops working ("could not show that it is your PC")
  until the phone has reached the PC once over Tailscale and been told the new pin.
- **A switch loads the page again.** The place is kept, text being typed is not. A fingerprint screen that is
  waiting on the PC when the network vanishes silently may take up to half a minute to notice; nothing is approved
  by that.
- One new permission, `ACCESS_NETWORK_STATE` (granted without asking): it tells the app whether the phone is on
  Wi-Fi and when the network changes.
- New files: `Routes.kt` (pure: reading and checking the list, the order, who may replace it, the pin; with
  `RoutesTest.kt`), `PinnedTls.kt` (the certificate check; `PinnedTlsTest.kt` runs it against a real TLS server),
  `RouteChoice.kt` (asking the candidates and deciding; `RouteChoiceTest.kt`), `Link.kt` (the route in use, the
  phone's network, storing). `Api.kt` gained the plain-http rule and the pinned connection.

## Version 1.4: fingerprint approval of admin commands

An administrator-level command on the PC used to need a click on Windows' own consent screen, at the PC. Now the PC
can ask this phone instead. The phone shows exactly what would run, you allow it with your fingerprint, the phone
signs the request with a key held in its secure hardware, and a helper on the PC runs that one command, once, only
if the signature checks out. The manager in between only carries messages; it holds no key. The PC's side is
`cbm/elevate.py` (the messenger) and `cbm/elevate_helper.py` (the helper that checks the signature and runs the
command).

### What you see

- **The consent screen** (`AdminActivity`, native, not part of the PC's page): "Run this as administrator on
  <PC>?", the command in fixed-width type (all of it, wrapped, selectable; a long one says how long it is), the
  folder, the reason, who asked, a countdown to the request's expiry (five minutes after it was made), and two
  buttons: **Don't allow** and **Allow with fingerprint**. Allow puts up Android's own fingerprint dialog. After
  that the screen shows the command running and then how it ended: the exit code and the end of its output.
- **How you get there.** With "Watch for approvals and answers" on, a notification on its own channel, "Admin
  approvals" (high importance). It says only that a command is waiting; tapping it opens the consent screen. There
  is no Allow in the notification. Or from the PC's page, which opens the same screen (`CBMNative.adminPrompt`).
- **More > Fingerprint key** (`AdminKeyActivity`): set the key up, see its number, check whether the PC has
  enrolled it, remove it.

### Enrolling this phone, once

1. On the PC, install the elevation helper if it is not there yet: `D:\_migration\RUN-8-INSTALL-DISPATCH-ELEVATION.cmd`.
2. In the app: **More > Fingerprint key > Set up**. The phone makes the key and offers its public half to the PC.
   Making the key asks for nothing; the phone needs a fingerprint set up in its Settings first. The screen then
   shows the key's number, sixteen digits in four groups such as `0529-3889-4750-6556` (set on the screen as two
   lines of two groups).
3. At the PC, run `D:\_migration\RUN-9-ENROL-FINGERPRINT-KEY.cmd` and type that number (all sixteen digits; the
   dashes can be left out). Typing it at the PC is what makes the PC trust the key: a key that merely arrives over
   the network is trusted for nothing. The number is that long so that no other program can cheaply make a key of
   its own with the same number and have it enrolled instead.
4. Back on the phone, press **Check**. It should say "This phone can approve admin commands on <PC>".

Adding or removing a fingerprint on the phone ends the key for good (Android does this, by design). The app notices
the next time the key is needed, removes it and says so; set up a new one and enrol it the same way.

**Remove this key** deletes it from the phone. The PC goes on trusting it until it is revoked there: at the PC, in
an administrator window, `helper.py revoke <number>` (the helper is in `C:\ProgramData\CbmElevate`). **Forget this
PC** does not remove the key; the two are separate.

### The rules the app keeps

- **You are shown what is signed.** The PC sends one text to sign. Everything on the consent screen (command, PC,
  folder, reason, who asked, expiry) is read out of that text and nothing else in the PC's reply, and that text is
  signed byte for byte. `AdminRequest.parse` accepts only the exact form the PC writes (keys in order, no spaces,
  each key once, plain values) and checks it by writing the fields out again and comparing; a text that could be
  read two ways, one that names the command twice for instance, is not shown and not signed. Only version 1 is
  accepted, and only with an id, a command, a PC name and an expiry. The helper on the PC applies the same test
  before it runs anything, so the phone and the helper cannot read one text differently.
- **The text is fixed once shown.** If the PC later sends different text for the same request, nothing is signed
  and the screen says the request changed.
- **A fingerprint for every signature.** The key is made so that the phone's hardware refuses to sign without a
  fresh fingerprint (or another biometric Android rates as strong; never the PIN) for that one signature. Nothing
  is remembered between requests, nothing is approved by voice or from a notification.
- **Text from the PC is only ever text.** Characters that hide or reorder what is drawn (control characters,
  zero-width marks, right-to-left overrides) are written out as `<U+202E>` with a warning. Selecting text offers
  nothing to open or dial.
- **The screen is the app's own.** Other apps cannot open it (not exported), it is kept out of screenshots, screen
  recordings and the recent-apps picture (`FLAG_SECURE`), on Android 12+ other apps' windows are hidden while it is
  up, and the Allow button ignores a press that comes through another app's window. It does nothing unless the
  phone is paired.

### What happens when

| Situation | What the screen does |
| --- | --- |
| The request expires while open | The countdown (worked out on the PC's clock, from the `Date` of its replies) reaches zero: "This request has expired", and the fingerprint dialog is taken down |
| Allowed, refused or expired somewhere else | The screen is told within moments (it keeps a call to the PC open) and shows what became of it |
| PC cannot be reached | Says so and keeps trying while the question is up; Retry when the request cannot be fetched at all |
| The PC refuses the signature (403) | "This phone's key is not enrolled at the PC", with a button to Fingerprint key |
| You cancel the fingerprint dialog | Nothing happens; the question stays |
| Too many failed tries, or no fingerprint set up | Android's own message is shown; the question stays |
| The reply was lost after you allowed | Says it is not known whether the approval arrived, then shows where the request stands |
| The request cannot be read exactly | "This request cannot be shown"; nothing can be allowed, Don't allow still works |

### The bridge

Three more methods on `window.CBMNative` (the page checks `typeof CBMNative.adminPrompt === 'function'`). Like the
others they work only while the page on show is the paired PC's own, and the last two only while the app is on
screen.

| Call | What it does |
| --- | --- |
| `CBMNative.adminInfo()` | `{"supported": true, "why": "", "has_key": true, "code": "0529-3889-4750-6556"}` as a JSON string (`code` is `null` without a key; `{}` for any page but the PC's) |
| `CBMNative.adminPrompt(id)` | opens the consent screen for that request; `id` must look like `a-1f2e3d4c`, anything else is ignored |
| `CBMNative.adminKey()` | opens Fingerprint key |

The page hands over an id and nothing more. The consent screen fetches the request itself, so what the page says
about a command plays no part in what you are shown or what is signed.

### What the phone stores

- The key: an EC P-256 signing key in the Android Keystore under the alias `dispatch-admin-approve`, in StrongBox
  when the phone has one. The private half cannot be read out by this app or any other, is in no backup, and does
  not move to a new phone. The public half goes to the PC.
- The ids of admin requests already announced, with the pairing, so the watcher announces each once.
- Nothing else: no command, no output and no signature is kept after the screen closes.

### Limits

- Needs Android 9 or newer and a fingerprint (or other strong biometric) set up; otherwise Fingerprint key says
  "Not available on this phone" and why. On Android 9 the app cannot ask whether a fingerprint is set up, so that
  is only found out when the key is made or used.
- Needs a manager with `/api/elevate/*` and `elevate` in `/api/state`. Against an older one the watcher does
  nothing new and Fingerprint key says the PC does not have fingerprint approval yet.
- The alert depends on the watcher, so everything under "Doze" below applies; a request lives five minutes. The
  alert is withdrawn when the request stops waiting, and goes by itself after six minutes.
- A dispatcher task that is an admin command is announced once, on the "Admin approvals" channel, and no longer
  also as an ordinary approval.
- The command's output is shown from its end, at most 20,000 characters, and the screen says when the start was
  left out. The full output is on the PC.
- What the app checks protects you from a manager that lies about a request. It cannot protect you from allowing a
  command you did not read, and it cannot tell a harmful command from a harmless one.
- New files: `AdminRequest.kt` (pure: reading the signed text, expiry, the key's number, with
  `AdminRequestTest.kt`), `AdminKey.kt` (the Keystore key), `AdminActivity.kt`, `AdminKeyActivity.kt`.
- **Not yet run on a phone.** See "What is and is not verified" at the end.

## Version 1.3: the persona

The Dispatcher's persona (its name, its character, rating its replies, its greeting, its memory of you) lives in
the PC's pages, so it shows in the app without anything native. What the app itself gained:

- **Its name.** The app reads the persona's name from `/api/state` (`persona.name`) when it connects, keeps it with
  the pairing, and uses it for the microphone button's label, the phone recogniser's prompt and the title of answer
  notifications. A value that is not a plain name (1 to 24 letters, digits, spaces or `' . _ -`) is ignored.
- **Answers while the app is closed.** "Watch for approvals" is now "Watch for approvals and answers". When a task
  this phone sent ends while the app is not on screen, the watcher fetches it and shows what the persona said: its
  spoken report (`spoken`), or its own reply, or the start of the written report; for a failed task, why. Tapping
  opens the app on that task. The PC says which tasks are this phone's through `"you"` in `/api/state`
  (`device:<name>`), matched against each task's `actor`. The first look after pairing only records what is already
  there, at most three answers are shown per poll, and opening the app clears them. They use their own notification
  channel, "Answers", which can be silenced apart from approvals.
- New file `Persona.kt` (pure: name, own tasks, what to show) with `PersonaTest.kt`.

Needs the manager from 2026-11-14 or later for `persona` and `you` in `/api/state`; against an older one the app
behaves as 1.2 did.

## Version 1.2: typing, and talking with the Dispatcher

### Typing into the page

You could not type into the Dispatcher from the app: the keyboard closed as soon as it opened. The cause was on the
page (it redrew itself on every resize, and the keyboard opening is a resize, so the text box you had tapped was
thrown away); that is fixed on the web side. The app was checked for anything that could add to it, and tightened:

- `Ui.kt` (`fitSystemBars`): Android reports the keyboard's size several times while it slides in. The root's
  padding is now set only when it differs, and the bottom bar is hidden or shown only when the keyboard really
  changes between open and closed, so the page is resized once per change. "Open" now means the keyboard takes room
  at the bottom of the screen (a floating keyboard no longer hides the bar).
- `MainActivity`: the WebView is told outright that it can hold the focus, and takes it when the page appears. If
  the bar holds the focus when the keyboard opens (keyboard or switch navigation), the page gets it before the bar
  is hidden, so hiding the bar can never leave the focus somewhere that closes the keyboard.
- Still `adjustResize`, never `adjustPan`. On Android 11+ the app pads its root by the keyboard's inset itself (the
  window is edge to edge, as Android 15+ requires); on Android 8 to 10 the window is not edge to edge and
  `adjustResize` shrinks it, with the bar staying above the keyboard.

### The bridge: `window.CBMNative`

The page is plain http, and a WebView gives such a page no microphone (`navigator.mediaDevices` does not exist
there). So the app records for the page. Inside the app the page sees a `CBMNative` object (`TalkBridge.kt`):

| Call | What it does |
| --- | --- |
| `CBMNative.info()` | `{"app": "dispatch", "bridge": 1, "record": true, "speak": true, "offline": true}` as a JSON string (`record` is false on a phone without a microphone; `offline` is there since 1.7 and says the phone can run the Offline screen's model) |
| `CBMNative.offline()` | since 1.7: opens the app's Offline screen (see Version 1.7). The page shows its Offline tab only when `info()` says `offline` is true |
| `CBMNative.listen('{"auto_stop": true, "silence_ms": 1300, "max_s": 30}')` | opens the microphone and records 16 kHz mono 16-bit; when it stops, sends a WAV to `POST /api/talk/hear` |
| `CBMNative.stop()` | stop now and send what was recorded |
| `CBMNative.cancel()` | stop and throw away (also gives up on a recording already being sent) |
| `CBMNative.speak(text)` / `CBMNative.hush()` | the phone's own text-to-speech voice, and stopping it |

The app answers by calling `window.CBMNativeEvent(event)` on the page, if the page has that function:
`listening`, `level` (ten a second, 0..1), `speech`, `transcribing`, `heard` (the PC's JSON from `/api/talk/hear`
plus `"type": "heard"`), `error` (`code`: `permission`, `no_speech`, `network`, `server` or `busy`, with a `message`
in plain words), `idle`, `spoke`, `speak_error`, and `mic_button` when the bar's microphone button is pressed.

How it behaves:

- **When recording stops** (`Audio.kt`, `Recorder.kt`): the app measures how loud each 20 ms of sound is against the
  room's own level, which it keeps learning as it listens. About a tenth of a second of sound well above the room
  is speech (`speech` event). With `auto_stop`, `silence_ms` of quiet after speech ends the recording. With no
  speech at all it gives up after 8 seconds (`error` / `no_speech`), with or without `auto_stop`. `max_s` is a hard
  stop (limits: `max_s` 1 to 120, `silence_ms` 300 to 10000).
- **Every `listen()` ends with exactly one of** `heard`, `error` or `idle`. `idle` is sent after `cancel()`, and
  whenever the app stops listening or speaking by itself with nothing else to report (after `hush()`, or when the
  app leaves the screen). A `speak()` ends with `spoke`, `speak_error`, or `idle` if it was hushed; a newer
  `speak()` or a `listen()` replaces it silently.
- **`busy`** is the code when the microphone could not be opened (another app may have it), when `listen()` is
  called while the last recording is still being sent, or when the app is not on screen. Calling `listen()` while
  already listening just sends `listening` again.
- **Permission.** The first `listen()` makes Android ask for the microphone (`RECORD_AUDIO`). If you refuse, the
  page gets `error` / `permission` with a message saying where to allow it: your phone's Settings, Apps, Dispatch,
  Permissions, Microphone.
- **Where the audio goes.** To the paired PC only, with the same token as every other native call, as one request.
  The recording is held in memory and never written to the phone's storage. A 401 from the PC shows the
  "no longer paired" screen.
- **Which page may use it.** WebView offers `CBMNative` to any document it loads, so every call first checks, on the
  main thread, that the page on show is the paired PC's own origin (same scheme, host and port); for anything else
  it does nothing, and `info()` returns `{}`. Events are only ever sent to that page, and are always built as JSON
  objects, never by gluing text into script.
- **Never in the background.** When the app leaves the screen, a recording in progress is stopped and thrown away
  and the microphone released; the phone's voice is stopped too. A recording already on its way to the PC is
  allowed to finish. While listening, sending or speaking, and for a minute after, the app keeps the screen on, so
  a hands-free conversation is not cut off by the screen timing out between turns.
- **The phone's voice** is created the first time `speak()` is called and shut down with the screen. Starting to
  listen stops it, so the phone does not record itself. `speak()` while listening is refused (`speak_error`).
- **The bar's microphone button** sends `mic_button` to the page. If the page's handler returns `true`, the page
  takes it from there (it calls `listen()`). If not (an older page, or no page), the app falls back to what it did
  before: Android's speech recogniser, then `POST /api/dispatch`. The button is now shown on every phone with a
  microphone, not only when a speech recogniser app is installed.

## Version 1.1: the glob design

The PC's pages were redesigned around globs, and the app's own surfaces now match them.

- **Look.** A glob is a luminous orb on a near-black field: a soft glowing body with a white-hot core, filled with
  small globs linked by thin threads. Nothing circles it (no ring, no outline). Movement along the threads shows
  work in progress; a crown of evenly spaced, equal spikes means it needs you.
- **One palette, always dark**, in the light and the dark system mode alike: `res/values/colors.xml`. The amber is
  the single resource `@color/accent` (`#FF9A1F`). The icon, the glob, the bar, the buttons, the ripples and the
  alerts all derive from it, so changing that one line recolours the app. (The colour picked on the web side is
  kept by the page; the app does not read it.)
- **App icon**: an adaptive vector glob (`ic_launcher_foreground/background/monochrome.xml`).
- **`GlobView.kt`**: the glob drawn with Canvas, a port of `drawOrb` in `web/glob.js`. It is on the pairing screen
  (threads get busy while the link is checked) and on the connecting / offline / not-paired screen (busy while
  connecting, spikes when it needs you). It turns and pulses only while visible, and stays still when Android's
  "remove animations" setting is on.
- **Bottom bar**: black, the selected tab in amber, the microphone button a small amber glob (`mic_glob.xml`).
- **Alerts**: the status bar icon is a glob with its spike crown (`ic_stat_glob.xml`), tinted amber.
- **WebView**: dark before the page paints (no white flash); hardware acceleration stated in the manifest; media
  plays without a tap; requests and navigation to the paired PC are allowed on **any port** (Studio plays video
  from `http://<same host>:8200/...` and over WebRTC). Only a top-level link that leaves the PC opens in the browser.
- The page inside the WebView still follows the system's light/dark setting, as before: the WebView wears its own
  small theme (`ThemeOverlay.Dispatch.Page`) that reports the system mode, while the app's chrome stays dark.

## Build

Same toolchain as `AI-Cyberdeck/android/deckd`: Gradle 8.13 (wrapper), Android Gradle Plugin 8.13.0, Kotlin 2.1.0,
compileSdk/targetSdk 36, minSdk 26, Java 17 bytecode, built with Android Studio's JDK. Everything is already in this
PC's Gradle caches, so `--offline` works.

Since 1.7 the build also compiles the model engine: it needs the Android NDK 28.2.13676358 and CMake 3.22.1 (both
in this PC's SDK) and the Pocket AI project at the place `pocketAiDir` names in `gradle.properties`
(`D:\salavage\pocket-ai`, with `android/engine` and `llama.cpp` in it). The first build compiles llama.cpp seven
times over and takes a few minutes; later ones reuse it. A copy of this folder somewhere else on this PC still
builds, because that path is a full one. `Dispatch-1.6-src.zip` is the source as it was before 1.7.

```
set JAVA_HOME=C:\Program Files\Android\Android Studio\jbr
gradlew --offline testDebugUnitTest lintDebug
gradlew --offline assembleDebug          (APK: app\build\outputs\apk\debug\app-debug.apk)
```

To rebuild after a change, run the same lines again. Bump `versionCode` and `versionName` in
`app/build.gradle.kts` first if the APK is going onto a phone that already has the app. `adb install -r` updates
it in place (same debug key), so the pairing is kept.

`local.properties` points at the SDK in `%LOCALAPPDATA%\Android\Sdk`. Only a debug build is set up (signed with the
debug key); there is no release signing config.

## Pair

1. On the PC, enable remote access (`config.json`: `{"remote": {"enabled": true}}`), restart the manager, and create
   a pairing link in the Dispatcher. It looks like `http://100.x.y.z:8766/pair?t=<token>`.
2. Get the link to the phone and either paste it into the app and press **Pair**, or share it to **Dispatch** from
   any app's share sheet. A link written as `codemap://100.x.y.z:8766/pair?t=<token>` opens the app directly.
   A shared or opened link only fills the field; nothing is paired until you press Pair.
3. The app checks the link by calling `GET /api/state` with the token, then stores the pairing.

Storage: the address and token are in the app's private SharedPreferences. The token is encrypted with an AES-GCM
key held in the Android Keystore, and the app is excluded from backups and device transfers. The WebView also holds
the token as the `cbm_token` cookie in its own private cookie store, which is how the pages authenticate; it holds
it for the one address in use (see Version 1.5).

Plain `http://` is accepted only for tailnet addresses (`100.64.0.0/10`, `*.ts.net`, Tailscale's IPv6 prefix), where
WireGuard already encrypts the link; `https://` is accepted for any host. Cleartext requests from the page to any
other host are blocked. The paired PC itself may be reached on any port, so Studio's media server on `:8200` works;
as in any browser, the PC's `cbm_token` cookie goes to every port of that host. Pairing itself always uses the
address in the link; the PC's other routes are learnt afterwards.

**More > Forget this PC** removes the token, the PC's routes and their pin, the cookie, page storage and pending
alerts from the phone. Revoke the device on the PC as well to make the token itself useless.

## Using it

- Bottom bar: **Dispatcher** (`/#m=dispatch`), **Map** (`/#w=1`), **Studio** (`/#m=studio`). Links to other sites
  open in the browser; links to the PC on another port (a Studio video, say) open in the app. Back steps through
  the page's history, then leaves the app.
- Microphone button: talk to the Dispatcher. The page records through the app and the PC works out what you said
  (see "The bridge" above). With a page that does not handle the button, the phone's own speech recogniser is used
  instead: the recognised text is posted to `POST /api/dispatch` with `"source": "voice"` and the Dispatcher opens
  on the new task. The button is hidden only if the phone has no microphone.
- Typing: tap the Dispatcher's text box; the keyboard takes the bottom bar's place while it is open.
- If the PC cannot be reached by any of its routes, the app says so (and, with more than one route, which were
  tried) and offers Retry, and **Use the offline model**. **More > Reload** chooses the route again and reloads
  the page.
- **Offline** (the tab at the top of the page, or **More > Offline model**): a language model that runs on the
  phone itself. See Version 1.7.

## Watch for approvals

Off by default; turn it on under **More**. Android asks for the notification permission at that moment. While it is
on, a foreground service (with its own low-priority notification, which also names the route in use) calls
`GET /api/state` every 15 seconds over that route and posts
a notification when a task enters `needs_approval`. The title is the task text; tapping it opens the app on that task
(`/#m=dispatch&x.task=<id>`). There are no approve or deny buttons in the notification: approvals are reviewed in
the app. The alert is withdrawn if the task stops waiting. Turning the switch off stops the service. If the PC
revokes the phone, the service says so once and stops.

The same poll reads `elevate.waiting` from `/api/state`: the ids of administrator commands waiting for a
fingerprint. Each new one gets a notification on the "Admin approvals" channel that opens the consent screen for
that request (see Version 1.4 above). A PC that sends no `elevate` is an older one, and nothing is done.

## Known limits

- **Page microphone over plain HTTP.** WebView (like Chrome) only offers `getUserMedia`/MediaRecorder to secure
  origins, and `http://100.x.y.z` is not one, so the page cannot record by itself at that address. That is what the
  bridge is for: the page asks the app to record. (If the pages are ever served over HTTPS, for example with
  `tailscale serve`, the page's own recording works too: the app still grants it audio capture.)
- **Listening needs the app on screen.** There is no background recording by design. If you switch away or lock
  the phone, listening stops and what was being recorded is dropped.
- **When speech starts and stops is judged by loudness alone.** In a very noisy place it may not notice that you
  stopped (the recording then runs to `max_s`, or until the page calls `stop()`), and very quiet speech may be
  taken for silence. The numbers are in `Audio.kt` (`Vad`) and were set from Android's microphone rules and
  synthetic tests, not from a real phone.
- **The phone's voice reads in the phone's own text-to-speech language and voice.** It is the fallback; the PC's
  voice (`/api/talk/tts`), played by the page, is the main one.
- **Doze.** Android suspends network access for idle apps, foreground service or not, so alerts can be late when the
  phone has been still and unplugged for a while. Exempting Dispatch from battery optimisation in Android's settings
  avoids this. Polling every 15 seconds also costs some battery.
- The watcher does not start at boot or after a force stop; it resumes when the app is next opened.
- `/api/state` lists the 20 most recent tasks, so a task waiting behind 20 newer ones is not seen.
- If a voice command sent through the fallback (the phone's recogniser) times out and you press Retry, the PC may
  receive it twice.
- No download from the pages (the WebView has no download handler). Choosing a file to upload works from 1.6 on.
- On Android 10 to 12 the page's dark theme is the WebView's automatic darkening, not the page's own dark palette
  (Android 13+ passes the system's light/dark setting to the page properly).
- **What is and is not verified.** Version 1.6 was built, unit-tested and linted on the PC (134 tests, no lint
  errors), but its file picker has not been run on a phone or an emulator (see Version 1.6). Of what came before:
  the routes from 1.5 have not been tried from the app against a running PC,
  and neither has the fingerprint approval from 1.4. That includes the answer notifications from 1.3: which tasks
  are picked and what text is shown are tested, but no notification has been seen on a device.
  - Routes, verified by tests on the PC: reading the PC's reply as the contract writes it; every refusal (plain
    http for home or website, plain http to anything but a tailnet address, addresses not written the plain way,
    a home address that is not private, a pin that is not 64 hex digits, user names, queries, unknown kinds); the
    order of trying, home only on Wi-Fi, the last good address first within its kind; who may replace the list;
    stored lists being checked again when read. The certificate check against two fixed certificates and, on the
    PC's Java, `Api` against a real TLS server with a certificate made for the test: the pinned one is reached and
    gets the token, any other gets not one byte of a request (GET and POST), no pin means the system's check, the
    process-wide defaults are untouched. `Api` refusing to connect at all over plain http outside the tailnet.
    Choosing, with made-up answers: home wins at once though most of its addresses are dead, Tailscale after home
    has had its time, the website last, an older PC (404), a refused token against an unreachable PC, which page
    addresses count as the PC's, and when a certificate error may be passed.
  - Routes, not verified, because they need a real phone and the PC's home-network listener: Android's TLS stack
    making the pinned connection (the tests ran on desktop Java); the WebView asking about the PC's certificate,
    being answered, and loading the page over `https://192.168.x.y:8768`; the cookie arriving at the new address and
    going from the old; the network callbacks and the switch between Home Wi-Fi and Tailscale as you leave and come
    home; the page returning to its place; the route line in More and in the watcher's notification; the offline
    screen's list; `.local` names; all of it on Android 8 to 11; and the website route in every respect.
  - First things to try for routes: at home with Tailscale off, open the app and look at More (it should say Home
    Wi-Fi); turn Wi-Fi off and watch it move to Tailscale and keep its place; turn it back on; start the watcher
    and read its notification; with both off, read the offline screen; play a Studio video on each route.
  - Fingerprint approval, verified by tests on the PC: reading the signed text (the contract's example, the two
    reference texts the PC produced, and a command with quotes, backslashes, line ends, control characters and
    non-English letters as the PC's own code writes it), refusing every other form of it, the request id check,
    the expiry and countdown arithmetic, the key's sixteen-digit number against the contract's example and
    against exact arithmetic, finding this key among the PC's enrolled keys, which requests
    the watcher announces, hidden characters being written out, and the HTTP calls (a held call, giving one up, a
    refused signature, the PC's clock).
  - Fingerprint approval, not verified, because it needs a real phone and a PC with the helper installed: making
    the key (in StrongBox or not), Android's fingerprint dialog and its errors, that the PC accepts the signature,
    a key ended by a change of fingerprints, every screen's layout, the notification and its tap, the countdown,
    the live progress and result, the page opening the screens through `CBMNative`, and all of it on Android 9
    and 10.
  - First things to try for it: Set up and enrol the key; run `cbm.py admin run --reason test -- whoami` at the PC
    and allow it; refuse one; let one expire with the screen open; cancel the fingerprint dialog; allow with a key
    the PC has not enrolled; add a fingerprint in Settings and try to allow again.
  - Verified by tests on the PC: the WAV file (header and samples, also read back by Java's own WAV reader), the
    loudness measure and the meter's scale, when speech starts and ends (on made-up loudness and made-up samples),
    the options' limits, cutting long text for the phone's voice, the upload (headers, token, body, the PC's error
    text, a 401, a cancelled upload), and everything 1.1 tested (link parsing, which hosts count as the PC, API calls).
  - Not verified, because it needs a real phone: that typing now works end to end; that the microphone opens and
    the recording sounds right; that speech is noticed and silence ends it at the levels a real microphone gives;
    the permission question and its refusal; the events arriving on the page and the page's `true` stopping the
    fallback; the phone's voice (and that Android 11+ finds it); the screen staying on during a conversation; the
    microphone being released when you leave the app; behaviour on Android 8 to 10.
  - First things to try on a phone: type a message to the Dispatcher; press the microphone button and speak; let it
    answer aloud; refuse the microphone once and see the message; switch away while it listens and check the
    microphone indicator goes out.
  - From 1.1 and still worth a look on a real screen: the icon in the launcher (and as a themed icon), the glob's
    animation and its spikes on the offline screen, the alert icon in the status bar, that the page still turns
    light in the system's light mode, and Studio video from `:8200` (and WebRTC) starting without a tap.

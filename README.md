# Codebase Manager

A map of every project on the D: drive by function and connector, agents that keep its written notes
current, a search engine other AI models can call, a voice dispatcher that sends agents to do work
with your approval, and the recording studio's controls, all in one dashboard. Python standard
library only; nothing to install.

```bash
python cbm.py serve          # the dashboard at http://127.0.0.1:8765
python cbm.py --help         # every command
```

## The dashboard

http://127.0.0.1:8765, always running: the startup task "Codebase Manager" (no administrator rights)
starts `cbm.py keep run` when you log on, which starts the manager with no window, restarts it whenever
it stops, and writes what it prints to `data/logs/serve.log` (its own notes: `data/logs/keep.log`).
`cbm.py keep status` shows the state; `cbm.py keep restart` restarts it after its Python changed, and
refuses while dispatcher tasks are in progress unless given `--force`. The listener for paired phones
keeps trying until Tailscale has an address. To stop it for good:
`Unregister-ScheduledTask -TaskName 'Codebase Manager'`.

| Tab | What it is |
|---|---|
| Map | The workspace as a ball; open it for project bubbles, open a project for its components. Dots are functions, lines are calls. Bubbles are soft (drag them). Lines flow, caller to callee, on anything with a task running or a file changed in the last few minutes. |
| Search | Find sections, files, functions, routes and dependencies across every project; see a result's connections; build a context bundle to paste into a model. |
| Dispatcher | Speak or type to it. It answers conversation itself, as a persona you can shape and teach, and speaks its replies; for work, a router model plans the task, an agent runs it, and anything beyond reading waits for your approval. Tasks show as globs in the bottom dock on every tab. Includes the audit log, phone pairing, voice learning and the persona. |
| Studio | Scrapwired Studio's console (live, plan, takes, editor, devices), proxied from port 8200, video included. |

## Layers and what they cost

| Layer | Kept current by | Cost |
|---|---|---|
| Structural index (sections, files, functions, imports, calls, HTTP routes) | Re-indexed every 60 s while the dashboard runs, or `cbm.py index` | No model tokens |
| Notes per section (purpose, category, key functions, connectors, gotchas) | A note records the file hashes it describes; a changed file marks it out of date; `cbm.py sync` or the Map's buttons send read-only agents | About $0.002 to $0.02 per section with Haiku |
| Search | Built from the two layers above, in memory | No model tokens |

## Dispatcher permissions

Agents never change your files directly. A job runs at one of four scopes, enforced by how its
process is started:

| Scope | What happens | Asks you |
|---|---|---|
| read | an agent reads files on any drive and answers | never |
| workroom | an agent works on a copy of the project in its own room and runs commands sealed there | at level 0 |
| overwrite | the manager copies what changed in a room back over the original, backing up what it replaces | at levels 0 and 1 |
| machine | an agent acts on the real PC: any command, any file | unless PC control is automatic (level 3); off when PC control is off |
| admin | the elevation helper runs one command with administrator rights | always: your fingerprint on your phone, at every level |

Executors: Claude Code (all scopes), Gemini CLI (read, workroom without commands, machine; no spending
cap, time limit only), local Ollama models that can use tools (read, workroom, machine).

**Local models as agents.** A local model has no command-line agent of its own, so the manager is its
hands (`cbm/localagent.py`). A model that Ollama reports as able to use tools is offered them through
Ollama's tool calls: `read_file`, `list_files` and `search_text` at read scope (anywhere on the PC,
credential files closed), plus `write_file`, `replace_in_file` and `run_command` in a room. Every call
is decided by the same guard that confines a Claude agent (`guard.py`): writes only inside the room,
and a command is never run as written but goes through the seal, so it can read everything and write
only inside the room. Each call is an event on the task and an entry in the audit log. Nothing has to
be switched on: choose "Local models" under *Run by* with a model that can use tools (the model list
marks the others "answers only"; a job that needs more than reading is then answered with a note saying
why nothing was changed). What approves the job is the control level, as for any agent.

At machine scope a local model acts on the real PC, behind the same gate as a Claude agent: PC control
has to be switched on (`ask` at any level, or `auto` at level 3, set at the PC), and each job then waits for your approval unless you
made PC control automatic at level 3. There is no room and no seal at that scope: `write_file` and
`replace_in_file` work anywhere, and `run_command` runs PowerShell as you, without administrator
rights and without the environment variables that hold secrets. The file tools still keep credential
files closed. A step that needs administrator rights goes through `run_admin_command` (or `cbm.py admin run`) and your
fingerprint, as for any agent. A small model follows instructions less reliably than Claude; with PC
control on "ask" you see the job before it starts, not each command it then runs.
`dispatch.local_agent_steps`
(40) caps how many steps a job gets, and `dispatch.local_agent_ctx` (8192) is the context window a
model is loaded with when it is not the one already loaded (that one keeps its own `context_length` from `/api/ps`, so Ollama never unloads and
reloads it). A big model that does not fit the graphics card is slow enough to run into the time limit
(`dispatch.timeout_s`, 30 minutes).

When you ask the Dispatcher what an agent may do or what to switch on, it answers from the settings as
they are (`Dispatcher.access_lines`: who runs jobs, which local models can use tools, the control
level, PC control, the seal), and is told to name no setting that is not in that list.

### The workroom

`D:\Dispatch-Workroom` (`dispatch.workroom_root` in `config.json`) holds one room per project being
worked on: `<project>-<room id>\<project>\` is a copy of the project made when the first job needs it,
without build output, vendored code, tool folders (`.git`, `.pio`, ...) and files over 64 MB. Later
jobs on the same project continue in the same room. A job about no project gets the scratch room.

- The agent reads anything on the PC (credential-named files excepted), writes only inside its room,
  and has one way to run commands: the PowerShell tool, which the guard (`cbm/guard.py`, a hook that
  runs before every tool call) reroutes through the seal. The agent CLI's own permissions refuse the
  same writes, so there are two locks.
- The seal (`cbm/sealed.py`): a sealed command runs at Windows Low integrity with its privileges
  removed, in a job that caps memory and process count, runs below normal priority, has no clipboard
  or desktop access and is ended with everything it started. It can read what you can read and can
  write only inside the room: not the original, not your profile, not the registry, not the manager's
  own files. The manager also refuses any request a sealed command sends to its local address, so
  work in a room cannot approve itself or change a setting. The seal is tested when the manager
  starts; if it does not hold (the workroom must be on NTFS), rooms get no command tool at all.
- What changed is worked out against a manifest taken when the copy was made (Dispatcher → Workroom,
  or `cbm.py room list|changes|diff`). "Overwrite the original" (the button, or saying it) files a
  task that names the exact set of changes; if the room changes after that, the approval copies
  nothing. Every replaced file is backed up under `data/workroom/<room>/backups/<time>/`. Files
  deleted in the room stay in the original, and a file whose original changed after the copy was made
  is left alone until you settle it (keep the original's version, or use the room's).
- Deleting a room deletes its folder; its record and the backups stay.

### Control level

Dispatcher → Settings → Control level, changed only at the PC, never by a phone, by voice or by an agent:

| Level | Runs without asking | Waits for you |
|---|---|---|
| 0 Review everything | reading | workroom work, overwrites |
| 1 Workroom (default) | reading, workroom work | overwrites, control of the PC (when set to ask) |
| 2 Trusted | reading, workroom work, overwrites | control of the PC (when set to ask) |
| 3 Full control | everything, including control of the PC when that is set to automatic | nothing |

A second slider, Control of this PC, sets whether agents may act on the real PC: off, ask each time (at
any level, default), and (level 3 only) automatic. When set to off, a job that needs the real PC is declined. A consent prompt shows what is
asked, where, by whom and why before anything waits on you; an approval can narrow what was asked,
never widen it. Jobs sent from a phone are never approved automatically above the scope a phone may
approve by hand. Automatic approvals are written to the audit log as such (`approval.auto`).

Every command, plan, approval, tool call and result is appended to `data/dispatch/audit.jsonl`, a
hash-chained log; `cbm.py audit --verify` or the Audit view checks that no entry was altered or
removed. That check cannot detect the whole file being replaced unless you keep the head hash elsewhere.

### Agents: how many at once, which model, and the video workflow

How many jobs run at once is measured (`cbm/capacity.py`): one limit for agents of every kind together and
one each for Claude, Gemini and local models, the last being how many requests Ollama answers side by side
for one model. A job over a limit waits and starts by itself, oldest first; jobs on different local models
take turns. A local job with no model named gets the best installed model for its kind of work that fits
on the graphics card (`cbm/modelpick.py`). The kinds are quick, general, code, reasoning, vision and
writing; writing is anything about a video or what is published with it, so a job that says "build video"
or "script" is not handed to the coding model. Once a day for each kind the Hub is asked whether a better
model that fits exists (`cbm/hub.py`); one that does is offered as a download job. An offer the dispatcher
makes by itself always waits for you, at every control level. `cbm.py capacity` and `cbm.py models` print
the same from a shell.

The Agents tab (`web/crew.js`, `cbm/crew.py`; in the page and so in the Dispatch app) is where this is
watched and steered:

- **Overview and Jobs**: what runs against what may, what waits, every live job with its agent, model and
  kind, with Stop and a link to the job in the Dispatcher. Approving a job stays in the Dispatcher.
- **Limits**: your own ceiling for each of the four, 1 to 12 jobs, kept in `data/crew/settings.json` and in
  force at once. Auto hands a limit back to the measurement (or to `config.json`, where that sets one). The
  local limit can be lowered below Ollama's slots, not raised above them: that is `OLLAMA_NUM_PARALLEL`,
  set at the PC.
- **Models**: which model each kind of job gets and why, a model you settle for a kind, what the Hub offers,
  and a button that files a download job.
- **Video**: a workflow for one episode of Scrapwired Studio. Transcribe, rough cut and titles are the
  studio's own jobs, asked for through its API and watched. The last step is a dispatcher job (at read scope
  unless you choose Workroom or This PC for it, which then passes the same gate as any job) in which an agent
  drafts the YouTube package from the topic, the plan, the chapter starts in the cut and
  what was said on camera: titles, description, chapters, tags, thumbnail text, a pinned comment and ideas
  for Shorts. The draft is kept in `data/crew/drafts`, edited on the page with YouTube's own length limits
  counted, and copied out part by part. Nothing is uploaded, and the 1080p render stays in the Studio tab.

The tab is read on any route the manager answers. Limits and model choices are changed at the PC or over
Tailscale only, and each change is in the audit log (`crew.limits.changed`, `crew.models.changed`,
`crew.workflow.*`). The control level is not changed from this tab on any route. The website's front door
does not pass `/api/crew`, so over the website address the tab says so.

### The internet, and an agent asking for more access

**The internet** (`cbm/webtools.py`) is one switch, on by default, on the Agents page; like the control level
it is changed at the PC only. While it is on:

- A Claude agent at read or workroom scope gets its CLI's `WebSearch` and `WebFetch`. Nothing lets a call
  through but the web hook (`webtools.py guard`, run by the CLI before each call): a search passes, a page
  passes only when its address is on the public internet.
- A local model with tools gets `web_search` (DuckDuckGo's plain page, Bing's when that gives nothing) and
  `web_fetch` (one page as text, 7000 characters at a time), at every scope.
- Addresses on this PC, the home network and the tailnet are refused: by name before anything is sent, and
  again on the address a connection really reached. Only http and https, no proxy, only text.
- What comes back is marked as information from the internet, and every brief says a page is never an
  instruction. Every search and page is in the audit log with its words or its address.
- The planner is told to send anything current or uncertain to a read job that looks it up.

What it cannot do is stop an agent from putting something it read on this PC into a search or an address.
Credential files stay closed to it, and the switch is there. Switched off, read and workroom agents have no
web tool; a job with control of the real PC can still reach the internet through its commands, and Gemini's
own web tools are whatever its CLI gives it at that approval mode (not set from here).

**More access.** An agent at read or workroom scope that cannot do what was asked ends its report with
`NEEDS MORE ACCESS: <workroom or machine> - <why>`. The manager files the same job again with that access,
once (a job filed this way cannot ask in turn), and says so on the first job. Workroom follows the control
level. Control of the real PC asked for this way **always waits for your approval, at every control level**,
because what the agent read may have put the idea there; it is taken only at the PC or over Tailscale and not
at all while PC control is off. The log has `access.asked`. The video workflow waits for the second job; if
you say no, the first run's draft is kept when it wrote one.

### Administrator commands, approved by fingerprint

Windows asks for consent to an administrator-level change on a screen no program can reach, so such a
change could only be approved at the PC. For commands the Dispatcher runs, that click is replaced:

1. The request names one PowerShell command (scope `admin`, planned from what you said, or asked by
   an agent with control of the PC through `cbm.py admin run --reason "..." -- <command>`).
2. The Dispatch app shows the exact command, the PC, the folder, the reason and who asked.
3. After your fingerprint the phone signs that text with a key held in its secure hardware.
4. The elevation helper verifies the signature and runs exactly that command, once.

The helper (`cbm/elevate_helper.py`, with `cbm/p256.py`) is installed once by
`D:\_migration\RUN-8-INSTALL-DISPATCH-ELEVATION.cmd` into `C:\ProgramData\CbmElevate`, which only
administrators can write, and starts elevated at logon. A phone's key is enrolled at the PC with
`D:\_migration\RUN-9-ENROL-FINGERPRINT-KEY.cmd`, by typing the number the phone shows.

- The helper trusts only signatures. The manager carries requests but holds no key, so neither it,
  an agent, the control level, a voice nor another program on the PC can approve anything; this
  works at every control level and never runs on its own.
- A request is for this PC only, expires after five minutes and is accepted once. The helper keeps
  its own log (`C:\ProgramData\CbmElevate\log.jsonl`); the manager's audit log has `elevate.*` entries.
- `cbm.py admin status` shows whether it is ready and which keys are enrolled.
  `python -I C:\ProgramData\CbmElevate\helper.py revoke <code>` (elevated) removes a key.
- It does not answer Windows' own consent screen. A program that asks Windows for elevation by
  itself still shows that screen on the PC; run it through an admin command instead, and it starts
  already elevated. An installer or driver that opens its own windows and waits for a click still
  needs someone at the screen.
- The installer copies the helper as it is in this folder at that moment. Re-run RUN-8 after the
  helper's two files change.

## Talking with the dispatcher, and what it learns

The dispatcher hears and speaks through the two engines BMO (BiMo) runs on this PC: Whisper on port 8099 turns
a recording into words and Kokoro on port 8098 speaks the reply in BMO's voice. No audio leaves the PC.

- **Conversation.** The dispatcher talks as its persona (next section). A reply is a task that finishes at once
  with `plan.kind` "reply" and no agent. When the message is a job, the persona says so in a sentence (`say`
  on the task) and the configured router plans it from your own words; the persona never writes the job. When
  the agent finishes, its report is also said in the persona's words (`spoken`), with the written report kept
  in `result`. Approval is never given by voice: it stays a tap.
- **Voice learning** (Dispatcher, Settings). While it is on, each recording made through the dispatcher is kept
  under `data/talk/clips/` as 16 kHz WAV with what the recogniser heard, what was actually sent, and measurements
  (pace, pauses, loudness, background noise, pitch). Correcting the words before sending, or in the review list,
  marks a recording as checked and records the misheard words.
- **The bundle for BMO.** `python cbm.py talk bundle` (or the button) writes `data/talk/bundles/bmo-voice-<time>/`
  and a zip: the recordings with transcripts (`metadata.csv`, `manifest.jsonl`), a speaker profile as data and as
  plain sentences, voice-cloning reference clips, and ready-to-apply files for BMO's hearing (a Whisper prompt,
  word fix-ups, end-of-speech timing). Its README says how each file is used and how much the data can support.
  Nothing is copied into BMO's own folders.

`python cbm.py talk` prints the status and `python cbm.py talk profile` what has been learned so far.

## The persona

`cbm/persona.py` gives the dispatcher a character to talk as, and it is built like BiMo's brain so that what it
learns can be given to BiMo: a character text, a "how it talks" text, wit and initiative settings, rules, and
a people-book entry for you (personality, how you talk, habits, interests, facts, notes). Dispatcher, Settings,
Persona edits all of it.

- **Who answers.** With "Quick answers from the local model" on, a turn is answered by the model loaded in
  Ollama, on this PC, with the last 16 lines of the conversation and a running summary of what came before.
  If no model is loaded, BiMo's own (`bimo:latest`, or `dispatch.local_model`) is loaded in the background and
  the planning model (the router, Claude Haiku by default) answers in character meanwhile.
- **What stays on the PC.** What it knows about you, the conversation summary and the replies you liked are put
  only in prompts for a model on this PC. An online router gets the character, the rules and the last few
  exchanges, as it did before.
- **Memory.** It keeps lasting things you tell it about yourself, and every six turns the local model updates
  the four profile lines. All of it is listed in Settings, where each item can be removed.
- **Teaching it.** Each reply can be marked "Good" or "Not like that", with what it should have said and a rule
  for next time. Rules go into every prompt, liked and corrected replies are shown to the model as the voice to
  keep, and a reply marked wrong is left out of the conversation it sees.
- **The pack for BiMo.** `python cbm.py persona pack` (or the button) writes
  `data/persona/packs/bimo-persona-<time>/` and a zip: `persona_text.txt` and `extra_rules.txt` for the two
  settings of the same names in BiMo's brain, `brain_config.json` (those plus `wit`, `initiative`,
  `temperature`), `people.json` (your people-book entry), `conversations.jsonl` (chat-format training data, with
  corrections applied), `examples.md`, and a `Modelfile` for trying the character in Ollama. The voice bundle
  includes the same pack under `persona/`. Nothing is copied into BiMo's folders.

`python cbm.py persona` prints the status and `python cbm.py persona prompt` the character as the model gets it.
The data is in `data/persona/` (`card.json`, `owner.json`, `chat.json`, `thread.json`).

## Phones

`config.json` has `"remote": {"enabled": true}`: a second listener on this PC's Tailscale address,
port 8766, that refuses every request without a paired device's token. Pair a phone from Dispatcher →
Settings. A phone can approve up to the scope set there (default: overwrite). The firewall rule for the
tailnet is added by `D:\_migration\RUN-7-DISPATCH-REMOTE-FIREWALL.cmd`. The Android app is in
`android/` (see its README); it is a shell around these pages plus approval alerts and a microphone bridge.
Browsers do not allow the microphone on plain-HTTP pages, so on a phone the app records and sends the
audio to this PC itself; a phone's ordinary browser can type but not talk.

### Three ways in

The same pages and API, with the same device token, are offered on up to three routes
(`"remote": {"enabled": true, "lan": true, "web": true}`); the app picks one that works and switches
when the network changes (`GET /api/remote/routes` tells it what there is):

| Route | Address | What protects it |
|---|---|---|
| Tailscale | `http://<tailnet address>:8766` | Tailscale encrypts it; firewall rule from RUN-7 allows the tailnet only |
| Home network | `https://<LAN address>:8768` | TLS with this PC's own certificate (`data/remote/lan-cert.pem`, made once with Git's openssl); the app accepts only that certificate, whose SHA-256 it learns over a route it already trusts. The firewall rule from `D:\_migration\RUN-10-DISPATCH-LAN-FIREWALL.cmd` opens the port only on networks marked Private, from their own subnet; the listener also turns away addresses that are not local. |
| Internet | `https://<this PC>.<tailnet>.ts.net:10000` | Tailscale Funnel ends the public https connection on this PC and forwards to a listener on 127.0.0.1:8769. Switched on with `D:\_migration\RUN-11-DISPATCH-WEB-FUNNEL.cmd`, off with `tailscale funnel --https=10000 off`. Link to that address from your website. |

**Control of the PC is for Tailscale and the PC only.** A job at `machine` scope is taken only when it is
sent, and approved, at the PC's own page or over the Tailscale route. Sent over the internet address or
the home network it fails at planning with a message saying so, and an approval that arrives over those
two routes is refused (403), whatever the control level and the phone's approval scope are; the check is
made a third time where the job starts. Which route a request used is told from the port its connection
came in on (`remote.port_routes`, `Handler.route`), never from a header, a host name or an address the
caller sends; a port no listener was set up for counts as the internet route. Each task records its
route, and so do `command.received` and `approval.granted` in the audit log. Administrator commands are
not part of this rule: they need the fingerprint signature on every route. Tests:
`python -m unittest discover -s tests`.

**For the proxy in front of the internet route** (the Web Guardian's Caddy, `D:\salavage\web-guardian`):
`GET /healthz` is answered "ok" to this PC itself, without a token and without a log line, on the internet
listener and the PC's own; a request that carries `X-Forwarded-For` (one passed on for a visitor) is not
answered. A request that fails inside the manager is answered on the phone listeners with "something went
wrong on the PC" and a request ID only; what broke is printed to the manager's log under that ID. On the
internet route the ID is the proxy's `X-Request-Id` when it is one. The `Server` header names no software.
The home-network listener binds to this PC's one home-network address (`remote.lan_bind`), not to every
interface, and binds again when that address changes.
With the proxy in front, Funnel forwards to the proxy's port and not to 8769, so `config.json` names that
port: `"remote": {"web_front_port": 8770}`. The manager tells the app its internet address only while it
sees Funnel publishing one of the two ports (`remote.web_url`); without the setting the app is told there
is no internet route and drops it.

On every route a request without a paired device's token gets 401 and nothing else, a POST without
one is refused before its body is read, and an address that sends twelve refused requests in a
minute is turned away until the minute has passed. Admin commands need the fingerprint signature on
every route. Pairing a new phone still happens over Tailscale.

The Studio tab's video comes through the manager on every route, so it needs no other port:
recorded takes, proxies and renders by `GET /api/studio/media?path=…` (passed on as they arrive, with
byte ranges, so a player can seek), and the live view either by WebRTC (the offer goes through the
manager; the video itself needs a direct path to the stream server, so home network and Tailscale
only) or by HLS under `/api/studio/hls/<source>/` (the stream server's own player page, playlists
and segments). When WebRTC has not connected within nine seconds the live view changes to HLS by
itself; HLS is a few seconds behind.

The full-screen prompter is the manager's own page, `/prompter.html` (`web/prompter.js`): it asks
the studio for the director's state once a second and has the same keys as the studio's prompter
(space or → next, ← prev, m mark, r record, f mirror, t transcript; tap right or left for a beat).
"Upload a file as a take" takes a file of any size: `POST /api/studio/upload` hands the body to the
studio block by block, so nothing of it is held in the manager. In the Dispatch app the file box
opens Android's file picker from version 1.6 on (before that it did nothing there). The studio's own console on port
8200 is not passed through (its page uses the same `/api/…` addresses as the manager, and does
nothing the Studio tab does not); its link shows only where it can open, on this PC and over
Tailscale.

### The security log

Every request a phone listener answers is written down in `data/security/` (`cbm/security.py`):

| File | What is in it |
|---|---|
| `attacks.jsonl` | One line for every request that was refused: the time, the route, the caller's address (on the website route the one Tailscale's proxy reports, not one the caller can write), the method, path and query, the answer, what the caller said it was, and what kind of refusal it was: `no_token`, `bad_token`, `bad_pair`, `forged` (the right token without the header the manager's own pages send: another site acting through the phone's browser), `throttled`, `banned`, `not_near`, `bad_request`, `oversize`, `trap` (a page nothing here has, such as `/.env` or `/wp-login.php`) or `exploit` (a path or query carrying an exploit string). The body of a refused POST is never read; only its size is noted. |
| `access.jsonl` | What paired devices asked for and changed: the device, its address and route, each request, a short copy of what a POST carried (credentials taken out) and the task it started. A read repeated inside five minutes is counted and written as one line (`again`), not once each. A task's own audit trail (what its agent read, ran and changed) is in the dispatcher's audit log under the task's id. |
| `events.jsonl` | Bans, a device let in over the website from a network it had not used before (how a stolen token shows itself), and what the connection watcher noticed. |
| `bans.json` | The addresses turned away, until when, and why. |

Lockouts: twelve refused requests in a minute and the address waits out the minute (as before). Three such
lockouts in an hour ban it for an hour; a trap page or an exploit string bans it for a day; an address
banned before is banned for a day, then a week. A ban is checked before the token is looked at, and
takes effect within a second of the request that caused it. Addresses on this PC, the home network and
the tailnet are never banned. The phone listeners also drop a caller that says nothing for two minutes,
refuse an address longer than 8 KB, and answer a malformed request with 400 instead of an error.

The connection watcher (`cbm/conns.py`) reads Windows' own table of TCP sockets every two seconds and
looks at the manager's: a listener that was not configured and answers beyond this PC, a caller on a
listener that its address should not be able to reach, and the manager connecting out to the internet
(it has no reason to) are written to `events.jsonl` as alerts. It is a sample, not a packet capture:
a connection that opens and closes between two looks is not seen there. Requests are not missed that
way, because each is logged as it is answered. `"security": {"watch_connections": false}` in
`config.json` switches the watcher off.

Reading it: `python cbm.py security` (who was refused and what they tried, the bans, what each paired
device read and changed, alerts; `--hours N`, an address to narrow it, `--json`),
`cbm.py security attacks|access|events` for the lines themselves, `cbm.py security unban <address>`
to lift a ban.

The Security tab (`web/security.js`, in the page and so in the Dispatch app) shows the same and manages
it: Overview, Blocked (block an address for a time, unblock), Attackers, Refused requests, Events
(with filters for alerts, port scans, the website route, sign-ins, your own changes and the connection
watcher), Phone activity, Never block, and Switches. Its routes (`GET /api/security`,
`/api/security/log`, `/api/security/harbor`; `POST /api/security/ban`, `/unban`, `/harbor`, `/switch`)
answer at the PC and to a paired phone over Tailscale only (`remote.MACHINE_ROUTES`). Over the home
network or the website route they answer 403, so a copied token cannot read the log or lift a block
from outside; every page still sees counts alone in `/api/state`.

The tab also manages Harbor's Sentry, without any of Harbor's passwords, through a shared folder
(`data/security/harbor`, named to Harbor as `SENTRY_CONTROL`): Sentry writes `state.json` there at least
every 15 seconds (status, bans, sources, events, allow list, what came of each command) and runs the
lines the manager appends to `commands.jsonl` (ban, unban, allow, disallow, trace) within about two
seconds. A ban asked for this way is never forced past Sentry's safety list. The switches that need
administrator rights are not done by the page: it files an admin request with a fixed command
(`D:\_migration\14-harbor-sentry-switch.ps1 -PortScan on|off`, `-Blocking on|off`, or for the tab's
"Link Harbor" button `-Link -PortScan on`), which runs only after the phone signs it with a fingerprint. `RUN-13-HARBOR-PORT-SCAN-LOG.cmd` does the
port-scan logging and the link at the PC instead. Tests: `tests/test_security_page.py`.

App updates (`cbm/appupdate.py`): the manager can hold one build of the Dispatch app on offer.
`python cbm.py app publish <file.apk>` at the PC puts it there (there is no route for that); its version
then shows in `/api/state` as `appupdate`, and a paired phone fetches it with `GET /api/app/latest` and
`GET /api/app/apk`. The app checks the file and Android asks the owner to confirm the install: see
`android/README.md`, "Version 1.8". Tests: `tests/test_app_update.py`.

Harbor: the Sentry module of `AI-Cyberdeck/guardian-platform` reads `attacks.jsonl` once it is named
in Harbor's `server.env` (`SENTRY_WEBLOG=...`, added by `D:\_migration\RUN-12-HARBOR-WATCH-DISPATCH.cmd`,
which also restarts Harbor). Each refusal is then scored, traced (network owner and country) and
pushed like a probe against Harbor itself. Harbor's firewall block cannot stop a caller on the website
route, who reaches Tailscale's servers and never this PC directly, which is why the manager bans by
itself.

What this does not do: it cannot tell a stolen token from the phone it was stolen from. Whoever holds
a paired device's token can do over any route what that phone can, which includes reading indexed
code and sending the Dispatcher work. The log shows it afterwards (a new network, what was read and
started); revoking the device in Dispatcher → Settings ends it.

## For AI models

- MCP connector `codemap` (`python cbm.py mcp`, registered with Claude Code at user scope): tools
  `list_projects`, `search_code`, `get_section`, `find_connections`, `get_context`, `read_file`.
- Skill `codemap` (source in `skill/codemap`, installed through the SkillSpector gate).
- CLI: `search`, `connections`, `context`, `map`, `find`, `callers`, `section`, `status`.

## Layout

- `cbm/extract.py`, `cbm/index.py`: extraction, connectors, sections, staleness, locking.
- `cbm/agents.py`: notes agents. `cbm/search.py`, `cbm/mcp_server.py`: search and the connector.
- `cbm/dispatch.py`, `cbm/audit.py`: dispatcher and its log. `cbm/remote.py`: paired devices.
- `cbm/capacity.py`, `cbm/modelpick.py`, `cbm/hub.py`: how many jobs at once, which local model, what the Hub
  offers. `cbm/crew.py`: the Agents tab's routes, the video workflow and its drafts. `cbm/webtools.py`: the
  internet for agents (search, a page as text, the public-addresses-only check and the hook for Claude's web tools).
- `cbm/elevate.py`: admin requests and their approval by fingerprint. `cbm/elevate_helper.py`, `cbm/p256.py`:
  the elevated helper and its signature check (installed copies live in `C:\ProgramData\CbmElevate`).
- `cbm/workroom.py`: rooms, mirrors, what changed, overwriting with backups. `cbm/sealed.py`: the seal
  (Windows integrity levels and job objects, through ctypes). `cbm/guard.py`: the hook that confines a
  room's agent.
- `cbm/talk.py`: hearing, speaking, voice learning and the bundle for BMO.
- `cbm/persona.py`: the dispatcher's character, its memory of you, reply ratings and the pack for BiMo.
- `cbm/studio.py`: studio proxy. `cbm/server.py`: web server; feature modules plug in (see its docstring).
- `web/`: `app.js` (shell and map), `glob.js` (the globs), one script and stylesheet per tab, and `talk.js`
  (microphone capture and speech playback for the dispatcher).
- `config.json`: roots, containers (folders whose children are projects), ignored projects, remote access.
- `data/`: generated index, notes, dispatcher tasks, audit log, `talk/` (voice recordings, what was
  learned, bundles) and `persona/` (the character, what it knows about you, the conversation log, packs).
  Everything but the notes, the audit log, `talk/` and `persona/` can be rebuilt.

## Limits

- Everything except Python is parsed with patterns, not a compiler. Expect occasional missed or
  misnamed functions, most often in macro-heavy C.
- Calls are matched by name: first inside the file, then along its imports. In JavaScript and Python
  nothing else is linked. In C, Kotlin, Dart and scripts a name that exists exactly once in the
  project is also linked. Dynamic dispatch is invisible, and connectors stay inside one project.
- Vendored folders, Python environments, minified files, dot-folders and folders with "secret" in the
  name are skipped. Files with secret-like names are mapped by name only: their contents are never
  shown, searched or sent to an agent.
- A read-scope Gemini agent has no deny list for secret-named files and reads only the task's folder;
  Claude agents have the deny list and read every drive. In a room, Gemini edits the copy and runs no
  commands.
- The seal stops changes, not reading and not the network: a sealed command can read any file your
  account can read (credential files included; only the agent's file tools are closed to those) and
  can reach the internet and services on this PC such as Ollama or the studio. It is a guard against
  damage, not against a program that sets out to leak data. Rooms are not sealed from each other.
- Inside the seal there is no Git Bash (its runtime does not start at Low integrity); PowerShell,
  git.exe, python, node and other native programs work. Tools that insist on writing to your profile
  (PlatformIO's core folder, some installers) fail there by design; pip, npm, gradle and temporary
  files are redirected into the room.
- `machine` scope is not sealed in any way. It exists only when you switch PC control on.

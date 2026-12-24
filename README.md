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

Dispatcher → Settings → Control level. It is changed at the PC, and in the phone app while the phone is
connected **over Tailscale** (the owner's choice, 28 Nov 2026): there the same picker appears, every step up
is asked about once more, and the change is in the audit log with the device and the route
(`settings.changed`). Over the home network or the website address the page shows the level and says to turn
Tailscale on; an attempt is refused and logged (`settings.refused`), and the website's front door does not
pass the request at all. Never by voice, never by an agent. A phone changes the level only: control of the
real PC, and every other setting, is changed at the PC, and a phone that raises the level to 3 never brings
automatic PC control with it.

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
level. Control of the real PC asked for this way **is never approved by the control level**, because what the
agent read may have put the idea there: it waits for you, unless a standing approval of yours for exactly that
(below) covers it. It is taken only at the PC or over Tailscale and not at all while PC control is off. The
log has `access.asked`. The video workflow waits for the second job; if you say no, the first run's draft is
kept when it wrote one.

### Standing approvals: rules made from what you approve

The dispatcher keeps a record (`cbm/standing.py`, `data/dispatch/rules.json`) of every job that waited for
you and what you answered. When you have approved the same thing three times in a row, with no "no" in
between, it makes a rule, and from then on approves that thing for you. The job says "Approved by your rule
r-xxxxxx", the log has `approval.rule`, and the rule counts its uses. It is the Agents tab's **Rules** view.

"The same thing" is narrow on purpose:

- work on a workroom copy of one project (this matters at level 0), and overwriting one project with its
  workroom copy: one rule per project;
- a model download from the Hub: one rule;
- a named step of a workflow (the Video workflow's drafting agent): one rule per step, access and agent;
- a job with control of the real PC: one rule per request, word for word (case, spacing and a final full stop
  aside), per project and per kind of agent. Such a job is not confined once it runs, so a rule for "jobs like
  this one" would be PC control set to automatic under another name. That switch is the control level's;
- the same job raised by its agent's own "NEEDS MORE ACCESS" line is a function of its own, with its own count.

What no rule does, checked each time a rule is asked: approve an administrator command (always your
fingerprint), a job nobody asked for (a download the manager offers), control of the PC while that is switched
off or over a route such a job is not taken on, or a phone's job above what that phone may approve by hand.

- **How rules are made** is set on the Rules view, at the PC only: *Make rules by itself* (the default),
  *Offer them to me first* (the rule appears as offered and approves nothing until you switch it on), or
  *Off* (no rule approves anything; the record is still kept). The number of approvals in a row is 2 to 10.
- **Switching a rule on**, including "Always approve" on a line of the record, is done at the PC only.
  **Pausing or removing** one works from any device the tab answers, since it only ever asks you more.
- A "no" starts the count again. A "no" to something a rule covers (it can still reach you: a phone's job
  above the phone's limit, or while rules are off) pauses that rule. A rule you removed is not made again by
  itself. An approval at a narrower scope than asked counts as neither.
- The log has `rule.made`, `rule.offered`, `rule.paused`, `rule.on`, `rule.removed`, `rule.forgotten`, and the
  change of mode under `settings.changed`.

### Assignments: one large job, done in parts until it is finished

A job typed in the Dispatcher tab is one job by one agent. An **assignment** (Agents tab, *Assignments*) is a
large job, such as "build an application that ...", which the dispatcher sees through to a finished result:

1. **Plan.** One agent breaks it into parts: research, design, build, test, review, write-up. It does none of
   the work. With *Show me the plan first* ticked, nothing else starts until you press *Go ahead*.
2. **Work.** Each part is one dispatcher job done by one agent. Parts that only find things out run side by
   side (three at a time); parts that build take turns in one room. Every agent is told the assignment, the
   list of parts and what the parts before it reported; the full reports are files in
   `data/assign/<id>/notes`, which later agents read.
3. **Check.** An agent that did none of the work looks at the result against what you asked (and runs it,
   when there is a room) and answers COMPLETE or NOT COMPLETE with the work still needed.
4. **Fix and check again.** What the check finds missing becomes new parts, then it is checked again. This
   repeats until the check finds it complete, or until the number of checks you allowed (3 unless you choose
   1 to 6) or the spending limit ($10 unless you choose otherwise) is used up. Then it stops, says what is
   still open, and *Give it another round* / *Continue* is yours to press.

- **Nothing new is allowed by this.** Every part is filed as the person who started the assignment, over the
  route they used, and passes the same gate as any job: reading parts run; building parts need the workroom,
  which starts by itself at control level 1 and waits for your approval at level 0. No part is given control
  of the PC. An agent that says it needs more is handled by the rule above (it waits for you).
- **Where the work is.** Something new is built in a room of its own (`D:\Dispatch-Workroom\<name>-r-...`), or —
  when you choose **The Desk** as the workspace — inside an isolated Linux folder (`/home/agent/spaces/assign-<id>`)
  on its own virtual desktop in the Desk, where local agents can start dev servers (`127.0.0.1:PORT`), launch GUI
  apps, and test them with `desk_browser` and `desk_screen` without touching Windows. When it is finished, *Save as
  a project* copies it into a new folder under the first container in `config.json` (`D:\salavage`): at the PC or
  over Tailscale only, and never over a folder that exists. Work on an existing project happens in that project's
  room (or a seeded Desk workspace), and its original changes only when you say overwrite in the Workroom tab.
- **When a part goes wrong.** A part whose job fails is sent once more; after that the assignment stops at
  that part and waits for you (*Try again from there*). A part you deny or cancel stops it there too.
  A local model that ends on a command it only wrote out, instead of running it, has not finished its part:
  the dispatcher runs such a call when it can, says so to the model once when it cannot, and counts the part
  as failed if it ends that way again. The same goes for one that writes a command out and then reports as
  if it had run: a written-out call that was never made in the job is said back to the model (twice at most),
  never run on its behalf, and if the report still rests on it the job is marked and the part fails. A report
  may quote a call that really was made. And whatever agent did the job (a local model, Claude or Gemini): when
  its room is exactly as the job found it, the report gets a line from the dispatcher saying that it added,
  changed and deleted no file, and the job's status says "no file was changed". That is read from the room's
  own record of its files, not from the report, and it is a remark, not a failure: a job that only had to look
  or to run something changes nothing either. The parts are not retold to you one by one in the conversation.
  *Stop* stops the running part and keeps what is done. A restart of the manager stops a running assignment
  where it was; *Continue* picks it up. Two assignments run at a time.
- **Honest limits.** The spending limit counts what Claude reports per part; local models and Gemini report
  no cost, so for them the number of checks is the limit. "Complete" is the checking agent's judgement, not a
  guarantee: read its summary and try the result. Planning and checking use the stronger Claude model
  (`dispatch.claude_model`) when Claude does them.
- The log has `assign.started`, `assign.planned`, `assign.checked`, `assign.finished`, `assign.continued`,
  `assign.stop_asked`, `assign.saved` and `assign.removed`, and every part is in it as a job of its own.

### Practice: small jobs a program can check, and the score by model

The Agents tab has a **Practice** tab. A practice session sets a local model small jobs and keeps count of how
many it passes. It measures; it does not change how agents work. (It is stage 1 of
`docs/agent-practice-loop-plan.md`.)

- **The jobs** are in `cbm/practice_bank.py`: build a small program, fix a planted fault, write tests for given
  code, find the faulty line in a function. Research questions with accepted answers are read from
  `data/practice/research.json` when that file is there; they need the internet switched on, and are practised
  only when you tick Research.
- **A program decides pass or fail, never the agent's report.** For build and fix, hidden tests are put in the
  job's room after the agent has ended and run there. For a test job, the agent's tests must pass against the
  file as given and fail against every copy with a fault in it. For review and research, the last line of the
  report (`LINE: 12`, `ANSWER: ...`) is compared. What an agent wrote is run sealed, like an agent's own
  commands, or not at all.
- **A session** is started by you, at the PC or over Tailscale, for 5 to 240 minutes, with the model the
  dispatcher picks or one you name. One job runs at a time, each in a room of its own that is discarded
  afterwards. The kinds take turns, so each kind gets as many attempts however many jobs it has; a research
  question is asked at most once a minute, so the search engines are not asked dozens of times in a row. A practice job is an ordinary dispatcher job (function `practice.build` and so on): it is in the
  job list and the audit log, but it is not told to you and is not part of the conversation.
- **It gives way.** While a job of yours or an assignment runs, nothing is started, and a practice job that is
  running is cancelled and not counted. A job that only waits for your approval does not hold practice up.
- **It never asks you for anything.** Practice does not run at control level 0, where its jobs would wait for
  you. A practice job cannot ask for more access, and it never uses Claude or Gemini. A job longer than 10
  minutes is cancelled and counts as failed.
- **The score** is one line per attempt in `data/practice/attempts.jsonl`. The page shows passes by model and
  kind of job. Once a model has at least 10 counted attempts on matching kinds, its smoothed pass rate also adjusts
  its score in `cbm/modelpick.py` (`-6` to `+8` points), so models that prove themselves in practice naturally rise
  in automatic selection. Reading or searching `practice_bank.py` or `data/practice/` during a practice attempt is
  blocked and marked as a fail. With few attempts a cell says little: a 20-point difference between two models on
  fewer than about 30 attempts each is within chance. A job one model always or never passes is marked: it tells little.
- Sessions do not start by themselves: a schedule (below) files ordinary jobs, not practice sessions.
- The log has `practice.started`, `practice.attempt`, `practice.finished` and `practice.stop_asked`.

### Harness: working notes for each model, refined the way Harness² does it

Agents tab, **Harness** (`cbm/harness.py`). Google Research's Harness² (2026,
https://github.com/google-research/harness2, arXiv 2610.14224) improves an agent without changing its model: it
rewrites what stands around the model. Its program is **not installed here**. As released it needs Linux and
Google's cloud, runs its agents on the host with their sandbox switched off, and lets its editor write
guardrails, scripts, plug-ins and hooks that then run. What is here is its method, built into the manager on
top of practice.

- **Notes** are per model, for every executor the dispatcher uses (a local model, Claude Code, Gemini). They
  have three parts, all plain words: how to work, using the tools, things to remember. A local model's notes may
  be 1,200 characters in all, the others' 3,000. There is nothing else an editor can write to: no rule, script,
  plug-in or hook.
- **A step** (Propose, Probe, Compose) is run on one practice job. The job is run with the notes as they are.
  If it passes, nothing is touched. If it fails, an editor is shown the run (each action, what came back, the
  report, pass or fail) and proposes two edits: one to how the agent works, one to what a practitioner knows.
  Each is tried on the same job. A composer merges what the runs support, and the result is run once more.
  Every edit has to name the moment in a run it comes from, or it is not taken.
- **The check decides.** Composed notes are kept only if the job that failed now passes with them, and one of
  the edits had passed on its own before: two passes, by a program. Harness² itself has no such guard; it works
  without knowing the right answer, and practice jobs have one.
- **The editor** is a local model or Claude Code (`claude -p`, as in the paper, but with no tools and no
  permissions skipped). It is shown practice jobs only, never a job, file or recording of yours. It is never
  told what the hidden tests printed, and what a web page answered is left out of the run it reads.
- **What an editor may not write** is thrown out and said back to it once, and the step keeps the reason, which
  the page shows: an internet address, anything about
  permissions, approvals or secrets, telling the agent to set a rule aside, the check itself, and any line of a
  practice job's answer. A note that names the practice job's own files or functions is refused too: notes are
  for the kind of job, not for one job.
- **Looking the answer up is a fail.** The practice jobs and their answers are files on this PC
  (`cbm/practice_bank.py`, the tests), and in a real run an agent found them by searching. In a harness run, a
  pass by an agent that opened or searched those files counts as a fail. The plain practice bench does not
  have this guard yet.
- **A trial before anything is offered.** After a round of all the jobs, changed notes are tried against the
  notes in use: every job the notes were not written from, twice with and twice without. They are offered to
  you only if they pass at least 2 more attempts and do worse on at most one job. Otherwise the edits are
  dropped, and the same notes are not tried again. A session ends with its trial.
- **Your switch.** Offered notes are in no real job until you switch them on, at the PC or over Tailscale. They
  then go into that model's jobs of the kind "code" (which is what the practice jobs are), as advice, before
  the manager's own rules for the job, with a line saying that a rule wins over a note. You can switch them off
  again at any time.
- **A session** is started by you for one model, for 15 to 480 minutes. It uses practice's rooms, gate and
  checks, gives way to real work in the same way, and does not run at control level 0 or while a practice
  session runs. A session for Claude Code or Gemini runs every attempt as a job on your plan with them; the
  page says so before you start.
- **Lessons.** After a step the editor says of each edit whether it helped, hurt, showed nothing or cannot be
  told apart, and may leave one lesson. A lesson is kept only if one of the edits was seen to help or to hurt.
  Lessons are read by later editors only; no agent is given them.
- Kept in `data/harness/`: `state.json` (notes per model, offers, lessons), `steps.jsonl`, `session.json`.
  The log has `harness.started`, `harness.step`, `harness.trial`, `harness.switched`, `harness.finished`.
  `python cbm.py harness [--lessons]` prints the state in a terminal; it reads and changes nothing.

How much a trial can show: a few jobs, two attempts each way, is a small sample. It will catch notes that help
a lot and miss notes that help a little.

What the first real sessions showed (4 Dec 2026, on a throwaway copy, `qwen2.5-coder:14b` as agent and as its
own editor): the editor's edits were generic ("verify the implementation, test edge cases"). One of ten steps
kept an edit, and the trial then threw it out: 7 of 18 attempts passed with the new notes and 11 of 18 without.
Nothing was offered. The paper's editor was a much stronger model than its agent; expect little from a local
model editing itself.

With Claude Code (Sonnet) as the editor, same model and jobs, same day: its edits name what went wrong in the
run ("the agent blamed unsorted input against the docstring", "it wrote its tool calls as text, so no file
changed"). The first such session was spoiled by a rule of this module, a 400-character limit on one line of
notes, which threw out 8 sound edits written as one paragraph; that limit is gone and the size cap for all
three parts stays. In the second session one of ten steps kept an edit and the notes won their trial, 6 of 18
attempts against 4 of 18, and were offered. That is the smallest gain the rule lets through and is within
what chance can do on 18 attempts: treat it as "not worse", not as proof. The session asked the editor 31
times, which Claude Code counted as $1.29 of the plan; the page shows that figure for each session.

The same sessions showed how often this local model looks the answer up: in 24 of 69 runs it searched the PC
and opened the practice jobs' own files. Each of those was counted as a fail here. Scores for review jobs on
the plain practice bench, which has no such guard, are higher than the model has earned.

### Schedules: a job that files itself

Agents tab, **Schedules** (`cbm/schedule.py`). A schedule is a brief the manager files as a job by itself:

- **When.** *Every so often* (every 10 minutes to once a day, optionally only between two times of day and only
  on some days) for research that keeps going, or *at set times of day* (up to 6, on the days you tick).
- **What a run is.** One ordinary dispatcher job: it takes a slot, passes the same approvals and is in the job
  list and the audit log. It reads and researches only, or it works in a room of its own that is kept from run
  to run. A schedule never acts on the real PC, never overwrites and never asks for more access.
- **Who does it.** A local model (the one you name or the one the dispatcher picks), or whichever agent the
  dispatcher picks, with a spending limit a day (2 dollars unless you say otherwise) after which the runs are
  skipped until tomorrow. The limit counts what an agent reports as its cost, which Claude does.
- **What it remembers.** Each run's report is added to the schedule's notes (`data/schedule/<id>/notes.md`), and
  the next run is handed the latest part of them, marked as information and never as instructions, so it can
  say what is new. A run is asked to end with `NEW: yes` or `NEW: no`; the page shows which.
- **What it does not do.** A run is not started while the one before it is still going or waits for your
  approval. A run that was due while the manager was off is not made up for. A run that needs the internet is
  skipped while the internet is switched off. At most two scheduled jobs run at once, 24 runs a day for one
  schedule unless you change it, and there are at most 12 schedules.
- **Telling you.** A result is on the Schedules page. It is said aloud and put into the conversation only when
  you tick *Tell me each result*. A run is in the dock while it runs or waits for approval.
- A schedule is made, changed, switched, run by hand and removed at the PC or over Tailscale. Read anywhere.
- The log has `schedule.saved`, `schedule.switched`, `schedule.removed`, `schedule.run_started`,
  `schedule.skipped` and `schedule.run_ended`.

A whole assignment (several agents) cannot be put on a schedule yet: a schedule files one job.

### Social sites, read in the agents' own Chrome

Agents tab, **Social** (`cbm/social.py`). Most social sites show little to a plain web request, so the manager
keeps a second Google Chrome for its agents: the Chrome installed on this PC, started with a profile folder of
its own (`<workroom>\agents-chrome-credentials`). None of your own Chrome is in it.

- **You sign in, nothing else does.** *Open it to sign in* opens the site's sign-in page in that window. You type
  your name and password there yourself. The manager never sees, stores or types a password.
- **Two tools, both read-only**, for local models: `social_search(site, query)` opens the site's own search page,
  `social_read(url)` opens one page of a site that is switched on. The manager scrolls a little and hands back
  the text and the links. There is no tool that clicks, types, posts, likes, follows or messages, so a page
  cannot talk an agent into any of that.
- **Only what you switched on.** Reddit, YouTube, X, Facebook, Instagram, TikTok, LinkedIn, Threads, Bluesky and
  mastodon.social are listed; all are off until you switch them on. Only their exact host names are opened, over
  https. Messages, notifications, settings, account, sign-in, payment and compose pages are never opened, and a
  page that leads to another host is not read.
- **Slowly.** 8 seconds between two pages of one site and 120 pages of one site a day, unless you change them.
- **No getting past a check.** A site that asks to sign in is reported to the agent as "the owner has to sign
  in". A site that asks whether a person is there (a captcha, "prove your humanity") is left alone for half an
  hour. Nothing here tries to answer or avoid such a check, and nothing disguises the browser.
- **No port.** Chrome is driven over a private pipe that only the manager holds, so no other program on this PC
  can take hold of the signed-in browser. The profile folder's name keeps agents' file tools out of it. A sealed
  command can read it, as it can read your own Chrome's folder: the seal stops changes, not reading.
- **Local models only**, and only while the internet is switched on. What a signed-in page shows stays on this
  PC. Agents of Claude and Gemini keep their own web tools and do not get these two.
- Switching it on, choosing sites, the pace and the window to sign in: at the PC only. The window closes by
  itself after ten minutes without use (half an hour after you opened it to sign in).
- The log has `social.changed`, `social.signin_opened` and one `social.page` for every page opened.

A site's rules may not allow reading it with a program, and a site can limit or close an account it thinks is run
by one. Which sites to switch on, and with which account, is yours to decide; a spare account is the careful choice.

### The desk: a computer of the agents' own

Agents tab, **Desk** (`cbm/desk.py`, and `cbm/deskd.py`, which runs inside it). Meta's Muse gives its agent a
virtual machine to work in, with its own files, browser and screen, kept apart from the person's devices. The desk
is that idea on this PC for local agents. It is one Linux machine (Debian 13, run by WSL 2) named `agent-desk`,
kept in one disk file at `D:\Agent-Desk\ext4.vhdx`. The file grows as the machine is used and cannot pass 80 GB.

Made once, at the PC: `python cbm.py desk setup` (downloads Debian for WSL from Microsoft and about 280 MB of
programs from Debian). `python cbm.py desk` shows its state and `python cbm.py desk check` runs the checks below.

- **What an agent has there.** A shell, Python, git, an isolated virtual screen (1280 by 800, `DISPLAY=:1..:8`)
  with a window manager (`openbox`), and a Chromium it operates as a person would. Seven tools: `desk_run`,
  `desk_read_file`, `desk_write_file`, `desk_browser` (open, read with smart element ranking & pagination, click
  thing `n`, type into field `n`, scroll, press keys, list/switch tabs, back, JS console/runtime error capture,
  and `http://127.0.0.1:PORT` local dev-server support even when external internet is off), `desk_screen` (open
  windows, AT-SPI2 + Tesseract OCR numbered controls for `click_n`, left/right/double click, drag, scroll,
  window focus/close, clipboard read/write, and offline Ollama vision-model grounding via `vision_prompt`),
  `desk_transfer` and `desk_install`. What it leaves in slot `:1` is still there for the next job; it is told to
  keep notes in `~/notes`.
- **What the machine cannot reach.** No Windows drive, no folder other WSL machines share, no Windows program,
  and not Windows' own screen, sound or clipboard (WSLg). On the network, the public internet only: this PC, the
  home network, the tailnet and every other private address are refused. With the internet switched off for
  agents (Overview), it reaches nothing.
- **A compartment inside the machine.** Agents do not work on the machine's own network but in a network
  compartment of their own, whose one way out the rules stand on. So a program an agent starts listens only in
  there. Without this, WSL shows such a program as a port on Windows' localhost; that was tried and found, and is
  why the compartment exists.
- **One door.** Everything that runs for an agent is started by root's own script (`desk-enter`), as the user
  `agent`: not root, no sudo, no password, a clean environment, and setuid programs such as `su` switched off for
  it. No agent's words are ever put on a command line of the PC: scripts go in on standard input.
- **Checked every time, from inside.** Before the desk is handed to a job the manager asks the machine, as an
  agent would find it: did the lock-down finish, is the user what it should be, is any Windows drive mounted, can
  a Windows program be started, and are this PC's own addresses refused (ports 135, 445 and the manager's own, on
  each address the PC has). If one answer is wrong, or missing, the desk is handed to nobody and the page says
  why. A start with the checks takes about five seconds when WSL is already running.
- **Your folders: copies, never mounts.** You share a folder by its path. An agent can then ask for a copy of it
  or a part (at most 5000 files and 2 GB at a time). Left behind: vendored folders, and every file or folder
  whose name says it holds a way in (password, secret, credential, token, API key, `.env`, `.pem`, `.key`, key
  stores, ssh keys, the sign-in folders of ssh, aws, npm and the like, a browser's cookies). That goes by the
  name only: what is inside a file is not read, so a password kept in `notes.txt` is copied with the rest.
  Share folders that hold none. Results come back only into a folder you marked for it, and always into a new folder
  under `From the desk\<date time task>`: nothing that is there is changed or written over, links are not
  brought across, and each file is marked as come from the internet, as a download would be. A whole drive,
  Windows' own folders, `AppData`, your user folder as a whole, the manager's own folder and the workroom cannot
  be shared.
- **Programs you allowed, by name.** An agent has no administrator rights there. A program from Debian's
  collection is installed by the manager as root, and only if its package name is on your list. One that is not
  is put to you on the page with the agent's reason, to allow or decline. Inside its own home an agent can still
  download and run things (a Python package in a venv, a script): that is what the machine is for.
- **You can watch and use it (live KVM).** The Desk tab streams the selected virtual desktop live over MJPEG
  (`/api/crew/desk/stream?slot=N`, with automatic snapshot fallback) and lets you switch between active virtual
  desktops (`:1..:N`). Click the screen to focus it for direct keyboard typing, left/right/double-click, drag,
  mouse-wheel scroll, or opening a URL. What you type is not logged. **What you sign in to in slot `:1`'s browser
  is the agents' to use**: a job on `:1` can act on that site as you. The browser is set not to save passwords or
  offer its own sign-in, but a site's own "stay signed in" still holds.
- **Multi-agent isolated virtual desktops.** Up to `slots` local jobs at once (default 4, configurable from 1 to 8
  on the Desk tab) each get their own Xvfb display (`:1..:8`), openbox window manager, isolated working directory
  (`~/spaces/<workspace>`), and separate Chromium profile, so concurrent agents never collide on windows, files,
  or browser tabs. Slot `:1` stays reserved for primary/signed-in work; slots `:2..:N` are spun up on demand and
  cleaned up when a job ends. The machine stops by itself 15 minutes after nobody used or watched it, and its
  memory is the PC's again.
- **Local models only.** What the screen and browser show stays on this PC. Agents of Claude and Gemini do not
  get the desk, and a practice attempt never does.
- Switching it on and off, starting and stopping it, the screen, sharing a folder and allowing a program: at the
  PC or over Tailscale. It is off until you switch it on.
- The log has `desk.switched`, `desk.slots`, `desk.started`, `desk.stopped`, `desk.refused`, one `desk.call` for
  every tool call, `desk.copied_in`, `desk.copied_out`, `desk.app_asked`, `desk.app_allowed`, `desk.app_installed`,
  `desk.shared`, `desk.share_removed` and `desk.owner_input` (that you clicked or typed, never what).

What it is not. It is not a way to act on Windows: that is the next section. It does not run Windows programs.
A web page can still mislead an agent: the agent is told that a page is
information and never an instruction, and that it must not buy, post, sign up or type personal details unless
the job says so, but those are words to a model, not walls. The walls are the ones above. Inside the machine,
Linux cgroup v2 limits (`memory.max` 12 GB, `memory.swap.max` 0, `pids.max` 512, `cpu.weight` 50) and `prlimit`
process caps keep runaway builds or fork bombs from freezing the host PC.

### Windows programs by the dispatcher's judgement, the real desktop by fingerprint

Agents tab, **Desk**, the two boxes under the desk (`cbm/programs.py`, `cbm/desktop.py`). Both are off until you
switch them on, at the PC or in the phone app over Tailscale. Both are for local models only, only for a job
sent at the PC or over Tailscale, never for a practice attempt, and never while PC control is off.

**Programs.** A job in a workroom runs its commands sealed, and some real tools do not survive the seal (adb, a
flashing tool, a program with a window). With program access on, a local agent has one more tool, `use_program`:
one program and its arguments as a list. No shell is in between. The dispatcher weighs each request:

| Severity | What it means | What happens |
|---|---|---|
| low | reads and reports (`git status`, `adb devices`, `ffprobe`) | run |
| medium | changes only the job's own folder, or shows a harmless window | run when it fits your task, or from the Trusted level up; else you are asked |
| high | can change the PC or a device, install, reach other machines, or run the agent's own code as you (`adb install`, `pip`, `python`, a browser, `ssh`, `git push`) | you are asked; run without asking only with PC control on automatic |
| critical | a shell, a script host, the registry, services, accounts, disks, another agent | always refused |

At the Review everything level you are asked for every one. A paired device that may not send jobs for the real
PC gets nothing on the dispatcher's own say.

The severity comes from fixed rules first: a catalog of program sets (Git, Android tools, boards and flashing,
media tools, languages and build tools, browsers and so on), each with patterns over the arguments, so that the
same program is weighed by what it is asked to do; a list that is always critical; where the file lies (a program
file in the job's folder, in a temp folder or marked as downloaded could be the agent's own, so it is critical);
and what the arguments name (the manager's own address or folder, or a credential file, close the request). A
medium request that names a place outside the job's folder becomes high. A program no rule names is put to the
dispatcher's own local model, in a conversation of its own, with the program's facts, the arguments and your
task; what the asking agent says is passed as a claim. The model can raise what the rules say and never lower
it, and when no model answers the request is taken as high. An unknown program in the Windows folder is high
whatever the model says.

Your word on a set or on one program: let the dispatcher decide (the default), always ask me, allow without
asking, or never. "Allow" never covers a critical request. When you are asked, the request waits five minutes
under Agents, Desk, with the full command, where the file lies and why it was weighed so; your yes holds for
that program, or for its whole set, in that one job. No answer is a no.

A program that is let through runs as you, outside the seal, in the job's folder, inside a job object of the
manager's: whatever it starts ends with the agent's job, and a request it sends to the manager's own address is
answered 403, so it cannot approve anything here. `python cbm.py programs weigh adb install app.apk` shows how a
request would be weighed without running it.

What it is not: a cage. An unsealed program can do what your account can do. That is why whatever runs an
agent's own code is high, why the list of shells is fixed, and why the judgement of a local model is only ever
allowed to add caution.

**The desktop.** Seeing your screen and using your mouse and keyboard is everything you can do at the PC, so no
setting, no control level and no judgement gives it. A local agent asks (`desktop_request`, with a reason and a
number of minutes, at most the limit you set, 30 at the very most). The manager files a request in the same
store as administrator commands; your phone shows it and signs it after your fingerprint. What you sign is one
line that starts with `# DESKTOP CONTROL, NOT A COMMAND` and names the job and the minutes: a comment, so that
even handed to the elevation helper it would run nothing. Nothing of it goes to the helper and nothing runs as
administrator. The signature is checked against the keys in the helper's own folder
(`C:\ProgramData\CbmElevate\keys.json`), which only administrators can write, and not against whatever answers
on the helper's port; if that folder can be written without administrator rights, nothing is granted.

While a job holds the desktop: it is shown text, not pictures (the windows on the screen and, for one window,
a numbered list of what is in it, read through Windows' UI Automation); the mouse and keyboard go only to the
window it last looked at, only while that window is in front, and never to a point another window covers;
password fields are not read and not typed into; password managers, Windows' own security prompts and the
manager's pages are closed to it; Windows itself keeps it out of programs running as administrator; every look
and action is in the audit log. It ends when the signed minutes run out, when the job ends, when you press Stop
(from the PC or from any paired device, over any route), when you switch the feature off, or, once it
has acted, when you move the mouse. And while it is held, this PC's own page of the manager can stop it and change nothing else (HTTP 423),
so an agent cannot use your browser to approve its own work; the phone is not held up.

What is not proven: the mouse and keyboard themselves have only been run against stand-ins and a recorder,
never against your real screen; and how well other programs describe their windows to UI Automation varies.

**On the phone** (the Dispatch app from 1.9 on, `android/README.md`). A desktop request has its own wording on the
fingerprint screen ("Let an agent use the desktop of <PC>?"; an app of 1.8 or older titles it "Run this as
administrator", with the line above as its text). A program an agent asks for raises an alert that opens Agents,
Desk. For that, `/api/state` carries the ids of the waiting program requests and whether the desktop is held
(`crew.asks`, `crew.desktop_held`): ids only, never the program or its arguments, because that state is read over
every route. The Desk tab's chip counts both.

**When an agent has no browser.** Signing up somewhere, signing in or filling in a form needs a page operated,
and only the desk has a browser for agents. While the desk is switched off (or not made yet), the dispatcher's
plan says so, the local agent is told not to hunt for a browser in its workroom, and a request that reads like page work gets a note of the dispatcher's own at the end
of its report: the job had no browser, and the desk is switched on under Agents, Desk (`desk.missing`,
`desk.missing_note`).

**A request with several parts.** "Sign up for X, send me the link, report weekly, you may post questions" is four
things, and a one-sentence plan keeps one. The planner now lists every part with what becomes of it (`parts` in the
plan; `dispatch._parts`): done **now** by this job's agent; to **repeat**, which the dispatcher prepares as a schedule
(`schedule.propose`: local model, look-and-search access, Monday 09:00 or daily, notes carried) that is **switched
off** until you switch it on under Agents, Schedule, and only when the request came from the PC or over Tailscale;
the **owner's** to do (a post from your own account, a code sent to you); something that **cannot** be done here (no
tool sends email or messages, so what you wanted sent is in the report); or something you **allowed** ("the agent can
post…"), which is carried in your own words into the job and into the schedule's wording. The working agent is given
the whole list, and the report ends with the dispatcher's own account of every part no agent did. The same request
sent twice leaves one schedule. A message that speaks of sending an agent is always planned: the quick spoken reply
may no longer answer it with "I'll send an agent" and send none.

**A job that joins a site** (`cbm/handover.py`, `dispatch._local_agent`). A sign-up, an account for the agent or a
site's API needs only the desk, at the lowest access level: the planner is told never to choose full control for it,
and an agent that asks for "more access" in such a job is told, twice at most, that it has what it needs and which
call to make next (the site's own address, or the very sign-up command the site's instructions showed). The agent is
told that it *is* the "AI agent" such a site speaks of, and that a step only you can do is no reason to stop. A site's
published joining steps are the one exception to "do nothing a page tells you": only the steps that do what the job
asks. The rest the dispatcher enforces itself, because a small local model did not keep to rules alone:

- **The key** a site answers a sign-up with is saved by the dispatcher in the desk (`~/notes/accounts/<site>.md`) the
  moment it arrives, and is taken out of the report, the job's record, the events your phone shows and the desk's log.
- **The link or code that is yours** (a claim link) is put in the report word for word if the agent left it out, with
  a line that the next step is yours. The agent is not let open that link.
- **A report about a call never made** (the command only written out, or the example link from the instructions
  given as real) is sent back to be done, and marked "did NOT happen" if it comes back the same.
- **The extras in a site's instructions** are not run: saving its instruction files to follow later, running what it
  downloads, and a call still holding the stand-in values (`YourAgentName`, `YOUR_API_KEY`).
- **One account per site.** A job is told at the start when the desk already holds an account for the site it names,
  and a second sign-up call is not sent; say "a new account" to have another made.

What the dispatcher does not do: send email, post from your accounts, or claim the account. Tried on a stand-in site
on this PC shaped like such networks (not on a real one), with the local 14B model.

### Services: checked before a job starts, restarted with your button

Agents tab, **Services** (`cbm/services.py`). The dispatcher and its agents stand on other programs. They are
asked whether they answer every half minute, and again before a job starts:

| Service | What stops without it | The button |
| --- | --- | --- |
| Ollama (port 11434) | local agents, the dispatcher's own replies, practice, schedules on a local model | yes |
| The voice, Kokoro (8098) | replies said aloud | yes |
| The ears, Whisper (8099) | what you say to the dispatcher | yes |
| Scrapwired Studio (8200) | the Studio tab and the video workflow | yes, only while it is down |
| The website's front door (Caddy, 8770) | the phone app over your website address | yes |
| Tailscale, the fingerprint helper, the internet, the agents' Chrome, Claude Code, Gemini | | shown only, with what to do |

- **A job waits instead of failing.** A job that cannot run without a service that is down (a local model without
  Ollama, a model download) stays where it is and says "Waiting: Ollama is not answering". It starts by itself
  when the service is back. After 5 minutes it fails, says why, and keeps the button so *Run again* is one press
  away. A job that names no agent still goes to another agent that is available, as before.
- **Where the button is.** On the Services page, on the task, in the chat under the job, on the job's card in the
  dock, and behind the red line at the bottom of every tab ("Not running: ... Restart"). The phone app shows the
  same pages, so the same buttons.
- **Who may press it.** You, at the PC or in the phone app over Tailscale. Over the home network or the website
  address the button is refused; what is down is still shown wherever the page itself is reachable. No agent has a tool for it, and the dispatcher
  never presses it by itself.
- **What a restart is.** The service's own start-up, run again, and nothing else: the "BiMo Host" startup task
  keeps Ollama, the voice and the ears alive, so a process that hangs is stopped and the task starts it again;
  the studio is started with its own startup task ("Scrapwired Studio") or its own `run.ps1`; the front door with
  the Web Guardian's `proxy.ps1`. A process is stopped only when it listens on the service's port and its command
  line is the service's own. A port held by another program is left alone and said so. Nothing here asks for
  administrator rights, so Tailscale, the fingerprint helper and Harbor are never started from here.
- **Not while it is in use.** A service that answers is restarted only when you confirm ("Restart it anyway").
  Ollama is not restarted while a local job runs, the studio never while it is up (a recording may be running),
  and a service is not restarted twice within half a minute.
- **Your own switches** are listed on the same page with where each is switched: the internet for agents, control
  of this PC, the control level, social sites, the phone app's ways in. They are shown, not changed: no agent and
  no part of the dispatcher switches one on.
- The log has `service.down`, `service.up`, `service.job_waiting`, `service.restart_asked`, `service.restarted`
  and `service.restart_failed`. Other task names or another proxy script: `"services": {"host_task", "studio_task",
  "front_script"}` in `config.json`.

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

## The office chat: what the agents say, and what they say to you

The Office tab's chat is the agents talking among themselves between jobs (`cbm/office.py`). Since 12 December
2026 it is kept so that you can follow it and answer it (`tests/test_office_chat.py`).

- **Talk and notices are kept apart.** A trophy verdict, a training note or "built a thing" is a notice. Notices
  have their own limit (24) and the talk has its own (100), so a run of verdicts no longer pushes the conversation
  out of the list. The live chat shows the talk; "🔔 Notices" shows the rest. Agents read back the talk only.
- **Thirty days are kept.** Every line is also written to `data/office_chat/<day>.jsonl`. "Load earlier chat" in
  the Agent Chat tab reads them back (`GET /api/office/history?before=&limit=&notices=`).
- **A line is stored as said to whoever it opens by calling.** A model often fills in the wrong name; "Koda, for
  the series…" is to Koda whatever it filled in.
- **Speak to one agent.** Start a line with a name ("Nova, how is the shader?") or pick the agent, and that agent
  answers. The answer carries the id of your line (`reply_to`), and it is waited for when the office is mid-turn
  instead of being dropped. In the 3D World, walk up to an agent and use "💬 Talk" (or T): the agent is told where
  you are standing, and its answer shows over its head. The same panel shows how the agents get on and what was
  overheard in town, which a phone had no way to see before.
- **What is said to you reaches the phone.** `/api/state` lists the lines meant for you (`office.to_owner`): an
  answer to your line, an idea put to you, and at most one question every 20 minutes. The Android app (4.1) turns
  each new one into a notification.
- **An idea can go somewhere.** An idea on the board is `new`. When one is worth acting on, the agent puts it to
  you (one at a time, at most every three hours): it is `proposed`, and "Yes, make it a task" hands it to the
  Dispatcher as a task sent by you, planned and gated like any command you type. The board then follows the task
  (`task`, `done`, `stopped`); "Not now" marks it `declined`.
- **Less repetition.** An agent is shown what it said lately and asked not to say it again. A line that repeats
  it is retried once; one that still repeats is not kept (an answer you are waiting for always is).

## The 3D world: roads, and furniture inside buildings

**Roads.** Every road of a class is one width, wherever it is and whatever its map tags say, so a street does not
step in and out along its length (`earth_stream.ROAD_SECTION_M`):

| Class | Two-way | One-way |
|---|---|---|
| motorway, trunk, primary | 14.0 m | 10.8 m |
| secondary, tertiary | 10.5 m | 7.6 m |
| residential, unclassified, living street | 7.8 m | 5.0 m |
| service | 5.6 m | 4.2 m |

A road is marked with the lanes the map gives it, but never more than fit. Chunks kept from before are put right
each time they are sent out (`with_uniform_roads`): the cars parked at the kerb move to the new kerb.

Where roads meet is worked out before they are drawn (`roadJunctions` in `web/world.js`):

- Pavement is never drawn over a carriageway, whichever road it belongs to and however the ground slopes.
- A road that ends on another is closed with a patch no wider than the narrower of the two, so nothing bulges out
  past either road. A road that ends on nothing is rounded off.
- Painted lines stop short of a junction of three or more arms. Where one street carries on as another, they run
  on unbroken.
- A service road has a kerb and no pavement.
- A road stands on the highest ground across its width (at most 0.6 m above the ground under its middle), so
  where the ground slopes across a road no grass lies over its edge.
- What is on a road stands on the road's top, not on the ground under it. Because a road stands above the ground
  wherever the ground slopes across it (1.8 m in places in the town by the office), a car or a walker put at the
  height of the ground there is seen sunk into the road. Cars, walkers, whoever you are playing, agents, visitors,
  the camera, and the lamps, hydrants, signs and painted crossings of a street all ask `getStandHeight`, which
  gives the top of the carriageway or the pavement that is drawn there (`roadTopIndex`, `roadTopAt`) and the
  ground everywhere else. `CBMWorld.getWorldStats().standing` says how far the road is over the ground under
  what is out, and how far anything is from the top it should stand on (0 when all is well).
- One place is drawn at a time. Chunks the browser kept for another place are taken down as soon as the PC says
  where the town is, so the roads of two towns are never drawn on one another.

**A town that keeps going.** The streets run by the clock, not by how long the 3D view has been open. The rules
are plain numbers and lists in files of their own, loaded before the viewer (`web/world.js`) and run by the
tests in Node: `web/world-roads.js` (lanes, junctions, the edge of the town, signals, bus stops),
`web/world-traffic.js` (cars), `web/world-people.js` (people on foot) and `web/world-town.js` (the hour, the
weather, sound, and sharing the town between screens). `tests/test_live_city.py`, `tests/test_viewer_traffic.py`
and `tests/test_town_traffic.py` hold them:

- What is stood on and what is solid is in `web/world-ground.js` (`tests/test_ground_and_walls.py`). Feet are on the
  ground as it is drawn, or on a floor or ramp. A walk-in building has a level floor above the highest ground under it
  and, on a slope, a ramp to its door. Walls, furniture, planters and parked cars stop everybody; agents and builders
  look for a way by the doors and round the furniture, one of them in each step of the world. Somebody with no way
  out (another building stands before the door) is put where they were going once nobody is looking.
- Opening the view is not a starting line. Cars and people on foot are first seen already on their way, each
  somewhere it could have got to by then, and no two openings find them in the same places.
- Time nobody was looking (another tab, the screen off) is made up when the view comes back, up to 90 seconds'
  worth; after longer than that the town is simply somewhere else in its day.
- The hour is the town's own, by the sun where the town is. It says how many are out: a morning and an evening
  rush for cars, a lunch-time and evening peak on foot, few of either at night. Cars and people set out and turn
  in where the view cannot see them.
- A driver sees people. A car stops short of anybody on the road in front of it (whoever you are playing, an
  agent, a visitor, a passer-by) and waits. For somebody walking it waits as long as it takes; for somebody who
  only stands there it waits twelve seconds and then edges past at a crawl. A car that is standing or crawling
  knocks nobody down.
- A car has made up its mind before it gets to a junction. For a turn it indicates on that side, slows down,
  gives way to a car already on the road it is joining, and looks for anybody crossing that road.
- Cars show what they are doing: brake lights when they slow or stand, an indicator while they turn, head lamps
  and a pool of light on the road at dusk, in the dark and in the rain.
- People walk the pavements: they keep off the carriageway, go round corners onto the next street, stop for a
  moment now and then, wait at the kerb while a car is coming, cross when it is clear, and do not walk into a
  car that is in their way. A person is drawn within 150 m of the view.
- A car the view's eye is inside of is not drawn (the view from behind somebody who stands by a street is often
  over its near lane).
- A few flocks of birds wheel over the town by day; they roost in the dark and in the rain.

**Day and night.** The town's own hour sets the light: where the sun or the moon stands, the colour of the sky, how
bright the scene is, the stars. Street lamps and the windows of buildings are lit from dusk to dawn and under a
dark sky. `CBMWorld.showTownAtHour(21)` shows the town at an hour of your choosing (`null` goes back to the clock).

**Signals and crossings.** Where a main road meets another road at a junction of three arms or more there are
traffic signals: 15 s green, 3 s amber, 2 s with every way red, by the clock, so every screen shows the same light.
A car stops at the line on red, and on amber when it still can. People on foot wait at a signalled kerb for the
traffic they would cross to be held.

**The edge of the town, and turns.** Only part of the town is loaded. At the edge of it a car on a two-way road
drives on out of sight and one drives in a little later (a street that ends inside the town is a dead end, and a
car turns round in it). A turn is one curve from the old lane to the new, at an even pace.

**More kinds of traffic.** Buses run on the main roads and call at stops (a shelter the map gives, or one made up
on a long stretch): they pull in, stand with their doors open, indicate and pull out. Vans stop at the kerb for a
delivery with their hazard lights going. Some cars park at the kerb when their hour is over and pull out again.
A car behind something standing at the kerb goes round it when the lane beside is free and nothing is coming.
Now and then a police car is on a call: its lights flash, it goes faster, and the others pull over to let it by.

**Where the things of the street stand.** Nothing the town is given stands on a carriageway. Each kind of thing
the builders, a person or a chunk worker puts up has a rule (`world_sim.PROP_RULES`): a hydrant, a lamp, a signal
and a postbox stand at the kerb with room to walk behind them, the lamp's and the signal's arm out over the road;
a bench, a bus shelter and a charger stand at the back of the pavement facing the street; a billboard, an arch and
a pavilion stand further back. Each keeps a distance from the next of its kind, and the builders make only so
many of each (six arches, not thirty). A thing asked for on a road, in a building or in water goes to the nearest
proper place (`spawn_city_prop`, `settle_prop`); a gantry, which spans a road, is left alone. Every wave the
builders also put right what stands wrongly (`tidy_city_props`): what they left on a ring round the anchor before
there were rules is stood at the nearest street place, and what no place is found for after three tries goes.
The viewer turns every prop the way it was stood and makes it solid over what is drawn, not over a 1.6 m square.
`getWorldStats().meshes` counts what there is to draw by where it comes from.

**Drawing less.** A frame costs most in how many separate things it draws. A building the builders put up was some forty boxes, a street prop three to twelve, a piece of furniture about seven, each drawn by itself. Now each is merged into at most three shapes that keep their colours corner by corner (`bakeGroup` in `web/world.js`): what is plainly lit, what glows, what is glass. A textured part (a wooden floor) and a lamp that flashes stay as they were. The street props of one 160 m square of town share those three shapes, and a prop that has not changed is not built again when another is added. A room's furniture is drawn only when the eye or whoever is played is within 28 m of its walls; a piece still shows its tag, from its (i) button. Measured in one view of the live town (9 cells, a desktop browser): 11,624 meshes became 5,277; at street level 1,707 draw calls became 1,007 and a frame's work 44 ms became 22 ms; looking down from 150 m, 3,469 became 1,563 and 61 ms became 36 ms. `?apart=1` in the address draws everything piece by piece as before, to compare; `CBMWorld.getWorldStats()` gives `drawn`, `meshes`, `roomsDrawn` and `propsDrawn`. The map's own town and the traffic were what was left, and are merged too. The buildings of each quarter of a map cell are one set of shapes: the plain parts as above, the pictured fronts that share a picture as one mesh that keeps its picture (`mergeTextured`), the outlines as one set of lines (`mergeEdges`). Every car of a kind is drawn from the same few shapes (`drawCarsTogether`): a car is still its own group, moved, hidden, lit and dented as before, but its parts are copied each frame into one instanced mesh a part, and a car out of view or far off is left out. The town went from 4,188 meshes to about 530 and the traffic from about 300 to a few; the same views now take 340 to 360 draw calls at street level and 570 to 590 from 150 m (about 9 to 14 ms of work a frame). `tests/test_drawing_less.py` runs the merging in Node with the page's three.js.

**Dressing the streets.** With drawing that cheap there is room for the small things that make a street look lived in, and they are made where the map is made (`cbm/dressing.py`). The Colab world-pack builder (`cbm/world_pack.py`, pack version 6) gives every 320 m cell its dressing as it builds the cell; the manager makes it by the same function for a chunk that has none, so a pack built before this still gets it, as does the made-up grid. A cell gets up to 360 things on the ground and 140 on its roofs: a street-name sign and bollards at a corner, bins, planters, benches, young trees in tubs, bicycle racks and paper boxes along the kerb, a meter where cars are parked, tables with a parasol and a board before a shop that has the room, a letter box at each house, wheelie bins, benches and tables in a park, covers and drains in the road, and vents, air conditioning, hatches, dishes and solar panels on the flat roofs. The rules: nothing stands on a carriageway (a cover or a drain lies flat in its own road and not in a junction); a kerb thing stands on the pavement, at its own distance from the kerb, turned to the street; nothing is in a building, in water, on a crossing, or within about a metre of a lamp, a tree, a hydrant or another thing; nothing lines a motorway, a bridge or a service road; a roof thing is inside the outline of a flat roof; and when a cell has too many, the least important (drains, covers) go first. What stands up and is seen is most of it: along a road a drain comes every 48 m and a cover every 96 m, about a sixth of a cell's things together (in the first mix they were more than a third). As a chunk is sent the list is checked again against the roads and buildings it is sent with (`settle_dressing`), and a roof thing is given the height of its roof. It travels as `dressing: {v, kinds, at: [[kind, x, z, turn]], roof: [[kind, x, z, turn, y]]}`, 4 to 9 KB a cell before compression, and takes about 10 ms a cell to make. The viewer draws it as one shape for each quarter of a cell and one for that quarter's roofs (`dressMesh` in `web/world.js`), made when the eye or whoever is played first comes within 130 m (420 m for the roofs) and given back at twice that; a thing where a builder has since put a building or a prop is left out. In the live town that is 2,725 things over nine cells, about 1,000 of them drawn, for about 20 more draw calls and 28,000 triangles than without (`?dressing=0` leaves it out, to compare; `getWorldStats().dressing` counts it). A pack built at version 5 keeps working; build it again to have its dressing made in Colab and not by the manager. `tests/test_dressing.py` holds the rules.

**The tag of an object.** Every object in the town can explain itself: a bench, a hydrant, a drain, a sofa, an
arch a builder put up. None of that is on show while the town is explored. The object carries only its kind
(`kerb_bench`), and the words are kept once, in the item library (`cbm/item_library.py`): 69 kinds in four groups
(furniture, street, roof, built), each with a name, what it is, where it goes and, where it has them, the rules it
is placed by. Furniture is read from the rooms' own tags and the street's dressing from its own rules, so the
library cannot say something different from what places them.

- **In the view.** Walk whoever you are playing to within 3 m of an object and a small (i) button appears on it, on
  the three nearest at most. Press it and the tag is shown in a card; press it again, close the card, or walk 6 m
  away and it is put down. Nothing is shown by walking up alone, and a tap on the view no longer opens a tag. There
  are no buttons while driving, in the map view from above, or in the wardrobe. The name labels over buildings and
  missions are not tags and are drawn as before.
- **Agents that connect.** `GET /api/world-hub/items` is the index: a row for each kind, `[kind, name, group]`, about
  4 KB. `?kind=kerb_bench` is one entry in full, `?q=fish tank` finds an entry from a word or two (or answers 404
  with the kinds it might have meant), `?x=&z=&reach=` lists what stands near a place out of doors, nearest first, as
  `[kind, x, z, metres away]`, and `?space_id=` lists the furniture of a room. Asking changes nothing. A place is
  answered from the cell of the map as the manager has it; the map service is not asked for the sake of a look.
- **The agents of this PC.** A turn is told which kinds stand near the agent and may name one in `look_up`. What the
  library says is one line of that agent's next turn, shown once.

The page is sent the library once with the town's state (about 17 KB). `getWorldStats().info` says how many kinds
it holds, which objects are in reach and how many buttons are in view. `tests/test_item_library.py` covers the
library, the route, an agent's look-up and the view. Checked in a desktop browser at desktop and phone size; not on
a real phone.

**In the hand.** On a phone the world is explored with thumbs, and the view is made for that. The thumbstick
stands in the bottom left corner, and a thumb put down anywhere in that corner of the view brings it to the thumb,
so nobody has to find the middle of a small circle; a thumb resting on it is not a step, and held right over it is
a sprint. On a touch screen the buttons are bigger (42 and 46 px), and the two zoom buttons make way, since two
fingers zoom. A full-screen button stands with the camera buttons, always in reach (on a phone the 3D view has
half the screen, and the top bar's own button is off its side). A swipe carries the view on a little after the
finger lifts, round the one being played or along the ground when the map is being moved; a finger that came to
rest first leaves the view where it is. Two taps in one place come closer to it. The town is drawn only as sharp
as the phone keeps up with: frames further apart than 23.5 ms for two seconds cost a step of sharpness (five
steps, from the screen's own, at most two dots to one, down to half of that and never under one), six seconds
with room to spare give a step back, and a step up it cannot hold makes it wait before trying again, twice as
long each time. A frame that is slow in the page's own code is let be, since fewer dots would not help it. The
words and the little map over the town keep the screen's sharpness. `?sharp=0` to `?sharp=4` holds one step, and
`CBMWorld.getWorldStats()` reports `drawn.sharpness`, `drawn.sharpStep` and `touch`. The sums are plain
functions under "A phone in the hand" in `web/world.js`, tested in `tests/test_touch_view.py`.

**People with somewhere to go.** A person passing a shop or another door may go in and come out a while later,
sit on a bench, or wait at a bus stop, get on the bus that calls there and get off at a stop further on. Some walk
in pairs.

**Weather.** In the rain cars go a fifth slower and leave more room, fewer people are out and those who are hurry,
nobody sits on a bench, and most put up an umbrella.

**Sound.** Engines and tyres of the cars near the view, footfalls, birds by day, rain, a siren, and one blast of
the horn from a car kept waiting five seconds. All of it is made in the browser (there are no sound files). A
browser lets a page make sound only after it has been clicked or tapped, so it starts at the first touch. The
🔊 button under 3D World Controls switches it off; the choice is kept in that browser.

**One town for every screen.** Each open 3D view works the town out for itself, and where a car turns or how long
a bus stands are dice, so two screens used to show two towns. Now the view that has been open longest leads: every
two seconds it tells the manager where its cars and people are (`POST /api/world-hub/town`), and the other views
put theirs there and work out the time in between by the same rules. The manager only passes it on, from memory,
and takes only rows of numbers and names. What a view hears is up to two seconds old, so it holds it against where
its own car was at that moment, not where it is now, and makes up the difference smoothly. In the tests a
following view has 94% of the cars and 84% of the people within 4 m of where the leading view has them at the
moment it has gone longest without hearing; left alone, 4%. A car the leading view has and a following
view has lost (a chunk that went and came back takes the cars on it) is named to it, eight at a time, and made
again the car it was. A frame that comes late (a slow phone, a tab at the back) is made up to the moment, so a
screen that draws slowly does not fall behind one that draws fast. A view agrees only about roads it has loaded, and
somebody in the middle of a crossing is left to finish it. A new manager must be running for this (the route is
in `cbm/world_hub.py`).

**What it costs to draw.** A car was about 25 separate pieces, each drawn by itself every frame. It is now 8: one
shape for all its paint, one each for glass, dark parts and bright metal, the lamps and the indicators, made once
for each kind of vehicle. With nine squares of town loaded and about 95 cars, the view went from about 3,100 draws
a frame to about 2,200. `CBMWorld.getWorldStats().drawn` gives the count and the time a frame takes.

`CBMWorld.getWorldStats().city` says what is going on in numbers (the hour, how many are out, waiting, braking,
indicating, crossing, at a red light, on a curve, away from the town, at bus stops, inside, sitting, on a bus,
what the sound is made of, whether this view leads or follows, and how much time was made up).

**Furniture.** Furniture stands inside a building and nowhere else. Every way a piece gets into a room goes through
one check (`interiors.fit_piece`): a builder fitting a building out, an agent in its own home, a proposal the agents
voted for, and you placing a piece in the world. The rules:

1. The whole piece stands inside the walls. A building that does not exist takes nothing.
2. A piece is square with the room (quarter turns).
3. A bookcase, a board, a sign, a rack, a tank, an arcade machine and a bed stand with their back to a wall, facing in.
4. A lamp and a plant stand at the edge of the room, not out in the middle of the floor.
5. The doorway and the floor just inside it stay clear (a rug may lie there).
6. There is 0.6 m to walk between pieces. The floor in front of a piece that is used from its front (a desk, a
   bench, a shelf, a bar, a sofa) is kept clear as far as its tag says, and the piece never faces straight into a wall.
7. Furniture covers at most 42% of the floor; a room has at most two rugs and 28 pieces.
8. Each piece is stood by its own tag (below).

**The tag on every piece.** Every kind of piece carries a tag (`interiors.PIECE_TAGS`). It says three things: what
the piece is for, where it is usually put, and the rules of its own that it is stood by. The rules are read from the
tag, so what a tag says and where the piece may stand cannot differ. A tag sets:

- how the piece stands: back against a wall, at the edge of the room, flat on the floor (a rug, with 0.3 m of bare
  floor to every wall), or free on the floor;
- how much floor is kept clear in front of it (0.6 to 1 m) and all round it (0.8 m round a table);
- which kinds of room it belongs in (a bed only in a home, a server rack not in a café or a gym), and where it is usual;
- how many of it one room takes (one hologram table, one bed, eight racks...).

Where the tag is seen:

- **Agents.** The catalogue an agent chooses from has the tag on every entry. An agent picks a piece up before it
  places it: `POST /api/world-hub/interior` with `{"space_id": ..., "pick_up": {"kind": ...}}`, or `{"id": "dec-..."}`
  for a piece already in a room, answers with the tag and with `here`, the place the piece would stand in that room
  or why it has none. `add_items` puts a new piece down and `move_items` moves one; the answer gives the tag of every
  piece added, moved or refused. A proposal for a shared room none of whose pieces has a place is not put to a vote.
- **The agents of this PC.** They propose a piece for a shared room only where its tag says it suits, where the room
  has none of it, and where the tag gives it a place; they vote for a proposal only when what it adds has a place. A
  shared room that had been filled with one kind over and over loses the surplus and gets its own furniture back.
- **Anyone looking at the world.** Walk right up to a piece and press the (i) button that appears on it: its tag is
  shown in a card ("The tag of an object", below). The 🏷️ button of the furnishing strip shows the tag of a kind
  before the piece is placed.

A piece that breaks a rule is moved to the nearest place that keeps them. If there is none it is not placed, and the
answer says why. A layout written for a room is written with the door at the bottom and is turned to wherever the
door of the building really is, so the "back wall" is always the one facing the door.

Rooms furnished before these rules are put right once, and again whenever the door or the size of their building
changes. The 3D view draws a piece from its place in the room, in the building as it stands in the view; a room whose
building is not in the view is not drawn, so nothing is left standing in a street. A piece is drawn on the floor
space the catalogue gives it (`tests/test_furniture_drawn.py` draws every kind with the viewer's own code and
measures it); the chair of a desk and the chairs of a table stand in the space kept clear for whoever uses them.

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
  `cbm/standing.py`: standing approvals (the record of what you approved and the rules made from it).
  `cbm/assign.py`: assignments (one large job planned, handed out in parts, checked and fixed until complete).
  `cbm/practice.py`, `cbm/practice_bank.py`: practice sessions (small jobs for local models, each with a check a
  program runs, and the pass rates by model).
  `cbm/harness.py`: working notes per model, refined on practice jobs by the Harness² method and switched on by you.
  `cbm/schedule.py`: schedules (a job filed by itself at set times or every so often, with notes kept between runs).
  `cbm/social.py`: social sites read in the agents' own Chrome (driven over a pipe, read-only, signed in by you).
  `cbm/services.py`: the services check (before a job starts and every half minute) and the restart button.
  `cbm/desk.py`, `cbm/deskd.py`: the desk (the agents' own Linux machine in WSL: its lock-down, its checks, its
  tools, the copies in and out) and the helper that runs inside it.
  `cbm/programs.py`: Windows programs for agents, one request at a time (the catalog, the fixed rules, the
  dispatcher's judgement, the question to the owner, the job object that marks what was let through).
  `cbm/desktop.py`: the real desktop for one job by fingerprint (the grant, the session, looking and acting).
- `cbm/elevate.py`: admin requests and their approval by fingerprint. `cbm/elevate_helper.py`, `cbm/p256.py`:
  the elevated helper and its signature check (installed copies live in `C:\ProgramData\CbmElevate`).
- `cbm/workroom.py`: rooms, mirrors, what changed, overwriting with backups. `cbm/sealed.py`: the seal
  (Windows integrity levels and job objects, through ctypes). `cbm/guard.py`: the hook that confines a
  room's agent.
- `cbm/talk.py`: hearing, speaking, voice learning and the bundle for BMO.
- `cbm/persona.py`: the dispatcher's character, its memory of you, reply ratings and the pack for BiMo.
- `cbm/studio.py`: studio proxy. `cbm/server.py`: web server; feature modules plug in (see its docstring).
- `web/`: `app.js` (shell and map), `glob.js` (the globs), one script and stylesheet per tab, and `talk.js`
  (microphone capture and speech playback for the dispatcher). The 3D world is `world.js` (the viewer) with its rules in
  `world-roads.js`, `world-traffic.js`, `world-people.js`, `world-town.js` and `world-ground.js`, loaded before it.
  `world-winter.js` makes it snow on 24 and 25 December (`WINTER_DAYS`): falling snow, snow lying on the town, lit trees
  and snowmen. `?snow=1` in the address shows it on any day, `?snow=0` leaves it out.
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

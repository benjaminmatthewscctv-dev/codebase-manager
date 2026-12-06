# Practice for the dispatcher's agents: the plan

Written 30 Nov 2026. Nothing here is built. It replaces the rented-GPU plan
(`drzero-cloud-training-plan.md`), which the measurement of 29 Nov showed would buy nothing.

## What it is

The dispatcher sets its local agents practice jobs when the PC is idle, checks the results itself, and
turns what it sees into short lessons that go into later briefs. No model weights are trained, nothing
is rented and nothing leaves this PC.

It borrows three ideas from the Dr. Zero paper and drops the rest:

| Dr. Zero | Here |
|---|---|
| A proposer model writes the questions | A local model writes practice jobs, each with a check that a program can run |
| Each question is attempted 5 times; one that is always or never solved earns the proposer nothing | Each job is attempted 3 times; one that always or never passes is retired, the rest are kept |
| The solver's weights are trained on the result | A lesson is written into the brief, and kept only if a trial shows it helps |

## What I do not know

Whether lessons in a brief make a 14B local model measurably better. As far as I recall, published work on
this kind of learning reports modest gains (I did not look it up for this plan), and your agents work
in an 8,192-token window, so there is room for only a few lessons. The plan is built so that this is measured before anything depends on it, and so that
the first stage is useful even if the answer is no.

## Three rules the design follows

1. **A program decides pass or fail, never a model's report.** On 29 Nov a local agent reported "all
   tests pass" without running them. So every practice job carries its own check (a command and what
   it must print, or a list of accepted answers), and the manager runs that check itself, sealed, in
   the job's room (`workroom.exec_sealed`).
2. **A lesson has to earn its place.** A new lesson is tried on the same practice jobs with and
   without it. It is offered to you only if it wins clearly, and it is switched on only by you.
3. **Practice never touches anything real.** Workroom scope only, each job in its own room, never
   overwrite, PC control or admin. Practice stops the moment a real job arrives.

## Stage 1: the bench (useful on its own)

**Built 30 Nov 2026** and live in the manager (Agents, Practice). What differs from the list below: there are
18 hand-written jobs (5 build, 4 fix, 3 test, 6 review) and 20 research questions; research is practised only
when you tick it and at most once a minute; sessions are started by you, there is no nightly schedule yet.

First real runs (on a throwaway copy of the manager, `qwen2.5-coder:14b`, 15 minutes and then 6 minutes):

| | Build | Fix | Write tests | Review | Research |
|---|---|---|---|---|---|
| Second run, 35 attempts | 0 of 8 | 3 of 8 | 4 of 7 | 4 of 7 | 0 of 5 |

These numbers are too few to rank anything. What the runs did show:

- **Most build and fix failures were not about skill.** In the first run, 20 of 27 build and fix attempts ended
  with the model writing its file-writing command out as text in the middle of its reply and then reporting the
  work as done. Nothing was written. The 29 Nov fix catches a reply that *ends* on such a command; this one has
  a report after it, so the dispatcher took it for a finished job. The practice check marked every one failed.
  A real job on this model can fail the same way, with a report that says it succeeded.
  **Fixed the same day:** a written-out call that was never made in the job, with a report after it, is now
  said back to the model (twice at most) and, if the report still rests on it, the job is marked as not done.
  It is never run on the model's behalf. A third run after the fix (build and fix only, 19 attempts in 6
  minutes): the check fired in 13 attempts; in 10 the model then made the call, in 3 it never did and those
  were marked. 15 of 19 attempts wrote a file. Only 3 of 19 passed, but the failures are now the hidden
  tests failing on what the model wrote (a stated rule missed, such as the order of equal counts), which is
  what the bench is for. One attempt showed its fix as plain code, made no call at all and reported the file
  as changed. **Covered on 1 Dec:** a workroom job that leaves its room exactly as it found it gets a line
  from the dispatcher under its report saying so (read from the room's record of its files, for any agent).
  In two more runs (24 attempts) the line appeared on 6: the 5 already marked for a written-out call, and
  one that read the file, ran two commands, reported the fix as written and had changed nothing.
- **Wikipedia is refusing this PC's page reads** (HTTP 429, "we suspect this request is automated"), so research
  attempts ended with the agent asking for more access. My own measuring very likely caused or worsened this:
  111 Wikipedia pages on 29 Nov and 57 research attempts in 15 minutes on 30 Nov. Whether it lifts by itself I
  do not know. It affects real agents' reading of Wikipedia too, while it lasts.
- A job took 7 to 9 seconds on average, so an hour is several hundred attempts: enough for the trials of
  stage 2 to take less time than estimated below.

A new module `cbm/practice.py`, kept in `data/practice/`, built like the assignments desk.

- A bank of about 20 practice jobs I write by hand, across the kinds your agents do:
  - build: a small program from a description; the check runs tests the agent never sees
  - fix: code with a planted fault; the check runs the tests that show it
  - test: write tests for given code; the check runs them against a correct copy (must pass) and a
    broken copy (must fail)
  - review: find the planted fault and name its line; the check compares the line
  - research: a question with accepted answers. The 105 benchmark questions from 29 Nov are already on
    this PC and can serve here
- Each job is a dispatcher job like any other: counted in the slots, written to the audit log, filed
  under its own function names (`practice.build` and so on) so approvals and the control level treat
  practice as its own thing. Like assignment parts, practice results are not read out one by one.
- Every attempt is recorded: job, model, pass or fail, minutes, whether it ended on an unrun command.
- The Agents page gets a Practice panel: pass rate by model and by kind, the last attempts, start and
  stop.

What you get from stage 1 alone: a measured answer to "which local model is best at which kind of
job on this PC". Today the dispatcher picks models from their names and sizes (`modelpick.py`).

Stop here if the pass rates are near 0 or near 100 across the board: the jobs then need re-tuning
before anything is learned from them.

## Stage 2: lessons

- After a job has both passed and failed attempts, a local model compares them and writes one
  candidate lesson: a single plain sentence, for one kind of job and one model.
- The trial: the lesson is run on 10 practice jobs it was not written from, 3 attempts with and 3
  without. It is offered to you only if it does better on at least 6 of the 10 and worse on at most 1.
- Offered lessons appear on the Agents page with their trial numbers. You switch each one on or off,
  at the PC or over Tailscale, like limits and model choices. A lesson you have not switched on is
  never in a brief.
- A lesson that is on is added to the brief where the code-map leads are added today
  (`dispatch._brief`, `_room_brief`), marked as advice. At most 5 per kind, about 600 characters in
  all, local models only.
- Every lesson keeps its record: which attempts it came from, its trial numbers, when you switched it.

How much the trial can show: 30 attempts each way is a small sample. It will catch a lesson that
helps a lot and will miss one that helps a little. A full trial is about 60 attempts, roughly three
hours of the graphics card (my estimate, from the 29 Nov assignment's timings), so one or two lessons
a night at most.

Stop here if no lesson passes a trial after about two weeks of nights. The bench stays; the lesson
machinery is switched off and I say so plainly.

## Stage 3: a local model writes the practice jobs

Only if stage 2 produced lessons that pass.

- A local model proposes new jobs. Each must come with a check and a worked answer. The manager runs
  both sealed: the check must fail on the starting files and pass on the worked answer, or the job is
  thrown away.
- A job that passes 3 of 3 or 0 of 3 is retired; the next one for that kind is asked to be harder or
  easier. That is the Dr. Zero rule, used as a filter.

## Stage 4: learning from real jobs (later, and yours to decide)

Your own verdicts are the best signal the dispatcher has: an approval or a denial, a job you ran
again, an assignment's check, an overwrite you accepted. These could suggest candidate lessons. They
would still be tried on practice jobs only; a real job of yours is never run again for a trial.

## Safety

- **A lesson is text that goes into prompts.** If an agent read a web page while practising, something
  on that page could end up in a lesson. So: the internet is off for practice except research jobs,
  lessons are never written from research jobs, and no lesson is used until you have read it and
  switched it on.
- **Nothing of yours is in a lesson.** Lessons come from practice jobs, which contain no file, name or
  recording of yours. The persona's knowledge of you is not given to the lesson writer.
- **The graphics card.** Practice runs only when no real job is running or waiting, inside hours and a
  nightly minute budget you set, and is cancelled when a real job arrives. Given this PC's crash
  history in November I would start with a small budget (60 minutes a night) and no practice while
  the studio is recording.
- **Cost.** Local models only: $0. Practice never uses Claude or Gemini unless you say so.
- **Control level.** At level 0 every workroom job waits for you, so practice does not run at level 0
  rather than fill your approval list. At level 1 and above it runs on its own, in the workroom.

## What changes in the code

| File | Change |
|---|---|
| `cbm/practice.py` (new) | the bank, the attempts log, the checks, the trials, the lessons, the idle scheduler |
| `cbm/dispatch.py` | small exact edits: a `practice` marker on a job like `assignment`, the lessons block in the two brief builders |
| `cbm/crew.py`, `web/crew.js` | the Practice panel and its routes; changes only on local and Tailscale routes |
| `tests/test_practice.py` (new) | scripted agents, no model asked, everything in a temporary folder |
| `README.md` | a "Practice" section |

`dispatch.py` and `crew.py` are shared with the other session, so the edits there stay small.

## Size of the work

Stage 1 is about the size of the assignments feature's first version: one long session to build and
test, then a first night's run to see real numbers. Stage 2 is about the same again. I would not start
stage 2 before you have looked at stage 1's numbers.

## Decisions that are yours

- Build stage 1 now, or not.
- When practice may run (hours) and for how many minutes a night.
- Which models practise: only the ones the dispatcher picks today (my suggestion), or all installed
  14B-class models, which gives the model comparison but takes several nights.
- Whether a lesson always needs your switch (my suggestion, at least at first) or may switch itself
  on after passing a trial.

## Sources

- Dr. Zero: https://arxiv.org/abs/2601.07055 (the proposer's reward and the repeated attempts)
- The 29 Nov measurement: `docs/drzero-cloud-training-plan.md`, "Gate 0 result"

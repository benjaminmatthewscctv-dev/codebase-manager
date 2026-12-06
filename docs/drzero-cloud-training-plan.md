# Dr. Zero on rented NVIDIA cards: the plan

Written 29 Nov 2026. Nothing here has been run. Prices come from comparison sites and must be confirmed on the
provider's own page before you pay.

## What you would get

A Qwen2.5 model (3B or 7B) whose weights were trained by Meta's Dr. Zero method to answer short factual
questions by searching, brought back to this PC as a file Ollama can run, and offered in the dispatcher as a
"research" model.

What it is not: it does not make the dispatcher's agents better at planning, building or testing. The paper
tests only short answers checked by exact match against Wikipedia.

## My advice before you spend anything

Measure what you already have first (gate 0 below). Your 14B local models with the dispatcher's web search
may already answer these questions as well as a trained 3B model does (about 33 to 40 in 100 exactly right on
the paper's benchmarks). I have not measured that, so I cannot say which way it goes. If they already do,
this training buys the dispatcher nothing.

## Gate 0 result (measured 29 Nov 2026): the current local model already scores higher

105 of the paper's test questions (15 from each of its seven benchmarks, fixed seed), answered by
`qwen2.5-coder:14b` on this PC, scored by the paper's exact-match rule.

| | NQ | TriviaQA | PopQA | HotpotQA | 2Wiki | MuSiQue | Bamboogle | Average |
|---|---|---|---|---|---|---|---|---|
| This PC, 14B with the dispatcher's web tools | 0.400 | 0.667 | 0.600 | 0.467 | 0.467 | 0.133 | 0.267 | **0.429** |
| This PC, 14B without search | 0.067 | 0.533 | 0.533 | 0.067 | 0.333 | 0.067 | 0.133 | 0.248 |
| Paper: Dr. Zero 3B (trained) | 0.397 | 0.572 | 0.431 | 0.298 | 0.291 | 0.091 | 0.200 | 0.326 |
| Paper: Dr. Zero 7B (trained) | 0.406 | 0.608 | 0.416 | 0.362 | 0.347 | 0.104 | 0.360 | 0.372 |
| Paper: untrained 3B with plain retrieval (RAG) | 0.348 | 0.544 | 0.387 | 0.255 | 0.226 | 0.047 | 0.080 | 0.270 |

45 of 105 exactly right with search (0.429, plus or minus about 0.095 at this sample size); 55 of 105 when an
accepted answer only has to appear in the reply. 23 minutes, about 9 seconds a question, $0.

How far this can be trusted:

- It is not like for like. The paper's models search a 2018 Wikipedia index and get three passages; this run
  searched the live web and read whole pages. The model here is 14B, the paper's are 3B and 7B.
- 105 questions is a small sample: the true average could be anywhere from about 0.33 to 0.52. It is at least
  level with the trained 3B model; ahead of the trained 7B model is likely but not shown. The per-benchmark
  columns (15 questions each) are too few to read one by one.
- The model may have met some of these questions in its own training (it gets 0.248 with no search). No page
  from a site that hosts the benchmark files was read during the run.
- The harness is my script, not the dispatcher's own agent loop: same two web tools, same context size, at most
  8 steps. 131 of 413 web calls failed (not broken down by cause) and 14 questions ran out of steps.

What it means: for the dispatcher, renting GPUs to train a 3B or 7B research model would buy nothing. By the
rule in step 0 below ("stop here if you already beat 0.33") this is a stop.

Files: `data/drzero-baseline/` (`questions/questions.json`, `results/*.jsonl` with every answer, `scripts/`).
Run it again with `python -I data/drzero-baseline/scripts/measure.py report data/drzero-baseline/results`.

## What it needs

| | Needed | Source |
|---|---|---|
| Machine | one node with 8 NVIDIA H100 80 GB, Linux | the repo's scripts (`n_gpus_per_node=8`, tensor parallel 2 x data parallel 4) |
| Disk | about 500 GB (my estimate) | search index 64.6 GB in two parts plus the joined copy, corpus 5.1 GB zipped, checkpoints every 25 steps |
| Software | Python 3.10, PyTorch, verl 0.5.0, SGLang, faiss-gpu | README |
| Data | 2018 English Wikipedia and its E5 search index, from Hugging Face | `scripts/download.py` |
| Accounts | the GPU provider only | Weights & Biases logging can be switched off; the model and data are public |

Fewer or smaller cards is not a small change: the 60 GB search index sits in graphics memory next to the
model being trained and the copy that answers.

## Time and money

From the paper, for the 3B model on 8 H100s: proposer training 4.16 hours per round, solver training about
3 hours per round. Data generation is not reported; I allow 1 hour.

| | Hours on the node | At about $32 an hour |
|---|---|---|
| Setup, downloads, short trial run | 3 | $96 |
| One round (proposer, data, solver, convert) | about 8.5 | $272 |
| Two rounds, the point where the paper's gains level off | about 20 in all | about $640 |
| Three rounds, as in the paper | about 29 in all | about $930 |
| Allowance for failed starts (my estimate, half again) | | up to about $1,400 |

$32 an hour is 8 x $3.99, the rate comparison sites list for Lambda and RunPod. CoreWeave lists $49.24 an
hour on demand. My earlier "a few hundred dollars" was too low.

The 7B model has no timing in the paper. Expect at least double (my estimate), and the authors report it
trains less steadily.

## Which model

| | Qwen2.5-3B | Qwen2.5-7B |
|---|---|---|
| Result in the paper (average exact match, 7 benchmarks) | 0.326 | 0.372 |
| Cost | as above | at least double (estimate) |
| Base model licence | Qwen research licence | Apache 2.0 |
| Stability | fine | worse; dropped after round 2 |

Meta's code is CC BY-NC 4.0: non-commercial use. I am not a lawyer; for personal use on your own PC that is
not an obstacle.

## The steps, with a stop after each

0. **Free, on this PC: measure the starting point.** Run about 100 questions from the paper's test set
   through your current local model with web search and count exact matches. Needs your permission to
   download the test file (a few MB). Stop here if you already beat 0.33.
1. **You rent the node.** Ubuntu, 8 x H100, 500 GB disk, your SSH key. Creating the account and paying are
   yours; I never see card details or passwords.
2. **Setup and a 10-step trial (about 3 hours, about $96).** Install, download the data, start the search
   server, train 10 steps of the proposer. Stop if the software will not install cleanly: that is the usual
   way these runs lose money.
3. **Round 1 (about 8.5 hours, about $272).** Then test the solver against the untrained model. Stop if it
   is not better.
4. **Round 2, and round 3 only if round 2 still improved.**
5. **Bring it back.** Convert the solver to GGUF on the rented node (4-bit, about 2 GB for 3B), copy that one
   file to this PC, `ollama create`, then shut the node down and check the provider shows nothing running.
6. **Into the dispatcher.** A "Research (Dr. Zero)" function: the model's own format (`<tool_call>` with a
   plain query, `<tool_response>`, `<answer>`) fed from the dispatcher's web search instead of the Wikipedia
   index. Whether it does as well on live web results as on its training index is unproven until tried.

## What I would prepare

A folder of scripts for the rented node: setup at a pinned version of the repo, data download, one command
per round that logs to a file and can resume from the last checkpoint, the test run, the GGUF export, and a
guard that shuts the node down after a number of hours you set, so a hang cannot bill overnight. I can run
them over SSH for you and report at each stop, or you run them.

## What leaves this PC

Nothing of yours. The rented node downloads public data and public models. No file, task or recording from
this PC is used in the training.

## Decisions that are yours

- Go or no-go after gate 0.
- 3B or 7B.
- The provider and a spending ceiling.
- Whether I drive the node over SSH or hand you the scripts.

## Sources

- Paper: https://arxiv.org/abs/2601.07055 (v2, 21 July 2026)
- Code: https://github.com/facebookresearch/drzero
- Index and corpus: https://huggingface.co/datasets/PeterJinGo/wiki-18-e5-index , https://huggingface.co/datasets/PeterJinGo/wiki-18-corpus
- Prices: https://lambda.ai/service/gpu-cloud/pricing , https://www.runpod.io/gpu-models/h100 , https://computeprices.com/providers/coreweave/gpus/h100

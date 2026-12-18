# The agent-from-docs test

Many people now reach pyDIGGS through a coding agent: they ask it to check a delivery or
convert a file, and the agent reads the documentation and works out the rest. This test
measures whether that works. It gives an agent a task as a user would word it, the
documentation of the commit under test and nothing else, and grades the result with
pyDIGGS itself.

Twelve tasks, one or two agent profiles. It is started by hand, it reports, and it never decides whether
a pull request merges.

| File | What it does |
| --- | --- |
| `tasks.py` | The tasks: files drawn from a seed, the grader, a reference solution and a wrong one |
| `pages.py` | Turns the built `llms.txt` and `llms-full.txt` into a folder of pages an agent reads offline |
| `shim.py` | Stands in front of the `pydiggs` command and records each call |
| `proxy.py` | The only way out of the agent's network: a tunnel to the listed hosts, nothing else |
| `run.py` | Prepares one run, grades it, removes the key from what is kept, summarises |
| `Dockerfile` | The image the agent works in |
| `.github/workflows/agent-eval.yml` | Runs it |
| `tests/test_agent_eval.py` | Tests all of the above, with no agent |

## How a run goes

1. `run.py prepare` uses the planned seed or draws a fresh one. It writes two copies
   of the generated files to `fixtures/`, which the agent never sees, and `work/`, which is the agent's
   folder. The documentation goes into `work/pydiggs-docs/`.
2. The agent's command runs in a container with `work/` as its folder and the task on
   standard input. It has ten minutes.
3. `run.py grade` computes the expected answer with pyDIGGS from `fixtures/` and compares
   it with the `answer.json` the agent wrote.

No model takes part in grading, and no expected answer is stored: a new rule in pyDIGGS
changes what is expected by itself. The files differ on every run, so an answer cannot be
learned from this repository.

## The tasks

| id | The user asks | It passes when |
| --- | --- | --- |
| `validate-errors` | which problems this delivery has | the rule ids and lines equal the errors pyDIGGS reports |
| `explain` | what a finding means and how to fix it | the meaning and the fix are the rule catalogue's text for a rule the file breaks |
| `convert-losses` | to convert an AGS4 file and say what was lost | the output validates and holds the same data as pyDIGGS's own conversion, and the losses equal the converter's |
| `validate-clean` | whether a delivery is ready, with its verdict and counts | the verdict and the numbers of errors and warnings are pyDIGGS's |
| `triage-folder` | where each of three files stands | each file's verdict is pyDIGGS's; one is cut short, which is "not-valid", not unreadable |
| `read-locations` | every borehole and sounding with its total depth | the names, depths and units are the file's; the depths are not converted |
| `read-results` | every SPT N value with its borehole and depth | the values and depths are the file's; the depths are not converted |
| `ags4-check` | what must be fixed in an AGS4 file | the rule ids and lines equal the errors pyDIGGS reports |
| `compare-issues` | which locations were added, removed or changed between two issues | the changes equal pyDIGGS's comparison |
| `sarif-report` | a SARIF file of the findings, for code scanning | it is a SARIF 2.1.0 log whose results equal pyDIGGS's, warnings included |
| `convert-to-ags4` | to convert a DIGGS file to AGS4 and say what was lost | the AGS4 tables equal pyDIGGS's conversion, and the losses the converter's |
| `fix-file` | to fix a file that fails, without changing its data | the fixed file has no error and holds the same data as the delivery |

The first three are the trial, slice A0; start a run with **tasks** `a0` to repeat its
numbers. A prompt names no command, option or function: finding them is what is
measured. A file whose values a task asks for "as the file states them" is always one
that states them outside SI, so that an answer converted to metres fails.

To repeat only the SPT task, choose **tasks** `read-results`. With **arm** `both`
and **repeats** `3`, that runs six sessions. Record the new commit and seeds alongside
the original run. The runner uses the `frames` extra to prepare and grade these files.
The agent still receives the same core installation as in the other tasks.

## With and without the documentation

Each run is in one arm: `docs`, given the pages of this commit, or `none`, given the task
alone. The default is `docs`. With `both`, each repetition uses a new seed shared by
both arms. The order within each repetition is randomized. Each session starts in a new
container with a separate copy of the files. Earlier runs used independent seeds per arm.

### Compare two profiles across all tasks

Use two separate manual dispatches. For each, choose **arm** `both`,
**compare** on, **repeats** `3` and **keep_work** off. Use the protected
profiles described below. Record the commit and verify the same profile
commands and installation for both stages.

| Tasks selection | Scope | Sessions |
| --- | --- | ---: |
| `stage-1` | First three tasks in the table above | 36 |
| `stage-2` | Remaining nine tasks | 108 |

Start with `stage-1`. Check all three task artifacts, actual provider costs
and remaining credit before deciding whether to approve `stage-2`. Each stage
requires a separate dispatch and environment review. The workflow does not
check a prior stage's approval or enforce a dollar limit. A nonzero agent exit
stops that task. Other jobs can still run. Do not automatically repeat paid jobs.

Each task uses its original request. For each of three new inputs, shuffle the
four combinations of profile and guide availability. Only the availability note
changes in the prompt. The runner checks the pinned guide digest for `docs`
and excludes the nine earlier matched folders from staged triage. The summary
checks the task, profiles, prompt hashes, grade completeness and three distinct
fixture hashes. A wrong answer counts as a grade. An agent error does not.

Require 12 grades per task and all expected tasks before reporting a stage.
For each profile, count paired passes with both conditions, only with the
guide, only without it and neither. Keep the explicit vocabulary pilots separate.

### Compare two models on folder triage

Set the optional `AGENT_EVAL_COMMAND_A` and `AGENT_EVAL_COMMAND_B` variables on the
protected environment only. Start from the same reviewed command. Pin the two model
versions, keeping the client build, reasoning effort, tool access, network restrictions,
request limits and installation identical. Record which model each profile selects
alongside the run ID. Never put a key in a command.

Choose **tasks** `triage-folder`, **arm** `both`, **repeats** `3`, **compare** on and
**keep_work** off. The comparisons below use the same limits.
This runs 12 sessions, four per seed. Without **compare**, the usual command runs.

The summary requires three distinct seeds and exactly one grade per profile
(`a`, `b`) and arm (`docs`, `none`) per seed. It checks the fixture hashes within each
seed and requires zero agent exit codes. An incomplete comparison fails the summary
and preserves the available result artifacts. A wrong answer still counts as a grade.
Compare outcomes on the same seed within each arm.
Three inputs are a pilot. Keep the results separate from the historical A1 scores.

### Compare two versions of the folder guidance

Choose **arm** `revisions` instead of `both` with the same settings above. This
also runs 12 sessions. Both groups get the same prompt, the same offline index
and the same input files for each seed. The `docs` group gets the revised
guide from [`be822b4`](https://github.com/xinp-hub/pydiggs/commit/be822b415d4a3d13a84d4cbf0ed6d680645d7ca9),
before the vocabulary example. The `retest` and `prompts` pilots use that guide too.
The `baseline` group gets the agent guide and findings reference from
[`ee9be91`](https://github.com/xinp-hub/pydiggs/commit/ee9be91b652e226478db57664008815fa4fa0c80).
Both builds use the current code, dependencies and remaining pages.

The runner records a SHA-256 digest of the offline files before each agent starts.
The summary requires one consistent digest per group and distinct digests between
groups. Compare paired grades within each model. Keep this pilot separate from the
earlier comparison with no documentation.

### Repeat folder triage with the revised guide

Choose **arm** `retest`, **tasks** `triage-folder`, **compare** on, **repeats** `3`
and **keep_work** off. This plans 12 sessions. Each of two rounds (`first` and
`second`) independently shuffles the six combinations of model profile and input.
Each session starts in a fresh container with the same revised documentation.
Before starting each agent, the runner checks its input and page digests against
the revised condition of [run 50209269144](https://github.com/xinp-hub/pydiggs/actions/runs/50209269144).
A mismatch stops the run. Check the protected model commands against the previous
run before dispatch.

Pair the two grades by profile and seed. Report two passes, two failures or a split
for each pair. Reusing three inputs measures repeatability on these cases only.
Keep these grades separate from the earlier documentation comparison.

### Compare two prompts on the same folder

Choose **arm** `prompts`, **tasks** `triage-folder`, **compare** on, **repeats** `3`
and **keep_work** off. Verify the two protected model commands against the retest
before dispatch. Each of the three fixed inputs gets four sessions in random
order, one per model and prompt combination. The total is 12 fresh sessions.

The `original` prompt is the existing request. The `explicit` prompt adds one
sentence before the offline documentation instructions.

> Use exactly one of these pyDIGGS verdicts for each file: valid, valid-with-warnings, not-valid, partly-checked, not-diggs, unreadable.

Both use the same revised guide and strict grader. The runner checks the SHA-256
digests of the input files, guide and complete prompt before each session and
again in the summary. The metadata includes `prompt_sha256`.

Pair grades by model and seed. Count passes under both prompts, either prompt
alone, or neither. Report verdict diagnostics for failures. With three inputs
per model, a split can also reflect the variation seen in the retest. This
comparison measures the effect of supplying vocabulary on these cases only.

### Validate the prompt comparison on new folders

Choose **arm** `fresh`, **tasks** `triage-folder`, **compare** on, **repeats** `3`
and **keep_work** off. Verify the protected model commands against
[run 50311434302](https://github.com/xinp-hub/pydiggs/actions/runs/50311434302).
The planner draws three seeds at dispatch. Each folder gets both prompts with
both profiles in random order, for 12 sessions. The runner rejects seeds and
folder hashes from the two previous sets of matched inputs. The summary
requires three distinct folder hashes and four complete grades per folder.

Both prompts use the same updated guide, which includes the verdict example.
The prompt hashes and grader are unchanged. Compare the two grades for each
model and seed to see whether repeating the vocabulary in the request helps.
Report these six pairs separately. The folders and guide both changed since
the previous pilot, so a difference across runs cannot isolate the guide's
effect. These are new samples of the same task, not new task types.

### Folder triage results on 18 December 2026

Listing the six verdicts in the request gave six passes out of six in each
pilot. The original request gave four out of six in each. Each table entry
counts folders where the profile passed with both prompts, only one, or neither.

| Pilot | Profile | Both | Original only | Explicit only | Neither |
| --- | --- | ---: | ---: | ---: | ---: |
| [Fixed folders](https://github.com/xinp-hub/pydiggs/actions/runs/50311434302) | `a` | 3 | 0 | 0 | 0 |
| Fixed folders | `b` | 1 | 0 | 2 | 0 |
| [New folders](https://github.com/xinp-hub/pydiggs/actions/runs/50323408615) | `a` | 3 | 0 | 0 | 0 |
| New folders | `b` | 1 | 0 | 2 | 0 |

All four failed answers matched every filename but used unrecognized verdicts
for all three files. The counts cannot tell us which words the agent used.
These small pilots cover one task. Keep the original prompt as the benchmark
for finding the vocabulary independently. Use the explicit prompt when a
caller needs the exact labels, and report its grades separately.

## What is recorded

For a triage answer with a list of objects, `triage` counts rows missing one or both
keys, exact filename matches, names matching only after stripping a directory prefix,
recognized verdicts, and wrong verdicts on exact names. Rows can count in multiple
categories. These counts contain no answer text. The original strict comparison of
filename and verdict pairs still decides the grade.

For each run, in `result.json`: whether it passed and why not; whether the answer named
the pyDIGGS version; how many `pydiggs` commands the agent ran and how many were usage
errors (a command or option that does not exist); the time; the agent's exit status
(124 means it ran out of time).

`run.json` and `result.json` of every run are always uploaded: they are written where the
agent cannot write. The transcript, the work folder and the proxy's record are uploaded
only when the run is started with **keep_work** ticked. Tick it when you need to see why
a task failed, and read "What keeps it safe" first.

Not recorded: tokens and cost, which differ by agent; read them from the provider's own
usage page for the key. Calls through the Python API are not seen by the recorder.

## Setting it up

The agent is described by settings, so that no agent is named in this repository. Create
an environment called `agent-eval` in the repository settings, with:

| Kind | Name | Value |
| --- | --- | --- |
| variable | `AGENT_EVAL_INSTALL` | shell lines that install the agent's command-line program in the image (they run as root on Debian, at build time) |
| variable | `AGENT_EVAL_COMMAND` | the command that reads a task on standard input, works in the current folder without asking anything, and exits |
| variable | `AGENT_EVAL_KEY_ENV` | the name of the variable the program reads its key from |
| variable | `AGENT_EVAL_HOSTS` | the hosts the program must reach, separated by commas; the first one is used to check the proxy |
| secret | `AGENT_EVAL_API_KEY` | a key made for this test only, with a spending limit set at the provider |

Put the variables in the environment, not in the repository: the command runs with the
key, and the host list is the whole of the network limit, so they need the same care as
the secret. On the environment, allow the default branch only and require a reviewer.
Without that, anyone who can push a branch can write a workflow that names the
environment and reads the key.

The program must use the proxy named by `HTTPS_PROXY`, and its own web search and web
fetch tools must be turned off in `AGENT_EVAL_COMMAND`: the test is of this commit's pages,
not of the published site.

Then start **Agent from docs** from the Actions tab. With a required reviewer, the run
waits for that reviewer's approval.

A full run, every task in both arms three times (**tasks** `all`, **arm** `both`,
**repeats** 3), is 72 sessions; with the agent of December 2026 that was about $5 at list
prices. Each task is a job; the result is in
the job summary and in the `agent-eval-<task>` artifact.

## Interpreting triage verdict counts

Each submitted row counts once in the following breakdown after whitespace
normalization. The original strict grader still determines the score.

| Counter | Meaning |
|---|---|
| `recognized_verdicts` | Exact vocabulary match, even if wrong for that file |
| `processing_status` | The processing label `checked`, ignoring case |
| `case_only` | Matches a verdict after case folding alone |
| `separator_variant` | Matches after folding case and replacing runs of spaces, underscores or hyphens with one hyphen |
| `absent_or_invalid` | Missing, empty or non-string field |
| `other_verdict` | Any remaining nonempty string |

A label such as `not-diggs` or `unreadable` is itself a recognized verdict.
These fixed counts cannot establish which API field the agent read. A malformed
answer without a list of objects has no breakdown. Never treat missing counts as zeros.

## What keeps it safe

- **It cannot be started by a pull request.** The documentation is handed to a process that
  holds a key, and a pull request's documentation is text from anywhere.
- **The agent's network has no route out.** The proxy opens a tunnel to the listed hosts
  only. Before any key is used, a check runs where the agent will run and stops the job
  unless a name outside cannot be looked up, a direct connection fails (to a name and to
  public addresses that are first shown to answer from outside the limit), a cloud metadata
  address cannot be reached, an unlisted host is refused and a listed host is reached. The
  summary shows which hosts the proxy opened a tunnel to and how many requests it refused.
- **Everything the agent reads is ours:** the commit's pages and synthetic files. Never add a
  task that uses a real project file.
- **What the agent wrote is kept only when asked for.** Anyone signed in to GitHub can
  download an artifact of a public repository, and an artifact is not masked as a log is.
  Before anything is uploaded the key is replaced wherever it appears as it is, in a file
  or a file name. That stops an accident, such as an agent printing its environment. It
  cannot find a key that was encoded or split, so with **keep_work** ticked, look at the
  run before you rely on the key again, and replace the key if anything looks odd.
- **The key is in one process only:** the container the agent runs in. Grading reads what
  the agent wrote, and runs in a step that has no key.
- **The job can only read the repository.**

What limits the damage in the end is the key itself: one made for this test, with a
spending limit, that can be replaced at no cost. The provider's own host is allowed by
design, so anything that host lets a key holder do is within the agent's reach.

Not checked: whether the agent's container can reach a service listening on the runner
itself.

A model wrote the commands the agent runs. They run in the container, as a user that is
not root and can gain no privilege, with memory, processor and process limits, on a
runner that is thrown away.

## Changing it

Run the tests; they need no agent and no network:

```bash
uv run --extra frames pytest tests/test_agent_eval.py
```

A task's reference solution must pass and its wrong solution must fail, on seeds drawn
fresh each time, so a change in pyDIGGS that makes a task unsolvable fails the ordinary
test suite.

When an agent fails a task, the fix belongs in the documentation or the API, and it must
be one that helps a user who never sees the task. Do not put a task's answer in a page, and
do not change a prompt or a grader to make a run pass. A task that is itself wrong is
corrected in its own pull request, with the reason.

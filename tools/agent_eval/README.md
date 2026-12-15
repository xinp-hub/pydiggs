# The agent-from-docs test

Many people now reach pyDIGGS through a coding agent: they ask it to check a delivery or
convert a file, and the agent reads the documentation and works out the rest. This test
measures whether that works. It gives an agent a task as a user would word it, the
documentation of the commit under test and nothing else, and grades the result with
pyDIGGS itself.

This is a trial of three tasks with one agent. It is started by hand, it reports, and it
never decides whether a pull request merges.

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

1. `run.py prepare` draws a seed, generates the task's files from it, and writes two
   copies: `fixtures/`, which the agent never sees, and `work/`, which is the agent's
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

A prompt names no command, option or function: finding them is what is measured.

## What is recorded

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

Then start **Agent from docs** from the Actions tab. Each task is a job; the result is in
the job summary and in the `agent-eval-<task>` artifact.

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
uv run pytest tests/test_agent_eval.py
```

A task's reference solution must pass and its wrong solution must fail, on seeds drawn
fresh each time, so a change in pyDIGGS that makes a task unsolvable fails the ordinary
test suite.

When an agent fails a task, the fix belongs in the documentation or the API, and it must
be one that helps a user who never sees the task. Do not put a task's answer in a page, and
do not change a prompt or a grader to make a run pass. A task that is itself wrong is
corrected in its own pull request, with the reason.

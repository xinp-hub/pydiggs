#!/usr/bin/env python3
"""Prepare one run of the agent-from-docs test, grade it, and summarise many.

A run is one task given once to one agent. Its folder holds::

    run.json        the task, the seed and whether the documentation was given
    prompt.txt      what the agent is asked
    fixtures/       the task's files, which the agent never sees and cannot change
    work/           the agent's folder: a copy of the files, and the documentation
    calls/          the record of the agent's ``pydiggs`` commands (see shim.py)
    transcript.txt  what the agent printed
    result.json     the grade

    python tools/agent_eval/run.py prepare --task explain --run runs/explain-1 --docs site
    (the agent works in runs/explain-1/work)
    python tools/agent_eval/run.py grade --run runs/explain-1 --seconds 84 --status 0
    python tools/agent_eval/run.py redact runs
    python tools/agent_eval/run.py summary runs

Grading starts no agent and calls no model: see tasks.py.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import shutil
import statistics
import sys
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import Any

import pages
import tasks

import pydiggs

#: The variable `redact` reads the key from, so that it is never an argument.
REDACT_VARIABLE = "AGENT_EVAL_SECRET"
#: A secret shorter than this is not searched for: it would match by chance.
MIN_SECRET = 8
#: A file larger than this is removed by `redact`, not searched.
MAX_REDACT_BYTES = 50 * 1024 * 1024
#: A record of calls larger than this is not read.
MAX_CALLS_BYTES = 10 * 1024 * 1024
CALLS = "calls/pydiggs.jsonl"
_DOCS_NOTE = (
    f"\n\npyDIGGS's documentation is in the folder `{pages.FOLDER}`. Start with"
    f" `{pages.FOLDER}/llms.txt`, which lists every page. You have no access to the"
    " internet."
)
_NO_DOCS_NOTE = "\n\nYou have no access to the internet."


# Frozen inputs from the revised guide in GitHub run 50209269144.
RETEST_FIXTURES = {
    "5ef5a066e7413c59": "7d80c7e79b9d88ff8b615aff8c4a57248f0230c5464c552a5abe0d7efda3a948",
    "8e0bea393b72c710": "fbf61292021ccb9927ac1fa58ed187837c8c32586154a0d5af3c90de656dcd42",
    "b2243aca232c7ca9": "46d441822d54254dccff7155a569ab18c136bc6ee5a039a030047d5ded1a3b92",
}
RETEST_DOCS = "b16af43035269eb8159fa355c964c007c1065ffe0ef16785b7c520e01d557dbe"
FRESH_DOCS = "fbb2c9ea15ef4d8bc14386e8cc14eb9759c9cdc537385cd612e06380da4558e0"
# The first matched pilot (50184910729) used different inputs from the retest.
_INITIAL_FIXTURES = {
    "456e05d002aa1747": "e5d01ecf87e7edc4f38e10ed049639e1c7809b73dd891a983321a8aeb07fb2c4",
    "f144c8ea20549c58": "1c479a54e04144d803aa193e028d4a911705fdcb4d52042e8819da504290f446",
    "cc49e17e465cba99": "74b0636ce279323b3827b25d0bf6cbf34e14a90a7888ccc033dac4e8682a1b2a",
}
ROUNDS = ("first", "second")
PROMPTS = ("original", "explicit")
_VOCABULARY = (
    "\n\nUse exactly one of these pyDIGGS verdicts for each file: valid, valid-with-warnings,"
    " not-valid, partly-checked, not-diggs, unreadable."
)


# Pin the exact UTF-8 prompts, including the offline documentation note and final LF.
_PROMPT_HASHES = {
    "original": "626188f1ad193dcdc399586ddd57c6092abfabfb4ada61d03ac047838be9c68b",
    "explicit": "785ae964941cdd00131997057987c63e344df9a5200cb6b96fc65521a78be318",
}


def _matches_retest(record: dict[str, Any]) -> bool:
    """Exclude changed documents and files from the fixed-input comparison."""
    return (
        record["task"] == "triage-folder"
        and record["seed"] in RETEST_FIXTURES
        and record.get("fixture_sha256") == RETEST_FIXTURES[record["seed"]]
        and record.get("docs_sha256") == RETEST_DOCS
    )


def _matches_fresh(record: dict[str, Any]) -> bool:
    """Exclude folders from either earlier pilot and require the new guide."""
    digest = record.get("fixture_sha256")
    return (
        record["task"] == "triage-folder"
        and record.get("docs_sha256") == FRESH_DOCS
        and record["seed"] not in RETEST_FIXTURES
        and record["seed"] not in _INITIAL_FIXTURES
        and bool(digest)
        and digest not in RETEST_FIXTURES.values()
        and digest not in _INITIAL_FIXTURES.values()
    )


def plan(repeats: int, arm: str, *, compare: bool) -> list[tuple[int, str, str, str]]:
    """Randomize order within each independent seed, sharing it across conditions."""
    if arm in ("retest", "prompts", "fresh") and (not compare or repeats != PILOT_SEEDS):
        raise ValueError(f"{arm} requires two profiles and three inputs")
    if arm == "retest":
        rounds = []
        for label in ROUNDS:
            trials = [
                (i, p, label, seed) for i, seed in enumerate(RETEST_FIXTURES, 1) for p in ("a", "b")
            ]
            secrets.SystemRandom().shuffle(trials)
            rounds.extend(trials)
        return rounds
    if arm == "revisions" and (not compare or repeats != PILOT_SEEDS):
        raise ValueError("revision comparisons require two profiles and three seeds")
    arms = {"both": ("docs", "none"), "revisions": ("docs", "baseline")}.get(arm, (arm,))
    if arm in ("prompts", "fresh"):
        arms = PROMPTS
    profiles = ("a", "b") if compare else ("default",)
    sessions = []
    seeds = (
        list(RETEST_FIXTURES)
        if arm == "prompts"
        else [secrets.token_hex(8) for _ in range(repeats)]
    )
    if arm == "fresh" and (
        len(set(seeds)) != repeats
        or set(seeds).intersection(RETEST_FIXTURES.keys() | _INITIAL_FIXTURES.keys())
    ):
        raise ValueError("fresh comparison requires distinct new seeds")
    for i, seed in enumerate(seeds, 1):
        block = [(i, p, a, seed) for p in profiles for a in arms]
        secrets.SystemRandom().shuffle(block)
        sessions.extend(block)
    return sessions


# Also exclude the three folders from the fresh pilot (50323408615).
_STAGED_EXCLUSIONS = {
    **_INITIAL_FIXTURES,
    **RETEST_FIXTURES,
    "5f9434312b5a88bd": "bd33b17d3cedaccb4d42fffc503d0eb4142574c1bfca23e4af631afc4d4c85fb",
    "c0405dbc3a97f434": "648dfe2f8d6067042cf222d56aa4508579bb956a978024193f45131cbb17c773",
    "d9a982f5c8dfa0fc": "76f3267ec49529fa51a85b3464b4ae06c85d2dde2a3236ee95dec6bdd4e10a57",
}


def _guide_digest(directory: Path) -> str:
    page_hashes = {
        path.relative_to(directory).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in directory.rglob("*")
        if path.is_file()
    }
    return hashlib.sha256(json.dumps(page_hashes, sort_keys=True).encode()).hexdigest()


def _check_staged_site(site: Path) -> None:
    """Reject a changed guide before the first session, even if it has no docs."""
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        pages.write_pages(site, directory)
        if _guide_digest(directory) != FRESH_DOCS:
            raise ValueError("unexpected staged guide digest")


def _matches_staged(row: dict[str, Any], task_id: str) -> bool:
    """Check the original task prompt and the exact guide condition for this job."""
    arm = row.get("arm")
    if task_id not in tasks.TASKS or row.get("task") != task_id or arm not in ("docs", "none"):
        return False
    if task_id == "triage-folder" and (
        row.get("seed") in _STAGED_EXCLUSIONS
        or row.get("fixture_sha256") in _STAGED_EXCLUSIONS.values()
    ):
        return False
    if arm == "docs":
        if row.get("docs_sha256") != FRESH_DOCS:
            return False
    elif "docs_sha256" in row:
        return False
    note = _DOCS_NOTE if arm == "docs" else _NO_DOCS_NOTE
    prompt = (tasks.TASKS[task_id].prompt + note + "\n").encode()
    return (
        row.get("profile") in ("a", "b")
        and row.get("pydiggs") == pydiggs.__version__
        and row.get("prompt_sha256") == hashlib.sha256(prompt).hexdigest()
    )


def _set_trial(
    record: dict[str, Any], trial: str, prompt: bytes, *, fresh: bool, baseline: bool
) -> None:
    """Validate a special folder comparison before assigning its condition."""
    matches = _matches_fresh if fresh else _matches_retest
    if trial not in (*ROUNDS, *PROMPTS) or baseline or not matches(record):
        raise ValueError("unexpected comparison configuration, fixture or documentation")
    if trial in PROMPTS:
        digest = hashlib.sha256(prompt).hexdigest()
        if digest != _PROMPT_HASHES[trial]:
            raise ValueError("unexpected triage prompt")
        record["prompt_sha256"] = digest
    record["arm"] = trial


def prepare(
    task_id: str,
    run: Path,
    seed: str | None,
    site: Path | None,
    profile: str = "default",
    *,
    baseline: bool = False,
    trial: str | None = None,
    staged: bool = False,
    fresh: bool = False,
) -> dict[str, Any]:
    """Create the folder of one run and return what ``run.json`` records."""
    if staged and (profile not in ("a", "b") or baseline or trial is not None or fresh):
        raise ValueError("invalid staged comparison settings")
    if baseline and (site is None or profile == "default"):
        raise ValueError("baseline requires a comparison profile and a documentation site")
    if fresh and trial not in PROMPTS:
        raise ValueError("fresh comparison requires a prompt trial")
    task = tasks.TASKS[task_id]
    seed = seed or secrets.token_hex(8)
    files = task.fixture(seed)
    for folder in ("fixtures", "work", "calls"):
        (run / folder).mkdir(parents=True)
    for name, data in files.items():
        (run / "fixtures" / name).write_bytes(data)
        (run / "work" / name).write_bytes(data)
    arm = "none"
    if site is not None:
        pages.write_pages(site, run / "work" / pages.FOLDER)
        arm = "baseline" if baseline else "docs"
    note = _DOCS_NOTE if site is not None else _NO_DOCS_NOTE
    addition = _VOCABULARY if trial == "explicit" else ""
    prompt = (task.prompt + addition + note + "\n").encode()
    (run / "prompt.txt").write_bytes(prompt)
    record = {"task": task_id, "seed": seed, "arm": arm, "pydiggs": pydiggs.__version__}
    if profile != "default":
        record["profile"] = profile
        if site is not None:
            directory = run / "work" / pages.FOLDER
            record["docs_sha256"] = _guide_digest(directory)
        hashes = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
        record["fixture_sha256"] = hashlib.sha256(
            json.dumps(hashes, sort_keys=True).encode()
        ).hexdigest()
    if staged:
        record["prompt_sha256"] = hashlib.sha256(prompt).hexdigest()
        if not _matches_staged(record, task_id):
            raise ValueError("unexpected staged input, prompt or documentation")
    if trial is not None:
        _set_trial(record, trial, prompt, fresh=fresh, baseline=baseline)
    (run / "run.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return record


def read_calls(run: Path) -> list[dict[str, Any]]:
    """Return the agent's recorded ``pydiggs`` commands; a line that is not a call is skipped."""
    path = run / CALLS
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_CALLS_BYTES:
        return []
    calls = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            call = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if isinstance(call, dict):
            calls.append(call)
    return calls


def grade(run: Path, seconds: float | None, status: int | None) -> dict[str, Any]:
    """Grade the work folder of one run, write ``result.json`` and return it."""
    record = json.loads((run / "run.json").read_text(encoding="utf-8"))
    task = tasks.TASKS[record["task"]]
    files = {path.name: path.read_bytes() for path in sorted((run / "fixtures").iterdir())}
    verdict = task.grade(files, run / "work")
    calls = read_calls(run)
    result = {
        **record,
        "passed": verdict.passed,
        "reason": verdict.reason,
        "said_version": verdict.said_version,
        "pydiggs_calls": len(calls),
        "usage_errors": sum(1 for call in calls if call.get("usage_error") is True),
        "seconds": seconds,
        "agent_status": status,
    }
    if verdict.triage is not None:
        result["triage"] = verdict.triage
    (run / "result.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


def redact(root: Path, secret: str) -> int:
    """Replace ``secret`` in every file under ``root``; return the number of paths changed.

    An agent can print its own environment, and an uploaded artifact is not masked the way
    a log is. This catches the key as it is, in a file or in a name. It cannot catch a key
    that was encoded or split, so what an agent wrote is uploaded only when asked for.

    Removed unread: a link, anything that is neither a file nor a folder, a file too large
    to search, and a file or folder with the key in its name.
    """
    if len(secret) < MIN_SECRET:
        raise ValueError(f"the secret is shorter than {MIN_SECRET} characters")
    needle, changed = secret.encode(), 0
    # Deepest first, so that removing a folder never leaves a path still to visit.
    for path in sorted(root.rglob("*"), reverse=True):
        named = needle in os.fsencode(path.name)
        if path.is_dir() and not path.is_symlink():
            if named:
                shutil.rmtree(path)
                changed += 1
        elif (
            named
            or path.is_symlink()
            or not path.is_file()
            or path.stat().st_size > MAX_REDACT_BYTES
        ):
            path.unlink()
            changed += 1
        else:
            data = path.read_bytes()
            if needle in data:
                path.write_bytes(data.replace(needle, b"[redacted]"))
                changed += 1
    return changed


def load_results(root: Path) -> list[dict[str, Any]]:
    """Return the result of every run folder in ``root``, in path order.

    Only ``<root>/<run>/run.json`` and ``result.json`` beside it are read: both are written
    here, where an agent cannot write. A run that was prepared and has no result counts as
    a failure, so that a run whose grading stopped is never left out of the total.
    """
    results = []
    for path in sorted(root.glob("*/run.json")):
        record = json.loads(path.read_text(encoding="utf-8"))
        graded = path.with_name("result.json")
        if graded.is_file() and not graded.is_symlink():
            results.append(json.loads(graded.read_text(encoding="utf-8")))
        else:
            results.append(
                {
                    **record,
                    "passed": False,
                    "reason": "the run was not graded",
                    "said_version": False,
                    "pydiggs_calls": 0,
                    "usage_errors": 0,
                    "seconds": None,
                    "agent_status": None,
                }
            )
    return results


PILOT_SEEDS = 3


def complete_comparison(
    results: list[dict[str, Any]],
    *,
    revisions: bool = False,
    retest: bool = False,
    prompts: bool = False,
    staged_task: str | None = None,
    fresh: bool = False,
) -> bool:
    """Require four graded sessions on identical inputs per seed, regardless of score."""
    arms = ("docs", "baseline") if revisions else ("docs", "none")
    if staged_task is not None and (
        revisions
        or retest
        or prompts
        or fresh
        or not all(_matches_staged(row, staged_task) for row in results)
    ):
        return False
    if retest or prompts or fresh:
        matches = _matches_fresh if fresh else _matches_retest
        if sum((revisions, retest, prompts, fresh)) > 1 or not all(matches(row) for row in results):
            return False
        arms = ROUNDS if retest else PROMPTS
        if (prompts or fresh) and any(
            row.get("arm") not in PROMPTS or row.get("prompt_sha256") != _PROMPT_HASHES[row["arm"]]
            for row in results
        ):
            return False
    conditions = {(p, a) for p in ("a", "b") for a in arms}
    if revisions:
        versions = {arm: {r.get("docs_sha256") for r in results if r["arm"] == arm} for arm in arms}
        if versions["docs"] == versions["baseline"] or any(
            len(v) != 1 or not all(v) for v in versions.values()
        ):
            return False
    blocks: dict[str, set[tuple[str, str]]] = defaultdict(set)
    hashes: dict[str, str] = {}
    for row in results:
        seed = row["seed"]
        digest = row.get("fixture_sha256")
        if (
            row["task"] != (staged_task or "triage-folder")
            or row.get("agent_status") != 0
            or not isinstance(row.get("passed"), bool)
            or not digest
            or hashes.setdefault(seed, digest) != digest
        ):
            return False
        blocks[seed].add((row.get("profile", ""), row["arm"]))
    return (
        len(results) == PILOT_SEEDS * len(conditions)
        and len(blocks) == PILOT_SEEDS
        and ((not fresh and staged_task is None) or len(set(hashes.values())) == PILOT_SEEDS)
        and all(block == conditions for block in blocks.values())
    )


def summary(results: list[dict[str, Any]]) -> str:
    """Return a Markdown summary of graded runs: a row a task, then each failure's reason."""
    if not results:
        return "No run was graded.\n"
    by_task: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for result in results:
        profile = f"{result['profile']}, " if "profile" in result else ""
        by_task[f"{result['task']} ({profile}{result['arm']})"].append(result)
    lines = [
        f"pyDIGGS {results[0]['pydiggs']}. A pass means the answer equals what pyDIGGS gives"
        " for the same files.",
        "",
        "| Task | Passed | Named the version | Usage errors | Median seconds |",
        "|---|---|---|---|---|",
    ]
    for name, group in sorted(by_task.items()):
        times = sorted(r["seconds"] for r in group if isinstance(r["seconds"], int | float))
        median = f"{statistics.median(times):.0f}" if times else "not timed"
        lines.append(
            f"| {name} | {sum(r['passed'] for r in group)} of {len(group)}"
            f" | {sum(r['said_version'] for r in group)} of {len(group)}"
            f" | {sum(r['usage_errors'] for r in group)} | {median} |"
        )
    failures = [r for r in results if not r["passed"]]
    if failures:
        lines += ["", "Failures:", ""]
        lines += [f"- {r['task']}, seed `{r['seed']}`: {r['reason']}" for r in failures]
    return "\n".join(lines) + "\n"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n", 1)[0])
    commands = parser.add_subparsers(dest="command", required=True)
    schedule = commands.add_parser("plan", help="draw matched fixture seeds")
    schedule.add_argument("--repeats", type=int, choices=range(1, 21), required=True)
    schedule.add_argument(
        "--arm",
        choices=("docs", "none", "both", "revisions", "retest", "prompts", "fresh"),
        required=True,
    )
    schedule.add_argument("--staged-site", type=Path)
    schedule.add_argument("--compare", action="store_true")
    one = commands.add_parser("prepare", help="create the folder of one run")
    one.add_argument("--task", required=True, choices=sorted(tasks.TASKS))
    one.add_argument("--run", required=True, type=Path)
    one.add_argument("--profile", choices=("default", "a", "b"), default="default")
    one.add_argument("--seed", help="sixteen hexadecimal digits; drawn at random if left out")
    one.add_argument("--trial", choices=(*ROUNDS, *PROMPTS))
    one.add_argument("--staged", action="store_true")
    one.add_argument("--fresh", action="store_true")
    one.add_argument("--baseline", action="store_true")
    one.add_argument("--docs", type=Path, help="a built site, for its llms.txt and llms-full.txt")
    two = commands.add_parser("grade", help="grade the work folder of one run")
    two.add_argument("--run", required=True, type=Path)
    two.add_argument("--seconds", type=float)
    two.add_argument("--status", type=int)
    three = commands.add_parser("redact", help=f"remove the value of {REDACT_VARIABLE} from files")
    three.add_argument("root", type=Path)
    four = commands.add_parser("summary", help="print a Markdown summary of graded runs")
    four.add_argument("root", type=Path)
    four.add_argument("--compare", action="store_true")
    four.add_argument("--retest", action="store_true")
    four.add_argument("--revisions", action="store_true")
    four.add_argument("--prompts", action="store_true")
    four.add_argument("--staged-task", choices=sorted(tasks.TASKS))
    four.add_argument("--fresh", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run a harness command."""
    args = _parser().parse_args(argv)
    if args.command == "plan":
        if args.staged_site is not None:
            _check_staged_site(args.staged_site)
        for session in plan(args.repeats, args.arm, compare=args.compare):
            print(*session)
    elif args.command == "prepare":
        record = prepare(
            args.task,
            args.run,
            args.seed,
            args.docs,
            args.profile,
            baseline=args.baseline,
            trial=args.trial,
            staged=args.staged,
            fresh=args.fresh,
        )
        print(f"{record['task']} seed {record['seed']} arm {record['arm']}")
    elif args.command == "grade":
        result = grade(args.run, args.seconds, args.status)
        print(f"{result['task']}: {'pass' if result['passed'] else 'FAIL'}: {result['reason']}")
    elif args.command == "redact":
        secret = os.environ.get(REDACT_VARIABLE, "")
        if not secret:
            print(f"{REDACT_VARIABLE} is not set; nothing was searched", file=sys.stderr)
            return 1
        print(f"{redact(args.root, secret)} file(s) changed or removed")
    else:
        results = load_results(args.root)
        if (
            args.compare
            or args.revisions
            or args.retest
            or args.prompts
            or args.fresh
            or args.staged_task
        ) and not complete_comparison(
            results,
            revisions=args.revisions,
            retest=args.retest,
            prompts=args.prompts,
            staged_task=args.staged_task,
            fresh=args.fresh,
        ):
            print("Incomplete comparison. Check exit codes, grades and hashes of inputs and docs.")
            print("Incomplete comparison. See result artifacts.", file=sys.stderr)
            return 1
        sys.stdout.write(summary(results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

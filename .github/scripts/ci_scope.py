"""Decide which CI jobs a pull request needs (the `scope` job of ci.yml).

    python3 .github/scripts/ci_scope.py >> "$GITHUB_OUTPUT"

A pull request that changes only documentation (``docs/**/*.md`` and the Markdown files at
the root) or the npm package (``js/``) cannot change the Python package. ci.yml then skips
the jobs that test the package on other Pythons, systems and hosts, and keeps one complete
Linux test run, because tests read the documentation and ``js/``. Anything else, any other
event and any doubt runs every job. ``skips`` names the jobs `all green` may find skipped.

A push to master whose files the merged pull request already passed (``COVERED=yes``, from
``ci_reuse.py``) repeats nothing: ``covered`` is true and every job is skipped. The weekly
run tests everything, so a wrong answer here or a change in the runners still surfaces.

The files come from ``git diff HEAD^1 HEAD``: GitHub checks a pull request out as the merge
of its head into its base, so this is exactly what the run tests. Standard library only.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Iterable, Mapping

#: Jobs of `all green` that ci.yml skips when `package` or `js` is false.
PACKAGE_JOBS = frozenset(
    {"test-os", "core-only", "container-build", "sidecar-frozen", "conformance", "ags4-fuzz"}
)
JS_JOBS = frozenset({"js", "pyodide"})
#: Jobs of `all green` that ci.yml skips only when `covered` is true.
OTHER_JOBS = frozenset({"lint", "test", "build", "docs"})

_DOCS = re.compile(r"docs/.+\.md|[^/]+\.md")


def scope(files: Iterable[str] | None) -> dict[str, bool]:
    """Whether the package and the npm package need testing; None means unknown."""
    changed = None if files is None else list(files)
    if not changed:
        return {"package": True, "js": True}
    rest = [name for name in changed if not _DOCS.fullmatch(name)]
    package = any(not name.startswith("js/") for name in rest)
    # The npm package runs the Python one, so a change to either tests it.
    return {"package": package, "js": bool(rest)}


def changed_files() -> list[str] | None:
    """What the pull request changes, or None when git cannot say."""
    # --no-renames lists both names of a moved file.
    command = ["git", "diff", "--no-renames", "--name-only", "-z", "HEAD^1", "HEAD"]
    done = subprocess.run(command, capture_output=True, text=True, check=False)  # noqa: S603
    if done.returncode:
        print(f"every job runs: {done.stderr.strip()}", file=sys.stderr)
        return None
    return [name for name in done.stdout.split("\0") if name]


def outputs(answer: Mapping[str, bool], *, pull_request: bool, covered: bool = False) -> str:
    """The job outputs, one ``name=value`` a line."""
    skips: set[str] = set() if pull_request else {"docs-impact"}
    if covered:
        answer = {"package": False, "js": False}
        skips |= OTHER_JOBS
    if not answer["package"]:
        skips |= PACKAGE_JOBS
    if not answer["js"]:
        skips |= JS_JOBS
    lines = [f"{name}={str(value).lower()}" for name, value in answer.items()]
    lines.append(f"covered={str(covered).lower()}")
    lines.append(f"skips={json.dumps(sorted(skips))}")
    return "\n".join(lines)


def main() -> None:
    """Print the outputs, on standard error too: standard output goes to a file."""
    event = os.environ.get("GITHUB_EVENT_NAME")
    pull_request = event == "pull_request"
    covered = event == "push" and os.environ.get("COVERED") == "yes"
    answer = scope(changed_files() if pull_request else None)
    text = outputs(answer, pull_request=pull_request, covered=covered)
    print(text)
    print(text, file=sys.stderr)


if __name__ == "__main__":
    main()

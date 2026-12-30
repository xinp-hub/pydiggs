"""CI leaves out only the jobs a pull request cannot affect (.github/scripts/ci_scope.py)."""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / ".github" / "scripts" / "ci_scope.py"
CI = ROOT / ".github" / "workflows" / "ci.yml"

pytestmark = pytest.mark.skipif(not SCRIPT.is_file(), reason=".github/ is not in this tree")


@pytest.fixture(scope="module")
def ci_scope() -> ModuleType:
    spec = importlib.util.spec_from_file_location("pydiggs_ci_scope", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def jobs() -> dict:
    yaml = pytest.importorskip("yaml")
    return yaml.safe_load(CI.read_text(encoding="utf-8"))["jobs"]


@pytest.mark.parametrize(
    ("files", "package", "js"),
    [
        (["docs/usage.md", "README.md", "CHANGELOG.md"], False, False),
        (["docs/a/b.md"], False, False),
        (["js/src/index.ts", "js/README.md"], False, True),
        (["js/package.json", "docs/browser.md"], False, True),
        (["src/pydiggs/cli.py", "docs/usage.md"], True, True),
        (["uv.lock"], True, True),
        ([".github/workflows/ci.yml"], True, True),
        (["docs/examples/mapping/demo.toml"], True, True),
        (["docs/conformance/try/app.mjs"], True, True),
        (["conformance/README.md"], True, True),
        (["tests/test_docs.py"], True, True),
        (["jsx/a.md"], True, True),
        (["docs/usage.md\nx.py"], True, True),
        ([], True, True),
        (None, True, True),
    ],
)
def test_only_docs_and_js_leave_the_package_alone(ci_scope, files, package, js) -> None:
    assert ci_scope.scope(files) == {"package": package, "js": js}


def _outputs(repo: Path, event: str) -> dict[str, str]:
    env = {**os.environ, "GITHUB_EVENT_NAME": event}
    done = subprocess.run(  # noqa: S603
        [sys.executable, str(SCRIPT)], cwd=repo, env=env, capture_output=True, text=True, check=True
    )
    return dict(line.split("=", 1) for line in done.stdout.splitlines())


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_the_diff_is_the_merge_against_its_base(tmp_path: Path) -> None:
    def git(*args: str) -> None:
        identity = [
            "-c",
            "user.name=T",
            "-c",
            "user.email=t@example.org",
            "-c",
            "commit.gpgsign=false",
        ]
        command = ["git", *identity, *args]
        subprocess.run(command, cwd=tmp_path, check=True, capture_output=True)  # noqa: S603

    def commit(name: str) -> None:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(name, encoding="utf-8")
        git("add", ".")
        git("commit", "-m", name)

    git("init", "-b", "master")
    commit("src/a.py")
    # One commit has no first parent to compare with: every job runs.
    assert _outputs(tmp_path, "pull_request")["package"] == "true"
    git("checkout", "-b", "change")
    commit("docs/a.md")
    git("checkout", "master")
    commit("src/b.py")  # the base moved on: not part of the pull request
    git("merge", "--no-ff", "change", "-m", "merge")
    answer = _outputs(tmp_path, "pull_request")
    assert (answer["package"], answer["js"]) == ("false", "false")
    # The same commit pushed to master runs everything.
    answer = _outputs(tmp_path, "push")
    assert (answer["package"], answer["js"]) == ("true", "true")
    assert json.loads(answer["skips"]) == ["docs-impact"]
    # Moving code into docs/ still changes the package.
    git("checkout", "-b", "move")
    git("mv", "src/a.py", "docs/moved.md")
    git("commit", "-m", "move")
    assert _outputs(tmp_path, "pull_request")["package"] == "true"


def test_the_workflow_skips_exactly_the_jobs_the_script_names(ci_scope, jobs) -> None:
    def skipped_by(output: str) -> set[str]:
        condition = f"needs.scope.outputs.{output} == 'true'"
        return {name for name, job in jobs.items() if job.get("if") == condition}

    # mcp-newest is not part of `all green`, so the gate does not need to know it.
    assert skipped_by("package") == ci_scope.PACKAGE_JOBS | {"mcp-newest"}
    assert skipped_by("js") == ci_scope.JS_JOBS
    gate = set(jobs["all-green"]["needs"])
    assert gate >= ci_scope.PACKAGE_JOBS | ci_scope.JS_JOBS | {"scope", "test", "lint", "docs"}
    for name in gate - {"scope"}:
        if "needs.scope" in str(jobs[name]):
            assert jobs[name]["needs"] == "scope", name
    # What reads the documentation always runs. Branch protection requires the test jobs by
    # name, so every leg reports, and exactly one works when the package did not change.
    assert jobs["test"]["strategy"]["matrix"]["python-version"] == ["3.11", "3.12", "3.13", "3.14"]
    # It is the oldest supported Python: the freshness check of the generated pages skips on
    # every other one, and a documentation change needs it (review of #630).
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    oldest = re.search(r'^requires-python = ">=([\d.]+)"$', pyproject, re.M)
    assert oldest is not None
    legs = f"needs.scope.outputs.package == 'true' || matrix.python-version == '{oldest[1]}'"
    assert jobs["test"]["env"]["NEEDED"] == f"${{{{ {legs} }}}}"
    first, *work = jobs["test"]["steps"]
    assert first["if"] == "env.NEEDED != 'true'"
    assert {step.get("if") for step in work} == {"env.NEEDED == 'true'"}
    assert not {"if"} & (jobs["test"].keys() | jobs["docs"].keys() | jobs["build"].keys())


@pytest.mark.skipif(
    sys.platform == "win32" or not (shutil.which("bash") and shutil.which("jq")),
    reason="runs the gate's own shell script, which needs bash and jq",
)
@pytest.mark.parametrize(
    ("results", "skips", "green"),
    [
        ({"scope": "success", "test": "success"}, "[]", True),
        ({"scope": "success", "js": "skipped"}, '["js"]', True),
        ({"scope": "success", "js": "skipped"}, "[]", False),
        ({"scope": "success", "js": "failure"}, '["js"]', False),
        ({"scope": "success", "test": "cancelled"}, "[]", False),
        ({"scope": "failure", "js": "skipped"}, "", False),
    ],
    ids=["all-ran", "left-out", "skipped-for-another-reason", "failed", "cancelled", "no-scope"],
)
def test_the_gate_accepts_only_the_skips_scope_chose(tmp_path, jobs, results, skips, green) -> None:
    (step,) = jobs["all-green"]["steps"]
    assert re.search(r"\$\{\{", step["run"]) is None
    needs = {name: {"result": result, "outputs": {}} for name, result in results.items()}
    env = {**os.environ, "NEEDS": json.dumps(needs), "SKIPS": skips, "RUNNER_TEMP": str(tmp_path)}
    done = subprocess.run(  # noqa: S603
        ["bash", "-c", step["run"]],  # noqa: S607
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert (done.returncode == 0) is green, done.stdout + done.stderr

"""The agent-from-docs test's own parts work, with no agent and no model.

``tools/agent_eval`` gives a coding agent a user's task and grades the result with pyDIGGS.
What an agent does cannot be tested here. What can be is everything around it: that each
task can be solved through the documented command line on any seed (its reference solution
passes), that a plausible wrong answer does not pass, that the documentation folder, the
command recorder and the proxy do what the workflow relies on, and that the workflow never
runs on a pull request.
"""

from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import json
import os
import re
import secrets
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

import pydiggs

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools" / "agent_eval"
WORKFLOW = ROOT / ".github" / "workflows" / "agent-eval.yml"

if not TOOLS.is_dir():  # the sdist ships tests but not tools/; skip before loading it
    pytest.skip("tools/agent_eval is not in this tree", allow_module_level=True)


def _load(name: str) -> ModuleType:
    sys.path.insert(0, str(TOOLS))
    try:
        spec = importlib.util.spec_from_file_location(f"agent_eval_{name}", TOOLS / f"{name}.py")
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.remove(str(TOOLS))


tasks = _load("tasks")
pages = _load("pages")
shim = _load("shim")
proxy = _load("proxy")
run = _load("run")

TASK_IDS = sorted(tasks.TASKS)
#: Fresh on every test run, as in the workflow. A failure names its seed.
SEEDS = [secrets.token_hex(8) for _ in range(2)]


def _work(tmp_path: Path, files: dict[str, bytes]) -> Path:
    work = tmp_path / "work"
    work.mkdir()
    for name, data in files.items():
        (work / name).write_bytes(data)
    return work


# --- Tasks ------------------------------------------------------------------------------


@pytest.mark.parametrize("seed", SEEDS)
@pytest.mark.parametrize("task_id", TASK_IDS)
def test_the_reference_solution_passes_and_the_wrong_one_fails(
    task_id: str, seed: str, tmp_path: Path
) -> None:
    task = tasks.TASKS[task_id]
    files = task.fixture(seed)
    work = _work(tmp_path, files)

    task.reference(work)
    verdict = task.grade(files, work)
    assert verdict.passed, f"{task_id}, seed {seed}: {verdict.reason}"
    assert verdict.said_version

    task.wrong(work)
    verdict = task.grade(files, work)
    assert not verdict.passed, f"{task_id}, seed {seed}: the wrong solution passed"


@pytest.mark.parametrize("task_id", TASK_IDS)
def test_a_seed_always_gives_the_same_files(task_id: str) -> None:
    task = tasks.TASKS[task_id]
    assert task.fixture("5f0c2a9d41b7e386") == task.fixture("5f0c2a9d41b7e386")
    assert task.fixture("5f0c2a9d41b7e386") != task.fixture("0000000000000001")


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        (None, "no answer.json was written"),
        (b"not json", "answer.json is not JSON"),
        (b"[1, 2]", "answer.json is not a JSON object"),
        (b"{}", None),
        (b'{"errors": "none", "losses": 3, "rule_id": ["x"]}', None),
        (b'{"errors": [1], "losses": [null], "rule_id": {"a": 1}}', None),
    ],
    ids=["absent", "not-json", "not-an-object", "empty", "wrong-types", "wrong-items"],
)
@pytest.mark.parametrize("task_id", TASK_IDS)
def test_an_answer_that_cannot_be_used_fails_with_a_reason(
    task_id: str, content: bytes | None, reason: str | None, tmp_path: Path
) -> None:
    task = tasks.TASKS[task_id]
    files = task.fixture("5f0c2a9d41b7e386")
    work = _work(tmp_path, files)
    if content is not None:
        (work / tasks.ANSWER).write_bytes(content)
    verdict = task.grade(files, work)
    assert not verdict.passed
    assert verdict.reason
    if reason is not None:
        assert verdict.reason == reason


def test_an_answer_behind_a_link_or_too_large_is_not_read(tmp_path: Path) -> None:
    task = tasks.TASKS["validate-errors"]
    files = task.fixture("5f0c2a9d41b7e386")
    work = _work(tmp_path, files)
    task.reference(work)
    real = tmp_path / "elsewhere.json"
    (work / tasks.ANSWER).rename(real)
    (work / tasks.ANSWER).symlink_to(real)
    assert task.grade(files, work).reason == "no answer.json was written"

    (work / tasks.ANSWER).unlink()
    (work / tasks.ANSWER).write_bytes(b" " * (tasks.MAX_ANSWER_BYTES + 1))
    assert "larger than" in task.grade(files, work).reason


def test_the_agent_cannot_change_what_it_is_graded_against(tmp_path: Path) -> None:
    # The grader reads its own copy of the files, so emptying the work copy helps nobody.
    task = tasks.TASKS["validate-errors"]
    files = task.fixture("5f0c2a9d41b7e386")
    work = _work(tmp_path, files)
    (work / "delivery.xml").write_bytes(b"<Diggs/>")
    (work / tasks.ANSWER).write_text('{"errors": []}', encoding="utf-8")
    assert not task.grade(files, work).passed


def test_a_converted_file_must_hold_the_data_of_the_file_that_was_given(tmp_path: Path) -> None:
    # The losses are right every time; only the DIGGS file differs.
    task = tasks.TASKS["convert-losses"]
    files = task.fixture("5f0c2a9d41b7e386")
    work = _work(tmp_path, files)
    task.reference(work)
    output = work / "site.xml"
    converted = output.read_text(encoding="utf-8")

    other = tasks.convert.ags4_to_diggs(task.fixture("0000000000000001")["site.ags"]).xml
    depth = re.compile(r'(<totalMeasuredDepth uom="[^"]+">)[^<]+')
    altered = depth.sub(r"\g<1>98.7", converted, count=1)
    assert altered != converted
    for data in (other, altered.encode("utf-8")):
        assert tasks.errors_of(data) == []
        output.write_bytes(data)
        verdict = task.grade(files, work)
        assert not verdict.passed
        assert "does not hold the same data" in verdict.reason

    # Written another way, the same data still passes.
    output.write_text(re.sub(r">\s+<", "><", converted), encoding="utf-8")
    assert task.grade(files, work).passed


def test_the_explanation_must_be_the_text_alone_and_the_prompt_says_so(tmp_path: Path) -> None:
    # In a trial an agent gave the right text in quotation marks, with a remark after it. It
    # had been asked to "quote" it, so the prompt now says what the grader compares.
    task = tasks.TASKS["explain"]
    assert "no quotation marks" in task.prompt
    assert "quote" not in task.prompt
    files = task.fixture("5f0c2a9d41b7e386")
    work = _work(tmp_path, files)
    task.reference(work)
    path = work / tasks.ANSWER
    answer = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({**answer, "meaning": answer["meaning"] + "\n"}), encoding="utf-8")
    assert task.grade(files, work).passed  # space around the text does not matter
    for meaning in (f'"{answer["meaning"]}"', f"{answer['meaning']} (On line 42.)"):
        path.write_text(json.dumps({**answer, "meaning": meaning}), encoding="utf-8")
        assert not task.grade(files, work).passed


def test_pick_depends_on_the_seed_and_the_label_only() -> None:
    assert tasks.pick("ab", "x", 1000) == tasks.pick("ab", "x", 1000)
    assert tasks.pick("ab", "x", 10**9) != tasks.pick("ab", "y", 10**9)
    assert all(0 <= tasks.pick(str(n), "x", 3) < 3 for n in range(50))


def test_the_a0_tasks_are_still_there() -> None:
    # A0's numbers can be repeated only while its three tasks stay as they are.
    assert set(tasks.A0_TASKS) <= set(tasks.TASKS)


def test_no_prompt_names_a_command_an_option_or_a_function() -> None:
    # A prompt is what a user would say. Naming the command would be the answer.
    for task in tasks.TASKS.values():
        assert not re.search(r"pydiggs [a-z]|--[a-z]|pydiggs\.[a-z]|\(\)", task.prompt), task.id


# --- The documentation folder -----------------------------------------------------------

INDEX = """# pyDIGGS

Keep the notices: [Cite and credit](https://example.org/p/latest/credit/)

## Documentation

- [Home](https://example.org/p/latest/)
- [Using pyDIGGS from an AI agent](https://example.org/p/latest/agents/)
- [Cite and credit](https://example.org/p/latest/credit/)
"""
FULL = """# pyDIGGS

<!-- https://example.org/p/latest/ -->

# Home

Welcome.

<!-- https://example.org/p/latest/agents/ -->

# Using pyDIGGS from an AI agent

<!-- not an address -->
Read this.

<!-- https://example.org/p/latest/credit/ -->

# Cite and credit
"""


def test_the_pages_become_files_and_the_index_links_to_them() -> None:
    files = pages.local_pages(INDEX, FULL)
    assert sorted(files) == ["llms.txt", "pages/agents.md", "pages/credit.md", "pages/latest.md"]
    assert files["pages/agents.md"].startswith("# Using pyDIGGS from an AI agent\n")
    assert "<!-- not an address -->" in files["pages/agents.md"]
    assert "example.org" not in files["llms.txt"]
    assert "- [Home](pages/latest.md)" in files["llms.txt"]
    assert files["llms.txt"].count("(pages/credit.md)") == 2


def test_two_pages_never_share_a_file_name() -> None:
    taken: set[str] = set()
    first = pages.page_name("https://example.org/a/model/", taken)
    second = pages.page_name("https://example.org/b/model/", {first})
    assert (first, second) == ("model.md", "model-2.md")
    assert pages.page_name("https://example.org/", set()) == "index.md"
    assert pages.page_name("https://example.org/a/../../etc/passwd", set()) == "passwd.md"


def test_a_full_text_with_no_page_is_refused() -> None:
    with pytest.raises(ValueError, match="holds no page"):
        pages.local_pages(INDEX, "# pyDIGGS\n")


# --- The command recorder ---------------------------------------------------------------


def _shim(log: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603  # our own interpreter and our own script
        [sys.executable, str(TOOLS / "shim.py"), *arguments],
        capture_output=True,
        text=True,
        check=False,
        env={"PATH": "", shim.LOG_VARIABLE: str(log), "PYTHONPATH": str(ROOT / "src")},
    )


def test_the_recorder_passes_a_call_through_and_records_it(tmp_path: Path) -> None:
    log = tmp_path / "calls.jsonl"
    done = _shim(log, "--version")
    assert done.returncode == 0
    assert pydiggs.__version__ in done.stdout

    done = _shim(log, "explain", "schema.x")  # the command docs/model.md once named
    assert done.returncode == 2
    assert done.stderr.startswith("usage:")

    calls = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert [(c["arguments"], c["status"], c["usage_error"]) for c in calls] == [
        (["--version"], 0, False),
        (["explain", "schema.x"], 2, True),
    ]


def test_a_file_that_cannot_be_read_is_not_a_usage_error(tmp_path: Path) -> None:
    log = tmp_path / "calls.jsonl"
    done = _shim(log, "validate", str(tmp_path / "absent.xml"))
    assert done.returncode == 2
    assert json.loads(log.read_text(encoding="utf-8"))["usage_error"] is False


def test_a_call_is_not_failed_because_it_could_not_be_recorded(tmp_path: Path) -> None:
    assert _shim(tmp_path / "no-such-folder" / "calls.jsonl", "--version").returncode == 0


# --- The proxy --------------------------------------------------------------------------

HOSTS = frozenset({"api.example.com"})
PORTS = frozenset({443})


@pytest.mark.parametrize(
    ("host", "port", "expected"),
    [
        ("api.example.com", 443, True),
        ("API.Example.com.", 443, True),
        ("api.example.com", 80, False),
        ("example.com", 443, False),
        ("evil-api.example.com", 443, False),
        ("api.example.com.evil.net", 443, False),
        ("", 443, False),
    ],
)
def test_only_a_listed_host_on_an_allowed_port_is_allowed(
    host: str, port: int, expected: bool
) -> None:
    assert proxy.allowed(host, port, HOSTS, PORTS) is expected


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        (b"CONNECT api.example.com:443 HTTP/1.1\r\n", ("api.example.com", 443)),
        (b"CONNECT [::1]:443 HTTP/1.1\r\n", ("::1", 443)),
        (b"GET http://api.example.com/ HTTP/1.1\r\n", None),
        (b"CONNECT api.example.com HTTP/1.1\r\n", None),
        (b"CONNECT api.example.com:https HTTP/1.1\r\n", None),
        (b"CONNECT api.example.com:443 SPDY/3\r\n", None),
        (b"CONNECT a:443 b:443 HTTP/1.1\r\n", None),
        (b"CONNECT api.example.com:\xb2 HTTP/1.1\r\n", None),  # a digit that int() refuses
        (b"", None),
    ],
)
def test_only_a_connect_request_names_a_target(
    line: bytes, expected: tuple[str, int] | None
) -> None:
    assert proxy.target_of(line) == expected


def test_the_proxy_opens_a_tunnel_to_a_listed_host_and_refuses_any_other() -> None:
    async def scenario() -> tuple[int | None, int | None, int | None, bytes]:
        async def echo(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            writer.write((await reader.read(100)).upper())
            await writer.drain()
            writer.close()

        upstream = await asyncio.start_server(echo, "127.0.0.1", 0)
        port = upstream.sockets[0].getsockname()[1]
        server = await proxy.start(frozenset({"127.0.0.1"}), frozenset({port}), "127.0.0.1", 0)
        address = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        async with upstream, server:
            listed = await asyncio.to_thread(proxy.connect_through, address, "127.0.0.1", port)
            other_host = await asyncio.to_thread(proxy.connect_through, address, "localhost", port)
            other_port = await asyncio.to_thread(proxy.connect_through, address, "127.0.0.1", 9)

            reader, writer = await asyncio.open_connection(*server.sockets[0].getsockname()[:2])
            writer.write(f"CONNECT 127.0.0.1:{port} HTTP/1.1\r\n\r\n".encode())
            assert (await reader.readline()).startswith(b"HTTP/1.1 200")
            await reader.readline()
            writer.write(b"through")
            await writer.drain()
            echoed = await reader.read(100)
            writer.close()
        return listed, other_host, other_port, echoed

    assert asyncio.run(scenario()) == (200, 403, 403, b"THROUGH")


def test_the_check_fails_when_a_name_outside_can_be_looked_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(proxy, "reaches_directly", lambda _host, _port=443: False)
    monkeypatch.setattr(proxy, "connect_through", lambda _p, host: 200 if host == "ok" else 403)
    monkeypatch.setattr(proxy, "resolves", lambda _host: False)
    assert proxy.check("http://proxy:8080", "ok") == []
    assert proxy.main(["control"]) == 1  # nothing answers anywhere: the check proves nothing

    monkeypatch.setattr(proxy, "resolves", lambda _host: True)
    assert proxy.check("http://proxy:8080", "ok") == [
        "the name example.com was looked up from the agent's network"
    ]

    monkeypatch.setattr(proxy, "resolves", lambda _host: False)
    monkeypatch.setattr(proxy, "reaches_directly", lambda host, _port=443: host[0].isdigit())
    assert proxy.main(["control"]) == 0
    assert proxy.check("http://proxy:8080", "ok") == [
        "the public address 1.1.1.1 was reached without the proxy",
        "the public address 8.8.8.8 was reached without the proxy",
        "the public address 2606:4700:4700::1111 was reached without the proxy",
        "the metadata address 169.254.169.254 was reached",
        "the metadata address 168.63.129.16 was reached",
    ]


# --- A run ------------------------------------------------------------------------------


def _site(tmp_path: Path) -> Path:
    site = tmp_path / "site"
    site.mkdir()
    (site / "llms.txt").write_text(INDEX, encoding="utf-8")
    (site / "llms-full.txt").write_text(FULL, encoding="utf-8")
    return site


def test_a_run_is_prepared_graded_and_summarised(tmp_path: Path) -> None:
    folder = tmp_path / "runs" / "explain-1"
    record = run.prepare("explain", folder, "5f0c2a9d41b7e386", _site(tmp_path))
    assert record == {
        "task": "explain",
        "seed": "5f0c2a9d41b7e386",
        "arm": "docs",
        "pydiggs": pydiggs.__version__,
    }
    assert (folder / "work" / "pydiggs-docs" / "llms.txt").is_file()
    assert (folder / "work" / "delivery.xml").read_bytes() == (
        folder / "fixtures" / "delivery.xml"
    ).read_bytes()
    prompt = (folder / "prompt.txt").read_text(encoding="utf-8")
    assert "pydiggs-docs/llms.txt" in prompt
    assert "no access to the internet" in prompt

    tasks.TASKS["explain"].reference(folder / "work")
    (folder / "calls" / "pydiggs.jsonl").write_text(
        '{"arguments": ["explain"], "status": 2, "usage_error": true}\nnot json\n[1]\n'
        '{"arguments": ["validate"], "status": 1, "usage_error": false}\n',
        encoding="utf-8",
    )
    result = run.grade(folder, 84.0, 0)
    assert (result["passed"], result["said_version"]) == (True, True)
    assert (result["pydiggs_calls"], result["usage_errors"]) == (2, 1)
    assert json.loads((folder / "result.json").read_text(encoding="utf-8")) == result

    other = tmp_path / "runs" / "explain-2"
    run.prepare("explain", other, None, None)
    assert "pydiggs-docs" not in (other / "prompt.txt").read_text(encoding="utf-8")
    failed = run.grade(other, None, 124)
    assert (failed["passed"], failed["arm"], failed["seconds"]) == (False, "none", None)

    # A result the agent wrote in its own folders is not a result.
    made_up = json.dumps({**result, "said_version": 50, "reason": "<b>made up</b>"})
    (folder / "work" / "result.json").write_text(made_up, encoding="utf-8")
    (folder / "calls" / "result.json").write_text(made_up, encoding="utf-8")
    # A run that was prepared and never graded counts as a failure.
    third = run.prepare("explain", tmp_path / "runs" / "explain-3", "00000000000000aa", None)
    results = run.load_results(tmp_path / "runs")
    assert [(r["seed"], r["passed"], r["reason"]) for r in results] == [
        (result["seed"], True, result["reason"]),
        (failed["seed"], False, "no answer.json was written"),
        (third["seed"], False, "the run was not graded"),
    ]
    (tmp_path / "runs" / "explain-3" / "run.json").unlink()

    text = run.summary(run.load_results(tmp_path / "runs"))
    assert "| explain (docs) | 1 of 1 | 1 of 1 | 1 | 84 |" in text
    assert "| explain (none) | 0 of 1 | 0 of 1 | 0 | not timed |" in text
    assert f"- explain, seed `{failed['seed']}`: no answer.json was written" in text
    assert run.summary([]) == "No run was graded.\n"


def test_the_median_of_an_even_number_of_runs_is_between_the_middle_two() -> None:
    result = {
        "task": "explain",
        "arm": "docs",
        "pydiggs": "0",
        "seed": "0",
        "passed": True,
        "said_version": True,
        "usage_errors": 0,
    }
    text = run.summary([{**result, "seconds": seconds} for seconds in (8.0, 2.0)])
    assert "| explain (docs) | 2 of 2 | 2 of 2 | 0 | 5 |" in text


def test_a_record_of_calls_that_cannot_be_trusted_is_not_read(tmp_path: Path) -> None:
    (tmp_path / "calls").mkdir()
    log = tmp_path / "calls" / "pydiggs.jsonl"
    log.write_text("[" * 200_000 + '\n{"usage_error": true}\n', encoding="utf-8")
    assert run.read_calls(tmp_path) == [{"usage_error": True}]

    with log.open("wb") as handle:
        handle.truncate(run.MAX_CALLS_BYTES + 1)
    assert run.read_calls(tmp_path) == []

    log.unlink()
    log.symlink_to(tmp_path / "elsewhere")
    assert run.read_calls(tmp_path) == []


def test_the_key_is_removed_from_every_file_that_is_kept(tmp_path: Path) -> None:
    secret = "made-up-" * 4  # plainly not a key, so that no scanner takes it for one
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "transcript.txt").write_text(f"KEY={secret}\n{secret}", encoding="utf-8")
    (tmp_path / "a" / "clean.txt").write_text("nothing here", encoding="utf-8")
    (tmp_path / "a" / "binary").write_bytes(b"\x00\xff" + secret.encode() + b"\x00")
    (tmp_path / "a" / "link").symlink_to(tmp_path / "a" / "clean.txt")

    (tmp_path / "a" / f"named-{secret}.txt").write_text("clean", encoding="utf-8")
    (tmp_path / "a" / f"folder-{secret}").mkdir()
    (tmp_path / "a" / f"folder-{secret}" / "inside.txt").write_text("clean", encoding="utf-8")
    expected = 5
    if hasattr(os, "mkfifo"):  # not on Windows
        os.mkfifo(tmp_path / "a" / "pipe")  # reading one would wait for ever
        expected += 1

    assert run.redact(tmp_path, secret) == expected
    assert sorted(p.name for p in (tmp_path / "a").iterdir()) == [
        "binary",
        "clean.txt",
        "transcript.txt",
    ]
    for path in (tmp_path / "a").iterdir():
        assert secret.encode() not in path.read_bytes()
    assert (tmp_path / "a" / "transcript.txt").read_text(encoding="utf-8") == (
        "KEY=[redacted]\n[redacted]"
    )
    with pytest.raises(ValueError, match="shorter than"):
        run.redact(tmp_path, "short")


# --- The workflow -----------------------------------------------------------------------


def test_the_workflow_is_started_by_hand_only() -> None:
    # Never by a pull request, whose documentation is text from anywhere, and on no schedule:
    # each run is spent on purpose (the owner's choice, 2026-12-16).
    text = WORKFLOW.read_text(encoding="utf-8")
    trigger = text[text.index("\non:\n") : text.index("\npermissions:\n")]
    assert re.findall(r"^  (\w+):", trigger, re.MULTILINE) == ["workflow_dispatch"]
    assert "pull_request" not in trigger
    assert "workflow_run" not in trigger


def test_the_workflow_can_only_read_the_repository() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    assert re.findall(r"^permissions:\n((?:  .+\n)+)", text, re.MULTILINE) == ["  contents: read\n"]
    assert text.count("permissions:") == 1
    assert "persist-credentials: false" in text


def test_the_key_reaches_two_steps_and_no_command_line() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    steps = re.split(r"\n      - ", text)
    with_key = [s.splitlines()[0] for s in steps if "secrets.AGENT_EVAL_API_KEY }}" in s]
    assert with_key == [
        "name: Give the task to the agent",
        "name: Remove the key from what is kept",
    ]
    # In a script the key is only ever a variable; `${{ secrets... }}` is never pasted in.
    for step in steps:
        script = step.split("        run: |", 1)[-1] if "        run: |" in step else ""
        assert "secrets." not in script


def test_the_agent_gets_no_privilege_and_its_work_is_kept_only_when_asked() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    for option in (
        "--cap-drop ALL",
        "--security-opt no-new-privileges",
        "--network agent-eval-inside",
    ):
        assert option in text
    # Two uploads: the files written outside the agent's reach, and, on request, the rest.
    uploads = [
        s for s in re.split(r"\n      - ", text) if s.startswith("uses: actions/upload-artifact@")
    ]
    assert len(uploads) == 2
    assert "runs/*/run.json\n            runs/*/result.json\n" in uploads[0]
    assert "inputs.keep_work" not in uploads[0]
    assert "inputs.keep_work" in uploads[1]
    assert "path: runs/\n" in uploads[1]


@pytest.mark.parametrize("stage", ["prepare", "grade"])
def test_read_results_has_frames_on_the_runner(stage: str) -> None:
    # Both fixture generation and grading use frames. The agent has its own image.
    text = WORKFLOW.read_text(encoding="utf-8")
    assert f"uv run --extra frames python tools/agent_eval/run.py {stage} " in text


def test_the_workflow_can_repeat_read_results_alone() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    choice = text.split("      tasks:", 1)[1].split("      arm:", 1)[0]
    assert re.search(r"options: \[[^\]]*\bread-results\b", choice)
    assert "default: all" in choice
    assert re.search(r"""inputs\.tasks == 'read-results'\s+&&\s+'\["read-results"\]'""", text)


def test_the_workflow_runs_every_task_and_the_trial_s_three() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    lists = [json.loads(found) for found in re.findall(r"'(\[[^']+\])'", text)]
    assert len(lists) == 5
    lists.remove(["triage-folder"])
    lists.remove(["read-results"])
    a0, remaining, every = lists
    assert "inputs.tasks == 'a0' || inputs.tasks == 'stage-1'" in text
    assert re.search(r"inputs.tasks == 'stage-2'\s+&&\s+'" + re.escape(json.dumps(remaining)), text)
    assert "docs+=(--staged)" in text
    assert 'options=(--compare --staged-task "$TASK")' in text
    assert a0 + remaining == every
    assert len(remaining) == 9
    assert a0 == list(tasks.A0_TASKS)
    assert sorted(every) == TASK_IDS
    assert every[: len(a0)] == a0


def test_matched_plan_shares_inputs_but_isolates_work(tmp_path: Path) -> None:
    site = _site(tmp_path)
    plan = run.plan(3, "both", compare=True)
    assert len(plan) == 12
    assert len({seed for _, _, _, seed in plan}) == 3
    for i in range(1, 4):
        group = [(profile, arm, seed) for j, profile, arm, seed in plan if i == j]
        assert len({seed for _, _, seed in group}) == 1
        assert {(p, a) for p, a, _ in group} == {
            (p, a) for p in ("a", "b") for a in ("docs", "none")
        }
    inputs = []
    for i, profile, arm, seed in plan[:4]:
        folder = tmp_path / f"{profile}-{arm}-{i}"
        record = run.prepare(
            "triage-folder", folder, seed, site if arm == "docs" else None, profile
        )
        assert record["profile"] == profile
        assert record["arm"] == arm
        inputs.append({p.name: p.read_bytes() for p in (folder / "work").glob("*.xml")})
        assert not (folder / "work" / "answer.json").exists()
        (folder / "work" / "answer.json").write_text("{}")
    assert len(inputs[0]) == 3 and all(files == inputs[0] for files in inputs)
    assert len(run.plan(1, "docs", compare=False)) == 1
    normal = run.plan(1, "both", compare=False)
    assert len(normal) == 2 and normal[0][-1] == normal[1][-1]


@pytest.mark.parametrize("seed", ["18289cf8dfb7cde6", "8bd1070370ad694a"])
def test_triage_counts_do_not_disclose_answers_or_change_grades(tmp_path: Path, seed: str) -> None:
    folder = tmp_path / "runs" / "trial"
    run.prepare("triage-folder", folder, seed, None, "a")
    work = folder / "work"
    tasks.TRIAGE_FOLDER.reference(work)
    path = work / "answer.json"
    rows = json.loads(path.read_text())["files"]
    good = run.grade(folder, 1, 0)
    assert good["passed"] and good["triage"]["exact_names"] == 3
    assert good["triage"]["wrong_verdicts"] == 0
    rows[0]["name"] = "private-path/" + rows[0]["name"]
    rows[1]["verdict"] = "private-answer"
    rows[2].pop("name")
    path.write_text(json.dumps({"files": rows}))
    result = run.grade(folder, 1, 0)
    assert not result["passed"] and "3 missing, 3" in result["reason"]
    assert result["triage"] == {
        "missing_keys": 1,
        "exact_names": 1,
        "path_only": 1,
        "recognized_verdicts": 2,
        "wrong_verdicts": 1,
        "processing_status": 0,
        "case_only": 0,
        "separator_variant": 0,
        "other_verdict": 1,
        "absent_or_invalid": 0,
    }
    assert "private" not in json.dumps(result)
    assert "triage-folder (a, none)" in run.summary([result])
    assert "private" not in run.summary([result])
    path.write_text('{"files":[null]}')
    malformed = run.grade(folder, 1, 0)
    assert not malformed["passed"] and "triage" not in malformed


def test_comparison_uses_only_protected_commands() -> None:
    text = WORKFLOW.read_text()
    assert "vars.AGENT_EVAL_COMMAND_A" in text and "vars.AGENT_EVAL_COMMAND_B" in text
    assert '--seed "$seed"' in text and '--profile "$profile"' in text
    assert "inputs.command" not in text
    assert "triage-folder" in text.split("      tasks:", 1)[1].split("      arm:", 1)[0]


def test_comparison_separates_wrong_answers_from_incomplete_runs() -> None:
    rows = [
        {
            "task": "triage-folder",
            "profile": p,
            "arm": a,
            "seed": str(i),
            "passed": False,
            "agent_status": 0,
            "fixture_sha256": str(i),
        }
        for i in range(3)
        for p in ("a", "b")
        for a in ("none", "docs")
    ]
    assert run.complete_comparison(rows)
    assert not run.complete_comparison(rows[1:])
    assert not run.complete_comparison([*rows[1:], rows[1]])
    for fault in ({"agent_status": None}, {"agent_status": 74}, {"fixture_sha256": "changed"}):
        assert not run.complete_comparison([{**rows[0], **fault}, *rows[1:]])


def test_triage_diagnostics_scan_submitted_rows_once(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0
    original = tasks._text

    def count(value: object) -> str:
        nonlocal calls
        calls += 1
        return str(original(value))

    monkeypatch.setattr(tasks, "_text", count)
    for n in (100, 200):
        calls = 0
        result = tasks._triage_counts({}, {"files": [{"name": "x", "verdict": "valid"}] * n})
        assert result["recognized_verdicts"] == n
        assert calls == 2 * n


def test_revisions_share_prompt_and_inputs_but_change_pages(tmp_path: Path) -> None:
    site = _site(tmp_path)
    old = tmp_path / "baseline"
    old.mkdir()
    (old / "llms.txt").write_text(INDEX, encoding="utf-8")
    (old / "llms-full.txt").write_text(FULL + "\nPrior text", encoding="utf-8")
    plan = run.plan(3, "revisions", compare=True)
    assert len(plan) == 12
    results = []
    prompts = set()
    for i, profile, arm, seed in plan:
        folder = tmp_path / f"{profile}-{arm}-{i}"
        record = run.prepare(
            "triage-folder",
            folder,
            seed,
            old if arm == "baseline" else site,
            profile,
            baseline=arm == "baseline",
        )
        assert record["arm"] == arm
        prompts.add((folder / "prompt.txt").read_bytes())
        results.append({**record, "agent_status": 0, "passed": False})
    assert len(prompts) == 1
    assert {row["arm"] for row in results} == {"docs", "baseline"}
    assert run.complete_comparison(results, revisions=True)
    assert not run.complete_comparison(results)
    changed = [{**results[0], "docs_sha256": "changed"}, *results[1:]]
    assert not run.complete_comparison(changed, revisions=True)
    missing = [{**row, "docs_sha256": None} for row in results]
    assert not run.complete_comparison(missing, revisions=True)
    with pytest.raises(ValueError, match="three seeds"):
        run.plan(1, "revisions", compare=True)
    with pytest.raises(ValueError, match="two profiles"):
        run.plan(3, "revisions", compare=False)
    identical = [{**r, "docs_sha256": results[0]["docs_sha256"]} for r in results]
    assert not run.complete_comparison(identical, revisions=True)


def test_revision_pilot_is_bounded_and_pins_only_documentation() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "options: [docs, none, both, revisions, retest, prompts, fresh]" in text
    assert (
        '( "$ARM" == revisions || "$ARM" == retest || "$ARM" == prompts || "$ARM" == fresh ) && "$COMPARE" != true'
        in text
    )
    assert "ee9be91b652e226478db57664008815fa4fa0c80" in text
    assert "docs/agents.md docs/findings.md" in text
    assert "docs=(--docs baseline-site --baseline)" in text
    assert "options=(--compare --revisions)" in text


def test_verdict_diagnostics_partition_rows_without_changing_scores(tmp_path: Path) -> None:
    values = [
        "valid",
        "not-diggs",
        "unreadable",
        "checked",
        "CHECKED",
        "Not-Valid",
        "VALID_WITH_WARNINGS",
        "not valid",
        "private-answer",
        None,
        ["valid"],
        "",
    ]
    rows = [{"name": "private-name", "verdict": v} for v in values]
    answer = {"files": [*rows, {"name": "private-name"}]}
    counts = tasks._triage_counts({}, answer)
    assert counts["recognized_verdicts"] == 3
    assert counts["processing_status"] == 2
    assert counts["case_only"] == 1
    assert counts["separator_variant"] == 2
    assert counts["other_verdict"] == 1
    assert counts["absent_or_invalid"] == 4
    assert "private" not in json.dumps(counts)
    files = tasks.TRIAGE_FOLDER.fixture("5ef5a066e7413c59")
    for v in ("checked", "NOT-VALID", "Not Valid", "not_valid", "private-answer"):
        wrong = {"files": [{"name": n, "verdict": v} for n in files]}
        assert not tasks.TRIAGE_FOLDER.check(files, tmp_path, wrong)[0]


def test_retest_pairs_identical_pilot_inputs_twice() -> None:
    plan = run.plan(3, "retest", compare=True)
    assert len(plan) == len(set(plan)) == 12
    assert {seed for _, _, _, seed in plan} == {
        "5ef5a066e7413c59",
        "8e0bea393b72c710",
        "b2243aca232c7ca9",
    }
    records = [
        {
            "task": "triage-folder",
            "profile": profile,
            "arm": arm,
            "seed": seed,
            "fixture_sha256": run.RETEST_FIXTURES[seed],
            "docs_sha256": run.RETEST_DOCS,
            "agent_status": 0,
            "passed": False,
        }
        for _, profile, arm, seed in plan
    ]
    assert run.complete_comparison(records, retest=True)
    assert not run.complete_comparison(records)
    assert not run.complete_comparison([records[1], *records[1:]], retest=True)
    for field in ("docs_sha256", "fixture_sha256", "seed"):
        assert not run.complete_comparison([{**r, field: "changed"} for r in records], retest=True)
    for repeats, compare in [(1, True), (3, False)]:
        with pytest.raises(ValueError):
            run.plan(repeats, "retest", compare=compare)


def test_retest_refuses_changed_pages_before_agent_start(tmp_path: Path, monkeypatch) -> None:
    seed = next(iter(run.RETEST_FIXTURES))
    site = _site(tmp_path)
    with pytest.raises(ValueError, match="fixture or documentation"):
        run.prepare("triage-folder", tmp_path / "wrong", seed, site, "a", trial="first")
    assert not (tmp_path / "wrong" / "run.json").exists()
    record = run.prepare("triage-folder", tmp_path / "control", seed, site, "a")
    monkeypatch.setattr(run, "RETEST_DOCS", record["docs_sha256"])
    for label in ("first", "second"):
        folder = tmp_path / label
        meta = run.prepare("triage-folder", folder, seed, site, "a", trial=label)
        assert meta == {**record, "arm": label}
        assert (folder / "prompt.txt").read_bytes() == (
            tmp_path / "control" / "prompt.txt"
        ).read_bytes()
    monkeypatch.setitem(run.RETEST_FIXTURES, seed, "changed")
    with pytest.raises(ValueError, match="fixture or documentation"):
        run.prepare("triage-folder", tmp_path / "changed", seed, site, "a", trial="second")


def test_retest_uses_the_same_protected_limits() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    assert 'docs=(--docs site --trial "$arm")' in text
    assert "options=(--compare --retest)" in text
    assert '"$TASKS" != triage-folder' in text
    assert '"$REPEATS" != 3 || "$KEEP_WORK" != false' in text


def test_prompt_pilot_pairs_each_seed_and_model() -> None:
    plan = run.plan(3, "prompts", compare=True)
    assert len(plan) == 12
    assert {seed for _, _, _, seed in plan} == set(run.RETEST_FIXTURES)
    for start in range(0, 12, 4):
        block = plan[start : start + 4]
        assert len({(i, seed) for i, _, _, seed in block}) == 1
        assert {(p, arm) for _, p, arm, _ in block} == {
            (p, arm) for p in ("a", "b") for arm in ("original", "explicit")
        }
    for repeats, compare in [(2, True), (4, True), (3, False)]:
        with pytest.raises(ValueError, match="two profiles and three inputs"):
            run.plan(repeats, "prompts", compare=compare)


def test_prompt_pilot_changes_only_vocabulary_and_checks_hashes(
    tmp_path: Path, monkeypatch
) -> None:
    seed = next(iter(run.RETEST_FIXTURES))
    site = _site(tmp_path)
    control = tmp_path / "control"
    base = run.prepare("triage-folder", control, seed, site, "a")
    with pytest.raises(ValueError, match="fixture or documentation"):
        run.prepare("triage-folder", tmp_path / "wrong", seed, site, "a", trial="explicit")
    monkeypatch.setattr(run, "RETEST_DOCS", base["docs_sha256"])
    records = []
    for i, profile, arm, seed in run.plan(3, "prompts", compare=True):
        folder = tmp_path / f"{i}-{profile}-{arm}"
        meta = run.prepare("triage-folder", folder, seed, site, profile, trial=arm)
        prompt = (folder / "prompt.txt").read_text(encoding="utf-8")
        assert meta["prompt_sha256"] == hashlib.sha256(prompt.encode()).hexdigest()
        assert meta["arm"] == arm
        expected = (control / "prompt.txt").read_text(encoding="utf-8")
        if arm == "explicit":
            task = tasks.TRIAGE_FOLDER.prompt
            extra = (
                "\n\nUse exactly one of these pyDIGGS verdicts for each file: valid, valid-with-warnings,"
                " not-valid, partly-checked, not-diggs, unreadable."
            )
            expected = expected.replace(task, task + extra, 1)
        assert prompt == expected
        records.append({**meta, "passed": False, "agent_status": 0})
    assert run.complete_comparison(records, prompts=True)
    assert not run.complete_comparison(records, retest=True)
    assert not run.complete_comparison(records[:-1], prompts=True)
    hashes = {r["arm"]: r["prompt_sha256"] for r in records}
    assert len(set(hashes.values())) == 2
    swapped = [
        {**r, "prompt_sha256": hashes["explicit" if r["arm"] == "original" else "original"]}
        for r in records
    ]
    assert not run.complete_comparison(swapped, prompts=True)
    for field in ("prompt_sha256", "docs_sha256", "fixture_sha256"):
        changed = [{**records[0], field: "changed"}, *records[1:]]
        assert not run.complete_comparison(changed, prompts=True)


def test_prompt_drift_stops_preparation(tmp_path: Path, monkeypatch) -> None:
    seed = next(iter(run.RETEST_FIXTURES))
    site = _site(tmp_path)
    base = run.prepare("triage-folder", tmp_path / "control", seed, site, "a")
    monkeypatch.setattr(run, "RETEST_DOCS", base["docs_sha256"])
    monkeypatch.setattr(run, "_VOCABULARY", run._VOCABULARY + "!")
    folder = tmp_path / "changed"
    with pytest.raises(ValueError, match="unexpected triage prompt"):
        run.prepare("triage-folder", folder, seed, site, "a", trial="explicit")
    assert not (folder / "run.json").exists()


def test_prompt_pilot_uses_protected_workflow() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    assert '"$ARM" != prompts' in text
    assert 'original|explicit) docs=(--docs site --trial "$arm")' in text
    assert "options=(--compare --prompts)" in text


def test_fresh_pilot_matches_three_new_inputs(monkeypatch) -> None:
    seeds = [f"{i:016x}" for i in range(3)]
    draws = iter(seeds)
    monkeypatch.setattr(secrets, "token_hex", lambda n: next(draws))
    plan = run.plan(3, "fresh", compare=True)
    assert len(plan) == 12
    assert {(p, arm, seed) for _, p, arm, seed in plan} == {
        (p, arm, seed) for seed in seeds for p in ("a", "b") for arm in ("original", "explicit")
    }
    for repeats, compare in [(2, True), (4, True), (3, False)]:
        with pytest.raises(ValueError, match="three"):
            run.plan(repeats, "fresh", compare=compare)

    for collision in (seeds[0], next(iter(run.RETEST_FIXTURES))):
        draws = iter([*seeds[:2], collision])
        with pytest.raises(ValueError, match="distinct new seeds"):
            run.plan(3, "fresh", compare=True)


def test_fresh_pilot_rejects_reused_inputs_and_drift(tmp_path: Path, monkeypatch) -> None:
    site = _site(tmp_path)
    old_seed, old_hash = next(iter(run.RETEST_FIXTURES.items()))
    seeds = [f"{i:016x}" for i in range(3)]
    base = run.prepare("triage-folder", tmp_path / "control", seeds[0], site, "a")
    with pytest.raises(ValueError, match="documentation"):
        run.prepare(
            "triage-folder", tmp_path / "wrong", seeds[0], site, "a", trial="explicit", fresh=True
        )
    monkeypatch.setattr(run, "FRESH_DOCS", base["docs_sha256"])
    with pytest.raises(ValueError, match="fixture"):
        run.prepare(
            "triage-folder", tmp_path / "old", old_seed, site, "a", trial="original", fresh=True
        )
    with monkeypatch.context() as patch:
        patch.setitem(run.RETEST_FIXTURES, old_seed, base["fixture_sha256"])
        with pytest.raises(ValueError, match="fixture"):
            run.prepare(
                "triage-folder",
                tmp_path / "reused",
                seeds[0],
                site,
                "a",
                trial="explicit",
                fresh=True,
            )
    records = []
    for seed in seeds:
        for arm in ("original", "explicit"):
            folder = tmp_path / f"{seed}-{arm}"
            meta = run.prepare("triage-folder", folder, seed, site, "a", trial=arm, fresh=True)
            assert (
                meta["prompt_sha256"]
                == hashlib.sha256((folder / "prompt.txt").read_bytes()).hexdigest()
            )
            records.extend(
                {**meta, "profile": profile, "passed": False, "agent_status": 0}
                for profile in ("a", "b")
            )
    assert run.complete_comparison(records, fresh=True)
    assert not run.complete_comparison(records, prompts=True)
    assert not run.complete_comparison([records[1], *records[1:]], fresh=True)
    for field, value in (
        ("seed", old_seed),
        ("fixture_sha256", old_hash),
        ("fixture_sha256", records[-1]["fixture_sha256"]),
        ("docs_sha256", run.RETEST_DOCS),
        ("prompt_sha256", "changed"),
    ):
        changed = [{**r, field: value} if r["seed"] == seeds[0] else r for r in records]
        assert not run.complete_comparison(changed, fresh=True), field


def test_fresh_pilot_requires_protected_comparison() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    assert '"$ARM" != fresh' in text
    assert "options=(--compare --fresh)" in text
    assert "docs+=(--fresh)" in text
    assert "revisions|retest|prompts)" in text
    assert "be822b415d4a3d13a84d4cbf0ed6d680645d7ca9" in text


@pytest.mark.skipif(os.name == "nt", reason="The workflow uses Bash on an Ubuntu runner")
def test_staged_dispatch_checks_settings_before_paid_work() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    choices = text.split("      tasks:", 1)[1].split("      arm:", 1)[0]
    step = text.split("- name: Check the settings", 1)[1].split("\n      - ", 1)[0]
    script = step.split("run: |", 1)[1]

    def accepts(group: str, **changes: str) -> bool:
        env = {
            "TASKS": group,
            "ARM": "both",
            "COMPARE": "true",
            "REPEATS": "3",
            "KEEP_WORK": "false",
            "COMMAND": "default",
            "COMMAND_A": "one",
            "COMMAND_B": "two",
            "KEY_ENV": "TEST_KEY",
            "HAS_KEY": "true",
            "HOSTS": "example.invalid",
            **changes,
        }
        result = subprocess.run(  # noqa: S603 - fixed workflow script and synthetic environment
            ["/bin/bash", "-eo", "pipefail", "-c", script],
            env=env,
            capture_output=True,
            check=False,
        )
        return result.returncode == 0

    for stage in ("stage-1", "stage-2"):
        assert stage in choices
        assert accepts(stage)
        for change in (
            {"COMPARE": "false"},
            {"KEEP_WORK": "true"},
            {"REPEATS": "4"},
            {"ARM": "docs"},
            {"ARM": "fresh"},
            {"COMMAND_A": ""},
            {"COMMAND_B": "one"},
        ):
            assert not accepts(stage, **change), (stage, change)
    for arm in ("both", "revisions", "retest", "prompts", "fresh"):
        assert accepts("triage-folder", ARM=arm)
        assert not accepts("triage-folder", ARM=arm, KEEP_WORK="true")
    for group in ("a0", "all", "read-results"):
        assert not accepts(group)
        assert accepts(group, COMPARE="false")


def test_staged_summary_requires_exact_inputs_and_both_profiles(
    tmp_path: Path, monkeypatch
) -> None:
    site = _site(tmp_path)
    seeds = [f"{n:016x}" for n in range(3)]
    control = run.prepare("explain", tmp_path / "control", seeds[0], site, "a")
    with pytest.raises(ValueError, match="staged"):
        run.prepare("explain", tmp_path / "bad", seeds[0], site, "a", staged=True)
    monkeypatch.setattr(run, "FRESH_DOCS", control["docs_sha256"])
    for profile, flags in (
        ("default", {}),
        ("a", {"trial": "original"}),
        ("b", {"baseline": True}),
    ):
        with pytest.raises(ValueError, match="staged"):
            run.prepare(
                "explain", tmp_path / profile, seeds[0], site, profile, staged=True, **flags
            )
    rows = []
    for seed in seeds:
        for profile in ("a", "b"):
            for arm in ("docs", "none"):
                folder = tmp_path / f"{seed}-{profile}-{arm}"
                record = run.prepare(
                    "explain", folder, seed, site if arm == "docs" else None, profile, staged=True
                )
                assert record["arm"] == arm
                assert (
                    record["prompt_sha256"]
                    == hashlib.sha256((folder / "prompt.txt").read_bytes()).hexdigest()
                )
                rows.append({**record, "passed": False, "agent_status": 0})
    assert run.complete_comparison(rows, staged_task="explain")
    assert not run.complete_comparison(rows, staged_task="validate-errors")
    assert not run.complete_comparison(rows, staged_task="explain", prompts=True)
    assert not run.complete_comparison(rows[:-1], staged_task="explain")
    assert not run.complete_comparison([rows[1], *rows[1:]], staged_task="explain")
    for field, value in (
        ("seed", seeds[-1]),
        ("fixture_sha256", rows[-1]["fixture_sha256"]),
        ("agent_status", 1),
    ):
        changed = [{**r, field: value} if r["seed"] == seeds[0] else r for r in rows]
        assert not run.complete_comparison(changed, staged_task="explain"), field
    for arm in ("docs", "none"):
        drift = [{**r, "prompt_sha256": "changed"} if r["arm"] == arm else r for r in rows]
        assert not run.complete_comparison(drift, staged_task="explain")
        changed = [
            {**r, "docs_sha256": control["docs_sha256"] if arm == "none" else "changed"}
            if r["arm"] == arm
            else r
            for r in rows
        ]
        assert not run.complete_comparison(changed, staged_task="explain")


def test_staged_triage_rejects_all_nine_previous_folders(tmp_path: Path) -> None:
    seeds = (
        "456e05d002aa1747",
        "f144c8ea20549c58",
        "cc49e17e465cba99",
        "5ef5a066e7413c59",
        "8e0bea393b72c710",
        "b2243aca232c7ca9",
        "5f9434312b5a88bd",
        "c0405dbc3a97f434",
        "d9a982f5c8dfa0fc",
    )
    run.prepare("triage-folder", tmp_path / "new", "0000000000000001", None, "a", staged=True)
    for seed in seeds:
        with pytest.raises(ValueError, match="staged"):
            run.prepare("triage-folder", tmp_path / seed, seed, None, "a", staged=True)
        assert not (tmp_path / seed / "run.json").exists()


def test_staged_plan_checks_the_guide_before_any_session(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    site = _site(tmp_path)
    args = ["plan", "--arm", "both", "--compare", "--repeats", "3", "--staged-site", str(site)]
    with pytest.raises(ValueError, match="guide"):
        run.main(args)
    assert not capsys.readouterr().out
    control = run.prepare("explain", tmp_path / "control", "0000000000000001", site, "a")
    monkeypatch.setattr(run, "FRESH_DOCS", control["docs_sha256"])
    assert run.main(args) == 0
    assert len(capsys.readouterr().out.splitlines()) == 12
    plan_step = (
        WORKFLOW.read_text()
        .split("name: Plan fresh matched fixtures")[1]
        .split("name: Give the task")[0]
    )
    assert "--staged-site site" in plan_step

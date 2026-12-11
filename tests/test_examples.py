"""The role-based examples under ``examples/`` run, offline, and say what their READMEs say.

Each script runs as a user would run it: a subprocess of the current interpreter, in an
empty scratch folder, with every socket connection refused. An example that stops working
fails here instead of in a reader's hands.
"""

from __future__ import annotations

import csv
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"
#: A page, not a role; it has its own checks (tests/test_docs.py, tests/test_pyodide_facts.py).
NOT_A_ROLE = {"browser-worker"}
ROLES = sorted(p.name for p in EXAMPLES.iterdir() if p.is_dir() and p.name not in NOT_A_ROLE)

#: Every script in a role folder must be run by a test below; this list is checked.
SCRIPTS = {
    "owner-acceptance": ["make_sample_delivery.py", "check_delivery.py"],
    "consultant-validate-convert": ["convert_ags4.py", "compare_revisions.py"],
    "vendor-embed": ["embed.py"],
    "engineer-dataframes": ["to_frames.py"],
    "ai-agent": ["triage.py"],
}

#: Loaded by every Python the example starts, the example's own child processes too.
OFFLINE = (
    "import socket\n"
    "def _refuse(*args, **kwargs):\n"
    "    raise OSError('the examples must run offline')\n"
    "socket.socket.connect = _refuse\n"
    "socket.socket.connect_ex = _refuse\n"
    "socket.create_connection = _refuse\n"
)


class Runner:
    """Runs ``examples/<folder>/<script>`` in ``work``, as a user would."""

    def __init__(self, work: Path) -> None:
        self.work = work

    def __call__(self, folder: str, script: str, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(  # noqa: S603  # our own interpreter, the repository's scripts
            [sys.executable, str(EXAMPLES / folder / script), *args],
            cwd=self.work,
            capture_output=True,
            text=True,
            check=False,
            timeout=300,
        )


@pytest.fixture
def run(tmp_path, monkeypatch):
    guard = tmp_path / "offline"
    guard.mkdir()
    (guard / "sitecustomize.py").write_text(OFFLINE, encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(guard))
    work = tmp_path / "work"
    work.mkdir()
    return Runner(work)


def test_every_role_has_a_readme_and_is_in_the_index():
    index = (EXAMPLES / "README.md").read_text(encoding="utf-8")
    assert sorted(SCRIPTS) == ROLES, "a role folder has no entry in SCRIPTS, or the reverse"
    for name in [*ROLES, *NOT_A_ROLE]:
        assert (EXAMPLES / name / "README.md").is_file(), f"{name} has no README.md"
        assert f"]({name}/)" in index, f"examples/README.md does not list {name}"


def test_every_script_is_run_by_a_test():
    on_disk = {p.name for role in ROLES for p in (EXAMPLES / role).iterdir() if p.suffix == ".py"}
    assert on_disk == {script for scripts in SCRIPTS.values() for script in scripts}
    for role in ROLES:
        assert len(SCRIPTS[role]) <= 2, f"{role}: at most a couple of short scripts"


def test_no_ags_file_is_bundled():
    # AGS4 input is written by the script that needs it (AGENTS.md: no AGS example file).
    assert not [p for p in EXAMPLES.rglob("*") if p.suffix.lower() in {".ags", ".ags4"}]


def test_the_readme_links_each_role_folder():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for role in ROLES:
        assert f"/examples/{role})" in readme


# --- owner-acceptance ----------------------------------------------------------------


def _deliver(run) -> Path:
    done = run("owner-acceptance", "make_sample_delivery.py", "delivery")
    assert (done.returncode, done.stderr) == (0, "")
    folder = run.work / "delivery"
    assert sorted(p.name for p in folder.iterdir()) == ["BH-01.xml", "BH-02.xml", "BH-03.xml"]
    return folder


def test_owner_rejects_the_bad_files_and_says_why(run):
    _deliver(run)
    done = run("owner-acceptance", "check_delivery.py", "delivery", "--class", "spt")
    assert done.returncode == 1, done.stderr
    assert "ACCEPT  BH-01.xml  (valid, 0 error(s))" in done.stdout
    assert "REJECT  BH-02.xml  (not-valid, 1 error(s))" in done.stdout
    assert "REJECT  BH-03.xml  (valid, 0 error(s))" in done.stdout
    assert "1 accepted, 2 rejected" in done.stdout

    report = (run.work / "report.txt").read_text(encoding="utf-8")
    assert "not met: accept.valid" in report  # BH-02: a schema error
    assert "schema.cvc-complex-type.2.4" in report
    assert "not met: accept.present" in report  # BH-03: valid, but holds no SPT
    assert "how to fix:" in report

    document = json.loads((run.work / "findings.json").read_text(encoding="utf-8"))
    assert document["format"] == "diggs-findings"
    counts = {f["path"].rsplit("/", 1)[-1]: f["counts"]["error"] for f in document["files"]}
    assert counts == {"BH-01.xml": 0, "BH-02.xml": 1, "BH-03.xml": 0}


def test_owner_accepts_a_folder_where_every_file_passes(run):
    folder = _deliver(run)
    (folder / "BH-02.xml").unlink()
    (folder / "BH-03.xml").unlink()
    done = run("owner-acceptance", "check_delivery.py", "delivery")
    assert (done.returncode, done.stderr) == (0, "")
    assert "1 accepted, 0 rejected" in done.stdout


def test_owner_script_refuses_an_empty_folder(run):
    (run.work / "empty").mkdir()
    done = run("owner-acceptance", "check_delivery.py", "empty")
    assert done.returncode == 2
    assert "no .xml files" in done.stderr


# --- consultant-validate-convert -----------------------------------------------------


def test_consultant_converts_an_ags4_file_it_writes_itself(run):
    done = run("consultant-validate-convert", "convert_ags4.py")
    assert (done.returncode, done.stderr) == (0, "")
    assert "output validates: True" in done.stdout
    assert "lossless: False" in done.stdout
    assert "convert.unmapped-heading" in done.stdout
    assert "LOCA_XCOL" in done.stdout

    names = sorted(p.name for p in run.work.iterdir())
    assert names == ["site.ags", "site.residual.ags", "site.xml"]
    assert "LOCA_XCOL" in (run.work / "site.residual.ags").read_text(encoding="utf-8")
    xml = (run.work / "site.xml").read_text(encoding="utf-8")
    assert "http://diggsml.org/schemas/3" in xml  # DIGGS 3.0.0

    # The README says the command line gives the same result and the output validates.
    from pydiggs.cli import main

    assert main(["validate", str(run.work / "site.xml")]) == 0


def test_consultant_compares_two_revisions(run):
    done = run("consultant-validate-convert", "compare_revisions.py")
    assert (done.returncode, done.stderr) == (1, "")  # 1: the files differ
    assert done.stdout.startswith("the files differ\n")
    assert "changed measurements SPT-2" in done.stdout
    assert "22.0 -> 24.0" in done.stdout
    assert "SPT-1" not in done.stdout


# --- vendor-embed --------------------------------------------------------------------


def test_vendor_gets_findings_as_json_for_a_sample_export(run):
    done = run("vendor-embed", "embed.py")
    assert (done.returncode, done.stderr) == (0, "")
    assert done.stdout.startswith("export.xml: valid, counts")
    document = json.loads((run.work / "findings.json").read_text(encoding="utf-8"))
    assert document["format"] == "diggs-findings"
    assert document["files"][0]["path"] == "export.xml"
    assert document["files"][0]["counts"] == {"error": 0, "warning": 0, "info": 0}


def test_vendor_build_fails_on_an_error(run):
    bad = run.work / "bad.xml"
    bad.write_text("<NotDiggs/>", encoding="utf-8")
    done = run("vendor-embed", "embed.py", str(bad))
    assert done.returncode == 1, done.stderr
    assert "bad.xml: not-diggs" in done.stdout
    assert "structure.diggs-root error" in done.stdout


def test_vendor_readme_shows_the_ci_snippet_and_labels_previews():
    text = (EXAMPLES / "vendor-embed" / "README.md").read_text(encoding="utf-8")
    assert "```yaml" in text
    assert "(preview)" in text
    assert "not a certification" in text
    assert not (EXAMPLES / "vendor-embed" / ".github").exists()  # shown, not a live workflow


# --- engineer-dataframes -------------------------------------------------------------


def test_engineer_reads_a_file_into_frames_and_adds_no_calculation(run):
    pytest.importorskip("pandas")
    done = run("engineer-dataframes", "to_frames.py")
    assert (done.returncode, done.stderr) == (0, "")
    assert "BH-1" in done.stdout
    with (run.work / "spt.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    # The values come back exactly as the sample file states them: 3 m, 6 m, 9 m.
    assert [(r["measurement"], r["depth"], r["n_value"]) for r in rows] == [
        ("SPT-1", "3.0", "14.0"),
        ("SPT-2", "6.0", "22.0"),
        ("SPT-3", "9.0", "31.0"),
    ]
    assert "total depth as written: Quantity(text='12'" in done.stdout


# --- ai-agent ------------------------------------------------------------------------


def test_agent_checks_a_file_through_the_command_line_json(run):
    done = run("ai-agent", "triage.py")
    assert done.returncode == 1, done.stderr  # the sample is broken: exit 1 is the verdict
    assert "operations: validate, read, detect" in done.stdout
    assert "sample.xml: not-valid, exit 1" in done.stdout
    assert "schema.cvc-complex-type.2.4 (line 16)" in done.stdout
    assert "fix:" in done.stdout


def test_agent_mcp_entry_names_the_documented_server_command():
    entry = json.loads((EXAMPLES / "ai-agent" / "mcp.json").read_text(encoding="utf-8"))
    server = entry["mcpServers"]["pydiggs"]
    assert server["command"] == "uvx"
    assert server["args"] == ["--from", "pydiggs[mcp]", "pydiggs", "serve", "--mcp"]
    # docs/mcp.md shows the same entry, so the two cannot drift apart.
    docs = (ROOT / "docs" / "mcp.md").read_text(encoding="utf-8")
    assert '"args": ["--from", "pydiggs[mcp]", "pydiggs", "serve", "--mcp"]' in docs

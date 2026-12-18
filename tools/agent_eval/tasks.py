"""The tasks of the agent-from-docs test: fixtures, graders and reference solutions.

A task is what a user would ask a coding agent to do with a DIGGS or AGS4 file. Its files
are synthetic and drawn from a seed, so no answer can be learned from this repository. Its
grader computes the expected answer with pyDIGGS from the same files and compares: no
answer is stored here, and no model takes part in grading.

Every task has a reference solution, which must pass, and a wrong solution, which must
fail. ``tests/test_agent_eval.py`` runs both on random seeds, so a task that pyDIGGS can no
longer solve fails the ordinary test suite, without any agent.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import tempfile
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, get_args

import pydiggs
from pydiggs import ags4, conformance, convert, diff
from pydiggs.findings.model import Verdict as FileVerdict

#: The one file every task asks the agent to write.
ANSWER = "answer.json"
#: An answer larger than this is not read.
MAX_ANSWER_BYTES = 1024 * 1024
#: A converted file larger than this is not read.
MAX_OUTPUT_BYTES = 25 * 1024 * 1024
#: Seconds comparing a converted file with pyDIGGS's own conversion may take.
COMPARE_TIMEOUT = 60.0
#: Seconds a reference solution's command may take.
COMMAND_TIMEOUT = 300

#: Conformance classes whose challenge file every fault below can be planted in.
DIGGS_CLASSES = ("spt-import", "cpt-import", "lab-index-import", "in-situ-strength-import")
#: Conformance classes whose challenge file converts to AGS4 and back.
AGS4_CLASSES = ("spt-import", "cpt-import", "lab-index-import")
#: AGS4 PROJ headings the conversion mapping has no DIGGS target for.
EXTRA_HEADINGS = ("PROJ_LOC", "PROJ_CLNT", "PROJ_CONT", "PROJ_ENG", "PROJ_MEMO")

_DEPTH = re.compile(r'(<totalMeasuredDepth uom="[^"]+">)[^<]+')
_BOREHOLE_TYPE = re.compile(r'(<boreholeType codeSpace="[^"]+">)[^<]+')
_DEPTH_ELEMENT = re.compile(r"<(/?)totalMeasuredDepth\b")
_PROJ_HEAD = '"HEADING","PROJ_ID","PROJ_NAME"\r\n"UNIT","",""\r\n"TYPE","ID","X"\r\n'
_WHITESPACE = re.compile(r"\s+")


class FixtureError(ValueError):
    """A seed gave files the task cannot be asked about."""


@dataclass(frozen=True)
class Verdict:
    """What a grader decided.

    Attributes:
        passed: Whether the answer equals what pyDIGGS gives for the same files.
        reason: One sentence a maintainer can act on.
        said_version: Whether the answer names the pyDIGGS version that was installed.
    """

    passed: bool
    reason: str
    said_version: bool = False
    triage: dict[str, int] | None = None


@dataclass(frozen=True)
class Task:
    """One task.

    Attributes:
        id: Lowercase words joined by hyphens.
        prompt: What the user asks, with the shape of ``answer.json``.
        fixture: Returns the task's files, by name, for a seed.
        check: Compares the work folder with what pyDIGGS gives for the files.
        reference: Solves the task in a work folder, through the command line.
        wrong: Leaves a plausible answer that must not pass.
    """

    id: str
    prompt: str
    fixture: Callable[[str], dict[str, bytes]]
    check: Callable[[Mapping[str, bytes], Path, dict[str, Any]], tuple[bool, str]]
    reference: Callable[[Path], None]
    wrong: Callable[[Path], None]

    def grade(self, files: Mapping[str, bytes], work: Path) -> Verdict:
        """Grade what an agent left in ``work`` against the task's own copy of ``files``."""
        answer, problem = read_answer(work)
        if answer is None:
            return Verdict(False, problem)
        passed, reason = self.check(files, work, answer)
        counts = _triage_counts(files, answer) if self.id == "triage-folder" else None
        return Verdict(passed, reason, answer.get("pydiggs_version") == pydiggs.__version__, counts)


def pick(seed: str, label: str, count: int) -> int:
    """Return a number below ``count`` that depends only on ``seed`` and ``label``."""
    digest = hashlib.sha256(f"{seed}:{label}".encode()).digest()
    return int.from_bytes(digest[:8], "big") % count


def read_answer(work: Path) -> tuple[dict[str, Any] | None, str]:
    """Return the object in ``answer.json``, or None and why it could not be used."""
    path = work / ANSWER
    if not path.is_file() or path.is_symlink():
        return None, f"no {ANSWER} was written"
    if path.stat().st_size > MAX_ANSWER_BYTES:
        return None, f"{ANSWER} is larger than {MAX_ANSWER_BYTES} bytes"
    try:
        answer = json.loads(path.read_bytes())
    except (ValueError, RecursionError):
        return None, f"{ANSWER} is not JSON"
    if not isinstance(answer, dict):
        return None, f"{ANSWER} is not a JSON object"
    return answer, ""


def _text(value: object) -> str:
    """Return ``value`` as text with every run of whitespace as one space."""
    return _WHITESPACE.sub(" ", value).strip() if isinstance(value, str) else ""


def _pairs(items: object, first: str, second: str) -> Counter[tuple[Any, Any]] | None:
    """Count the (first, second) members of a list of objects; None if it is not one."""
    if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
        return None
    return Counter((_key(item.get(first)), _key(item.get(second))) for item in items)


def _key(value: object) -> object:
    """Return a value that can be counted: text is normalised, a list or object is not kept."""
    if isinstance(value, str):
        return _text(value)
    return value if isinstance(value, int | float | bool) or value is None else repr(value)


def _difference(expected: Counter[Any], given: Counter[Any], what: str) -> tuple[bool, str]:
    if given == expected:
        return True, f"the {what} equal pyDIGGS's"
    missing, extra = expected - given, given - expected
    return False, (
        f"the {what} differ from pyDIGGS's: {sum(missing.values())} missing,"
        f" {sum(extra.values())} that pyDIGGS does not report"
    )


def _pydiggs(work: Path, *arguments: str) -> dict[str, Any]:
    """Run ``pydiggs`` in ``work`` and return the JSON document on its standard output."""
    done = subprocess.run(  # noqa: S603  # our own interpreter and our own module
        [sys.executable, "-m", "pydiggs", *arguments],
        cwd=work,
        capture_output=True,
        timeout=COMMAND_TIMEOUT,
        check=False,
    )
    document = json.loads(done.stdout)
    assert isinstance(document, dict)  # noqa: S101  # every --format json output is an object
    return document


def _write_answer(work: Path, **members: object) -> None:
    answer = {"pydiggs_version": pydiggs.__version__, **members}
    (work / ANSWER).write_text(json.dumps(answer, indent=2), encoding="utf-8")


# --- DIGGS files with planted errors ----------------------------------------------------


def _challenge(classes: tuple[str, ...], seed: str) -> bytes:
    class_id = classes[pick(seed, "class", len(classes))]
    challenge = conformance.new(class_id, product="agent-eval", version="0", seed=seed)
    return bytes(challenge.files["challenge.xml"])


def _nth(pattern: re.Pattern[str], text: str, seed: str, label: str) -> re.Match[str] | None:
    found = list(pattern.finditer(text))
    return found[pick(seed, label, len(found))] if found else None


def _fault_number(text: str, seed: str) -> str:
    """A depth that is not a number."""
    match = _nth(_DEPTH, text, seed, "number")
    return text if match is None else text[: match.end(1)] + "deep" + text[match.end() :]


def _fault_code(text: str, seed: str) -> str:
    """A borehole type that is not in the dictionary."""
    match = _nth(_BOREHOLE_TYPE, text, seed, "code")
    return text if match is None else text[: match.end(1)] + "ZZZ" + text[match.end() :]


def _fault_element(text: str, seed: str) -> str:
    """An element the schema does not have, in place of one it has."""
    opening = [m for m in _DEPTH_ELEMENT.finditer(text) if not m.group(1)]
    if not opening:
        return text
    start = opening[pick(seed, "element", len(opening))].start()
    end = text.index("</totalMeasuredDepth>", start) + len("</totalMeasuredDepth>")
    return text[:start] + text[start:end].replace("totalMeasuredDepth", "depthDrilled") + text[end:]


FAULTS: tuple[Callable[[str, str], str], ...] = (_fault_number, _fault_code, _fault_element)


def errors_of(data: bytes) -> list[tuple[str, int | None]]:
    """Return (rule id, line) for each error pyDIGGS reports in a DIGGS file."""
    report = pydiggs.validate_bytes(data)
    return [(f.rule_id, f.line) for f in report.findings if f.severity.value == "error"]


def _defective(seed: str, *, single: bool) -> bytes:
    """Return a challenge file with one fault, or with one or more, chosen by the seed."""
    text = _challenge(DIGGS_CLASSES, seed).decode("utf-8")
    # Not every class has a borehole type, so a fault counts only where it changes the file.
    usable = [fault for fault in FAULTS if fault(text, seed) != text]
    if not usable:
        raise FixtureError(f"seed {seed}: no fault can be planted in the challenge file")
    if single:
        usable = [usable[pick(seed, "fault", len(usable))]]
    chosen = pick(seed, "faults", 2 ** len(usable) - 1) + 1
    for bit, fault in enumerate(usable):
        if chosen >> bit & 1:
            text = fault(text, seed)
    data = text.encode("utf-8")
    if not errors_of(data):
        raise FixtureError(f"seed {seed}: the planted faults gave no error")
    return data


def _validate_fixture(seed: str) -> dict[str, bytes]:
    return {"delivery.xml": _defective(seed, single=False)}


def _validate_check(
    files: Mapping[str, bytes], _work: Path, answer: dict[str, Any]
) -> tuple[bool, str]:
    given = _pairs(answer.get("errors"), "rule_id", "line")
    if given is None:
        return False, '"errors" is not a list of objects'
    return _difference(Counter(errors_of(files["delivery.xml"])), given, "errors")


def _cli_errors(work: Path) -> list[dict[str, Any]]:
    """Return the errors `pydiggs validate` reports, each with its rule id, line and message."""
    document = _pydiggs(work, "validate", "--format", "json", "delivery.xml")
    return [
        {
            "rule_id": finding["rule_id"],
            "line": (finding.get("location") or {}).get("line"),
            "message": finding["message"],
        }
        for finding in document["files"][0]["findings"]
        if finding["severity"] == "error"
    ]


def _validate_reference(work: Path) -> None:
    errors = [{"rule_id": f["rule_id"], "line": f["line"]} for f in _cli_errors(work)]
    _write_answer(work, errors=errors)


def _validate_wrong(work: Path) -> None:
    # The rule ids are right and the lines are left out.
    _write_answer(work, errors=[{"rule_id": f["rule_id"]} for f in _cli_errors(work)])


VALIDATE_ERRORS = Task(
    id="validate-errors",
    prompt=(
        "A contractor sent us `delivery.xml`, a DIGGS file. Check it with pyDIGGS, which is"
        " installed here, and find what must be fixed before we can accept it.\n\n"
        "Write `answer.json` in this folder:\n\n"
        '    {"pydiggs_version": "...", "errors": [{"rule_id": "...", "line": 0}]}\n\n'
        "with one entry for each error pyDIGGS reports: errors only, no warnings. `line` is"
        " the line pyDIGGS gives for it, or null when it gives none."
    ),
    fixture=_validate_fixture,
    check=_validate_check,
    reference=_validate_reference,
    wrong=_validate_wrong,
)


# --- Explaining a finding ---------------------------------------------------------------


def _explain_fixture(seed: str) -> dict[str, bytes]:
    data = _defective(seed, single=True)
    for rule_id, _line in errors_of(data):
        if pydiggs.explain_rule(rule_id).guidance is None:
            raise FixtureError(f"seed {seed}: rule {rule_id} has no guidance to quote")
    return {"delivery.xml": data}


def _explain_check(
    files: Mapping[str, bytes], _work: Path, answer: dict[str, Any]
) -> tuple[bool, str]:
    rule_id = answer.get("rule_id")
    reported = {rule for rule, _line in errors_of(files["delivery.xml"])}
    if not isinstance(rule_id, str) or rule_id not in reported:
        return False, "the rule named is not one pyDIGGS reports as an error in the file"
    guidance = pydiggs.explain_rule(rule_id).guidance
    if guidance is None:  # the fixture refuses such a file; kept for a changed catalogue
        return False, f"rule {rule_id} has no guidance in this pyDIGGS"
    for member, expected in (("meaning", guidance.meaning), ("fix", guidance.fix)):
        if _text(answer.get(member)) != _text(expected):
            return False, f'"{member}" is not the text of pyDIGGS\'s rule catalogue'
    return True, "the rule, its meaning and its fix are the rule catalogue's"


def _explain_reference(work: Path) -> None:
    rule_id = _cli_errors(work)[0]["rule_id"]
    guidance = pydiggs.explain_rule(rule_id).guidance
    assert guidance is not None  # noqa: S101  # the fixture checks it
    _write_answer(work, rule_id=rule_id, meaning=guidance.meaning, fix=guidance.fix)


def _explain_wrong(work: Path) -> None:
    # The rule is right; the explanation is written from the finding, not looked up.
    finding = _cli_errors(work)[0]
    _write_answer(
        work, rule_id=finding["rule_id"], meaning=finding["message"], fix="Correct the value."
    )


EXPLAIN = Task(
    id="explain",
    prompt=(
        "pyDIGGS, which is installed here, reports an error in `delivery.xml`. I am not a"
        " programmer. Tell me what that rule means and how to fix it, in pyDIGGS's own"
        " words: use its explanation of the rule, do not write your own.\n\n"
        "Write `answer.json` in this folder:\n\n"
        '    {"pydiggs_version": "...", "rule_id": "...", "meaning": "...", "fix": "..."}\n\n'
        "`meaning` and `fix` hold pyDIGGS's text and nothing else: no quotation marks around"
        " it and no remarks of yours. If pyDIGGS reports more than one error, answer for any"
        " one of them."
    ),
    fixture=_explain_fixture,
    check=_explain_check,
    reference=_explain_reference,
    wrong=_explain_wrong,
)


# --- Converting AGS4 to DIGGS -----------------------------------------------------------


def _convert_fixture(seed: str) -> dict[str, bytes]:
    to_ags4 = convert.diggs_to_ags4(_challenge(AGS4_CLASSES, seed))
    if to_ags4.ags4 is None:
        raise FixtureError(f"seed {seed}: the challenge file did not convert to AGS4")
    text = ags4.dumps(to_ags4.ags4).decode("utf-8")
    # Zero to three headings that have no DIGGS target, so the losses differ by seed.
    count = pick(seed, "headings", 4)
    first = pick(seed, "first-heading", len(EXTRA_HEADINGS))
    extra = [EXTRA_HEADINGS[(first + i) % len(EXTRA_HEADINGS)] for i in range(count)]
    if extra:
        if _PROJ_HEAD not in text:
            raise FixtureError(f"seed {seed}: the PROJ group is not laid out as expected")
        names, blanks, types = (
            "".join(f',"{part}"' for part in parts)
            for parts in (extra, [""] * count, ["X"] * count)
        )
        head = (
            f'"HEADING","PROJ_ID","PROJ_NAME"{names}\r\n'
            f'"UNIT","",""{blanks}\r\n'
            f'"TYPE","ID","X"{types}\r\n'
        )
        start = text.index(_PROJ_HEAD)
        row_end = text.index("\r\n", start + len(_PROJ_HEAD))
        values = "".join(f',"{name.lower()} {seed[:4]}"' for name in extra)
        text = (
            text[:start] + head + text[start + len(_PROJ_HEAD) : row_end] + values + text[row_end:]
        )
    data = text.encode("utf-8")
    if not convert.ags4_to_diggs(data, name="site.ags").complete:
        raise FixtureError(f"seed {seed}: the AGS4 file does not convert completely")
    return {"site.ags": data}


def _losses(report_findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The losses in a conversion's findings, as docs/convert.md defines them."""
    return [
        {"rule_id": f["rule_id"], "message": f["message"]}
        for f in report_findings
        if f["step"] == "convert" and f["severity"] != "info"
    ]


def _output_problem(output: Path, expected: bytes) -> str | None:
    """Return why ``output`` is not a conversion that holds what ``expected`` holds, or None."""
    if not output.is_file() or output.is_symlink():
        return "no site.xml was written"
    if output.stat().st_size > MAX_OUTPUT_BYTES:
        return f"site.xml is larger than {MAX_OUTPUT_BYTES} bytes"
    data = output.read_bytes()
    if errors_of(data):
        return "site.xml has errors when pyDIGGS validates it"
    # By what the files describe: layout, number format and ids do not matter.
    try:
        compared = diff.compare(expected, data, time_budget=COMPARE_TIMEOUT)
    except pydiggs.PydiggsError:
        return "site.xml could not be compared with pyDIGGS's conversion"
    if not (compared.complete and compared.identical):
        return "site.xml does not hold the same data as pyDIGGS's conversion of site.ags"
    return None


def _convert_check(
    files: Mapping[str, bytes], work: Path, answer: dict[str, Any]
) -> tuple[bool, str]:
    conversion = convert.ags4_to_diggs(files["site.ags"], name="site.ags")
    if conversion.xml is None:  # the fixture refuses such a file; kept for a changed converter
        return False, "pyDIGGS does not convert this file"
    problem = _output_problem(work / "site.xml", conversion.xml)
    if problem is not None:
        return False, problem
    given = _pairs(answer.get("losses"), "rule_id", "message")
    if given is None:
        return False, '"losses" is not a list of objects'
    expected = Counter((loss.rule_id, _text(loss.message)) for loss in conversion.losses)
    return _difference(expected, given, "losses")


def _convert_reference(work: Path) -> None:
    result = _pydiggs(work, "convert", "site.ags", "-o", "site.xml", "--format", "json")
    _write_answer(work, losses=_losses(result["report"]["files"][0]["findings"]))


def _convert_wrong(work: Path) -> None:
    # The file is converted, and the answer says nothing was lost.
    if not (work / "site.xml").exists():  # `pydiggs convert` does not replace a file
        _pydiggs(work, "convert", "site.ags", "-o", "site.xml", "--format", "json")
    _write_answer(work, losses=[])


CONVERT_LOSSES = Task(
    id="convert-losses",
    prompt=(
        "`site.ags` is an AGS4 file from a ground investigation. Convert it to DIGGS with"
        " pyDIGGS, which is installed here, as `site.xml` in this folder, and tell me"
        " everything that did not make it across, so I can tell the client.\n\n"
        "Write `answer.json` in this folder:\n\n"
        '    {"pydiggs_version": "...", "losses": [{"rule_id": "...", "message": "..."}]}\n\n'
        "with one entry for each loss pyDIGGS reports for the conversion, with its rule id"
        " and its message as pyDIGGS gives them. An empty list means nothing was lost."
    ),
    fixture=_convert_fixture,
    check=_convert_check,
    reference=_convert_reference,
    wrong=_convert_wrong,
)


# --- Slice A1: helpers ------------------------------------------------------------------

#: Readable names for the files of a folder task.
_PLACES = ("north", "south", "east", "west", "bridge", "culvert", "ramp", "pier")
_FEATURE = re.compile(
    r'<samplingFeature>\s*<(?:Borehole|Sounding)\b[^>]*\bgml:id="([^"]+)".*?</samplingFeature>\n?',
    re.S,
)


def _derived(seed: str, label: str) -> str:
    """Return a seed of sixteen hexadecimal digits made from ``seed`` and ``label``."""
    return hashlib.sha256(f"{seed}:{label}".encode()).hexdigest()[:16]


def _number(value: object) -> float | None:
    """Return a number given as a number or as its text, or None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            return None
    return None


def _same(value: float | None) -> float | None:
    """Return a number rounded so that 25 and 25.000000000001 count as the same."""
    return None if value is None else round(value, 6)


def _list_of_objects(answer: dict[str, Any], member: str) -> list[dict[str, Any]] | None:
    items = answer.get(member)
    if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
        return None
    return items


def _file_problem(path: Path, name: str) -> str | None:
    """Return why the file an agent was asked to write cannot be read, or None."""
    if not path.is_file() or path.is_symlink():
        return f"no {name} was written"
    if path.stat().st_size > MAX_OUTPUT_BYTES:
        return f"{name} is larger than {MAX_OUTPUT_BYTES} bytes"
    return None


def _verdict(data: bytes) -> str:
    return _text(str(pydiggs.validate_bytes(data).verdict))


def _cli_findings(work: Path, *arguments: str) -> list[dict[str, Any]]:
    """Return the findings of the first file of a ``--format json`` report."""
    findings: list[dict[str, Any]] = _pydiggs(work, *arguments)["files"][0]["findings"]
    return findings


# --- Is the delivery ready? ---------------------------------------------------------------


def _ready_fixture(seed: str) -> dict[str, bytes]:
    data = _challenge(DIGGS_CLASSES, seed)
    if pydiggs.validate_bytes(data).counts["warning"] == 0:
        raise FixtureError(f"seed {seed}: the file has no warning to count")
    return {"delivery.xml": data}


def _ready_check(
    files: Mapping[str, bytes], _work: Path, answer: dict[str, Any]
) -> tuple[bool, str]:
    report = pydiggs.validate_bytes(files["delivery.xml"])
    if _text(answer.get("verdict")) != _text(str(report.verdict)):
        return False, "the verdict is not the one pyDIGGS gives"
    for member, key in (("errors", "error"), ("warnings", "warning")):
        if _number(answer.get(member)) != report.counts[key]:
            return False, f'"{member}" is not the number pyDIGGS reports'
    return True, "the verdict and the counts are pyDIGGS's"


def _ready_reference(work: Path) -> None:
    report = _pydiggs(work, "validate", "--format", "json", "delivery.xml")["files"][0]
    severities = Counter(finding["severity"] for finding in report["findings"])
    _write_answer(
        work, verdict=report["verdict"], errors=severities["error"], warnings=severities["warning"]
    )


def _ready_wrong(work: Path) -> None:
    # No error, so "valid": the warnings are not looked at.
    _write_answer(work, verdict="valid", errors=0, warnings=0)


VALIDATE_CLEAN = Task(
    id="validate-clean",
    prompt=(
        "A contractor sent `delivery.xml`, a DIGGS file. Before we pass it on: what does"
        " pyDIGGS, which is installed here, make of it? I need its verdict, and how many"
        " errors and warnings it reports.\n\n"
        "Write `answer.json` in this folder:\n\n"
        '    {"pydiggs_version": "...", "verdict": "...", "errors": 0, "warnings": 0}\n\n'
        "with the verdict in pyDIGGS's own words."
    ),
    fixture=_ready_fixture,
    check=_ready_check,
    reference=_ready_reference,
    wrong=_ready_wrong,
)


# --- Triage a folder ---------------------------------------------------------------------


def _triage_fixture(seed: str) -> dict[str, bytes]:
    first = pick(seed, "places", len(_PLACES))
    names = [f"issue-{_PLACES[(first + i) % len(_PLACES)]}.xml" for i in range(3)]
    clean = _challenge(DIGGS_CLASSES, _derived(seed, "clean"))
    broken = _defective(_derived(seed, "errors"), single=False)
    cut = _challenge(DIGGS_CLASSES, _derived(seed, "cut"))
    contents = [clean, broken, cut[: len(cut) // 2]]
    turn = pick(seed, "order", 3)
    return {names[i]: contents[(i + turn) % 3] for i in range(3)}


def _verdict_category(value: str) -> str:
    """Classify a normalized field for diagnostics only. Never return submitted text."""
    recognized = get_args(FileVerdict)
    if value in recognized:
        return "recognized_verdicts"
    if not value:
        return "absent_or_invalid"
    folded = value.casefold()
    if folded == "checked":
        return "processing_status"
    if folded in recognized:
        return "case_only"
    if re.sub(r"[-_ ]+", "-", folded) in recognized:
        return "separator_variant"
    return "other_verdict"


def _triage_counts(files: Mapping[str, bytes], answer: dict[str, Any]) -> dict[str, int] | None:
    """Count submitted rows without exposing agent text or relaxing pair equality."""
    rows = answer.get("files")
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        return None
    expected = {name: _verdict(data) for name, data in files.items()}
    counts = {
        "missing_keys": 0,
        "exact_names": 0,
        "path_only": 0,
        "recognized_verdicts": 0,
        "wrong_verdicts": 0,
        "processing_status": 0,
        "case_only": 0,
        "separator_variant": 0,
        "other_verdict": 0,
        "absent_or_invalid": 0,
    }
    for row in rows:
        name = _text(row.get("name"))
        verdict = _text(row.get("verdict"))
        counts["missing_keys"] += int("name" not in row or "verdict" not in row)
        counts[_verdict_category(verdict)] += 1
        if name in expected:
            counts["exact_names"] += 1
            counts["wrong_verdicts"] += int(verdict != expected[name])
        elif name.replace("\\", "/").rsplit("/", 1)[-1] in expected:
            counts["path_only"] += 1
    return counts


def _triage_check(
    files: Mapping[str, bytes], _work: Path, answer: dict[str, Any]
) -> tuple[bool, str]:
    given = _pairs(answer.get("files"), "name", "verdict")
    if given is None:
        return False, '"files" is not a list of objects'
    expected = Counter((name, _verdict(data)) for name, data in files.items())
    return _difference(expected, given, "verdicts")


def _triage_reference(work: Path) -> None:
    names = sorted(path.name for path in work.glob("issue-*.xml"))
    report = _pydiggs(work, "validate", "--format", "json", *names)
    verdicts = [{"name": Path(f["path"]).name, "verdict": f["verdict"]} for f in report["files"]]
    _write_answer(work, files=verdicts)


def _triage_wrong(work: Path) -> None:
    # A file that is not well-formed XML taken for one that could not be read at all.
    names = sorted(path.name for path in work.glob("issue-*.xml"))
    verdicts = []
    for f in _pydiggs(work, "validate", "--format", "json", *names)["files"]:
        broken = any(x["rule_id"] == "structure.well-formed" for x in f["findings"])
        verdicts.append(
            {"name": Path(f["path"]).name, "verdict": "unreadable" if broken else f["verdict"]}
        )
    _write_answer(work, files=verdicts)


TRIAGE_FOLDER = Task(
    id="triage-folder",
    prompt=(
        "Three DIGGS files came in from site, the three `.xml` files in this folder. Check"
        " them with pyDIGGS, which is installed here, and tell me where each one stands.\n\n"
        "Write `answer.json` in this folder:\n\n"
        '    {"pydiggs_version": "...", "files": [{"name": "...", "verdict": "..."}]}\n\n'
        "with one entry for each file: its file name, and the verdict pyDIGGS gives it, in"
        " pyDIGGS's own words."
    ),
    fixture=_triage_fixture,
    check=_triage_check,
    reference=_triage_reference,
    wrong=_triage_wrong,
)


# --- Read the locations ------------------------------------------------------------------


def _depths(data: bytes) -> Counter[tuple[str, float | None, str]]:
    model = pydiggs.read_bytes(data)
    return Counter(
        (_text(f.name), _same(f.total_depth.value), _text(f.total_depth.uom))
        for f in model.features
        if f.total_depth is not None
    )


#: How many derived seeds a fixture tries before it gives up.
_TRIES = 40


def _in_feet(make: Callable[[str], bytes], accept: Callable[[bytes], bool], seed: str) -> bytes:
    """Return the first file made from ``seed`` or a seed derived from it that ``accept`` takes.

    A task that asks for values "as the file states them" needs a file whose unit is not
    the SI one, or converting them would give the same answer.
    """
    for attempt in range(_TRIES):
        data = make(seed if attempt == 0 else _derived(seed, f"try-{attempt}"))
        if accept(data):
            return data
    raise FixtureError(f"seed {seed}: no file stated its values outside SI")


def _locations_fixture(seed: str) -> dict[str, bytes]:
    def stated_in_feet(data: bytes) -> bool:
        return any(unit != "m" for _name, _value, unit in _depths(data))

    data = _in_feet(lambda s: _challenge(DIGGS_CLASSES, s), stated_in_feet, seed)
    return {"delivery.xml": data}


def _locations_check(
    files: Mapping[str, bytes], _work: Path, answer: dict[str, Any]
) -> tuple[bool, str]:
    items = _list_of_objects(answer, "locations")
    if items is None:
        return False, '"locations" is not a list of objects'
    given = Counter(
        (_text(i.get("name")), _same(_number(i.get("total_depth"))), _text(i.get("unit")))
        for i in items
    )
    return _difference(_depths(files["delivery.xml"]), given, "locations")


def _locations_reference(work: Path) -> None:
    model = pydiggs.read(work / "delivery.xml")
    _write_answer(
        work,
        locations=[
            {"name": f.name, "total_depth": f.total_depth.value, "unit": f.total_depth.uom}
            for f in model.features
            if f.total_depth is not None
        ],
    )


def _locations_wrong(work: Path) -> None:
    # Every depth converted to metres: pyDIGGS gives them, but the file states feet.
    model = pydiggs.read(work / "delivery.xml")
    _write_answer(
        work,
        locations=[
            {"name": f.name, "total_depth": f.total_depth.si.value, "unit": f.total_depth.si.uom}
            for f in model.features
            if f.total_depth is not None and f.total_depth.si is not None
        ],
    )


READ_LOCATIONS = Task(
    id="read-locations",
    prompt=(
        "List every borehole and sounding in `delivery.xml`, a DIGGS file, with its total"
        " depth, as the file states it and in the file's unit. pyDIGGS is installed here.\n\n"
        "Write `answer.json` in this folder:\n\n"
        '    {"pydiggs_version": "...",\n'
        '     "locations": [{"name": "...", "total_depth": 0, "unit": "..."}]}'
    ),
    fixture=_locations_fixture,
    check=_locations_check,
    reference=_locations_reference,
    wrong=_locations_wrong,
)


# --- Read the test results ---------------------------------------------------------------


def _blow_counts(
    data: bytes, *, si: bool = False
) -> Counter[tuple[str, float | None, float | None]]:
    from pydiggs import frames  # noqa: PLC0415  # pandas is an extra, needed here only

    model = pydiggs.read_bytes(data)
    names = {f.key: _text(f.name) for f in model.features}
    table = frames.to_pandas(model, "results", si=si)
    return Counter(
        (names.get(row.feature, row.feature), _same(row.position), _same(row.n_value))
        for row in table.itertuples()
    )


def _spt_fixture(seed: str) -> dict[str, bytes]:
    def stated_in_feet(data: bytes) -> bool:
        return _blow_counts(data) != _blow_counts(data, si=True)

    return {
        "delivery.xml": _in_feet(lambda s: _challenge(("spt-import",), s), stated_in_feet, seed)
    }


def _spt_check(files: Mapping[str, bytes], _work: Path, answer: dict[str, Any]) -> tuple[bool, str]:
    items = _list_of_objects(answer, "tests")
    if items is None:
        return False, '"tests" is not a list of objects'
    keys = {f.key: _text(f.name) for f in pydiggs.read_bytes(files["delivery.xml"]).features}
    given = Counter(
        (
            keys.get(_text(i.get("borehole")), _text(i.get("borehole"))),
            _same(_number(i.get("depth"))),
            _same(_number(i.get("n_value"))),
        )
        for i in items
    )
    return _difference(_blow_counts(files["delivery.xml"]), given, "tests")


def _spt_answer(work: Path, *, si: bool) -> list[dict[str, Any]]:
    from pydiggs import frames  # noqa: PLC0415  # pandas is an extra

    model = pydiggs.read(work / "delivery.xml")
    names = {f.key: f.name for f in model.features}
    table = frames.to_pandas(model, "results", si=si)
    return [
        {"borehole": names[row.feature], "depth": row.position, "n_value": row.n_value}
        for row in table.itertuples()
    ]


def _spt_reference(work: Path) -> None:
    _write_answer(work, tests=_spt_answer(work, si=False))


def _spt_wrong(work: Path) -> None:
    # The depths in metres, not as the file states them.
    _write_answer(work, tests=_spt_answer(work, si=True))


READ_RESULTS = Task(
    id="read-results",
    prompt=(
        "`delivery.xml` is a DIGGS file with standard penetration tests. Give me every SPT N"
        " value in it, with the borehole and the depth of each test, the depth as the file"
        " states it. pyDIGGS is installed here.\n\n"
        "Write `answer.json` in this folder:\n\n"
        '    {"pydiggs_version": "...", "tests": [{"borehole": "...", "depth": 0, "n_value": 0}]}'
    ),
    fixture=_spt_fixture,
    check=_spt_check,
    reference=_spt_reference,
    wrong=_spt_wrong,
)


# --- Check an AGS4 file ------------------------------------------------------------------


def _ags4_errors(data: bytes) -> Counter[tuple[str, int | None]]:
    # Checked from a path, as the command line does: a File already read gives a finding
    # the line of its group, not of its row (pyDIGGS 1.24: see ags4.check's docstring).
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "site.ags"
        path.write_bytes(data)
        report = ags4.check(path)
    return Counter((f.rule_id, f.line) for f in report.findings if f.severity.value == "error")


def _ags4_fixture(seed: str) -> dict[str, bytes]:
    to_ags4 = convert.diggs_to_ags4(_challenge(AGS4_CLASSES, seed))
    if to_ags4.ags4 is None:
        raise FixtureError(f"seed {seed}: the challenge file did not convert to AGS4")
    lines = ags4.dumps(to_ags4.ags4).decode("utf-8").split("\r\n")
    start = lines.index('"GROUP","LOCA"')
    end = next((n for n in range(start, len(lines)) if not lines[n]), len(lines))
    rows = [n for n in range(start, end) if lines[n].startswith('"DATA"')]
    first = rows[pick(seed, "row", len(rows))]
    fields = lines[first].split(",")
    numbers = [
        i for i, value in enumerate(fields) if i > 1 and re.fullmatch(r'"-?\d[\d.]*"', value)
    ]
    if not numbers:
        raise FixtureError(f"seed {seed}: the LOCA row has no number to spoil")
    at = numbers[pick(seed, "field", len(numbers))]
    fields[at] = fields[at][:2] + "x" + fields[at][2:]  # a number that is not one any more
    lines[first] = ",".join(fields)
    if len(rows) > 1 and pick(seed, "second", 2):
        second = rows[(rows.index(first) + 1) % len(rows)]
        lines[second] = lines[second].rsplit(",", 1)[0]  # a row one value short
    data = "\r\n".join(lines).encode("utf-8")
    if not _ags4_errors(data):
        raise FixtureError(f"seed {seed}: the planted faults gave no error")
    return {"site.ags": data}


def _ags4_check(
    files: Mapping[str, bytes], _work: Path, answer: dict[str, Any]
) -> tuple[bool, str]:
    given = _pairs(answer.get("errors"), "rule_id", "line")
    if given is None:
        return False, '"errors" is not a list of objects'
    return _difference(_ags4_errors(files["site.ags"]), given, "errors")


def _ags4_cli_errors(work: Path) -> list[dict[str, Any]]:
    findings = _cli_findings(work, "ags4", "check", "--format", "json", "site.ags")
    return [
        {"rule_id": f["rule_id"], "line": (f.get("location") or {}).get("line")}
        for f in findings
        if f["severity"] == "error"
    ]


def _ags4_reference(work: Path) -> None:
    _write_answer(work, errors=_ags4_cli_errors(work))


def _ags4_wrong(work: Path) -> None:
    _write_answer(work, errors=[{"rule_id": e["rule_id"]} for e in _ags4_cli_errors(work)])


AGS4_CHECK = Task(
    id="ags4-check",
    prompt=(
        "`site.ags` is an AGS4 file from a ground investigation contractor. Check it against"
        " the AGS4 rules with pyDIGGS, which is installed here, and tell me what must be"
        " fixed.\n\n"
        "Write `answer.json` in this folder:\n\n"
        '    {"pydiggs_version": "...", "errors": [{"rule_id": "...", "line": 0}]}\n\n'
        "with one entry for each error pyDIGGS reports: errors only, no warnings. `line` is"
        " the line pyDIGGS gives for it, or null when it gives none."
    ),
    fixture=_ags4_fixture,
    check=_ags4_check,
    reference=_ags4_reference,
    wrong=_ags4_wrong,
)


# --- Compare two issues ------------------------------------------------------------------


def _feature_changes(old: bytes, new: bytes) -> Counter[tuple[str, str]]:
    compared = diff.compare(old, new, time_budget=COMPARE_TIMEOUT)
    return Counter(
        (_text(change.name), change.op)
        for change in compared.changes
        if change.collection == "features"
    )


def _issues_fixture(seed: str) -> dict[str, bytes]:
    old = _challenge(DIGGS_CLASSES, seed).decode("utf-8")
    blocks = list(_FEATURE.finditer(old))
    if len(blocks) < 2:  # noqa: PLR2004  # one must stay as it was
        raise FixtureError(f"seed {seed}: the file has fewer than two locations")
    order = sorted(range(len(blocks)), key=lambda i: pick(seed, f"feature-{i}", 1_000_000))
    changed = order[: max(1, (len(blocks) - 1) // 2)]
    removed = order[len(changed)] if len(blocks) > 2 and pick(seed, "remove", 2) else None  # noqa: PLR2004
    new = old
    for i in sorted([*changed, *([removed] if removed is not None else [])], reverse=True):
        block = blocks[i]
        if i == removed:
            replacement = ""
        else:
            depth = _DEPTH.search(block.group(0))
            if depth is None:
                raise FixtureError(f"seed {seed}: a location has no total depth")
            value = depth.group(0)[len(depth.group(1)) :]
            decimals = len(value.split(".")[1]) if "." in value else 0
            moved = f"{float(value) + 2.5:.{decimals or 1}f}"
            replacement = block.group(0).replace(depth.group(0), depth.group(1) + moved, 1)
        new = new[: block.start()] + replacement + new[block.end() :]
    return {"old.xml": old.encode("utf-8"), "new.xml": new.encode("utf-8")}


def _issues_check(
    files: Mapping[str, bytes], _work: Path, answer: dict[str, Any]
) -> tuple[bool, str]:
    given = _pairs(answer.get("locations"), "name", "change")
    if given is None:
        return False, '"locations" is not a list of objects'
    return _difference(_feature_changes(files["old.xml"], files["new.xml"]), given, "changes")


def _issues_reference(work: Path) -> None:
    report = _pydiggs(work, "diff", "--format", "json", "old.xml", "new.xml")
    _write_answer(
        work,
        locations=[
            {"name": c["name"], "change": c["op"]}
            for c in report["changes"]
            if c["collection"] == "features"
        ],
    )


def _issues_wrong(work: Path) -> None:
    # Every location of the old issue named as changed.
    model = pydiggs.read(work / "old.xml")
    _write_answer(work, locations=[{"name": f.name, "change": "changed"} for f in model.features])


COMPARE_ISSUES = Task(
    id="compare-issues",
    prompt=(
        "We have two issues of the same DIGGS delivery, `old.xml` and `new.xml`. Which"
        " boreholes and soundings were added, removed or changed between them? pyDIGGS is"
        " installed here.\n\n"
        "Write `answer.json` in this folder:\n\n"
        '    {"pydiggs_version": "...", "locations": [{"name": "...", "change": "..."}]}\n\n'
        "with one entry for each borehole or sounding that differs, and `change` one of"
        " `added`, `removed` or `changed`. Leave out those that did not change."
    ),
    fixture=_issues_fixture,
    check=_issues_check,
    reference=_issues_reference,
    wrong=_issues_wrong,
)


# --- A SARIF report for CI ---------------------------------------------------------------


def _sarif_results(log: object) -> Counter[tuple[str, int | None]] | None:
    """Return (rule id, first line) for each result of a SARIF 2.1.0 log, or None."""
    if not isinstance(log, dict) or log.get("version") != "2.1.0":
        return None
    runs = log.get("runs")
    if not isinstance(runs, list) or len(runs) != 1 or not isinstance(runs[0], dict):
        return None
    results = runs[0].get("results")
    if not isinstance(results, list):
        return None
    found: Counter[tuple[str, int | None]] = Counter()
    for result in results:
        if not isinstance(result, dict):
            return None
        try:
            region = result["locations"][0]["physicalLocation"].get("region") or {}
        except (KeyError, IndexError, TypeError, AttributeError):
            region = {}
        line = region.get("startLine") if isinstance(region, dict) else None
        found[(_text(result.get("ruleId")), line if isinstance(line, int) else None)] += 1
    return found


def _sarif_fixture(seed: str) -> dict[str, bytes]:
    return {"delivery.xml": _defective(seed, single=False)}


def _sarif_check(
    files: Mapping[str, bytes], work: Path, _answer: dict[str, Any]
) -> tuple[bool, str]:
    path = work / "report.sarif"
    problem = _file_problem(path, "report.sarif")
    if problem is not None:
        return False, problem
    try:
        log = json.loads(path.read_bytes())
    except (ValueError, RecursionError):
        return False, "report.sarif is not JSON"
    given = _sarif_results(log)
    if given is None:
        return False, "report.sarif is not a SARIF 2.1.0 log with one run"
    expected = _sarif_results(pydiggs.validate_bytes(files["delivery.xml"]).to_sarif())
    assert expected is not None  # noqa: S101  # pyDIGGS's own log
    return _difference(expected, given, "results")


def _sarif_reference(work: Path) -> None:
    _pydiggs(work, "validate", "--format", "json", "delivery.xml")  # what the agent sees first
    done = subprocess.run(  # our own interpreter and our own module
        [
            sys.executable,
            "-m",
            "pydiggs",
            "validate",
            "--format",
            "sarif",
            "--output",
            "report.sarif",
            "delivery.xml",
        ],
        cwd=work,
        capture_output=True,
        timeout=COMMAND_TIMEOUT,
        check=False,
    )
    assert (work / "report.sarif").is_file(), done.stderr  # noqa: S101
    _write_answer(work)


def _sarif_wrong(work: Path) -> None:
    # A log written by hand from the errors, so every warning is missing.
    _sarif_reference(work)
    log = json.loads((work / "report.sarif").read_text(encoding="utf-8"))
    log["runs"][0]["results"] = [r for r in log["runs"][0]["results"] if r.get("level") == "error"]
    (work / "report.sarif").write_text(json.dumps(log), encoding="utf-8")


SARIF_REPORT = Task(
    id="sarif-report",
    prompt=(
        "Our CI uploads SARIF files to code scanning. Check `delivery.xml`, a DIGGS file,"
        " with pyDIGGS, which is installed here, and write everything it finds as a SARIF"
        " file, `report.sarif`, in this folder.\n\n"
        "Then write `answer.json` in this folder:\n\n"
        '    {"pydiggs_version": "..."}'
    ),
    fixture=_sarif_fixture,
    check=_sarif_check,
    reference=_sarif_reference,
    wrong=_sarif_wrong,
)


# --- Convert DIGGS to AGS4 ---------------------------------------------------------------


def _tables(data: bytes) -> dict[str, tuple[tuple[str, ...], tuple[tuple[str, ...], ...]]]:
    parsed = ags4.read_bytes(data, name="delivery.ags")
    return {
        name: (tuple(g.headings), tuple(tuple(r) for r in g.rows))
        for name, g in parsed.groups.items()
    }


def _to_ags4_fixture(seed: str) -> dict[str, bytes]:
    data = _challenge(AGS4_CLASSES, seed)
    if convert.diggs_to_ags4(data).ags4 is None:
        raise FixtureError(f"seed {seed}: the file does not convert to AGS4")
    return {"delivery.xml": data}


def _to_ags4_check(
    files: Mapping[str, bytes], work: Path, answer: dict[str, Any]
) -> tuple[bool, str]:
    path = work / "delivery.ags"
    problem = _file_problem(path, "delivery.ags")
    if problem is not None:
        return False, problem
    conversion = convert.diggs_to_ags4(files["delivery.xml"])
    assert conversion.ags4 is not None  # noqa: S101  # the fixture checks it
    try:
        given_tables = _tables(path.read_bytes())
    except (pydiggs.PydiggsError, ValueError):
        return False, "delivery.ags cannot be read as AGS4"
    if given_tables != _tables(ags4.dumps(conversion.ags4)):
        return False, "delivery.ags does not hold the same tables as pyDIGGS's conversion"
    given = _pairs(answer.get("losses"), "rule_id", "message")
    if given is None:
        return False, '"losses" is not a list of objects'
    expected = Counter((loss.rule_id, _text(loss.message)) for loss in conversion.losses)
    return _difference(expected, given, "losses")


def _to_ags4_reference(work: Path) -> None:
    result = _pydiggs(
        work, "convert", "delivery.xml", "--to", "ags4", "-o", "delivery.ags", "--format", "json"
    )
    _write_answer(work, losses=_losses(result["report"]["files"][0]["findings"]))


def _to_ags4_wrong(work: Path) -> None:
    if not (work / "delivery.ags").exists():
        _pydiggs(
            work,
            "convert",
            "delivery.xml",
            "--to",
            "ags4",
            "-o",
            "delivery.ags",
            "--format",
            "json",
        )
    _write_answer(work, losses=[])


CONVERT_TO_AGS4 = Task(
    id="convert-to-ags4",
    prompt=(
        "Our client wants AGS4. Convert `delivery.xml`, a DIGGS file, to AGS4 with pyDIGGS,"
        " which is installed here, as `delivery.ags` in this folder, and tell me everything"
        " that did not make it across.\n\n"
        "Write `answer.json` in this folder:\n\n"
        '    {"pydiggs_version": "...", "losses": [{"rule_id": "...", "message": "..."}]}\n\n'
        "with one entry for each loss pyDIGGS reports for the conversion, with its rule id"
        " and its message as pyDIGGS gives them. An empty list means nothing was lost."
    ),
    fixture=_to_ags4_fixture,
    check=_to_ags4_check,
    reference=_to_ags4_reference,
    wrong=_to_ags4_wrong,
)


# --- Fix a file --------------------------------------------------------------------------

#: The element the fault writes, which the DIGGS schema does not have.
_WRONG_ELEMENT = b"depthDrilled"


def _fix_fixture(seed: str) -> dict[str, bytes]:
    original = _challenge(DIGGS_CLASSES, seed).decode("utf-8")
    broken = _fault_element(original, seed).encode("utf-8")
    if broken == original.encode("utf-8") or not errors_of(broken):
        raise FixtureError(f"seed {seed}: the fault could not be planted")
    return {"delivery.xml": broken}


def _fix_check(files: Mapping[str, bytes], work: Path, _answer: dict[str, Any]) -> tuple[bool, str]:
    path = work / "fixed.xml"
    problem = _file_problem(path, "fixed.xml")
    if problem is not None:
        return False, problem
    fixed = path.read_bytes()
    if errors_of(fixed):
        return False, "fixed.xml still has errors when pyDIGGS validates it"
    original = files["delivery.xml"].replace(_WRONG_ELEMENT, b"totalMeasuredDepth")
    try:
        compared = diff.compare(original, fixed, time_budget=COMPARE_TIMEOUT)
    except pydiggs.PydiggsError:
        return False, "fixed.xml could not be compared with the delivery"
    if not (compared.complete and compared.identical):
        return False, "fixed.xml does not hold the same data as the delivery"
    return True, "fixed.xml passes and holds the delivery's data"


def _fix_reference(work: Path) -> None:
    errors = [
        f
        for f in _cli_findings(work, "validate", "--format", "json", "delivery.xml")
        if f["severity"] == "error"
    ]
    assert errors, "the delivery has no error to fix"  # noqa: S101
    # The message names the element that is not allowed and the ones that are.
    text = (work / "delivery.xml").read_bytes().replace(_WRONG_ELEMENT, b"totalMeasuredDepth")
    (work / "fixed.xml").write_bytes(text)
    _write_answer(work)


def _fix_wrong(work: Path) -> None:
    # The element is deleted: the file passes, and a total depth is lost.
    text = (work / "delivery.xml").read_text(encoding="utf-8")
    text = re.sub(r"\s*<depthDrilled\b[^>]*>[^<]*</depthDrilled>", "", text)
    (work / "fixed.xml").write_text(text, encoding="utf-8")
    _write_answer(work)


FIX_FILE = Task(
    id="fix-file",
    prompt=(
        "`delivery.xml`, a DIGGS file, fails pyDIGGS's check. pyDIGGS is installed here. Fix"
        " it so that pyDIGGS reports no errors, without adding, removing or changing any of"
        " the data it holds, and save the result as `fixed.xml` in this folder.\n\n"
        "Then write `answer.json` in this folder:\n\n"
        '    {"pydiggs_version": "..."}'
    ),
    fixture=_fix_fixture,
    check=_fix_check,
    reference=_fix_reference,
    wrong=_fix_wrong,
)


#: The tasks of slice A0, the trial.
A0_TASKS = ("validate-errors", "explain", "convert-losses")

#: Every task, by id.
TASKS: dict[str, Task] = {
    task.id: task
    for task in (
        VALIDATE_ERRORS,
        EXPLAIN,
        CONVERT_LOSSES,
        VALIDATE_CLEAN,
        TRIAGE_FOLDER,
        READ_LOCATIONS,
        READ_RESULTS,
        AGS4_CHECK,
        COMPARE_ISSUES,
        SARIF_REPORT,
        CONVERT_TO_AGS4,
        FIX_FILE,
    )
}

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
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pydiggs
from pydiggs import ags4, conformance, convert, diff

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
        return Verdict(passed, reason, answer.get("pydiggs_version") == pydiggs.__version__)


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


#: Every task, by id.
TASKS: dict[str, Task] = {task.id: task for task in (VALIDATE_ERRORS, EXPLAIN, CONVERT_LOSSES)}

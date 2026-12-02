"""The ``source-file`` stage: questions only the exporter's file answers (suite 1.0-beta.4).

A pairwise import challenge asks, besides the seed's questions, up to five ``file.*``
questions about the exporter's file as it is written, where it differs from the suite's
own file of the same seed. The stage is advisory, nothing of its key is stored, and the
matrix shows a passed stage as ``read-as-written``.
"""

from __future__ import annotations

import csv
import dataclasses
import hashlib
import html
import io
import json
import re
from decimal import Decimal
from pathlib import Path

import jsonschema
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

import pydiggs
from pydiggs import conformance
from pydiggs.conformance import _challenge, _matrix, _registry, _source_file
from pydiggs.conformance._facts import Question
from pydiggs.conformance._grade import _judge
from pydiggs.errors import DocumentError

ROOT = Path(__file__).resolve().parents[1]
PACKAGED = ROOT / "src" / "pydiggs" / "conformance"
#: Metres per unit, for rewriting a total depth into another unit.
METRES = {"m": Decimal(1), "ft": Decimal("0.3048"), "mm": Decimal("0.001")}


def _export(family: str = "spt", seed: str = "demo") -> conformance.Challenge:
    return conformance.new(f"{family}-export", product="LogA", version="2.0", seed=seed)


def _rewritten(xml: bytes, prefix: str, unit: str | None = None) -> bytes:
    """``xml`` with every ``gml:id`` renamed and, with ``unit``, total depths in that unit.

    A correct export written by another product: the ids are its own, and it may state
    its depths in any unit. The values are converted exactly enough to stay within the
    tolerance of the export class.
    """
    text = xml.decode("utf-8")
    ids = set(re.findall(r'gml:id="([^"]+)"', text))
    for ident in sorted(ids, key=len, reverse=True):
        text = text.replace(f'gml:id="{ident}"', f'gml:id="{prefix}{ident}"')
        text = text.replace(f'"#{ident}"', f'"#{prefix}{ident}"')
    if unit is not None:

        def convert(match: re.Match[str]) -> str:
            given_unit, value = match.group(1), Decimal(match.group(2))
            metres = value * METRES[given_unit]
            return f'<totalMeasuredDepth uom="{unit}">{metres / METRES[unit]:.6f}<'

        text = re.sub(r'<totalMeasuredDepth uom="([^"]+)">([^<]+)<', convert, text)
    return text.encode("utf-8")


def _depth_unit(xml: bytes) -> str:
    found = re.search(rb'<totalMeasuredDepth uom="([^"]+)"', xml)
    assert found is not None
    return found.group(1).decode()


def _pair(
    export: conformance.Challenge, xml: bytes, *, product: str = "Viewer", version: str = "7"
) -> conformance.Challenge:
    graded = conformance.grade(export, xml)
    assert graded.passed, graded.to_text()
    return conformance.new(
        f"{export.info.family}-import",
        product=product,
        version=version,
        from_export=graded.to_json().encode(),
        export=xml,
    )


def _seed_answers(challenge: conformance.Challenge) -> dict[str, str]:
    """The right answers to the seed's questions: what the suite's own key gives."""
    asked = _registry.questions(challenge.dataset(), challenge.stream)
    return {q.id: q.expected for q in asked}


def _file_answers(challenge: conformance.Challenge) -> dict[str, str]:
    asked = _source_file.questions(
        challenge.dataset(),
        challenge.files["challenge.xml"],
        suite=challenge.suite_version,
        product=(challenge.product_name, challenge.product_version),
    )
    return {q.id: q.expected for q in asked}


def _grade(challenge: conformance.Challenge, answers: dict[str, str]) -> conformance.Result:
    return conformance.grade(challenge, json.dumps(answers).encode())


def _rows(challenge: conformance.Challenge) -> list[dict[str, str]]:
    text = challenge.files["answers.csv"].decode("utf-8")
    return list(csv.DictReader(io.StringIO(text, newline="")))


# --- what is asked ---------------------------------------------------------------------


def test_an_export_with_its_own_ids_is_asked_about_them() -> None:
    export = _export()
    xml = _rewritten(export.reference(), "a-")
    pair = _pair(export, xml)
    asked = [r for r in _rows(pair) if r["question_id"].startswith("file.")]
    assert 3 <= len(asked) <= _source_file.MOST
    assert [r["question_id"] for r in asked] == [f"file.{n}" for n in range(1, len(asked) + 1)]
    # A question names its location, never its answer.
    for row in asked:
        assert row["answer"] == "" and "a-" not in row["question"]
    result = _grade(pair, {**_seed_answers(pair), **_file_answers(pair)})
    stage = result.stage("source-file")
    assert (stage.status, stage.required, stage.passed) == ("pass", False, len(asked))
    assert result.passed


def test_the_seeds_questions_and_answers_are_unchanged() -> None:
    export = _export()
    pair = _pair(export, _rewritten(export.reference(), "a-"))
    plain = conformance.new("spt-import", product="Viewer", version="7", seed="demo")
    seed_rows = _rows(plain)
    assert _rows(pair)[: len(seed_rows)] == seed_rows


def test_the_reference_file_as_the_export_has_nothing_to_ask() -> None:
    export = _export()
    pair = _pair(export, export.reference())
    assert not [r for r in _rows(pair) if r["question_id"].startswith("file.")]
    assert "no `file.` questions" in pair.files["README.md"].decode()
    result = _grade(pair, _seed_answers(pair))
    stage = result.stage("source-file")
    assert (stage.status, stage.passed, stage.total, stage.items) == ("not-run", 0, 0, ())
    assert result.passed
    assert _source_file.NOT_RUN in result.to_text()
    assert html.escape(_source_file.NOT_RUN) in result.to_html()


def test_the_stage_never_decides_the_verdict() -> None:
    export = _export()
    pair = _pair(export, _rewritten(export.reference(), "a-"))
    wrong = dict.fromkeys(_file_answers(pair), "nothing")
    result = _grade(pair, {**_seed_answers(pair), **wrong})
    assert result.stage("source-file").status == "fail"
    assert result.passed
    assert "NOT MET (advisory)" in result.to_text()
    failing = _grade(pair, {})
    assert not failing.passed
    assert failing.stage("source-file").status == "fail"


def test_a_failed_question_shows_the_expected_value() -> None:
    export = _export()
    pair = _pair(export, _rewritten(export.reference(), "a-"))
    expected = _file_answers(pair)
    result = _grade(pair, _seed_answers(pair))
    items = {item.id: item for item in result.stage("source-file").items}
    assert set(items) == set(expected)
    for qid, item in items.items():
        assert item.check == "conformance.answer-missing"
        assert item.expected == expected[qid]


def test_an_identifier_or_a_unit_is_exact_and_a_number_has_the_answer_tolerance() -> None:
    question = Question("file.1", "source-file", "exact", "?", "", "boring-1")
    judge = _judge
    assert judge(question, "boring-1").status == "found"
    assert judge(question, "Boring-1").status == "differs"
    number = Question("file.2", "source-file", "number", "?", "", "12.50", 0.1)
    assert judge(number, "12.5").status == "found"
    assert judge(number, "12.6").status == "found"
    assert judge(number, "12.7").status == "differs"


def test_units_and_values_as_written_are_asked_when_the_unit_differs() -> None:
    export = _export()
    xml = export.reference()
    unit = "mm" if _depth_unit(xml) != "mm" else "m"
    rewritten = _rewritten(xml, "", unit)
    drawn = _source_file.drawn(
        export.dataset(), rewritten, suite=export.suite_version, product=("Viewer", "7")
    )
    kinds = {cid.split("/")[0] for cid, _q in drawn}
    assert kinds <= {"depth-unit", "depth-as-written"} and kinds
    for cid, question in drawn:
        if cid.startswith("depth-unit/"):
            assert question.expected == unit
        else:
            assert question.kind == "number" and Decimal(question.expected)


# --- deterministic, and bound to the bytes ---------------------------------------------


def test_the_same_export_and_product_ask_the_same_questions() -> None:
    export = _export()
    xml = _rewritten(export.reference(), "a-", "mm")
    one, two = _pair(export, xml), _pair(export, xml)
    assert one.files["answers.csv"] == two.files["answers.csv"]
    other = _pair(export, xml, product="Another")
    assert _file_answers(other)  # another product may be asked other facts, never none


def test_verify_reproduces_the_stage(tmp_path: Path) -> None:
    export = _export()
    xml = _rewritten(export.reference(), "a-", "mm")
    pair = _pair(export, xml)
    folder = pair.write(tmp_path / "pair")
    answers = json.dumps({**_seed_answers(pair), **_file_answers(pair)}).encode()
    (folder / "answers.json").write_bytes(answers)
    evidence = conformance.grade(folder, folder / "answers.json").to_dict()
    assert evidence["stages"][-1]["id"] == "source-file"
    assert conformance.verify(evidence, folder, folder / "answers.json").ok
    evidence["stages"][-1]["status"] = "fail"
    assert conformance.verify(evidence, folder, folder / "answers.json").differences == ("stages",)


def test_nothing_of_the_key_is_stored() -> None:
    export = _export()
    xml = _rewritten(export.reference(), "zz-", "mm")
    pair = _pair(export, xml)
    expected = set(_file_answers(pair).values())
    assert expected
    manifest = pair.files["challenge.json"].decode()
    answers = pair.files["answers.csv"].decode()
    for value in expected:
        assert value not in manifest
    for row in _rows(pair):
        assert row["answer"] == ""
        if row["question_id"].startswith("file."):
            assert row["unit"] == ""
            assert not [value for value in expected if len(value) > 3 and value in row["question"]]
    assert not [value for value in expected if len(value) > 3 and value in answers]
    plain = _challenge._make(
        pair.info, "Viewer", "7", pair.seed, pair.suite_version, source=pair.source_export
    )
    # The manifest adds only the record of which facts are asked: ids, never answers.
    keys = set(json.loads(plain.files["challenge.json"])) | {"source_file"}
    assert set(json.loads(manifest)) == keys
    for cid in json.loads(manifest)["source_file"]:
        assert cid in _source_file.candidates(
            pydiggs.read_bytes(pair.files["challenge.xml"]), _source_file._names(pair.dataset())
        )


@settings(max_examples=6, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(seed=st.from_regex(r"[a-z0-9]{1,8}", fullmatch=True))
def test_answers_for_one_export_never_pass_anothers_stage(seed: str) -> None:
    export = _export(seed=seed)
    reference = export.reference()
    units = [u for u in ("m", "ft", "mm") if u != _depth_unit(reference)]
    first = _pair(export, _rewritten(reference, "one-", units[0]))
    second = _pair(export, _rewritten(reference, "two-", units[1]))
    seed_answers = _seed_answers(first)
    for mine, theirs in ((first, second), (second, first)):
        own = _grade(mine, {**seed_answers, **_file_answers(mine)})
        assert own.stage("source-file").status == "pass"
        borrowed = _grade(theirs, {**seed_answers, **_file_answers(mine)})
        assert borrowed.stage("source-file").status == "fail"
        assert borrowed.passed  # the verdict is the seed's questions'
    # Answers built from the seed alone (the suite's own file) fail every file question.
    for pair in (first, second):
        drawn = _source_file.drawn(
            pair.dataset(),
            pair.files["challenge.xml"],
            suite=pair.suite_version,
            product=(pair.product_name, pair.product_version),
        )
        ours = _source_file.candidates(
            pydiggs.read_bytes(pair.reference()), _source_file._names(pair.dataset())
        )
        from_seed = {q.id: ours[cid].expected for cid, q in drawn if cid in ours}
        stage = _grade(pair, {**seed_answers, **from_seed}).stage("source-file")
        assert (stage.status, stage.passed) == ("fail", 0)


# --- the evidence and the matrix -------------------------------------------------------


def _folders(
    base: Path, xml_of: str, *, file_answers: str = "right"
) -> tuple[conformance.Challenge, Path, Path]:
    """An exporter's folder and an importer's pairwise folder, each graded, under ``base``.

    ``xml_of`` is ``reference`` (the suite's own file as the export) or ``rewritten`` (ids
    and a unit of the exporter's own); ``file_answers`` is ``right``, ``wrong`` or ``none``.
    """
    export = _export()
    a = export.write(base / "a-spt-export")
    reference = export.reference()
    xml = reference if xml_of == "reference" else _rewritten(reference, "a-", "mm")
    (a / "export.xml").write_bytes(xml)
    (a / "evidence.json").write_text(
        conformance.grade(a, a / "export.xml").to_json() + "\n", encoding="utf-8"
    )
    pair = conformance.new(
        "spt-import", product="Viewer", version="7", from_export=a / "evidence.json"
    )
    b = pair.write(base / "b-spt-import")
    given = _seed_answers(pair)
    if file_answers == "right":
        given |= _file_answers(pair)
    elif file_answers == "wrong":
        given |= dict.fromkeys(_file_answers(pair), "x")
    lines = ["question_id,answer", *(f'{key},"{value}"' for key, value in given.items())]
    (b / "answers.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (b / "evidence.json").write_text(
        conformance.grade(b, b / "answers.csv").to_json() + "\n", encoding="utf-8"
    )
    return pair, a, b


def _schema(name: str) -> dict[str, object]:
    return dict(json.loads((PACKAGED / name).read_text("utf-8")))


@pytest.mark.parametrize(
    ("xml_of", "file_answers", "status", "note"),
    [
        ("rewritten", "right", "read-as-written", None),
        ("rewritten", "wrong", "read", _matrix.NOTE_FAILED),
        ("reference", "none", "read", _matrix.NOTE_NOT_RUN),
    ],
)
def test_the_matrix_says_read_as_written_only_when_the_stage_passed(
    tmp_path: Path, xml_of: str, file_answers: str, status: str, note: str | None
) -> None:
    _pair_challenge, _a, b = _folders(tmp_path, xml_of, file_answers=file_answers)
    grid = conformance.matrix(tmp_path)
    assert not grid.unverified, [e.reason for e in grid.unverified]
    (trip,) = grid.round_trips()
    assert (trip.status, trip.note) == (status, note)
    assert trip.evidence == "b-spt-import/evidence.json"
    document = grid.to_dict()
    assert document["schema_version"] == conformance.MATRIX_SCHEMA_VERSION == "1.0-beta.2"
    jsonschema.validate(document, _schema(_matrix.MATRIX_SCHEMA_RESOURCE))
    assert document["round_trips"][0]["status"] == status
    assert document["round_trips"][0].get("note") == note
    assert "read-as-written shows the answers came from this file" in grid.round_trip_note
    assert status in grid.to_text() and status in grid.to_markdown() and status in grid.to_html()
    evidence = json.loads((b / "evidence.json").read_text("utf-8"))
    jsonschema.validate(evidence, _schema("diggs-conformance-1.0-beta.4.schema.json"))
    assert evidence["stages"][-1]["id"] == "source-file"


def test_the_released_matrix_schema_is_unchanged() -> None:
    raw = (PACKAGED / "diggs-conformance-matrix-1.0-beta.1.schema.json").read_bytes()
    # pyDIGGS 1.18.0 and 1.19.0 published it; a new value goes in a new version.
    assert hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest() == (
        "73a208eb69f353d4229381d88a047c4dd57d7e3a03906ca2afd3327fd9168002"
    )
    old = _schema("diggs-conformance-matrix-1.0-beta.1.schema.json")
    new = _schema("diggs-conformance-matrix-1.0-beta.2.schema.json")
    statuses = new["properties"]["round_trips"]["items"]["properties"]["status"]["enum"]  # type: ignore[index]
    assert "read-as-written" in statuses
    assert "read-as-written" not in json.dumps(old)


def test_the_evidence_schema_ties_the_stage_to_a_pairwise_import() -> None:
    schema = _schema("diggs-conformance-1.0-beta.4.schema.json")
    export = _export()
    pair = _pair(export, _rewritten(export.reference(), "a-"))
    document = _grade(pair, _seed_answers(pair)).to_dict()
    jsonschema.validate(document, schema)
    stage = document["stages"][-1]
    for bad in ({**stage, "required": True}, {**stage, "status": "not-run", "passed": 1}):
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate({**document, "stages": [*document["stages"][:-1], bad]}, schema)
    plain = {k: v for k, v in document.items() if k != "source_export"}
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(plain, schema)


def test_a_plain_import_challenge_has_no_source_file_stage() -> None:
    plain = conformance.new("spt-import", product="Viewer", version="7", seed="demo")
    result = _grade(plain, _seed_answers(plain))
    assert [s.id for s in result.stages] == ["core", "values", "robustness"]
    assert "file." not in plain.files["answers.csv"].decode()


# --- the record of which facts are asked -----------------------------------------------


def _manifest(folder: Path) -> dict[str, object]:
    return dict(json.loads((folder / "challenge.json").read_bytes()))


def _rewrite_manifest(folder: Path, manifest: dict[str, object]) -> None:
    text = json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"
    (folder / "challenge.json").write_bytes(text.encode("utf-8"))


def _id_without_record(challenge: conformance.Challenge) -> str:
    """The identity as pyDIGGS 1.20.0 worked it out, before ``source_file`` existed."""
    manifest = challenge.manifest
    identity = {key: manifest[key] for key in _challenge.IDENTITY_KEYS}
    identity["source_export"] = manifest["source_export"]
    text = json.dumps(identity, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_the_challenge_records_which_facts_it_asks() -> None:
    export = _export()
    pair = _pair(export, _rewritten(export.reference(), "a-", "mm"))
    drawn = _source_file.drawn(
        pair.dataset(),
        pair.files["challenge.xml"],
        suite=pair.suite_version,
        product=(pair.product_name, pair.product_version),
    )
    assert pair.source_file == tuple(cid for cid, _q in drawn)
    assert pair.manifest["source_file"] == list(pair.source_file)
    # Nothing to ask is recorded too, so a later release cannot start asking.
    same = _pair(export, export.reference())
    assert (same.source_file, same.manifest["source_file"]) == ((), [])
    plain = conformance.new("spt-import", product="Viewer", version="7", seed="demo")
    assert plain.source_file is None and "source_file" not in plain.manifest


def test_a_recorded_choice_is_asked_without_drawing_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    export = _export()
    pair = _pair(export, _rewritten(export.reference(), "a-", "mm"))
    folder = pair.write(tmp_path / "pair")
    right = {**_seed_answers(pair), **_file_answers(pair)}

    def no_draw(*_args: object, **_kwargs: object) -> list[tuple[str, Question]]:
        raise AssertionError("a challenge that records its facts is not drawn again")

    # A release that reads the file differently would draw differently; the record wins.
    monkeypatch.setattr(_source_file, "drawn", no_draw)
    loaded = conformance.load(folder)
    assert loaded.source_file == pair.source_file
    assert loaded.files["challenge.json"] == pair.files["challenge.json"]
    assert loaded.files["answers.csv"] == pair.files["answers.csv"]
    stage = _grade(loaded, right).stage("source-file")
    assert (stage.status, stage.passed) == ("pass", len(pair.source_file or ()))
    # The record decides the order too: file.1 is whatever it names first.
    manifest = _manifest(folder)
    manifest["source_file"] = list(reversed(pair.source_file or ()))
    _rewrite_manifest(folder, manifest)
    reordered = conformance.load(folder)
    assert reordered.source_file == tuple(reversed(pair.source_file or ()))
    # Which facts are asked, and in what order, is part of the identity.
    assert reordered.id != pair.id


def test_a_challenge_made_before_the_record_draws_again(tmp_path: Path) -> None:
    export = _export()
    pair = _pair(export, _rewritten(export.reference(), "a-", "mm"))
    folder = pair.write(tmp_path / "pair")
    manifest = _manifest(folder)
    del manifest["source_file"]  # as pyDIGGS 1.20.0 wrote it
    _rewrite_manifest(folder, manifest)
    loaded = conformance.load(folder)
    assert loaded.source_file == pair.source_file
    # Rebuilt as that release wrote it, so its challenge.sha256 is unchanged.
    assert loaded.files["challenge.json"] == (folder / "challenge.json").read_bytes()
    assert loaded.id == _id_without_record(pair)
    answers = json.dumps({**_seed_answers(pair), **_file_answers(pair)}).encode()
    (folder / "answers.json").write_bytes(answers)
    evidence = conformance.grade(folder, folder / "answers.json").to_dict()
    assert evidence["stages"][-1]["status"] == "pass"
    assert conformance.verify(evidence, folder, folder / "answers.json").ok


@pytest.mark.parametrize(
    "record",
    [
        "file.1",
        [1, 2, 3],
        ["gml-id/a", "gml-id/a", "gml-id/b"],
        ["gml-id/a", "gml-id/b"],
        [f"gml-id/{n}" for n in range(6)],
        ["", "gml-id/a", "gml-id/b"],
    ],
)
def test_a_malformed_record_is_refused(tmp_path: Path, record: object) -> None:
    export = _export()
    folder = _pair(export, _rewritten(export.reference(), "a-", "mm")).write(tmp_path / "p")
    manifest = _manifest(folder)
    manifest["source_file"] = record
    _rewrite_manifest(folder, manifest)
    with pytest.raises(DocumentError, match="source_file") as caught:
        conformance.load(folder)
    assert caught.value.kind == "not-a-challenge"


def test_a_record_in_a_challenge_that_asks_no_file_questions_is_refused(tmp_path: Path) -> None:
    folder = conformance.new("spt-import", product="V", version="7", seed="demo").write(
        tmp_path / "plain"
    )
    manifest = _manifest(folder)
    manifest["source_file"] = []
    _rewrite_manifest(folder, manifest)
    with pytest.raises(DocumentError, match="source_file"):
        conformance.load(folder)


def test_a_recorded_fact_the_file_does_not_give_is_not_run(tmp_path: Path) -> None:
    export = _export()
    pair = _pair(export, _rewritten(export.reference(), "a-", "mm"))
    folder = pair.write(tmp_path / "pair")
    manifest = _manifest(folder)
    manifest["source_file"] = ["gml-id/x", "gml-id/y", "gml-id/z"]
    _rewrite_manifest(folder, manifest)
    loaded = conformance.load(folder)
    assert "file." not in loaded.files["answers.csv"].decode()
    stage = _grade(loaded, _seed_answers(loaded)).stage("source-file")
    assert (stage.status, stage.passed, stage.total) == ("not-run", 0, 0)


@pytest.mark.parametrize("edit", ["emptied", "reordered"])
def test_an_edited_record_is_another_challenge(tmp_path: Path, edit: str) -> None:
    export = _export()
    pair = _pair(export, _rewritten(export.reference(), "a-", "mm"))
    assert pair.id != _id_without_record(pair)
    folder = pair.write(tmp_path / "pair")
    answers = json.dumps({**_seed_answers(pair), **_file_answers(pair)}).encode()
    (folder / "answers.json").write_bytes(answers)
    evidence = conformance.grade(folder, folder / "answers.json").to_dict()
    manifest = _manifest(folder)
    record = list(pair.source_file or ())
    manifest["source_file"] = [] if edit == "emptied" else list(reversed(record))
    _rewrite_manifest(folder, manifest)
    edited = conformance.load(folder)
    assert edited.id != pair.id
    # Evidence graded with the record as made does not verify against the edited one.
    assert not conformance.verify(evidence, folder, folder / "answers.json").ok


def test_a_recorded_fact_the_suites_own_file_answers_alike_is_not_run(tmp_path: Path) -> None:
    export = _export()
    xml = _rewritten(export.reference(), "a-")  # its own ids, the suite's own units
    pair = _pair(export, xml)
    names = _source_file._names(pair.dataset())
    theirs = _source_file.candidates(pydiggs.read_bytes(xml), names)
    ours = _source_file.candidates(pydiggs.read_bytes(export.reference()), names)
    alike = [cid for cid, q in theirs.items() if not _source_file._differs(q, ours.get(cid))]
    assert alike, "the rewritten export keeps some facts as the suite's own file has them"
    record = list(pair.source_file or ())
    assert len(record) >= 3
    folder = pair.write(tmp_path / "pair")
    manifest = _manifest(folder)
    manifest["source_file"] = [alike[0], *record[1:]]
    _rewrite_manifest(folder, manifest)
    loaded = conformance.load(folder)
    assert "file." not in loaded.files["answers.csv"].decode()
    stage = _grade(loaded, _seed_answers(loaded)).stage("source-file")
    assert (stage.status, stage.passed, stage.total) == ("not-run", 0, 0)


def test_grading_asks_the_record_the_identity_names() -> None:
    export = _export()
    pair = _pair(export, _rewritten(export.reference(), "a-", "mm"))
    right = {**_seed_answers(pair), **_file_answers(pair)}
    before = _grade(pair, right).stage("source-file")
    assert before.status == "pass"
    # Replacing the field leaves challenge.json, and so the identity, as they were: the
    # record in challenge.json is what is asked.
    for field in ((), None, tuple(reversed(pair.source_file or ()))):
        changed = dataclasses.replace(pair, source_file=field)
        assert changed.id == pair.id
        stage = _grade(changed, right).stage("source-file")
        assert (stage.status, stage.passed, stage.total) == (
            before.status,
            before.passed,
            before.total,
        )

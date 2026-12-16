"""CLI and official DIGGSml/diggs-examples corpus tests.

Fixtures under ``tests/fixtures/official/`` are synced from
https://github.com/DIGGSml/diggs-examples by ``scripts/sync_reference.py`` (pinned commit
and per-file digests in ``PROVENANCE.toml``).

Layout:
  * ``2.5.a/``, ``2.6/``, ``3.0/`` — schema-valid golden instances
  * ``known_invalid/`` — official examples that are not acceptable Diggs documents today
"""

from __future__ import annotations

from pathlib import Path

import pytest
from lxml import etree

import pydiggs
from pydiggs import detect_diggs_version, validator
from pydiggs.cli import main
from pydiggs.detect import namespace_of_root, schema_path_for

FIXTURES = Path("tests/fixtures/official")
_PKG = Path(pydiggs.__file__).resolve().parent


def _xml_paths(subdir: str) -> list[Path]:
    return sorted((FIXTURES / subdir).glob("*.xml"))


def test_cli_schema_check_success():
    code = main(
        [
            "schema_check",
            "tests/test_files/2.6/No_Error_2_6.xml",
            "--no-output_log",
        ]
    )
    assert code == 0


def test_cli_schema_check_failure():
    code = main(
        [
            "schema_check",
            "tests/test_files/2.6/Schema_Error_1-2_6.xml",
            "--no-output_log",
        ]
    )
    assert code == 1


@pytest.mark.parametrize(
    ("arguments", "command"),
    [
        (["delivery.xml"], "pydiggs validate delivery.xml"),
        (["data/My-Site_1.DIGGS"], "pydiggs validate data/My-Site_1.DIGGS"),
        (["delivery.xml", "--no-output_log"], "pydiggs validate delivery.xml"),
        (["delivery.xml", "--help"], "pydiggs validate delivery.xml"),
        (["site.ags"], "pydiggs ags4 check site.ags"),
        (["tests"], "pydiggs validate tests"),  # a folder that is there
        (["my site.xml"], "pydiggs validate FILE"),  # would need quoting
        (["a\x1b[31m\u202e.xml"], "pydiggs validate FILE"),  # never sent to a terminal again
        (["$(id).xml"], "pydiggs validate FILE"),
        (["data\\delivery.xml"], "pydiggs validate FILE"),  # a POSIX shell drops the backslash
    ],
)
def test_cli_file_without_a_command_says_what_to_type(arguments, command, capsys, monkeypatch):
    # Python 3.14 colours argparse's text when FORCE_COLOR is set, as it is in CI.
    monkeypatch.delenv("FORCE_COLOR", raising=False)
    with pytest.raises(SystemExit) as exc:
        main(arguments)
    assert exc.value.code == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith("usage:")
    error, hint = err.split("\n\n", 1)
    assert "invalid choice" in error
    assert hint.splitlines()[0].endswith(f": {command}")
    assert "validate, serve, ags4, convert, diff" in hint


@pytest.mark.parametrize(
    "arguments",
    [
        ["validate_everything", "x.xml"],
        ["rules"],
        ["--no-output_log"],
        ["schema_check"],
        ["--schema_path=custom.xml", "schema_check"],
        ["--no-output_log", "delivery.xml"],
        ["\0"],
        [""],
        [],
    ],
)
def test_cli_other_mistakes_get_no_hint(arguments, capsys):
    # tests/test_legacy_goldens.py records this output: it does not change.
    with pytest.raises(SystemExit) as exc:
        main(arguments)
    assert exc.value.code == 2
    assert "pydiggs validate" not in capsys.readouterr().err


def test_cli_help_starts_with_the_commands_to_use(capsys, monkeypatch):
    # Someone who reads only the start of the help, as `pydiggs --help | head` does, must
    # find the current commands there (agent-from-docs trial, 2026-12-16).
    monkeypatch.delenv("FORCE_COLOR", raising=False)
    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    assert exc.value.code == 0
    first = capsys.readouterr().out.splitlines()[:20]
    for command in ("validate FILE", "ags4 check FILE", "convert IN -o OUT", "diff OLD NEW"):
        assert any(f"pydiggs {command}" in line for line in first), command


def test_cli_dictionary_and_schematron():
    assert (
        main(
            [
                "dictionary_check",
                "tests/test_files/2.6/No_Error_2_6.xml",
                "--no-output_log",
            ]
        )
        == 0
    )
    assert (
        main(
            [
                "schematron_check",
                "tests/test_files/2.6/No_Error_2_6.xml",
                "--no-output_log",
            ]
        )
        == 0
    )


def test_cli_context_check():
    assert (
        main(
            [
                "context_check",
                "tests/fixtures/official/2.6/DocumentationExample.xml",
                "--no-output_log",
            ]
        )
        == 0
    )


def test_cli_schema_check_25a_auto_detect():
    """Auto-detected 2.5.a must resolve Complete.xsd (not Diggs.xsd)."""
    path = FIXTURES / "2.5.a" / "AtterbergExample.xml"
    assert main(["schema_check", str(path), "--no-output_log"]) == 0


def test_cli_schema_check_30():
    path = FIXTURES / "3.0" / "MWDExample.xml"
    assert main(["schema_check", str(path), "--no-output_log"]) == 0


@pytest.mark.parametrize("path", _xml_paths("2.5.a"), ids=lambda p: p.name)
def test_official_25a_full_feature_corpus(path: Path):
    assert detect_diggs_version(path) == "2.5.a"
    v = validator(str(path), output_log=False)
    assert v.schema_check() is True
    assert v.diggs_version == "2.5.a"
    assert v.dictionary_check() is True
    assert isinstance(v.schematron_check(), bool)
    assert v.context_check() is True


@pytest.mark.parametrize("path", _xml_paths("2.6"), ids=lambda p: p.name)
def test_official_26_full_feature_corpus(path: Path):
    assert detect_diggs_version(path) == "2.6"
    v = validator(str(path), output_log=False)
    assert v.schema_check() is True
    assert v.diggs_version == "2.6"
    assert v.dictionary_check() is True
    assert v.schematron_check() is True
    assert v.context_check() is True


# Official examples that use codes the official dictionaries do not define. pyDIGGS
# reports them, as the official validator does; pin the exact codes so that an upstream
# fix, or a new undefined code, fails this test.
_UNDEFINED_UPSTREAM_CODES = {
    "PorePressureDissipation_Example.xml": frozenset(
        {
            "areaRatio",
            "cloudCover",
            "coneDiameter",
            "depthToWater",
            "geotechnicalEngineer",
            "obstructionType",
            "pushRate",
            "siteName",
        }
    ),
}


@pytest.mark.parametrize("path", _xml_paths("3.0"), ids=lambda p: p.name)
def test_official_30_full_feature_corpus(path: Path):
    assert detect_diggs_version(path) == "3.0.0"
    v = validator(str(path), output_log=False)
    assert v.schema_check() is True
    assert v.diggs_version == "3.0.0"
    undefined = _UNDEFINED_UPSTREAM_CODES.get(path.name, frozenset())
    assert v.dictionary_check() is (not undefined)
    if undefined:
        from pydiggs.dictionary import DictionarySemanticValidator

        result = DictionarySemanticValidator().validate_instance(path)
        errors = [m for m in result.messages if m.severity == "ERROR"]
        assert {m.check for m in errors} == {5}
        assert {m.text.split('"')[1] for m in errors} == undefined
    assert v.schematron_check() is True
    assert v.context_check() is True


# Non-Diggs roots (e.g. gml:CompoundCRS) can "pass" Diggs.xsd only because the
# schema imports GML globals; context_check must still reject them.
_NON_DIGGS_ROOTS = frozenset({"2.6_Temporal_Spatial_CRS_Example.xml"})


@pytest.mark.parametrize("path", _xml_paths("known_invalid"), ids=lambda p: p.name)
def test_official_known_invalid_do_not_silently_pass(path: Path):
    """Official examples that are not acceptable Diggs documents must not pass.

    Prefer ``schema_check() is False``. When XMLSchema accepts a non-Diggs global
    element via GML imports, require ``context_check() is False`` instead.
    """
    v = validator(str(path), output_log=False)
    if path.name in _NON_DIGGS_ROOTS:
        assert v.schema_check() is True  # Diggs.xsd imports GML globals
        assert v.context_check() is False
        return
    assert v.schema_check() is False


def test_detect_diggs_version_profiles():
    assert detect_diggs_version(FIXTURES / "2.5.a" / "AtterbergExample.xml") == "2.5.a"
    assert detect_diggs_version(FIXTURES / "2.6" / "Aeromag.xml") == "2.6"
    assert detect_diggs_version(FIXTURES / "3.0" / "MWDExample.xml") == "3.0.0"
    # An unknown namespace falls back to 3.0.0.
    assert detect_diggs_version(etree.fromstring(b"<root xmlns='http://example.com'/>")) == "3.0.0"


def test_detect_unamespaced_root_uses_default():
    root = etree.fromstring(b"<Diggs/>")
    assert namespace_of_root(root) is None
    assert detect_diggs_version(root) == "3.0.0"


def test_schema_path_for_unknown_raises():
    with pytest.raises(ValueError, match="Unknown DIGGS profile"):
        schema_path_for("9.9.9")


def test_schema_path_for_25a_is_complete_xsd():
    path = schema_path_for("2.5.a")
    assert path.name == "Complete.xsd"
    assert path.is_file()


def test_schematron_and_dictionary_on_diggs_30_cli():
    path = str(FIXTURES / "3.0" / "MWDExample.xml")
    assert main(["dictionary_check", path, "--no-output_log"]) == 0
    assert main(["schematron_check", path, "--no-output_log"]) == 0
    assert main(["context_check", path, "--no-output_log"]) == 0


def test_pore_pressure_26_fixtures_have_no_check12():
    """Local UOM corrections for #220 — no check-12 findings on the three 2.6 files."""
    from pydiggs.dictionary import DictionarySemanticValidator

    names = (
        "PorePressureDissipationOnly.xml",
        "PorePressureDissipation.xml",
        "CPT_and_PorePressureDissipation.xml",
    )
    validator_sem = DictionarySemanticValidator()
    for name in names:
        result = validator_sem.validate_instance(FIXTURES / "2.6" / name)
        assert not any(m.check == 12 for m in result.messages), name


def test_supplement_codes_cover_30_goldens():
    """#221: MWD/Pile golden codes live only in specialized dicts, not properties.xml."""
    import re

    from pydiggs.dictionaries.supplements import MWD_GOLDEN_CODES, PIL_GOLDEN_CODES

    def gml_ids(path: Path) -> set[str]:
        return set(re.findall(r'gml:id="([^"]+)"', path.read_text(encoding="utf-8")))

    main = gml_ids(_PKG / "dictionaries" / "properties.xml")
    mwd = gml_ids(_PKG / "dictionaries" / "codes" / "mwd_properties.xml")
    pil = gml_ids(_PKG / "dictionaries" / "codes" / "pil_properties.xml")
    assert MWD_GOLDEN_CODES.isdisjoint(main)
    assert mwd >= MWD_GOLDEN_CODES
    assert PIL_GOLDEN_CODES.isdisjoint(main)
    assert pil >= PIL_GOLDEN_CODES

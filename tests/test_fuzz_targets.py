"""Smoke-test the actual Atheris callback without a runtime fuzzing dependency."""

import runpy
from pathlib import Path

import pytest

FUZZ = Path(__file__).resolve().parent / "fuzz"


@pytest.fixture
def exercise():
    return runpy.run_path(str(FUZZ / "targets.py"))["exercise"]


@pytest.mark.parametrize(
    ("name", "module", "method"),
    [
        ("diggs", "diff", "compare"),
        ("ags", "convert", "ags4_to_diggs"),
        ("mapping", "mapping", "check"),
    ],
)
def test_seed_reaches_consumer(exercise, monkeypatch, name, module, method):
    consumer = exercise.__globals__[module]
    function = getattr(consumer, method)
    calls = []

    def record(*args, **kwargs):
        calls.append(True)
        return function(*args, **kwargs)

    monkeypatch.setattr(consumer, method, record)
    exercise((FUZZ / "seeds" / name).read_bytes())
    assert calls == [True]


def test_malformed_inputs_are_normal_but_unexpected_errors_propagate(exercise, monkeypatch):
    brace = b'0<Diggs xmlns="http://diggsml.org/rchema}/6"/>\n'
    for data in [b"", b"0<", brace, b"1\x00", b"2\xff", b"2missing"]:
        exercise(data)

    def fail(*args, **kwargs):
        raise RuntimeError("unexpected")

    monkeypatch.setitem(exercise.__globals__, "validate_bytes", fail)
    exercise(b"0" * 16_385)
    with pytest.raises(RuntimeError, match="unexpected"):
        exercise(b"0" * 16_384)

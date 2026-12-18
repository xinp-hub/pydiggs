"""The OSS-Fuzz Python builder supplies Atheris only in the isolated build."""

import sys

import atheris

with atheris.instrument_imports(include=["targets", "pydiggs"]):
    from targets import exercise

atheris.Setup(sys.argv, exercise)
atheris.Fuzz()

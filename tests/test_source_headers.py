"""Every Python source file of pyDIGGS says whose it is and under which licence.

``REUSE.toml`` records the licence of every file, but it stays behind when one file is
copied into another project, by a person or by a coding agent. Two comment lines at the
top of the file travel with it.
"""

from __future__ import annotations

from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src" / "pydiggs"
#: Split so that the licence checker (``reuse lint``) does not read this file's own
#: licence from the text it tests for.
_TAG = "SPDX"
HEADER = (
    f"# {_TAG}-FileCopyrightText: Xin Peng and the pyDIGGS contributors\n"
    f"# {_TAG}-License-Identifier: Apache-2.0\n"
)
SOURCES = sorted(SRC.rglob("*.py"))


def test_there_are_sources_to_check():
    assert len(SOURCES) > 100


@pytest.mark.parametrize("path", SOURCES, ids=lambda p: p.relative_to(SRC).as_posix())
def test_source_file_starts_with_its_copyright_and_licence(path: Path):
    assert path.read_text(encoding="utf-8").startswith(HEADER), (
        f"{path.relative_to(SRC.parents[1])}: start the file with\n{HEADER}"
    )

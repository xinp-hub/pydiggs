"""The documentation of this commit as local files, for an agent with no network.

``mkdocs build`` writes ``llms.txt`` (an index of every page) and ``llms-full.txt`` (their
text, each page after a comment that holds its address). An agent under test must read the
pages of the commit, not the published site, so the two files are turned into a folder: one
Markdown file a page, and an ``llms.txt`` whose links lead to those files.
"""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlsplit

#: The folder an agent is told to read, inside its work folder.
FOLDER = "pydiggs-docs"
_MARK = re.compile(r"^<!-- (https?://\S+) -->$")
_UNSAFE = re.compile(r"[^a-z0-9]+")


def page_name(address: str, taken: set[str]) -> str:
    """Return a file name for the page at ``address`` that is not in ``taken``."""
    path = urlsplit(address).path.strip("/").lower()
    last = path.rsplit("/", 1)[-1].removesuffix(".html")
    stem = _UNSAFE.sub("-", last).strip("-") or "index"
    name, number = f"{stem}.md", 1
    while name in taken:
        number += 1
        name = f"{stem}-{number}.md"
    return name


def local_pages(index: str, full: str) -> dict[str, str]:
    """Return the files of the local documentation folder, by relative name.

    Args:
        index: The text of ``llms.txt``.
        full: The text of ``llms-full.txt``.

    Raises:
        ValueError: ``full`` holds no page.
    """
    pages: dict[str, str] = {}
    names: dict[str, str] = {}
    address: str | None = None
    lines: list[str] = []

    def close() -> None:
        if address is not None:
            name = page_name(address, set(names.values()))
            names[address] = name
            pages[f"pages/{name}"] = "\n".join(lines).strip() + "\n"

    for line in full.splitlines():
        mark = _MARK.match(line)
        if mark:
            close()
            address, lines = mark.group(1), []
        elif address is not None:
            lines.append(line)
    close()
    if not pages:
        raise ValueError("llms-full.txt holds no page")
    # Longest address first, so a page's address is never rewritten as a prefix of another.
    for known in sorted(names, key=len, reverse=True):
        index = index.replace(f"({known})", f"(pages/{names[known]})")
    return {"llms.txt": index, **pages}


def write_pages(site: Path, target: Path) -> int:
    """Write the local documentation folder from a built site; return the number of pages."""
    files = local_pages(
        (site / "llms.txt").read_text(encoding="utf-8"),
        (site / "llms-full.txt").read_text(encoding="utf-8"),
    )
    for name, text in files.items():
        path = target / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return len(files) - 1

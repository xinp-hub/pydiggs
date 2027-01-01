"""Publish the videos that are already on the docs site, when nothing they show has changed.

Rendering takes about 29 of the 30 minutes of a docs deployment, and most pushes change
nothing a video depends on; the videos of a release tag can never change. The docs workflow
(``docs.yml``) calls this for each of the site's two trees, ``dev/`` and ``latest/``::

    python tools/tutorials/reuse.py restore --checkout dev --workflow docs.yml --base URL
    python tools/tutorials/reuse.py seal --checkout dev --workflow docs.yml --site DIR

``seal`` runs on a built tree. It writes ``tutorials/rendered.json``: a digest of everything
the videos were rendered from, and the SHA-256 of every published video file. ``restore``
runs before the next rendering. It prints ``reused`` after it has put the published files
into the checkout's ``build/tutorials/``, and ``render`` when they must be made again.

The files come from the live site, not from an Actions cache: other workflows can write a
cache, but only ``docs.yml`` writes the site. What is downloaded is used only when

- the digest is the one of this checkout and of the workflow that is running,
- every tutorial of the checkout is there, and
- every file has the recorded SHA-256, so a half-updated CDN is never mixed in.

Any doubt (no record yet, a file missing, a network error) prints ``render``.

Standard library only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from collections.abc import Callable
from pathlib import Path

#: Everything in the repository a rendering reads. A test checks the tutorials against it.
INPUTS = (
    "docs/examples",
    "docs/tutorials",
    "examples/browser-worker",
    "pyproject.toml",
    "src",
    "tests/fixtures",
    "tools/tutorials",
    "uv.lock",
)
RECORD = "rendered.json"
#: The folder of the media, in a checkout and in a tree of the site.
MEDIA = "tutorials"
#: build.py writes this file last, so a tutorial that has it was rendered to the end.
LAST = "meta.json"
MAX_BYTES = 100_000_000
_FILE = re.compile(r"[a-z0-9-]+/(?:files/)?[A-Za-z0-9][A-Za-z0-9._-]*")


def tutorials(checkout: Path) -> set[str]:
    """The ids of the checkout's tutorials; a spec's id is its file name."""
    return {p.stem for p in (checkout / "docs" / MEDIA).glob("*.yml")} - {"manifest"}


def digest(checkout: Path, workflow: Path) -> str:
    """What the videos depend on: the inputs at ``HEAD``, and the workflow's pinned tools."""
    lines = [f"workflow {hashlib.sha256(workflow.read_bytes()).hexdigest()}"]
    for path in INPUTS:
        command = ["git", "-C", str(checkout), "rev-parse", "--verify", "--quiet", f"HEAD:{path}"]
        found = subprocess.run(command, capture_output=True, text=True, check=False)  # noqa: S603
        lines.append(f"{path} {found.stdout.strip() or '-'}")
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()


def fetch(url: str) -> bytes:
    """One file of the site, from the site itself: a redirect elsewhere is refused.

    Raises:
        ValueError: the address is not https, leads elsewhere, or the file is too large.
    """
    if not url.startswith("https://"):
        msg = f"not an https address: {url}"
        raise ValueError(msg)
    run = os.environ.get("GITHUB_RUN_ID", "0")
    with urllib.request.urlopen(f"{url}?run={run}", timeout=60) as response:  # noqa: S310 - https
        data: bytes = response.read(MAX_BYTES + 1)
        if response.url.split("?")[0] != url or len(data) > MAX_BYTES:
            msg = f"redirected or too large: {url}"
            raise ValueError(msg)
    return data


def restore(
    checkout: Path, workflow: Path, base: str, get: Callable[[str], bytes] = fetch
) -> tuple[bool, str]:
    """Put the published videos into ``checkout``; whether it did, and why (not)."""
    base = f"{base.rstrip('/')}/{MEDIA}/"
    target = checkout / "build" / MEDIA
    try:
        record = json.loads(get(base + RECORD))
        if record["inputs"] != digest(checkout, workflow):
            return False, "something the videos are rendered from has changed"
        files: dict[str, str] = record["files"]
        if not all(_FILE.fullmatch(name) for name in files):
            return False, "the record names a file outside the tutorials"
        missing = sorted(tid for tid in tutorials(checkout) if f"{tid}/{LAST}" not in files)
        if missing or not files:
            return False, f"not published: {', '.join(missing) or 'any tutorial'}"
        with tempfile.TemporaryDirectory() as tmp:
            media = Path(tmp) / MEDIA
            for name, sha256 in files.items():
                data = get(base + name)
                if hashlib.sha256(data).hexdigest() != sha256:
                    return False, f"{name} is not the recorded file"
                (media / name).parent.mkdir(parents=True, exist_ok=True)
                (media / name).write_bytes(data)
            shutil.rmtree(target, ignore_errors=True)
            shutil.copytree(media, target)
    except (OSError, KeyError, TypeError, ValueError, AttributeError) as error:
        return False, f"the published videos could not be read ({type(error).__name__}: {error})"
    return True, f"{len(files)} published files, rendered from the same inputs"


def seal(checkout: Path, workflow: Path, site: Path) -> tuple[bool, str]:
    """Record what the videos in the built tree ``site`` were rendered from."""
    media = site / MEDIA
    ids = tutorials(checkout)
    missing = sorted(tid for tid in ids if not (media / tid / LAST).is_file())
    if missing or not ids:
        return False, f"no rendered video for {', '.join(missing) or 'any tutorial'}"
    files = {
        path.relative_to(media).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for tid in sorted(ids)
        for path in sorted((media / tid).rglob("*"))
        if path.is_file()
    }
    record = {"inputs": digest(checkout, workflow), "files": files}
    (media / RECORD).write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return True, f"{len(files)} files recorded"


def main(argv: list[str] | None = None) -> int:
    """Print ``reused`` or ``render`` for ``restore``; the reason goes to stderr. Exit 0."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=("restore", "seal"))
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--workflow", type=Path, required=True)
    parser.add_argument("--base", default="", help="restore: the published tree's URL")
    parser.add_argument("--site", type=Path, default=Path(), help="seal: the built tree")
    args = parser.parse_args(argv)
    if args.command == "restore":
        done, why = restore(args.checkout, args.workflow, args.base)
        print("reused" if done else "render")
    else:
        done, why = seal(args.checkout, args.workflow, args.site)
    print(f"{args.checkout}: {args.command}: {why}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

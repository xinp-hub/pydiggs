"""Create the Buttondown email announcing a pyDIGGS release, from CHANGELOG.md.

Without ``--send-after`` the email is a draft that a maintainer reads and sends. With
``--send-after HOURS`` it is scheduled to go out that many hours from now, so the
maintainer can still edit or unschedule it in Buttondown until then; nothing is ever
sent at once. When Buttondown refuses to schedule it, a draft is created instead.
Only feature releases (X.Y.0) are announced unless ``--force`` is given; pre-releases
never are.

    python3 .github/scripts/newsletter_draft.py v1.6.0 [--send-after 12] [--force] [--dry-run]

``BUTTONDOWN_API_KEY`` must be set unless ``--dry-run`` is given. Standard library only.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path

API = "https://api.buttondown.com/v1/emails"
REPO = "https://github.com/xinp-hub/pydiggs"
DOCS = "https://xinp-hub.github.io/pydiggs/"
#: The shortest and longest wait before a scheduled email goes out, in hours: long
#: enough to stop it, short enough that the news is still news.
SEND_AFTER_HOURS = (1, 168)
_VERSION = re.compile(r"v?(?P<major>\d+)\.(?P<minor>\d+)\.(?P<patch>\d+)(?P<pre>\S*)")


def parse_version(tag: str) -> tuple[str, bool]:
    """Return ``(version, is_feature_release)`` for a tag such as ``v1.6.0``.

    Raises:
        ValueError: ``tag`` is not a ``vX.Y.Z`` version.
    """
    match = _VERSION.fullmatch(tag.strip())
    if match is None:
        msg = f"not a release tag: {tag!r}"
        raise ValueError(msg)
    version = tag.strip().removeprefix("v")
    return version, match["patch"] == "0" and not match["pre"]


def release_notes(changelog: str, version: str) -> str:
    """Return the body of the ``## [version]`` section of a Keep a Changelog file.

    Raises:
        LookupError: the changelog has no section for ``version``.
    """
    lines = changelog.splitlines()
    heading = re.compile(rf"## \[{re.escape(version)}\](\s|$)")
    for start, line in enumerate(lines):
        if heading.match(line):
            body: list[str] = []
            for following in lines[start + 1 :]:
                if following.startswith("## ["):
                    break
                body.append(following)
            return "\n".join(body).strip()
    msg = f"CHANGELOG.md has no section for {version}"
    raise LookupError(msg)


#: A Markdown inline link or image: ``[text](target)`` or ``[text](target "title")``.
_LINK = re.compile(r"(!?\[[^\]]*\]\()([^)\s]+)((?:\s+\"[^\"]*\")?\))")
_ABSOLUTE = re.compile(r"[a-zA-Z][a-zA-Z0-9+.-]*:|#|//")


def absolute_url(target: str, version: str) -> str:
    """Return ``target`` from the changelog as a URL that works in an email.

    ``docs/<page>.md`` becomes the page on the documentation site; any other relative
    path becomes the file in the repository at the release tag. URLs, anchors and
    protocol-relative links are returned unchanged.
    """
    if _ABSOLUTE.match(target):
        return target
    path, _, anchor = target.partition("#")
    path = path.removeprefix("./")
    fragment = f"#{anchor}" if anchor else ""
    if path.startswith("docs/") and path.endswith(".md"):
        page = path.removeprefix("docs/").removesuffix(".md")
        page = "" if page == "index" else f"{page.removesuffix('/index')}/"
        return f"{DOCS}{page}{fragment}"
    return f"{REPO}/blob/v{version}/{path}{fragment}"


def absolute_links(notes: str, version: str) -> str:
    """Rewrite every relative Markdown link in ``notes`` with :func:`absolute_url`."""
    return _LINK.sub(
        lambda m: f"{m[1]}{absolute_url(m[2], version)}{m[3]}",
        notes,
    )


def build_email(version: str, notes: str, send_at: datetime | None = None) -> dict[str, str]:
    """Return the Buttondown request body announcing ``version``.

    A draft, or, given ``send_at`` (an aware datetime), an email scheduled for then.
    """
    body = (
        f"pyDIGGS {version} is on PyPI. Upgrade with "
        f"`pip install --upgrade pydiggs=={version}`.\n\n"
        f"{absolute_links(notes, version)}\n\n"
        "---\n\n"
        f"Release notes: {REPO}/releases/tag/v{version}  \n"
        f"Documentation: {DOCS}  \n"
        f"Questions or problems: {REPO}/issues\n"
    )
    # An explicit status keeps this a draft, or scheduled, whatever the account's API
    # version defaults; never "about_to_send", which would send it at once.
    email = {"subject": f"pyDIGGS {version} released", "body": body, "status": "draft"}
    if send_at is not None:
        when = send_at.astimezone(UTC).replace(second=0, microsecond=0)
        email |= {"status": "scheduled", "publish_date": when.isoformat().replace("+00:00", "Z")}
    return email


def create_email(email: dict[str, str], api_key: str) -> str:
    """POST ``email`` to Buttondown and return the new email's id.

    Raises:
        RuntimeError: Buttondown created it with another status than asked for.
        urllib.error.HTTPError: Buttondown refused it.
    """
    request = urllib.request.Request(
        API,
        data=json.dumps(email).encode(),
        headers={
            "Authorization": f"Token {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "pydiggs-release-newsletter",
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
        created = json.load(response)
    if created.get("status") != email["status"]:
        msg = (
            f"Buttondown created a {created.get('status')!r} email, not "
            f"{email['status']!r}: check it in Buttondown now (id {created.get('id', '?')})"
        )
        raise RuntimeError(msg)
    return str(created.get("id", ""))


def main(argv: list[str] | None = None) -> int:
    """Run the command line; return the exit code."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("tag", help="release tag, e.g. v1.6.0")
    parser.add_argument("--force", action="store_true", help="announce a patch release too")
    parser.add_argument(
        "--send-after",
        type=float,
        metavar="HOURS",
        help="schedule the email this many hours from now (at least 1) instead of a draft",
    )
    parser.add_argument("--dry-run", action="store_true", help="print, do not create")
    parser.add_argument("--changelog", type=Path, default=Path("CHANGELOG.md"))
    args = parser.parse_args(argv)

    version, feature = parse_version(args.tag)
    if not re.fullmatch(r"[\d.]+", version):
        print(f"{version} is a pre-release; no newsletter draft")
        return 0
    if not feature and not args.force:
        print(f"{version} is a patch release; no newsletter draft (use --force)")
        return 0

    low, high = SEND_AFTER_HOURS
    if args.send_after is not None and not low <= args.send_after <= high:
        parser.error(f"--send-after must be {low} to {high} hours")
    notes = release_notes(args.changelog.read_text(encoding="utf-8"), version)
    send_at = None
    if args.send_after is not None:
        send_at = datetime.now(UTC) + timedelta(hours=args.send_after)
    email = build_email(version, notes, send_at)
    if args.dry_run:
        print(json.dumps(email, indent=2))
        return 0

    api_key = os.environ.get("BUTTONDOWN_API_KEY", "")
    if not api_key:
        print("BUTTONDOWN_API_KEY is not set", file=sys.stderr)
        return 2
    if send_at is not None:
        try:
            email_id = create_email(email, api_key)
        except urllib.error.HTTPError as exc:
            if exc.code >= HTTPStatus.INTERNAL_SERVER_ERROR:
                raise
            print(
                f"::warning::Buttondown refused to schedule the email ({exc.code}); "
                "creating a draft instead, to send by hand"
            )
        else:
            print(
                f"::notice::Scheduled Buttondown email {email_id} for pyDIGGS {version} to "
                f"go out at {email['publish_date']}; edit or unschedule it in Buttondown "
                "before then."
            )
            return 0
        email = build_email(version, notes)
    draft_id = create_email(email, api_key)
    print(f"Created Buttondown draft {draft_id} for pyDIGGS {version}; review and send it.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

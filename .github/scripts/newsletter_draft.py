"""Create the Buttondown email announcing a pyDIGGS release, from CHANGELOG.md.

Without ``--send-after`` the email is a draft that a maintainer reads and sends. With
``--send-after HOURS`` it is scheduled to go out that many hours from now, so the
maintainer can still edit or unschedule it in Buttondown until then; nothing is ever
sent at once. When Buttondown refuses to schedule it, a draft is created instead.
An email with the same subject already in Buttondown (a draft, scheduled or sent: a
re-run of the release or of this job) means nothing is created; when that cannot be
checked, the email is only ever a draft.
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


#: The bold lead of a changelog entry: ``- **The lead sentence.** The detail…``.
_LEAD = re.compile(r"^- \*\*(?P<lead>[^*]+?)\*\*", re.MULTILINE)
#: A Markdown link, kept as its text when a lead is made plain.
_TEXT_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
#: The longest subject that names the release's first change; a longer one is cut off
#: in most inboxes, so the plain subject is used instead.
SUBJECT_LIMIT = 90
#: Changelog headings as a subscriber reads them; any other heading is kept.
_HEADINGS = {"Added": "New"}


def plain(text: str) -> str:
    """Return a Markdown fragment as plain text for a subject or an inbox preview.

    Links keep their text, backticks go, whitespace (a wrapped line) becomes one space
    and the final full stop is dropped.
    """
    text = _TEXT_LINK.sub(r"\1", text).replace("`", "")
    return " ".join(text.split()).removesuffix(".").rstrip()


def leads(notes: str) -> list[str]:
    """Return the bold lead of each entry in ``notes``, as plain text, in order."""
    return [plain(match["lead"]) for match in _LEAD.finditer(notes)]


def first_lead(notes: str) -> str | None:
    """Return the bold lead of the first entry in ``notes``; None when it has none."""
    entry = re.search(r"^- ", notes, re.MULTILINE)
    lead = None if entry is None else _LEAD.match(notes, entry.start())
    return None if lead is None else plain(lead["lead"])


def legacy_subject(version: str) -> str:
    """Return the subject every announcement had before subjects named the change."""
    return f"pyDIGGS {version} released"


def subject(version: str, notes: str) -> str:
    """Return the subject announcing ``version``: its first entry's lead, when it fits.

    The plain subject when the first entry has no lead: another entry's lead would name
    something other than what the release leads with.
    """
    lead = first_lead(notes)
    if lead is not None:
        named = f"pyDIGGS {version}: {lead}"
        if len(named) <= SUBJECT_LIMIT:
            return named
    return legacy_subject(version)


def opening(version: str, notes: str) -> str:
    """Return the first sentence, which inboxes show as the preview after the subject.

    It adds to the subject rather than repeating it: every lead the subject does not
    name. Plain text only, so no Markdown shows up in the preview.
    """
    found = leads(notes)
    if subject(version, notes) != legacy_subject(version):
        found = found[1:]
    others = [_mid_sentence(lead) for lead in found]
    sentence = f"pyDIGGS {version} is on PyPI."
    if others:
        sentence += f" Also in this release: {'; '.join(others)}."
    return sentence


def _mid_sentence(lead: str) -> str:
    """Lower-case a lead's first letter to continue a sentence, unless it is an acronym."""
    word = lead.split(" ", 1)[0]
    if word[:1].isupper() and (word[1:].islower() or len(word) == 1):
        return lead[0].lower() + lead[1:]
    return lead


def reader_headings(notes: str) -> str:
    """Rename the changelog's section headings for subscribers (``Added`` is ``New``)."""
    return re.sub(
        r"^### (\w+)[ \t]*$",
        lambda m: f"### {_HEADINGS.get(m[1], m[1])}",
        notes,
        flags=re.MULTILINE,
    )


def build_email(version: str, notes: str, send_at: datetime | None = None) -> dict[str, str]:
    """Return the Buttondown request body announcing ``version``.

    A draft, or, given ``send_at`` (an aware datetime), an email scheduled for then.
    """
    body = (
        f"{opening(version, notes)}\n\n"
        "Upgrade with:\n\n"
        f"```\npip install --upgrade pydiggs=={version}\n```\n\n"
        f"## What changed in {version}\n\n"
        f"{reader_headings(absolute_links(notes, version))}\n\n"
        "---\n\n"
        f"- [Release notes for pyDIGGS {version} on GitHub]({REPO}/releases/tag/v{version})\n"
        f"- [pyDIGGS documentation]({DOCS})\n"
        f"- [Ask a question or report a problem]({REPO}/issues)\n\n"
        "You are receiving this because you signed up for pyDIGGS release emails. To stop "
        "them, use the unsubscribe link at the end of this email.\n"
    )
    # An explicit status keeps this a draft, or scheduled, whatever the account's API
    # version defaults; never "about_to_send", which would send it at once.
    email = {"subject": subject(version, notes), "body": body, "status": "draft"}
    if send_at is not None:
        when = send_at.astimezone(UTC).replace(second=0, microsecond=0)
        email |= {"status": "scheduled", "publish_date": when.isoformat().replace("+00:00", "Z")}
    return email


#: The most pages of emails read when looking for an earlier announcement.
MAX_PAGES = 20


def _headers(api_key: str) -> dict[str, str]:
    return {
        "Authorization": f"Token {api_key}",
        "Content-Type": "application/json",
        "User-Agent": "pydiggs-release-newsletter",
    }


def _request(url: str, api_key: str, email: dict[str, str] | None = None) -> object:
    """GET ``url``, or POST ``email`` to it, as the API key's account; the JSON answer.

    Only ever called with :data:`API` or a page of it, both https.
    """
    request = urllib.request.Request(  # noqa: S310
        url,
        data=None if email is None else json.dumps(email).encode(),
        headers=_headers(api_key),
        method="GET" if email is None else "POST",
    )
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
        return json.load(response)


def already_announced(subjects: set[str], api_key: str) -> bool | None:
    """Whether Buttondown already holds an email with one of ``subjects``, in any status.

    None when that cannot be told: the list could not be read, did not have the shape
    expected, or had more than :data:`MAX_PAGES` pages.
    """
    url: object = API
    for _page in range(MAX_PAGES):
        if not isinstance(url, str) or not url.startswith(API):
            return None
        try:
            listed = _request(url, api_key)
        except (urllib.error.URLError, TimeoutError, ValueError):
            return None
        if not isinstance(listed, dict) or not isinstance(listed.get("results"), list):
            return None
        if any(isinstance(e, dict) and e.get("subject") in subjects for e in listed["results"]):
            return True
        url = listed.get("next")
        if url is None:
            return False
    return None


def create_email(email: dict[str, str], api_key: str) -> str:
    """POST ``email`` to Buttondown and return the new email's id.

    Raises:
        RuntimeError: Buttondown created it with another status than asked for.
        urllib.error.HTTPError: Buttondown refused it.
    """
    answer = _request(API, api_key, email)
    created = answer if isinstance(answer, dict) else {}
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
    announce(version, notes, send_at, api_key)
    return 0


def announce(version: str, notes: str, send_at: datetime | None, api_key: str) -> None:
    """Create the email announcing ``version``, unless Buttondown already has one.

    Scheduled for ``send_at`` when given and it is safe to; a draft otherwise.
    """
    email = build_email(version, notes, send_at)
    # The plain subject too: announcements made before subjects named the change.
    announced = already_announced({email["subject"], legacy_subject(version)}, api_key)
    if announced:
        print(
            f"::notice::Buttondown already has an email {email['subject']!r}; "
            "nothing created (a re-run)."
        )
        return
    if announced is None and send_at is not None:
        print(
            "::warning::Could not check Buttondown for an earlier announcement; "
            "creating a draft instead of scheduling, so nothing can go out twice"
        )
        send_at = None
        email = build_email(version, notes)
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
            return
        email = build_email(version, notes)
    draft_id = create_email(email, api_key)
    print(f"Created Buttondown draft {draft_id} for pyDIGGS {version}; review and send it.")


if __name__ == "__main__":
    sys.exit(main())

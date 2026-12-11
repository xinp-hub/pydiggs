"""Check a folder of delivered DIGGS files and decide: accept or reject.

    python check_delivery.py delivery/ --class spt

Writes two files to the current folder:

- findings.json: every finding of every file (diggs-findings 1.3), for tools.
- report.txt: the same, in words, for a person; send it back to the supplier.

Exit status: 0 when every file is accepted, 1 when any file is rejected.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pydiggs
from pydiggs import conformance


def safe(text: str) -> str:
    """Spell out control characters: file text is untrusted and goes to a person."""
    return "".join(c if c.isprintable() else f"\\x{ord(c):02x}" for c in text)


def main(argv: list[str]) -> int:
    """Check every file under the folder; return the exit status."""
    parser = argparse.ArgumentParser(description="Accept or reject a folder of DIGGS files.")
    parser.add_argument("folder", type=Path)
    parser.add_argument("--class", dest="family", default="spt", help="what the files are for")
    args = parser.parse_args(argv)

    files = sorted(args.folder.rglob("*.xml"))
    if not files:
        print(f"no .xml files under {args.folder}", file=sys.stderr)
        return 2

    reports = [pydiggs.validate(str(path)) for path in files]
    Path("findings.json").write_text(pydiggs.findings_json(reports), encoding="utf-8")

    lines = [f"pyDIGGS {pydiggs.__version__}, files checked as: {args.family}", ""]
    rejected = 0
    for path, report in zip(files, reports, strict=True):
        # The preview acceptance check also runs validation, then asks what the file holds.
        result = conformance.accept(path, args.family)
        verdict = "ACCEPT" if result.accepted else "REJECT"
        rejected += not result.accepted
        errors = report.counts["error"]
        print(f"{verdict}  {safe(path.name)}  ({report.verdict}, {errors} error(s))")
        lines.append(f"{verdict}  {safe(path.name)}  sha256 {result.file_sha256}")
        lines.extend(
            f"  not met: {o.requirement.id}  {o.requirement.text}"
            for o in result.outcomes
            if o.status == "fail"
        )
        for finding in report.findings:
            if finding.severity == "error":
                fix = pydiggs.explain_rule(finding.rule_id).guidance
                lines.append(f"  line {finding.line}: {finding.rule_id}")
                lines.append(f"    {safe(finding.message)[:200]}")
                if fix is not None:
                    lines.append(f"    how to fix: {fix.fix}")
        lines.append("")

    Path("report.txt").write_text("\n".join(lines), encoding="utf-8")
    print(f"{len(files) - rejected} accepted, {rejected} rejected; see report.txt")
    return 1 if rejected else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

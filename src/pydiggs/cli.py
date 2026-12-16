# SPDX-FileCopyrightText: Xin Peng and the pyDIGGS contributors
# SPDX-License-Identifier: Apache-2.0

"""Console script for pydiggs."""

from __future__ import annotations

import argparse
import multiprocessing
import re
import sys
from pathlib import Path

from pydiggs import __version__, _serve_cli, validator
from pydiggs.findings import _cli


def _validate(argv: list[str]) -> int:
    return _cli.main(argv)


def _serve(argv: list[str]) -> int:
    return _serve_cli.main(argv)


def _ags4(argv: list[str]) -> int:
    from pydiggs.ags4 import _cli as ags4_cli  # noqa: PLC0415  # loads AGS4 on demand

    return ags4_cli.main(argv)


def _convert(argv: list[str]) -> int:
    from pydiggs import _convert_cli  # noqa: PLC0415  # loads the converter on demand

    return _convert_cli.main(argv)


def _diff(argv: list[str]) -> int:
    from pydiggs.diff import _cli as diff_cli  # noqa: PLC0415  # loads the comparison on demand

    return diff_cli.main(argv)


def _conformance(argv: list[str]) -> int:
    from pydiggs.conformance import _cli as conformance_cli  # noqa: PLC0415  # loads on demand

    return conformance_cli.main(argv)


def _tables(argv: list[str]) -> int:
    from pydiggs import _tables_cli  # noqa: PLC0415  # loads the tables profile on demand

    return _tables_cli.main(argv)


def _map(argv: list[str]) -> int:
    from pydiggs import _map_cli  # noqa: PLC0415  # loads the mapping tools on demand

    return _map_cli.main(argv)


def _capabilities(argv: list[str]) -> int:
    from pydiggs._capabilities import _cli as capabilities_cli  # noqa: PLC0415

    return capabilities_cli.main(argv)


#: ``pydiggs <command>`` -> its entry point, given the arguments after the command.
_SUBCOMMANDS = {
    "validate": _validate,
    "serve": _serve,
    "ags4": _ags4,
    "convert": _convert,
    "diff": _diff,
    "conformance": _conformance,
    "tables": _tables,
    "map": _map,
    "capabilities": _capabilities,
}


#: File name endings that show a file was given where a command belongs.
_FILE_SUFFIXES = frozenset({".xml", ".diggs", ".gml", ".ags"})
#: A name that can be repeated in a command as it is, in any shell: no space, quote or
#: control character, and no backslash, which a POSIX shell drops.
_PLAIN_NAME = re.compile(r"[\w.:/-]+")


def _file_hint(first: str) -> str | None:
    """What to type instead of ``pydiggs FILE``; None when ``first`` is not a file or folder."""
    if not first or first.startswith("-"):  # an option, such as --schema_path=custom.xml
        return None
    path = Path(first)
    suffix = path.suffix.lower()
    if suffix not in _FILE_SUFFIXES:
        try:
            if not path.exists():
                return None
        except (OSError, ValueError):  # a name the system refuses is not a file
            return None
    name = first if _PLAIN_NAME.fullmatch(first) else "FILE"
    check = (
        f"To check an AGS4 file: pydiggs ags4 check {name}"
        if suffix == ".ags"
        else f"To check a DIGGS file: pydiggs validate {name}"
    )
    return (
        f"\n{check}\n"
        f"All commands: {', '.join(_SUBCOMMANDS)}. For one of them: pydiggs COMMAND --help"
    )


#: The start of ``pydiggs --help``.
_START_HERE = """\
pyDIGGS checks, reads, converts and compares DIGGS data. Start here:

  pydiggs validate FILE...      check DIGGS files: every check, as findings
                                (--format json or sarif for programs and CI)
  pydiggs ags4 check FILE...    check AGS4 files against the AGS4 rules
  pydiggs convert IN -o OUT     AGS4 to DIGGS, or DIGGS to AGS4 (--to ags4)
  pydiggs diff OLD NEW          what changed between two DIGGS files

The usage above is the older form: it runs one of four checks on one file and
reports in text and log files."""

#: The end of ``pydiggs --help``: where each command's own help is.
_EACH_COMMAND = """\
More on each command:
  pydiggs validate --help       findings (JSON, SARIF) for one or many files
  pydiggs serve --help          validation for other programs (stdio sidecar,
                                HTTP, MCP)
  pydiggs ags4 check --help     AGS4 files against the AGS4 rules
  pydiggs convert --help        AGS4 to DIGGS and DIGGS to AGS4
  pydiggs diff --help           what changed between two DIGGS files
  pydiggs conformance --help    testing how software reads and writes DIGGS
  pydiggs tables --help         your database tables to DIGGS and back; also
                                pydiggs map --help
  pydiggs --version             the installed version"""


def main(argv: list[str] | None = None) -> int:
    """Console script for pydiggs."""
    # --timeout spawns workers; a frozen (PyInstaller) build must dispatch them here.
    multiprocessing.freeze_support()
    args_in = sys.argv[1:] if argv is None else argv
    # Dispatched here so the legacy parser's usage text stays byte-identical.
    if args_in in (["--version"], ["-V"]):
        print(f"pydiggs {__version__}")
        return 0
    subcommand = _SUBCOMMANDS.get(args_in[0]) if args_in else None
    if subcommand is not None:
        return subcommand(args_in[1:])

    # The description opens --help with the commands most people need: an agent or a person
    # who reads only its first lines found just the four older checks (2026-12-16 trial).
    # Only --help shows it; the usage line and every error stay as they were.
    parser = argparse.ArgumentParser(
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description=_START_HERE,
        epilog=_EACH_COMMAND,
    )
    parser.add_argument(
        "command",
        choices=["schema_check", "schematron_check", "dictionary_check", "context_check"],
        help="Available commands for execution",
    )
    parser.add_argument(
        "diggs_file",
        type=str,
        help="Relative or full path of the DIGGS instance file",
    )
    parser.add_argument(
        "--schema_path",
        type=str,
        default=None,
        help=(
            "Relative or full path of the DIGGS schema file "
            "(default: auto-detect 2.5.a / 2.6 / 3.0.0 from instance NS)"
        ),
    )
    parser.add_argument(
        "--dictionary_path",
        type=str,
        default=None,
        help="Primary DIGGS dictionary file (default: bundled properties.xml)",
    )
    parser.add_argument(
        "--schematron_path",
        type=str,
        default=None,
        help="Schematron schema file (default: bundled DIGGS lxml-adapted rules)",
    )
    parser.add_argument(
        "--output_log",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Write validation logs to the current working directory (default: True)",
    )

    try:
        args = parser.parse_args(args_in)
    except SystemExit as exc:
        # Only after a file name: the output for every other mistake stays as it was.
        hint = _file_hint(args_in[0]) if exc.code and args_in else None
        if hint is not None:
            print(hint, file=sys.stderr)
        raise

    # validator is a published lowercase class name; callers rely on keyword args.
    validation = validator(  # type: ignore[no-untyped-call]
        args.diggs_file,
        schema_path=args.schema_path,
        dictionary_path=args.dictionary_path,
        schematron_path=args.schematron_path,
        output_log=args.output_log,
    )

    if args.command == "schema_check":
        ok = validation.schema_check()
    elif args.command == "schematron_check":
        ok = validation.schematron_check()
    elif args.command == "dictionary_check":
        ok = validation.dictionary_check()
    else:
        ok = validation.context_check()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

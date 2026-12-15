#!/usr/bin/env python3
"""Stands in for the ``pydiggs`` command and records each call before passing it on.

In the container an agent works in, this file is first on ``PATH`` under the name
``pydiggs``. It runs the real command with the same arguments, input and output, and
appends one JSON line for the call to the file ``AGENT_EVAL_CALLS`` names: the arguments,
the exit status and whether the call was a usage error (a command or an option that does
not exist). That count is the measure of how often the documentation led an agent to
something pyDIGGS does not have.

A call through the Python API is not seen here.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time

#: The variable that names the file calls are appended to.
LOG_VARIABLE = "AGENT_EVAL_CALLS"
#: The exit status argparse gives a command line it cannot read.
USAGE_STATUS = 2


def is_usage_error(status: int, stderr: bytes) -> bool:
    """Return True when the command line itself was refused, not the file it named."""
    return status == USAGE_STATUS and stderr.lstrip().startswith(b"usage:")


def main() -> int:
    """Run ``pydiggs`` with this command's arguments and record the call."""
    started = time.monotonic()
    done = subprocess.run(  # noqa: S603  # our own interpreter and our own module
        [sys.executable, "-m", "pydiggs", *sys.argv[1:]],
        stderr=subprocess.PIPE,
        check=False,
    )
    sys.stderr.buffer.write(done.stderr)
    sys.stderr.buffer.flush()
    log = os.environ.get(LOG_VARIABLE)
    if log:
        call = {
            "arguments": sys.argv[1:],
            "status": done.returncode,
            "usage_error": is_usage_error(done.returncode, done.stderr),
            "seconds": round(time.monotonic() - started, 3),
        }
        try:
            with open(log, "a", encoding="utf-8") as handle:  # noqa: PTH123  # one append
                handle.write(json.dumps(call) + "\n")
        except OSError:
            pass  # a call is never failed because it could not be recorded
    return done.returncode


if __name__ == "__main__":
    raise SystemExit(main())

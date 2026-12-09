# SPDX-FileCopyrightText: Xin Peng and the pyDIGGS contributors
# SPDX-License-Identifier: Apache-2.0

"""``python -m pydiggs``: the same as the ``pydiggs`` command."""

from __future__ import annotations

from pydiggs import cli

if __name__ == "__main__":
    raise SystemExit(cli.main())

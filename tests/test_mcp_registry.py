"""server.json describes the released MCP server, and the README proves the package is ours.

The MCP Registry lists a server from ``server.json``. It checks that the PyPI package
belongs to the server by looking for ``mcp-name: <name>`` in the package's README, and it
refuses a description over 100 characters. A release that bumps ``__version__`` but not
this file would list the previous version, so the two are compared here.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

import pydiggs

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "server.json"
NAME = "io.github.xinp-hub/pydiggs"

pytestmark = pytest.mark.skipif(not SERVER.is_file(), reason="not a repository checkout")


def _server() -> dict:
    data = json.loads(SERVER.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def test_server_json_names_the_current_version_everywhere() -> None:
    server = _server()
    (package,) = server["packages"]
    assert server["version"] == pydiggs.__version__, (
        "server.json: set version, packages[0].version and the --with pin to the release"
    )
    assert package["version"] == pydiggs.__version__
    (with_extra,) = package["runtimeArguments"]
    assert with_extra == {
        "type": "named",
        "name": "--with",
        "value": f"pydiggs[mcp]=={pydiggs.__version__}",
        "description": with_extra["description"],
    }


def test_server_json_meets_the_registry_rules() -> None:
    server = _server()
    assert server["$schema"].startswith("https://static.modelcontextprotocol.io/schemas/")
    assert server["name"] == NAME
    assert re.fullmatch(r"[a-zA-Z0-9.-]+/[a-zA-Z0-9._-]+", server["name"])
    assert 0 < len(server["description"]) <= 100
    assert len(server["title"]) <= 100
    assert server["repository"] == {
        "url": "https://github.com/xinp-hub/pydiggs",
        "source": "github",
    }


def test_the_package_entry_starts_the_documented_command() -> None:
    (package,) = _server()["packages"]
    assert package["registryType"] == "pypi"
    assert package["identifier"] == "pydiggs"
    assert package["transport"] == {"type": "stdio"}
    assert package["runtimeHint"] == "uvx"
    # `pydiggs serve --mcp`, as docs/mcp.md gives it.
    assert package["packageArguments"] == [
        {"type": "positional", "value": "serve"},
        {"type": "named", "name": "--mcp"},
    ]
    assert "`pydiggs serve --mcp`" in (ROOT / "docs" / "mcp.md").read_text(encoding="utf-8")


def test_the_readme_carries_the_ownership_line() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    # The registry wants the token followed by a boundary: whitespace or the comment close.
    assert re.search(rf"^<!-- mcp-name: {re.escape(NAME)} -->$", readme, re.M)
    assert readme.count("mcp-name:") == 1


def test_the_release_workflow_publishes_to_the_registry_without_a_secret() -> None:
    yaml = pytest.importorskip("yaml")
    workflow = yaml.safe_load(
        (ROOT / ".github" / "workflows" / "publish.yml").read_text(encoding="utf-8")
    )
    job = workflow["jobs"]["mcp-registry"]
    # Only after PyPI has the release: the registry reads this version's README there.
    assert "pypi" in job["needs"]
    assert "github.ref_type == 'tag'" in job["if"]
    assert job["permissions"] == {"contents": "read", "id-token": "write"}
    assert job["env"]["SERVER_NAME"] == NAME
    assert re.fullmatch(r"[0-9a-f]{64}", job["env"]["MCP_PUBLISHER_SHA256"])
    text = "\n".join(str(step.get("run", "")) for step in job["steps"])
    assert "sha256sum -c -" in text
    assert "login github-oidc" in text
    assert "secrets." not in str(job)

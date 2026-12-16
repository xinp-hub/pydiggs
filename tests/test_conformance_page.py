"""The in-browser conformance page (``docs/conformance/try/``) runs on ``@pydiggs/client``.

The page has no loader, worker, Python or pins of its own: it imports the client's public
browser entry from ``client/``, where ``scripts/mkdocs_hooks.py`` copies the client built
from this checkout's ``js/``. So what it runs is what the npm package ships, and the
pyDIGGS it runs is the client's pin. Here: the page's text and scripts, the hook that
serves the client, and the docs workflow that builds it. What the five methods answer is
tested in ``tests/test_service_conformance.py`` and ``js/test/conformance.test.ts``;
``js/e2e/conformance/`` runs the page itself in three browsers (CI).
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
from pathlib import Path
from types import ModuleType

import pytest

import pydiggs

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs" / "conformance" / "try"
JS = ROOT / "js"
pytestmark = pytest.mark.skipif(not PAGE.is_dir(), reason="docs/ is not in the sdist")

#: The client's five conformance methods, and the helper that reads a file from a result.
METHODS = (
    "conformanceClasses",
    "conformanceNew",
    "conformanceReference",
    "conformanceGrade",
    "conformanceVerify",
    "conversionOutput",
)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.is_file() else ""


HTML = _read(PAGE / "index.html")
APP = _read(PAGE / "app.mjs")


def _code(source: str) -> str:
    """The script without its line comments, which may name what the code must not do."""
    return "\n".join(line for line in source.splitlines() if not line.lstrip().startswith("//"))


@pytest.fixture(scope="module")
def hooks() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "mkdocs_hooks", ROOT / "scripts" / "mkdocs_hooks.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --- The page runs on the client, and on nothing of its own ---------------------------


def test_the_page_is_three_files_with_no_engine_of_its_own() -> None:
    assert {p.name for p in PAGE.iterdir()} == {"index.html", "app.mjs", "style.css"}


def test_the_page_imports_only_the_clients_public_browser_entry() -> None:
    imports = re.findall(r"""\bimport\b[^;]*?\bfrom\s*["']([^"']+)["']""", APP, re.DOTALL)
    imports += re.findall(r"""\bimport\s*\(\s*["']([^"']+)["']""", APP)
    imports += re.findall(r"""^\s*import\s*["']([^"']+)["']""", APP, re.MULTILINE)
    assert imports == ["./client/browser.js"]
    named = re.search(r"import \{([^}]*)\} from", APP)
    assert named
    used = {name.strip() for name in named.group(1).split(",")}
    assert "PydiggsBrowser" in used
    assert '<script type="module" src="app.mjs"></script>' in HTML
    assert len(re.findall(r"<script\b", HTML)) == 1


def test_the_page_keeps_no_pins_loader_or_worker_of_its_own() -> None:
    code = _code(APP)
    for absent in (
        "new Worker",
        "fetch(",
        "cdn.jsdelivr",
        "pythonhosted",
        "pyodide.mjs",
        "loadPyodide",
        "integrity",
        "sha384-",
        "runPython",
        "postMessage",
    ):
        assert absent not in code, f"app.mjs has {absent!r}"
    # No release number, digest or URL of anything it runs, in the script or the page.
    for text, name in ((code, "app.mjs"), (HTML, "index.html")):
        named = re.findall(r"(?:pyDIGGS|Pyodide|lxml)\W{0,3}\d+\.\d+", text, re.IGNORECASE)
        assert not named, f"{name} names a version: {named}"
        for pinned in (_pin("PYDIGGS_VERSION"), _pin("PYODIDE_VERSION"), "1.18.0"):
            assert pinned not in text, f"{name} names {pinned}"
        assert not re.search(r"\b[0-9a-f]{64}\b", text), f"{name} names a digest"
        assert "https://" not in text, f"{name} names an address"


def test_every_step_goes_through_the_clients_methods() -> None:
    code = _code(APP)
    for method in METHODS:
        assert method in code, f"app.mjs does not use {method}"
    # The versions it names come from the client: its pins, then what loaded.
    assert "PYDIGGS_VERSION" in code and "PYODIDE_VERSION" in code
    assert "engine.ready" in code
    assert HTML.count("data-pydiggs-version") == 2
    assert "data-pyodide-version" in HTML


def test_a_pairwise_challenge_is_offered() -> None:
    # Before the client, the page refused one and sent it to the command line.
    assert "command line only" not in HTML
    assert "fromExport" in _code(APP)
    for control in ("make-pair-evidence", "make-pair-export"):
        assert re.search(rf'<input id="{control}"[^>]*type="file"', HTML)
    assert '<fieldset class="pairwise"' in HTML and "<legend>Pairwise" in HTML
    # A challenge made on the page goes to grade and verify as its ZIP, which a pairwise
    # challenge must be.
    assert "if (made) return made.zip;" in APP


# --- Its promises -----------------------------------------------------------------------


def test_the_page_says_what_it_is_and_connects_nowhere() -> None:
    policy = re.search(r'http-equiv="Content-Security-Policy"\s+content="([^"]+)"', HTML)
    assert policy
    directives = dict(d.strip().split(" ", 1) for d in policy.group(1).split(";"))
    assert directives["connect-src"] == "'none'"
    assert directives["script-src"] == "'self'"
    assert directives["worker-src"] == "'self'"
    assert directives["default-src"] == "'none'"
    text = " ".join(re.sub(r"<[^>]+>", " ", HTML).split())
    assert "never uploaded" in text
    assert "self-tested" in text
    assert "not a certification" in text
    assert 'role="status" aria-live="polite"' in HTML
    assert 'role="alert"' in HTML


def test_every_control_has_a_label() -> None:
    labelled = set(re.findall(r'<label for="([^"]+)"', HTML))
    controls = set(re.findall(r'<(?:input|select|textarea)\b[^>]*\bid="([^"]+)"', HTML))
    assert controls
    assert controls <= labelled


def test_the_scripts_never_parse_strings_as_html() -> None:
    for path in PAGE.glob("*.mjs"):
        code = _code(path.read_text(encoding="utf-8"))
        for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
            assert sink not in code, f"{path.name} uses {sink}"


# --- The pyDIGGS it runs: the client's pin ----------------------------------------------

PINS = _read(JS / "src" / "generated" / "pins.ts")
FACTS = json.loads(_read(ROOT / "tests" / "pyodide" / "pyodide-facts.json") or "{}")


def _pin(name: str) -> str:
    match = re.search(rf'^export const {name}: string = "([^"]+)";$', PINS, re.MULTILINE)
    assert match, f"{name} is not a plain string constant in pins.ts"
    return match.group(1)


def test_the_client_pins_one_released_wheel_by_digest() -> None:
    version = _pin("PYDIGGS_VERSION")
    wheel = json.loads(_read(JS / "pydiggs-wheel.json"))
    assert wheel["version"] == version
    assert wheel["filename"] == f"pydiggs-{version}-py3-none-any.whl"
    assert wheel["url"].startswith("https://files.pythonhosted.org/packages/")
    assert wheel["url"].endswith(f"/{wheel['filename']}")
    assert re.fullmatch(r"[0-9a-f]{64}", wheel["sha256"])
    assert f'url: "{wheel["url"]}", sha256: "{wheel["sha256"]}"' in PINS
    # The page runs a release that exists, never one ahead of this checkout.
    released = tuple(int(p) for p in version.split("."))
    here = tuple(int(p) for p in re.findall(r"\d+", pydiggs.__version__)[:3])
    assert released <= here
    if version == "1.19.0":
        assert wheel["sha256"] == "4c6ee020f1d222c5db7edb6e005720772840600ac25f5d8fa03bc4038aefabce"


def test_the_client_loads_the_tested_pyodide_with_the_engines_sri() -> None:
    assert _pin("PYODIDE_VERSION") == FACTS["pyodide"]
    assert _pin("PYODIDE_SRI").startswith("sha384-")


# --- How the client reaches the site ----------------------------------------------------


def _dist(tmp_path: Path, files: dict[str, str]) -> Path:
    dist = tmp_path / "dist"
    dist.mkdir()
    for name, text in files.items():
        (dist / name).write_text(text, encoding="utf-8")
    return dist


def _sha256() -> str:
    return str(json.loads(_read(JS / "pydiggs-wheel.json"))["sha256"])


def test_the_hook_copies_the_browser_entry_and_everything_it_imports(
    hooks: ModuleType, tmp_path: Path
) -> None:
    dist = _dist(
        tmp_path,
        {
            "browser.js": 'import { a } from "./pool-x1.js";\nimport { b } from "./convert-y2.js";\n'
            'new Worker(new URL("./browser-worker.js", import.meta.url), { type: "module" });\n'
            "//# sourceMappingURL=browser.js.map\n",
            "browser-worker.js": 'import { c } from "./worker-core-z3.js";\n'
            "await import(/* @vite-ignore */ url);\n",
            "worker-core-z3.js": f'import {{ p }} from "./pins-q.js";\nconst s = "{_sha256()}";\n',
            "pins-q.js": "export const p = 1;\n",
            "pool-x1.js": 'import { e } from "./errors-w.js";\n',
            "convert-y2.js": 'import { e } from "./errors-w.js";\n',
            "errors-w.js": "export const e = 1;\n",
            "node.js": 'import { x } from "node:fs";\n',  # a Node entry: never copied
            "browser.d.ts": "export {};\n",
        },
    )
    expected = [
        "browser-worker.js",
        "browser.js",
        "convert-y2.js",
        "errors-w.js",
        "pins-q.js",
        "pool-x1.js",
        "worker-core-z3.js",
    ]
    assert hooks.client_files(dist) == expected
    site = tmp_path / "site"
    assert hooks.copy_client(site, dist=dist) == expected
    copied = site / "conformance" / "try" / "client"
    assert sorted(p.name for p in copied.iterdir()) == expected
    for name in expected:
        assert (copied / name).read_bytes() == (dist / name).read_bytes()


@pytest.mark.parametrize(
    ("browser", "error"),
    [
        ('import { x } from "pyodide";', ValueError),
        ('import { x } from "node:fs";', ValueError),
        ('import { x } from "https://cdn.example/x.js";', ValueError),
        ('import { x } from "../outside.js";', ValueError),
        ('import { x } from "./missing.js";', FileNotFoundError),
    ],
)
def test_the_hook_refuses_what_the_site_cannot_serve(
    hooks: ModuleType, tmp_path: Path, browser: str, error: type[Exception]
) -> None:
    dist = _dist(tmp_path, {"browser.js": browser})
    with pytest.raises(error):
        hooks.client_files(dist)


def test_the_hook_refuses_a_build_of_other_pins(hooks: ModuleType, tmp_path: Path) -> None:
    other = hashlib.sha256(b"another wheel").hexdigest()
    dist = _dist(tmp_path, {"browser.js": f'const s = "{other}";\n'})
    with pytest.raises(ValueError, match="not a build of this checkout"):
        hooks.copy_client(tmp_path / "site", dist=dist)
    assert not (tmp_path / "site" / "conformance").exists()


def test_without_a_build_the_hook_skips_unless_required(hooks: ModuleType, tmp_path: Path) -> None:
    empty = tmp_path / "dist"
    assert hooks.copy_client(tmp_path / "site", dist=empty) == []
    with pytest.raises(FileNotFoundError, match="CONFORMANCE_CLIENT_REQUIRE"):
        hooks.copy_client(tmp_path / "site", dist=empty, require=True)


def test_the_page_imports_what_the_hook_publishes(hooks: ModuleType) -> None:
    # client/ beside the page is where the hook writes, and browser.js is what it starts at.
    assert Path("conformance", "try", "client") == hooks.CLIENT_SITE
    assert hooks.CLIENT_ENTRY == "browser.js"
    assert hooks.CLIENT_DIST == JS / "dist"
    assert "./client/browser.js" in APP


@pytest.mark.skipif(not (JS / "dist" / "browser.js").is_file(), reason="js/ is not built")
def test_the_built_client_is_served_whole(hooks: ModuleType) -> None:
    names = hooks.client_files()
    assert {"browser.js", "browser-worker.js"} <= set(names)
    assert not any(name.startswith(("node", "cli", "http", "hybrid")) for name in names)
    assert any(_sha256() in (JS / "dist" / name).read_text("utf-8") for name in names)


def test_the_docs_workflow_builds_the_client_before_the_site() -> None:
    workflow = _read(ROOT / ".github" / "workflows" / "docs.yml")
    node = re.search(r"uses: actions/setup-node@([0-9a-f]{40})  # v", workflow)
    assert node, "setup-node must be pinned by its full commit SHA"
    setup = workflow[node.start() : workflow.index("- name:", node.start())]
    assert re.search(r"^\s+cache:", setup, re.MULTILINE) is None
    assert "package-manager-cache: false" in setup
    assert re.search(r"^permissions:\n  contents: read$", workflow, re.MULTILINE)
    dev = workflow[workflow.index("- name: Build dev") : workflow.index("- name: Build latest")]
    assert 'CONFORMANCE_CLIENT_REQUIRE: "1"' in dev
    build = "(cd js && npm ci --ignore-scripts && npm run build)"
    assert dev.index(build) < dev.index("mkdocs build --strict")
    latest = workflow[
        workflow.index("- name: Build latest") : workflow.index("- name: Write versions")
    ]
    assert latest.index(build) < latest.index("mkdocs build --strict")


def test_the_e2e_server_serves_the_page_and_the_built_client() -> None:
    server = _read(JS / "e2e" / "conformance" / "serve.mjs")
    served = set(re.findall(r'^  "([^"]+)": "', server, re.MULTILINE))
    assert served == {p.name for p in PAGE.iterdir()}
    assert 'new URL("../../dist/", import.meta.url)' in server
    assert 'const WORKER = "client/browser-worker.js";' in server

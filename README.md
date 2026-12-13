# pyDIGGS

[![PyPI version](https://img.shields.io/pypi/v/pydiggs.svg)](https://pypi.python.org/pypi/pydiggs)
[![Python Versions](https://img.shields.io/pypi/pyversions/pydiggs)](https://pypi.org/project/pydiggs)
[![Downloads](https://static.pepy.tech/badge/pydiggs)](https://pepy.tech/project/pydiggs)
[![Downloads/Month](https://static.pepy.tech/badge/pydiggs/month)](https://pepy.tech/project/pydiggs)
[![Build Status](https://github.com/xinp-hub/pydiggs/actions/workflows/ci.yml/badge.svg)](https://github.com/xinp-hub/pydiggs/actions/workflows/ci.yml)
[![Documentation Status](https://github.com/xinp-hub/pydiggs/actions/workflows/docs.yml/badge.svg)](https://xinp-hub.github.io/pydiggs/)
[![GitHub Issues](https://img.shields.io/github/issues/xinp-hub/pydiggs.svg)](https://github.com/xinp-hub/pydiggs/issues)
[![License](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](https://opensource.org/licenses/Apache-2.0)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25060451.svg)](https://doi.org/10.5281/zenodo.25060451)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/xinp-hub/pydiggs/badge)](https://scorecard.dev/viewer/?uri=github.com/xinp-hub/pydiggs)

pyDIGGS validates, reads, writes, converts and compares
[DIGGS](https://diggsml.org/) files, the open XML standard for geotechnical and
geoenvironmental data. It runs offline on your own machine, so project files never leave
it, and it is free and open source under the Apache License 2.0.

```bash
uv tool install pydiggs   # or: python -m pip install pydiggs  (Python 3.11+)
pydiggs validate BH-01.xml
```

[Documentation](https://xinp-hub.github.io/pydiggs) ·
[Quickstart](https://xinp-hub.github.io/pydiggs/latest/quickstart/) ·
[PyPI](https://pypi.org/project/pydiggs) ·
[Licence and use](https://xinp-hub.github.io/pydiggs/latest/license/) ·
[Stay updated](https://xinp-hub.github.io/pydiggs/latest/stay-updated/)

## Who it is for

### Owners and agencies that receive DIGGS deliverables

* **Check a delivered file.** `pydiggs validate` runs the DIGGS schema, dictionaries and
  business rules and lists every problem with its line and rule
  ([findings](https://xinp-hub.github.io/pydiggs/latest/findings/)).
* **Check that it holds what you asked for** (preview).
  `pydiggs conformance accept B-030.xml --class spt` reports whether a file delivered as,
  say, SPT data has the tests, locations and results DIGGS defines for it
  ([owner acceptance](https://xinp-hub.github.io/pydiggs/latest/conformance/#check-a-delivered-file-owner-acceptance)).
* **Name it in a requirement.** A requirement that anyone can re-run reads, for example:
  "DIGGS files shall be DIGGS 3.0.0 and shall pass `pydiggs validate`, version X.Y.Z,
  with no errors." Every report names the pyDIGGS version that produced it.
* pyDIGGS checks the file, not the engineering in it
  ([professional use](https://xinp-hub.github.io/pydiggs/latest/license/#professional-use)).
* **Run it on a sample delivery:** [examples/owner-acceptance](https://github.com/xinp-hub/pydiggs/tree/master/examples/owner-acceptance).

### Consulting firms and laboratories that produce and exchange data

* **Validate before you send**: one file or a whole folder, by hand or in CI, as text,
  JSON or SARIF ([quickstart](https://xinp-hub.github.io/pydiggs/latest/quickstart/)).
* **Move between AGS4 and DIGGS** with `pydiggs convert`: every value that could not be
  carried is reported, and no unit is ever converted
  ([conversion](https://xinp-hub.github.io/pydiggs/latest/convert/)).
* **See what changed between two issues of a file** with `pydiggs diff`
  ([comparing two files](https://xinp-hub.github.io/pydiggs/latest/diff/)).
* **Run it on sample files:** [examples/consultant-validate-convert](https://github.com/xinp-hub/pydiggs/tree/master/examples/consultant-validate-convert).

### Software vendors adding DIGGS to a product

* **Export and import without writing DIGGS XML** (preview): shape your database into a
  few plain tables and pyDIGGS writes and reads the file
  ([your database to DIGGS](https://xinp-hub.github.io/pydiggs/latest/tables/)).
* **Embed it where your code runs**: Python, command line, HTTP API, container, a stdio
  sidecar for desktop apps in any language, the browser, or the `@pydiggs/client` npm
  package ([choose an integration](https://xinp-hub.github.io/pydiggs/latest/integrations/)).
* **Show that your product reads and writes DIGGS** (preview): `pydiggs conformance`
  grades your export and import on your own machine and writes evidence anyone can re-run
  ([testing DIGGS support](https://xinp-hub.github.io/pydiggs/latest/conformance/)).
* **Ship it in a closed-source or paid product.** The licence allows it;
  [Cite and credit](https://xinp-hub.github.io/pydiggs/latest/credit/) says what the
  project asks for in return.
* **Run it on a sample export:** [examples/vendor-embed](https://github.com/xinp-hub/pydiggs/tree/master/examples/vendor-embed).

### Geotechnical engineers and data analysts

* **Read a file as data.** `pydiggs.read()` returns boreholes, samples, tests and their
  result tables as Python objects or JSON, the same shape for DIGGS 2.5.a, 2.6 and 3.x
  ([reading files](https://xinp-hub.github.io/pydiggs/latest/model/)).
* **Take it into your own tools**: pandas or polars data frames, GeoPackage and
  GeoParquet for GIS
  ([data frames and GIS](https://xinp-hub.github.io/pydiggs/latest/model/#data-frames-and-gis)).
* pyDIGGS carries the data and leaves the calculations to you: it does no corrections,
  correlations or classifications.
* **Run it on a sample file:** [examples/engineer-dataframes](https://github.com/xinp-hub/pydiggs/tree/master/examples/engineer-dataframes).

### AI assistants and coding agents

* **An MCP server** with read-only tools to validate a document, explain a rule and read
  what a file holds ([MCP server](https://xinp-hub.github.io/pydiggs/latest/mcp/)).

<!-- mcp-name: io.github.xinp-hub/pydiggs -->

* **Documentation made to be read by a model**:
  [llms.txt](https://xinp-hub.github.io/pydiggs/llms.txt) lists every page, and
  [AGENTS.md](https://github.com/xinp-hub/pydiggs/blob/master/AGENTS.md) says how to work on, or build on, this repository.
* **Run the agent loop:** [examples/ai-agent](https://github.com/xinp-hub/pydiggs/tree/master/examples/ai-agent).
* **A guide and a skill for agents:** [Using pyDIGGS from an AI agent](https://xinp-hub.github.io/pydiggs/latest/agents/) says which entry point to use and what an agent must not do, and
  [skills/pydiggs](https://github.com/xinp-hub/pydiggs/tree/master/skills/pydiggs) is the same as a `SKILL.md` to copy into an agent host.

## Features

* Validate DIGGS instance files against:
    * DIGGS XSD Schema (**2.5.a**, **2.6**, **3.0.0**) with namespace auto-detect
      (default profile **3.0.0** when the namespace is unknown)
    * DIGGS Standard dictionaries / codeSpace semantics (offline bundle from diggsml.org/def)
    * Schematron business rules (bundled DIGGS lxml-adapted rules by default)
    * Lightweight context checks (structure / SRS / xlink / dataBlock arity)
* Read what is in a file: `pydiggs.read()` returns boreholes, samples, tests and their
  result tables as Python objects and as JSON (diggs-model 1.0), the same shape for
  DIGGS 2.5.a, 2.6 and 3.x ([Reading files](https://xinp-hub.github.io/pydiggs/latest/model/)).
  With the `frames`, `polars` and `gis` extras, `pydiggs.frames` gives pandas or
  polars data frames and `pydiggs.gis` gives GeoDataFrames, GeoPackage and
  GeoParquet files. For reading, the public modules are `pydiggs`, `pydiggs.model`,
  `pydiggs.crs`, `pydiggs.frames` and `pydiggs.gis`.
* AGS4: read, write and check AGS4 files against the AGS4 rules (`pydiggs.ags4`,
  `pydiggs ags4 check`), and convert AGS4 to DIGGS 3.0.0 and DIGGS to AGS4 (4.2 or
  4.1.1) with every loss reported (`pydiggs.convert`, `pydiggs convert`,
  `POST /v1/convert`; [AGS4 files](https://xinp-hub.github.io/pydiggs/latest/ags4/),
  [AGS4 and DIGGS conversion](https://xinp-hub.github.io/pydiggs/latest/convert/)). No AGS dictionary or
  example file is bundled, and pyDIGGS is not an AGS-approved tool.
* Compare two DIGGS files: `pydiggs diff old.xml new.xml` and `pydiggs.diff.compare()`
  list the boreholes, samples, tests and values that were added, removed or changed,
  whatever the `gml:id`s, the element order and the number formatting; a change of unit
  is always reported and nothing is converted
  ([Comparing two files](https://xinp-hub.github.io/pydiggs/latest/diff/)).
* Test how software reads and writes DIGGS (preview): `pydiggs conformance` makes a
  seeded challenge, grades the DIGGS file your software exported (or the answers read
  from an imported file) on your own machine, and writes evidence anyone can re-run.
  A catalogue of every part of DIGGS 3.0.0 shows what is not testable yet
  ([Testing DIGGS support](https://xinp-hub.github.io/pydiggs/latest/conformance/)).
* Flexible validation output:
    * Machine-readable findings with stable rule ids, lines, XPaths and `gml:id`s, as
      JSON (diggs-findings 1.3) or SARIF 2.1.0 (`pydiggs validate`, `validate()`)
    * Write validation errors to log files
    * Print validation errors directly to console
* Command-line interface (CLI) for easy integration
* Use it from any application:
    * Python: `validate()` for files, `validate_bytes()` for uploads and other
      in-memory data
    * Web apps: an HTTP API with OpenAPI 3.1 (the `server` extra, then
      `pydiggs serve --http`, or mount `pydiggs.server.create_router()` in FastAPI)
    * Containers: that HTTP API as a non-root, attested image for amd64 and arm64,
      `ghcr.io/xinp-hub/pydiggs:X.Y.Z` (no `latest` tag)
    * Desktop and native apps: a stdio JSON-RPC 2.0 sidecar (`pydiggs serve --stdio`)
      that any host language can drive
    * AI assistants: an MCP server with read-only tools to validate a document, explain
      rules, and read features, samples, tests and result tables (the `mcp` extra,
      then `pydiggs serve --mcp`)
    * Browsers: in a web page with Pyodide, so the file never leaves the user's machine
      (a dependency-free Web Worker example is in `examples/browser-worker`)

## Security

pyDIGGS treats every DIGGS file as untrusted input. All XML is parsed with external
entities, DTD loading and network access refused, so a file cannot make pyDIGGS read
other local files or contact a server. There are two exceptions:

* A `codeSpace` that points at a local dictionary (`file:///`, `./`, `../`). The DIGGS
  whitelist permits these, and pyDIGGS parses them with the same hardened settings.
* With `DictionarySemanticValidator(allow_network=True)`, which is off by default,
  pyDIGGS downloads dictionaries, but only from whitelisted http/https URLs,
  re-checked on every redirect, with time and size limits.

Schemas and Schematron rules are different: they are code, not data. A custom
`schema_path` or `schematron_path` runs with your permissions (Schematron is compiled to
XSLT, which can read local files), so only pass files you trust. The bundled DIGGS
schemas and rules make no file or network access.

Log files are written to the working directory and are never written through a
symlink. Vulnerabilities: please report them privately (see [SECURITY.md](SECURITY.md)).

Install from the PyPI wheels, which bundle libxml2, rather than building lxml against
an older system libxml2.

## Web Application

Not a Python user? Looking for leveraging the power of pyDIGGS in a modern web application? Check out:

* [DXplorer](https://www.dx-plorer.com)

## Quick Start

Install pydiggs (requires Python 3.11+), then validate a file. The
[Quickstart](https://xinp-hub.github.io/pydiggs/latest/quickstart/) walks through it:
```bash
uv tool install pydiggs   # or: python -m pip install pydiggs
pydiggs validate BH-01.xml
```

Basic usage with Python. `uv tool install` keeps pydiggs in its own environment, so to
import it, add it to your project with `uv add pydiggs` (or pip) first:
```python
from pydiggs import detect_diggs_version, validator

# Profile auto-detected from the instance namespace (unknown → 3.0.0)
validation = validator("path/to/your/diggs_file.xml")

print(detect_diggs_version("path/to/your/diggs_file.xml"))  # "2.5.a", "2.6", or "3.0.0"

# Or pin a profile explicitly (Python API only)
validation = validator("path/to/your/diggs_file.xml", diggs_version="2.6")

# Schema validation
validation.schema_check()

# Dictionary validation (DIGGSml semantic checks; offline dictionaries)
validation.dictionary_check()

# Schematron validation (bundled DIGGS rules by default)
validation.schematron_check()

# Context checks
validation.context_check()

# Or supply a custom Schematron file
validation = validator("path/to/your/diggs_file.xml", schematron_path="path/to/schematron.sch")
validation.schematron_check()
```

Every check at once, as machine-readable findings:
```bash
# JSON (diggs-findings 1.3); exit 0 = no errors, 1 = errors, 2 = usage/unreadable input
pydiggs validate --format json "path/to/your/diggs_file.xml"

# A whole folder as SARIF 2.1.0 for code-scanning tools
pydiggs validate --format sarif --output pydiggs.sarif "path/to/folder"
```
```python
from pydiggs import validate

report = validate("path/to/your/diggs_file.xml")  # prints nothing, writes no files
print(report.ok, report.counts)
for finding in report.findings:
    print(finding.rule_id, finding.severity, finding.line, finding.xpath)
```
See [findings](https://xinp-hub.github.io/pydiggs/latest/findings/) for the format, rule ids,
exit codes and privacy defaults (no snippets, no absolute paths).

Basic usage with CLI:
```bash
# Schema validation (auto-detects DIGGS 2.5.a / 2.6 / 3.0.0)
pydiggs schema_check "path/to/your/diggs_file.xml"

# Dictionary validation
pydiggs dictionary_check "path/to/your/diggs_file.xml"

# Schematron validation (bundled rules)
pydiggs schematron_check "path/to/your/diggs_file.xml"

# Context validation
pydiggs context_check "path/to/your/diggs_file.xml"

# Custom Schematron
pydiggs schematron_check "path/to/your/diggs_file.xml" --schematron_path "path/to/schematron.sch"
```

See [usage](https://xinp-hub.github.io/pydiggs/latest/usage/) for `diggs_version` / `schema_path`
overrides, log output options, and [known limits](https://xinp-hub.github.io/pydiggs/latest/usage/#known-limits)
(dictionary check 12 as WARNING, bundled Schematron subset, and more).

For more detailed information and advanced usage, please see the [documentation](https://xinp-hub.github.io/pydiggs).

## Authors

* **Project lead:** Xin Peng (<xin_peng@outlook.com>)
* **Contributor:** Asitha Senanayake (<asitha.senanayake@utexas.edu>)

## Cite and credit

If pyDIGGS helped produce a report, a paper or a product, please cite it with the version
you used: **Cite this repository** on GitHub, [CITATION.cff](CITATION.cff), or the DOI
[10.5281/zenodo.25060451](https://doi.org/10.5281/zenodo.25060451). A product
that includes pyDIGGS carries its `LICENSE` and `NOTICE`, and the project asks for one
visible line, "Built with pyDIGGS", where the product names what it is built on.
[Cite and credit](https://xinp-hub.github.io/pydiggs/latest/credit/) has the wording, the
badges, the rules for the pyDIGGS name, and what to do (you or your AI coding agent) when
you copy pyDIGGS source into your own tool. Depending on the released package is the
better route: it keeps you on current DIGGS rules and credits the project for you.

## Contributing

Contributions are welcome under the project's Apache-2.0 licence, with each commit signed
off (`git commit -s`) under the
[Developer Certificate of Origin](https://developercertificate.org/). See
[CONTRIBUTING.md](https://github.com/xinp-hub/pydiggs/blob/master/CONTRIBUTING.md).

## Project

pyDIGGS is an independent open-source project.
[Support](https://github.com/xinp-hub/pydiggs/blob/master/SUPPORT.md) says where to get
help and which releases receive fixes,
[Roadmap](https://github.com/xinp-hub/pydiggs/blob/master/ROADMAP.md) where it is heading
and what it will not do,
[Governance](https://github.com/xinp-hub/pydiggs/blob/master/GOVERNANCE.md) who decides and
what happens if the maintainer stops, and the
[Code of conduct](https://github.com/xinp-hub/pydiggs/blob/master/CODE_OF_CONDUCT.md) how
people here treat each other.

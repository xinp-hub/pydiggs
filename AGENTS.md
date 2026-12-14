# Working on pyDIGGS

Instructions for any coding agent, following the cross-tool `AGENTS.md` convention. A human
contributor should read [CONTRIBUTING.md](CONTRIBUTING.md); this file adds what an agent
needs to know before it proposes or changes anything.

## Scope and standing decisions

What the owner has decided pyDIGGS does and does not do. Read it before proposing or
designing anything. Work outside it is not a judgement call: say that it is outside, and
ask the owner first. If the owner changes the scope, record it here in the same pull
request.

- **DIGGS 3.x only for development.** New features, behaviour fixes, examples, docs and
  requests to the DIGGS maintainers target DIGGS 3.0.0 and later. DIGGS 2.6 and earlier
  are frozen: what already ships for them (validating and reading 2.5.a and 2.6 files)
  stays as it is and its tests keep passing, but nothing new is built for them, and a
  defect that only affects 2.x files is documented, not fixed. Two exceptions: a security
  fix, and a crash on a 2.x file, are fixed whatever the version. Removing 2.x support
  would be a breaking change and is not decided. (2026-11-17: 2.6 and earlier have open
  issues in the standard's own schemas and examples.)
- **DIGGS data work only.** pyDIGGS validates, reads, writes, converts and compares DIGGS
  data. It does no engineering calculation, correlation or classification (no SPT
  corrections, soil behaviour type, USCS and the like). (2026-11-16: those are a different
  product.)
- **What pyDIGGS writes is DIGGS 3.0.0.** The writer and the converters never write 2.6.
  (2026-11-11.)
- **No AGS data dictionary and no AGS example file is bundled.** The AGS4 reader, checker
  and converter work without them; test fixtures are written for the purpose. (2026-11-11:
  the terms for redistributing AGS material are not settled.)
- **Values are carried, never converted.** A converter writes a value in the unit the
  source states, or reports it as not converted. It never multiplies one.

## Set up and checks

```bash
uv sync --all-groups --all-extras     # never pip install; uv owns the environment and uv.lock
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest                         # -m "not slow and not scaling" is the fast loop
```

All four must pass before you report work as done. Paste the real output; do not
paraphrase it. A fix comes with a test that fails without it. A change users will notice
gets a line in [CHANGELOG.md](CHANGELOG.md) under "Unreleased", written for users.

## Non-negotiables

- **Public contracts are versioned.** The Python API, the CLI, and the documents pyDIGGS
  writes (diggs-findings, diggs-model, diggs-diff, diggs-capabilities, diggs-conformance
  and its suite version, the conversion
  mapping table, the HTTP and sidecar protocols) each have a version and a schema. Adding
  is a minor change; changing or removing is breaking. Never change one without asking
  the owner.
- **Never weaken a check to make it pass.** No blanket `# noqa`, no bare `# type: ignore`,
  no lowered coverage floor, no `skip` on a failing test.
- **File content is untrusted.** DIGGS and AGS files come from anywhere. Parse XML only
  through `pydiggs._xml`, and bound the work a file can cause. Escape file text where a
  person reads it: terminal output, human-readable reports and logs. Machine-readable
  output (JSON, SARIF) keeps file data as it is, as its contract says
  (`docs/findings.md`); the consumer escapes it for display.
- **Generated files are regenerated, not edited:** `docs/convert-mapping.md`,
  `docs/facts.md`, the marked operations table in `docs/capabilities.md`
  (`scripts/docs_gen.py`), `openapi.json`, `openrpc.json`, `js/src/generated/`, and the hashes in
  `src/pydiggs/PROVENANCE.toml`. Use the script that owns each one.
- **A new source file starts with its licence.** Every `.py` file under `src/pydiggs/`
  begins with the two `SPDX-` comment lines the others have (`tests/test_source_headers.py`
  has the text). Never remove them, and never put them on a file vendored from elsewhere:
  `REUSE.toml` covers those.
- **Commits.** Conventional Commits, one concern per pull request, every commit signed
  off (`git commit -s`). Never add a `Co-authored-by:` or similar trailer naming an AI
  agent, and never commit as an agent identity; CI refuses both.
- **Docs follow the API.** A change to the public API, a console script or an extra needs a
  change to `docs/`, `README.md` or `CHANGELOG.md` in the same pull request, and the
  examples in them run in `tests/test_docs.py`. Never add the `no-docs-needed` label
  yourself: it is the maintainer's override.
- **Features ship with a tutorial.** A new subcommand, option, public name, operation,
  endpoint, sidecar method, MCP tool or JS entry point needs a video tutorial
  (`docs/tutorials/<id>.yml`, see CONTRIBUTING.md) or a waiver with a reason in
  `docs/tutorials/manifest.yml`; `tests/test_tutorials.py` enforces it. Draft a missing one
  as [tools/tutorials/README.md](tools/tutorials/README.md) describes ("Draft a missing tutorial"); the owner reviews it.
  Narration says what is on screen, and a quantity it states is a `claims:` entry. Demo
  data is written for the purpose: never project or client data.
- **The citation follows the release.** `CITATION.cff` holds the newest release's version
  and date; `tests/test_citation.py` fails when a release bump leaves it behind.
- **So does the MCP Registry entry.** `server.json` names the newest release in three
  places (`version`, the package's `version` and the `--with` pin), and the README
  carries the `mcp-name:` line the registry checks; `tests/test_mcp_registry.py` fails
  when a release bump leaves the file behind or the line goes missing. The release
  workflow's `MCP Registry` job publishes the file after PyPI has the release; nobody
  runs `mcp-publisher` by hand.
- **The npm client follows each release by pull request.** After a pyDIGGS release, the
  `npm package follows pyDIGGS` workflow opens one pull request from
  `follow/pydiggs-<version>` that pins the new wheel and bumps `@pydiggs/client`
  (`node js/scripts/follow-pydiggs.mjs --release` does the same by hand). It is not ready
  as opened: a maintainer closes and reopens it to start its checks, and its changelog
  section says only which pyDIGGS it runs, so add what that release changes for users of
  the client. Merging it and the signed `js-vX.Y.Z` tag stay with the maintainer.
- **No secrets.** Publishing uses PyPI Trusted Publishing. If you think you need a token,
  the setup is wrong.

## Reusing pyDIGGS code in another project

If you are reading this repository to build a different tool, not to change pyDIGGS:

- Prefer depending on the released package (`uv add pydiggs`) and its documented API to
  copying or rewriting its source. `docs/integrations.md` lists the entry points: Python,
  command line, HTTP, container, stdio sidecar, MCP, browser, npm.
- If your user asks you to copy or adapt source from here, do all of this in the same
  change, and tell them: keep every copyright and licence line; add "Portions of this file
  are derived from pyDIGGS X.Y.Z (https://github.com/xinp-hub/pydiggs), Copyright 2021-2026
  Xin Peng and the pyDIGGS contributors, licensed under the Apache License, Version 2.0" to
  each file that holds copied or closely adapted code; mark changed files as changed; carry
  `LICENSE` and the contents of `NOTICE`. The schemas, dictionaries and rules under
  `src/pydiggs/` have their own licences (`NOTICE`, `REUSE.toml`), which go with them.
- Do not name the other tool pyDIGGS or anything close to it.

`docs/credit.md` is the full text, with the citation and the name rules.

## Releasing and merging: the owner decides

Do not tag, push to `master`, merge a pull request, approve one, or publish. Only the
owner releases, from a signed tag. If a check or a gate blocks you, that is the gate
working: explain the situation and stop. Never look for a way around it.

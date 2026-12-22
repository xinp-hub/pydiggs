# Contributing

You can check a result, suggest a correction or review a pull request without
write access. Use invented data in public examples. Keep client files, names,
coordinates and credentials private. [Report a security problem privately](https://github.com/xinp-hub/pydiggs/security/advisories/new).

## Try one comparison

After [setting up the project](#development-setup), run this command from
the repository root. The test creates two synthetic DIGGS files in a
temporary directory and compares them offline.

```bash
uv run --locked pytest -q tests/test_examples.py::test_consultant_compares_two_revisions
```

Expect **one passing test**. Compare the two calls to `write_revision` in
[the example](https://github.com/xinp-hub/pydiggs/blob/master/examples/consultant-validate-convert/compare_revisions.py)
with the assertions in
[the test](https://github.com/xinp-hub/pydiggs/blob/master/tests/test_examples.py).

| Measurement | First revision | Second revision | Expected comparison |
| --- | ---: | ---: | --- |
| SPT-1 | 14 | 14 | Omitted because the value stayed the same |
| SPT-2 | 22 | 24 | Reported as a change from 22 to 24 |

The comparison script exits with status `1` when it finds a difference.
The test passes because it expects that difference. If both measurements
appear in the changes, check which fields differ before reporting a bug.

## Choose a contribution

* **Reproduce a problem.** Search [existing issues](https://github.com/xinp-hub/pydiggs/issues)
  first. For a [wrong validation finding](https://github.com/xinp-hub/pydiggs/issues/new?template=finding.yml),
  include the DIGGS version, the rule if known and a minimal synthetic example.
  For a [bug](https://github.com/xinp-hub/pydiggs/issues/new?template=bug.yml),
  include the command, expected result, actual output, operating system and
  versions from `uv run --locked pydiggs --version` and `uv run --locked python --version`.
* **Improve a test or guide.** Pick a [help wanted issue](https://github.com/xinp-hub/pydiggs/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22help%20wanted%22)
  or reproduce a documented example. If a step is missing, propose the smallest
  correction and give the command you used to check it.
* **Review a change.** Choose an [open pull request](https://github.com/xinp-hub/pydiggs/pulls)
  you did not author. Follow the [review guide](https://github.com/xinp-hub/pydiggs/blob/master/GOVERNANCE.md#reviewing-a-change).
  For a partial review, leave a comment with the commit, what you checked,
  the result and what remains untested. For the example above, checking the
  two N values alone tells us nothing about changes to units or depth.
* **Ask a [question](https://github.com/xinp-hub/pydiggs/issues/new?template=question.yml)**
  or [propose a feature](https://github.com/xinp-hub/pydiggs/issues/new?template=feature.yml).
  Describe one task and the result you need.

## Development Setup

### In a dev container (recommended)

[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/xinp-hub/pydiggs?quickstart=1)

The repository ships a dev container (`.devcontainer/`) with uv, Python 3.11–3.14 and the
GitHub CLI, all pinned. Open it in GitHub Codespaces from the badge, or
locally with *Dev Containers: Reopen in Container*. Nothing is installed on your machine,
so any computer with a browser gives you the same environment, and `uv sync` has already
run when it opens.

Commit signing in Codespaces: open
[github.com/settings/codespaces](https://github.com/settings/codespaces), turn on **GPG
verification** and add this repository. GitHub then signs commits made in your codespaces
and shows them as **Verified**; no signing key is copied into the container. To run the
same checks as CI inside it: `uv run ruff check .`, `uv run mypy`, `uv run pytest`.

### On your own machine

Install [uv](https://docs.astral.sh/uv/) and clone the repository. To submit
a change, fork it first and use your fork’s clone URL in the first command.

```bash
git clone https://github.com/xinp-hub/pydiggs.git
cd pydiggs
uv sync --locked --all-groups --all-extras
```

To check a result, return to [the comparison](#try-one-comparison).
For a pull request, create a branch with `git switch -c my-change`. After
editing, run the checks below and inspect `git status` before staging
the files you intended to change.

```bash
uv run --locked pytest
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy
```

Review the [pull request guidelines](#pull-request-guidelines), sign off
your commits, push the branch to your fork and open a pull request against
`xinp-hub/pydiggs` on `master`.

## Pull Request Guidelines

Before you submit a pull request, check that it meets these guidelines:

1. The pull request should include tests.
2. If the pull request adds functionality:
   * Add docstrings to new functions/classes
   * Update the documentation under `docs/`
   * Add the feature to the list in README.md
3. The pull request should work for Python 3.11 and above.
4. Check that all tests pass in the GitHub Actions CI pipeline.
5. Sign off every commit with `git commit -s`. The `Signed-off-by` line certifies the
   [Developer Certificate of Origin 1.1](https://developercertificate.org/), and your
   contribution is licensed under Apache-2.0 like the rest of the project. The
   `DCO sign-off` check fails a pull request with a commit that lacks it; see
   [CONTRIBUTING.md](https://github.com/xinp-hub/pydiggs/blob/master/CONTRIBUTING.md)
   for the terms and for how to fix existing commits.
6. Sign your commits cryptographically as well. `master` only accepts commits that
   GitHub shows as **Verified**. If you need help with signing on a fork, ask
   the maintainer before submitting. SSH
   signing is the simplest setup: register an SSH key on GitHub as a *signing* key, then
   run `git config --global gpg.format ssh`, point `user.signingkey` at the public key,
   and set `commit.gpgsign` to `true`.

## How Pull Requests Are Merged

Every pull request gets a `merge policy` check that puts it in one of three risk tiers.
The tier is worked out from the change itself — who made it, which files it touches and
what the diff contains — never from an automated reviewer's opinion.

* **Tier 0** — Dependabot updates that change only dependency versions: patch and minor
  updates, plus 0.x minor updates of development-only dependencies. These merge on their
  own once CI passes.
* **Tier 1** — small changes by the maintainers to source code, tests or documentation.
  An automated reviewer reads the change, and if it approves and CI passes, the pull
  request merges on its own.
* **Tier 2** — everything else: changes to CI workflows, packaging or dependencies by
  hand, GitHub Actions updates, larger changes, and every pull request from a fork. A
  maintainer reviews and merges these.

Merging never releases the package: release tags and PyPI uploads always need a
maintainer. A merge to `master` does rebuild and redeploy this documentation site.

## Documentation

To build and view the documentation locally:
```bash
uv sync --group docs
uv run mkdocs serve
```

Then visit `http://127.0.0.1:8000` in your web browser.

Four checks keep the documentation true to the code:

* **Generated pages.** `docs/facts.md` (extras, Python range and the `--help` of every
  `pydiggs` command), the operations table in `docs/capabilities.md` and
  `docs/convert-mapping.md` are written from the code. After changing an extra, a
  command-line option or an operation, run `uv run python scripts/docs_gen.py` and commit the
  result; `uv run python scripts/docs_gen.py --check` (and `tests/test_docs.py`) fails on a
  stale page. The `--help` text is captured on Python 3.11, the oldest supported version.
* **Examples run.** `tests/test_docs.py` runs every `python` block in `README.md` and
  `docs/`, top to bottom, one namespace per file, in a scratch directory where the file
  names the guides use (`site.xml`, `site.ags`, `BH-01.xml`) are real files; add a name to
  `DOC_FILES` there when a new example needs another. A block that cannot run in a test
  gets `<!-- skip: next "reason" -->` on the line above it.
* **Docs follow the API.** The `docs follow the API` check fails a pull request that adds,
  removes or changes public API, console scripts or extras without a change to `docs/`,
  `README.md` or `CHANGELOG.md` (`docs/facts.md` does not count). The `no-docs-needed`
  label is the maintainer's override: a maintainer adds it, and an agent never does.
* **Published versions.** The site has two trees: `latest/` is built from the newest
  `vX.Y.Z` tag and `dev/` from `master`, with a notice on every `dev/` page. The history
  page is `CHANGELOG.md` itself, embedded; there is no second copy to keep in step.
  Unversioned addresses keep working, because pyDIGGS emits them (problem types, the SARIF
  `helpUri`): `scripts/docs_site.py` writes a redirect stub at `/<page>/` for every page of
  `latest/` (of `dev/` before the first release) that keeps the `?query` and `#fragment`,
  and a root `404.html` that sends any other unversioned path to `latest/`. A new page
  needs nothing extra; one named like a root entry (`dev`, `latest`, `schemas`, a version)
  gets no stub.

## Testing

To run a subset of tests:
```bash
uv run pytest tests/test_pydiggs.py
```

To run tests with coverage:
```bash
uv run pytest --cov=pydiggs --cov-report=term-missing
```

## Type Checking

The project uses type hints and mypy (strict) for type checking:
```bash
uv run mypy src
```

## Code Style

The project follows ruff's formatter and linter. Style is enforced with:
* ruff (lint + format)
* GitHub Actions CI

## Deploying

A reminder for the maintainers on how to deploy:

1. Update `CHANGELOG.md` and bump `version` in `pyproject.toml`.
2. Tag a release (`vX.Y.Z`) and push the tag. Only the maintainer releases, from a signed tag.
3. GitHub Actions `publish.yml` builds with a fixed `SOURCE_DATE_EPOCH` and publishes to PyPI via Trusted Publishing (OIDC; no API token). The `pypi` environment requires a human reviewer.

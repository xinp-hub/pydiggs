# OpenSSF Passing application draft

Prepared 17 December 2026 for [pyDIGGS](https://github.com/xinp-hub/pydiggs).
Use the [current Passing form](https://www.bestpractices.dev/en/criteria/0) and
[project site](https://xinp-hub.github.io/pydiggs/). This worksheet is unsubmitted.
Each row groups related form fields. Confirm each answer against the public revision
being assessed before selecting a status. Leave unresolved items open and use N/A
only when the form permits it and the project meets the stated exception.

## Answers supported by public evidence

| Fields | Suggested answer and evidence |
|---|---|
| description_good, interact, discussion, english | We document DIGGS file validation and conversion, installation and support in English in the [README](../README.md) and [support guide](../SUPPORT.md). Users can discuss changes in [issues](https://github.com/xinp-hub/pydiggs/issues). |
| contribution, contribution_requirements | We accept pull requests. [Contributing](../CONTRIBUTING.md) covers sign-off, licensing and required checks. |
| license_location | The [root licence](../LICENSE), [third-party notices](../NOTICE) and [per-file declarations](../REUSE.toml) identify the terms. See the scope question below. |
| documentation_basics, documentation_interface | We publish [installation instructions](../docs/installation.md), a [quick start](../docs/quickstart.md), [Python reference](../docs/reference.md) and [integration guide](../docs/integrations.md). |
| sites_https, delivery_mitm | Our GitHub repository, documentation and [PyPI downloads](https://pypi.org/project/pydiggs/) support HTTPS. [Release controls](../SECURITY.md) include signed artifacts and attestations. |
| maintained, repo_public, repo_track, repo_interim, repo_distributed | Public Git [history](https://github.com/xinp-hub/pydiggs/commits/master/) shows intermediate changes, contributors and dates between releases. |
| version_unique, version_semver, version_tags, release_notes | We use distinct version numbers, [release tags](https://github.com/xinp-hub/pydiggs/tags) and a [human-readable changelog](../CHANGELOG.md). Verify the version policy against the latest release. |
| report_process, report_tracker, report_archive | [Issue forms](ISSUE_TEMPLATE/) and the [searchable tracker](https://github.com/xinp-hub/pydiggs/issues?q=is%3Aissue) preserve reports and replies. |
| vulnerability_report_process, vulnerability_report_private | [Security policy](../SECURITY.md) gives a private GitHub reporting route, fallback address and response targets. |
| build, build_common_tools, build_floss_tools | The [Python package](../pyproject.toml) builds with uv and Hatchling. See the [release workflow](workflows/publish.yml) for the automated build. |
| test, test_invocation, test_continuous_integration | We publish [tests](../tests/) and run pytest in [CI](workflows/ci.yml). Contributors use `uv run pytest`. |
| test_policy, tests_documented_added, tests_are_added | Our [contribution guide](../CONTRIBUTING.md) and [PR checklist](pull_request_template.md) require tests. [CLI changes](https://github.com/xinp-hub/pydiggs/pull/539/files) and [frame changes](https://github.com/xinp-hub/pydiggs/pull/518/files) include regressions. |
| warnings, warnings_fixed, warnings_strict | We run Ruff and mypy in CI. [Pytest settings](../pyproject.toml) promote warnings to errors except ResourceWarning. Explain this exception when assessing strictness. |
| static_analysis, static_analysis_common_vulnerabilities, static_analysis_often | The [security workflow](workflows/security.yml) runs Python and Actions CodeQL with security-extended queries on pull requests, pushes to master and a weekly schedule. [Run at 5810cc0](https://github.com/xinp-hub/pydiggs/actions/runs/50209113469) completed the CodeQL job. A successful run does not establish that all findings are resolved. |

## Evidence still needed

| Fields | Maintainer action before answering |
|---|---|
| floss_license, floss_license_osi | Distinguish Apache-2.0 project code from [bundled data](../docs/license.md), including [upstream material without stated terms](../LICENSES/LicenseRef-DIGGS-Unstated.txt). Confirm the assessed scope and eligibility with the program before claiming all required software is FLOSS. |
| report_responses, enhancement_responses | From 17 October through 17 December 2026, the [public issue tracker](https://github.com/xinp-hub/pydiggs/issues?q=is%3Aissue+created%3A2026-10-17..2026-12-17) had 17 automated package follow-ups and two scheduled scan notices. No human bug reports or enhancement requests were found there. Check other channels and the form’s empty-category rules. Do not infer a response rate from zero reports. |
| vulnerability_report_response | Privately check every report in the last six months against the 14-day initial response limit. Report aggregate results only. A policy target alone cannot establish compliance. |
| release_notes_vulns, vulnerabilities_fixed_60_days, vulnerabilities_critical_fixed | Match published advisories to release notes and fix dates. Check open findings for public medium or higher issues older than 60 days and review critical response times. |
| no_leaked_credentials | Check current secret alerts and revocation records privately. [Security history](../SECURITY.md) discloses a revoked token. Never paste secrets into the form. |
| test_most | Record actual branch coverage at the assessed commit and identify untested input classes. The configured 75% floor alone cannot establish coverage. |
| know_secure_design, know_common_errors | A primary developer should attest to relevant knowledge and cite examples such as the [XML security tests](../tests/test_xml_security.py). |
| crypto_published, crypto_call, crypto_floss, crypto_keylength, crypto_working, crypto_weaknesses, crypto_pfs, crypto_password_storage, crypto_random, delivery_unsigned | Inventory runtime cryptography, transport, external TLS termination, credential handling and update paths. Distinguish [optional evidence signing](../docs/conformance-signing.md) from built-in behaviour. Check every downloaded digest against its trust source. |
| static_analysis_fixed, dynamic_analysis_fixed | Review findings and fixes privately, including unresolved exploitable medium or higher findings. Record affected releases and dates without disclosing embargoed details. |
| dynamic_analysis, dynamic_analysis_unsafe, dynamic_analysis_enable_assertions | Record actual analysis runs, assertion settings and coverage of native components such as libxml2. Ordinary unit tests alone do not establish these answers. |

## Keeping the evidence current

The program API returned no entry for the canonical repository URL on 17 December
2026. Check again before starting a new application.
The project owner should confirm the declarations and review the public preview.
After registration, record the public project URL here. Display a badge only for
the status the program actually reports.

Recheck the form quarterly and after changes to distribution, ownership or security
policy. Replace stale evidence with links pinned to the assessed revision. Review
[Silver](https://www.bestpractices.dev/en/criteria/1) once Passing is confirmed.

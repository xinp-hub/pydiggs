# How pyDIGGS is run

pyDIGGS is an independent open-source project under the Apache License 2.0. It is not a
product of the DIGGS project, the ASCE Geo-Institute or any company. This page says who
decides, how others can take part, and what happens if the current maintainer stops.

## Who decides

**Xin Peng** created pyDIGGS and is its lead maintainer. Today the lead maintainer:

- decides what pyDIGGS does and does not do (the standing decisions are in
  [AGENTS.md](AGENTS.md#scope-and-standing-decisions) and summarised in
  [ROADMAP.md](ROADMAP.md));
- reviews and merges pull requests;
- makes every release, from a tag signed with a key listed in
  [.github/release-signers](.github/release-signers).

Decisions are made in the open: in issues and pull requests, where anyone can comment and
where the reasons stay on record.

## Taking part

Everyone is welcome to report a problem, ask for a feature, or send a pull request.
[CONTRIBUTING.md](CONTRIBUTING.md) says how, and
[CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) says how people here treat each other.

## Becoming a maintainer

The project is open to more maintainers, and one maintainer is fewer than it should have.
A contributor is invited to become a maintainer by the lead maintainer after sustained,
careful work on the project: pull requests that needed little rework, reviews of other
people's changes, and help for users in issues. Ask if you are interested.

A maintainer can review and merge pull requests. The right to make releases is given
separately, by adding the person's signing key to `.github/release-signers` in a reviewed
pull request, because a release reaches every user.

With more than one maintainer, a change is merged when one maintainer other than its
author approves it. If maintainers disagree and cannot settle it, the lead maintainer
decides.

## If the lead maintainer stops

Nobody can promise to maintain a project for ever, so this is what users can rely on:

- **The code stays available and usable.** Everything is under the Apache License 2.0.
  Every release stays on PyPI and on GitHub, and from 1.23.1 each release is archived on
  Zenodo (<https://doi.org/10.5281/zenodo.25060451>). Anyone may keep using, changing and
  redistributing it under the licence, whoever maintains it.
- **Handing over.** If the lead maintainer plans to step back, the role passes to another
  maintainer, and the change is announced in the repository's README and in a release.
- **If there is no other maintainer**, the README will say that the project is no longer
  maintained before the repository is archived, so that nobody mistakes an unmaintained
  project for a maintained one. A fork may continue the work under the licence;
  [Cite and credit](docs/credit.md#use-of-the-name) says how a fork may use the name.

There is no named successor today. A second maintainer is the project's first governance
goal.

## Changing this document

Changes are proposed by pull request, like any other change, and merged by the lead
maintainer.

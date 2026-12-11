# Roadmap

This page says where pyDIGGS is heading and what it will not do. It gives a direction,
not dates: pyDIGGS is maintained by volunteers, and a promised date would be a guess.
What has shipped is in the [changelog](CHANGELOG.md).

## What pyDIGGS is for

pyDIGGS validates, reads, writes, converts and compares DIGGS data, offline, so that
owners, consulting firms, laboratories, software vendors and engineers can exchange
geotechnical and geoenvironmental data they can trust. Checking a file never needs the
network, and a file never leaves the machine it is checked on.

## Standing decisions

These are settled. Work outside them is not planned, and a request for it will be
declined or pointed elsewhere.

- **DIGGS 3.x for new work.** New features and fixes target DIGGS 3.0.0 and later.
  Validating and reading DIGGS 2.5.a and 2.6 files stays as it is; nothing new is built
  for them.
- **Data work only.** No engineering calculation, correlation or classification (no SPT
  corrections, soil behaviour type, USCS and the like).
- **pyDIGGS writes DIGGS 3.0.0.** The writer and the converters never write 2.6.
- **Values are carried, never converted.** A converter writes a value in the unit the
  source states, or reports that it was not converted.
- **No AGS data dictionary and no AGS example file is bundled.** The AGS4 reader, checker
  and converter work without them.

The full wording and the date of each decision are in
[AGENTS.md](AGENTS.md#scope-and-standing-decisions).

## In preview today

These work and are documented, but their commands, identifiers and output may still
change before they are declared stable. Feedback now has the most effect.

- **Conformance testing** (`pydiggs conformance`): showing that a product reads and
  writes DIGGS, checking that a delivered file holds what was asked for, and signing the
  evidence.
- **Your database to DIGGS** (`pydiggs.tables` and mapping files): exporting and
  importing without writing DIGGS XML by hand.

## Direction

In no fixed order:

- **Stabilise the preview features**, once people outside the project have used them and
  said what does not fit.
- **Work with the DIGGS standard.** Report problems found in the standard's schemas,
  dictionaries and rules to the DIGGS project.
- **Agree with the other DIGGS validators.** Where pyDIGGS and the DIGGS project's own
  validator disagree about a file, find out which is right and fix or report it.
- **Make pyDIGGS easy to build on**: stable JSON output, examples that run, and
  documentation that both people and AI assistants can work from.
- **More than one maintainer.** See [GOVERNANCE.md](GOVERNANCE.md).

## Proposing something

Open a [feature request](https://github.com/xinp-hub/pydiggs/issues/new/choose) and
describe the task you are trying to do. A request that says who needs it and why is
easier to place than one that names only a solution.

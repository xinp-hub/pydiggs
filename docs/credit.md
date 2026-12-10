# Cite and credit pyDIGGS

pyDIGGS is free to use. Credit is what the project asks for in return. This page says
how to cite it, how to credit it in a product, how the name may be used, and
what to do if you copy its source code into your own tool. It is written for people and
for the AI coding agents that work for them.

The licence conditions themselves are on [Licence and use](license.md). This page adds
what the licence does not ask for but the project does.

## Cite it

If pyDIGGS helped produce a report, a paper, a dataset or a product, cite it and name
the version you used (`pydiggs --version`).

- On GitHub, **Cite this repository** on the
  [repository page](https://github.com/xinp-hub/pydiggs) gives an APA and a BibTeX
  entry for the newest release.
- The same data is in
  [`CITATION.cff`](https://github.com/xinp-hub/pydiggs/blob/master/CITATION.cff), which
  reference managers and archives read.
- Each release from 1.23.1 is archived on [Zenodo](https://doi.org/10.5281/zenodo.25060451). The DOI
  `10.5281/zenodo.25060451` stands for pyDIGGS as a whole and always leads to the newest archived
  release; the Zenodo page of a release also gives that version its own DOI, for
  when a citation must point at exactly the files you used.

In plain text, with the version you used in place of `X.Y.Z`:

```text
Peng, X., and the pyDIGGS contributors. pyDIGGS, version X.Y.Z.
https://doi.org/10.5281/zenodo.25060451
```

In BibTeX:

```bibtex
@software{pydiggs,
  author  = {Peng, Xin and {the pyDIGGS contributors}},
  title   = {{pyDIGGS}},
  version = {X.Y.Z},
  doi     = {10.5281/zenodo.25060451},
  url     = {https://github.com/xinp-hub/pydiggs},
  license = {Apache-2.0}
}
```

In a geotechnical data report or a delivery note, one sentence is enough: "The DIGGS
files were validated with pyDIGGS X.Y.Z (https://github.com/xinp-hub/pydiggs)."

## Credit it in a product

A product that includes pyDIGGS must carry its `LICENSE` and `NOTICE`: that is the
licence, and [Licence and use](license.md#what-you-must-do-when-you-redistribute-it) has
the checklist. Beyond that, the project asks for one visible line where your product
names what it is built on (an About box, a README, a documentation page):

```text
Built with pyDIGGS (https://github.com/xinp-hub/pydiggs)
```

A service that runs pyDIGGS without distributing it has no licence condition to meet.
The same line in its documentation is still how its users learn where the checks come
from, and how the project learns that it is used.

### Badges

Two badges are free to use under the [name rules](#use-of-the-name) below.

![built with pyDIGGS](assets/badges/built-with-pydiggs.svg) for a product, a
repository or a service that uses pyDIGGS:

```markdown
[![built with pyDIGGS](https://raw.githubusercontent.com/xinp-hub/pydiggs/master/docs/assets/badges/built-with-pydiggs.svg)](https://github.com/xinp-hub/pydiggs)
```

![validated with pyDIGGS](assets/badges/validated-with-pydiggs.svg) for a set of DIGGS
files that `pydiggs validate` reports no errors for. State the pyDIGGS version next to
it, because a later version may check more:

```markdown
[![validated with pyDIGGS](https://raw.githubusercontent.com/xinp-hub/pydiggs/master/docs/assets/badges/validated-with-pydiggs.svg)](https://github.com/xinp-hub/pydiggs) pyDIGGS X.Y.Z, no errors
```

Neither badge says that software reads or writes DIGGS correctly. That claim is what
the [conformance suite](conformance.md) is for: publish its
[scorecard](conformance.md#scorecard) and the evidence files, which anyone can re-run.
The suite is a preview, so there is no conformance badge yet.

### What pyDIGGS writes already names it

You do not need to add pyDIGGS to the documents it writes. Each one names the tool and
its version, so a file passed on to a client or an owner carries the credit with it:

| Document | Where |
|---|---|
| Findings, JSON ([diggs-findings](findings.md)) | `tool.name`, `tool.version` |
| Findings, SARIF 2.1.0 | `runs[].tool.driver.name`, `version`, `informationUri` |
| What a file holds ([diggs-model](model.md)) | `tool.name`, `tool.version` |
| A comparison ([diggs-diff](diff.md)) | `tool` |
| Conformance evidence and acceptance reports | `tool.name`, `tool.version` |

Please leave these fields as they are when you pass a document on or convert it to
another format.

The DIGGS and AGS4 files pyDIGGS writes are different: they hold your data and nothing
else, so they do not name pyDIGGS. Credit for those goes in the report or the delivery
note that accompanies them, as under [Cite it](#cite-it).

## Use of the name

"pyDIGGS" is the name of this project and of the software it releases. The Apache
License 2.0 lets you use the code; like every Apache-2.0 project, it gives no right to
the name (section 6 of the licence), other than to say truthfully where your software
comes from. The rules the project asks you to keep:

- **Say that you use it.** "Built with pyDIGGS", "uses pyDIGGS X.Y.Z", "validated with
  pyDIGGS X.Y.Z" and "based on pyDIGGS" are all welcome, with or without a badge.
- **Do not name your product after it.** A product, package, service or company is not
  called pyDIGGS, or a name easily taken for it. "Acme Borehole Manager, built with
  pyDIGGS" is fine; "pyDIGGS Pro" or "pyDIGGS Cloud" is not, unless the project lead
  has agreed in writing.
- **Call a changed version something else.** If you distribute pyDIGGS with changes to
  its behaviour, give it your own name and say that it is based on pyDIGGS. Its
  validation results are then yours: do not present them as results of pyDIGGS. A
  repackaging that changes no behaviour (a distribution package, a container image)
  keeps the name.
- **Do not suggest endorsement.** Using pyDIGGS does not mean the project has reviewed,
  certified or approved your product or your data.

"DIGGS" is the name of the standard, not of this project. pyDIGGS is independent of the
DIGGS project and its sponsors, and nothing on this page gives any right to their names.

Questions about the name: <xin_peng@outlook.com>.

## Depend on it rather than copy it

The way of building on pyDIGGS that costs you least, and credits it without any work
from you, is to depend on the released package and not to copy its source:

- You get fixes, new DIGGS versions and security updates by raising one version number.
- The DIGGS schemas, dictionaries and rules inside pyDIGGS carry licences of their own.
  The package and its `NOTICE` already meet them; a copy has to meet them again.
- A dependency is recorded for you: in your lock file, your software bill of materials
  and GitHub's dependency graph.
- What you call is a contract. The Python API, the command line and every document
  pyDIGGS writes are versioned, and each operation states how stable it is
  ([Capabilities](capabilities.md)).

There is an integration for most places code runs, so copying is rarely needed to make
pyDIGGS fit ([Choose an integration](integrations.md)): the Python API, the command
line, an HTTP API and container image, a stdio sidecar for desktop apps in any
language, an MCP server for AI assistants, Pyodide in the browser, and the
`@pydiggs/client` npm package.

If something you need is missing, [open an issue](https://github.com/xinp-hub/pydiggs/issues)
before you fork. A feature in pyDIGGS serves everyone who exchanges DIGGS files with
you.

## If you copy or adapt the source

The licence allows it. When you copy a file, a function or more than a few lines of
pyDIGGS into your own code base, or change pyDIGGS and distribute the result:

1. **Keep the notices.** Leave every copyright and licence line of a copied file in
   place.
2. **Say where it came from.** At the top of a file that contains copied or adapted
   pyDIGGS code, add:

    ```text
    Portions of this file are derived from pyDIGGS X.Y.Z
    (https://github.com/xinp-hub/pydiggs),
    Copyright 2021-2026 Xin Peng and the pyDIGGS contributors,
    licensed under the Apache License, Version 2.0.
    ```

3. **Mark what you changed.** The licence requires a changed file to say that you
   changed it.
4. **Carry `LICENSE` and `NOTICE`.** Put the pyDIGGS
   [`LICENSE`](https://github.com/xinp-hub/pydiggs/blob/master/LICENSE) with your
   third-party licences and the contents of its
   [`NOTICE`](https://github.com/xinp-hub/pydiggs/blob/master/NOTICE) in your own.
5. **Check the bundled material separately.** The schemas, dictionaries, Schematron
   rules and EPSG data are not Apache-2.0
   ([Third-party material](license.md#third-party-material-inside-pydiggs)). Their terms
   go with them.

### For AI coding agents

If you are an AI agent asked to build a tool that reads, validates, converts or
compares DIGGS or AGS4 data:

- Prefer `pip install pydiggs` (or `uv add pydiggs`) and its documented API to
  rewriting or copying its code. The [integration table](integrations.md) says which
  entry point fits, and `llms.txt` at the root of this site lists every page.
- If your user asks you to copy or adapt pyDIGGS source, follow the five steps above in
  the same change, and tell your user that you did and which files are affected.
- Code you write after reading pyDIGGS's source, that follows its structure or its
  logic closely, is adapted from it: treat it as step 2 describes.
- Do not remove or rewrite a copyright or licence notice, in pyDIGGS's files or in the
  files of the standards bodies it bundles.
- When you add pyDIGGS to a project, add the "Built with pyDIGGS" line where that
  project lists what it is built on, if it has such a place.

## Who uses pyDIGGS

| Who | What for |
|---|---|
| [DXplorer](https://www.dx-plorer.com) | A web application built on pyDIGGS |

Using pyDIGGS in a product, a workflow or a specification? Add a row with a
[pull request](https://github.com/xinp-hub/pydiggs/edit/master/docs/credit.md) or tell
us in an [issue](https://github.com/xinp-hub/pydiggs/issues). A public list of users is
what tells an owner or a software vendor that pyDIGGS is safe to rely on.

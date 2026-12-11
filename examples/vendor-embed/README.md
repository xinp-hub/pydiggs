# Software vendors: call pyDIGGS from your product

For a team that adds DIGGS export or import to a product and wants to check what it
writes.

pyDIGGS runs on the user's machine and makes no network call when it validates, so a
customer's project data never leaves it. The licence allows use in a closed-source or
paid product; [Cite and credit](https://xinp-hub.github.io/pydiggs/latest/credit/)
says what the project asks for in return.

## Findings as JSON, from Python

```bash
uv add pydiggs
uv run python embed.py              # checks a sample export the script writes itself
uv run python embed.py export.xml   # checks your file
```

```text
export.xml: valid, counts {'error': 0, 'warning': 0, 'info': 0}
```

`embed.py` is one function, `check_export(content, name)`. It takes the bytes of a
document (an upload, a database blob, your exporter's output) and returns a
[diggs-findings 1.3](https://xinp-hub.github.io/pydiggs/latest/findings/) document as a
dict. `validate_bytes()` never touches the file system and applies the size and time
limits you give it. The script also writes `findings.json` and exits 1 when there is an
error.

Finding messages quote the file. Escape them before you put them in a web page, a
terminal or a prompt.

## Fail a build on findings

This is a snippet for your own repository, not a workflow in this one. It validates
every `.xml` file your tests export, and fails the job when one has an error. The
actions are pinned to the commits pyDIGGS's own CI uses; pin the ones you use.

```yaml
name: diggs-export
on: [push, pull_request]
permissions:
  contents: read
jobs:
  validate:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1  # v7.0.1
      - uses: astral-sh/setup-uv@68559e99cc807c1eb7e9238fd43a15bba460eec2  # v10.3.3
      - run: make export-samples   # your step: write sample exports into exports/
      - run: uvx --from pydiggs==X.Y.Z pydiggs validate exports/ --format sarif --output pydiggs.sarif
      # The step above exits 1 on an error (add --fail-on warning to fail on warnings too),
      # which fails the job. The SARIF file is the report.
```

Replace `X.Y.Z` with the pyDIGGS version you tested against, so a new release never
changes your build on its own. Exit codes: 0 no errors, 1 an error, 2 a file that could
not be read. The SARIF file can be uploaded to GitHub code scanning, which shows each
finding on its line.

## Show that your product reads and writes DIGGS (preview)

`pydiggs conformance` is a preview. It makes a seeded challenge, grades the DIGGS file
your product exports on your own machine, and writes evidence anyone can re-run:

```bash
pydiggs conformance new spt-export --product "MyLog" --product-version 4.2.1 -o challenge
pydiggs conformance grade challenge my-export.xml
```

The result is self-tested. It shows a file passed a published test; it does not show
which software wrote the file and it is not a certification by the DIGGS committee or the
ASCE Geo-Institute. See
[Testing DIGGS support](https://xinp-hub.github.io/pydiggs/latest/conformance/).

## Other ways in

[Choose an integration](https://xinp-hub.github.io/pydiggs/latest/integrations/): HTTP
API, container, stdio sidecar for desktop apps in any language, browser, and the
`@pydiggs/client` npm package. To write a file from your database without writing DIGGS
XML, see [your database to DIGGS](https://xinp-hub.github.io/pydiggs/latest/tables/)
(preview).

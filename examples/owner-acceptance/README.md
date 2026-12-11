# Owner acceptance: check a delivered folder of DIGGS files

For an owner or agency that receives DIGGS files from a consultant or a laboratory and
has to say yes or no.

pyDIGGS checks the file, not the engineering in it. It does not compare any value with
the field or laboratory records, so a wrong blow count passes.

## Run it

```bash
uv add pydiggs
uv run python make_sample_delivery.py delivery/
uv run python check_delivery.py delivery/ --class spt
```

`make_sample_delivery.py` writes three made-up files. `check_delivery.py` checks every
`.xml` file under the folder and prints:

```text
ACCEPT  BH-01.xml  (valid, 0 error(s))
REJECT  BH-02.xml  (not-valid, 1 error(s))
REJECT  BH-03.xml  (valid, 0 error(s))
1 accepted, 2 rejected; see report.txt
```

BH-03.xml is valid DIGGS but holds no standard penetration test, so it is rejected for
an SPT delivery. That is the difference between `validate` (is the file correct?) and
`conformance accept` (does it hold what you asked for?).

The script writes two files to the current folder:

- `report.txt`: for each rejected file, the requirement not met and each error with its
  line, rule id and how to fix it. Send it back to the supplier.
- `findings.json`: every finding of every file, as
  [diggs-findings 1.3](https://xinp-hub.github.io/pydiggs/latest/findings/).

The exit status is 0 when every file is accepted and 1 when any is rejected.

## The same with the command line

```bash
pydiggs validate delivery/ --output findings.txt        # every file, as text
pydiggs validate delivery/ --format json --output findings.json
pydiggs conformance accept delivery/BH-01.xml --class spt --report acceptance.html
```

`--class` is one of `spt`, `cpt`, `dissipation`, `in-situ-strength`, `pressuremeter`,
`mwd`, `lab-index`, `deep-foundations`, `grouting`, `monitoring` and `geophysics`.
`conformance accept` is a preview: its requirements, ids and JSON may still change. It
checks one file at a time, and its report names the file by its SHA-256.

## A sample clause for your specification

This is a **sample to adapt, not legal text**. Have your own advisers decide what your
contract needs.

> DIGGS files shall be DIGGS 3.0.0 and shall pass `pydiggs validate`, version X.Y.Z,
> with no errors.

Every pyDIGGS report names the version that produced it, so the supplier and you can
re-run the same check and get the same answer.

## More

- [Findings](https://xinp-hub.github.io/pydiggs/latest/findings/): the format, rule ids
  and exit codes.
- [Owner acceptance](https://xinp-hub.github.io/pydiggs/latest/conformance/#check-a-delivered-file-owner-acceptance):
  the requirements each class checks.

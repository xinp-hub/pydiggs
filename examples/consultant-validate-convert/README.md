# Consultants and laboratories: validate, convert, compare

For a firm that produces DIGGS or AGS4 data and sends it to a client.

## Validate before you send

```bash
uv tool install pydiggs
pydiggs validate deliver/                    # every .xml file under the folder
pydiggs validate deliver/ --fail-on warning  # exit 1 on a warning as well
pydiggs validate deliver/ --format sarif --output pydiggs.sarif   # for code-scanning tools
```

Exit status: 0 no errors, 1 at least one error, 2 a file that could not be read. Put the
same command in CI and the client's check is one you have already passed.

## Convert AGS4 to DIGGS

```bash
uv add pydiggs
uv run python convert_ags4.py
```

`convert_ags4.py` writes its own small AGS4 file, `site.ags`, with made-up data: pyDIGGS
bundles no AGS file. It converts it to `site.xml`, checks the result and prints what was
not carried over cleanly:

```text
wrote site.xml (4672 bytes), complete: True
output validates: True
lossless: False
  warning convert.assumed: Ground levels (LOCA_GL) of LOCA were written as the third coordinate of a CRS that does not state their vertical datum (1 time).
  warning convert.unmapped-heading: Heading LOCA_XCOL of LOCA is not in the mapping table; not converted (1 value).
```

Nothing is hidden. A value pyDIGGS cannot place is named, and kept in `site.residual.ags`
so you can send it on by another route. A value is written in the unit the AGS4 file
states; pyDIGGS never converts a unit.

The command line does the same on your own file:

```bash
pydiggs convert site.ags -o site.xml --report site.findings.json --residual left.ags
pydiggs validate site.xml
pydiggs convert site.xml -o back.ags --to ags4      # DIGGS to AGS4 4.2; --ags-version 4.1.1 for 4.1.1
```

`--fail-on loss` makes the command exit 1 when anything was lost, not only on an error.
pyDIGGS is not an AGS-approved tool; see
[AGS4 files](https://xinp-hub.github.io/pydiggs/latest/ags4/).

## Compare two issues of a file

```bash
uv run python compare_revisions.py
```

The script writes `rev1.xml` and `rev2.xml`, with one blow count corrected, and prints
what changed:

```text
the files differ
changed measurements SPT-2
    results[0].columns[n_value].cells[1]: 22.0 -> 24.0
```

Only what the files describe is compared, so a re-export with new `gml:id`s or another
element order is not a change. The command line gives the same report, and exits 1 when
the files differ:

```bash
pydiggs diff rev1.xml rev2.xml
```

## More

- [Quickstart](https://xinp-hub.github.io/pydiggs/latest/quickstart/)
- [AGS4 and DIGGS conversion](https://xinp-hub.github.io/pydiggs/latest/convert/)
- [Comparing two files](https://xinp-hub.github.io/pydiggs/latest/diff/)

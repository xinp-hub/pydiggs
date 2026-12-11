# Geotechnical engineers: a DIGGS file as data frames

For an engineer or analyst who wants the numbers in pandas, not in XML.

pyDIGGS carries the data and leaves the calculations to you. It does no corrections,
correlations, classifications or unit conversions, and the frames hold values as the
file states them.

## Run it

```bash
uv add "pydiggs[frames]"
uv run python to_frames.py              # reads a sample file the script writes itself
uv run python to_frames.py site.xml     # reads your file
```

```text
 key name  total_depth total_depth_uom
BH-1 BH-1         12.0               m
  key feature             procedure
SPT-1    BH-1 DrivenPenetrationTest
SPT-2    BH-1 DrivenPenetrationTest
SPT-3    BH-1 DrivenPenetrationTest
measurement feature  depth  n_value
      SPT-1    BH-1    3.0     14.0
      SPT-2    BH-1    6.0     22.0
      SPT-3    BH-1    9.0     31.0
```

The script writes the last table to `spt.csv`.

## What it shows

- `pydiggs.read(path)` returns the model: boreholes, samples, tests and result tables.
  It works on a file that does not validate; run `pydiggs validate` for a verdict.
- `frames.to_pandas(model, view)` gives one data frame per view: `features`, `samples`,
  `layers`, `measurements` and `results`. Filter by `kind` or `procedure` to get one
  tidy table.
- Columns in `results` are named by their DIGGS property key (`n_value`,
  `tip_resistance`). Different test types have different columns, so filter by
  `procedure` first.
- Units are not in the frame; they are in the model, beside the values. A test measured
  at a single depth keeps that depth on its result table, so the script reads it from the
  model and joins it on the test's key.
- `uv add "pydiggs[polars]"` gives `frames.to_polars()` with the same views, and
  `pydiggs[gis]` gives GeoPackage and GeoParquet for GIS
  ([data frames and GIS](https://xinp-hub.github.io/pydiggs/latest/model/#data-frames-and-gis)).

## More

- [Reading files](https://xinp-hub.github.io/pydiggs/latest/model/): the model, the
  coordinate reference systems and the limits.

# Continuous fuzzing

[ClusterFuzzLite](https://google.github.io/clusterfuzzlite/build-integration/python-lang/)
runs Atheris in a read-only GitHub Actions job. Relevant pull requests get two
minutes. Scheduled runs get 20 minutes Monday through Saturday and one hour on
Sunday. Use **Actions → ClusterFuzzLite → Run workflow** on the prospective
release commit for another hour before a major release. Check the run's commit
and result before signing. All runs use code-change mode to report crashes
without a writable storage repository or shared corpus.

The first byte modulo three selects a path. The remaining bytes supply the data.

| Prefix | Exercise |
|---|---|
| ASCII 0 | Offline XML validation, reading and model comparison |
| ASCII 1 | AGS4 reading and writing, conversion to DIGGS 3 and reading the output |
| ASCII 2 | TOML mapping load and lint, always as text |

The corpus in `tests/fuzz/seeds` contains only synthetic inputs. Keep the selector
when minimizing a failing case. The harness rejects inputs over 16 KiB. The
libFuzzer options set a 10-second timeout per input and a 2 GiB RSS limit.
The Python code uses the locked runtime wheels, so native libraries inside those
wheels do not receive compiler sanitizer instrumentation.

Run the seed checks with `uv run pytest tests/test_fuzz_targets.py --no-cov`.
To replay one reviewed synthetic case in a disposable offline environment,
with project dependencies already installed, run the following from the checkout.

```sh
PYTHONPATH=tests/fuzz uv run --offline --no-sync python -c \
  'from pathlib import Path; from targets import exercise; exercise(Path("tests/fuzz/seeds/ags").read_bytes())'
```

Treat a crash as untrusted input. Follow SECURITY.md for private triage. Add a
minimal synthetic regression test before fixing it and rerun both pytest and
the fuzz workflow. Never submit client files or publish sensitive reproducers.

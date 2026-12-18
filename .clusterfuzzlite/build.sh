#!/bin/bash
set -euo pipefail
export PYTHONPATH="$PWD/src${PYTHONPATH:+:$PYTHONPATH}"
compile_python_fuzzer tests/fuzz/data_fuzzer.py --collect-data pydiggs
zip -jq "$OUT/data_fuzzer_seed_corpus.zip" tests/fuzz/seeds/*
cat > "$OUT/data_fuzzer.options" <<'OPTIONS'
[libfuzzer]
max_len = 16384
timeout = 10
rss_limit_mb = 2048
OPTIONS

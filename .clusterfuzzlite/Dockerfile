FROM ghcr.io/astral-sh/uv:0.14.0-python3.14-trixie-slim@sha256:e77ac878fd4efce2e1def4c187ce5c96b81ad57ef7a744adb29e668650479e02 AS uv
FROM gcr.io/oss-fuzz-base/base-builder-python@sha256:0a8320abad554f96ef9101c8bb4d084c64ce65102309a873567ce19a4bc2675f
COPY --from=uv /usr/local/bin/uv /usr/local/bin/uv
WORKDIR $SRC/pydiggs
COPY pyproject.toml uv.lock ./
# Keep the builder's Atheris and PyInstaller. Resolve no new dependencies.
RUN uv export --frozen --no-dev --no-emit-project > /tmp/runtime.txt && \
    uv pip install --system --only-binary=:all: --require-hashes -r /tmp/runtime.txt
COPY src/ src/
COPY tests/fuzz/ tests/fuzz/
COPY .clusterfuzzlite/build.sh $SRC/

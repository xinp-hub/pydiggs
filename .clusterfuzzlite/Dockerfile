FROM ghcr.io/astral-sh/uv:0.13.16-python3.14-trixie-slim@sha256:f2d2167dba93301db72c4abb7eac15033ea3e10f93d8cf4fcf0aaad7b403f74d AS uv
FROM gcr.io/oss-fuzz-base/base-builder-python@sha256:9916fa3d1ec93eec1b84decf5532027126e7c43db0d983d4d46bd84e323e4f79
COPY --from=uv /usr/local/bin/uv /usr/local/bin/uv
WORKDIR $SRC/pydiggs
COPY pyproject.toml uv.lock ./
# Keep the builder's Atheris and PyInstaller. Resolve no new dependencies.
RUN uv export --frozen --no-dev --no-emit-project > /tmp/runtime.txt && \
    uv pip install --system --only-binary=:all: --require-hashes -r /tmp/runtime.txt
COPY src/ src/
COPY tests/fuzz/ tests/fuzz/
COPY .clusterfuzzlite/build.sh $SRC/

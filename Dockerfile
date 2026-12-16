# pydiggs HTTP API container image (docs/container.md).
#
# Built from the repository root with the wheel to ship in dist/:
#   uv build --wheel
#   docker buildx build --load -t pydiggs:dev .
# The release job builds the same way, with dist/ holding the exact wheel downloaded
# from PyPI after its sha256 was checked against the PyPI JSON API.
#
# Dependencies come from uv.lock (hashes required); the pydiggs wheel goes in with no
# dependencies of its own. Base images are pinned by multi-arch index digest; Dependabot
# (docker ecosystem, 14-day cooldown) proposes the bumps. The builder and runtime bases
# must carry the same Python minor, 3.14: the venv links to /usr/local/bin/python3.14,
# and the runtime stage stops the build with a clear message if that link is broken.
# Dependabot keeps both on 3.14 (.github/dependabot.yml); moving to a new Python minor
# changes both FROM lines in one reviewed PR. Versions and dates are not repeated in
# these comments: the tags and digests below are the record, and Dependabot keeps them.

# The uv builder image: uv on Python 3.14, Debian trixie.
FROM ghcr.io/astral-sh/uv:0.13.15-python3.14-trixie-slim@sha256:7e6ab7c586d3c3f04c87402afbd6ff91173fc7b127f4ee76e89c57e95a7cfca6 AS builder

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_NO_CACHE=1 \
    UV_PYTHON_DOWNLOADS=never \
    UV_PYTHON=/usr/local/bin/python3.14

WORKDIR /build
COPY pyproject.toml uv.lock ./
COPY dist/ ./dist/

ARG VERSION=""
# The release job passes the wheel's sha256 from its dist-digests.txt, so the build
# checks the wheel again and the provenance (mode=max) records which wheel it was.
ARG WHEEL_SHA256=""

# 1. The locked [server] dependency set, every file checked against its lock hash.
# 2. The one pydiggs wheel, without dependencies (they are all in step 1).
# 3. Nothing to install packages with is left in the venv.
RUN set -eu; \
    uv export --frozen --no-dev --extra server --no-emit-project \
        --format requirements-txt --output-file /build/requirements.txt; \
    set -- dist/pydiggs-*-py3-none-any.whl; \
    if [ "$#" -ne 1 ] || [ ! -f "$1" ]; then \
        echo "expected exactly one pydiggs wheel in dist/, found: $*" >&2; exit 1; \
    fi; \
    if [ -n "$VERSION" ] && [ "$1" != "dist/pydiggs-${VERSION}-py3-none-any.whl" ]; then \
        echo "wheel $1 is not version $VERSION" >&2; exit 1; \
    fi; \
    if [ -n "$WHEEL_SHA256" ]; then echo "$WHEEL_SHA256  $1" | sha256sum -c -; fi; \
    uv venv /opt/venv; \
    uv pip install --python /opt/venv/bin/python --require-hashes --no-deps \
        -r /build/requirements.txt; \
    uv pip install --python /opt/venv/bin/python --no-deps "$1"; \
    uv pip check --python /opt/venv/bin/python; \
    rm -rf /opt/venv/lib/python3.14/site-packages/pip \
           /opt/venv/lib/python3.14/site-packages/pip-*.dist-info \
           /opt/venv/lib/python3.14/site-packages/setuptools \
           /opt/venv/lib/python3.14/site-packages/setuptools-*.dist-info \
           /opt/venv/bin/pip /opt/venv/bin/pip3*; \
    /opt/venv/bin/pydiggs --version


# The runtime image: Python 3.14 on Debian trixie, the same minor as the builder.
FROM python:3.14-slim-trixie@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e AS runtime

ARG VERSION=""
ARG REVISION=""

LABEL org.opencontainers.image.title="pydiggs" \
      org.opencontainers.image.description="Offline validation for DIGGS geotechnical XML (HTTP API)" \
      org.opencontainers.image.source="https://github.com/xinp-hub/pydiggs" \
      org.opencontainers.image.url="https://xinp-hub.github.io/pydiggs/container/" \
      org.opencontainers.image.documentation="https://xinp-hub.github.io/pydiggs/container/" \
      org.opencontainers.image.licenses="Apache-2.0 AND MPL-2.0 AND MIT AND LicenseRef-Energistics-PLA AND LicenseRef-POSC-LA AND LicenseRef-OGC-2001 AND LicenseRef-EPSG-TOU AND LicenseRef-DIGGS-Unstated" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${REVISION}"

# No package installer in the image: pip, setuptools and ensurepip go from the base
# Python, and the build fails if any of them can still be imported. Python itself says
# where each one is, rather than a fixed list of paths: the 2026-11 base image keeps pip
# somewhere the old list did not name (#395). Each module is removed with its dist-info,
# at most three times, and only from under /usr/local/; anywhere else stops the build.
RUN set -eu; \
    for module in pip setuptools ensurepip; do \
        for attempt in 1 2 3; do \
            location="$(python3 -c "import importlib.util as u, sys; s = u.find_spec(sys.argv[1]); print('' if s is None else (list(s.submodule_search_locations)[0] if s.submodule_search_locations else (s.origin or '')))" "$module")"; \
            [ -n "$location" ] || break; \
            case "$location" in \
                /usr/local/*) ;; \
                *) echo "$module is at $location, outside /usr/local/" >&2; exit 1 ;; \
            esac; \
            echo "removing $module from $location"; \
            rm -rf "$location" "$(dirname "$location")/$module"-*.dist-info; \
        done; \
    done; \
    rm -f /usr/local/bin/pip /usr/local/bin/pip3*; \
    for module in pip setuptools ensurepip; do \
        if python3 -c "import $module" 2>/dev/null; then \
            echo "$module is still importable" >&2; exit 1; \
        fi; \
    done

# Debian security fixes newer than the pinned base. Only the listed packages are upgraded,
# and the build fails unless each reaches its fixed version. Drop an entry once a base
# digest that already carries it lands (Dependabot, docker ecosystem).
#   zlib1g    CVE-2026-76844, CVE-2026-85091   1:1.3.dfsg+really1.3.1-1+deb13u1
#   libzstd1  CVE-2026-124851                  1.5.7+dfsg-1+deb13u1
#   openssl   CVE-2026-107494, CVE-2026-124709  3.5.10-1~deb13u1
#             (libssl3t64, openssl, and openssl-provider-legacy where the base has it)
#   glibc     CVE-2026-136270                  2.41-12+deb13u6
#             (libc6 and libc-bin)
#   shadow    CVE-2026-150246                  1:4.17.5-0+deb13u1
#             (passwd and login.defs)
RUN set -eu; \
    apt-get update; \
    apt-get install -y --no-install-recommends --only-upgrade zlib1g libzstd1 \
        libssl3t64 openssl openssl-provider-legacy libc6 libc-bin passwd login.defs; \
    rm -rf /var/lib/apt/lists/*; \
    check() { \
        installed="$(dpkg-query -W -f '${Version}' "$1")"; \
        if ! dpkg --compare-versions "$installed" ge "$2"; then \
            echo "$1 $installed is older than the fixed release $2" >&2; exit 1; \
        fi; \
    }; \
    check zlib1g "1:1.3.dfsg+really1.3.1-1+deb13u1"; \
    check libzstd1 "1.5.7+dfsg-1+deb13u1"; \
    check libssl3t64 "3.5.10-1~deb13u1"; \
    check openssl "3.5.10-1~deb13u1"; \
    check libc6 "2.41-12+deb13u6"; \
    check libc-bin "2.41-12+deb13u6"; \
    check passwd "1:4.17.5-0+deb13u1"; \
    check login.defs "1:4.17.5-0+deb13u1"; \
    if dpkg -s openssl-provider-legacy 2>/dev/null | grep -q '^Status: install ok installed'; then \
        check openssl-provider-legacy "3.5.10-1~deb13u1"; \
    fi

COPY --from=builder /opt/venv /opt/venv

ENV PATH="/opt/venv/bin:${PATH}" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# The venv's interpreter must exist here before anything runs from the venv: when the
# runtime's Python minor differs from the builder's, its link points at nothing, `python`
# silently falls back to the base image's, and `pydiggs` fails only as "not found" (#395).
RUN set -eu; \
    target="$(readlink -f /opt/venv/bin/python || true)"; \
    if [ -z "$target" ] || [ ! -x "$target" ]; then \
        echo "the venv's interpreter ($(readlink /opt/venv/bin/python || echo none)) is not in the runtime image: build both stages on the same Python minor" >&2; \
        exit 1; \
    fi; \
    for module in pip setuptools ensurepip; do \
        if python -c "import $module" 2>/dev/null; then \
            echo "$module is importable from the venv" >&2; exit 1; \
        fi; \
    done; \
    pydiggs --version

# Numeric, so Kubernetes runAsNonRoot can verify it; no home directory is needed.
USER 10001:10001
WORKDIR /tmp

EXPOSE 8000

# PYDIGGS_ALLOWED_HOSTS must list the host names clients use: bound to 0.0.0.0, the
# server refuses to start without it. The probe sends the first of them as its Host.
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request as u; host = os.environ.get('PYDIGGS_ALLOWED_HOSTS', 'localhost').split(',')[0].strip() or 'localhost'; u.urlopen(u.Request('http://127.0.0.1:8000/livez', headers={'Host': host}), timeout=4)"]

CMD ["pydiggs", "serve", "--http", "--host", "0.0.0.0", "--port", "8000"]

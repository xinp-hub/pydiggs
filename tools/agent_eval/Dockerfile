# The image an agent under test works in (tools/agent_eval/README.md). It is built by
# .github/workflows/agent-eval.yml from the repository root, with the wheel of the commit
# in dist/, and is never published:
#   uv build --wheel
#   docker build --file tools/agent_eval/Dockerfile --tag agent-eval .
#
# It holds Python, uv, pyDIGGS with its locked dependencies (hashes required), the command
# recorder in front of `pydiggs`, and whatever INSTALL adds: the agent's own command-line
# program. The same image runs the proxy. The base is pinned by multi-arch index digest and
# Dependabot proposes the bumps.
FROM ghcr.io/astral-sh/uv:0.13.16-python3.14-trixie-slim@sha256:f2d2167dba93301db72c4abb7eac15033ea3e10f93d8cf4fcf0aaad7b403f74d

ENV UV_NO_CACHE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

WORKDIR /build
COPY pyproject.toml uv.lock ./
COPY dist/ ./dist/

RUN set -eu; \
    uv export --frozen --no-dev --no-emit-project \
        --format requirements-txt --output-file /build/requirements.txt; \
    set -- dist/pydiggs-*-py3-none-any.whl; \
    if [ "$#" -ne 1 ] || [ ! -f "$1" ]; then \
        echo "expected exactly one pydiggs wheel in dist/, found: $*" >&2; exit 1; \
    fi; \
    uv pip install --system --require-hashes --no-deps -r /build/requirements.txt; \
    uv pip install --system --no-deps "$1"; \
    uv pip check --system; \
    python -m pydiggs --version

COPY tools/agent_eval/shim.py /opt/agent-eval/bin/pydiggs
COPY tools/agent_eval/proxy.py /opt/agent-eval/proxy.py
# The agent's user. The workflow passes the runner user's id, so that the runner can open
# what the agent wrote in the mounted folders.
ARG AGENT_UID=10001
RUN set -eu; \
    chmod 0755 /opt/agent-eval/bin/pydiggs; \
    useradd --create-home --uid "$AGENT_UID" agent; \
    mkdir /work /calls; \
    chown agent:agent /work /calls

# The agent's own program, from the repository variable AGENT_EVAL_INSTALL. It runs as
# root, with the network, at build time only.
ARG INSTALL=""
RUN if [ -n "$INSTALL" ]; then sh -c "$INSTALL"; fi

ENV PATH=/opt/agent-eval/bin:$PATH \
    AGENT_EVAL_CALLS=/calls/pydiggs.jsonl
USER agent
WORKDIR /work

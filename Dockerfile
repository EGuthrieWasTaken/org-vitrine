# syntax=docker/dockerfile:1
#
# The service image: two stages, one process, no root, nothing written outside /data and /tmp.
#
# The base image is pinned by tag and digest. To move to a newer base, change both, rebuild and run
# `python -m pytest -m container` (the smoke test). The digest names the multi-platform index.
ARG PYTHON_IMAGE=python:3.12.16-slim-trixie@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

# ---- build: install the locked, hash-checked dependencies and the package into a virtualenv ----
FROM ${PYTHON_IMAGE} AS build
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONDONTWRITEBYTECODE=1
RUN python -m venv /opt/venv
WORKDIR /src
COPY requirements.lock ./
RUN /opt/venv/bin/pip install --require-hashes --no-deps -r requirements.lock
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN /opt/venv/bin/pip install --no-deps . \
    && /opt/venv/bin/python -m compileall -q /opt/venv/lib

# ---- runtime: the virtualenv and nothing else ----
FROM ${PYTHON_IMAGE} AS runtime
ARG VERSION=unknown
LABEL org.opencontainers.image.title="org-vitrine" \
      org.opencontainers.image.description="A read-mostly web view of selected org tasks, with advisor comments." \
      org.opencontainers.image.version="${VERSION}"
# Bytecode is compiled above, so a read-only root filesystem needs no writable cache.
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATA_DIR=/data
RUN groupadd --system --gid 10001 vitrine \
    && useradd --system --uid 10001 --gid 10001 --no-create-home --home-dir /nonexistent \
        --shell /usr/sbin/nologin vitrine \
    && install -d -o 10001 -g 10001 -m 0700 /data
COPY --from=build /opt/venv /opt/venv
USER 10001:10001
WORKDIR /data
VOLUME ["/data"]
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD ["python", "-c", "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3).status == 200 else 1)"]
ENTRYPOINT ["org-vitrine"]
CMD ["serve"]

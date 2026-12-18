# syntax=docker/dockerfile:1

# uv, pinned by version and digest; Dependabot moves both together.
FROM ghcr.io/astral-sh/uv:0.11.21@sha256:ff07b86af50d4d9391d9daf4ff89ce427bc544f9aae87057e69a1cc0aa369946 AS uv

# ---- build: the wheel, plus the runtime requirements exported from uv.lock --------------------
FROM python:3.12-slim AS build
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /src
COPY pyproject.toml uv.lock README.md LICENSE ./
COPY src ./src
# The dependencies exactly as uv.lock pins them, with hashes (no dev extra, not the project).
RUN mkdir /dist \
 && uv export --frozen --no-dev --no-emit-project --format requirements-txt --output-file /dist/requirements.txt \
 && uv build --wheel --out-dir /dist

# ---- runtime: the locked dependencies, then the wheel without resolving anything --------------
FROM python:3.12-slim

# Linked to the repository by the workflow (org.opencontainers.image.* labels are added there).
ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN useradd --system --create-home --uid 10001 --shell /usr/sbin/nologin grocy

COPY --from=build /dist /tmp/dist
# --require-hashes makes pip refuse anything the lock does not pin; --no-deps stops it resolving.
RUN pip install --require-hashes --no-deps -r /tmp/dist/requirements.txt \
 && pip install --no-deps /tmp/dist/*.whl \
 && rm -rf /tmp/dist

USER grocy
WORKDIR /home/grocy

# GROCY_URL and GROCY_API_KEY are read from the environment (see the README).
EXPOSE 8000
ENTRYPOINT ["grocy-mcp"]
CMD ["--transport", "streamable-http", "--host", "0.0.0.0", "--port", "8000", "--path", "/mcp"]

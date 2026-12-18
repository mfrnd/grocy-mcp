# syntax=docker/dockerfile:1

# uv, pinned by version and digest; Dependabot moves both together. The workflows take their uv
# from uv.lock, so the two versions can differ: this one only exports and builds from the lock.
FROM ghcr.io/astral-sh/uv:0.13.14@sha256:c27ad011934a5ce853963fef628d402706dac38f6621bf9ccdae416e8fb225e8 AS uv

# The Python the image runs: the newest one the package supports, pinned by digest so that a new
# patch build of the base arrives as a pull request from Dependabot. The gate runs the testbed on
# this version (`IMAGE_PYTHON_VERSION` in gate.yml); raise both together.
#
# ---- build: the wheel, plus the runtime requirements exported from uv.lock --------------------
FROM python:3.15-slim@sha256:b70a7fb3e60ceaf202ec9643be7d05cfddd334840ec58c54cda64242d743e41d AS build
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /src
COPY pyproject.toml uv.lock README.md LICENSE ./
COPY src ./src
# The dependencies exactly as uv.lock pins them, with hashes (no dev extra, not the project).
RUN mkdir /dist \
 && uv export --frozen --no-dev --no-emit-project --format requirements-txt --output-file /dist/requirements.txt \
 && uv build --wheel --out-dir /dist

# ---- runtime: the locked dependencies, then the wheel without resolving anything --------------
FROM python:3.15-slim@sha256:b70a7fb3e60ceaf202ec9643be7d05cfddd334840ec58c54cda64242d743e41d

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

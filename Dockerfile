# syntax=docker/dockerfile:1

# A uv to start from, and nothing more: it reads uv.lock once, to say which uv the lock pins (the
# `ci` group of pyproject.toml). That locked uv, the one the workflows run too, does the build.
# This one is fixed by version and digest and Dependabot leaves it alone (see dependabot.yml);
# raise it by hand if it becomes too old to read the lock.
FROM ghcr.io/astral-sh/uv:0.13.14@sha256:c27ad011934a5ce853963fef628d402706dac38f6621bf9ccdae416e8fb225e8 AS bootstrap

# The Python the image runs: the newest one the package supports, pinned by digest so that a new
# patch build of the base arrives as a pull request from Dependabot. The gate runs the testbed on
# this version (`IMAGE_PYTHON_VERSION` in gate.yml); raise both together.
#
# ---- build: the wheel, plus the runtime requirements exported from uv.lock --------------------
FROM python:3.15-slim@sha256:b70a7fb3e60ceaf202ec9643be7d05cfddd334840ec58c54cda64242d743e41d AS build
WORKDIR /src
COPY pyproject.toml uv.lock README.md LICENSE ./
# The uv that uv.lock pins, installed with the hashes the lock holds for it. It lands on the PATH
# as `uv`. The one it is found with is mounted for this step alone and is in no layer.
RUN --mount=type=bind,from=bootstrap,source=/uv,target=/usr/local/bin/uv-bootstrap \
    uv-bootstrap export --frozen --only-group ci --no-emit-project --format requirements-txt --output-file /tmp/uv.txt \
 && pip install --no-cache-dir --require-hashes --no-deps -r /tmp/uv.txt \
 && rm /tmp/uv.txt
COPY src ./src
# The dependencies exactly as uv.lock pins them, with hashes (no dev extra, not the project), and
# the wheel, built with the hatchling the lock pins (the `build` group of pyproject.toml): uv
# refuses any build dependency without a matching hash in /tmp/build.txt.
RUN mkdir /dist \
 && uv export --frozen --no-dev --no-emit-project --format requirements-txt --output-file /dist/requirements.txt \
 && uv export --frozen --only-group build --no-emit-project --format requirements-txt --output-file /tmp/build.txt \
 && uv build --wheel --out-dir /dist --build-constraints /tmp/build.txt --require-hashes \
 && rm /tmp/build.txt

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
CMD ["--transport", "streamable-http", "--auth", "passthrough", "--host", "0.0.0.0", "--port", "8000", "--path", "/mcp"]

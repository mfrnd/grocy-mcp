# syntax=docker/dockerfile:1

# A uv to start from, and nothing more: it installs the uv that uv.lock pins (the `ci` group of
# pyproject.toml), the one the workflows run too, which does the build. This one is fixed by
# version and digest and Dependabot leaves it alone (see dependabot.yml); raise it by hand if it
# becomes too old to read the lock.
FROM ghcr.io/astral-sh/uv:0.13.14@sha256:c27ad011934a5ce853963fef628d402706dac38f6621bf9ccdae416e8fb225e8 AS bootstrap

# The Python the image runs: the newest one the package supports, pinned by digest so that a new
# patch build of the base arrives as a pull request from Dependabot. The gate runs the testbed on
# this version (`IMAGE_PYTHON_VERSION` in gate.yml); raise both together. Both stages below start
# from it.
FROM python:3.15-slim@sha256:b70a7fb3e60ceaf202ec9643be7d05cfddd334840ec58c54cda64242d743e41d AS base

# ---- build: a virtual environment in /opt/venv, holding what uv.lock pins and the wheel -------
FROM base AS build
# The base's Python and no other; files copied out of the cache mount, which is on another
# filesystem; bytecode of the venv compiled here, since the runtime user cannot write it.
ENV UV_PYTHON_DOWNLOADS=never \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /src
# The uv that uv.lock pins, in an environment of its own, checked against the hashes the lock
# holds for it. The one it is installed with is mounted for this step alone and is in no layer.
RUN --mount=type=bind,from=bootstrap,source=/uv,target=/usr/local/bin/uv-bootstrap \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=cache,target=/root/.cache/uv \
    UV_PROJECT_ENVIRONMENT=/opt/uv uv-bootstrap sync --frozen --only-group ci
ENV PATH=/opt/uv/bin:$PATH
# The runtime dependencies exactly as uv.lock pins them, hash-checked (no dev extra, no group,
# not the project). A layer of its own: a change under src/ does not install them again.
RUN --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-install-project
COPY pyproject.toml uv.lock README.md LICENSE ./
COPY src ./src
# The wheel, built with the hatchling the lock pins (the `build` group of pyproject.toml): uv
# refuses any build dependency without a matching hash in /tmp/build.txt. A wheel first, because uv
# cannot require hashes for the build tools of a direct install. Then installed into the environment
# without resolving anything.
RUN --mount=type=cache,target=/root/.cache/uv \
    uv export --frozen --only-group build --no-emit-project --format requirements-txt --output-file /tmp/build.txt \
 && uv build --wheel --out-dir /tmp/dist --build-constraints /tmp/build.txt --require-hashes \
 && uv pip install --python /opt/venv --no-deps /tmp/dist/*.whl

# ---- runtime: the base, a user and the environment; neither pip nor uv runs here -------------
FROM base

# Linked to the repository by the workflow (org.opencontainers.image.* labels are added there).
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1

RUN useradd --create-home --uid 10001 --shell /usr/sbin/nologin grocy
# The base ships the standard library without bytecode, and the runtime user cannot write it, so
# without this every start would compile the modules it imports again.
RUN python -m compileall -q "$(python -c 'import sysconfig; print(sysconfig.get_path("stdlib"))')"

COPY --from=build /opt/venv /opt/venv

# By number, so that a runtime told to refuse root (`runAsNonRoot`) can tell without /etc/passwd.
USER 10001
WORKDIR /home/grocy

# GROCY_URL and GROCY_API_KEY are read from the environment (see the README).
EXPOSE 8000
ENTRYPOINT ["grocy-mcp"]
CMD ["--transport", "streamable-http", "--auth", "passthrough", "--host", "0.0.0.0", "--port", "8000", "--path", "/mcp"]

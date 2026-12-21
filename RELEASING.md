# Releasing

How a version of grocy-mcp-ng is published, for whoever maintains the repository.
[`.github/workflows/release.yml`](.github/workflows/release.yml) does the publishing, and its
header has the reasons. How the version number is chosen is in
[Compatibility and versions](./docs/compatibility.md#versioning).

**A release is a `vX.Y.Z` tag on a commit of `main`.** It publishes the container image tags
`X.Y.Z` and `X.Y` of `ghcr.io/mfrnd/grocy-mcp-ng` and, last, the package `grocy-mcp-ng` on PyPI.
PyPI comes last because a version number there can never be used again, even after deleting it,
so everything that could still fail fails before it.

## A release

1. **A pull request that makes the version.**
   - The checks in [CONTRIBUTING.md](./CONTRIBUTING.md#running-checks) pass, the README, the pages
     under `docs/` and `AGENTS.md` match the code, and a changed workflow contract is in
     `docs/workflows.md`.
   - `uv run --locked --only-group ci uv version --bump minor` (or `--bump patch`) sets the
     version in `pyproject.toml` and `uv.lock`, with the uv that `uv.lock` pins: another uv may
     rewrite the lock's format besides its version.
   - In `CHANGELOG.md`, `Unreleased` becomes the version and the date, as
     `## [X.Y.Z] - YYYY-MM-DD`, opened by a short list of the breaking changes if there are any.
2. **Merge it, and wait** until the `gate` and `Container image` runs on the merge commit have
   passed.
3. **Tag the merge commit and push that one tag**:

   ```bash
   git fetch origin
   git tag -a vX.Y.Z -m "grocy-mcp-ng X.Y.Z" origin/main
   git push origin vX.Y.Z
   ```

   Never push with `--tags`: a clone that has fetched other forks holds their version tags, and
   every `v*` tag that reaches this repository starts a release under that version.
4. **Watch the run, and approve the PyPI step.** The run stops before PyPI until a reviewer of the
   `pypi` environment approves it, under "Review deployments" on the run's page; the image is
   published by then.

The run refuses, before anything is built, a tag that names another version than
`pyproject.toml`, a commit `main` does not hold or the gate has not passed on, a version without
its changelog section and a version PyPI holds already. A refused tag has published nothing:
delete it, locally and with `git push origin :refs/tags/vX.Y.Z`, which only an administrator can,
past the tag ruleset, and tag the right commit. A tag that published is never moved, and a release
found wrong is followed by the next patch.

## A rehearsal

Run `release` by hand from the Actions page, on `main`. It builds and checks the package as a
release would and publishes it to TestPyPI under a development version of its own, `X.Y.Z.dev`
and the run's number with its attempt in the last two digits (`0.3.0.dev1201` for run 12), since
a number taken there cannot be taken again either. It publishes no image. A rehearsal that failed
is re-run whole, with "Re-run all jobs", since the version the first attempt decided may be taken
on TestPyPI already. Rehearse after a change to `release.yml`.

## The settings a release needs

These are settings, not files, so none of them is in the repository; a release fails at the step
that needs one until it is made. All are in place since 0.3.0, and are listed for when one has to
be made again.

1. **PyPI**: on the project `grocy-mcp-ng`, under Publishing, a trusted publisher for GitHub with
   owner `mfrnd`, repository `grocy-mcp-ng`, workflow `release.yml` and environment `pypi`. No API
   token, for the account or the project: one would be a second way to publish that passes by the
   tag, the checks before it and the reviewer on `pypi`.
2. **TestPyPI**, which has accounts and projects of its own: the same trusted publisher there,
   with the environment `testpypi`.
3. **GitHub**, under Settings, Environments: `pypi`, its deployments limited to tags matching
   `v*`, with the maintainer as required reviewer, and `testpypi`, limited to the branch `main`.
4. **GitHub**, under Settings, Rules, Rulesets: `release tags`, for tags matching `v*`, which
   restricts their creation, update and deletion and blocks force pushes, with repository
   administrators allowed past it. It keeps a published tag from ever moving.

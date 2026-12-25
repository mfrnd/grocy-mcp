# Contributing to grocy-mcp-ng

Contributions are welcome. This guide covers the basics.

## Getting started

```bash
git clone https://github.com/mfrnd/grocy-mcp-ng
cd grocy-mcp-ng
uv sync --locked --extra dev
```

This needs [uv](https://docs.astral.sh/uv/). Dependencies are locked in `uv.lock`; CI installs
exactly that tree. Change a dependency in `pyproject.toml` and run
`uv run --frozen --only-group ci uv lock` in the same commit: it updates `uv.lock` with the uv the
lock pins, as CI runs it; another uv may rewrite the lock's format besides the change.

## Running checks

Before submitting a PR, make sure everything passes. The `gate` workflow runs these, plus the
deterministic testbed suite, the integration tests and the build; every merge to `main` requires its
`gate passed` check:

```bash
uv run --locked ruff check src tests tools testbed
uv run --locked ruff format --check src tests tools testbed
uv run --locked mypy
uv run --locked python tools/suppressions.py
uv run --locked pytest -n 8
```

`tools/suppressions.py` checks how CodeQL suppression comments are written; see
[Code scanning](#code-scanning). `-n 8` runs the tests in eight processes; CI leaves it out and runs
them one after another.

One test file or one test: `uv run --locked pytest tests/test_stock.py -v`,
`uv run --locked pytest tests/test_stock.py::test_stock_overview -v`. The end-to-end testbed needs
Docker and is described in [testbed/README.md](./testbed/README.md).

## Code style

- Python 3.12 to 3.15; write for 3.12, the oldest supported version. Use `str | None` (not
  `Optional`)
- `from __future__ import annotations` at the top of every module
- Line length: 100 characters
- Google-style docstrings on public functions
- snake_case for functions/variables, PascalCase for classes
- Text files use LF line endings and end with a newline; `.gitattributes` enforces the first on
  every platform, and `.editorconfig` sets both in editors that read it

## Coding agents

Instructions for coding agents (Claude Code, Codex, Kiro, GitHub Copilot and others) live in
[AGENTS.md](./AGENTS.md). `CLAUDE.md` only imports it for Claude Code, which does not read
`AGENTS.md` itself; change the instructions in `AGENTS.md`, never in `CLAUDE.md`.

## Architecture

All business logic lives in `src/grocy_mcp/core/`. Both the MCP server and CLI
call into these shared modules. For a new feature:

1. Add the core logic in `core/`
2. Wire it into `mcp/server.py` (MCP tool)
3. Wire it into `cli/app.py` (CLI command)
4. Add tests in `tests/`

## Testing

- Use `pytest-asyncio` — all async tests run automatically
- Mock HTTP calls with `respx` or `unittest.mock.AsyncMock`
- No real Grocy instance is needed for unit tests
- The integration tests in `test_integration.py` run the core functions against the testbed's
  Grocy and run only with `-m live`; the gate runs them on the newest and the oldest supported
  Grocy. [testbed/README.md](./testbed/README.md#integration-tests) says how to run them. A tool
  that relies on something Grocy does by itself gets a test there, as a mock only repeats what its
  author believes

## Code scanning

The `codeql` workflow analyses the Python code and the workflows with CodeQL's
`security-and-quality` queries on every pull request, on every push to `main` and once a week. Its
`code scanning passed` check fails on any finding that nothing suppresses, anywhere in the code and
not only on the lines a pull request changes.

- Fix a finding, or suppress it where it is, with the reason. The one spelling is a comment of its
  own directly above the line the finding is on, naming the rule and then saying why the finding
  stays: `# codeql[py/rule-id] reason`. Two findings on one line get a marker each in the same
  comment: `# codeql[py/one] codeql[py/two] reason`.
- `tools/suppressions.py`, which the gate's `lint` job runs, refuses every other spelling: a list
  in one marker, a rule in upper case, a marker after code on its line or with a blank line or
  another comment under it, a missing reason, `lgtm` in any form and a `noqa` without codes. The
  last two suppress more than they appear to: CodeQL reads a bare `noqa` as a suppression of every
  rule on its line, so name the ruff codes after it (`# noqa: F401`).
- A pull request that adds, changes or removes a suppression gets a review thread on it from the
  workflow, naming the rule, its severity and the reason, and one comment that lists what the
  pull request suppresses. Resolve the thread once the suppression is accepted: a pull request with
  an open thread cannot be merged. A thread whose suppression is no longer in the pull request is
  deleted again, unless somebody answered in it or resolved it.
- A finding in a workflow cannot be suppressed, because CodeQL has no suppression query for GitHub
  Actions. It is fixed.
- On `main` and on the weekly run, the alert of every suppressed finding is dismissed in the
  Security tab with the reason from its comment, and opened again once the code no longer
  suppresses it.
- A pull request from a fork that adds, changes or removes a suppression fails the check, as does
  every one while a suppression anywhere in the code is to be warned about: the workflow's token may
  not write to such a pull request, and the review fails rather than leave a suppression unseen. A
  maintainer then takes the change over on a branch of this repository.

The scripts are in `tools/`, with their tests in `tests/tools/`.

## Security

A vulnerability is reported in private, not as an issue or a pull request:
see [SECURITY.md](./SECURITY.md).

## What to work on

Look at the open issues.

Good areas for contributions:

- New Grocy domain coverage (batteries, equipment, product groups, etc.)
- CLI usability improvements
- MCP tool ergonomics
- Tests for edge cases
- Documentation and examples

## Pull requests

- Open pull requests against `main` of this repository, `mfrnd/grocy-mcp-ng`. GitHub and `gh`
  offer the repository this one was forked from as the target: pass `--repo mfrnd/grocy-mcp-ng` to
  `gh pr create`, or run `gh repo set-default mfrnd/grocy-mcp-ng` once in the clone.
- Keep a PR to a single concern, and make it complete: it also changes every test, document,
  comment, setting and changelog entry that it makes untrue, so `main` is consistent after every
  merge.
- Dependent changes go one at a time. Open the next PR when the one before it is merged, on a
  branch rebased onto the new `main`. No PR targets another PR's branch.
- Include tests for new functionality. Test behaviour, or two places that an ordinary change can
  make disagree (a Python bump made in one file only, a `COPY` of an ignored file). A test that
  only repeats a settled setting of a workflow, the `Dockerfile` or `pyproject.toml`, or the
  wording of a document, cannot fail for a real reason; leave it out. The same goes for a test
  that only checks that an argument reaches a mock unchanged, that a mock's answer comes back,
  the wording of a message, or a table in the code: it catches a slip while writing, which
  review and mypy catch too, and then never fails again. Two adjacent arguments of one type are
  the exception, as mypy does not see them swapped.
- Add an entry to `CHANGELOG.md` under `Unreleased` for anything a user or a contributor would
  notice. `Unreleased` says what changed since the last release: a change to something that is
  itself new since then updates that entry instead of adding one, and a fix of released behaviour
  goes under `Fixed`.
- Every change reaches `main` through a pull request whose `gate passed` check is green. That check
  runs the commands under [Running checks](#running-checks) plus the deterministic testbed suite,
  the integration tests and the build.
- Fill in the pull request template: what changes, why, how it was verified, where to look.
- PRs are merged with a merge commit; rebase and squash merging are disabled. Rebase the branch
  onto `main` before it is merged (`git rebase main`, then force-push), so the history between
  merge commits stays linear. Do not use GitHub's "Update branch" button: it merges `main` into the
  branch.
- A release is the maintainer's step (`RELEASING.md`). Publishing happens only in `release.yml`, for a
  `v*` tag, through PyPI's Trusted Publishing; do not add another way to publish or an API token.

### Commits

History is reviewed commit by commit. Each commit is one logical change and passes the checks on
its own.

- Subject: imperative mood, at most 72 characters. Body: wrapped at 72 characters, saying what
  changes and why.
- Plain ASCII punctuation. File names, commands and identifiers go in backticks.
- Do not address the reader: no "you", "your" or "yourself", here or in documentation and pull
  request descriptions. Say what the thing does, or give the instruction in the imperative.
- Whoever makes a commit here is its author and committer, also when it adopts work from another
  fork (see below).

### Work from other forks

This fork adopts single changes from other forks of the project. No fork is merged or
fast-forwarded as a whole, including stigvoss/grocy-mcp, from which `main` started. An adopted
change is a new commit here, never a merge or an unchanged cherry-pick of the original:

- The original author is a co-author: the commit ends with a
  `Co-authored-by: Name <ID+login@users.noreply.github.com>` trailer. Use their GitHub noreply
  address, never a personal one (`gh api users/<login> --jq .id` gives the ID).
- The commit message is written here. It says what the commit does in this repository, names the
  original in plain words ("Adopted from commit `<full id>` in owner/repo by Name") and says what
  was changed against it, or that nothing was.
- Nothing is copied from the original message that acts on this repository or on another: no
  `#123`, no closing keyword such as "Fixes", no `@mention`, no `owner/repo#123`, no
  `owner/repo@<id>` and no URL of an issue, a pull request or a commit.
- The PR's Credits section names the author and the fork in plain text, and the README's
  [Origin and credits](./README.md#origin-and-credits) list gains the fork if it is new there.

Never write an `@mention` or an `owner/repo#123` reference in a PR, a commit message or a comment:
both notify people who did not ask to be part of this fork's work. For the same reason, never open
a pull request or an issue in another fork, or comment there, as part of work here. Contacting
another fork's author is a deliberate decision, not a side effect.

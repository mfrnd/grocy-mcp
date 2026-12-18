# Contributing to grocy-mcp

Thank you for your interest in contributing. This guide covers the basics.

## Getting started

```bash
git clone https://github.com/mfrnd/grocy-mcp
cd grocy-mcp
uv sync --locked --extra dev
```

This needs [uv](https://docs.astral.sh/uv/). Dependencies are locked in `uv.lock`; CI installs
exactly that tree. Change a dependency in `pyproject.toml` and run `uv lock` in the same commit.

## Running checks

Before submitting a PR, make sure everything passes. The `gate` workflow runs these, plus the
deterministic testbed suite and the build; every merge to `main` requires its `gate passed` check:

```bash
uv run --locked ruff check src tests
uv run --locked ruff format --check src tests
uv run --locked mypy
uv run --locked pytest -v
```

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
call into these shared modules. If you add a new feature:

1. Add the core logic in `core/`
2. Wire it into `mcp/server.py` (MCP tool)
3. Wire it into `cli/app.py` (CLI command)
4. Add tests in `tests/`

## Testing

- Use `pytest-asyncio` — all async tests run automatically
- Mock HTTP calls with `respx` or `unittest.mock.AsyncMock`
- No real Grocy instance is needed for unit tests
- Integration tests in `test_integration.py` are opt-in (set `GROCY_URL` and `GROCY_API_KEY`)

## Security

A vulnerability is reported in private, not as an issue or a pull request:
see [SECURITY.md](./SECURITY.md).

## What to work on

Check [ROADMAP.md](./ROADMAP.md) for prioritized tasks, or look at open issues.

Good areas for contributions:

- New Grocy domain coverage (batteries, equipment, product groups, etc.)
- CLI usability improvements
- MCP tool ergonomics
- Tests for edge cases
- Documentation and examples

## Pull requests

- Open pull requests against `main` of this repository, `mfrnd/grocy-mcp`. GitHub and `gh` offer
  the repository this one was forked from as the target: pass `--repo mfrnd/grocy-mcp` to
  `gh pr create`, or run `gh repo set-default mfrnd/grocy-mcp` once in the clone.
- Keep a PR to a single concern, and make it complete: it also changes every test, document,
  comment, setting and changelog entry that it makes untrue, so `main` is consistent after every
  merge.
- Dependent changes go one at a time. Open the next PR when the one before it is merged, on a
  branch rebased onto the new `main`. No PR targets another PR's branch.
- Include tests for new functionality.
- Add an entry to `CHANGELOG.md` under `Unreleased` for anything a user or a contributor would
  notice.
- Every change reaches `main` through a pull request whose `gate passed` check is green. That check
  runs the commands under [Running checks](#running-checks) plus the deterministic testbed suite
  and the build.
- Fill in the pull request template: what changes, why, how it was verified, where to look.
- PRs are merged with a merge commit; rebase and squash merging are disabled. Rebase the branch
  onto `main` before it is merged (`git rebase main`, then force-push), so the history between
  merge commits stays linear. Do not use GitHub's "Update branch" button: it merges `main` into the
  branch.
- This fork is not published to PyPI. Do not add publishing steps.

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

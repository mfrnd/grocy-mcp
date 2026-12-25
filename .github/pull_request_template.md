<!-- GitHub puts the pull request's title above this, so its sections start at the second level. -->
## Summary

<!-- Two or three sentences: what this pull request makes true that was not true before. Somebody
who reads nothing else should know what changed. -->

## Why

<!-- What was wrong, missing or decided, and what it cost. If this reverses something that was
settled, say so plainly, and say what new evidence reopened it. -->

## What changes

<!-- One bullet per change worth a reviewer's attention, each starting with what it is in bold,
then why it is shaped the way it is. Leave out what the diff already says. -->

-

## How it was verified

<!-- What ran and where. The local checks are
`uv run --locked ruff check src tests tools testbed`,
`uv run --locked ruff format --check src tests tools testbed`, `uv run --locked mypy`,
`uv run --locked python tools/suppressions.py` and `uv run --locked pytest -n 8`; CI's `gate passed`
runs them all plus the testbed and the build. Name the test that fails without the change, and say
what was measured rather than assumed. -->

## Where to look

<!-- The places a reviewer should read closely, and the compromises they should know about. -->

-

## Credits

<!-- Optional. Whose work this adopts from another fork: their name and fork as plain text
(e.g. "Graeme Foster, GraemeF/grocy-mcp"), which of their commits (the full id, on its own), and
what was changed against it. The commits here name them as co-author and are written as "Work from
other forks" in CONTRIBUTING.md describes; a fork that is new here is added to the README's
"Origin and credits" list.

Never write an @mention or an `owner/repo#123` reference here or in a commit message: either
notifies people who did not ask to be part of this fork's work. Contacting another fork's author
is a deliberate decision, made once, not a side effect of a pull request.

Delete this section if the work is all our own. -->

## AI involvement

<!-- Optional, and welcome. Say whether an AI assistant wrote any of this and how: which
assistant, which parts, and what a person checked. Delete this section if none was involved. -->

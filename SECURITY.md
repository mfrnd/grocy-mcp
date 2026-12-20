# Security Policy

## Supported versions

Security fixes go into `main`. The container image `ghcr.io/mfrnd/grocy-mcp-ng:latest` is built from
every commit on `main`, so it carries them as soon as they are merged. Older image tags and older
commits are not patched; the fix is to move to the current one.

## Reporting a vulnerability

Report a vulnerability in private, through GitHub's private vulnerability reporting for this
repository: the "Report a vulnerability" button under
[Security](https://github.com/mfrnd/grocy-mcp-ng/security), or directly
[a new advisory](https://github.com/mfrnd/grocy-mcp-ng/security/advisories/new). Do not open a public
issue or a pull request for it.

A useful report says what an attacker can do, how to reproduce it, and which commit or image tag
it was seen on. Reports are answered on a best-effort basis; this is a project maintained in spare
time.

This repository is a fork. A report made here reaches only this fork's maintainer. Whether a
finding also affects the original project or other forks, and whether it is passed on to them, is
decided by the maintainer after the report.

## What is already known

The HTTP transport with `--auth shared` does not authenticate its callers: whoever can reach the
port can use every tool with the server's Grocy API key. This is documented in the [README](./README.md#use-with-an-mcp-client) and is not
news as a report. A way around a deployment that follows that warning, for example reaching the
server through the reverse proxy without credentials because of something this project does, is.

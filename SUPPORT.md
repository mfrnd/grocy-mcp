# Getting help

- **Something does not work**: [Troubleshooting](./docs/troubleshooting.md) has the common error
  messages and what to do about them, and [Usage examples](./docs/usage.md) shows how the tools
  and commands are meant to be used.
- **A bug**: open an issue with the bug report template, with the version of grocy-mcp-ng
  (`uv tool list` or `pip show grocy-mcp-ng` shows it), of Python and of Grocy, the transport, and
  the command or tool call that fails. Leave out API keys and the address of a Grocy reachable
  from the internet.
- **An idea or a missing feature**: open an issue with the feature request template.
- **A question**: open a blank issue.
- **A vulnerability**: never in a public issue. [SECURITY.md](./SECURITY.md) says how to report
  it in private.

Help and fixes go to the latest release and to `main`. The Python and Grocy versions that are
supported are in [Compatibility and versions](./docs/compatibility.md#supported-versions).

This project is a fork of [attmous/grocy-mcp](https://github.com/attmous/grocy-mcp) and is
maintained apart from it: a problem with the `grocy-mcp` package belongs there, and a problem with
Grocy itself in [Grocy's own repository](https://github.com/grocy/grocy).

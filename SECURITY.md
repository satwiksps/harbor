# Security policy

## Report a vulnerability

Please do not open a public issue. Use **Report a vulnerability** on the repository's [Security tab](https://github.com/satwiksps/reeve/security) to send a private report. Include:

- the version or commit you tested
- the steps, request or configuration that triggers the problem
- what an attacker could read, change or stop

Test only against an installation you control, with made-up store data.

This is a small project without a paid security team. Reports are handled as soon as possible, and you will be credited in the fix unless you prefer otherwise.

## Supported versions

Reeve has not reached 1.0. Security fixes go to the latest commit on `main`.

## What is in scope

- signing in, sessions, personal keys, connected apps and invitations
- role and tool permission checks, including calls made through MCP
- approval of write actions
- storage and handling of connection credentials
- requests made to registered servers, including attempts to reach private networks
- content from tools or stores that causes an action nobody approved

Reports about a model giving a poor answer are welcome as normal issues, unless the answer leads to an unauthorized action or exposes data.

The [security model](docs/threat-model.md) describes the intended boundaries and known limits.

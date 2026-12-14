# Security Policy

## Supported versions

Security fixes are accepted against the latest `master` release of MonitrixDB (`v0.1.x` and newer tags when published).

## Reporting a vulnerability

Please **do not** open a public GitHub issue for security problems.

Instead, report privately to the repository maintainer / SolusiDB:

1. Use GitHub **Security Advisories** for this repository (Preferred: *Report a vulnerability*), or
2. Email the maintainer listed on the GitHub profile for [idris-khanafi](https://github.com/idris-khanafi).

Include:

- Affected version / commit SHA
- Description of the issue and impact
- Steps to reproduce (PoC if available)
- Any suggested mitigation

We will acknowledge the report and work on a fix before any public disclosure.

## Safe deployment reminders

- Change every `changeme` / `change-me-*` value in `.env.docker` before exposing the stack.
- Do not commit real `.env`, SSH private keys, or Vault tokens.
- Compose Vault **dev mode** is for local/demo only — not production.
- Keep Postgres, Redis, Vault, and Prometheus bound to localhost unless you intentionally publish them behind a firewall.

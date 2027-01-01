# Security Policy

## Reporting a vulnerability

Please **do not** open a public issue. Report privately through GitHub's
security advisory form:

https://github.com/psbankar/plaidctl/security/advisories/new

That gives us a private thread, and lets you get credit in the advisory once a
fix ships.

Useful details: affected version/commit, what an attacker could do, and a
minimal reproduction (fake data only — never paste real tokens or account
data).

## What counts

- Any path that leaks Item access tokens or Plaid credentials to stdout, logs,
  exceptions or the MCP transport.
- Token store permissions or traversal issues (`PLAID_DATA_DIR`, `items.json`).
- The `link` callback: token handling, port binding, or exchange flow.
- Dependency or CI issues that would compromise a release.

## Scope and threats that are by design

- `plaidctl` reads credentials from the environment and stores Item access
  tokens in `$PLAID_DATA_DIR/items.json` (mode 600). If a local attacker can
  read that directory they already have read access to your accounts; that is
  not a vulnerability in this tool.
- The tool is a client for the Plaid API. Payout reporting, institution
  downtime, and product-consent rules are Plaid's to fix, not ours.
- `plaidctl link` runs a local callback on `127.0.0.1`; the Link token is
  single-use and expires.

## Supported versions

Fixes land on `main`; there are no maintained backport branches before 1.0.

## Good hygiene for users

- Keep `items.json` out of backups you share.
- Re-link an Item with `plaidctl link --update <institution>` after a
  `ITEM_LOGIN_REQUIRED` error instead of reusing an old token.

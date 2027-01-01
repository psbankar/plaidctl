# plaidctl

[![CI](https://github.com/psbankar/plaidctl/actions/workflows/ci.yml/badge.svg)](https://github.com/psbankar/plaidctl/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](pyproject.toml)
[![PRs welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](CONTRIBUTING.md)

One Plaid layer for your finance stack: a small CLI and an MCP server over a
single token store, so your ledger app, portfolio tracker and AI agent all read
Plaid through the same tool instead of each embedding Plaid API calls.

- **`plaidctl`** — scriptable CLI, `--json` everywhere, for sync jobs and shells
- **`plaidctl-mcp`** — MCP server (stdio) exposing the same reads as tools to any
  MCP client (Claude, Hermes, Cursor, …)
- Built on Plaid's official Python SDK, so endpoint and schema changes are the
  SDK's problem, not yours.

## Install

```bash
uv venv ~/.venvs/plaidctl --python 3.13
uv pip install --python ~/.venvs/plaidctl/bin/python plaidctl
# or, from a checkout:
uv pip install --python ~/.venvs/plaidctl/bin/python -e .
```

Requires Python ≥ 3.10. Dependencies: `plaid-python`, `mcp`.

## Environment

| var | meaning |
|---|---|
| `PLAID_CLIENT_ID`, `PLAID_SECRET` | Plaid credentials (required) |
| `PLAID_ENV` | `production` (default) or `sandbox` |
| `PLAID_DATA_DIR` | token store directory, default `~/.local/share/plaidctl` |

Credentials are read from the environment only. `plaidctl` never writes them to
disk; the store holds Item access tokens (mode 600 on creation) and nothing else
sensitive.

## Quickstart

```bash
export PLAID_CLIENT_ID=...  PLAID_SECRET=...
plaidctl link                       # open the printed URL, finish Plaid Link
plaidctl items                      # linked institutions (never prints tokens)
plaidctl accounts                   # accounts + cached balances
plaidctl balances --item Chase     # real-time balances
plaidctl transactions --days 14 --json
plaidctl holdings --item Fidelity
```

`plaidctl link` creates a Link token, prints the hosted Link URL and starts a
one-shot callback on `127.0.0.1:8771` (override with `PLAIDCTL_LINK_PORT`) to
exchange the `public_token` and store the new Item.

Already have Items somewhere else? Import them instead:

```bash
plaidctl migrate --from /path/to/legacy/data   # expects linked_accounts.json
```

## Commands

```bash
plaidctl doctor [--json]                     # store + env sanity
plaidctl items                               # linked institutions + cursor state
plaidctl accounts [--item REF]               # accounts + cached balances
plaidctl balances [--item REF]               # real-time balances
plaidctl transactions [--item REF] [--since YYYY-MM-DD] [--until YYYY-MM-DD] [--days N] [--count N]
plaidctl sync [--item REF] [--reset]         # incremental /transactions/sync, persists cursor
plaidctl holdings [--item REF]               # investments/holdings/get
plaidctl investment-transactions [--item REF] [--since …] [--days N]
plaidctl liabilities [--item REF]
plaidctl identity [--item REF]
plaidctl link [--update REF]                 # new institution, or update mode to repair an Item
plaidctl migrate --from DIR [--json]         # idempotent import of legacy Items + cursors
```

`--item REF` takes an institution name (case-insensitive; substring match if
unique) or an `item_id`. Omit it to fan out over every Item.

### Exit codes and error handling

| code | meaning |
|---|---|
| 0 | ok |
| 1 | one or more Items returned a Plaid error (their group carries `{"error": {...}}`; other Items still return data) |
| 2 | bad input, missing Item, missing credentials, unreadable store |

With `--json` the CLI prints exactly one JSON document on stdout; errors go to
stderr in human mode.

A broken Item (e.g. `ITEM_LOGIN_REQUIRED`) never aborts the fan-out — it is
reported in its own group:

```json
[{"institution_name": "Chase", "accounts": [...]},
 {"institution_name": "Bilt Rewards", "error": {"error_code": "ITEM_LOGIN_REQUIRED"}}]
```

Repair an Item with `plaidctl link --update "Bilt Rewards"`.

### Product consent

Plaid Items are linked with specific products. `holdings`,
`investment-transactions`, `liabilities` and `identity` return
`ADDITIONAL_CONSENT_REQUIRED` or `PRODUCTS_NOT_SUPPORTED` for an Item that was
never linked with those products — that is Plaid's rule, not a bug. `plaidctl
link` requests `transactions` with `investments` and `liabilities` as optional
products; re-link the institution to grant them.

## MCP server

`plaidctl-mcp` speaks MCP over stdio and exposes:

`plaid_items`, `plaid_accounts`, `plaid_balances`, `plaid_transactions`,
`plaid_sync_transactions`, `plaid_holdings`, `plaid_investment_transactions`,
`plaid_liabilities`, `plaid_identity`.

Read-only plus the cursor-advancing sync; token exchange stays CLI-only. Each
tool takes an optional `item` (institution name or `item_id`) where applicable.

Claude Desktop / Cursor style config:

```json
{
  "mcpServers": {
    "plaid": {
      "command": "/home/you/.venvs/plaidctl/bin/plaidctl-mcp",
      "env": {
        "PLAID_CLIENT_ID": "…",
        "PLAID_SECRET": "…",
        "PLAID_ENV": "production",
        "PLAID_DATA_DIR": "/home/you/.local/share/plaidctl"
      }
    }
  }
}
```

## Token store

```
$PLAID_DATA_DIR/
  items.json            {"version": 1, "items": [{item_id, institution_name, access_token, added_at}]}
  cursors.json          {item_id: cursor}   per-Item /transactions/sync cursor
  accounts_cache.json   last accounts fetch, informational only
  legacy_accounts.json  account-id mappings carried over by `migrate`
```

Writes are atomic (temp file + `os.replace`). The store assumes a **single
writer**: don't run two `plaidctl sync` processes against the same directory at
the same time.

## Security notes

- Item access tokens are long-lived and equivalent to account read access; treat
  `items.json` like a password. `plaidctl` never logs or prints them.
- Credentials come from env vars; nothing is written to the repo or the store.
- `plaidctl link` binds its callback to `127.0.0.1`. The Link token itself is the
  only guard on that callback, and it expires.

## Development

```bash
uv venv .venv && uv pip install --python .venv/bin/python -e . pytest
.venv/bin/python -m pytest -q
```

Tests run entirely against an in-process fake of the Plaid SDK — no network,
no credentials.

## Contributing

Contributions are welcome — new Plaid products, better error messages, docs,
tests, examples.

- Read [CONTRIBUTING.md](CONTRIBUTING.md) for setup and where code belongs.
- Browse [good first issues](https://github.com/psbankar/plaidctl/labels/good%20first%20issue)
  or [help wanted](https://github.com/psbankar/plaidctl/labels/help%20wanted).
- Ideas and usage questions: [Discussions](https://github.com/psbankar/plaidctl/discussions).
- Security issues: private report via [SECURITY.md](SECURITY.md).

## License

MIT — see [LICENSE](LICENSE).

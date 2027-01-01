# Contributing to plaidctl

Thanks for wanting to make this better. Bug reports, docs fixes, new Plaid
products and cleaner code are all welcome.

## Good first contributions

- Fix or expand the docs (README, examples, error messages).
- Add a missing Plaid product as a client method + CLI subcommand + MCP tool.
- Improve test coverage of the fake Plaid SDK in `tests/`.
- Report confusing errors with the exact command and `--json` output.

If you're unsure whether an idea fits, open a Discussion or an issue first —
cheap to ask, expensive to rewrite.

## Development setup

```bash
git clone https://github.com/psbankar/plaidctl.git
cd plaidctl
uv venv .venv --python 3.13
uv pip install --python .venv/bin/python -e ".[dev]"
.venv/bin/python -m pytest -q
```

`pytest` runs entirely offline against an in-process fake of the Plaid SDK — no
credentials, no network. Any test that needs the real API does not belong in
CI.

Try the CLI against a temp store:

```bash
export PLAID_DATA_DIR=$(mktemp -d)
.venv/bin/plaidctl --help
.venv/bin/plaidctl doctor --json
```

## Project layout

```
src/plaidctl/config.py   env vars, defaults
src/plaidctl/store.py    token store (items, cursors, atomic JSON writes)
src/plaidctl/client.py   the only place that talks to the Plaid SDK
src/plaidctl/cli.py      argparse CLI; --json on every command
src/plaidctl/mcp.py      MCP stdio server (tools wrap the client)
tests/                   fake SDK + unit tests for client, store, cli, mcp
```

Rules of thumb:

- **All Plaid calls live in `client.py`.** CLI and MCP are thin wrappers.
- **Per-Item errors don't abort a fan-out.** Return partial results and let the
  caller see the error per institution (see `tests/test_client.py`).
- **Never print or log access tokens.** `items` output shows institution names
  and item ids only.
- **CLI code 2 for usage errors, 1 for Plaid errors, 0 for success** — keep the
  contract in the README true.
- **No new required dependency** without a line in the PR explaining why.

## Adding a new Plaid product (typical PR)

1. Add the client method in `client.py`, with typed args and a clear error
   raise on failure.
2. Wrap it in a CLI subcommand in `cli.py` (support `--item`, `--json`, exit
   codes as above).
3. Expose it as an MCP tool in `mcp.py` (docstring = what the agent sees).
4. Test it against the fake SDK; cover a success path and a Plaid error path.
5. Document it in the README command list.

## Pull requests

- Branch from `main`, keep the diff focused; separate refactors from features.
- Run `.venv/bin/python -m pytest -q` — CI runs it on Python 3.10, 3.12, 3.13.
- Write commit messages in imperative mood (`add liabilities tool`, not
  `added`).
- Describe the **why** in the PR body and link the issue if there is one.
- Expect review comments; a PR with tests gets merged faster than one without.

## Security

Never open a public issue or PR containing Plaid `client_id`/`secret`, Item
access tokens, `access-production-…` strings, real account or transaction data.
Use the fake SDK fixtures for tests. See [SECURITY.md](SECURITY.md) for private
reporting.

## License

By contributing you agree your contributions are licensed under the MIT
License (see [LICENSE](LICENSE)).

"""plaidctl-mcp — MCP (stdio) server exposing the same operations as plaidctl."""

from __future__ import annotations

from typing import Any

from mcp.server.mcpserver import MCPServer

from .client import PlaidClient, PlaidError
from .config import PlaidConfig

mcp = MCPServer("plaid")


def _client() -> PlaidClient:
    return PlaidClient(PlaidConfig.from_env())


def _wrap(fn):
    try:
        return fn()
    except (PlaidError, LookupError, ValueError, OSError) as exc:
        if isinstance(exc, PlaidError):
            return {"error": exc.to_dict()}
        return {"error": {"error_message": str(exc)}}


@mcp.tool()
def plaid_items() -> Any:
    """List linked Plaid Items (institutions). Returns institution name, item_id, whether a sync cursor exists. Tokens are never returned."""
    return _wrap(lambda: _client().items())


@mcp.tool()
def plaid_accounts(item: str | None = None) -> Any:
    """List Plaid accounts (name, mask, type, subtype, account_id) with cached balances. `item` = institution name (e.g. 'Chase') or item_id; omit for all items."""
    return _wrap(lambda: _client().accounts(item))


@mcp.tool()
def plaid_balances(item: str | None = None) -> Any:
    """Real-time balances per account (current, available, limit). `item` = institution name or item_id; omit for all."""
    return _wrap(lambda: _client().balances(item))


@mcp.tool()
def plaid_transactions(
    item: str | None = None,
    since: str | None = None,
    until: str | None = None,
    days: int = 30,
    count: int = 500,
) -> Any:
    """Transactions via /transactions/get for a date window (YYYY-MM-DD since/until, else last `days`). `item` = institution name or item_id; omit for all."""
    return _wrap(lambda: _client().transactions(item, start_date=since, end_date=until, days=days, count=count))


@mcp.tool()
def plaid_sync_transactions(item: str | None = None, reset: bool = False) -> Any:
    """Incremental transaction sync (/transactions/sync) using stored per-Item cursors; persists the new cursor. Returns added/modified/removed lists and counts. `reset=true` replays from the start."""
    return _wrap(lambda: _client().transactions_sync(item, reset=reset))


@mcp.tool()
def plaid_holdings(item: str | None = None) -> Any:
    """Investment holdings and securities (investments/holdings/get). `item` = institution name or item_id; omit for all."""
    return _wrap(lambda: _client().holdings(item))


@mcp.tool()
def plaid_investment_transactions(
    item: str | None = None,
    since: str | None = None,
    until: str | None = None,
    days: int = 30,
) -> Any:
    """Investment transactions (buys/sells/dividends) for a date window, with securities. `item` = institution name or item_id."""
    return _wrap(
        lambda: _client().investment_transactions(item, start_date=since, end_date=until, days=days)
    )


@mcp.tool()
def plaid_liabilities(item: str | None = None) -> Any:
    """Liabilities for credit cards and loans (APR, statement balances, minimum payment, due dates). `item` = institution name or item_id."""
    return _wrap(lambda: _client().liabilities(item))


@mcp.tool()
def plaid_identity(item: str | None = None) -> Any:
    """Account holder identity (names, emails, addresses) as known to the bank. `item` = institution name or item_id."""
    return _wrap(lambda: _client().identity(item))


def main() -> None:
    mcp.run()


if __name__ == "__main__":  # pragma: no cover
    main()

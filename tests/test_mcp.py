import asyncio

import pytest

from plaidctl import mcp as mcp_mod


EXPECTED = {
    "plaid_items",
    "plaid_accounts",
    "plaid_balances",
    "plaid_transactions",
    "plaid_sync_transactions",
    "plaid_holdings",
    "plaid_investment_transactions",
    "plaid_liabilities",
    "plaid_identity",
}


def test_all_tools_registered():
    tools = asyncio.run(mcp_mod.mcp.list_tools())
    names = {t.name for t in tools}
    assert EXPECTED <= names


def test_tools_are_read_only_surface():
    tools = asyncio.run(mcp_mod.mcp.list_tools())
    names = {t.name for t in tools}
    assert not any("remove" in n or "transfer" in n or "create" in n for n in names)


def test_tool_call_returns_client_data(monkeypatch):
    class Stub:
        def items(self):
            return [{"institution_name": "Chase", "item_id": "item-chase", "has_cursor": True}]

        def accounts(self, item=None):
            return [{"institution_name": "Chase", "item_id": "item-chase", "accounts": []}]

    monkeypatch.setattr(mcp_mod, "_client", lambda: Stub())
    out = mcp_mod.plaid_items()
    assert out[0]["institution_name"] == "Chase"
    assert mcp_mod.plaid_accounts("chase")[0]["item_id"] == "item-chase"


def test_tool_errors_are_returned_as_error_documents(monkeypatch):
    class Boom:
        def items(self):
            raise LookupError("no store")

    monkeypatch.setattr(mcp_mod, "_client", lambda: Boom())
    assert mcp_mod.plaid_items() == {"error": {"error_message": "no store"}}

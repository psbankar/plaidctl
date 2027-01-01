import json

import pytest

import plaidctl.cli as cli
from plaidctl.client import PlaidError


class StubClient:
    def __init__(self, config):
        self.config = config

    def items(self):
        return [{"institution_name": "Chase", "item_id": "item-chase", "has_cursor": True}]

    def accounts(self, item=None):
        if item == "nope":
            raise LookupError("no unique Plaid item matches 'nope'; known institutions: Chase")
        return [{"institution_name": "Chase", "item_id": "item-chase", "accounts": [
            {"account_id": "a1", "name": "Checking", "mask": "1234", "type": "depository",
             "subtype": "checking", "balances": {"current": 1550}}]}]

    def balances(self, item=None):
        return self.accounts(item)

    def transactions(self, item=None, **kw):
        return [{"institution_name": "Chase", "start_date": "2026-12-01", "end_date": "2026-12-31",
                 "total": 1, "transactions": [{"date": "2026-12-30", "name": "Coffee", "amount": 4.5, "transaction_id": "t1"}]}]

    def transactions_sync(self, item=None, reset=False):
        return [{"institution_name": "Chase", "item_id": "item-chase", "added": [], "modified": [], "removed": [],
                 "counts": {"added": 0, "modified": 0, "removed": 0, "pages": 1}, "cursor": "c"}]

    def holdings(self, item=None):
        return [{"institution_name": "Chase", "holdings": [{"security_id": "s1", "quantity": 10, "institution_value": 100}]}]

    def investment_transactions(self, item=None, **kw):
        return [{"institution_name": "Chase", "start_date": "2026-12-01", "end_date": "2026-12-31", "total": 0,
                 "investment_transactions": [], "securities": []}]

    def liabilities(self, item=None):
        return [{"institution_name": "Chase", "liabilities": {}}]

    def identity(self, item=None):
        return [{"institution_name": "Chase", "owners": []}]

    def link_token(self):
        return {"link_token": "lt", "hosted_link_url": "https://plaid/lt"}

    def exchange(self, public_token):
        return {"item_id": "item-new", "institution_name": "Fidelity"}


@pytest.fixture(autouse=True)
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("PLAID_CLIENT_ID", "cid")
    monkeypatch.setenv("PLAID_SECRET", "sec")
    monkeypatch.setenv("PLAID_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(cli, "PlaidClient", StubClient)
    return tmp_path


def run(capsys, *argv):
    code = cli.main(list(argv))
    out = capsys.readouterr().out
    return code, out


def test_items_json_emits_one_document(capsys):
    code, out = run(capsys, "items", "--json")
    assert code == 0
    assert json.loads(out)[0]["institution_name"] == "Chase"


def test_json_flag_accepted_before_subcommand(capsys):
    code, out = run(capsys, "--json", "items")
    assert code == 0 and json.loads(out)


def test_unknown_item_exits_2_with_json_error(capsys):
    code, out = run(capsys, "accounts", "--item", "nope", "--json")
    assert code == 2
    assert "Chase" in json.loads(out)["error"]["error_message"]


def test_human_balances_output(capsys):
    code, out = run(capsys, "balances")
    assert code == 0
    assert "Checking" in out and "1550" in out


def test_transactions_human_output_lists_rows(capsys):
    code, out = run(capsys, "transactions", "--since", "2026-12-01")
    assert code == 0 and "Coffee" in out


def test_plaid_error_exits_1_with_detail(capsys, monkeypatch):
    def boom(self, item=None, **kw):
        raise PlaidError({"error_type": "ITEM_ERROR", "error_code": "ITEM_LOGIN_REQUIRED", "error_message": "login required"})

    monkeypatch.setattr(StubClient, "accounts", boom)
    code, out = run(capsys, "accounts", "--json")
    assert code == 1
    assert json.loads(out)["error"]["error_code"] == "ITEM_LOGIN_REQUIRED"


def test_partial_item_error_exits_1_and_prints_payload(capsys, monkeypatch):
    def partial(self, item=None):
        return [
            {"institution_name": "Chase", "item_id": "i1", "accounts": []},
            {"institution_name": "Bilt Rewards", "item_id": "i2", "error": {"error_code": "ITEM_LOGIN_REQUIRED", "error_message": "login"}},
        ]

    monkeypatch.setattr(StubClient, "balances", partial)
    code, out = run(capsys, "balances", "--json")
    assert code == 1
    groups = json.loads(out)
    assert groups[1]["error"]["error_code"] == "ITEM_LOGIN_REQUIRED"


def test_doctor_reports_store_and_env(capsys):
    code, out = run(capsys, "doctor", "--json")
    assert code == 0
    doc = json.loads(out)
    assert doc["items_file_exists"] is False
    assert doc["client_id_present"] and doc["secret_present"]


def test_missing_credentials_exits_2(capsys, monkeypatch):
    monkeypatch.delenv("PLAID_SECRET")
    monkeypatch.setattr(cli, "PlaidClient", lambda config: (_ for _ in ()).throw(AssertionError("should not build client")))
    code, out = run(capsys, "items", "--json")
    assert code == 2
    assert "PLAID_SECRET" in json.loads(out)["error"]["error_message"]


def test_migrate_imports_legacy(capsys, monkeypatch, tmp_path):
    legacy = tmp_path / "legacy"
    legacy.mkdir()
    (legacy / "linked_accounts.json").write_text(json.dumps([
        {"institution_name": "Chase", "item_id": "item-chase", "access_token": "tok"}]))
    monkeypatch.setenv("PLAID_SECRET", "")
    code, out = run(capsys, "migrate", "--from", str(legacy), "--json")
    assert code == 0
    assert json.loads(out)["items_added"] == 1

from datetime import date

import pytest

from plaidctl.client import PlaidClient, PlaidError
from plaidctl.config import PlaidConfig
from plaidctl.store import TokenStore


class Obj:
    def __init__(self, data):
        self._data = data

    def model_dump(self, mode="json"):
        return self._data

    def __getattr__(self, name):
        try:
            return self._data[name]
        except KeyError as exc:  # pragma: no cover
            raise AttributeError(name) from exc


class Namespace:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)


class FakeApi:
    def __init__(self):
        self.calls = []
        self.acct = {
            "tok-chase": {"accounts": [{"account_id": "a-chase", "name": "Chase Checking", "mask": "1234",
                                        "type": "depository", "subtype": "checking", "balances": {"current": 1550}}]},
            "tok-co": {"accounts": [{"account_id": "a-co", "name": "Venture X", "mask": "4377",
                                     "type": "credit", "subtype": "credit card", "balances": {"current": -200}}]},
        }
        self.sync_pages = {
            "tok-chase": [
                {"added": [{"transaction_id": "t1"}], "modified": [], "removed": [], "next_cursor": "c1", "has_more": True},
                {"added": [{"transaction_id": "t2"}], "modified": [], "removed": [], "next_cursor": "c2", "has_more": False},
            ]
        }
        self.raise_restart_once = False
        self.accounts = Namespace(get=self._acct, get_balance=self._acct)
        self.transactions = Namespace(get=self._tx_get, sync=self._sync)

    # accounts
    def _acct(self, access_token):
        self.calls.append(("accounts", access_token))
        return Obj(self.acct[access_token])

    def _tx_get(self, access_token, start_date, end_date, options):
        self.calls.append(("transactions.get", access_token, start_date, end_date, options))

        class Pager:
            response = Namespace(total_transactions=1)

            def __iter__(self):
                yield {"transaction_id": "t1", "date": str(start_date), "name": "Coffee", "amount": 4.5}

        return Pager()


    def _sync(self, access_token, count=None, cursor=None):
        self.calls.append(("transactions.sync", access_token, cursor))
        pages = self.sync_pages.get(access_token, [{"added": [], "modified": [], "removed": [], "next_cursor": "c0", "has_more": False}])
        if self.raise_restart_once:
            self.raise_restart_once = False
            raise FakePlaidError({"error_code": "TRANSACTIONS_SYNC_MUTATION_DURING_PAGINATION", "error_message": "restart"})
        used = [p for p in pages]
        if cursor:
            used = [p for p in pages if p["next_cursor"] != cursor] or used[-1:]
        if not cursor and len(used) > 1:
            return Obj(used[0])
        return Obj(used[-1])

    @property
    def investments(self):
        return Namespace(get_holdings=self._holdings, get_transactions=self._inv_tx)

    def _holdings(self, access_token):
        return Obj({"holdings": [{"quantity": 10}], "securities": [], "accounts": []})

    def _inv_tx(self, access_token, start_date, end_date):
        class Pager:
            response = Namespace(securities=[{"security_id": "s1"}])

            def __iter__(self):
                yield {"investment_transaction_id": "it1", "quantity": 1.5}

        return Pager()

    @property
    def liabilities(self):
        return Namespace(get=lambda access_token: Obj({"liabilities": {"credit": []}}))

    @property
    def identity(self):
        return Namespace(get=lambda access_token: Obj({"accounts": [], "owners": []}))

    @property
    def item(self):
        return Namespace(
            get=lambda access_token: Obj({"item": {"institution_id": "ins_3"}}),
            exchange_public_token=lambda public_token: Obj({"access_token": "tok-new", "item_id": "item-new"}),
        )

    @property
    def institutions(self):
        return Namespace(get_by_id=lambda institution_id: Obj({"institution": {"name": "Fidelity"}}))

    def _link_create(self, **kw):
        self.calls.append(("link.create_token", kw))
        return Obj({"link_token": "lt", "hosted_link_url": "https://plaid/lt"})

    @property
    def link(self):
        return Namespace(create_token=self._link_create)


class FakePlaidError(Exception):
    def __init__(self, body):
        self.body = body
        super().__init__(body.get("error_message"))


@pytest.fixture
def store(tmp_path):
    s = TokenStore(tmp_path / "data")
    s.save_items([
        {"item_id": "item-chase", "institution_name": "Chase", "access_token": "tok-chase"},
        {"item_id": "item-co", "institution_name": "Capital One", "access_token": "tok-co"},
    ])
    return s


@pytest.fixture
def client(store):
    cfg = PlaidConfig(client_id="cid", secret="sec", env="production", data_dir=store.data_dir)
    return PlaidClient(cfg, store=store, api=FakeApi())


def test_accounts_fan_out_tags_every_group(client):
    groups = client.accounts()
    assert {g["institution_name"] for g in groups} == {"Chase", "Capital One"}
    assert all("item_id" in g for g in groups)


def test_accounts_single_item_by_name(client):
    groups = client.accounts("chase")
    assert len(groups) == 1 and groups[0]["item_id"] == "item-chase"


def test_accounts_unknown_item_raises_lookup(client):
    with pytest.raises(LookupError):
        client.accounts("Fidelity")


def test_accounts_cache_written(client, store):
    client.accounts()
    assert store.accounts_cache_path.exists()


def test_transactions_default_window_and_pagination(client):
    groups = client.transactions("chase", days=7)
    assert groups[0]["total"] == 1
    assert groups[0]["start_date"] and groups[0]["end_date"]


def test_sync_accumulates_pages_and_persists_cursor(client, store):
    res = client.transactions_sync("chase")
    counts = res[0]["counts"]
    assert counts == {"added": 2, "modified": 0, "removed": 0, "pages": 2}
    assert store.cursor("item-chase") == "c2"


def test_second_sync_passes_stored_cursor(client, store):
    client.transactions_sync("chase")
    client._api.calls.clear()
    client.transactions_sync("chase")
    cursors = [c for c in client._api.calls if c[0] == "transactions.sync"]
    assert cursors[0][2] == "c2"


def test_sync_reset_ignores_cursor(client, store):
    client.transactions_sync("chase")
    client._api.calls.clear()
    client.transactions_sync("chase", reset=True)
    cursors = [c for c in client._api.calls if c[0] == "transactions.sync"]
    assert cursors[0][2] is None


def test_sync_restarts_on_pagination_mutation(client, store):
    client._api.raise_restart_once = True
    res = client.transactions_sync("chase")
    assert res[0]["counts"]["added"] == 2


def test_sync_error_is_reported_on_the_item_group(client, store):
    def boom(**kwargs):
        raise FakePlaidError({"error_code": "ITEM_LOGIN_REQUIRED", "error_message": "login required", "error_type": "ITEM_ERROR"})

    client._api.transactions.sync = boom
    groups = client.transactions_sync("chase")
    assert groups[0]["error"]["error_code"] == "ITEM_LOGIN_REQUIRED"
    assert store.cursor("item-chase") is None  # cursor not advanced on error


def test_single_item_call_still_raises_plaid_error(client):
    def boom(**kwargs):
        raise FakePlaidError({"error_code": "ITEM_LOGIN_REQUIRED", "error_message": "login required", "error_type": "ITEM_ERROR"})

    client._api = Namespace(transactions=Namespace(get=boom, sync=boom))
    with pytest.raises(PlaidError) as exc:
        client._call(client._api.transactions.get, access_token="tok")
    assert exc.value.code == "ITEM_LOGIN_REQUIRED"


def test_holdings_and_investment_transactions(client):
    h = client.holdings("chase")
    assert h[0]["holdings"][0]["quantity"] == 10
    it = client.investment_transactions("chase", days=5)
    assert it[0]["total"] == 1 and it[0]["securities"][0]["security_id"] == "s1"


def test_liabilities_and_identity(client):
    assert client.liabilities("chase")[0]["liabilities"] == {"credit": []}
    assert client.identity("chase")[0]["owners"] == []


def test_link_token_new_item_requests_products(client):
    out = client.link_token()
    assert out["hosted_link_url"] == "https://plaid/lt"
    kwargs = [c[1] for c in client._api.calls if c[0] == "link.create_token"][0]
    assert kwargs["products"] == ["transactions"]
    assert "access_token" not in kwargs


def test_link_token_update_mode_uses_existing_token(client):
    client.link_token("chase")
    kwargs = [c[1] for c in client._api.calls if c[0] == "link.create_token"][0]
    assert kwargs["access_token"] == "tok-chase"
    assert "products" not in kwargs


def test_exchange_stores_item_with_institution_name(client, store):
    out = client.exchange("public-sandbox-123")
    assert out == {"item_id": "item-new", "institution_name": "Fidelity"}
    assert any(i["item_id"] == "item-new" and i["access_token"] == "tok-new" for i in store.items())


def test_failing_item_does_not_abort_the_others(client, monkeypatch):
    def bad_get(access_token):
        if access_token == "tok-co":
            raise FakePlaidError({"error_code": "ITEM_LOGIN_REQUIRED", "error_message": "login required",
                                  "error_type": "ITEM_ERROR"})
        return Obj({"accounts": [{"account_id": "a-chase", "name": "Checking", "mask": "1234",
                                  "balances": {"current": 1550}}]})

    client._api.accounts = Namespace(get=bad_get, get_balance=bad_get)
    groups = client.balances()
    assert len(groups) == 2
    ok = [g for g in groups if "error" not in g]
    bad = [g for g in groups if "error" in g]
    assert ok[0]["institution_name"] == "Chase"
    assert bad[0]["institution_name"] == "Capital One"
    assert bad[0]["error"]["error_code"] == "ITEM_LOGIN_REQUIRED"


def test_plaid_error_accepts_sdk_model_body():
    class ErrModel:
        def model_dump(self, mode="json"):
            return {"error_type": "ITEM_ERROR", "error_code": "ITEM_LOGIN_REQUIRED", "error_message": "login"}

    err = PlaidError(ErrModel(), status=400)
    assert err.code == "ITEM_LOGIN_REQUIRED"
    assert err.to_dict() == {"error_type": "ITEM_ERROR", "error_code": "ITEM_LOGIN_REQUIRED",
                             "error_message": "login", "http_status": 400}


def test_items_never_exposes_tokens(client):
    listed = client.items()
    assert all("access_token" not in i for i in listed)

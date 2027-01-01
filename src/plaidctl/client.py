"""Plaid domain client over the official plaid-python SDK (Fern-generated)."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterable

from .config import PlaidConfig
from .store import TokenStore

DEFAULT_COUNT = 500
SYNC_PAGE_SIZE = 500
PAGINATION_RESTART_CODES = {"TRANSACTIONS_SYNC_MUTATION_DURING_PAGINATION"}


class PlaidError(RuntimeError):
    """A Plaid API failure with structured detail."""

    def __init__(self, body: Any, status: int | None = None):
        if hasattr(body, "model_dump"):
            body = body.model_dump(mode="json")
        if not isinstance(body, dict):
            body = {"error_message": str(body)}
        self.body = body
        self.status = status
        super().__init__(self.body.get("error_message") or json.dumps(self.body))

    def to_dict(self) -> dict:
        out = {k: self.body.get(k) for k in ("error_type", "error_code", "error_message", "display_message")}
        out = {k: v for k, v in out.items() if v is not None}
        if self.status is not None:
            out["http_status"] = self.status
        return out

    @property
    def code(self) -> str | None:
        return self.body.get("error_code")


def _to_jsonable(obj: Any) -> Any:
    if obj is None or isinstance(obj, (str, int, float, bool)):
        return obj
    if isinstance(obj, date):
        return obj.isoformat()
    if isinstance(obj, datetime):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {k: _to_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_to_jsonable(v) for v in obj]
    if hasattr(obj, "model_dump"):
        return _to_jsonable(obj.model_dump(mode="json"))
    if hasattr(obj, "dict"):
        return _to_jsonable(obj.dict())
    return obj


def build_api(config: PlaidConfig):
    """Build the official SDK client."""
    from plaid import Plaid
    from plaid.environment import PlaidEnvironment

    env = PlaidEnvironment.SANDBOX if config.env == "sandbox" else PlaidEnvironment.PRODUCTION
    return Plaid(client_id=config.client_id, secret=config.secret, environment=env, max_retries=2, timeout=60)


def _coerce_date(value: str | date | None) -> date:
    if value is None:
        return date.today()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


class PlaidClient:
    """All Plaid operations used by the CLI, the MCP server and sync consumers."""

    def __init__(self, config: PlaidConfig, store: TokenStore | None = None, api=None):
        self.config = config
        self.store = store or TokenStore(config.data_dir)
        self._api = api

    # -- internals -----------------------------------------------------
    @property
    def api(self):
        if self._api is None:
            self._api = build_api(self.config)
        return self._api

    def _call(self, fn, **kwargs):
        try:
            return fn(**kwargs)
        except PlaidError:
            raise
        except Exception as exc:  # SDK error models carry .body
            body = getattr(exc, "body", None)
            status = getattr(exc, "status_code", None)
            if body is None:
                raise PlaidError({"error_message": str(exc), "error_type": type(exc).__name__}, status) from exc
            raise PlaidError(body, status) from exc

    def _targets(self, item: str | None) -> list[dict]:
        if item is not None:
            return [self.store.get_item(item)]
        return self.store.items()

    def _collect(self, item: str | None, fn) -> list[dict]:
        """Run fn(item_dict) per target; a failing Item carries its error instead of aborting the rest."""
        out = []
        for t in self._targets(item):
            try:
                out.append(self._tag(t, fn(t)))
            except PlaidError as exc:
                out.append(self._tag(t, {"error": exc.to_dict()}))
        return out

    @staticmethod
    def _tag(item: dict, payload: dict) -> dict:
        return {"institution_name": item.get("institution_name"), "item_id": item["item_id"], **payload}

    # -- items ---------------------------------------------------------
    def items(self) -> list[dict]:
        cursors = self.store.cursors()
        return [
            {
                "institution_name": i.get("institution_name"),
                "item_id": i["item_id"],
                "added_at": i.get("added_at"),
                "has_cursor": i["item_id"] in cursors,
            }
            for i in self.store.items()
        ]

    def item_status(self, item: str | None = None) -> list[dict]:
        out = []
        for t in self._targets(item):
            resp = self._call(self.api.item.get, access_token=t["access_token"])
            out.append(self._tag(t, _to_jsonable(resp)))
        return out

    # -- accounts / balances -------------------------------------------
    def accounts(self, item: str | None = None) -> list[dict]:
        cache: dict = {}

        def payload(t):
            resp = self._call(self.api.accounts.get, access_token=t["access_token"])
            data = _to_jsonable(resp).get("accounts", [])
            cache[t["item_id"]] = data
            return {"accounts": data}

        out = self._collect(item, payload)
        if cache:
            existing = {}
            if self.store.accounts_cache_path.exists():
                try:
                    existing = json.loads(self.store.accounts_cache_path.read_text())
                except ValueError:
                    existing = {}
            existing.update(cache)
            self.store.save_accounts_cache(existing)
        return out

    def balances(self, item: str | None = None) -> list[dict]:
        def payload(t):
            resp = self._call(self.api.accounts.get_balance, access_token=t["access_token"])
            data = _to_jsonable(resp).get("accounts", [])
            return {
                "accounts": [
                    {
                        "account_id": a.get("account_id"),
                        "name": a.get("name"),
                        "mask": a.get("mask"),
                        "type": a.get("type"),
                        "subtype": a.get("subtype"),
                        "balances": a.get("balances"),
                    }
                    for a in data
                ]
            }

        return self._collect(item, payload)

    # -- transactions --------------------------------------------------
    def transactions(
        self,
        item: str | None = None,
        start_date: str | date | None = None,
        end_date: str | date | None = None,
        days: int = 30,
        count: int = DEFAULT_COUNT,
    ) -> list[dict]:
        end = _coerce_date(end_date)
        start = _coerce_date(start_date) if start_date else end - timedelta(days=days)
        def payload(t):
            pager = self._call(
                self.api.transactions.get,
                access_token=t["access_token"],
                start_date=start,
                end_date=end,
                options={"count": count},
            )
            rows = [_to_jsonable(tx) for tx in pager]
            return {"start_date": start.isoformat(), "end_date": end.isoformat(), "total": len(rows), "transactions": rows}

        return self._collect(item, payload)

    def transactions_sync(self, item: str | None = None, reset: bool = False, count: int = SYNC_PAGE_SIZE) -> list[dict]:
        def payload(t):
            item_id = t["item_id"]
            start_cursor = None if reset else self.store.cursor(item_id)
            cursor = start_cursor
            added: list[dict] = []
            modified: list[dict] = []
            removed: list[dict] = []
            pages = 0
            restarts = 0
            while True:
                kwargs = {"access_token": t["access_token"], "count": count}
                if cursor:
                    kwargs["cursor"] = cursor
                try:
                    resp = self._call(self.api.transactions.sync, **kwargs)
                except PlaidError as exc:
                    if exc.code in PAGINATION_RESTART_CODES and restarts < 2:
                        restarts += 1
                        cursor = start_cursor
                        added, modified, removed = [], [], []
                        pages = 0
                        continue
                    raise
                data = _to_jsonable(resp)
                added.extend(data.get("added", []))
                modified.extend(data.get("modified", []))
                removed.extend(data.get("removed", []))
                pages += 1
                cursor = data.get("next_cursor") or cursor
                if not data.get("has_more"):
                    break
            self.store.set_cursor(item_id, cursor)
            return {
                "added": added,
                "modified": modified,
                "removed": removed,
                "counts": {"added": len(added), "modified": len(modified), "removed": len(removed), "pages": pages},
                "cursor": cursor,
            }

        return self._collect(item, payload)

    # -- investments ---------------------------------------------------
    def holdings(self, item: str | None = None) -> list[dict]:
        return self._collect(
            item,
            lambda t: _to_jsonable(self._call(self.api.investments.get_holdings, access_token=t["access_token"])),
        )

    def investment_transactions(
        self,
        item: str | None = None,
        start_date: str | date | None = None,
        end_date: str | date | None = None,
        days: int = 30,
    ) -> list[dict]:
        end = _coerce_date(end_date)
        start = _coerce_date(start_date) if start_date else end - timedelta(days=days)
        def payload(t):
            pager = self._call(
                self.api.investments.get_transactions,
                access_token=t["access_token"],
                start_date=start,
                end_date=end,
            )
            rows = [_to_jsonable(tx) for tx in pager]
            securities = _to_jsonable(getattr(getattr(pager, "response", None), "securities", None)) or []
            return {
                "start_date": start.isoformat(),
                "end_date": end.isoformat(),
                "total": len(rows),
                "investment_transactions": rows,
                "securities": securities,
            }

        return self._collect(item, payload)

    # -- other products ------------------------------------------------
    def liabilities(self, item: str | None = None) -> list[dict]:
        return self._collect(
            item,
            lambda t: _to_jsonable(self._call(self.api.liabilities.get, access_token=t["access_token"])),
        )

    def identity(self, item: str | None = None) -> list[dict]:
        return self._collect(
            item,
            lambda t: _to_jsonable(self._call(self.api.identity.get, access_token=t["access_token"])),
        )

    # -- link ----------------------------------------------------------
    def link_token(self, item: str | None = None) -> dict:
        """Create a Link token. With `item`, creates an *update mode* token to repair that Item."""
        kwargs = dict(
            client_name="plaidctl",
            language="en",
            country_codes=["US"],
            user={"client_user_id": "plaidctl"},
        )
        if item is None:
            kwargs["products"] = ["transactions"]
            kwargs["optional_products"] = ["investments", "liabilities"]
        else:
            kwargs["access_token"] = self.store.get_item(item)["access_token"]
        resp = self._call(self.api.link.create_token, **kwargs)
        data = _to_jsonable(resp)
        return {"link_token": data.get("link_token"), "hosted_link_url": data.get("hosted_link_url"), "expiration": data.get("expiration")}

    def exchange(self, public_token: str) -> dict:
        resp = self._call(self.api.item.exchange_public_token, public_token=public_token)
        data = _to_jsonable(resp)
        access_token = data.get("access_token")
        item_id = data.get("item_id")
        if not access_token or not item_id:
            raise PlaidError({"error_message": "exchange response missing access_token/item_id", "error_type": "INTERNAL"})
        institution_name = "unknown"
        try:
            item_info = _to_jsonable(self._call(self.api.item.get, access_token=access_token))
            institution_id = (item_info.get("item") or {}).get("institution_id")
            if institution_id:
                inst = _to_jsonable(self._call(self.api.institutions.get_by_id, institution_id=institution_id))
                institution_name = (inst.get("institution") or {}).get("name") or institution_name
        except PlaidError:
            pass
        saved = self.store.add_item(
            {"item_id": item_id, "institution_name": institution_name, "access_token": access_token}
        )
        return {"item_id": saved["item_id"], "institution_name": saved["institution_name"]}


def iso_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

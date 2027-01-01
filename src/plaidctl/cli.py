"""plaidctl command line interface."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from . import __version__
from .client import PlaidClient, PlaidError
from .config import ConfigError, PlaidConfig
from .store import StoreMissing, TokenStore


def _add_json_flag(p: argparse.ArgumentParser) -> None:
    p.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="emit one JSON document on stdout")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="plaidctl", description="Plaid CLI over a single token store")
    parser.add_argument("--version", action="version", version=f"plaidctl {__version__}")
    _add_json_flag(parser)
    sub = parser.add_subparsers(dest="command", required=True)

    def add(name: str, help_text: str) -> argparse.ArgumentParser:
        p = sub.add_parser(name, help=help_text)
        _add_json_flag(p)
        p.add_argument("--item", help="institution name or item_id (default: all items)")
        return p

    add("items", "list linked Items (no tokens)")
    add("accounts", "accounts for linked items")
    add("balances", "real-time balances")
    add("holdings", "investment holdings")
    add("liabilities", "liabilities for credit/loan accounts")
    add("identity", "account holder identity")

    p = add("transactions", "transactions over a date window")
    p.add_argument("--since", help="start date YYYY-MM-DD (default: derived from --days)")
    p.add_argument("--until", help="end date YYYY-MM-DD (default: today)")
    p.add_argument("--days", type=int, default=30, help="lookback days when --since is omitted")
    p.add_argument("--count", type=int, default=500, help="page size (max 500)")

    p = add("sync", "incremental /transactions/sync using stored cursors")
    p.add_argument("--reset", action="store_true", help="ignore the stored cursor and replay from the beginning")

    p = add("investment-transactions", "investment transactions over a date window")
    p.add_argument("--since", help="start date YYYY-MM-DD")
    p.add_argument("--until", help="end date YYYY-MM-DD")
    p.add_argument("--days", type=int, default=30, help="lookback days when --since is omitted")

    p = sub.add_parser("link", help="link a new institution (or repair one with --update) via Plaid Link")
    _add_json_flag(p)
    p.add_argument("--item", help="unused for link; accepted for symmetry", default=None)
    p.add_argument("--update", help="update mode: repair an existing Item (institution name or item_id)")

    p = sub.add_parser("migrate", help="import tokens from the legacy firefly-plaid-sync store")
    _add_json_flag(p)
    p.add_argument("--from", dest="legacy_dir", required=True,
                   help="directory holding legacy linked_accounts.json (+ cursors.json)")

    p = sub.add_parser("doctor", help="show store path, item count and environment")
    _add_json_flag(p)
    return parser


# -- human-readable rendering ------------------------------------------------
def _render(command: str, payload: Any) -> str:
    lines: list[str] = []
    if isinstance(payload, list):
        payload = [g for g in payload if not (isinstance(g, dict) and "error" in g)] or payload
    if command == "items":
        for i in payload:
            lines.append(f"{i['institution_name']:<16} {i['item_id']}  cursor={'yes' if i['has_cursor'] else 'no'}")
    elif command in ("accounts", "balances"):
        for group in payload:
            if "accounts" not in group:
                continue
            lines.append(f"== {group['institution_name']} ({group['item_id']})")
            for a in group["accounts"]:
                bal = a.get("balances") or {}
                cur = bal.get("current")
                avail = bal.get("available")
                limit = bal.get("limit")
                bits = [f"{a.get('name')} ••{a.get('mask')} [{a.get('type')}/{a.get('subtype')}]"]
                if cur is not None:
                    bits.append(f"current={cur}")
                if avail is not None:
                    bits.append(f"available={avail}")
                if limit is not None:
                    bits.append(f"limit={limit}")
                lines.append("   " + " ".join(bits))
    elif command in ("transactions", "investment-transactions"):
        key = "transactions" if command == "transactions" else "investment_transactions"
        for group in payload:
            if key not in group:
                continue
            lines.append(f"== {group['institution_name']} ({group['start_date']}..{group['end_date']}) total={group['total']}")
            for t in group[key]:
                amt = t.get("amount")
                if amt is None:
                    amt = t.get("quantity")
                lines.append(f"   {t.get('date')}  {t.get('name') or t.get('investment_transaction_id')}  {amt}  {t.get('transaction_id') or ''}")
    elif command == "sync":
        for group in payload:
            if "counts" not in group:
                continue
            c = group["counts"]
            lines.append(
                f"== {group['institution_name']}: +{c['added']} ~{c['modified']} -{c['removed']} ({c['pages']} pages)"
            )
    elif command == "holdings":
        for group in payload:
            if "holdings" not in group:
                continue
            lines.append(f"== {group['institution_name']} holdings={len(group.get('holdings', []))}")
            for h in group.get("holdings", []):
                lines.append(f"   {h.get('security_id')} qty={h.get('quantity')} value={h.get('institution_value')}")
    elif command == "doctor":
        for k, v in payload.items():
            lines.append(f"{k}: {v}")
    else:
        lines.append(json.dumps(payload, indent=2))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    as_json = getattr(args, "json", False)

    try:
        if args.command == "migrate":
            store = TokenStore(PlaidConfig.from_env().data_dir if _env_ready() else _data_dir_from_env())
            result = store.import_legacy(args.legacy_dir)
        elif args.command == "doctor":
            result = _doctor()
        else:
            config = PlaidConfig.from_env()
            client = PlaidClient(config)
            if args.command == "items":
                result = client.items()
            elif args.command == "accounts":
                result = client.accounts(args.item)
            elif args.command == "balances":
                result = client.balances(args.item)
            elif args.command == "holdings":
                result = client.holdings(args.item)
            elif args.command == "liabilities":
                result = client.liabilities(args.item)
            elif args.command == "identity":
                result = client.identity(args.item)
            elif args.command == "transactions":
                result = client.transactions(
                    args.item, start_date=args.since, end_date=args.until, days=args.days, count=args.count
                )
            elif args.command == "sync":
                result = client.transactions_sync(args.item, reset=args.reset)
            elif args.command == "investment-transactions":
                result = client.investment_transactions(
                    args.item, start_date=args.since, end_date=args.until, days=args.days
                )
            elif args.command == "link":
                result = _link(client, args.update)
            else:  # pragma: no cover
                parser.error("unknown command")
                return 2
    except LookupError as exc:
        return _fail(str(exc), as_json, 2)
    except (StoreMissing, ConfigError, ValueError) as exc:
        return _fail(str(exc), as_json, 2)
    except PlaidError as exc:
        if as_json:
            print(json.dumps({"error": exc.to_dict()}, indent=2))
        else:
            print(f"plaid error: {exc.body}", file=sys.stderr)
        return 1

    had_errors = False
    if isinstance(result, list):
        errors = [g for g in result if isinstance(g, dict) and "error" in g]
        had_errors = bool(errors)

    if as_json:
        print(json.dumps(result, indent=2, default=str))
    else:
        print(_render(args.command, result))
        for g in (result if isinstance(result, list) else []):
            if isinstance(g, dict) and "error" in g:
                e = g["error"]
                print(
                    f"plaid error for {g.get('institution_name')}: {e.get('error_code') or ''} {e.get('error_message')}".strip(),
                    file=sys.stderr,
                )
    return 1 if had_errors else 0


def _fail(message: str, as_json: bool, code: int) -> int:
    if as_json:
        print(json.dumps({"error": {"error_message": message, "error_type": "INPUT"} if code == 2 else {"error_message": message}}, indent=2))
    else:
        print(message, file=sys.stderr)
    return code


def _env_ready() -> bool:
    from .config import PlaidConfig as _C

    try:
        _C.from_env()
        return True
    except ConfigError:
        return False


def _data_dir_from_env():
    import os
    from pathlib import Path

    from .config import DEFAULT_DATA_DIR

    return Path(os.environ.get("PLAID_DATA_DIR", DEFAULT_DATA_DIR)).expanduser()


def _doctor() -> dict:
    import os

    data_dir = _data_dir_from_env()
    store = TokenStore(data_dir)
    out: dict[str, Any] = {
        "plaidctl": __version__,
        "data_dir": str(data_dir),
        "items_file": str(store.items_path),
        "items_file_exists": store.items_path.exists(),
        "env": os.environ.get("PLAID_ENV", "production"),
        "client_id_present": bool(os.environ.get("PLAID_CLIENT_ID")),
        "secret_present": bool(os.environ.get("PLAID_SECRET")),
    }
    try:
        items = store.items()
        out["items"] = [{"institution_name": i.get("institution_name"), "item_id": i["item_id"]} for i in items]
        out["item_count"] = len(items)
    except StoreMissing as exc:
        out["store_error"] = str(exc)
    try:
        out["cursor_count"] = len(store.cursors())
    except ValueError as exc:
        out["cursors_error"] = str(exc)
    return out


def _link(client: PlaidClient, update: str | None = None) -> dict:
    import http.server
    import os
    import threading
    import urllib.parse

    token = client.link_token(update)
    url = token.get("hosted_link_url") or f"https://cdn.plaid.com/link/v2/stable/link.html?isWebview=true&token={token['link_token']}"
    port = int(os.environ.get("PLAIDCTL_LINK_PORT", "8771"))
    print(
        f"Open this URL in your browser, finish Plaid Link, and the callback to http://127.0.0.1:{port}/ "
        f"will exchange the public token:\n{url}",
        file=sys.stderr,
    )

    result: dict[str, Any] = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            public_token = (qs.get("public_token") or [None])[0]
            if public_token:
                try:
                    result.update(client.exchange(public_token) | {"status": "linked"})
                except PlaidError as exc:
                    result.update({"status": "error", "error": exc.to_dict()})
                body = b"<html><body><h3>Linked. You can close this tab.</h3></body></html>"
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(body)
                threading.Thread(target=self.server.shutdown, daemon=True).start()
            else:
                self.send_response(400)
                self.end_headers()

        def log_message(self, *a):  # silence
            pass

    public_token = os.environ.get("PLAIDCTL_PUBLIC_TOKEN")
    if public_token:
        return {"status": "linked", **client.exchange(public_token)}

    server = http.server.HTTPServer(("127.0.0.1", port), Handler)
    print(f"waiting for callback on http://127.0.0.1:{port}/ ...", file=sys.stderr)
    server.serve_forever(poll_interval=0.5)
    return result or {"status": "timeout"}


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

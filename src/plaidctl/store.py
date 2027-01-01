"""Token store: Items, accounts cache, transaction cursors, legacy import."""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ITEMS_FILE = "items.json"
CURSORS_FILE = "cursors.json"
ACCOUNTS_CACHE_FILE = "accounts_cache.json"
LEGACY_MAPPING_FILE = "legacy_accounts.json"
DEFAULT_LEGACY_DIR = None  # set via `plaidctl migrate --from <dir>` or import_legacy(dir)


class StoreMissing(FileNotFoundError):
    """items.json does not exist in the configured data dir."""


class LegacyNotFound(FileNotFoundError):
    """Legacy Plaid data dir or linked_accounts.json is missing."""


def _atomic_write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as fh:
            json.dump(data, fh, indent=2, sort_keys=True)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class TokenStore:
    def __init__(self, data_dir: str | os.PathLike):
        self.data_dir = Path(data_dir).expanduser()

    # -- paths ---------------------------------------------------------
    @property
    def items_path(self) -> Path:
        return self.data_dir / ITEMS_FILE

    @property
    def cursors_path(self) -> Path:
        return self.data_dir / CURSORS_FILE

    @property
    def accounts_cache_path(self) -> Path:
        return self.data_dir / ACCOUNTS_CACHE_FILE

    @property
    def legacy_mapping_path(self) -> Path:
        return self.data_dir / LEGACY_MAPPING_FILE

    # -- items ---------------------------------------------------------
    def items(self) -> list[dict]:
        if not self.items_path.exists():
            raise StoreMissing(
                f"no Plaid token store at {self.items_path}; run `plaidctl link` to add an institution "
                f"or `plaidctl migrate --from <legacy-data-dir>` to import existing Items"
            )
        with self.items_path.open() as fh:
            doc = json.load(fh)
        if isinstance(doc, list):  # tolerate a bare array
            return doc
        return list(doc.get("items", []))

    def save_items(self, items: list[dict]) -> None:
        _atomic_write_json(self.items_path, {"version": 1, "items": list(items)})

    def add_item(self, item: dict) -> dict:
        items = self.items() if self.items_path.exists() else []
        for existing in items:
            if existing["item_id"] == item["item_id"]:
                existing.update({k: v for k, v in item.items() if k != "access_token"})
                self.save_items(items)
                return existing
        payload = {
            "item_id": item["item_id"],
            "institution_name": item.get("institution_name", "unknown"),
            "access_token": item["access_token"],
            "added_at": item.get("added_at") or datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        items.append(payload)
        self.save_items(items)
        return payload

    def get_item(self, ref: str | None) -> dict:
        items = self.items()
        if ref is None:
            raise LookupError("an item reference is required")
        wanted = ref.strip().lower()
        for item in items:
            if item["item_id"].lower() == wanted:
                return item
        matches = [i for i in items if i.get("institution_name", "").strip().lower() == wanted]
        if len(matches) == 1:
            return matches[0]
        if not matches:
            matches = [i for i in items if wanted and wanted in i.get("institution_name", "").strip().lower()]
        if len(matches) == 1:
            return matches[0]
        known = ", ".join(sorted({i.get("institution_name", "?") for i in items}))
        raise LookupError(f"no unique Plaid item matches {ref!r}; known institutions: {known}")

    # -- cursors -------------------------------------------------------
    def cursors(self) -> dict:
        if not self.cursors_path.exists():
            return {}
        with self.cursors_path.open() as fh:
            doc = json.load(fh)
        if not isinstance(doc, dict):
            raise ValueError(f"corrupt cursors file at {self.cursors_path}: expected a JSON object")
        return doc

    def cursor(self, item_id: str) -> str | None:
        return self.cursors().get(item_id)

    def set_cursor(self, item_id: str, cursor: str | None) -> None:
        doc = self.cursors()
        if cursor is None:
            doc.pop(item_id, None)
        else:
            doc[item_id] = cursor
        _atomic_write_json(self.cursors_path, doc)

    # -- accounts cache ------------------------------------------------
    def save_accounts_cache(self, per_item: dict) -> None:
        _atomic_write_json(self.accounts_cache_path, per_item)

    # -- legacy import -------------------------------------------------
    def import_legacy(self, legacy_dir: str | os.PathLike | None = None) -> dict:
        if legacy_dir is None:
            raise ValueError("legacy_dir is required (the directory holding linked_accounts.json)")
        src = Path(legacy_dir).expanduser()
        src_accounts = src / "linked_accounts.json"
        if not src_accounts.exists():
            raise LegacyNotFound(f"legacy linked_accounts.json not found at {src_accounts}")

        # linked_accounts.json (Firefly mapping) and wealthfolio_accounts.json (Wealthfolio
        # mapping) are two legacy stores holding different Items; import both.
        sources = [("linked_accounts.json", "legacy_accounts.json")]
        if (src / "wealthfolio_accounts.json").exists():
            sources.append(("wealthfolio_accounts.json", "legacy_wealthfolio_accounts.json"))

        legacy = []
        for src_name, dst_name in sources:
            with (src / src_name).open() as fh:
                entries = json.load(fh)
            if isinstance(entries, dict):
                entries = entries.get("items", [])
            legacy.extend(entries)
            _atomic_write_json(self.data_dir / dst_name, entries)

        items = self.items() if self.items_path.exists() else []
        by_id = {i["item_id"]: i for i in items}
        added = kept = 0
        for entry in legacy:
            item_id = entry.get("item_id")
            token = entry.get("access_token")
            if not item_id or not token:
                continue
            if item_id in by_id:
                # never overwrite an existing token
                by_id[item_id].setdefault("institution_name", entry.get("institution_name", "unknown"))
                kept += 1
                continue
            payload = {
                "item_id": item_id,
                "institution_name": entry.get("institution_name", "unknown"),
                "access_token": token,
                "added_at": entry.get("added_at")
                or datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }
            items.append(payload)
            by_id[item_id] = payload
            added += 1
        self.save_items(items)

        # carry cursors over so the first sync does not replay history
        src_cursors = src / "cursors.json"
        cursors_copied = 0
        if src_cursors.exists():
            with src_cursors.open() as fh:
                cursors = json.load(fh)
            existing = self.cursors()
            for item_id, cur in cursors.items():
                if item_id in by_id and item_id not in existing:
                    existing[item_id] = cur
                    cursors_copied += 1
            _atomic_write_json(self.cursors_path, existing)

        return {
            "data_dir": str(self.data_dir),
            "items_total": len(items),
            "items_added": added,
            "items_kept": kept,
            "cursors_copied": cursors_copied,
        }

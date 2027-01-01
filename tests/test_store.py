import json

import pytest

from plaidctl.store import LegacyNotFound, StoreMissing, TokenStore


def make_legacy(tmp_path):
    legacy = tmp_path / "legacy"
    legacy.mkdir()
    (legacy / "linked_accounts.json").write_text(
        json.dumps(
            [
                {"institution_name": "Capital One", "item_id": "item-co", "access_token": "access-production-co",
                 "accounts": [{"account_id": "acc1", "firefly_account_id": "197"}]},
                {"institution_name": "Chase", "item_id": "item-chase", "access_token": "access-production-chase",
                 "accounts": []},
            ]
        )
    )
    (legacy / "cursors.json").write_text(json.dumps({"item-co": "cur-co"}))
    return legacy


def test_missing_store_raises_naming_path(tmp_path):
    store = TokenStore(tmp_path / "nope")
    with pytest.raises(StoreMissing) as exc:
        store.items()
    assert str(tmp_path / "nope" / "items.json") in str(exc.value)


def test_import_legacy_copies_tokens_and_cursors(tmp_path):
    legacy = make_legacy(tmp_path)
    store = TokenStore(tmp_path / "data")

    summary = store.import_legacy(legacy)

    assert summary["items_added"] == 2
    assert summary["cursors_copied"] == 1
    items = store.items()
    assert {i["institution_name"] for i in items} == {"Capital One", "Chase"}
    assert store.cursor("item-co") == "cur-co"
    assert store.cursor("item-chase") is None
    # mapping preserved for consumers
    mapping = json.loads(store.legacy_mapping_path.read_text())
    assert mapping[0]["accounts"][0]["firefly_account_id"] == "197"


def test_reimport_is_idempotent_and_never_overwrites_token(tmp_path):
    legacy = make_legacy(tmp_path)
    store = TokenStore(tmp_path / "data")
    store.import_legacy(legacy)
    # rotate a token in the store, then re-import
    items = store.items()
    items[0]["access_token"] = "rotated-token"
    store.save_items(items)

    summary = store.import_legacy(legacy)

    assert summary["items_added"] == 0
    assert summary["items_kept"] == 2
    tokens = {i["item_id"]: i["access_token"] for i in store.items()}
    assert "rotated-token" in tokens.values()


def test_get_item_resolves_name_case_insensitively_and_by_id(tmp_path):
    store = TokenStore(tmp_path / "data")
    store.import_legacy(make_legacy(tmp_path))

    assert store.get_item("chase")["item_id"] == "item-chase"
    assert store.get_item("CAPITAL ONE")["item_id"] == "item-co"
    assert store.get_item("item-chase")["item_id"] == "item-chase"
    with pytest.raises(LookupError) as exc:
        store.get_item("Fidelity")
    assert "Chase" in str(exc.value)


def test_corrupt_cursors_raises_but_items_survive(tmp_path):
    store = TokenStore(tmp_path / "data")
    store.import_legacy(make_legacy(tmp_path))
    store.cursors_path.write_text("{ truncated")

    with pytest.raises(ValueError):
        store.cursor("item-co")
    assert len(store.items()) == 2


def test_import_legacy_also_reads_wealthfolio_store(tmp_path):
    legacy = make_legacy(tmp_path)
    (legacy / "wealthfolio_accounts.json").write_text(
        json.dumps([{"institution_name": "Fidelity", "item_id": "item-fid", "access_token": "access-production-fid",
                     "accounts": [{"account_id": "acc-fid", "wealthfolio_account_id": "wf-1"}]}])
    )
    store = TokenStore(tmp_path / "data")

    summary = store.import_legacy(legacy)

    assert summary["items_added"] == 3
    assert any(i["institution_name"] == "Fidelity" for i in store.items())
    assert store.legacy_mapping_path.exists()
    assert (store.data_dir / "legacy_wealthfolio_accounts.json").exists()


def test_missing_legacy_dir_raises(tmp_path):
    store = TokenStore(tmp_path / "data")
    with pytest.raises(LegacyNotFound):
        store.import_legacy(tmp_path / "does-not-exist")


def test_add_item_does_not_duplicate(tmp_path):
    store = TokenStore(tmp_path / "data")
    store.import_legacy(make_legacy(tmp_path))
    store.add_item({"item_id": "item-new", "institution_name": "Fidelity", "access_token": "access-production-fid"})
    store.add_item({"item_id": "item-new", "institution_name": "Fidelity", "access_token": "ignored"})
    assert len(store.items()) == 3
    assert [i for i in store.items() if i["item_id"] == "item-new"][0]["access_token"] == "access-production-fid"

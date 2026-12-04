"""SQLite schema and migrations (task 5.1)."""

import os
import sqlite3
import stat
from pathlib import Path

import pytest

from org_vitrine.store import migrations
from org_vitrine.store.db import Database


def schema_of(path: Path) -> set[str]:
    conn = sqlite3.connect(path)
    try:
        rows = conn.execute(
            "SELECT type, name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"
        ).fetchall()
    finally:
        conn.close()
    return {f"{t}:{n}:{' '.join((s or '').split())}" for t, n, s in rows}


def test_a_fresh_database_gets_every_table_and_the_latest_version(tmp_path: Path) -> None:
    db = Database(tmp_path / "vitrine.db")
    names = {r["name"] for r in db.query("SELECT name FROM sqlite_master WHERE type = 'table'")}
    for table in (
        "users", "audit", "outbox", "comment_ledger", "snapshot_items", "snapshot_meta",
        "rev_cache", "sync_state", "invitations", "credentials", "sessions", "account_throttle",
    ):  # fmt: skip
        assert table in names
    assert db.version() == migrations.LATEST
    db.close()


def test_wal_mode_and_foreign_keys_are_on(tmp_path: Path) -> None:
    db = Database(tmp_path / "vitrine.db")
    assert db.query("PRAGMA journal_mode")[0][0] == "wal"
    assert db.query("PRAGMA foreign_keys")[0][0] == 1
    db.close()


def test_the_database_file_is_private_to_the_service(tmp_path: Path) -> None:
    path = tmp_path / "vitrine.db"
    Database(path).close()
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600


def test_upgrading_from_the_previous_version_keeps_data_and_matches_a_fresh_schema(
    tmp_path: Path,
) -> None:
    old = tmp_path / "old.db"
    conn = sqlite3.connect(old)
    migrations.apply(conn, up_to=migrations.LATEST - 1)
    conn.execute(
        "INSERT INTO users (email, display_name, role, created_at, updated_at) "
        "VALUES ('pat@example.org', 'Pat Example', 'commenter', 1, 1)"
    )
    conn.commit()
    conn.close()

    upgraded = Database(old)
    assert upgraded.version() == migrations.LATEST
    assert upgraded.query("SELECT display_name FROM users")[0][0] == "Pat Example"
    upgraded.close()

    Database(tmp_path / "new.db").close()
    assert schema_of(old) == schema_of(tmp_path / "new.db")


def test_reopening_does_not_change_the_schema(tmp_path: Path) -> None:
    path = tmp_path / "vitrine.db"
    Database(path).close()
    before = schema_of(path)
    Database(path).close()
    assert schema_of(path) == before


def test_a_database_newer_than_the_code_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "vitrine.db"
    Database(path).close()
    conn = sqlite3.connect(path)
    conn.execute("UPDATE schema_version SET version = ?", (migrations.LATEST + 1,))
    conn.commit()
    conn.close()
    with pytest.raises(RuntimeError, match="newer"):
        Database(path)


def test_display_names_are_unique_without_regard_to_case(tmp_path: Path) -> None:
    db = Database(tmp_path / "vitrine.db")
    sql = (
        "INSERT INTO users (email, display_name, role, created_at, updated_at) "
        "VALUES (?, ?, 'viewer', 1, 1)"
    )
    db.execute(sql, ("a@example.org", "Alex Sample"))
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(sql, ("b@example.org", "alex sample"))
    db.close()


def test_emails_must_be_stored_lowercase_and_roles_must_be_known(tmp_path: Path) -> None:
    db = Database(tmp_path / "vitrine.db")
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO users VALUES ('Pat@Example.org', 'Pat', 'viewer', 1, 1)", ())
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO users VALUES ('p@example.org', 'Pat', 'admin', 1, 1)", ())
    db.close()


def test_a_failed_transaction_leaves_nothing_behind(tmp_path: Path) -> None:
    db = Database(tmp_path / "vitrine.db")
    with pytest.raises(RuntimeError), db.transaction():
        db.execute("INSERT INTO audit (at, actor, action) VALUES (1, 'x', 'y')", ())
        raise RuntimeError("boom")
    assert db.query("SELECT count(*) FROM audit")[0][0] == 0
    db.close()


def test_the_snapshot_tables_have_only_the_expected_columns(tmp_path: Path) -> None:
    db = Database(tmp_path / "vitrine.db")
    cols = {r["name"] for r in db.query("PRAGMA table_info(snapshot_items)")}
    assert cols == {
        "file", "backend_id", "key", "rev", "position", "parent_key", "archived", "created",
        "match_key", "olpath_key", "data",
    }  # fmt: skip
    meta = {r["name"] for r in db.query("PRAGMA table_info(snapshot_meta)")}
    assert meta == {"id", "synced_at", "head", "today", "visible_count", "total_count", "complete"}
    db.close()

"""Tests for app/backup.py: dated copies, verified before they are trusted.

The rule these tests exist to protect: nothing in this project overwrites or
changes the shape of a database without a readable copy of the old one existing
first. A backup that has never been restored is a hope, so the restore path is
tested here too.
"""

from __future__ import annotations

import sqlite3

import pytest

from app import backup, database


def _make_db(path, rows: int = 2) -> str:
    """A small database with real rows through the application's own code."""
    database.init_db(path)
    for index in range(rows):
        database.save_inspection(
            {
                "source_type": "image",
                "source_name": f"photo-{index}.jpg",
                "location": f"Road {index}",
                "severity_level": "Low",
                "severity_score": 10.0,
                "severity_reasons": [],
            },
            [],
            db_path=path,
        )
    return str(path)


@pytest.fixture(autouse=True)
def isolated_backup_dir(tmp_path, monkeypatch):
    """Keep every copy these tests make out of the repository's data folder."""
    directory = tmp_path / "backups"
    monkeypatch.setattr(backup, "DEFAULT_BACKUP_DIR", directory)
    return directory


def test_backup_writes_a_verified_copy(tmp_path):
    db_path = _make_db(tmp_path / "live.db", rows=3)
    result = backup.backup_database(db_path)
    assert result["integrity"] == "ok"
    assert result["counts"]["inspections"] == 3
    assert result["bytes"] > 0
    assert "inspections-" in result["path"]


def test_backup_refuses_a_missing_database(tmp_path):
    with pytest.raises(backup.BackupError):
        backup.backup_database(tmp_path / "nothing.db")


def test_two_copies_in_the_same_second_do_not_overwrite(tmp_path):
    db_path = _make_db(tmp_path / "live.db")
    first = backup.backup_database(db_path, label="same")
    second = backup.backup_database(db_path, label="same")
    assert first["path"] != second["path"]
    assert len(backup.list_backups()) == 2


def test_verify_rejects_a_file_that_is_not_a_database(tmp_path):
    junk = tmp_path / "not-a-db.db"
    junk.write_bytes(b"this is not sqlite")
    with pytest.raises(backup.BackupError):
        backup.verify_backup(junk)


def test_verify_rejects_a_database_from_somewhere_else(tmp_path):
    other = tmp_path / "other.db"
    with sqlite3.connect(other) as connection:
        connection.execute("CREATE TABLE unrelated (id INTEGER)")
    with pytest.raises(backup.BackupError) as error:
        backup.verify_backup(other)
    assert "missing the table" in str(error.value)


def test_restore_needs_explicit_confirmation(tmp_path):
    db_path = _make_db(tmp_path / "live.db")
    copy = backup.backup_database(db_path)["path"]
    with pytest.raises(backup.BackupError):
        backup.restore_database(copy, db_path)


def test_restore_puts_the_rows_back_and_keeps_the_file_it_replaced(tmp_path):
    db_path = _make_db(tmp_path / "live.db", rows=3)
    copy = backup.backup_database(db_path)["path"]

    # Lose the data the way a bad session would.
    database.clear_history(db_path=db_path)
    assert database.summary(db_path=db_path)["inspections"] == 0

    result = backup.restore_database(copy, db_path, confirm=True)
    assert result["counts"]["inspections"] == 3
    assert database.summary(db_path=db_path)["inspections"] == 3
    # The pre-restore state was copied before the swap, so a restore can be undone.
    assert result["previous_copy"] and "before-restore" in result["previous_copy"]


def test_restore_refuses_a_bad_copy_before_touching_the_live_database(tmp_path):
    db_path = _make_db(tmp_path / "live.db", rows=2)
    junk = tmp_path / "junk.db"
    junk.write_bytes(b"nonsense")
    with pytest.raises(backup.BackupError):
        backup.restore_database(junk, db_path, confirm=True)
    assert database.summary(db_path=db_path)["inspections"] == 2


def test_prune_keeps_the_newest(tmp_path):
    db_path = _make_db(tmp_path / "live.db")
    for _ in range(4):
        backup.backup_database(db_path)
    removed = backup.prune(keep=2)
    assert len(removed) == 2
    assert len(backup.list_backups()) == 2


def test_prune_refuses_to_delete_everything(tmp_path):
    with pytest.raises(backup.BackupError):
        backup.prune(keep=0)


def test_a_schema_change_backs_the_old_database_up_first(tmp_path):
    """An older database is copied before a new column is added to it."""
    old = tmp_path / "old.db"
    with sqlite3.connect(old) as connection:
        # The inspections table as it looked before created_by existed.
        connection.execute(
            "CREATE TABLE inspections (id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL, "
            "source_type TEXT NOT NULL, source_name TEXT NOT NULL, detection_count INTEGER NOT NULL, "
            "severity_level TEXT NOT NULL, severity_score REAL NOT NULL)"
        )
        connection.execute(
            "INSERT INTO inspections (created_at, source_type, source_name, detection_count, severity_level, severity_score) "
            "VALUES ('2026-12-01T10:00:00+00:00', 'image', 'legacy.jpg', 0, 'Low', 5.0)"
        )

    database.init_db(old)

    copies = backup.list_backups()
    assert copies, "init_db changed the schema without taking a copy first"
    assert "pre-migration" in copies[0]["name"]
    # The migration itself still worked and the old row survived it.
    with sqlite3.connect(old) as connection:
        columns = {row[1] for row in connection.execute("PRAGMA table_info(inspections)")}
        count = connection.execute("SELECT COUNT(*) FROM inspections").fetchone()[0]
    assert "created_by" in columns
    assert count == 1


def test_a_fresh_database_is_not_copied(tmp_path):
    database.init_db(tmp_path / "fresh.db")
    assert backup.list_backups() == []

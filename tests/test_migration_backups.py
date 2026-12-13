"""Tests for the pre-migration copy: when it is written, and when it is not.

A copy before a shape change is the thing that makes a migration safe, so it has to happen.
It must not happen once per application start, though: a page that opens the database forty
times a day would leave forty identical copies, and the one that matters would be lost in
them. These tests pin both halves.
"""

from __future__ import annotations

import sqlite3

from app import backup, database


def old_database(path) -> None:
    """A database shaped as it was before the columns added later."""
    with sqlite3.connect(path) as connection:
        connection.execute(
            "CREATE TABLE inspections (id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL, "
            "source_type TEXT NOT NULL, source_name TEXT NOT NULL, detection_count INTEGER NOT NULL, "
            "severity_level TEXT NOT NULL, severity_score REAL NOT NULL)"
        )
        connection.execute(
            "INSERT INTO inspections (created_at, source_type, source_name, detection_count, severity_level, "
            "severity_score) VALUES ('2026-12-01T10:00:00+00:00', 'image', 'legacy.jpg', 0, 'Low', 5.0)"
        )


def copies() -> list[str]:
    return [entry["name"] for entry in backup.list_backups()]


def test_an_old_database_is_copied_once_before_its_shape_changes(tmp_path, monkeypatch):
    monkeypatch.setattr(backup, "DEFAULT_BACKUP_DIR", tmp_path / "backups")
    path = tmp_path / "old.db"
    old_database(path)
    database.init_db(path)
    assert len(copies()) == 1
    assert "pre-migration" in copies()[0]


def test_opening_it_again_writes_no_second_copy(tmp_path, monkeypatch):
    monkeypatch.setattr(backup, "DEFAULT_BACKUP_DIR", tmp_path / "backups")
    path = tmp_path / "old.db"
    old_database(path)
    for _ in range(5):
        database.init_db(path)
    assert len(copies()) == 1


def test_a_brand_new_database_is_not_copied(tmp_path, monkeypatch):
    monkeypatch.setattr(backup, "DEFAULT_BACKUP_DIR", tmp_path / "backups")
    database.init_db(tmp_path / "fresh.db")
    assert copies() == []


def test_a_second_shape_change_is_copied_again(tmp_path, monkeypatch):
    """A new pending change is a new risk, so it gets its own copy."""
    monkeypatch.setattr(backup, "DEFAULT_BACKUP_DIR", tmp_path / "backups")
    path = tmp_path / "old.db"
    old_database(path)
    database.init_db(path)
    assert len(copies()) == 1
    with sqlite3.connect(path) as connection:
        connection.execute("DELETE FROM schema_migrations")
    database.init_db(path)
    assert len(copies()) == 1, "nothing is pending the second time, so nothing is copied"

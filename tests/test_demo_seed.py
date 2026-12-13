"""Tests for the demo seed: what it writes, what it refuses, and what it leaves alone.

A seeded row must never be able to pass as a measured one, and a seed must never be able to
destroy somebody's real records. Those two promises are what these tests pin.
"""

from __future__ import annotations

import sqlite3

import pytest

from app import database, demo_seed


def _real_record(path) -> int:
    return database.save_inspection(
        {
            "source_type": "image",
            "source_name": "field.jpg",
            "location": "Real Road",
            "severity_level": "Low",
            "severity_score": 12.0,
            "severity_reasons": ["a real inspection"],
        },
        [],
        db_path=path,
    )


def test_a_seed_marks_every_row_it_writes(tmp_path):
    path = tmp_path / "db.db"
    summary = demo_seed.seed(path)
    assert summary["seed"] == demo_seed.SEED_NAME
    counts = database.seeded_counts(path)
    for table in ("inspections", "detections", "alerts", "roads", "road_segments"):
        assert counts[table]["seeded"] > 0, table
        assert counts[table]["seeded"] == counts[table]["total"], table
    # The name travels with the row, so an export carries it.
    with sqlite3.connect(path) as connection:
        names = {row[0] for row in connection.execute("SELECT DISTINCT seeded FROM inspections")}
    assert names == {demo_seed.SEED_NAME}


def test_the_same_command_produces_the_same_records(tmp_path):
    first, second = tmp_path / "one.db", tmp_path / "two.db"
    demo_seed.seed(first)
    demo_seed.seed(second)

    def shape(path):
        with sqlite3.connect(path) as connection:
            return connection.execute(
                "SELECT report_reference, created_at, latitude, longitude, severity_score FROM inspections "
                "ORDER BY report_reference"
            ).fetchall()

    assert shape(first) == shape(second)


def test_it_refuses_a_database_that_already_holds_records(tmp_path):
    path = tmp_path / "db.db"
    database.init_db(path)
    _real_record(path)
    with pytest.raises(demo_seed.DemoSeedError) as error:
        demo_seed.seed(path)
    assert "--replace" in str(error.value)


def test_replace_removes_seeded_rows_and_keeps_real_ones(tmp_path):
    path = tmp_path / "db.db"
    demo_seed.seed(path)
    real = _real_record(path)
    summary = demo_seed.seed(path, replace=True)
    assert summary["removed_first"]["inspections"] == 3
    with sqlite3.connect(path) as connection:
        remaining = connection.execute("SELECT id, seeded FROM inspections ORDER BY id").fetchall()
    assert real in [row[0] for row in remaining]
    assert all(row[1] == demo_seed.SEED_NAME for row in remaining if row[0] != real)


def test_it_refuses_a_different_seed_name_even_with_replace(tmp_path):
    path = tmp_path / "db.db"
    demo_seed.seed(path)
    with sqlite3.connect(path) as connection:
        connection.execute("UPDATE inspections SET seeded = 'someone-elses-seed'")
    with pytest.raises(demo_seed.DemoSeedError) as error:
        demo_seed.seed(path, replace=True)
    assert "--force-other-seed" in str(error.value)
    # With the second explicit flag it goes ahead, and still only deletes seeded rows.
    summary = demo_seed.seed(path, replace=True, force_other_seed=True)
    assert summary["removed_first"]["inspections"] == 3


def test_the_seeded_counts_say_how_many_rows_are_seeded(tmp_path):
    path = tmp_path / "db.db"
    demo_seed.seed(path)
    _real_record(path)
    counts = database.seeded_counts(path)
    assert counts["inspections"]["seeded"] == 3
    assert counts["inspections"]["total"] == 4

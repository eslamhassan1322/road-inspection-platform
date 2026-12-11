"""Unit tests for the per-country split."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from data.split_dataset import split_by_country, summarise_split  # noqa: E402


def make_records(country, count):
    return [{"country": country, "image": f"{country}-{index}.jpg"} for index in range(count)]


def test_every_country_appears_in_every_part():
    records = make_records("Egypt", 10) + make_records("Japan", 10) + make_records("India", 10)
    split = split_by_country(records, val_fraction=0.2, test_fraction=0.2, seed=42)
    summary = summarise_split(split)
    for part in ("train", "val", "test"):
        assert set(summary[part]) == {"Egypt", "Japan", "India"}, part


def test_split_is_reproducible_with_the_same_seed():
    records = make_records("Egypt", 20)
    first = split_by_country(records, seed=7)
    second = split_by_country(records, seed=7)
    assert [item["image"] for item in first["val"]] == [item["image"] for item in second["val"]]


def test_different_seed_gives_a_different_split():
    records = make_records("Egypt", 40)
    first = split_by_country(records, seed=1)
    second = split_by_country(records, seed=2)
    assert [item["image"] for item in first["val"]] != [item["image"] for item in second["val"]]


def test_no_image_is_lost_or_duplicated():
    records = make_records("Egypt", 17) + make_records("Japan", 9)
    split = split_by_country(records, seed=3)
    total = sum(len(items) for items in split.values())
    assert total == len(records)
    names = [item["image"] for items in split.values() for item in items]
    assert len(names) == len(set(names))


def test_tiny_country_keeps_its_images_in_training():
    split = split_by_country(make_records("Egypt", 2), seed=1)
    assert len(split["train"]) == 2
    assert split["val"] == []
    assert split["test"] == []

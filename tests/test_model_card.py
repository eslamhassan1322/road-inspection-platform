"""Tests for the model card builder.

The card's whole value is that it never states a number it did not read from a
file, so the tests check the two behaviours that protect that: missing sources are
reported as not measured, and present sources appear with their values.
"""

import json
import tempfile
from pathlib import Path

from eval.model_card import build


def test_missing_sources_are_reported_as_not_measured():
    empty = Path(tempfile.mkdtemp())
    card = build(
        metrics_path=empty / "metrics.json",
        sweep_path=empty / "sweep.json",
        dataset_report=empty / "report.md",
        egyptian_path=empty / "egyptian.json",
    )
    assert card.count("Not measured") >= 4
    assert "## Limitations" in card


def test_measured_metrics_appear_verbatim():
    folder = Path(tempfile.mkdtemp())
    metrics = folder / "metrics.json"
    metrics.write_text(
        json.dumps(
            {
                "generated_at": "2026-12-11T00:00:00+00:00",
                "overall": {"precision": 0.5, "recall": 0.25, "f1": 0.3333, "map50": 0.4, "map50_95": 0.2},
                "per_class": {"D40": {"precision": 0.6, "recall": 0.3, "map50": 0.5, "map50_95": 0.25}},
            }
        ),
        encoding="utf-8",
    )
    card = build(
        metrics_path=metrics,
        sweep_path=folder / "missing.json",
        dataset_report=folder / "missing.md",
        egyptian_path=folder / "missing2.json",
    )
    assert "0.4000" in card  # map50 as written, not rounded into something else
    assert "| D40 | 0.6000 | 0.3000 | 0.5000 | 0.2500 |" in card

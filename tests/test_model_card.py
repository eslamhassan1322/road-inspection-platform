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
        run_dir=empty / "no_run",
        egyptian_transfer_path=empty / "transfer.json",
        egyptian_finetune_path=empty / "finetune.json",
    )
    # The dataset, the metrics and the transfer sections must each say so rather than print a number.
    assert card.count("Not measured") >= 3
    assert "no Egyptian evaluation is committed in this checkout" in card
    assert "No threshold sweep is committed in this checkout" in card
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
    assert "| D40 | 0.6000 | 0.3000 | not measured | 0.5000 | 0.2500 |" in card


def test_smoke_arguments_are_labelled_as_the_smoke_run():
    """A smoke args.yaml must never be printed as if it were the shipped model's settings."""
    folder = Path(tempfile.mkdtemp())
    run = folder / "smoke_run"
    (run / "weights").mkdir(parents=True)
    (run / "args.yaml").write_text("model: yolov8n.pt\nepochs: 1\nimgsz: 320\n", encoding="utf-8")
    metrics = folder / "metrics.json"
    metrics.write_text(
        json.dumps(
            {
                "generated_at": "2026-12-12",
                "model": "Ultralytics YOLOv8s, 640 px",
                "weights": "weights/best.pt",
                "weights_sha256": "288b620a",
                "overall": {"map50": 0.5682, "map50_95": 0.2838},
            }
        ),
        encoding="utf-8",
    )
    card = build(
        weights=run / "weights" / "best.pt",
        run_dir=folder / "no_run",
        metrics_path=metrics,
        sweep_path=folder / "missing.json",
        dataset_report=folder / "missing.md",
        egyptian_path=folder / "missing2.json",
    )
    assert "not the shipped model's settings" in card
    assert "Ultralytics YOLOv8s, 640 px" in card
    assert "`weights/best.pt`" in card


def test_the_committed_runs_arguments_are_found_even_without_the_weights_path():
    """The card reads the run folder that is committed, not whatever a missing weights path implies."""
    folder = Path(tempfile.mkdtemp())
    metrics = folder / "metrics.json"
    metrics.write_text(
        json.dumps({"model": "Ultralytics YOLOv8s, 640 px", "weights_sha256": "288b620a", "overall": {"map50": 0.5682}}),
        encoding="utf-8",
    )
    card = build(
        weights=folder / "weights" / "best.pt",
        run_dir=folder / "no_run",
        metrics_path=metrics,
        sweep_path=folder / "missing.json",
        dataset_report=folder / "missing.md",
        egyptian_path=folder / "missing2.json",
    )
    assert "runs/rdd2022_yolov8s_30ep/args.yaml" in card
    assert "yolov8n" not in card


def test_a_sweep_on_other_weights_is_not_called_the_models_f1():
    folder = Path(tempfile.mkdtemp())
    sweep = folder / "sweep.json"
    sweep.write_text(
        json.dumps(
            {
                "weights": "runs/smoke/smoke_run/weights/best.pt",
                "split": "val",
                "rows": [{"conf": 0.05}],
                "best_f1": 0.0575,
                "best_f1_conf": 0.05,
            }
        ),
        encoding="utf-8",
    )
    card = build(
        weights=None,
        metrics_path=folder / "missing.json",
        sweep_path=sweep,
        dataset_report=folder / "missing.md",
        egyptian_path=folder / "missing2.json",
    )
    assert "names a different weights path" in card


def test_per_class_f1_is_printed_when_the_run_reports_it():
    """A run that reports F1 per class must not have that column silently dropped."""
    folder = Path(tempfile.mkdtemp())
    metrics = folder / "metrics.json"
    metrics.write_text(
        json.dumps(
            {
                "split": "test",
                "overall": {"precision": 0.6182, "recall": 0.5368, "f1": 0.5746, "map50": 0.5682, "map50_95": 0.2838},
                "per_class": {
                    "D40": {
                        "precision": 0.5834,
                        "recall": 0.4149,
                        "f1": 0.4849,
                        "map50": 0.4578,
                        "map50_95": 0.1963,
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    card = build(
        weights=None,
        metrics_path=metrics,
        sweep_path=folder / "missing.json",
        dataset_report=folder / "missing.md",
        egyptian_path=folder / "missing2.json",
    )
    assert "| D40 | 0.5834 | 0.4149 | 0.4849 | 0.4578 | 0.1963 |" in card
    assert "| precision | 0.6182 |" in card
    assert "| recall | 0.5368 |" in card


def test_the_dataset_section_reads_the_runs_own_dataset_files():
    """The card must state the data it was trained on from the run's files, not leave a blank."""
    folder = Path(tempfile.mkdtemp())
    run = folder / "run"
    run.mkdir()
    (run / "class_distribution.json").write_text(
        json.dumps(
            {
                "seed": 42,
                "val_fraction": 0.15,
                "test_fraction": 0.15,
                "images": {"train": 26863, "val": 5761, "test": 5761},
                "boxes_per_class": {
                    "train": {"D00": 18258, "D10": 8248, "D20": 7508, "D40": 4484},
                    "val": {"D00": 3983, "D10": 1780, "D20": 1531, "D40": 997},
                    "test": {"D00": 3775, "D10": 1802, "D20": 1577, "D40": 1063},
                },
                "box_conversion": {"written": 55006, "dropped": 1, "unknown": 10705},
                "verification": {"images_found": 47420, "images_usable": 38385},
            }
        ),
        encoding="utf-8",
    )
    (run / "dataset_report.md").write_text("# Dataset report\n", encoding="utf-8")
    card = build(
        weights=None,
        run_dir=run,
        metrics_path=folder / "missing.json",
        sweep_path=folder / "missing.json",
        dataset_report=folder / "missing.md",
        egyptian_path=folder / "missing2.json",
    )
    assert "47,420 images were found" in card
    assert "38,385 carried an annotation file" in card
    assert "26,863 train / 5,761 val / 5,761 test" in card
    assert "10,705 boxes carrying a class name outside the four-class scheme were dropped" in card
    assert "D00 26,016, D10 11,830, D20 10,616, D40 6,544" in card


def test_egyptian_transfer_states_the_measured_result_and_its_limits():
    """The transfer section must report the Egyptian numbers, not a promise to measure them later."""
    folder = Path(tempfile.mkdtemp())
    base = folder / "transfer.json"
    base.write_text(
        json.dumps(
            {
                "images": 139,
                "groups": {
                    "crack": {"gt_boxes": 172, "ap50": 0.0748},
                    "pothole": {"gt_boxes": 154, "ap50": 0.0369},
                },
            }
        ),
        encoding="utf-8",
    )
    tuned = folder / "finetune.json"
    tuned.write_text(
        json.dumps(
            {
                "test_images": 139,
                "train_list": {"train_images": 1093},
                "test": {
                    "crack": {"gt_boxes": 172, "ap50": 0.3904},
                    "pothole": {"gt_boxes": 154, "ap50": 0.5258},
                },
            }
        ),
        encoding="utf-8",
    )
    card = build(
        weights=None,
        run_dir=folder / "no_run",
        metrics_path=folder / "missing.json",
        sweep_path=folder / "missing.json",
        dataset_report=folder / "missing.md",
        egyptian_path=folder / "missing2.json",
        egyptian_transfer_path=base,
        egyptian_finetune_path=tuned,
    )
    assert "139 images" in card
    assert "326 ground-truth boxes" in card
    assert "| crack | 0.0748 | 0.3904 |" in card
    assert "| pothole | 0.0369 | 0.5258 |" in card
    assert "The application still serves the RDD2022 checkpoint" in card
    assert "one contributor's phone" in card


def test_the_confidence_section_names_the_operating_point_instead_of_a_blank():
    folder = Path(tempfile.mkdtemp())
    metrics = folder / "metrics.json"
    metrics.write_text(
        json.dumps({"conf_threshold": 0.001, "iou_threshold": 0.6, "overall": {"map50": 0.5682}}),
        encoding="utf-8",
    )
    card = build(
        weights=None,
        run_dir=folder / "no_run",
        metrics_path=metrics,
        sweep_path=folder / "missing.json",
        dataset_report=folder / "missing.md",
        egyptian_path=folder / "missing2.json",
        egyptian_transfer_path=folder / "t.json",
        egyptian_finetune_path=folder / "f.json",
    )
    assert "operating point is a confidence of 0.25" in card
    assert "confidence floor of 0.001 and IoU 0.6" in card

"""Tests for the dataset quality gate.

Every test builds a small dataset on disk and runs the gate on it. The gate is the only
thing that decides a verdict, so the tests assert on the report it returns rather than on
internal helpers, except where a helper's rule is the point (the hash, the mapping parse).

The floors are lowered in most tests so a fixture can be four images instead of a
thousand; ``test_the_default_floors_accept_a_realistic_dataset`` is the one that runs with
the shipped thresholds.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from data.quality_gate import (  # noqa: E402
    THRESHOLDS,
    difference_hash,
    main,
    parse_mapping,
    read_data_yaml,
    run_gate,
    write_markdown,
)

SMALL = {
    "min_images_per_split": 2,
    "min_instances_per_class": 1,
    "max_empty_label_share": 0.02,
    "max_share_below_min_side": 0.10,
    "min_short_side": 64,
}


def scene(seed: int, size=(96, 96)) -> np.ndarray:
    """A distinct, structured image for a seed: a gradient with a few blocks on it.

    Structured rather than noise, because the gate's duplicate check compares JPEG files:
    noise changes its hash when it is re-encoded at a different quality, a picture of a
    scene does not, and a fixture that is unstable would be testing the wrong thing.
    """
    rng = np.random.default_rng(seed)
    blocks = rng.integers(20, 235, (12, 12, 3), dtype=np.uint8)
    return np.asarray(Image.fromarray(blocks).resize(size, Image.NEAREST))


def write_image(path: Path, seed: int, size=(96, 96), quality=92, array=None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if array is None:
        array = scene(seed, size)
    Image.fromarray(array).save(path, quality=quality)


def write_labels(path: Path, boxes: list[tuple]) -> None:
    """boxes are (class_id, cx, cy, w, h)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(" ".join(str(value) for value in box) for box in boxes) + "\n")


def build(root: Path, splits: dict[str, list[tuple[int, list[tuple]]]], yaml_names=("D00", "D10", "D20", "D40")) -> Path:
    """Build a dataset: {split: [(seed, [boxes]), ...]} under <root>/<split>/images."""
    root.mkdir(parents=True, exist_ok=True)
    names = ", ".join(f"'{name}'" for name in yaml_names)
    (root / "data.yaml").write_text(f"path: {root}\nnames: [{names}]\nnc: {len(yaml_names)}\n")
    for split, items in splits.items():
        for index, (seed, boxes) in enumerate(items):
            stem = f"{split}_{index:04d}"
            write_image(root / split / "images" / f"{stem}.jpg", seed)
            if boxes is not None:
                write_labels(root / split / "labels" / f"{stem}.txt", boxes)
    return root


def clean_split(prefix: int, count: int = 4, boxes=None):
    """A split with every model class present, so a clean dataset is genuinely clean."""
    boxes = boxes if boxes is not None else [
        (0, 0.5, 0.5, 0.2, 0.2),
        (1, 0.3, 0.3, 0.1, 0.1),
        (2, 0.7, 0.4, 0.12, 0.12),
        (3, 0.4, 0.8, 0.15, 0.1),
    ]
    return [(prefix + index, boxes) for index in range(count)]


# -- the happy path ---------------------------------------------------------


def test_a_clean_dataset_passes(tmp_path):
    build(tmp_path, {"train": clean_split(0), "test": clean_split(100)})
    report = run_gate(tmp_path, thresholds=SMALL, sample_size=4)
    assert report["verdict"] == "pass", report["findings"]
    assert report["totals"]["images"] == 8
    assert report["totals"]["boxes"] == 32
    assert report["totals"]["instances_per_class"] == {"D00": 8, "D10": 8, "D20": 8, "D40": 8}
    assert report["findings"] == []
    assert report["rejected"] == []


def test_the_default_floors_accept_a_realistic_dataset(tmp_path):
    """A 30-per-split, two-class, 640 px dataset is what the shipped floors expect."""
    four = [(0, 0.5, 0.5, 0.2, 0.2), (1, 0.3, 0.3, 0.1, 0.1), (2, 0.7, 0.4, 0.12, 0.12), (3, 0.4, 0.8, 0.15, 0.1)]
    for split, prefix in (("train", 0), ("val", 500)):
        build(tmp_path, {split: [(prefix + index, four) for index in range(30)]})
        for index in range(30):
            write_image(tmp_path / split / "images" / f"{split}_{index:04d}.jpg", prefix + index, size=(640, 640))
    report = run_gate(tmp_path, sample_size=4)
    assert report["verdict"] == "pass", report["findings"]
    assert report["thresholds"]["min_images_per_split"] == 30


# -- class balance ----------------------------------------------------------


def test_a_class_with_no_ground_truth_is_named_as_unmeasured(tmp_path):
    build(tmp_path, {"train": clean_split(0, boxes=[(0, 0.5, 0.5, 0.2, 0.2)])}, yaml_names=("D00", "D10", "D20", "D40"))
    report = run_gate(tmp_path, thresholds=SMALL)
    messages = " ".join(finding["message"] for finding in report["findings"])
    assert "D40 has no ground truth" in messages
    assert report["checks"]["class_mapping"]["classes_without_ground_truth"] == ["D10", "D20", "D40"]
    assert report["verdict"] == "warn"


def test_an_imbalanced_split_is_rejected(tmp_path):
    boxes = [(0, 0.5, 0.5, 0.2, 0.2)] * 20 + [(1, 0.2, 0.2, 0.1, 0.1)]
    build(tmp_path, {"train": clean_split(0, boxes=boxes)})
    report = run_gate(tmp_path, thresholds=SMALL)
    assert report["verdict"] == "reject"
    assert any(finding["check"] == "class_balance" and finding["severity"] == "reject" for finding in report["findings"])
    assert report["totals"]["class_imbalance_ratio"] == 20.0


def test_an_image_with_an_empty_label_file_is_counted_and_rejected(tmp_path):
    build(tmp_path, {"train": clean_split(0, count=10)}, )
    write_labels(tmp_path / "train" / "labels" / "train_0003.txt", [])
    report = run_gate(tmp_path, thresholds=SMALL)
    assert report["checks"]["class_balance"]["per_split"]["train"]["empty_label_images"] == 1
    assert report["verdict"] == "reject"


# -- resolution -------------------------------------------------------------


def test_small_images_are_a_warning_not_a_rejection(tmp_path):
    build(tmp_path, {"train": clean_split(0, count=4)})
    for index in range(4):
        write_image(tmp_path / "train" / "images" / f"train_{index:04d}.jpg", index, size=(40, 40))
    report = run_gate(tmp_path, thresholds=dict(SMALL, min_short_side=64))
    assert report["checks"]["resolution"]["short_side"]["share_below_floor"] == 1.0
    assert report["verdict"] == "warn"
    assert "short side under 64 px" in " ".join(finding["message"] for finding in report["findings"])


# -- duplicates -------------------------------------------------------------


def test_byte_identical_files_are_rejected(tmp_path):
    build(tmp_path, {"train": clean_split(0, count=3), "test": clean_split(100, count=3)})
    shutil.copyfile(tmp_path / "train" / "images" / "train_0000.jpg", tmp_path / "test" / "images" / "test_0000.jpg")
    write_labels(tmp_path / "test" / "labels" / "test_0000.txt", [(0, 0.5, 0.5, 0.2, 0.2)])
    report = run_gate(tmp_path, thresholds=SMALL)
    assert report["checks"]["duplicates"]["exact_duplicate_pairs"] == 1
    assert report["verdict"] == "reject"
    assert any("byte-identical" in message for message in report["rejected"])


def test_the_same_picture_saved_twice_is_reported_separately(tmp_path):
    """Different bytes, same picture: a duplicate, but not the same file twice."""
    build(tmp_path, {"train": clean_split(0, count=4)})
    array = scene(7)
    write_image(tmp_path / "train" / "images" / "train_0000.jpg", 0, array=array, quality=95)
    write_image(tmp_path / "train" / "images" / "train_0001.jpg", 0, array=array, quality=60)
    report = run_gate(tmp_path, thresholds=SMALL)
    duplicates = report["checks"]["duplicates"]
    assert duplicates["visually_identical_groups"] == 1
    assert duplicates["exact_duplicate_groups"] == 0
    assert any("same picture saved twice" in finding["message"] for finding in report["findings"])


def test_the_same_picture_in_two_splits_is_leakage(tmp_path):
    build(tmp_path, {"train": clean_split(0, count=3), "test": clean_split(100, count=3)})
    array = scene(11)
    write_image(tmp_path / "train" / "images" / "train_0000.jpg", 0, array=array, quality=95)
    write_image(tmp_path / "test" / "images" / "test_0000.jpg", 0, array=array, quality=60)
    report = run_gate(tmp_path, thresholds=SMALL)
    assert report["verdict"] == "reject"
    duplicates = report["checks"]["duplicates"]
    # The same picture in two splits is a frame the model trained on being scored in
    # test, so it rejects whichever branch catches it first.
    assert duplicates["visually_identical_groups"] == 1 or duplicates["cross_split_near_pairs"] >= 1
    assert any("straddle a split" in message or "across splits" in message for message in report["rejected"])


def test_a_hash_match_without_a_pixel_match_is_not_a_duplicate(tmp_path, monkeypatch):
    """The bug this pins: two frames of a stationary camera share a coarse hash.

    The gate called them "the same picture saved twice" on the hash alone, and the fix was
    to confirm the hash with the 32x32 correlation before calling anything a duplicate.
    """
    import data.quality_gate as gate

    build(tmp_path, {"train": clean_split(0, count=3), "test": clean_split(100, count=3)})
    monkeypatch.setattr(gate, "difference_hash", lambda path: 12345)
    monkeypatch.setattr(gate, "pair_similarity", lambda first, second: 0.40)
    report = run_gate(tmp_path, thresholds=SMALL)
    duplicates = report["checks"]["duplicates"]
    assert duplicates["same_scene_pairs"] >= 1
    assert duplicates["visually_identical_groups"] == 0
    assert duplicates["exact_duplicate_groups"] == 0
    assert not any(finding["check"] == "duplicates" for finding in report["findings"])


def test_a_hash_match_with_a_pixel_match_is_a_duplicate(tmp_path, monkeypatch):
    import data.quality_gate as gate

    build(tmp_path, {"train": clean_split(0, count=3), "test": clean_split(100, count=3)})
    monkeypatch.setattr(gate, "difference_hash", lambda path: 12345)
    monkeypatch.setattr(gate, "pair_similarity", lambda first, second: 0.999)
    report = run_gate(tmp_path, thresholds=SMALL)
    duplicates = report["checks"]["duplicates"]
    assert duplicates["visually_identical_groups"] == 1
    assert any("same picture saved twice" in finding["message"] for finding in report["findings"])


def test_two_different_roads_are_not_called_duplicates(tmp_path):
    """The coarse hash must not turn two similar-looking scenes into a rejection."""
    build(tmp_path, {"train": clean_split(0, count=4), "test": clean_split(100, count=4)})
    report = run_gate(tmp_path, thresholds=SMALL)
    assert report["checks"]["duplicates"]["cross_split_near_pairs"] == 0
    assert report["checks"]["duplicates"]["visually_identical_groups"] == 0


def test_difference_hash_matches_identical_images_and_not_different_ones(tmp_path):
    array = scene(3)
    first, second, other = tmp_path / "a.jpg", tmp_path / "b.jpg", tmp_path / "c.jpg"
    write_image(first, 0, array=array)
    write_image(second, 0, array=array, quality=80)
    write_image(other, 99)
    assert difference_hash(first) == difference_hash(second)
    assert difference_hash(first) != difference_hash(other)


# -- labels -----------------------------------------------------------------


def test_a_box_outside_the_image_is_rejected_and_named(tmp_path):
    build(tmp_path, {"train": clean_split(0, count=3)})
    write_labels(tmp_path / "train" / "labels" / "train_0001.txt", [(0, 0.95, 0.5, 0.4, 0.2)])
    report = run_gate(tmp_path, thresholds=SMALL)
    assert report["checks"]["labels"]["invalid_boxes"] == 1
    assert report["checks"]["labels"]["invalid_examples"][0]["image"] == "train_0001.jpg"
    assert report["verdict"] == "reject"


def test_a_zero_width_box_is_rejected(tmp_path):
    build(tmp_path, {"train": clean_split(0, count=3)})
    write_labels(tmp_path / "train" / "labels" / "train_0000.txt", [(0, 0.5, 0.5, 0.0, 0.2)])
    report = run_gate(tmp_path, thresholds=SMALL)
    assert report["checks"]["labels"]["invalid_boxes"] == 1


def test_a_class_id_outside_the_list_is_rejected(tmp_path):
    build(tmp_path, {"train": clean_split(0, count=3)})
    write_labels(tmp_path / "train" / "labels" / "train_0002.txt", [(9, 0.5, 0.5, 0.2, 0.2)])
    report = run_gate(tmp_path, thresholds=SMALL)
    assert report["checks"]["labels"]["class_out_of_range"] == 1
    assert report["verdict"] == "reject"


def test_a_missing_label_file_is_rejected(tmp_path):
    build(tmp_path, {"train": clean_split(0, count=10)})
    (tmp_path / "train" / "labels" / "train_0002.txt").unlink()
    report = run_gate(tmp_path, thresholds=SMALL)
    assert report["checks"]["labels"]["images_missing_a_label_file"] == 1
    assert report["verdict"] == "reject"
    assert any("no label file at all" in message for message in report["rejected"])


def test_a_box_annotated_twice_is_a_warning(tmp_path):
    build(tmp_path, {"train": clean_split(0, count=3)})
    write_labels(tmp_path / "train" / "labels" / "train_0000.txt",
                 [(0, 0.5, 0.5, 0.2, 0.2), (0, 0.502, 0.5, 0.2, 0.2)])
    report = run_gate(tmp_path, thresholds=SMALL)
    assert report["checks"]["labels"]["duplicate_box_pairs"] == 1
    assert report["verdict"] == "warn"


def test_an_unparseable_label_line_is_counted(tmp_path):
    build(tmp_path, {"train": clean_split(0, count=3)})
    (tmp_path / "train" / "labels" / "train_0000.txt").write_text("0 0.5 0.5\n")
    report = run_gate(tmp_path, thresholds=SMALL)
    assert report["checks"]["labels"]["invalid_boxes"] == 1


# -- class mapping ----------------------------------------------------------


def test_the_union_rule_is_counted_in_instances(tmp_path):
    build(tmp_path, {"train": clean_split(0, count=3, boxes=[(0, 0.5, 0.5, 0.2, 0.2), (1, 0.3, 0.3, 0.1, 0.1)])},
          yaml_names=("Crack", "Pothole"))
    report = run_gate(tmp_path, thresholds=SMALL, mapping="Crack=D00+D10+D20,Pothole=D40")
    mapping = report["checks"]["class_mapping"]
    assert mapping["model_class_coverage"]["D00"] == 3
    assert mapping["model_class_coverage"]["D10"] == 3
    assert mapping["union_rule_instances"] == 3
    assert mapping["ambiguous_sources"][0]["model_classes"] == ["D00", "D10", "D20"]
    assert any("union rule" in finding["message"] for finding in report["findings"])


def test_a_mapping_that_names_nothing_in_the_dataset_is_a_configuration_error(tmp_path):
    build(tmp_path, {"train": clean_split(0, count=2)})
    with pytest.raises(SystemExit) as error:
        run_gate(tmp_path, thresholds=SMALL, mapping="Crack=D00")
    assert "appear nowhere in this dataset's class list" in str(error.value)


def test_parse_mapping_reads_both_forms():
    assert parse_mapping("Crack=D00,Pothole=D40") == {"Crack": ["D00"], "Pothole": ["D40"]}
    assert parse_mapping("Crack=D00+D10+D20") == {"Crack": ["D00", "D10", "D20"]}
    assert parse_mapping(None) == {}
    with pytest.raises(SystemExit):
        parse_mapping("Crack")


def test_read_data_yaml_handles_a_list_and_a_mapping(tmp_path):
    (tmp_path / "list.yaml").write_text("names: ['D00', 'D40']\nnc: 2\n")
    (tmp_path / "map.yaml").write_text("names:\n  0: D00\n  1: D10\n  2: D20\n  3: D40\nnc: 4\n")
    assert read_data_yaml(tmp_path / "list.yaml") == ["D00", "D40"]
    assert read_data_yaml(tmp_path / "map.yaml") == ["D00", "D10", "D20", "D40"]
    assert read_data_yaml(tmp_path / "missing.yaml") == []


# -- the report itself ------------------------------------------------------


def test_the_gate_never_modifies_the_dataset(tmp_path):
    build(tmp_path, {"train": clean_split(0), "test": clean_split(100)})
    before = {path: (path.stat().st_size, path.stat().st_mtime_ns) for path in tmp_path.rglob("*") if path.is_file()}
    run_gate(tmp_path, thresholds=SMALL, sheet_path=tmp_path / "sheet.jpg")
    after = {path: (path.stat().st_size, path.stat().st_mtime_ns) for path in tmp_path.rglob("*")
             if path.is_file() and path.name != "sheet.jpg"}
    assert before == after


def test_the_report_is_deterministic(tmp_path):
    build(tmp_path, {"train": clean_split(0), "test": clean_split(100)})
    first = run_gate(tmp_path, thresholds=SMALL, sample_size=3, seed=1)
    second = run_gate(tmp_path, thresholds=SMALL, sample_size=3, seed=1)
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)


def test_the_human_sample_is_a_fixed_set(tmp_path):
    build(tmp_path, {"train": clean_split(0, count=10)})
    first = run_gate(tmp_path, thresholds=SMALL, sample_size=4)
    second = run_gate(tmp_path, thresholds=SMALL, sample_size=4)
    assert [item["image"] for item in first["human_sample"]] == [item["image"] for item in second["human_sample"]]
    assert len(first["human_sample"]) == 4
    assert "Nothing above judges whether a box sits on real damage" in first["human_sample_note"]


def test_the_markdown_report_carries_the_numbers_and_the_rejections(tmp_path):
    build(tmp_path, {"train": clean_split(0, count=3)})
    write_labels(tmp_path / "train" / "labels" / "train_0001.txt", [(0, 0.95, 0.5, 0.4, 0.2)])
    report = run_gate(tmp_path, thresholds=SMALL, sample_size=2)
    path = write_markdown(report, tmp_path / "report.md")
    text = path.read_text()
    assert "# Dataset quality gate" in text
    assert "Verdict: **reject**" in text
    assert "What the gate would reject" in text
    assert "invalid box" in text
    assert "The check a machine cannot do" in text
    assert "limitation 12" in text


def test_exit_status_follows_the_verdict(tmp_path, capsys):
    build(tmp_path, {"train": clean_split(0, count=3), "test": clean_split(100, count=3)})
    assert main(["--dataset", str(tmp_path), "--print"]) == 0
    write_labels(tmp_path / "test" / "labels" / "test_0000.txt", [(0, 0.95, 0.5, 0.4, 0.2)])
    assert main(["--dataset", str(tmp_path), "--print"]) == 1
    assert "the gate would reject this dataset" in capsys.readouterr().out


def test_the_standard_yolo_layout_is_read(tmp_path):
    """images/<split> with labels/<split> is the layout the RDD export uses."""
    (tmp_path / "data.yaml").write_text("names: ['D00', 'D10', 'D20', 'D40']\n")
    for index in range(3):
        write_image(tmp_path / "images" / "train" / f"train_{index}.jpg", index)
        write_labels(tmp_path / "labels" / "train" / f"train_{index}.txt", [(0, 0.5, 0.5, 0.2, 0.2)])
    write_image(tmp_path / "images" / "test" / "test_0.jpg", 50)
    write_labels(tmp_path / "labels" / "test" / "test_0.txt", [(3, 0.5, 0.5, 0.2, 0.2)])
    report = run_gate(tmp_path, thresholds=SMALL)
    assert report["totals"]["splits"] == {"test": 1, "train": 3}
    assert report["totals"]["boxes"] == 4


def test_a_dataset_with_no_images_is_refused(tmp_path):
    tmp_path.mkdir(exist_ok=True)
    with pytest.raises(SystemExit) as error:
        run_gate(tmp_path)
    assert "No images found" in str(error.value)


def test_the_thresholds_are_documented_as_project_floors():
    assert THRESHOLDS["min_images_per_split"] == 30
    assert THRESHOLDS["max_class_imbalance"] == 8.0
    assert THRESHOLDS["max_cross_split_near_duplicates"] == 0

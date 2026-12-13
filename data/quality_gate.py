"""The dataset quality gate: numbers about the data, and what they would reject.

Why this exists: "how do you know your data is any good" is the one question about a
detector that cannot be answered from the model side. A mAP number says nothing about
whether the images were duplicates of each other, whether one class had ten examples,
whether the labels were valid, or whether the test split shared frames with training.
This script answers those with counts, applies a floor to each one, and names the files
that would be rejected.

The floors in ``THRESHOLDS`` are this project's own. None of them is a standard, and
``docs/ACADEMIC.md`` (limitation 12) records that. They are chosen to be defensible for
one developer's dataset, not to certify anything.

What it does not do: it does not judge whether a box is on the right damage. That needs
eyes. The gate prepares a deterministic sample and a contact sheet of images with their
boxes drawn, so the human check is a five-minute job with a fixed set of images rather
than an open-ended one, and it says in the report that the human step is still owed.

Run it from the repository root:

    python data/quality_gate.py --dataset /tmp/egypt_yolo --out data/reports/egypt
    python data/quality_gate.py --dataset /tmp/egypt_yolo --mapping "Crack=D00,Pothole=D40"

Exit status is 0 when the dataset passes (with or without warnings) and 1 when a check
rejects it, so it can be used as a gate in a script. It never modifies the dataset: every
check reads.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

# Make ``import data.rdd_classes`` work when this file is run directly.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff")

# The model's class order. A dataset is scored against this, not against whatever names
# its own data.yaml happens to use.
MODEL_CLASSES = ("D00", "D10", "D20", "D40")

# Every number here is this project's own floor, not a standard. See the module
# docstring and docs/ACADEMIC.md limitation 12.
THRESHOLDS = {
    # -- how much data there is
    "min_images_per_split": 30,
    "min_instances_per_class": 20,
    # -- class balance
    "max_class_imbalance": 8.0,        # majority class instances / minority class instances
    "max_empty_label_share": 0.02,     # images with a label file but no boxes
    # -- resolution
    "min_short_side": 640,             # px
    "max_share_below_min_side": 0.10,
    # -- duplicates (64-bit difference hash)
    "near_duplicate_hamming": 6,
    "near_duplicate_similarity": 0.98,  # second opinion on a hash match, 32x32 correlation
    "max_exact_duplicate_pairs": 0,
    "max_cross_split_near_duplicates": 0,
    "max_within_split_near_duplicate_share": 0.30,
    # -- label geometry
    "min_box_side": 0.004,             # fraction of the image side
    "max_boxes_per_image": 50,
    "duplicate_box_iou": 0.85,
    "max_whole_image_box_share": 0.60, # a box this large is usually a mislabel
    "max_missing_label_share": 0.01,
    "max_orphan_label_share": 0.01,
}

SEVERITY_ORDER = {"pass": 0, "warn": 1, "reject": 2}


# -- reading the dataset -----------------------------------------------------


def read_data_yaml(path: Path) -> list[str]:
    """Read the class names from a YOLO ``data.yaml`` without requiring PyYAML.

    The file is simple: a ``names:`` list, or a mapping of index to name. Parsing it by
    hand keeps this script's dependencies to numpy and pillow, like the preparation
    script it follows.
    """
    if not path.is_file():
        return []
    text = path.read_text(errors="replace")
    match = re.search(r"names\s*:\s*\[(.*?)\]", text, re.S)
    if match:
        return [item.strip().strip("'\"") for item in match.group(1).split(",") if item.strip()]
    names = {}
    in_names = False
    for line in text.splitlines():
        if re.match(r"^\s*names\s*:\s*$", line):
            in_names = True
            continue
        if in_names:
            item = re.match(r"^\s+(\d+)\s*:\s*(.+?)\s*$", line)
            if item:
                names[int(item.group(1))] = item.group(2).strip().strip("'\"")
            elif line.strip():
                break
    return [names[key] for key in sorted(names)]


def image_files(folder: Path) -> list[Path]:
    return sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES)


def load_dataset(root: Path) -> dict:
    """Read the layout of a YOLO dataset: ``<root>/<split>/images`` and ``/labels``.

    A flat ``<root>/images`` + ``<root>/labels`` dataset is also accepted and becomes a
    single split called ``all``.
    """
    root = Path(root)
    if not root.is_dir():
        raise SystemExit(f"Dataset folder not found: {root}")

    splits: dict[str, dict] = {}
    # The standard YOLO layout: <root>/images/<split> with <root>/labels/<split>.
    if (root / "images").is_dir():
        nested = [child for child in sorted((root / "images").iterdir()) if child.is_dir()]
        if nested:
            for child in nested:
                found = image_files(child)
                if found:
                    splits[child.name] = {"images": found, "labels": root / "labels" / child.name}
        else:
            splits["all"] = {"images": image_files(root / "images"), "labels": root / "labels"}
    # The layout this project's own exports use: <root>/<split>/images and /labels.
    for child in sorted(root.iterdir()):
        if not child.is_dir() or child.name in {"images", "labels"}:
            continue
        images_dir = child / "images" if (child / "images").is_dir() else child
        labels_dir = child / "labels" if (child / "labels").is_dir() else child
        found = image_files(images_dir) if images_dir.is_dir() else []
        if found:
            splits[child.name] = {"images": found, "labels": labels_dir}
    if not splits or not any(split["images"] for split in splits.values()):
        raise SystemExit(f"No images found under {root} (expected images/<split>/*.jpg or <split>/images/*.jpg)")

    return {"root": str(root), "names": read_data_yaml(root / "data.yaml"), "splits": splits}


def read_label_file(path: Path) -> list[dict]:
    """Parse one YOLO label file into boxes, keeping malformed lines as errors."""
    boxes: list[dict] = []
    if not path.is_file():
        return boxes
    for number, line in enumerate(path.read_text(errors="replace").splitlines(), start=1):
        line = line.strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) < 5:
            boxes.append({"error": f"line {number}: {len(parts)} fields, expected 5", "line": number})
            continue
        try:
            cls = int(float(parts[0]))
            cx, cy, w, h = (float(value) for value in parts[1:5])
        except ValueError:
            boxes.append({"error": f"line {number}: not numeric", "line": number})
            continue
        boxes.append({"cls": cls, "cx": cx, "cy": cy, "w": w, "h": h, "line": number})
    return boxes


def dataset_boxes(dataset: dict) -> dict:
    """Every split's boxes, read once and shared by the checks."""
    out = {}
    for name, split in dataset["splits"].items():
        rows = []
        for image in split["images"]:
            label_path = split["labels"] / f"{image.stem}.txt"
            rows.append({"image": image, "label": label_path, "boxes": read_label_file(label_path)})
        out[name] = rows
    return out


def label_name(names: list[str], cls: int) -> str:
    if 0 <= cls < len(names):
        return names[cls]
    return f"class {cls}"


# -- checks -----------------------------------------------------------------


def _count(number: int, singular: str, plural: str | None = None) -> str:
    """``1 pair`` and ``3 pairs``, so a report never reads like a template."""
    return f"{number} {singular if number == 1 else (plural or singular + 's')}"


def _finding(check: str, severity: str, message: str, detail=None) -> dict:
    return {"check": check, "severity": severity, "message": message, "detail": detail or {}}


def check_class_balance(dataset: dict, boxes: dict, thresholds: dict) -> dict:
    """Instance counts per class, per split, and the imbalance between classes."""
    per_split = {}
    total_instances: Counter = Counter()
    for name, rows in boxes.items():
        counts: Counter = Counter()
        images_with_class: Counter = Counter()
        empty = 0
        for row in rows:
            valid = [box for box in row["boxes"] if "cls" in box]
            if not valid:
                empty += 1
            seen = set()
            for box in valid:
                counts[box["cls"]] += 1
                total_instances[box["cls"]] += 1
                seen.add(box["cls"])
            for cls in seen:
                images_with_class[cls] += 1
        per_split[name] = {
            "images": len(rows),
            "instances": {label_name(dataset["names"], cls): count for cls, count in sorted(counts.items())},
            "images_per_class": {label_name(dataset["names"], cls): count for cls, count in sorted(images_with_class.items())},
            "empty_label_images": empty,
            "empty_label_share": round(empty / len(rows), 4) if rows else 0.0,
            "total_instances": sum(counts.values()),
        }

    findings = []
    counts_all = {label_name(dataset["names"], cls): count for cls, count in total_instances.items()}
    if sum(info["images"] for info in per_split.values()) == 0:
        findings.append(_finding("class_balance", "reject", "the dataset holds no images", {}))
    for name, info in per_split.items():
        if info["images"] < thresholds["min_images_per_split"]:
            findings.append(
                _finding("class_balance", "warn", f"split '{name}' has {_count(info['images'], 'image')}, below the floor of "
                         f"{thresholds['min_images_per_split']}", {"split": name, "images": info["images"]})
            )
        if info["empty_label_share"] > thresholds["max_empty_label_share"]:
            findings.append(
                _finding("class_balance", "reject",
                         f"split '{name}' has {_count(info['empty_label_images'], 'image')} with a label file and no boxes "
                         f"({info['empty_label_share']:.1%}), above {thresholds['max_empty_label_share']:.0%}",
                         {"split": name})
            )
        present = [count for count in info["instances"].values() if count > 0]
        if len(present) >= 2:
            ratio = max(present) / min(present)
            if ratio > thresholds["max_class_imbalance"]:
                findings.append(
                    _finding("class_balance", "reject",
                             f"split '{name}' is imbalanced: majority class has {max(present)} instances, minority "
                             f"{min(present)} ({ratio:.1f}x), above the floor of {thresholds['max_class_imbalance']:.1f}x",
                             {"split": name, "ratio": round(ratio, 2), "instances": info["instances"]})
                )

    for cls in MODEL_CLASSES:
        count = counts_all.get(cls, 0)
        if count == 0:
            findings.append(
                _finding("class_balance", "warn",
                         f"class {cls} has no ground truth in this dataset, so nothing measures it",
                         {"class": cls})
            )
        elif count < thresholds["min_instances_per_class"]:
            findings.append(
                _finding("class_balance", "warn",
                         f"class {cls} has {_count(count, 'instance')}, below the floor of "
                         f"{thresholds['min_instances_per_class']} for a measurable class", {"class": cls})
            )

    return {
        "per_split": per_split,
        "totals": counts_all,
        "findings": findings,
        "imbalance_ratio": _imbalance(counts_all),
    }


def _imbalance(counts: dict) -> float | None:
    present = [count for count in counts.values() if count > 0]
    if len(present) < 2:
        return None
    return round(max(present) / min(present), 2)


def check_resolution(dataset: dict, thresholds: dict) -> dict:
    """Image sizes: what the model actually sees, and how much of it is small."""
    sizes: Counter = Counter()
    short_sides = []
    per_split = {}
    for name, split in dataset["splits"].items():
        split_sides = []
        for image in split["images"]:
            with Image.open(image) as handle:
                width, height = handle.size
            sizes[f"{width}x{height}"] += 1
            split_sides.append(min(width, height))
            short_sides.append(min(width, height))
        if split_sides:
            per_split[name] = {
                "images": len(split_sides),
                "min_short_side": min(split_sides),
                "median_short_side": int(np.median(split_sides)),
                "max_short_side": max(split_sides),
                "share_below_floor": round(sum(1 for side in split_sides if side < thresholds["min_short_side"]) / len(split_sides), 4),
            }

    below = [side for side in short_sides if side < thresholds["min_short_side"]]
    share_below = len(below) / len(short_sides) if short_sides else 0.0
    findings = []
    if share_below > thresholds["max_share_below_min_side"]:
        findings.append(
            _finding("resolution", "warn",
                     f"{len(below)} of {_count(len(short_sides), 'image')} ({share_below:.1%}) have a short side under "
                     f"{thresholds['min_short_side']} px; small damage in those images is a few pixels across",
                     {"below_floor": len(below)})
        )
    return {
        "distinct_sizes": {size: count for size, count in sizes.most_common(10)},
        "distinct_size_count": len(sizes),
        "short_side": {
            "min": min(short_sides) if short_sides else None,
            "median": int(np.median(short_sides)) if short_sides else None,
            "max": max(short_sides) if short_sides else None,
            "below_floor": len(below),
            "share_below_floor": round(share_below, 4),
        },
        "per_split": per_split,
        "findings": findings,
    }


def difference_hash(path: Path) -> int:
    """A 64-bit difference hash: 9x8 greyscale, one bit per horizontal neighbour.

    Coarse on purpose. It is used to find images that are the same picture or one frame
    apart, not to measure similarity in any meaningful sense.
    """
    with Image.open(path) as handle:
        small = handle.convert("L").resize((9, 8), Image.BILINEAR)
    pixels = np.asarray(small, dtype=np.int16)
    bits = (pixels[:, 1:] > pixels[:, :-1]).flatten()
    value = 0
    for bit in bits:
        value = (value << 1) | int(bit)
    return value


def hamming(first: int, second: int) -> int:
    return (first ^ second).bit_count()


def pair_similarity(first: Path, second: Path) -> float:
    """Normalised correlation of two images at 32x32 greyscale, between -1 and 1.

    The difference hash is deliberately coarse: at 8x8, two unrelated road scenes often
    land within a few bits of each other, because most of a road photo is road. So a hash
    match is only a candidate, and this is the second opinion - two frames of the same
    scene correlate above 0.98 even after a small camera move, two different streets do
    not. Without this step the gate would reject a dataset for looking alike.
    """
    def grey(path: Path) -> np.ndarray:
        with Image.open(path) as handle:
            return np.asarray(handle.convert("L").resize((32, 32), Image.BILINEAR), dtype=np.float32)

    a, b = grey(first), grey(second)
    a = (a - a.mean()) / (a.std() + 1e-6)
    b = (b - b.mean()) / (b.std() + 1e-6)
    return float((a * b).mean())


def source_group(stem: str) -> str:
    """The family an image belongs to, from its name.

    ``IMG_3998-1-_MOV_00123_jpg`` becomes ``IMG_3998-1-_MOV`` and ``Egypt_00001_jpg``
    becomes ``Egypt``: the trailing frame number and the ``_jpg`` Roboflow adds are
    dropped. This is a naming heuristic, and the report says so; it is used only to
    explain a duplicate cluster, never to decide a verdict.
    """
    return re.sub(r"(_jpg)?(_\d+)?$", "", stem) or stem


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def cluster_hashes(items: list[dict], threshold: int) -> list[list[int]]:
    """Group image indexes whose hashes are within ``threshold`` bits of each other.

    Union-find over all pairs. A few thousand images is about a million integer
    comparisons, which is a second's work and keeps the rule exact rather than
    approximate like a banded hash index would be.
    """
    parent = list(range(len(items)))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            if hamming(items[i]["hash"], items[j]["hash"]) <= threshold:
                a, b = find(i), find(j)
                if a != b:
                    parent[b] = a

    groups: dict[int, list[int]] = defaultdict(list)
    for index in range(len(items)):
        groups[find(index)].append(index)
    return [members for members in groups.values() if len(members) > 1]


def check_duplicates(dataset: dict, thresholds: dict) -> dict:
    """Exact and near duplicates, within a split and across splits.

    Exact duplicates are a defect wherever they are: the same file twice inflates counts
    and can put one picture on both sides of a split. Near duplicates are expected in
    video data - consecutive frames of one drive look alike - so within a split they are
    reported as a burst, and only a near duplicate *across* splits is treated as
    leakage, because that is a frame the model saw in training being scored in test.
    """
    items = []
    for name, split in dataset["splits"].items():
        for image in split["images"]:
            items.append({"split": name, "path": image, "name": image.name,
                          "group": source_group(image.stem), "hash": difference_hash(image)})

    by_hash: dict[int, list[dict]] = defaultdict(list)
    for item in items:
        by_hash[item["hash"]].append(item)
    # Three different things look the same to a coarse hash: the same bytes twice, the same
    # picture saved twice, and two frames of one stationary camera. The first two are
    # duplicates; the third is not, and calling it one would throw away a real test frame.
    # So an identical hash is a candidate, and the 32x32 correlation decides which it is.
    exact_groups, visual_groups = [], []
    same_scene_pairs = 0
    for group in by_hash.values():
        if len(group) < 2:
            continue
        digests: dict[str, list[dict]] = defaultdict(list)
        for item in group:
            item["sha256"] = sha256_of(item["path"])
            digests[item["sha256"]].append(item)
        for same in digests.values():
            if len(same) > 1:
                exact_groups.append(same)
        if len(digests) > 1:
            # One representative per distinct file, then confirm every pair of them.
            representatives = [items[0] for items in digests.values()]
            confirmed = []
            for i in range(len(representatives)):
                for j in range(i + 1, len(representatives)):
                    a, b = representatives[i], representatives[j]
                    if pair_similarity(a["path"], b["path"]) >= thresholds["near_duplicate_similarity"]:
                        confirmed.extend([a, b])
                    else:
                        same_scene_pairs += 1
            if confirmed:
                seen, unique = set(), []
                for item in confirmed:
                    if item["name"] not in seen:
                        seen.add(item["name"])
                        unique.append(item)
                if len(unique) > 1:
                    visual_groups.append(unique)

    clusters = cluster_hashes(items, thresholds["near_duplicate_hamming"])
    cross_split_pairs = []
    within_split_pairs = Counter()
    hash_only_pairs = 0
    for members in clusters:
        # Only pairs within the hash threshold are evidence; the rest are members of the
        # same chain (A near B, B near C) and are reported as a cluster, not as pairs.
        for i in range(len(members)):
            for j in range(i + 1, len(members)):
                a, b = items[members[i]], items[members[j]]
                bits = hamming(a["hash"], b["hash"])
                if bits == 0:
                    continue  # counted as an exact duplicate instead
                if bits > thresholds["near_duplicate_hamming"]:
                    continue
                if pair_similarity(a["path"], b["path"]) < thresholds["near_duplicate_similarity"]:
                    hash_only_pairs += 1
                    continue
                if a["split"] != b["split"]:
                    cross_split_pairs.append({"a": f'{a["split"]}/{a["name"]}', "b": f'{b["split"]}/{b["name"]}',
                                              "bits": bits, "groups": [a["group"], b["group"]]})
                else:
                    within_split_pairs[a["split"]] += 1

    in_cluster = {index for members in clusters for index in members}
    findings = []
    exact_pairs = sum(len(group) * (len(group) - 1) // 2 for group in exact_groups)
    visual_pairs = sum(len(group) * (len(group) - 1) // 2 for group in visual_groups)
    if exact_pairs > thresholds["max_exact_duplicate_pairs"]:
        examples = [{"name": group[0]["name"], "copies": [f'{item["split"]}/{item["name"]}' for item in group]}
                    for group in exact_groups[:5]]
        findings.append(
            _finding("duplicates", "reject",
                     f"{_count(exact_pairs, 'pair')} of byte-identical images ({_count(len(exact_groups), 'group')}); the same file twice "
                     f"inflates every count and can straddle a split", {"examples": examples})
        )
    if visual_pairs:
        examples = [{"name": group[0]["name"], "copies": [f'{item["split"]}/{item["name"]}' for item in group],
                     "splits": sorted({item["split"] for item in group})} for group in visual_groups[:5]]
        straddles = [group for group in visual_groups if len({item["split"] for item in group}) > 1]
        findings.append(
            _finding("duplicates", "reject" if straddles else "warn",
                     f"{_count(visual_pairs, 'pair')} of images that are the same picture saved twice (identical hash, different "
                     f"bytes, {_count(len(visual_groups), 'group')}); one of each pair should be dropped, and "
                     f"{len(straddles)} of the groups straddle a split", {"examples": examples})
        )
    if len(cross_split_pairs) > thresholds["max_cross_split_near_duplicates"]:
        findings.append(
            _finding("duplicates", "reject",
                     f"{_count(len(cross_split_pairs), 'near-duplicate pair')} across splits (hash match confirmed by 32x32 "
                     f"correlation): a frame the model trained on is being scored in another split",
                     {"examples": cross_split_pairs[:5]})
        )
    for name, pairs in within_split_pairs.items():
        rows = len(dataset["splits"][name]["images"])
        share = pairs / rows if rows else 0.0
        if share > thresholds["max_within_split_near_duplicate_share"]:
            findings.append(
                _finding("duplicates", "warn",
                         f"split '{name}' has {_count(pairs, 'near-duplicate pair')} ({share:.0%} of its images); expected for "
                         f"video frames, but it means the split's effective size is smaller than its image count",
                         {"split": name, "pairs": pairs})
            )

    return {
        "images": len(items),
        "exact_duplicate_groups": len(exact_groups),
        "exact_duplicate_pairs": exact_pairs,
        "visually_identical_groups": len(visual_groups),
        "visually_identical_pairs": visual_pairs,
        "exact_examples": [
            {"name": group[0]["name"], "copies": [f'{item["split"]}/{item["name"]}' for item in group]}
            for group in exact_groups[:10]
        ],
        "visually_identical_examples": [
            {"name": group[0]["name"], "copies": [f'{item["split"]}/{item["name"]}' for item in group],
             "splits": sorted({item["split"] for item in group})}
            for group in visual_groups[:10]
        ],
        "near_duplicate_clusters": len(clusters),
        "largest_cluster": max((len(members) for members in clusters), default=0),
        "images_in_a_cluster": len(in_cluster),
        "images_in_a_cluster_share": round(len(in_cluster) / len(items), 4) if items else 0.0,
        "within_split_near_pairs": dict(within_split_pairs),
        "cross_split_near_pairs": len(cross_split_pairs),
        "hash_only_pairs": hash_only_pairs,
        "same_scene_pairs": same_scene_pairs,
        "cross_split_examples": cross_split_pairs[:10],
        "cluster_composition": _cluster_composition(items, clusters),
        "findings": findings,
    }


def _cluster_composition(items: list[dict], clusters: list[list[int]]) -> list[dict]:
    """The largest clusters, with the families and splits their members come from."""
    out = []
    for members in sorted(clusters, key=len, reverse=True)[:5]:
        groups = Counter(items[index]["group"] for index in members)
        splits = Counter(items[index]["split"] for index in members)
        out.append({
            "size": len(members),
            "families": dict(groups.most_common(3)),
            "splits": dict(splits),
            "example": items[members[0]]["name"],
        })
    return out


def check_labels(dataset: dict, boxes: dict, thresholds: dict) -> dict:
    """Label geometry and pairing: what a machine can check without looking at a photo."""
    invalid = []
    out_of_range = []
    duplicate_boxes = []
    whole_image_boxes = []
    crowded = []
    missing_labels = 0
    orphan_labels = 0
    empty_labels = 0
    total_boxes = 0
    box_sides = []

    for name, rows in boxes.items():
        split = dataset["splits"][name]
        for row in rows:
            valid = [box for box in row["boxes"] if "cls" in box]
            total_boxes += len(valid)
            for box in row["boxes"]:
                if "error" in box:
                    invalid.append({"split": name, "image": row["image"].name, "why": box["error"]})
                    continue
                if not (0 <= box["cls"] < len(dataset["names"]) or box["cls"] < len(MODEL_CLASSES)):
                    out_of_range.append({"split": name, "image": row["image"].name,
                                         "cls": box["cls"], "names": dataset["names"]})
                if box["w"] <= 0 or box["h"] <= 0:
                    invalid.append({"split": name, "image": row["image"].name,
                                    "why": f'zero or negative size {box["w"]}x{box["h"]}'})
                    continue
                if min(box["w"], box["h"]) < thresholds["min_box_side"]:
                    invalid.append({"split": name, "image": row["image"].name,
                                    "why": f'box side {min(box["w"], box["h"]):.4f} under {thresholds["min_box_side"]}'})
                left, right = box["cx"] - box["w"] / 2, box["cx"] + box["w"] / 2
                top, bottom = box["cy"] - box["h"] / 2, box["cy"] + box["h"] / 2
                if left < -0.001 or top < -0.001 or right > 1.001 or bottom > 1.001:
                    invalid.append({"split": name, "image": row["image"].name,
                                    "why": f'box outside the image ({left:.3f}, {top:.3f}, {right:.3f}, {bottom:.3f})'})
                box_sides.append(min(box["w"], box["h"]))
                if box["w"] * box["h"] > thresholds["max_whole_image_box_share"]:
                    whole_image_boxes.append({"split": name, "image": row["image"].name,
                                              "share": round(box["w"] * box["h"], 3)})
            for i in range(len(valid)):
                for j in range(i + 1, len(valid)):
                    if valid[i]["cls"] == valid[j]["cls"] and _iou(valid[i], valid[j]) > thresholds["duplicate_box_iou"]:
                        duplicate_boxes.append({"split": name, "image": row["image"].name,
                                                "lines": [valid[i]["line"], valid[j]["line"]]})
            if len(valid) > thresholds["max_boxes_per_image"]:
                crowded.append({"split": name, "image": row["image"].name, "boxes": len(valid)})
            if row["label"].is_file() and not valid:
                empty_labels += 1
            if not row["label"].is_file():
                missing_labels += 1
        label_stems = {path.stem for path in split["labels"].glob("*.txt")} if split["labels"].is_dir() else set()
        image_stems = {image.stem for image in split["images"]}
        orphan_labels += len(label_stems - image_stems)

    total_images = sum(len(rows) for rows in boxes.values())
    missing_share = missing_labels / total_images if total_images else 0.0
    orphan_share = orphan_labels / total_images if total_images else 0.0

    findings = []
    if invalid:
        findings.append(
            _finding("labels", "reject",
                     f"{_count(len(invalid), 'invalid box', 'invalid boxes')} (outside the image, zero size, too thin, or unparseable); a "
                     f"trainer either drops these silently or learns a wrong box", {"examples": invalid[:10]})
        )
    if out_of_range:
        findings.append(
            _finding("labels", "reject",
                     f"{_count(len(out_of_range), 'box uses a class id', 'boxes use class ids')} outside this dataset's class list "
                     f"({dataset['names']})", {"examples": out_of_range[:10]})
        )
    if missing_share > thresholds["max_missing_label_share"]:
        findings.append(
            _finding("labels", "reject",
                     f"{_count(missing_labels, 'image')} ({missing_share:.1%}) {'has' if missing_labels == 1 else 'have'} no label file at all; a trainer treats "
                     f"them as background, which teaches the model that real damage is not damage",
                     {"count": missing_labels})
        )
    if orphan_share > thresholds["max_orphan_label_share"]:
        findings.append(
            _finding("labels", "warn",
                     f"{_count(orphan_labels, 'label file')} have no matching image", {"count": orphan_labels})
        )
    if duplicate_boxes:
        findings.append(
            _finding("labels", "warn",
                     f"{_count(len(duplicate_boxes), 'pair')} of boxes in the same image with the same class and over "
                     f"{thresholds['duplicate_box_iou']:.0%} overlap; usually one annotation made twice",
                     {"examples": duplicate_boxes[:10]})
        )
    if whole_image_boxes:
        findings.append(
            _finding("labels", "warn",
                     f"{_count(len(whole_image_boxes), 'box covers', 'boxes cover')} more than {thresholds['max_whole_image_box_share']:.0%} "
                     f"of their image, which is usually a label on the whole scene rather than on a defect",
                     {"examples": whole_image_boxes[:10]})
        )
    if crowded:
        findings.append(
            _finding("labels", "warn", f"{_count(len(crowded), 'image carries', 'images carry')} more than {thresholds['max_boxes_per_image']} boxes",
                     {"examples": crowded[:10]})
        )

    return {
        "images": total_images,
        "boxes": total_boxes,
        "invalid_boxes": len(invalid),
        "invalid_examples": invalid[:20],
        "class_out_of_range": len(out_of_range),
        "duplicate_box_pairs": len(duplicate_boxes),
        "whole_image_boxes": len(whole_image_boxes),
        "crowded_images": len(crowded),
        "images_missing_a_label_file": missing_labels,
        "label_files_without_an_image": orphan_labels,
        "empty_label_files": empty_labels,
        "box_side": {
            "min": round(min(box_sides), 4) if box_sides else None,
            "median": round(float(np.median(box_sides)), 4) if box_sides else None,
            "max": round(max(box_sides), 4) if box_sides else None,
        },
        "findings": findings,
    }


def _iou(first: dict, second: dict) -> float:
    ax1, ay1 = first["cx"] - first["w"] / 2, first["cy"] - first["h"] / 2
    ax2, ay2 = first["cx"] + first["w"] / 2, first["cy"] + first["h"] / 2
    bx1, by1 = second["cx"] - second["w"] / 2, second["cy"] - second["h"] / 2
    bx2, by2 = second["cx"] + second["w"] / 2, second["cy"] + second["h"] / 2
    inter_w = max(0.0, min(ax2, bx2) - max(ax1, bx1))
    inter_h = max(0.0, min(ay2, by2) - max(ay1, by1))
    inter = inter_w * inter_h
    union = first["w"] * first["h"] + second["w"] * second["h"] - inter
    return inter / union if union > 0 else 0.0


def parse_mapping(text: str | None) -> dict[str, list[str]]:
    """Read ``Crack=D00,Pothole=D40`` or ``Crack=D00+D10+D20`` into model classes."""
    if not text:
        return {}
    mapping: dict[str, list[str]] = {}
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        if "=" not in part:
            raise SystemExit(f"Mapping item {part!r} is not NAME=CLASS")
        source, targets = part.split("=", 1)
        mapping[source.strip()] = [item.strip() for item in targets.split("+") if item.strip()]
    return mapping


def check_class_mapping(dataset: dict, balance: dict, mapping: dict[str, list[str]], thresholds: dict) -> dict:
    """How this dataset's classes line up with the model's four, and what that costs.

    Two different problems live here. A model class with no ground truth in the dataset
    cannot be measured by it at all. A source class that maps onto more than one model
    class (a generic ``Crack`` covering D00, D10 and D20) makes a prediction of any of
    those three count as a hit, which inflates recall for all three unless the union rule
    is stated wherever the number appears.
    """
    names = dataset["names"]
    if mapping and not (set(mapping) & set(names)):
        raise SystemExit(
            f"The mapping names {sorted(mapping)} appear nowhere in this dataset's class list {names}. "
            f"Either the dataset is already in model classes and needs no mapping, or the names are misspelt."
        )
    effective = mapping or {name: [name] for name in names}
    covered: dict[str, int] = {cls: 0 for cls in MODEL_CLASSES}
    source_counts = {}
    ambiguous = []
    for index, name in enumerate(names):
        count = balance["totals"].get(name, 0)
        source_counts[name] = count
        targets = effective.get(name, [name])
        for target in targets:
            if target in covered:
                covered[target] += count
        if len(targets) > 1:
            ambiguous.append({"source_class": name, "model_classes": targets, "instances": count})

    unmapped = [name for name in names if name not in effective]
    unsupported = [cls for cls, count in covered.items() if count == 0]
    union_instances = sum(item["instances"] for item in ambiguous)

    findings = []
    if unsupported:
        findings.append(
            _finding("class_mapping", "warn",
                     f"{', '.join(unsupported)} have no ground truth here; any number reported for them from this "
                     f"dataset is unsupported, and the report must say which classes it covers",
                     {"classes": unsupported})
        )
    if ambiguous:
        findings.append(
            _finding("class_mapping", "warn",
                     f"{_count(union_instances, 'instance')} come from a source class that maps to more than one model class "
                     f"({', '.join(item['source_class'] + '->' + '/'.join(item['model_classes']) for item in ambiguous)}); "
                     f"a prediction of any of those classes counts as a hit, so the union rule has to be stated "
                     f"beside every number", {"ambiguous": ambiguous})
        )
    if unmapped:
        findings.append(
            _finding("class_mapping", "warn", f"source classes with no mapping: {', '.join(unmapped)}",
                     {"classes": unmapped})
        )

    return {
        "dataset_classes": names,
        "mapping": effective,
        "source_instances": source_counts,
        "model_class_coverage": covered,
        "classes_without_ground_truth": unsupported,
        "ambiguous_sources": ambiguous,
        "union_rule_instances": union_instances,
        "union_rule_share": round(union_instances / max(1, sum(source_counts.values())), 4),
        "findings": findings,
    }


def human_sample(dataset: dict, boxes: dict, size: int, seed: int) -> list[dict]:
    """A fixed, seeded sample of images for the check a machine cannot do.

    Chosen by sorting every image path and taking an even spread, so the same dataset
    always yields the same sample and two people can look at the same images.
    """
    pool = sorted(
        ((name, row) for name, rows in boxes.items() for row in rows if any("cls" in box for box in row["boxes"])),
        key=lambda item: (item[0], item[1]["image"].name),
    )
    if not pool:
        return []
    if size >= len(pool):
        chosen = pool
    else:
        step = len(pool) / size
        chosen = [pool[min(int(index * step), len(pool) - 1)] for index in range(size)]
    out = []
    for split, row in chosen:
        labels = sorted({label_name(dataset["names"], box["cls"]) for box in row["boxes"] if "cls" in box})
        out.append({
            "split": split,
            "image": row["image"].name,
            "path": str(row["image"]),
            "boxes": len([box for box in row["boxes"] if "cls" in box]),
            "classes": labels,
        })
    return out


def draw_sheet(sample: list[dict], boxes: dict, out_path: Path, columns: int = 4, cell: int = 260) -> Path | None:
    """Draw the sampled images with their boxes, so the human check is a look, not a hunt."""
    if not sample:
        return None
    by_name = {}
    for name, rows in boxes.items():
        for row in rows:
            by_name[(name, row["image"].name)] = row
    rows_count = math.ceil(len(sample) / columns)
    sheet = Image.new("RGB", (columns * cell, rows_count * (cell + 18)), (20, 20, 20))
    draw = ImageDraw.Draw(sheet)
    for index, item in enumerate(sample):
        row = by_name.get((item["split"], item["image"]))
        if row is None:
            continue
        with Image.open(row["image"]) as handle:
            picture = handle.convert("RGB")
        width, height = picture.size
        picture = picture.resize((cell, cell))
        cell_draw = ImageDraw.Draw(picture)
        for box in row["boxes"]:
            if "cls" not in box:
                continue
            left = (box["cx"] - box["w"] / 2) * cell
            top = (box["cy"] - box["h"] / 2) * cell
            right = (box["cx"] + box["w"] / 2) * cell
            bottom = (box["cy"] + box["h"] / 2) * cell
            cell_draw.rectangle([left, top, right, bottom], outline=(255, 60, 60), width=3)
        column, line = index % columns, index // columns
        sheet.paste(picture, (column * cell, line * (cell + 18)))
        draw.text((column * cell + 4, line * (cell + 18) + cell + 3), f'{item["image"][:34]}', fill=(230, 230, 230))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path, quality=88)
    return out_path


# -- the gate ---------------------------------------------------------------


def run_gate(root: Path, thresholds: dict | None = None, mapping: str | None = None,
             sample_size: int = 24, seed: int = 0, sheet_path: Path | None = None) -> dict:
    """Run every check and return the report as a dictionary."""
    floors = dict(THRESHOLDS)
    if thresholds:
        floors.update(thresholds)
    dataset = load_dataset(root)
    boxes = dataset_boxes(dataset)

    balance = check_class_balance(dataset, boxes, floors)
    resolution = check_resolution(dataset, floors)
    duplicates = check_duplicates(dataset, floors)
    labels = check_labels(dataset, boxes, floors)
    class_mapping = check_class_mapping(dataset, balance, parse_mapping(mapping), floors)
    sample = human_sample(dataset, boxes, sample_size, seed)

    findings = balance["findings"] + resolution["findings"] + duplicates["findings"] + labels["findings"] + class_mapping["findings"]
    severity = "pass"
    for finding in findings:
        if SEVERITY_ORDER[finding["severity"]] > SEVERITY_ORDER[severity]:
            severity = finding["severity"]

    report = {
        "dataset": dataset["root"],
        "verdict": severity,
        "thresholds": floors,
        "totals": {
            "splits": {name: len(split["images"]) for name, split in dataset["splits"].items()},
            "images": sum(len(split["images"]) for split in dataset["splits"].values()),
            "boxes": labels["boxes"],
            "instances_per_class": balance["totals"],
            "class_imbalance_ratio": balance["imbalance_ratio"],
        },
        "checks": {
            "class_balance": {key: value for key, value in balance.items() if key != "findings"},
            "resolution": {key: value for key, value in resolution.items() if key != "findings"},
            "duplicates": {key: value for key, value in duplicates.items() if key != "findings"},
            "labels": {key: value for key, value in labels.items() if key != "findings"},
            "class_mapping": {key: value for key, value in class_mapping.items() if key != "findings"},
        },
        "findings": findings,
        "rejected": [finding["message"] for finding in findings if finding["severity"] == "reject"],
        "human_sample": sample,
        "human_sample_note": (
            "Nothing above judges whether a box sits on real damage. Look at these images: each is listed with its "
            "box count, and the contact sheet draws the boxes. This step is owed, not done."
        ),
    }
    if sheet_path is not None:
        written = draw_sheet(sample, boxes, Path(sheet_path))
        report["contact_sheet"] = str(written) if written else None
    return report


def write_markdown(report: dict, path: Path) -> Path:
    """Write the report as Markdown: the numbers first, then what would be rejected."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Dataset quality gate",
        "",
        f"Dataset: `{report['dataset']}`  ",
        f"Verdict: **{report['verdict']}**  ",
        f"Images: {report['totals']['images']} in {len(report['totals']['splits'])} splits "
        f"({', '.join(f'{name} {count}' for name, count in report['totals']['splits'].items())}), "
        f"{report['totals']['boxes']} boxes.",
        "",
        "The floors applied are this project's own, not a standard: see `docs/ACADEMIC.md` limitation 12.",
        "",
        "## What the numbers are",
        "",
        "| Class | Instances |",
        "| --- | --- |",
    ]
    for name, count in report["totals"]["instances_per_class"].items():
        lines.append(f"| {name} | {count} |")
    imbalance = report["totals"]["class_imbalance_ratio"]
    lines += [
        "",
        f"Class imbalance (majority / minority): {imbalance if imbalance is not None else 'not applicable'}",
        "",
        "| Split | Images | Instances | Empty label files |",
        "| --- | --- | --- | --- |",
    ]
    for name, info in report["checks"]["class_balance"]["per_split"].items():
        lines.append(f"| {name} | {info['images']} | {info['total_instances']} | {info['empty_label_images']} |")

    resolution = report["checks"]["resolution"]
    lines += [
        "",
        f"Short side: min {resolution['short_side']['min']} px, median {resolution['short_side']['median']} px, "
        f"max {resolution['short_side']['max']} px. "
        f"{resolution['short_side']['below_floor']} images "
        f"({resolution['short_side']['share_below_floor']:.1%}) below {report['thresholds']['min_short_side']} px. "
        f"{resolution['distinct_size_count']} distinct sizes.",
        "",
        "## Duplicates",
        "",
        f"- exact duplicate groups: {report['checks']['duplicates']['exact_duplicate_groups']} "
        f"({report['checks']['duplicates']['exact_duplicate_pairs']} pairs)",
        f"- near-duplicate clusters: {report['checks']['duplicates']['near_duplicate_clusters']}, "
        f"largest {report['checks']['duplicates']['largest_cluster']} images, "
        f"{report['checks']['duplicates']['images_in_a_cluster']} images "
        f"({report['checks']['duplicates']['images_in_a_cluster_share']:.0%}) in some cluster",
        f"- near-duplicate pairs across splits: {report['checks']['duplicates']['cross_split_near_pairs']}",
        "",
        "## Labels",
        "",
        f"- invalid boxes: {report['checks']['labels']['invalid_boxes']}",
        f"- class ids outside the list: {report['checks']['labels']['class_out_of_range']}",
        f"- duplicate box pairs: {report['checks']['labels']['duplicate_box_pairs']}",
        f"- images without a label file: {report['checks']['labels']['images_missing_a_label_file']}",
        f"- label files without an image: {report['checks']['labels']['label_files_without_an_image']}",
        f"- box side, as a fraction of the image: min {report['checks']['labels']['box_side']['min']}, "
        f"median {report['checks']['labels']['box_side']['median']}",
        "",
        "## Classes",
        "",
        "| Model class | Instances available |",
        "| --- | --- |",
    ]
    for name, count in report["checks"]["class_mapping"]["model_class_coverage"].items():
        lines.append(f"| {name} | {count} |")
    lines += [
        "",
        f"Classes with no ground truth here: "
        f"{', '.join(report['checks']['class_mapping']['classes_without_ground_truth']) or 'none'}. "
        f"Union-rule instances: {report['checks']['class_mapping']['union_rule_instances']} "
        f"({report['checks']['class_mapping']['union_rule_share']:.0%}).",
        "",
        "## Findings",
        "",
    ]
    if not report["findings"]:
        lines.append("None: every check passed.")
    for finding in report["findings"]:
        lines.append(f"- **{finding['severity']}** ({finding['check']}): {finding['message']}")
    lines += ["", "## What the gate would reject", ""]
    if report["rejected"]:
        for message in report["rejected"]:
            lines.append(f"- {message}")
    else:
        lines.append("Nothing: no check reached a reject.")
    lines += ["", "## The check a machine cannot do", "", report["human_sample_note"], "",
              "| Split | Image | Boxes | Classes |", "| --- | --- | --- | --- |"]
    for item in report["human_sample"]:
        lines.append(f"| {item['split']} | `{item['image']}` | {item['boxes']} | {', '.join(item['classes'])} |")
    if report.get("contact_sheet"):
        lines += ["", f"Contact sheet with the boxes drawn: `{report['contact_sheet']}`"]
    path.write_text("\n".join(lines) + "\n")
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Score a YOLO dataset and say what it would reject.")
    parser.add_argument("--dataset", required=True, help="Dataset root holding <split>/images and <split>/labels")
    parser.add_argument("--out", default=None, help="Folder for report.json and report.md")
    parser.add_argument("--json", default=None, help="Path for the JSON report")
    parser.add_argument("--markdown", default=None, help="Path for the Markdown report")
    parser.add_argument("--sheet", default=None, help="Path for the contact sheet image")
    parser.add_argument("--mapping", default=None, help='Source-to-model classes, e.g. "Crack=D00,Pothole=D40"')
    parser.add_argument("--sample", type=int, default=24, help="How many images the human sample lists")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--print", action="store_true", help="Print the report summary to stdout")
    args = parser.parse_args(argv)

    out = Path(args.out) if args.out else None
    json_path = Path(args.json) if args.json else (out / "report.json" if out else None)
    markdown_path = Path(args.markdown) if args.markdown else (out / "report.md" if out else None)
    sheet_path = Path(args.sheet) if args.sheet else (out / "contact_sheet.jpg" if out else None)

    report = run_gate(args.dataset, mapping=args.mapping, sample_size=args.sample,
                      seed=args.seed, sheet_path=sheet_path)
    if json_path:
        json_path.parent.mkdir(parents=True, exist_ok=True)
        json_path.write_text(json.dumps(report, indent=2) + "\n")
    if markdown_path:
        write_markdown(report, markdown_path)

    if args.print or not (json_path or markdown_path):
        totals = report["totals"]
        print(f"dataset: {report['dataset']}")
        print(f"verdict: {report['verdict']}")
        print(f"images: {totals['images']}, boxes: {totals['boxes']}, "
              f"instances: {totals['instances_per_class']}")
        for finding in report["findings"]:
            print(f"  {finding['severity']:6s} {finding['check']:14s} {finding['message']}")
        if report["rejected"]:
            print("the gate would reject this dataset:")
            for message in report["rejected"]:
                print(f"  - {message}")
    return 1 if report["verdict"] == "reject" else 0


if __name__ == "__main__":
    raise SystemExit(main())

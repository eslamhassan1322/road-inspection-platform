"""Measure how much the test split overlaps the training split.

RDD2022 was built by extracting frames from continuous road video, so many
images show the same patch of road a fraction of a second apart. If those
near-duplicates land on both sides of a random split, the test score measures
scenes the model has already seen. This script puts a number on how often that
happens, using the images themselves.

What it computes, per country:

* for every test image, the smallest Hamming distance between its 64-bit dHash
  and the dHash of any training image of the same country;
* the same for validation;
* the same for training images against the rest of training, which is the
  control. Without the control a high rate could just mean the hash is a loose
  similarity measure. With it, the comparison means something: if test images
  find near-duplicates in training at the rate training images find them inside
  training, the split is a random slice of one redundant pool.

Usage:

    python eval/split_leakage.py --raw-dir data/raw/RDD2022
    python eval/split_leakage.py --raw-dir data/raw/RDD2022 --json /tmp/leak.json
    python eval/split_leakage.py --raw-dir data/raw/RDD2022 --grouped

The split is rebuilt with the repository's own functions and the same seed, so
the numbers belong to the same split the model was trained on.

Reading the output: "at <=N" is the share of images whose nearest neighbour is
within N of 64 bits. Identical hash is N=0. Byte-identical files are counted
separately, because a hash collision and a duplicated file are different
things.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from data.split_dataset import split_by_country  # noqa: E402
from data.verify_rdd2022 import collect_pairs  # noqa: E402

THRESHOLDS = (0, 2, 5, 10, 15)


def collect_records(raw_dir: Path) -> list[dict]:
    """Pair images with annotations, tolerating the nested RDD2022 layout.

    The published archives unpack as ``<Country>/<Country>/train/images``, and
    the repository's collector expects ``<Country>/train/images``. Rather than
    make the reader rearrange 13 GB, we retry one level deeper when the first
    pass finds nothing. The order is the same either way, so the split is the
    same split.
    """
    records = collect_pairs(raw_dir)
    if records:
        return records

    from data.verify_rdd2022 import IMAGE_SUFFIXES, SPLIT_DIR_NAMES, _xml_candidates

    found: list[dict] = []
    for country_dir in sorted(p for p in raw_dir.iterdir() if p.is_dir()):
        inner = [p for p in country_dir.iterdir() if p.is_dir()]
        nested = [p for p in inner if p.name == country_dir.name]
        base = nested[0] if nested else country_dir
        split_dirs = [p for p in base.iterdir() if p.is_dir() and p.name.lower() in SPLIT_DIR_NAMES]
        candidates = [(p.name.lower(), p) for p in split_dirs] or [("train", base)]
        for split_name, split_dir in sorted(candidates):
            image_dir = split_dir / "images"
            if not image_dir.is_dir():
                image_dir = split_dir
            if not image_dir.is_dir():
                continue
            for image_path in sorted(
                p for p in image_dir.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES
            ):
                xml_path = next(
                    (p for p in _xml_candidates(image_path, base, split_dir) if p.is_file()), None
                )
                found.append(
                    {"country": country_dir.name, "split": split_name, "image": image_path, "xml": xml_path}
                )
    return found


def dhash(path: Path) -> int:
    """64-bit difference hash of one image.

    Grayscale, 9 by 8 pixels, each pixel compared with its right-hand
    neighbour. Two crops of the same road produce almost the same bits.
    """
    from PIL import Image

    with Image.open(path) as handle:
        handle.draft("L", (64, 64))
        small = handle.convert("L").resize((9, 8), Image.BILINEAR)
    pixels = np.asarray(small, dtype=np.int16)
    bits = (pixels[:, 1:] > pixels[:, :-1]).flatten()
    value = 0
    for bit in bits:
        value = (value << 1) | int(bit)
    return value


def hamming_matrix(rows: np.ndarray, cols: np.ndarray, batch: int = 256) -> np.ndarray:
    """Hamming distance from every row hash to every column hash."""
    out = []
    for start in range(0, len(rows), batch):
        block = rows[start:start + batch]
        xor = np.bitwise_xor(block[:, None], cols[None, :])
        bits = np.unpackbits(xor.view(np.uint8).reshape(xor.shape + (8,)), axis=-1)
        out.append(bits.sum(axis=-1).astype(np.int16))
    if not out:
        return np.zeros((0, len(cols)), dtype=np.int16)
    return np.concatenate(out)


def nearest(rows: np.ndarray, cols: np.ndarray, exclude_self: bool = False) -> np.ndarray:
    """Smallest Hamming distance from each row to any column."""
    if len(rows) == 0 or len(cols) == 0:
        return np.array([], dtype=np.int16)
    distances = hamming_matrix(rows, cols)
    if exclude_self and len(rows) == len(cols) and np.array_equal(rows, cols):
        np.fill_diagonal(distances, 64)
    return distances.min(axis=1)


def summarise(values: np.ndarray) -> dict:
    if len(values) == 0:
        return {"n": 0}
    out = {"n": int(len(values)), "median": float(np.median(values))}
    for threshold in THRESHOLDS:
        out[f"le{threshold}"] = float((values <= threshold).mean())
    return out


def single_linkage(hashes: np.ndarray, threshold: int) -> list[list[int]]:
    """Group indices whose hashes are within ``threshold``, transitively."""
    parent = list(range(len(hashes)))

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    distances = hamming_matrix(hashes, hashes)
    for i, j in zip(*np.nonzero(np.triu(distances <= threshold, 1))):
        root_i, root_j = find(int(i)), find(int(j))
        if root_i != root_j:
            parent[root_j] = root_i
    groups = defaultdict(list)
    for index in range(len(hashes)):
        groups[find(index)].append(index)
    return list(groups.values())


def grouped_split(groups: list[list[int]], total: int, seed: int = 42):
    """Assign whole groups to train/val/test, keeping the 70/15/15 shape."""
    import random

    order = list(range(len(groups)))
    random.Random(seed).shuffle(order)
    order.sort(key=lambda index: len(groups[index]), reverse=True)
    target = {"train": 0.70 * total, "val": 0.15 * total, "test": 0.15 * total}
    filled = {part: 0 for part in target}
    assignment = {}
    for index in order:
        part = max(filled, key=lambda name: target[name] - filled[name])
        filled[part] += len(groups[index])
        assignment[index] = part
    return assignment, filled


def analyse(raw_dir: Path, val_fraction: float, test_fraction: float, seed: int) -> dict:
    records = collect_records(raw_dir)
    usable = [record for record in records if record["xml"] is not None]
    if not usable:
        raise SystemExit(f"No annotated images under {raw_dir}")

    split = split_by_country(usable, val_fraction=val_fraction, test_fraction=test_fraction, seed=seed)

    hashes: dict[str, list[tuple[str, Path]]] = {}
    for part, part_records in split.items():
        hashes[part] = [(record["country"], record["image"]) for record in part_records]

    cache: dict[Path, int] = {}
    per_country: dict[str, dict] = {}

    countries = sorted({country for part in hashes for country, _ in hashes[part]})
    for country in countries:
        buckets = {
            part: [path for name, path in hashes[part] if name == country]
            for part in ("train", "val", "test")
        }
        country_hashes = {}
        for part, paths in buckets.items():
            values = []
            for path in paths:
                if path not in cache:
                    cache[path] = dhash(path)
                values.append(cache[path])
            country_hashes[part] = np.array(values, dtype=np.uint64)
            print(f"  hashed {country} {part}: {len(values)}", flush=True)

        train = country_hashes["train"]
        entry = {"images": int(sum(len(v) for v in country_hashes.values()))}
        for part in ("test", "val"):
            entry[part] = summarise(nearest(country_hashes[part], train))
        entry["control"] = summarise(nearest(train, train, exclude_self=True))
        per_country[country] = entry

    pooled = {}
    for part in ("test", "val", "control"):
        counts = sum(entry[part]["n"] for entry in per_country.values())
        pooled[part] = {"n": counts}
        for key in ("median",) + tuple(f"le{t}" for t in THRESHOLDS):
            if counts:
                pooled[part][key] = sum(
                    entry[part].get(key, 0.0) * entry[part]["n"] for entry in per_country.values()
                ) / counts

    return {"per_country": per_country, "pooled": pooled, "split": {k: len(v) for k, v in split.items()}}


def grouped_report(raw_dir: Path, val_fraction: float, test_fraction: float, seed: int, threshold: int) -> dict:
    """What a grouped split would look like, per country."""
    records = collect_records(raw_dir)
    usable = [record for record in records if record["xml"] is not None]
    split = split_by_country(usable, val_fraction=val_fraction, test_fraction=test_fraction, seed=seed)
    by_country = defaultdict(list)
    for record in split["train"] + split["val"] + split["test"]:
        by_country[record["country"]].append(record)

    out = {}
    for country, country_records in sorted(by_country.items()):
        hashes = np.array([dhash(record["image"]) for record in country_records], dtype=np.uint64)
        groups = single_linkage(hashes, threshold)
        assignment, filled = grouped_split(groups, len(country_records))
        part_of = {}
        for index, group in enumerate(groups):
            for member in group:
                part_of[member] = assignment[index]
        train = np.array([hashes[i] for i in range(len(hashes)) if part_of[i] == "train"], dtype=np.uint64)
        test = np.array([hashes[i] for i in range(len(hashes)) if part_of[i] == "test"], dtype=np.uint64)
        leaking = 0
        if len(test) and len(train):
            leaking = int((hamming_matrix(test, train).min(axis=1) <= threshold).sum())
        out[country] = {
            "groups": len(groups),
            "largest_group": max((len(g) for g in groups), default=0),
            "singletons": sum(1 for g in groups if len(g) == 1),
            "split": {part: int(size) for part, size in filled.items()},
            "test_with_near_duplicate_in_train": leaking,
            "test_images": int(len(test)),
        }
    return out


def render(result: dict) -> str:
    lines = ["| Country | Images | Test images | Test median | Test at 0 | Test at <=2 | Test at <=5 | Test at <=10 | Control median | Control at <=2 | Control at <=5 | Control at <=10 |",
             "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for country, entry in result["per_country"].items():
        test, control = entry["test"], entry["control"]
        lines.append(
            f"| {country} | {entry['images']:,} | {test['n']:,} | {test.get('median', 0):.0f} | "
            f"{test.get('le0', 0) * 100:.1f}% | {test.get('le2', 0) * 100:.1f}% | "
            f"{test.get('le5', 0) * 100:.1f}% | {test.get('le10', 0) * 100:.1f}% | "
            f"{control.get('median', 0):.0f} | {control.get('le2', 0) * 100:.1f}% | "
            f"{control.get('le5', 0) * 100:.1f}% | {control.get('le10', 0) * 100:.1f}% |"
        )
    pooled = result["pooled"]
    lines.append("")
    for part in ("test", "control"):
        entry = pooled[part]
        if not entry.get("n"):
            continue
        lines.append(
            f"Pooled {part}: n={entry['n']:,}, identical hash {entry.get('le0', 0) * 100:.1f}%, "
            f"<=2 {entry.get('le2', 0) * 100:.1f}%, <=5 {entry.get('le5', 0) * 100:.1f}%, "
            f"<=10 {entry.get('le10', 0) * 100:.1f}%"
        )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw-dir", required=True, help="RDD2022 root, the folder holding the country folders")
    parser.add_argument("--val-fraction", type=float, default=0.15)
    parser.add_argument("--test-fraction", type=float, default=0.15)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--json", help="write the full result here")
    parser.add_argument("--grouped", action="store_true", help="also report what a grouped split would cost")
    parser.add_argument("--group-threshold", type=int, default=5)
    args = parser.parse_args()

    raw_dir = Path(args.raw_dir)
    print(f"Measuring near-duplicate overlap in {raw_dir} ...", flush=True)
    result = analyse(raw_dir, args.val_fraction, args.test_fraction, args.seed)
    print()
    print(render(result))

    if args.grouped:
        print()
        print(f"Grouped split at dHash <= {args.group_threshold}:")
        grouped = grouped_report(raw_dir, args.val_fraction, args.test_fraction, args.seed, args.group_threshold)
        for country, entry in grouped.items():
            print(
                f"  {country}: {entry['groups']} groups (largest {entry['largest_group']}, "
                f"{entry['singletons']} singletons), split "
                f"{entry['split'].get('train', 0)}/{entry['split'].get('val', 0)}/{entry['split'].get('test', 0)}, "
                f"{entry['test_with_near_duplicate_in_train']} of {entry['test_images']} test images leak"
            )
        result["grouped"] = grouped

    if args.json:
        Path(args.json).write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(f"\nWritten to {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Step 1 of the data pipeline: check the raw RDD2022 download before converting.

Why this step exists: conversion failures are quiet. A missing XML file, a box
with ``xmax < xmin``, or a typo in a class name does not crash the converter.
It just produces a label file with fewer boxes, and the first sign of trouble
is a model that never predicts potholes, weeks later. Verifying first turns
those problems into a printed list you can act on.

The verifier never modifies the download. It reads it and reports.

Run it from the repository root:

    python data/verify_rdd2022.py --raw-dir data/raw/RDD2022
"""

from __future__ import annotations

import argparse
import json
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

# Make ``import data.rdd_classes`` work when this file is run directly.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from data.rdd_classes import CLASS_CODES, normalise_code  # noqa: E402

IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png", ".bmp")
SPLIT_DIR_NAMES = ("train", "test", "val", "valid", "validation")


def find_dataset_root(raw_dir: Path) -> Path:
    """Descend into a single ``RDD2022``-style wrapper folder if there is one.

    Downloads unpack in more than one shape, for example
    ``RDD2022/RDD2022/<Country>/...`` or ``RDD2022/<Country>/...``. Instead of
    making the user remember which, we look for the folder that actually holds
    the country folders.
    """
    raw_dir = Path(raw_dir)
    if not raw_dir.is_dir():
        raise SystemExit(f"Raw dataset folder not found: {raw_dir}")

    children = [p for p in raw_dir.iterdir() if p.is_dir()]
    wrapped = [p for p in children if p.name.lower().startswith("rdd")]
    if len(children) == 1 and wrapped:
        return find_dataset_root(wrapped[0])
    return raw_dir


def _xml_candidates(image_path: Path, country_dir: Path, split_dir: Path) -> list[Path]:
    """Where an annotation for this image might live, most likely first."""
    stem = image_path.stem
    return [
        split_dir / "annotations" / "xmls" / f"{stem}.xml",
        split_dir / "annotations" / f"{stem}.xml",
        split_dir / "images" / f"{stem}.xml",
        split_dir / f"{stem}.xml",
        country_dir / "annotations" / "xmls" / f"{stem}.xml",
    ]


def collect_pairs(raw_dir: Path) -> list[dict]:
    """Walk the download and pair every image with its XML annotation.

    Returns a list of dicts with ``country``, ``split``, ``image`` and ``xml``.
    ``xml`` is None when no annotation was found; the record is still returned
    because the verifier has to report that.
    """
    root = find_dataset_root(raw_dir)
    records: list[dict] = []

    for country_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        # Two layouts exist: <Country>/<split>/images/*.jpg and a flat
        # <Country>/images/*.jpg. Both are handled; when there is no split
        # folder we label the images "train" and the later split step decides.
        sub_dirs = [p for p in country_dir.iterdir() if p.is_dir()]
        split_dirs = [p for p in sub_dirs if p.name.lower() in SPLIT_DIR_NAMES]

        if split_dirs:
            candidates = [(p.name.lower(), p) for p in split_dirs]
        else:
            candidates = [("train", country_dir)]

        for split_name, split_dir in candidates:
            image_dir = split_dir / "images"
            if not image_dir.is_dir():
                image_dir = split_dir
            images = sorted(
                p for p in image_dir.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES
            )
            for image_path in images:
                xml_path = next(
                    (p for p in _xml_candidates(image_path, country_dir, split_dir) if p.is_file()),
                    None,
                )
                records.append(
                    {
                        "country": country_dir.name,
                        "split": split_name,
                        "image": image_path,
                        "xml": xml_path,
                    }
                )
    return records


def parse_voc(xml_path: Path) -> dict:
    """Read one Pascal VOC file.

    Returns ``{"width": int, "height": int, "objects": [ {...}, ... ]}`` where
    each object carries the raw label text and the four corner coordinates.
    Raises ``ValueError`` with a readable message on a malformed file, because
    a corrupt XML is something a person has to look at, not something to hide.
    """
    try:
        tree = ET.parse(xml_path)
    except ET.ParseError as exc:
        raise ValueError(f"XML is not well formed ({exc})") from exc

    root = tree.getroot()
    size = root.find("size")
    width = int(float(size.findtext("width", "0"))) if size is not None else 0
    height = int(float(size.findtext("height", "0"))) if size is not None else 0

    objects = []
    for obj in root.findall("object"):
        box = obj.find("bndbox")
        if box is None:
            continue
        try:
            coords = {key: float(box.findtext(key)) for key in ("xmin", "ymin", "xmax", "ymax")}
        except (TypeError, ValueError):
            raise ValueError("a bounding box has a missing or non-numeric coordinate") from None
        objects.append({"label": (obj.findtext("name") or "").strip(), **coords})

    return {"width": width, "height": height, "objects": objects}


def verify(records: list[dict], check_images: bool = True) -> dict:
    """Run every check and return a summary plus a list of problems.

    The summary is what the conversion report is built from, so it counts the
    things a reader will ask about: how many images, how many boxes per class,
    and how many annotations were dropped and why.
    """
    issues: list[dict] = []
    class_counts: Counter = Counter()
    country_counts: Counter = Counter()
    split_counts: Counter = Counter()
    usable = 0
    total_boxes = 0

    for record in records:
        country_counts[record["country"]] += 1
        split_counts[record["split"]] += 1

        if record["xml"] is None:
            issues.append(
                {"kind": "missing_xml", "image": str(record["image"]), "detail": "no annotation file found"}
            )
            continue

        try:
            parsed = parse_voc(record["xml"])
        except ValueError as exc:
            issues.append({"kind": "bad_xml", "image": str(record["image"]), "detail": str(exc)})
            continue

        width, height = parsed["width"], parsed["height"]
        if width <= 0 or height <= 0:
            issues.append(
                {"kind": "bad_size", "image": str(record["image"]), "detail": f"XML size is {width}x{height}"}
            )
            continue

        if check_images:
            try:
                from PIL import Image

                with Image.open(record["image"]) as handle:
                    handle.verify()
            except Exception as exc:  # noqa: BLE001 - any failure means the image is unusable
                issues.append(
                    {"kind": "unreadable_image", "image": str(record["image"]), "detail": str(exc)}
                )
                continue

        usable += 1
        for obj in parsed["objects"]:
            code = normalise_code(obj["label"])
            if code is None:
                issues.append(
                    {
                        "kind": "unknown_class",
                        "image": str(record["image"]),
                        "detail": f"label {obj['label']!r} is not one of {', '.join(CLASS_CODES)}",
                    }
                )
                continue
            if obj["xmax"] <= obj["xmin"] or obj["ymax"] <= obj["ymin"]:
                issues.append(
                    {
                        "kind": "degenerate_box",
                        "image": str(record["image"]),
                        "detail": f"{code} box has zero or negative width or height",
                    }
                )
                continue
            class_counts[code] += 1
            total_boxes += 1

    return {
        "images_found": len(records),
        "images_usable": usable,
        "boxes_total": total_boxes,
        "boxes_per_class": {code: class_counts.get(code, 0) for code in CLASS_CODES},
        "images_per_country": dict(sorted(country_counts.items())),
        "images_per_split": dict(sorted(split_counts.items())),
        "issues": issues,
        "issue_counts": dict(Counter(item["kind"] for item in issues)),
    }


def print_summary(summary: dict, max_issues: int = 20) -> None:
    """Print the verification result the way a person reads it, not as JSON."""
    print(f"Images found       : {summary['images_found']}")
    print(f"Images usable      : {summary['images_usable']}")
    print(f"Bounding boxes     : {summary['boxes_total']}")
    print("Boxes per class    : " + ", ".join(f"{k}={v}" for k, v in summary["boxes_per_class"].items()))
    print("Images per country : " + ", ".join(f"{k}={v}" for k, v in summary["images_per_country"].items()))
    print("Images per split   : " + ", ".join(f"{k}={v}" for k, v in summary["images_per_split"].items()))

    if not summary["issues"]:
        print("\nNo problems found.")
        return

    print("\nProblems:")
    for kind, count in summary["issue_counts"].items():
        print(f"  {kind}: {count}")
    print("\nFirst few details:")
    for item in summary["issues"][:max_issues]:
        print(f"  [{item['kind']}] {item['image']}: {item['detail']}")
    if len(summary["issues"]) > max_issues:
        print(f"  ... and {len(summary['issues']) - max_issues} more (see the JSON output)")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Check a raw RDD2022 download before converting it.")
    parser.add_argument("--raw-dir", required=True, help="Folder holding the country folders, e.g. data/raw/RDD2022")
    parser.add_argument("--json-out", default=None, help="Optional path to write the full report as JSON")
    parser.add_argument("--no-image-check", action="store_true", help="Skip opening every image (faster, less thorough)")
    args = parser.parse_args(argv)

    records = collect_pairs(Path(args.raw_dir))
    if not records:
        print(f"No images found under {args.raw_dir}. Check the folder layout.", file=sys.stderr)
        return 1

    summary = verify(records, check_images=not args.no_image_check)
    print_summary(summary)

    if args.json_out:
        out = Path(args.json_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(summary, indent=2), encoding="utf-8")
        print(f"\nFull report written to {out}")

    # A non-zero exit code lets a shell script stop before training on bad data.
    return 0 if summary["images_usable"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

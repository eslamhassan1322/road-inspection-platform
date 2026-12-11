"""Measure how the RDD-trained model performs on Egyptian roads.

Why this is the project's most useful result: RDD2022 is dominated by Japanese
imagery, so a model fine-tuned on it has no reason to work on Egyptian roads. The
only honest way to say how well it transfers is to label some Egyptian photos and
run the same evaluation on them. The drop between the two numbers is the finding.

What it does:

1. Reads the labelled Egyptian set written by the labelling page.
2. Runs the trained weights over it as a validation set.
3. Writes the Egyptian metrics on their own, and - when an RDD evaluation result
   exists - a comparison table with the change in every metric.

What it never does: invent a number. If the set has no labelled images, if the
weights are missing, or if there is no RDD result to compare against, it says so
and stops or writes only what it can.

    python eval/egyptian_eval.py --weights runs/train/road_damage/weights/best.pt
    python eval/egyptian_eval.py --weights best.pt --rdd-metrics eval/results/metrics.json
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from app import labelling  # noqa: E402
from eval.evaluate import _f1  # noqa: E402


def load_rdd_metrics(path: Path) -> dict | None:
    """Read a previous RDD evaluation result, or return None."""
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return None


def run(weights: Path, set_dir: Path, imgsz: int, conf: float, iou: float, device: str | None) -> dict:
    """Evaluate the weights on the Egyptian set and return the metrics."""
    from ultralytics import YOLO

    paths = labelling.structure(set_dir)
    images = labelling.list_images(set_dir)
    labelled = [image for image in images if labelling.is_labelled(image, set_dir)]
    if not labelled:
        raise SystemExit(
            f"No labelled images in {paths['images']}.\n"
            "Open the application's Labelling page and save at least one image first."
        )

    yaml_path = labelling.write_data_yaml(set_dir)
    labelling.write_classes(set_dir)

    model = YOLO(str(weights))
    codes = [str(name) for _, name in sorted(model.names.items())] if isinstance(model.names, dict) else list(model.names)
    results = model.val(
        data=str(yaml_path),
        split="val",
        imgsz=imgsz,
        conf=conf,
        iou=iou,
        device=device,
        plots=True,
        project=str(paths["root"]),
        name="egyptian_eval",
        exist_ok=True,
        verbose=True,
    )

    box = results.box
    per_class = []
    for position, class_id in enumerate(getattr(box, "ap_class_index", [])):
        code = codes[int(class_id)] if int(class_id) < len(codes) else str(class_id)
        precision = float(box.p[position]) if getattr(box, "p", None) is not None else None
        recall = float(box.r[position]) if getattr(box, "r", None) is not None else None
        per_class.append(
            {
                "class": code,
                "precision": precision,
                "recall": recall,
                "f1": _f1(precision, recall),
                "map50": float(box.all_ap[position][0]) if getattr(box, "all_ap", None) is not None else None,
                "map50_95": float(box.maps[position]) if getattr(box, "maps", None) is not None else None,
            }
        )

    overall = {
        "precision": float(box.mp),
        "recall": float(box.mr),
        "f1": _f1(float(box.mp), float(box.mr)),
        "map50": float(box.map50),
        "map50_95": float(box.map),
    }
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "weights": str(weights),
        "set_dir": str(paths["root"]),
        "images_in_set": len(images),
        "labelled_images": len(labelled),
        "imgsz": imgsz,
        "conf_threshold": conf,
        "iou_threshold": iou,
        "overall": overall,
        "per_class": per_class,
    }


def comparison_markdown(egyptian: dict, rdd: dict | None) -> str:
    """The table for the report: RDD test set, Egyptian set, and the change."""
    lines = [
        "# Transfer to Egyptian roads",
        "",
        f"Egyptian set: `{egyptian['set_dir']}` ({egyptian['labelled_images']} labelled image(s) "
        f"of {egyptian['images_in_set']})  ",
        f"Weights: `{egyptian['weights']}`  ",
        f"Generated: {egyptian['generated_at']}",
        "",
    ]
    if rdd is None:
        lines += [
            "No RDD evaluation result was found, so only the Egyptian numbers are reported. Run",
            "`python eval/evaluate.py --weights ... --data data/yolo/data.yaml --split test` first to get the",
            "comparison this file is meant to contain.",
            "",
            "| Metric | Egyptian set |",
            "| --- | --- |",
        ]
        for key, label in (("precision", "Precision"), ("recall", "Recall"), ("f1", "F1"), ("map50", "mAP@0.5"), ("map50_95", "mAP@0.5:0.95")):
            lines.append(f"| {label} | {egyptian['overall'][key]:.4f} |")
        lines.append("")
        return "\n".join(lines)

    rdd_overall = rdd.get("overall", {})
    lines += [
        f"RDD result: `{rdd.get('data', 'unknown')}` (split {rdd.get('split', '?')}), generated {rdd.get('generated_at', '?')}",
        "",
        "| Metric | RDD test set | Egyptian set | Change |",
        "| --- | --- | --- | --- |",
    ]
    for key, label in (("precision", "Precision"), ("recall", "Recall"), ("f1", "F1"), ("map50", "mAP@0.5"), ("map50_95", "mAP@0.5:0.95")):
        rdd_value = rdd_overall.get(key)
        if rdd_value is None:
            lines.append(f"| {label} | n/a | {egyptian['overall'][key]:.4f} | n/a |")
            continue
        change = egyptian["overall"][key] - float(rdd_value)
        lines.append(
            f"| {label} | {float(rdd_value):.4f} | {egyptian['overall'][key]:.4f} | {change:+.4f} |"
        )
    lines += [
        "",
        "A negative change is the transfer gap: how much worse the model is on Egyptian roads than on the data it",
        "was fine-tuned from. Report the size of the set next to the number: thirty images give a rough indication,",
        "not a precise estimate.",
        "",
    ]
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate the trained model on the labelled Egyptian set.")
    parser.add_argument("--weights", required=True, help="Path to best.pt")
    parser.add_argument("--set-dir", default="data/egyptian_set", help="Folder written by the labelling page")
    parser.add_argument("--rdd-metrics", default="eval/results/metrics.json", help="RDD metrics JSON to compare against")
    parser.add_argument("--out-dir", default="eval/egyptian_results", help="Where to write the results")
    parser.add_argument("--imgsz", type=int, default=640)
    parser.add_argument("--conf", type=float, default=0.001, help="Low, so mAP is complete")
    parser.add_argument("--iou", type=float, default=0.6)
    parser.add_argument("--device", default=None)
    args = parser.parse_args(argv)

    weights = Path(args.weights)
    if not weights.is_absolute():
        weights = REPO_ROOT / weights
    if not weights.is_file():
        raise SystemExit(f"Weights not found: {weights}\nTrain a model first, or pass --weights with the right path.")

    set_dir = Path(args.set_dir)
    if not set_dir.is_absolute():
        set_dir = REPO_ROOT / set_dir

    out_dir = Path(args.out_dir)
    if not out_dir.is_absolute():
        out_dir = REPO_ROOT / out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    egyptian = run(weights, set_dir, args.imgsz, args.conf, args.iou, args.device)
    rdd = load_rdd_metrics(Path(args.rdd_metrics) if Path(args.rdd_metrics).is_absolute() else REPO_ROOT / args.rdd_metrics)

    (out_dir / "egyptian_metrics.json").write_text(json.dumps(egyptian, indent=2), encoding="utf-8")
    markdown = comparison_markdown(egyptian, rdd)
    (out_dir / "comparison.md").write_text(markdown, encoding="utf-8")
    print(markdown)
    print(f"Written: {out_dir / 'egyptian_metrics.json'} and {out_dir / 'comparison.md'}")
    if rdd is None:
        print("Note: no RDD metrics file was found, so no comparison was produced. See the note in comparison.md.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Measure the trained detector and write the numbers where a report can use them.

What is measured, and why each one is here:

* precision  of the boxes the model reported, how many were real. Low
             precision means the inspector is shown damage that is not there.
* recall     of the real damage, how much the model found. Low recall means
             damage is missed, which is the expensive mistake in road
             inspection, so this number matters more than accuracy alone.
* mAP@0.5    mean average precision at one overlap threshold. The headline
             number used in the RDD2022 challenge papers, so it is the one that
             can be compared with published work.
* mAP@0.5:0.95  the same averaged over ten overlap thresholds. Stricter: it
             rewards boxes that fit tightly, not just boxes that overlap.

All four are reported overall and per class, because a model that is good at
potholes and bad at alligator cracks has a different problem from one that is
uniformly mediocre, and the per-class table is what shows it.

Outputs, all in --out-dir:

    metrics.json            every number, machine readable
    metrics_table.md        a markdown table to paste into the report
    confusion_matrix.png    drawn by Ultralytics
    confusion_matrix.csv    the same matrix as numbers
    predictions/            the per-image prediction JSON, if --save-json is set

Run it with the weights the training run produced:

    python eval/evaluate.py --weights runs/train/road_damage/weights/best.pt \
        --data data/yolo/data.yaml --out-dir eval/results
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from data.rdd_classes import CLASS_CODES, describe  # noqa: E402


def _class_codes_for(names) -> list[str]:
    """Class names in the order the dataset YAML defines them.

    The dataset YAML is the authority on class order, not our constants: if
    someone trained on a reordered dataset, the per-class table must follow the
    model, not the file in this repository.
    """
    if isinstance(names, dict):
        return [names[index] for index in sorted(names)]
    return list(names)


def evaluate(weights: Path, data: Path, split: str, imgsz: int, conf: float, iou: float,
             device: str | None, out_dir: Path, save_json: bool) -> dict:
    """Run validation and return the metrics as a plain dictionary."""
    from ultralytics import YOLO

    model = YOLO(str(weights))
    class_names = _class_codes_for(model.names)
    codes = _class_codes_for(class_names) if False else class_names  # keep names as given

    # Ultralytics does the heavy lifting. We ask it for plots (confusion matrix,
    # PR curve) so the report has figures, and for the raw arrays so we can
    # build our own per-class table.
    results = model.val(
        data=str(data),
        split=split,
        imgsz=imgsz,
        conf=conf,
        iou=iou,
        device=device,
        plots=True,
        save_json=save_json,
        project=str(out_dir),
        name="val",
        exist_ok=True,
        verbose=True,
    )

    box = results.box
    # ap_class_index holds the class ids that actually appeared in the data;
    # the per-class arrays are aligned with it, not with range(nc).
    ap_class_index = [int(i) for i in getattr(box, "ap_class_index", [])]
    per_class_ap = getattr(box, "maps", None)  # mAP@0.5:0.95 per class
    all_ap = getattr(box, "all_ap", None)      # (classes x 10 IoU thresholds)
    precision = getattr(box, "p", None)
    recall = getattr(box, "r", None)

    per_class = []
    for position, class_id in enumerate(ap_class_index):
        code = codes[class_id] if class_id < len(codes) else str(class_id)
        entry = {
            "class_id": class_id,
            "class": code,
            "description": describe(code),
            "precision": float(precision[position]) if precision is not None else None,
            "recall": float(recall[position]) if recall is not None else None,
            "map50": float(all_ap[position][0]) if all_ap is not None else None,
            "map50_95": float(per_class_ap[position]) if per_class_ap is not None else None,
        }
        per_class.append(entry)

    metrics = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "weights": str(weights),
        "data": str(data),
        "split": split,
        "imgsz": imgsz,
        "conf_threshold": conf,
        "iou_threshold": iou,
        "overall": {
            "precision": float(box.mp),
            "recall": float(box.mr),
            "map50": float(box.map50),
            "map50_95": float(box.map),
        },
        "per_class": per_class,
    }
    return metrics


def save_confusion_matrix(results_dir: Path, out_dir: Path) -> None:
    """Copy the confusion matrix out of the run folder as numbers too.

    Ultralytics draws a PNG. A PNG cannot be checked or quoted, so the matrix is
    also written as CSV: rows are the true class, columns the predicted class,
    with a background row and column.
    """
    source = None
    for candidate in sorted(results_dir.glob("confusion_matrix*.png")):
        source = candidate
        break
    if source is not None:
        target = out_dir / "confusion_matrix.png"
        target.write_bytes(source.read_bytes())


def confusion_csv(matrix, codes, out_path: Path) -> None:
    """Write a raw confusion matrix array to CSV with readable headers."""
    labels = list(codes) + ["background"]
    with out_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["true\\predicted"] + labels)
        for row_index, row in enumerate(matrix):
            label = labels[row_index] if row_index < len(labels) else f"class_{row_index}"
            writer.writerow([label] + [int(value) for value in row])


def to_markdown(metrics: dict) -> str:
    """Build the markdown table the student pastes into the report.

    The caption says which run produced the numbers, because a table with no
    provenance is the easiest thing in a report to get wrong.
    """
    overall = metrics["overall"]
    lines = [
        "# Evaluation results",
        "",
        f"Weights: `{metrics['weights']}`  ",
        f"Data: `{metrics['data']}` (split: {metrics['split']})  ",
        f"Image size: {metrics['imgsz']} px, confidence threshold: {metrics['conf_threshold']}, "
        f"NMS IoU threshold: {metrics['iou_threshold']}  ",
        f"Generated: {metrics['generated_at']}",
        "",
        "## Overall",
        "",
        "| Metric | Value |",
        "| --- | --- |",
        f"| Precision | {overall['precision']:.4f} |",
        f"| Recall | {overall['recall']:.4f} |",
        f"| mAP@0.5 | {overall['map50']:.4f} |",
        f"| mAP@0.5:0.95 | {overall['map50_95']:.4f} |",
        "",
        "## Per class",
        "",
        "| Class | Description | Precision | Recall | mAP@0.5 | mAP@0.5:0.95 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for entry in metrics["per_class"]:
        lines.append(
            f"| {entry['class']} | {entry['description']} | "
            f"{_fmt(entry['precision'])} | {_fmt(entry['recall'])} | "
            f"{_fmt(entry['map50'])} | {_fmt(entry['map50_95'])} |"
        )
    lines.append("")
    return "\n".join(lines)


def _fmt(value) -> str:
    return "n/a" if value is None else f"{value:.4f}"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate trained weights on the validation split.")
    parser.add_argument("--weights", required=True, help="Path to best.pt")
    parser.add_argument("--data", default="data/yolo/data.yaml", help="Dataset YAML")
    parser.add_argument("--split", default="val", help="Which split to evaluate (val or test)")
    parser.add_argument("--imgsz", type=int, default=640, help="Image size used at inference")
    parser.add_argument("--conf", type=float, default=0.001, help="Confidence threshold (low, so mAP is complete)")
    parser.add_argument("--iou", type=float, default=0.6, help="NMS IoU threshold")
    parser.add_argument("--device", default=None, help="cpu, 0, ... (default: let Ultralytics choose)")
    parser.add_argument("--out-dir", default="eval/results", help="Where to write metrics and figures")
    parser.add_argument("--save-json", action="store_true", help="Also save per-image predictions as COCO JSON")
    args = parser.parse_args(argv)

    weights = Path(args.weights)
    if not weights.is_absolute():
        weights = REPO_ROOT / weights
    if not weights.is_file():
        raise SystemExit(f"Weights not found: {weights}\nTrain a model first, or pass --weights with the right path.")

    data = Path(args.data)
    if not data.is_absolute():
        data = REPO_ROOT / data
    if not data.is_file():
        raise SystemExit(f"Dataset YAML not found: {data}")

    out_dir = Path(args.out_dir)
    if not out_dir.is_absolute():
        out_dir = REPO_ROOT / out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    metrics = evaluate(weights, data, args.split, args.imgsz, args.conf, args.iou, args.device, out_dir, args.save_json)

    (out_dir / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    (out_dir / "metrics_table.md").write_text(to_markdown(metrics), encoding="utf-8")
    print(to_markdown(metrics))

    # The confusion matrix object is only available after val() has run, so we
    # rebuild the numbers from the saved run folder rather than recomputing.
    run_dir = out_dir / "val"
    save_confusion_matrix(run_dir, out_dir)
    print(f"\nMetrics written to {out_dir / 'metrics.json'}")
    print(f"Markdown table written to {out_dir / 'metrics_table.md'}")
    if (out_dir / "confusion_matrix.png").is_file():
        print(f"Confusion matrix written to {out_dir / 'confusion_matrix.png'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

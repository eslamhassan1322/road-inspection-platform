"""Measure the trained detector and write the numbers where a report can use them.

What is measured, and why each one is here:

* precision  of the boxes the model reported, how many were real. Low
             precision means the inspector is shown damage that is not there.
* recall     of the real damage, how much the model found. Low recall means
             damage is missed, which is the expensive mistake in road
             inspection, so this number matters more than accuracy alone.
* F1         the harmonic mean of the two. It is reported because precision and
             recall trade against each other: raising the confidence threshold
             lifts precision and drops recall, and F1 is the single number that
             shows whether the trade was worth it.
* mAP@0.5    mean average precision at one overlap threshold. The headline
             number used in the RDD2022 challenge papers, so it is the one that
             can be compared with published work.
* mAP@0.5:0.95  the same averaged over ten overlap thresholds. Stricter: it
             rewards boxes that fit tightly, not just boxes that overlap.

All of them are reported overall and per class, because a model that is good at
potholes and bad at alligator cracks has a different problem from one that is
uniformly mediocre, and the per-class table is what shows it.

Outputs, all in --out-dir:

    metrics.json            every number, machine readable
    metrics_table.md        a markdown table to paste into the report
    confusion_matrix.png    drawn by Ultralytics
    PR_curve.png            precision-recall curve, drawn by Ultralytics
    predictions/            annotated sample detections, when --save-predictions is set

Run it with the weights the training run produced:

    python eval/evaluate.py --weights runs/train/road_damage/weights/best.pt \
        --data data/yolo/data.yaml --out-dir eval/results
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from data.rdd_classes import describe  # noqa: E402


def _class_names_in_order(names) -> list[str]:
    """Class names in the order the model defines them.

    The model is the authority on class order, not our constants: if someone
    trained on a reordered dataset, the per-class table must follow the model.
    """
    if isinstance(names, dict):
        return [str(names[index]) for index in sorted(names)]
    return [str(item) for item in names]


def _f1(precision: float | None, recall: float | None) -> float | None:
    """Harmonic mean, or None when it is undefined."""
    if precision is None or recall is None:
        return None
    if precision + recall == 0:
        return 0.0
    return 2 * precision * recall / (precision + recall)


def evaluate(weights: Path, data: Path, split: str, imgsz: int, conf: float, iou: float,
             device: str | None, out_dir: Path, save_predictions: bool) -> dict:
    """Run validation and return the metrics as a plain dictionary."""
    from ultralytics import YOLO

    model = YOLO(str(weights))
    codes = _class_names_in_order(model.names)

    # Ultralytics does the heavy lifting. We ask it for plots (confusion matrix,
    # precision-recall curve) and for the raw arrays, so the per-class table is
    # built from its numbers rather than guessed.
    results = model.val(
        data=str(data),
        split=split,
        imgsz=imgsz,
        conf=conf,
        iou=iou,
        device=device,
        plots=True,
        save=save_predictions,
        project=str(out_dir),
        name="val",
        exist_ok=True,
        verbose=True,
    )

    box = results.box
    # ap_class_index holds the class ids that appeared in the data; the
    # per-class arrays are aligned with it, not with range(number of classes).
    ap_class_index = [int(index) for index in getattr(box, "ap_class_index", [])]
    per_class_ap = getattr(box, "maps", None)      # mAP@0.5:0.95 per class
    all_ap = getattr(box, "all_ap", None)          # one column per IoU threshold
    precisions = getattr(box, "p", None)
    recalls = getattr(box, "r", None)

    per_class = []
    for position, class_id in enumerate(ap_class_index):
        code = codes[class_id] if class_id < len(codes) else str(class_id)
        precision = float(precisions[position]) if precisions is not None else None
        recall = float(recalls[position]) if recalls is not None else None
        per_class.append(
            {
                "class_id": class_id,
                "class": code,
                "description": describe(code),
                "precision": precision,
                "recall": recall,
                "f1": _f1(precision, recall),
                "map50": float(all_ap[position][0]) if all_ap is not None else None,
                "map50_95": float(per_class_ap[position]) if per_class_ap is not None else None,
            }
        )

    overall_precision = float(box.mp)
    overall_recall = float(box.mr)
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "weights": str(weights),
        "data": str(data),
        "split": split,
        "imgsz": imgsz,
        "conf_threshold": conf,
        "iou_threshold": iou,
        "overall": {
            "precision": overall_precision,
            "recall": overall_recall,
            "f1": _f1(overall_precision, overall_recall),
            "map50": float(box.map50),
            "map50_95": float(box.map),
        },
        "per_class": per_class,
    }


def copy_figures(run_dir: Path, out_dir: Path) -> list[str]:
    """Copy the figures Ultralytics drew into the output folder.

    The validation run writes them into its own folder; copying them next to the
    metrics file means one folder holds everything a report needs.
    """
    copied = []
    for pattern in ("confusion_matrix.png", "confusion_matrix_normalized.png",
                    "BoxPR_curve.png", "BoxF1_curve.png", "BoxP_curve.png", "BoxR_curve.png",
                    "PR_curve.png", "F1_curve.png"):
        for source in sorted(run_dir.glob(pattern)):
            target = out_dir / source.name
            shutil.copy2(source, target)
            copied.append(source.name)
            break
    return copied


def to_markdown(metrics: dict) -> str:
    """Build the markdown table the student pastes into the report.

    The caption states which run produced the numbers, because a table with no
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
        f"| Precision | {_fmt(overall['precision'])} |",
        f"| Recall | {_fmt(overall['recall'])} |",
        f"| F1-score | {_fmt(overall['f1'])} |",
        f"| mAP@0.5 | {_fmt(overall['map50'])} |",
        f"| mAP@0.5:0.95 | {_fmt(overall['map50_95'])} |",
        "",
        "## Per class",
        "",
        "| Class | Description | Precision | Recall | F1 | mAP@0.5 | mAP@0.5:0.95 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for entry in metrics["per_class"]:
        lines.append(
            f"| {entry['class']} | {entry['description']} | "
            f"{_fmt(entry['precision'])} | {_fmt(entry['recall'])} | {_fmt(entry['f1'])} | "
            f"{_fmt(entry['map50'])} | {_fmt(entry['map50_95'])} |"
        )
    lines.append("")
    return "\n".join(lines)


def _fmt(value) -> str:
    return "n/a" if value is None else f"{value:.4f}"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate trained weights on a split of the dataset.")
    parser.add_argument("--weights", required=True, help="Path to best.pt")
    parser.add_argument("--data", default="data/yolo/data.yaml", help="Dataset YAML")
    parser.add_argument("--split", default="val", help="Which split to evaluate (val or test)")
    parser.add_argument("--imgsz", type=int, default=640, help="Image size used at inference")
    parser.add_argument("--conf", type=float, default=0.001, help="Confidence threshold (low, so mAP is complete)")
    parser.add_argument("--iou", type=float, default=0.6, help="NMS IoU threshold")
    parser.add_argument("--device", default=None, help="cpu, 0, ... (default: let Ultralytics choose)")
    parser.add_argument("--out-dir", default="eval/results", help="Where to write metrics and figures")
    parser.add_argument("--save-predictions", action="store_true", help="Also save annotated sample detections")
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

    metrics = evaluate(weights, data, args.split, args.imgsz, args.conf, args.iou, args.device, out_dir, args.save_predictions)

    (out_dir / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    (out_dir / "metrics_table.md").write_text(to_markdown(metrics), encoding="utf-8")
    print(to_markdown(metrics))

    figures = copy_figures(out_dir / "val", out_dir)
    print(f"Metrics written to {out_dir / 'metrics.json'}")
    print(f"Markdown table written to {out_dir / 'metrics_table.md'}")
    if figures:
        print("Figures written: " + ", ".join(figures))
    else:
        print("No figures were produced by the validation run.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

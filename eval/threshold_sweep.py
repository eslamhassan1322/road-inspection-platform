"""Measure what the confidence threshold costs, instead of guessing it.

Why this exists: the app ships with one default confidence threshold, and every
threshold is a trade-off - raise it and precision improves while recall drops,
because the model starts ignoring real but uncertain damage. A committee will ask
why 0.25 and not 0.5, and the only defensible answer is a measured curve, not an
opinion.

This script runs the same validation split at several thresholds and writes one
JSON file with every number it measured. The app's threshold page draws that file
and nothing else: if this has not been run for the weights in use, the page says
so rather than drawing a plausible-looking curve.

Usage:
    python eval/threshold_sweep.py --data data/yolo/data.yaml --weights runs/train/road_damage/weights/best.pt
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

DEFAULT_CONFS = [0.05, 0.10, 0.15, 0.20, 0.25, 0.30, 0.40, 0.50, 0.60, 0.70, 0.80]


def _f1(precision: float | None, recall: float | None) -> float | None:
    """Harmonic mean, or None when either side was not measured."""
    if precision is None or recall is None or (precision + recall) == 0:
        return None
    return 2 * precision * recall / (precision + recall)


def sweep(weights: Path, data: Path, split: str, imgsz: int, iou: float, device: str | None,
          confidences: list[float]) -> dict:
    """Validate once, then read precision and recall at each threshold.

    Why one run and not one run per threshold: Ultralytics computes the mean
    precision and recall it reports at the point where F1 peaks, so passing a
    different ``conf`` to ``val`` does not move them - an earlier version of this
    script called ``val`` once per threshold and produced a flat line that looked
    measured. The validation run already builds the full precision-recall curve
    over 1000 confidence points, so the honest way to get a value at a chosen
    threshold is to read that curve at that threshold.

    mAP@0.5 and mAP@0.5:0.95 are computed over the whole curve and do not depend
    on the threshold, so they are reported once, not per row.
    """
    from ultralytics import YOLO

    model = YOLO(str(weights))
    result = model.val(
        data=str(data), split=split, imgsz=imgsz, conf=0.001, iou=iou, device=device, plots=False, verbose=False
    )
    box = result.box
    names = model.names if isinstance(model.names, dict) else dict(enumerate(model.names))

    import numpy as np

    px = [float(value) for value in box.px]
    # p_curve and r_curve hold precision and recall against confidence, one row
    # per class over 1000 confidence points. The overall curve is their mean,
    # which is the same averaging the library uses for its combined plots.
    prec_matrix = np.atleast_2d(np.asarray(box.p_curve, dtype=float))
    rec_matrix = np.atleast_2d(np.asarray(box.r_curve, dtype=float))
    class_names = [names.get(int(index), str(index)) for index in box.ap_class_index]
    prec = prec_matrix.mean(axis=0).tolist()
    rec = rec_matrix.mean(axis=0).tolist()

    def at(threshold: float, values: list[float]) -> float:
        """Read a curve at one confidence, linearly between the two nearest points."""
        if not values:
            return 0.0
        # px runs from high confidence to low; sort so the interpolation is stable.
        points = sorted(zip(px, values))
        if threshold <= points[0][0]:
            return points[0][1]
        if threshold >= points[-1][0]:
            return points[-1][1]
        for (x0, y0), (x1, y1) in zip(points, points[1:]):
            if x0 <= threshold <= x1:
                if x1 == x0:
                    return y1
                return y0 + (y1 - y0) * (threshold - x0) / (x1 - x0)
        return points[-1][1]

    rows = []
    for conf in confidences:
        precision = at(conf, prec)
        recall = at(conf, rec)
        per_class_at_conf = {}
        for position, name in enumerate(class_names):
            if position >= prec_matrix.shape[0]:
                continue
            class_precision = at(conf, prec_matrix[position].tolist())
            class_recall = at(conf, rec_matrix[position].tolist())
            per_class_at_conf[name] = {
                "precision": class_precision,
                "recall": class_recall,
                "f1": _f1(class_precision, class_recall),
            }
        rows.append(
            {
                "conf": conf,
                "precision": precision,
                "recall": recall,
                "f1": _f1(precision, recall),
                "per_class": per_class_at_conf,
            }
        )

    per_class = {}
    for position, index in enumerate(box.ap_class_index):
        name = names.get(int(index), str(index))
        per_class[name] = {
            "map50": float(box.ap50[position]),
            "map50_95": float(box.ap[position]),
            "precision_at_best_f1": float(box.p[position]),
            "recall_at_best_f1": float(box.r[position]),
        }

    best = max((row for row in rows if row["f1"] is not None), key=lambda row: row["f1"], default=None)
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "method": "precision and recall read from the measured precision-recall curve at each threshold",
        "weights": str(weights),
        "data": str(data),
        "split": split,
        "imgsz": imgsz,
        "iou": iou,
        "device": device or "auto",
        "classes": [names[index] for index in sorted(names)],
        "map50": float(box.map50),
        "map50_95": float(box.map),
        "per_class": per_class,
        "rows": rows,
        "best_f1_conf": best["conf"] if best else None,
        "best_f1": best["f1"] if best else None,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Sweep the confidence threshold and record the metrics")
    parser.add_argument("--weights", default="runs/train/road_damage/weights/best.pt")
    parser.add_argument("--data", default="data/yolo/data.yaml")
    parser.add_argument("--split", default="val")
    parser.add_argument("--imgsz", type=int, default=640)
    parser.add_argument("--iou", type=float, default=0.45)
    parser.add_argument("--device", default=None)
    parser.add_argument("--confs", type=float, nargs="*", default=DEFAULT_CONFS)
    parser.add_argument("--out", default="eval/results/threshold_sweep.json")
    args = parser.parse_args(argv)

    weights, data, out = Path(args.weights), Path(args.data), Path(args.out)
    for path in (weights, data):
        if not path.is_file():
            print(f"Missing {path}. Nothing was measured.", file=sys.stderr)
            return 2
    payload = sweep(weights, data, args.split, args.imgsz, args.iou, args.device, sorted(args.confs))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Wrote {out}")
    print(f"Best F1 {payload['best_f1']:.4f} at conf {payload['best_f1_conf']}" if payload["best_f1"] else "No F1 measured")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

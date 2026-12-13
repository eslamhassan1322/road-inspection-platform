"""Score a model on the Egyptian set, with the crack union rule made explicit.

The Egyptian export has two classes, `Crack` and `Pothole`, and this project's
model has four: D00 longitudinal crack, D10 transverse crack, D20 alligator crack,
D40 pothole. `Pothole` maps onto D40 exactly. `Crack` does not map onto any single
one of D00/D10/D20, because the export never distinguished crack types, so scoring
it as if it were, say, D00 would punish the model for a distinction the labels do
not make.

So a crack is scored against the **union** of the three crack classes: a ground
truth crack box counts as detected if the model puts any of D00, D10 or D20 on it,
and any of those three predictions that does not hit a crack box counts against
precision. Potholes are scored the ordinary way, D40 against D40.

What the union rule cannot tell you: it cannot say whether the model picked the
right *kind* of crack. On this data that question has no ground truth at all.

    python eval/egyptian_rdd_eval.py --weights weights/best.pt --data data/egypt_yolo \
        --split test --out eval/results/egyptian_transfer.json

Writes a JSON file; prints a short table. Every number comes from this run.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

CLASS_NAMES = ['D00', 'D10', 'D20', 'D40']
GROUPS = {
    # group name: (ground-truth class ids, predicted class ids)
    'crack': ({0}, {0, 1, 2}),
    'pothole': ({3}, {3}),
}
IOU_THRESHOLDS = [round(0.5 + 0.05 * i, 2) for i in range(10)]


def load_boxes(label_path: Path):
    """(class, x_center, y_center, w, h) in normalised units."""
    out = []
    if label_path.is_file():
        for line in label_path.read_text().splitlines():
            p = line.split()
            if len(p) == 5:
                out.append((int(float(p[0])), *[float(v) for v in p[1:]]))
    return out


def to_xyxy(boxes):
    """normalised (cls, cx, cy, w, h) -> (cls, x1, y1, x2, y2)."""
    return [(c, cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2) for c, cx, cy, w, h in boxes]


def iou_matrix(a, b) -> np.ndarray:
    if not a or not b:
        return np.zeros((len(a), len(b)))
    A = np.array([r[1:] for r in a], dtype=float)
    B = np.array([r[1:] for r in b], dtype=float)
    x1 = np.maximum(A[:, None, 0], B[None, :, 0])
    y1 = np.maximum(A[:, None, 1], B[None, :, 1])
    x2 = np.minimum(A[:, None, 2], B[None, :, 2])
    y2 = np.minimum(A[:, None, 3], B[None, :, 3])
    inter = np.clip(x2 - x1, 0, None) * np.clip(y2 - y1, 0, None)
    area_a = np.clip(A[:, 2] - A[:, 0], 0, None) * np.clip(A[:, 3] - A[:, 1], 0, None)
    area_b = np.clip(B[:, 2] - B[:, 0], 0, None) * np.clip(B[:, 3] - B[:, 1], 0, None)
    union = area_a[:, None] + area_b[None, :] - inter
    return np.where(union > 0, inter / np.maximum(union, 1e-9), 0.0)


def average_precision(conf, is_tp, n_gt: int) -> float:
    """All-point interpolated AP from a ranked list of predictions."""
    if n_gt == 0 or len(conf) == 0:
        return 0.0
    order = np.argsort(-np.asarray(conf))
    tp = np.asarray(is_tp, dtype=float)[order]
    tp_cum = np.cumsum(tp)
    fp_cum = np.cumsum(1 - tp)
    recall = tp_cum / n_gt
    precision = tp_cum / np.maximum(tp_cum + fp_cum, 1e-9)
    # precision envelope, then integrate over recall steps
    mrec = np.concatenate([[0.0], recall, [1.0]])
    mpre = np.concatenate([[precision[0] if len(precision) else 0.0], precision, [0.0]])
    for i in range(len(mpre) - 2, -1, -1):
        mpre[i] = max(mpre[i], mpre[i + 1])
    idx = np.where(mrec[1:] != mrec[:-1])[0]
    return float(np.sum((mrec[idx + 1] - mrec[idx]) * mpre[idx + 1]))


CONF_BINS = [(0.001, 0.01), (0.01, 0.05), (0.05, 0.1), (0.1, 0.25), (0.25, 0.5), (0.5, 1.001)]


def confidence_summary(confs) -> dict:
    """How confident the model was, for true positives or for every prediction.

    A domain shift shows up here before it shows up in mAP: if the model still
    fires but at 0.05 instead of 0.6, that is a calibration collapse, and the
    histogram makes it visible.
    """
    if not confs:
        return {'n': 0, 'histogram': {}, 'note': 'no predictions in this group'}
    arr = np.asarray(confs, dtype=float)
    hist = {}
    for lo, hi in CONF_BINS:
        n = int(((arr >= lo) & (arr < hi)).sum())
        if n:
            hist[f'{lo:g}-{min(hi, 1.0):g}'] = n
    return {'n': int(arr.size),
            'min': round(float(arr.min()), 4),
            'p50': round(float(np.percentile(arr, 50)), 4),
            'p90': round(float(np.percentile(arr, 90)), 4),
            'p99': round(float(np.percentile(arr, 99)), 4),
            'max': round(float(arr.max()), 4),
            'mean': round(float(arr.mean()), 4),
            'histogram': hist}


def score_split(weights: Path, data_dir: Path, split: str, imgsz: int,
                conf_floor: float = 0.001, batch: int = 8) -> dict:
    from ultralytics import YOLO

    model = YOLO(str(weights))
    img_dir, lab_dir = data_dir / split / 'images', data_dir / split / 'labels'
    images = sorted(p for p in img_dir.iterdir() if p.suffix.lower() in {'.jpg', '.jpeg', '.png'})

    per_image_gt = {}
    for img in images:
        per_image_gt[img.name] = to_xyxy(load_boxes(lab_dir / (img.stem + '.txt')))

    preds = {g: [] for g in GROUPS}          # group -> list of (image, conf, box)
    for start in range(0, len(images), batch):
        chunk = [str(p) for p in images[start:start + batch]]
        for res in model.predict(chunk, imgsz=imgsz, conf=conf_floor, iou=0.7, verbose=False):
            name = Path(res.path).name
            boxes = res.boxes
            if boxes is None or len(boxes) == 0:
                continue
            xyxy = boxes.xyxy.cpu().numpy()
            conf = boxes.conf.cpu().numpy()
            cls = boxes.cls.cpu().numpy().astype(int)
            for c, cf, bb in zip(cls, conf, xyxy):
                for g, (_, pred_cls) in GROUPS.items():
                    if c in pred_cls:
                        # predictions are in pixels; ground truth is normalised
                        h, w = res.orig_shape
                        preds[g].append((name, float(cf),
                                         (c, bb[0] / w, bb[1] / h, bb[2] / w, bb[3] / h)))

    results = {}
    for g, (gt_cls, _) in GROUPS.items():
        n_gt = sum(1 for boxes in per_image_gt.values() for b in boxes if b[0] in gt_cls)
        gts = {name: [b for b in boxes if b[0] in gt_cls] for name, boxes in per_image_gt.items()}
        preds[g].sort(key=lambda p: -p[1])
        aps = {}
        tp_conf: list[float] = []
        for t in IOU_THRESHOLDS:
            taken = {name: set() for name in gts}
            is_tp = []
            for name, cf, box in preds[g]:
                ious = iou_matrix([box], gts.get(name, []))
                best_j, best_iou = -1, 0.0
                if ious.size:
                    for j, v in enumerate(ious[0]):
                        if j not in taken[name] and v > best_iou:
                            best_j, best_iou = j, float(v)
                if best_iou >= t:
                    taken[name].add(best_j)
                    is_tp.append(1)
                else:
                    is_tp.append(0)
            aps[t] = average_precision([p[1] for p in preds[g]], is_tp, n_gt)
            if t == 0.5:
                tp_conf = [cf for (_, cf, _), hit in zip(preds[g], is_tp) if hit]

        # precision / recall / F1 at a fixed operating point and at best F1
        def prf_at(threshold: float):
            tp = fp = 0
            taken = {name: set() for name in gts}
            for name, cf, box in preds[g]:
                if cf < threshold:
                    continue
                ious = iou_matrix([box], gts.get(name, []))
                best_j, best_iou = -1, 0.0
                if ious.size:
                    for j, v in enumerate(ious[0]):
                        if j not in taken[name] and v > best_iou:
                            best_j, best_iou = j, float(v)
                if best_iou >= 0.5:
                    taken[name].add(best_j)
                    tp += 1
                else:
                    fp += 1
            precision = tp / max(tp + fp, 1)
            recall = tp / max(n_gt, 1)
            f1 = 2 * precision * recall / max(precision + recall, 1e-9)
            return dict(threshold=round(threshold, 3), tp=tp, fp=fp,
                        precision=round(precision, 4), recall=round(recall, 4),
                        f1=round(f1, 4))

        best = max((prf_at(t) for t in (0.05, 0.1, 0.15, 0.2, 0.25, 0.3, 0.35, 0.4, 0.45, 0.5, 0.6, 0.7)),
                   key=lambda r: r['f1'])
        results[g] = dict(gt_boxes=n_gt, predictions=len(preds[g]),
                          ap50=round(aps[0.5], 4),
                          ap50_95=round(float(np.mean([aps[t] for t in IOU_THRESHOLDS])), 4),
                          ap_per_iou={str(t): round(v, 4) for t, v in aps.items()},
                          at_conf_0_25=prf_at(0.25), at_best_f1=best,
                          tp_confidence=confidence_summary(tp_conf),
                          prediction_confidence=confidence_summary([p[1] for p in preds[g]]))

    return {
        'weights': str(weights),
        'weights_sha256': hashlib.sha256(weights.read_bytes()).hexdigest(),
        'data': str(data_dir), 'split': split, 'images': len(images),
        'imgsz': imgsz, 'conf_floor': conf_floor,
        'crack_union_rule': 'ground-truth Crack (=D00) is a hit for any predicted D00/D10/D20; '
                            'a predicted D00/D10/D20 that hits no crack box counts as a false positive',
        'classes': CLASS_NAMES,
        'groups': results,
        'generated_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--weights', required=True)
    ap.add_argument('--data', required=True, help='folder holding train/val/test and data.yaml')
    ap.add_argument('--split', default='test')
    ap.add_argument('--imgsz', type=int, default=640)
    ap.add_argument('--batch', type=int, default=8)
    ap.add_argument('--out', required=True, help='JSON file to write')
    args = ap.parse_args()

    report = score_split(Path(args.weights), Path(args.data), args.split, args.imgsz, batch=args.batch)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2))

    print(f"\n{report['split']} split, {report['images']} images, imgsz {report['imgsz']}")
    print(f"{'group':8} {'GT':>5} {'AP@.5':>7} {'AP@.5:.95':>10} "
          f"{'P@.25':>6} {'R@.25':>6} {'F1@.25':>7} {'bestF1':>7} {'conf':>5}")
    for g, r in report['groups'].items():
        p = r['at_conf_0_25']; b = r['at_best_f1']
        print(f"{g:8} {r['gt_boxes']:5d} {r['ap50']:7.4f} {r['ap50_95']:10.4f} "
              f"{p['precision']:6.3f} {p['recall']:6.3f} {p['f1']:7.3f} {b['f1']:7.3f} {b['threshold']:5.2f}")
    print(f"\nwritten to {out}")


if __name__ == '__main__':
    main()

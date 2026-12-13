"""Fine-tune the RDD2022 model on Egyptian roads and score it on held-out video.

Experiment B of the Egyptian work. It starts from `weights/best.pt` (yolov8s, four
classes, trained on RDD2022) and fine-tunes on the Egyptian train split built by
`data/prepare_egyptian_yolo.py`, then scores the result on the Egyptian test split,
which holds out whole videos the model never saw.

The class mapping is the one documented in `data/EGYPTIAN_DATASET.md`: `Crack`
became D00 and `Pothole` became D40 when the export was built, and at scoring time
a crack counts as detected if any of D00/D10/D20 lands on it.

    python train/finetune_egyptian.py --weights weights/best.pt --data data/egypt_yolo \
        --epochs 40 --imgsz 640 --batch 16 --name egypt_640_base

Optional pothole oversampling, for the class-rebalancing experiment:

    --pothole-repeat 2      # every training image containing a D40 box is listed twice

Writes <project>/<name>/egyptian_metrics.json next to the run's own artifacts.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from eval.egyptian_rdd_eval import score_split  # noqa: E402

CLASS_NAMES = ['D00', 'D10', 'D20', 'D40']


def build_train_list(data_dir: Path, out_dir: Path, pothole_repeat: int) -> tuple[Path, dict]:
    """Write a train list file, repeating pothole images if asked. Returns (path, stats)."""
    img_dir, lab_dir = data_dir / 'train' / 'images', data_dir / 'train' / 'labels'
    images = sorted(p for p in img_dir.iterdir() if p.suffix.lower() in {'.jpg', '.jpeg', '.png'})
    lines, with_pothole = [], 0
    for img in images:
        label = lab_dir / (img.stem + '.txt')
        has_pothole = False
        if label.is_file():
            has_pothole = any(line.split() and line.split()[0] == '3'
                              for line in label.read_text().splitlines())
        with_pothole += int(has_pothole)
        lines.append(str(img))
        if has_pothole:
            lines.extend([str(img)] * (pothole_repeat - 1))
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f'train_list_pothole_repeat_{pothole_repeat}.txt'
    path.write_text('\n'.join(lines) + '\n')
    return path, {'train_images': len(images), 'images_with_pothole': with_pothole,
                  'train_list_entries': len(lines), 'pothole_repeat': pothole_repeat}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--weights', required=True)
    ap.add_argument('--data', required=True)
    ap.add_argument('--epochs', type=int, default=40)
    ap.add_argument('--imgsz', type=int, default=640)
    ap.add_argument('--batch', type=int, default=16)
    ap.add_argument('--pothole-repeat', type=int, default=1)
    ap.add_argument('--lr0', type=float, default=0.002)
    ap.add_argument('--patience', type=int, default=15)
    ap.add_argument('--seed', type=int, default=0)
    ap.add_argument('--name', required=True)
    ap.add_argument('--project', default='runs/egypt')
    ap.add_argument('--device', default=None)
    ap.add_argument('--eval-split', default='test')
    args = ap.parse_args()

    from ultralytics import YOLO

    data_dir = Path(args.data)
    project = Path(args.project)
    list_path, list_stats = build_train_list(data_dir, project / args.name, args.pothole_repeat)

    # A data.yaml whose train split is the list we just wrote; val stays a folder.
    yaml_path = project / args.name / 'data_train_list.yaml'
    yaml_path.write_text(
        f"path: {data_dir.resolve()}\ntrain: {list_path.resolve()}\n"
        f"val: val/images\ntest: test/images\nnc: {len(CLASS_NAMES)}\nnames: {CLASS_NAMES}\n")

    model = YOLO(args.weights)
    started = time.time()
    model.train(data=str(yaml_path), epochs=args.epochs, imgsz=args.imgsz, batch=args.batch,
                project=str(project), name=args.name, exist_ok=True, seed=args.seed,
                patience=args.patience, lr0=args.lr0, lrf=0.01, warmup_epochs=1.0,
                cos_lr=False, close_mosaic=min(10, max(1, args.epochs // 4)),
                pretrained=True, optimizer='auto', device=args.device, plots=True,
                val=True, verbose=True)
    train_seconds = time.time() - started

    run_dir = project / args.name
    best = run_dir / 'weights' / 'best.pt'
    if not best.is_file():
        raise SystemExit(f'no best.pt in {run_dir}')

    test = score_split(best, data_dir, args.eval_split, args.imgsz)
    val = score_split(best, data_dir, 'val', args.imgsz)

    metrics = {
        'run': args.name,
        'started_from': args.weights,
        'train_seconds': round(train_seconds, 1),
        'args': {k: v for k, v in vars(args).items()},
        'train_list': list_stats,
        'val': val['groups'],
        'test': test['groups'],
        'test_images': test['images'],
        'test_weights_sha256': test['weights_sha256'],
        'crack_union_rule': test['crack_union_rule'],
        'generated_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
    }
    (run_dir / 'egyptian_metrics.json').write_text(json.dumps(metrics, indent=2))

    print('\n=== Egyptian held-out test ===')
    for g, r in test['groups'].items():
        print(f"{g:8} GT {r['gt_boxes']:4d}  AP@0.5 {r['ap50']:.4f}  AP@0.5:0.95 {r['ap50_95']:.4f}  "
              f"P/R/F1 @0.25 {r['at_conf_0_25']['precision']:.3f}/{r['at_conf_0_25']['recall']:.3f}/"
              f"{r['at_conf_0_25']['f1']:.3f}  best F1 {r['at_best_f1']['f1']:.3f}")
    print(f"\ntraining took {train_seconds/60:.1f} min")
    print(f"metrics written to {run_dir/'egyptian_metrics.json'}")


if __name__ == '__main__':
    main()

#!/usr/bin/env bash
# Prove the whole pipeline runs, without a GPU and without the real dataset.
#
# It builds a fake RDD2022-shaped dataset, converts it, trains one tiny epoch on
# the CPU, evaluates it, and runs the unit tests. The metrics it prints come from
# drawings of rectangles: they mean nothing and must never be reported as
# results. The point is that every stage executes and every file it expects
# appears.
#
#   bash scripts/smoke_test.sh
set -euo pipefail

cd "$(dirname "$0")/.."

RAW_DIR="${RAW_DIR:-/tmp/rdd_synthetic}"
YOLO_DIR="${YOLO_DIR:-/tmp/rdd_yolo}"
EVAL_DIR="${EVAL_DIR:-/tmp/rdd_eval}"

echo "== 1/6 unit tests =="
python -m pytest tests -q

echo "== 2/6 synthetic dataset =="
python data/make_synthetic.py --out-dir "$RAW_DIR" --images-per-country 6

echo "== 3/6 conversion and split =="
python data/build_dataset.py --raw-dir "$RAW_DIR/RDD2022" --out-dir "$YOLO_DIR" --val-fraction 0.2 --test-fraction 0.2

echo "== 4/6 one-epoch training on the CPU =="
python train/train_yolo.py --config configs/smoke.yaml --data "$YOLO_DIR/data.yaml" --smoke

echo "== 5/6 evaluation =="
python eval/evaluate.py \
  --weights runs/smoke/smoke_run/weights/best.pt \
  --data "$YOLO_DIR/data.yaml" \
  --split val --imgsz 320 --device cpu \
  --out-dir "$EVAL_DIR"

echo "== 6/6 done =="
echo "Dataset report : $YOLO_DIR/dataset_report.md"
echo "Weights        : runs/smoke/smoke_run/weights/best.pt"
echo "Metrics        : $EVAL_DIR/metrics.json"
echo
echo "Reminder: the numbers above come from a fake dataset. They are not results."
echo "The application now has weights to load:  streamlit run app/streamlit_app.py"

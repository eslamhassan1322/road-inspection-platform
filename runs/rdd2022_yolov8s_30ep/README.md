# The run behind `weights/best.pt`

These are the artifacts of the run that produced the shipped checkpoint, copied
verbatim out of the Kaggle kernel output
`eslamhassan1322005/road-damage-rdd2022-yolov8s`. Nothing here was reconstructed.

**Weights identity:** `weights/best.pt`, sha256
`288b620ae44335e0a5b40bdcce9dfb966bb4a56a0950a7c4a156121e19ca7ea4`, 22,520,938
bytes. The `best.pt` in that kernel's output has the same sha256, so these
artifacts describe exactly the checkpoint the project ships.

## The facts these files settle

| question | answer | file |
| --- | --- | --- |
| How many epochs ran? | 30 of 30, epochs 1 to 30 present | `results.csv` (30 rows), `args.yaml` (`epochs: 30`) |
| Was the best checkpoint the last epoch? | Yes. Best mAP@0.5 (0.56377) and best mAP@0.5:0.95 (0.28783) are both epoch 30 | `results.csv` |
| Why 30 and not the 60 in `configs/kaggle.yaml`? | Documented deviation: 60 epochs would take 12-13 h on one T4, at or past Kaggle's session cap; 30 epochs is about 6-6.5 h | `run_log.json` |
| Test-split precision and recall | precision 0.6182, recall 0.5368, F1 0.5746 | `eval/metrics.json` |
| Test-split mAP | mAP@0.5 0.5682, mAP@0.5:0.95 0.2838 | `eval/metrics.json` |

`eval/metrics.json` is the run's own evaluation of its `best.pt` on the RDD2022
test split at confidence 0.001 and IoU 0.6, and it carries per-class precision,
recall, F1 and mAP. `eval/results/metrics.json` in this repository is a partial
copy of the same numbers that omits precision and recall and says they were not
supplied; they were, and they are here.

## What is in this folder

| file | what it is |
| --- | --- |
| `results.csv` | Per-epoch training and validation metrics, 30 rows |
| `args.yaml` | The arguments the run actually used (epochs 30, imgsz 640, batch 16, patience 15, seed 0) |
| `run_log.json` | The run's own log: repo commit, start time, GPU, dataset, and the documented deviations |
| `results.png` | Training curves |
| `BoxPR_curve.png`, `BoxP_curve.png`, `BoxR_curve.png`, `BoxF1_curve.png` | Validation precision-recall, precision, recall and F1 curves |
| `confusion_matrix.png`, `confusion_matrix_normalized.png` | Validation confusion matrices |
| `eval/metrics.json`, `eval/metrics_table.md` | The run's evaluation on the RDD2022 test split |
| `class_distribution.json`, `dataset_report.md`, `dataset_data.yaml` | The dataset the run trained on, as it saw it |

The 22 MB `best.pt` is not duplicated here; it lives at `weights/best.pt` with the
sha256 above.

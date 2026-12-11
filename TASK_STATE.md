# TASK_STATE

Updated after every major stage. Newest entry first.

## Where this stands

**Stage: 8 of 9 - integration and testing, complete for everything that can run
without a GPU.** The application runs, every page renders, the image path, the
camera-snapshot path, the database, the reports and the dashboard were exercised
with real code on a synthetic dataset and a real (tiny) YOLO checkpoint.

### What was built here, and what was not

* There was **no existing project** to inspect or preserve. This repository is
  new: it was created empty and every file in it was written for this task.
* **No training was run in this environment.** It has no GPU, so a real
  fine-tuning run cannot happen here. Nothing in this repository claims a
  training result, a metric or a log line that was not produced by code you can
  re-run yourself.
* The **weights are absent by design**. `runs/` is gitignored. The app detects
  this and reports inference as unavailable instead of inventing boxes.

## Stage log

### Stage 8 - Integration and testing (done)
- Ran the full chain on a synthetic RDD2022-shaped dataset: 21 images, 3
  countries, 39 boxes, converted and split 9/6/6.
- Trained one epoch of `yolov8n` on CPU at 320 px to prove the training path,
  then evaluated it. **The numbers from that run are meaningless and are not
  recorded here or anywhere else in the repository.** They exist only to show
  that the pipeline executes.
- 30 unit tests pass (`python -m pytest tests -q`).
- Drove the running application in a real browser: dashboard, upload, invalid
  file, result, history, reports, about, camera snapshot. Screenshots were
  inspected, and two visual defects were found and fixed (an invisible button
  label caused by an over-broad colour rule, and a stray toolbar icon).
- Camera snapshot verified end to end in the browser with a synthetic camera
  device: capture, detect, score, store.
- Live camera page renders and its component loads, but **it was not verified
  with a real camera in this environment** - the frame loop needs a physical
  device. See `docs/TESTING_REPORT.md`.

### Stage 7 - Database and reporting (done)
- SQLite schema for inspections, detections and optional stored images;
  created on demand; foreign keys on; records survive a restart (tested).
- CSV, JSON and PDF reports built from stored records only.
- Optional opt-in image storage so a PDF can contain its pictures without
  breaking the "no permanent image storage" aim by default.

### Stage 6 - Web application (done)
- Dashboard, New inspection, Camera snapshot, Live camera (optional),
  Video (optional), History, Reports, About.
- Dashboard figures are SQL aggregates; empty database shows zeros.
- Severity badges show a word as well as a colour; every chart has a table
  alternative; every image has alt text generated from its own detections.

### Stage 5 - Severity (done)
- `app/severity.py`: documented rule over category, area, confidence, count,
  with two floor rules and generic recommendations. Three levels: Low, Medium,
  High. Explicitly not a certified assessment.

### Stage 4 - Inference (done)
- `app/inference.py` with an honest failure mode (`ModelUnavailable`), optional
  per-call thresholds, and class names read from the checkpoint.
- Video sampling in `app/video.py`, kept separate because it is an optional
  extra beyond the approved objectives.

### Stage 3 - Model development (partly done)
- Training script, configs, smoke mode: built and executed on CPU for one epoch.
- **Real fine-tuning: not done here.** Requires your GPU run on Kaggle.

### Stage 2 - Dataset preparation (done)
- Verify, convert, per-country three-way split, `data.yaml`, class distribution
  report. Executed on synthetic data and unit tested.

### Stage 1 - Project audit (done)
- Environment: Python 3.10, CPU only, no GPU, no existing project files.

## What is left for you

1. Download an RDD2022 copy that still has its XML annotations and run
   `python data/build_dataset.py`.
2. Run `python train/train_yolo.py --config configs/kaggle.yaml` on Kaggle.
3. Run `python eval/evaluate.py` on the test split and paste
   `eval/results/metrics_table.md` into your report.
4. Copy the numbers from your run into `docs/ACADEMIC.md` where it says
   *[your result]*.
5. Try the live camera on your own machine and record the real frame rate.
6. Justify video analysis to the committee, or remove the page.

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

## Done in the feature round (all three exercised in the browser)

1. **Road-type weighting.** Local / arterial / highway, multipliers 1.00 / 1.25 /
   1.50, producing a *priority* score kept separate from the severity label.
   Stored per inspection and shown on the result and in history.
2. **Open-defect age.** A defect register keyed by (location, class) with
   first-seen, last-seen, severity and priority; a dashboard list of open defects
   oldest first with the days each has been open, computed in SQL.
3. **Before and after.** A result with a location offers earlier inspections at
   that road; linking two records shows them side by side and resolves the classes
   the newer frame no longer contains. The rule is printed in the UI and in
   `docs/ACADEMIC.md`.

## Camera and video: what works and what does not

| Page | State |
| --- | --- |
| Camera snapshot | **Works.** Streamlit's own camera widget captures a frame, the normal inspection path runs on it, and the record is stored. Verified in a browser with a synthetic camera device. |
| Video (optional) | **Works.** A clip produces **one** inspection record for the whole clip: the most confident detection of each class across the sampled frames, each labelled with its frame number, and the severity of the worst frame. Progress bar, Stop button, and limits on size, length and analysed frames. Verified in a browser with a real 4-second clip. |
| Live camera (optional) | **Does not work in this Streamlit version.** The page, the component and the getUserMedia wiring are complete, but the component iframe never renders its content, so Start cannot be pressed. Hidden from the navigation behind `LIVE_CAMERA_ENABLED = False`. |

## Labelling page (rebuilt, working)

The labelling page was first drawn on an HTML canvas inside a custom Streamlit
component. That canvas loaded but its iframe rendered at zero height, so nothing
could be drawn. It has been **rebuilt with Streamlit's own widgets** in
`app/labelling_page.py` and is now in the navigation
(`LABELLING_PAGE_ENABLED = True`).

How it works: the photo is drawn inside a Plotly figure whose axes are the
photo's pixel coordinates, so dragging a rectangle on the photo returns the box
in pixels. A second route types the four pixel numbers directly, which is the
fallback if a browser will not drag. Boxes are stored as fractions of the image
size, so the label is still correct on the full-size photo.

Verified in a browser on 2026-12-11: dragged one box on a photo, switched class
to D40, added a second box through the form, saved, and the page advanced with
the message `Saved 2 box(es) to egypt_train_0000.txt`. The written file was read
back by Ultralytics' own label loader (`verify_image_label`): 2 instances,
classes 0 and 3, image shape 240x320, no error. The typed box came back at exactly
the pixels entered (60,120)-(200,200).

No keyboard shortcuts in this version: plain Streamlit widgets cannot receive key
presses. The buttons on the right of the page are the workflow.

The old canvas component (`app/components/annotator/`) is kept for reference and
is no longer used.

Also built: `eval/egyptian_eval.py`, which evaluates the trained model on the
labelled Egyptian set and writes a comparison table against the RDD result. It
ran end to end on three labelled synthetic images and produced real numbers; the
model behind them is the one-epoch smoke checkpoint, so the numbers mean nothing.

## Queue for the next round (approved, not built)

4. **Arabic and English UI** with a toggle. UI strings only; the documentation is
   not machine-translated. *Done and verified in the browser:
   `app/i18n.py`, a language selector in the sidebar, and an RTL stylesheet. The
   Arabic view was opened and inspected: navigation, page heading, metric labels,
   model controls and the dashboard headings all render in Arabic with a
   right-to-left layout, and switching back to English works. Coverage is
   deliberately partial - chart axis titles, expander labels, longer body
   paragraphs and the documentation stay English - and a missing translation
   falls back to English rather than showing a key.*
5. **Survey mode.** Upload a folder of photos of one road, get a ranked list by
   priority. Must reuse `app.inference`, `app.severity` and the priority logic,
   not re-implement them.
6. **Threshold trade-off view.** Precision and recall against confidence
   threshold, read from a real `eval/results/metrics.json` sweep. No invented
   curve: if no sweep file exists, the page says so.
7. **Model card page.** Training data, limits, known failure modes and how it was
   evaluated, specific rather than promotional.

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

# Smart Road Inspection Platform

Road damage detection for a final-year Computer Science project: a YOLO model
fine-tuned on RDD2022, wrapped in a Streamlit application that inspects an image,
a camera snapshot or a video, scores the damage it finds, stores the record and
prints a report.

**Read this first: there was no existing project to preserve.** This repository
was created from scratch on 11 December 2026. Every file in it was written for
this project. Nothing was inherited, so nothing was "kept" from earlier work.

**Read this second: the trained weights are here, and the numbers are measured.**
`weights/best.pt` is a YOLOv8s fine-tuned on RDD2022 for 30 epochs. That 30 was an explicit override of the 60-epoch default in `configs/kaggle.yaml`, because 60 would have run at or past Kaggle's 12-hour GPU session cap; the config keeps its 60 as the record of the default. The run's own log and every file it produced are committed in `runs/rdd2022_yolov8s_30ep/`, which records 30 of 30 epochs completed, epoch 30 the best by mAP@0.5:0.95. On the RDD2022
test split it scores mAP@0.5 0.5682 and mAP@0.5:0.95 0.2838, reported by the
training run's own evaluation and committed in `eval/results/metrics.json`; it is
not re-measured by this repository. That is the only trained checkpoint the project
has: there is no second training run, so no model-size comparison is claimed
anywhere. Nothing in this repository invents a metric, a log line or a coordinate.
Where something was not measured, the documents say **Not measured**.

## What is in the box

| Folder | What it does |
| --- | --- |
| `data/` | Turns a raw RDD2022 download (Pascal VOC XML) into a YOLO dataset: verify, convert, split per country, write `data.yaml`, report class distribution. Plus `quality_gate.py`, which scores a finished YOLO dataset on class balance, resolution, duplicates, label geometry and class mapping, and says what it would reject. Plus `make_synthetic.py`, which builds a fake dataset for testing, plus the Egyptian export and its dataset card. Plus the Kaggle notebook. |
| `train/` | Fine-tunes a pretrained YOLO model, driven by a YAML config, writing runs to a predictable path. Has a documented smoke mode. |
| `eval/` | Precision, recall, F1, mAP@0.5, mAP@0.5:0.95 overall and per class, confusion matrix, PR curve, and a markdown table you can paste into the report. |
| `api/` | The REST API: FastAPI over the same inference, severity, storage and report code the web app uses. Key-based access, a `/docs` page, and tests. See [docs/API.md](docs/API.md). |
| `app/` | The Streamlit application: 20 pages - dashboard, analytics, map and location, road condition index, road trends, roads and segments, defect register, review, risk alerts, labelling the Egyptian set, survey mode, new inspection, camera snapshot, optional video, history, reports, threshold trade-off, model card, backup and sync, about - plus a live camera page that is hidden because it does not render in this Streamlit version. |
| `desktop/` | A separate offline desktop application for Windows: opens the webcam (or a video, or a folder of photos), draws the boxes in a local window, and writes the same records to the same database. See [desktop/README.md](desktop/README.md). |
| `configs/` | `kaggle.yaml` (real training) and `smoke.yaml` (one-epoch wiring check). |
| `scripts/` | `smoke_test.sh`: the whole pipeline end to end on synthetic data. |
| `tests/` | The web and API unit tests: 151, all passing (`python -m pytest tests -q`). |
| `desktop/tests/` | The desktop application's own tests, run separately: `pytest desktop/tests` (17 passed, 1 skipped without an ONNX model). |
| `docs/` | Setup, user guide, academic documentation, testing report, the privacy and retention policy (`docs/PRIVACY.md`), and accounts and roles (`docs/AUTH.md`). |
| `TASK_STATE.md` | What is done, what is not, and what is left for you. |

## Install

Python 3.10 or newer.

```bash
git clone https://github.com/eslamhassan1322/road-inspection-platform.git
cd road-inspection-platform
python -m venv .venv
# Windows: .venv\Scripts\activate      Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
```

`requirements.txt` installs the CPU build of PyTorch, which is enough for the
application and the smoke test. For training on a GPU, install the CUDA build
first, following the selector at <https://pytorch.org/get-started/locally/>,
then run `pip install -r requirements.txt`.

## Run each stage

**1. Dataset.** Download RDD2022 from Kaggle. You need a copy that still has the
original `.xml` annotations, not one already converted to YOLO. Then:

```bash
python data/build_dataset.py --raw-dir data/raw/RDD2022 --out-dir data/yolo
```

That prints what it found, converts the boxes, splits each country into
train/val/test with a fixed seed, and writes `data/yolo/data.yaml`,
`class_distribution.json` and `dataset_report.md`. It also works as a Kaggle
notebook: `data/rdd2022_to_yolo.ipynb`.

**1b. Egyptian test set** (optional, 204 MB). RDD2022 is dominated by Japanese
imagery, so a second set of Egyptian roads is what tells you whether the model
works here. Download it, then build the four-class export:

```bash
bash scripts/download_egyptian_dataset.sh
python data/prepare_egyptian_yolo.py --zip data/raw/egyptian/RDD.v8i.yolov8.zip --out data/egypt_yolo
```

`data/EGYPTIAN_DATASET.md` is the dataset card: source, licence and the licence
conflict in the source, counts, the class mapping, and why the split is by video
and not at random.

**2. Train** (needs a GPU; a free Kaggle T4 is enough):

```bash
python train/train_yolo.py --config configs/kaggle.yaml
```

Weights land in `runs/train/road_damage/weights/best.pt`. The application looks
there first, then in `runs/smoke/smoke_run/weights/` and `weights/best.pt`, so a
finished run needs no configuration.

**3. Evaluate:**

```bash
python eval/evaluate.py --weights runs/train/road_damage/weights/best.pt \
    --data data/yolo/data.yaml --split test --out-dir eval/results
```

Writes `metrics.json`, `metrics_table.md` and the figures.

**4. Application:**

```bash
streamlit run app/streamlit_app.py
```

**Prove the wiring without a GPU or the real dataset** (about two minutes):

```bash
bash scripts/smoke_test.sh
```

## Where the weights go

The application looks for weights itself, in this order, and no code change is
needed for any of them:

```
runs/train/road_damage/weights/best.pt     <- what train/train_yolo.py writes locally
weights/best.pt                            <- drop a downloaded Kaggle best.pt here
models/best.pt
runs/**/weights/best.pt                    <- the newest one from any other run
runs/smoke/smoke_run/weights/best.pt       <- smoke only: used when nothing else exists
```

When the smoke checkpoint is the one loaded, the sidebar says **Smoke-test
weights** in an orange box, because those detections check the wiring, not the
model. You can also type any path into **Weights path** in the sidebar. `*.pt`
files are in `.gitignore`: weights are never committed.

## Desktop application (offline camera)

`desktop/` is a second front end for the same detector, built for a laptop on a
road with no internet. It opens the webcam in a local window, draws the boxes
with class and confidence, and saves the session through the same
`app/database.py`, so a session recorded there appears in the dashboard, the
history and the reports.

On Windows, double-click **`desktop/Setup (first time).bat`** once (it needs the
internet that one time), then **`desktop/Start Road Inspection.bat`** every time.
On macOS or Linux:

```bash
pip install -r desktop/requirements-desktop.txt
python desktop/run_desktop.py                    # webcam
python desktop/run_desktop.py --video road.mp4
python desktop/run_desktop.py --folder photos/
```

It needs a model at `desktop/models/best.onnx` (export one with
`python desktop/export_model.py`) or a `.pt` checkpoint, which it loads through
the same `app.inference` code as the web application. If neither exists it says
so in the window rather than showing invented boxes. The full guide, including the
Arabic quick start, is in [desktop/README.md](desktop/README.md).

## REST API

The model is also reachable over HTTP, for a phone app, a script or anything that
is not Streamlit:

```bash
python -m api.mint_key --label inspector        # prints a key once
export RIP_API_KEYS="inspector:read+write:THE-KEY"
uvicorn --factory api.main:create_app --host 127.0.0.1 --port 8000
```

Then <http://127.0.0.1:8000/docs>. One image in, one stored inspection out:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/analyze \
  -H "Authorization: Bearer $KEY" -F "file=@road.jpg" -F "location=Ring Road"
```

Full details, including what the API deliberately does not do yet (no user
accounts, no roles, no rate limiting), are in [docs/API.md](docs/API.md).

## Backup, restore and moving records

The inspection records are the only thing in this project that cannot be rebuilt
from code, so copies are not an afterthought:

```bash
python -m app.backup                  # copy now, verified before it is trusted
python -m app.backup list             # what copies exist
python -m app.backup verify FILE      # open it and count its rows
python -m app.backup restore FILE     # asks first, and keeps the file it replaces
python -m app.backup prune --keep 30  # drop the oldest beyond a limit
```

A copy is taken with SQLite's own online backup API, not with a file copy, so it is
consistent even while the application is running. The database is also copied
automatically before any change to its structure.

The same actions are on the **Backup and sync** page, which adds two things the
command line cannot: a download button, because a backup that only exists on the
laptop that failed is not a backup, and a restore that needs the word RESTORE typed
into a box rather than a click.

**Moving records between machines.** A laptop working offline writes to its own
database. A bundle is a JSON file of its records, their detections and their tracked
defects, and importing one **only adds**: a record that is already there is skipped,
never changed, so a merge cannot overwrite a result somebody reviewed. Every record
carries a random `record_uid`, because local row ids collide across databases.

Not carried by a bundle in this version: reviews and their audit trail, alerts,
surveys, roads and segments, and the link from a repaired defect to the inspection
that resolved it. Importing is one-way; there is no two-way sync.

## Design decisions worth knowing

**Four classes, not five.** RDD2022 annotates D00, D10, D20 and D40. Some
Kaggle copies are already converted to YOLO with an extra `other corruption`
class, and those are the most downloaded ones. This project keeps the four
classes the specification names, and the pipeline drops and counts anything
else it meets (D01, D11, D43, Repair...) rather than silently mixing it in. If
you use a pre-converted copy, filter the fifth class out; the cleaner route,
which this pipeline takes, is a copy that still has the XML files.

**Split inside each country.** A global shuffle can leave a country with two
validation images. Splitting per country guarantees every country appears in
train, validation and test, which is what makes a per-country discussion
possible.

**Three splits.** Validation drives early stopping and is used repeatedly, so it
is slightly optimistic. Test is touched once, for the number that goes in the
report.

**The severity score is a rule, not a model.** RDD2022 has no severity labels,
so no classifier can be trained on it. `app/severity.py` combines damage
category, box area relative to the frame, confidence and defect count into a
0-100 score with two documented floor rules, and every constant is named. It is
an AI-assisted preliminary indicator, never a certified engineering assessment.

**Images are not stored by default.** The project plan says uploaded images are
not retained. The application keeps them in memory, and stores a compressed copy
only when you tick **Keep this image with the record**. The detection records,
categories, confidences, severity and location text are always stored in SQLite
so the history and dashboard survive a restart.

**No fabricated numbers anywhere.** Empty database shows zeros. Missing weights
show an explanation. `make_synthetic.py` exists to test the code, and its data
must never be used to report accuracy.

**A defect is counted once, not once per frame.** A video clip produces one record,
and inside it `app/tracking.py` follows each box from frame to frame, so a pothole
seen in twenty frames is one defect with a first and last frame. Before tracking, a
clip kept only the most confident box of each class, which merged two potholes of
the same class into one. A detection that appears in a single frame is reported
separately and is not counted as a defect.

**A defect is a thing, not a row of text.** The register gives every defect its own
identity, the coordinate of its first sighting (an anchor that never moves), every
inspection that recorded it, and a status history that is appended and never
rewritten - the database itself refuses an edit to it. Two sightings are the same
defect only when the distance between them is within the sum of their recorded
accuracies; when the evidence is thinner than that, the system proposes and a person
decides, and the visit records which of the two it was. A defect that stops being seen
is **Potentially Repaired**, never repaired: a confirmed repair needs a person and a
piece of evidence.

**A coordinate is only as good as the accuracy beside it.** When the camera or device
recorded a horizontal accuracy, or the time the fix was taken, both are stored with the
record. When it did not, they are stored as absent and the map draws that record as a
hollow marker instead of a filled one, so a weak fix never looks like a strong one.
Nothing is filled in: no accuracy is estimated and no coordinate is invented.

**A confidence band is not a risk score.** Every detection carries High, Medium or Low
for how sure the detector was about that box, in the result table, the CSV, the PDF and
the API. The bands are this project's own thresholds on a measured precision-recall
curve, and every place they appear says what they are not: not a risk score, not a
probability that the damage exists, not a priority.

**A photo's quality verdict is stored with its record.** Blur, brightness, glare and
resolution are measured before inference. The warning used to live only on screen
and vanish with the page, so a record could not later say its own photo was blurred;
the verdict and the numbers are now columns on the inspection row.

## Troubleshooting

**"Model inference is unavailable"** - there is no `best.pt` where the app looks.
Train first, or put a checkpoint at `weights/best.pt`. Check the path shown in
the sidebar and on the About page.

**`ModuleNotFoundError: ultralytics`** - the requirements were not installed in
the active environment. Activate the virtual environment and run
`pip install -r requirements.txt`.

**Training stops with "Dataset file not found"** - `data/yolo/data.yaml` does
not exist yet. Run the data stage first; the error prints the exact command.

**The data stage finds 0 images** - the folder layout is different from what the
script expects. Point `--raw-dir` at the folder that directly contains the
country folders (for example `.../RDD2022/RDD2022`).

**Training is killed on Kaggle for memory** - lower `batch` in your copy of the
config (16 -> 8), or use `yolov8n.pt` instead of `yolov8s.pt`.

**The dashboard is empty after restarting** - the database lives at
`data/app/inspections.db`. If you deleted that file, the history is gone; it is
excluded from git on purpose.

**Live camera page says the component is missing** - `app/components/live_camera/`
must exist. Live mode is optional; every other page works without it.

**Camera permission denied** - the browser needs HTTPS or `localhost`. Opening
the app by IP address over plain HTTP blocks the camera.

## Licence

Code: MIT. The dataset and the Ultralytics package have their own licences, and
`LICENSE.md` explains both. Read it before you publish anything built on this.

# Academic documentation

The eighteen sections the specification asks for. Every number states the file it
came from and whether it was measured here or by the training run itself; where
the project has not measured something, the text says so instead of containing a
plausible-looking figure. The run's own evaluation of the shipped checkpoint is
committed at `runs/rdd2022_yolov8s_30ep/eval/metrics.json` and summarised in
`eval/results/metrics.json`. Nothing here is invented.

---

## 1. Introduction

This project builds an AI-assisted road inspection platform. A deep learning
object detector, fine-tuned on a public road damage dataset, finds four kinds of
surface defect in photographs; the application around it scores the result,
stores it, and produces a report. The purpose is to move part of routine road
condition surveying from a purely manual process to a repeatable, searchable one.

## 2. Problem Statement

Road defects are found late. Inspection is manual, expensive, and usually
reactive: a defect is repaired after it has been reported or after it has caused
damage. Records, when they exist, are photographs in a folder with no structure,
so the same stretch of road can be reported repeatedly without anyone noticing
the pattern. There is no cheap way to answer "which of the roads I surveyed this
month are worst?"

## 3. Project Motivation

Road safety in Egypt is a live public concern, and the El Warraq Ring Road
incident of 25 November 2026 is a recent and serious example of why road safety
and preventive infrastructure monitoring matter. It is used here only as
motivation for the wider problem. The investigation attributed that incident to
a traffic collision and its consequences; **this project does not claim that road
damage caused it, and it does not claim to predict accidents.** What it offers
is one component of the wider problem: cheaper, more systematic identification
of surface damage so that maintenance can be prioritised earlier.

## 4. Proposed Solution

A web application in which an inspector submits a road image (or a camera frame,
or a video), a YOLO detector locates and classifies damage, a transparent rule
converts the detections into a Low/Medium/High severity indicator, and the record
is stored in a local database with its location text. A dashboard aggregates the
records; a history view supports searching, filtering and prioritisation; a
report module exports CSV, JSON and PDF.

## 5. Project Objectives

1. Convert RDD2022 into a reproducible YOLO training set with a documented split.
2. Fine-tune one pretrained YOLO detector to recognise D00, D10, D20 and D40.
3. Evaluate it with precision, recall, F1, mAP@0.5 and mAP@0.5:0.95, overall and
   per class, with a confusion matrix and precision-recall curve.
4. Implement a documented, non-opaque severity indicator.
5. Deliver an application that stores inspections, survives a restart, and
   exports reports.
6. Meet the accessibility points named in the project plan (WCAG 2.2 AA).

## 6. Literature Review

Object detection moved from region proposals to single-stage regression with
YOLO (Redmon et al., 2016), which trades a little accuracy for real-time speed by
predicting boxes and classes in one pass. The YOLO family has been revised
repeatedly since; this project uses the Ultralytics YOLOv8 implementation
(Jocher et al., 2023), whose training and validation pipeline is well documented
and runs on a single consumer GPU.

Road damage detection has its own benchmark lineage. The Crowdsensing-based Road
Damage Detection Challenge produced RDD2020 and RDD2022, multi-country datasets
with Pascal VOC annotations (Arya et al., 2022), and the challenge results show
that fine-tuning a pretrained detector reaches usable accuracy on this task
without a large custom architecture. That finding is why this project fine-tunes
rather than trains from scratch.

The annotation format descends from Pascal VOC (Everingham et al., 2010), which
stores absolute pixel corners in XML; YOLO stores normalised centres and sizes in
text files. The conversion between the two is the first engineering task here.

On the interface side, the accessibility requirements follow the Web Content
Accessibility Guidelines 2.2 (W3C, 2023), specifically the success criteria on
non-text content, use of colour, contrast and keyboard operability.

## 7. Dataset Description

RDD2022 contains road images from six countries (Japan, India, the Czech
Republic, Norway, the United States and China), annotated with bounding boxes for
four damage categories:

| Code | Meaning |
| --- | --- |
| D00 | Longitudinal crack |
| D10 | Transverse crack |
| D20 | Alligator crack |
| D40 | Pothole |

The download is roughly 13 GB. It is **not** included in this repository: the
dataset has its own licence and is downloaded separately (see `LICENSE.md`).

Two practical facts that shaped the implementation:

* The most downloaded RDD2022 copy on Kaggle is already converted to YOLO and
  carries an extra `other corruption` class. This project keeps the four classes
  the specification names, so it needs a copy that still has the XML annotations,
  or the fifth class filtered out of a converted copy.
* The official test folders for the challenge contain images without
  annotations, so a held-out test split has to be carved out of the annotated
  images. This project does that inside each country.

## 8. System Architecture

Ten responsibilities, ten places:

| Responsibility | Module |
| --- | --- |
| Data management | `data/verify_rdd2022.py` |
| Data preprocessing | `data/convert_voc_to_yolo.py`, `data/split_dataset.py`, `data/build_dataset.py` |
| Model training | `train/train_yolo.py`, `configs/*.yaml` |
| Model evaluation | `eval/evaluate.py` |
| AI inference | `app/inference.py`, `app/video.py` |
| Severity assessment | `app/severity.py` |
| Database management | `app/database.py` |
| Backend | `app/config.py`, `app/camera.py` |
| Frontend | `app/streamlit_app.py`, `app/design.py`, `app/visualise.py` |
| Reporting | `app/reports.py` |

Data flows one way: raw XML to YOLO labels to a trained checkpoint to detections
to a severity indicator to a database row to a report. No stage re-derives a
number that a later stage needs from a different source.

## 9. Data Preprocessing

1. **Verification.** Every image is paired with its XML, every XML is parsed,
   every class name is checked against the four allowed codes, every box is
   checked for a positive width and height, and every image is opened to confirm
   it is readable. Problems are counted and printed, not hidden.
2. **Conversion.** Pixel corners become normalised centre/size, clipped to the
   frame. Degenerate boxes are dropped and counted; unknown class names are
   reported rather than silently discarded. An image with no boxes gets an empty
   label file, which YOLO treats as a background example.
3. **Splitting.** Each country is shuffled with a fixed seed and divided into
   train, validation and test. Splitting inside each country keeps every country
   in all three sets, which a global shuffle cannot guarantee.
4. **Manifest.** `data.yaml`, `class_distribution.json` and `dataset_report.md`
   are written, so the dataset can be described in the report without manual
   counting.

## 10. Model Selection

One model, not a comparison. YOLOv8 was chosen because it is the current
Ultralytics release with maintained training code, mature export paths and
documentation, and because the fine-tuned small variants fit a free Kaggle T4.
The starting point is `yolov8s.pt`: small enough to train 60 epochs inside the
weekly Kaggle quota, large enough to keep thin cracks detectable. `yolov8n` is
used only for the smoke test, where speed matters and accuracy does not.

No hyperparameter search was performed. That is a deliberate scope decision: the
project is a platform, not a tuning study, and a documented default
configuration is easier to defend than a table of trials.

## 11. Model Training

- Transfer learning from COCO-pretrained weights, which is standard for a dataset
  of this size.
- 640 px images, batch 16, up to 60 epochs, early stopping after 15 epochs
  without improvement, seed 0, AdamW chosen automatically by Ultralytics.
- Augmentation left close to the defaults: heavy rotation or vertical flipping
  would teach the model that a longitudinal crack is sometimes transverse.
- The run folder holds `weights/best.pt`, `weights/last.pt`, `results.csv`
  (one row of metrics per epoch), `args.yaml` and the training plots.
- **Training was not run in the environment that built this repository** (no
  GPU). It was run on Kaggle for 30 epochs, an explicit override of the config's
  60 because 60 would have run at or past Kaggle's 12-hour session cap, and every
  file it produced is committed at `runs/rdd2022_yolov8s_30ep/` - its
  `args.yaml`, `results.csv`, `run_log.json`, curves and test-split evaluation -
  beside the checkpoint at `weights/best.pt`. The numbers it reported for itself
  are summarised in `eval/results/metrics.json`, marked there as the run's own
  rather than a re-measurement here. Re-evaluating that checkpoint in this
  repository is what produces a number this repository can stand behind on its
  own.

## 12. Model Evaluation

Measured on the held-out test split, overall and per class:

| Metric | What it means |
| --- | --- |
| Precision | of the boxes reported, the share that were real. Low precision means false alarms. |
| Recall | of the real defects, the share that were found. Low recall means missed damage, the expensive error here. |
| F1 | harmonic mean of the two, useful because the two trade against each other. |
| mAP@0.5 | mean average precision at 50% box overlap. The headline number in the RDD2022 challenge papers. |
| mAP@0.5:0.95 | the same averaged over ten overlap thresholds from 0.5 to 0.95. Stricter, rewards tight boxes. |

`eval/evaluate.py` also copies the confusion matrix and the precision-recall
curve from the validation run, and writes `metrics_table.md` for direct pasting.

**Overall result, RDD2022 test split:** precision 0.6182, recall 0.5368, F1 0.5746,
mAP@0.5 0.5682, mAP@0.5:0.95 0.2838.

**Per-class result, the same split:**

| Class | Precision | Recall | F1 | mAP@0.5 | mAP@0.5:0.95 |
| --- | --- | --- | --- | --- | --- |
| D00 longitudinal crack | 0.6391 | 0.5656 | 0.6001 | 0.5961 | 0.3228 |
| D10 transverse crack | 0.5990 | 0.5388 | 0.5673 | 0.5550 | 0.2603 |
| D20 alligator crack | 0.6513 | 0.6278 | 0.6393 | 0.6641 | 0.3558 |
| D40 pothole | 0.5834 | 0.4149 | 0.4849 | 0.4578 | 0.1963 |

**Where these numbers come from, and what they are not.** They are the Kaggle
training run's own evaluation of the shipped checkpoint `weights/best.pt`
(sha256 `288b620ae443…`) on the RDD2022 test split, at 640 px, confidence 0.001
and IoU 0.6. That is the evaluation protocol, not the application's operating
point, which defaults to 0.25, so these are not the figures the application shows
at its default settings. The run's own file is committed at
`runs/rdd2022_yolov8s_30ep/eval/metrics.json`, with `eval/metrics_table.md` beside
it, and the summary this documentation quotes is `eval/results/metrics.json`.
They were produced by that run, not re-measured in this repository:
`eval/evaluate.py` here has only been run on synthetic data. Re-running it on this
checkpoint and this split is the open item, and it is the only thing that would
make the numbers a measurement of this repository rather than a report from the
run.

A number that cannot be traced to a run of this code does not belong in the
report, and neither does one whose provenance is left unnamed. These four rows are
traceable to the run folder above; if any of them is ever quoted without that
sentence, it becomes a figure nobody can check.

### 12a. Severity and priority are two numbers, on purpose

Severity answers "how bad is the damage". It comes from the four inputs the
specification lists: category, box area relative to the frame, confidence and the
number of defects, with two documented floor rules (a confident pothole is never
Low; damage covering 5% or more of the frame is at least Medium).

Priority answers "how much does it matter here". It multiplies severity by the
road type, because the same defect is more dangerous where vehicles are faster:

| Road type | Multiplier | Reasoning |
| --- | --- | --- |
| Local street | 1.00 | Low speeds, light traffic: the damage matters, the exposure is smaller. |
| Arterial road | 1.25 | Higher speeds and heavier traffic than a local street. |
| Highway | 1.50 | High speeds: a defect here can cause a loss of control, not just a bump. |

Priority is capped at 100. **The multipliers are an assumption.** The
specification supplies no values, so these are stated here and in
`app/severity.py` rather than buried in the interface, with the reasoning for
each written next to it. Severity is never overwritten by priority: the severity
label on a record describes the damage alone, which is what makes it defensible
if an examiner asks how it was produced.

### 12b. The open-defect register and how a defect is closed

Every inspection that has a location adds the classes it detected to a register,
one row per (location, class), carrying the first time it was seen, the last time
it was seen, its severity and its priority. That is what makes "how long has this
been open" answerable, and it is the number that drives maintenance order.

**The resolution rule, stated once:** a defect is resolved when a later
inspection, explicitly linked by the inspector to the earlier record at the same
location, finds no detection of that class anywhere in its frame above the
confidence threshold in use. A class that is still detected stays open and its
last-seen date moves forward. Nothing is closed because time passed, and two
visits are never assumed to be the same road.

Locations are matched on a normalised key - trimmed, lowercased, internal
whitespace collapsed - while the text the inspector typed is kept for display.
"Ring Road" and "ring  road" are therefore the same place without forcing a rigid
list. No text is geocoded: a location string never becomes a coordinate.

Coordinates are stored separately and only when there is a real source for them -
the photo's own EXIF GPS block, a value typed by the inspector, or (on a device that
takes a fix) a live position - and each record keeps which of those it came from.
An inspection without a coordinate is a normal record: it is counted on the map page
and left off the map, never placed by guesswork.

A coordinate also carries what is known about how good it is: the horizontal accuracy
in metres when the camera or device recorded one, and the time the fix was taken (read
from the photo's EXIF GPS timestamp). Both are optional and both are stored as absent
when nobody recorded them, never as a comfortable default. The map draws a record with
a recorded accuracy as a filled marker and one without as a hollow marker of the same
colour, and its table says "not recorded" rather than leaving a blank that reads as
fine. The accuracy bands - 10 m or better, 10 to 50, 50 to 200, worse than 200 - are
this project's own words, not a surveying standard.

## 13. Web Application Implementation

Nineteen pages are in the navigation: Dashboard, Map and location, Road condition
index, Road trends, Roads and segments, Defect register, Review, Risk alerts, Labelling
(Egyptian set), Survey mode, New inspection, Camera snapshot, Video (optional), History,
Reports, Threshold trade-off, Model card, Backup and sync, and About. An eighteenth page, Live camera, is written but hidden behind a flag because its
component does not render in this Streamlit version; that is recorded in the testing
report rather than presented as a working feature.

- The dashboard is SQL aggregates over the inspection table. An empty database
  shows zeros, never example data.
- The inspection path validates the file (type, size, readability, minimum
  dimensions), runs the detector, draws the boxes, scores the severity, and
  stores the record in one transaction.
- Images are held in memory. A compressed copy is stored only on explicit
  opt-in, which is what lets a report contain its pictures without abandoning the
  "no permanent image storage" aim by default.
- History supports severity, category and text filters, two orderings, opening a
  record and deleting it behind a confirmation.
- Reports are generated from stored records only, so a report cannot disagree
  with the dashboard.

## 13b. Survey mode, threshold view and model card

These three exist because a single inspection answers "what is in this photo" and
none of the questions a maintenance engineer or an examiner actually asks.

**Survey mode.** One photo of one pothole is not a condition survey. A survey
groups the photos of one pass along one road, analyses them in one press, and
reports the pass: how many photos, how many defects, of which class, how bad the
worst one was, and where it is. The design decision worth defending is where the
numbers come from: every figure on the summary is a SQL aggregate over the stored
inspection rows (`database.survey_summary`), never a value accumulated in the page.
A summary kept in the page would drift the moment a record was deleted or a second
batch was added in a later session; an aggregate cannot. Every photo also keeps its
own record, report reference and defect-register entry, so a survey is a view, not
a container - deleting it loses nothing.

**Threshold trade-off.** The application ships with a default confidence threshold,
and a threshold is not a constant to be defended by taste. It trades precision
against recall: raise it and the detector stops reporting uncertain damage, so
fewer false alarms and more missed defects. The page plots precision, recall and F1
measured at each threshold on the same validation split, marks the threshold in use,
and states plainly when the best measured F1 sits elsewhere. Two implementation
points are worth defending. First, the numbers come from a sweep file that records
its weights, dataset and split, and the page prints them, because a curve measured
on other weights is not evidence about the weights in use. Second, the sweep reads
the measured precision-recall curve rather than calling validation once per
threshold: Ultralytics reports mean precision and recall at the point where F1
peaks, so re-running validation with a different `conf` returns the same numbers - a
bug this project hit and documented, and one that would have produced a convincing
flat line labelled as a measurement.

**Model card.** A model card is a statement of intended use and limits, and it is
only worth reading if it cannot drift from the model. This one is generated by
`eval/model_card.py` from the artifacts on disk - the training arguments, the
dataset report, the evaluation metrics, the threshold sweep and the Egyptian
evaluation - so the page and the committed `docs/MODEL_CARD.md` are built from one
function. Every section whose source file is missing is printed as **Not measured**.
That is the important design choice: an omitted section reads as "fine", and a
template with plausible placeholders is how a project ends up claiming numbers it
never measured.

## 13c. Offline desktop application

`desktop/` is a second front end for the same detector, for a laptop on a road with
no network. It opens a camera, a video or a folder of photos, draws the boxes with
class and confidence in a local window, and saves the session through
`app/database.py`, so the web dashboard, history, reports and defect register see
the same records. Two models of inference are supported: an exported ONNX file
(`desktop/export_model.py`) for a machine without PyTorch, and a `.pt` checkpoint
loaded through `app.inference.DamageDetector`, the same code the web application
uses. The desktop app is deliberately a consumer of the shared modules, not a copy
of them: two implementations of the same detection path would be two places for the
numbers to disagree, which is exactly how the red/blue channel defect described in
the testing report reached both front ends at once and was fixed in one place.

## 13d. Road identity, version stamps and trends

**Why a road needs an identity.** The first version of this project grouped a road by
the location text an inspector typed, normalised to lower case with collapsed spaces.
That is enough to join "Ring Road" with "ring  road", but it is still a string: a
typo, an abbreviation or a different transliteration splits one carriageway into two
histories. The project therefore keeps roads and road segments as records of their
own. A road has a name, a normalised key that is unique, a district and a road type;
a segment belongs to a road, carries a label and optionally a start and end
coordinate. An inspection may point at a segment, and the trends page can group by
that segment instead of by text. Nothing is geocoded and no coordinate is invented: a
segment without coordinates simply has none.

**Why every inspection carries a version stamp.** A stored detection is only
reproducible if the record says what produced it. Each inspection stores the
application version, the model version label, the dataset version label, a checkpoint
identifier made of the file name and the first eight characters of its SHA-256, the
confidence threshold, the image size and the timestamp. The checkpoint hash is what
distinguishes two files both called `best.pt`. When a version file does not exist the
stored value is the word `unversioned`, not a plausible-looking guess: a record that
says "unversioned" is telling the truth, and a fabricated version would be worse than
no version at all.

**Why the trend page refuses to say "repaired".** A class that the latest inspection
does not detect is reported as "not detected in the latest inspection". The model
missing a crack is not evidence that somebody fixed it; absence of evidence is being
reported as absence of evidence. The repair claim is reserved for the human review
workflow, where a person confirms it, and the wording is enforced in code with a test
that asserts the word never appears in the computed status.

## 13e. Human review, and why the model's rows are never edited

A detector's output is a claim. A review workflow lets a person accept it, reject it,
change the class or move the box, and - separately - confirm that a defect was
actually repaired. Three decisions make that defensible.

**Decisions live beside the output, not on top of it.** The `detections` table is
never updated by a review. A decision is a row in `detection_reviews` keyed by the
detection, and every decision also appends a row to `reviews` with the reviewer's name,
the timestamp, the action, and the before and after state. That append-only trail is
what lets somebody ask months later who changed what and on what basis, and it is why
"reject" is a fact about a person's judgement rather than an erasure of the model's
output.

**Nothing unverified enters training.** `verified_training_rows()` returns only
detections a person explicitly confirmed, with a named reviewer. Rejected detections
and corrections are excluded, because a correction is one person's claim and has not
been checked by a second reviewer. No training script consumes that function
automatically; a training run has to ask for it.

**"Repaired" is a human claim.** The model not detecting a class is not evidence that
anybody fixed anything, which is why the trends page reports "not detected in the
latest inspection" and only the review page's confirm-repair action sets a defect to
repaired, recording who said so. This distinction is the difference between a system
that reports what it saw and a system that quietly asserts work was done.

## 13f. Risk alerts, and the claim they deliberately do not make

An alert turns a measurement into something a supervisor can act on: it names a place,
carries a severity and a priority, and moves through four statuses - Pending, Under
Review, Action Required, Resolved. Every move is appended to `alert_events` with the
name of the person who made it, and a change without a name is refused, because an
alert marked Resolved by nobody is not a record of anything.

The claim it does not make is the important design decision. This project has no crash
data, no traffic counts and no exposure measures, so it cannot say that a defect raises
the risk of an accident, and the page says so in its own words. An alert means "this
stretch needs attention before the others", which is a maintenance judgement derived
from the severity and priority rules, both of which are documented and both of which
are project assumptions rather than civil-engineering standards.

Alerts are also not created automatically. `alert_candidates()` computes the
high-severity records at a place with no open alert, and a person presses the button
that raises one. A register that fills itself with machine-written obligations is a
register nobody trusts.

## 13g. The defect register: is this the same pothole?

The first version of the register kept one row per (location text, class). It answered
"how long has something been open at this place", but it merged two potholes of the
same class on one street into a single row and it could not say whether a later
sighting was the same defect. The register now keeps one row per defect.

**Identity.** A defect has a random identifier, an anchor coordinate taken from its
first sighting, and a list of visits. The anchor is written once and never moved: a
later sighting adds evidence, it does not rewrite where the defect is.

**Matching, and its limit.** A new sighting joins an existing defect of the same class
only when the distance between them is within the sum of the two recorded accuracies -
two 8 m fixes can be 16 m apart, two 100 m fixes 200 m apart. There is deliberately no
minimum distance and no default accuracy: if either accuracy is unknown, no distance is
justified and nothing matches automatically. Two candidates inside the justified
distance are never chosen between; the system refuses and says why.

**A person's decision.** When the evidence is thin the system proposes the near misses
- same class, within 200 m - and a person links them. That visit is stored with
``match_kind = manual`` and the person's name, so the register can always distinguish
what it decided from what somebody decided. A duplicate row created by that inspection
is marked as merged into the surviving defect and drops out of the counts; it is not
deleted.

**Statuses and their history.** New, Existing, Under Review, Potentially Repaired,
Confirmed Repaired. Every change is appended to a table that the database refuses to
update or delete (two triggers, not a convention). A defect that a linked later
inspection does not find becomes Potentially Repaired, because losing sight of a defect
is not evidence that somebody fixed it. Confirmed Repaired needs a person, a note and a
piece of evidence, and the evidence is stored with the status change.

**What this does not claim.** The matching rule is a distance test, not a measurement of
identity: two different potholes 5 m apart with 3 m accuracies can satisfy it, and one
pothole photographed from two positions 40 m apart with 5 m accuracies will not. The
rule is honest about what the data can support, and the interface shows every automatic
match as automatic so a reviewer can disagree with it.

## 13h. Confidence bands, and what they are not

Each detection carries a band: High at 70% confidence and above, Medium from 45% to
70%, Low below 45%. The thresholds are this project's own reading of the measured
precision-recall curve on the RDD2022 test split, and they are printed wherever the
bands are shown. A band says how sure the detector was about that box. It is not a risk
score, not a probability that the damage is real, and not a priority: severity and
priority are separate documented rules in ``app/severity.py``, and the interface says so
next to the table.

## 13i. Frame, survey and road: the same arithmetic on different evidence

The Road Condition Index is one formula - four weighted components, weighted by road
type, clamped to 0-100 and banded - but it is asked to answer three different questions,
and until this change it answered them with the same words.

A **frame score** answers "how bad does this photo look". A **survey score** answers
"how bad was this pass along the road". A **road score** answers "what is the condition
of this road". The arithmetic is identical at all three levels, and that is deliberate:
the same number means the same thing about the same evidence, so a reader who learns the
formula once can check any of the three. What differs is how much evidence the number
rests on, and that is what the labels carry:

* `rci.frame_score(record)` - one inspection, always provisional;
* `rci.survey_score(records)` - the inspections of one survey, always provisional,
  because one pass along a road is still one afternoon;
* `rci.score_road(records)` - every inspection of a road, provisional until the coverage
  rule below is met.

**The coverage rule.** A road score is called a road score only when at least three
inspections on at least two different days stand behind it. Below that it is a
*provisional road score*, and the interface says how many inspections and how many days
it has and what is missing. The rule exists because the index averages defect load
across the inspections it is given: damage that fills one frame can be a single local
defect, and one afternoon is one visit however many photos were taken. Counting distinct
days as well as inspections is what stops a burst of shots at one pothole from becoming a
road's condition.

**Why the number is not changed.** A score is a function of the records, and the records
did not change. The level is derived when the score is read, so no stored score is
rewritten and no record's number moves. The distinction is carried in `level`,
`level_label`, `coverage`, `provisional` and `label`, and the interface shows
`score type` and `evidence` beside every row of the ranking.

**What this is not.** It is not a change to what the index measures, and it is not
evidence that three inspections on two days is the right threshold. That number is this
project's own minimum, chosen so that a single visit cannot pass as a road's condition;
limitation 12 records that it is not validated.

## 13j. The dataset quality gate: numbers about the data

A detection metric measures the model. It says nothing about the data the model was
trained and scored on, and every one of those properties can silently flatter or destroy
a result: one class with ten examples, images so small that damage is a few pixels wide,
the same frame in training and in test, a box outside its image, or a label set that
covers two of the four classes the model predicts. ``data/quality_gate.py`` measures
those and applies a floor to each.

**What it measures.**

- *Class balance*: instances and images per class per split, images with a label file and
  no boxes, and the majority-to-minority instance ratio.
- *Resolution*: the short side of every image, the distinct sizes, and the share below
  the floor.
- *Duplicates*: a 64-bit difference hash proposes candidate pairs, and a 32x32
  correlation confirms them. The two stages matter: at 8x8 two unrelated roads often hash
  within a few bits of each other, because most of a road photo is road. Exact duplicates
  (same bytes) and the same picture saved twice are reported separately, and a duplicate
  that straddles a split is treated as leakage, because a frame the model trained on is
  then being scored in test.
- *Labels*: boxes outside the image, zero-size and sub-threshold boxes, class ids outside
  the list, unparseable lines, one box annotated twice, boxes covering most of the frame,
  images with no label file, and label files with no image.
- *Class mapping*: how the dataset's own classes line up with the model's four, which
  model classes have no ground truth here, and how many instances come from a source
  class that maps onto more than one model class (a generic crack covering D00, D10 and
  D20, whose union rule has to be stated beside every number).

**What it does not measure.** Whether a box sits on real damage. That needs eyes, so the
gate produces a fixed, seeded sample of images and a contact sheet with the boxes drawn,
and the report says the human step is owed rather than done.

**What it would reject, and why.** A reject is a defect, not a preference: byte-identical
images, a duplicate across splits, an image with no label file, an invalid box, a class id
outside the list, a split whose classes are more than eight to one apart, or a dataset
with no images. Warnings are facts a person should see but not defects: a class with no
ground truth, small images, small splits, one box annotated twice. The gate names the
files in every case, so the fix is a list rather than an investigation.

**Run on the Egyptian export** (`docs/DATASET_QUALITY.md` has the full table), the gate
reported 1,349 images and 3,131 boxes, no invalid boxes, no missing label files, an
imbalance ratio of 1.03, and no duplicates at all. It also reported the two facts that
decide how the set may be used: D10 and D20 have no ground truth at all, and 1,542 boxes
(49% of the set) come from the single `Crack` class, which the evaluation rule spreads
over D00, D10 and D20.

The duplicate check earned its second stage on this dataset. Two frames of one video,
four frames apart, hash identically because the camera was stationary; the first version
of the gate called them the same picture saved twice and would have had a real test frame
deleted. The 32x32 correlation put them at 0.95 and their mean absolute pixel difference
at 13.7 of 255, so they are two frames, not a duplicate, and the rule now requires the
correlation before anything is called one.

## 13k. Two-way sync: convergence without a clock

The desktop application works offline, so records travel between machines as bundles, in
both directions. The design question is not how to copy rows but how to decide, without a
coordinator and without trusting anyone's clock, whether two rows are the same fact and
what to do when they disagree.

**Convergence** here means the two databases hold the same set of facts, not the same bytes
or the same row order. Every fact carries an identity: a stored uid for rows a person can
edit, and a content-derived key for rows that are written once and never edited (which two
of the tables enforce with triggers). Because identity is a property of the fact rather
than of the machine, a merge is a set union per identity, and the same merge run in either
direction reaches the same set. That is asserted in `tests/test_sync_v2.py`, not assumed.

**Order-independence** follows from three properties: nothing is overwritten, so a second
arrival cannot change what the first left; a disagreement is written down rather than
resolved, so conflicts accumulate instead of competing; and append-only history is
deduplicated by content, so the same review or event arriving twice is one row.

**The clock is not allowed to order facts.** A timestamp is produced by the machine that
did the work, and a laptop's clock can be wrong or can move backwards; ordering by it is
how a merge silently loses the newer edit. Timestamps are therefore displayed, and they
order events within one machine's own history, where one clock produced them all. Across
machines, identity decides sameness and a conflict decides disagreement; display order uses
each device's monotonic sequence. The cost is deliberate: a merge can leave two versions of
one fact side by side, flagged, until a person resolves them. That is slower than
last-writer-wins, and it is the reason a sync cannot quietly rewrite a reviewed result.

**Three contested states.** Two review decisions about one detection keep both audit rows,
flag the detection, and leave it out of the training export until a person resolves it -
because a contested decision is not a label. Two defect statuses keep both events; the
later one is the status, and a tie at the same recorded second is not broken by a guess but
reported. Two machines naming the same pothole are never merged automatically: the import
proposes a merge using the register's own evidence rule (anchors within the sum of the
recorded accuracies, no floor, no default) and a person decides.

**What this is not.** It is not a distributed system with consensus, and it is not a
transport: a bundle is a file a person moves. It is a merge whose every decision is either
a fact with an identity or a disagreement with a name attached.

## 13l. Along the road: a projection, and what it is not

A record's position on a road used to be two coordinates and nothing else, so the distance
between two sightings was a straight line between two fixes. On a bend that line is short -
a right-angled bend costs more than a fifth of the length - and the same line decided whether
a fix belonged to the road at all.

A segment now carries a **path**: an ordered list of points, two of them being the chord a
person typed and more being the road itself. A record is projected onto that path and stored
with the distance along it and its offset from it. The projection is planar, in a local
equatorial frame, which is accurate to well under a metre over the kilometres a segment
covers.

What the number is not: **it is not the distance driven.** It is the distance along the
coordinates given, so a road that bends between two entered points is measured as the chord
between them, and the page says which case a segment is - "2 points, 963 m - a straight line
between two points" or "3 points, 1067 m - a path". The interface states it above the table,
not in a footnote, because the number looks the same either way.

A second number follows from the same geometry and is kept out of the index: the **length
measured**, the stretch between the first and the last placed record on a segment over that
segment's length, with unplaced records counted as gaps. It is an added fact beside the
inspection count, not a component of the score. Letting length into the arithmetic would turn
a short look at a road into a better number for it, so the index is computed from the records
and the coverage is printed beside it. One placed record is a point, not a stretch, and
measures zero metres however long the segment is; the page says so rather than showing a small
encouraging number.

The refusals are the substance. A record is placed only when it has a coordinate, a recorded
accuracy, a segment with at least two points, a segment with a **stated tolerance**, and an
offset within its own accuracy plus that tolerance. The tolerance is a person saying how wide
the road is; it is required rather than inferred, because inferring it from the fix would let
a poor fix widen the road until it fit. A refused record keeps NULL in both columns and is
listed in the pass view with the reason, so a gap in a survey is visible as a gap instead of
being sorted into a position it does not have.

## 14. Results and Discussion

What has been demonstrated:

- The data pipeline converts and splits a synthetic RDD2022-shaped dataset
  correctly, with unit tests over hand-computed conversions.
- The training and evaluation code executes end to end on a CPU with a tiny model
  and a tiny dataset. This proves the wiring, **not** the model: the numbers from
  that run are meaningless and are not reported as results.
- The application runs, stores records, survives a restart, and produces CSV,
  JSON and PDF reports from those records.
- The camera snapshot path was exercised end to end in a browser with a synthetic
  camera device.
- Road-type weighting, the open-defect register and before/after linking were
  exercised in the browser: a priority score appears next to the severity, a
  second inspection at the same road (typed with different case and spacing)
  links to the first, and the outcome message reports which classes are still
  present. Resolving a class the newer frame no longer contains is covered by
  unit tests rather than by the browser run, because the smoke model detects
  every class in every frame.

What has not been demonstrated and must be measured by you:

- Re-measurement of the detection accuracy inside this repository. The figures in
  section 12 are the Kaggle run's own evaluation of the shipped checkpoint, not a
  run of `eval/evaluate.py` here, which has only been run on synthetic data.
- Behaviour on Egyptian road imagery, which RDD2022 does not represent well; the
  dataset is dominated by Japanese roads.
- The live camera frame rate on real hardware.

## 15. Limitations

1. **No severity labels exist** in RDD2022, so the severity indicator is a
   documented rule, not a learned model. It ranks; it does not measure.
2. **Domain gap.** A model fine-tuned on RDD2022 will not transfer perfectly to
   Egyptian roads. Lighting, camera angle, surface material and defect
   appearance all differ.
3. **Single image, single view.** No depth, no scale reference, no 3D geometry:
   box area is a proxy for damage size, not a measurement in square metres.
4. **Locations are text, and coordinates are optional.** A location is normalised
   before matching, which handles case and spacing but not spelling: "Ring Rd" and
   "Ring Road" stay different places. A coordinate is stored only when the photo's
   EXIF block has one, a person types it, or a device supplies a fix, and each one
   carries its provenance (`exif`, `manual`, `device`). Nothing is geocoded: a
   location string never becomes a coordinate, and a record without one is a normal
   record that is counted but not placed on the map.
5. **The road-type multipliers are an assumption**, not a measurement, and the
   resolution rule only fires on a link the inspector makes by hand.
6. **Live mode is not video rate.** One page rerun per frame limits it to about
   one frame per second on a CPU.
7. **Video tracking is tested on synthetic clips, not on road footage.** The
   association rule (intersection over union within a class, a defect confirmed
   after two frames, dropped after two misses) is covered by unit tests and was run
   through a generated clip end to end, but how well it holds two nearby potholes
   apart on real shaky handheld video is **not measured**. Video analysis also
   remains outside the approved objectives and lives on an optional page.
8. **The photo-quality thresholds are this project's own**, not a standard, and a
   flagged photo is still analysed: the warning is advisory, and it is now stored
   with the record so a report can show it.
9. **There is no live geolocation button in the browser interface.** A coordinate
   can come from a photo's EXIF block, from typing, from pasting a Maps link, or
   from a device through the API; it cannot yet be captured by pressing a button on
   the page, because the hand-rolled Streamlit components in this repository do not
   render in the Streamlit version deployed here. The record and the API are ready
   for a device fix; the capture control is not built.
10. **The accuracy bands are this project's words, not a surveying standard.** They
   say 10 m or better, 10 to 50, 50 to 200, worse than 200, which is enough to
   separate "this pothole" from "this neighbourhood" and no more.
11. **The coverage rule that separates a provisional road score from a road score is
    this project's own**, three inspections on two different days, and it is not
    validated: nothing in this project measures how many visits a road needs before its
    index agrees with a surveyor's rating. It is a floor that stops one afternoon
    becoming a road's condition, and the interface prints it wherever the score appears.
12. **The dataset quality floors are this project's own**, not a standard: 30 images per
    split, 20 instances per class, an 8:1 class ratio, 640 px short side, a 6-bit hash
    with a 0.98 correlation to confirm a near duplicate, and the label geometry limits in
    `data/quality_gate.py`. They are chosen to be defensible for one developer's dataset.
    Nothing here validates them against an external benchmark, and a dataset that passes
    the gate is not certified good, only not obviously broken.
13. **Sync has no transport and no automatic resolution.** A bundle is a file a person
    moves between machines, and a disagreement is resolved by a person, not by the merge.
    There is no network sync, no peer discovery, and no merge of two defect identities
    without confirmation.
14. **The length measured is a span, not continuous coverage.** It is the distance between the
    first and the last placed record on a segment, so a survey that inspected both ends and
    nothing between reports the same span as one that covered every metre. It is printed as an
    added fact and never enters the index.
15. **Along-road distance is a projection onto the coordinates a person entered**, not a
    driven path: a segment with two points is a chord, and a bend between them shortens every
    distance measured along it. The pass view names the case per segment. A record is placed
    only when its offset is within its own accuracy plus the segment's stated tolerance, and
    a segment without a stated tolerance places nothing.
16. **The risk ranking orders stored priority scores; it measures no risk of its own.** Priority
    is severity multiplied by a road-type multiplier a person picks per record, so the order
    inherits both the severity rule and that choice, and a segment's position can change when
    somebody reclassifies its road type. The page prints the rule and the record behind each
    position for that reason, and computes no per-kilometre figure.
17. **A confidence band depends on the installation's thresholds.** The band thresholds are
    settings, so two installations can band the same confidence differently. Each record stores
    the thresholds it was analysed under and is read with them, so a stored band never changes
    meaning, but two records from different installations are not comparable until their stamps
    are compared. The review state is a queue hint built on those bands and on the stored quality
    verdict, and it is not a probability and not a priority.
18. **A browser fix is a device fix, not a survey.** A browser's location on a phone is often
    derived from Wi-Fi rather than from satellites, and can be hundreds of metres out, worse
    indoors. It is recorded with `gps_source='device'`, with the accuracy the browser reported and
    the time it reported, and it is never called a surveyed coordinate. It is refused outright
    when the browser reports no accuracy, and when its accuracy is wider than the stated tolerance
    of the segment it would be recorded against.
19. **Only placed records are evidence in the between-passes view.** A record that could not be
    placed on the segment contributes no defect to the three lists, because without a position
    there is nothing to say which stretch it belongs to; such records are listed separately with
    their reason. Two sightings are the same defect only when the defect register matched them
    within the sum of their recorded accuracies, or a person linked them - the view applies no
    matching rule of its own.
20. **"Not seen again" is not a repair, and a gap is not a clean stretch.** A defect with a visit
    from one pass and none from the next is Potentially Repaired; a confirmed repair is only
    reported when the register already holds one with its evidence. The between-passes strip marks
    as covered only the width each placed record's own accuracy and the segment's stated tolerance
    justify, so the stretch between two records a long way apart is reported as unmeasured rather
    than assumed clean, and nothing in the view interpolates a position between records.
21. **Not a substitute for professional assessment.** The platform supports
   preventive maintenance; it does not replace engineering judgement.

## 16. Future Work

- A severity model trained on real severity labels, if a labelled dataset is
  ever available.
- A live GPS fix from the device on Android, so an inspection taken in the field
  records its own position without the inspector typing it. The schema already
  stores that case as the `device` source; the Android application is merged
  separately and is not in this repository yet.
- A proper streaming pipeline (WebRTC) for live inspection at video rate.
- Export of inspection records to a shared server so several inspectors can work
  on one dataset.
- Fine-tuning on a small Egyptian road dataset to measure and reduce the domain
  gap.

## 17. Conclusion

The project delivers a working, documented platform: a reproducible dataset
pipeline, a fine-tuning and evaluation path, a severity rule that can be read and
challenged, and an application that stores, searches and reports inspections. Its
accuracy on real data is for the evaluation run to establish, and the
documentation is explicit about which parts are demonstrated and which are not.

## 18. References

- Arya, D., Maeda, H., Ghosh, S. K., Toshniwal, D., Sekimoto, Y. (2022). *RDD2022: A multi-national image dataset for automatic road damage detection.* arXiv:2209.08538. <https://arxiv.org/abs/2209.08538>
- Everingham, M., Van Gool, L., Williams, C. K. I., Winn, J., Zisserman, A. (2010). *The PASCAL Visual Object Classes (VOC) Challenge.* International Journal of Computer Vision, 88(2), 303-338.
- Jocher, G., Chaurasia, A., Qiu, J. (2023). *Ultralytics YOLOv8.* <https://github.com/ultralytics/ultralytics> (documentation: <https://docs.ultralytics.com>).
- Redmon, J., Divvala, S., Girshick, R., Farhadi, A. (2016). *You Only Look Once: Unified, Real-Time Object Detection.* CVPR 2016. arXiv:1506.02640.
- W3C (2023). *Web Content Accessibility Guidelines (WCAG) 2.2.* <https://www.w3.org/TR/WCAG22/>
- SQLite documentation: <https://www.sqlite.org/docs.html>
- Streamlit documentation: <https://docs.streamlit.io>

Reference format and page numbers should be checked against your university's
style guide before submission. The two dataset references are the ones an
examiner is most likely to check, and both are freely available at the links
above.

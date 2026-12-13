# Why a model with 0.5682 on RDD2022 scores 0.07 on Egyptian roads

This document exists because the project's headline number is measured on RDD2022,
and RDD2022 is not Egypt. A committee member is entitled to ask what happens on an
Egyptian road, and the honest answer is in here: the same weights that score
mAP@0.5 0.5682 on the RDD2022 test split score **AP@0.5 0.0748 on cracks and
0.0369 on potholes** on a held-out set of Egyptian street video.

Every number below was produced by a run in this repository, not typed by hand.
The file each one comes from is named next to it.

## What was measured

| | |
| --- | --- |
| Model | `weights/best.pt`, yolov8s, 4 classes (D00, D10, D20, D40), 640 px |
| Weights identity | sha256 `288b620ae44335e0a5b40bdcce9dfb966bb4a56a0950a7c4a156121e19ca7ea4` |
| Egyptian test split | 139 images, held out by source video, 326 ground-truth boxes |
| Scorer | `eval/egyptian_rdd_eval.py`, predictions taken at a confidence floor of 0.001 |
| Result file | `eval/results/egyptian_transfer.json` (Experiment A), `eval/results/egyptian_run1_640_base.json` (run 1) |

The Egyptian export has two classes, `Crack` and `Pothole`. `Pothole` is D40
exactly. `Crack` is scored against the **union** of D00, D10 and D20: a ground-truth
crack box counts as detected if any of the three crack classes lands on it, and a
crack prediction that hits no crack box counts against precision. That rule is
generous to the model on purpose, because the Egyptian labels never distinguished
crack types and punishing the model for a distinction its test data does not make
would be measuring the labels, not the model. What the rule cannot tell you is
whether the model chose the right *kind* of crack. On this data that question has
no ground truth at all.

## The numbers

| | RDD2022 test | Egyptian test |
| --- | --- | --- |
| mAP@0.5 (all classes) | 0.5682 | not comparable as a single number; see per group |
| mAP@0.5:0.95 | 0.2838 | see per group |
| Crack / D00 group AP@0.5 | D00 0.5961 (per class, RDD2022) | **0.0748** (crack union) |
| Pothole / D40 AP@0.5 | D40 0.4578 | **0.0369** |

Per group, on the 139 Egyptian test images:

| group | GT boxes | predictions | AP@0.5 | AP@0.5:0.95 | P @0.25 | R @0.25 | F1 @0.25 | best F1 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| crack (union) | 172 | 1,740 | 0.0748 | 0.0256 | 0.500 | 0.058 | 0.104 | 0.158 @ 0.05 |
| pothole (D40) | 154 | 1,102 | 0.0369 | 0.0129 | 0.333 | 0.026 | 0.048 | 0.103 @ 0.05 |

The same scorer over **every** Egyptian image (1,349 images, 3,131 boxes, including
the ones the fine-tune would later train on) gives the same picture, which rules
out the held-out split being an unlucky sample:

| group | GT boxes | predictions | AP@0.5 | AP@0.5:0.95 | P @0.25 | R @0.25 | median TP confidence |
| --- | --- | --- | --- | --- | --- | --- | --- |
| crack (union) | 1,542 | 19,695 | 0.0579 | 0.0192 | 0.344 | 0.049 | 0.019 |
| pothole (D40) | 1,589 | 19,126 | 0.0580 | 0.0192 | 0.321 | 0.064 | 0.020 |

Source: `eval/results/egyptian_transfer_all.json`.

### How confident the model was when it was right

| group | matched true positives | median confidence | p90 | p99 | max |
| --- | --- | --- | --- | --- | --- |
| crack | 45 | 0.019 | 0.462 | 0.755 | 0.771 |
| pothole | 43 | 0.010 | 0.135 | 0.565 | 0.568 |

Histogram of true-positive confidence, crack: 17 of 45 below 0.01, 9 in 0.01-0.05,
5 in 0.05-0.1, 4 in 0.1-0.25, 6 in 0.25-0.5, 4 above 0.5.
Pothole: 21 of 43 below 0.01, 10 in 0.01-0.05, 5 in 0.05-0.1, 3 in 0.1-0.25,
2 in 0.25-0.5, 2 above 0.5.

For comparison, the median confidence of *every* prediction in the crack group is
0.0025, and there are 1,740 of them for 172 real boxes.

## How to read that

Three different things have failed, and it helps to keep them apart.

**1. Recognition and localisation (AP).** AP@0.5 of 0.075 means the model's ranked
list of boxes is only slightly better than a random ordering of the same boxes.
It still carries signal - 0.075 is well above zero and some cracks are found at
0.7 confidence - but it is nowhere near a working detector.

**2. Calibration.** The model's confidence no longer means what it meant on
RDD2022. On RDD2022 the application's 0.25 threshold is a reasonable operating
point. On Egyptian frames, half the true positives sit below 0.02. The model is
not wrong about being unsure: it is unsure about nearly everything it is right
about, and confident about a few things that are also right, which is exactly what
a domain shift does to a network's logits.

**3. Precision at the operating point.** With 1,740 crack predictions for 172
crack boxes, an operator running this at 0.25 would dismiss roughly one false box
for every true one, and would miss 94% of the real damage. Flooding the screen
with low-confidence boxes is worse than silence in a maintenance tool, because the
reviewer has to clear them by hand.

## Why it collapses

Five mechanisms, in the order I would expect them to matter. The first four are
properties of the data; the fifth is a property of the experiment.

**Different camera, different pipeline.** RDD2022 frames come from road survey
cameras and dashcams at relatively high quality. The Egyptian frames are phone
video, most of it re-compressed through WhatsApp, with motion blur, windshield
reflections, and exposure changes between sun and shade. Compression removes
exactly the high-frequency texture that a crack is made of.

**Effective resolution.** About half of the Egyptian export is 2x2 composites:
four frames packed into one 640x640 image, each quadrant a rotated frame with its
own boxes. Each scene therefore carries roughly 320 px of detail, and the model
sees it after a further resize to 640. A crack that is four pixels wide in the
original frame is two pixels wide here. On RDD2022 the same weights see damage that
is tens of pixels wide.

**Class vocabulary.** RDD2022 labels come from a survey protocol that separates
longitudinal (D00), transverse (D10) and alligator (D20) cracking. The Egyptian
export has one `Crack` class, drawn by a different annotator with a different idea
of where a crack begins and ends. So the model's learned priors about which of
D00/D10/D20 applies are being tested against a taxonomy the test data does not
have, and box boundaries disagree even where both agree damage is present.

**Scene composition.** RDD2022 images are mostly close-ups of road surface. The
Egyptian frames are street scenes: cars, people, kerbs, shop signs, hard shadows,
wet patches. The model never learned those as background during training, so they
arrive as false-positive fuel. That is the most likely explanation for the 10x
over-prediction.

**Class balance runs the other way.** On RDD2022, potholes are the rare class
(4,484 training boxes against 18,258 D00), which is why D40 is the weakest class
there (mAP@0.5 0.4578). In the Egyptian data potholes are the
majority: 1,635 pothole boxes against 1,224 crack. Nothing about the Egyptian set
corrects the imbalance the RDD2022 model was trained under; it inverts it.

## After fine-tuning: the same test set, the same scorer

Experiment B (`train/finetune_egyptian.py`) starts from the same `weights/best.pt`
and fine-tunes on the Egyptian train split - 1,093 images from twelve source
videos, none of which appear in the test split - at 640 px for 40 epochs, then
scores the held-out test split with the identical evaluator. 10.8 minutes on a
Kaggle GPU; val mAP@0.5 0.422 and mAP@0.5:0.95 0.167 on the 117-image val split.

| | RDD2022 weights | Fine-tuned, run 1 | change |
| --- | --- | --- | --- |
| crack AP@0.5 | 0.0748 | **0.3904** | +0.3156 |
| crack AP@0.5:0.95 | 0.0256 | 0.1239 | +0.0983 |
| crack F1 @0.25 | 0.104 | 0.425 | +0.321 |
| crack median true-positive confidence | 0.019 | 0.271 | +0.252 |
| pothole AP@0.5 | 0.0369 | **0.5258** | +0.4889 |
| pothole AP@0.5:0.95 | 0.0129 | 0.2180 | +0.2051 |
| pothole F1 @0.25 | 0.048 | 0.552 | +0.504 |
| pothole median true-positive confidence | 0.010 | 0.388 | +0.378 |

Read that table the right way:

- The fine-tune is what makes the model usable on Egyptian roads. It is not the
  architecture or the training schedule that was wrong on RDD2022; it is that the
  weights had never seen this camera, this compression and this labelling.
- Egyptian pothole AP@0.5 (0.5258) is now above RDD2022's D40 (0.4578). That is not
  a ranking between the two datasets. It is 154 test boxes from one class the
  fine-tune saw in training, against a much larger and more varied RDD2022 test
  split. What it supports is the narrower claim: the model now works on Egyptian
  potholes.
- Egyptian crack AP@0.5 (0.3904) stays below RDD2022's D00 (0.5961). That is
  expected: the Egyptian `Crack` label lumps three crack types into one, so the
  model is scored against a boundary definition it was not trained on.
- Calibration recovered with accuracy. That matters more than the AP number for a
  maintenance tool: at a fixed 0.25 threshold the operator now gets precision 0.47
  and recall 0.39 on cracks and 0.57 / 0.53 on potholes, instead of a wall of
  boxes at 0.02.
- It still over-predicts. 5,476 crack boxes against 172 real ones at a 0.001 floor.
  The threshold still has to be chosen, and the app's review step is still the
  thing that makes the output trustworthy.

### Variants, reported separately

| run | what it changes | crack AP@0.5 | pothole AP@0.5 | crack AP@0.5:0.95 | pothole AP@0.5:0.95 | training time |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 640 px, natural class mix | **0.3904** | 0.5258 | **0.1239** | **0.2180** | 10.8 min |
| 2 | 640 px, every pothole image listed twice | 0.3218 | **0.5269** | 0.1258 | 0.2035 | 18.3 min |
| 3 | 1024 px, natural class mix | 0.3077 | 0.5082 | 0.1086 | 0.2064 | 25.9 min |

Files: `eval/results/egyptian_run1_640_base.json`, `egyptian_run2_640_pothole2.json`,
`egyptian_run3_1024_base.json`.

Neither variant beats run 1, and both are worth reading properly rather than as
"two failed runs":

**Run 2, pothole oversampling.** Every training image containing a pothole was
listed twice, 1,093 images becoming 1,887 entries, 794 of the 1,093 containing a
pothole. Pothole AP@0.5 moved from 0.5258 to 0.5269 - a difference of 0.001, which
on 154 test boxes is noise - while crack AP@0.5 fell from 0.3904 to 0.3218 and
pothole AP@0.5:0.95 fell from 0.2180 to 0.2035. So it bought nothing on the class
it targeted and cost 7 points on the other class. That is what the class counts
predicted: potholes are already the majority here (1,301 D40 against 1,257 D00 in
the train split), so duplicating them pushes the balance further from parity, not
towards it. The RDD2022 imbalance that made the idea reasonable (4,484 pothole
boxes against 18,258 D00) does not exist in this data.

**Run 3, 1024 px.** Crack AP@0.5 fell from 0.3904 to 0.3077 and pothole from 0.5258
to 0.5082, with both AP@0.5:0.95 figures also lower. Training took 25.9 minutes
against 10.8, about 2.4x. The reason is in the data, not the schedule: the export
packs four frames into each 640x640 image, so each scene carries about 320 px of
real detail. Training at 1024 upsamples that; it cannot recover detail the export
discarded before the model ever saw it. Inference cost was not measured separately
in this run, but input area at 1024 is 2.56x that of 640, so it would be slower on
a phone as well as no more accurate.

Run 2 tests an instruction that was written for RDD2022's imbalance and does not
fit this data: potholes are the majority class here (1,635 boxes against 1,224
cracks in the source export, 1,301 against 1,257 in the prepared train split), so
oversampling them pushes the balance further from parity. Run 3 tests resolution.
Both are worth having as measured answers rather than as opinions, and the table
above is where they go when they land.

## What this does not say


- It does not say the model cannot work on Egyptian roads. It says the **RDD2022
  weights** do not transfer at a usable confidence. The fine-tune above is the
  counter-evidence: 5x on cracks, 14x on potholes, same test set.
- It does not say the Egyptian labels are wrong. It says two labelling schemes
  disagree about class and boundary, which is a data problem, not an error.
- The Egyptian numbers are small-sample. 139 images and 326 boxes means one frame
  moves recall by about 1.5 percentage points. Treat differences of a few points
  between runs as noise.

## Why the split can be trusted

The split is by source video, never at random: the test images come from four
videos that appear nowhere in train or val, and val from four others. That matters
because the source export is video frames with roughly three augmented copies of
each frame, and Roboflow's own random split puts 520 of its 1,370 source frames in
more than one folder - which would put the same frame on both sides of the
comparison.

The prepared split was then checked on pixels, independently of the filenames:

- 0 byte-identical pairs
- 0 pictures saved twice
- 0 near-duplicate pairs across splits

That check is what makes the by-video split credible rather than merely claimed.

## Limitations paragraph, ready to paste

> Transfer was measured on 139 Egyptian road images from four videos held out
> entirely from training, 326 annotated boxes, split by source video and verified
> to contain no byte-identical or near-duplicate pairs across splits. The RDD2022
> weights scored AP@0.5 of 0.0748 on cracks and 0.0369 on potholes, against
> mAP@0.5 of 0.5682 on the RDD2022 test split. The gap is attributed to camera and
> compression differences, an effective per-scene resolution of about 320 px
> because the source export packs four frames per image, a two-class labelling
> scheme that does not distinguish crack types, and street-scene background the
> model never saw as negative. The Egyptian set covers Cairo and Giza drives from
> one contributor's phone video, so it is a convenience sample and not a survey of
> Egyptian roads, and it contains no ground truth for D10 or D20 at all.

## Reproducing it

```bash
bash scripts/download_egyptian_dataset.sh
python data/prepare_egyptian_yolo.py --zip data/raw/egyptian/RDD.v8i.yolov8.zip --out data/egypt_yolo
python eval/egyptian_rdd_eval.py --weights weights/best.pt --data data/egypt_yolo \
    --split test --imgsz 640 --out eval/results/egyptian_transfer.json
```

The run that produced the numbers above was executed on Kaggle (CPU kernel, no GPU
quota) against the pinned dataset `eslamhassan1322005/egyptian-road-damage-rdd`,
cloning this repository at the commit named in the result file.

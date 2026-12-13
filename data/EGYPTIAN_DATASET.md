# Dataset card: Egyptian road damage imagery

Egyptian road-damage images used to answer one question the RDD2022 numbers cannot:
how well does this model work on an Egyptian road? It is a second, external test
set, not a replacement for RDD2022.

**Read the licence section before redistributing any of these images.**

## Where it comes from

| | |
| --- | --- |
| Origin | Hugging Face dataset `Hanno100/RoadDamageDetection-Egypt` |
| URL | https://huggingface.co/datasets/Hanno100/RoadDamageDetection-Egypt |
| File | `RDD.v8i.yolov8.zip`, 204,078,849 bytes |
| SHA-256 | `692dbb601c93057e8a276719b28a424e95e9a1249fd69da9b0be1c4db58ea399` |
| Upstream export | Roboflow project `road-damage-detection-wgjj4/rdd-6706t`, version 8 |
| Download | `bash scripts/download_egyptian_dataset.sh` |

These are Egyptian road scenes: Egyptian plates, Arabic shop signage, Egyptian
building stock, Cairo and Giza street layouts. That was checked by looking at the
images, not inferred from the dataset's name.

## Licence, and a conflict in the source

- `data.yaml` inside the zip says **CC BY 4.0**, and the Roboflow project it names
  also states CC BY 4.0.
- The Hugging Face dataset card metadata says **apache-2.0**.

The two records disagree. This project treats the images as **CC BY 4.0 with
attribution**: the `data.yaml` travels with the images and the upstream project
agrees with it, which makes the Hugging Face card metadata the weaker source.
Redistribution is allowed under CC BY 4.0 as long as this attribution travels with
the images:

> Egyptian road damage images from "RoadDamageDetection-Egypt" by Hanno100
> (https://huggingface.co/datasets/Hanno100/RoadDamageDetection-Egypt), a Roboflow
> export of project road-damage-detection-wgjj4/rdd-6706t, licensed CC BY 4.0.

## What is in the raw export

| | |
| --- | --- |
| Images | 3,563 |
| Annotated boxes | 8,331 |
| Classes | `['Crack', 'Pothole']` |
| Image size | 640x640 (Roboflow resize) |
| `Egypt_*` | 1,152 images, 2,859 boxes |
| `IMG_*_MOV_*` | 1,896 images, 4,240 boxes |
| `WhatsApp-Video-*` | 515 images, 1,232 boxes |

Three properties of this export matter more than the totals:

1. **It is video frames, not photos.** About fifteen phone videos plus a numbered
   still set. Roboflow wrote roughly three augmented copies of each source frame,
   so 3,563 images are only **1,370 distinct source frames**.
2. **Roboflow's own split leaks.** 520 of those 1,370 source frames appear in more
   than one of its train/valid/test folders. Using that split would put the same
   frame in training and in test.
3. **Many images are 2x2 composites of four different frames**, each quadrant a
   rotated frame with its own boxes. Four frames were packed into one 640x640
   file, so each scene carries about 320 px of detail.

## The prepared export

`data/prepare_egyptian_yolo.py` builds it from the zip: it collapses the augmented
copies to one image per source frame, drops unlabelled and broken images, maps the
two source classes onto this project's four classes, and splits by source video.

| | train | val | test |
| --- | --- | --- | --- |
| Images | 1,093 | 117 | 139 |
| D00 boxes (from `Crack`) | 1,257 | 113 | 172 |
| D40 boxes (from `Pothole`) | 1,301 | 134 | 154 |

- `Crack` becomes **D00** (longitudinal crack) because the export does not
  distinguish crack types. A crack counts as detected if the model predicts any of
  D00, D10 or D20, and that union rule is stated wherever the numbers are reported.
- `Pothole` becomes **D40** directly, the same class as in RDD2022.
- **Split by source video, never at random.** The `test` images come from videos
  that appear nowhere in `train` or `val`: `IMG_3998-1-_MOV`,
  `WhatsApp-Video-2024-03-22-at-14_41_20`, `WhatsApp-Video-2024-03-22-at-15_08_52`
  and `IMG_3994-1-_MOV`. `val` holds out `IMG_3997-1-_MOV`,
  `WhatsApp-Video-2024-03-22-at-15_01_35`, `IMG_3996-1-_MOV` and `IMG_3995-1-_MOV`.
- Removed: 2,187 augmented duplicates, 17 images whose panels were visibly cut off
  by the resize, 4 images with no boxes, and boxes thinner than 0.4% of an image
  side.

## Known limitations

- A large share of images are 2x2 composites, so the effective resolution per scene
  is about 320 px and damage is often a handful of pixels wide. This is a property
  of the source export, not of the resize.
- Labels are third-party. A spot check of twelve labelled images showed boxes on
  real road damage, but label noise is not quantified.
- **No duplicates, checked rather than assumed.** `data/quality_gate.py` compares every
  image to every other (64-bit difference hash, then a 32x32 correlation to confirm) and
  found none: 0 byte-identical pairs, 0 pictures saved twice, 0 near-duplicate pairs
  across splits. Two `test` frames four apart, `IMG_3998-1-_MOV-0261` and
  `IMG_3998-1-_MOV-0265`, share a hash because the camera was stationary, but their
  pixels differ (mean absolute difference 13.7 of 255), so they are two frames and both
  stay. The build drops a frame only when the correlation confirms the same picture
  (`data/prepare_egyptian_yolo.py`), and the full run is in `docs/DATASET_QUALITY.md`.
- The Egyptian roads here are a convenience sample of Cairo/Giza drives from one
  person's phone, not a survey sample of Egyptian roads.
- Two classes only. D10 and D20 have no Egyptian ground truth at all, so nothing
  here measures them.

## Provenance of the numbers reported from it

Every Egyptian number in this repository is produced by
`eval/egyptian_rdd_eval.py` (evaluation of the RDD2022 model) or by the Kaggle
fine-tune kernel's own held-out evaluation, and both write a JSON file the report
reads. No number is typed by hand.

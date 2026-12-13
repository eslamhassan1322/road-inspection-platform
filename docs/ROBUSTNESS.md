# Robustness: what the model does to a degraded photo

Controlled transformations of the same images, scored against the same untouched
labels. These are **controlled tests, not evidence about real roads**: a known
degradation says how the model behaves at that degradation, and says nothing about
how often Egyptian video is that blurred, that compressed or that dark.

Measured on: Linux 7.3.4, x86_64, Python 3.10.12, torch 2.14.1+cpu, cuda available: False, ultralytics 8.4.236, CPU only
Checkpoint: `weights/best.pt`
Split: `test`, at most 30 image(s) per condition, inference at 320 px

| Condition | What was applied | Images | mAP@0.5 | mAP@0.5:0.95 | Precision | Recall |
| --- | --- | --- | --- | --- | --- | --- |
| `clean` | the photo as it is | 30 | 0.0426 | 0.0119 | 0.0493 | 0.1724 |
| `downscale_0.5` | shrink to half size and restore | 30 | 0.0614 | 0.0236 | 0.0492 | 0.1446 |
| `upscale_1.5` | enlarge by 1.5 and restore | 30 | 0.0500 | 0.0142 | 0.0589 | 0.2018 |
| `jpeg_q30` | JPEG compression at quality 30 | 30 | 0.0401 | 0.0103 | 0.0550 | 0.1740 |
| `brightness_bright` | brightness x1.6 (overexposed) | 30 | 0.0369 | 0.0101 | 0.0597 | 0.1569 |
| `blur_gaussian` | gaussian blur, radius 2.0 px | 30 | 0.0274 | 0.0144 | 0.0337 | 0.0882 |
| `brightness_dark` | brightness x0.5 (underexposed) | 30 | 0.0225 | 0.0065 | 0.0433 | 0.1740 |
| `blur_motion` | horizontal motion blur, 15 px | 30 | 0.0223 | 0.0030 | 0.2500 | 0.0294 |
| `rotate_5` | rotation by 5 degrees | 30 | 0.0092 | 0.0015 | 0.0379 | 0.0719 |

Change against `clean`, in mAP@0.5:

- `downscale_0.5`: +0.0188 (+44.1%)
- `upscale_1.5`: +0.0074 (+17.4%)
- `jpeg_q30`: -0.0025 (-5.9%)
- `brightness_bright`: -0.0057 (-13.4%)
- `blur_gaussian`: -0.0152 (-35.7%)
- `brightness_dark`: -0.0201 (-47.2%)
- `blur_motion`: -0.0203 (-47.7%)
- `rotate_5`: -0.0334 (-78.4%)

Read the deltas as tolerance to that degradation on this subset, not as a prediction
of field performance. A condition that improves the number is possible on a small
subset and is not a reason to degrade photos on purpose.

## What this does not say

- **The subset is small.** 30 images per condition, chosen as the first 30 labelled test
  images, not sampled by any criterion. A mAP over 30 images is a direction, not a
  precision measurement, and `downscale_0.5` scoring *above* `clean` is exactly the kind of
  thing a small subset does: it is not a reason to shrink photos.
- **The absolute numbers are low because the model is weak on Egyptian roads, not because
  of the degradations.** The clean run is 0.0426 mAP@0.5; `docs/EGYPTIAN_DOMAIN_SHIFT.md`
  is the analysis of why. The degradations are only interesting as *differences* from that
  baseline.
- **These are controlled transformations**, applied uniformly by `eval/robustness.py`, on a
  2-class source mapped onto the 4-class model by the union rule in
  `data/prepare_egyptian_yolo.py`. They are not a model of the blur, compression, glare and
  motion actually present in Egyptian road video, and nothing here is a field result.
- **Inference was at 320 px on a CPU**, not at the 640 px the application uses by default,
  to keep nine conditions inside a short run. The comparison between conditions holds; the
  absolute numbers are not the application's numbers.

Re-run it with:

```bash
python eval/robustness.py --weights weights/best.pt --data data/egypt_yolo --split test \
    --limit 30 --imgsz 320 --conditions all --out eval/results
```

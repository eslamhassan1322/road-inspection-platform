# Performance: latency, throughput, memory

What this machine measured, on the checkpoint the application ships, and what it could
not measure at all. A latency without the hardware beside it is a rumour, so the hardware
line is the first thing in this document and in every table.

## Hardware

- Platform: Linux 7.3.4 x86_64, 1 CPU core(s), **CPU only**
- Python 3.10.12, torch 2.14.1+cpu, CUDA available: False, ultralytics 8.4.236, OpenCV 5.1.0
- Checkpoint: `weights/best.pt` (21.5 MB on disk)

This is a single-core container. A laptop with four cores will be faster and a phone will
be slower; both are unmeasured here, and neither is guessed at below.

## Single-image latency at 640 px (the application's default)

| Metric | Value |
| --- | --- |
| Images measured | 20 (after warm-up) |
| Mean | 228.2 ms |
| Median | 224.6 ms |
| 95th percentile | 249.5 ms |
| Fastest / slowest | 215.8 / 251.6 ms |
| Throughput | 4.38 image/s |
| Preprocess / inference / post-process (mean) | 0.0 / 0.0 / 0.0 ms |

The p95 is the number that matters for a demonstration: it is the frame that takes
noticeably longer, and a mean alone hides it.

## End-to-end video throughput

- 40 frames decoded from a clip and pushed through the detector at 640 px
- 4.28 frames per second end to end (233.7 ms per frame), decoding included

The application samples a clip rather than reading every frame, so this is the cost of the
work it actually does per analysed frame, not the frame rate of the source video.

## Memory and model size

- Peak resident memory of the measuring process: **522.4 MB**
- Model file: 21.5 MB

Peak RAM is the process high-water mark, which is what a laptop has to survive, not a sum of
Python allocations.

## What was not measured

- **GPU latency.** No GPU in this environment. Reporting a GPU number would mean inventing one.
- **TFLite latency.** not measured: no TFLite runtime is installed in this environment (neither tflite_runtime nor tensorflow), and the .tflite export belongs to the Android build. Reported as absent rather than estimated.
- **A real device.** No Android phone and no Windows machine were available, so nothing here is a phone measurement. `docs/TESTING_REPORT.md` section 6 keeps that gap.

Re-run it with:

```bash
python eval/performance.py --weights weights/best.pt --images <folder of road photos> \
    --video <clip.mp4> --limit 20 --imgsz 640 --out eval/results
```

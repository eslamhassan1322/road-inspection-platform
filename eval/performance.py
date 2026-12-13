"""Performance measurement: latency, tail latency, video throughput, memory, model size.

The specification asks for CPU and GPU inference time, mean and 95th-percentile latency,
end-to-end video FPS including decoding, peak RAM, model file size, and TFLite latency, and
that the hardware is always named.

This measures what this machine can measure, and names what it cannot:

* **Latency** is measured per image on real Egyptian road photos, after warm-up, with the
  per-stage split Ultralytics reports (preprocess, inference, post-process).
* **p95** is the 95th percentile of those per-image times, not an average of averages. A
  mean alone hides the frame that takes four times as long, which is the one that stutters a
  demonstration.
* **End-to-end video FPS** is measured on a real decode: frames are read from a clip and
  pushed through the same detector, so the number includes decoding.
* **Peak RAM** is the process high-water mark (`ru_maxrss`), which is what an 8 GB laptop
  has to survive, not a sum of Python allocations.
* **GPU latency and TFLite latency are reported as not measured** when there is no GPU and
  no TFLite runtime, with the reason. A made-up number for either would be the one thing this
  project refuses to do.

Every result carries the hardware line, because a latency without it is a rumour.

Usage:

    python eval/performance.py --weights weights/best.pt --images /tmp/egypt_yolo/test/images \\
        --video /tmp/clip.mp4 --limit 20 --imgsz 640 --out eval/results
"""

from __future__ import annotations

import argparse
import json
import platform
import resource
import statistics
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image


def hardware_line() -> dict:
    """What these numbers were measured on."""
    info = {
        "platform": f"{platform.system()} {platform.release()}",
        "machine": platform.machine(),
        "python": platform.python_version(),
        "cpu_count": __import__("os").cpu_count(),
    }
    try:
        import torch

        info["torch"] = torch.__version__
        info["cuda_available"] = bool(torch.cuda.is_available())
        if torch.cuda.is_available():
            info["gpu"] = torch.cuda.get_device_name(0)
    except Exception:  # noqa: BLE001
        info["torch"] = "not importable"
    try:
        import ultralytics

        info["ultralytics"] = ultralytics.__version__
    except Exception:  # noqa: BLE001
        info["ultralytics"] = "not importable"
    try:
        import cv2

        info["opencv"] = cv2.__version__
    except Exception:  # noqa: BLE001
        info["opencv"] = "not importable"
    return info


def tflite_status() -> str:
    """Whether TFLite latency can be measured here, and why not when it cannot."""
    for module in ("tflite_runtime.interpreter", "tensorflow.lite"):
        try:
            __import__(module)
            return f"available ({module})"
        except Exception:  # noqa: BLE001
            continue
    return (
        "not measured: no TFLite runtime is installed in this environment (neither "
        "tflite_runtime nor tensorflow), and the .tflite export belongs to the Android build. "
        "Reported as absent rather than estimated."
    )


def percentile(values: list[float], fraction: float) -> float:
    """The value below which ``fraction`` of the samples fall, by linear interpolation."""
    if not values:
        return 0.0
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    weight = position - low
    return ordered[low] * (1 - weight) + ordered[high] * weight


def measure_images(detector, paths: list[Path], imgsz: int, warmup: int = 2) -> dict:
    """Per-image latency, with the tail and the per-stage split."""
    if not paths:
        raise SystemExit("no images to measure")
    for path in paths[:warmup]:
        detector.predict(Image.open(path).convert("RGB"), conf=0.25, iou=0.45)

    totals, pre, infer, post = [], [], [], []
    for path in paths:
        image = Image.open(path).convert("RGB")
        started = time.perf_counter()
        result = detector.predict(image, conf=0.25, iou=0.45)
        totals.append((time.perf_counter() - started) * 1000.0)
        speed = getattr(result, "speed", None) or {}
        pre.append(float(speed.get("preprocess", 0.0)))
        infer.append(float(speed.get("inference", 0.0)))
        post.append(float(speed.get("postprocess", 0.0)))

    return {
        "images": len(totals),
        "imgsz": imgsz,
        "mean_ms": round(statistics.fmean(totals), 1),
        "median_ms": round(statistics.median(totals), 1),
        "p95_ms": round(percentile(totals, 0.95), 1),
        "min_ms": round(min(totals), 1),
        "max_ms": round(max(totals), 1),
        "stages_ms": {
            "preprocess_mean": round(statistics.fmean(pre), 1),
            "inference_mean": round(statistics.fmean(infer), 1),
            "postprocess_mean": round(statistics.fmean(post), 1),
        },
        "images_per_second": round(1000.0 / statistics.fmean(totals), 2),
    }


def measure_video(detector, video: Path, imgsz: int, max_frames: int = 40) -> dict:
    """End-to-end throughput: decode a frame, run the detector, count what came out."""
    import cv2

    capture = cv2.VideoCapture(str(video))
    if not capture.isOpened():
        raise SystemExit(f"could not open {video}")
    frames = 0
    started = time.perf_counter()
    while frames < max_frames:
        ok, frame = capture.read()
        if not ok:
            break
        image = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
        detector.predict(image, conf=0.25, iou=0.45)
        frames += 1
    elapsed = time.perf_counter() - started
    capture.release()
    if frames == 0:
        raise SystemExit("no frames could be read from the clip")
    return {
        "clip": str(video),
        "frames": frames,
        "seconds": round(elapsed, 2),
        "fps_end_to_end": round(frames / elapsed, 2),
        "ms_per_frame": round(elapsed / frames * 1000.0, 1),
        "imgsz": imgsz,
    }


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Measure inference performance and name the hardware.")
    parser.add_argument("--weights", default="weights/best.pt")
    parser.add_argument("--images", required=True, help="a folder of real road photos")
    parser.add_argument("--video", default=None, help="optional clip for the end-to-end FPS number")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--imgsz", type=int, default=640)
    parser.add_argument("--out", default="eval/results")
    args = parser.parse_args(argv)

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from app.inference import DamageDetector

    weights = Path(args.weights)
    folder = Path(args.images)
    paths = sorted(folder.glob("*.jpg"))[: args.limit] or sorted(folder.glob("*.png"))[: args.limit]

    detector = DamageDetector(weights_path=weights, imgsz=args.imgsz)
    status = detector.status()
    if not status["available"]:
        raise SystemExit(f"the model could not be loaded: {status['reason']}")

    results = {
        "weights": str(weights),
        "weights_bytes": weights.stat().st_size if weights.is_file() else None,
        "weights_mb": round(weights.stat().st_size / (1024 * 1024), 1) if weights.is_file() else None,
        "hardware": hardware_line(),
        "tflite": tflite_status(),
        "cpu": measure_images(detector, paths, args.imgsz),
    }
    if args.video:
        results["video"] = measure_video(detector, Path(args.video), args.imgsz)
    # Read after the work: the high-water mark is the peak the process reached.
    results["peak_ram_mb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 1)

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "performance.json"
    path.write_text(json.dumps(results, indent=2), encoding="utf-8")

    hw = results["hardware"]
    print(f"hardware: {hw['platform']} {hw['machine']}, {hw['cpu_count']} cpu(s), torch {hw['torch']}, "
          f"cuda {hw.get('cuda_available')}, ultralytics {hw['ultralytics']}")
    print(f"cpu: mean {results['cpu']['mean_ms']} ms, p95 {results['cpu']['p95_ms']} ms, "
          f"{results['cpu']['images_per_second']} image/s on {results['cpu']['images']} image(s) at {args.imgsz} px")
    if "video" in results:
        print(f"video: {results['video']['fps_end_to_end']} fps end to end over {results['video']['frames']} frames")
    print(f"peak ram: {results['peak_ram_mb']} MB, weights {results['weights_mb']} MB")
    print(f"tflite: {results['tflite']}")
    print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(_main())

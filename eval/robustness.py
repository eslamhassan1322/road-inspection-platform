"""Controlled robustness tests: what the model does to a photo that has been degraded.

The specification asks for the model to be evaluated under controlled image transformations
- brightness, gaussian blur, motion blur, JPEG compression, downscaling and upscaling, small
rotations - and for the results to be reported for each condition.

Why it is built this way:

* **Every condition keeps the frame size**, so the ground-truth boxes are still correct and
  nothing has to be re-annotated. Downscaling and upscaling are applied as a round trip
  (shrink then restore, enlarge then restore), and rotation is small enough that the boxes
  stay inside the frame.
* **The metric is mAP on the same untouched labels**, computed by Ultralytics' own val, on
  the same images, one condition at a time. A change in the number is then a change in the
  model's tolerance of the degradation and nothing else.
* **A subset, stated as a subset.** Running nine conditions over a whole test split on a CPU
  takes longer than a demonstration can wait, so the run takes `--limit` images and prints
  how many it used. The number of images is part of every result, because a mAP over 40
  images and a mAP over 400 are not the same claim.
* **These are controlled tests, not evidence about real roads.** A photograph degraded in a
  known way says how the model behaves at that degradation; it says nothing about the
  distribution of blur, compression and lighting in the Egyptian video this project was
  tested on. The report says so above the table.

Usage:

    python eval/robustness.py --weights weights/best.pt --data /tmp/egypt_yolo \\
        --split test --limit 60 --imgsz 320 --out /tmp/robustness

    python eval/robustness.py ... --conditions clean,blur_gaussian,jpeg_q30

Each run appends to <out>/robustness.json and rewrites <out>/robustness.md, so conditions
can be measured a few at a time on a slow machine without losing earlier results.
"""

from __future__ import annotations

import argparse
import io
import json
import platform
import shutil
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageEnhance, ImageFilter


# -- the conditions ---------------------------------------------------------
#
# Each one takes an RGB image and returns an RGB image of the same size. The name is what
# appears in the report, and the description is what a reader needs to reproduce it.

def _brightness(image: Image.Image, factor: float) -> Image.Image:
    return ImageEnhance.Brightness(image).enhance(factor)


def _gaussian(image: Image.Image, radius: float) -> Image.Image:
    return image.filter(ImageFilter.GaussianBlur(radius=radius))


def _motion(image: Image.Image, length: int) -> Image.Image:
    """A horizontal motion blur: a box filter along one axis, which is what a pan looks like."""
    array = np.asarray(image, dtype=np.float32)
    kernel = np.zeros((1, length), dtype=np.float32)
    kernel[0, :] = 1.0 / length
    # Convolve along the x axis only, and pad by edge replication so the frame keeps its size.
    pad = length // 2
    padded = np.pad(array, ((0, 0), (pad, pad), (0, 0)), mode="edge")
    out = np.zeros_like(array)
    for offset in range(length):
        out += padded[:, offset: offset + array.shape[1], :]
    out /= length
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8), mode="RGB")


def _jpeg(image: Image.Image, quality: int) -> Image.Image:
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=quality)
    buffer.seek(0)
    return Image.open(buffer).convert("RGB")


def _downscale(image: Image.Image, factor: float) -> Image.Image:
    """Shrink and restore, so the labels still line up with the frame."""
    small = image.resize(
        (max(1, int(image.width * factor)), max(1, int(image.height * factor))), Image.Resampling.BICUBIC
    )
    return small.resize(image.size, Image.Resampling.BICUBIC)


def _upscale(image: Image.Image, factor: float) -> Image.Image:
    big = image.resize(
        (max(1, int(image.width * factor)), max(1, int(image.height * factor))), Image.Resampling.BICUBIC
    )
    return big.resize(image.size, Image.Resampling.BICUBIC)


def _rotate(image: Image.Image, degrees: float) -> Image.Image:
    return image.rotate(degrees, resample=Image.Resampling.BICUBIC, expand=False, fillcolor=(0, 0, 0))


CONDITIONS = {
    "clean": (lambda image: image, "the photo as it is"),
    "brightness_dark": (lambda image: _brightness(image, 0.5), "brightness x0.5 (underexposed)"),
    "brightness_bright": (lambda image: _brightness(image, 1.6), "brightness x1.6 (overexposed)"),
    "blur_gaussian": (lambda image: _gaussian(image, 2.0), "gaussian blur, radius 2.0 px"),
    "blur_motion": (lambda image: _motion(image, 15), "horizontal motion blur, 15 px"),
    "jpeg_q30": (lambda image: _jpeg(image, 30), "JPEG compression at quality 30"),
    "downscale_0.5": (lambda image: _downscale(image, 0.5), "shrink to half size and restore"),
    "upscale_1.5": (lambda image: _upscale(image, 1.5), "enlarge by 1.5 and restore"),
    "rotate_5": (lambda image: _rotate(image, 5.0), "rotation by 5 degrees"),
}


# -- the run ----------------------------------------------------------------

def build_variant(source_images: Path, source_labels: Path, target: Path, transform, limit: int | None) -> int:
    """Write one degraded copy of a split, with its labels copied unchanged."""
    images_out = target / "images"
    labels_out = target / "labels"
    images_out.mkdir(parents=True, exist_ok=True)
    labels_out.mkdir(parents=True, exist_ok=True)

    paths = sorted(source_images.glob("*.jpg")) + sorted(source_images.glob("*.png"))
    if limit:
        paths = paths[:limit]
    written = 0
    for path in paths:
        label = source_labels / (path.stem + ".txt")
        if not label.is_file():
            continue
        with Image.open(path) as handle:
            image = handle.convert("RGB")
        transform(image).save(images_out / path.name, format="JPEG", quality=95)
        shutil.copyfile(label, labels_out / label.name)
        written += 1
    return written


def write_yaml(target: Path, classes: list[str]) -> Path:
    import yaml

    data = {
        "path": str(target),
        "train": "images",
        "val": "images",
        "names": {index: name for index, name in enumerate(classes)},
        "nc": len(classes),
    }
    yaml_path = target / "data.yaml"
    yaml_path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return yaml_path


def hardware_line() -> str:
    """What the numbers were measured on. Never optional: a latency or mAP without it is a rumour."""
    try:
        import torch

        torch_line = f"torch {torch.__version__}, cuda available: {torch.cuda.is_available()}"
    except Exception:  # noqa: BLE001
        torch_line = "torch not importable"
    try:
        import ultralytics

        ultra_line = f"ultralytics {ultralytics.__version__}"
    except Exception:  # noqa: BLE001
        ultra_line = "ultralytics not importable"
    return (
        f"{platform.system()} {platform.release()}, {platform.machine()}, Python {platform.python_version()}, "
        f"{torch_line}, {ultra_line}, CPU only"
    )


def measure(weights: Path, data_dir: Path, classes: list[str], split: str, limit: int | None, imgsz: int, condition: str) -> dict:
    from ultralytics import YOLO

    transform, description = CONDITIONS[condition]
    with tempfile.TemporaryDirectory(prefix=f"robust-{condition}-") as temporary:
        target = Path(temporary) / "set"
        count = build_variant(data_dir / split / "images", data_dir / split / "labels", target, transform, limit)
        if count == 0:
            raise SystemExit(f"no images with labels found in {data_dir / split}")
        yaml_path = write_yaml(target, classes)
        model = YOLO(str(weights))
        metrics = model.val(data=str(yaml_path), split="val", imgsz=imgsz, device="cpu", verbose=False, plots=False)
        box = metrics.box
        return {
            "condition": condition,
            "description": description,
            "images": count,
            "imgsz": imgsz,
            "map50": round(float(box.map50), 4),
            "map50_95": round(float(box.map), 4),
            "precision": round(float(box.mp), 4),
            "recall": round(float(box.mr), 4),
        }


def write_report(results: dict, out_dir: Path) -> Path:
    rows = sorted(results["runs"], key=lambda run: (run["condition"] != "clean", -run["map50"]))
    lines = [
        "# Robustness: what the model does to a degraded photo",
        "",
        "Controlled transformations of the same images, scored against the same untouched",
        "labels. These are **controlled tests, not evidence about real roads**: a known",
        "degradation says how the model behaves at that degradation, and says nothing about",
        "how often Egyptian video is that blurred, that compressed or that dark.",
        "",
        f"Measured on: {results['hardware']}",
        f"Checkpoint: `{results['weights']}`",
        f"Split: `{results['split']}`, at most {results['limit']} image(s) per condition, "
        f"inference at {results['imgsz']} px",
        "",
        "| Condition | What was applied | Images | mAP@0.5 | mAP@0.5:0.95 | Precision | Recall |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for run in rows:
        lines.append(
            f"| `{run['condition']}` | {run['description']} | {run['images']} | {run['map50']:.4f} | "
            f"{run['map50_95']:.4f} | {run['precision']:.4f} | {run['recall']:.4f} |"
        )
    clean = next((run for run in rows if run["condition"] == "clean"), None)
    if clean:
        lines += ["", "Change against `clean`, in mAP@0.5:", ""]
        for run in rows:
            if run["condition"] == "clean":
                continue
            delta = run["map50"] - clean["map50"]
            lines.append(f"- `{run['condition']}`: {delta:+.4f} ({delta / clean['map50'] * 100:+.1f}%)" if clean["map50"] else f"- `{run['condition']}`: {delta:+.4f}")
    lines += [
        "",
        "Read the deltas as tolerance to that degradation on this subset, not as a prediction",
        "of field performance. A condition that improves the number is possible on a small",
        "subset and is not a reason to degrade photos on purpose.",
        "",
    ]
    path = out_dir / "robustness.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Controlled robustness tests for the detector.")
    parser.add_argument("--weights", default="weights/best.pt")
    parser.add_argument("--data", required=True, help="a YOLO dataset folder with <split>/images and <split>/labels")
    parser.add_argument("--split", default="test")
    parser.add_argument("--limit", type=int, default=60, help="images per condition; 0 means the whole split")
    parser.add_argument("--imgsz", type=int, default=320)
    parser.add_argument("--conditions", default="all", help="comma-separated names, or 'all'")
    parser.add_argument("--out", default="eval/results")
    args = parser.parse_args(argv)

    data_dir = Path(args.data)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    import yaml

    meta = yaml.safe_load((data_dir / "data.yaml").read_text(encoding="utf-8"))
    classes = [meta["names"][index] for index in sorted(meta["names"])] if isinstance(meta["names"], dict) else list(meta["names"])

    wanted = list(CONDITIONS) if args.conditions == "all" else [name.strip() for name in args.conditions.split(",")]
    unknown = [name for name in wanted if name not in CONDITIONS]
    if unknown:
        raise SystemExit(f"unknown condition(s): {', '.join(unknown)}. Known: {', '.join(CONDITIONS)}")

    results_path = out_dir / "robustness.json"
    results = json.loads(results_path.read_text(encoding="utf-8")) if results_path.is_file() else {"runs": []}
    results.update(
        {
            "weights": args.weights,
            "data": str(data_dir),
            "split": args.split,
            "limit": args.limit or None,
            "imgsz": args.imgsz,
            "classes": classes,
            "hardware": hardware_line(),
        }
    )
    results["runs"] = [run for run in results["runs"] if run["condition"] not in wanted]

    for condition in wanted:
        print(f"measuring {condition}...", flush=True)
        run = measure(Path(args.weights), data_dir, classes, args.split, args.limit or None, args.imgsz, condition)
        results["runs"].append(run)
        print(f"  {condition}: mAP@0.5 {run['map50']:.4f} on {run['images']} image(s)", flush=True)
        results_path.write_text(json.dumps(results, indent=2), encoding="utf-8")

    report = write_report(results, out_dir)
    print(f"wrote {results_path} and {report}")
    return 0


if __name__ == "__main__":
    sys.exit(_main())

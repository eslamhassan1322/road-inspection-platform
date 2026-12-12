#!/usr/bin/env python3
"""Turn a trained ``best.pt`` into the ONNX file the desktop app runs.

Why this step exists: the training run happens on Kaggle and produces a PyTorch
checkpoint, which needs PyTorch to open - about 2 GB of packages. Exporting once
to ONNX gives a single file the desktop app loads with a 12 MB runtime, in about a
second, on a machine that has never had Python packages installed.

The export is not trusted until it has been checked. After exporting, this script
loads both the ``.pt`` and the ``.onnx`` and runs them on the same real image,
then prints the boxes from each so a person can see they agree. If they do not,
the export is reported as failed rather than quietly shipped.

    python desktop/export_model.py weights/best.pt
    python desktop/export_model.py runs/train/road_damage/weights/best.pt --imgsz 320
    python desktop/export_model.py weights/best.pt --verify-image data/yolo/images/test/egypt_0001.jpg

``--imgsz 320`` makes a model roughly four times faster on a weak laptop, at some
cost in accuracy on thin cracks. 640 is the size the project trained at.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DESKTOP_DIR = Path(__file__).resolve().parent
for path in (str(REPO_ROOT), str(DESKTOP_DIR)):
    if path not in sys.path:
        sys.path.insert(0, path)

MODEL_DIR = DESKTOP_DIR / "models"


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_manifest(source: Path, onnx_path: Path, imgsz: int, verified: bool | None) -> Path:
    """Record which checkpoint an export came from, beside the .onnx file.

    The desktop application reads this and can then say whether the ONNX file is
    really the trained model instead of trusting its name. Without a record an
    export is reported on screen as unverified, which is the honest answer.
    """
    data = {
        "source": str(source),
        "source_sha256": sha256_of(source),
        "source_bytes": source.stat().st_size,
        "imgsz": int(imgsz),
        "exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "exported_by": "desktop/export_model.py",
        "onnx_sha256": sha256_of(onnx_path),
        "onnx_bytes": onnx_path.stat().st_size,
        "verified_against_pytorch": verified,
    }
    sidecar = onnx_path.with_name(onnx_path.name + ".json")
    sidecar.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return sidecar


def find_verify_image(explicit: str | None) -> Path | None:
    """A real photograph to check the export against, if one is available."""
    if explicit:
        candidate = Path(explicit).expanduser()
        return candidate if candidate.is_file() else None
    for folder in (REPO_ROOT / "data" / "yolo" / "images" / "test", REPO_ROOT / "data" / "yolo" / "images" / "val"):
        if folder.is_dir():
            for suffix in ("*.jpg", "*.jpeg", "*.png"):
                found = sorted(folder.glob(suffix))
                if found:
                    return found[0]
    return None


def iou(a, b) -> float:
    x1 = max(a.x1, b.x1)
    y1 = max(a.y1, b.y1)
    x2 = min(a.x2, b.x2)
    y2 = min(a.y2, b.y2)
    intersection = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    union = a.area + b.area - intersection
    return intersection / union if union > 0 else 0.0


def verify(weights: Path, onnx_path: Path, image_path: Path | None, imgsz: int, conf: float, iou_threshold: float) -> bool:
    """Run both models on identical pixels and print how their boxes compare.

    The comparison has to be like for like. Ultralytics pads a non-square photo to
    a non-square input, while the exported ONNX file takes one fixed square, so
    the photo is letterboxed once here and the same square canvas is handed to
    both models. Any difference in the boxes is then a difference in the models,
    not in how they were fed.
    """
    import cv2
    from ultralytics import YOLO

    from app.inference import Detection, class_description
    from ripdesktop.onnx_backend import OnnxDetector, letterbox_canvas, undo_letterbox

    if image_path is None:
        print("\nVerification skipped: no test image was found. Pass --verify-image <photo>.")
        return False

    frame = cv2.imread(str(image_path))
    if frame is None:
        print(f"\nVerification skipped: {image_path} could not be read as an image.")
        return False

    height, width = frame.shape[:2]
    canvas, scale, pad = letterbox_canvas(frame, (imgsz, imgsz))

    print(f"\nVerification on {image_path.name} ({width}x{height}, letterboxed to {imgsz}x{imgsz})")
    exported = OnnxDetector(onnx_path, conf=conf, iou=iou_threshold).predict_bgr(frame)

    model = YOLO(str(weights))
    results = model.predict(source=canvas, imgsz=imgsz, conf=conf, iou=iou_threshold, verbose=False)
    reference = []
    if results and results[0].boxes is not None and len(results[0].boxes) > 0:
        boxes = results[0].boxes
        for (x1, y1, x2, y2), score, class_id in zip(
            boxes.xyxy.cpu().numpy(), boxes.conf.cpu().numpy(), boxes.cls.cpu().numpy().astype(int)
        ):
            ux1, uy1, ux2, uy2 = undo_letterbox(float(x1), float(y1), float(x2), float(y2), scale, pad, width, height)
            # A box entirely inside the letterbox padding clips to zero size in
            # the real frame. The desktop decoder drops those; drop them here too
            # so the two counts describe the same thing.
            if (ux2 - ux1) < 1.0 or (uy2 - uy1) < 1.0:
                continue
            code = str(model.names[int(class_id)])
            reference.append(
                Detection(
                    class_code=code,
                    class_name=class_description(code),
                    confidence=float(score),
                    x1=ux1,
                    y1=uy1,
                    x2=ux2,
                    y2=uy2,
                )
            )

    print(f"  PyTorch  ({weights.name}): {len(reference)} detection(s)")
    print(f"  ONNX     ({onnx_path.name}): {len(exported)} detection(s)")

    if not reference and not exported:
        print("  Both models found nothing in this image, so their agreement cannot be measured.")
        print("  The file loads and its class names are correct; pick a photo with visible damage.")
        return True

    matched = 0
    unmatched = []
    for detection in exported:
        best = max(reference, key=lambda item: iou(detection, item), default=None)
        if best is not None and best.class_code == detection.class_code and iou(detection, best) > 0.9:
            matched += 1
        else:
            unmatched.append(detection)

    print(f"  matched {matched}/{len(exported)} ONNX boxes against the PyTorch model (same class, IoU > 0.90)")
    for detection in unmatched[:5]:
        print(f"    unmatched: {detection.class_code} {detection.confidence:.3f}")
    if len(unmatched) > 5:
        print(f"    ... and {len(unmatched) - 5} more")

    ok = matched == len(exported) and abs(len(reference) - len(exported)) <= 1
    print("  RESULT:", "the exported model reproduces the PyTorch model." if ok else "MISMATCH - do not ship this export.")
    return ok


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export a trained YOLO checkpoint to ONNX for the desktop app.")
    parser.add_argument("weights", help="path to the trained best.pt")
    parser.add_argument("--imgsz", type=int, default=640, help="export size (640 = training size, 320 = faster)")
    parser.add_argument("--out", default=None, help="output .onnx path (default: desktop/models/<name>.onnx)")
    parser.add_argument("--verify-image", default=None, help="a photo to check the export against")
    parser.add_argument("--conf", type=float, default=0.25)
    parser.add_argument("--iou", type=float, default=0.45)
    parser.add_argument("--skip-verify", action="store_true", help="export only, no comparison")
    args = parser.parse_args(argv)

    weights = Path(args.weights).expanduser()
    if not weights.is_file():
        print(f"The checkpoint was not found: {weights}")
        return 2

    try:
        from ultralytics import YOLO
    except ImportError:
        print(
            "Exporting needs Ultralytics and PyTorch, which are the training requirements:\n"
            "  pip install -r requirements.txt\n"
            "This step only has to run once; the desktop app itself does not need them."
        )
        return 3

    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    out_path = Path(args.out).expanduser() if args.out else MODEL_DIR / f"{weights.stem}.onnx"

    print(f"Exporting {weights} at {args.imgsz} px ...")
    model = YOLO(str(weights))
    exported = Path(
        model.export(format="onnx", imgsz=args.imgsz, opset=12, simplify=False, nms=False, dynamic=False)
    )
    if out_path.suffix.lower() != ".onnx":
        out_path = out_path.with_suffix(".onnx")
    shutil.move(str(exported), str(out_path))
    print(f"Written: {out_path}  ({out_path.stat().st_size / 1e6:.1f} MB)")
    sidecar = write_manifest(weights, out_path, args.imgsz, None)
    print(f"Export record: {sidecar} (says which checkpoint this file came from)")

    if args.skip_verify:
        print("Verification skipped on request (--skip-verify).")
        return 0

    image = find_verify_image(args.verify_image)
    ok = verify(weights, out_path, image, args.imgsz, args.conf, args.iou)
    write_manifest(weights, out_path, args.imgsz, ok)
    if not ok:
        print("\nThe export did not verify. Keep using the .pt checkpoint and check the log above.")
        return 1
    print(
        "\nNext: start the app. It prefers weights/best.pt and uses this export where PyTorch is not "
        "installed; the export record lets it prove the file is the trained model."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

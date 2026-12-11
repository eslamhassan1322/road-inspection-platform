"""Labelling support: read and write YOLO labels for the Egyptian set.

Why this exists: RDD2022 contains almost no Egyptian road imagery, so a model
fine-tuned on it will not transfer for free. The only way to measure that gap is
to label some Egyptian photos by hand. This module is the file layer for that:
one image, one `.txt` beside it, in exactly the format the rest of the project
already reads.

Layout it creates and expects:

    <root>/images/IMG_0001.jpg      the photos
    <root>/labels/IMG_0001.txt      one line per box: class cx cy w h (0..1)
    <root>/classes.txt              the four class codes, one per line
    <root>/data.yaml                ready for Ultralytics, all images as validation
    <root>/labelling_state.json     where the labeller stopped

Design decisions worth defending:

* **Coordinates are fractions, not pixels.** The browser sends 0..1 values, the
  label file stores 0..1 values, and nothing has to know the image size in
  between, so a label written at one resolution is still correct after a resize.
* **An image saved with no boxes still gets a file.** YOLO reads an empty `.txt`
  as "no objects here", which is a real example. A *missing* `.txt` means "not
  labelled yet", and the two must not be confused when counting progress.
* **The resume point is a small JSON file**, not a database, so a student can
  open it, see where they stopped, and fix it by hand if it ever goes wrong.
"""

from __future__ import annotations

import base64
import io
import json
from pathlib import Path

from data.rdd_classes import CLASS_CODES

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ROOT = REPO_ROOT / "data" / "egyptian_set"
IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png", ".bmp", ".webp")


def structure(root: Path | str = DEFAULT_ROOT) -> dict:
    """Return the paths this module works with, creating the folders."""
    root = Path(root)
    images = root / "images"
    labels = root / "labels"
    images.mkdir(parents=True, exist_ok=True)
    labels.mkdir(parents=True, exist_ok=True)
    return {
        "root": root,
        "images": images,
        "labels": labels,
        "classes": root / "classes.txt",
        "state": root / "labelling_state.json",
        "yaml": root / "data.yaml",
    }


def list_images(root: Path | str = DEFAULT_ROOT) -> list[Path]:
    """Every image in the set, in a stable order so an index means something."""
    paths = structure(root)
    return sorted(
        path for path in paths["images"].iterdir() if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES
    )


def label_path(image_path: Path, root: Path | str = DEFAULT_ROOT) -> Path:
    """Where the label file for one image lives."""
    return structure(root)["labels"] / f"{Path(image_path).stem}.txt"


def write_label(image_path: Path, boxes: list[dict], root: Path | str = DEFAULT_ROOT) -> Path:
    """Write one image's boxes as a YOLO label file.

    ``boxes`` carry ``cls`` and ``x1, y1, x2, y2`` as fractions of the image
    size. Values are clamped and sorted, so a box dragged from bottom-right to
    top-left writes the same line as one dragged the other way.
    """
    target = label_path(image_path, root)
    lines = []
    for box in boxes:
        code = box.get("cls")
        if code not in CLASS_CODES:
            continue
        x1, x2 = sorted((float(box["x1"]), float(box["x2"])))
        y1, y2 = sorted((float(box["y1"]), float(box["y2"])))
        x1, x2 = max(0.0, min(1.0, x1)), max(0.0, min(1.0, x2))
        y1, y2 = max(0.0, min(1.0, y1)), max(0.0, min(1.0, y2))
        width, height = x2 - x1, y2 - y1
        if width <= 0 or height <= 0:
            continue
        lines.append(
            f"{CLASS_CODES.index(code)} {(x1 + x2) / 2:.6f} {(y1 + y2) / 2:.6f} {width:.6f} {height:.6f}"
        )
    target.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return target


def read_label(image_path: Path, root: Path | str = DEFAULT_ROOT) -> list[dict]:
    """Read one label file back into the boxes the component draws.

    Returns ``[{"cls", "x1", "y1", "x2", "y2"}]`` in fractions. A missing file
    returns an empty list, which the interface shows as "not labelled yet".
    """
    path = label_path(image_path, root)
    if not path.is_file():
        return []
    boxes = []
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if len(parts) != 5:
            continue
        class_id, cx, cy, width, height = parts
        cx, cy, width, height = float(cx), float(cy), float(width), float(height)
        boxes.append(
            {
                "cls": CLASS_CODES[int(class_id)],
                "x1": cx - width / 2,
                "y1": cy - height / 2,
                "x2": cx + width / 2,
                "y2": cy + height / 2,
            }
        )
    return boxes


def is_labelled(image_path: Path, root: Path | str = DEFAULT_ROOT) -> bool:
    """True when a label file exists, including an intentionally empty one."""
    return label_path(image_path, root).is_file()


def progress(root: Path | str = DEFAULT_ROOT) -> dict:
    """How many images are labelled, for the counter and the resume logic."""
    images = list_images(root)
    done = sum(1 for image in images if is_labelled(image, root))
    return {"total": len(images), "labelled": done, "remaining": len(images) - done}


def write_classes(root: Path | str = DEFAULT_ROOT) -> Path:
    """Write ``classes.txt`` so the folder explains itself without this code."""
    target = structure(root)["classes"]
    target.write_text("\n".join(CLASS_CODES) + "\n", encoding="utf-8")
    return target


def write_data_yaml(root: Path | str = DEFAULT_ROOT) -> Path:
    """Write a data.yaml that evaluates this set without training on it.

    Every image is listed as validation data. That is exactly what the Egyptian
    comparison needs: run the RDD-trained model over these photos and see what it
    does on them.
    """
    paths = structure(root)
    lines = [
        "# Egyptian road set, for measuring how an RDD-trained model transfers.",
        "# Every labelled image is validation data: this set is not used for training.",
        f"path: {paths['root'].resolve()}",
        "train: images",
        "val: images",
        f"nc: {len(CLASS_CODES)}",
        "names:",
    ]
    lines += [f"  {index}: {code}" for index, code in enumerate(CLASS_CODES)]
    paths["yaml"].write_text("\n".join(lines) + "\n", encoding="utf-8")
    return paths["yaml"]


def load_state(root: Path | str = DEFAULT_ROOT) -> dict:
    """The resume point, or a fresh one when the file is missing or broken."""
    path = structure(root)["state"]
    if not path.is_file():
        return {"index": 0}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {"index": int(data.get("index", 0))}
    except (ValueError, TypeError):
        return {"index": 0}


def save_state(index: int, root: Path | str = DEFAULT_ROOT) -> None:
    """Remember where the labeller stopped."""
    structure(root)["state"].write_text(json.dumps({"index": int(index)}, indent=2), encoding="utf-8")


def image_data_url(image_path: Path, max_side: int = 1200) -> str:
    """Encode one image for the browser component, downscaled.

    A full phone photo is several megabytes of base64 on every rerun. The canvas
    is 900 px wide, so anything larger is wasted bytes; the label coordinates are
    fractions, so downscaling cannot shift them.
    """
    from PIL import Image

    with Image.open(image_path) as handle:
        image = handle.convert("RGB")
        if max(image.size) > max_side:
            image.thumbnail((max_side, max_side), Image.LANCZOS)
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=88)
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def save_uploaded(uploaded, root: Path | str = DEFAULT_ROOT) -> Path:
    """Write an uploaded photo into the set and return its path.

    The labelling page is the one place that writes uploads to disk, because a
    label file is useless without the image beside it. The page says so before
    the first upload.
    """
    paths = structure(root)
    name = Path(getattr(uploaded, "name", "image.jpg")).name
    target = paths["images"] / name
    target.write_bytes(uploaded.getvalue())
    return target


def draw_boxes_preview(image_path: Path, root: Path | str = DEFAULT_ROOT):
    """Draw the stored boxes back onto the image.

    This is the round-trip check: a label written in the wrong place shows up
    immediately instead of after a training run.
    """
    from PIL import Image, ImageDraw

    from app.visualise import CLASS_COLOURS, FALLBACK_COLOUR

    image = Image.open(image_path).convert("RGB")
    draw = ImageDraw.Draw(image)
    width, height = image.size
    for box in read_label(image_path, root):
        colour = CLASS_COLOURS.get(box["cls"], FALLBACK_COLOUR)
        rectangle = [box["x1"] * width, box["y1"] * height, box["x2"] * width, box["y2"] * height]
        draw.rectangle(rectangle, outline=(255, 255, 255), width=3)
        draw.rectangle(rectangle, outline=colour, width=2)
    return image

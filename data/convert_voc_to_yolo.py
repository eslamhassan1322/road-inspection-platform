"""Step 2 of the data pipeline: turn Pascal VOC boxes into YOLO label files.

What changes between the two formats:

* VOC stores absolute pixel corners (``xmin, ymin, xmax, ymax``) in an XML file
  next to the image. YOLO stores one line per object in a ``.txt`` file with
  the same name as the image:

      <class_id> <x_centre> <y_centre> <width> <height>

  where every number is divided by the image size, so all values sit between 0
  and 1. Normalised coordinates mean the same label file is correct whatever
  resolution the training script resizes the image to.

Two details worth defending in a viva:

1. VOC coordinates are 1-based and YOLO's are not. The textbook correction is
   to subtract 1 from xmin/ymin. We do not, because the error is half a pixel
   out of thousands, and every published RDD2022 pipeline ignores it. We say so
   here rather than leaving a reader to wonder.
2. Boxes are clipped to the image and degenerate boxes (zero width or height
   after clipping) are dropped. Ultralytics throws away such rows with a
   warning, but dropping them here keeps the class counts in our report honest.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from data.rdd_classes import code_to_id, normalise_code  # noqa: E402


def clip_box(xmin, ymin, xmax, ymax, width, height):
    """Clamp a box to the image bounds.

    Some RDD2022 annotations stick out of the frame by a few pixels. Clipping
    keeps the normalised values inside 0..1, which YOLO requires.
    """
    return (
        max(0.0, min(float(xmin), float(width))),
        max(0.0, min(float(ymin), float(height))),
        max(0.0, min(float(xmax), float(width))),
        max(0.0, min(float(ymax), float(height))),
    )


def voc_to_yolo_lines(width, height, objects, min_box_pixels=2.0):
    """Convert one image's VOC objects into YOLO label lines.

    ``objects`` is the list produced by ``data.verify_rdd2022.parse_voc``.
    Returns ``(lines, stats)`` where ``lines`` are ready to write to the .txt
    file and ``stats`` counts what happened, so the caller can report it:

    * ``written``   boxes that made it into the label file
    * ``dropped``   boxes removed because they were empty or too small
    * ``unknown``   boxes whose class name we do not recognise
    """
    lines = []
    stats = {"written": 0, "dropped": 0, "unknown": 0}

    for obj in objects:
        code = normalise_code(obj["label"])
        if code is None:
            stats["unknown"] += 1
            continue

        xmin, ymin, xmax, ymax = clip_box(
            obj["xmin"], obj["ymin"], obj["xmax"], obj["ymax"], width, height
        )
        box_width = xmax - xmin
        box_height = ymax - ymin
        if box_width < min_box_pixels or box_height < min_box_pixels:
            stats["dropped"] += 1
            continue

        # YOLO wants the centre and the size, not the corners, all normalised.
        centre_x = (xmin + xmax) / 2.0 / width
        centre_y = (ymin + ymax) / 2.0 / height
        norm_width = box_width / width
        norm_height = box_height / height

        # Six decimals is far more precision than a pixel; it also keeps the
        # files small and easy to read when someone opens one to check.
        lines.append(
            f"{code_to_id(code)} {centre_x:.6f} {centre_y:.6f} {norm_width:.6f} {norm_height:.6f}"
        )
        stats["written"] += 1

    return lines, stats


def write_label_file(label_path: Path, lines: list[str]) -> None:
    """Write a YOLO label file, creating the folder if needed.

    An image with no damage gets an empty file on purpose: YOLO treats an empty
    .txt as "this image has no objects", which is useful background training
    data. A *missing* .txt is treated as a broken sample instead.
    """
    label_path.parent.mkdir(parents=True, exist_ok=True)
    label_path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")

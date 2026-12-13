"""Privacy controls: the retention rules in code, and face blurring that leaves the road alone.

Two things live here, and they answer two different questions the specification asks.

**"What do you keep, and for how long?"** ``retention_policy`` states it, and
``plan_image_retention`` / ``apply_image_retention`` act on it. The written version a
person reads is ``docs/PRIVACY.md``; this module is what that document describes, so the
two cannot drift. The rule it enforces is deliberately narrow: a stored photo has a
lifetime, and a record's facts (class, confidence, severity, position, time) do not,
because deleting the record would delete the inspection history the project exists to
keep.

**"Can a person in the photo be identified?"** ``blur_faces`` pixelates faces in the copy
that gets stored. It is off by default and it is a choice the inspector makes per
inspection, because blurring is destructive: the stored photo can no longer prove what a
face looked like, which matters if the photo is evidence of a collision.

Why a face detector and not a "blur everything that is not road" filter: the second one
destroys the evidence the record exists for. The requirement is that the road itself is
never blurred, so the detector has to be precise rather than eager, and the threshold is
set from measurement rather than taste.

The measurement, on the project's own Egyptian road set (3,563 real photos):

===============================================  =============  ======================
threshold                                         road photos    real faces found
                                                  with a hit     (3 test portraits)
===============================================  =============  ======================
0.60                                              7 / 300        1, 1, 2
0.75                                              1 / 300        1, 1, 2
0.85                                              0 / 300        1, 1, 2
0.90                                              0 / 300        1, 1, 2
0.95                                              0 / 300        0, 0, 0
===============================================  =============  ======================

0.85 is the chosen threshold: it never fired on a road photo in the 300-photo sweep and
still found every real face. Run over all 3,563 photos at 0.85 it fired once, and that
one detection is a real face - a woman visible at the edge of a frame, cropped and
inspected by eye. 0.95 is where it stops being useful, so the margin above the chosen
value is real but not large, and the sweep is repeated in ``tests/test_privacy.py`` on
the three portraits so a future change to the threshold cannot quietly break it.

``blur_regions`` is what makes "the road itself is not touched" checkable rather than
hoped for: it pixelates inside the boxes and copies every other pixel through unchanged,
and a test asserts the outside pixels are byte-identical. A face box is widened by a
margin first, because a pixelation that stops at the detector's box leaves a readable
outline.

Not implemented, and deliberately not faked: **licence plate blurring**. There is no plate
detector in this environment, the project has no annotated plate data to train or check
one, and a brightness-and-shape heuristic would blur chrome, lane markings and shadows on
a road while missing a plate at an angle - it would fail silently and look like it
worked. ``docs/PRIVACY.md`` says so in the same words, and the retention rule is the
control that actually limits plate exposure in stored photos.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from PIL import Image

from app import database

REPO_ROOT = Path(__file__).resolve().parent.parent

# The detector that ships with this repository. It is a 232 KB ONNX model from the
# OpenCV Zoo (MIT licence, provenance in docs/PRIVACY.md), committed so that blurring
# works offline and on the deployed application instead of needing a download at run
# time. When the file is absent the feature reports itself unavailable and stores the
# photo unblurred rather than pretending.
FACE_MODEL = REPO_ROOT / "app" / "models" / "face_detection_yunet_2023mar.onnx"
FACE_MODEL_NAME = "face_detection_yunet_2023mar.onnx"

# Measured, not chosen: see the table in this module's docstring.
FACE_SCORE_THRESHOLD = 0.85

# How coarsely a face is pixelated. 12 blocks across a face is far past the point where
# a feature can be read, and it is still obviously a face-shaped patch, which is the
# honest thing to show: the record says a face was there.
BLUR_BLOCKS = 12

# A face box is widened before blurring, as a fraction of the box's own size. A blur that
# stops exactly at the detector's box leaves a readable jaw line and hair outline.
BLUR_MARGIN = 0.15

# How long a stored photo lives before the retention command removes it. A record keeps
# its facts forever; the picture is the part with a lifetime.
IMAGE_RETENTION_DAYS = 90


def face_model_path() -> Path:
    """Where the face detector is expected."""
    return FACE_MODEL


def face_detector_available() -> tuple[bool, str]:
    """Whether face blurring can run here, and why not when it cannot.

    Three things have to be true: the model file is in the repository, OpenCV is
    installed, and this OpenCV build carries ``FaceDetectorYN``. Each failure has its own
    sentence, because "blurring is unavailable" with no reason is the kind of message
    that gets ignored.
    """
    if not FACE_MODEL.is_file():
        return False, (
            f"The face detector is not in this checkout ({FACE_MODEL.relative_to(REPO_ROOT)}), so faces cannot be "
            "blurred. Photos are stored as they are."
        )
    try:
        import cv2
    except Exception as exc:  # noqa: BLE001 - reported, never swallowed
        return False, f"OpenCV could not be imported ({exc}), so faces cannot be blurred."
    if not hasattr(cv2, "FaceDetectorYN"):
        return False, (
            f"This OpenCV build ({cv2.__version__}) has no FaceDetectorYN, so faces cannot be blurred. "
            "opencv-python 4.5.4 or newer provides it."
        )
    return True, ""


def detect_faces(image: Image.Image, threshold: float = FACE_SCORE_THRESHOLD) -> dict:
    """Find faces in a photo, with the reason when the detector cannot run.

    Returns a report rather than a bare list so the caller can store what happened: a
    record that says "no face found" is different from one that says "the detector was
    unavailable", and only one of those is a privacy claim.
    """
    available, reason = face_detector_available()
    report = {
        "status": "unavailable",
        "available": False,
        "reason": reason,
        "model": FACE_MODEL_NAME,
        "threshold": threshold,
        "count": 0,
        "boxes": [],
    }
    if not available:
        return report

    import cv2
    import numpy as np

    detector = cv2.FaceDetectorYN.create(str(FACE_MODEL), "", (320, 320), threshold, 0.3, 5000)
    array = np.array(image.convert("RGB"))[:, :, ::-1]  # PIL is RGB, OpenCV wants BGR
    height, width = array.shape[:2]
    detector.setInputSize((width, height))
    _, found = detector.detect(array)

    boxes = []
    if found is not None:
        for row in found:
            x, y, w, h = (float(value) for value in row[:4])
            boxes.append(
                {
                    "x1": round(x, 1),
                    "y1": round(y, 1),
                    "x2": round(x + w, 1),
                    "y2": round(y + h, 1),
                    "score": round(float(row[-1]), 4),
                }
            )
    report.update(
        {
            "status": "found" if boxes else "no_face_found",
            "available": True,
            "count": len(boxes),
            "boxes": boxes,
        }
    )
    return report


def expand_box(box: dict, margin: float = BLUR_MARGIN, width: int | None = None, height: int | None = None) -> tuple:
    """Grow a box by ``margin`` of its own size and clip it to the image.

    Clipping matters: a box at the frame edge would otherwise produce a negative
    coordinate and a paste that silently does nothing.
    """
    span_x = max(1.0, box["x2"] - box["x1"])
    span_y = max(1.0, box["y2"] - box["y1"])
    x1 = box["x1"] - margin * span_x
    y1 = box["y1"] - margin * span_y
    x2 = box["x2"] + margin * span_x
    y2 = box["y2"] + margin * span_y
    if width is not None:
        x1, x2 = max(0.0, x1), min(float(width), x2)
    if height is not None:
        y1, y2 = max(0.0, y1), min(float(height), y2)
    return int(round(x1)), int(round(y1)), int(round(x2)), int(round(y2))


def blur_regions(image: Image.Image, regions: list[tuple], blocks: int = BLUR_BLOCKS) -> Image.Image:
    """Pixelate each region and copy every other pixel through unchanged.

    The copy is the point: this is what lets a test assert that the road is untouched.
    Pixelation rather than a gaussian blur because pixelation destroys the detail
    irreversibly at this block size, while a blur leaves a recoverable low-frequency
    image that a sharpening filter can partly undo.
    """
    result = image.convert("RGB").copy()
    for x1, y1, x2, y2 in regions:
        if x2 - x1 < 2 or y2 - y1 < 2:
            continue
        patch = result.crop((x1, y1, x2, y2))
        tiny = patch.resize((max(1, blocks), max(1, blocks)), Image.Resampling.NEAREST)
        result.paste(tiny.resize((x2 - x1, y2 - y1), Image.Resampling.NEAREST), (x1, y1))
    return result


def blur_faces(image: Image.Image, threshold: float = FACE_SCORE_THRESHOLD) -> tuple[Image.Image, dict]:
    """Blur the faces in one photo and return the image with the report of what happened.

    The returned report is what gets stored on the record, so the record can say whether
    its own stored photo was blurred, and why not when it was not.
    """
    report = detect_faces(image, threshold=threshold)
    if report["status"] != "found":
        report["blurred"] = False
        return image.convert("RGB"), report

    regions = [expand_box(box, BLUR_MARGIN, image.width, image.height) for box in report["boxes"]]
    blurred = blur_regions(image, regions)
    report.update(
        {
            "status": "blurred",
            "blurred": True,
            "method": "pixelate",
            "blocks": BLUR_BLOCKS,
            "margin": BLUR_MARGIN,
            "regions": [{"x1": x1, "y1": y1, "x2": x2, "y2": y2} for x1, y1, x2, y2 in regions],
        }
    )
    return blurred, report


# ---------------------------------------------------------------------------
# retention
# ---------------------------------------------------------------------------

def retention_policy() -> dict:
    """The retention rules this project actually applies, as data.

    ``docs/PRIVACY.md`` describes the same numbers in prose. Anything that is not
    enforced by code is marked as a manual step rather than described as automatic,
    because a policy that claims automation it does not have is worse than no policy.
    """
    from app import backup

    return {
        "stored_photos_days": IMAGE_RETENTION_DAYS,
        "stored_photos_rule": (
            "A stored photo is deleted by `python -m app.privacy retention --apply` once it is older than "
            f"{IMAGE_RETENTION_DAYS} days. It is not deleted automatically on a timer: nothing in this application runs "
            "in the background, so the command is the control and the Backup and sync page offers the same action."
        ),
        "records_kept": (
            "An inspection record (class, confidence, severity, position, time, model version) has no expiry. It is the "
            "inspection history the project exists to keep, and it is deleted only when a person deletes it."
        ),
        "backups_kept": backup.KEEP_BACKUPS,
        "backups_rule": (
            f"The newest {backup.KEEP_BACKUPS} database copies are kept; older ones are dropped by the backup prune, "
            "which the Backup and sync page runs. A backup contains whatever the live database contained when it was taken."
        ),
        "exports": (
            "A CSV, PDF or bundle you export is yours: it leaves this application and nothing here can delete it."
        ),
        "surfaces_reached": {
            "live database": "reached, for photos older than the window, and for a photo whose record was deleted",
            "second database file": "reached only when the command is given the same --db path",
            "database copies": "not reached; the backup prune keeps the newest copies",
            "sync bundle with images": "not reached; it leaves the application",
            "report PDF": "not reached; it leaves the application",
            "JSON export": "carries no photos",
            "YOLO labelling export": "not reached; it is a dataset on disk",
        },
        "faces": (
            "Face blurring is off by default and applies only to the copies stored with a record. When the detector is "
            "unavailable the record says so; it never claims a photo was blurred when it was not."
        ),
        "plates": (
            "Licence plate blurring is not implemented. See docs/PRIVACY.md for the reason and what it would take."
        ),
    }


def plan_image_retention(days: int = IMAGE_RETENTION_DAYS, db_path=None) -> dict:
    """Which stored photos are older than the window, without deleting anything."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
    with database.connect(db_path) as connection:
        aged = connection.execute(
            """
            SELECT im.inspection_id AS inspection_id, im.stored_at AS stored_at,
                   i.report_reference AS report_reference, i.created_at AS created_at
            FROM inspection_images im JOIN inspections i ON i.id = im.inspection_id
            WHERE im.stored_at IS NOT NULL AND im.stored_at < ?
            ORDER BY im.stored_at
            """,
            (cutoff,),
        ).fetchall()
        # ``inspection_images.inspection_id`` cascades, so a photo normally goes when its record
        # goes. This branch covers a database written by something that had foreign keys off -
        # an older build, or another tool - where a photo can outlive its record, have no page
        # that shows it, and be invisible to the join above. It is still a photo of a road.
        orphaned = connection.execute(
            """
            SELECT im.inspection_id AS inspection_id, im.stored_at AS stored_at,
                   NULL AS report_reference, NULL AS created_at
            FROM inspection_images im LEFT JOIN inspections i ON i.id = im.inspection_id
            WHERE i.id IS NULL
            ORDER BY im.stored_at
            """
        ).fetchall()
    photos = [{**dict(row), "reason": "older than the window"} for row in aged]
    photos += [{**dict(row), "reason": "the record it belonged to was deleted"} for row in orphaned]
    return {
        "days": days,
        "cutoff": cutoff,
        "count": len(photos),
        "aged": len(aged),
        "orphaned": len(orphaned),
        "photos": photos,
    }


def apply_image_retention(days: int = IMAGE_RETENTION_DAYS, db_path=None) -> dict:
    """Delete the stored photos past the window and keep every record.

    Only ``inspection_images`` rows are removed. The inspection, its detections, its
    reviews and its position are untouched, so the history stays whole and only the
    picture goes - which is the whole point of separating them.
    """
    plan = plan_image_retention(days=days, db_path=db_path)
    if not plan["count"]:
        return {**plan, "deleted": 0}
    ids = [row["inspection_id"] for row in plan["photos"]]
    with database.connect(db_path) as connection:
        connection.executemany("DELETE FROM inspection_images WHERE inspection_id = ?", [(value,) for value in ids])
    return {**plan, "deleted": len(ids)}


def _main(argv: list[str] | None = None) -> int:
    """Command line: check the detector, or apply the retention rule."""
    parser = argparse.ArgumentParser(description="Privacy controls for the inspection database.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("check", help="say whether face blurring can run here")

    retention = subparsers.add_parser("retention", help="delete stored photos older than the window")
    retention.add_argument("--days", type=int, default=IMAGE_RETENTION_DAYS)
    retention.add_argument("--apply", action="store_true", help="actually delete; without it the command only reports")
    retention.add_argument("--db", default=None)

    args = parser.parse_args(argv)

    if args.command == "check":
        available, reason = face_detector_available()
        print("face blurring available:", "yes" if available else "no")
        if reason:
            print(reason)
        print(f"threshold {FACE_SCORE_THRESHOLD}, model {FACE_MODEL_NAME}")
        return 0 if available else 1

    if args.command == "retention":
        result = apply_image_retention(args.days, args.db) if args.apply else plan_image_retention(args.days, args.db)
        print(json.dumps({k: v for k, v in result.items() if k != "photos"}, indent=2))
        for photo in result["photos"][:20]:
            print(f"  {photo['report_reference']} stored {photo['stored_at']}")
        if not args.apply and result["count"]:
            print("nothing deleted: run with --apply to delete these photos")
        return 0

    return 2


if __name__ == "__main__":
    sys.exit(_main())

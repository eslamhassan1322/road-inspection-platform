"""The one path from an image to a stored inspection record.

Why this module exists: the same steps - detect, score the severity, score the
priority, draw the boxes, stamp the versions, store the record - have to happen
whether the caller is the Streamlit page or the REST API. Before this module
those steps lived inside ``app/streamlit_app.py``, which calls ``main()`` the
moment it is imported, so nothing else could reuse them without starting a
Streamlit session. Keeping one function here means the web page and the API
cannot drift apart in how they compute or save a result.

Nothing in this module invents a value. The detections come from the model, the
severity and priority from ``app/severity.py``, the version stamp from the files
on disk, and a coordinate is stored only when the caller supplies one together
with where it came from.
"""

from __future__ import annotations

import io
from pathlib import Path

from PIL import Image

import json

from app import database, privacy, quality, severity, settings, versions, visualise
from app.inference import DamageDetector


def image_to_jpeg(image: Image.Image, max_side: int = 1280) -> bytes:
    """Compress an image for storage, keeping the aspect ratio.

    Only used when the caller asks to keep the image with the record. The cap
    keeps a phone photo from bloating the database.
    """
    copy = image.convert("RGB")
    if max(copy.size) > max_side:
        copy.thumbnail((max_side, max_side), Image.LANCZOS)
    buffer = io.BytesIO()
    copy.save(buffer, format="JPEG", quality=85)
    return buffer.getvalue()


def run_inspection(
    image: Image.Image,
    source_name: str,
    location: str,
    keep_image: bool,
    detector: DamageDetector,
    conf: float,
    iou: float,
    source_type: str = "image",
    frame_index: int | None = None,
    road_type: str = severity.DEFAULT_ROAD_TYPE,
    survey_id: int | None = None,
    survey_position: int | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
    gps_source: str | None = None,
    gps_accuracy_m: float | None = None,
    gps_fixed_at: str | None = None,
    gps_judged_against: str | None = None,
    district: str | None = None,
    segment_id: int | None = None,
    created_by: str | None = None,
    quality_report: dict | None = None,
    blur_faces: bool = False,
    db_path: Path | str | None = None,
) -> dict:
    """Detect, assess, draw and store one frame. Returns everything to display.

    This is the single path from an image to a stored record, used by the image
    page, the video page, the camera page and the REST API, so they cannot drift
    apart in how they compute or save a result.

    ``db_path`` selects the database file; ``None`` means the application's own
    database, which is what every Streamlit page wants. The API passes its own
    path so a test or a second deployment cannot write into the real one.

    ``created_by`` is stored on the record as plain text. The API puts the label
    of the key that made the request there, so a record written over HTTP can be
    traced to a client without a user table or a role system.

    ``quality_report`` is the result of ``app.quality.assess`` when the caller has
    already measured the photo. When it is omitted the measurement is made here, so
    a record can always say whether its own photo was blurred, dark or too small -
    a warning that used to live only on screen and vanished with the page.

    ``blur_faces`` pixelates faces in the copies that are stored, and only in those:
    detection runs on the photo as it was taken, so a blurred face can never change what
    the model found. The record carries the outcome in ``privacy_json``, including the
    case where the detector was unavailable and nothing was blurred.
    """
    if quality_report is None:
        quality_report = quality.assess(image)
    detections = detector.predict(image, frame_index=frame_index, conf=conf, iou=iou)
    assessment = severity.assess(detections, image.width, image.height)
    priority_info = severity.priority(assessment.score, road_type)
    annotated = visualise.draw_detections(image, detections)

    detection_dicts = [item.as_dict(image.width, image.height) for item in detections]
    # The band thresholds in force at this moment, read once and stamped on the record: a band
    # read later under different settings would otherwise silently mean something else.
    _bands = settings.thresholds()
    band_stamp = {
        "high": _bands.get("high"),
        "medium": _bands.get("medium"),
        "unsupported_classes": list(_bands.get("unsupported_classes", ())),
    }
    record = {
        "source_type": source_type,
        "source_name": source_name,
        "frame_index": frame_index,
        "location": location,
        "model_weights": str(detector.weights_path) if detector.weights_path else None,
        "imgsz": detector.imgsz,
        "conf_threshold": conf,
        "iou_threshold": iou,
        "image_width": image.width,
        "image_height": image.height,
        "severity_level": assessment.level,
        "severity_score": assessment.score,
        "severity_reasons": assessment.reasons,
        "recommendation": assessment.recommendation,
        "road_type": priority_info["road_type"],
        "priority_score": priority_info["priority_score"],
        "survey_id": survey_id,
        "survey_position": survey_position,
        "latitude": latitude,
        "longitude": longitude,
        "gps_source": gps_source,
        # Both stay None when nobody recorded them: an absent accuracy is stored as
        # absent, never as a comfortable default.
        "gps_accuracy_m": gps_accuracy_m,
        "gps_fixed_at": gps_fixed_at,
        "district": district,
        "segment_id": segment_id,
        "created_by": created_by,
        "quality_status": "usable" if quality_report.get("ok") else "flagged",
        # The band thresholds in force at this moment, stamped on the record: a band read later
        # under different settings would otherwise silently mean something else.
        "bands_json": json.dumps(band_stamp, sort_keys=True),
        "quality_json": json.dumps(quality_report, sort_keys=True),
    }
    # What produced this record, stamped at save time: application build, model and
    # dataset versions, and a hash of the checkpoint itself.
    record.update(versions.stamp(detector.weights_path))

    original_bytes = annotated_bytes = None
    privacy_report = None
    if blur_faces:
        # Only the stored copies are blurred. The detections above were made on the photo
        # as it was taken, so blurring cannot change the result, and the annotated copy is
        # blurred too: leaving an unblurred face in the picture that travels with the
        # report would defeat the point.
        stored_original, privacy_report = privacy.blur_faces(image)
        stored_annotated, annotated_report = privacy.blur_faces(annotated)
        privacy_report["annotated_faces"] = annotated_report["count"]
        record["privacy_json"] = json.dumps(privacy_report, sort_keys=True)
        image, annotated = stored_original, stored_annotated
    if keep_image:
        original_bytes = image_to_jpeg(image)
        annotated_bytes = image_to_jpeg(annotated)

    inspection_id = database.save_inspection(
        record,
        detection_dicts,
        db_path=db_path,
        original_jpeg=original_bytes,
        annotated_jpeg=annotated_bytes,
    )
    stored = database.get_inspection(inspection_id, db_path=db_path) or {}

    return {
        "inspection_id": inspection_id,
        "report_reference": stored.get("report_reference"),
        "created_at": stored.get("created_at"),
        "source_name": source_name,
        "source_type": source_type,
        "frame_index": frame_index,
        "location": location,
        "detections": detection_dicts,
        "assessment": assessment,
        "priority": priority_info,
        "annotated_image": annotated,
        "alt_text": visualise.describe_image(detections, image.width, image.height),
        "annotated_jpeg": image_to_jpeg(annotated) if not keep_image else annotated_bytes,
        "kept_image": keep_image,
        "quality": quality_report,
        "privacy": privacy_report,
        # The coordinate and everything known about it, so the result page can say how
        # good the fix is without querying the record again.
        "latitude": latitude,
        "longitude": longitude,
        "gps_source": gps_source,
        "gps_accuracy_m": gps_accuracy_m,
        "gps_fixed_at": gps_fixed_at,
        "gps_judged_against": gps_judged_against,
    }

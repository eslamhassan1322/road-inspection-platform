"""Build the downloadable reports: CSV, PDF and JSON.

Why three formats: they answer three different needs. CSV opens in Excel for a
supervisor who wants to filter and count. PDF is the printable one-page record
of a single inspection. JSON keeps every field for anyone who wants to re-analyse
the run.

All three are generated from stored inspection records, so a report can only
ever contain numbers that are also in the database. Nothing is recomputed with
different settings at download time, which is how report and dashboard drift
apart in student projects.

The PDF is built with ReportLab, which writes a real PDF (text stays
selectable) rather than printing an image of a page.
"""

from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timezone

import json

from app import geo, settings as settings_module
from app.inference import class_description
from app.severity import confidence_band

CSV_HEADER = [
    "inspection_id",
    "created_at",
    "source_type",
    "source_name",
    "frame_index",
    "severity_level",
    "severity_score",
    "class_code",
    "class_name",
    "confidence",
    "confidence_band",
    "band_thresholds",
    "x1",
    "y1",
    "x2",
    "y2",
    "area_ratio",
]


def _record_bands(inspection: dict) -> tuple[float, float, str]:
    """The band thresholds this record was analysed under, and where they came from.

    A stored band belongs to the thresholds in force when it was computed. Reading it with
    today's settings would relabel old detections without changing a single number they were
    derived from, so the record's own stamp wins and the report says which it used.
    """
    stamped = inspection.get("bands_json")
    if stamped:
        try:
            parsed = json.loads(stamped)
            return float(parsed["high"]), float(parsed["medium"]), "stamped on the record"
        except (ValueError, KeyError, TypeError):
            pass
    current = settings_module.thresholds()
    return float(current["high"]), float(current["medium"]), "this installation's settings"


def build_csv(inspections: list[dict]) -> bytes:
    """One row per detection, with the inspection's fields repeated.

    Repeating the inspection columns keeps the file usable with a pivot table
    without a second lookup: a flat table is what spreadsheet software expects.
    Inspections with no detections still get one row, so a clean road is not
    silently missing from the export.
    """
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(CSV_HEADER)

    for inspection in inspections:
        base = [
            inspection.get("id"),
            inspection.get("created_at"),
            inspection.get("source_type"),
            inspection.get("source_name"),
            inspection.get("frame_index"),
            inspection.get("severity_level"),
            inspection.get("severity_score"),
        ]
        detections = inspection.get("detections", [])
        if not detections:
            writer.writerow(base + ["", "", "", "", "", "", "", "", "", ""])
            continue
        high, medium, _source = _record_bands(inspection)
        for detection in detections:
            writer.writerow(
                base
                + [
                    detection.get("class_code", ""),
                    class_description(detection.get("class_code", "")),
                    round(float(detection.get("confidence", 0.0)), 4),
                    confidence_band(detection.get("confidence"), high=high, medium=medium),
                    f"{high:.2f}/{medium:.2f}",
                    round(float(detection.get("x1", 0.0)), 1),
                    round(float(detection.get("y1", 0.0)), 1),
                    round(float(detection.get("x2", 0.0)), 1),
                    round(float(detection.get("y2", 0.0)), 1),
                    round(float(detection.get("area_ratio", 0.0)), 5),
                ]
            )
    return buffer.getvalue().encode("utf-8")


def build_json(inspections: list[dict]) -> bytes:
    """The full record, including the settings each inspection ran with.

    The photos are deliberately **not** in this file. The record dicts carry the image bytes, and
    dumping them put a Python repr of a JPEG into a JSON export: unreadable, enormous, and a
    disclosure nobody asked for in a file they thought was numbers. Each record says instead
    whether an image exists and that it is not here, so a reader knows to fetch it from the
    application rather than assuming there was none.
    """
    cleaned = []
    for inspection in inspections:
        record = {
            key: value for key, value in inspection.items()
            if key not in ("original_jpeg", "annotated_jpeg")
        }
        record["images_included"] = False
        record["has_original_image"] = bool(inspection.get("original_jpeg"))
        record["has_annotated_image"] = bool(inspection.get("annotated_jpeg"))
        cleaned.append(record)
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "application": "Smart Road Inspection Platform",
        "inspection_count": len(cleaned),
        "images_included": False,
        "images_note": (
            "This export carries no photos. The stored images stay in the application's database and are "
            "subject to its retention rule; ask the application for them, or export the PDF report, which "
            "carries the annotated image when one is stored."
        ),
        "inspections": cleaned,
    }
    return json.dumps(payload, indent=2, default=str).encode("utf-8")


def build_pdf(inspection: dict, annotated_image_bytes: bytes | None = None) -> bytes:
    """One inspection as a printable A4 page.

    ``annotated_image_bytes`` is the annotated JPEG, when the user still has the
    frame in the session. The database deliberately does not keep images, so an
    older record produces a PDF without the picture and says so in a note
    instead of leaving a blank space that looks like a bug.
    """
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.lib.utils import ImageReader
    from reportlab.platypus import (
        Image,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    buffer = io.BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title=f"Inspection report {inspection.get('id')}",
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("TitleX", parent=styles["Title"], fontSize=17, spaceAfter=4)
    small_style = ParagraphStyle("SmallX", parent=styles["BodyText"], fontSize=8, textColor=colors.HexColor("#444444"))
    body_style = ParagraphStyle("BodyX", parent=styles["BodyText"], fontSize=9.5, leading=13)

    story = [
        Paragraph("Smart Road Inspection Platform", title_style),
        Paragraph("Road damage inspection report", styles["Heading2"]),
        Paragraph(
            "Generated by the project application from its stored inspection record. "
            "Detection results come from the YOLO model named below.",
            small_style,
        ),
        Spacer(1, 6 * mm),
    ]

    meta_rows = [
        ["Inspection ID", str(inspection.get("id", ""))],
        ["Date and time (UTC)", str(inspection.get("created_at", ""))],
        ["Source", f"{inspection.get('source_type', '')}: {inspection.get('source_name', '')}"],
        ["Frame index", str(inspection.get("frame_index")) if inspection.get("frame_index") is not None else "not applicable"],
        ["Image size", f"{inspection.get('image_width', '?')} x {inspection.get('image_height', '?')} px"],
        ["Model weights", str(inspection.get("model_weights", "not recorded"))],
        ["Confidence / IoU thresholds", f"{inspection.get('conf_threshold')} / {inspection.get('iou_threshold')}"],
        ["Inference image size", f"{inspection.get('imgsz')} px"],
        [
            "Coordinate",
            geo.describe_fix(
                inspection.get("latitude"),
                inspection.get("longitude"),
                inspection.get("gps_accuracy_m"),
                inspection.get("gps_source"),
                inspection.get("gps_fixed_at"),
            ),
        ],
    ]
    meta_table = Table(meta_rows, colWidths=[52 * mm, 116 * mm])
    meta_table.setStyle(
        TableStyle(
            [
                ("FONT", (0, 0), (-1, -1), "Helvetica", 9),
                ("TEXTCOLOR", (0, 0), (0, -1), colors.HexColor("#333333")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ("LINEBELOW", (0, 0), (-1, -2), 0.25, colors.HexColor("#dddddd")),
            ]
        )
    )
    story += [meta_table, Spacer(1, 5 * mm)]

    story.append(Paragraph("Severity assessment", styles["Heading3"]))
    story.append(
        Paragraph(
            f"<b>{inspection.get('severity_level', '')}</b> "
            f"(score {float(inspection.get('severity_score') or 0):.1f} out of 100)",
            body_style,
        )
    )
    reasons = inspection.get("severity_reasons") or ""
    if isinstance(reasons, str):
        reasons = [part for part in reasons.split(" | ") if part]
    for reason in reasons:
        story.append(Paragraph(f"&bull; {reason}", body_style))
    story.append(Spacer(1, 2 * mm))
    story.append(
        Paragraph(
            "The severity level is a documented triage rule applied to the detected boxes, not a "
            "trained classifier: the dataset carries no severity labels. The rule and its constants "
            "are in app/severity.py.",
            small_style,
        )
    )

    detections = inspection.get("detections", [])
    band_high, band_medium, band_source = _record_bands(inspection)
    story.append(Spacer(1, 5 * mm))
    story.append(Paragraph(f"Detections ({len(detections)})", styles["Heading3"]))
    story.append(
        Paragraph(
            f"Confidence bands on this page are computed at High {band_high:.2f} and above and Medium "
            f"{band_medium:.2f} to {band_high:.2f}, {band_source}."
            + (
                ""
                if (band_high, band_medium) == (0.70, 0.45)
                else " Those are not the thresholds the project ships with, so a band here is not the band "
                     "another installation would print for the same confidence."
            ),
            small_style,
        )
    )

    if detections:
        table_data = [["#", "Class", "Description", "Confidence", "Band", "Box (x1, y1, x2, y2)", "Area of frame"]]
        for index, detection in enumerate(detections, start=1):
            table_data.append(
                [
                    str(index),
                    detection.get("class_code", ""),
                    class_description(detection.get("class_code", "")),
                    f"{float(detection.get('confidence', 0)) * 100:.1f}%",
                    confidence_band(detection.get("confidence"), high=band_high, medium=band_medium),
                    f"{float(detection.get('x1', 0)):.0f}, {float(detection.get('y1', 0)):.0f}, "
                    f"{float(detection.get('x2', 0)):.0f}, {float(detection.get('y2', 0)):.0f}",
                    f"{float(detection.get('area_ratio', 0)) * 100:.2f}%",
                ]
            )
        detection_table = Table(table_data, colWidths=[8 * mm, 16 * mm, 38 * mm, 20 * mm, 15 * mm, 45 * mm, 20 * mm])
        detection_table.setStyle(
            TableStyle(
                [
                    ("FONT", (0, 0), (-1, -1), "Helvetica", 8.5),
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eeeeee")),
                    ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#cccccc")),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("ALIGN", (3, 1), (3, -1), "RIGHT"),
                    ("ALIGN", (6, 1), (6, -1), "RIGHT"),
                ]
            )
        )
        story.append(detection_table)
    else:
        story.append(Paragraph("No damage was detected above the confidence threshold.", body_style))

    if annotated_image_bytes:
        story.append(Spacer(1, 6 * mm))
        story.append(Paragraph("Annotated frame", styles["Heading3"]))
        reader = ImageReader(io.BytesIO(annotated_image_bytes))
        width_px, height_px = reader.getSize()
        target_width = 150 * mm
        target_height = target_width * height_px / max(1, width_px)
        max_height = 105 * mm
        if target_height > max_height:
            target_height = max_height
            target_width = target_height * width_px / max(1, height_px)
        story.append(Image(io.BytesIO(annotated_image_bytes), width=target_width, height=target_height))
        story.append(
            Paragraph(
                "Boxes are labelled with the damage class, its plain-English name and the model's "
                "confidence. The same information is in the table above.",
                small_style,
            )
        )
    else:
        story.append(Spacer(1, 6 * mm))
        story.append(
            Paragraph(
                "No annotated image is attached: the application keeps uploaded images in memory only "
                "and does not store them, so only records from the current session can include the frame.",
                small_style,
            )
        )

    document.build(story)
    return buffer.getvalue()

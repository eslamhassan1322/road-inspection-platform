"""Smart Road Inspection Platform: the Streamlit application.

Run it from the repository root:

    streamlit run app/streamlit_app.py

The pages, in the order the sidebar shows them:

* Dashboard        counts and charts built from the stored inspection records
* Analytics        every headline number from all four analytics pages, in one place
* New inspection   upload one image, run the model, read the result, save it
* Video (optional) sample a video and inspect individual frames
* History          every stored inspection, searchable, filterable, deletable
* Reports          export CSV and PDF from the records
* About            model status, documentation, limitations, accessibility

Two rules run through the whole file:

1. **Nothing is invented.** Every number on screen comes from the model or from
   the database. When there are no records the dashboard shows zeros, and when
   there are no weights the inspection page says so and disables the button.
2. **The page code stays thin.** Detection lives in app/inference.py, the
   severity rule in app/severity.py, storage in app/database.py and file
   building in app/reports.py. This file arranges widgets and calls those.
"""

from __future__ import annotations

import io
import json
from html import escape
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import streamlit as st
from PIL import Image

# Run from anywhere: make the repository root importable before importing app.*
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app import (  # noqa: E402
    auth,
    camera,
    model_card_page,
    analytics_page,
    config,
    database,
    i18n,
    geo,
    geolocation,
    labelling,
    labelling_page,
    map_page,
    privacy,
    quality,
    alerts_page,
    backup_page,
    defects_page,
    rci_page,
    review_page,
    review_state,
    risk_page,
    settings,
    roads_page,
    trends_page,
    versions,
    reports,
    severity,
    design as styles,
    threshold_page,
    visualise,
)  # noqa: E402
from app.inference import DamageDetector, ModelUnavailable, class_description  # noqa: E402
from app.pipeline import run_inspection  # noqa: E402

st.set_page_config(
    page_title=config.APP_TITLE,
    page_icon="🛣️",
    layout="wide",
    initial_sidebar_state="expanded",
)
styles.inject(st)

# The chosen interface language. It lives in a module-level dict because the page
# functions are plain functions: setting it once in main() is simpler than
# threading a language argument through every one of them.
_LANG = {"code": i18n.DEFAULT_LANGUAGE}


def tr(text: str) -> str:
    """Translate one interface string for the current language."""
    return i18n.t(text, _LANG["code"])

SEVERITY_ORDER = ["High", "Medium", "Low"]
CLASS_ORDER = ["D00", "D10", "D20", "D40"]


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------

def page_header(title: str, subtitle: str, status: str | None = None) -> None:
    """The band at the top of every page: its name, its purpose, and a status line where one helps.

    The title and subtitle are translated here rather than at every call site, so a page
    cannot forget its own heading, and every page gets the same header from the design system.
    """
    st.markdown(
        styles.page_header_html(tr(title), tr(subtitle), status),
        unsafe_allow_html=True,
    )


def empty_state(title: str, body: str, hint: str | None = None) -> None:
    """What a page says when it has nothing to show yet: what it is for and what to do first."""
    st.markdown(styles.empty_state_html(title, body, hint), unsafe_allow_html=True)


def severity_badge(level: str, score: float | None = None) -> None:
    """Show the severity as a badge whose text carries the meaning."""
    st.markdown(styles.severity_badge_html(level, score), unsafe_allow_html=True)


def muted(text: str) -> None:
    st.markdown(f'<p class="rip-muted">{text}</p>', unsafe_allow_html=True)


def notice(text: str) -> None:
    st.markdown(f'<div class="rip-notice">{text}</div>', unsafe_allow_html=True)


@st.cache_resource(show_spinner=False)
def load_detector(weights_path: str | None, imgsz: int, device: str | None) -> DamageDetector:
    """One detector per (weights, image size, device) combination.

    Caching the loaded model is what makes the app usable: loading a YOLO
    checkpoint takes seconds, and the confidence sliders must not trigger a
    reload. The sliders are passed to ``predict`` instead.
    """
    return DamageDetector(weights_path=weights_path, imgsz=imgsz, device=device)


def validate_image(uploaded) -> tuple[Image.Image | None, str | None]:
    """Check an uploaded file and return a Pillow image, or a readable reason.

    The checks are the ones a user can act on: too big, not an image, corrupt,
    too small to analyse. Each message says what to do next, because "invalid
    file" tells nobody anything.
    """
    if uploaded is None:
        return None, "No file was uploaded."

    size_mb = len(uploaded.getvalue()) / (1024 * 1024)
    if size_mb > config.MAX_IMAGE_MB:
        return None, (
            f"This file is {size_mb:.1f} MB, over the {config.MAX_IMAGE_MB} MB limit. "
            "Resize it or take the photo at a lower resolution."
        )

    suffix = Path(getattr(uploaded, "name", "capture.jpg")).suffix.lower().lstrip(".")
    if suffix not in config.ALLOWED_IMAGE_TYPES:
        allowed = ", ".join(config.ALLOWED_IMAGE_TYPES)
        return None, f"{suffix or 'This file'} is not a supported image type. Supported types: {allowed}."

    try:
        image = Image.open(io.BytesIO(uploaded.getvalue()))
        image.load()
    except Exception:
        return None, "This file could not be read as an image. It may be corrupt or renamed from another format."

    if image.width < 32 or image.height < 32:
        return None, f"This image is only {image.width}x{image.height} pixels, too small to analyse."

    return image.convert("RGB"), None


def band_banner(thresholds: dict | None = None) -> None:
    """Say it, on every page that shows a band, when the bands are not the shipped ones."""
    notice = settings.band_notice(thresholds)
    if notice:
        st.warning(notice)


def _record_thresholds(record: dict) -> dict:
    """The band thresholds a stored record was analysed under, falling back to this installation's.

    A band computed at 0.60 must not be read with 0.70 later, so the stamp travels with the
    record and this is the only place that decides which numbers a stored band is shown with.
    """
    stamped = record.get("bands_json")
    if stamped:
        try:
            parsed = json.loads(stamped)
            return {
                "high": float(parsed["high"]),
                "medium": float(parsed["medium"]),
                "unsupported_classes": tuple(parsed.get("unsupported_classes", ())),
                "source": "stamped",
            }
        except (ValueError, KeyError, TypeError):
            pass
    return settings.thresholds()


def render_detections_table(
    detections: list[dict],
    thresholds: dict | None = None,
    quality_status: str | None = None,
    empty_message: str | None = None,
) -> None:
    """Draw the detection table so that it never clips, at any window width.

    A nine-column grid in a half-width column cut off the box coordinates and the reason, which
    are the two things the table exists to show. Streamlit's grid shrinks its columns to the
    space it is given instead of scrolling, so this draws an ordinary table inside a container
    that scrolls sideways when it has to. Every column stays readable at any width, and nothing
    is dropped to make it fit.
    """
    frame = detections_to_dataframe(detections, thresholds=thresholds, quality_status=quality_status)
    if frame.empty:
        # The caller knows why the list is empty: a record with nothing stored and a record whose
        # boxes are filtered out by the slider are not the same statement.
        st.info(empty_message or "This record has no detections stored.")
        return
    head = "".join(f"<th>{escape(str(column))}</th>" for column in frame.columns)
    body = "".join(
        "<tr>" + "".join(f"<td>{escape(str(value))}</td>" for value in row) + "</tr>"
        for row in frame.itertuples(index=False)
    )
    st.markdown(
        "<div style='overflow-x:auto; border:1px solid #d6dee8; border-radius:6px;'>"
        "<table style='border-collapse:collapse; width:100%; font-size:0.86rem;'>"
        f"<thead><tr style='background:#eef2f7; text-align:left;'>{head}</tr></thead>"
        f"<tbody>{body}</tbody></table></div>",
        unsafe_allow_html=True,
    )
    st.markdown(
        "<style>"
        "[data-testid='stMarkdownContainer'] table td, [data-testid='stMarkdownContainer'] table th "
        "{ padding:6px 10px; border-bottom:1px solid #e6ebf1; white-space:nowrap; }"
        "</style>",
        unsafe_allow_html=True,
    )


def detections_column_config() -> dict:
    """Column widths for the detection table, so the reason and the box are readable.

    The table carries nine columns now that the review state is beside the band. Left to size
    itself, the two columns a reader needs most - the box and the reason - were the two that got
    clipped, so they are given room and the narrow ones are pinned small.
    """
    return {
        "#": st.column_config.NumberColumn(width="small"),
        "Class": st.column_config.TextColumn(width="small"),
        "Description": st.column_config.TextColumn(width="medium"),
        "Confidence": st.column_config.TextColumn(width="medium"),
        "Review": st.column_config.TextColumn(width="large"),
        "Box (x1, y1, x2, y2)": st.column_config.TextColumn(width="medium"),
        "Area of frame": st.column_config.TextColumn(width="small"),
    }


def detections_to_dataframe(
    detections: list[dict],
    thresholds: dict | None = None,
    quality_status: str | None = None,
) -> pd.DataFrame:
    """The detection table shown under every result.

    This table is the text alternative to the annotated image: the same boxes,
    labels and confidences, readable by a screen reader and copyable into a
    report.

    Two columns were added for the audit's confidence item: the band, computed at the
    thresholds in force (or the ones the stored record carries), and a review state that names
    which condition put a detection in the queue. The review state is a hint, never a change to
    the band, the severity or the priority.
    """
    current = thresholds or settings.thresholds()
    unsupported = current.get("unsupported_classes", ())
    if not detections:
        return pd.DataFrame(
            columns=["#", "Class", "Description", "Confidence", "Review",
                     "Box (x1, y1, x2, y2)", "Area of frame"]
        )
    rows = []
    for index, item in enumerate(detections, start=1):
        state = review_state.review_state(
            item, quality_status=quality_status, unsupported_classes=unsupported, thresholds=current
        )
        rows.append(
            {
                "#": index,
                "Class": item["class_code"],
                "Description": class_description(item["class_code"]),
                # Confidence and its band in one cell, and the review state with its reason in
                # another: seven columns fit where nine did not, and nothing is lost from the
                # table a reader checks a box against.
                "Confidence": f"{float(item['confidence']) * 100:.1f}% ({state['band']})",
                "Review": (
                    f"{state['label']}: {state['why_short']}" if state["why_short"] else state["label"]
                ),
                "Box (x1, y1, x2, y2)": (
                    f"{float(item['x1']):.0f}, {float(item['y1']):.0f}, "
                    f"{float(item['x2']):.0f}, {float(item['y2']):.0f}"
                ),
                "Area of frame": f"{float(item['area_ratio']) * 100:.2f}%",
            }
        )
    return pd.DataFrame(rows)


def _browser_fix(key: str, detected: dict | None) -> None:
    """Ask the browser for a fix, show it, and record it only if a person accepts it.

    The fix is never written into the fields on its own. It is shown with its accuracy and its
    timestamp, judged against the selected segment's stated tolerance, and either accepted or
    discarded. When the component cannot be loaded the page says so instead of drawing a button
    that would do nothing, and the typed and pasted paths stay exactly as they were.
    """
    if not geolocation.available():
        st.caption(geolocation.unavailable_reason())
        return

    segment_id = st.session_state.get(f"segment-pick-{key}") or None
    segment_id = int(segment_id) if segment_id else None
    tolerance = database.segment_tolerance(segment_id) if segment_id is not None else None

    fix = geolocation.component()(key=f"geo-{key}")
    if not fix:
        return
    verdict = geolocation.accepts_fix(fix, tolerance_m=tolerance)
    if fix.get("status") != "ok":
        st.error(verdict["reason"])
        return
    accuracy = fix.get("accuracy_m")
    st.markdown(
        f"Browser fix: **{float(fix['latitude']):.6f}, {float(fix['longitude']):.6f}**, accuracy "
        f"**+/-{float(accuracy):.0f} m**" if accuracy is not None
        else f"Browser fix: **{float(fix['latitude']):.6f}, {float(fix['longitude']):.6f}**, accuracy not reported",
        help=f"Reported at {fix.get('fixed_at')}. The browser's own accuracy and timestamp are stored with it.",
    )
    if not verdict["accepted"]:
        st.error(verdict["reason"])
        return
    st.caption(verdict["reason"])
    use, discard = st.columns(2)
    if use.button("Use this fix", key=f"geo-use-{key}"):
        st.session_state[f"device-fix-{key}"] = fix
        st.session_state[f"device-fix-judged-{key}"] = geolocation.judged_against(tolerance, segment_id)
        st.rerun()
    if discard.button("Discard", key=f"geo-discard-{key}"):
        st.session_state.pop(f"device-fix-{key}", None)
        st.session_state.pop(f"device-fix-judged-{key}", None)
        st.rerun()


def coordinate_input(key: str, detected: dict | None) -> tuple[float | None, float | None, str | None, float | None, str | None]:
    """Let the inspector keep, correct or add a coordinate, and record what is known about it.

    A photo that carries GPS fills the fields and the page says so, including the
    accuracy and fix time when the camera recorded them. A photo without GPS leaves
    them empty, which is a valid state: the inspection is still saved, it just does
    not appear on the map. Nothing is ever filled in from the location text, because
    a street name is not a coordinate.

    A coordinate pasted from a Maps link is accepted and recorded as typed by a
    person, because that is what it is: the link carries no accuracy of its own.
    """
    st.markdown("**Coordinates (optional)**")
    _browser_fix(key, detected)
    if detected:
        st.caption(
            "GPS found in the photo: "
            + geo.describe_fix(
                detected["latitude"], detected["longitude"], detected.get("accuracy_m"),
                detected.get("source"), detected.get("fixed_at"),
            )
        )
    else:
        st.caption(
            "This photo carries no GPS. Leave both fields empty, or type or paste a coordinate you trust."
        )

    pasted = st.text_input(
        "Paste a coordinate or a Maps link",
        value="",
        placeholder="30.044400, 31.235700  or  https://maps.google.com/?q=30.0444,31.2357",
        key=f"paste-{key}",
        help="Reads the numbers out of what you paste. Nothing is looked up and no address is converted.",
    )
    parsed = None
    if pasted.strip():
        parsed = geo.parse_coordinate_text(pasted)
        if parsed is None:
            st.error("That does not contain a coordinate this page can read. Use two numbers: latitude, longitude.")
        else:
            st.caption(f"Read from the pasted text: {parsed[0]:.6f}, {parsed[1]:.6f}.")

    device_fix = st.session_state.get(f"device-fix-{key}")
    if device_fix:
        # The person pressed "Use this fix": the fields start from it, and the source below stays
        # "device" only while the numbers are still the browser's own.
        st.session_state[f"lat-{key}"] = f"{device_fix['latitude']:.6f}"
        st.session_state[f"lon-{key}"] = f"{device_fix['longitude']:.6f}"
        if device_fix.get("accuracy_m") is not None:
            st.session_state[f"acc-{key}"] = f"{device_fix['accuracy_m']:.1f}"

    default_latitude = f"{detected['latitude']:.6f}" if detected else ""
    default_longitude = f"{detected['longitude']:.6f}" if detected else ""
    if parsed:
        default_latitude, default_longitude = f"{parsed[0]:.6f}", f"{parsed[1]:.6f}"

    left, right, accuracy_column = st.columns([1, 1, 1])
    latitude_text = left.text_input(
        "Latitude",
        value=default_latitude,
        placeholder="e.g. 30.044400",
        key=f"lat-{key}",
    )
    longitude_text = right.text_input(
        "Longitude",
        value=default_longitude,
        placeholder="e.g. 31.235700",
        key=f"lon-{key}",
    )
    detected_accuracy = detected.get("accuracy_m") if detected else None
    accuracy_text = accuracy_column.text_input(
        "Accuracy (m)",
        value=f"{detected_accuracy:.1f}" if detected_accuracy else "",
        placeholder="unknown",
        key=f"acc-{key}",
        help="Leave empty when it is unknown. An empty accuracy is shown on the map as not recorded, never as good.",
    )

    latitude = longitude = None
    source = None
    accuracy = None
    fixed_at = None
    if latitude_text.strip() and longitude_text.strip():
        try:
            latitude = float(latitude_text)
            longitude = float(longitude_text)
        except ValueError:
            st.error("Coordinates must be numbers, for example 30.044400 and 31.235700.")
            return None, None, None, None, None
        if not geo.valid_coordinate(latitude, longitude):
            st.error("That is not a valid coordinate: latitude must be between -90 and 90, longitude between -180 and 180.")
            return None, None, None, None, None
        unchanged_from_photo = bool(detected) and abs(latitude - detected["latitude"]) < 1e-9 and abs(
            longitude - detected["longitude"]
        ) < 1e-9
        unchanged_from_device = bool(device_fix) and abs(latitude - device_fix["latitude"]) < 1e-9 and abs(
            longitude - device_fix["longitude"]
        ) < 1e-9
        source = "exif" if unchanged_from_photo else ("device" if unchanged_from_device else "manual")
        if unchanged_from_photo:
            fixed_at = detected.get("fixed_at")
        if unchanged_from_device:
            # The browser's own accuracy and timestamp, carried through rather than re-typed.
            accuracy = device_fix.get("accuracy_m")
            fixed_at = device_fix.get("fixed_at")
        if accuracy_text.strip():
            try:
                accuracy = float(accuracy_text)
            except ValueError:
                st.error("Accuracy must be a number of metres, or empty.")
                return None, None, None, None, None
            if not 0 < accuracy <= 100_000:
                st.error("Accuracy must be greater than 0 and no more than 100000 metres, or empty.")
                return None, None, None, None, None
        st.caption("This record will carry: " + geo.describe_fix(latitude, longitude, accuracy, source, fixed_at))
    elif latitude_text.strip() or longitude_text.strip():
        st.error("A coordinate needs both latitude and longitude, or neither.")

    return latitude, longitude, source, accuracy, fixed_at

def segment_input(key: str) -> int | None:
    """Pick a road segment for this inspection, or none.

    A segment is optional: an inspector in a hurry can still save a record with a
    typed location. Choosing one is what makes the history attach to a stable
    identity instead of a string.
    """
    segments = database.list_segments()
    if not segments:
        return None
    labels = {0: "No segment (location text only)"}
    for segment in segments:
        labels[segment["id"]] = f'{segment["road_name"]} - {segment["label"]}'
    choice = st.selectbox(
        "Road segment (optional)",
        list(labels),
        format_func=lambda value: labels[value],
        key=f"segment-pick-{key}",
        help="Segments are created on the Roads and segments page.",
    )
    return None if choice == 0 else int(choice)


def district_input(key: str) -> str:
    """The district an inspection belongs to, typed by the inspector.

    There is no district boundary file in this project, so this is a label a person
    writes, and the map groups by it without pretending to know boundaries.
    """
    previous = sorted({row["district"] for row in database.district_counts() if row["district"] != "not given"})
    if previous:
        choice = st.selectbox(
            "District (optional)",
            ["Type a new district"] + previous,
            key=f"district-pick-{key}",
            help="Used to group inspections per district. Nothing is assigned automatically.",
        )
        if choice == "Type a new district":
            return st.text_input("New district", key=f"district-text-{key}", placeholder="e.g. Maadi").strip()
        return choice
    return st.text_input("District (optional)", key=f"district-text-{key}", placeholder="e.g. Maadi").strip()


def result_record(result: dict) -> dict:
    """Shape a session result like a database record, for the report builders."""
    assessment = result["assessment"]
    return {
        "id": result["inspection_id"],
        "report_reference": result["report_reference"],
        "created_at": result["created_at"],
        "source_type": result["source_type"],
        "source_name": result["source_name"],
        "frame_index": result["frame_index"],
        "location": result["location"],
        "detections": result["detections"],
        "severity_level": assessment.level,
        "severity_score": assessment.score,
        "severity_reasons": assessment.reasons,
        "recommendation": assessment.recommendation,
        "road_type": result["priority"]["road_type"],
        "priority_score": result["priority"]["priority_score"],
        "latitude": result.get("latitude"),
        "longitude": result.get("longitude"),
        "gps_source": result.get("gps_source"),
        "gps_accuracy_m": result.get("gps_accuracy_m"),
        "gps_fixed_at": result.get("gps_fixed_at"),
        "image_width": None,
        "image_height": None,
        "model_weights": None,
        "conf_threshold": None,
        "iou_threshold": None,
        "imgsz": None,
    }


def render_result(result: dict, source_image=None, run_conf: float | None = None) -> None:
    """Show one inspection result: images, severity, table, downloads.

    ``source_image`` and ``run_conf`` are only used for the view slider: the record is already
    saved, so filtering its stored boxes changes what is drawn and never what is stored.
    """
    assessment = result["assessment"]
    st.markdown(f"### Inspection {result['report_reference']} saved to history")
    muted(
        f"Recorded at {result['created_at']} for {result['source_name']}"
        + (f" at {result['location']}" if result.get("location") else " with no location given")
        + ". Images are kept only if you asked to keep them."
    )
    fix = geo.describe_fix(
        result.get("latitude"),
        result.get("longitude"),
        result.get("gps_accuracy_m"),
        result.get("gps_source"),
        result.get("gps_fixed_at"),
    )
    if result.get("latitude") is None:
        muted("Position: " + fix)
    else:
        st.caption("Position: " + fix)

    # A view over the boxes this record already holds. Nothing is re-run, and the saved record
    # keeps every detection it was saved with; the slider only decides what is drawn.
    shown_detections = result["detections"]
    shown_image = result["annotated_image"]
    view_note = None
    view_key = "result-view-conf"
    shown = float(run_conf) if run_conf is not None else None
    if view_key not in st.session_state and run_conf is not None:
        st.session_state[view_key] = float(round(run_conf, 2))

    left, right = st.columns([1.35, 1])
    with left:
        if source_image is not None and run_conf is not None and result["detections"]:
            # One value, read once: the widget's own state drives the drawing, the caption and the
            # column on the right, so two thresholds can never appear on the same screen.
            shown = float(
                st.slider(
                    tr("Detections shown at or above"),
                    min_value=0.05,
                    max_value=0.95,
                    step=0.05,
                    key=view_key,
                    help="Filters the boxes already stored with this record. Nothing is re-analysed and the record does not change.",
                )
            )
            if abs(float(shown) - float(run_conf)) > 1e-9:
                shown_detections = [
                    item for item in result["detections"] if float(item["confidence"]) >= float(shown)
                ]
                shown_image = visualise.draw_detections(source_image, shown_detections)
                # The slider's own handle is the only threshold printed on this screen: repeating it
                # here is what put two different numbers one line apart when the widget and the
                # caption disagreed by a render. Counts cannot disagree.
                view_note = (
                    f"Filtered view: {len(shown_detections)} of {len(result['detections'])} detection(s) "
                    "drawn, those at or above the slider. The saved record is unchanged."
                )
        if view_note and source_image is not None:
            # The stored alt text describes what was saved; this describes what is drawn now, so
            # the caption and the picture cannot disagree.
            caption = visualise.describe_image(shown_detections, source_image.width, source_image.height)
        else:
            caption = result["alt_text"]
        st.image(shown_image, caption=caption, width="stretch")
        if view_note:
            st.caption(view_note)
        else:
            muted("Alt text, identical to the description above the table: " + result["alt_text"])
    with right:
        stored_count = len(result["detections"])
        if view_note:
            st.caption(
                f"Stored assessment: {stored_count} detection(s) saved at {float(run_conf):.2f} confidence. "
                f"Shown now: {len(shown_detections)}. The assessment below describes the stored record, "
                "which the slider does not change."
            )
        elif run_conf is not None:
            st.caption(
                f"Stored assessment: {stored_count} detection(s) saved at {float(run_conf):.2f} confidence."
            )
        severity_badge(assessment.level, assessment.score)
        priority_info = result["priority"]
        st.markdown(
            f'<div class="rip-kv"><span>Priority score</span><span>{priority_info["priority_score"]:.1f}/100</span></div>'
            f'<div class="rip-kv"><span>Road type</span><span>{priority_info["road_type_label"]} '
            f'(x{priority_info["multiplier"]:.2f})</span></div>',
            unsafe_allow_html=True,
        )
        muted(
            "Severity describes the damage itself. Priority multiplies it by the road type, because the same "
            "defect matters more where vehicles are faster: " + priority_info["reason"]
        )
        st.markdown("**Why this level**")
        for reason in assessment.reasons:
            st.markdown(f"- {reason}")
        st.markdown("**Suggested next step**")
        st.write(assessment.recommendation)
        muted(
            "This is an AI-assisted preliminary indicator produced by a documented rule "
            "(app/severity.py), not a certified engineering assessment."
        )

    st.markdown("#### " + tr("Detected damage"))
    _bands = settings.thresholds()
    band_banner(_bands)
    _quality_ok = (result.get("quality") or {}).get("ok")
    table = detections_to_dataframe(
        shown_detections,
        thresholds=_bands,
        quality_status="usable" if _quality_ok else "flagged",
    )
    render_detections_table(
        shown_detections,
        thresholds=_bands,
        quality_status="usable" if _quality_ok else "flagged",
        empty_message=(
            f"No detection is at or above the slider. The record still stores "
            f"{len(result['detections'])} detection(s)."
            if view_note
            else None
        ),
    )
    if table.empty:
        st.info("The model found no damage above the confidence threshold in this frame.")

    # Legend as text, so the classes present are readable without colour.
    legend = visualise.legend_rows_from_dicts(shown_detections)
    if legend:
        st.markdown(
            "Classes present: "
            + ", ".join(
                f"**{row['class_code']}** {row['class_name']} ({row['count']})" for row in legend
            )
        )

    if not table.empty:
        muted(
            severity.CONFIDENCE_NOTE
            + " Bands: "
            + ", ".join(f"{name} {label}" for _threshold, name, label in severity.CONFIDENCE_BANDS)
            + "."
        )

    st.markdown("#### " + tr("Download"))
    if view_note:
        muted("These files carry the stored record, not the filtered view.")
    record = result_record(result)
    columns = st.columns(3)
    with columns[0]:
        st.download_button(
            tr("PDF report"),
            data=reports.build_pdf(record, result.get("annotated_jpeg")),
            file_name=f"{result['report_reference'] or 'inspection'}.pdf",
            mime="application/pdf",
            key=f"pdf-{result['inspection_id']}",
        )
    with columns[1]:
        st.download_button(
            tr("CSV of detections"),
            data=reports.build_csv([record]),
            file_name=f"{result['report_reference'] or 'inspection'}.csv",
            mime="text/csv",
            key=f"csv-{result['inspection_id']}",
        )
    with columns[2]:
        st.download_button(
            tr("JSON record"),
            data=reports.build_json([record]),
            file_name=f"{result['report_reference'] or 'inspection'}.json",
            mime="application/json",
            key=f"json-{result['inspection_id']}",
        )



def road_type_input(key: str) -> str:
    """Pick the road type. Multipliers are shown in the label, not hidden."""
    labels = {
        code: f'{entry["label"]} (x{entry["multiplier"]:.2f})'
        for code, entry in severity.ROAD_TYPES.items()
    }
    choice = st.radio(
        tr("Road type"),
        list(labels),
        format_func=lambda code: labels[code],
        horizontal=True,
        key=f"road-type-{key}",
        help=(
            "Multiplies the severity into a priority score. A defect matters more where vehicles are faster. "
            "The multipliers are a documented assumption, not a measurement."
        ),
    )
    return choice


def location_input(key: str) -> str:
    """Type a new location or pick a previous one.

    The typed text is what gets displayed; the stored matching key is the text
    trimmed, lowercased and with spaces collapsed, so "Ring Road" and
    "ring  road" are the same place without forcing a rigid list.
    """
    previous = database.list_locations(limit=50)
    options = [tr("Type a new location")] + [
        f'{row["location_display"]} ({row["inspections"]} inspection(s))' for row in previous
    ]
    choice = st.selectbox(
        tr("Road location"),
        options,
        index=0,
        key=f"location-pick-{key}",
        help="Used to group repeated reports of the same place. Nothing is geocoded.",
    )
    if choice == options[0]:
        return st.text_input(
            tr("New location (optional)"),
            placeholder="e.g. Ring Road, Maadi, Cairo",
            key=f"location-text-{key}",
        ).strip()
    return previous[options.index(choice) - 1]["location_display"]


def before_after_section(result: dict) -> None:
    """Link this inspection to an earlier one at the same place and compare.

    Resolution is never inferred from timing alone: the inspector chooses the
    earlier record, and the rule applied is the one in
    ``app.database.link_inspection`` - a class that the newer inspection does not
    detect at all is resolved, a class it still detects stays open.
    """
    location_key = database.normalise_location(result.get("location"))
    if not location_key:
        muted("Add a location to this inspection to compare it with earlier visits to the same road.")
        return

    earlier = [
        row for row in database.inspections_at_location(location_key, limit=20)
        if row["id"] != result["inspection_id"]
    ]
    if not earlier:
        muted("This is the first inspection recorded at this location, so there is nothing to compare it with yet.")
        return

    st.markdown("#### " + tr("Before and after"))
    options = {
        f'{row["report_reference"]} - {row["created_at"]} ({row["severity_level"]})': row["id"] for row in earlier
    }
    choice = st.selectbox("Compare with an earlier inspection at this location", list(options), key=f'ba-{result["inspection_id"]}')
    earlier_id = options[choice]

    # The rule from the specification: never compare results across model versions without
    # identifying the difference. The warning sits here, above the comparison, because a
    # warning inside a collapsed panel is a warning nobody reads.
    earlier_record = database.get_inspection(earlier_id) or {}
    this_record = database.get_inspection(result["inspection_id"]) or {}
    version_check = versions.compare([earlier_record, this_record])
    if not version_check["comparable"]:
        st.error("These two records were made by different versions")
        st.markdown(version_check["warning"])

    if st.button("Link these two and check whether the defect is still there", key=f'link-{result["inspection_id"]}'):
        outcome = database.link_inspection(result["inspection_id"], earlier_id)
        st.session_state[f'link-outcome-{result["inspection_id"]}'] = outcome

    outcome = st.session_state.get(f'link-outcome-{result["inspection_id"]}')
    if outcome:
        if outcome["not_seen_classes"]:
            st.warning(
                "Not seen again: " + ", ".join(outcome["not_seen_classes"])
                + ". These are now **potentially repaired**, not repaired. Rule: a defect that a linked later "
                "inspection does not detect has been lost sight of, which is not the same as somebody fixing it. "
                "Confirm the repair on the Defect register page, with evidence, once you have it."
            )
        if outcome["still_present_classes"]:
            st.warning(
                "Still present: " + ", ".join(outcome["still_present_classes"])
                + ". Detected again in this inspection, so the defect stays open with a newer last-seen date."
            )
        if not outcome["not_seen_classes"] and not outcome["still_present_classes"]:
            st.info("Neither inspection detected any damage, so there was nothing to resolve.")

    left, right = st.columns(2)
    for column, inspection_id, title in ((left, earlier_id, "Earlier inspection"), (right, result["inspection_id"], "This inspection")):
        record = database.get_inspection(inspection_id)
        with column:
            st.markdown(f"**{title}**")
            if record is None:
                st.error("That record could not be read.")
                continue
            if record.get("annotated_jpeg"):
                st.image(record["annotated_jpeg"], caption=f'{record["report_reference"]}, annotated.', width="stretch")
            elif record.get("original_jpeg"):
                st.image(record["original_jpeg"], caption=f'{record["report_reference"]}, original image.', width="stretch")
            else:
                muted("No image stored with this record.")
            severity_badge(record["severity_level"], record["severity_score"])
            st.markdown(
                f'<div class="rip-kv"><span>When</span><span>{record["created_at"]}</span></div>'
                f'<div class="rip-kv"><span>Status</span><span>{record["status"]}</span></div>'
                f'<div class="rip-kv"><span>Defects</span><span>{record["detection_count"]}</span></div>',
                unsafe_allow_html=True,
            )
            render_detections_table(
                record["detections"],
                thresholds=_record_thresholds(record),
                quality_status=record.get("quality_status"),
            )


# ---------------------------------------------------------------------------
# page: analytics
# ---------------------------------------------------------------------------

def page_analytics() -> None:
    """Every headline number from the four analytics pages, in one place.

    The page itself lives in app/analytics_page.py and the arithmetic in
    app/analytics.py; this function only supplies the header and the notice, so
    the routing code stays readable.
    """
    page_header(
        "Analytics",
        "Every headline number in one place: inspections, defects, condition, geography, priority and activity.",
    )
    notice(
        "The numbers that used to be spread across the Dashboard, Road trends, Map and Road condition index are "
        "gathered here, computed from the stored records each time the page opens. Nothing is cached, nothing is "
        "interpolated across a month with no inspection, and a road score from a single visit stays marked "
        "<strong>provisional</strong>."
    )
    analytics_page.render()


# ---------------------------------------------------------------------------
# page: dashboard
# ---------------------------------------------------------------------------

def interactive_chart(frame, x: str, y: str, kind: str = "bar", height: int = 260, x_type: str = "N"):
    """A chart the reader can zoom and pan.

    Streamlit's built-in charts are a still picture: no zoom, no pan, no reading a value off a
    crowded axis. Altair ships with Streamlit, so this adds no dependency, and ``interactive()``
    gives the mouse wheel zoom and drag-to-pan that a committee will reach for.
    """
    import altair as alt

    chart = alt.Chart(frame).encode(
        x=alt.X(f"{x}:{x_type}", sort=None, axis=alt.Axis(labelAngle=0)),
        y=alt.Y(f"{y}:Q"),
        tooltip=list(frame.columns),
        color=alt.value(styles.ACCENT),
    )
    marked = chart.mark_line(point=True) if kind == "line" else chart.mark_bar()
    return marked.properties(height=height).interactive()


def page_dashboard(detector: DamageDetector, status: dict) -> None:
    """Counts and charts, all computed from the inspection table."""
    summary = database.summary()
    page_header(
        "Dashboard",
        "Every figure on this page is computed from the stored inspection records.",
        status=f'{summary["inspections"]} record(s), {summary["detections"]} defect(s)',
    )
    columns = st.columns(4)
    columns[0].metric("Inspections", summary["inspections"], help="Analysed images and video frames saved in the database.")
    columns[1].metric("Detected defects", summary["detections"], help="Total boxes stored across all inspections.")
    columns[2].metric("High-severity inspections", summary["high_severity"], help="Records whose rule-based severity is High.")
    columns[3].metric("Average severity score", f'{summary["avg_severity"]:.1f}/100', help="Mean of the stored severity scores.")

    if summary["inspections"] == 0:
        empty_state(
            "No inspections yet",
            "The charts stay empty rather than being filled with example data: every figure on this page is computed "
            "from records that exist. " + config.store_lifetime_short(),
            "Start with New inspection to analyse a road image, or run `python -m app.demo_seed` for a demonstration set.",
        )
    else:
        left, right = st.columns(2)

        with left:
            st.markdown("#### " + tr("Damage category distribution"))
            if summary["per_class"]:
                frame = pd.DataFrame(
                    [
                        {
                            "Category": row["class_code"],
                            "Description": class_description(row["class_code"]),
                            "Detections": row["count"],
                        }
                        for row in summary["per_class"]
                    ]
                )
                st.altair_chart(interactive_chart(frame, "Category", "Detections"), width="stretch")
                with st.expander(tr("View this chart as a table")):
                    st.dataframe(frame, hide_index=True, width="stretch")
            else:
                muted("No detections have been stored yet.")

        with right:
            st.markdown("#### " + tr("Severity distribution"))
            severity_rows = [
                {"Severity": level, "Inspections": summary["per_severity"].get(level, 0)}
                for level in SEVERITY_ORDER
            ]
            severity_frame = pd.DataFrame(severity_rows)
            st.altair_chart(interactive_chart(severity_frame, "Severity", "Inspections"), width="stretch")
            with st.expander(tr("View this chart as a table")):
                st.dataframe(severity_frame, hide_index=True, width="stretch")

        st.markdown("#### " + tr("Inspections over time"))
        if summary["per_day"]:
            day_frame = pd.DataFrame(summary["per_day"]).rename(
                columns={"day": "Date", "inspections": "Inspections", "detections": "Detections"}
            )
            st.altair_chart(interactive_chart(day_frame, "Date", "Inspections", kind="line", height=240, x_type="O"), width="stretch")
            with st.expander(tr("View this chart as a table")):
                st.dataframe(day_frame, hide_index=True, width="stretch")

        st.markdown("#### " + tr("Recent inspections"))
        recent = database.list_inspections(limit=8)
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Reference": row["report_reference"],
                        "When (UTC)": row["created_at"],
                        "Source": f'{row["source_type"]}: {row["source_name"]}',
                        "Location": row["location"] or "not given",
                        "Defects": row["detection_count"],
                        "Severity": f'{row["severity_level"]} ({row["severity_score"]:.0f}/100)',
                    }
                    for row in recent
                ]
            ),
            hide_index=True,
            width="stretch",
        )

    st.markdown("#### " + tr("Locations to prioritise"))
    muted(
        "Locations are whatever the inspector typed. They are grouped case-insensitively and sorted by the "
        "number of High-severity records, then by the worst score. No coordinates are stored or inferred."
    )
    locations = database.location_summary(limit=20)
    if locations:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Location": row["location"],
                        "Inspections": row["inspections"],
                        "High": row["high_count"],
                        "Medium": row["medium_count"],
                        "Worst score": round(row["worst_score"] or 0, 1),
                        "Last inspected": row["last_seen"],
                    }
                    for row in locations
                ]
            ),
            hide_index=True,
            width="stretch",
        )
    else:
        muted("No inspection has a location recorded yet.")

    st.markdown("#### " + tr("Open defects, oldest first"))
    counts = database.defect_counts()
    muted(
        f"{counts['New']} new, {counts['Existing']} seen again, {counts['Under Review']} under review, "
        f"{counts['Potentially Repaired']} potentially repaired, {counts['Confirmed Repaired']} confirmed repaired. "
        "A defect is only repaired when a person confirms it with evidence: a later inspection that stops finding "
        "it makes it potentially repaired, not fixed. Age is counted from the first inspection that found it, so "
        "this is the number that shows what has been waiting longest."
    )
    open_rows = database.open_defects(limit=20)
    if open_rows:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Days open": row["days_open"],
                        "Location": row["location_display"] or row["location_key"],
                        "Defect": row["class_code"],
                        "Description": class_description(row["class_code"]),
                        "Severity": row["severity_level"],
                        "Priority": round(row["priority_score"] or 0, 1),
                        "First seen": row["first_seen_at"],
                        "Last seen": row["last_seen_at"],
                    }
                    for row in open_rows
                ]
            ),
            hide_index=True,
            width="stretch",
        )
    else:
        muted("No open defects are on the register yet.")


# ---------------------------------------------------------------------------
# page: new inspection
# ---------------------------------------------------------------------------

def page_inspect(detector: DamageDetector, status: dict, conf: float, iou: float) -> None:
    """Upload one image, run the model, show and store the result."""
    page_header("New inspection", "Upload a road image, run the detector, and save the result to the inspection history.")

    if not status["available"]:
        notice(
            "<strong>Model inference is unavailable.</strong> "
            + status["reason"]
            + " The analysis button stays disabled until weights are in place, because a result without a model "
            "would be invented."
        )
        with st.expander("How to get weights in place"):
            st.markdown(
                "1. Train on a GPU: `python train/train_yolo.py --config configs/kaggle.yaml`\n"
                "2. The best checkpoint lands in `runs/train/road_damage/weights/best.pt`\n"
                "3. Reload this page. The sidebar shows the detected weights path.\n\n"
                "A quick wiring check without a GPU: `python train/train_yolo.py --config configs/smoke.yaml --smoke`."
            )

    uploaded = st.file_uploader(
        tr("Road image"),
        type=config.ALLOWED_IMAGE_TYPES,
        accept_multiple_files=False,
        help=f"JPEG, PNG, BMP or WebP, up to {config.MAX_IMAGE_MB} MB.",
    )

    image = None
    quality_report = None
    if uploaded is not None:
        image, error = validate_image(uploaded)
        if error:
            st.error(error)
        else:
            st.image(image, caption=f"Uploaded image: {uploaded.name}, {image.width} by {image.height} pixels.", width="stretch")
            report = quality.assess(image)
            quality_report = report
            if report["ok"]:
                st.caption("Photo quality: usable. " + quality.summary_line(report))
            else:
                st.warning(
                    "**This photo may not be suitable for a reliable result.**\n\n"
                    + "\n".join(f"- {message}" for message in report["messages"])
                    + "\n\nThe analysis still runs if you press the button, because you may have no better photo, "
                    "but treat the result with that in mind."
                )
                thresholds = report["thresholds"]
                st.caption(
                    f"Measured: {quality.summary_line(report)}. Thresholds used by this project: sharpness at least "
                    f"{thresholds['min_sharpness']:.0f}, brightness between {thresholds['min_brightness']:.0f} and "
                    f"{thresholds['max_brightness']:.0f}, glare under {thresholds['max_glare_fraction']:.0%}, shorter "
                    f"side at least {thresholds['min_short_side']} px."
                )

    details_left, details_right = st.columns(2)
    with details_left:
        location = location_input("inspect")
    with details_right:
        keep_image = st.checkbox(
            tr("Keep this image with the record"),
            value=False,
            help=(
                "Off by default: the project plan says uploaded images are not retained. Turning it on stores a "
                "compressed copy of the original and the annotated image with this record so its PDF report can "
                "include them."
            ),
        )
        faces_available, faces_reason = privacy.face_detector_available()
        blur_faces = st.checkbox(
            tr("Blur faces in the stored copies"),
            value=False,
            disabled=not keep_image or not faces_available,
            help=(
                faces_reason
                if not faces_available
                else "Pixelates any face in the copies stored with this record. The detector runs at "
                f"{privacy.FACE_SCORE_THRESHOLD}, measured so that it does not fire on road surface; detection itself "
                "runs on the photo as it was taken, so blurring cannot change the result. Blurring is destructive: "
                "if this photo is evidence, leave it off."
            ),
        )
        if keep_image and faces_available and image is not None:
            faces = privacy.detect_faces(image)
            if faces["count"]:
                muted(f"{faces['count']} face(s) found in this photo, at {privacy.FACE_SCORE_THRESHOLD} confidence.")
            else:
                muted("No face found in this photo at the detector's threshold, so there is nothing to blur.")

    road_type = road_type_input("inspect")

    coordinate_left, coordinate_right = st.columns(2)
    with coordinate_left:
        detected = geo.exif_gps_details(image) if image is not None else None
        latitude, longitude, gps_source, gps_accuracy, gps_fixed_at = coordinate_input("inspect", detected)
    with coordinate_right:
        district = district_input("inspect")
        segment_id = segment_input("inspect")

    clicked = st.button(
        tr("Run AI inspection"),
        type="primary",
        disabled=not status["available"] or image is None,
        help=None if status["available"] else "Disabled until model weights are available.",
    )

    if clicked and image is not None:
        # A running inspection used to leave the page looking frozen. The stage is drawn before
        # the call, so the reader sees what is happening while the detector works.
        stage = st.status("Running the inspection", expanded=True)
        stage.write("Detecting damage, scoring severity and writing the record. The page updates when it finishes.")
        try:
            result = run_inspection(
                image, uploaded.name, location, keep_image, detector, conf, iou, road_type=road_type,
                latitude=latitude, longitude=longitude, gps_source=gps_source, district=district,
                segment_id=segment_id, quality_report=quality_report, blur_faces=blur_faces,
                gps_accuracy_m=gps_accuracy, gps_fixed_at=gps_fixed_at,
                created_by=auth.current_identity()["display_name"],
            )
        except ModelUnavailable as exc:
            stage.update(label="Inference could not run", state="error", expanded=True)
            st.error(f"Inference could not run: {exc}")
        except Exception as exc:  # noqa: BLE001 - shown to the user, not swallowed
            stage.update(label="The inspection failed", state="error", expanded=True)
            st.error(f"The inspection failed: {exc}")
        else:
            st.session_state["last_result"] = result
            st.session_state["last_source_image"] = image
            st.session_state["result-view-conf"] = float(round(conf, 2))
            stage.update(label=f"Inspection complete: {result['report_reference']}", state="complete", expanded=False)
            st.toast(f"Saved to history as {result['report_reference']}")

    if st.session_state.get("last_result"):
        st.divider()
        render_result(
            st.session_state["last_result"],
            source_image=st.session_state.get("last_source_image"),
            run_conf=conf,
        )
        st.divider()
        before_after_section(st.session_state["last_result"])


# ---------------------------------------------------------------------------
# page: survey mode
# ---------------------------------------------------------------------------

def page_survey(detector: DamageDetector, status: dict, conf: float, iou: float) -> None:
    """Analyse a whole pass along one road and report it as one survey.

    Why it exists: one photo tells a maintenance engineer almost nothing, because
    the same pothole photographed twice looks like two defects. A survey groups
    the photos of one road into one pass, keeps every individual inspection
    record, and adds the summary a decision needs: how much damage, of which
    class, how bad, and which photo was worst.

    The summary is computed from the stored inspection rows
    (``database.survey_summary``), never from anything held in the page, so it
    cannot drift away from the records behind it.
    """
    page_header(
        "Survey mode",
        "Photograph a road in several shots, analyse them as one pass, and get one summary of its condition.",
    )
    notice(
        "A survey only groups records: every photo still gets its own inspection row, its own report reference and its "
        "own entry in the defect register. Deleting a survey would not delete an inspection."
    )

    surveys = database.list_surveys()
    labels = {
        row["id"]: f"#{row['id']} {row['name']}" + (f" - {row['location']}" if row.get("location") else "")
        for row in surveys
    }
    options = [0] + [row["id"] for row in surveys]

    left, right = st.columns([2, 3])
    with left:
        st.markdown("#### 1. Pick the road")
        chosen = st.selectbox(
            "Survey",
            options,
            format_func=lambda value: "Create a new survey" if value == 0 else labels.get(value, str(value)),
            key="survey-pick",
        )
    with right:
        if chosen == 0:
            st.markdown("#### New survey")
            name = st.text_input("Survey name", placeholder="e.g. El Haram street, northbound", key="survey-name")
            location = location_input("survey")
            road_type = road_type_input("survey")
            notes = st.text_input("Notes (optional)", key="survey-notes")
            if st.button("Create survey", type="primary"):
                if not name.strip():
                    st.error("Give the survey a name, so its summary can be recognised later.")
                else:
                    new_id = database.create_survey(name, location, road_type, notes)
                    st.session_state["survey_id"] = new_id
                    st.rerun()
        else:
            st.session_state["survey_id"] = chosen
            st.markdown("#### The road this survey covers")
            survey = database.get_survey(chosen) or {}
            muted(
                f"{survey.get('name', '')}"
                + (f" at {survey['location']}" if survey.get("location") else " with no location given")
                + (f", {survey['road_type']} road" if survey.get("road_type") else "")
                + f". Created {survey.get('created_at', '')}."
            )

    survey_id = st.session_state.get("survey_id")
    if not survey_id or not database.get_survey(survey_id):
        if surveys:
            muted("Pick one of the existing surveys above, or create a new one, to add photos to it.")
        return

    survey = database.get_survey(survey_id) or {}
    summary = database.survey_summary(survey_id)
    st.divider()
    st.markdown(f"#### 2. Photos for {survey.get('name', 'this survey')}")

    if not status["available"]:
        notice(
            "<strong>Model inference is unavailable.</strong> " + status["reason"]
            + " Photos cannot be analysed until weights are in place."
        )
        return

    uploaded = st.file_uploader(
        "Road photos for this survey",
        type=config.ALLOWED_IMAGE_TYPES,
        accept_multiple_files=True,
        key="survey-uploads",
        help=f"Several shots of the same road, up to {config.MAX_BATCH_IMAGES} in one batch.",
    )
    keep = st.checkbox("Keep the images with the records", value=False, key="survey-keep")
    next_position = summary["images"] + 1

    if uploaded and len(uploaded) > config.MAX_BATCH_IMAGES:
        st.error(
            f"{len(uploaded)} photos is over the {config.MAX_BATCH_IMAGES} limit for one batch. Add them in smaller groups."
        )
        uploaded = None

    if uploaded and st.button(f"Analyse {len(uploaded)} photo(s)", type="primary"):
        progress = st.progress(0.0, text="Starting...")
        rows = []
        failures = []
        for offset, item in enumerate(uploaded):
            progress.progress(offset / len(uploaded), text=f"Analysing {item.name} ({offset + 1} of {len(uploaded)})")
            image, error = validate_image(item)
            if error:
                failures.append((item.name, error))
                continue
            # Each photo carries its own position when its EXIF block has one, so a
            # survey of a street becomes a line of points along that street rather
            # than one repeated coordinate.
            photo_latitude, photo_longitude = (geo.exif_coordinates(image) or (None, None))
            quality_report = quality.assess(image)
            try:
                result = run_inspection(
                    image,
                    item.name,
                    survey.get("location") or "",
                    keep,
                    detector,
                    conf,
                    iou,
                    road_type=survey.get("road_type") or severity.DEFAULT_ROAD_TYPE,
                    survey_id=survey_id,
                    survey_position=next_position + offset,
                    latitude=photo_latitude,
                    longitude=photo_longitude,
                    gps_source="exif" if photo_latitude is not None else None,
                    district=survey.get("district"),
                    quality_report=quality_report,
                )
            except Exception as exc:  # noqa: BLE001 - shown to the user, never swallowed
                failures.append((item.name, str(exc)))
                continue
            result["quality"] = quality.summary_line(quality_report)
            rows.append(result)
        progress.progress(1.0, text="Done.")
        st.session_state["survey_batch"] = rows
        st.session_state["survey_failures"] = failures
        st.rerun()

    failures = st.session_state.get("survey_failures") or []
    if failures:
        st.error("Some photos were not analysed: " + "; ".join(f"{name}: {reason}" for name, reason in failures))

    batch = st.session_state.get("survey_batch") or []
    if batch:
        st.success(f"Analysed {len(batch)} photo(s) into survey #{survey_id}.")
        st.dataframe(
            [
                {
                    "photo": item["source_name"],
                    "record": item["report_reference"],
                    "defects": len(item["detections"]),
                    "severity": item["assessment"].level,
                    "priority": item["priority"]["priority_score"],
                    "photo quality": item.get("quality", ""),
                }
                for item in batch
            ],
            width="stretch",
            hide_index=True,
        )
        summary = database.survey_summary(survey_id)

    st.divider()
    st.markdown("#### 3. Survey summary")
    if summary["images"] == 0:
        st.info("No photos analysed in this survey yet, so there is nothing to summarise.")
    else:
        metrics = st.columns(4)
        metrics[0].metric("Photos analysed", summary["images"])
        metrics[1].metric("Defects found", summary["detections"])
        metrics[2].metric("Worst severity score", f"{summary['worst_severity_score']:.1f}")
        metrics[3].metric("Top priority score", f"{summary['top_priority']:.1f}")

        table_left, table_right = st.columns(2)
        with table_left:
            st.markdown("##### Defects by class")
            if summary["per_class"]:
                st.dataframe(
                    [{"class": row["class_code"], "count": row["count"]} for row in summary["per_class"]],
                    width="stretch",
                    hide_index=True,
                )
            else:
                muted("No defects were detected in these photos.")
        with table_right:
            st.markdown("##### Photos by severity")
            st.dataframe(
                [{"severity": level, "photos": count} for level, count in sorted(summary["per_severity"].items())],
                width="stretch",
                hide_index=True,
            )

        if summary["worst"]:
            worst = summary["worst"]
            muted(
                f"Worst photo: {worst['source_name']} ({worst['report_reference']}), severity {worst['severity_level']} "
                f"at {worst['severity_score']:.1f}. Severity comes from a documented rule over the detections, not from "
                "a second model."
            )

        inspections = database.survey_inspections(survey_id)
        st.markdown("##### Photos in this survey")
        st.dataframe(inspections, width="stretch", hide_index=True)

        # The CSV is built from the same stored rows that are on screen, so the
        # download and the table can never disagree.
        import csv as _csv
        import io as _io

        buffer = _io.StringIO()
        writer = _csv.writer(buffer)
        writer.writerow(
            ["survey", "record", "created_at", "photo", "defects", "severity", "severity_score", "priority", "road_type"]
        )
        for row in inspections:
            writer.writerow(
                [
                    survey.get("name", ""),
                    row["report_reference"],
                    row["created_at"],
                    row["source_name"],
                    row["detection_count"],
                    row["severity_level"],
                    row["severity_score"],
                    row["priority_score"],
                    row["road_type"],
                ]
            )
        st.download_button(
            "Download the survey as CSV",
            data=buffer.getvalue().encode("utf-8"),
            file_name=f"survey-{survey_id}.csv",
            mime="text/csv",
        )

    st.divider()
    st.markdown("#### All surveys")
    if surveys:
        st.dataframe(
            [
                {
                    "id": row["id"],
                    "name": row["name"],
                    "location": row.get("location") or "",
                    "road_type": row.get("road_type") or "",
                    "photos": row["inspection_count"],
                    "defects": row["detection_count"],
                    "created_at": row["created_at"],
                }
                for row in surveys
            ],
            width="stretch",
            hide_index=True,
        )
    else:
        muted("No surveys yet.")

# ---------------------------------------------------------------------------
# page: threshold trade-off and model card
# ---------------------------------------------------------------------------

def page_threshold(conf: float) -> None:
    """Show the measured cost of the confidence threshold in the sidebar."""
    page_header(
        "Threshold trade-off",
        "See what the confidence threshold costs: precision and recall measured at each threshold on the same split.",
    )
    notice(
        "Every threshold is a compromise. Raising it makes the detector report fewer false defects and miss more real "
        "ones. The curve below is measured, not estimated, and the page says which weights it came from."
    )
    threshold_page.render(conf)


def page_model_card() -> None:
    """Show the model card, generated from the run artifacts."""
    page_header(
        "Model card",
        "What this model is, what it was trained on, what it measured, and what it must not be used for.",
    )
    notice(
        "Generated from the files in this checkout each time the page opens. Anything never measured is marked "
        "<strong>not measured</strong>, so an absent number cannot be mistaken for a good one."
    )
    model_card_page.render()


# ---------------------------------------------------------------------------
# page: map (GPS)
# ---------------------------------------------------------------------------

def page_map() -> None:
    """Show every positioned inspection on a map, with density and districts."""
    page_header(
        "Map and location",
        "Where the inspections are: points coloured by severity, a defect density grid, districts and a GeoJSON export.",
    )
    notice(
        "Coordinates come only from the photo's own GPS or from a value typed on the inspection page. An inspection "
        "with no coordinate is counted here and left off the map; it is never placed by guesswork."
    )
    map_page.render()


# ---------------------------------------------------------------------------
# page: road condition index
# ---------------------------------------------------------------------------

def page_road_condition() -> None:
    """Rank roads by the project's Road Condition Index and show its arithmetic."""
    page_header(
        "Road condition index",
        "One 0-100 score per road, from its own inspections, with every component visible.",
    )
    notice(
        "<strong>A project-defined index, not a certified engineering standard.</strong> It is computed from this "
        "project's severity rule and the weights printed on the page. It has not been calibrated against the PCI, the "
        "IRI or the Egyptian road condition survey, and the bands are this project's own."
    )
    rci_page.render()


# ---------------------------------------------------------------------------
# page: road trends
# ---------------------------------------------------------------------------

def page_trends() -> None:
    """Show how one road changed between inspections, without claiming repairs."""
    page_header(
        "Road trends",
        "Condition over time for one road, what is new, what persists, and what is no longer detected.",
    )
    notice(
        "A defect that the latest inspection does not detect is reported as <strong>not detected</strong>, never as "
        "repaired. The model missing a defect is not evidence that it was fixed; only a person can confirm a repair."
    )
    trends_page.render()


# ---------------------------------------------------------------------------
# page: roads and segments
# ---------------------------------------------------------------------------

def page_roads() -> None:
    """Create the roads and segments inspections attach to."""
    page_header(
        "Roads and segments",
        "Give a stretch of road a stable identity, so its history does not depend on how a location was typed.",
    )
    notice(
        "A road name is normalised before it is matched, so \"Ring Road\" and \"ring  road\" become one road. Segment "
        "coordinates are optional and are never invented."
    )
    roads_page.render()


# ---------------------------------------------------------------------------
# page: human review
# ---------------------------------------------------------------------------

def page_review() -> None:
    """Review the model's detections, approve a record, or confirm a repair."""
    page_header(
        "Review",
        "Confirm, reject or correct what the model found. The model's own rows are never changed.",
    )
    notice(
        "Every decision is stored beside the detection, with your name and the time, in an append-only audit trail. "
        "Nothing you correct is used for training unless a person explicitly confirms it, and <strong>repaired</strong> "
        "is only ever set here, by a person."
    )
    review_page.render()


# ---------------------------------------------------------------------------
# page: risk alerts
# ---------------------------------------------------------------------------

def page_risk_ranking() -> None:
    """Rank segments by the maintenance attention their records already claim."""
    page_header(
        "Risk ranking",
        "Segments ordered by the priority scores their own records already carry, with the evidence for each position.",
    )
    risk_page.render()


def page_alerts() -> None:
    """Show the maintenance alert register and move alerts between statuses."""
    page_header(
        "Risk alerts",
        "Maintenance priorities at a place, with four statuses and a history of who moved each one.",
    )
    notice(
        "An alert is a maintenance priority, not a prediction of accidents. This project does not measure crashes, "
        "traffic or collision risk, and nothing here claims that a defect causes one. The four statuses are Pending, "
        "Under Review, Action Required and Resolved."
    )
    alerts_page.render()


# ---------------------------------------------------------------------------
# page: video (optional extra)
# ---------------------------------------------------------------------------

def page_video(detector: DamageDetector, status: dict, conf: float, iou: float) -> None:
    """Analyse a clip and store one inspection record for it.

    The clip is sampled rather than read frame by frame, analysed a few frames at
    a time so the progress bar moves and Stop works, and summarised into a single
    record: the best detection of each class across the clip, with the severity of
    the worst frame.
    """
    page_header(
        "Video analysis (optional extra)",
        "Sample a road clip, inspect frames, and store one inspection record for the whole clip.",
    )
    notice(
        "This page is an addition: the approved project scope covers single images, so if it stays in the final "
        "demonstration it needs its own justification to the committee. A clip produces <strong>one</strong> record, "
        "not one per frame. Inside that record each box is followed from frame to frame, so a pothole seen in twenty "
        "frames is <strong>one</strong> defect with a first and last frame - not twenty defects, and not one per class."
    )

    if not status["available"]:
        notice(f"<strong>{tr('Model inference is unavailable.')}</strong> " + status["reason"])
        return

    session = st.session_state.get("video_session")

    if session is None:
        uploaded = st.file_uploader("Road video", type=config.ALLOWED_VIDEO_TYPES, accept_multiple_files=False)
        left, right = st.columns(2)
        with left:
            sample_fps = st.slider(
                "Frames analysed per second", 0.2, 5.0, 1.0, 0.2,
                help="Consecutive frames of a road look alike, so the clip is sampled rather than read frame by frame.",
            )
        with right:
            max_frames = st.slider(
                "Maximum frames to analyse", 5, 120, 20, 5,
                help="A hard cap, so a long clip cannot occupy the machine.",
            )
        location = st.text_input("Road location (optional)", key="video_location", placeholder="e.g. 26th of July Corridor")

        if uploaded is not None:
            size_mb = len(uploaded.getvalue()) / (1024 * 1024)
            muted(
                f"{uploaded.name}: {size_mb:.1f} MB. Limits: {config.MAX_VIDEO_MB} MB and "
                f"{config.MAX_VIDEO_SECONDS} s of clip."
            )

        if st.button("Analyse video", type="primary", disabled=uploaded is None):
            size_mb = len(uploaded.getvalue()) / (1024 * 1024)
            if size_mb > config.MAX_VIDEO_MB:
                st.error(f"This clip is {size_mb:.0f} MB, over the {config.MAX_VIDEO_MB} MB limit. Trim it first.")
                return
            try:
                from app.video import VideoSession

                st.session_state["video_session"] = VideoSession(
                    uploaded.getvalue(),
                    sample_fps=sample_fps,
                    max_frames=max_frames,
                    max_duration_s=config.MAX_VIDEO_SECONDS,
                )
                st.session_state["video_name"] = uploaded.name
                # A separate key: "video_location" belongs to the text input, and
                # Streamlit refuses to let a widget's own key be written after the
                # widget exists.
                st.session_state["video_location_saved"] = location
            except Exception as exc:  # noqa: BLE001 - shown to the user, never swallowed
                st.error(f"The clip could not be opened: {exc}")
                return
            st.rerun()
        return

    # --- a clip is in progress -------------------------------------------
    progress = st.progress(
        session.fraction,
        text=f"Analysing frame {len(session.frames)} of up to {session.planned_frames}...",
    )
    muted(
        f"{st.session_state.get('video_name', 'clip')} - {session.info['width']}x{session.info['height']} at "
        f"{session.info['fps']:.0f} fps, {session.info['duration_s']:.1f} s. Sampling "
        f"{session.native_fps / session.step_size:.2f} frame(s) per second, cap {session.max_frames} frames."
    )
    stop = st.button("Stop and keep what has been analysed", key="video-stop")

    if stop:
        session.stop()
    elif not session.finished:
        session.step(detector, conf, iou, chunk=4)
        if not session.finished:
            st.rerun()

    if not session.finished:
        return

    # --- finished or stopped: summarise into one record -------------------
    summary = session.summary()
    session.close()
    st.session_state.pop("video_session", None)
    progress.progress(1.0, text="Done.")

    if summary["frames_analysed"] == 0:
        st.error("No frames could be analysed from this clip.")
        return

    worst = summary["worst_frame"]
    image_width = worst.image.width if worst is not None and worst.image is not None else 0
    image_height = worst.image.height if worst is not None and worst.image is not None else 0

    detections = []
    for item in summary["detections"]:
        detections.append(
            {
                "class_code": item["class_code"],
                "class_name": item["class_name"],
                "confidence": item["confidence"],
                "x1": item["x1"],
                "y1": item["y1"],
                "x2": item["x2"],
                "y2": item["y2"],
                "frame_index": item["frame_index"],
                "area_ratio": (
                    max(0.0, item["x2"] - item["x1"])
                    * max(0.0, item["y2"] - item["y1"])
                    / max(1.0, float(image_width) * float(image_height))
                ),
            }
        )

    assessment = worst.assessment if worst is not None else severity.assess([], image_width, image_height)
    priority_info = severity.priority(assessment.score, st.session_state.get("video_road_type", "local"))

    record = {
        "source_type": "video",
        "source_name": st.session_state.get("video_name", "clip"),
        "frame_index": None,
        "location": st.session_state.get("video_location_saved", ""),
        "model_weights": str(detector.weights_path) if detector.weights_path else None,
        "imgsz": detector.imgsz,
        "conf_threshold": conf,
        "iou_threshold": iou,
        "image_width": image_width,
        "image_height": image_height,
        "severity_level": assessment.level,
        "severity_score": assessment.score,
        "severity_reasons": assessment.reasons,
        "recommendation": assessment.recommendation,
        "road_type": priority_info["road_type"],
        "priority_score": priority_info["priority_score"],
    }
    inspection_id = database.save_inspection(record, detections)
    database.save_video_tracks(inspection_id, summary["tracks"])
    stored = database.get_inspection(inspection_id) or {}

    st.success(
        f"Stored one record for this clip: {stored.get('report_reference')}, "
        f"{summary['distinct_defects']} distinct defect(s) tracked across "
        f"{summary['frames_analysed']} frame(s)"
        + (" (stopped early)" if summary["stopped"] else "")
        + "."
    )
    muted(
        f"Tracking: a box joins a defect when it overlaps the previous frame's box by at least "
        f"{summary['tracking']['iou_threshold']:.0%} and has the same class, and a defect is only counted when it "
        f"appears in at least {summary['tracking']['min_hits']} frame(s). Each detection below is the most confident "
        f"box of one tracked defect, with the frame it came from; severity is the worst frame's, because a road is as "
        f"bad as its worst moment."
    )
    if summary["single_frame_detections"]:
        muted(
            f"{summary['single_frame_detections']} detection(s) appeared in too few frames to count as a defect and "
            f"are not in the record."
        )

    left, right = st.columns([1.3, 1])
    with left:
        if worst is not None and worst.image is not None:
            annotated = visualise.draw_detections(worst.image, worst.detections)
            st.image(
                annotated,
                caption=visualise.describe_image(worst.detections, worst.image.width, worst.image.height),
                width="stretch",
            )
            muted(f"Worst frame: frame {worst.frame_index} at {worst.timestamp_s:.1f} s.")
    with right:
        severity_badge(assessment.level, assessment.score)
        st.markdown(
            f'<div class="rip-kv"><span>{tr("Priority score")}</span>'
            f'<span>{priority_info["priority_score"]:.1f}/100</span></div>'
            f'<div class="rip-kv"><span>{tr("Road type")}</span><span>{priority_info["road_type_label"]} '
            f'(x{priority_info["multiplier"]:.2f})</span></div>',
            unsafe_allow_html=True,
        )
        for reason in assessment.reasons:
            st.markdown(f"- {reason}")

    table_rows = [
        {
            "Defect": item["track_id"],
            "Class": item["class_code"],
            "Description": class_description(item["class_code"]),
            "Confidence": f'{item["confidence"] * 100:.1f}%',
            "Frames seen": item["frames_seen"],
            "First frame": item["first_frame"],
            "Last frame": item["last_frame"],
            "Best frame": item["best_frame"],
            "Time (s)": round(item["timestamp_s"], 1),
        }
        for item in summary["tracks"]
    ]
    st.markdown(f"#### {tr('Detected damage')}")
    if table_rows:
        st.dataframe(pd.DataFrame(table_rows), hide_index=True, width="stretch")
    else:
        st.info(tr("No damage was detected in this clip above the confidence threshold."))

    st.markdown(f"#### {tr('Download')}")
    st.download_button(
        tr("PDF report"),
        data=reports.build_pdf(stored, None),
        file_name=f"{stored.get('report_reference', 'video')}.pdf",
        mime="application/pdf",
        key="video-pdf",
    )
    st.download_button(
        tr("CSV of detections"),
        data=reports.build_csv([stored]),
        file_name=f"{stored.get('report_reference', 'video')}.csv",
        mime="text/csv",
        key="video-csv",
    )


# ---------------------------------------------------------------------------
# page: history
# ---------------------------------------------------------------------------

def seeded_banner(records: list[dict], noun: str = "record") -> None:
    """Say how many of the rows on this page came from a seed, and from which one.

    A count, not a hint: a page that says "some rows are seeded" leaves the reader to guess which
    ones, and guessing is what this is here to prevent.
    """
    seeded = [row for row in records if row.get("seeded")]
    if not seeded:
        return
    names = ", ".join(sorted({str(row["seeded"]) for row in seeded}))
    st.warning(
        f"**{len(seeded)} of the {len(records)} {noun}(s) on this page are seeded demo rows**, not measured "
        f"inspections (seed: {names}). Each of them carries the seed name in its own row, so it stays marked in "
        "an export or a copied database."
    )


def page_history() -> None:
    """Search, filter, open and delete stored inspections."""
    page_header(
        "Inspection history",
        "Every stored record, searchable and filterable.",
        status=f'{database.summary()["inspections"]} record(s) stored',
    )
    st.caption(tr(config.store_lifetime_note()))

    # Two columns rather than four: at a laptop half-window four dropdowns crush their own
    # labels ("Damage category" wraps, the search placeholder is cut), which is what a reader
    # on a narrow screen sees first.
    filter_row = st.columns(2)
    with filter_row[0]:
        severity_filter = st.selectbox("Severity", ["All"] + SEVERITY_ORDER)
    with filter_row[1]:
        class_filter = st.selectbox("Damage category", ["All"] + CLASS_ORDER)
    filter_row_2 = st.columns(2)
    with filter_row_2[0]:
        text_filter = st.text_input("Search", placeholder="location or file name")
    with filter_row_2[1]:
        order = st.radio("Order", ["Newest first", "Worst first"], horizontal=True)

    records = database.list_inspections(
        limit=500,
        severity=None if severity_filter == "All" else severity_filter,
        class_code=None if class_filter == "All" else class_filter,
        text=text_filter or None,
        order="severity" if order == "Worst first" else "newest",
    )

    if not records:
        if database.summary()["inspections"] == 0:
            empty_state(
                "No records stored in this instance yet",
                "Nothing has been analysed since this instance started. " + config.store_lifetime_short(),
                "Start with New inspection to analyse a road image.",
            )
        else:
            empty_state(
                "No records match these filters",
                "The filters are applied to every stored inspection, and none of them match right now.",
                "Clear the search box or set Severity and Damage category back to All.",
            )
        return

    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Reference": row["report_reference"],
                    "ID": row["id"],
                    "When (UTC)": row["created_at"],
                    "Source": f'{row["source_type"]}: {row["source_name"]}',
                    "Location": row["location"] or "not given",
                    "Defects": row["detection_count"],
                    "Severity": f'{row["severity_level"]} ({row["severity_score"]:.0f}/100)',
                    "Priority": round(row["priority_score"] or 0, 1),
                    "Status": row["status"],
                    "Image kept": "yes" if row["has_image"] else "no",
                }
                for row in records
            ]
        ),
        hide_index=True,
        width="stretch",
    )

    seeded_banner(records, noun="inspection")

    st.markdown("#### " + tr("Open a record"))
    options = {f'{row["report_reference"]} - {row["created_at"]} ({row["severity_level"]})': row["id"] for row in records}
    choice = st.selectbox("Inspection", list(options.keys()))
    record = database.get_inspection(options[choice])
    if record is None:
        st.error("That record could not be read.")
        return

    muted("Produced by: " + versions.describe(record) + ".")
    if record.get("seeded"):
        st.warning(
            f"This record is a **seeded demo row** from `{record['seeded']}`, not a measured inspection. It carries "
            "the seed name in its own row, so the marking survives an export."
        )
    band_banner(_record_thresholds(record))
    left, right = st.columns([1.2, 1])
    with left:
        if record["annotated_jpeg"]:
            st.image(record["annotated_jpeg"], caption="Annotated image stored with this record.", width="stretch")
        elif record["original_jpeg"]:
            st.image(record["original_jpeg"], caption="Original image stored with this record.", width="stretch")
        else:
            muted("This record kept no image. Images are only stored when the inspector ticks the box, and the "
                  "detections below are the complete stored result.")
    with right:
        severity_badge(record["severity_level"], record["severity_score"])
        st.markdown(
            f'<div class="rip-kv"><span>Reference</span><span>{record["report_reference"]}</span></div>'
            f'<div class="rip-kv"><span>Recorded (UTC)</span><span>{record["created_at"]}</span></div>'
            f'<div class="rip-kv"><span>Location</span><span>{record["location"] or "not given"}</span></div>'
            f'<div class="rip-kv"><span>Source</span><span>{record["source_type"]}: {record["source_name"]}</span></div>'
            f'<div class="rip-kv"><span>Frame</span><span>{record["frame_index"] if record["frame_index"] is not None else "not applicable"}</span></div>'
            f'<div class="rip-kv"><span>Image size</span><span>{record["image_width"]} x {record["image_height"]} px</span></div>'
            f'<div class="rip-kv"><span>Thresholds</span><span>{record["conf_threshold"]} conf / {record["iou_threshold"]} IoU</span></div>'
            f'<div class="rip-kv"><span>Road type</span><span>{severity.road_type_label(record["road_type"])}</span></div>'
            f'<div class="rip-kv"><span>Priority score</span><span>{(record["priority_score"] or 0):.1f}/100</span></div>'
            f'<div class="rip-kv"><span>Status</span><span>{record["status"]}</span></div>',
            unsafe_allow_html=True,
        )
        st.markdown("**Reasons recorded at the time**")
        for reason in (record["severity_reasons"] or "").split(" | "):
            if reason:
                st.markdown(f"- {reason}")
        if record["recommendation"]:
            st.markdown("**Suggested next step**")
            st.write(record["recommendation"])

        st.markdown("**Download**")
        st.download_button(
            tr("PDF report"),
            data=reports.build_pdf(record, record["annotated_jpeg"]),
            file_name=f'{record["report_reference"]}.pdf',
            mime="application/pdf",
            key=f'hist-pdf-{record["id"]}',
        )
        st.download_button(
            tr("CSV of detections"),
            data=reports.build_csv([record]),
            file_name=f'{record["report_reference"]}.csv',
            mime="text/csv",
            key=f'hist-csv-{record["id"]}',
        )

    # Full width, not in the column beside the image: nine columns of boxes and reasons need the
    # room, and a table that clips its own reasons is a table nobody can check.
    st.markdown("##### " + tr("Detections"))
    render_detections_table(
        record["detections"],
        thresholds=_record_thresholds(record),
        quality_status=record.get("quality_status"),
    )

    st.divider()
    st.markdown("#### " + tr("Delete a record"))
    muted("Deleting removes the record and its detections. It cannot be undone.")
    confirm = st.checkbox(f'Yes, delete {record["report_reference"]}', key=f'confirm-{record["id"]}')
    if st.button("Delete this record", disabled=not confirm, key=f'delete-{record["id"]}'):
        database.delete_inspection(record["id"])
        st.success(f'Deleted {record["report_reference"]}.')
        st.rerun()


# ---------------------------------------------------------------------------
# page: reports
# ---------------------------------------------------------------------------

def page_reports() -> None:
    """Export the stored records as CSV, JSON or PDF."""
    page_header("Reports", "Download the stored records. Nothing is recalculated at export time.")

    records = database.list_inspections(limit=1000)
    if not records:
        empty_state(
            "Nothing to export yet",
            "Every export is built from stored records, so an empty database produces an empty file rather than a "
            "demonstration one.",
            "Analyse an image from New inspection, then come back to download it.",
        )
        return

    st.markdown(f"**{len(records)} record(s)** are available.")
    columns = st.columns(3)
    with columns[0]:
        st.download_button(
            tr("All records (CSV)"),
            data=reports.build_csv([database.get_inspection(row["id"]) for row in records]),
            file_name="inspection-records.csv",
            mime="text/csv",
            key="all-csv",
        )
    with columns[1]:
        st.download_button(
            tr("All records (JSON)"),
            data=reports.build_json([database.get_inspection(row["id"]) for row in records]),
            file_name="inspection-records.json",
            mime="application/json",
            key="all-json",
        )

    st.divider()
    st.markdown("#### " + tr("Single inspection PDF"))
    options = {f'{row["report_reference"]} - {row["created_at"]}': row["id"] for row in records}
    choice = st.selectbox("Inspection", list(options.keys()), key="report-choice")
    record = database.get_inspection(options[choice])
    if record:
        st.download_button(
            tr("Download PDF"),
            data=reports.build_pdf(record, record["annotated_jpeg"]),
            file_name=f'{record["report_reference"]}.pdf',
            mime="application/pdf",
            key="single-pdf",
        )
        if not record["annotated_jpeg"]:
            muted("This record has no stored image, so its PDF contains the detection table and the note explaining why.")


# ---------------------------------------------------------------------------
# page: about
# ---------------------------------------------------------------------------

def page_about(detector: DamageDetector, status: dict) -> None:
    """Model status, documentation pointers, limitations and accessibility."""
    page_header("About this platform", "What it does, what it does not do, and how to run it.")

    st.markdown("#### Model status")
    st.dataframe(
        pd.DataFrame(
            [
                {"Item": "Inference available", "Value": "yes" if status["available"] else "no"},
                {"Item": "Weights file", "Value": status["weights_path"] or "none found"},
                {"Item": "Classes", "Value": ", ".join(status["class_names"].values()) or "unknown until a model is loaded"},
                {"Item": "Inference image size", "Value": f'{status["imgsz"]} px'},
                {"Item": "Device", "Value": status["device"]},
                {"Item": "Database", "Value": str(config.DB_PATH)},
            ]
        ),
        hide_index=True,
        width="stretch",
    )
    if not status["available"]:
        notice(status["reason"])

    st.markdown("#### How to run the whole project")
    st.code(
        "# 1. install\n"
        "pip install -r requirements.txt\n\n"
        "# 2. convert the dataset (after downloading RDD2022 with its XML annotations)\n"
        "python data/build_dataset.py --raw-dir data/raw/RDD2022 --out-dir data/yolo\n\n"
        "# 3. train on a GPU (Kaggle notebook or a machine with CUDA)\n"
        "python train/train_yolo.py --config configs/kaggle.yaml\n\n"
        "# 4. evaluate and produce the report tables\n"
        "python eval/evaluate.py --weights runs/train/road_damage/weights/best.pt --data data/yolo/data.yaml\n\n"
        "# 5. run this application\n"
        "streamlit run app/streamlit_app.py",
        language="bash",
    )

    st.markdown("#### What this platform does not do")
    st.markdown(
        "- It does not predict accidents, and it does not model traffic. It reports road surface damage.\n"
        "- The severity level is a documented rule over the detected boxes, not a certified engineering assessment "
        "and not a trained classifier. RDD2022 carries no severity labels to train one on.\n"
        "- Locations are free text typed by the inspector. Nothing is geocoded and no coordinates are invented.\n"
        "- The detector is only as good as the data it was fine-tuned on. RDD2022 is dominated by Japanese imagery, "
        "so performance on Egyptian roads should be measured before it is claimed."
    )

    st.markdown("#### Accessibility")
    st.markdown(
        "Built against the WCAG 2.2 AA points named in the project plan: every image carries alt text generated from "
        "its own detections, every chart has a table alternative, severity is always written as a word as well as a "
        "colour, text contrast is kept above 4.5:1, and focus outlines stay visible for keyboard use. Navigation "
        "follows the natural reading order, so tab order matches what is on screen."
    )

    st.markdown("#### Privacy and retention")
    st.markdown(
        "- Uploaded images and videos are processed in memory. A compressed copy is written to disk only when the "
        "inspector ticks **Keep this image with the record**, which is off by default.\n"
        "- **Face blurring** is optional per inspection. It pixelates faces in the copies that are stored and never "
        "touches the rest of the frame: the detector runs at a threshold measured so that it does not fire on road "
        "surface, and detection itself runs on the photo as it was taken, so blurring cannot change a result.\n"
        "- **A stored photo has a 90-day life.** `python -m app.privacy retention --apply` deletes the photos past it "
        "and keeps every record; the same action is on the Backup and sync page. It does not fire on its own.\n"
        "- **Records have no expiry.** They are the inspection history, and a person deletes them.\n"
        "- **Not implemented: licence plate blurring.** No plate detector exists in this environment and a heuristic "
        "would blur lane markings and miss plates; the retention rule is what limits plate exposure.\n"
        "- **Not protected: encryption at rest, and per-user access.** There are no logins yet, so the database is "
        "protected by the filesystem and nothing more.\n\n"
        "`docs/PRIVACY.md` is the written policy: what is stored, where, for how long, and what it does not protect."
    )



# ---------------------------------------------------------------------------
# page: camera snapshot
# ---------------------------------------------------------------------------

def page_camera(detector: DamageDetector, status: dict, conf: float, iou: float) -> None:
    """Take one photo with the webcam and run the normal inspection path."""
    page_header("Camera snapshot", "Capture a frame from the camera and inspect it exactly like an uploaded image.")
    st.caption(
        "Press Take Photo to capture a frame; nothing is analysed until you do, and the frame is held in memory "
        "rather than uploaded."
    )

    if not status["available"]:
        notice(
            "<strong>Model inference is unavailable.</strong> "
            + status["reason"]
            + " The camera button still works, but nothing is analysed, because a result without a model would be invented."
        )

    st.markdown(
        "The browser asks for camera permission the first time. The photo never leaves this machine: it is held in "
        "memory and passed to the model."
    )

    shot = st.camera_input("Take a photo of the road surface", disabled=not status["available"])
    if shot is None:
        muted("No frame captured yet.")
        return

    image, error = validate_image(shot)
    if error:
        st.error(error)
        return

    location = st.text_input("Road location (optional)", key="camera_location", placeholder="e.g. Autostrad, Nasr City")
    keep_image = st.checkbox("Keep this image with the record", value=False, key="camera_keep")
    faces_available, faces_reason = privacy.face_detector_available()
    blur_faces = st.checkbox(
        "Blur faces in the stored copies",
        value=False,
        key="camera_blur",
        disabled=not keep_image or not faces_available,
        help=faces_reason or "Pixelates any face in the copies stored with this record. Detection runs on the unblurred frame.",
    )

    if st.button(tr("Inspect this frame"), type="primary", key="camera_run"):
        with st.spinner("Running the detector..."):
            try:
                result = run_inspection(
                    image, "camera_snapshot.jpg", location, keep_image, detector, conf, iou, blur_faces=blur_faces
                )
            except ModelUnavailable as exc:
                st.error(f"Inference could not run: {exc}")
                return
        st.session_state["camera_result"] = result

    if st.session_state.get("camera_result"):
        st.divider()
        render_result(st.session_state["camera_result"])


# ---------------------------------------------------------------------------
# page: live camera (optional)
# ---------------------------------------------------------------------------

def page_live(detector: DamageDetector, status: dict, conf: float, iou: float) -> None:
    """Annotate frames from the webcam in a loop. Optional and slower than video."""
    page_header(
        "Live camera (optional)",
        "Annotate frames from the webcam in a loop. Optional, and not video rate: read the note before demonstrating it.",
    )
    notice(
        "<strong>What to expect.</strong> Each frame needs a full pass through the detector and a page update, so this "
        "runs at roughly one frame per second on a laptop CPU, not at video rate. That is a limit of the design, not a "
        "fault: a faster loop needs a GPU and a different streaming framework. Live frames are <em>not</em> saved to "
        "the history, so a long demonstration does not fill the database; use the snapshot page or an upload when you "
        "want a record."
    )

    if not status["available"]:
        notice(f"<strong>{tr('Model inference is unavailable.')}</strong> " + status["reason"])
        return

    if not camera.component_available():
        notice(
            "The live camera component files are missing from this checkout (app/components/live_camera). "
            "The rest of the application works; restore that folder to use live mode."
        )
        return

    frame = camera.live_frame(st)
    image = camera.decode_data_url(frame if isinstance(frame, str) else None)

    if image is None:
        muted("Press **Start camera** in the panel above. The first frame arrives within a second.")
        return

    detections = detector.predict(image, conf=conf, iou=iou)
    assessment = severity.assess(detections, image.width, image.height)
    annotated = visualise.draw_detections(image, detections)

    left, right = st.columns([1.3, 1])
    with left:
        st.image(annotated, caption=visualise.describe_image(detections, image.width, image.height), width="stretch")
    with right:
        severity_badge(assessment.level, assessment.score)
        st.markdown(f"**{len(detections)} detection(s)** in this frame.")
        for reason in assessment.reasons[:3]:
            st.markdown(f"- {reason}")
        muted("Live frames are not stored. Use Camera snapshot to keep a record of this frame.")

    render_detections_table(
        [item.as_dict(image.width, image.height) for item in detections],
        thresholds=settings.thresholds(),
    )



# ---------------------------------------------------------------------------
# page: labelling the Egyptian set
# ---------------------------------------------------------------------------

ANNOTATOR_DIR = Path(__file__).resolve().parent / "components" / "annotator"

# The labelling page now uses only Streamlit's own widgets (a Plotly photo
# surface plus a coordinate form), so it renders everywhere. An earlier version
# drew on an HTML canvas through a custom component and had to be hidden: that
# component's iframe stayed at zero height in this Streamlit version, so nothing
# could be drawn. The old component folder is kept for reference only.
LABELLING_PAGE_ENABLED = True

# Same story for the live camera: the page, the component and the getUserMedia
# wiring are complete, but the component iframe never renders its content in this
# Streamlit version, so the Start button cannot be reached. The page is hidden
# rather than shown as an empty panel. Camera snapshot (Streamlit's own widget)
# and video analysis (no component) both work and are the supported paths.
LIVE_CAMERA_ENABLED = False


def page_labelling() -> None:
    """Draw boxes on Egyptian road photos and write YOLO labels beside them.

    This page makes the project's most interesting result possible: an
    RDD-trained model measured on Egyptian roads. Nothing else can substitute for
    it, because no public Egyptian road damage dataset exists.

    The page itself lives in app/labelling_page.py; this function only supplies
    the header and the set folder, so the routing code stays readable.
    """
    page_header(
        "Labelling (Egyptian set)",
        "Mark damage on your own road photos. Saving writes a YOLO label file ready for training and evaluation.",
    )
    notice(
        "This page writes to disk, unlike the inspection pages: the photos you add are copied into the set folder and "
        "each saved image gets a <code>.txt</code> label beside it. That is the point - a label is useless without its "
        "image. Nothing leaves this machine."
    )
    root_text = st.text_input("Set folder", value=str(labelling.DEFAULT_ROOT), key="label-root")
    labelling_page.render(Path(root_text).expanduser())


# ---------------------------------------------------------------------------
# sidebar and main
# ---------------------------------------------------------------------------

def identity_panel() -> dict:
    """Who the application is acting as, and the sign-in form when accounts exist.

    The mode is printed in the sidebar rather than only in the documentation, because a
    person looking at a deployment has to be able to tell a secured installation from an
    open demonstration at a glance.
    """
    mode = auth.mode()

    if mode == "demo":
        st.warning("Open demonstration: no accounts exist yet")
        muted(
            "This installation has no users, so it runs as a labelled demo identity that can inspect and read but "
            "cannot reach the administrative pages. Create an administrator with "
            "`python -m app.auth create --username admin --role Administrator` to turn access control on."
        )
        if auth.demo_read_only():
            st.info("Read-only demonstration (`RIP_DEMO_READ_ONLY`): inspections are turned off.")
        auth.set_current(auth.demo_identity())
        return auth.demo_identity()

    identity = st.session_state.get("identity")
    if identity is None:
        with st.form("sign-in", clear_on_submit=False):
            st.markdown("#### Sign in")
            username = st.text_input("Username", key="signin-user")
            password = st.text_input("Password", type="password", key="signin-pass")
            submitted = st.form_submit_button("Sign in", type="primary")
        if submitted:
            try:
                signed_in = auth.authenticate(username, password)
            except auth.AuthError as exc:
                st.error(str(exc))
            else:
                st.session_state["identity"] = signed_in
                auth.set_current(signed_in)
                st.rerun()
        auth.set_current(None)
        return auth.current_identity()

    auth.set_current(identity)
    st.markdown(f"**{identity['display_name']}**")
    st.caption(f"{identity['role']} · signed in as {identity['username']}")
    if st.button("Sign out", key="sign-out"):
        auth.sign_out()
        st.session_state.pop("identity", None)
        st.rerun()
    return identity


NAV_GROUPS = (
    ("Overview", ("Dashboard",)),
    ("Inspect", ("New inspection", "Camera snapshot", "Survey mode", "Video (optional)",
                 "Labelling (Egyptian set)", "Live camera (optional)")),
    ("Roads", ("Map and location", "Road condition index", "Road trends", "Roads and segments")),
    ("Defects and risk", ("Defect register", "Review", "Risk alerts", "Risk ranking")),
    ("Records and analysis", ("Analytics", "History", "Reports")),
    ("Settings", ("Threshold trade-off", "Model card", "Backup and sync")),
    ("Help", ("About",)),
)


def navigation(identity: dict) -> str:
    """The grouped navigation, and the page it lands on.

    A button per page rather than a single list, so each group can carry its own label and the
    current page can be shown as current. The permission filter is applied here and enforced
    again in main(): a navigation list is a convenience, not an access control.
    """
    available = [page for _label, pages in NAV_GROUPS for page in pages]
    if not LIVE_CAMERA_ENABLED:
        available = [page for page in available if page != "Live camera (optional)"]
    if not LABELLING_PAGE_ENABLED:
        available = [page for page in available if page != "Labelling (Egyptian set)"]
    allowed = set(auth.allowed_pages(available, identity))
    current = st.session_state.get("rip_page")
    if current not in allowed:
        current = next((page for page in available if page in allowed), "About")
        st.session_state["rip_page"] = current
    with st.container(key="rip-nav"):
        for label, pages in NAV_GROUPS:
            offered = [page for page in pages if page in allowed]
            if not offered:
                continue
            st.markdown(styles.nav_label_html(label), unsafe_allow_html=True)
            for page in offered:
                if st.button(
                    tr(page),
                    key=f"nav-{page}",
                    type="primary" if page == current else "secondary",
                    width="stretch",
                ):
                    st.session_state["rip_page"] = page
                    st.rerun()
    return st.session_state["rip_page"]


def sidebar() -> tuple[str, DamageDetector, dict, float, float]:
    """Navigation, model settings and a short privacy note."""
    with st.sidebar:
        _brand = getattr(styles, "brand_html", None)
        if _brand is not None:
            st.markdown(
                _brand(tr("Road Inspection"), tr("Road damage inspection and maintenance triage")),
                unsafe_allow_html=True,
            )
        else:
            # A deployment can load a design module older than this file. Losing the styling is
            # survivable; a red AttributeError in front of a committee is not.
            st.markdown(f"### {tr('Road Inspection')}")
            st.caption(tr("Road damage inspection and maintenance triage"))
        # Which revision of the design system this process actually loaded: readable from a
        # screenshot, so a stale deployment is told apart from a current one without a traceback.
        st.caption(f"build {getattr(styles, 'DESIGN_VERSION', 'unknown')}")
        language = st.selectbox(
            tr("Language"),
            list(i18n.LANGUAGES),
            format_func=lambda code: i18n.LANGUAGES[code],
            key="language-select",
        )
        _LANG["code"] = language
        st.markdown(i18n.direction_css(language), unsafe_allow_html=True)

        identity = identity_panel()

        page = navigation(identity)

        st.divider()
        with st.expander(tr("Model and detection settings"), expanded=False):
            st.caption(tr("What the detector loads, and how it decides what counts as a detection."))
            weights_override = st.text_input(
                tr("Weights path"),
                value="",
                placeholder="auto-detect",
                help="Leave empty to use runs/train/road_damage/weights/best.pt, or any best.pt the app can find.",
            )
            device_label = st.selectbox(
                tr("Device"), ["auto", "cpu", "cuda:0"],
                help="'auto' lets Ultralytics choose a GPU when there is one.",
            )
            imgsz = st.select_slider(
                tr("Inference image size"), options=[320, 416, 512, 640, 800, 1024], value=config.DEFAULT_IMGSZ,
            )
            conf = st.slider(
                tr("Confidence threshold"), 0.05, 0.95, config.DEFAULT_CONF, 0.05,
                help="Detections below this confidence are discarded.",
            )
            iou = st.slider(
                tr("NMS IoU threshold"), 0.10, 0.90, config.DEFAULT_IOU, 0.05,
                help="Overlapping boxes above this overlap are merged.",
            )

        # The detector is loaded on every run whatever the panel is doing, and its state is
        # always shown: a reader has to be able to tell which weights are answering without
        # opening a panel.
        detector = load_detector(weights_override or None, imgsz, None if device_label == "auto" else device_label)
        status = detector.status()
        if status["available"]:
            if status.get("is_smoke"):
                st.warning("Smoke-test weights")
                st.caption(
                    "One epoch on synthetic images, loaded because no trained checkpoint was found. Detections from "
                    "these weights check the wiring, not the model. Drop the trained best.pt into weights/ to replace "
                    "them."
                )
            else:
                st.success(tr("Model ready") if status["loaded"] else tr("Weights found"))
            st.caption(Path(status["weights_path"]).name if status["weights_path"] else "")
        else:
            st.warning(tr("Inference unavailable"))

        st.caption(
            "Images stay in memory unless you ask to keep them with a record. "
            "Records are stored locally in SQLite."
        )
    return page, detector, status, conf, iou


def main() -> None:
    """Create the database if needed and route to the chosen page."""
    database.init_db()
    auth.init_auth()
    page, detector, status, conf, iou = sidebar()

    allowed, reason = auth.check_page(page)
    if not allowed:
        page_header(page, "This page is not available to the current identity.")
        notice(reason)
        return

    if page == "Dashboard":
        page_dashboard(detector, status)
    elif page == "Analytics":
        page_analytics()
    elif page == "New inspection":
        page_inspect(detector, status, conf, iou)
    elif page == "Risk alerts":
        page_alerts()
    elif page == "Risk ranking":
        page_risk_ranking()
    elif page == "Review":
        page_review()
    elif page == "Roads and segments":
        page_roads()
    elif page == "Road trends":
        page_trends()
    elif page == "Road condition index":
        page_road_condition()
    elif page == "Map and location":
        page_map()
    elif page == "Survey mode":
        page_survey(detector, status, conf, iou)
    elif page == "Camera snapshot":
        page_camera(detector, status, conf, iou)
    elif page == "Labelling (Egyptian set)":
        page_labelling()
    elif page == "Live camera (optional)":
        page_live(detector, status, conf, iou)
    elif page == "Video (optional)":
        page_video(detector, status, conf, iou)
    elif page == "History":
        page_history()
    elif page == "Reports":
        page_reports()
    elif page == "Threshold trade-off":
        page_threshold(conf)
    elif page == "Model card":
        page_model_card()
    elif page == "Backup and sync":
        backup_page.render()
    elif page == "Defect register":
        defects_page.render()
    else:
        page_about(detector, status)


main()

"""The REST API: an HTTP surface over the same engine the web application uses.

Design rules, carried over from the project's own rules:

* **Nothing here re-implements the product.** A detection, a severity score, a
  priority, a stored record and a report all come from ``app/`` - the functions
  the Streamlit pages call - so the API and the pages cannot disagree.
* **A model that cannot load is a 503 with its reason**, never an empty result.
  An empty list would read as "this road is fine".
* **No invented coordinates.** A coordinate is stored only when the caller sends
  one together with where it came from, or when the photo's own EXIF block has
  one. There is no default location and no geocoding.
* **Every record says who wrote it.** The API key's label goes into
  ``created_by``. There are no user accounts or roles yet; ``/api/v1/model`` and
  ``docs/API.md`` say so instead of implying otherwise.

Start it with::

    export RIP_API_KEYS="inspector:read+write:PASTE-THE-KEY-FROM-python--m-api.mint_key"
    uvicorn --factory api.main:create_app --host 127.0.0.1 --port 8000

The generated documentation is at ``/docs`` and the schema at ``/openapi.json``.
"""

from __future__ import annotations

import hashlib
import io
import json
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import JSONResponse
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, Field

from app import database, geo, reports, severity, versions
from app.config import ALLOWED_IMAGE_TYPES, APP_VERSION, REPO_ROOT
from app.inference import DamageDetector, ModelUnavailable
from app.pipeline import run_inspection
from api.auth import Identity, require_scope
from api.settings import READ, WRITE, Settings, load_settings

API_VERSION = "1.0"
REPORT_FORMATS = ("json", "csv", "pdf")
GPS_SOURCES = ("manual", "device", "exif")


# --------------------------------------------------------------------------
# Response shapes. These exist so the generated documentation describes what
# comes back, not so the API can reshape the database: the stored record is
# returned as it is stored.
# --------------------------------------------------------------------------
class DetectionOut(BaseModel):
    class_code: str = Field(description="D00, D10, D20 or D40, as the checkpoint names them")
    class_name: str
    confidence: float
    x1: float
    y1: float
    x2: float
    y2: float
    area_ratio: float = Field(description="box area as a fraction of the image area")
    confidence_band: str = Field(
        description="High, Medium or Low: how sure the detector was about this box, not a risk score"
    )
    frame_index: int | None = None


class SeverityOut(BaseModel):
    level: str
    score: float
    area_ratio: float
    distinct_classes: int
    reasons: list[str]
    recommendation: str


class PriorityOut(BaseModel):
    priority_score: float
    road_type: str
    road_type_label: str
    multiplier: float
    reason: str


class ModelRef(BaseModel):
    weights: str
    checkpoint_id: str


class AnalyseResponse(BaseModel):
    inspection_id: int
    report_reference: str | None
    created_at: str | None
    severity: SeverityOut
    priority: PriorityOut
    detections: list[DetectionOut]
    detection_count: int
    location: str | None
    district: str | None
    latitude: float | None
    longitude: float | None
    gps_source: str | None
    gps_accuracy_m: float | None = Field(description="metres, or null when nobody recorded it")
    gps_fixed_at: str | None = Field(description="ISO 8601 UTC, or null when nobody recorded it")
    fix: str = Field(description="one line describing the coordinate, its accuracy and its source")
    image_width: int
    image_height: int
    alt_text: str
    kept_image: bool
    created_by: str
    model: ModelRef


class HealthOut(BaseModel):
    status: str
    version: str
    auth_mode: str
    model_ready: bool
    database_ready: bool


class ModelInfoOut(BaseModel):
    available: bool
    reason: str
    weights: str | None
    sha256: str | None
    checkpoint_id: str | None
    is_smoke: bool = Field(description="true when the loaded file is the one-epoch smoke checkpoint, not a trained model")
    class_names: dict[str, str]
    imgsz: int
    conf: float
    iou: float
    device: str
    metrics: dict | None = Field(description="read from eval/results/metrics.json, or null when that file is absent")
    metrics_note: str


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def _weights_sha256(request: Request) -> str | None:
    """The full SHA-256 of the checkpoint, computed once per process."""
    cached = getattr(request.app.state, "weights_sha256", "unset")
    if cached != "unset":
        return cached
    weights = request.app.state.detector.weights_path
    digest = None
    if weights and Path(weights).is_file():
        sha = hashlib.sha256()
        with Path(weights).open("rb") as handle:
            for block in iter(lambda: handle.read(1024 * 1024), b""):
                sha.update(block)
        digest = sha.hexdigest()
    request.app.state.weights_sha256 = digest
    return digest


def _metrics() -> tuple[dict | None, str]:
    """The measured metrics file, if the repository has one. Never estimated."""
    path = REPO_ROOT / "eval" / "results" / "metrics.json"
    if not path.is_file():
        return None, "No eval/results/metrics.json in this checkout, so no metric is reported."
    try:
        payload = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as error:
        return None, f"eval/results/metrics.json could not be read: {error}"
    return payload, "Reported by the training run's own evaluation and committed with it; not re-measured by this API."


def _public_record(record: dict, request: Request) -> dict:
    """A stored record with the image bytes replaced by links."""
    public = {key: value for key, value in record.items() if key not in ("original_jpeg", "annotated_jpeg")}
    inspection_id = record.get("id")
    has_original = bool(record.get("original_jpeg"))
    has_annotated = bool(record.get("annotated_jpeg"))
    public["images"] = {
        "original_stored": has_original,
        "annotated_stored": has_annotated,
        "original_url": f"/api/v1/inspections/{inspection_id}/image/original" if has_original else None,
        "annotated_url": f"/api/v1/inspections/{inspection_id}/image/annotated" if has_annotated else None,
    }
    return public


def _attachment(filename: str) -> dict:
    return {"Content-Disposition": f'attachment; filename="{filename}"'}


def _read_upload(upload: UploadFile, max_upload_mb: int) -> tuple[bytes, str]:
    """Read an upload, enforcing the type and size limits. Raises HTTPException."""
    name = (upload.filename or "upload").strip()
    suffix = Path(name).suffix.lower().lstrip(".")
    if suffix not in ALLOWED_IMAGE_TYPES:
        raise HTTPException(
            status_code=415,
            detail=f"{name!r} is not an accepted image type; use one of {', '.join(ALLOWED_IMAGE_TYPES)}.",
        )
    payload = upload.file.read()
    limit = max_upload_mb * 1024 * 1024
    if len(payload) > limit:
        raise HTTPException(
            status_code=413,
            detail=f"The image is {len(payload) / (1024 * 1024):.1f} MB; this server accepts up to {max_upload_mb} MB.",
        )
    if not payload:
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")
    return payload, suffix


def _open_image(payload: bytes) -> Image.Image:
    try:
        image = Image.open(io.BytesIO(payload))
        image.load()
    except (UnidentifiedImageError, OSError) as error:
        raise HTTPException(status_code=415, detail=f"The file could not be read as an image: {error}") from error
    return image.convert("RGB")


def _resolve_gps(
    image: Image.Image,
    latitude: float | None,
    longitude: float | None,
    gps_source: str | None,
    accuracy_m: float | None = None,
    fixed_at: str | None = None,
) -> tuple[float | None, float | None, str | None, float | None, str | None]:
    """Decide the coordinate, its provenance, its accuracy and its fix time.

    A caller that sends a coordinate must say where it came from. A caller that
    sends none gets the photo's EXIF fix if it has one, and nothing otherwise -
    never a default, never a geocode of the location text. Accuracy and fix time
    are stored only when they were supplied or when the photo itself recorded them.
    """
    if (latitude is None) != (longitude is None):
        raise HTTPException(status_code=422, detail="Send both latitude and longitude, or neither.")
    if latitude is not None and longitude is not None:
        if not geo.valid_coordinate(latitude, longitude) or (float(latitude) == 0.0 and float(longitude) == 0.0):
            raise HTTPException(
                status_code=422,
                detail=(
                    f"{latitude}, {longitude} is not a usable coordinate. Latitude must be -90..90 and "
                    "longitude -180..180, and exactly 0,0 is refused because it is what a device sends "
                    "when it has no fix at all."
                ),
            )
        if not gps_source:
            raise HTTPException(
                status_code=422,
                detail="Say where the coordinate came from: send gps_source as 'manual' or 'device'. "
                "The API will not label a coordinate it did not observe.",
            )
        source = geo.normalise_source(gps_source)
        if source not in GPS_SOURCES:
            raise HTTPException(status_code=422, detail=f"gps_source must be one of {list(GPS_SOURCES)}.")
        if accuracy_m is not None:
            if not 0 < float(accuracy_m) <= 100_000:
                raise HTTPException(
                    status_code=422,
                    detail="gps_accuracy_m must be greater than 0 and no more than 100000 metres.",
                )
            accuracy_m = float(accuracy_m)
        if fixed_at:
            fixed_at = _normalise_fix_time(fixed_at)
        return float(latitude), float(longitude), source, accuracy_m, fixed_at

    details = geo.exif_gps_details(image)
    if details:
        return details["latitude"], details["longitude"], "exif", details["accuracy_m"], details["fixed_at"]
    return None, None, None, None, None


def _normalise_fix_time(value: str) -> str:
    """Accept an ISO 8601 timestamp and store it as UTC, or refuse it."""
    text = str(value).strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as error:
        raise HTTPException(
            status_code=422,
            detail=f"gps_fixed_at must be an ISO 8601 timestamp such as 2026-12-13T01:22:33Z, not {value!r}.",
        ) from error
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# --------------------------------------------------------------------------
# The application
# --------------------------------------------------------------------------
def create_app(config: Settings | None = None) -> FastAPI:
    """Build the API. ``config`` is for tests; production reads the environment."""
    settings = config if config is not None else load_settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        database.init_db(application.state.db_path)
        yield

    application = FastAPI(
        title="Smart Road Inspection Platform API",
        version=API_VERSION,
        description=(
            "Road-damage detection over HTTP: run the trained YOLOv8 checkpoint on an image, "
            "store the inspection, and read it back with its severity, priority and report.\n\n"
            "Detection classes are D00 longitudinal crack, D10 transverse crack, "
            "D20 alligator crack and D40 pothole. Severity and priority are this project's own "
            "documented rule, not a road-engineering standard, and nothing here predicts accidents."
        ),
        lifespan=lifespan,
    )
    application.state.settings = settings
    application.state.db_path = settings.db_path
    application.state.detector = DamageDetector(
        weights_path=settings.weights_path,
        imgsz=settings.imgsz,
        conf=settings.conf,
        iou=settings.iou,
    )
    application.state.weights_sha256 = "unset"

    @application.exception_handler(ModelUnavailable)
    async def _model_unavailable(_request: Request, error: ModelUnavailable) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": str(error)})

    # -- health and identity ------------------------------------------------
    @application.get("/health", response_model=HealthOut, tags=["service"])
    def health(request: Request) -> HealthOut:
        """Open, minimal, and free of paths: enough for a monitor to poll."""
        status = request.app.state.detector.status()
        return HealthOut(
            status="ok",
            version=APP_VERSION,
            auth_mode=request.app.state.settings.auth_mode,
            model_ready=bool(status["available"]),
            database_ready=True,
        )

    @application.get("/api/v1/model", response_model=ModelInfoOut, tags=["service"])
    def model_info(request: Request, identity: Identity = Depends(require_scope(READ))) -> ModelInfoOut:
        """Which checkpoint this server runs, and the numbers measured for it."""
        detector: DamageDetector = request.app.state.detector
        status = detector.status()
        if status["available"] and not status["loaded"]:
            # The class names live in the checkpoint, so they are only known once it
            # is loaded. A load that fails is reported by status(), not raised here.
            try:
                detector.load()
            except ModelUnavailable:
                pass
            status = detector.status()
        metrics, note = _metrics()
        weights = status["weights_path"]
        return ModelInfoOut(
            available=bool(status["available"]),
            reason=status["reason"],
            weights=weights,
            sha256=_weights_sha256(request),
            checkpoint_id=versions.checkpoint_id(weights) if weights else None,
            is_smoke=bool(status["is_smoke"]),
            class_names={str(key): value for key, value in status["class_names"].items()},
            imgsz=status["imgsz"],
            conf=status["conf"],
            iou=status["iou"],
            device=str(status["device"]),
            metrics=metrics,
            metrics_note=note,
        )

    # -- write --------------------------------------------------------------
    @application.post(
        "/api/v1/analyze",
        response_model=AnalyseResponse,
        status_code=201,
        tags=["inspections"],
        summary="Run the model on one image and store the inspection",
    )
    def analyse(
        request: Request,
        response: Response,
        identity: Identity = Depends(require_scope(WRITE)),
        file: UploadFile = File(..., description="JPEG, PNG, BMP or WebP photo of a road surface"),
        conf: float | None = Form(None, description="confidence threshold; defaults to the server's setting"),
        iou: float | None = Form(None, description="NMS IoU threshold; defaults to the server's setting"),
        location: str = Form("", description="free text, as a person would type it. Not geocoded."),
        road_type: str = Form(severity.DEFAULT_ROAD_TYPE, description="local, arterial or highway"),
        district: str | None = Form(None),
        latitude: float | None = Form(None, description="only with gps_source; never invented"),
        longitude: float | None = Form(None, description="only with gps_source; never invented"),
        gps_source: str | None = Form(None, description="manual or device; 'exif' is read from the photo itself"),
        gps_accuracy_m: float | None = Form(None, description="horizontal accuracy in metres, when the device knows it"),
        gps_fixed_at: str | None = Form(None, description="ISO 8601 UTC time of the fix, when the device knows it"),
        segment_id: int | None = Form(None),
        survey_id: int | None = Form(None),
        survey_position: int | None = Form(None),
        keep_image: bool = Form(False, description="store the original and annotated image with the record"),
    ) -> AnalyseResponse:
        settings: Settings = request.app.state.settings
        if road_type not in severity.ROAD_TYPES:
            raise HTTPException(status_code=422, detail=f"road_type must be one of {sorted(severity.ROAD_TYPES)}.")
        conf_value = settings.conf if conf is None else float(conf)
        iou_value = settings.iou if iou is None else float(iou)
        for name, value in (("conf", conf_value), ("iou", iou_value)):
            if not 0.0 < value < 1.0:
                raise HTTPException(status_code=422, detail=f"{name} must be between 0 and 1, exclusive.")

        payload, _suffix = _read_upload(file, settings.max_upload_mb)
        image = _open_image(payload)
        lat, lon, source, accuracy, fixed = _resolve_gps(
            image, latitude, longitude, gps_source, gps_accuracy_m, gps_fixed_at
        )

        detector: DamageDetector = request.app.state.detector
        result = run_inspection(
            image,
            source_name=Path(file.filename or "upload.jpg").name,
            location=location or "",
            keep_image=bool(keep_image),
            detector=detector,
            conf=conf_value,
            iou=iou_value,
            road_type=road_type,
            survey_id=survey_id,
            survey_position=survey_position,
            latitude=lat,
            longitude=lon,
            gps_source=source,
            gps_accuracy_m=accuracy,
            gps_fixed_at=fixed,
            district=(district or "").strip() or None,
            segment_id=segment_id,
            created_by=identity.label,
            db_path=request.app.state.db_path,
        )

        assessment = result["assessment"]
        weights = detector.weights_path
        response.headers["Location"] = f"/api/v1/inspections/{result['inspection_id']}"
        return AnalyseResponse(
            inspection_id=result["inspection_id"],
            report_reference=result["report_reference"],
            created_at=result["created_at"],
            severity=SeverityOut(**assessment.as_dict()),
            priority=PriorityOut(**result["priority"]),
            detections=[
                DetectionOut(**{**item, "confidence_band": severity.confidence_band(item["confidence"])})
                for item in result["detections"]
            ],
            detection_count=len(result["detections"]),
            location=result["location"] or None,
            district=(district or "").strip() or None,
            latitude=lat,
            longitude=lon,
            gps_source=source,
            gps_accuracy_m=accuracy,
            gps_fixed_at=fixed,
            fix=geo.describe_fix(lat, lon, accuracy, source, fixed),
            image_width=image.width,
            image_height=image.height,
            alt_text=result["alt_text"],
            kept_image=bool(result["kept_image"]),
            created_by=identity.label,
            model=ModelRef(
                weights=str(weights) if weights else "unavailable",
                checkpoint_id=versions.checkpoint_id(weights),
            ),
        )

    # -- read ---------------------------------------------------------------
    @application.get("/api/v1/inspections", tags=["inspections"])
    def list_inspections(
        request: Request,
        identity: Identity = Depends(require_scope(READ)),
        limit: int = Query(50, ge=1, le=500),
        severity_level: str | None = Query(None, alias="severity", description="Low, Medium or High"),
        class_code: str | None = Query(None, description="only records containing this class"),
        text: str | None = Query(None, description="substring of the location or the source file name"),
        order: str = Query("newest", pattern="^(newest|severity)$"),
        since: str | None = Query(None, description="ISO 8601 date or timestamp, UTC; inclusive"),
        until: str | None = Query(None, description="ISO 8601 date or timestamp, UTC; inclusive"),
    ) -> list[dict]:
        """Stored inspections, newest first, with the filters the history page has."""
        if severity_level and severity_level not in {level for _, level in severity.LEVELS}:
            raise HTTPException(status_code=422, detail=f"severity must be one of {[l for _, l in severity.LEVELS]}.")
        rows = database.list_inspections(
            limit=limit,
            severity=severity_level,
            class_code=class_code,
            text=text,
            order=order,
            since=since,
            until=until,
            db_path=request.app.state.db_path,
        )
        return rows

    @application.get("/api/v1/inspections/{inspection_id}", tags=["inspections"])
    def get_inspection(
        inspection_id: int,
        request: Request,
        identity: Identity = Depends(require_scope(READ)),
    ) -> dict:
        """One inspection with its detections, exactly as it is stored."""
        record = database.get_inspection(inspection_id, db_path=request.app.state.db_path)
        if record is None:
            raise HTTPException(status_code=404, detail=f"No inspection with id {inspection_id}.")
        public = _public_record(record, request)
        # Empty for a photo. A clip carries one row per tracked defect, so a client
        # can tell "one pothole seen in twenty frames" from "twenty potholes".
        public["video_tracks"] = database.video_tracks_for(inspection_id, db_path=request.app.state.db_path)
        return public

    @application.get("/api/v1/inspections/{inspection_id}/image/{kind}", tags=["inspections"])
    def get_image(
        inspection_id: int,
        kind: str,
        request: Request,
        identity: Identity = Depends(require_scope(READ)),
    ) -> Response:
        """The stored original or annotated JPEG, when the record kept one."""
        if kind not in ("original", "annotated"):
            raise HTTPException(status_code=404, detail="kind must be 'original' or 'annotated'.")
        record = database.get_inspection(inspection_id, db_path=request.app.state.db_path)
        if record is None:
            raise HTTPException(status_code=404, detail=f"No inspection with id {inspection_id}.")
        payload = record.get(f"{kind}_jpeg")
        if not payload:
            raise HTTPException(
                status_code=404,
                detail=f"Inspection {inspection_id} did not keep its {kind} image (keep_image was false).",
            )
        return Response(content=payload, media_type="image/jpeg")

    @application.get("/api/v1/inspections/{inspection_id}/report", tags=["inspections"])
    def get_report(
        inspection_id: int,
        request: Request,
        identity: Identity = Depends(require_scope(READ)),
        format: str = Query("json", pattern="^(json|csv|pdf)$"),
    ) -> Response:
        """The same report the web application builds, in JSON, CSV or PDF."""
        record = database.get_inspection(inspection_id, db_path=request.app.state.db_path)
        if record is None:
            raise HTTPException(status_code=404, detail=f"No inspection with id {inspection_id}.")
        public = _public_record(record, request)
        reference = record.get("report_reference") or f"inspection-{inspection_id}"

        if format == "json":
            return Response(
                content=reports.build_json([public]),
                media_type="application/json",
                headers=_attachment(f"{reference}.json"),
            )
        if format == "csv":
            return Response(
                content=reports.build_csv([public]),
                media_type="text/csv",
                headers=_attachment(f"{reference}.csv"),
            )
        pdf = reports.build_pdf(public, record.get("annotated_jpeg"))
        return Response(content=pdf, media_type="application/pdf", headers=_attachment(f"{reference}.pdf"))

    @application.get("/api/v1/summary", tags=["analytics"])
    def summary(request: Request, identity: Identity = Depends(require_scope(READ))) -> dict:
        """The dashboard's aggregates, computed by the same SQL the dashboard uses."""
        return database.summary(db_path=request.app.state.db_path)

    @application.get("/api/v1/defects/open", tags=["analytics"])
    def open_defects(
        request: Request,
        identity: Identity = Depends(require_scope(READ)),
        limit: int = Query(50, ge=1, le=500),
        severity_level: str | None = Query(None, alias="severity"),
    ) -> list[dict]:
        """The open-defect register, oldest first."""
        return database.open_defects(limit=limit, severity=severity_level, db_path=request.app.state.db_path)

    @application.get("/api/v1/defects", tags=["defects"])
    def list_defects(
        request: Request,
        identity: Identity = Depends(require_scope(READ)),
        status: str | None = Query(
            None, description="New, Existing, Under Review, Potentially Repaired or Confirmed Repaired"
        ),
        class_code: str | None = Query(None),
        limit: int = Query(100, ge=1, le=500),
    ) -> list[dict]:
        """The defect register: one row per defect, not per location text."""
        rows = database.all_defects(status=status, limit=limit, db_path=request.app.state.db_path)
        if class_code:
            rows = [row for row in rows if row["class_code"] == class_code]
        return rows

    @application.get("/api/v1/defects/{defect_id}", tags=["defects"])
    def get_defect(
        defect_id: int,
        request: Request,
        identity: Identity = Depends(require_scope(READ)),
    ) -> dict:
        """One defect with every visit and its append-only status history."""
        defect = database.get_defect(defect_id, db_path=request.app.state.db_path)
        if defect is None:
            raise HTTPException(status_code=404, detail=f"No defect with id {defect_id}.")
        defect["visits"] = database.defect_visits(defect_id, db_path=request.app.state.db_path)
        defect["history"] = database.defect_history(defect_id, db_path=request.app.state.db_path)
        return defect

    @application.get("/api/v1/surveys", tags=["surveys"])
    def list_surveys(
        request: Request,
        identity: Identity = Depends(require_scope(READ)),
        limit: int = Query(50, ge=1, le=500),
    ) -> list[dict]:
        return database.list_surveys(limit=limit, db_path=request.app.state.db_path)

    @application.get("/api/v1/surveys/{survey_id}", tags=["surveys"])
    def get_survey(
        survey_id: int,
        request: Request,
        identity: Identity = Depends(require_scope(READ)),
    ) -> dict:
        survey = database.get_survey(survey_id, db_path=request.app.state.db_path)
        if survey is None:
            raise HTTPException(status_code=404, detail=f"No survey with id {survey_id}.")
        survey["inspections"] = database.survey_inspections(survey_id, db_path=request.app.state.db_path)
        survey["summary"] = database.survey_summary(survey_id, db_path=request.app.state.db_path)
        return survey

    return application

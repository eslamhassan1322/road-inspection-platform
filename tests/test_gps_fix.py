"""Tests for coordinates you can judge: EXIF accuracy and fix time, and the map filters.

The rule these protect: a coordinate is only as good as the accuracy recorded beside
it, and an accuracy that was never recorded is stored and shown as absent - never as
a comfortable default.

The EXIF tests write a real JPEG with a real GPS block and read it back, so the
parsing is tested against the same bytes a phone would produce rather than against a
handed-in dictionary.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from api.main import create_app
from api.settings import ApiKey, Settings
from app import database, geo, pipeline

READ_KEY = "gps-read-key-0123456789abcdef"
WRITE_KEY = "gps-write-key-0123456789abcdef"


def _photo_with_gps(path, include_time=True, include_accuracy=True, latitude=(30.0, 2.0, 44.0), ref="N"):
    """A real JPEG whose EXIF block carries a GPS fix, written by Pillow itself."""
    image = Image.new("RGB", (64, 48), (120, 120, 120))
    exif = Image.Exif()
    gps = {1: ref, 2: latitude, 3: "E", 4: (31.0, 14.0, 8.0)}
    if include_time:
        gps[7] = (1.0, 22.0, 33.0)
        gps[29] = "2026:12:13"
    if include_accuracy:
        gps[31] = 8.5
    exif[0x8825] = gps
    image.save(path, exif=exif)
    return path


# -- reading the photo's own fix ---------------------------------------------
def test_a_phone_photo_carries_coordinate_accuracy_and_fix_time(tmp_path):
    path = _photo_with_gps(tmp_path / "gps.jpg")
    with Image.open(path) as image:
        details = geo.exif_gps_details(image)

    assert details is not None
    assert details["latitude"] == pytest.approx(30 + 2 / 60 + 44 / 3600)
    assert details["longitude"] == pytest.approx(31 + 14 / 60 + 8 / 3600)
    assert details["accuracy_m"] == pytest.approx(8.5)
    assert details["fixed_at"] == "2026-12-13T01:22:33Z"
    assert details["source"] == "exif"


def test_a_southern_western_fix_keeps_its_sign(tmp_path):
    path = _photo_with_gps(tmp_path / "south.jpg", ref="S")
    with Image.open(path) as image:
        details = geo.exif_gps_details(image)
    assert details["latitude"] < 0


def test_a_photo_without_gps_has_no_coordinate(tmp_path):
    path = tmp_path / "plain.jpg"
    Image.new("RGB", (32, 32), (10, 10, 10)).save(path)
    with Image.open(path) as image:
        assert geo.exif_gps_details(image) is None
        assert geo.exif_coordinates(image) is None


def test_a_date_without_a_time_is_not_a_fix_time(tmp_path):
    path = _photo_with_gps(tmp_path / "no-time.jpg", include_time=False)
    with Image.open(path) as image:
        details = geo.exif_gps_details(image)
    assert details["latitude"] is not None
    assert details["fixed_at"] is None, "a date alone must not become midnight"


def test_a_camera_that_recorded_no_accuracy_leaves_it_empty(tmp_path):
    path = _photo_with_gps(tmp_path / "no-accuracy.jpg", include_accuracy=False)
    with Image.open(path) as image:
        details = geo.exif_gps_details(image)
    assert details["accuracy_m"] is None


def test_a_half_written_gps_block_is_refused():
    assert geo.coordinates_from_gps_ifd({}) is None
    assert geo.coordinates_from_gps_ifd({2: (30.0, 0.0, 0.0), 4: (31.0, 0.0, 0.0)}) is None  # no refs
    assert geo.accuracy_from_gps_ifd({}) is None
    assert geo.accuracy_from_gps_ifd({31: 0}) is None, "zero accuracy is not a usable accuracy"
    assert geo.fix_time_from_gps_ifd({29: "2026:12:13"}) is None
    assert geo.fix_time_from_gps_ifd({29: "not-a-date", 7: (1.0, 2.0, 3.0)}) is None


# -- judging an accuracy -----------------------------------------------------
@pytest.mark.parametrize(
    "accuracy,band",
    [(1.0, "precise"), (10.0, "precise"), (10.5, "good"), (50.0, "good"), (51.0, "coarse"),
     (200.0, "coarse"), (201.0, "poor"), (None, "not recorded"), (0, "not recorded")],
)
def test_accuracy_bands(accuracy, band):
    assert geo.accuracy_band(accuracy) == band


def test_a_fix_without_an_accuracy_says_so_in_words():
    text = geo.describe_fix(30.0444, 31.2357, None, "manual", None)
    assert "accuracy not recorded" in text
    assert "fix time not recorded" in text
    assert "typed by the inspector" in text


def test_a_judged_fix_names_its_accuracy_and_time():
    text = geo.describe_fix(30.0444, 31.2357, 8.5, "exif", "2026-12-13T01:22:33Z")
    assert "accuracy 8.5 m" in text
    assert "precise" in text
    assert "2026-12-13T01:22:33Z" in text


def test_no_coordinate_is_described_as_none():
    assert geo.describe_fix(None, None) == "No coordinate recorded."


# -- reading a coordinate someone pasted -------------------------------------
@pytest.mark.parametrize(
    "text",
    [
        "30.0444, 31.2357",
        "30.0444,31.2357",
        "  30.0444 , 31.2357  ",
        "30.0444 31.2357",
        "https://www.google.com/maps/@30.0444,31.2357,17z",
        "https://maps.google.com/?q=30.0444,31.2357",
        "https://maps.apple.com/?ll=30.0444,31.2357",
    ],
)
def test_a_pasted_coordinate_is_read(text):
    parsed = geo.parse_coordinate_text(text)
    assert parsed is not None
    assert parsed[0] == pytest.approx(30.0444)
    assert parsed[1] == pytest.approx(31.2357)


@pytest.mark.parametrize("text", ["", "Ring Road, Cairo", "30.0444", "91, 31.2", "abc, def"])
def test_what_is_not_a_coordinate_is_refused(text):
    assert geo.parse_coordinate_text(text) is None


# -- storing the fix ---------------------------------------------------------
class StubDetector:
    weights_path = None
    imgsz = 640

    def predict(self, image, frame_index=None, conf=None, iou=None):
        return []


def test_the_fix_is_stored_with_the_record(tmp_path):
    db_path = tmp_path / "fix.db"
    database.init_db(db_path)
    result = pipeline.run_inspection(
        Image.new("RGB", (120, 90), (90, 90, 90)),
        source_name="phone.jpg",
        location="Ring Road",
        keep_image=False,
        detector=StubDetector(),
        conf=0.25,
        iou=0.45,
        latitude=30.0444,
        longitude=31.2357,
        gps_source="device",
        gps_accuracy_m=6.5,
        gps_fixed_at="2026-12-13T01:00:00Z",
        db_path=db_path,
    )
    stored = database.get_inspection(result["inspection_id"], db_path=db_path)
    assert stored["gps_accuracy_m"] == pytest.approx(6.5)
    assert stored["gps_fixed_at"] == "2026-12-13T01:00:00Z"
    assert stored["gps_source"] == "device"


def test_a_record_without_a_judged_fix_stores_nulls_not_zeroes(tmp_path):
    db_path = tmp_path / "nofix.db"
    database.init_db(db_path)
    result = pipeline.run_inspection(
        Image.new("RGB", (120, 90), (90, 90, 90)),
        source_name="typed.jpg",
        location="",
        keep_image=False,
        detector=StubDetector(),
        conf=0.25,
        iou=0.45,
        latitude=30.0,
        longitude=31.0,
        gps_source="manual",
        db_path=db_path,
    )
    stored = database.get_inspection(result["inspection_id"], db_path=db_path)
    assert stored["gps_accuracy_m"] is None
    assert stored["gps_fixed_at"] is None


# -- the map filters ---------------------------------------------------------
def _save(db_path, **overrides) -> int:
    record = {
        "source_type": "image",
        "source_name": "photo.jpg",
        "location": "Somewhere",
        "severity_level": "Low",
        "severity_score": 10.0,
        "severity_reasons": [],
        "latitude": 30.0,
        "longitude": 31.0,
        "gps_source": "manual",
    }
    record.update(overrides)
    return database.save_inspection(record, [], db_path=db_path)


def test_geo_points_filters(tmp_path):
    db_path = tmp_path / "filters.db"
    database.init_db(db_path)
    _save(db_path, severity_level="High", severity_score=80.0, district="Maadi", created_at="2026-12-01T10:00:00+00:00")
    _save(db_path, severity_level="Low", district="Dokki", created_at="2026-12-10T10:00:00+00:00")
    _save(db_path, severity_level="Low", district="Maadi", created_at="2026-12-12T10:00:00+00:00", latitude=None, longitude=None)

    assert len(database.geo_points(db_path=db_path)) == 2
    assert [row["severity_level"] for row in database.geo_points(severity="High", db_path=db_path)] == ["High"]
    assert len(database.geo_points(district="Maadi", db_path=db_path)) == 1
    # Only the 10 December record is inside this window; the 1 December one is not.
    assert len(database.geo_points(since="2026-12-05T00:00:00+00:00", db_path=db_path)) == 1
    assert len(database.geo_points(until="2026-12-05T00:00:00+00:00", db_path=db_path)) == 1


def test_geo_points_can_filter_on_a_detected_class(tmp_path):
    db_path = tmp_path / "class.db"
    database.init_db(db_path)
    with_pothole = database.save_inspection(
        {
            "source_type": "image",
            "source_name": "pothole.jpg",
            "location": "",
            "severity_level": "Low",
            "severity_score": 5.0,
            "severity_reasons": [],
            "latitude": 30.0,
            "longitude": 31.0,
            "gps_source": "manual",
        },
        [{"class_code": "D40", "confidence": 0.7, "x1": 0, "y1": 0, "x2": 10, "y2": 10, "area_ratio": 0.01}],
        db_path=db_path,
    )
    database.save_inspection(
        {
            "source_type": "image",
            "source_name": "crack.jpg",
            "location": "",
            "severity_level": "Low",
            "severity_score": 5.0,
            "severity_reasons": [],
            "latitude": 30.1,
            "longitude": 31.1,
            "gps_source": "manual",
        },
        [{"class_code": "D00", "confidence": 0.6, "x1": 0, "y1": 0, "x2": 10, "y2": 10, "area_ratio": 0.01}],
        db_path=db_path,
    )
    assert [row["id"] for row in database.geo_points(class_code="D40", db_path=db_path)] == [with_pothole]


def test_geo_summary_counts_judged_and_unjudged_fixes(tmp_path):
    db_path = tmp_path / "summary.db"
    database.init_db(db_path)
    _save(db_path, gps_accuracy_m=5.0, gps_fixed_at="2026-12-13T01:00:00Z")
    _save(db_path, latitude=30.2, longitude=31.2)
    _save(db_path, latitude=None, longitude=None)
    summary = database.geo_summary(db_path=db_path)
    assert summary["total"] == 3
    assert summary["positioned"] == 2
    assert summary["missing"] == 1
    assert summary["with_accuracy"] == 1
    assert summary["without_accuracy"] == 1
    assert summary["with_fix_time"] == 1


# -- the API -----------------------------------------------------------------
def _client(tmp_path) -> TestClient:
    settings = Settings(
        keys=(
            ApiKey(label="viewer", secret=READ_KEY, scopes=frozenset({"read"})),
            ApiKey(label="inspector", secret=WRITE_KEY, scopes=frozenset({"read", "write"})),
        ),
        db_path=tmp_path / "api-fix.db",
        max_upload_mb=5,
    )
    return TestClient(create_app(settings))


def _image_bytes() -> bytes:
    import io

    buffer = io.BytesIO()
    Image.new("RGB", (160, 120), (80, 80, 80)).save(buffer, format="JPEG")
    return buffer.getvalue()


def _auth(secret: str) -> dict:
    return {"Authorization": f"Bearer {secret}"}


def test_api_records_the_accuracy_and_fix_time(tmp_path):
    with _client(tmp_path) as client:
        response = client.post(
            "/api/v1/analyze",
            headers=_auth(WRITE_KEY),
            data={
                "location": "Ring Road",
                "latitude": "30.0444",
                "longitude": "31.2357",
                "gps_source": "device",
                "gps_accuracy_m": "12.5",
                "gps_fixed_at": "2026-12-13T01:22:33Z",
            },
            files={"file": ("road.jpg", _image_bytes(), "image/jpeg")},
        )
        assert response.status_code == 201, response.text
        body = response.json()
        assert body["gps_accuracy_m"] == pytest.approx(12.5)
        assert body["gps_fixed_at"] == "2026-12-13T01:22:33Z"
        assert "accuracy 12.5 m" in body["fix"]
        assert "good" in body["fix"]


def test_api_leaves_them_empty_when_they_were_not_given(tmp_path):
    with _client(tmp_path) as client:
        body = client.post(
            "/api/v1/analyze",
            headers=_auth(WRITE_KEY),
            data={"latitude": "30.0444", "longitude": "31.2357", "gps_source": "manual"},
            files={"file": ("road.jpg", _image_bytes(), "image/jpeg")},
        ).json()
        assert body["gps_accuracy_m"] is None
        assert body["gps_fixed_at"] is None
        assert "accuracy not recorded" in body["fix"]


@pytest.mark.parametrize(
    "data",
    [
        {"latitude": "30.0", "longitude": "31.0", "gps_source": "manual", "gps_accuracy_m": "0"},
        {"latitude": "30.0", "longitude": "31.0", "gps_source": "manual", "gps_accuracy_m": "-5"},
        {"latitude": "30.0", "longitude": "31.0", "gps_source": "manual", "gps_fixed_at": "yesterday"},
    ],
)
def test_api_refuses_an_impossible_accuracy_or_time(tmp_path, data):
    with _client(tmp_path) as client:
        response = client.post(
            "/api/v1/analyze",
            headers=_auth(WRITE_KEY),
            data=data,
            files={"file": ("road.jpg", _image_bytes(), "image/jpeg")},
        )
        assert response.status_code == 422

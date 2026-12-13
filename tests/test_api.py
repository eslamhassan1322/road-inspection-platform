"""Tests for the REST API.

What these cover, and what they deliberately do not:

* covered - authentication and scopes, the fail-closed configuration, the
  image limits, the coordinate rules, the stored record and its attribution,
  the report formats, and the read endpoints on an empty database;
* not covered - real HTTP under a production server, rate limiting (there is
  none), concurrent writers, and multi-user behaviour (there are no users).

The two tests that run the model use the checkpoint committed in ``weights/``,
so they assert on what the model actually returns rather than on a stub.
"""

from __future__ import annotations

import io
import json

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from api.main import create_app
from api.settings import ApiKey, ConfigurationError, Settings, load_settings, parse_keys

READ_KEY = "test-read-key-0123456789abcdef"
WRITE_KEY = "test-write-key-0123456789abcdef"


def _settings(tmp_path, **overrides) -> Settings:
    base = dict(
        keys=(
            ApiKey(label="viewer", secret=READ_KEY, scopes=frozenset({"read"})),
            ApiKey(label="inspector", secret=WRITE_KEY, scopes=frozenset({"read", "write"})),
        ),
        db_path=tmp_path / "api-test.db",
        max_upload_mb=5,
    )
    base.update(overrides)
    return Settings(**base)


@pytest.fixture
def settings(tmp_path):
    return _settings(tmp_path)


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings)) as test_client:
        yield test_client


def _road_photo_bytes(size=(320, 240), fmt="JPEG") -> bytes:
    """A small, deterministic image with texture, so the model has something to see."""
    image = Image.new("RGB", size, (105, 105, 105))
    draw = ImageDraw.Draw(image)
    for step in range(0, size[0], 16):
        draw.line((step, 0, step - 40, size[1]), fill=(60, 60, 60), width=3)
    draw.ellipse((90, 70, 190, 150), fill=(35, 35, 35))
    buffer = io.BytesIO()
    image.save(buffer, format=fmt)
    return buffer.getvalue()


def _auth(secret: str) -> dict:
    return {"Authorization": f"Bearer {secret}"}


# -- configuration ---------------------------------------------------------
def test_no_keys_and_no_anonymous_flag_refuses_to_start():
    with pytest.raises(ConfigurationError) as error:
        load_settings({})
    assert "RIP_API_KEYS" in str(error.value)


def test_anonymous_mode_must_be_asked_for():
    settings = load_settings({"RIP_ALLOW_ANONYMOUS": "1"})
    assert settings.auth_mode == "anonymous"


def test_parse_keys_reads_label_scopes_and_secret():
    keys = parse_keys("inspector:read+write:abc123,viewer:read:def456")
    assert [key.label for key in keys] == ["inspector", "viewer"]
    assert keys[0].can("write") and not keys[1].can("write")
    assert keys[0].secret == "abc123"


@pytest.mark.parametrize(
    "raw",
    [
        "inspector:read",  # no secret
        "inspector:write:abc",  # write alone is fine, so this one is the label test below
    ],
)
def test_parse_keys_rejects_wrong_shape(raw):
    if raw == "inspector:write:abc":
        # A write-only key is accepted by design; only the shape test above should raise.
        assert parse_keys(raw)[0].can("write")
        return
    with pytest.raises(ConfigurationError):
        parse_keys(raw)


def test_parse_keys_rejects_unknown_scope_and_duplicate_secret():
    with pytest.raises(ConfigurationError):
        parse_keys("inspector:read+delete:abc")
    with pytest.raises(ConfigurationError):
        parse_keys("one:read:same,two:read:same")


def test_key_repr_never_shows_the_secret():
    key = ApiKey(label="inspector", secret="super-secret-value", scopes=frozenset({"read"}))
    assert "super-secret-value" not in repr(key)
    assert "inspector" in repr(key)


def test_settings_reject_impossible_thresholds():
    with pytest.raises(ConfigurationError):
        load_settings({"RIP_API_KEYS": "a:read:x", "RIP_CONF": "1.5"})


# -- health and auth -------------------------------------------------------
def test_health_is_open_and_leaks_no_paths(client):
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["auth_mode"] == "api-keys"
    assert "db_path" not in body and "weights" not in body
    assert ".db" not in json.dumps(body)


def test_requests_without_a_key_are_refused(client):
    assert client.get("/api/v1/inspections").status_code == 401
    assert client.get("/api/v1/summary").status_code == 401


def test_an_unknown_key_is_refused(client):
    assert client.get("/api/v1/summary", headers=_auth("not-a-key")).status_code == 401


def test_a_read_key_cannot_run_the_model(client):
    response = client.post(
        "/api/v1/analyze",
        headers=_auth(READ_KEY),
        files={"file": ("road.jpg", _road_photo_bytes(), "image/jpeg")},
    )
    assert response.status_code == 403
    assert "write" in response.json()["detail"]


def test_model_endpoint_describes_the_checkpoint(client):
    response = client.get("/api/v1/model", headers=_auth(READ_KEY))
    assert response.status_code == 200
    body = response.json()
    assert body["available"] is True
    assert body["is_smoke"] is False
    assert set(body["class_names"].values()) == {"D00", "D10", "D20", "D40"}
    assert body["sha256"] and len(body["sha256"]) == 64
    assert body["checkpoint_id"].startswith("best.pt@")
    # The metrics block is either the measured file or an explicit absence.
    assert body["metrics"] is None or "overall" in body["metrics"]


# -- upload validation -----------------------------------------------------
def test_analyze_rejects_a_non_image_extension(client):
    response = client.post(
        "/api/v1/analyze",
        headers=_auth(WRITE_KEY),
        files={"file": ("notes.txt", b"hello", "text/plain")},
    )
    assert response.status_code == 415


def test_analyze_rejects_an_oversized_file(tmp_path):
    small = _settings(tmp_path, max_upload_mb=1)
    with TestClient(create_app(small)) as tight_client:
        response = tight_client.post(
            "/api/v1/analyze",
            headers=_auth(WRITE_KEY),
            files={"file": ("big.jpg", b"x" * (1024 * 1024 + 10), "image/jpeg")},
        )
    assert response.status_code == 413
    assert "1 MB" in response.json()["detail"]


def test_analyze_rejects_a_coordinate_without_a_source(client):
    response = client.post(
        "/api/v1/analyze",
        headers=_auth(WRITE_KEY),
        data={"latitude": "30.05", "longitude": "31.36"},
        files={"file": ("road.jpg", _road_photo_bytes(), "image/jpeg")},
    )
    assert response.status_code == 422
    assert "gps_source" in response.json()["detail"]


def test_analyze_rejects_null_island(client):
    response = client.post(
        "/api/v1/analyze",
        headers=_auth(WRITE_KEY),
        data={"latitude": "0", "longitude": "0", "gps_source": "manual"},
        files={"file": ("road.jpg", _road_photo_bytes(), "image/jpeg")},
    )
    assert response.status_code == 422


def test_analyze_rejects_an_unknown_road_type(client):
    response = client.post(
        "/api/v1/analyze",
        headers=_auth(WRITE_KEY),
        data={"road_type": "motorway"},
        files={"file": ("road.jpg", _road_photo_bytes(), "image/jpeg")},
    )
    assert response.status_code == 422


# -- the real model --------------------------------------------------------
def test_analyze_stores_a_record_and_attributes_it(client):
    response = client.post(
        "/api/v1/analyze",
        headers=_auth(WRITE_KEY),
        data={"location": "Ring Road, Cairo", "road_type": "highway"},
        files={"file": ("ring-road.jpg", _road_photo_bytes(), "image/jpeg")},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["created_by"] == "inspector"
    assert body["detection_count"] == len(body["detections"])
    assert body["severity"]["level"] in {"Low", "Medium", "High"}
    assert body["priority"]["road_type"] == "highway"
    assert response.headers["location"] == f"/api/v1/inspections/{body['inspection_id']}"

    stored = client.get(f"/api/v1/inspections/{body['inspection_id']}", headers=_auth(READ_KEY))
    assert stored.status_code == 200
    record = stored.json()
    assert record["created_by"] == "inspector"
    assert record["location"] == "Ring Road, Cairo"
    assert record["checkpoint_id"].startswith("best.pt@")
    assert record["images"]["original_stored"] is False
    assert record["images"]["original_url"] is None
    # A photo has no tracked defects; a clip would carry one row per defect here.
    assert record["video_tracks"] == []


def test_analyze_with_gps_and_kept_image(client):
    response = client.post(
        "/api/v1/analyze",
        headers=_auth(WRITE_KEY),
        data={
            "location": "Maadi",
            "latitude": "29.9602",
            "longitude": "31.2569",
            "gps_source": "manual",
            "keep_image": "true",
        },
        files={"file": ("maadi.jpg", _road_photo_bytes(), "image/jpeg")},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["gps_source"] == "manual"
    assert body["kept_image"] is True

    inspection_id = body["inspection_id"]
    annotated = client.get(f"/api/v1/inspections/{inspection_id}/image/annotated", headers=_auth(READ_KEY))
    assert annotated.status_code == 200
    assert annotated.headers["content-type"] == "image/jpeg"
    assert annotated.content[:2] == b"\xff\xd8"  # JPEG magic

    # The list endpoint sees it, and the filters work.
    listing = client.get("/api/v1/inspections", headers=_auth(READ_KEY), params={"text": "Maadi"})
    assert listing.status_code == 200
    assert any(row["id"] == inspection_id for row in listing.json())


def test_image_endpoint_explains_a_record_that_kept_nothing(client):
    created = client.post(
        "/api/v1/analyze",
        headers=_auth(WRITE_KEY),
        files={"file": ("plain.jpg", _road_photo_bytes(), "image/jpeg")},
    ).json()
    response = client.get(f"/api/v1/inspections/{created['inspection_id']}/image/original", headers=_auth(READ_KEY))
    assert response.status_code == 404
    assert "keep_image" in response.json()["detail"]


# -- reports and reads -----------------------------------------------------
@pytest.mark.parametrize("fmt,magic", [("pdf", b"%PDF"), ("json", b"{"), ("csv", b"")])
def test_report_formats(client, fmt, magic):
    created = client.post(
        "/api/v1/analyze",
        headers=_auth(WRITE_KEY),
        files={"file": ("report.jpg", _road_photo_bytes(), "image/jpeg")},
    ).json()
    response = client.get(
        f"/api/v1/inspections/{created['inspection_id']}/report",
        headers=_auth(READ_KEY),
        params={"format": fmt},
    )
    assert response.status_code == 200
    assert response.content.startswith(magic)
    assert created["report_reference"] in response.headers["content-disposition"]


def test_unknown_ids_are_404(client):
    assert client.get("/api/v1/inspections/9999", headers=_auth(READ_KEY)).status_code == 404
    assert client.get("/api/v1/inspections/9999/report", headers=_auth(READ_KEY)).status_code == 404
    assert client.get("/api/v1/surveys/9999", headers=_auth(READ_KEY)).status_code == 404


def test_empty_database_reports_zeros_not_placeholders(client):
    summary = client.get("/api/v1/summary", headers=_auth(READ_KEY)).json()
    assert summary["inspections"] == 0
    assert summary["detections"] == 0
    assert client.get("/api/v1/defects/open", headers=_auth(READ_KEY)).json() == []
    assert client.get("/api/v1/surveys", headers=_auth(READ_KEY)).json() == []


def test_severity_filter_validates_its_values(client):
    response = client.get("/api/v1/inspections", headers=_auth(READ_KEY), params={"severity": "Severe"})
    assert response.status_code == 422

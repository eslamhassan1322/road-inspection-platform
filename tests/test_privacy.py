"""Tests for the privacy controls in ``app.privacy``.

The one claim that matters is "the road itself is not blurred". It is checked here the
only way it can be: by comparing every pixel outside the face boxes before and after, and
requiring them to be identical. A test that only checked "some pixels changed" would pass
on a filter that smeared the whole frame.

The rest of the file pins the two honest failure paths - a detector that is absent, and a
photo with no face - so neither can end up recorded as "blurred".
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest
from PIL import Image

from app import database, pipeline, privacy


def photo(width: int = 160, height: int = 120, seed: int = 5) -> Image.Image:
    """A deterministic image with texture, so a blur is visible as a change."""
    rng = np.random.default_rng(seed)
    return Image.fromarray(rng.integers(0, 256, (height, width, 3), dtype=np.uint8), mode="RGB")


# -- the property that matters ----------------------------------------------


def test_pixels_outside_the_region_are_identical_after_blurring():
    image = photo()
    regions = [(20, 15, 60, 55), (100, 40, 140, 100)]
    blurred = privacy.blur_regions(image, regions)

    before = np.array(image)
    after = np.array(blurred)
    inside = np.zeros(before.shape[:2], dtype=bool)
    for x1, y1, x2, y2 in regions:
        inside[y1:y2, x1:x2] = True

    assert np.array_equal(before[~inside], after[~inside]), "a pixel outside the boxes changed"
    assert not np.array_equal(before[inside], after[inside]), "the boxes were not blurred at all"


def test_blurring_removes_detail_inside_the_box():
    image = photo()
    region = (30, 30, 90, 90)
    blurred = np.array(privacy.blur_regions(image, [region]))
    original = np.array(image)

    def distinct_values(patch):
        return len({tuple(pixel) for row in patch for pixel in row})

    before = distinct_values(original[30:90, 30:90])
    after = distinct_values(blurred[30:90, 30:90])
    # Pixelation collapses a textured patch to a few flat blocks.
    assert after < before
    assert after <= privacy.BLUR_BLOCKS * privacy.BLUR_BLOCKS


def test_a_box_at_the_frame_edge_is_clipped_not_dropped():
    image = photo()
    x1, y1, x2, y2 = privacy.expand_box({"x1": -20, "y1": -20, "x2": 10, "y2": 10}, width=160, height=120)
    assert (x1, y1) == (0, 0)
    assert x2 > 0 and y2 > 0


def test_a_degenerate_box_is_skipped_rather_than_pasting_nothing():
    image = photo()
    blurred = privacy.blur_regions(image, [(10, 10, 11, 11), (40, 40, 40, 90)])
    assert np.array_equal(np.array(image), np.array(blurred))


# -- the detector's honest failure paths ------------------------------------


def test_the_committed_detector_is_available_and_its_threshold_is_the_measured_one():
    available, reason = privacy.face_detector_available()
    assert available, reason
    assert privacy.FACE_MODEL.is_file()
    assert privacy.FACE_SCORE_THRESHOLD == 0.85


def test_a_road_photo_with_no_face_is_reported_as_checked_and_left_untouched():
    """A blank road-like frame: nothing found, and the image comes back unchanged."""
    image = photo(seed=11)
    blurred, report = privacy.blur_faces(image)

    assert report["status"] == "no_face_found"
    assert report["blurred"] is False
    assert report["count"] == 0
    assert np.array_equal(np.array(image), np.array(blurred))


def test_an_absent_detector_says_so_instead_of_claiming_a_blur(monkeypatch):
    monkeypatch.setattr(privacy, "FACE_MODEL", privacy.REPO_ROOT / "app" / "models" / "not-here.onnx")

    available, reason = privacy.face_detector_available()
    assert available is False
    assert "not in this checkout" in reason

    image = photo()
    blurred, report = privacy.blur_faces(image)
    assert report["status"] == "unavailable"
    assert report["blurred"] is False
    assert np.array_equal(np.array(image), np.array(blurred))


def test_the_threshold_still_finds_a_real_face():
    """The three portraits the threshold sweep used, if they are present.

    They are not in the repository (no portrait belongs in this project), so the test
    skips rather than failing on a fresh clone. When the file is there, the face must be
    found at the threshold the module ships with - that is what stops a future change to
    0.85 from silently turning the feature off.
    """
    portrait = privacy.REPO_ROOT / "app" / "models" / "test-portrait.jpg"
    if not portrait.is_file():
        pytest.skip("no portrait available to test detection against")
    image = Image.open(portrait)
    report = privacy.detect_faces(image)
    assert report["status"] == "found"
    assert report["count"] >= 1


# -- the record keeps the outcome -------------------------------------------


def test_the_stored_record_says_what_happened_to_its_photo(tmp_path):
    db_path = tmp_path / "privacy.db"
    database.init_db(db_path)
    image = photo()

    class NoDetector:
        weights_path = None
        imgsz = 640

        def predict(self, image, frame_index=None, conf=0.25, iou=0.45):
            return []

    result = pipeline.run_inspection(
        image,
        "photo.jpg",
        "Ring Road",
        keep_image=True,
        detector=NoDetector(),
        conf=0.25,
        iou=0.45,
        blur_faces=True,
        db_path=db_path,
    )

    stored = database.get_inspection(result["inspection_id"], db_path=db_path)
    report = json.loads(stored["privacy_json"])
    assert report["status"] == "no_face_found"
    assert report["threshold"] == privacy.FACE_SCORE_THRESHOLD
    assert report["blurred"] is False


def test_a_record_made_without_blurring_carries_no_privacy_claim(tmp_path):
    db_path = tmp_path / "privacy.db"
    database.init_db(db_path)

    class NoDetector:
        weights_path = None
        imgsz = 640

        def predict(self, image, frame_index=None, conf=0.25, iou=0.45):
            return []

    result = pipeline.run_inspection(
        photo(),
        "photo.jpg",
        "Ring Road",
        keep_image=False,
        detector=NoDetector(),
        conf=0.25,
        iou=0.45,
        db_path=db_path,
    )
    stored = database.get_inspection(result["inspection_id"], db_path=db_path)
    assert stored["privacy_json"] is None


# -- retention ---------------------------------------------------------------


def _seed_record(db_path, *, created_at: str, with_image: bool) -> int:
    record = {
        "source_type": "image",
        "source_name": "photo.jpg",
        "location": "Ring Road",
        "created_at": created_at,
        "severity_level": "Low",
        "severity_score": 5.0,
        "severity_reasons": ["seeded"],
        "road_type": "local",
        "priority_score": 5.0,
    }
    return database.save_inspection(
        record,
        [{"class_code": "D00", "class_name": "D00", "confidence": 0.5, "x1": 0.1, "y1": 0.1, "x2": 0.2, "y2": 0.2, "area_ratio": 0.01}],
        db_path=db_path,
        original_jpeg=b"\xff\xd8fake" if with_image else None,
        annotated_jpeg=b"\xff\xd8fake" if with_image else None,
    )


def test_retention_deletes_old_photos_and_keeps_every_record(tmp_path):
    db_path = tmp_path / "retention.db"
    database.init_db(db_path)
    old = (datetime.now(timezone.utc) - timedelta(days=400)).isoformat(timespec="seconds")
    new = datetime.now(timezone.utc).isoformat(timespec="seconds")
    old_id = _seed_record(db_path, created_at=old, with_image=True)
    new_id = _seed_record(db_path, created_at=new, with_image=True)
    no_image_id = _seed_record(db_path, created_at=old, with_image=False)

    plan = privacy.plan_image_retention(days=90, db_path=db_path)
    assert plan["count"] == 1
    assert plan["photos"][0]["inspection_id"] == old_id

    result = privacy.apply_image_retention(days=90, db_path=db_path)
    assert result["deleted"] == 1

    # The photo is gone, the record is not.
    with database.connect(db_path) as connection:
        kept = {
            row["inspection_id"]: row["count"]
            for row in connection.execute(
                "SELECT inspection_id, COUNT(*) AS count FROM inspection_images GROUP BY inspection_id"
            ).fetchall()
        }
    assert kept.get(old_id, 0) == 0
    assert kept.get(new_id, 0) == 1
    assert database.get_inspection(old_id, db_path=db_path)["detection_count"] == 1
    assert database.get_inspection(no_image_id, db_path=db_path)["detection_count"] == 1


def test_retention_with_nothing_to_delete_changes_nothing(tmp_path):
    db_path = tmp_path / "retention.db"
    database.init_db(db_path)
    _seed_record(db_path, created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"), with_image=True)

    result = privacy.apply_image_retention(days=90, db_path=db_path)

    assert result["deleted"] == 0
    assert database.summary(db_path)["inspections"] == 1


def test_the_policy_states_the_numbers_the_code_uses():
    policy = privacy.retention_policy()

    assert policy["stored_photos_days"] == privacy.IMAGE_RETENTION_DAYS
    assert str(privacy.IMAGE_RETENTION_DAYS) in policy["stored_photos_rule"]
    # The two things this project does not do must be said, not left to be discovered.
    assert "not deleted automatically" in policy["stored_photos_rule"]
    assert "not implemented" in policy["plates"].lower()


def test_the_written_policy_exists_and_names_the_same_window():
    from app import privacy as module

    document = module.REPO_ROOT / "docs" / "PRIVACY.md"
    assert document.is_file(), "docs/PRIVACY.md is the written retention policy"
    text = document.read_text(encoding="utf-8")
    assert f"{privacy.IMAGE_RETENTION_DAYS} days" in text
    assert "licence plate" in text.lower()
    assert "0.85" in text


# -- what the retention rule can and cannot reach ---------------------------


def _store_photo(path, inspection_id, stored_at="2026-12-01T00:00:00+00:00"):
    with database.connect(path) as connection:
        connection.execute(
            "INSERT OR REPLACE INTO inspection_images (inspection_id, original_jpeg, annotated_jpeg, stored_at) "
            "VALUES (?, ?, ?, ?)",
            (inspection_id, b"original", b"annotated", stored_at),
        )


def _record(path, created_at="2026-12-01T00:00:00+00:00") -> int:
    return database.save_inspection(
        {
            "source_type": "image",
            "source_name": "photo.jpg",
            "location": "Ring Road",
            "severity_level": "Low",
            "severity_score": 10.0,
            "severity_reasons": ["one defect detected"],
            "created_at": created_at,
        },
        [],
        db_path=path,
    )


def test_deleting_a_record_deletes_its_photos_through_the_cascade(tmp_path):
    path = tmp_path / "db.db"
    database.init_db(path)
    inspection_id = _record(path)
    _store_photo(path, inspection_id)
    assert database.delete_inspection(inspection_id, db_path=path) is True
    with database.connect(path) as connection:
        left = connection.execute("SELECT COUNT(*) AS n FROM inspection_images").fetchone()["n"]
    assert left == 0


def test_the_retention_plan_finds_a_photo_whose_record_is_gone(tmp_path):
    path = tmp_path / "db.db"
    database.init_db(path)
    inspection_id = _record(path)
    _store_photo(path, inspection_id)
    # An orphan as an older build (or another tool with foreign keys off) could leave it: the
    # record goes and the photo does not, because nothing cascaded.
    with sqlite3.connect(path) as connection:
        connection.execute("DELETE FROM inspections WHERE id = ?", (inspection_id,))
    with database.connect(path) as connection:
        assert connection.execute("SELECT COUNT(*) AS n FROM inspection_images").fetchone()["n"] == 1
    plan = privacy.plan_image_retention(days=90, db_path=path)
    assert plan["count"] == 1 and plan["orphaned"] == 1
    assert plan["photos"][0]["reason"] == "the record it belonged to was deleted"
    applied = privacy.apply_image_retention(days=90, db_path=path)
    assert applied["deleted"] == 1
    with database.connect(path) as connection:
        assert connection.execute("SELECT COUNT(*) AS n FROM inspection_images").fetchone()["n"] == 0


def test_the_retention_plan_says_why_each_photo_is_due(tmp_path):
    path = tmp_path / "db.db"
    database.init_db(path)
    inspection_id = _record(path)
    _store_photo(path, inspection_id, stored_at="2020-01-01T00:00:00+00:00")
    plan = privacy.plan_image_retention(days=90, db_path=path)
    assert plan["aged"] == 1 and plan["orphaned"] == 0
    assert plan["photos"][0]["reason"] == "older than the window"


def test_retention_leaves_the_record_and_its_facts_alone(tmp_path):
    path = tmp_path / "db.db"
    database.init_db(path)
    inspection_id = _record(path)
    _store_photo(path, inspection_id, stored_at="2020-01-01T00:00:00+00:00")
    privacy.apply_image_retention(days=90, db_path=path)
    stored = database.get_inspection(inspection_id, db_path=path)
    assert stored is not None and stored["severity_level"] == "Low"


def test_the_policy_names_every_surface_a_photo_can_reach():
    """A retention claim is only worth what it covers, so the surfaces are listed in code too."""
    surfaces = privacy.retention_policy()["surfaces_reached"]
    assert set(surfaces) == {
        "live database",
        "second database file",
        "database copies",
        "sync bundle with images",
        "report PDF",
        "JSON export",
        "YOLO labelling export",
    }
    assert surfaces["JSON export"] == "carries no photos"
    assert surfaces["live database"].startswith("reached")
    assert surfaces["sync bundle with images"].startswith("not reached")

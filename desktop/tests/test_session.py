"""Storing a desktop session in the project's database.

These tests use a temporary SQLite file and the project's own ``app.database``
readers, which is the point: a desktop record has to be indistinguishable from a
browser record once it is stored.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

DESKTOP = Path(__file__).resolve().parent.parent
REPO_ROOT = DESKTOP.parent
for path in (str(REPO_ROOT), str(DESKTOP)):
    if path not in sys.path:
        sys.path.insert(0, path)

from app import database  # noqa: E402
from app.inference import Detection  # noqa: E402
from ripdesktop.config import DesktopConfig  # noqa: E402
from ripdesktop.session import SessionRecorder, open_survey, save_photo_inspection  # noqa: E402


@pytest.fixture()
def db_path(tmp_path):
    path = tmp_path / "inspections.db"
    database.init_db(path)
    return path


def detection(code="D40", confidence=0.9, box=(10, 10, 200, 160)) -> Detection:
    return Detection(
        class_code=code,
        class_name="Pothole",
        confidence=confidence,
        x1=box[0],
        y1=box[1],
        x2=box[2],
        y2=box[3],
        frame_index=7,
    )


def frame(width=640, height=480) -> np.ndarray:
    return np.full((height, width, 3), 100, dtype=np.uint8)


def make_config(db_path, **overrides) -> DesktopConfig:
    values = dict(db_path=str(db_path), location="Ring Road", road_type="highway", save_enabled=True)
    values.update(overrides)
    return DesktopConfig(**values)


def test_a_session_becomes_one_inspection_with_its_detections(db_path):
    config = make_config(db_path)
    recorder = SessionRecorder(config, "desktop/models/best.onnx", "webcam 0")
    recorder.add(frame(), 1, [])
    recorder.add(frame(), 2, [detection("D40", 0.91), detection("D00", 0.55, (5, 5, 60, 40))])
    recorder.add(frame(), 3, [detection("D40", 0.42)])

    inspection_id = recorder.save(force=True)
    assert inspection_id is not None

    record = database.get_inspection(inspection_id, db_path=db_path)
    assert record["source_type"] == "video"
    assert record["source_name"] == "webcam 0 [desktop]"
    assert record["detection_count"] == 2, "one row per class, not one per frame"
    assert {item["class_code"] for item in record["detections"]} == {"D40", "D00"}
    assert record["model_weights"] == "desktop/models/best.onnx"
    assert record["road_type"] == "highway"
    assert record["priority_score"] > record["severity_score"], "the highway multiplier must raise priority"


def test_the_session_severity_is_the_worst_frame(db_path):
    config = make_config(db_path)
    recorder = SessionRecorder(config, "m.onnx", "webcam 0")
    quiet = recorder.add(frame(), 1, [])
    loud = recorder.add(frame(), 2, [detection("D40", 0.95), detection("D20", 0.9, (300, 200, 600, 460))])
    assert loud.score > quiet.score

    inspection_id = recorder.save(force=True)
    record = database.get_inspection(inspection_id, db_path=db_path)
    assert record["severity_score"] == round(loud.score, 1)
    assert record["severity_level"] == loud.level


def test_an_empty_session_is_not_saved_unless_asked(db_path):
    config = make_config(db_path)
    recorder = SessionRecorder(config, "m.onnx", "webcam 0")
    recorder.add(frame(), 1, [])
    assert recorder.save() is None, "a session that found nothing should not be written on autosave"
    assert recorder.save(force=True) is not None, "an explicit save must still record 'nothing found'"
    assert database.summary(db_path=db_path)["inspections"] == 1


def test_the_model_is_named_in_the_record_and_smoke_is_marked(db_path):
    config = make_config(db_path)
    recorder = SessionRecorder(config, "desktop/models/smoke.onnx [SMOKE CHECKPOINT]", "webcam 0")
    recorder.add(frame(), 1, [detection()])
    inspection_id = recorder.save(force=True)
    record = database.get_inspection(inspection_id, db_path=db_path)
    assert "SMOKE" in record["model_weights"]


def test_saving_is_off_when_the_config_says_so(db_path):
    config = make_config(db_path, save_enabled=False)
    recorder = SessionRecorder(config, "m.onnx", "webcam 0")
    recorder.add(frame(), 1, [detection()])
    assert recorder.save(force=True) is None
    assert database.summary(db_path=db_path)["inspections"] == 0


def test_folder_mode_writes_one_record_per_photo_inside_a_survey(db_path):
    config = make_config(db_path)
    survey_id = open_survey(config, "photos (desktop folder run)", db_path=db_path)
    assert survey_id is not None

    for position, name in enumerate(["a.jpg", "b.jpg"], start=1):
        save_photo_inspection(
            config,
            "m.onnx",
            name,
            frame(),
            None,
            [detection()],
            survey_id=survey_id,
            survey_position=position,
            db_path=db_path,
        )

    summary = database.survey_summary(survey_id, db_path=db_path)
    assert summary["images"] == 2
    assert summary["per_class"][0]["class_code"] == "D40"
    inspections = database.survey_inspections(survey_id, db_path=db_path)
    assert [row["source_name"] for row in inspections] == ["a.jpg [desktop]", "b.jpg [desktop]"]
    assert all(row["severity_level"] for row in inspections)


def test_a_location_reaches_the_open_defect_register(db_path):
    config = make_config(db_path, location="El Sherouk Road")
    recorder = SessionRecorder(config, "m.onnx", "webcam 0")
    recorder.add(frame(), 1, [detection("D20")])
    recorder.save(force=True)
    defects = database.open_defects(db_path=db_path)
    assert [item["class_code"] for item in defects] == ["D20"]
    assert defects[0]["location_display"] == "El Sherouk Road"

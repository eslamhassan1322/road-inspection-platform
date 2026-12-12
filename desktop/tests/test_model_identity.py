"""Which model the desktop app loads, and the words it uses about it.

The rule these tests defend: a file that is not the trained checkpoint is never
labelled as one, whatever it is called, and the trained file is recognised by
its contents rather than by its name. A placeholder on screen in front of a
committee is the failure this is here to prevent.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pytest

DESKTOP = Path(__file__).resolve().parent.parent
REPO_ROOT = DESKTOP.parent
for path in (str(REPO_ROOT), str(DESKTOP)):
    if path not in sys.path:
        sys.path.insert(0, path)

from app.inference import ModelUnavailable  # noqa: E402
from ripdesktop import models  # noqa: E402
from ripdesktop.config import DesktopConfig  # noqa: E402
from ripdesktop.models import ModelChoice, find_model, sha256_of  # noqa: E402
from ripdesktop.overlay import HudState, draw_frame  # noqa: E402


def write_bytes(path: Path, payload: bytes) -> Path:
    path.write_bytes(payload)
    return path


@pytest.fixture()
def fake_checkpoint(tmp_path) -> Path:
    return write_bytes(tmp_path / "best.pt", b"not really a checkpoint" * 100)


def test_the_shipped_checkpoint_is_found_and_verified():
    if not models.TRAINED_WEIGHTS.is_file():
        pytest.skip("weights/best.pt is not in this checkout")
    choice = find_model()
    assert choice.path.resolve() == models.TRAINED_WEIGHTS.resolve()
    assert choice.kind == "pt"
    assert choice.trained, "the trained checkpoint must be recognised by its sha256"
    assert "TRAINED" in choice.tag
    assert choice.short_sha in choice.stored_reference()


def test_a_file_with_other_contents_is_not_the_trained_model(fake_checkpoint):
    choice = find_model(fake_checkpoint)
    assert not choice.trained
    assert choice.tag.startswith("NOT THE TRAINED MODEL")
    assert "NOT THE TRAINED MODEL" in choice.stored_reference()


def test_a_smoke_file_says_smoke_in_words(tmp_path):
    smoke = write_bytes(tmp_path / "smoke.onnx", b"wiring check")
    choice = find_model(smoke)
    assert choice.is_smoke
    assert choice.tag == "SMOKE CHECKPOINT - NOT A TRAINED MODEL"
    assert "SMOKE" in choice.stored_reference()


def test_a_matching_fingerprint_counts_as_trained(fake_checkpoint, monkeypatch):
    monkeypatch.setattr(models, "TRAINED_WEIGHTS_SHA256", sha256_of(fake_checkpoint))
    choice = find_model(fake_checkpoint)
    assert choice.trained
    assert "TRAINED MODEL" in choice.tag


def test_an_export_record_proves_where_an_onnx_came_from(tmp_path):
    onnx = write_bytes(tmp_path / "best.onnx", b"fake onnx bytes")
    (tmp_path / "best.onnx.json").write_text(
        json.dumps({"source": "weights/best.pt", "source_sha256": models.TRAINED_WEIGHTS_SHA256}),
        encoding="utf-8",
    )
    choice = models._describe(onnx)
    assert choice.trained, "an export whose record names the trained sha256 is the trained model"
    assert "ONNX export" in choice.tag


def test_an_export_of_another_checkpoint_is_not_the_trained_model(tmp_path):
    onnx = write_bytes(tmp_path / "best.onnx", b"fake onnx bytes")
    (tmp_path / "best.onnx.json").write_text(json.dumps({"source_sha256": "0" * 64}), encoding="utf-8")
    choice = models._describe(onnx)
    assert not choice.trained
    assert choice.tag.startswith("NOT THE TRAINED MODEL")


def test_an_onnx_without_a_record_is_reported_as_unverified(tmp_path):
    choice = models._describe(write_bytes(tmp_path / "best.onnx", b"fake onnx bytes"))
    assert not choice.trained
    assert "no export record" in choice.note


def test_an_explicit_path_wins_over_the_trained_checkpoint(tmp_path):
    other = write_bytes(tmp_path / "yolov8m.pt", b"a bigger model")
    choice = find_model(other)
    assert choice.path == other
    assert "chosen with --model" in choice.note


def test_a_missing_explicit_path_is_an_error(tmp_path):
    with pytest.raises(ModelUnavailable) as error:
        find_model(tmp_path / "absent.pt")
    assert "not found" in str(error.value)


def test_the_trained_checkpoint_is_preferred_over_an_onnx_export(tmp_path, monkeypatch):
    """The regression this fix is about: an ONNX file used to win over the .pt."""
    onnx = write_bytes(tmp_path / "best.onnx", b"stale export")
    monkeypatch.setattr(models, "onnx_candidates", lambda: [onnx])
    monkeypatch.setattr(models, "ultralytics_available", lambda: True)
    if not models.TRAINED_WEIGHTS.is_file():
        pytest.skip("weights/best.pt is not in this checkout")
    choice = find_model()
    assert choice.path.resolve() == models.TRAINED_WEIGHTS.resolve()


def test_without_pytorch_an_export_is_used_and_says_why(tmp_path, monkeypatch):
    onnx = write_bytes(tmp_path / "best.onnx", b"stale export")
    monkeypatch.setattr(models, "onnx_candidates", lambda: [onnx])
    monkeypatch.setattr(models, "ultralytics_available", lambda: False)
    if not models.TRAINED_WEIGHTS.is_file():
        pytest.skip("weights/best.pt is not in this checkout")
    choice = find_model()
    assert choice.path == onnx
    assert "PyTorch is not installed" in choice.note


class StubDetector:
    backend = "stub"
    size_note = "stub"
    imgsz = 640
    names = {0: "D40"}

    def predict_bgr(self, frame, frame_index=None, conf=None, iou=None):
        return []

    def close(self):
        return None


def hud_for(choice: ModelChoice) -> HudState:
    from ripdesktop.app import DesktopApp

    config = DesktopConfig(save_enabled=False, display_width=0)
    app = DesktopApp(config, StubDetector(), choice, quiet=True)
    return app._hud([], None, 0.25, 0.45)


def test_the_hud_names_the_model_and_its_check(tmp_path):
    trained = ModelChoice(
        path=Path("weights/best.pt"),
        kind="pt",
        is_smoke=False,
        trained=True,
        sha256=models.TRAINED_WEIGHTS_SHA256,
    )
    hud = hud_for(trained)
    labels = [label for label, _ in hud.lines]
    assert "MODEL" in labels and "CHECK" in labels
    check = dict(hud.lines)["CHECK"]
    assert "TRAINED" in check and trained.short_sha in check
    assert hud.alert is None and hud.warning is None


def test_the_hud_warns_about_a_file_that_is_not_the_trained_model():
    hud = hud_for(ModelChoice(path=Path("weights/other.pt"), kind="pt", is_smoke=False))
    assert hud.warning and "NOT THE TRAINED MODEL" in hud.warning
    assert hud.alert is None


def test_the_hud_alerts_on_a_smoke_checkpoint():
    hud = hud_for(ModelChoice(path=Path("desktop/models/smoke.onnx"), kind="onnx", is_smoke=True))
    assert hud.alert == "SMOKE CHECKPOINT - NOT A TRAINED MODEL"
    assert hud.warning is None


def test_the_warning_banner_is_drawn():
    frame = np.full((720, 1280, 3), 90, dtype=np.uint8)
    canvas = draw_frame(frame, [], HudState(warning="NOT THE TRAINED MODEL - fingerprint does not match"))
    band = canvas[-90:-50, :, :]
    assert band[:, :, 2].mean() > band[:, :, 0].mean(), "the warning banner must be visible on the frame"

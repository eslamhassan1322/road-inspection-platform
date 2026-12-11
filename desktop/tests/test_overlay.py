"""The drawing code, tested on a saved image instead of on a window.

A window cannot be inspected in a test run, but the frame that goes into it can:
these tests draw on a synthetic frame and check the pixels, which is the part
that can be wrong (boxes in the wrong place, an unreadable panel, a crash on an
empty frame).
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

DESKTOP = Path(__file__).resolve().parent.parent
REPO_ROOT = DESKTOP.parent
for path in (str(REPO_ROOT), str(DESKTOP)):
    if path not in sys.path:
        sys.path.insert(0, path)

from app.inference import Detection  # noqa: E402
from ripdesktop.overlay import HudState, draw_frame  # noqa: E402


def make_frame(width: int = 1280, height: int = 720) -> np.ndarray:
    frame = np.full((height, width, 3), 90, dtype=np.uint8)
    frame[::40, :, :] = 140  # a little texture so drawing is visible
    return frame


def make_detection(x1=400, y1=200, x2=700, y2=500, code="D40", confidence=0.87) -> Detection:
    return Detection(
        class_code=code,
        class_name="Pothole",
        confidence=confidence,
        x1=x1,
        y1=y1,
        x2=x2,
        y2=y2,
        frame_index=1,
    )


def test_draw_frame_keeps_the_frame_shape_and_type():
    frame = make_frame()
    canvas = draw_frame(frame, [make_detection()], HudState(lines=[("MODEL", "best.onnx")], keys="Q quit"))
    assert canvas.shape == frame.shape
    assert canvas.dtype == np.uint8


def test_draw_frame_does_not_modify_the_input_frame():
    frame = make_frame()
    original = frame.copy()
    draw_frame(frame, [make_detection()], HudState(lines=[("MODEL", "best.onnx")]))
    assert np.array_equal(frame, original), "the overlay must draw on a copy"


def test_box_is_drawn_where_the_detection_is():
    frame = make_frame()
    canvas = draw_frame(frame, [make_detection(400, 200, 700, 500)], HudState())
    assert not np.array_equal(canvas[200, 550], frame[200, 550]), "the top edge of the box should be drawn"
    # D40 is vermillion in the shared palette: RGB (213, 94, 0) -> BGR (0, 94, 213).
    assert tuple(int(v) for v in canvas[200, 550]) == (0, 94, 213)
    assert np.array_equal(canvas[650, 100], frame[650, 100]), "away from the box nothing changes"


def test_empty_detections_still_draws_the_hud():
    frame = make_frame()
    canvas = draw_frame(frame, [], HudState(lines=[("SEVERITY", "Low 0/100")], counts="nothing detected"))
    assert canvas.shape == frame.shape
    assert not np.array_equal(canvas, frame), "the status panel should still be drawn"


def test_alert_banner_is_visible_for_a_smoke_model():
    frame = make_frame()
    hud = HudState(alert="SMOKE CHECKPOINT - NOT A TRAINED MODEL")
    canvas = draw_frame(frame, [], hud)
    band = canvas[-90:-50, :, :]
    assert band[:, :, 2].mean() > band[:, :, 0].mean()


def test_help_card_draws_without_error():
    canvas = draw_frame(make_frame(), [make_detection()], HudState(lines=[("MODEL", "x")]), show_help=True)
    assert canvas.shape == (720, 1280, 3)


def test_small_frames_do_not_crash_and_can_be_scaled():
    small = make_frame(320, 240)
    canvas = draw_frame(small, [make_detection(40, 40, 120, 160)], HudState(lines=[("MODEL", "x")]), box_scale=3.0)
    assert canvas.shape == small.shape

"""Tests for the labelling page's box arithmetic.

The page itself needs a browser, but the part that decides where a box lands does
not, and that is the part that can be wrong in a way nobody notices until a model
is trained on nonsense.
"""

from app.labelling_page import _add_box


def test_add_box_stores_fractions_of_the_image():
    draft = []
    message = _add_box(draft, "D40", 60, 120, 200, 200, width=320, height=240)
    assert message.startswith("Added a D40 box")
    assert len(draft) == 1
    box = draft[0]
    assert box["cls"] == "D40"
    assert box["x1"] == 60 / 320
    assert box["y2"] == 200 / 240


def test_add_box_sorts_corners_dragged_backwards():
    draft = []
    _add_box(draft, "D00", 200, 200, 60, 120, width=320, height=240)
    box = draft[0]
    assert box["x1"] < box["x2"] and box["y1"] < box["y2"]


def test_add_box_clamps_to_the_photo():
    draft = []
    _add_box(draft, "D10", -50, -50, 999, 999, width=320, height=240)
    box = draft[0]
    assert (box["x1"], box["y1"], box["x2"], box["y2"]) == (0.0, 0.0, 1.0, 1.0)


def test_a_stray_click_is_refused_rather_than_saved():
    draft = []
    message = _add_box(draft, "D20", 100, 100, 102, 103, width=320, height=240)
    assert "too small" in message
    assert draft == []

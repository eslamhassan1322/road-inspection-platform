"""Draw the detections and the on-screen status, in a window, at video speed.

The web app draws with Pillow (``app.visualise``); a live 30 fps window cannot
afford a Pillow round trip per frame, so this module draws with OpenCV instead.
It keeps the same rules the web app follows, because they are accessibility
rules rather than styling:

* the colour-blind-safe palette from ``app.visualise`` is imported, not copied,
  so a class has one colour everywhere in the project;
* every box carries its class code, its plain-English name and its confidence as
  text, so the colour is never the only cue;
* labels sit on a dark plate with white text for contrast over bright asphalt;
* the model file in use and the measured frame rate are always on screen, and a
  checkpoint that is not a trained model says so in words, in red.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from app.visualise import CLASS_COLOURS, FALLBACK_COLOUR

# The palette in app.visualise is RGB; OpenCV works in BGR.
BGR_COLOURS = {code: (rgb[2], rgb[1], rgb[0]) for code, rgb in CLASS_COLOURS.items()}
BGR_FALLBACK = (FALLBACK_COLOUR[2], FALLBACK_COLOUR[1], FALLBACK_COLOUR[0])

WHITE = (255, 255, 255)
NEAR_BLACK = (18, 18, 18)
ALERT = (32, 32, 200)      # red banner for "this is not a trained model"
OK = (120, 210, 120)
MUTED = (190, 190, 190)
WARN = (60, 190, 250)


@dataclass
class HudState:
    """Everything the overlay prints, built by the application, not by the drawing code."""

    lines: list[tuple[str, str]] = field(default_factory=list)
    counts: str = ""
    alert: str | None = None      # red banner: a placeholder is running
    warning: str | None = None    # orange banner: a real file, but not the trained model
    message: str | None = None
    keys: str = ""
    paused: bool = False


def _scale_for(height: int) -> float:
    """Text size that stays readable from a thumbnail to 4K."""
    return max(0.32, min(1.35, height / 900.0))


def _plate(canvas: np.ndarray, x0: int, y0: int, x1: int, y1: int, strength: float = 0.72) -> None:
    """Darken a rectangle so white text stays readable over any photograph."""
    height, width = canvas.shape[:2]
    x0 = max(0, min(width, x0))
    x1 = max(0, min(width, x1))
    y0 = max(0, min(height, y0))
    y1 = max(0, min(height, y1))
    if x1 <= x0 or y1 <= y0:
        return
    canvas[y0:y1, x0:x1] = _darken(canvas[y0:y1, x0:x1], strength)


def _darken(region: np.ndarray, strength: float) -> np.ndarray:
    """Mix the region towards black by ``strength`` (0 keeps it, 1 blacks it out)."""
    import cv2

    return cv2.addWeighted(region, 1.0 - strength, np.zeros_like(region), strength, 0)


def _text(canvas: np.ndarray, text: str, x: int, y: int, scale: float, colour=WHITE, thickness: int | None = None) -> int:
    """Draw one line of text and return its width in pixels."""
    import cv2

    thickness = thickness or max(1, int(round(scale * 1.6)))
    font = cv2.FONT_HERSHEY_SIMPLEX
    cv2.putText(canvas, text, (x, y), font, scale, colour, thickness, cv2.LINE_AA)
    (width, _), _ = cv2.getTextSize(text, font, scale, thickness)
    return width


def draw_detections(canvas: np.ndarray, detections, scale: float, box_scale: float = 1.0) -> None:
    """Boxes with their label, in place.

    ``box_scale`` is for drawing on an enlarged copy of a small frame: the boxes
    are in the original frame's coordinates, so they have to grow with it.
    """
    import cv2

    line = max(2, int(round(scale * 3)))
    for detection in detections:
        colour = BGR_COLOURS.get(detection.class_code, BGR_FALLBACK)
        p1 = (int(detection.x1 * box_scale), int(detection.y1 * box_scale))
        p2 = (int(detection.x2 * box_scale), int(detection.y2 * box_scale))
        cv2.rectangle(canvas, p1, p2, WHITE, line + 2)
        cv2.rectangle(canvas, p1, p2, colour, line)

        label = f"{detection.class_code} {detection.class_name} {detection.confidence * 100:.0f}%"
        font_scale = scale * 0.62
        thickness = max(1, int(round(font_scale * 1.8)))
        (text_w, text_h), baseline = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, font_scale, thickness)
        pad = max(3, int(round(scale * 5)))

        label_x = max(0, min(p1[0], canvas.shape[1] - text_w - 2 * pad - 6))
        label_y = p1[1] - text_h - 2 * pad
        if label_y < 0:
            label_y = min(canvas.shape[0] - text_h - 2 * pad, p1[1])
        cv2.rectangle(
            canvas,
            (label_x, label_y),
            (label_x + text_w + 2 * pad + 6, label_y + text_h + 2 * pad),
            NEAR_BLACK,
            -1,
        )
        cv2.rectangle(canvas, (label_x, label_y), (label_x + pad, label_y + text_h + 2 * pad), colour, -1)
        cv2.putText(
            canvas,
            label,
            (label_x + pad + 4, label_y + text_h + pad - baseline // 2),
            cv2.FONT_HERSHEY_SIMPLEX,
            font_scale,
            WHITE,
            thickness,
            cv2.LINE_AA,
        )


def _banner(canvas: np.ndarray, text: str, scale: float, top: int, banner_height: int, colour, text_colour) -> None:
    """One full-width strip of words, outlined in the colour that sets its severity."""
    import cv2

    height, width = canvas.shape[:2]
    _plate(canvas, 0, top, width, top + banner_height, strength=0.82)
    cv2.rectangle(canvas, (0, top), (width, top + banner_height), colour, max(2, int(2 * scale)))
    text_scale = scale * 0.66
    (text_w, _), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, text_scale, 2)
    _text(
        canvas,
        text,
        max(10, (width - text_w) // 2),
        top + banner_height - int(round(12 * scale)),
        text_scale,
        text_colour,
        max(1, int(scale * 1.6)),
    )


def draw_frame(frame: np.ndarray, detections, hud: HudState, show_help: bool = False, box_scale: float = 1.0) -> np.ndarray:
    """Return a new frame with boxes, status panel and key hints drawn on it."""
    import cv2

    canvas = frame.copy()
    height, width = canvas.shape[:2]
    scale = _scale_for(height)

    draw_detections(canvas, detections, scale, box_scale=box_scale)

    # -- status panel, top left ------------------------------------------
    font_scale = scale * 0.62
    line_height = int(round(28 * scale))
    pad = int(round(14 * scale))
    label_width = int(round(96 * scale))
    rows = list(hud.lines)
    if hud.counts:
        rows.append(("FOUND", hud.counts))
    panel_height = pad * 2 + line_height * len(rows) + (line_height if hud.paused else 0)
    # The panel is only as wide as its longest line, measured with the font that
    # will actually draw it, so it does not cover half the road.
    thickness = max(1, int(round(font_scale * 1.6)))
    widest = 0
    for label, value in rows:
        (text_w, _), _ = cv2.getTextSize(value, cv2.FONT_HERSHEY_SIMPLEX, font_scale, thickness)
        widest = max(widest, label_width + text_w)
    panel_width = min(width - 2 * pad, pad * 2 + widest)
    _plate(canvas, pad, pad, pad + panel_width, pad + panel_height, strength=0.78)

    y = pad * 2 + int(round(6 * scale))
    for label, value in rows:
        colour = WHITE
        if label == "MODEL" and (hud.alert or hud.warning):
            colour = (120, 160, 255)
        if label == "CHECK" and (hud.alert or hud.warning):
            colour = (120, 160, 255)
        _text(canvas, label, pad * 2, y, font_scale, MUTED)
        _text(canvas, value, pad * 2 + label_width, y, font_scale, colour)
        y += line_height
    if hud.paused:
        _text(canvas, "PAUSED  (P to resume)", pad * 2, y, font_scale, WARN)

    # -- banners above the key hints -------------------------------------
    # Two levels, so a real file that is simply not the trained model is not
    # dressed up as a placeholder, and a placeholder is never dressed up as a
    # model: orange says "this is not the trained weights", red says "this is a
    # wiring check, not a model".
    banner_height = int(round(38 * scale))
    bottom = height - int(round(44 * scale))
    if hud.warning:
        top = bottom - banner_height
        _banner(canvas, hud.warning, scale, top, banner_height, WARN, (150, 200, 255))
        bottom = top
    if hud.alert:
        top = bottom - banner_height
        _banner(canvas, hud.alert, scale, top, banner_height, ALERT, (150, 200, 255))

    # -- key hints along the bottom --------------------------------------
    if hud.keys:
        bar_height = int(round(44 * scale))
        _plate(canvas, 0, height - bar_height, width, height, strength=0.80)
        _text(canvas, hud.keys, pad * 2, height - int(round(14 * scale)), scale * 0.58, WHITE)

    # -- centred message (end of video, errors) --------------------------
    if hud.message:
        message_scale = scale * 1.05
        (text_w, text_h), _ = cv2.getTextSize(hud.message, cv2.FONT_HERSHEY_SIMPLEX, message_scale, 2)
        box_w = min(width - 2 * pad, text_w + 4 * pad)
        box_h = text_h + 4 * pad
        x0 = (width - box_w) // 2
        y0 = (height - box_h) // 2
        _plate(canvas, x0, y0, x0 + box_w, y0 + box_h, strength=0.85)
        _text(
            canvas,
            hud.message,
            x0 + (box_w - text_w) // 2,
            y0 + box_h - 2 * pad,
            message_scale,
            WHITE,
        )

    if show_help:
        canvas = _draw_help(canvas, scale)

    return canvas


HELP_LINES = [
    ("C", "use the webcam"),
    ("V", "use a video file (cycles through desktop/samples/videos)"),
    ("F", "use a folder of photos"),
    ("N", "next photo (folder mode)"),
    ("S", "save this session to the inspection database"),
    ("P / space", "pause and resume"),
    ("R", "cycle the road type: local, arterial, highway"),
    ("L", "cycle through locations already used in the database"),
    ("1-9", "pick one of those locations directly"),
    ("I", "toggle storing the picture with the saved record"),
    ("H", "hide this help"),
    ("Q / Esc", "quit (an unsaved session is saved first)"),
]


def _draw_help(canvas: np.ndarray, scale: float) -> np.ndarray:
    """A translucent card listing the keys, and what this app does not claim."""
    import cv2

    height, width = canvas.shape[:2]
    font_scale = scale * 0.74
    line_height = int(round(30 * scale))
    lines = list(HELP_LINES) + [
        ("", ""),
        ("", "No accuracy figure is shown: none has been measured for this model."),
        ("", "Severity is a documented rule, not a trained classifier (app/severity.py)."),
        ("", "Everything runs on this machine: no network connection is used."),
    ]
    box_w = min(width - 40, int(round(860 * scale)))
    box_h = line_height * len(lines) + int(round(60 * scale))
    x0 = (width - box_w) // 2
    y0 = max(20, (height - box_h) // 2)
    _plate(canvas, x0, y0, x0 + box_w, y0 + box_h, strength=0.92)
    cv2.rectangle(canvas, (x0, y0), (x0 + box_w, y0 + box_h), (90, 90, 90), 1)
    y = y0 + line_height + int(round(10 * scale))
    for key, description in lines:
        if key:
            _text(canvas, key, x0 + int(20 * scale), y, font_scale, WARN)
            _text(canvas, description, x0 + int(150 * scale), y, font_scale, WHITE)
        elif description:
            _text(canvas, description, x0 + int(20 * scale), y, font_scale, (235, 235, 235))
        y += line_height
    return canvas

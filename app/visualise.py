"""Draw detections on an image, and describe them in words.

Accessibility is a stated requirement of the project, so it shapes this module:

* **No meaning carried by colour alone.** Every box carries its class code and
  confidence as text, and the app always shows the same information again as a
  table. The colour is a second cue for people who can use it, never the only
  one.
* **Contrast.** The palette is the Okabe-Ito set, which is designed to stay
  distinguishable for the common forms of colour blindness, and every label is
  white text on a near-black plate (about 15:1 contrast) rather than coloured
  text on a photo.
* **Alt text.** ``describe_image`` writes a sentence a screen reader can read
  that carries the same information as the picture, and it is generated from the
  detections, so it cannot drift from what is drawn.
"""

from __future__ import annotations

from PIL import Image, ImageDraw, ImageFont

from app.inference import class_description

# Okabe-Ito colour-blind safe palette, one colour per damage class. The order
# matches data/rdd_classes.py: D00, D10, D20, D40.
CLASS_COLOURS = {
    "D00": (0, 114, 178),     # blue
    "D10": (230, 159, 0),     # orange
    "D20": (0, 158, 115),     # bluish green
    "D40": (213, 94, 0),      # vermillion
}
FALLBACK_COLOUR = (204, 121, 167)  # reddish purple, for a class we do not know

# Label plate: near-black background, white text. Chosen for contrast, not style.
LABEL_BACKGROUND = (20, 20, 20)
LABEL_TEXT = (255, 255, 255)


def _font(size: int):
    """A font that exists everywhere, at roughly the right size.

    ``ImageFont.load_default()`` is always available; the truetype attempt gives
    a cleaner label on machines that ship DejaVu. A missing font must never stop
    a detection being drawn.
    """
    try:
        return ImageFont.truetype("DejaVuSans-Bold.ttf", size)
    except Exception:  # noqa: BLE001
        return ImageFont.load_default()


def _field(detection, name: str):
    """Read one field from a Detection object or from a stored detection dict.

    The detector hands over Detection objects; a stored record hands over the dicts the database
    keeps. Both carry the same fields, and the result view draws from the stored ones, so the
    drawing code has to accept both rather than assume an attribute.
    """
    if isinstance(detection, dict):
        return detection[name]
    return getattr(detection, name)


def draw_detections(image: Image.Image, detections, line_width: int | None = None) -> Image.Image:
    """Return a copy of ``image`` with every detection drawn on it.

    The line width and font scale with the image size, because a 4000 px phone
    photo with a 2 px box is invisible and a 200 px thumbnail with a 6 px box is
    a mess.
    """
    annotated = image.convert("RGB").copy()
    if not detections:
        return annotated

    draw = ImageDraw.Draw(annotated)
    shortest_side = min(annotated.size)
    if line_width is None:
        line_width = max(2, round(shortest_side / 220))
    font_size = max(12, round(shortest_side / 34))
    font = _font(font_size)

    for detection in detections:
        colour = CLASS_COLOURS.get(_field(detection, "class_code"), FALLBACK_COLOUR)
        box = [
            _field(detection, "x1"),
            _field(detection, "y1"),
            _field(detection, "x2"),
            _field(detection, "y2"),
        ]

        # A white outline under the coloured line keeps the box visible on both
        # dark asphalt and a bright sky.
        draw.rectangle(box, outline=(255, 255, 255), width=line_width + 2)
        draw.rectangle(box, outline=colour, width=line_width)

        # Label text: class code, plain-English name, confidence as a percentage.
        label = (
            f'{_field(detection, "class_code")} {_field(detection, "class_name")} '
            f'{_field(detection, "confidence") * 100:.0f}%'
        )
        text_box = draw.textbbox((0, 0), label, font=font)
        text_width = text_box[2] - text_box[0]
        text_height = text_box[3] - text_box[1]
        padding = max(3, font_size // 4)

        # Keep the label inside the image: above the box normally, below it when
        # the box is against the top edge.
        label_y = _field(detection, "y1") - text_height - 2 * padding
        if label_y < 0:
            label_y = min(annotated.size[1] - text_height - 2 * padding, _field(detection, "y1"))
        label_x = max(0, min(_field(detection, "x1"), annotated.size[0] - text_width - 2 * padding))

        draw.rectangle(
            [label_x, label_y, label_x + text_width + 2 * padding, label_y + text_height + 2 * padding],
            fill=LABEL_BACKGROUND,
        )
        # A short colour bar inside the label keeps the class association
        # visible for people who can use colour, without carrying the meaning.
        draw.rectangle(
            [label_x, label_y, label_x + padding, label_y + text_height + 2 * padding],
            fill=colour,
        )
        draw.text((label_x + padding + 2, label_y + padding - text_box[1]), label, fill=LABEL_TEXT, font=font)

    return annotated


def describe_image(detections, image_width: int, image_height: int) -> str:
    """Write the picture as a sentence, for a screen reader or a text report.

    This is the image's alt text. It is built from the detections, so it always
    matches the drawn boxes and the table below them.
    """
    if not detections:
        return (
            f"Road image, {image_width} by {image_height} pixels. "
            "No damage was detected above the confidence threshold."
        )

    counts: dict[str, int] = {}
    for detection in detections:
        code = _field(detection, "class_code")
        counts[code] = counts.get(code, 0) + 1

    parts = []
    for code, count in sorted(counts.items()):
        name = next(
            (_field(item, "class_name") for item in detections if _field(item, "class_code") == code),
            code,
        )
        parts.append(f"{count} {name} ({code})")

    highest = max(detections, key=lambda item: _field(item, "confidence"))
    return (
        f"Road image, {image_width} by {image_height} pixels, with {len(detections)} detection(s): "
        + ", ".join(parts)
        + f". The most confident detection is {_field(highest, 'class_name')} "
        f"at {_field(highest, 'confidence') * 100:.0f} percent."
    )


def legend_rows(detections) -> list[dict]:
    """Counts per class, for the text legend under the image.

    Returned in the class order used everywhere else, so the same table looks
    the same on every page.
    """
    counts: dict[str, dict] = {}
    for detection in detections:
        entry = counts.setdefault(
            detection.class_code,
            {
                "class_code": detection.class_code,
                "class_name": class_description(detection.class_code),
                "count": 0,
                "best_confidence": 0.0,
                "colour": CLASS_COLOURS.get(detection.class_code, FALLBACK_COLOUR),
            },
        )
        entry["count"] += 1
        entry["best_confidence"] = max(entry["best_confidence"], detection.confidence)

    return sorted(counts.values(), key=lambda item: item["class_code"])


def legend_rows_from_dicts(detections: list[dict]) -> list[dict]:
    """Counts per class from plain dictionaries, as stored in the database.

    The history page reads detections back from SQLite rather than from model
    objects, so it needs the same legend from dicts. Keeping it here means a
    live result and a stored record are summarised the same way.
    """
    counts: dict[str, dict] = {}
    for detection in detections:
        code = detection["class_code"]
        entry = counts.setdefault(
            code,
            {
                "class_code": code,
                "class_name": class_description(code),
                "count": 0,
                "best_confidence": 0.0,
                "colour": CLASS_COLOURS.get(code, FALLBACK_COLOUR),
            },
        )
        entry["count"] += 1
        entry["best_confidence"] = max(entry["best_confidence"], float(detection["confidence"]))
    return sorted(counts.values(), key=lambda item: item["class_code"])

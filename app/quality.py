"""Image quality checks, run before the model sees the photo.

Why this exists: a detector handed a blurred, dark or tiny photo does not fail
loudly - it returns confident nonsense, and that nonsense is then stored as a record
with a severity score. This module looks at the pixels first and says plainly when a
photo is unsuitable, so the person can retake it instead of trusting a bad result.

What it measures, and why these four things:

* **Sharpness.** The variance of the Laplacian: a sharp photo has strong edges, so
  the second derivative has high variance. A blurred photo has almost none. It is the
  standard cheap blur detector and it needs no model.
* **Brightness.** Mean luminance. A night photo or one taken into the sun both hide
  defects.
* **Glare.** The fraction of pixels that are effectively saturated. A small bright
  patch is a wet road; a quarter of the frame at 250+ is glare.
* **Resolution.** The shorter side. A crack four pixels wide cannot be seen at any
  confidence threshold, so a photo below the floor is flagged even if it is sharp.

**The thresholds below are this project's own**, chosen from the RDD2022 images and
the Egyptian photos in this repository, and they are printed in the interface rather
than hidden. They are advisory: the analysis still runs, because a person may know
that the only photo of a dangerous pothole is a blurry one, and refusing to record it
would be worse than warning.
"""

from __future__ import annotations

import numpy as np
from PIL import Image

MIN_SHARPNESS = 60.0        # variance of the Laplacian
MIN_BRIGHTNESS = 45.0       # mean luminance, 0-255
MAX_BRIGHTNESS = 210.0      # mean luminance, 0-255
MAX_GLARE_FRACTION = 0.25   # share of pixels at 250 or above
MIN_SHORT_SIDE = 480        # pixels on the shorter side

PROBLEM_TEXT = {
    "blur": "The photo looks blurred or out of focus. Cracks will be missed.",
    "dark": "The photo is too dark to judge the surface.",
    "bright": "The photo is overexposed: the surface detail is washed out.",
    "glare": "A large part of the frame is blown out to white, which usually means glare.",
    "small": "The photo is small: fine cracks may be only a few pixels wide.",
}


def _laplacian_variance(gray: np.ndarray) -> float:
    """Variance of the 4-neighbour Laplacian, computed with array slicing.

    Implemented here rather than pulled from OpenCV so the check runs with the
    dependencies the rest of the application already needs.
    """
    if gray.shape[0] < 3 or gray.shape[1] < 3:
        return 0.0
    centre = gray[1:-1, 1:-1]
    laplacian = gray[:-2, 1:-1] + gray[2:, 1:-1] + gray[1:-1, :-2] + gray[1:-1, 2:] - 4.0 * centre
    return float(laplacian.var())


def assess(image: Image.Image) -> dict:
    """Measure the photo and return the metrics, the problems and a verdict.

    The result is a plain dict with named numbers: it is shown on the page and stored
    with the record, so it has to be readable without this module.
    """
    rgb = image.convert("RGB")
    array = np.asarray(rgb, dtype=np.float32)
    gray = array.mean(axis=2)

    metrics = {
        "width": int(rgb.width),
        "height": int(rgb.height),
        "short_side": int(min(rgb.width, rgb.height)),
        "sharpness": round(_laplacian_variance(gray), 1),
        "brightness": round(float(gray.mean()), 1),
        "contrast": round(float(gray.std()), 1),
        "glare_fraction": round(float((gray >= 250).mean()), 4),
    }

    problems = []
    if metrics["sharpness"] < MIN_SHARPNESS:
        problems.append("blur")
    if metrics["brightness"] < MIN_BRIGHTNESS:
        problems.append("dark")
    if metrics["brightness"] > MAX_BRIGHTNESS:
        problems.append("bright")
    if metrics["glare_fraction"] > MAX_GLARE_FRACTION:
        problems.append("glare")
    if metrics["short_side"] < MIN_SHORT_SIDE:
        problems.append("small")

    return {
        "ok": not problems,
        "problems": problems,
        "messages": [PROBLEM_TEXT[code] for code in problems],
        "metrics": metrics,
        "thresholds": {
            "min_sharpness": MIN_SHARPNESS,
            "min_brightness": MIN_BRIGHTNESS,
            "max_brightness": MAX_BRIGHTNESS,
            "max_glare_fraction": MAX_GLARE_FRACTION,
            "min_short_side": MIN_SHORT_SIDE,
        },
    }


def summary_line(report: dict) -> str:
    """One line for a table or a record: the verdict and the numbers behind it."""
    metrics = report["metrics"]
    verdict = "usable" if report["ok"] else "flagged: " + ", ".join(report["problems"])
    return (
        f"{verdict} (sharpness {metrics['sharpness']}, brightness {metrics['brightness']}, "
        f"glare {metrics['glare_fraction']:.0%}, {metrics['width']}x{metrics['height']})"
    )

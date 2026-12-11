"""Tests for the image quality check.

The point of the check is to catch a photo the model would silently fail on, so the
tests use a sharp synthetic image and degraded copies of it: blurred, darkened and
downscaled. A check that passes all four would be useless.
"""

from PIL import Image, ImageFilter

from app import quality


def _sharp() -> Image.Image:
    """A high-contrast pattern: strong edges, so the Laplacian variance is high."""
    image = Image.new("RGB", (640, 480), (120, 120, 120))
    pixels = image.load()
    for x in range(0, 640, 8):
        for y in range(480):
            pixels[x, y] = (240, 240, 240)
    return image


def test_a_sharp_photo_passes():
    report = quality.assess(_sharp())
    assert report["ok"], report["problems"]
    assert report["metrics"]["sharpness"] >= quality.MIN_SHARPNESS


def test_a_blurred_photo_is_flagged():
    report = quality.assess(_sharp().filter(ImageFilter.GaussianBlur(6)))
    assert "blur" in report["problems"]
    assert not report["ok"]


def test_a_dark_photo_is_flagged():
    dark = Image.eval(_sharp(), lambda value: int(value * 0.1))
    report = quality.assess(dark)
    assert "dark" in report["problems"]


def test_a_small_photo_is_flagged():
    report = quality.assess(_sharp().resize((320, 240)))
    assert "small" in report["problems"]


def test_a_washed_out_photo_is_flagged_for_glare():
    glare = Image.new("RGB", (640, 480), (255, 255, 255))
    report = quality.assess(glare)
    assert "glare" in report["problems"]
    assert "bright" in report["problems"]


def test_the_report_carries_its_thresholds_so_the_warning_can_be_checked():
    report = quality.assess(_sharp())
    assert report["thresholds"]["min_sharpness"] == quality.MIN_SHARPNESS
    assert "sharpness" in quality.summary_line(report)

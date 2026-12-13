"""Tests for the build-time duplicate guard in the Egyptian export.

The export shipped once with two frames of one video that looked identical to a coarse
hash. They turned out to be different pictures, so nothing is dropped on a hash alone:
``drop_identical_frames`` requires the 32x32 correlation as well, which is the same rule
``data/quality_gate.py`` applies when it checks the finished export.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from data.prepare_egyptian_yolo import drop_identical_frames  # noqa: E402


def scene(seed: int, size=(160, 160)) -> np.ndarray:
    rng = np.random.default_rng(seed)
    blocks = rng.integers(20, 235, (12, 12, 3), dtype=np.uint8)
    return np.asarray(Image.fromarray(blocks).resize(size, Image.NEAREST))


def save(path: Path, array, quality: int = 92) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(array).save(path, quality=quality)
    return path


def test_a_re_encoded_copy_is_dropped(tmp_path):
    array = scene(1)
    first = {"path": save(tmp_path / "a.jpg", array, 95), "video": "V", "frame": 1}
    copy = {"path": save(tmp_path / "b.jpg", array, 60), "video": "V", "frame": 2}
    kept, dropped = drop_identical_frames([first, copy])
    assert kept == [first]
    assert len(dropped) == 1
    assert dropped[0][0] is copy
    assert dropped[0][1] is first


def test_a_different_frame_is_kept(tmp_path):
    first = {"path": save(tmp_path / "a.jpg", scene(1)), "video": "V", "frame": 1}
    second = {"path": save(tmp_path / "b.jpg", scene(2)), "video": "V", "frame": 2}
    kept, dropped = drop_identical_frames([first, second])
    assert kept == [first, second]
    assert dropped == []


def test_nothing_is_dropped_from_a_list_of_one(tmp_path):
    only = {"path": save(tmp_path / "a.jpg", scene(3)), "video": "V", "frame": 1}
    kept, dropped = drop_identical_frames([only])
    assert kept == [only]
    assert dropped == []

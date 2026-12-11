"""Tests for the honest-failure behaviour of the inference layer."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.inference import DamageDetector, ModelUnavailable, find_weights  # noqa: E402


def test_missing_weights_reports_unavailable_with_a_reason(tmp_path):
    detector = DamageDetector(weights_path=tmp_path / "does-not-exist.pt")
    status = detector.status()
    assert status["available"] is False
    assert status["weights_path"] is None
    assert "weights" in status["reason"].lower()


def test_predict_raises_instead_of_inventing_a_result(tmp_path):
    detector = DamageDetector(weights_path=tmp_path / "does-not-exist.pt")
    with pytest.raises(ModelUnavailable):
        detector.predict(None)


def test_find_weights_returns_none_when_there_is_nothing():
    assert find_weights("/definitely/not/here.pt") is None

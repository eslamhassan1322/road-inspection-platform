"""The shared test vectors, run against the implementations this repository contains.

The specification asks for one file of detection inputs with expected outputs, run across the
web application, the Windows application and the Android application, so the three cannot
drift apart. This is that file's test.

What it does, and what it deliberately does not:

* It runs every vector through ``app/severity.py`` and ``app/rci.py`` - the code the web
  application uses - and requires an exact match on every field.
* It checks that the Windows application **imports** that same code rather than copying it,
  which is what makes web and desktop agree by construction rather than by luck.
* It parses the Android application's Java constants and level thresholds and requires them
  to equal the Python ones. Android re-implements the rule by hand, so the constants are the
  thing that can drift, and a changed constant here fails this test.
* It does **not** execute the Java. There is no Android test runner in this repository and no
  device, so the claim made here is "the constants and thresholds are identical", not "the
  phone produces these numbers". That gap is named in ``docs/ANDROID_CONSISTENCY.md``.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from app import rci, severity
from app.inference import Detection

REPO_ROOT = Path(__file__).resolve().parent.parent
VECTORS = json.loads((REPO_ROOT / "configs" / "shared_vectors.json").read_text(encoding="utf-8"))
ANDROID_SEVERITY = REPO_ROOT / "android" / "src" / "com" / "eslamhassan" / "roadinspection" / "Severity.java"


def run_vector(case: dict) -> dict:
    detections = [
        Detection(
            class_code=item["class_code"],
            class_name=item["class_code"],
            confidence=item["confidence"],
            x1=item["x1"],
            y1=item["y1"],
            x2=item["x2"],
            y2=item["y2"],
        )
        for item in case["detections"]
    ]
    assessment = severity.assess(detections, case["width"], case["height"])
    counts: dict[str, int] = {}
    for item in case["detections"]:
        counts[item["class_code"]] = counts.get(item["class_code"], 0) + 1
    frame = rci.frame_score(
        {
            "class_counts": counts,
            "area_share": assessment.area_ratio,
            "severity_score": assessment.score,
            "created_at": "2026-12-13T09:00:00+00:00",
        }
    )
    highest = max((item["confidence"] for item in case["detections"]), default=0.0)
    band = next(name for floor, name, _ in severity.CONFIDENCE_BANDS if highest >= floor)
    return {
        "severity_score": round(assessment.score, 4),
        "severity_level": assessment.level,
        "area_ratio": round(assessment.area_ratio, 6),
        "priority": {road: severity.priority(assessment.score, road)["priority_score"] for road in ("local", "arterial", "highway")},
        "highest_confidence_band": band,
        "rci_frame_score": None if frame is None else frame["score"],
        "rci_frame_band": None if frame is None else frame["band"],
    }


def test_the_vector_file_is_what_it_claims_to_be():
    assert VECTORS["vectors"], "the file must carry at least one vector"
    for case in VECTORS["vectors"]:
        assert case["name"]
        assert set(case["expected"]) == {
            "severity_score",
            "severity_level",
            "area_ratio",
            "priority",
            "highest_confidence_band",
            "rci_frame_score",
            "rci_frame_band",
        }


@pytest.mark.parametrize("case", VECTORS["vectors"], ids=[case["name"] for case in VECTORS["vectors"]])
def test_the_web_implementation_reproduces_every_vector(case):
    assert run_vector(case) == case["expected"]


def test_the_desktop_application_imports_the_same_rules_instead_of_copying_them():
    """Web and Windows cannot disagree if there is only one implementation."""
    for relative in ("desktop/ripdesktop/app.py", "desktop/ripdesktop/session.py"):
        source = (REPO_ROOT / relative).read_text(encoding="utf-8")
        assert "from app.severity import" in source, f"{relative} does not import the shared severity rule"


# -- the Android port -------------------------------------------------------

def java_constants() -> dict[str, float]:
    source = ANDROID_SEVERITY.read_text(encoding="utf-8")
    found = {}
    for name, value in re.findall(r"static final double (\w+) = ([0-9.]+);", source):
        found[name] = float(value)
    return found


def java_level_thresholds() -> list[float]:
    source = ANDROID_SEVERITY.read_text(encoding="utf-8")
    body = source.split("levelFor(", 1)[1].split("}", 1)[0]
    return [float(value) for value in re.findall(r"score >= ([0-9.]+)", body)]


def java_class_risk() -> dict[str, float]:
    source = ANDROID_SEVERITY.read_text(encoding="utf-8")
    body = source.split("classRisk(", 1)[1].split("}", 1)[0]
    return {code: float(value) for code, value in re.findall(r'"(\w+)"\.equals\(code\)\) return ([0-9.]+)', body)}


def test_the_android_constants_still_match_the_python_rule():
    constants = java_constants()
    expected = {
        "AREA_FULL_SCALE": severity.AREA_FULL_SCALE,
        "COUNT_FULL_SCALE": float(severity.COUNT_FULL_SCALE),
        "WEIGHT_RISK": severity.WEIGHT_RISK,
        "WEIGHT_AREA": severity.WEIGHT_AREA,
        "WEIGHT_COUNT": severity.WEIGHT_COUNT,
        "WEIGHT_VARIETY": severity.WEIGHT_VARIETY,
        "POTHOLE_CONFIDENCE_FLOOR": severity.POTHOLE_CONFIDENCE_FLOOR,
        "AREA_MEDIUM_FLOOR": severity.AREA_MEDIUM_FLOOR,
    }
    for name, value in expected.items():
        assert name in constants, f"android/Severity.java no longer declares {name}"
        assert constants[name] == pytest.approx(value), f"{name} differs: Java {constants[name]} vs Python {value}"


def test_the_android_level_thresholds_still_match():
    java_thresholds = java_level_thresholds()
    python_thresholds = [floor for floor, _ in severity.LEVELS if floor > 0]
    assert java_thresholds == pytest.approx(python_thresholds)


def test_the_android_class_risk_map_still_matches():
    assert java_class_risk() == pytest.approx(severity.CLASS_RISK)


def test_the_android_source_is_where_the_test_thinks_it_is():
    assert ANDROID_SEVERITY.is_file(), "the Android severity port moved; update this test rather than deleting it"

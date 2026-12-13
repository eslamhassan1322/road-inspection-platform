"""Which detections need a person to look at them, and why.

This is a **queue hint**, not a category of confidence. The confidence band still says only how
sure the detector was; this says whether somebody should look, and it names which of three
stated conditions fired so the hint can be checked:

1. the detection's confidence band is Low;
2. the photo it came from failed the quality gate the project already applies (blur, glare,
   brightness, resolution);
3. its class is one the trained model cannot support - the Egyptian export measured D10 and D20
   as unsupported by ``data/quality_gate.py``, and the list is a setting rather than a constant
   so it can follow the model.

Nothing here changes a stored band, a severity or a priority. The rule is deliberately closed:
a fourth condition needs to be written down here first.
"""

from __future__ import annotations

from app import severity

REASONS = {
    "low_band": "its confidence band is Low",
    "quality": "the photo failed the quality gate",
    "unsupported": "its class is not supported by the trained model",
}

# The same three conditions, short enough to read in a table cell. A column that truncates its
# own reason to "its class" has told a reader nothing, so the table uses these and the full
# sentences stay for reports.
SHORT_REASONS = {
    "low_band": "band is Low",
    "quality": "quality gate failed",
    "unsupported": "class not supported",
}


def review_state(
    detection: dict,
    quality_status: str | None = None,
    unsupported_classes: tuple[str, ...] = (),
    thresholds: dict | None = None,
) -> dict:
    """Whether one detection needs review, and which conditions fired."""
    thresholds = thresholds or {}
    band = severity.confidence_band(
        detection.get("confidence"),
        high=thresholds.get("high"),
        medium=thresholds.get("medium"),
    )
    fired: list[str] = []
    if band == "Low":
        fired.append("low_band")
    if (quality_status or "").lower() in {"flagged", "failed", "bad"}:
        fired.append("quality")
    code = (detection.get("class_code") or "").upper()
    if code and code in {item.upper() for item in unsupported_classes}:
        fired.append("unsupported")
    return {
        "band": band,
        "needs_review": bool(fired),
        "reasons": [REASONS[name] for name in fired],
        "reason_keys": fired,
        "label": "needs review" if fired else "no review needed",
        "why": "; ".join(REASONS[name] for name in fired),
        "why_short": "; ".join(SHORT_REASONS[name] for name in fired),
    }

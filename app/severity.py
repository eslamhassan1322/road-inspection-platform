"""Turn a set of detections into a Low / Medium / High severity indicator.

The honest starting point: **RDD2022 has no severity labels.** It records where
the damage is and which of four types it is; it does not say how bad it is. So
this module is not a trained classifier and must not be described as one. It is
an explicit, auditable rule that turns detection output into a preliminary
indicator for triage, and every number it uses is a named constant below that a
reader can inspect, change and defend.

The four things the rule uses are exactly the four the project specification
lists: the damage category, the box area relative to the image, the model's
confidence, and how many defects were found. Each is normalised to 0..1, given a
weight, and added into a 0..100 score. Two floor rules then make sure a single
confident pothole cannot be reported as "Low" just because it is small.

What this is not: a certified engineering assessment. The level is an
AI-assisted preliminary indicator, and the interface and the reports say so in
those words.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# --- the constants the whole rule rests on -------------------------------

# How much of the frame counts as "fully damaged" when scoring. Ten percent of
# a road photo covered in damage is already a bad frame.
AREA_FULL_SCALE = 0.10

# How many defects count as "many" when scoring.
COUNT_FULL_SCALE = 6

# Risk weight per damage type. This is an ordering, not a measurement: a pothole
# is the highest immediate hazard to a vehicle, alligator cracking means the
# surface layer is failing, and a single straight crack is the earliest stage.
CLASS_RISK = {
    "D40": 1.00,  # pothole
    "D20": 0.80,  # alligator crack
    "D10": 0.55,  # transverse crack
    "D00": 0.50,  # longitudinal crack
}

# How the four parts add up. They sum to 1.
WEIGHT_RISK = 0.40
WEIGHT_AREA = 0.30
WEIGHT_COUNT = 0.15
WEIGHT_VARIETY = 0.15

# Score bands, highest first. "Medium" is the specification's word, not
# "Moderate", so the interface, the report and the documentation agree.
LEVELS = [
    (55.0, "High"),
    (30.0, "Medium"),
    (0.0, "Low"),
]

# Floor rules. They exist because a weighted average can hide a small but
# dangerous defect: a 60 px pothole is a hazard even though it covers almost
# none of the frame. Each floor is stated as a sentence a person can check.
POTHOLE_CONFIDENCE_FLOOR = 0.50   # a pothole this confident is at least High
AREA_MEDIUM_FLOOR = 0.05          # damage over 5% of the frame is at least Medium

LEVEL_ORDER = {"Low": 0, "Medium": 1, "High": 2}

# Generic guidance per level. These are standard maintenance reactions to a
# triage band, written as advice to a human, and they are labelled as such
# everywhere they are shown. They are not engineering judgements about a
# specific road.
RECOMMENDATIONS = {
    "High": (
        "Prioritise this location for a site inspection. Consider temporary warning signs or a "
        "temporary repair until a permanent one is scheduled, and re-inspect after repair."
    ),
    "Medium": (
        "Add this location to the routine maintenance schedule and re-inspect it within the next "
        "maintenance cycle. No emergency action is implied by this level alone."
    ),
    "Low": (
        "No immediate action is indicated. Keep the record for periodic monitoring so that repeated "
        "reports at the same location can be noticed later."
    ),
}


# --- road type weighting --------------------------------------------------
#
# Why this exists: the same crack is not equally dangerous everywhere. A pothole
# on a highway where vehicles travel at 100 km/h is a different problem from the
# same pothole on a residential street. The severity indicator itself stays
# exactly as it was - it describes the damage - and a second, separate number
# carries the consequence, so each one can still be explained on its own.
#
# The multipliers are an assumption, not a measurement. The specification names
# no values, so these are documented here and in docs/ACADEMIC.md rather than
# hidden in the interface.
ROAD_TYPES = {
    "local": {
        "label": "Local street",
        "multiplier": 1.00,
        "reason": "Low speeds and light traffic; the damage matters, the exposure is smaller.",
    },
    "arterial": {
        "label": "Arterial road",
        "multiplier": 1.25,
        "reason": "Higher speeds and heavier traffic than a local street.",
    },
    "highway": {
        "label": "Highway",
        "multiplier": 1.50,
        "reason": "High speeds; a defect here can cause a loss-of-control incident, not just a bump.",
    },
}
DEFAULT_ROAD_TYPE = "local"

# How sure the detector was about one box, in words. The thresholds are this
# project's own, chosen against the measured precision-recall curve in eval/results/
# and printed on the page that shows them. They describe the detector's confidence in
# a box and nothing else: a band is not a risk score, not a probability that the
# damage is real, and not a priority.
CONFIDENCE_BANDS = (
    (0.70, "High", "70% and above"),
    (0.45, "Medium", "45% to 70%"),
    (0.00, "Low", "below 45%"),
)
CONFIDENCE_NOTE = (
    "A confidence band says how sure the detector was about this box. It is not a risk score, "
    "not a probability that the damage exists, and not a priority: severity and priority are "
    "computed separately in app/severity.py."
)


def band_thresholds(high: float | None = None, medium: float | None = None) -> tuple[float, float]:
    """The two thresholds to band with, defaulting to the shipped ones.

    An installation can change them (``app/settings.py``), and a stored record carries the
    thresholds it was analysed under, so this function has to accept both rather than reaching
    for a module constant and silently reading an old band with new numbers.
    """
    shipped_high, shipped_medium = CONFIDENCE_BANDS[0][0], CONFIDENCE_BANDS[1][0]
    high = shipped_high if high is None else float(high)
    medium = shipped_medium if medium is None else float(medium)
    if not 0.0 < medium < high < 1.0:
        raise ValueError("Band thresholds must satisfy 0 < medium < high < 1.")
    return high, medium


def confidence_band(confidence: float | None, high: float | None = None, medium: float | None = None) -> str:
    """High, Medium or Low for one detection's confidence, at the given thresholds."""
    if confidence is None:
        return "Low"
    try:
        value = float(confidence)
    except (TypeError, ValueError):
        return "Low"
    high, medium = band_thresholds(high, medium)
    if value >= high:
        return "High"
    if value >= medium:
        return "Medium"
    return "Low"


def confidence_band_label(confidence: float | None, high: float | None = None, medium: float | None = None) -> str:
    """The band with the range it was computed against, for a table cell."""
    band = confidence_band(confidence, high=high, medium=medium)
    high, medium = band_thresholds(high, medium)
    if band == "High":
        return f"High ({high * 100:.0f}% and above)"
    if band == "Medium":
        return f"Medium ({medium * 100:.0f}% to {high * 100:.0f}%)"
    return f"Low (below {medium * 100:.0f}%)"



def road_type_label(road_type: str) -> str:
    """Readable name for a road type, tolerant of a missing or odd value."""
    return ROAD_TYPES.get(road_type, ROAD_TYPES[DEFAULT_ROAD_TYPE])["label"]


def priority(severity_score: float, road_type: str = DEFAULT_ROAD_TYPE) -> dict:
    """Turn a severity score into a priority score for a given road type.

    Priority = severity x road-type multiplier, capped at 100. It is a separate
    number from the severity label on purpose: severity says how bad the damage
    is, priority says how much it matters where it is.
    """
    entry = ROAD_TYPES.get(road_type, ROAD_TYPES[DEFAULT_ROAD_TYPE])
    multiplier = float(entry["multiplier"])
    score = min(100.0, float(severity_score) * multiplier)
    return {
        "priority_score": round(score, 1),
        "road_type": road_type if road_type in ROAD_TYPES else DEFAULT_ROAD_TYPE,
        "road_type_label": entry["label"],
        "multiplier": multiplier,
        "reason": entry["reason"],
    }


@dataclass
class SeverityAssessment:
    """The result of the rule, with its reasons kept for the report."""

    score: float
    level: str
    area_ratio: float
    distinct_classes: int
    reasons: list[str] = field(default_factory=list)
    recommendation: str = ""

    def as_dict(self) -> dict:
        return {
            "score": round(self.score, 1),
            "level": self.level,
            "area_ratio": round(self.area_ratio, 4),
            "distinct_classes": self.distinct_classes,
            "reasons": list(self.reasons),
            "recommendation": self.recommendation,
        }


def _level_for(score: float) -> str:
    return next(name for threshold, name in LEVELS if score >= threshold)


def assess(detections, image_width: int, image_height: int) -> SeverityAssessment:
    """Score one frame's detections.

    ``detections`` is a list of ``app.inference.Detection``. An empty list is a
    valid input and returns Low with the reason "no damage detected", which is a
    real model result rather than a placeholder.
    """
    image_area = max(1.0, float(image_width) * float(image_height))
    if not detections:
        return SeverityAssessment(
            score=0.0,
            level="Low",
            area_ratio=0.0,
            distinct_classes=0,
            reasons=["No damage was detected in this frame above the confidence threshold."],
            recommendation=RECOMMENDATIONS["Low"],
        )

    # Boxes can overlap, so the sum can exceed the frame; cap it at 1.
    area_ratio = min(1.0, sum(item.area for item in detections) / image_area)
    area_score = min(1.0, area_ratio / AREA_FULL_SCALE)

    # The risk part uses the most dangerous detection, weighted by confidence: a
    # 0.95 pothole and a 0.30 pothole are not the same finding.
    risk_score = max(CLASS_RISK.get(item.class_code, 0.5) * float(item.confidence) for item in detections)

    count_score = min(1.0, len(detections) / COUNT_FULL_SCALE)

    classes = {item.class_code for item in detections}
    variety_score = len(classes) / max(1, len(CLASS_RISK))

    score = 100.0 * (
        WEIGHT_RISK * risk_score
        + WEIGHT_AREA * area_score
        + WEIGHT_COUNT * count_score
        + WEIGHT_VARIETY * variety_score
    )

    reasons = [
        f"Damage covers {area_ratio * 100:.1f}% of the frame "
        f"({len(detections)} detection(s) above the confidence threshold)."
    ]
    if "D40" in classes:
        reasons.append("A pothole (D40) was detected, the highest-risk category in this model.")
    if "D20" in classes:
        reasons.append("Alligator cracking (D20) was detected, which indicates surface failure rather than a single crack.")
    if len(classes) > 1:
        reasons.append(f"{len(classes)} different damage categories appear in the same frame.")
    highest = max(detections, key=lambda item: item.confidence)
    reasons.append(f"Most confident detection: {highest.class_code} at {highest.confidence * 100:.0f}% confidence.")

    level = _level_for(score)

    # Floor rules, applied after the score so they can only raise the level.
    pothole_confident = any(
        item.class_code == "D40" and float(item.confidence) >= POTHOLE_CONFIDENCE_FLOOR for item in detections
    )
    if pothole_confident and LEVEL_ORDER[level] < LEVEL_ORDER["High"]:
        level = "High"
        reasons.append(
            f"A pothole was detected with at least {POTHOLE_CONFIDENCE_FLOOR:.0%} confidence, "
            "which raises this frame to High regardless of its area."
        )
    if area_ratio >= AREA_MEDIUM_FLOOR and LEVEL_ORDER[level] < LEVEL_ORDER["Medium"]:
        level = "Medium"
        reasons.append(
            f"Damage covers at least {AREA_MEDIUM_FLOOR:.0%} of the frame, which is at least Medium."
        )

    return SeverityAssessment(
        score=score,
        level=level,
        area_ratio=area_ratio,
        distinct_classes=len(classes),
        reasons=reasons,
        recommendation=RECOMMENDATIONS[level],
    )

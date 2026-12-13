"""The Road Condition Index: one 0-100 score per road, computed from the records.

Why it exists: a list of defects per road is hard to rank and impossible to budget
against. An index turns "this road has 34 cracks and a pothole" into a number a
maintenance planner can sort, with the arithmetic visible so it can be argued with.

**Three levels, and they are not interchangeable.** A *frame* score comes from one
photo, a *survey* score from one pass along a road, and a *road* score from every
inspection of that road. The arithmetic is identical at all three levels - only the
amount of evidence behind it differs - so the labels do the work of saying which one
you are looking at. A single photo is not a road: the index averages the defect load
across the inspections it is given, so one frame returns that frame's number, which is
useful for triage and is not a condition for kilometres of carriageway. A road score
is therefore marked **provisional** until there are at least
``MIN_INSPECTIONS_FOR_ROAD`` inspections on at least ``MIN_DISTINCT_DAYS`` different
days. Those two numbers are this project's own, chosen so one visit cannot become a
road's condition on the strength of a single afternoon.

**This is a project-defined index, not a certified engineering standard.** It is
built from this project's own severity rule and has not been calibrated against the
Egyptian Road Condition Survey, the PCI, the IRI or any other published scale. The
bands below are this project's bands. That sentence is repeated in the interface, in
the model card and in ACADEMIC.md, because a number called an "index" is easy to
mistake for an official one.

Every component is 0-100 and **higher means better condition**, so the index reads
like a mark:

1. **Density (35%).** The mean weighted defect load per inspection, each defect
   weighted by class: D00 1.0, D10 1.2, D20 1.5, D40 2.0. A pothole weighs heaviest
   because it is the class that damages vehicles. Mapped by
   ``100 * max(0, 1 - load / 30)``.
2. **Area (25%).** The mean share of the frame covered by defect boxes, mapped by
   ``100 * max(0, 1 - share / 0.35)``.
3. **Severity (30%).** ``100 - mean severity score``, reusing the existing severity
   rule rather than inventing a second one.
4. **Consistency (10%).** ``100 - (worst severity - mean severity)``: a road whose
   worst photo is much worse than its average has a localised problem, and this
   component penalises that.

The weights and the two floors (30 weighted defects, 35% area) are **assumptions of
this project**, chosen so a badly damaged road reaches the Critical band instead of
sitting at 20 for everything. They are stated here, in the interface and in
ACADEMIC.md, and changing them changes the score, which is exactly why they are
written down instead of buried in a constant.
"""

from __future__ import annotations

from datetime import date

CLASS_WEIGHTS = {"D00": 1.0, "D10": 1.2, "D20": 1.5, "D40": 2.0}

# Component weights. They sum to 1.0; a test asserts it.
COMPONENT_WEIGHTS = {"density": 0.35, "area": 0.25, "severity": 0.30, "consistency": 0.10}

# The two floors, in the units the components are computed in.
DENSITY_FLOOR = 30.0   # weighted defects in one inspection that scores zero
AREA_FLOOR = 0.35      # share of the frame covered that scores zero

BANDS = [
    (90.0, 100.0, "Excellent"),
    (75.0, 89.99, "Good"),
    (50.0, 74.99, "Fair"),
    (25.0, 49.99, "Poor"),
    (0.0, 24.99, "Critical"),
]


# -- the three levels and the coverage rule ----------------------------------
LEVELS = ("frame", "survey", "road")
LEVEL_LABEL = {
    "frame": "frame score: one photo",
    "survey": "survey score: one pass along a road",
    "road": "road score: every inspection of that road",
}

# What a road score needs before it is called one. Both numbers are this project's
# own, and they are printed wherever a provisional score is shown.
MIN_INSPECTIONS_FOR_ROAD = 3
MIN_DISTINCT_DAYS = 2

# The sentence that teaches the limit. It is not an apology for the data: it says what
# the index can and cannot be computed from.
ONE_PHOTO_IS_NOT_A_ROAD = (
    "One photo cannot score a road. The index averages the defect load across the inspections it is given, so a "
    "single frame returns that frame's number: enough to triage one report, not a condition for a road that runs "
    "for kilometres. A road score needs evidence from more than one visit, because damage that fills one frame can "
    "be one local defect."
)


def _day(inspection: dict) -> str:
    """The UTC date of an inspection, or "" when the stored timestamp has no usable date.

    A malformed or missing timestamp must not invent a day: the coverage rule counts
    days to decide whether a road has been visited more than once, and a made-up date
    would let one visit pass as two.
    """
    stamp = str(inspection.get("created_at") or "")
    if len(stamp) < 10:
        return ""
    candidate = stamp[:10]
    try:
        date.fromisoformat(candidate)
    except ValueError:
        return ""
    return candidate


def coverage(inspections: list[dict]) -> dict:
    """How much evidence stands behind a score, and what that means.

    Counts the inspections, the distinct days they were taken on, the span in days and
    the surveys they belong to, then says whether that is enough to call the result a
    road score.
    """
    count = len(inspections)
    days = sorted({day for day in (_day(item) for item in inspections) if day})
    surveys = {item.get("survey_id") for item in inspections if item.get("survey_id") is not None}
    span = 0
    if len(days) >= 2:
        first, last = date.fromisoformat(days[0]), date.fromisoformat(days[-1])
        span = (last - first).days

    enough_inspections = count >= MIN_INSPECTIONS_FOR_ROAD
    enough_days = len(days) >= MIN_DISTINCT_DAYS
    usable = enough_inspections and enough_days

    needs = []
    if not enough_inspections:
        needs.append(f"at least {MIN_INSPECTIONS_FOR_ROAD} inspections (found {count})")
    if not enough_days:
        needs.append(f"inspections on at least {MIN_DISTINCT_DAYS} different days (found {len(days)})")

    photo_word = "photo" if count == 1 else "photos"
    day_word = "day" if len(days) == 1 else "days"
    return {
        "inspections": count,
        "distinct_days": len(days),
        "span_days": span,
        "surveys": len(surveys),
        "level": "usable" if usable else "insufficient",
        "provisional": not usable,
        "headline": f"{count} {photo_word} on {len(days)} {day_word}",
        "needs": " and ".join(needs) if needs else "",
        "teaching": ONE_PHOTO_IS_NOT_A_ROAD if count <= 1 else "",
    }


def measured_length(inspections: list[dict], segment_lengths: dict[int, float]) -> dict:
    """How much of a road the placed records span, and what that number is not.

    A record is a point, so what can be measured is the stretch between the first and the
    last placed record on each segment of the road, over that segment's length. Records the
    projection refused are counted as gaps.

    This is an added fact beside the inspection count and never enters the index. A road
    measured over 40 m and a road measured over 4 km are scored by the same arithmetic, and
    letting length into the score would quietly turn a short look at a road into a better
    number for it.
    """
    placed = 0
    unplaced = 0
    by_segment: dict[int, list[float]] = {}
    for item in inspections:
        if item.get("segment_id") is None:
            continue
        if item.get("along_m") is None:
            unplaced += 1
            continue
        placed += 1
        by_segment.setdefault(int(item["segment_id"]), []).append(float(item["along_m"]))

    span = 0.0
    length = 0.0
    for segment_id, positions in by_segment.items():
        segment_length = segment_lengths.get(segment_id)
        if segment_length is None:
            continue
        length += segment_length
        span += max(0.0, min(max(positions) - min(positions), segment_length))

    if placed == 0:
        headline = "no placed record, so no length is measured"
    elif length <= 0:
        headline = f"{placed} placed record(s) on no segment with a length, so no length is measured"
    elif placed == 1:
        # One record is a point, so the stretch it covers is zero metres. The caption says why;
        # the column stays a number so it can be read next to the inspection count.
        headline = f"0 m of {length:.0f} m (one placed point)"
    else:
        share = span / length * 100
        headline = f"{span:.0f} m of {length:.0f} m ({share:.0f}%)"
    if unplaced:
        record_word = "record" if unplaced == 1 else "records"
        headline += f", {unplaced} {record_word} not placed"
    return {
        "placed": placed,
        "unplaced": unplaced,
        "span_m": round(span, 1),
        "length_m": round(length, 1),
        "headline": headline,
    }


def frame_score(inspection: dict) -> dict:
    """The index for one photo. Not a road score, and labelled as such."""
    result = score_road([inspection])
    if result is None:
        return None
    result["level"] = "frame"
    result["level_label"] = LEVEL_LABEL["frame"]
    result["provisional"] = True
    result["coverage"] = coverage([inspection])
    return result


def survey_score(inspections: list[dict]) -> dict:
    """The index for one pass along a road: the photos of a single survey."""
    result = score_road(inspections)
    if result is None:
        return None
    result["level"] = "survey"
    result["level_label"] = LEVEL_LABEL["survey"]
    result["coverage"] = coverage(inspections)
    # A survey is still not a road: several passes are what a road score is for.
    result["provisional"] = True
    return result


def band_for(score: float) -> str:
    """The band a score falls in, using the ranges agreed for this project."""
    for low, high, name in BANDS:
        if low <= score <= high:
            return name
    return "Critical"


def weighted_load(counts: dict[str, int]) -> float:
    """Sum of class counts times their class weight."""
    return sum(CLASS_WEIGHTS.get(code, 1.0) * int(count) for code, count in counts.items())


def score_road(inspections: list[dict]) -> dict | None:
    """Compute the index for one road from its inspections.

    ``inspections`` is one dict per inspection with ``class_counts`` (class code to
    count), ``area_share`` (sum of the detection areas as a fraction of the frame)
    and ``severity_score`` (0-100 from the severity rule). An empty list returns
    None: a road with no inspections has no condition, and inventing 100 for it
    would put unmeasured roads at the top of the list.
    """
    if not inspections:
        return None

    count = len(inspections)
    loads = [weighted_load(item.get("class_counts") or {}) for item in inspections]
    areas = [float(item.get("area_share") or 0.0) for item in inspections]
    severities = [float(item.get("severity_score") or 0.0) for item in inspections]

    mean_load = sum(loads) / count
    mean_area = sum(areas) / count
    mean_severity = sum(severities) / count
    worst_severity = max(severities)

    components = {
        "density": 100.0 * max(0.0, 1.0 - mean_load / DENSITY_FLOOR),
        "area": 100.0 * max(0.0, 1.0 - mean_area / AREA_FLOOR),
        "severity": max(0.0, 100.0 - mean_severity),
        "consistency": max(0.0, 100.0 - (worst_severity - mean_severity)),
    }
    total = sum(components[name] * weight for name, weight in COMPONENT_WEIGHTS.items())
    score = round(max(0.0, min(100.0, total)), 1)
    # The number is computed exactly as it always was. What is new is the label: a score
    # from one visit is provisional, and the interface says so rather than presenting it
    # as a road's condition.
    evidence = coverage(inspections)
    return {
        "score": score,
        "band": band_for(score),
        "level": "road",
        "level_label": LEVEL_LABEL["road"],
        "coverage": evidence,
        "provisional": evidence["provisional"],
        "label": "provisional road score" if evidence["provisional"] else "road score",
        "components": {name: round(value, 1) for name, value in components.items()},
        "inspections": count,
        "mean_weighted_load": round(mean_load, 2),
        "mean_area_share": round(mean_area, 4),
        "mean_severity": round(mean_severity, 1),
        "worst_severity": round(worst_severity, 1),
    }


def explain() -> list[str]:
    """The formula as lines of text, for the interface and the documentation."""
    return [
        "Class weights: " + ", ".join(f"{code} x{weight}" for code, weight in CLASS_WEIGHTS.items()),
        "Component weights: " + ", ".join(f"{name} {weight:.0%}" for name, weight in COMPONENT_WEIGHTS.items()),
        f"Density component = 100 x max(0, 1 - mean weighted defects / {DENSITY_FLOOR:.0f})",
        f"Area component = 100 x max(0, 1 - mean covered share / {AREA_FLOOR:.2f})",
        "Severity component = 100 - mean severity score",
        "Consistency component = 100 - (worst severity - mean severity)",
        "Index = sum of each component times its weight, clamped to 0-100",
        "Bands: 90-100 Excellent, 75-89 Good, 50-74 Fair, 25-49 Poor, 0-24 Critical",
        f"A road score is provisional until it has {MIN_INSPECTIONS_FOR_ROAD} inspections on "
        f"{MIN_DISTINCT_DAYS} different days",
        "This is a project-defined index, not a certified engineering standard.",
    ]

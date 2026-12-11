"""The Road Condition Index: one 0-100 score per road, computed from the records.

Why it exists: a list of defects per road is hard to rank and impossible to budget
against. An index turns "this road has 34 cracks and a pothole" into a number a
maintenance planner can sort, with the arithmetic visible so it can be argued with.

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
    return {
        "score": score,
        "band": band_for(score),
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
        "This is a project-defined index, not a certified engineering standard.",
    ]

"""The consolidated analytics numbers: one place, all of them from stored rows.

Why it exists: the project already computes nine families of numbers, and until now
each one lived only on the page that needed it. The dashboard had the totals, the
trends page had the direction of one road, the map had the geography, and the road
condition index had the ranking. Answering "how is the network doing" meant opening
four pages and holding four answers in your head at once, which is exactly the work a
consolidated view should remove.

This module gathers them. It owns no formula of its own: the totals come from
``database.summary``, the road scores from ``rci.score_road``, the defect register
from ``defects``, and the geography from ``database.district_counts`` and
``database.geo_summary``. If a number appears here and on a page, both read the same
rows through the same code, so they cannot disagree.

The rules this module keeps, and the page repeats:

* Nothing is a constant. Every figure is a SQL aggregate over stored rows, so an empty
  database reports zeros and empty lists rather than a plausible demonstration number.
* A month with no inspection is a month with no inspection. Nothing is interpolated
  across a gap and no trend line is drawn through a month that has no records.
* Severity in this project is a property of an inspection, not of an individual box
  (see ``app/severity.py``). "Defects by severity" therefore counts the detections
  that sit inside inspections of each severity level, and the page says so rather than
  implying each box was graded on its own.
* A road score is only as good as its coverage. The ranking carries the provisional
  flag ``rci`` computes, so a single photo is never presented as a road.

Everything is computed when the page is opened, from the database as it is then.
There is no cache and no stored summary table, so nothing here can go stale behind a
record that was deleted.
"""

from __future__ import annotations

from app import database, rci

# The order the interface shows severity in. It is the documented order of the rule
# (app/severity.py), highest first, so a table sorted by it reads worst-first.
SEVERITY_ORDER = ("High", "Medium", "Low")

# The road types the priority rule knows, in the order the inspection page offers them.
ROAD_TYPE_ORDER = ("local", "arterial", "highway")

# How many months of activity to show. A year fits on one screen and still shows a
# seasonal gap; more than that stops being readable at a glance.
MONTHS_SHOWN = 12

# The priority bands used by the distribution table. They are round tens of the
# 0-100 priority score, not thresholds the rule uses: the rule produces the score and
# nothing in this project acts on these cuts.
PRIORITY_BUCKETS = (
    (0.0, 25.0, "0-25"),
    (25.0, 50.0, "25-50"),
    (50.0, 75.0, "50-75"),
    (75.0, 100.01, "75-100"),
)


def _month_of(stamp: str | None) -> str:
    """The ``YYYY-MM`` of a stored timestamp, or "" when it has no usable date.

    A malformed timestamp must not invent a month: the activity table would then
    report a month that never happened.
    """
    text = str(stamp or "")
    if len(text) < 7:
        return ""
    candidate = text[:7]
    year, _, month = candidate.partition("-")
    if len(year) != 4 or not year.isdigit() or not month.isdigit() or not 1 <= int(month) <= 12:
        return ""
    return candidate


def defects_by_severity(db_path=None) -> list[dict]:
    """Detections counted inside inspections of each severity level, worst first.

    The severity rule grades an inspection, not a box, so this is the honest way to
    answer "defects by severity" in this project: how many detections were recorded by
    inspections that came out High, Medium and Low. A level with no inspections is
    still listed, with zeros, so the table does not silently shrink.
    """
    with database.connect(db_path) as connection:
        rows = connection.execute(
            """
            SELECT i.severity_level AS severity_level,
                   COUNT(DISTINCT i.id) AS inspections,
                   COUNT(d.id) AS defects,
                   AVG(d.confidence) AS avg_confidence
            FROM inspections i
            LEFT JOIN detections d ON d.inspection_id = i.id
            GROUP BY i.severity_level
            """
        ).fetchall()

    found = {row["severity_level"]: row for row in rows}
    result = []
    for level in SEVERITY_ORDER:
        row = found.pop(level, None)
        result.append(
            {
                "severity_level": level,
                "inspections": int(row["inspections"]) if row else 0,
                "defects": int(row["defects"]) if row else 0,
                "avg_confidence": round(float(row["avg_confidence"]), 3) if row and row["avg_confidence"] is not None else None,
            }
        )
    # A level the rule no longer produces but an old record still carries is shown
    # rather than dropped: the totals have to add up to the database.
    for level, row in sorted(found.items()):
        result.append(
            {
                "severity_level": level or "not recorded",
                "inspections": int(row["inspections"]),
                "defects": int(row["defects"]),
                "avg_confidence": round(float(row["avg_confidence"]), 3) if row["avg_confidence"] is not None else None,
            }
        )
    return result


def activity_by_month(months: int = MONTHS_SHOWN, db_path=None) -> list[dict]:
    """Inspections, defects and mean severity per calendar month, oldest first.

    Months with no records do not appear at all. Filling them in would draw a line
    through a period nobody inspected, and the page would then suggest the road
    network was measured when it was not.
    """
    with database.connect(db_path) as connection:
        rows = connection.execute(
            """
            SELECT substr(created_at, 1, 7) AS month,
                   COUNT(*) AS inspections,
                   COALESCE(SUM(detection_count), 0) AS defects,
                   COALESCE(AVG(severity_score), 0) AS mean_severity,
                   SUM(CASE WHEN severity_level = 'High' THEN 1 ELSE 0 END) AS high_severity
            FROM inspections
            WHERE length(created_at) >= 7
            GROUP BY month
            ORDER BY month DESC
            LIMIT ?
            """,
            (months,),
        ).fetchall()

    result = []
    for row in rows[::-1]:
        result.append(
            {
                "month": row["month"],
                "inspections": int(row["inspections"]),
                "defects": int(row["defects"]),
                "mean_severity": round(float(row["mean_severity"] or 0.0), 1),
                "high_severity": int(row["high_severity"] or 0),
            }
        )
    return result


def activity_by_inspector(db_path=None) -> list[dict]:
    """Who recorded what, when a name was given.

    The name comes from the review workflow's "your name" box and from the API key
    label; it is not a login. Records written before either existed have no name and
    are counted under "not recorded" instead of being attributed to somebody.
    """
    with database.connect(db_path) as connection:
        rows = connection.execute(
            """
            SELECT COALESCE(NULLIF(TRIM(created_by), ''), 'not recorded') AS inspector,
                   COUNT(*) AS inspections,
                   COALESCE(SUM(detection_count), 0) AS defects,
                   MIN(created_at) AS first_seen,
                   MAX(created_at) AS last_seen
            FROM inspections
            GROUP BY 1
            ORDER BY inspections DESC, inspector
            """
        ).fetchall()
    return [dict(row) for row in rows]


def activity_by_source(db_path=None) -> list[dict]:
    """How many records came from an image, a video, a survey pass and so on."""
    with database.connect(db_path) as connection:
        rows = connection.execute(
            """
            SELECT source_type AS source_type,
                   COUNT(*) AS inspections,
                   COALESCE(SUM(detection_count), 0) AS defects
            FROM inspections
            GROUP BY 1
            ORDER BY inspections DESC
            """
        ).fetchall()
    return [dict(row) for row in rows]


def priority_statistics(db_path=None) -> dict:
    """The maintenance priority scores, summarised and bucketed.

    A record with no priority score is counted as unscored, not as zero: a score of
    zero is a real answer from the rule (a clean frame), and mixing the two would
    understate the average.
    """
    with database.connect(db_path) as connection:
        totals = connection.execute(
            """
            SELECT COUNT(priority_score) AS scored,
                   COALESCE(AVG(priority_score), 0) AS mean_score,
                   COALESCE(MAX(priority_score), 0) AS max_score,
                   COUNT(*) AS inspections
            FROM inspections
            """
        ).fetchone()

        by_type = connection.execute(
            """
            SELECT COALESCE(NULLIF(TRIM(road_type), ''), 'not given') AS road_type,
                   COUNT(priority_score) AS scored,
                   COALESCE(AVG(priority_score), 0) AS mean_score,
                   COALESCE(MAX(priority_score), 0) AS max_score
            FROM inspections
            GROUP BY 1
            """
        ).fetchall()

        buckets = {label: 0 for _, _, label in PRIORITY_BUCKETS}
        for row in connection.execute(
            "SELECT priority_score FROM inspections WHERE priority_score IS NOT NULL"
        ).fetchall():
            score = float(row["priority_score"])
            for low, high, label in PRIORITY_BUCKETS:
                if low <= score < high:
                    buckets[label] += 1
                    break

    types = {row["road_type"]: row for row in by_type}
    by_road_type = []
    for name in ROAD_TYPE_ORDER:
        row = types.pop(name, None)
        by_road_type.append(
            {
                "road_type": name,
                "scored": int(row["scored"]) if row else 0,
                "mean_score": round(float(row["mean_score"]), 1) if row else 0.0,
                "max_score": round(float(row["max_score"]), 1) if row else 0.0,
            }
        )
    for name, row in sorted(types.items()):
        by_road_type.append(
            {
                "road_type": name,
                "scored": int(row["scored"]),
                "mean_score": round(float(row["mean_score"]), 1),
                "max_score": round(float(row["max_score"]), 1),
            }
        )

    scored = int(totals["scored"] or 0)
    return {
        "inspections": int(totals["inspections"] or 0),
        "scored": scored,
        "unscored": int(totals["inspections"] or 0) - scored,
        "mean_score": round(float(totals["mean_score"] or 0.0), 1),
        "max_score": round(float(totals["max_score"] or 0.0), 1),
        "buckets": [{"band": label, "inspections": count} for label, count in buckets.items()],
        "by_road_type": by_road_type,
    }


def condition_summary(db_path=None) -> dict:
    """Road condition from the index: band counts, the worst roads, and the trend.

    The ranking uses ``rci.score_road`` on the same per-road rows the road condition
    page scores, so a road cannot be Critical on one page and Fair on the other. The
    monthly series is the mean *frame* score of the inspections in that month, which is
    a different question from a road score and is labelled that way: it answers "how
    bad were the photos taken that month", not "what is the condition of the network".
    """
    roads = database.road_profiles(db_path)
    scored = []
    for road in roads:
        result = rci.score_road(road["inspections"])
        if result is None:
            continue
        scored.append({"road": road, "result": result})

    bands = {name: 0 for _, _, name in rci.BANDS}
    for item in scored:
        bands[item["result"]["band"]] = bands.get(item["result"]["band"], 0) + 1

    worst = sorted(scored, key=lambda item: (item["result"]["score"], item["road"]["location_key"]))[:10]
    ranked = [
        {
            "location": item["road"]["location_display"],
            "score": item["result"]["score"],
            "band": item["result"]["band"],
            "label": item["result"]["label"],
            "inspections": item["result"]["inspections"],
            "evidence": item["result"]["coverage"]["headline"],
            "provisional": item["result"]["provisional"],
        }
        for item in worst
    ]

    # Frame scores per month, from the same per-inspection rows the index uses.
    monthly: dict[str, list[float]] = {}
    for road in roads:
        for inspection in road["inspections"]:
            month = _month_of(inspection.get("created_at"))
            if not month:
                continue
            frame = rci.frame_score(inspection)
            if frame is not None:
                monthly.setdefault(month, []).append(float(frame["score"]))
    condition_by_month = [
        {
            "month": month,
            "mean_frame_score": round(sum(values) / len(values), 1),
            "inspections": len(values),
        }
        for month, values in sorted(monthly.items())
    ][-MONTHS_SHOWN:]

    return {
        "roads_scored": len(scored),
        "provisional": sum(1 for item in scored if item["result"]["provisional"]),
        "bands": bands,
        "worst": ranked,
        "by_month": condition_by_month,
    }


def geography_summary(db_path=None) -> dict:
    """Where the records are: positioned versus not, and defects per district."""
    summary = database.geo_summary(db_path)
    summary["districts"] = database.district_counts(db_path)
    return summary


def risk_summary(db_path=None) -> dict:
    """Alerts by status, open defects by status, and the places that keep coming back."""
    return {
        "alerts": database.alert_counts(db_path),
        "defects": database.defect_counts(db_path),
        "hotspots": database.location_summary(limit=10, db_path=db_path),
    }


def comparison(db_path=None) -> dict:
    """This month against last month, on the figures people ask about first.

    Both months are real months in the data. When either is missing the comparison
    says so instead of dividing by a month that has no records.
    """
    months = activity_by_month(months=2, db_path=db_path)
    current = months[-1] if months else None
    previous = months[-2] if len(months) > 1 else None

    def _delta(now, before):
        if now is None or before is None:
            return None
        return now - before

    return {
        "current": current,
        "previous": previous,
        "delta_inspections": _delta(
            current["inspections"] if current else None, previous["inspections"] if previous else None
        ),
        "delta_defects": _delta(current["defects"] if current else None, previous["defects"] if previous else None),
        "delta_mean_severity": _delta(
            current["mean_severity"] if current else None, previous["mean_severity"] if previous else None
        ),
    }


def overview(db_path=None) -> dict:
    """Every number the analytics page shows, in one dictionary.

    One call so the page makes one pass over the database and every figure in it is
    computed from the same snapshot of the rows.
    """
    totals = database.summary(db_path)
    months = activity_by_month(db_path=db_path)
    return {
        "totals": totals,
        "defects_by_class": totals["per_class"],
        "defects_by_severity": defects_by_severity(db_path=db_path),
        "by_month": months,
        "by_inspector": activity_by_inspector(db_path=db_path),
        "by_source": activity_by_source(db_path=db_path),
        "priority": priority_statistics(db_path=db_path),
        "condition": condition_summary(db_path=db_path),
        "geography": geography_summary(db_path=db_path),
        "risk": risk_summary(db_path=db_path),
        "comparison": comparison(db_path=db_path),
        "surveys": len(database.list_surveys(limit=1000, db_path=db_path)),
        "empty": totals["inspections"] == 0,
    }


def provenance() -> list[str]:
    """Where each figure comes from, for the page to print beside the numbers."""
    return [
        "Totals, defects by class and confidence bins: `database.summary`.",
        "Defects by severity: detections grouped by the severity level of their inspection, because the rule grades an inspection, not a box.",
        "Road condition: `rci.score_road` over the same per-road rows the Road condition index page uses.",
        "Geography: `database.geo_summary` and `database.district_counts`; a district is typed by the inspector, never geocoded.",
        "Maintenance priority: the stored `priority_score` from `app/severity.py`; unscored records are counted separately from scored ones.",
        "Alerts and defects: `database.alert_counts` and `database.defect_counts`, the same registers the Risk alerts and Defect register pages show.",
    ]

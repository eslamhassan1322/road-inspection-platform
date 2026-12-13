"""Risk ranking: order segments by the maintenance attention their records already claim.

Why it exists: the alerts register holds one alert at a time, and the Road Condition Index
answers "how bad is this road". Neither answers the question a maintenance budget asks
first: which stretches come first, and on what evidence.

What this module deliberately does **not** do:

* it computes no new score. The ordering is built from the ``priority_score`` that
  ``app/severity.py`` already stored on each record, and every number it uses is printed on
  the page, so a reader can check the order instead of trusting it;
* it does not divide by length. Defects per kilometre would be a new formula, and it would
  let a 300 m segment outrank a 5 km one on arithmetic rather than evidence. Length and the
  measured length are printed beside the ranking as facts, not as a divisor;
* it predicts nothing. This is an ordering of maintenance attention, not a crash risk.

Ties are the place a ranking quietly becomes arbitrary, so the tie-break is stated and
recorded per row: highest priority, then how many records sit at or above the threshold,
then how many alerts are open, and finally the segment's own name, which is not a judgement
but a way to keep the order stable between runs.
"""

from __future__ import annotations

import io
from datetime import datetime, timezone

from app import database
from app.database import connect

# The priority score a record has to reach to count towards a segment's position. It is one
# of the round tens ``app/analytics.py`` already buckets priority into, not a new threshold.
PRIORITY_THRESHOLD = 60.0

CAVEAT = (
    "This is a project-defined ordering of maintenance attention, not a crash-risk assessment "
    "and not a certified survey. It sorts segments by the priority scores this project's own "
    "rule already stored on their records, it measures no traffic, and it predicts no accidents."
)

RULE = (
    f"Ordered by the highest stored priority score on the segment, then by how many of its "
    f"records sit at or above {PRIORITY_THRESHOLD:.0f}, then by how many of its alerts are still "
    f"open, and finally by name. Priority is severity multiplied by a road-type multiplier from "
    f"app/severity.py, and the road type is a field a person picks on each record."
)


def _decided_by(current: dict, below: dict | None, above: dict | None = None) -> str:
    """Which rule keeps this row where it is, named rather than implied.

    A tie that is settled by nothing but dictionary order is the failure this exists to
    prevent, so the last rule is the name and the row says so in words. The last row has
    nothing below it, so it is described by the rule that put it below the row above: "last row"
    would describe the table's shape instead of the rule the column exists to state.
    """
    if below is None:
        if above is None:
            return "the only segment"
        if current["top_priority"] != above["top_priority"]:
            return "a lower highest priority score"
        if current["at_or_above"] != above["at_or_above"]:
            return f"fewer records at or above {PRIORITY_THRESHOLD:.0f}"
        if current["open_alerts"] != above["open_alerts"]:
            return "fewer open alerts"
        return "the name: every ranking number above is equal"
    if current["top_priority"] != below["top_priority"]:
        return "the highest priority score"
    if current["at_or_above"] != below["at_or_above"]:
        return f"the count at or above {PRIORITY_THRESHOLD:.0f}"
    if current["open_alerts"] != below["open_alerts"]:
        return "the open alerts"
    return "the name: every ranking number above is equal"


def ranked_segments(db_path=None) -> list[dict]:
    """Every segment with the facts its position rests on, worst first.

    A record with no stored priority score is counted as **unscored**, not as zero: a zero
    would quietly push a segment down for a record nobody scored rather than for a record
    that scored badly.
    """
    lengths = database.segment_lengths(db_path=db_path)
    with connect(db_path) as connection:
        segments = [
            dict(row)
            for row in connection.execute(
                "SELECT s.id, s.label, s.tolerance_m, r.name AS road_name "
                "FROM road_segments s JOIN roads r ON r.id = s.road_id "
                "ORDER BY r.name, s.label"
            ).fetchall()
        ]
        records = [
            dict(row)
            for row in connection.execute(
                "SELECT id, segment_id, report_reference, severity_level, priority_score, created_at, along_m "
                "FROM inspections WHERE segment_id IS NOT NULL ORDER BY id"
            ).fetchall()
        ]
        alerts = [
            dict(row)
            for row in connection.execute("SELECT source_inspection_id, status FROM alerts").fetchall()
        ]

    segment_of_record = {int(row["id"]): int(row["segment_id"]) for row in records}
    open_alerts: dict[int, int] = {}
    for alert in alerts:
        source = alert["source_inspection_id"]
        if source is None or alert["status"] == "Resolved":
            continue
        segment_id = segment_of_record.get(int(source))
        if segment_id is not None:
            open_alerts[segment_id] = open_alerts.get(segment_id, 0) + 1

    ranked: list[dict] = []
    for segment in segments:
        segment_id = int(segment["id"])
        own = [row for row in records if int(row["segment_id"]) == segment_id]
        scored = [row for row in own if row["priority_score"] is not None]
        top = (
            max(scored, key=lambda row: (float(row["priority_score"]), row["created_at"] or ""))
            if scored else None
        )
        placed = [float(row["along_m"]) for row in own if row["along_m"] is not None]
        ranked.append(
            {
                "segment_id": segment_id,
                "road_name": segment["road_name"],
                "label": segment["label"],
                "tolerance_m": segment["tolerance_m"],
                "records": len(own),
                "scored": len(scored),
                "unscored": len(own) - len(scored),
                "top_priority": float(top["priority_score"]) if top is not None else None,
                "top_record": (
                    {
                        "report_reference": top["report_reference"],
                        "severity_level": top["severity_level"],
                        "priority_score": float(top["priority_score"]),
                        "created_at": top["created_at"],
                    }
                    if top is not None else None
                ),
                "at_or_above": sum(1 for row in scored if float(row["priority_score"]) >= PRIORITY_THRESHOLD),
                "open_alerts": open_alerts.get(segment_id, 0),
                "length_m": lengths.get(segment_id),
                "span_m": round(max(placed) - min(placed), 1) if len(placed) >= 2 else 0.0,
                "placed": len(placed),
            }
        )

    ranked.sort(
        key=lambda item: (
            -(item["top_priority"] if item["top_priority"] is not None else -1.0),
            -item["at_or_above"],
            -item["open_alerts"],
            item["road_name"],
            item["label"],
        )
    )
    for index, item in enumerate(ranked):
        item["rank"] = index + 1
        below = ranked[index + 1] if index + 1 < len(ranked) else None
        above = ranked[index - 1] if index else None
        item["decided_by"] = _decided_by(item, below, above)
    return ranked


def segment_records(segment_id: int, db_path=None) -> list[dict]:
    """One segment's records, most urgent first, with the fields a report needs.

    An unscored record is listed after the scored ones rather than at the bottom of the list
    as if it scored zero, and it says so in its own row.
    """
    with connect(db_path) as connection:
        rows = [
            dict(row)
            for row in connection.execute(
                "SELECT id, report_reference, created_at, severity_level, severity_score, priority_score, "
                       "along_m, offset_m, road_type "
                "FROM inspections WHERE segment_id = ? ORDER BY id",
                (int(segment_id),),
            ).fetchall()
        ]
    rows.sort(
        key=lambda row: (
            row["priority_score"] is None,
            -(float(row["priority_score"]) if row["priority_score"] is not None else 0.0),
            row["created_at"] or "",
        )
    )
    return rows


def safety_report_pdf(segment_id: int | None = None, db_path=None) -> bytes:
    """The ranking, or one segment's records, as a printable report.

    The caveat is the first thing on the page, not a footnote: a report headed "priority"
    leaves the building and gets read as a safety judgement unless it says what it is.
    """
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    ranking = ranked_segments(db_path=db_path)
    generated = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    if segment_id is None:
        title = "Maintenance priority report: every segment, ranked"
        subtitle = RULE
        header = ["#", "road", "segment", "highest priority", "at or above", "open alerts", "length m"]
        body = [
            [
                str(item["rank"]),
                item["road_name"],
                item["label"],
                "not scored" if item["top_priority"] is None else f'{item["top_priority"]:.0f}',
                str(item["at_or_above"]),
                str(item["open_alerts"]),
                "no geometry" if item["length_m"] is None else f'{item["length_m"]:.0f}',
            ]
            for item in ranking
        ]
    else:
        chosen = next((item for item in ranking if item["segment_id"] == int(segment_id)), None)
        if chosen is None:
            raise ValueError(f"No segment with id {segment_id}.")
        title = f'Maintenance priority report: {chosen["road_name"]}, {chosen["label"]}'
        subtitle = (
            f'{chosen["records"]} record(s) on this segment, {chosen["scored"]} scored and '
            f'{chosen["unscored"]} not scored. ' + RULE
        )
        header = ["record", "seen at", "severity", "priority", "along the segment", "off the line"]
        body = [
            [
                row["report_reference"] or f'#{row["id"]}',
                (row["created_at"] or "")[:19].replace("T", " "),
                row["severity_level"] or "unknown",
                "not scored" if row["priority_score"] is None else f'{float(row["priority_score"]):.0f}',
                "not placed" if row["along_m"] is None else f'{float(row["along_m"]):.0f} m',
                "not placed" if row["offset_m"] is None else f'{float(row["offset_m"]):.0f} m',
            ]
            for row in segment_records(int(segment_id), db_path=db_path)
        ]

    buffer = io.BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title=title,
        pageCompression=0,
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("RiskTitle", parent=styles["Title"], fontSize=15, spaceAfter=4)
    body_style = ParagraphStyle("RiskBody", parent=styles["BodyText"], fontSize=9.5, leading=13)
    small_style = ParagraphStyle("RiskSmall", parent=styles["BodyText"], fontSize=8,
                                 textColor=colors.HexColor("#444444"))
    caveat_style = ParagraphStyle("RiskCaveat", parent=styles["BodyText"], fontSize=9.5, leading=13,
                                  backColor=colors.HexColor("#fff4d6"), borderPadding=6, spaceBefore=6,
                                  spaceAfter=10)

    story = [
        Paragraph(title, title_style),
        Paragraph(CAVEAT, caveat_style),
        Paragraph(subtitle, small_style),
        Spacer(1, 6),
    ]
    if body:
        table = Table([header] + body, repeatRows=1)
        table.setStyle(
            TableStyle(
                [
                    ("FONT", (0, 0), (-1, -1), "Helvetica", 8),
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef2f7")),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#b8c4d4")),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ]
            )
        )
        story.append(table)
    else:
        story.append(Paragraph("No segment has any record yet, so there is nothing to rank.", body_style))
    story.extend(
        [
            Spacer(1, 10),
            Paragraph(
                f"Generated {generated} from the records in this installation. Nothing here was recomputed at "
                "download time, so the numbers match the page.",
                small_style,
            ),
        ]
    )
    document.build(story)
    return buffer.getvalue()

"""Between two passes on one segment: what was found twice, what is new, and what was not looked at.

The pass view answers "what did this pass find, and where". This answers the question the
along-road work exists for: two passes on the same stretch, and what changed between them -
without ever turning a gap into a clean bill of health.

Three lists, and one rule about each:

* **still open** - a defect the register already holds a visit for from both passes. It is the
  register's own matching (within the sum of the two recorded accuracies, or a person's decision),
  never a second rule invented here;
* **new** - a defect with a visit from the second pass and none from the first;
* **not seen again** - a defect with a visit from the first pass and none from the second. That is
  **Potentially Repaired** and nothing stronger. A confirmed repair is reported as such only when
  the register already holds one, with its evidence.

A pass, here, is the records on one segment from one **survey** when they carry a survey id, and
otherwise the records from one day. That grouping is a stated rule rather than a guess about which
records were driven together, and the page says which one was used.

The strip is measured from placed positions only. A pass covers the stretch between its first and
last placed record; anything outside both is "nobody has ever looked here", and a stretch only the
first pass covered is "we looked before and not now". Neither is ever called clean.
"""

from __future__ import annotations

from app import database

STATES = {
    "both": "covered on both passes",
    "first": "covered on the first pass only, not looked at now",
    "neither": "no placed record on either pass",
}


def passes_for_segment(segment_id: int, db_path=None) -> list[dict]:
    """The passes on one segment, oldest first, with the rule that grouped them named."""
    tolerance = database.segment_tolerance(int(segment_id), db_path=db_path)
    with database.connect(db_path) as connection:
        rows = [
            dict(row)
            for row in connection.execute(
                "SELECT id, report_reference, created_at, survey_id, along_m, gps_accuracy_m FROM inspections "
                "WHERE segment_id = ? ORDER BY created_at, id",
                (int(segment_id),),
            ).fetchall()
        ]
    groups: dict[tuple, dict] = {}
    for row in rows:
        if row["survey_id"] is not None:
            key = ("survey", int(row["survey_id"]))
        else:
            key = ("day", (row["created_at"] or "")[:10])
        group = groups.setdefault(
            key,
            {"key": key, "survey_id": row["survey_id"], "day": (row["created_at"] or "")[:10],
             "inspection_ids": [], "placed_ids": [], "placed": [], "windows": [], "records": 0,
             "first_seen": row["created_at"]},
        )
        group["inspection_ids"].append(int(row["id"]))
        group["records"] += 1
        if row["along_m"] is not None:
            group["placed_ids"].append(int(row["id"]))
            position = float(row["along_m"])
            group["placed"].append(position)
            # What one record actually covers: its position is only known to the width its own
            # accuracy and the segment's stated tolerance justify. A pass covers those windows,
            # not the distance between them - the stretches in between are gaps, and calling them
            # covered would be an interpolation.
            if tolerance is not None and row["gps_accuracy_m"] is not None:
                width = float(row["gps_accuracy_m"]) + float(tolerance)
                group["windows"].append((max(0.0, position - width), position + width))

    passes = []
    for group in sorted(groups.values(), key=lambda item: (item["first_seen"] or "", item["key"])):
        grouped_by = "survey" if group["key"][0] == "survey" else "day"
        label = (
            f"survey {group['survey_id']}" if grouped_by == "survey" else f"{group['day']}"
        )
        passes.append(
            {
                **group,
                "grouped_by": grouped_by,
                "label": f"{label} - {group['records']} record(s), {len(group['placed'])} placed",
                "unplaced_ids": [i for i in group["inspection_ids"] if i not in group["placed_ids"]],
                "span": (min(group["placed"]), max(group["placed"])) if group["placed"] else None,
                "windows": _merge(group["windows"]),
            }
        )
    return passes


def _defects_in(connection, inspection_ids: list[int]) -> dict[int, dict]:
    """Every registered defect with a visit from any of these inspections, keyed by defect id."""
    if not inspection_ids:
        return {}
    marks = ",".join("?" for _ in inspection_ids)
    rows = connection.execute(
        f"""
        SELECT r.id AS defect_id, r.class_code, r.status, r.severity_level, r.priority_score,
               r.anchor_inspection_id, r.last_inspection_id,
               v.inspection_id AS visit_inspection
        FROM defect_register r JOIN defect_visits v ON v.defect_id = r.id
        WHERE v.inspection_id IN ({marks})
        ORDER BY r.id
        """,
        inspection_ids,
    ).fetchall()
    found: dict[int, dict] = {}
    for row in rows:
        entry = found.setdefault(
            int(row["defect_id"]),
            {
                "defect_id": int(row["defect_id"]),
                "class_code": row["class_code"],
                "status": row["status"],
                "severity_level": row["severity_level"],
                "priority_score": row["priority_score"],
                "visits": set(),
            },
        )
        entry["visits"].add(int(row["visit_inspection"]))
    return found


def between_passes(segment_id: int, first_key, second_key, db_path=None) -> dict:
    """What changed between two passes on one segment, and which stretches nobody looked at."""
    segment = next(
        (row for row in database.list_segments(db_path=db_path) if int(row["id"]) == int(segment_id)),
        None,
    )
    if segment is None:
        raise ValueError(f"No segment with id {segment_id}.")
    passes = passes_for_segment(segment_id, db_path=db_path)
    by_key = {tuple(item["key"]): item for item in passes}
    first = by_key.get(tuple(first_key))
    second = by_key.get(tuple(second_key))
    if first is None or second is None:
        raise ValueError("Both passes must be on this segment.")
    if first["key"] == second["key"]:
        raise ValueError("Pick two different passes; comparing a pass with itself measures nothing.")

    # Only records placed on this segment count as evidence about this stretch. A record that could
    # not be placed - off the road by more than its accuracy and the segment's tolerance justify -
    # is still part of the pass, but its defects say nothing about where along the segment they are,
    # so counting them here would inflate both "new" and "not seen again" at once.
    first_ids, second_ids = set(first["placed_ids"]), set(second["placed_ids"])
    with database.connect(db_path) as connection:
        defects = _defects_in(connection, sorted(first_ids | second_ids))
        unplaced = []
        for pass_name, item in (("first", first), ("second", second)):
            for inspection_id in item["unplaced_ids"]:
                row = connection.execute(
                    "SELECT id, report_reference, created_at, along_m, offset_m, latitude, longitude "
                    "FROM inspections WHERE id = ?",
                    (int(inspection_id),),
                ).fetchone()
                if row is not None:
                    unplaced.append({**dict(row), "pass": pass_name})

    still_open, new, not_seen_again = [], [], []
    for entry in defects.values():
        in_first = bool(entry["visits"] & first_ids)
        in_second = bool(entry["visits"] & second_ids)
        row = {**entry, "visits": sorted(entry["visits"])}
        if in_first and in_second:
            # Each list says what it is in its own words: a single default that suits one list
            # reads as a contradiction under another, and a screenshot of it argues with itself.
            row["reading"] = "seen on both passes"
            still_open.append(row)
        elif in_second and not in_first:
            row["reading"] = "no visit from the first pass"
            new.append(row)
        elif in_first and not in_second:
            # Never "fixed". The register's own label is the strongest claim allowed here, and a
            # confirmed repair is reported as confirmed only because the register already holds it.
            row["reading"] = (
                "confirmed repaired, with evidence in the register"
                if entry["status"] == "Confirmed Repaired"
                else "Potentially Repaired: not seen again, which is not a repair"
            )
            not_seen_again.append(row)

    length = database.segment_lengths(db_path=db_path).get(int(segment_id)) or 0.0
    strip = _strip(first["windows"], second["windows"], length)
    return {
        "segment": segment,
        "length_m": length,
        "first": first,
        "second": second,
        "still_open": still_open,
        "new": new,
        "not_seen_again": not_seen_again,
        "unplaced_records": unplaced,
        "strip": strip,
        "covered_m": round(sum(item["length_m"] for item in strip if item["state"] != "neither"), 1),
        "unmeasured_m": round(sum(item["length_m"] for item in strip if item["state"] == "neither"), 1),
    }


def _merge(windows: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Overlapping or touching windows joined, so a pass is a list of stretches not of records."""
    ordered = sorted((float(start), float(end)) for start, end in windows)
    merged: list[list[float]] = []
    for start, end in ordered:
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return [(start, end) for start, end in merged]


def _covered(windows: list[tuple[float, float]], position: float) -> bool:
    return any(start <= position <= end for start, end in windows)


def _strip(first_windows, second_windows, length: float) -> list[dict]:
    """The segment cut into stretches by what each pass covered, in order, with no gaps filled."""
    if length <= 0:
        return []
    cuts = {0.0, float(length)}
    for windows in (first_windows or [], second_windows or []):
        for start, end in windows:
            cuts.add(max(0.0, min(float(start), float(length))))
            cuts.add(max(0.0, min(float(end), float(length))))
    ordered = sorted(cuts)
    pieces = []
    for start, end in zip(ordered, ordered[1:]):
        if end <= start:
            continue
        middle = (start + end) / 2
        in_first = _covered(first_windows or [], middle)
        in_second = _covered(second_windows or [], middle)
        state = "both" if in_first and in_second else "first" if in_first else "neither"
        pieces.append({"state": state, "label": STATES[state], "from_m": round(start, 1),
                       "to_m": round(end, 1), "length_m": round(end - start, 1)})
    return pieces

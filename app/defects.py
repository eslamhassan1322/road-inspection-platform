"""The defect register: one row per defect, its visits, its status and its history.

Why this module exists: the old register was one row per (location text, class). That
answered "how long has something been open at this place", but it could not answer the
question a maintenance crew actually asks - *is this the same pothole I saw last month?*
- and it merged two potholes of the same class on the same street into one row.

Five rules shape this module, and each one is a rule the project owner set:

1. **Identity is not a location string.** A defect is a row with its own identity, an
   anchor coordinate taken from the first sighting, and a list of visits.
2. **An automatic match needs evidence.** Two fixes may describe the same defect only
   when the distance between them is within the sum of their recorded accuracies. If
   either accuracy is unknown, the system does not choose a distance; it proposes.
3. **Without evidence, a person decides.** A proposal is shown with its distance and
   the reason it was not automatic, and a manual link records who made it.
4. **The anchor never moves.** A later visit adds evidence; it does not rewrite where
   the defect is. Nothing here invents a coordinate.
5. **A defect that stops being seen is not a defect that was repaired.** Losing sight
   of it makes it "Potentially Repaired" and nothing more. "Confirmed Repaired" needs
   a person and a piece of evidence, and the status history is append-only, enforced by
   triggers in the schema rather than by good intentions.

The five statuses are New, Existing, Under Review, Potentially Repaired and Confirmed
Repaired. "Open" for the dashboard means the first three.
"""

from __future__ import annotations

import json

import uuid
from datetime import datetime, timezone
from pathlib import Path

from app import geo

STATUSES = ("New", "Existing", "Under Review", "Potentially Repaired", "Confirmed Repaired")
OPEN_STATUSES = ("New", "Existing", "Under Review")
CLOSED_STATUSES = ("Potentially Repaired", "Confirmed Repaired")

# How far a candidate may be from a new sighting and still be worth showing to a
# person. This is a proposal radius, not a match rule: nothing is linked at this
# distance without somebody saying so.
PROPOSAL_RADIUS_M = 200.0

STATUS_MEANING = {
    "New": "seen once, and nobody has looked at it since",
    "Existing": "seen again in a later inspection",
    "Under Review": "a person is looking at it",
    "Potentially Repaired": "not seen in a later inspection at the same place; nobody has confirmed a repair",
    "Confirmed Repaired": "a person confirmed the repair and attached evidence",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _connect(db_path):
    from app import database

    return database.connect(db_path)


# ---------------------------------------------------------------------------
# status history
# ---------------------------------------------------------------------------
def append_event(
    connection,
    defect_id: int,
    from_status: str | None,
    to_status: str,
    changed_by: str,
    note: str | None = None,
    evidence: str | None = None,
) -> None:
    """Write one status change. There is no update and no delete for these rows."""
    if to_status not in STATUSES:
        raise ValueError(f"{to_status!r} is not one of the five statuses: {STATUSES}")
    if not (changed_by or "").strip():
        raise ValueError("A status change needs a name: an unnamed change cannot be audited.")
    connection.execute(
        "INSERT INTO defect_events (defect_id, from_status, to_status, changed_at, changed_by, note, evidence) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (defect_id, from_status, to_status, _now(), changed_by.strip(), note, evidence),
    )


def set_status(
    defect_id: int,
    status: str,
    changed_by: str,
    note: str | None = None,
    evidence: str | None = None,
    db_path: Path | str | None = None,
) -> dict:
    """Move a defect to another status, appending the change to its history.

    "Confirmed Repaired" is refused without evidence: a date passing, or a button
    being pressed, is not a repair.
    """
    if status == "Confirmed Repaired" and not (evidence or "").strip():
        raise ValueError(
            "A confirmed repair needs evidence: what was seen, a crew report, or a photo of the repaired surface."
        )
    with _connect(db_path) as connection:
        row = connection.execute("SELECT * FROM defect_register WHERE id = ?", (defect_id,)).fetchone()
        if row is None:
            raise ValueError(f"No defect with id {defect_id}.")
        append_event(connection, defect_id, row["status"], status, changed_by, note, evidence)
        connection.execute(
            """
            UPDATE defect_register
               SET status = ?,
                   repaired_at = CASE WHEN ? = 'Confirmed Repaired' THEN ? ELSE repaired_at END,
                   repaired_by = CASE WHEN ? = 'Confirmed Repaired' THEN ? ELSE repaired_by END,
                   repair_evidence = CASE WHEN ? = 'Confirmed Repaired' THEN ? ELSE repair_evidence END
             WHERE id = ?
            """,
            (status, status, _now(), status, changed_by.strip(), status, evidence, defect_id),
        )
    return {"defect_id": defect_id, "from_status": row["status"], "to_status": status}


def confirm_repair(
    defect_id: int,
    reviewer: str,
    note: str,
    evidence: str,
    db_path: Path | str | None = None,
) -> dict:
    """Confirm that a defect was repaired, with the evidence attached."""
    if not (note or "").strip():
        raise ValueError("A confirmed repair needs a note saying what was done.")
    return set_status(
        defect_id,
        "Confirmed Repaired",
        changed_by=reviewer,
        note=note,
        evidence=evidence,
        db_path=db_path,
    )


# ---------------------------------------------------------------------------
# matching
# ---------------------------------------------------------------------------
def _candidates(connection, class_code: str, latitude: float, longitude: float) -> list[dict]:
    """Defects of the same class near a coordinate, with the distance to each."""
    rows = connection.execute(
        """
        SELECT * FROM defect_register
         WHERE class_code = ?
           AND status <> 'Confirmed Repaired'
           AND anchor_latitude IS NOT NULL AND anchor_longitude IS NOT NULL
        """,
        (class_code,),
    ).fetchall()
    found = []
    for row in rows:
        distance = geo.distance_m(latitude, longitude, row["anchor_latitude"], row["anchor_longitude"])
        if distance <= PROPOSAL_RADIUS_M:
            entry = dict(row)
            entry["distance_m"] = round(distance, 1)
            found.append(entry)
    return sorted(found, key=lambda item: item["distance_m"])


def find_automatic_match(connection, class_code: str, latitude, longitude, accuracy_m):
    """The one defect this sighting is provably the same as, or a reason it is not.

    Returns ``(defect, None)`` for a justified match, or ``(None, reason)``. A reason
    is always produced, so the interface can say why nothing matched instead of
    silently creating a duplicate.
    """
    if latitude is None or longitude is None:
        return None, "this record has no coordinate, so it cannot be matched by position"
    if accuracy_m is None:
        return None, "this record has no recorded accuracy, so no distance can be justified"

    candidates = _candidates(connection, class_code, float(latitude), float(longitude))
    if not candidates:
        return None, "no defect of this class within the proposal radius"

    justified = []
    for candidate in candidates:
        allowed = geo.allowed_match_distance_m(candidate["anchor_accuracy_m"], accuracy_m)
        if allowed is not None and candidate["distance_m"] <= allowed:
            justified.append((candidate, allowed))

    if len(justified) == 1:
        return justified[0][0], None
    if len(justified) > 1:
        return None, (
            f"{len(justified)} existing defects are within the distance these accuracies justify; "
            "the system will not choose between them"
        )
    nearest = candidates[0]
    if nearest["anchor_accuracy_m"] is None:
        return None, (
            f"the nearest defect of this class is {nearest['distance_m']:.0f} m away but its fix has no "
            "recorded accuracy, so no distance is justified"
        )
    allowed = geo.allowed_match_distance_m(nearest["anchor_accuracy_m"], accuracy_m)
    return None, (
        f"the nearest defect of this class is {nearest['distance_m']:.0f} m away, further than the "
        f"{allowed:.0f} m these two accuracies justify"
    )


def _add_visit(connection, defect_id, inspection, match_kind, matched_by, distance_m=None, note=None) -> None:
    connection.execute(
        """
        INSERT INTO defect_visits (
            defect_id, inspection_id, seen_at, match_kind, distance_m, matched_by,
            latitude, longitude, accuracy_m, gps_source, note
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            defect_id,
            inspection["id"],
            inspection["created_at"],
            match_kind,
            distance_m,
            matched_by,
            inspection["latitude"],
            inspection["longitude"],
            inspection["gps_accuracy_m"],
            inspection["gps_source"],
            note,
        ),
    )


# ---------------------------------------------------------------------------
# the entry point, called when an inspection is saved
# ---------------------------------------------------------------------------
def register_inspection(inspection_id: int, db_path: Path | str | None = None) -> dict:
    """Record this inspection's defects in the register. Returns what happened.

    Called from ``database.save_inspection``, so no code path can store an inspection
    without updating the register.
    """
    report = {"created": 0, "matched": 0, "proposals": 0, "reasons": [], "defect_ids": []}
    with _connect(db_path) as connection:
        inspection = connection.execute("SELECT * FROM inspections WHERE id = ?", (inspection_id,)).fetchone()
        if inspection is None:
            return report
        classes = connection.execute(
            "SELECT DISTINCT class_code FROM detections WHERE inspection_id = ? ORDER BY class_code",
            (inspection_id,),
        ).fetchall()
        if not classes:
            return report

        for row in classes:
            class_code = row["class_code"]
            match, reason = find_automatic_match(
                connection, class_code, inspection["latitude"], inspection["longitude"], inspection["gps_accuracy_m"]
            )
            if match is not None:
                _add_visit(
                    connection,
                    match["id"],
                    inspection,
                    match_kind="automatic",
                    matched_by="system",
                    distance_m=match["distance_m"],
                    note=f"matched within the {geo.allowed_match_distance_m(match['anchor_accuracy_m'], inspection['gps_accuracy_m']):.0f} m these accuracies justify",
                )
                # A person's "Under Review" is not undone by the detector seeing it again.
                new_status = match["status"] if match["status"] == "Under Review" else "Existing"
                if new_status != match["status"]:
                    append_event(connection, match["id"], match["status"], new_status, "system",
                                 note=f"seen again in inspection {inspection_id}")
                connection.execute(
                    """
                    UPDATE defect_register
                       SET status = ?, last_seen_at = ?, last_inspection_id = ?,
                           severity_level = ?, severity_score = ?, priority_score = ?
                     WHERE id = ?
                    """,
                    (
                        new_status,
                        inspection["created_at"],
                        inspection_id,
                        inspection["severity_level"],
                        inspection["severity_score"],
                        inspection["priority_score"],
                        match["id"],
                    ),
                )
                report["matched"] += 1
                report["defect_ids"].append(match["id"])
                continue

            defect_uid = uuid.uuid4().hex
            cursor = connection.execute(
                """
                INSERT INTO defect_register (
                    defect_uid, class_code, location_key, location_display,
                    anchor_latitude, anchor_longitude, anchor_accuracy_m, anchor_source, anchor_inspection_id,
                    status, first_seen_at, last_seen_at, last_inspection_id,
                    severity_level, severity_score, priority_score, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'New', ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    defect_uid,
                    class_code,
                    inspection["location_key"],
                    inspection["location"],
                    inspection["latitude"],
                    inspection["longitude"],
                    inspection["gps_accuracy_m"],
                    inspection["gps_source"],
                    inspection_id,
                    inspection["created_at"],
                    inspection["created_at"],
                    inspection_id,
                    inspection["severity_level"],
                    inspection["severity_score"],
                    inspection["priority_score"],
                    _now(),
                ),
            )
            defect_id = int(cursor.lastrowid)
            _add_visit(connection, defect_id, inspection, match_kind="first-sighting", matched_by="system",
                       note=reason)
            append_event(connection, defect_id, None, "New", "system",
                         note=f"first seen in inspection {inspection_id}. Not matched: {reason}")
            report["created"] += 1
            report["defect_ids"].append(defect_id)
            if reason:
                report["reasons"].append(reason)

    report["proposals"] = len(proposals_for_inspection(inspection_id, db_path=db_path))
    return report


def proposals_for_inspection(
    inspection_id: int,
    radius_m: float = PROPOSAL_RADIUS_M,
    db_path: Path | str | None = None,
) -> list[dict]:
    """Defects a person should look at before accepting this inspection's new defects.

    These are the near misses: same class, within the proposal radius, but not close
    enough - or not accurate enough - to match automatically.
    """
    with _connect(db_path) as connection:
        inspection = connection.execute("SELECT * FROM inspections WHERE id = ?", (inspection_id,)).fetchone()
        if inspection is None or inspection["latitude"] is None:
            return []
        decided = set()
        for row in connection.execute(
            "SELECT new_defect_id, candidate_id FROM defect_proposal_decisions"
        ).fetchall():
            # A proposal is a pair, not a direction: the same two defects must not come
            # back the other way round after somebody has judged them.
            decided.add((int(row["new_defect_id"]), int(row["candidate_id"])))
            decided.add((int(row["candidate_id"]), int(row["new_defect_id"])))
        created = connection.execute(
            """
            SELECT d.id AS defect_id FROM defect_visits v
              JOIN defect_register d ON d.id = v.defect_id
             WHERE v.inspection_id = ? AND v.match_kind = 'first-sighting'
            """,
            (inspection_id,),
        ).fetchall()
        if not created:
            return []
        proposals = []
        for row in created:
            defect = connection.execute("SELECT * FROM defect_register WHERE id = ?", (row["defect_id"],)).fetchone()
            for candidate in _candidates(connection, defect["class_code"], inspection["latitude"], inspection["longitude"]):
                if candidate["id"] == defect["id"]:
                    continue
                if (int(defect["id"]), int(candidate["id"])) in decided:
                    continue
                proposals.append(
                    {
                        "new_defect_id": defect["id"],
                        "candidate_id": candidate["id"],
                        "class_code": defect["class_code"],
                        "distance_m": candidate["distance_m"],
                        "candidate_status": candidate["status"],
                        "candidate_first_seen": candidate["first_seen_at"],
                        "allowed_m": geo.allowed_match_distance_m(
                            candidate["anchor_accuracy_m"], inspection["gps_accuracy_m"]
                        ),
                        "candidate_accuracy_m": candidate["anchor_accuracy_m"],
                        "new_accuracy_m": inspection["gps_accuracy_m"],
                    }
                )
        return proposals


def open_proposals(limit: int = 25, inspections: int = 40, db_path=None) -> list[dict]:
    """Proposed matches a person has not judged yet, newest inspection first.

    A proposal exists because the recorded accuracies could not separate two defects. It
    is not a match: nothing is linked until somebody says so, and the answer is kept.
    """
    with _connect(db_path) as connection:
        rows = connection.execute(
            "SELECT id, report_reference, created_at FROM inspections ORDER BY id DESC LIMIT ?", (int(inspections),)
        ).fetchall()
    found: list[dict] = []
    seen: set[frozenset[int]] = set()
    for row in rows:
        for proposal in proposals_for_inspection(int(row["id"]), db_path=db_path):
            pair = frozenset({int(proposal["new_defect_id"]), int(proposal["candidate_id"])})
            if pair in seen:
                # The same two defects can be proposed from either side. A person should
                # see the pair once, not once per direction.
                continue
            seen.add(pair)
            proposal["inspection_id"] = int(row["id"])
            proposal["inspection_reference"] = row["report_reference"]
            proposal["inspection_created_at"] = row["created_at"]
            found.append(proposal)
            if len(found) >= limit:
                return found
    return found


def record_proposal_decision(
    new_defect_id: int,
    candidate_id: int,
    decision: str,
    decided_by: str,
    note: str | None = None,
    db_path=None,
) -> dict:
    """Record what a person decided about one proposed match, and act on it.

    ``same`` merges the new defect into the candidate through the existing merge path, so
    the visits move and both defects keep an append-only event saying who decided it.
    ``different`` records the refusal and changes nothing else. Either way the pair is
    never proposed again.
    """
    if decision not in {"same", "different"}:
        raise ValueError("A proposal decision is 'same' or 'different'.")
    who = (decided_by or "").strip()
    if not who:
        raise ValueError("A proposal decision needs a name: an unnamed decision cannot be audited.")
    if decision == "same" and not (note or "").strip():
        raise ValueError("Saying two defects are the same needs a note saying what was seen.")
    with _connect(db_path) as connection:
        already = connection.execute(
            "SELECT decision FROM defect_proposal_decisions "
            "WHERE (new_defect_id = ? AND candidate_id = ?) OR (new_defect_id = ? AND candidate_id = ?)",
            (int(new_defect_id), int(candidate_id), int(candidate_id), int(new_defect_id)),
        ).fetchone()
        if already is not None:
            raise ValueError(f"This pair was already decided: {already['decision']}.")
        new_defect = connection.execute(
            "SELECT * FROM defect_register WHERE id = ?", (int(new_defect_id),)
        ).fetchone()
        candidate = connection.execute(
            "SELECT * FROM defect_register WHERE id = ?", (int(candidate_id),)
        ).fetchone()
        if new_defect is None or candidate is None:
            raise ValueError("Both defects have to exist for a proposal to be decided.")

    result: dict = {"new_defect_id": int(new_defect_id), "candidate_id": int(candidate_id), "decision": decision}
    if decision == "same":
        merged = merge_defects(
            keep_id=int(candidate_id),
            merge_id=int(new_defect_id),
            merged_by=who,
            note=note,
            db_path=db_path,
        )
        result["merge"] = merged
        # The surviving defect has now been seen in a later inspection, which is what
        # "Existing" means. A person's "Under Review" is not undone by this.
        kept = get_defect(int(candidate_id), db_path=db_path) or {}
        if kept.get("status") == "New":
            set_status(
                int(candidate_id),
                "Existing",
                changed_by=who,
                note=f"seen again: the match was accepted from a proposal ({note.strip()})",
                db_path=db_path,
            )
        inspection_id = new_defect["anchor_inspection_id"]
        if inspection_id is not None:
            with _connect(db_path) as connection:
                inspection = connection.execute(
                    "SELECT * FROM inspections WHERE id = ?", (int(inspection_id),)
                ).fetchone()
                if inspection is not None:
                    connection.execute(
                        """
                        UPDATE defect_register
                           SET last_seen_at = ?, last_inspection_id = ?,
                               severity_level = ?, severity_score = ?, priority_score = ?
                         WHERE id = ?
                        """,
                        (
                            inspection["created_at"],
                            int(inspection_id),
                            inspection["severity_level"],
                            inspection["severity_score"],
                            inspection["priority_score"],
                            int(candidate_id),
                        ),
                    )

    with _connect(db_path) as connection:
        connection.execute(
            "INSERT INTO defect_proposal_decisions (new_defect_id, candidate_id, decision, decided_at, decided_by, note) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (int(new_defect_id), int(candidate_id), decision, _now(), who, note),
        )
    return result


def proposal_decisions(limit: int = 50, db_path=None) -> list[dict]:
    """Every decision a person has made about a proposed match, newest first."""
    with _connect(db_path) as connection:
        rows = connection.execute(
            "SELECT * FROM defect_proposal_decisions ORDER BY id DESC LIMIT ?", (int(limit),)
        ).fetchall()
    return [dict(row) for row in rows]


def visits_with_evidence(defect_id: int, db_path=None) -> list[dict]:
    """Each visit with the confidence band and review state of the detection behind it.

    The band is read with the thresholds that record was analysed under, because a stored
    band belongs to those thresholds and not to today's. This adds no status, severity or
    priority of its own: it only says how strong the evidence for a visit was.
    """
    from app import database, review_state, settings, severity

    visits = visits_for(defect_id, db_path=db_path)
    defect = get_defect(defect_id, db_path=db_path) or {}
    class_code = (defect.get("class_code") or "").upper()
    try:
        current = settings.thresholds(db_path=db_path)
    except Exception:  # a settings row that cannot be read must not break the register
        current = {}
    unsupported = tuple(current.get("unsupported_classes") or ())
    out: list[dict] = []
    for visit in visits:
        inspection = database.get_inspection(int(visit["inspection_id"]), db_path=db_path) or {}
        high, medium, source = None, None, "the shipped defaults"
        stamped = inspection.get("bands_json")
        if stamped:
            try:
                payload = json.loads(stamped)
                high, medium = payload.get("high"), payload.get("medium")
                source = "the thresholds stamped on the record"
            except ValueError:
                high, medium, source = None, None, "the shipped defaults"
        if high is None or medium is None:
            high = current.get("high")
            medium = current.get("medium")
        detections = [
            item for item in (inspection.get("detections") or [])
            if (item.get("class_code") or "").upper() == class_code
        ]
        best = max(detections, key=lambda item: float(item.get("confidence") or 0.0)) if detections else None
        row = dict(visit)
        row["band_thresholds"] = {"high": high, "medium": medium, "source": source}
        if best is None:
            row["confidence"] = None
            row["band"] = None
            row["review_label"] = "no detection of this class on the record"
            row["review_reasons"] = []
        else:
            state = review_state.review_state(
                best,
                quality_status=inspection.get("quality_status"),
                unsupported_classes=unsupported,
                thresholds={"high": high, "medium": medium},
            )
            row["confidence"] = float(best.get("confidence") or 0.0)
            row["band"] = state["band"]
            row["review_label"] = state["label"]
            row["review_reasons"] = list(state.get("reason_keys") or [])
            row["review_short"] = state.get("why_short") or ""
        out.append(row)
    return out


def link_manually(
    defect_id: int,
    inspection_id: int,
    matched_by: str,
    note: str | None = None,
    db_path: Path | str | None = None,
) -> dict:
    """Attach an inspection to an existing defect because a person said so.

    This is the path the guardrails require when the evidence is thin. The visit is
    recorded as ``manual`` with the person's name, so the register can always tell an
    automatic match from a human decision.
    """
    if not (matched_by or "").strip():
        raise ValueError("A manual link needs a name: an unnamed decision cannot be audited.")
    with _connect(db_path) as connection:
        defect = connection.execute("SELECT * FROM defect_register WHERE id = ?", (defect_id,)).fetchone()
        if defect is None:
            raise ValueError(f"No defect with id {defect_id}.")
        inspection = connection.execute("SELECT * FROM inspections WHERE id = ?", (inspection_id,)).fetchone()
        if inspection is None:
            raise ValueError(f"No inspection with id {inspection_id}.")
        already = connection.execute(
            "SELECT 1 FROM defect_visits WHERE defect_id = ? AND inspection_id = ?", (defect_id, inspection_id)
        ).fetchone()
        if already:
            return {"defect_id": defect_id, "inspection_id": inspection_id, "linked": False, "reason": "already linked"}

        distance = None
        if (
            inspection["latitude"] is not None
            and defect["anchor_latitude"] is not None
        ):
            distance = round(
                geo.distance_m(
                    inspection["latitude"], inspection["longitude"],
                    defect["anchor_latitude"], defect["anchor_longitude"],
                ),
                1,
            )
        _add_visit(connection, defect_id, inspection, match_kind="manual", matched_by=matched_by.strip(),
                   distance_m=distance, note=note)
        new_status = defect["status"] if defect["status"] == "Under Review" else "Existing"
        if new_status != defect["status"]:
            append_event(connection, defect_id, defect["status"], new_status, matched_by.strip(),
                         note=f"linked by hand to inspection {inspection_id}")
        connection.execute(
            """
            UPDATE defect_register
               SET status = ?, last_seen_at = ?, last_inspection_id = ?,
                   severity_level = ?, severity_score = ?, priority_score = ?
             WHERE id = ?
            """,
            (
                new_status,
                inspection["created_at"],
                inspection_id,
                inspection["severity_level"],
                inspection["severity_score"],
                inspection["priority_score"],
                defect_id,
            ),
        )
        # If this inspection created its own defect a moment ago, that row is now a
        # duplicate. It is not deleted - the register keeps what happened - it is
        # marked as merged into the surviving defect and drops out of the counts.
        duplicate = connection.execute(
            "SELECT * FROM defect_register WHERE anchor_inspection_id = ? AND id <> ? AND merged_into_id IS NULL",
            (inspection_id, defect_id),
        ).fetchone()
        merged_from = None
        if duplicate is not None:
            merged_from = int(duplicate["id"])
            connection.execute(
                "UPDATE defect_visits SET defect_id = ? WHERE defect_id = ?", (defect_id, merged_from)
            )
            connection.execute(
                "UPDATE defect_register SET merged_into_id = ? WHERE id = ?", (defect_id, merged_from)
            )
            append_event(
                connection, merged_from, duplicate["status"], duplicate["status"], matched_by.strip(),
                note=f"merged into defect {defect_id} by {matched_by.strip()}: a person said these are the same defect",
            )
    return {
        "defect_id": defect_id,
        "inspection_id": inspection_id,
        "linked": True,
        "distance_m": distance,
        "merged_from": merged_from,
    }


def mark_potentially_repaired(defect_id: int, changed_by: str, note: str, db_path=None) -> dict:
    """A later inspection did not find this defect. That is not a repair."""
    return set_status(defect_id, "Potentially Repaired", changed_by=changed_by, note=note, db_path=db_path)


# ---------------------------------------------------------------------------
# reading
# ---------------------------------------------------------------------------
def merge_defects(
    keep_id: int,
    merge_id: int,
    merged_by: str,
    note: str,
    db_path: Path | str | None = None,
) -> dict:
    """Record that two defects are one, after a person has said so.

    Nothing is deleted. The visits move to the defect that survives, the other row keeps
    its own history and is marked as merged into it, and both rows get an event naming who
    decided and why. This is the only way two identities become one - never a distance.
    """
    who = (merged_by or "").strip()
    if not who:
        raise ValueError("A merge needs the name of the person who decided it.")
    if not (note or "").strip():
        raise ValueError("A merge needs a note saying what was seen.")
    if int(keep_id) == int(merge_id):
        raise ValueError("A defect cannot be merged into itself.")
    with _connect(db_path) as connection:
        keep = connection.execute("SELECT * FROM defect_register WHERE id = ?", (int(keep_id),)).fetchone()
        merge = connection.execute("SELECT * FROM defect_register WHERE id = ?", (int(merge_id),)).fetchone()
        if keep is None or merge is None:
            raise ValueError("Both defects have to exist to be merged.")
        if keep["merged_into_id"] is not None or merge["merged_into_id"] is not None:
            raise ValueError("One of these defects has already been merged into another.")
        if keep["class_code"] != merge["class_code"]:
            raise ValueError("Two defects of different classes are not the same defect.")
        connection.execute("UPDATE defect_visits SET defect_id = ? WHERE defect_id = ?", (int(keep_id), int(merge_id)))
        connection.execute("UPDATE defect_register SET merged_into_id = ? WHERE id = ?", (int(keep_id), int(merge_id)))
        append_event(connection, int(merge_id), merge["status"], merge["status"], who,
                     note=f"merged into defect {int(keep_id)}: {note.strip()}")
        append_event(connection, int(keep_id), keep["status"], keep["status"], who,
                     note=f"absorbed defect {int(merge_id)}: {note.strip()}")
    return {"kept": int(keep_id), "merged": int(merge_id), "by": who}


def open_defects(limit: int = 50, severity: str | None = None, db_path=None) -> list[dict]:
    """Defects that are still open, oldest first, with the days each has been open."""
    placeholders = ",".join("?" for _ in OPEN_STATUSES)
    clauses = [f"status IN ({placeholders})", "merged_into_id IS NULL"]
    params: list = list(OPEN_STATUSES)
    if severity:
        clauses.append("severity_level = ?")
        params.append(severity)
    params.append(limit)
    with _connect(db_path) as connection:
        rows = connection.execute(
            f"""
            SELECT *, CAST(julianday('now') - julianday(first_seen_at) AS INTEGER) AS days_open
              FROM defect_register
             WHERE {' AND '.join(clauses)}
             ORDER BY days_open DESC, priority_score DESC
             LIMIT ?
            """,
            params,
        ).fetchall()
    return [dict(row) for row in rows]


def all_defects(status: str | None = None, limit: int = 200, db_path=None) -> list[dict]:
    """Registered defects, newest sighting first, with merged duplicates left out."""
    clauses = ["merged_into_id IS NULL"]
    params: list = []
    if status:
        clauses.append("status = ?")
        params.append(status)
    params.append(limit)
    with _connect(db_path) as connection:
        rows = connection.execute(
            f"SELECT * FROM defect_register WHERE {' AND '.join(clauses)} "
            "ORDER BY last_seen_at DESC, id DESC LIMIT ?",
            params,
        ).fetchall()
    return [dict(row) for row in rows]


def defect_counts(db_path=None) -> dict:
    """How many defects sit in each status, for the dashboard."""
    with _connect(db_path) as connection:
        rows = connection.execute(
            "SELECT status, COUNT(*) AS count FROM defect_register "
            "WHERE merged_into_id IS NULL GROUP BY status"
        ).fetchall()
    counts = {status: 0 for status in STATUSES}
    for row in rows:
        counts[row["status"]] = int(row["count"])
    counts["open"] = sum(counts[status] for status in OPEN_STATUSES)
    counts["closed"] = sum(counts[status] for status in CLOSED_STATUSES)
    return counts


def visits_for(defect_id: int, db_path=None) -> list[dict]:
    with _connect(db_path) as connection:
        rows = connection.execute(
            "SELECT * FROM defect_visits WHERE defect_id = ? ORDER BY seen_at, id", (defect_id,)
        ).fetchall()
    return [dict(row) for row in rows]


def history_for(defect_id: int, db_path=None) -> list[dict]:
    with _connect(db_path) as connection:
        rows = connection.execute(
            "SELECT * FROM defect_events WHERE defect_id = ? ORDER BY changed_at, id", (defect_id,)
        ).fetchall()
    return [dict(row) for row in rows]


def get_defect(defect_id: int, db_path=None) -> dict | None:
    with _connect(db_path) as connection:
        row = connection.execute("SELECT * FROM defect_register WHERE id = ?", (defect_id,)).fetchone()
    return dict(row) if row else None

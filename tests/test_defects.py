"""Tests for the defect register: identity, matching, statuses and the audit trail.

These encode the four guardrails the project owner set for this change:

* the proximity rule never creates or moves a coordinate;
* two records without a trustworthy fix do not match automatically - a person does it;
* a status history is append-only, and the database itself refuses to rewrite it;
* a defect that stops being seen is not a defect that was repaired.
"""

from __future__ import annotations

import sqlite3

import pytest

from app import database, defects, geo


def _save(db_path, *, latitude=30.0500, longitude=31.2400, accuracy=8.0, classes=("D40",), created_at=None,
          location="Ring Road", source="device", district=None):
    record = {
        "source_type": "image",
        "source_name": "photo.jpg",
        "location": location,
        "severity_level": "Medium",
        "severity_score": 40.0,
        "severity_reasons": [],
        "latitude": latitude,
        "longitude": longitude,
        "gps_source": source if latitude is not None else None,
        "gps_accuracy_m": accuracy if latitude is not None else None,
        "district": district,
    }
    if created_at:
        record["created_at"] = created_at
    detections = [
        {
            "class_code": code,
            "confidence": 0.7,
            "x1": 1.0,
            "y1": 1.0,
            "x2": 20.0,
            "y2": 20.0,
            "area_ratio": 0.01,
        }
        for code in classes
    ]
    return database.save_inspection(record, detections, db_path=db_path)


def _defect(db_path, defect_id=None):
    rows = [row for row in database.all_defects(limit=100, db_path=db_path) if row["merged_into_id"] is None]
    if defect_id is not None:
        return next(row for row in rows if row["id"] == defect_id)
    return rows[0]


# -- identity and the anchor -------------------------------------------------
def test_the_first_sighting_creates_a_defect_with_an_anchor(tmp_path):
    db = tmp_path / "register.db"
    database.init_db(db)
    inspection = _save(db)

    defect = _defect(db)
    assert defect["status"] == "New"
    assert defect["anchor_latitude"] == pytest.approx(30.05)
    assert defect["anchor_longitude"] == pytest.approx(31.24)
    assert defect["anchor_accuracy_m"] == pytest.approx(8.0)
    assert defect["anchor_inspection_id"] == inspection

    visits = database.defect_visits(defect["id"], db_path=db)
    assert len(visits) == 1
    assert visits[0]["match_kind"] == "first-sighting"
    assert visits[0]["inspection_id"] == inspection


def test_two_potholes_of_one_class_on_one_street_are_two_defects(tmp_path):
    """The old register merged them into one row because it keyed on the location text."""
    db = tmp_path / "two.db"
    database.init_db(db)
    _save(db, latitude=30.0500, longitude=31.2400)
    _save(db, latitude=30.0520, longitude=31.2420)  # about 260 m away
    assert len(database.all_defects(limit=50, db_path=db)) == 2
    assert database.defect_counts(db_path=db)["New"] == 2


def test_the_anchor_never_moves(tmp_path):
    db = tmp_path / "anchor.db"
    database.init_db(db)
    _save(db, latitude=30.0500, longitude=31.2400, accuracy=10.0)
    for offset in (0.00005, 0.00010, 0.00015):  # 5, 10, 15 m north
        _save(db, latitude=30.0500 + offset, longitude=31.2400, accuracy=10.0)

    rows = database.all_defects(limit=50, db_path=db)
    assert len(rows) == 1, "all four sightings should be the same defect"
    assert rows[0]["anchor_latitude"] == pytest.approx(30.0500), "the anchor moved"
    assert len(database.defect_visits(rows[0]["id"], db_path=db)) == 4


# -- the matching rule -------------------------------------------------------
def test_a_sighting_within_the_justified_distance_matches_automatically(tmp_path):
    db = tmp_path / "match.db"
    database.init_db(db)
    _save(db, latitude=30.0500, longitude=31.2400, accuracy=8.0)
    # about 11 m north: inside the 16 m that two 8 m accuracies justify
    _save(db, latitude=30.0501, longitude=31.2400, accuracy=8.0)

    rows = database.all_defects(limit=50, db_path=db)
    assert len(rows) == 1
    assert rows[0]["status"] == "Existing"
    visits = database.defect_visits(rows[0]["id"], db_path=db)
    assert [visit["match_kind"] for visit in visits] == ["first-sighting", "automatic"]
    assert visits[1]["distance_m"] == pytest.approx(11.1, abs=0.5)


def test_a_sighting_further_than_the_accuracies_justify_does_not_match(tmp_path):
    db = tmp_path / "far.db"
    database.init_db(db)
    _save(db, latitude=30.0500, longitude=31.2400, accuracy=8.0)
    # about 44 m north: outside the 16 m the accuracies justify
    _save(db, latitude=30.0504, longitude=31.2400, accuracy=8.0)

    rows = database.all_defects(limit=50, db_path=db)
    assert len(rows) == 2, "a weak fix must not be stretched to cover a real distance"
    assert {row["status"] for row in rows} == {"New"}


def test_a_record_without_an_accuracy_never_matches_automatically(tmp_path):
    db = tmp_path / "no-accuracy.db"
    database.init_db(db)
    _save(db, latitude=30.0500, longitude=31.2400, accuracy=8.0)
    _save(db, latitude=30.0500, longitude=31.2400, accuracy=None)

    rows = database.all_defects(limit=50, db_path=db)
    assert len(rows) == 2
    reasons = [
        event["note"]
        for row in rows
        for event in database.defect_history(row["id"], db_path=db)
        if event["to_status"] == "New"
    ]
    assert any("no recorded accuracy" in (reason or "") for reason in reasons)


def test_a_record_without_a_coordinate_never_matches_automatically(tmp_path):
    db = tmp_path / "no-fix.db"
    database.init_db(db)
    _save(db, latitude=30.0500, longitude=31.2400, accuracy=8.0)
    _save(db, latitude=None, longitude=None)

    assert len(database.all_defects(limit=50, db_path=db)) == 2


def test_two_candidates_within_range_are_not_chosen_between(tmp_path):
    db = tmp_path / "ambiguous.db"
    database.init_db(db)
    # Two separate defects 60 m apart with 20 m accuracies: 60 m is further than the
    # 40 m those accuracies justify, so they stay two defects.
    _save(db, latitude=30.05000, longitude=31.24000, accuracy=20.0)
    _save(db, latitude=30.05054, longitude=31.24000, accuracy=20.0)
    # A third sighting halfway between them is 30 m from each, inside the 40 m that
    # either pair justifies: the system must refuse to pick one.
    _save(db, latitude=30.05027, longitude=31.24000, accuracy=20.0)

    rows = database.all_defects(limit=50, db_path=db)
    assert len(rows) == 3, "the system must not choose between two justified candidates"
    notes = [
        event["note"]
        for row in rows
        for event in database.defect_history(row["id"], db_path=db)
    ]
    assert any("will not choose" in (note or "") for note in notes)


def test_proposals_show_the_near_misses_to_a_person(tmp_path):
    db = tmp_path / "proposal.db"
    database.init_db(db)
    _save(db, latitude=30.0500, longitude=31.2400, accuracy=8.0)
    # 44 m away: too far to match, close enough to be worth showing
    inspection = _save(db, latitude=30.0504, longitude=31.2400, accuracy=8.0)

    proposals = database.defect_proposals(inspection, db_path=db)
    assert proposals, "the near miss should be proposed"
    assert proposals[0]["distance_m"] == pytest.approx(44.4, abs=1.0)
    assert proposals[0]["allowed_m"] == pytest.approx(16.0)


# -- a person's decision -----------------------------------------------------
def test_a_manual_link_is_recorded_as_a_persons_decision(tmp_path):
    db = tmp_path / "manual.db"
    database.init_db(db)
    first = _save(db, latitude=30.0500, longitude=31.2400, accuracy=8.0)
    second = _save(db, latitude=30.0504, longitude=31.2400, accuracy=8.0)  # 44 m, not matched
    target = _defect(db, database.all_defects(limit=50, db_path=db)[-1]["id"])

    outcome = database.link_defect(target["id"], second, "Eslam", note="same pothole, seen from the other side", db_path=db)
    assert outcome["linked"] is True
    assert outcome["merged_from"] is not None, "the duplicate row the second record created should be merged"

    visits = database.defect_visits(target["id"], db_path=db)
    manual = [visit for visit in visits if visit["match_kind"] == "manual"]
    assert len(manual) == 1
    assert manual[0]["matched_by"] == "Eslam"
    assert manual[0]["distance_m"] == pytest.approx(44.4, abs=1.0)

    # The merged duplicate is kept but drops out of the counts.
    counts = database.defect_counts(db_path=db)
    assert counts["New"] + counts["Existing"] == 1
    assert [row["id"] for row in database.all_defects(limit=50, db_path=db)] == [target["id"]]
    with sqlite3.connect(db) as connection:
        connection.row_factory = sqlite3.Row
        merged = [
            dict(row)
            for row in connection.execute(
                "SELECT * FROM defect_register WHERE merged_into_id = ?", (target["id"],)
            )
        ]
    assert len(merged) == 1
    # ...and the merge itself is on the merged row's history, with the person's name.
    history = database.defect_history(merged[0]["id"], db_path=db)
    assert any("merged into defect" in (event["note"] or "") and event["changed_by"] == "Eslam" for event in history)


def test_a_manual_link_needs_a_name(tmp_path):
    db = tmp_path / "manual-name.db"
    database.init_db(db)
    inspection = _save(db)
    defect = _defect(db)
    with pytest.raises(ValueError):
        database.link_defect(defect["id"], inspection, "   ", db_path=db)


# -- statuses ----------------------------------------------------------------
def test_under_review_is_not_undone_by_the_detector_seeing_it_again(tmp_path):
    db = tmp_path / "review.db"
    database.init_db(db)
    _save(db, latitude=30.0500, longitude=31.2400, accuracy=8.0)
    defect = _defect(db)
    database.set_defect_status(defect["id"], "Under Review", "Eslam", note="looking at it", db_path=db)
    _save(db, latitude=30.0501, longitude=31.2400, accuracy=8.0)  # seen again

    assert _defect(db, defect["id"])["status"] == "Under Review"


def test_the_status_history_is_append_only_in_the_database_itself(tmp_path):
    db = tmp_path / "append.db"
    database.init_db(db)
    _save(db)
    defect = _defect(db)
    database.set_defect_status(defect["id"], "Under Review", "Eslam", note="looking", db_path=db)

    with sqlite3.connect(db) as connection:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("UPDATE defect_events SET to_status = 'Confirmed Repaired'")
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("DELETE FROM defect_events")


def test_a_confirmed_repair_needs_evidence(tmp_path):
    db = tmp_path / "repair.db"
    database.init_db(db)
    _save(db)
    defect = _defect(db)

    with pytest.raises(ValueError):
        database.confirm_repair(defect["id"], "Eslam", "filled it", "", db_path=db)
    with pytest.raises(ValueError):
        database.confirm_repair(defect["id"], "Eslam", "", "photo", db_path=db)

    database.confirm_repair(defect["id"], "Eslam", "filled it", "photo of the repair", db_path=db)
    row = _defect(db, defect["id"])
    assert row["status"] == "Confirmed Repaired"
    assert row["repair_evidence"] == "photo of the repair"
    assert row["repaired_by"] == "Eslam"

    history = database.defect_history(defect["id"], db_path=db)
    assert history[-1]["to_status"] == "Confirmed Repaired"
    assert history[-1]["evidence"] == "photo of the repair"


def test_an_unknown_status_is_refused(tmp_path):
    db = tmp_path / "bad-status.db"
    database.init_db(db)
    _save(db)
    defect = _defect(db)
    with pytest.raises(ValueError):
        database.set_defect_status(defect["id"], "Fixed-ish", "Eslam", db_path=db)


def test_the_counts_carry_all_five_statuses(tmp_path):
    db = tmp_path / "counts.db"
    database.init_db(db)
    _save(db)
    counts = database.defect_counts(db_path=db)
    for status in defects.STATUSES:
        assert status in counts
    assert counts["open"] == 1
    assert counts["closed"] == 0


# -- the old register is migrated, not discarded -----------------------------
def test_the_old_location_register_is_migrated_and_kept(tmp_path):
    db = tmp_path / "legacy.db"
    with sqlite3.connect(db) as connection:
        connection.execute(
            """
            CREATE TABLE defects (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                location_key TEXT NOT NULL,
                location_display TEXT,
                class_code TEXT NOT NULL,
                first_seen_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL,
                last_inspection_id INTEGER,
                severity_level TEXT NOT NULL,
                severity_score REAL NOT NULL,
                priority_score REAL,
                status TEXT NOT NULL DEFAULT 'open',
                resolved_at TEXT,
                resolved_by_inspection_id INTEGER,
                UNIQUE (location_key, class_code)
            )
            """
        )
        connection.execute(
            "INSERT INTO defects (location_key, location_display, class_code, first_seen_at, last_seen_at, "
            "severity_level, severity_score, status) VALUES ('ring road', 'Ring Road', 'D40', "
            "'2026-12-01T10:00:00+00:00', '2026-12-01T10:00:00+00:00', 'Medium', 40.0, 'open')"
        )
        connection.execute(
            "INSERT INTO defects (location_key, location_display, class_code, first_seen_at, last_seen_at, "
            "severity_level, severity_score, status) VALUES ('ring road', 'Ring Road', 'D00', "
            "'2026-11-01T10:00:00+00:00', '2026-11-20T10:00:00+00:00', 'Low', 10.0, 'resolved')"
        )

    database.init_db(db)
    rows = {row["class_code"]: row for row in database.all_defects(limit=50, db_path=db)}
    assert rows["D40"]["status"] == "New", "seen once in the old register"
    assert rows["D00"]["status"] == "Confirmed Repaired", "only a person could resolve a row in the old model"
    assert all(row["anchor_latitude"] is None for row in rows.values()), "no coordinate was invented for old rows"

    with sqlite3.connect(db) as connection:
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert "defects_legacy" in tables, "the old table must be kept, not dropped"
        legacy_rows = connection.execute("SELECT COUNT(*) FROM defects_legacy").fetchone()[0]
    assert legacy_rows == 2

    # Running it again changes nothing.
    database.init_db(db)
    assert len(database.all_defects(limit=50, db_path=db)) == 2


def test_distance_and_the_matching_rule_are_the_documented_ones():
    assert geo.allowed_match_distance_m(8.0, 8.0) == pytest.approx(16.0)
    assert geo.allowed_match_distance_m(100.0, 5.0) == pytest.approx(105.0)
    assert geo.allowed_match_distance_m(8.0, None) is None
    assert geo.allowed_match_distance_m(None, None) is None
    assert geo.allowed_match_distance_m(0, 8.0) is None
    # Cairo to Giza, roughly 4.3 km.
    assert geo.distance_m(30.0444, 31.2357, 30.0131, 31.2089) == pytest.approx(4330, abs=60)


# -- the API -----------------------------------------------------------------
def test_the_api_exposes_the_register(tmp_path):
    from fastapi.testclient import TestClient

    from api.main import create_app
    from api.settings import ApiKey, Settings

    read_key = "defects-read-key-0123456789"
    write_key = "defects-write-key-0123456789"
    settings = Settings(
        keys=(
            ApiKey(label="viewer", secret=read_key, scopes=frozenset({"read"})),
            ApiKey(label="inspector", secret=write_key, scopes=frozenset({"read", "write"})),
        ),
        db_path=tmp_path / "api-defects.db",
        max_upload_mb=5,
    )
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/v1/defects").status_code == 401
        assert client.get("/api/v1/defects", headers={"Authorization": f"Bearer {read_key}"}).json() == []

        database.init_db(tmp_path / "api-defects.db")
        _save(tmp_path / "api-defects.db", latitude=30.05, longitude=31.24, accuracy=8.0)

        listing = client.get("/api/v1/defects", headers={"Authorization": f"Bearer {read_key}"}).json()
        assert len(listing) == 1
        assert listing[0]["status"] == "New"

        detail = client.get(
            f'/api/v1/defects/{listing[0]["id"]}', headers={"Authorization": f"Bearer {read_key}"}
        ).json()
        assert len(detail["visits"]) == 1
        assert detail["visits"][0]["match_kind"] == "first-sighting"
        assert detail["history"][0]["to_status"] == "New"
        assert client.get("/api/v1/defects/9999", headers={"Authorization": f"Bearer {read_key}"}).status_code == 404


# -- a proposed match is decided, and the decision is kept -------------------
def _two_near_misses(db_path):
    """One defect, then a second sighting 44 m away: too far to match, close enough to propose."""
    first = _save(db_path, latitude=30.0500, longitude=31.2400, accuracy=8.0)
    second = _save(db_path, latitude=30.0504, longitude=31.2400, accuracy=8.0)
    proposals = database.defect_proposals(second, db_path=db_path)
    assert len(proposals) == 1
    return first, second, proposals[0]


def test_a_proposal_can_be_accepted_and_the_decision_is_kept(tmp_path):
    db = tmp_path / "accept.db"
    database.init_db(db)
    _first, _second, proposal = _two_near_misses(db)

    outcome = defects.record_proposal_decision(
        proposal["new_defect_id"], proposal["candidate_id"], "same", "Eslam", note="same pothole, both frames",
        db_path=db,
    )
    assert outcome["decision"] == "same"
    decisions = defects.proposal_decisions(db_path=db)
    assert len(decisions) == 1
    assert decisions[0]["decided_by"] == "Eslam"
    assert decisions[0]["decision"] == "same"

    kept = defects.get_defect(proposal["candidate_id"], db_path=db)
    assert kept["status"] == "Existing", "the surviving defect has now been seen twice"
    visits = defects.visits_for(kept["id"], db_path=db)
    assert len(visits) == 2, "both sightings are visits of the surviving defect"
    merged = defects.get_defect(proposal["new_defect_id"], db_path=db)
    assert merged["merged_into_id"] == kept["id"]
    history = defects.history_for(merged["id"], db_path=db)
    assert any("merged into defect" in (event["note"] or "") and event["changed_by"] == "Eslam" for event in history)


def test_a_rejected_pair_is_not_proposed_again(tmp_path):
    db = tmp_path / "reject.db"
    database.init_db(db)
    _first, second, proposal = _two_near_misses(db)

    defects.record_proposal_decision(
        proposal["new_defect_id"], proposal["candidate_id"], "different", "Eslam",
        note="two separate potholes, 40 m apart", db_path=db,
    )
    assert database.defect_proposals(second, db_path=db) == [], "a decided pair is never proposed again"
    assert defects.open_proposals(db_path=db) == []
    # Rejecting changes nothing else: both defects are still there, still open.
    assert len(database.all_defects(limit=50, db_path=db)) == 2


def test_a_proposal_decision_needs_a_name_and_a_note_for_a_merge(tmp_path):
    db = tmp_path / "names.db"
    database.init_db(db)
    _first, _second, proposal = _two_near_misses(db)

    with pytest.raises(ValueError):
        defects.record_proposal_decision(proposal["new_defect_id"], proposal["candidate_id"], "different", "  ", db_path=db)
    with pytest.raises(ValueError):
        defects.record_proposal_decision(proposal["new_defect_id"], proposal["candidate_id"], "same", "Eslam", db_path=db)
    with pytest.raises(ValueError):
        defects.record_proposal_decision(proposal["new_defect_id"], proposal["candidate_id"], "maybe", "Eslam", db_path=db)
    assert defects.proposal_decisions(db_path=db) == []


def test_a_pair_cannot_be_decided_twice(tmp_path):
    db = tmp_path / "twice.db"
    database.init_db(db)
    _first, _second, proposal = _two_near_misses(db)
    defects.record_proposal_decision(
        proposal["new_defect_id"], proposal["candidate_id"], "different", "Eslam", db_path=db
    )
    with pytest.raises(ValueError):
        defects.record_proposal_decision(
            proposal["new_defect_id"], proposal["candidate_id"], "same", "Eslam", note="changed my mind", db_path=db
        )


def test_proposal_decisions_are_append_only_in_the_database_itself(tmp_path):
    db = tmp_path / "append-only.db"
    database.init_db(db)
    _first, _second, proposal = _two_near_misses(db)
    defects.record_proposal_decision(
        proposal["new_defect_id"], proposal["candidate_id"], "different", "Eslam", db_path=db
    )
    connection = sqlite3.connect(db)
    try:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("UPDATE defect_proposal_decisions SET decision = 'same'")
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("DELETE FROM defect_proposal_decisions")
    finally:
        connection.close()


# -- the strength of the evidence behind a visit -----------------------------
def test_a_visit_carries_the_band_and_review_state_of_its_detection(tmp_path):
    db = tmp_path / "evidence.db"
    database.init_db(db)
    _save(db, latitude=30.0500, longitude=31.2400, accuracy=8.0, classes=("D40",))
    defect = _defect(db)

    visits = defects.visits_with_evidence(defect["id"], db_path=db)
    assert len(visits) == 1
    visit = visits[0]
    assert visit["band"] in {"High", "Medium", "Low"}
    assert visit["confidence"] == pytest.approx(0.7)
    assert visit["band_thresholds"]["high"] is not None
    assert isinstance(visit["review_reasons"], list)


def test_a_visit_with_no_detection_of_its_class_says_so(tmp_path):
    db = tmp_path / "no-detection.db"
    database.init_db(db)
    _save(db, latitude=30.0500, longitude=31.2400, accuracy=8.0, classes=("D40",))
    defect = _defect(db)
    # Remove the detection: the visit now rests on the record rather than on a box.
    connection = sqlite3.connect(db)
    connection.execute("DELETE FROM detections")
    connection.commit()
    connection.close()

    visit = defects.visits_with_evidence(defect["id"], db_path=db)[0]
    assert visit["band"] is None
    assert "no detection of this class" in visit["review_label"]

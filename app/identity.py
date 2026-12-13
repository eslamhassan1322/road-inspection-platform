"""Identity for rows that travel between machines.

A merge is only safe if a row can be recognised as the same row on another machine, and
that recognition has to work without the two machines talking to each other. There are two
kinds of identity here, and the difference between them is the whole design:

* **Stored identity** for rows a person can edit - an inspection (``record_uid``), a defect
  (``defect_uid``), a road, a segment, a survey, an alert. Their content can change, so
  their identity cannot be their content; it is a random value written once and never
  changed, and the database fills it if a caller forgets (see ``app/database.py``).

* **Content identity** for rows that are written once and never edited - a detection, a
  review, an alert event, a defect event, a defect visit, a video track. Two of those tables
  are protected by triggers that refuse an update, which is what makes this safe: because
  the content can never change, the content *is* the identity. The same fact computed on
  two machines gets the same key with no coordination at all.

``docs/SYNC_DESIGN.md`` explains why the merge rule depends on this.
"""

from __future__ import annotations

import hashlib


def content_uid(*parts) -> str:
    """A stable key for a row that can never be edited: its content, hashed."""
    payload = "|".join("" if part is None else f"{part}" for part in parts)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]


def detection_uid(record_uid: str, index: int, detection: dict) -> str:
    """A detection's identity: which record it belongs to, its place, and its box.

    The index is part of it because one photo can carry two identical boxes, and a
    detector that found the same box twice found two detections.
    """
    return content_uid(
        "detection", record_uid, index,
        detection.get("class_code"),
        f'{float(detection.get("x1", 0)):.4f}', f'{float(detection.get("y1", 0)):.4f}',
        f'{float(detection.get("x2", 0)):.4f}', f'{float(detection.get("y2", 0)):.4f}',
        f'{float(detection.get("confidence", 0)):.4f}',
    )

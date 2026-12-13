"""Installation settings that change what a number means, kept with a record of who changed them.

Only one thing lives here so far: the two confidence-band thresholds. They were constants in
``app/severity.py``, which made the audit's item 19 open - a threshold nobody can change is
fine, a threshold that can change without a record is not.

Three rules this module exists to keep:

* **A stored band is stamped with the thresholds in force when it was computed.** Each record
  carries ``bands_json``, so an old band can still be read in the terms it was computed under
  even after the installation's settings move.
* **Every change is appended to a history with a name against it.** ``settings_events`` is
  append-only, the same shape as the access log and the alert history: no update, no delete,
  and a change with no name is refused.
* **A non-default setting is announced where it is read.** ``band_notice`` returns the sentence
  the pages that show a band print, because a band computed at 0.60 is not the band the rest of
  the project describes.
"""

from __future__ import annotations

from datetime import datetime, timezone

from app.database import connect

# The defaults are the numbers the project shipped with and the numbers the pages quote:
# High 70% and above, Medium 45% to 70%, Low below 45%.
DEFAULTS = {
    "band_high": 0.70,
    "band_medium": 0.45,
    "unsupported_classes": "D10,D20",
}

BAND_KEYS = ("band_high", "band_medium")


class SettingsError(Exception):
    """A refusal with a sentence a person can read."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def thresholds(db_path=None) -> dict:
    """The band thresholds in force, and whether they are the shipped defaults.

    ``source`` is "default" when nothing has been changed and "settings" when somebody set a
    value, so a page can say which it is rather than assuming.
    """
    values = dict(DEFAULTS)
    changed = []
    with connect(db_path) as connection:
        rows = connection.execute("SELECT key, value FROM settings").fetchall()
    for row in rows:
        key = row["key"]
        if key in BAND_KEYS:
            values[key] = float(row["value"])
            changed.append(key)
        elif key == "unsupported_classes":
            values[key] = row["value"]
            changed.append(key)
    if values["band_medium"] >= values["band_high"]:
        raise SettingsError("The Medium threshold must be below the High threshold.")
    return {
        "high": values["band_high"],
        "medium": values["band_medium"],
        "unsupported_classes": tuple(
            code.strip() for code in (values["unsupported_classes"] or "").split(",") if code.strip()
        ),
        "source": "settings" if changed else "default",
        "changed_keys": tuple(sorted(changed)),
    }


def band_notice(current: dict | None = None, db_path=None) -> str:
    """The sentence a page prints when the bands are not the shipped ones. Empty when they are.

    It has to read correctly for both cases: bands computed at this installation's settings, and
    a stored record whose own stamp differs from the defaults.
    """
    current = current or thresholds(db_path=db_path)
    if current["source"] == "default":
        return ""
    numbers = (
        f"High {current['high']:.2f} and above and Medium {current['medium']:.2f} to {current['high']:.2f}"
    )
    if current.get("source") == "stamped":
        return (
            f"These bands were computed when the record was analysed, at {numbers}, not at the shipped 0.70 and "
            "0.45. They are shown with the thresholds they were computed under, so they are not relabelled by a "
            "setting that changed later."
        )
    return (
        f"This installation bands confidence at {numbers}, not the shipped 0.70 and 0.45. Every band on this page "
        "was computed with those thresholds, and every stored record keeps the thresholds it was analysed under."
    )


def set_thresholds(high: float, medium: float, changed_by: str, db_path=None) -> dict:
    """Set both band thresholds, refusing anything a band could not be computed from."""
    if not (changed_by or "").strip():
        raise SettingsError("A threshold change needs the name of the person making it.")
    try:
        high = float(high)
        medium = float(medium)
    except (TypeError, ValueError) as exc:
        raise SettingsError("A threshold must be a number between 0 and 1.") from exc
    for value in (high, medium):
        if not 0.0 < value < 1.0:
            raise SettingsError("A threshold must be greater than 0 and less than 1.")
    if medium >= high:
        raise SettingsError("The Medium threshold must be below the High threshold.")
    _write("band_high", f"{high:.2f}", changed_by, db_path=db_path)
    _write("band_medium", f"{medium:.2f}", changed_by, db_path=db_path)
    return thresholds(db_path=db_path)


def set_unsupported_classes(codes: str, changed_by: str, db_path=None) -> dict:
    """Say which classes the trained model cannot support, as a comma-separated list."""
    if not (changed_by or "").strip():
        raise SettingsError("A change needs the name of the person making it.")
    cleaned = ",".join(code.strip().upper() for code in (codes or "").split(",") if code.strip())
    _write("unsupported_classes", cleaned, changed_by, db_path=db_path)
    return thresholds(db_path=db_path)


def _write(key: str, value: str, changed_by: str, db_path=None) -> None:
    stamp = _now()
    with connect(db_path) as connection:
        row = connection.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        before = row["value"] if row is not None else None
        connection.execute(
            "INSERT INTO settings (key, value, updated_at, updated_by) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at, "
            "updated_by = excluded.updated_by",
            (key, value, stamp, changed_by.strip()),
        )
        connection.execute(
            "INSERT INTO settings_events (key, from_value, to_value, changed_by, changed_at) VALUES (?, ?, ?, ?, ?)",
            (key, before, value, changed_by.strip(), stamp),
        )


def events(key: str | None = None, db_path=None) -> list[dict]:
    """Every threshold change, oldest first, with the name against it."""
    with connect(db_path) as connection:
        if key is None:
            rows = connection.execute("SELECT * FROM settings_events ORDER BY id").fetchall()
        else:
            rows = connection.execute(
                "SELECT * FROM settings_events WHERE key = ? ORDER BY id", (key,)
            ).fetchall()
    return [dict(row) for row in rows]

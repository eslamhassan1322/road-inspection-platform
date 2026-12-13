"""A browser fix, judged before it is allowed to become a coordinate.

A browser's location is a device fix, not a survey: on a phone it is often derived from Wi-Fi
and can be hundreds of metres out, and indoors it can be worse. So the rule here is not "accept
what the browser says" but "show what it says, and refuse it when the road itself says it is not
good enough".

Three refusals, each with its own sentence:

* the browser reported no accuracy, so the fix cannot be judged at all;
* the fix is worse than the stated tolerance of the segment it is being recorded against;
* (not a refusal) no segment is selected, so the fix is accepted and marked as **not judged**
  rather than looking equivalent to one that was.

Nothing here stores anything. ``store_fields`` produces the record fields for a fix a person
accepted, with the browser's own accuracy and timestamp carried through unrounded.
"""

from __future__ import annotations

from pathlib import Path

import streamlit.components.v1 as components

COMPONENT_PATH = Path(__file__).resolve().parent.parent / "components" / "geolocation"

_component = None
_component_error = ""


def component():
    """The geolocation button, or None when the component cannot be loaded.

    A component that is missing must not look like a button that does nothing: the caller asks
    ``available()`` first and says so in the interface when the answer is no.
    """
    global _component, _component_error
    if _component is not None:
        return _component
    try:
        _component = components.declare_component("roadvision_geolocation", path=str(COMPONENT_PATH))
        return _component
    except Exception as error:  # a missing or unreadable component directory
        _component_error = f"{type(error).__name__}: {error}"
        return None


def available() -> bool:
    """Whether the button can be drawn at all."""
    if not COMPONENT_PATH.is_dir():
        return False
    return component() is not None


def unavailable_reason() -> str:
    """Why the button is not being drawn, for the interface to print instead of a dead control."""
    if not COMPONENT_PATH.is_dir():
        return (
            "The browser fix button is unavailable because the location component is not installed on this "
            "server. Typing or pasting a coordinate below works exactly as it always has."
        )
    if _component_error:
        return f"The location component could not be loaded ({_component_error}), so the browser fix button is unavailable."
    return ""


def accepts_fix(fix: dict | None, tolerance_m: float | None = None, segment_label: str | None = None) -> dict:
    """Whether one browser fix may be recorded, and what to tell the person.

    ``judged`` says whether a tolerance was available to judge it against. It is False both when
    no segment was selected and when the selected segment has no stated tolerance, and the
    sentence says which, so an unjudged fix never reads like a judged one.
    """
    if not fix or fix.get("status") != "ok":
        return {
            "accepted": False,
            "judged": False,
            "reason": (fix or {}).get("message") or "The browser did not provide a fix.",
        }
    accuracy = fix.get("accuracy_m")
    if accuracy is None:
        return {
            "accepted": False,
            "judged": False,
            "reason": "The browser did not report an accuracy, so this fix cannot be judged and will not be used.",
        }
    accuracy = float(accuracy)
    if tolerance_m is None:
        return {
            "accepted": True,
            "judged": False,
            "reason": (
                "No segment tolerance to judge this against, so the fix is recorded as not judged against any "
                "tolerance rather than as one that passed."
            ),
        }
    if accuracy > float(tolerance_m):
        return {
            "accepted": False,
            "judged": True,
            "reason": (
                f"Accuracy +/-{accuracy:.0f} m is wider than this segment's {float(tolerance_m):g} m tolerance"
                + (f" ({segment_label})" if segment_label else "")
                + ", so this fix is not good enough for that road and will not be used."
            ),
        }
    return {
        "accepted": True,
        "judged": True,
        "reason": (
            f"Accuracy +/-{accuracy:.0f} m is within this segment's {float(tolerance_m):g} m tolerance"
            + (f" ({segment_label})" if segment_label else "")
            + "."
        ),
    }


def judged_against(tolerance_m: float | None, segment_id: int | None = None) -> str | None:
    """What the fix was judged against, stored on the record, or None when nothing judged it."""
    if tolerance_m is None:
        return None
    return f"segment {segment_id}, tolerance {float(tolerance_m):g} m" if segment_id is not None else f"tolerance {float(tolerance_m):g} m"


def store_fields(fix: dict) -> dict:
    """The record fields for an accepted fix: the browser's own numbers, unrounded."""
    return {
        "latitude": float(fix["latitude"]),
        "longitude": float(fix["longitude"]),
        "gps_source": "device",
        "gps_accuracy_m": None if fix.get("accuracy_m") is None else float(fix["accuracy_m"]),
        "gps_fixed_at": fix.get("fixed_at"),
    }

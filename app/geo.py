"""Geospatial helpers: coordinates from photos, validation, grids and GeoJSON.

Why this exists: an inspection that cannot be placed on a map is a photo, not a
record of a road. This module keeps the coordinate work in one place so the pages
that write coordinates and the page that draws them agree on the rules.

Two rules drive the design:

* **No invented coordinates.** A coordinate is stored only when it came from the
  photo's own EXIF GPS block or from a person typing it. Anything else is stored as
  NULL, and the map says how many records have no position instead of dropping
  them somewhere convenient.
* **Provenance is kept.** Each coordinate carries where it came from (``exif`` or
  ``manual``), because a GPS fix from a phone and a point someone typed are not
  equally precise, and a reviewer deserves to know which one they are looking at.
* **Accuracy and fix time are kept when they exist, and are never invented.** A
  coordinate without an accuracy is not the same as one with a 5 m accuracy, so the
  absence is recorded as absence and the interface shows it differently rather than
  filling in a plausible number.
"""

from __future__ import annotations

import math

import re
from datetime import datetime, timezone

# The grid used for the density view. 0.01 degrees is roughly 1.1 km north-south
# and about 1 km east-west at Cairo's latitude: small enough to separate two
# streets, large enough that a handful of inspections land in one cell.
HEATMAP_CELL_DEGREES = 0.01

# Where a coordinate came from. Three sources, and they are not interchangeable: a
# photo's EXIF block, a person typing the numbers, and a live fix from the device at
# capture time. The map shows these in plain words so a reviewer can judge how
# precise a point is likely to be.
SOURCE_LABELS = {
    "exif": "from the photo",
    "manual": "typed by the inspector",
    "device": "from the device",
}
KNOWN_SOURCES = tuple(SOURCE_LABELS)


def describe_source(source: str | None) -> str:
    """Plain words for a stored provenance value, and an honest fallback."""
    if not source:
        return "source not recorded"
    return SOURCE_LABELS.get(str(source), f"unrecognised source ({source})")


def normalise_source(source: str | None) -> str | None:
    """Keep only the three known provenance values, so a typo cannot be stored.

    Older records already hold "exif" and "manual" and stay valid. Anything else
    becomes None rather than a fourth invented value, and the map says the source was
    not recorded.
    """
    if source is None:
        return None
    value = str(source).strip().lower()
    return value if value in SOURCE_LABELS else None


def valid_coordinate(latitude: float | None, longitude: float | None) -> bool:
    """True when both values exist and are inside the real range of the Earth."""
    if latitude is None or longitude is None:
        return False
    try:
        latitude = float(latitude)
        longitude = float(longitude)
    except (TypeError, ValueError):
        return False
    return -90.0 <= latitude <= 90.0 and -180.0 <= longitude <= 180.0


def _rational_to_float(value) -> float:
    """EXIF stores coordinates as three rationals: degrees, minutes, seconds."""
    try:
        return float(value)
    except (TypeError, ValueError):
        pass
    try:
        return value.numerator / value.denominator
    except (AttributeError, ZeroDivisionError):
        return 0.0


def coordinates_from_gps_ifd(gps: dict) -> tuple[float, float] | None:
    """Turn an EXIF GPS block into a coordinate, or return None.

    Kept separate from the image so it can be tested with a plain dictionary, which
    is also how a malformed block is tested: every missing or nonsensical field
    returns None rather than a guessed number.
    """
    if not gps:
        return None
    latitude = gps.get(2)
    latitude_ref = gps.get(1)
    longitude = gps.get(4)
    longitude_ref = gps.get(3)
    if not latitude or not longitude or not latitude_ref or not longitude_ref:
        return None
    lat = sum(_rational_to_float(part) / (60 ** index) for index, part in enumerate(latitude))
    lon = sum(_rational_to_float(part) / (60 ** index) for index, part in enumerate(longitude))
    if str(latitude_ref).upper() != "N":
        lat = -lat
    if str(longitude_ref).upper() != "E":
        lon = -lon
    return (lat, lon) if valid_coordinate(lat, lon) else None


def fix_time_from_gps_ifd(gps: dict) -> str | None:
    """The GPS timestamp as an ISO 8601 UTC string, or None.

    EXIF stores the date and the time in two separate tags, and the time in UTC. A
    date without a time is not a fix time, so it returns None rather than midnight.
    """
    if not gps:
        return None
    date = gps.get(29)
    clock = gps.get(7)
    if not date or not clock or len(clock) < 3:
        return None
    text = str(date).strip()
    parts = text.replace("-", ":").split(":")
    if len(parts) != 3 or not all(part.isdigit() for part in parts):
        return None
    hour, minute, second = (_rational_to_float(part) for part in clock[:3])
    if not (0 <= hour < 24 and 0 <= minute < 60 and 0 <= second <= 60):
        return None
    return f"{int(parts[0]):04d}-{int(parts[1]):02d}-{int(parts[2]):02d}T{int(hour):02d}:{int(minute):02d}:{int(second):02d}Z"


def accuracy_from_gps_ifd(gps: dict) -> float | None:
    """The horizontal positioning error in metres, when the camera recorded one.

    Tag 31 (GPSHPositioningError) is optional and most phones do not write it, so
    this returns None far more often than not. None means "not recorded", never
    "good".
    """
    if not gps or 31 not in gps:
        return None
    value = _rational_to_float(gps.get(31))
    return value if value > 0 else None


def exif_gps_details(image) -> dict | None:
    """Everything the photo's own EXIF block says about where and when it was taken.

    Returns None when the block is missing or unusable. The result always carries
    the coordinate; ``accuracy_m`` and ``fixed_at`` are None when the camera did not
    record them, and that absence is preserved rather than filled in.
    """
    try:
        exif = image.getexif()
        if not exif:
            return None
        gps = exif.get_ifd(0x8825)
        if not gps:
            return None
        coordinates = coordinates_from_gps_ifd(gps)
        if coordinates is None:
            return None
        return {
            "latitude": coordinates[0],
            "longitude": coordinates[1],
            "accuracy_m": accuracy_from_gps_ifd(gps),
            "fixed_at": fix_time_from_gps_ifd(gps),
            "source": "exif",
        }
    except Exception:  # noqa: BLE001 - a broken EXIF block must not break an inspection
        return None


def exif_coordinates(image) -> tuple[float, float] | None:
    """Read GPS from a Pillow image's EXIF block, or return None.

    Returns None whenever anything is missing or malformed. A photo without GPS,
    or with a half-written GPS block, simply has no coordinate; guessing one from
    the file name or the camera model would be invention.
    """
    details = exif_gps_details(image)
    return (details["latitude"], details["longitude"]) if details else None


def heatmap_cells(points: list[dict], cell: float = HEATMAP_CELL_DEGREES) -> list[dict]:
    """Group points into grid cells and count them, for the density view.

    A real heatmap kernel would blur across cells; this counts what is in each cell
    and draws it. The difference matters and is stated on the page: this is a
    defect-density grid, not an interpolated surface.
    """
    cells: dict[tuple[float, float], dict] = {}
    for point in points:
        latitude = float(point["latitude"])
        longitude = float(point["longitude"])
        key = (round(latitude / cell) * cell, round(longitude / cell) * cell)
        entry = cells.setdefault(
            key,
            {"latitude": key[0], "longitude": key[1], "inspections": 0, "defects": 0},
        )
        entry["inspections"] += 1
        entry["defects"] += int(point.get("detection_count") or 0)
    return sorted(cells.values(), key=lambda item: item["defects"], reverse=True)


def to_geojson(points: list[dict]) -> dict:
    """Build a GeoJSON FeatureCollection of inspections that have coordinates.

    Properties carry what a GIS user needs to act on the feature: the report
    reference, when it was recorded, the severity, the defect count and the road
    type. Records without coordinates are simply not features; the page reports how
    many were left out.
    """
    features = []
    for point in points:
        if not valid_coordinate(point.get("latitude"), point.get("longitude")):
            continue
        features.append(
            {
                "type": "Feature",
                "geometry": {
                    "type": "Point",
                    "coordinates": [float(point["longitude"]), float(point["latitude"])],
                },
                "properties": {
                    "report_reference": point.get("report_reference"),
                    "created_at": point.get("created_at"),
                    "source_name": point.get("source_name"),
                    "location": point.get("location"),
                    "district": point.get("district"),
                    "severity_level": point.get("severity_level"),
                    "severity_score": point.get("severity_score"),
                    "detection_count": point.get("detection_count"),
                    "road_type": point.get("road_type"),
                    "gps_source": point.get("gps_source"),
                },
            }
        )
    return {
        "type": "FeatureCollection",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}},
        "features": features,
    }


# How accurate a fix is, in this project's own words. The bands are not a standard;
# they are a way of saying out loud what a number in metres means for a maintenance
# decision: 5 m finds the right pothole, 500 m finds the right neighbourhood.
ACCURACY_BANDS = (
    (10.0, "precise", "10 m or better"),
    (50.0, "good", "10 to 50 m"),
    (200.0, "coarse", "50 to 200 m"),
    (float("inf"), "poor", "worse than 200 m"),
)
NOT_RECORDED = "not recorded"


def accuracy_band(accuracy_m: float | None) -> str:
    """One of precise, good, coarse, poor - or "not recorded" when it is unknown."""
    if accuracy_m is None:
        return NOT_RECORDED
    try:
        value = float(accuracy_m)
    except (TypeError, ValueError):
        return NOT_RECORDED
    if value <= 0:
        return NOT_RECORDED
    for limit, name, _label in ACCURACY_BANDS:
        if value <= limit:
            return name
    return "poor"


def accuracy_label(accuracy_m: float | None) -> str:
    """The band with its range in metres, for a table cell or a caption."""
    band = accuracy_band(accuracy_m)
    if band == NOT_RECORDED:
        return NOT_RECORDED
    for _limit, name, label in ACCURACY_BANDS:
        if name == band:
            return f"{name} ({label})"
    return band


def describe_fix(
    latitude: float | None,
    longitude: float | None,
    accuracy_m: float | None = None,
    source: str | None = None,
    fixed_at: str | None = None,
) -> str:
    """One line about a coordinate: where, how precise, from what, and when.

    Used on the result page, in the map table and in the reports, so a weak fix
    cannot look like a strong one in one place and not in another.
    """
    if not valid_coordinate(latitude, longitude):
        return "No coordinate recorded."
    parts = [f"{float(latitude):.6f}, {float(longitude):.6f}", describe_source(source)]
    if accuracy_m is None:
        parts.append("accuracy not recorded")
    else:
        parts.append(f"accuracy {float(accuracy_m):.1f} m, {accuracy_band(accuracy_m)}")
    parts.append(f"fixed at {fixed_at}" if fixed_at else "fix time not recorded")
    return ", ".join(parts)


_COORDINATE_PAIR = re.compile(r"(-?\d{1,3}(?:\.\d+)?)\s*[,;]\s*(-?\d{1,3}(?:\.\d+)?)")


def parse_coordinate_text(text: str | None) -> tuple[float, float] | None:
    """Read a coordinate a person pasted, or return None.

    Accepts ``30.05, 31.36``, ``30.05 31.36``, and the shapes Google Maps and Apple
    Maps put in a link: ``@30.05,31.36,17z``, ``?q=30.05,31.36``, ``?ll=30.05,31.36``.
    It reads numbers only; nothing is looked up, and a street name returns None
    rather than a guessed position.
    """
    if not text:
        return None
    candidate = str(text).strip()
    if not candidate:
        return None
    match = _COORDINATE_PAIR.search(candidate)
    if not match:
        # A pair separated by a space, which the comma pattern above cannot match.
        spaced = re.search(r"(-?\d{1,3}(?:\.\d+)?)\s+(-?\d{1,3}(?:\.\d+)?)", candidate)
        if not spaced:
            return None
        match = spaced
    try:
        latitude = float(match.group(1))
        longitude = float(match.group(2))
    except (TypeError, ValueError):
        return None
    return (latitude, longitude) if valid_coordinate(latitude, longitude) else None


EARTH_RADIUS_M = 6_371_008.8


def distance_m(latitude_a: float, longitude_a: float, latitude_b: float, longitude_b: float) -> float:
    """Great-circle distance in metres between two coordinates.

    Haversine on a spherical Earth. Over the few hundred metres this project
    compares, the error against an ellipsoid is centimetres, which is far below the
    accuracy of any fix being compared.
    """
    from math import asin, cos, radians, sin, sqrt

    lat_a, lon_a, lat_b, lon_b = map(float, (latitude_a, longitude_a, latitude_b, longitude_b))
    delta_lat = radians(lat_b - lat_a)
    delta_lon = radians(lon_b - lon_a)
    h = sin(delta_lat / 2) ** 2 + cos(radians(lat_a)) * cos(radians(lat_b)) * sin(delta_lon / 2) ** 2
    return 2 * EARTH_RADIUS_M * asin(min(1.0, sqrt(h)))


def allowed_match_distance_m(accuracy_a: float | None, accuracy_b: float | None) -> float | None:
    """How far apart two fixes may be and still describe the same defect.

    The rule is the sum of the two recorded accuracies and nothing more: two 8 m
    fixes can be 16 m apart, two 100 m fixes can be 200 m apart, and if either
    accuracy is unknown the answer is None - there is no evidence to justify a
    distance, so the system must not choose one.

    There is deliberately no minimum. A floor would let two precise fixes match
    across a gap their accuracies do not justify, which is the one thing this rule
    exists to prevent.
    """
    if accuracy_a is None or accuracy_b is None:
        return None
    try:
        first, second = float(accuracy_a), float(accuracy_b)
    except (TypeError, ValueError):
        return None
    if first <= 0 or second <= 0:
        return None
    return first + second


# ---------------------------------------------------------------------------
# along a road: projecting a fix onto the segment's own path
# ---------------------------------------------------------------------------

def _local_xy(latitude: float, longitude: float, origin_lat: float, origin_lon: float) -> tuple[float, float]:
    """Metres east and north of an origin, near enough over a single segment.

    An equirectangular frame is accurate to well under a metre over a few kilometres, which
    is the length of road a segment describes. It is used instead of spherical geometry
    because projecting onto a polyline is a planar operation.
    """
    x = math.radians(longitude - origin_lon) * math.cos(math.radians(origin_lat)) * EARTH_RADIUS_M
    y = math.radians(latitude - origin_lat) * EARTH_RADIUS_M
    return x, y


def path_length_m(points: list[dict]) -> float | None:
    """The length of a path through the given points, or None if it has fewer than two."""
    usable = [point for point in points if point.get("latitude") is not None and point.get("longitude") is not None]
    if len(usable) < 2:
        return None
    origin_lat, origin_lon = usable[0]["latitude"], usable[0]["longitude"]
    total = 0.0
    for first, second in zip(usable, usable[1:]):
        ax, ay = _local_xy(first["latitude"], first["longitude"], origin_lat, origin_lon)
        bx, by = _local_xy(second["latitude"], second["longitude"], origin_lat, origin_lon)
        total += math.hypot(bx - ax, by - ay)
    return total


def project_onto_path(
    latitude: float | None,
    longitude: float | None,
    accuracy_m: float | None,
    points: list[dict],
    tolerance_m: float | None,
) -> dict:
    """Where a fix sits along a road segment, or why it cannot be placed.

    ``points`` is an ordered list of ``{"latitude", "longitude", "accuracy_m"}`` - the
    segment's own geometry, a chord when it has two points and a real path when it has
    more. The answer is distance along the path from its first point, and the
    perpendicular offset from the nearest leg.

    The refusals are the point of this function, because a placed record claims the
    position is known:

    * no fix, or no recorded accuracy, means no position - the same rule the rest of the
      project keeps, since a number without an accuracy cannot be judged;
    * fewer than two usable points means the segment has no geometry yet;
    * a segment with no **stated tolerance** places nothing. The tolerance is a person saying
      how wide this road is, which is a claim somebody can check; inferring one from the
      fix's own accuracy would let a poor fix widen the road until it fits;
    * an offset larger than the fix's accuracy plus that stated tolerance means the fix is
      not on this road, and it is not placed rather than being clamped to the nearest end,
      which would put a record somewhere it was not seen.

    The return value always says which happened: ``placed``, a ``reason`` when it did not,
    and the ``allowed_m`` that was used, so the interface can show the number instead of
    the decision alone.
    """
    if latitude is None or longitude is None:
        return {"placed": False, "reason": "no coordinate on this record", "along_m": None,
                "offset_m": None, "allowed_m": None, "leg": None}
    if accuracy_m is None:
        return {"placed": False, "reason": "no recorded accuracy, so the offset cannot be judged",
                "along_m": None, "offset_m": None, "allowed_m": None, "leg": None}
    usable = [point for point in points if point.get("latitude") is not None and point.get("longitude") is not None]
    if len(usable) < 2:
        return {"placed": False, "reason": "this segment has no geometry yet", "along_m": None,
                "offset_m": None, "allowed_m": None, "leg": None}
    if tolerance_m is None:
        return {"placed": False, "reason": "this segment has no stated tolerance", "along_m": None,
                "offset_m": None, "allowed_m": None, "leg": None}

    origin_lat, origin_lon = usable[0]["latitude"], usable[0]["longitude"]
    px, py = _local_xy(latitude, longitude, origin_lat, origin_lon)

    best = None
    travelled = 0.0
    for index, (first, second) in enumerate(zip(usable, usable[1:])):
        ax, ay = _local_xy(first["latitude"], first["longitude"], origin_lat, origin_lon)
        bx, by = _local_xy(second["latitude"], second["longitude"], origin_lat, origin_lon)
        vx, vy = bx - ax, by - ay
        length_sq = vx * vx + vy * vy
        leg_length = math.sqrt(length_sq)
        if leg_length == 0:
            continue
        t = ((px - ax) * vx + (py - ay) * vy) / length_sq
        t = max(0.0, min(1.0, t))
        projx, projy = ax + t * vx, ay + t * vy
        offset = math.hypot(px - projx, py - projy)
        candidate = {"along_m": travelled + t * leg_length, "offset_m": offset, "leg": index}
        if best is None or candidate["offset_m"] < best["offset_m"]:
            best = candidate
        travelled += leg_length

    if best is None:
        return {"placed": False, "reason": "this segment's points are all in one place", "along_m": None,
                "offset_m": None, "allowed_m": None, "leg": None}

    allowed = float(accuracy_m) + float(tolerance_m)
    if best["offset_m"] > allowed:
        return {"placed": False,
                "reason": f"{best['offset_m']:.0f} m from the road, more than the {allowed:.0f} m the accuracies justify",
                "along_m": None, "offset_m": best["offset_m"], "allowed_m": allowed, "leg": best["leg"]}
    return {"placed": True, "reason": "", "along_m": round(best["along_m"], 1),
            "offset_m": round(best["offset_m"], 1), "allowed_m": round(allowed, 1), "leg": best["leg"]}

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
"""

from __future__ import annotations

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


def exif_coordinates(image) -> tuple[float, float] | None:
    """Read GPS from a Pillow image's EXIF block, or return None.

    Returns None whenever anything is missing or malformed. A photo without GPS,
    or with a half-written GPS block, simply has no coordinate; guessing one from
    the file name or the camera model would be invention.
    """
    try:
        exif = image.getexif()
        if not exif:
            return None
        gps = exif.get_ifd(0x8825)  # the GPS IFD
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
    except Exception:  # noqa: BLE001 - a broken EXIF block must not break an inspection
        return None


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

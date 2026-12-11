"""Tests for the geospatial layer.

Two things are worth testing here and both are about honesty rather than maths:
a coordinate is only accepted when it is real and in range, and nothing is ever
placed on the map without one.
"""

import json

from PIL import Image

from app import geo


def test_valid_coordinate_rejects_impossible_values():
    assert geo.valid_coordinate(30.0444, 31.2357)
    assert not geo.valid_coordinate(91.0, 31.0)
    assert not geo.valid_coordinate(30.0, 181.0)
    assert not geo.valid_coordinate(None, 31.0)
    assert not geo.valid_coordinate("not a number", 31.0)


def test_a_photo_without_exif_has_no_coordinate():
    assert geo.exif_coordinates(Image.new("RGB", (8, 8), (10, 20, 30))) is None


def test_heatmap_cells_count_what_is_inside_them():
    points = [
        {"latitude": 30.0459, "longitude": 31.2241, "detection_count": 5},
        {"latitude": 30.0461, "longitude": 31.2243, "detection_count": 7},
        {"latitude": 30.0131, "longitude": 31.2089, "detection_count": 2},
    ]
    cells = geo.heatmap_cells(points)
    assert cells[0]["defects"] == 12  # the two nearby points share a cell
    assert cells[0]["inspections"] == 2
    assert sum(cell["defects"] for cell in cells) == 14  # nothing is lost


def test_geojson_uses_longitude_latitude_order_and_skips_unplaced_records():
    points = [
        {"latitude": 30.0459, "longitude": 31.2241, "report_reference": "RIP-1", "detection_count": 3},
        {"latitude": None, "longitude": None, "report_reference": "RIP-2", "detection_count": 1},
    ]
    payload = geo.to_geojson(points)
    assert payload["type"] == "FeatureCollection"
    assert len(payload["features"]) == 1  # the record without a coordinate is not a feature
    feature = payload["features"][0]
    assert feature["geometry"]["coordinates"] == [31.2241, 30.0459]  # GeoJSON is lon, lat
    assert feature["properties"]["report_reference"] == "RIP-1"
    json.dumps(payload)  # must be serialisable for the download button

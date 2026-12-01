from datetime import datetime
import math
import os
import time
from typing import List, Optional
from xml.etree import ElementTree

from messages.location_measurement_message import LocationMeasurementMessage
from publishers.base_publisher import BasePublisher
from publishers.gps_time import gps_time
from publishers.logger import Logger


EARTH_RADIUS_M = 6_371_000.0
DEFAULT_ROUTE_XML = os.path.abspath(
    os.path.join(
        os.path.dirname(__file__),
        "..",
        "..",
        "mda-server",
        "tests",
        "mock",
        "mock_location_measurements.xml",
    )
)


def load_xml_route(
    xml_path: str = DEFAULT_ROUTE_XML,
    track_name: Optional[str] = None,
) -> List[tuple[float, float, float, float]]:
    """Load (lat, lon, heading_deg, speed_mps) points from mock_location_measurements.xml."""
    root = ElementTree.parse(xml_path).getroot()
    if track_name:
        needle = track_name.strip().lower()
        trks = [
            trk for trk in root.findall("trk")
            if needle in (trk.findtext("name") or "").strip().lower()
        ]
        if not trks:
            available = [(trk.findtext("name") or "<unnamed>") for trk in root.findall("trk")]
            raise ValueError(f"Track {track_name!r} not found. Available tracks: {available}")
        trkpts = [pt for trk in trks for pt in trk.findall("trkseg/trkpt")]
    else:
        trkpts = root.findall("trk/trkseg/trkpt")

    points: List[tuple[float, float, float, float]] = []
    for trkpt in trkpts:
        ext = trkpt.find("extensions")
        course_el = ext.find("course") if ext is not None else None
        speed_el = ext.find("speed") if ext is not None else None
        points.append((
            float(trkpt.get("lat")),
            float(trkpt.get("lon")),
            float(course_el.text) if course_el is not None and course_el.text else 0.0,
            float(speed_el.text) if speed_el is not None and speed_el.text else 0.0,
        ))
    if not points:
        raise ValueError(f"No track points found in {xml_path}")
    return points


class MockGpsPublisher(BasePublisher):
    """Publishes simulated GPS fixes and mocks gps_time from system time."""

    def __init__(
        self,
        logger: Logger,
        lat: float = 48.1351,
        lon: float = 11.5820,
        mode: str = "route",
        track_name: Optional[str] = None,
        route_xml: str = DEFAULT_ROUTE_XML,
        speed_mps: float = 4.5,
        radius_m: float = 150.0,
        interval: float = 1.0,
        url: str = "http://127.0.0.1:5000/measurement/location",
    ):
        super().__init__("GPS", url, logger)
        self._lat = lat
        self._lon = lon
        self._mode = mode
        self._track_name = track_name
        self._route_xml = route_xml
        self._speed_mps = speed_mps
        self._radius_m = radius_m
        self._interval = max(0.2, interval)
        self._start_mono = 0.0
        self._route_points: List[tuple[float, float, float, float]] = []
        self._route_idx = 0
        if self._mode == "route":
            self._route_points = load_xml_route(self._route_xml, track_name=self._track_name)

    def start_up(self) -> None:
        self._start_mono = time.monotonic()
        gps_time.now = datetime.now()
        self._try_post_log("Connected (mock)")

    def _compute_position(self, elapsed_s: float) -> tuple[float, float, float, float]:
        if self._mode == "route" and self._route_points:
            pt = self._route_points[self._route_idx % len(self._route_points)]
            self._route_idx += 1
            return pt

        if self._mode == "static" or self._speed_mps <= 0:
            return self._lat, self._lon, 0.0, 0.0

        cos_lat = max(1e-6, math.cos(math.radians(self._lat)))
        if self._mode == "walk":
            north_m = self._speed_mps * elapsed_s
            east_m = 0.0
            heading = 0.0
        else:
            r = max(5.0, self._radius_m)
            theta = (self._speed_mps / r) * elapsed_s
            north_m = r * math.cos(theta)
            east_m = r * math.sin(theta)
            heading = (math.degrees(math.atan2(math.cos(theta), -math.sin(theta))) + 360.0) % 360.0

        lat = self._lat + math.degrees(north_m / EARTH_RADIUS_M)
        lon = self._lon + math.degrees(east_m / (EARTH_RADIUS_M * cos_lat))
        return lat, lon, heading, self._speed_mps

    def measurement_routine(self) -> None:
        tick_start = time.monotonic()
        now = datetime.now()
        gps_time.now = now
        lat, lon, heading, speed = self._compute_position(tick_start - self._start_mono)
        msg = LocationMeasurementMessage(
            datetime=now,
            latitude=lat,
            longitude=lon,
            accuracy=2.5,
            heading=heading,
            speed=speed,
        )
        self._try_post_measurement_to_server(msg)
        self._try_post_log("Connected (mock)")
        remaining = max(0.0, self._interval - (time.monotonic() - tick_start))
        if remaining > 0:
            self._stopping.wait(remaining)

    def shutdown(self) -> None:
        pass

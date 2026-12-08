import argparse
import json
import os
import signal
import threading
import time

from publishers.logger import Logger
from sensors.connection_strategy import SerialConnectionStrategy, TcpConnectionStrategy

from publishers.envea_gas_publisher import AC32ePublisher, CO12ePublisher, O342ePublisher
from publishers.gas_publisher import GasPublisher
from publishers.grimm_publisher import GrimmPublisher
from publishers.gps_publisher import GpsPublisher
from publishers.mock_gps_publisher import MockGpsPublisher
from publishers.wind_publisher import WindPublisher


DEVICES_CONFIG_PATH = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "devices.json")
)


def load_devices_config() -> dict:
    with open(DEVICES_CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def build_publishers(mock_gps_args=None):
    cfg = load_devices_config()
    gas_logger = Logger("Gas")
    pm_logger = Logger("PM")
    picarro_logger = Logger("Picarro")

    publishers = []

    envea_map = [
        ("AC32e", AC32ePublisher),
        ("O342e", O342ePublisher),
        ("CO12e", CO12ePublisher),
    ]
    for key, cls in envea_map:
        d = cfg.get(key, {})
        if d.get("enabled", False):
            publishers.append(
                cls(
                    connection=None,
                    logger=gas_logger,
                    mode=d.get("mode", "modbus"),
                    modbus_host=d["host"],
                    modbus_port=d.get("port", 502),
                    interval=d.get("interval", 1.0),
                )
            )

    grimm_cfg = cfg.get("Grimm11D", {})
    if grimm_cfg.get("enabled", False):
        grimm_conn = SerialConnectionStrategy(grimm_cfg["port"], pm_logger)
        publishers.append(
            GrimmPublisher(
                grimm_conn,
                pm_logger,
                interval=grimm_cfg.get("interval", 6.0),
                auto_restart_enabled=bool(grimm_cfg.get("auto_restart_enabled", False)),
                auto_restart_timeout=float(grimm_cfg.get("auto_restart_timeout", 60.0)),
            )
        )

    picarro_cfg = cfg.get("Picarro", {})
    if picarro_cfg.get("enabled", False):
        picarro_conn = TcpConnectionStrategy(
            picarro_cfg["host"], picarro_cfg.get("port", 51020), picarro_logger
        )
        publishers.append(
            GasPublisher(
                picarro_conn,
                picarro_logger,
                gas_inlet_delay=picarro_cfg.get("inlet_delay", 11),
                interval=picarro_cfg.get("interval", 2.0),
            )
        )

    if mock_gps_args is not None:
        publishers.append(
            MockGpsPublisher(
                Logger("GPS"),
                lat=mock_gps_args.mock_lat,
                lon=mock_gps_args.mock_lon,
                mode=mock_gps_args.mock_mode,
                track_name=mock_gps_args.mock_track,
                speed_mps=mock_gps_args.mock_speed,
                radius_m=mock_gps_args.mock_radius,
            )
        )
    else:
        gps_cfg = cfg.get("GPS", {})
        if gps_cfg.get("enabled", False):
            publishers.append(GpsPublisher(gps_cfg["port"], Logger("GPS")))

    wind_cfg = cfg.get("Wind", {})
    if wind_cfg.get("enabled", False):
        publishers.append(
            WindPublisher(
                wind_cfg["port"],
                Logger("Wind"),
                interval=wind_cfg.get("interval", 1.0),
            )
        )

    return publishers


def main():
    parser = argparse.ArgumentParser(description="Run MDA sensor publishers")
    parser.add_argument("--mock-gps", action="store_true", help="Mock GPS location & time (from system time) while reading real instruments")
    parser.add_argument("--mock-track", default=None, help="Optional <trk><name> substring from mock_location_measurements.xml")
    parser.add_argument("--mock-lat", type=float, default=48.1351, help="Mock GPS latitude for circle/walk/static (default: 48.1351)")
    parser.add_argument("--mock-lon", type=float, default=11.5820, help="Mock GPS longitude for circle/walk/static (default: 11.5820)")
    parser.add_argument("--mock-mode", choices=["route", "circle", "walk", "static"], default="route", help="Mock GPS mode (default: route)")
    parser.add_argument("--mock-speed", type=float, default=4.5, help="Mock GPS speed in m/s for circle/walk (default: 4.5)")
    parser.add_argument("--mock-radius", type=float, default=150.0, help="Mock GPS circle radius in meters (default: 150.0)")
    args = parser.parse_args()

    publishers = build_publishers(args if args.mock_gps else None)
    if not publishers:
        print("No devices enabled in devices.json.")
        return

    stop_event = threading.Event()

    for p in publishers:
        p.daemon = True
        p.start()

    def handle_stop(signum, frame):
        if stop_event.is_set():
            os._exit(130)
        stop_event.set()
        for p in publishers:
            p.stop()

    signal.signal(signal.SIGINT, handle_stop)
    signal.signal(signal.SIGTERM, handle_stop)

    while any(p.is_alive() for p in publishers):
        if stop_event.is_set():
            deadline = time.monotonic() + 2.0
            for p in publishers:
                remaining = max(0.0, deadline - time.monotonic())
                p.join(timeout=remaining)
            break
        time.sleep(0.2)


if __name__ == "__main__":
    main()

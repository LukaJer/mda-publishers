import time

from publishers.base_publisher import BasePublisher
from publishers.gps_time import gps_time
from publishers.logger import Logger
from sensors.ac32e import AC32e
from sensors.co12e import CO12e
from sensors.o342e import O342e


class _EnveaPublisher(BasePublisher):
    _CMD_LABELS = {
        "measure": "Measure",
        "standby": "Stand-by",
        "ref_zero": "Reference zero",
        "zero": "Zero",
        "reset": "Analyzer reset",
    }

    def __init__(self, sensor_name, driver, logger, interval=1.0,
                 url="http://127.0.0.1:5000/measurement/gas"):
        super().__init__(sensor_name, url, logger)
        self._device = driver
        self._interval = interval
        base = url.split("/measurement/")[0] if "/measurement/" in url else "http://127.0.0.1:5000"
        self._cmd_poll_url = f"{base}/api/devices/envea/{sensor_name}/commands/poll"

    def _poll_and_run_commands(self) -> bool:
        """Poll queued remote control commands. Returns True if any command failed."""
        try:
            resp = self._get_session().get(self._cmd_poll_url, timeout=1.5)
            if resp.status_code != 200:
                return False
            commands = resp.json().get("commands") or []
        except Exception:
            return False

        had_error = False
        for cmd in commands:
            cleaned = str(cmd).strip().lower()
            if cleaned not in self._CMD_LABELS:
                continue
            try:
                self._device.send_control_command(cleaned)
                label = self._CMD_LABELS[cleaned]
                self._logger.log(f"{self._sensor_name}: sent Modbus control '{label}'")
            except Exception as e:
                had_error = True
                self._logger.log(f"{self._sensor_name}: failed Modbus control {cleaned!r}: {e}")
                self._try_post_log(f"ERROR: control {cleaned!r} failed ({e})")
        return had_error

    def start_up(self) -> None:
        self._try_post_log("Unconnected")
        try:
            self._device.connect(stop_event=self._stopping)
        except Exception as e:
            self._logger.log(f"Initial connect failed: {e}")
            self._try_post_log(f"ERROR: {e}")
        if gps_time.is_initialized:
            self._logger.log("Acquired GPS time")
        else:
            self._logger.log("No GPS fix yet; using local system time until GPS is acquired")

    def measurement_routine(self) -> None:
        try:
            cmd_failed = self._poll_and_run_commands()
            measurements = list(self._device.read_measurements())
            self._try_post_measurements_batch(measurements)
            if not cmd_failed:
                self._try_post_log(self._device.last_status)
        except Exception as e:
            self._logger.log(f"Unknown exception occurred: '{e}'")
            self._try_post_log(f"ERROR: {e}")
        self._stopping.wait(self._interval)

    def shutdown(self) -> None:
        self._device.close()


class AC32ePublisher(_EnveaPublisher):
    def __init__(self, connection=None, logger: Logger = None, mode="stream",
                 interval=1.0, modbus_host=None, modbus_port=502,
                 url="http://127.0.0.1:5000/measurement/gas"):
        driver = AC32e(connection, mode=mode, logger=logger,
                       modbus_host=modbus_host, modbus_port=modbus_port)
        super().__init__("AC32e", driver, logger, interval, url)


class CO12ePublisher(_EnveaPublisher):
    def __init__(self, connection=None, logger: Logger = None, mode="stream",
                 interval=1.0, modbus_host=None, modbus_port=502,
                 url="http://127.0.0.1:5000/measurement/gas"):
        driver = CO12e(connection, mode=mode, logger=logger,
                       modbus_host=modbus_host, modbus_port=modbus_port)
        super().__init__("CO12e", driver, logger, interval, url)


class O342ePublisher(_EnveaPublisher):
    def __init__(self, connection=None, logger: Logger = None, mode="stream",
                 interval=1.0, modbus_host=None, modbus_port=502,
                 url="http://127.0.0.1:5000/measurement/gas"):
        driver = O342e(connection, mode=mode, logger=logger,
                       modbus_host=modbus_host, modbus_port=modbus_port)
        super().__init__("O342e", driver, logger, interval, url)

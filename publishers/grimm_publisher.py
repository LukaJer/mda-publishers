import time

from publishers.base_publisher import BasePublisher
from publishers.gps_time import gps_time
from publishers.logger import Logger
from sensors.connection_strategy import ConnectionStrategy
from sensors.grimm_11d import Grimm11D


class GrimmPublisher(BasePublisher):
    def __init__(self, connection: ConnectionStrategy, logger: Logger,
                 interval: float = 6.0,
                 url: str = "http://127.0.0.1:5000/measurement/gas",
                 auto_restart_enabled: bool = False,
                 auto_restart_timeout: float = 60.0):
        super().__init__("Grimm11D", url, logger)
        self._device = Grimm11D(connection, logger=logger)
        self._interval = interval
        self._auto_restart_enabled = bool(auto_restart_enabled)
        self._auto_restart_timeout = max(15.0, float(auto_restart_timeout))
        self._last_data_mono = time.monotonic()
        self._paused_by_stop = False
        base_url = url.split("/measurement/")[0] if "/measurement/" in url else "http://127.0.0.1:5000"
        self._command_poll_url = f"{base_url}/api/devices/grimm/commands/poll"

    def start_up(self) -> None:
        self._try_post_log("Unconnected")
        self._device.connect(stop_event=self._stopping)
        self._last_data_mono = time.monotonic()
        if gps_time.is_initialized:
            self._logger.log("Acquired GPS time")
        else:
            self._logger.log("No GPS fix yet; using local system time until GPS is acquired")

    def _poll_and_run_commands(self) -> None:
        try:
            resp = self._session.get(self._command_poll_url, timeout=1.0)
            if resp.status_code != 200:
                return
            commands = resp.json().get("commands") or []
        except Exception:
            return

        for cmd in commands:
            cleaned = str(cmd).strip().upper()
            if cleaned not in ("R", "S", "M"):
                continue
            try:
                self._device.send_command(cleaned)
                if cleaned == "S":
                    self._paused_by_stop = True
                    self._try_post_log("Stopped (sent 'S')")
                elif cleaned == "R":
                    self._paused_by_stop = False
                    self._last_data_mono = time.monotonic()
                    self._try_post_log("Restarted (sent 'R')")
                elif cleaned == "M":
                    self._try_post_log("Mass mode (sent 'M')")
            except Exception as e:
                self._logger.log(f"Failed to send Grimm command {cleaned!r}: {e}")
                self._try_post_log(f"ERROR: command {cleaned!r} failed ({e})")

    def measurement_routine(self) -> None:
        try:
            self._poll_and_run_commands()
            measurements = list(self._device.read_measurements())
            if measurements:
                self._last_data_mono = time.monotonic()
                self._paused_by_stop = False
            elif self._auto_restart_enabled and not self._paused_by_stop:
                elapsed = time.monotonic() - self._last_data_mono
                if elapsed >= self._auto_restart_timeout:
                    try:
                        self._device.send_command("R")
                        self._last_data_mono = time.monotonic()
                        self._logger.log(
                            f"No mass data for {int(elapsed)}s; auto-sent 'R' command"
                        )
                        self._try_post_log(f"Auto-sent 'R' (no data for {int(elapsed)}s)")
                    except Exception as e:
                        self._logger.log(f"Auto-restart 'R' failed: {e}")
                        self._try_post_log(f"ERROR: auto-restart 'R' failed ({e})")
            self._try_post_measurements_batch(measurements)
            self._try_post_log(self._device.last_status)
        except Exception as e:
            self._logger.log(f"Unknown exception occurred: '{e}'")
            self._try_post_log(f"ERROR: {e}")
        self._stopping.wait(self._interval)

    def shutdown(self) -> None:
        self._device.close()

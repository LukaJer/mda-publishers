from datetime import datetime
from typing import List, Optional, Tuple

from messages.gas_measurement_message import GasMeasurement
from publishers.gps_time import gps_time
from sensors.connection_strategy import ConnectionStrategy


class EnveaAnalyzer:
    
    NAME: str = "Envea"
    SEPARATOR: str = ";"
    TIME_INDEX: Optional[int] = 0
    TIME_FORMAT: str = "%Y-%m-%d %H:%M:%S"
    GAS_FIELDS: List[Tuple[int, str, str]] = []   
    HEADER_MARKERS: Tuple[str, ...] = ()
    POLL_COMMAND: str = ""                         
    MODBUS_FIELDS: List[Tuple[int, str, str]] = []
    MODBUS_UNIT_ID: int = 1
    MODBUS_WORD_SWAP: bool = True
    # Official Envea e-series Modbus register map (Section 3.4)
    MODBUS_CONTROL_REGISTER: int = 0x89       # 137 (R/W)
    MODBUS_MODE_REGISTER: Optional[int] = 0xB5      # 181 (R) Internal status: mode bitmask
    MODBUS_STATUS_REGISTER: Optional[int] = 0xB7    # 183 (R) Internal status: general status bitmask
    MODBUS_DEFAULT1_REGISTER: Optional[int] = 0xB9  # 185 (R) Defaults 1 bitmask
    MODBUS_DEFAULT2_REGISTER: Optional[int] = 0xBA  # 186 (R) Defaults 2 bitmask

    MODBUS_CONTROL_BITS: dict = {
        "ref_zero": 1 << 0,
        "zero_ctrl": 1 << 1,
        "calibration": 1 << 2,
        "span_ctrl": 1 << 3,
        "measure": 1 << 4,
        "standby": 1 << 5,
        "zero": 1 << 6,
        "span": 1 << 7,
        "reset": 1 << 15,
    }
    MODBUS_MODE_BITS: Tuple[Tuple[int, str], ...] = (
        (0, "Reference zero"),
        (1, "Zero"),
        (2, "Auto calibration"),
        (3, "Span"),
        (5, "Stand-by"),
    )
    MODBUS_DEFAULT1_BITS: Tuple[Tuple[int, str], ...] = (
        (0, "Flow rate"),
        (1, "Internal temp"),
        (2, "Pressure"),
        (3, "Range"),
        (4, "Battery voltage"),
        (5, "Calibration"),
        (6, "Alim +5V"),
        (7, "A/D reference"),
        (8, "Converter temp"),
        (9, "PM HV"),
        (10, "Peltier"),
        (11, "Optical temp"),
        (12, "PM temp"),
        (13, "O3"),
        (14, "Permeation bench T°"),
        (15, "Motor"),
    )
    MODBUS_DEFAULT2_BITS: Tuple[Tuple[int, str], ...] = (
        (0, "Filter range"),
        (1, "Source"),
        (2, "UV signal"),
        (3, "Measure signal"),
        (4, "Reference signal"),
        (5, "FID temp"),
        (6, "Column temp"),
        (7, "Flame"),
        (8, "Auto-ZERO"),
    )

    def __init__(self,
                 connection: Optional[ConnectionStrategy] = None,
                 mode: str = "stream",
                 logger=None,
                 modbus_host: Optional[str] = None,
                 modbus_port: int = 502) -> None:
        self._connection = connection
        self._mode = mode
        self._logger = logger
        self._modbus_host = modbus_host
        self._modbus_port = modbus_port
        self._modbus_client = None
        self.last_status: str = "Initializing"

    
    def connect(self, retries: int = 0, delay: int = 2, stop_event=None) -> None:
        if stop_event is not None and stop_event.is_set():
            return
        if self._mode == "modbus":
            from pymodbus.client import ModbusTcpClient
            self._modbus_client = ModbusTcpClient(self._modbus_host,
                                                  port=self._modbus_port)
            if not self._modbus_client.connect():
                raise ConnectionError(
                    f"{self.NAME}: cannot reach Modbus "
                    f"{self._modbus_host}:{self._modbus_port}")
        else:
            self._connection.connect(retries=retries, delay=delay, stop_event=stop_event)

    def close(self) -> None:
        if self._mode == "modbus":
            if self._modbus_client is not None:
                self._modbus_client.close()
        else:
            self._connection.close()

    
    def read_measurements(self) -> List[GasMeasurement]:
        if self._mode == "modbus":
            return self._read_modbus()
        return self._read_text()

    
    def _read_text(self) -> List[GasMeasurement]:
        if self._mode == "poll" and self.POLL_COMMAND:
            self._connection.write(self.POLL_COMMAND)
        raw = self._connection.read().decode("utf-8", errors="replace").strip()
        return self._parse_line(raw)

    def _parse_line(self, raw: str) -> List[GasMeasurement]:
        measurements: List[GasMeasurement] = []
        if not raw:
            return measurements
        if any(marker in raw for marker in self.HEADER_MARKERS):
            return measurements

        try:
            if self.SEPARATOR.strip() == "":
                parts = raw.split()
            else:
                parts = [p.strip() for p in raw.split(self.SEPARATOR)]

            if self.TIME_INDEX is not None:
                timestamp = datetime.strptime(parts[self.TIME_INDEX],
                                              self.TIME_FORMAT)
            else:
                timestamp = gps_time.now

            for index, gas_type, unit in self.GAS_FIELDS:
                value = float(parts[index])
                measurements.append(
                    GasMeasurement(timestamp, gas_type, value, unit))

        except (ValueError, IndexError) as e:
            self._log(f"{self.NAME} parse error on line {raw!r}: {e}")

        return measurements

    
    def _read_holding_registers(self, address: int, count: int):
        import inspect
        params = inspect.signature(self._modbus_client.read_holding_registers).parameters
        if "device_id" in params:
            return self._modbus_client.read_holding_registers(
                address=address, count=count, device_id=self.MODBUS_UNIT_ID)
        return self._modbus_client.read_holding_registers(
            address=address, count=count, slave=self.MODBUS_UNIT_ID)

    def _write_register(self, address: int, value: int):
        import inspect
        params = inspect.signature(self._modbus_client.write_register).parameters
        if "device_id" in params:
            return self._modbus_client.write_register(
                address=address, value=value, device_id=self.MODBUS_UNIT_ID)
        return self._modbus_client.write_register(
            address=address, value=value, slave=self.MODBUS_UNIT_ID)

    def send_control_command(self, cmd: str) -> None:
        if self._mode != "modbus":
            raise RuntimeError(f"{self.NAME}: remote controls require Modbus mode")
        key = str(cmd).strip().lower()
        bit_val = self.MODBUS_CONTROL_BITS.get(key)
        if bit_val is None:
            raise ValueError(f"{self.NAME}: unsupported control command {cmd!r}")
        if self._modbus_client is None or not self._modbus_client.connected:
            self.connect()
        wr = self._write_register(self.MODBUS_CONTROL_REGISTER, bit_val)
        if wr.isError():
            raise IOError(f"{self.NAME}: Modbus write failed at 0x{self.MODBUS_CONTROL_REGISTER:X}")

    def _decode_modbus_status(self, mode_reg: int, status_reg: int,
                              def1_reg: int = 0, def2_reg: int = 0) -> str:
        # 0xB7 (183): bit 2 = Warm-up, bit 1 = Maintenance, bit 0 = General alarm
        if status_reg & (1 << 2):
            return "Warming up"
        if status_reg & (1 << 1):
            return "Maintenance"

        faults = [label for bit, label in self.MODBUS_DEFAULT1_BITS if def1_reg & (1 << bit)]
        faults.extend(label for bit, label in self.MODBUS_DEFAULT2_BITS if def2_reg & (1 << bit))
        if (status_reg & (1 << 0)) or faults:
            if faults:
                return f"Alarm: {', '.join(faults)}"
            return "Alarm: General alarm"

        # 0xB5 (181): bit 4 = Measure (normal); report any other active mode bits
        modes = [label for bit, label in self.MODBUS_MODE_BITS if mode_reg & (1 << bit)]
        if modes:
            return ", ".join(modes)
        return "OK"

    def _read_status_registers(self) -> str:
        # Try single block read of 0xB5..0xBA (6 words: mode, B6, status, B8, def1, def2)
        if (self.MODBUS_MODE_REGISTER == 0xB5
                and self.MODBUS_STATUS_REGISTER == 0xB7
                and self.MODBUS_DEFAULT1_REGISTER == 0xB9
                and self.MODBUS_DEFAULT2_REGISTER == 0xBA):
            blk = self._read_holding_registers(0xB5, 6)
            if not blk.isError() and len(blk.registers) >= 6:
                return self._decode_modbus_status(
                    mode_reg=blk.registers[0],
                    status_reg=blk.registers[2],
                    def1_reg=blk.registers[4],
                    def2_reg=blk.registers[5],
                )

        # Fallback: individual register reads
        mode_reg = 0
        status_reg = 0
        def1_reg = 0
        def2_reg = 0
        if self.MODBUS_STATUS_REGISTER is not None:
            sr = self._read_holding_registers(self.MODBUS_STATUS_REGISTER, 1)
            if sr.isError():
                return f"ERROR: Modbus status register {self.MODBUS_STATUS_REGISTER}"
            status_reg = sr.registers[0]
        if self.MODBUS_MODE_REGISTER is not None:
            mr = self._read_holding_registers(self.MODBUS_MODE_REGISTER, 1)
            if not mr.isError():
                mode_reg = mr.registers[0]
        if self.MODBUS_DEFAULT1_REGISTER is not None:
            d1 = self._read_holding_registers(self.MODBUS_DEFAULT1_REGISTER, 1)
            if not d1.isError():
                def1_reg = d1.registers[0]
        if self.MODBUS_DEFAULT2_REGISTER is not None:
            d2 = self._read_holding_registers(self.MODBUS_DEFAULT2_REGISTER, 1)
            if not d2.isError():
                def2_reg = d2.registers[0]
        return self._decode_modbus_status(mode_reg, status_reg, def1_reg, def2_reg)

    def _read_modbus(self) -> List[GasMeasurement]:
        import struct
        measurements: List[GasMeasurement] = []
        timestamp = gps_time.now
        try:
            if self._modbus_client is None or not self._modbus_client.connected:
                self.connect()

            status_msg = self._read_status_registers()

            had_error = False
            for register, gas_type, unit in self.MODBUS_FIELDS:
                rr = self._read_holding_registers(register, 2)
                if rr.isError():
                    self._log(f"{self.NAME} Modbus error at register {register}")
                    had_error = True
                    continue
                reg0, reg1 = rr.registers[0], rr.registers[1]

                if self.MODBUS_WORD_SWAP:
                    reg0, reg1 = reg1, reg0
                value = struct.unpack(">f", struct.pack(">HH", reg0, reg1))[0]
                measurements.append(
                    GasMeasurement(timestamp, gas_type, value, unit))

            if had_error and not measurements:
                self.last_status = "ERROR: Modbus read error"
                if self._modbus_client is not None:
                    try:
                        self._modbus_client.close()
                    except Exception:
                        pass
                    self._modbus_client = None
            else:
                self.last_status = status_msg
        except Exception as e:
            self._log(f"{self.NAME} Modbus read failed: {e}")
            self.last_status = f"ERROR: {e}"
            if self._modbus_client is not None:
                try:
                    self._modbus_client.close()
                except Exception:
                    pass
                self._modbus_client = None
        return measurements

    
    def _log(self, message: str) -> None:
        if self._logger:
            self._logger.log(message)
        else:
            print(message)

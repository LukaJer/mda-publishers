from sensors.envea_analyzer import EnveaAnalyzer


class O342e(EnveaAnalyzer):
    NAME = "O342e"

    SEPARATOR = ";"
    TIME_INDEX = 0
    TIME_FORMAT = "%Y-%m-%d %H:%M:%S"
    GAS_FIELDS = [(1, "O3", "ppb")]
    HEADER_MARKERS = ("O3(ppb)", "DATE")
    POLL_COMMAND = ""

    # --- Modbus ---
    MODBUS_FIELDS = [
        (782, "O3", "ppb"),
    ]
    MODBUS_WORD_SWAP = True
    MODBUS_CONTROL_BITS = {
        k: v for k, v in EnveaAnalyzer.MODBUS_CONTROL_BITS.items() if k != "ref_zero"
    }

"""Decode the JSON emitted by protocol.LogMessage and handle meter time."""
import base64
from datetime import datetime
import math

STEP = 300


class Misaligned(ValueError):
    """An otherwise decodable IDM report fell outside the configured clock phase."""

    def __init__(self, measured):
        self.phase = round(measured) % STEP
        super().__init__("interval alignment")


def boundary(t, phase=0):
    """Most recent completed interval end, in UTC epoch seconds."""
    return math.floor((t - phase) / STEP) * STEP + phase


def timestamp(text):
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        raise ValueError("timestamp without time zone")
    return dt.timestamp()


def unsigned(value, bits):
    if type(value) is not int or not 0 <= value < (1 << bits):
        raise ValueError("invalid meter field")
    return value


def decode(packet, cfg, now):
    t = timestamp(packet["Time"])
    if t > now or now - t > cfg["max_delay_seconds"]:
        raise ValueError("outside reception window")
    msg = packet["Message"]
    kind = packet["Type"]
    if kind == "SCM+":
        if unsigned(msg["EndpointID"], 32) != cfg["meter_id"]:
            raise ValueError("wrong meter")
        return kind, t, unsigned(msg["Consumption"], 32)
    if kind != "IDM":
        raise ValueError("unsupported message")
    if unsigned(msg["ERTSerialNumber"], 32) != cfg["meter_id"]:
        raise ValueError("wrong meter")
    index = unsigned(msg["ConsumptionIntervalCount"], 8)
    ticks = unsigned(msg["TransmitTimeOffset"], 16)
    diffs = msg["DifferentialConsumptionIntervals"]
    if ticks >= 16 * STEP or not isinstance(diffs, list) or not 1 <= len(diffs) <= 47:
        raise ValueError("invalid IDM range")
    flags = base64.b64decode(msg.get("PowerOutageFlags", "AAAAAAAA"), validate=True)
    if len(flags) != 6:
        raise ValueError("invalid outage mask")
    mask = int.from_bytes(flags, "big")
    changes = [unsigned(change, 9) for change in diffs]
    raw = unsigned(msg["LastConsumptionCount"], 32) if "LastConsumptionCount" in msg else None
    measured = t - ticks / 16
    end = boundary(measured + STEP / 2, cfg["interval_offset"])
    if abs(measured - end) > cfg["alignment_tolerance"] or end > now:
        raise Misaligned(measured)
    return kind, t, (end, index, ticks, changes, raw, mask, measured - end)


def energy(segments, begin, end):
    """Integrate the overlap only. Each pair gives a constant mean kW."""
    return math.fsum(kw * max(0, min(stop, end) - max(start, begin)) / 3600
                     for start, stop, kw in segments)

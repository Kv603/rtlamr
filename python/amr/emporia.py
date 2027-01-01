"""Optional Emporia Vue polling. Only the worker imports the cloud client."""
from datetime import datetime, timedelta, timezone
import math
import sys
import threading
import time


class EmporiaError(Exception):
    """A fixed diagnostic safe to show without device or account details."""


def configure(cfg, keys, replay):
    options = cfg.get("emporia", {})
    cfg["emporia"] = settings = dict(enabled=False, interval_seconds=60, device_id="")
    if replay:
        return
    try:
        if not isinstance(options, dict) or type(options.get("enabled", False)) is not bool:
            raise EmporiaError("invalid Emporia settings")
        if not options.get("enabled"):
            return
        interval = options.get("interval_seconds", 60)
        if type(interval) not in (int, float) or not 0 < interval <= threading.TIMEOUT_MAX:
            raise EmporiaError("invalid poll interval")
        device = options.get("device_id", "")
        if not isinstance(device, str) or "," in device or not device.isprintable():
            raise EmporiaError("invalid device_id")
        for key in ("emporia_username", "emporia_password"):
            if not isinstance(keys.get(key), str) or not keys[key].strip():
                raise EmporiaError("supply both Emporia credentials")
        settings.update(enabled=True, interval_seconds=interval, device_id=device.strip())
    except EmporiaError as exc:
        settings["disabled_reason"] = str(exc)
        print(f"Warning: skipping Emporia ({exc}).", file=sys.stderr)


def discover(client):
    monitors = [d.device_id for d in client.get_devices_v1()
                if d.device_type == "MONITOR" and d.device_id
                and not d.parent_device_id and not d.parent_device_gid]
    if len(monitors) != 1:
        raise EmporiaError("Set device_id to select one Vue monitor")
    return monitors[0]


def mains_kw(client, device, end):
    """Use the last complete UTC minute, never an in-progress minute or a branch CT."""
    stop = datetime.fromtimestamp(end, timezone.utc)
    start = stop - timedelta(minutes=1)
    series = client.get_usage_timeseries(device_ids=[device], start=start, end=stop,
                                         scale="MINUTE", energy_unit="KILOWATT_HOURS")
    if (series.start != start or series.end != stop or series.scale != "MINUTE"
            or series.energy_unit != "KILOWATT_HOURS"):
        raise EmporiaError("Unexpected Emporia time range or units")
    channels = [c for d in series.device_usage_series if d.device_id == device
                for c in d.channel_usage_series if c.channel_id == "Mains"
                and (not c.device_id or c.device_id == device)]
    if len(channels) != 1 or len(channels[0].usages) != 1:
        raise EmporiaError("Expected one Mains sample")
    point = channels[0].usages[0]
    if (point.attribute is not None or type(point.value) not in (float, int)
            or point.value < 0 or not math.isfinite(point.value * 60)):
        raise EmporiaError("Missing or invalid Mains sample")
    return point.value * 60  # kWh in one minute to average kW


def run(m, keys, stop, clock=time.time):
    try:
        from pyemvue import PyEmVue
    except ImportError:
        m.record_emporia(clock(), None, None, "Install the optional PyEmVue dependency")
        return

    cfg = m.cfg["emporia"]
    timeout = m.cfg["network_timeout"]
    interval = cfg["interval_seconds"]
    client = None
    device = cfg["device_id"]
    while not stop.is_set():
        started = time.monotonic()
        end = kw = error = None
        try:
            if client is None:
                vue = PyEmVue(connect_timeout=timeout, read_timeout=timeout)
                if not vue.login(username=keys["emporia_username"], password=keys["emporia_password"]):
                    raise EmporiaError("Emporia login failed")
                client = vue
            if not device:
                device = discover(client)
            end = int(clock() // 60) * 60
            kw = mains_kw(client, device, end)
        except EmporiaError as exc:
            error = str(exc)
        except Exception:
            # Third-party errors can contain credentials, account data or URLs.
            client = None
            error = "Emporia request failed"
        m.record_emporia(clock(), end, kw, error)
        elapsed = time.monotonic() - started
        stop.wait(interval - elapsed if elapsed < interval else interval)

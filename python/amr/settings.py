"""Load and validate monitor settings. Secrets never enter public state."""
import ipaddress
import math
import os
from pathlib import Path
import re
import sys
import tomllib

from . import emporia, ted


def configure_publishers(cfg, source, replay):
    """A bad optional destination must never take down collection or another target."""
    keys = {}
    if not replay:
        try:
            with source.open("rb") as file:
                keys = tomllib.load(file)
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            print("Warning: cannot read secrets.toml. Credentials unavailable.", file=sys.stderr)

    def present(value):
        return isinstance(value, str) and bool(value.strip()) and value.isprintable()

    def problem(name, target):
        if type(target.get("enabled")) is not bool:
            return "missing or invalid settings"
        if not target["enabled"]:
            return None
        if name != "mqtt":
            spacing = target.setdefault("spacing", 300)
            if type(spacing) not in (int, float) or not 0 < spacing < math.inf:
                return "invalid send spacing"
            if name == "thingspeak" and spacing < 15:
                return "bulk sends require 15 seconds or more"
        if name in ("mqtt", "influx"):
            broker = cfg["mqtt"]
            port = broker.get("port")
            if (not present(broker.get("host")) or type(port) is not int or not 0 < port < 65536
                    or type(broker.get("tls")) is not bool):
                return "missing or invalid MQTT host, port or TLS setting"
            if not all(present(keys.get(k)) for k in ("mqtt_username", "mqtt_password")):
                return "missing MQTT username or password"
            if name == "influx" and any(type(target[k]) is not bool for k in ("batch","replace")):
                return "invalid batch or replacement setting"
        else:
            field = "channel" if name == "thingspeak" else "feed"
            if not re.fullmatch("[0-9]+", str(target.get(field, ""))):
                return f"missing or invalid {field} ID"
            if not present(keys.get(name + "_key")):
                return "missing API key"
            if name == "iotplotter" and target["mode"] not in ("auto", "single", "csv", "json"):
                return "invalid format"
        return None

    defaults = {"mqtt": {}, "influx": {"batch": False, "replace": False},
                "thingspeak": {}, "iotplotter": {"mode": "auto"}}
    for name, default in defaults.items():
        settings = cfg.get(name)
        cfg[name] = default | settings if isinstance(settings, dict) else default
        if replay:
            cfg[name]["enabled"] = False
        reason = problem(name, cfg[name])
        if reason:
            print(f"Warning: skipping {name} ({reason}).", file=sys.stderr)
            cfg[name].update(enabled=False, disabled_reason=reason)
    return keys


def load(path, replay=False):
    path = Path(path)
    with path.open("rb") as file:
        cfg = tomllib.load(file)
    cfg.setdefault("network_timeout", 8)
    cfg.setdefault("confirmation_seconds", 900)
    cfg.setdefault("live_average_seconds", 300)
    history_size = cfg.setdefault("message_history_size", 10)
    if type(history_size) is not int or not 0 < history_size <= sys.maxsize:
        raise ValueError("Expected a positive integer for message_history_size")
    for key, convert in (("meter_id", int), ("server", str), ("database", str),
                         ("listen", str), ("port", int), ("wh_per_count", float),
                         ("idm_wh_per_count", float), ("interval_offset", int),
                         ("live_average_seconds", int)):
        value = os.environ.get("AMR_" + key.upper())
        if value:
            cfg[key] = convert(value)
    if replay:
        cfg["database"] = ":memory:"
    cfg["networks"] = [ipaddress.ip_network(n) for n in cfg["diagnostics_networks"]]
    for key in ("meter_id", "port", "interval_offset", "silence_limit", "live_average_seconds"):
        if type(cfg[key]) is not int:
            raise ValueError(f"Expected integer for {key}")
    if not (0 < cfg["meter_id"] < 2**32 and 0 < cfg["port"] < 65536
            and 0 <= cfg["interval_offset"] < 300):
        raise ValueError("Check meter ID, web port and interval offset")
    if not re.fullmatch(r"(?:[\w.-]+|\[[\da-fA-F:]+\]):\d{1,5}", cfg["server"]) or not (
            0 < int(cfg["server"].rsplit(":", 1)[1]) < 65536):
        raise ValueError("Use host:port for server")
    for key in ("wh_per_count", "idm_wh_per_count", "max_kw", "retention_days",
                "startup_seconds", "initial_timeout", "timeout_multiplier", "silence_limit",
                "retry_max_seconds", "network_timeout", "max_delay_seconds", "live_average_seconds"):
        if not 0 < cfg[key] < math.inf:
            raise ValueError(f"Invalid {key}")
    if not (0 <= cfg["duplicate_seconds"] < cfg["initial_timeout"]
            and 0 <= cfg["alignment_tolerance"] < 150
            and 0 <= cfg["confirmation_seconds"] < math.inf):
        raise ValueError("Check duplicate, alignment and confirmation times")
    if not replay and cfg["database"] in ("", ":memory:"):
        raise ValueError("A persistent database path is required")

    keys = configure_publishers(cfg, path.with_name("secrets.toml"), replay)
    ted.configure(cfg, keys, replay)
    emporia.configure(cfg, keys, replay)
    return cfg, keys

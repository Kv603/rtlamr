"""Optional TED Pro DashData polling, independent of the radio reader."""
import base64
import http.client
import math
import sys
import threading
import time
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET


class TedError(Exception):
    """A diagnostic safe to display without the URL, credentials or response."""


def configure(cfg, keys, replay):
    options = cfg.get("ted", {})
    cfg["ted"] = settings = dict(enabled=False, interval_seconds=30)
    if replay:
        return
    try:
        if not isinstance(options, dict):
            raise TedError("invalid TED settings")
        url = options.get("url", "")
        if url == "":
            return
        if not isinstance(url, str) or not url.isprintable():
            raise TedError("invalid DashData URL")
        address = urlsplit(url)
        if (address.scheme not in ("http", "https") or not address.hostname
                or address.username is not None or address.fragment or address.port == 0):
            raise TedError("invalid DashData URL")
        interval = options.get("interval_seconds", 30)
        if type(interval) not in (int, float) or not 0 < interval <= threading.TIMEOUT_MAX:
            raise TedError("invalid poll interval")
        user, password = keys.get("ted_username", ""), keys.get("ted_password", "")
        if (not isinstance(user, str) or not isinstance(password, str)
                or bool(user) != bool(password) or ":" in user):
            raise TedError("supply both TED credentials or neither")
        settings.update(enabled=True, url=url, interval_seconds=interval)
    except (ValueError, TedError) as exc:
        reason = str(exc) if isinstance(exc, TedError) else "invalid DashData URL"
        settings["disabled_reason"] = reason
        print(f"Warning: skipping TED Pro ({reason}).", file=sys.stderr)


def read_kw(url, keys, timeout):
    address = urlsplit(url)
    connection = http.client.HTTPSConnection if address.scheme == "https" else http.client.HTTPConnection
    client = connection(address.hostname, address.port, timeout=timeout)
    path = address.path or "/"
    if address.query:
        path += "?" + address.query
    headers = {}
    if keys.get("ted_username"):
        pair = f"{keys['ted_username']}:{keys['ted_password']}".encode("utf-8")
        headers["Authorization"] = "Basic " + base64.b64encode(pair).decode("ascii")
    try:
        # Never follow redirects with the meter's credentials.
        client.request("GET", path, headers=headers)
        with client.getresponse() as response:
            if response.status != 200:
                raise TedError(f"HTTP {response.status}")
            body = response.read(65537)
    finally:
        client.close()
    if len(body) > 65536 or b"<!DOCTYPE" in body:
        raise TedError("Invalid DashData response")
    root = ET.fromstring(body)
    values = root.findall("Now")
    if root.tag != "DashData" or len(values) != 1 or len(values[0]):
        raise TedError("Expected DashData/Now")
    watts = float(values[0].text or "")
    if not math.isfinite(watts) or watts < 0:
        raise TedError("Invalid TED wattage")
    return watts / 1000


def poll(m, keys, clock=time.time):
    # Network I/O must never hold the monitor lock or advance the radio clock.
    kw = error = None
    try:
        kw = read_kw(m.cfg["ted"]["url"], keys, m.cfg["network_timeout"])
    except TedError as exc:
        error = str(exc)
    except (ET.ParseError, ValueError, LookupError, OverflowError):
        error = "Invalid DashData response"
    except (OSError, http.client.HTTPException) as exc:
        error = type(exc).__name__
    m.record_ted(clock(), kw, error)


def run(m, keys, stop):
    interval = m.cfg["ted"]["interval_seconds"]
    while not stop.is_set():
        start = time.monotonic()
        poll(m, keys)
        elapsed = time.monotonic() - start
        stop.wait(interval - elapsed if elapsed < interval else interval)

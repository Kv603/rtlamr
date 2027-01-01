"""Bounded network operations. Each destination runs in its own worker."""
from collections import defaultdict
from datetime import datetime, timezone
import http.client
import json
import queue
import secrets
import socket
import ssl
import threading
import time

from .store import TARGETS


def number(value):
    return format(value, ".14g")


def mqtt_string(value):
    data = value.encode()
    return len(data).to_bytes(2, "big") + data


def mqtt_packet(op, data):
    result = bytearray([op])
    size = len(data)
    while size >= 128:
        result.append((size % 128) | 128)
        size //= 128
    result.append(size)
    return result + data


def mqtt_send(broker, keys, timeout, topic, payload):
    """One MQTT 3.1.1 clean session and one QoS 1 publish. Require both ACKs."""
    flags = 2
    identity = mqtt_string("amr" + secrets.token_hex(8))
    for field, flag in (("mqtt_username", 128), ("mqtt_password", 64)):
        if keys.get(field):
            flags |= flag
            identity += mqtt_string(keys[field])
    hello = mqtt_string("MQTT") + bytes([4, flags, 0, 30]) + identity
    body = mqtt_string(topic) + b"\x00\x01" + payload.encode()
    host = broker["host"]
    with socket.create_connection((host, broker["port"]), timeout) as sock:
        stream = ssl.create_default_context().wrap_socket(sock, server_hostname=host) if broker["tls"] else sock
        with stream, stream.makefile("rb") as reply:
            stream.sendall(mqtt_packet(0x10, hello))
            if reply.read(4) != b"\x20\x02\x00\x00":
                raise ConnectionError("MQTT connection rejected")
            stream.sendall(mqtt_packet(0x32, body))
            if reply.read(4) != b"\x40\x02\x00\x01":
                raise ConnectionError("MQTT acknowledgement missing")
            stream.sendall(b"\xe0\x00")


def metrics(row):
    return (row["raw"], row["kwh"], row["kw"], row["gap"])


def request_body(name, target, key, rows):
    if name == "thingspeak":
        updates = []
        for row in rows:
            stamp = datetime.fromtimestamp(row["end"], timezone.utc).isoformat()
            fields = {f"field{i}": value for i, value in enumerate(metrics(row), 1)
                      if value is not None}
            updates.append(dict(created_at=stamp, **fields))
        path = f"/channels/{target['channel']}/bulk_update.json"
        return path, {}, json.dumps(dict(write_api_key=key, updates=updates))
    path = f"/api/v2/feed/{target['feed']}"
    headers = {"api-key": key}
    labels = ("Consumption", "kWh", "kW", "SecondsSinceLast")
    points = [(row["end"], label, value) for row in rows
              for label, value in zip(labels, metrics(row)) if value is not None]
    if target["mode"] == "json" or (target["mode"] == "auto" and len(rows) > 1):
        data = defaultdict(list)
        for t, label, value in points:
            data[label].append(dict(epoch=t, value=value))
        return path, headers, json.dumps({"data": data})
    headers["Content-Type"] = "text/csv"
    return path + ".csv", headers, "\n".join(f"{t},{label},{number(v)}" for t, label, v in points)


class Transport:
    hosts = {"iotplotter": "iotplotter.com", "thingspeak": "api.thingspeak.com"}

    def __init__(self, cfg, keys):
        self.cfg = cfg
        self.keys = keys
        self.timeout = cfg["network_timeout"]

    def mqtt(self, topic, payload):
        mqtt_send(self.cfg["mqtt"], self.keys, self.timeout, topic, payload)

    def send(self, name, rows):
        if name == "influx":
            lines = [f"power,where=psnh,type=amr kwh={number(r['kwh'])},kw={number(r['kw'])} "
                     f"{r['end'] * 1_000_000_000}" for r in rows]
            self.mqtt("timeseries/power", "\n".join(lines))
            return
        path, headers, body = request_body(name, self.cfg[name], self.keys[name + "_key"], rows)
        headers.setdefault("Content-Type", "application/json")
        conn = http.client.HTTPSConnection(self.hosts[name], timeout=self.timeout)
        try:
            conn.request("POST", path, body.encode(), headers)
            response = conn.getresponse()
            if response.status != 200:
                raise http.client.HTTPException(response.status)
            if name == "thingspeak" and json.loads(response.read(4096)).get("success") is not True:
                raise ValueError("bulk update rejected")
        finally:
            conn.close()


def batch_size(cfg, name):
    if (name == "influx" and not cfg[name]["batch"]
            or name == "iotplotter" and cfg[name]["mode"] == "single"):
        return 1
    return 960


def pending(m, name, now=None):
    """Join to the current interval at dispatch, including any delayed IDM confirmation."""
    replace = name == "influx" and m.cfg[name]["replace"]
    query = """SELECT end,kwh,kw,raw,gap FROM delivery JOIN intervals USING(end)
               WHERE dest=? AND skipped=0 AND kwh IS NOT NULL
               AND (sent_kwh IS NULL OR (? AND abs(sent_kwh-kwh)>1e-12))"""
    if now is None:
        return m.one("SELECT count(*) FROM (" + query + ")", (name, replace))[0]
    limit = batch_size(m.cfg, name)
    order = "DESC" if limit == 1 else "ASC"
    query += f" AND (state='confirmed' OR end<=?) AND end>=? ORDER BY end {order} LIMIT ?"
    return [dict(r) for r in m.sql(query, (name, replace, now - m.cfg["confirmation_seconds"],
                                          m.cutoff(now), limit))]


class Publisher:
    def __init__(self, monitor, transport, clock=time.time):
        self.m = monitor
        self.transport = transport
        self.clock = clock

    def attempt(self, name):
        m = self.m
        if not m.cfg[name]["enabled"]:
            return False
        with m.lock, m.db:
            now = self.clock()
            if name == "mqtt":
                try:
                    topic, value, t = m.primary.get_nowait()
                except queue.Empty:
                    return False
                if ((topic == "power/kw" and now - t >= m.timeout)
                        or (topic == "power/kw/ted" and now - t >= m.ted_timeout)
                        or (topic == "power/kw/emporia" and now - t >= m.emporia_timeout)
                        or (topic == "power/kwh" and m.floor(now) != t)):
                    m.counts["mqtt_dropped"] += 1
                    return True
            else:
                last = m.one("SELECT attempt FROM uploads WHERE dest=?", (name,))[0]
                if last is not None and now < last + m.cfg[name]["spacing"]:
                    return False
                rows = pending(m, name, now)
                if not rows:
                    return False
            m.sql("UPDATE uploads SET attempt=? WHERE dest=?", (now, name))
        # Commit the reservation and release the lock before DNS, TLS or network I/O.
        try:
            if name == "mqtt":
                self.transport.mqtt(topic, number(value))
            else:
                self.transport.send(name, rows)
        except Exception as exc:
            # Never expose URLs, credentials, server replies or exception messages.
            error = type(exc).__name__
            if isinstance(exc, http.client.HTTPException) and exc.args and type(exc.args[0]) is int:
                error = f"HTTP {exc.args[0]}"
            with m.lock, m.db:
                m.sql("""UPDATE uploads SET failure=?,error=?,failures=failures+1
                         WHERE dest=?""", (self.clock(), error, name))
            return True
        with m.lock, m.db:
            m.sql("UPDATE uploads SET success=? WHERE dest=?", (self.clock(), name))
            if name != "mqtt":
                m.db.executemany("UPDATE delivery SET sent_kwh=? WHERE dest=? AND end=?",
                                 [(r["kwh"], name, r["end"]) for r in rows])
                if batch_size(m.cfg, name) == 1:
                    m.sql("""UPDATE delivery SET skipped=1 WHERE dest=? AND end<?
                             AND sent_kwh IS NULL""", (name, rows[0]["end"]))
        return True

    def start(self, stop):
        def run(name):
            while not stop.is_set():
                if not self.attempt(name) or name != "mqtt":
                    stop.wait(0.5)

        workers = []
        for name in ("mqtt", *TARGETS):
            if self.m.cfg[name]["enabled"]:
                worker = threading.Thread(target=run, args=(name,), daemon=True, name=name)
                worker.start()
                workers.append(worker)
        return workers

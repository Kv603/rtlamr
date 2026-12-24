"""Integration check for a real reader build against simulated rtl_tcp."""
import binascii
import json
import os
import shutil
import struct
import subprocess
import threading
import time
import unittest

from amr.reader import Supervisor, launch, stop_child
from test_monitor import BASE, Case
from radio import Radio, Stream

EXE = os.getenv("TEST_RTLAMR") or shutil.which("rtlamr")
if not EXE and (BASE / "bin/rtlamr.exe").is_file() and os.name == "nt":
    EXE = str(BASE / "bin/rtlamr.exe")


def checksum(data):
    return struct.pack(">H", binascii.crc_hqx(data, 0xffff) ^ 0xffff)


def samples(packet):
    """Synthetic Manchester I/Q with 72 samples per chip, for loopback only."""
    low = b"\x7f\x7f" * 72
    high = b"\xf0\x7f" * 72
    symbols = [low + high, high + low]
    return b"".join(symbols[(value >> bit) & 1] for value in packet for bit in reversed(range(8)))


class MeterStream(Stream):
    def handle(self):
        self.request.sendall(struct.pack(">4sII", b"RTL0", 5, 29))
        # Exercise the actual Go meter filter as well as both JSON encoders.
        quiet = b"\x7f" * 262144
        for meter in (87654321, 12345678):
            report = struct.pack(">BBIIH", 0x1e, 7, meter, 1300, 0)
            self.request.sendall(quiet + samples(b"\x16\xa3" + report + checksum(report)))
        report = bytearray(92)
        report[:4] = b"\x55\x55\x16\xa3"
        report[9:13] = struct.pack(">I", 12345678)
        report[13] = 255
        report[29:33] = struct.pack(">I", 1300)
        report[33:35] = struct.pack(">H", 95 << 7)
        report[86:88] = struct.pack(">H", int(time.time() % 300 * 16))
        report[88:90] = checksum(report[9:13])
        report[90:] = checksum(report[4:90])
        self.request.sendall(quiet + samples(report) + quiet * 2)
        self.request.settimeout(3)
        try:
            while self.request.recv(256):
                pass
        except OSError:
            pass


@unittest.skipUnless(EXE, "Build rtlamr or set TEST_RTLAMR for the radio integration test")
class Binary(Case):
    def test_compiled_reader_decodes_both_messages(self):
        with Radio(("127.0.0.1", 0), MeterStream) as service:
            self.cfg.update(reader=EXE, server=f"127.0.0.1:{service.server_address[1]}")
            radio = threading.Thread(target=service.handle_request, daemon=True)
            radio.start()
            child = launch(self.cfg)
            try:
                output, _ = child.communicate(timeout=6)
            except subprocess.TimeoutExpired:
                stop_child(child)
                output, _ = child.communicate()
            radio.join(4)
        records = [json.loads(line) for line in output.splitlines()]
        self.assertEqual([r["Type"] for r in records], ["SCM+", "IDM"])
        self.m.closed = None
        self.m.connected(time.time()-10)
        for message in output.splitlines():
            self.assertTrue(self.m.ingest(message, time.time()))
        self.assertEqual(self.m.live["raw"], 1300)
        self.assertEqual(self.m.one("SELECT count(*) FROM intervals WHERE state='confirmed'")[0],47)
        self.assertAlmostEqual(self.m.one("SELECT kw FROM intervals WHERE counter=255")[0],1.14)

    def test_reader_connects_restarts_and_stops(self):
        self.m.observing = self.m.closed = None
        with Radio(("127.0.0.1", 0), Stream) as service:
            self.cfg.update(reader=EXE, server=f"127.0.0.1:{service.server_address[1]}",
                            initial_timeout=1, silence_limit=1)
            radio = threading.Thread(target=service.serve_forever, args=(.05,), daemon=True)
            radio.start()
            stop = threading.Event()
            worker = threading.Thread(target=Supervisor(self.m,stop).run)
            worker.start()
            try:
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    if self.m.process["restarts"] and self.m.process["state"] == "running":
                        break
                    time.sleep(.025)
                self.assertEqual(self.m.process["reason"], "No valid meter messages")
                self.assertEqual(self.m.process["state"], "running")
            finally:
                stop.set()
                worker.join(6)
                service.shutdown()
            self.assertFalse(worker.is_alive())
            self.assertIsNone(self.m.process["pid"])

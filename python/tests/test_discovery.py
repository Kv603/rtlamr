import csv
from pathlib import Path
import tempfile
import threading
import unittest

from amr.discovery import discover, observe, rows
from radio import Radio
from test_binary import EXE, MeterStream
from test_monitor import T, line


class Discovery(unittest.TestCase):
    def test_summary_ignores_usage_and_repeated_transmissions(self):
        seen = {}
        for dt in (0, .1, 30):
            observe(seen, line(T+dt, EndpointID=100, EndpointType=7, Consumption=99999))
        observe(seen, line(T+32, "IDM", ERTSerialNumber=100, ERTType=7, LastConsumptionCount=99999))
        observe(seen, line(T, "SCM", ID=300, Type=5, Consumption=99999))
        observe(seen, "bad")
        observe(seen, line(T, EndpointID=0, EndpointType=7))
        self.assertEqual(rows(seen), [[100,"7",2,1,0,32.0], [300,"5",0,0,1,0.0]])
        self.assertNotIn("99999", str(seen))

    @unittest.skipUnless(EXE, "Build rtlamr to exercise the unfiltered decoder")
    def test_bounded_scan_no_measurement_database(self):
        with tempfile.TemporaryDirectory() as tmp, Radio(("127.0.0.1", 0), MeterStream) as service:
            directory = Path(tmp)
            radio = threading.Thread(target=service.handle_request, daemon=True)
            radio.start()
            discover(dict(reader=EXE, server=f"127.0.0.1:{service.server_address[1]}",
                          startup_seconds=4), 1, directory)
            radio.join(3)
            files = list(directory.iterdir())
            self.assertEqual(len(files), 1)
            self.assertEqual(files[0].suffix, ".csv")
            with files[0].open(newline="") as file:
                results = list(csv.DictReader(file))
            self.assertEqual({r["Meter ID"] for r in results}, {"12345678", "87654321"})
            self.assertEqual(sum(int(r["SCM+"]) for r in results), 2)
            self.assertEqual(sum(int(r["IDM"]) for r in results), 1)

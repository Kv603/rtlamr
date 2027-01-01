from contextlib import redirect_stderr, redirect_stdout
import io
import subprocess
import sys
import threading
import unittest
from unittest.mock import patch

from radio import Radio, Stream
from test_binary import EXE, MeterStream
from test_monitor import BASE, T, line
from watch_meters import main


class WatchMeters(unittest.TestCase):
    def run_reader(self, args, readings):
        output = io.StringIO()
        with patch("watch_meters.subprocess.Popen") as spawn, redirect_stdout(output):
            child = spawn.return_value
            child.stdout = readings
            child.wait.return_value = 0
            child.poll.return_value = 0
            self.assertEqual(main(args), 0)
        return spawn.call_args.args[0], output.getvalue().splitlines()

    def test_default_scan_counts_every_reading_across_formats(self):
        reading = line(T, EndpointID=42).encode()
        command, output = self.run_reader([], [
            reading, reading, line(T, "SCM", ID=10), line(T, "IDM", ERTSerialNumber=42),
            "bad JSON", "null", line(T, EndpointID=True), line(T, EndpointID=0),
            line(T, "SCM", ID=2),
        ])
        self.assertIn("-duration=120s", command)
        self.assertIn("-format=json", command)
        self.assertIn("-msgtype=scm,scm+,idm", command)
        self.assertFalse(any(arg.startswith("-filterid=") for arg in command))
        self.assertEqual(output, [
            "42\tSCM+\tchecksum=valid", "42\tSCM+\tchecksum=valid",
            "10\tSCM\tchecksum=valid", "42\tIDM\tchecksum=valid", "2\tSCM\tchecksum=valid", "",
            "Count\tMeter ID\tSCM\tSCM+\tIDM",
            "1\t2\t1\t0\t0", "1\t10\t1\t0\t0", "3\t42\t0\t2\t1",
        ])

    def test_filters_apply_to_live_output_and_summary(self):
        command, output = self.run_reader(
            ["-filterid=42,10", "-filterid", "2", "-msgtype=scm+,idm"],
            [line(T, EndpointID=2), line(T, EndpointID=9), line(T, "IDM", ERTSerialNumber=42)])
        self.assertIn("-filterid=2,10,42", command)
        self.assertIn("-msgtype=scm+,idm", command)
        self.assertEqual(output, [
            "2\tSCM+\tchecksum=valid", "42\tIDM\tchecksum=valid", "",
            "Count\tMeter ID\tSCM+\tIDM", "1\t2\t1\t0", "1\t42\t0\t1",
        ])

    def test_reader_checksum_results_and_custom_types(self):
        _, output = self.run_reader(["-msgtype=netidm,scm,netidm"], [
            line(T, "NetIDM", ERTSerialNumber=42, ChecksumValid=False),
            '{"Type":"SCM","ChecksumValid":true,"Message":{"ID":42,"ChecksumVal":0}}',
            line(T, "Other", ID=42),
            '{"Type":null,"Message":{"ID":42}}',
        ])
        self.assertEqual(output, [
            "42\tNetIDM\tchecksum=invalid", "42\tSCM\tchecksum=valid",
            "42\tOther\tchecksum=unknown", "",
            "Count\tMeter ID\tNetIDM\tSCM\tOther", "3\t42\t1\t1\t1",
        ])

    def test_all_expands_to_reader_protocols(self):
        _, output = self.run_reader(["-msgtype=all"], [line(T, "R900", ID=8)])
        self.assertEqual(output, [
            "8\tR900\tchecksum=valid", "", "Count\tMeter ID\tSCM\tSCM+\tIDM\tR900",
            "1\t8\t0\t0\t0\t1",
        ])

    def test_invalid_options_do_not_launch_reader(self):
        with patch("watch_meters.subprocess.Popen") as spawn, redirect_stderr(io.StringIO()):
            for option in ("-filterid=1,,2", "-filterid=-1", "-filterid=4294967296", "--seconds=0"):
                with self.subTest(option=option), self.assertRaises(SystemExit) as error:
                    main([option])
                self.assertEqual(error.exception.code, 2)
            spawn.assert_not_called()

    def scan(self, stream):
        with Radio(("127.0.0.1", 0), stream) as radio:
            worker = threading.Thread(target=radio.handle_request, daemon=True)
            worker.start()
            result = subprocess.run(
                [sys.executable, BASE / "watch_meters.py", "--reader", EXE, "--seconds", "1",
                 "--server", f"127.0.0.1:{radio.server_address[1]}"],
                capture_output=True, text=True, timeout=8)
            worker.join(3)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    @unittest.skipUnless(EXE, "Build rtlamr or set TEST_RTLAMR to test a quiet receiver")
    def test_scan_finishes_without_readings(self):
        self.assertEqual(self.scan(Stream).strip(), "Count\tMeter ID\tSCM\tSCM+\tIDM")

    @unittest.skipUnless(EXE, "Build rtlamr or set TEST_RTLAMR to test live readings")
    def test_compiled_reader_type_totals(self):
        live, summary = self.scan(MeterStream).split("\n\n")
        self.assertCountEqual(live.splitlines(), [
            "87654321\tSCM+\tchecksum=valid", "12345678\tSCM+\tchecksum=valid",
            "12345678\tIDM\tchecksum=valid",
        ])
        self.assertEqual(summary.splitlines(), [
            "Count\tMeter ID\tSCM\tSCM+\tIDM", "1\t87654321\t0\t1\t0", "2\t12345678\t0\t1\t1",
        ])

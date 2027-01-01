from contextlib import redirect_stderr, redirect_stdout
import io
import subprocess
import sys
import threading
import unittest
from unittest.mock import patch

from radio import Radio, Stream
from test_binary import EXE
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
        self.assertEqual(output, ["42", "42", "10", "42", "2", "",
                                  "Count\tMeter ID", "1\t2", "1\t10", "3\t42"])

    def test_filters_apply_to_live_output_and_summary(self):
        command, output = self.run_reader(
            ["-filterid=42,10", "-filterid", "2", "-msgtype=scm+,idm"],
            [line(T, EndpointID=2), line(T, EndpointID=9), line(T, "IDM", ERTSerialNumber=42)])
        self.assertIn("-filterid=2,10,42", command)
        self.assertIn("-msgtype=scm+,idm", command)
        self.assertEqual(output, ["2", "42", "", "Count\tMeter ID", "1\t2", "1\t42"])

    def test_invalid_options_do_not_launch_reader(self):
        with patch("watch_meters.subprocess.Popen") as spawn, redirect_stderr(io.StringIO()):
            for option in ("-filterid=1,,2", "-filterid=-1", "-filterid=4294967296", "--seconds=0"):
                with self.subTest(option=option), self.assertRaises(SystemExit) as error:
                    main([option])
                self.assertEqual(error.exception.code, 2)
            spawn.assert_not_called()

    @unittest.skipUnless(EXE, "Build rtlamr or set TEST_RTLAMR to test a quiet receiver")
    def test_scan_finishes_without_readings(self):
        with Radio(("127.0.0.1", 0), Stream) as radio:
            worker = threading.Thread(target=radio.handle_request, daemon=True)
            worker.start()
            result = subprocess.run(
                [sys.executable, BASE / "watch_meters.py", "--reader", EXE, "--seconds", "1",
                 "--server", f"127.0.0.1:{radio.server_address[1]}"],
                capture_output=True, text=True, timeout=8)
            worker.join(3)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "Count\tMeter ID")

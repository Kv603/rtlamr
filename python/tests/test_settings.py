from contextlib import redirect_stderr
import io
import json
import os
from pathlib import Path
from unittest.mock import patch

from amr.settings import configure_publishers, load
from amr.store import TARGETS
from amr.web import diagnostics
from test_monitor import BASE, Case


class Settings(Case):
    @patch.dict(os.environ, {"AMR_LIVE_AVERAGE_SECONDS": ""})
    def test_live_average_seconds(self):
        path = Path(self.tmp.name) / "site.toml"
        sample = (BASE / "config/monitor.toml").read_text(encoding="utf8")
        base = "\n".join(s for s in sample.splitlines() if not s.startswith("live_average_seconds"))
        path.write_text(base, encoding="utf8")
        self.assertEqual(load(path, replay=True)[0]["live_average_seconds"], 300)
        for value in ("0", "-1", "true", "1.5"):
            with self.subTest(value=value):
                path.write_text(f"live_average_seconds = {value}\n" + base, encoding="utf8")
                with self.assertRaisesRegex(ValueError, "live_average_seconds"):
                    load(path, replay=True)
        path.write_text("live_average_seconds = 120\n" + base, encoding="utf8")
        self.assertEqual(load(path, replay=True)[0]["live_average_seconds"], 120)
        os.environ["AMR_LIVE_AVERAGE_SECONDS"] = "90"
        self.assertEqual(load(path, replay=True)[0]["live_average_seconds"], 90)

    def test_message_history_size(self):
        path = Path(self.tmp.name) / "site.toml"
        sample = (BASE / "config/monitor.toml").read_text(encoding="utf8")
        base = "\n".join(s for s in sample.splitlines() if not s.startswith("message_history_size"))
        path.write_text(base, encoding="utf8")
        cfg, _ = load(path, replay=True)
        self.assertEqual(cfg["message_history_size"], 10)
        for value in ("0", "-1", "true", "1.5"):
            with self.subTest(value=value):
                path.write_text(f"message_history_size = {value}\n" + base, encoding="utf8")
                with self.assertRaisesRegex(ValueError, "message_history_size"):
                    load(path, replay=True)

    def configure(self, keys=None):
        path = Path(self.tmp.name) / "secrets.toml"
        if keys is not None:
            path.write_text(keys, encoding="utf8")
        output = io.StringIO()
        with redirect_stderr(output):
            configure_publishers(self.cfg, path, False)
        return output.getvalue()

    def test_no_publisher_sections(self):
        path = Path(self.tmp.name) / "site.toml"
        base = (BASE/"config/monitor.toml").read_text(encoding="utf8").split("[mqtt]")[0]
        path.write_text(base, encoding="utf8")
        warnings = io.StringIO()
        with redirect_stderr(warnings):
            cfg, _ = load(path)
        for name in ("mqtt", *TARGETS):
            self.assertFalse(cfg[name]["enabled"])
            self.assertIn("skipping " + name, warnings.getvalue())

    def test_missing_keys_skip_network_and_queue(self):
        self.enable("mqtt", *TARGETS)
        self.cfg["thingspeak"]["channel"] = "12"
        self.cfg["iotplotter"]["feed"] = "34"
        warnings = self.configure()
        self.steady()
        for name in ("mqtt", *TARGETS):
            self.assertIn("skipping " + name, warnings)
            self.assertFalse(self.pub.attempt(name))
            self.assertEqual(diagnostics(self.m, self.now)["uploads"][name]["pending"], 0)
        self.assertEqual(self.capture.received, [])
        self.assertAlmostEqual(self.slot()["kw"], 1.2)

    def test_partial_credentials_do_not_block_valid_target(self):
        self.enable("mqtt", *TARGETS)
        self.cfg["iotplotter"]["feed"] = "34"
        warnings = self.configure('mqtt_password="private"\niotplotter_key="test-api-key"')
        self.assertIn("skipping mqtt", warnings)
        self.assertIn("skipping influx", warnings)
        self.assertIn("skipping thingspeak", warnings)
        self.assertNotIn("skipping iotplotter", warnings)
        self.steady()
        self.now += 900
        self.assertTrue(self.pub.attempt("iotplotter"))
        self.assertFalse(self.pub.attempt("mqtt"))
        output = warnings + json.dumps(diagnostics(self.m, self.now))
        for secret in ("private", "test-api-key"):
            self.assertNotIn(secret, output)

    def test_bad_influx_spacing_only_skips_influx(self):
        self.enable("mqtt", "influx")
        self.cfg["influx"]["spacing"] = -1
        warnings = self.configure('mqtt_username="user"\nmqtt_password="password"')
        self.assertIn("skipping influx", warnings)
        self.assertTrue(self.cfg["mqtt"]["enabled"])
        self.assertFalse(self.cfg["influx"]["enabled"])

    def test_intentionally_disabled_and_replay_are_quiet(self):
        self.assertEqual(self.configure(), "")
        self.enable("mqtt", *TARGETS)
        configure_publishers(self.cfg, Path(self.tmp.name)/"absent", True)
        self.assertFalse(any(self.cfg[name]["enabled"] for name in ("mqtt", *TARGETS)))

"""Exercise the optional PyEmVue worker without an account or network."""
from contextlib import redirect_stderr
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import sys
import threading
from types import SimpleNamespace as Record
from unittest.mock import Mock, patch

from amr import emporia
from amr.settings import load
from amr.web import diagnostics, graph
from test_monitor import BASE, Case, T, scm


KEYS = dict(emporia_username="private@example.org", emporia_password="private-password")


def monitor(serial, parent=None, kind="MONITOR"):
    return Record(device_type=kind, device_id=serial, parent_device_id=parent, parent_device_gid=0)


def series(value=.04, attribute=None):
    channel = Record(device_id="vue", channel_id="Mains",
                     usages=[Record(value=value, attribute=attribute)])
    return Record(start=datetime.fromtimestamp(T, timezone.utc),
                  end=datetime.fromtimestamp(T+60, timezone.utc),
                  scale="MINUTE", energy_unit="KILOWATT_HOURS",
                  device_usage_series=[Record(device_id="vue", channel_usage_series=[channel])])


class Emporia(Case):
    def test_opt_in_settings_and_replay(self):
        path = Path(self.tmp.name) / "site.toml"
        sample = (BASE / "config/monitor.toml").read_text(encoding="utf8")
        base = sample.split("[emporia]")[0] + "[mqtt]" + sample.split("[mqtt]")[1]
        path.write_text(base, encoding="utf8")
        path.with_name("secrets.toml").write_text('emporia_username="user"\nemporia_password="pass"')
        self.assertFalse(load(path)[0]["emporia"]["enabled"])
        enabled = base + "\n[emporia]\nenabled=true\n"
        path.write_text(enabled, encoding="utf8")
        cfg, keys = load(path)
        self.assertEqual(cfg["emporia"], dict(enabled=True, interval_seconds=60, device_id=""))
        self.assertEqual(keys["emporia_password"], "pass")
        path.write_text(enabled + 'interval_seconds=90\ndevice_id="vue"', encoding="utf8")
        self.assertEqual(load(path)[0]["emporia"], dict(enabled=True, interval_seconds=90, device_id="vue"))
        cfg, keys = load(path, replay=True)
        self.assertFalse(cfg["emporia"]["enabled"])
        self.assertEqual(keys, {})

    def test_bad_settings_and_missing_package_leave_radio_running(self):
        warnings = io.StringIO()
        for opts, keys in [({}, {}), ({}, dict(emporia_username="private")),
                           (dict(interval_seconds=0), KEYS), (dict(interval_seconds=True), KEYS),
                           (dict(device_id="private,other"), KEYS)]:
            self.cfg["emporia"] = dict(enabled=True, **opts)
            with redirect_stderr(warnings):
                emporia.configure(self.cfg, keys, False)
            self.assertFalse(self.cfg["emporia"]["enabled"])
            self.assertTrue(self.cfg["emporia"]["disabled_reason"])
        self.assertNotIn("private", warnings.getvalue())
        self.enable("emporia")
        with patch.dict(sys.modules, {"pyemvue": None}):
            emporia.run(self.m, KEYS, threading.Event(), lambda: T)
        self.assertIn("PyEmVue", self.m.emporia["error"])
        self.steady()
        self.assertEqual(graph(self.m, self.now, "")["latest"]["source"], "SCM+")

    def poll(self, client, attempts=1):
        self.enable("emporia")
        stop = threading.Event()
        factory = Mock(return_value=client)

        def wait(seconds):
            self.assertAlmostEqual(seconds, self.cfg["emporia"]["interval_seconds"])
            if stop.wait.call_count >= attempts:
                stop.set()

        with patch.dict(sys.modules, {"pyemvue": Record(PyEmVue=factory)}), \
                patch.object(stop, "wait", side_effect=wait), patch("time.monotonic", return_value=1):
            emporia.run(self.m, KEYS, stop, lambda: T+87)
        return factory

    def test_last_complete_minute_mains_only_and_session_reuse(self):
        client = Mock()
        client.get_devices_v1.return_value = [monitor("plug", kind="PLUG"), monitor("child", "vue"),
                                              monitor("vue")]
        result = series()
        result.device_usage_series[0].channel_usage_series.insert(0, Record(channel_id="1"))
        result.device_usage_series.insert(0, Record(device_id="child"))
        client.get_usage_timeseries.return_value = result
        self.poll(client, 2)
        client.login.assert_called_once_with(username=KEYS["emporia_username"], password=KEYS["emporia_password"])
        client.get_devices_v1.assert_called_once()
        self.assertEqual(client.get_usage_timeseries.call_count, 2)
        client.get_usage_timeseries.assert_called_with(device_ids=["vue"], start=result.start,
                                                       end=result.end, scale="MINUTE",
                                                       energy_unit="KILOWATT_HOURS")
        current = graph(self.m, T+87, "")["latest"]
        self.assertEqual((current["source"], current["kw"], current["age"]), ("Emporia", 2.4, 27))

    def test_ambiguous_selection_and_explicit_serial(self):
        client = Mock()
        client.get_devices_v1.return_value = [monitor("vue"), monitor("other")]
        self.poll(client)
        client.get_usage_timeseries.assert_not_called()
        self.assertIn("device_id", self.m.emporia["error"])
        self.cfg["emporia"].update(device_id="vue", interval_seconds=90)
        client.get_usage_timeseries.return_value = series(0)
        self.poll(client)
        client.get_devices_v1.assert_called_once()
        self.assertEqual(self.m.emporia_status(T+239)["kw"], 0)
        self.assertEqual(self.m.emporia_status(T+240)["state"], "stale")
        self.assertIsNone(self.m.emporia["error"])

    def test_unusable_samples_are_never_treated_as_zero(self):
        client = Mock()
        self.cfg["emporia"]["device_id"] = "vue"
        self.enable("mqtt")
        wrong_range, wrong_unit, leg, empty = series(), series(), series(), series()
        wrong_range.end = wrong_range.start
        wrong_unit.energy_unit = "WATT_HOURS"
        leg.device_usage_series[0].channel_usage_series[0].channel_id = "Mains_A"
        empty.device_usage_series = []
        for data in (wrong_range, wrong_unit, leg, empty, series(0, "PARTIAL"), series(1, "GAP_FILLED"),
                     series(None), series(-1), series(True), series("x"), series(float("nan")),
                     series(float("inf"))):
            client.get_usage_timeseries.return_value = data
            self.poll(client)
            self.assertTrue(self.m.emporia["error"])
            self.assertIsNone(self.m.emporia["t"])
        self.assertTrue(self.m.primary.empty())
        self.assertIsNone(graph(self.m, T+87, "")["emporia"])

    def test_login_and_network_errors_are_private_and_recover(self):
        self.cfg["emporia"]["device_id"] = "vue"
        client = Mock()
        client.login.return_value = False
        self.poll(client)
        client.get_usage_timeseries.assert_not_called()
        self.assertIsNone(graph(self.m, T+87, "")["emporia_current"])
        client.login.return_value = True
        client.get_usage_timeseries.side_effect = [TimeoutError("private-password"), series()]
        self.poll(client)
        stats = diagnostics(self.m, T+87)
        self.assertEqual(stats["emporia"]["error"], "Emporia request failed")
        self.assertNotIn("private", json.dumps([stats, graph(self.m, T+87, "")]))
        self.poll(client)
        self.assertIsNone(self.m.emporia["error"])
        self.assertEqual(graph(self.m, T+87, "")["latest"]["source"], "Emporia")

    def test_priority_expiry_and_independent_radio_energy(self):
        self.steady()
        query = "display=city&energy=5h&view=overlay"
        before = graph(self.m, T+303, query)
        self.enable("ted", "emporia")
        self.m.record_emporia(T+303, T+300, 2.4, None)
        for mode in ("live", "overlay"):
            data = graph(self.m, T+303, "duration=1&view=" + mode)
            self.assertEqual(data["emporia"], [[T+243, T+300, 2.4, "emporia"]])
            self.assertEqual(data["latest"], data["emporia_current"])
        for mode in ("view=average", query, "display=marbles", "display=wall"):
            data = graph(self.m, T+303, mode)
            self.assertIsNone(data["emporia"])
            self.assertEqual(data["latest"]["source"], "Emporia")
        after = graph(self.m, T+303, query)
        for key in ("city_energy", "open_kwh", "live", "averages", "scm"):
            self.assertEqual(before[key], after[key])
        self.m.record_ted(T+304, 1.6, None)
        data = graph(self.m, T+305, "")
        self.assertEqual(data["latest"]["source"], "TED")
        self.assertEqual(data["emporia_current"]["kw"], 2.4)
        self.feed(scm(T+330, 210), T+330)
        self.feed(scm(T+360, 220), T+360)
        self.m.record_emporia(T+363, T+360, None, "Emporia request failed")
        self.assertEqual(graph(self.m, T+364, "")["latest"]["source"], "Emporia")
        self.feed(scm(T+390, 230), T+390)
        stale = graph(self.m, T+420, "")
        self.assertIsNone(stale["emporia_current"])
        self.assertEqual(stale["latest"], stale["scm"])
        self.assertEqual(stale["latest"]["state"], "current")
        self.assertEqual(self.m.last_valid, T+390)

    def test_history_has_gaps_survives_restart_and_expires(self):
        self.enable("emporia")
        self.m.record_emporia(T+65, T+60, 1, None)
        self.m.record_emporia(T+125, T+120, None, "timeout")
        self.m.record_emporia(T+182, T+180, .1, None)
        self.m.record_emporia(T+185, T+180, 0, None)
        self.now = T+190
        self.restart()
        data = graph(self.m, self.now, "")
        self.assertEqual(data["emporia"], [[T, T+60, 1, "emporia"], [T+120, T+180, 0, "emporia"]])
        self.assertEqual(data["missing"], [(T+60, T+120), (T+180, T+190)])
        self.assertIsNone(data["emporia_current"])
        self.cfg["emporia"]["enabled"] = False
        self.assertIsNone(graph(self.m, self.now, "")["emporia"])
        self.m.tick(T+self.cfg["retention_days"]*86400+61)
        self.assertEqual(self.m.one("SELECT min(end) FROM emporia_readings")[0], T+180)

    def test_mqtt_deduplicates_and_expires_by_measured_minute(self):
        self.enable("mqtt", "emporia")
        self.now = T+93
        self.m.record_emporia(T+63, T+60, 1.5, None)
        self.m.record_emporia(self.now, T+60, 1.5, None)
        self.assertTrue(self.pub.attempt("mqtt"))
        self.assertFalse(self.pub.attempt("mqtt"))
        self.m.record_emporia(T+127, T+120, 0, None)
        self.now = T+240
        self.assertTrue(self.pub.attempt("mqtt"))
        self.assertEqual(self.capture.received, [("power/kw/emporia", 1.5)])
        self.assertEqual(self.m.counts["mqtt_dropped"], 1)

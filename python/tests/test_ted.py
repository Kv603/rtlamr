"""Exercise DashData, source selection and failures without a TED device."""
from contextlib import redirect_stderr
import http.server
import io
import json
from pathlib import Path
import threading
from unittest.mock import patch

from amr import ted
from amr.settings import load
from amr.web import diagnostics, graph
from test_monitor import BASE, Case, T, scm


DASH = (b"<DashData><Now>1487</Now><TDY>25193</TDY><MTD>889763</MTD><Avg>43001</Avg>"
        b"<Proj>1333032</Proj><Voltage>1220</Voltage><Phase>195</Phase></DashData>")


class Device(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        s = self.server
        s.requests.append((self.path, self.headers.get("Authorization")))
        s.started.set()
        s.release.wait(3)
        self.send_response(s.status)
        self.send_header("Content-Length", str(len(s.body)))
        self.end_headers()
        try:
            self.wfile.write(s.body)
        except OSError:
            pass  # A timed-out client may have closed its end.

    def log_message(self, *args):
        pass


class Ted(Case):
    def device(self, interval=30):
        s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Device)
        s.release, s.started = threading.Event(), threading.Event()
        s.release.set()
        s.requests, s.body, s.status = [], DASH, 200
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        self.addCleanup(s.release.set)
        threading.Thread(target=s.serve_forever, args=(.01,), daemon=True).start()
        self.cfg["ted"].update(enabled=True, interval_seconds=interval,
                               url=f"http://127.0.0.1:{s.server_port}/dashdata?key=private")
        return s

    def poll(self, seconds, **keys):
        self.now = T+seconds
        ted.poll(self.m, keys, lambda: self.now)
        return graph(self.m, self.now, "view=overlay")

    def test_optional_settings_and_replay(self):
        path = Path(self.tmp.name) / "site.toml"
        sample = (BASE / "config/monitor.toml").read_text(encoding="utf8")
        base = sample.split("[ted]")[0] + "[mqtt]" + sample.split("[mqtt]")[1]
        path.write_text(base, encoding="utf8")
        self.assertFalse(load(path)[0]["ted"]["enabled"])
        section = '\n[ted]\nurl = "http://localhost/dashdata"\n'
        path.write_text(base + section, encoding="utf8")
        self.assertEqual(load(path)[0]["ted"]["interval_seconds"], 30)
        self.assertTrue(load(path)[0]["ted"]["enabled"])
        path.with_name("secrets.toml").write_text('ted_username="user"\nted_password="pass"')
        path.write_text(base + section + "interval_seconds = 12", encoding="utf8")
        cfg, keys = load(path)
        self.assertEqual(cfg["ted"]["interval_seconds"], 12)
        self.assertEqual(keys["ted_password"], "pass")
        self.assertNotIn("ted_password", cfg["ted"])
        cfg, keys = load(path, replay=True)
        self.assertFalse(cfg["ted"]["enabled"])
        self.assertEqual(keys, {})

    def test_invalid_configuration_is_isolated(self):
        warnings = io.StringIO()
        for opts, keys in [({"url":"file:///private"}, {}), ({"url":"http://user:private@host/"}, {}),
                           ({"url":"https://host:bad/"}, {}), ({"interval_seconds":0}, {}),
                           ({"interval_seconds":True}, {}), ({}, {"ted_password":"private"}),
                           ({}, {"ted_username":"private"})]:
            self.cfg["ted"] = {"url":"http://localhost/dashdata", **opts}
            with redirect_stderr(warnings):
                ted.configure(self.cfg, keys, False)
            self.assertFalse(self.cfg["ted"]["enabled"])
            self.assertTrue(self.cfg["ted"]["disabled_reason"])
        self.assertNotIn("private", warnings.getvalue())
        self.steady()
        self.assertAlmostEqual(self.slot()["kwh"], .1)

    def test_basic_auth_units_and_independent_history(self):
        device = self.device()
        self.steady()
        before = graph(self.m, T+301, "view=overlay")
        data = self.poll(301, ted_username="user", ted_password="pass")
        self.assertEqual(device.requests, [("/dashdata?key=private", "Basic dXNlcjpwYXNz")])
        self.assertEqual(data["latest"]["source"], "TED")
        self.assertEqual(data["latest"]["kw"], 1.487)
        self.assertEqual(data["scm"]["t"], T+300)
        for key in ("live", "averages", "open_kwh", "scm", "missing"):
            self.assertEqual(data[key], before[key])
        self.assertEqual(self.m.last_valid, T+300)
        self.assertEqual(self.m.one("SELECT count(*) FROM raw_messages")[0], 11)
        self.assertTrue(self.m.primary.empty())
        stats = diagnostics(self.m, T+303)
        self.assertEqual(stats["ted"]["age"], 2)
        self.assertEqual(stats["ted"]["kw"], 1.487)
        for value in ("private", "dXNlcjpwYXNz", "localhost", "127.0.0.1", "dashdata"):
            self.assertNotIn(value, json.dumps([data, stats]))

    def test_dashboard_readings_are_independent_of_trace_and_source_selection(self):
        self.steady()
        self.assertIsNone(graph(self.m, T+300, "")["ted_current"])
        self.enable("ted")
        self.assertEqual(graph(self.m, T+300, "")["ted_current"]["state"], "waiting")
        self.m.record_ted(T+301, 0, None)
        for view in ("live", "overlay", "average"):
            data = graph(self.m, T+305, "view=" + view)
            self.assertEqual(data["ted_current"], data["latest"])
            self.assertEqual(data["ted_current"]["kw"], 0)
            self.assertEqual(data["ted_current"]["age"], 4)
            self.assertAlmostEqual(data["scm"]["kw"], 1.2)
            self.assertEqual(data["scm"]["age"], 5)
        self.m.record_ted(T+331, None, "HTTP 401")
        fallback = graph(self.m, T+361, "")
        self.assertEqual(fallback["latest"], fallback["scm"])
        self.assertEqual(fallback["scm"]["state"], "current")
        self.assertEqual(fallback["ted_current"]["state"], "stale")
        self.assertEqual(fallback["ted_current"]["age"], 60)
        self.assertNotIn("HTTP 401", json.dumps(fallback))

    def test_graph_shows_both_traces_only_in_dashboard_live_views(self):
        self.steady()
        radio = graph(self.m, T+310, "duration=1")
        averages = graph(self.m, T+310, "view=average")["averages"]
        self.assertIsNone(radio["ted"])
        self.enable("ted")
        self.assertEqual(graph(self.m, T+310, "")["ted"], [])
        self.m.record_ted(T+220, 4.5, None)
        self.m.record_ted(T+270, 0, None)
        for view in ("live", "overlay"):
            data = graph(self.m, T+310, "duration=1&view=" + view)
            self.assertEqual(data["ted"], [[T+250, T+270, 4.5, "ted"], [T+270, T+310, 0, "ted"]])
            self.assertEqual(data["live"], radio["live"])
            self.assertEqual(data["missing"], [])
        for query in ("view=average", "view=overlay&display=wall", "view=overlay&display=city"):
            data = graph(self.m, T+310, query)
            self.assertIsNone(data["ted"])
            self.assertEqual(data["latest"]["source"], "TED")
            self.assertEqual(data["averages"], averages)

    def test_ted_only_graph_preserves_gaps_and_retained_history(self):
        self.cfg["ted"].update(enabled=True, interval_seconds=10)
        self.m.record_ted(T, 1, None)
        self.m.record_ted(T+10, None, "HTTP 503")
        self.m.record_ted(T+35, 2, None)
        self.now = T+60
        self.assertEqual(graph(self.m, self.now, "")["missing"], [(T+20, T+35), (T+55, T+60)])
        self.cfg["ted"]["interval_seconds"] = 30
        self.restart()
        self.steady(1, start=T+60)
        data = graph(self.m, T+90, "")
        self.assertEqual(data["begin"], T)
        self.assertEqual(data["ted"], [[T, T+20, 1, "ted"], [T+35, T+55, 2, "ted"]])
        self.assertEqual(data["missing"], [(T+20, T+35), (T+55, T+60)])
        self.assertEqual(data["latest"]["source"], "SCM+")
        self.assertEqual(data["averages"], [])
        self.cfg["ted"]["enabled"] = False
        self.assertEqual(graph(self.m, T+90, "")["begin"], T+60)
        self.assertIsNone(graph(self.m, T+90, "")["ted"])
        self.m.tick(T + self.cfg["retention_days"] * 86400 + 1)
        self.assertEqual(self.m.one("SELECT min(t) FROM ted_readings")[0], T+35)

    def test_expiry_fallback_held_and_recovery(self):
        device = self.device()
        self.steady(1)
        for dt in range(60, 331, 30):
            self.feed(scm(T+dt, 110), T+dt)
        self.assertTrue(self.m.status(T+330)["held"])
        self.poll(330)
        self.assertIsNone(device.requests[0][1])
        device.status = 401
        self.assertEqual(self.poll(360)["latest"]["source"], "TED")
        self.assertEqual(diagnostics(self.m, self.now)["ted"]["error"], "HTTP 401")
        self.assertEqual(graph(self.m, T+389, "")["latest"]["t"], T+330)
        fallback = self.poll(390)["latest"]
        self.assertEqual(fallback["source"], "SCM+")
        self.assertTrue(fallback["held"])
        self.assertEqual(graph(self.m, T+420, "")["latest"]["state"], "stale")
        device.status, device.body = 200, b"<DashData><Now>0</Now></DashData>"
        restored = self.poll(421)["latest"]
        self.assertEqual((restored["source"], restored["kw"]), ("TED", 0))
        self.assertIsNone(self.m.ted["error"])
        self.assertEqual(self.m.last_valid, T+330)

    def test_bad_xml_and_values_never_publish(self):
        device = self.device()
        self.enable("mqtt")
        for body in [b"not xml", b"<Other><Now>1</Now></Other>", b"<DashData/>",
                     b"<DashData><Now>1</Now><Now>2</Now></DashData>", b"x"*65537,
                     *(b"<DashData><Now>"+v+b"</Now></DashData>" for v in
                       (b"NaN", b"-1", b"inf", b"abc", b""))]:
            with self.subTest(body=body[:30]):
                device.body = body
                self.assertIsNone(self.poll(0)["latest"]["kw"])
                self.assertTrue(self.m.ted["error"])
                self.assertIsNone(self.m.ted["t"])
        self.assertTrue(self.m.primary.empty())

    def test_timeout_does_not_hold_radio_lock(self):
        device = self.device()
        device.release.clear()
        self.cfg["network_timeout"] = .3
        worker = threading.Thread(target=ted.poll, args=(self.m, {}, lambda: T+1))
        worker.start()
        self.addCleanup(worker.join, 1)
        self.assertTrue(device.started.wait(2))
        self.assertTrue(self.feed(scm(T), T))
        self.assertTrue(worker.is_alive())
        worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(self.m.ted["error"], "TimeoutError")
        self.assertEqual(self.m.last_valid, T)

    def test_worker_polls_immediately_and_stops(self):
        self.device(12)
        stop = threading.Event()
        with patch.object(stop, "wait", side_effect=lambda delay: stop.set()) as wait:
            ted.run(self.m, {}, stop)
        self.assertEqual(self.m.ted["kw"], 1.487)
        self.assertAlmostEqual(wait.call_args.args[0], 12, delta=1)

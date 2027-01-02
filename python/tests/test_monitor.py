"""Offline acceptance cases. Epoch zero for these tests is 2026-01-01 UTC."""
from datetime import datetime, timezone
import ipaddress
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from urllib.error import HTTPError
from urllib.request import urlopen

from amr.meter import energy
from amr.publish import Publisher, pending
from amr.reader import command, replay, Supervisor
from amr.settings import load
from amr.store import Monitor, TARGETS
from amr.web import diagnostics, graph, messages, server

BASE = Path(__file__).resolve().parents[1]
T = 1767225600


def line(t, kind="SCM+", **msg):
    return json.dumps(dict(Time=datetime.fromtimestamp(t, timezone.utc).isoformat(),
                           Type=kind, Message=msg))


def scm(t, count=100, meter=12345678):
    return line(t, EndpointID=meter, Consumption=count)


def idm(t, diffs, offset=0, index=0, **kwargs):
    return line(t, "IDM", ERTSerialNumber=12345678, ConsumptionIntervalCount=index,
                TransmitTimeOffset=offset * 16, DifferentialConsumptionIntervals=diffs, **kwargs)


class Capture:
    def __init__(self):
        self.received = []

    def mqtt(self, topic, payload):
        self.received.append((topic, float(payload)))

    def send(self, name, rows):
        self.received.append((name, rows))


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cfg, _ = load(BASE / "config/monitor.toml", replay=True)
        self.cfg.update(database=str(Path(self.tmp.name) / "test.db"), port=0, listen="127.0.0.1",
                        meter_id=12345678, wh_per_count=1, idm_wh_per_count=1, interval_offset=0)
        self.capture = Capture()
        self.now = T
        self.open()

    def open(self, connect=True):
        self.m = Monitor(self.cfg)
        self.addCleanup(self.m.db.close)
        if connect:
            self.m.connected(self.now)
        self.pub = Publisher(self.m, self.capture, lambda: self.now)

    def restart(self):
        self.m.db.close()
        self.open()

    def feed(self, packet, t):
        self.now = t
        return self.m.ingest(packet, t)

    def steady(self, pairs=10, delta=10, start=T):
        for i in range(pairs + 1):
            self.assertTrue(self.feed(scm(start + i * 30, 100 + i * delta), start + i * 30))

    def slot(self, seconds=300):
        return self.m.one("SELECT * FROM intervals WHERE end=?", (T + seconds,))

    def enable(self, *names):
        for name in names:
            self.cfg[name]["enabled"] = True

    def web(self):
        httpd = server(self.m, lambda: self.now)
        thread = threading.Thread(target=httpd.serve_forever, args=(.01,), daemon=True)
        thread.start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        return "http://127.0.0.1:" + str(httpd.server_port)


class Meter(Case):
    def test_01_baseline(self):
        self.steady(0)
        self.assertEqual(self.m.status(T)["state"], "baseline")
        self.assertIsNone(self.m.live["kw"])

    def test_02_replay_ten_pairs(self):
        with (BASE / "examples/sample.jsonl").open() as stream:
            replay(self.m, stream)
        self.assertEqual([round(r[0], 6) for r in self.m.sql(
            "SELECT kw FROM readings WHERE kw IS NOT NULL")], [1.2] * 10)
        self.assertAlmostEqual(self.slot()["kwh"], .1)
        self.assertEqual(self.slot()["state"], "provisional")

    def test_replay_keeps_identifiable_rejections(self):
        raw = b'{"Type":"IDM","Message":{}}\n'
        replay(self.m, [scm(T).encode(), raw, b"bad", scm(T+30).encode()])
        stats = diagnostics(self.m, T+30)
        self.assertEqual(stats["counts"]["discarded"], 2)
        self.assertEqual(stats["messages"]["IDM"],
                         [dict(received=T, line=raw.decode().rstrip(), reason="missing Time")])
        self.assertEqual(messages(self.m, T+30, "")["total"], 4)

    def test_03_zero_and_duplicates(self):
        self.steady(delta=0)
        self.assertFalse(self.feed(scm(self.now), self.now))
        self.assertEqual(self.m.counts["SCM+"], 11)
        self.assertEqual(self.m.status(self.now)["state"], "waiting")
        self.assertIsNone(self.m.status(self.now)["kw"])
        self.assertEqual(graph(self.m, self.now, "")["live"], [])
        self.assertEqual(self.slot()["kwh"], 0)
        for dt in [*range(330, 900, 30), 899]:
            self.assertTrue(self.feed(scm(T+dt), T+dt))
            self.assertIsNone(self.m.status(self.now)["kw"])
        self.assertTrue(self.feed(scm(T+900), T+900))
        self.assertEqual(self.m.status(self.now)["state"], "current")
        self.assertEqual(self.m.status(self.now)["kw"], 0)

    def test_irregular_rolling_window_and_independent_energy(self):
        for dt, count in [(0, 100), (60, 120), (150, 120), (210, 130), (330, 136)]:
            self.assertTrue(self.feed(scm(T+dt, count), T+dt))
            if dt == 150:
                # A 60 s increase and a 90 s flat pair, weighted by elapsed time.
                self.assertAlmostEqual(self.m.status(self.now)["kw"], 20 * 3.6 / 150)
        # At 330 s, only half the first pair is still in the window.
        expected = (10 + 10 + 6) * 3.6 / 300
        self.assertAlmostEqual(self.m.status(self.now)["kw"], expected)
        self.assertAlmostEqual(diagnostics(self.m, self.now)["live"]["kw"], expected)
        data = graph(self.m, self.now, "duration=1&view=overlay")
        self.assertEqual(data["live"], [[T+270, T+330, expected, "live"]])
        self.assertAlmostEqual(data["open_kwh"], .0015)
        self.assertAlmostEqual(self.slot()["kwh"], .0345)
        self.assertEqual(self.slot()["state"], "provisional")
        self.assertTrue(self.feed(idm(T+330, [45], 30), T+330))
        self.assertAlmostEqual(self.slot()["kwh"], .045)
        self.assertEqual(self.slot()["state"], "confirmed")
        self.assertEqual(self.m.status(self.now)["kw"], expected)
        self.restart()
        self.assertEqual(self.m.status(self.now)["kw"], expected)
        self.assertEqual(graph(self.m, self.now, "duration=1")["live"], data["live"])

    def test_hold_until_three_windows_then_resume(self):
        self.steady(1)
        for dt in range(60, 330, 30):
            self.assertTrue(self.feed(scm(T+dt, 110), T+dt))
            self.assertFalse(self.m.status(self.now)["held"])
        value = self.m.status(self.now)["kw"]
        self.assertAlmostEqual(value, .12)
        for dt in [*range(330, 930, 30), 929]:
            self.assertTrue(self.feed(scm(T+dt, 110), T+dt))
            status = self.m.status(self.now)
            self.assertEqual((status["kw"], status["held"]), (value, True))
        self.assertEqual(graph(self.m, self.now, "duration=1")["live"][-1][2:], [value, "held"])
        self.assertEqual(self.slot(600)["kwh"], 0)
        self.assertEqual(graph(self.m, self.now, "")["open_kwh"], 0)
        # Silence, other message types and rejected lines cannot confirm zero.
        self.assertFalse(self.feed(scm(T+930, 110, meter=1), T+930))
        self.assertTrue(self.feed(idm(T+930, [2], 30), T+930))
        self.assertEqual(self.m.status(T+930)["kw"], value)
        self.assertTrue(self.feed(scm(T+930, 110), T+930))
        self.assertEqual(self.m.status(self.now)["kw"], 0)
        self.assertFalse(self.m.status(self.now)["held"])
        self.assertTrue(self.feed(scm(T+960, 111), T+960))
        self.assertAlmostEqual(self.m.status(self.now)["kw"], .012)

    def test_custom_window_mqtt_and_counter_reset(self):
        self.cfg["live_average_seconds"] = 60
        self.restart()
        self.enable("mqtt")
        for dt, count in [(0, 100), (30, 100), (60, 120), (90, 120), (120, 120),
                          (180, 120), (210, 120), (240, 120)]:
            self.assertTrue(self.feed(scm(T+dt, count), T+dt))
            self.pub.attempt("mqtt")
        self.assertEqual(self.capture.received, [("power/kw", 1.2)] * 5 + [("power/kw", 0)])
        self.assertEqual(self.m.status(self.now)["average_seconds"], 60)
        self.assertTrue(self.feed(scm(T+270, 130), T+270))
        self.assertFalse(self.feed(scm(T+300, 1), T+300))
        self.assertTrue(self.feed(scm(T+330, 1), T+330))
        self.assertIsNone(self.m.status(self.now)["kw"])
        self.assertFalse(self.m.status(self.now)["held"])
        self.assertEqual(graph(self.m, self.now, "duration=1")["live"], [])

    def test_04_low_positive(self):
        self.steady(9, 0)
        self.feed(scm(T+300, 101), T+300)
        self.assertAlmostEqual(self.slot()["kw"], .012)
        self.assertAlmostEqual(self.slot()["kwh"], .001)

    def test_05_reject_and_confirm_reset(self):
        self.steady(1)
        for packet in ["bad", "null", "{}", scm(T+31, 0, 123), scm(T+30), scm(T+28),
                       scm(T+31, -1), scm(T+35, True), scm(T+1000), scm(T+45, 1000000),
                       scm(T+50, 1), idm(T+55, [512]), idm(T+55, [0], 55, PowerOutageFlags="*")]:
            self.assertFalse(self.feed(packet, T+55), packet)
        self.assertTrue(self.feed(scm(T+60, 120), T+60))
        self.assertAlmostEqual(self.m.live["kw"], 1.2)
        self.assertFalse(self.feed(scm(T+90, 0), T+90))
        self.assertTrue(self.feed(scm(T+120, 10), T+120))
        self.assertEqual(self.m.counts["resets"], 1)
        self.assertAlmostEqual(self.m.live["kw"], 1.2)
        self.assertGreaterEqual(self.m.counts["discarded"], 14)
        recent = diagnostics(self.m, self.now)["messages"]["SCM+"]
        self.assertEqual([r["reason"] for r in recent[:2]], [None, "possible reset"])

    def test_06_boundary_and_gap_split(self):
        segments = [(T+290, T+310, 1.8)]
        for a in [T,T+300]:
            self.assertAlmostEqual(energy(segments, a, a+300), .005)
        self.steady(9)
        for t in range(345, 601, 15):
            self.feed(scm(T+t, 215 + (t-345)//3), T+t)
        self.assertEqual([self.slot(x)["gap"] for x in (300,600)], [30,45])
        self.assertEqual(diagnostics(self.m, self.now)["longest"], 75)
        self.assertAlmostEqual(self.slot()["kwh"], .1)

    def test_07_correction(self):
        self.enable("influx")
        self.steady()
        self.feed(idm(T+420, [95], 120), T+420)
        self.assertEqual(self.slot()["state"], "confirmed")
        self.assertAlmostEqual(self.slot()["kw"], 1.14)
        self.assertEqual(pending(self.m, "influx", self.now)[0]["kwh"], .095)
        self.assertEqual(len(graph(self.m, self.now, "")["live"]), 10)

    def test_08_offset_wrap_overlap_and_late_scm(self):
        self.cfg["interval_offset"] = 37
        self.steady(9, start=T+37)
        self.assertTrue(self.feed(idm(T+345,[90,45],8,255), T+345))
        self.assertTrue(self.feed(scm(T+360,209), T+360))
        self.assertEqual(self.slot(337)["kwh"], .09)
        next_packet = idm(T+648,[12,90],11,0)
        self.assertTrue(self.feed(next_packet, T+648))
        self.assertFalse(self.feed(next_packet, T+649))
        self.assertFalse(self.feed(idm(T+650,[11],13,5), T+650))
        self.assertEqual(self.slot(637)["counter"], 0)
        self.assertEqual(self.m.one("SELECT count(*) FROM intervals WHERE state='confirmed'")[0],3)

    def test_09_one_packet_only(self):
        self.feed(idm(T+20, [1]*47, 20), T+20)
        data = graph(self.m,self.now,"view=average")
        self.assertEqual(len(data["averages"]), 47)
        self.assertEqual(data["begin"], T-47*300)
        self.assertEqual(data["completed"], 47)

    def test_10_outage_no_double_count(self):
        self.steady()
        self.feed(scm(T+1200,500), T+1200)
        self.assertAlmostEqual(self.m.live["unallocated_kwh"], .3)
        self.assertIsNone(self.m.live["kw"])
        self.feed(idm(T+1220,[100,80],20), T+1220)
        self.assertEqual(self.slot(600)["state"], "missing")
        self.assertIsNone(self.slot(600)["kw"])
        self.assertAlmostEqual(self.m.one("SELECT sum(kwh) FROM intervals")[0], .28)
        self.assertEqual(diagnostics(self.m,self.now)["gaps"][0]["seconds"], 900)

    def test_11_confirmed_zero(self):
        self.steady()
        self.feed(idm(T+310,[0],10), T+310)
        self.assertEqual(self.slot()["kw"], 0)
        self.assertEqual(self.slot()["state"], "confirmed")

    def test_12_retention_restart(self):
        self.steady()
        self.restart()
        self.assertEqual(len(graph(self.m, self.now, "")["live"]), 10)
        self.m.tick(T+86400*3)
        self.assertEqual(self.m.one("SELECT min(t) FROM readings")[0], T)
        self.m.tick(T+86400*3+30)
        self.assertEqual(self.m.one("SELECT min(t) FROM readings")[0], T+30)
        self.cfg["retention_days"] = 1
        self.m.tick(T+86400*3+60)
        self.assertIsNone(self.slot())
        self.assertIsNone(self.m.live)

    def test_flagged_and_misaligned(self):
        self.assertFalse(self.feed(idm(T+74,[1]), T+74))
        self.assertEqual(diagnostics(self.m,T+74)["rejected_phase"],74)
        self.assertTrue(self.feed(idm(T+75,[1,0],75,PowerOutageFlags="QAAAAAAA"), T+75))
        self.assertIsNone(self.slot(0)["kw"])
        self.assertEqual(self.slot(-300)["kw"], 0)

    def test_restart_does_not_bridge_pair(self):
        self.steady()
        self.restart()
        self.assertEqual(self.m.status(self.now)["state"], "stale")
        self.feed(scm(T+330,210), T+330)
        self.assertEqual(self.m.status(self.now)["state"], "baseline")
        self.assertEqual(len(self.m.spacing), 0)
        self.feed(scm(T+360,220), T+360)
        self.assertAlmostEqual(self.m.live["kw"], 1.2)

    def test_idm_before_live_boundary_pair(self):
        self.steady(9)
        self.feed(idm(T+301,[95],1), T+301)
        self.feed(scm(T+315,205), T+315)
        self.assertEqual(self.slot()["kwh"], .095)
        self.assertEqual(self.slot()["recovered"], 0)
        self.assertEqual(graph(self.m,self.now,"")["averages"], [])

    def test_identity_guard(self):
        self.cfg["meter_id"] += 1
        with self.assertRaises(ValueError):
            Monitor(self.cfg)


class Dashboard(Case):
    def test_archive_preserves_original_bytes_decisions_and_retention(self):
        raw = b"  " + scm(T).encode() + b" \r\n"
        invalid = b"not JSON\xff\n"
        for packet in (raw, raw, invalid, idm(T, [7])):
            self.feed(packet, T)
        self.restart()
        rows = self.m.sql("SELECT line FROM raw_messages ORDER BY id").fetchall()
        self.assertEqual([r[0] for r in rows], [raw, raw, invalid, idm(T, [7]).encode()])
        archive = messages(self.m, T, "order=asc")
        self.assertEqual(archive["total"], 4)
        first, repeat, malformed, last = archive["messages"]
        self.assertEqual(first, dict(received=T, line=raw.decode().rstrip("\r\n"), reason=None))
        self.assertEqual(repeat["reason"], "repeat")
        self.assertTrue(malformed["reason"])
        self.assertIsNone(last["reason"])
        self.assertEqual(messages(self.m, T, "filter=REpeat")["messages"], [repeat])
        self.assertEqual(messages(self.m, T, "filter=%25")["total"], 0)
        self.m.tick(T+3*86400)
        self.assertEqual(self.m.one("SELECT count(*) FROM raw_messages")[0], 4)
        self.m.tick(T+3*86400+30)
        self.assertEqual(self.m.one("SELECT count(*) FROM raw_messages")[0], 0)

    def test_archive_paging_sort_filter_and_new_arrivals(self):
        self.steady(25)
        raw = line(T+751, EndpointID=1, Consumption=1, extra="Straße <b>100%</b>")
        self.feed(json.dumps(json.loads(raw), ensure_ascii=False), T+751)
        root = self.web()
        with urlopen(root + "/stats.html") as page:
            self.assertIn(b'href="/messages.html"', page.read())
        for path in ("/messages.html", "/messages.js", "/tables.js"):
            with urlopen(root + path) as page:
                self.assertEqual(page.status, 200)

        def fetch(query=""):
            with urlopen(root + "/api/messages?" + query) as response:
                return json.load(response)

        page = fetch()
        self.assertEqual((page["total"], page["pages"], len(page["messages"])), (27, 2, 25))
        self.assertEqual(page["messages"][0]["reason"], "wrong meter")
        self.feed(idm(T+760, [1], 160), T+760)
        second = fetch(f"snapshot={page['snapshot']}&page=2")
        self.assertEqual([r["received"] for r in second["messages"]], [T+30, T])
        self.assertEqual(fetch("order=asc&size=10&page=2")["messages"][0]["received"], T+300)
        self.assertEqual(fetch("filter=STRASSE")["total"], 1)
        self.assertEqual(fetch("filter=wrong+METER")["total"], 1)
        self.assertEqual(fetch("filter=SCM%2B&size=100")["total"], 27)
        self.assertEqual(fetch("filter=idm")["total"], 1)
        self.assertEqual(fetch("filter=%25")["total"], 1)
        self.assertEqual(fetch("filter=%27%20OR%201=1")["total"], 0)
        self.assertEqual(fetch("page=999&size=invalid&order=other")["page"], 2)
        self.assertEqual(fetch("size=-1&page=-1")["size"], 25)

    def test_message_history(self):
        raw = '  ' + line(T, EndpointID=12345678, Consumption=100, extra="<em>test</em>") + ' '
        self.assertTrue(self.feed((raw + "\r\n").encode(), T+1.25))
        self.assertFalse(self.feed(scm(T), T+2))
        self.assertFalse(self.feed(scm(T+1), T+46))
        self.assertFalse(self.feed(idm(T+74, [1]), T+74))
        self.assertTrue(self.feed(idm(T+75, [1, 0], 75, PowerOutageFlags="QAAAAAAA"), T+75))
        self.assertFalse(self.feed(idm(T+76, [1], 76, 5), T+76))
        root = self.web()
        with urlopen(root + "/api/stats") as response:
            stats = json.load(response)
        self.assertEqual(stats["messages"]["SCM+"], [
            dict(received=T+46, line=scm(T+1), reason="outside reception window"),
            dict(received=T+2, line=scm(T), reason="repeat"),
            dict(received=T+1.25, line=raw, reason=None),
        ])
        rows = stats["messages"]["IDM"]
        self.assertEqual([r["reason"] for r in rows],
                         ["counter mismatch", None, "interval alignment"])
        self.assertEqual(stats["counts"]["discarded"], 4)
        self.assertEqual(stats["counts"]["misaligned"], 1)
        self.assertEqual(stats["counts"]["outage_flags"], 1)
        with urlopen(root + "/api/graph") as response:
            graph_data = json.load(response)
        self.assertNotIn("messages", graph_data)
        self.assertNotIn("<em>test</em>", json.dumps(graph_data))

    def test_message_history_limits_and_lifetime(self):
        self.feed(idm(T, [1]), T)
        self.steady()
        self.m.disconnected(self.now, "test")
        self.m.connected(self.now)
        rows = diagnostics(self.m, self.now)["messages"]
        self.assertEqual([r["received"] for r in rows["SCM+"]],
                         [T + i*30 for i in range(10, 0, -1)])
        self.assertEqual([r["line"] for r in rows["IDM"]], [idm(T, [1])])

        self.cfg["message_history_size"] = 2
        self.restart()
        self.assertEqual(diagnostics(self.m, self.now)["messages"], {"IDM": [], "SCM+": []})
        self.feed(scm(self.now), self.now)
        for i in range(3):
            self.feed(idm(T+301+i, [1], i+1, 1), T+301+i)
        rows = diagnostics(self.m, self.now)["messages"]
        self.assertEqual([r["received"] for r in rows["IDM"]], [T+303, T+302])
        self.assertEqual(len(rows["SCM+"]), 1)

    def test_only_identifiable_messages_enter_history(self):
        for packet in ("bad", "null", "{}", '{"Type":[]}', line(T, "SCM"),
                       '{"Type":"IDM"}', scm(T, meter=123)):
            self.assertFalse(self.feed(packet, T))
        stats = diagnostics(self.m, T)
        self.assertEqual(stats["counts"]["discarded"], 7)
        self.assertEqual(stats["messages"]["IDM"],
                         [dict(received=T, line='{"Type":"IDM"}', reason="missing Time")])
        self.assertEqual([r["reason"] for r in stats["messages"]["SCM+"]], ["wrong meter"])

    def test_marble_machine_uses_latest_power_without_live_history(self):
        self.steady(pairs=2, delta=60)
        root = self.web()
        with urlopen(root + "/?display=marbles") as response:
            self.assertIn(b"Marble Machine", response.read())
        for path in ("/marbles.js", "/machine.js"):
            with urlopen(root + path) as response:
                self.assertEqual(response.headers.get_content_type(), "text/javascript")
        with urlopen(root + "/api/graph?view=average&duration=1") as response:
            data = json.load(response)
        self.assertEqual(data["latest"]["state"], "current")
        self.assertAlmostEqual(data["latest"]["kw"], 7.2)
        self.assertEqual(data["live"], [])
        self.assertEqual(data["averages"], [])
        self.assertEqual(self.capture.received, [])

    def test_city_uses_existing_overlay_and_local_assets(self):
        self.steady(pairs=125)
        root = self.web()
        with urlopen(root + "/?display=city") as response:
            self.assertIn(b"Printed City", response.read())
        for path in ("/city.js", "/skyline.js"):
            with urlopen(root + path) as response:
                self.assertEqual(response.headers.get_content_type(), "text/javascript")
        with urlopen(root + "/api/graph?view=overlay&duration=65") as response:
            data = json.load(response)
        self.assertEqual(data["interval_end"], T+3600)
        self.assertEqual(len(data["averages"]), 12)
        self.assertEqual(data["live"][-1][1], T+3750)
        self.assertEqual(self.capture.received, [])

    def test_city_five_hour_total_is_independent_of_skyline_and_print(self):
        self.steady(pairs=20)
        # The five-hour window begins at T+450, halfway through the 50 Wh interval.
        self.assertTrue(self.feed(idm(T+600, [50, 200]), T+600))
        for i in range(21, 616):
            self.assertTrue(self.feed(scm(T+i*30, 100+i*10), T+i*30))
        self.assertTrue(self.feed(idm(T+18450, [200], offset=150, index=59), T+18450))
        self.enable("ted")
        self.m.record_ted(T+18450, 80, None)
        query = "display=city&view=overlay&duration=65"
        normal = graph(self.m, self.now, query)
        self.assertIsNone(normal["city_energy"])
        with urlopen(self.web() + "/api/graph?" + query + "&energy=5h") as response:
            data = json.load(response)
        self.assertEqual(data["latest"]["source"], "TED")
        self.assertEqual(data["averages"], normal["averages"])
        self.assertAlmostEqual(data["open_kwh"], .05)
        # Half an interval at each edge, 58 provisional intervals and one IDM.
        self.assertAlmostEqual(data["city_energy"]["kwh"], .025 + 58*.1 + .2 + .05)
        self.assertFalse(data["city_energy"]["partial"])

    def test_city_energy_counts_only_covered_time_and_distinguishes_zero(self):
        def total():
            return graph(self.m, self.now, "display=city&energy=5h")["city_energy"]

        self.assertIsNone(total()["kwh"])
        self.feed(idm(T, [0]), T)
        self.assertEqual(total(), dict(kwh=0, partial=True))
        # A raw pair crosses the end of a recovered interval. Only its last
        # 30 seconds belong to the open interval, even with a much larger gap.
        self.feed(scm(T+270, 100), T+270)
        self.feed(idm(T+300, [150], index=1), T+300)
        self.feed(scm(T+330, 120), T+330)
        self.assertAlmostEqual(total()["kwh"], .15 + .01)
        self.assertTrue(total()["partial"])

    def test_wall_assets_and_meter_boundary_without_averages(self):
        self.cfg.update(database=":memory:", interval_offset=243)
        self.restart()
        self.steady(pairs=2, start=T+230)
        root = self.web()
        with urlopen(root + "/?display=wall") as response:
            self.assertIn(b"Full Screen", response.read())
            self.assertIn("frame-ancestors 'none'", response.headers["Content-Security-Policy"])
        with urlopen(root + "/wall.js") as response:
            self.assertEqual(response.headers.get_content_type(), "text/javascript")
        with urlopen(root + "/api/graph?view=overlay&duration=1") as response:
            data = json.load(response)
        self.assertEqual(data["interval_end"], T+243)
        self.assertEqual(len(data["live"]), 2)
        self.assertEqual(data["averages"], [])
        self.assertEqual(self.capture.received, [])

    def test_13_local_default(self):
        self.feed(idm(T,[1]*47),T)
        self.feed(idm(T+25*300,[1]*47,0,25),T+25*300)
        root = self.web()
        with urlopen(root) as page:
            self.assertIn(b"Makerspace Current Power Use",page.read())
        for path in ("/chart.js", "/legend.js"):
            with urlopen(root + path) as response:
                self.assertEqual(response.headers.get_content_type(), "text/javascript")
        with urlopen(root+"/api/graph") as page:
            data = json.load(page)
        self.assertEqual((data["view"], data["minutes"]), ("live",360))
        self.assertEqual(len(data["averages"]),72)
        self.assertEqual(data["missing"],[])
        self.assertEqual(self.capture.received,[])

    def test_14_bookmarks(self):
        self.steady()
        for view in ["average","overlay","live","other"]:
            for n in [30,360,1440,4320,0,-3,"bad"]:
                data=graph(self.m,self.now,f"view={view}&duration={n}")
                self.assertEqual(data["minutes"],n if n in (30,360,1440,4320) else 360)
                self.assertEqual(data["view"],"live" if view=="other" else view)
                self.assertEqual(data["begin"],T)
                self.assertEqual(len(data["live"]),0 if view=="average" else 10)
        self.assertEqual(graph(self.m,self.now,"duration=1")["begin"], T+240)

    def test_15_render_segments(self):
        self.cfg["wh_per_count"] = .01
        self.steady(5,0)
        self.feed(scm(T+180,101),T+180)
        self.feed(idm(T+900,[0]),T+900)
        data=graph(self.m,self.now,"")
        self.assertEqual(data["live"][0][0],T+150)
        self.assertTrue(0 < data["live"][-1][2] < .01)
        self.assertEqual(data["averages"],[[T+600,T+900,0,"idm"]])
        self.assertEqual(data["missing"],[(T,T+150),(T+180,T+600)])

    def test_16_restricted_stats(self):
        self.cfg["networks"] = [ipaddress.ip_network("192.0.2.0/24")]
        root = self.web()
        for path in ["/stats.html","/api/stats?query=1","/messages.html","/api/messages?filter=IDM"]:
            with self.assertRaises(HTTPError) as exc:
                urlopen(root+path)
            self.assertEqual(exc.exception.code,403)
            exc.exception.close()
        with urlopen(root+"/api/graph") as response:
            self.assertNotIn(b"process",response.read())
        self.cfg["networks"] = [ipaddress.ip_network("127.0.0.0/8")]
        with urlopen(root+"/api/stats") as response:
            self.assertNotIn("server",json.load(response))

    def test_17_stats(self):
        self.enable("influx")
        self.feed(scm(T),T+3)
        self.feed(idm(T+600,[1]),T+601)
        self.capture.send = lambda *args: (_ for _ in ()).throw(ValueError("private-key"))
        self.pub.attempt("influx")
        stats=diagnostics(self.m,self.now)
        self.assertEqual(stats["scm"]["delay"],3)
        self.assertEqual(stats["missing"],[T+300])
        self.assertEqual(stats["recovered"],[T+600])
        self.assertEqual(stats["uploads"]["influx"]["failures"],1)
        self.assertNotIn("private-key",json.dumps(stats))


class Reader(Case):
    def test_18_adaptive(self):
        self.steady(4)
        self.assertEqual(self.m.timeout,240)
        self.feed(scm(T+150,150),T+150)
        self.assertEqual(self.m.timeout,90)

    def test_19_median(self):
        self.steady(10,0)
        self.feed(scm(T+300),T+300)
        for i in range(20):
            self.feed(scm(T+340+i*40),T+340+i*40)
        self.feed(scm(T+1500),T+1500)
        self.assertEqual(len(self.m.spacing),20)
        self.assertEqual(self.m.timeout,120)
        self.assertIsNone(self.m.live["kw"])

    def test_20_silence(self):
        self.steady()
        self.assertFalse(self.m.tick(self.now+90))
        self.assertEqual(self.m.status(self.now+90)["state"],"stale")
        self.assertFalse(self.m.tick(self.now+180))
        self.assertEqual(self.m.timeouts,2)
        self.assertTrue(self.m.tick(self.now+270))
        self.cfg["silence_limit"]=2
        self.assertTrue(self.m.tick(self.now+180))

    def test_21_idm_keeps_child_alive(self):
        self.steady()
        self.feed(idm(T+500,[0],200), T+500)
        self.assertFalse(self.m.tick(T+570))
        self.assertEqual(self.m.status(T+570)["state"],"stale")
        self.feed(scm(T+600,200),T+600)
        self.assertEqual(self.m.status(T+600)["state"],"baseline")
        self.feed(scm(T+630,200),T+630)
        self.assertIsNone(self.m.status(T+630)["kw"])
        self.assertEqual(self.m.timeout,90)

    def test_22_child_lifecycle(self):
        self.assertEqual(command(self.cfg), ["rtlamr","-msgtype=scm+,idm","-filterid=12345678",
                                             "-format=json","-server=127.0.0.1:1234"])
        self.m.observing = None
        self.m.closed = None
        root = self.web()
        stop = threading.Event()
        children=[]
        def spawn(cfg):
            script = "raise SystemExit(3)" if len(children)<2 else (
                "import sys,time;print('rtl_tcp GainCount=1', file=sys.stderr);time.sleep(20)")
            children.append(subprocess.Popen([sys.executable,"-c",script],stdout=subprocess.PIPE,
                                             stderr=subprocess.PIPE))
            return children[-1]
        worker=threading.Thread(target=Supervisor(self.m,stop,spawn).run)
        worker.start()
        try:
            deadline=time.monotonic()+7
            while self.m.observing is None and time.monotonic()<deadline:
                time.sleep(.05)
            self.assertEqual(self.m.process["restarts"],2)
            self.assertIsNotNone(self.m.observing)
            for path in ["/","/stats.html"]:
                with urlopen(root+path) as response:
                    self.assertEqual(response.status,200)
        finally:
            stop.set()
            worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertTrue(all(c.poll() is not None for c in children))
        self.assertEqual(len(children),3)

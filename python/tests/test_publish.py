"""Exercise real MQTT framing and HTTPS against disposable loopback receivers."""
import http.server
import json
from pathlib import Path
import shutil
import socketserver
import ssl
import subprocess
import threading
import time
import unittest
from unittest.mock import patch

from amr.publish import Publisher, Transport, pending
from amr.store import TARGETS
from amr.web import diagnostics
from test_monitor import Case, T, idm, scm


class Broker(socketserver.StreamRequestHandler):
    def packet(self):
        header = self.rfile.read(1)[0]
        size = 0
        for shift in range(0, 28, 7):
            digit = self.rfile.read(1)[0]
            size |= (digit & 127) << shift
            if digit < 128:
                return header, self.rfile.read(size)
        raise ValueError("invalid MQTT packet")

    def handle(self):
        hello, body = self.packet()
        if hello != 16 or body[2:7] != b"MQTT\x04":
            return
        self.wfile.write(bytes([32,2,0,0]))
        header, data = self.packet()
        if header != 50:
            return
        n = int.from_bytes(data[:2], "big")
        self.server.received.append((data[2:n+2].decode(),data[n+4:].decode()))
        self.wfile.write(bytes([64,2])+data[n+2:n+4])


class Receiver(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        self.server.received.append((self.path,self.headers.get("api-key"),body.decode()))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"success":true}')

    def log_message(self, *args):
        pass


class Publishing(Case):
    def listen(self, service):
        service.received=[]
        self.addCleanup(service.server_close)
        self.addCleanup(service.shutdown)
        threading.Thread(target=service.serve_forever,args=(.01,),daemon=True).start()
        return service.received

    def broker(self):
        service=socketserver.TCPServer(("127.0.0.1",0),Broker)
        self.cfg["mqtt"].update(host="127.0.0.1",port=service.server_address[1])
        self.pub.transport=Transport(self.cfg,{})
        return self.listen(service)

    def https(self):
        openssl=shutil.which("openssl")
        if not openssl and Path("C:/Program Files/Git/mingw64/bin/openssl.exe").exists():
            openssl="C:/Program Files/Git/mingw64/bin/openssl.exe"
        if not openssl:
            self.skipTest("Install OpenSSL to run local TLS receiver tests")
        cert=Path(self.tmp.name)/"cert.pem"
        key=cert.with_name("key.pem")
        subprocess.run([openssl,"req","-x509","-newkey","rsa:2048","-nodes","-days","1",
                        "-subj","/CN=localhost","-addext","subjectAltName=IP:127.0.0.1",
                        "-keyout",str(key),"-out",str(cert)],check=True,stderr=subprocess.PIPE)
        service=http.server.HTTPServer(("127.0.0.1",0),Receiver)
        context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert,key)
        service.socket=context.wrap_socket(service.socket,server_side=True)
        tls=ssl.create_default_context(cafile=str(cert))
        trusted=patch("ssl._create_default_https_context",return_value=tls)
        trusted.start()
        self.addCleanup(trusted.stop)
        self.cfg["thingspeak"]["channel"]="12"
        self.cfg["iotplotter"].update(feed="34",mode="auto")
        self.pub.transport=Transport(self.cfg,{"iotplotter_key":"test-id","thingspeak_key":"test-ts"})
        self.pub.transport.hosts={name:f"127.0.0.1:{service.server_port}"
                                  for name in ("iotplotter","thingspeak")}
        return self.listen(service)

    def test_23_off_isolated_and_slow(self):
        self.steady()
        for name in ("mqtt",*TARGETS):
            self.assertFalse(self.pub.attempt(name))
        self.assertEqual(self.capture.received,[])
        self.enable("influx")
        self.feed(idm(T+330,[100],30),T+330)
        started,finish=threading.Event(),threading.Event()
        def slow(*args):
            started.set()
            finish.wait(5)
        self.capture.send=slow
        worker=threading.Thread(target=self.pub.attempt,args=("influx",))
        worker.start()
        try:
            self.assertTrue(started.wait(2))
            before=time.monotonic()
            self.feed(scm(T+335,210),T+335)
            self.assertEqual(diagnostics(self.m,self.now)["live"]["state"],"current")
            self.assertLess(time.monotonic()-before,1)
        finally:
            finish.set()
            worker.join()

    def test_24_primary_live_only(self):
        messages=self.broker()
        self.enable("mqtt")
        for i in range(11):
            self.feed(scm(T+i*30,100+i*10),T+i*30)
            while self.pub.attempt("mqtt"):
                pass
        self.assertEqual(messages,[("power/kw","1.2")]*10+[("power/kwh","0.1")])
        self.feed(idm(T+420,[95,80],120),T+420)
        self.assertFalse(self.pub.attempt("mqtt"))
        self.assertFalse(self.pub.attempt("influx"))

    def test_independent_ted_topic_and_expiry(self):
        messages = self.broker()
        self.cfg["ted"].update(enabled=True, interval_seconds=10)
        self.m.record_ted(T, 1.5, None)
        self.assertTrue(self.m.primary.empty())
        self.enable("mqtt")
        self.steady(1)
        self.m.record_ted(self.now, 1.487, None)
        self.feed(scm(T+60, 120), T+60)
        self.m.record_ted(self.now, 1.487, None)
        self.m.record_ted(self.now, None, "HTTP 401")
        self.m.record_ted(self.now, 0, None)
        while self.pub.attempt("mqtt"):
            pass
        self.assertEqual(self.m.counts["mqtt_dropped"], 1)
        self.assertEqual(messages, [("power/kw", "1.2"), ("power/kw", "1.2"),
                                    ("power/kw/ted", "1.487"), ("power/kw/ted", "0")])

    def test_25_influx_exact(self):
        received=self.broker()
        self.enable("influx")
        self.steady()
        self.now=T+1200
        self.pub.attempt("influx")
        self.assertEqual(received,[("timeseries/power",
            "power,where=psnh,type=amr kwh=0.1,kw=1.2 1767225900000000000")])

    def test_26_https_fields(self):
        received=self.https()
        self.enable("iotplotter","thingspeak")
        for seconds in (0,75,150,225,300):
            self.feed(scm(T+seconds,100+seconds//3),T+seconds)
        self.now=T+1200
        for name in ("iotplotter","thingspeak"):
            self.assertTrue(self.pub.attempt(name))
        path,token,csv=received[0]
        self.assertEqual((path,token),("/api/v2/feed/34.csv","test-id"))
        self.assertEqual(csv.splitlines(),["1767225900,Consumption,200","1767225900,kWh,0.1",
                                           "1767225900,kW,1.2","1767225900,SecondsSinceLast,75"])
        self.assertEqual(received[1][0],"/channels/12/bulk_update.json")
        payload=json.loads(received[1][2])
        self.assertEqual(payload["write_api_key"],"test-ts")
        row=payload["updates"][0]
        self.assertEqual(row["created_at"],"2026-01-01T00:05:00+00:00")
        for i,value in enumerate([200,.1,1.2,75],1):
            self.assertAlmostEqual(row[f"field{i}"],value)

    def test_27_gap_unknown_vs_monitored(self):
        self.enable("thingspeak")
        self.feed(idm(T+305,[0,1],5),T+305)
        self.pub.attempt("thingspeak")
        before,after=self.capture.received[0][1]
        self.assertIsNone(before["gap"])
        self.assertIsNone(before["raw"])
        self.assertEqual(after["gap"],300)
        self.assertEqual(after["kwh"],0)

    def test_28_deadline_and_delayed_confirmation(self):
        self.enable(*TARGETS)
        self.steady()
        self.now=T+1199
        self.assertFalse(self.pub.attempt("thingspeak"))
        self.now=T+1200
        self.assertTrue(self.pub.attempt("thingspeak"))
        self.assertAlmostEqual(self.capture.received[-1][1][0]["kwh"],.1)
        self.feed(idm(T+1260,[0,0,0,95],60,3), T+1260)
        self.now=T+1380
        self.assertTrue(self.pub.attempt("iotplotter"))
        self.assertEqual(self.capture.received[-1][1][0]["kwh"],.095)

    def test_29_retry_clocks_across_restart(self):
        self.enable(*TARGETS)
        self.cfg["confirmation_seconds"]=60
        self.steady()
        self.now=T+359
        self.assertFalse(self.pub.attempt("influx"))
        self.now=T+360
        def fail(*args):
            raise TimeoutError()
        self.capture.send=fail
        for name,seconds in zip(TARGETS,[300,600,900]):
            self.cfg[name]["spacing"]=seconds
            self.assertTrue(self.pub.attempt(name))
        self.restart()
        del self.capture.send
        for name in TARGETS:
            self.now=T+360+self.cfg[name]["spacing"]-1
            self.assertFalse(self.pub.attempt(name))
            self.now+=1
            self.assertTrue(self.pub.attempt(name))
        self.restart()
        self.now+=1000
        for name in TARGETS:
            self.assertFalse(self.pub.attempt(name))

    def test_30_ordered_batch_and_original_times(self):
        self.enable(*TARGETS)
        self.cfg["influx"]["batch"]=True
        received=self.https()
        broker=socketserver.TCPServer(("127.0.0.1",0),Broker)
        self.cfg["mqtt"].update(host="127.0.0.1",port=broker.server_address[1])
        messages=self.listen(broker)
        self.cfg["iotplotter"]["mode"]="auto"
        packet=idm(T+900,[0,30,20])
        self.feed(packet,T+900)
        for name in TARGETS:
            self.assertTrue(self.pub.attempt(name))
        self.feed(packet,T+901)
        self.now+=300
        for name in TARGETS:
            self.assertFalse(self.pub.attempt(name))
        self.assertEqual(len(messages),1)
        self.assertEqual([int(s.split()[-1]) for s in messages[0][1].splitlines()],
                         [(T+i)*10**9 for i in (300,600,900)])
        data=json.loads(received[0][2])["data"]
        self.assertEqual([row["epoch"] for row in data["kWh"]],[T+300,T+600,T+900])
        self.assertEqual(data["kWh"][-1]["value"],0)
        self.assertNotIn("Consumption",data)
        updates=json.loads(received[1][2])["updates"]
        self.assertEqual(len(set(r["created_at"] for r in updates)),3)

    def test_31_correction_policy(self):
        self.cfg["confirmation_seconds"]=0
        self.cfg["influx"]["replace"]=True
        self.enable(*TARGETS)
        self.steady()
        for name in TARGETS:
            self.pub.attempt(name)
        self.feed(idm(T+420,[95],120),T+420)
        self.now=T+600
        self.assertFalse(self.pub.attempt("thingspeak"))
        self.assertFalse(self.pub.attempt("iotplotter"))
        self.assertTrue(self.pub.attempt("influx"))
        self.assertEqual(self.capture.received[-1][1][0]["kwh"],.095)

    def test_latest_only(self):
        self.enable("influx")
        self.feed(idm(T+900,[0,30,20]),T+900)
        self.pub.attempt("influx")
        self.assertEqual([r["end"] for r in self.capture.received[-1][1]],[T+900])
        self.assertEqual(pending(self.m,"influx"),0)
        self.assertEqual(self.slot()["kwh"],.02)

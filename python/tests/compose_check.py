"""Linux Docker Compose integration suite. No real USB device, credentials or network feeds."""
import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import time
from urllib.request import urlopen
import uuid

ROOT = Path(__file__).resolve().parents[1]
SEED = """
from amr.settings import load
from amr.store import Monitor
from amr.publish import Publisher
from datetime import datetime, timezone
import json, time
cfg,_=load('/config/monitor.toml')
cfg['influx'].update(enabled=True,batch=True)
m=Monitor(cfg)
now=m.floor(time.time())-600
m.connected(now)
def packet(t, idx):
    m.ingest(json.dumps(dict(Time=datetime.fromtimestamp(t,timezone.utc).isoformat(),Type="IDM",
        Message=dict(ERTSerialNumber=12345678,ConsumptionIntervalCount=idx,
                     TransmitTimeOffset=0,DifferentialConsumptionIntervals=[50]))),t)
packet(now,255)
class Sink:
    def send(self,name,rows):
        assert len(rows)==1
assert Publisher(m,Sink(),lambda:now).attempt('influx')
packet(now+300,0)
m.db.close()
"""


def run(temp, config_only):
    project = "amrtest" + uuid.uuid4().hex[:10]
    env = dict(os.environ)
    for key in list(env):
        if key.startswith(("COMPOSE_", "AMR_")):
            del env[key]
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    data = temp/"data"
    data.mkdir()
    config = temp/"cfg"
    config.mkdir()
    (config/"monitor.toml").write_bytes((ROOT/"config/monitor.toml").read_bytes())
    env.update(DATA_DIR=str(data), CONFIG_DIR=str(config), CONFIG_FILE="monitor.toml",
               WEB_PORT=str(port), WEB_ADDRESS="127.0.0.1", METER_ID="12345678",
               MONITOR_UID=str(getattr(os, "getuid", lambda: 1000)()),
               MONITOR_GID=str(getattr(os, "getgid", lambda: 1000)()),
               WH_PER_COUNT="1", IDM_WH_PER_COUNT="1", INTERVAL_OFFSET="0",
               RTL_USB_DEVICE="/dev/bus/usb/001/002")
    cli = [os.environ["COMPOSE_BIN"]] if "COMPOSE_BIN" in os.environ else ["docker","compose"]
    base = cli + ["-p", project]

    def resolved(local):
        file = ROOT/(".env.example" if local else ".env.remote.example")
        env["RTL_TCP_SERVER"] = "radio:1234" if local else "external:1234"
        result = subprocess.check_output(base+["--env-file",str(file),"-f",str(ROOT/"compose.yaml"),
                                             "config","--format","json"], env=env, cwd=ROOT)
        doc = json.loads(result)
        services = doc["services"]
        assert set(services) == ({"monitor","radio"} if local else {"monitor"})
        monitor = services["monitor"]
        assert monitor["environment"]["AMR_SERVER"] == env["RTL_TCP_SERVER"]
        assert not monitor.get("devices") and not monitor.get("privileged")
        assert len(monitor["ports"]) == 1 and int(monitor["ports"][0]["published"]) == port
        volumes = {v["target"]:v for v in monitor["volumes"]}
        assert volumes["/config"]["read_only"] and volumes["/data"]["type"] == "bind"
        if local:
            radio = services["radio"]
            assert len(radio["devices"]) == 1 and not radio.get("ports")
        return doc

    local, remote = resolved(True), resolved(False)
    print("PASS local and remote Compose configuration, devices, mounts and ports",flush=True)
    if config_only:
        return

    # The production images are built unchanged. Substitute an isolated, neutral I/Q
    # server in the runtime test only. Never pass a host USB node to the test project.
    spec = temp/"test.json"
    args = base + ["--env-file", str(ROOT/".env.remote.example"), "-f", str(spec)]
    def compose(*cmd, check=True):
        return subprocess.run(args+list(cmd),env=env,cwd=ROOT,check=check,
                              stdout=subprocess.PIPE,text=True).stdout

    def write(doc):
        spec.write_text(json.dumps(doc), encoding="utf8")

    def stats_until(condition):
        start=time.monotonic()
        last=None
        while time.monotonic()-start < 55:
            try:
                with urlopen(f"http://127.0.0.1:{port}/api/stats",timeout=2) as response:
                    last=json.load(response)
                if condition(last["process"]):
                    return last
            except OSError:
                pass
            time.sleep(.25)
        raise RuntimeError(f"Timed out waiting for reader state {last and last['process']}")

    fake = dict(image="python:3.13-slim-trixie",command=["python","/radio.py"],
                volumes=[f"{ROOT/'tests/radio.py'}:/radio.py:ro"])
    # The binary check also runs without hardware, even on a host with this node.
    local["services"]["radio"].pop("devices")
    write(local)
    try:
        compose("--profile","local","build")
        compose("--profile","local","run","--rm","--no-deps","--entrypoint","sh",
                "radio","-c","command -v rtl_tcp")
        compose("run","--rm","--no-deps","--entrypoint","python","monitor","-c",
                "import sqlite3,subprocess,pathlib; subprocess.check_call(['rtlamr','-version']); "
                "assert pathlib.Path('web/index.html').is_file()")
        print("PASS both native images and reader binary", flush=True)
        error = subprocess.run(args+["run","--rm","--no-deps","-e","AMR_DATABASE=/config/bad.db",
                                     "monitor"],cwd=ROOT,env=env,text=True,capture_output=True,timeout=45)
        assert error.returncode and "writable SQLite" in error.stderr
        compose("run","--rm","--no-deps","--entrypoint","python","monitor","-c",SEED)
        local["services"]["radio"] = fake
        write(local)
        compose("up","-d","--no-deps","monitor")
        stats_until(lambda p:p["restarts"]>0)
        for path in ("/", "/stats.html"):
            with urlopen(f"http://127.0.0.1:{port}{path}", timeout=3) as r:
                assert r.status == 200
        compose("up","-d","radio")
        running=lambda p:p["state"]=="running"
        process=stats_until(running)["process"]
        compose("restart","radio")
        again=stats_until(lambda p:running(p) and p["restarts"]>process["restarts"])["process"]
        compose("exec","-T","monitor","python","-c",f"import os; os.kill({again['pid']},15)")
        prior=stats_until(lambda p:running(p) and p["restarts"]>again["restarts"])
        print("PASS delayed stream, radio restart and child exit", flush=True)
        compose("down")
        remote["services"]["external"]=fake
        write(remote)
        compose("up","-d")
        restored=stats_until(running)
        for state in (prior, restored):
            assert state["storage"]["confirmed"] == 2
            assert state["uploads"]["influx"]["pending"] == 1
        assert prior["uploads"]["influx"]["attempt"] == restored["uploads"]["influx"]["attempt"]
        assert (data/"amr.sqlite3").exists()
        compose("stop","external")
        stats_until(lambda p:p["restarts"]>0)
        compose("start","external")
        stats_until(running)
        print("PASS mode switch, persistent history, delivery ledger and remote recovery")
    finally:
        compose("--profile","local","down","--remove-orphans",check=False)


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config-only",action="store_true")
    with tempfile.TemporaryDirectory(prefix="amrtest") as folder:
        run(Path(folder),parser.parse_args().config_only)

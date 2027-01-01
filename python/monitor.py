#!/usr/bin/env python3
"""Serve the makerspace power display and supervise one rtlamr reader."""
import argparse
from pathlib import Path
import signal
import sqlite3
import sys
import threading
import time

from amr import emporia, ted
from amr.publish import Publisher, Transport
from amr.reader import Supervisor, replay
from amr.settings import load
from amr.store import Monitor
from amr.web import server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("config/monitor.toml"))
    parser.add_argument("--replay", type=Path, help="serve JSON lines in memory with publishing off")
    args = parser.parse_args()
    cfg, keys = load(args.config, replay=bool(args.replay))
    serve(cfg, keys, args.replay)


def serve(cfg, keys, replay_path=None):
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    try:
        monitor = Monitor(cfg)
    except sqlite3.Error as exc:
        raise SystemExit(f"Cannot open writable SQLite database {cfg['database']}. "
                         f"Check the local data directory and permissions ({exc}).") from None
    workers = []
    try:
        clock = time.time
        if replay_path:
            with replay_path.open("rb") as stream:
                clock = replay(monitor, stream)
        monitor.tick(clock())
        with server(monitor, clock) as httpd:
            print(f"Serving on {httpd.server_address[0]} port {httpd.server_address[1]}", flush=True)
            web = threading.Thread(target=httpd.serve_forever, daemon=True)
            web.start()
            try:
                if replay_path:
                    while not stop.wait(0.5):
                        monitor.tick(clock())
                else:
                    workers = Publisher(monitor, Transport(cfg, keys)).start(stop)
                    for name, source in (("ted", ted), ("emporia", emporia)):
                        if cfg[name]["enabled"]:
                            reader = threading.Thread(target=source.run, args=(monitor, keys, stop),
                                                      daemon=True, name=name)
                            reader.start()
                            workers.append(reader)
                    Supervisor(monitor, stop).run()
            finally:
                stop.set()
                httpd.shutdown()
                web.join()
    finally:
        deadline = time.monotonic() + cfg["network_timeout"] + 1
        for worker in workers:
            worker.join(timeout=max(0, deadline - time.monotonic()))
        # A stuck resolver may outlive shutdown. Its attempt is already committed.
        with monitor.lock:
            monitor.db.close()


if __name__ == "__main__":
    try:
        main()
    except (KeyError, OSError, TypeError, ValueError, sqlite3.Error) as exc:
        sys.exit(f"Monitor failed ({type(exc).__name__}) {exc}")

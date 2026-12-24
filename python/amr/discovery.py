"""Bounded Windows meter discovery. Never retain raw messages or usage values."""
from collections import Counter
import csv
from datetime import datetime
import json
import os
import queue
import subprocess
import threading
import time

from .meter import timestamp, unsigned
from .reader import pump, stop_child

FIELDS = {"SCM+": ("EndpointID", "EndpointType"), "IDM": ("ERTSerialNumber", "ERTType"),
          "SCM": ("ID", "Type")}


def observe(meters, line):
    try:
        packet = json.loads(line)
        kind, msg = packet["Type"], packet["Message"]
        id_field, type_field = FIELDS[kind]
        ident = unsigned(msg[id_field], 32)
        code = unsigned(msg[type_field], 8)
        t = timestamp(packet["Time"])
        if not ident:
            return
    except (KeyError, ValueError, TypeError, OverflowError, OSError):
        return
    entry = meters.setdefault(ident, dict(types=set(), counts=Counter(), last={}, first=t))
    if kind in entry["last"] and t - entry["last"][kind] < 1:
        return
    entry["types"].add(code)
    entry["counts"][kind] += 1
    entry["last"][kind] = t


def rows(meters):
    results = []
    for ident, entry in meters.items():
        counts = entry["counts"]
        results.append([ident, " / ".join(map(str, sorted(entry["types"]))),
                        counts["SCM+"], counts["IDM"], counts["SCM"],
                        round(max(entry["last"].values()) - entry["first"], 1)])
    return sorted(results, key=lambda row: (-row[2], -row[3], -row[4], row[0]))


def discover(cfg, seconds, directory):
    args = [cfg["reader"], "-msgtype=scm+,idm,scm", "-format=json", "-server=" + cfg["server"]]
    env = {k:v for k,v in os.environ.items() if not k.upper().startswith("RTLAMR_")}
    meters = {}
    ready = False
    deadline = time.monotonic() + cfg["startup_seconds"]
    while time.monotonic() < deadline:
        messages = queue.Queue(256)
        done = threading.Event()
        child = subprocess.Popen(args, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 stdin=subprocess.DEVNULL)
        workers = [threading.Thread(target=pump, args=(pipe, err, messages, done), daemon=True)
                   for pipe, err in ((child.stdout, False), (child.stderr, True))]
        for worker in workers:
            worker.start()
        try:
            while time.monotonic() < deadline:
                try:
                    line, _ = messages.get(timeout=.25)
                except queue.Empty:
                    if child.poll() is not None:
                        if ready:
                            raise SystemExit("Reader exited during discovery. Check the USB receiver.")
                        break
                else:
                    if not ready:
                        ready = True
                        started = time.monotonic()
                        deadline = started + seconds
                        report = started + 15
                        print("Receiver connected. Listening for SCM+, IDM and SCM.", flush=True)
                    if line is not None:
                        observe(meters, line)
                if ready and time.monotonic() >= report:
                    totals = Counter()
                    for entry in meters.values():
                        totals.update(entry["counts"])
                    print(f"{round(time.monotonic()-started)} s: {len(meters)} IDs, {dict(totals)}",
                          flush=True)
                    report += 15
        finally:
            done.set()
            stop_child(child)
            for worker in workers:
                worker.join(1)
        if ready:
            break
        time.sleep(.5)
    if not ready:
        raise SystemExit("Could not connect to rtl_tcp during discovery.")
    path = directory / datetime.now().strftime("discovery-%Y%m%d-%H%M%S.csv")
    result = rows(meters)
    with path.open("x", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(["Meter ID","Endpoint type","SCM+","IDM","SCM","Span seconds"])
        writer.writerows(result)
    print(f"Found {len(meters)} IDs. Results saved in {path}.")

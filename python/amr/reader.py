"""Keep the web service independent of the lifetime of one rtlamr child."""
import json
import os
import queue
import subprocess
import threading
import time

from .meter import timestamp


def command(cfg):
    return [cfg["reader"], "-msgtype=scm+,idm", f"-filterid={cfg['meter_id']}",
            "-format=json", f"-server={cfg['server']}"]


def launch(cfg):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("RTLAMR_")}
    return subprocess.Popen(command(cfg), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, env=env)


def pump(pipe, stderr, messages, done):
    # Consume both pipes to avoid blocking the reader. Never log raw stderr.
    with pipe:
        for line in iter(pipe.readline, b""):
            if done.is_set():
                break
            if stderr:
                if b"GainCount" not in line or b"rtl_tcp" not in line:
                    continue
                line = None
            while not done.is_set():
                try:
                    messages.put((line, time.time()), timeout=0.25)
                    break
                except queue.Full:
                    pass


def stop_child(child):
    if child.poll() is None:
        child.terminate()
        try:
            child.wait(timeout=3)
        except subprocess.TimeoutExpired:
            child.kill()
    return child.wait()


def retry_delay(failures, maximum):
    return 0 if failures <= 1 else min(maximum, 2 ** min(failures - 2, 20))


class Supervisor:
    def __init__(self, monitor, stop, spawn=launch):
        self.m = monitor
        self.stop = stop
        self.spawn = spawn

    def watch(self, child):
        m = self.m
        messages = queue.Queue(256)
        done = threading.Event()
        streams = [threading.Thread(target=pump, args=(pipe, is_err, messages, done),
                                    daemon=True) for pipe, is_err in
                   ((child.stdout, False), (child.stderr, True))]
        deadline = time.monotonic() + m.cfg["startup_seconds"]
        for worker in streams:
            worker.start()
        try:
            while not self.stop.is_set():
                try:
                    line, arrival = messages.get(timeout=0.25)
                except queue.Empty:
                    if child.poll() is not None:
                        if m.observing is None:
                            return "Reader exited before rtl_tcp was ready"
                        return "Unexpected reader exit"
                else:
                    if m.observing is None:
                        m.connected(arrival)
                    if line is not None:
                        m.ingest(line, arrival)
                if m.observing is None and time.monotonic() >= deadline:
                    return "rtl_tcp startup timeout"
                if m.tick(time.time()):
                    return "No valid meter messages"
            return "Stopped"
        finally:
            done.set()
            stop_child(child)
            for worker in streams:
                worker.join(timeout=1)

    def run(self):
        m = self.m
        failures = 0
        first = True
        while not self.stop.is_set():
            with m.lock:
                if not first:
                    m.process["restarts"] += 1
                first = False
                m.process.update(state="connecting", started=time.time(), retry=None)
            code = None
            try:
                child = self.spawn(m.cfg)
            except OSError:
                reason = "Cannot launch rtlamr. Check executable and permissions."
            else:
                with m.lock:
                    m.process["pid"] = child.pid
                reason = self.watch(child)
                code = child.returncode
            now = time.time()
            if self.stop.is_set():
                m.disconnected(now, "Stopped", code=code)
                break
            if m.observing is not None and m.last_valid is not None and now - m.observing >= 60:
                failures = 0
            failures += 1
            delay = retry_delay(failures, m.cfg["retry_max_seconds"])
            m.disconnected(now, reason, now + delay, code)
            while not self.stop.is_set() and time.time() < now + delay:
                m.tick(time.time())
                self.stop.wait(min(0.5, max(0, now + delay - time.time())))


def replay(m, stream):
    """Consume an offline JSONL file on its original timeline. Then let the clock run."""
    now = None
    for line in stream:
        packet = None
        try:
            packet = json.loads(line)
            t = timestamp(packet["Time"])
        except (KeyError, TypeError, ValueError, OverflowError, OSError, RecursionError) as exc:
            # An invalid timestamp cannot advance the replay clock.
            with m.lock, m.db:
                m.record_message(packet, line, now if now is not None else time.time(), exc)
            m.counts["discarded"] += 1
            continue
        if now is None:
            m.connected(t)
            now = t
        now = max(now, t)
        m.tick(now)
        m.ingest(line, now)
    if now is None or m.last_valid is None:
        raise ValueError("Replay has no valid messages for this meter")
    m.process["state"] = "replay"
    start = time.monotonic()
    return lambda: now + (time.monotonic() - start)

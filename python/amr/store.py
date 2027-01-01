"""One meter per SQLite database. All mutations use the same short transaction lock."""
from collections import Counter, deque
import json
import os
import queue
import sqlite3
import statistics
import threading

from .meter import STEP, LivePower, Misaligned, boundary, decode, energy

TARGETS = ("influx", "iotplotter", "thingspeak")
SCHEMA = """
CREATE TABLE IF NOT EXISTS identity (settings TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS raw_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT, received REAL NOT NULL,
    kind TEXT, line BLOB NOT NULL, reason TEXT);
CREATE INDEX IF NOT EXISTS raw_received ON raw_messages(received);
CREATE TABLE IF NOT EXISTS readings (
    t REAL PRIMARY KEY, received REAL NOT NULL, raw INTEGER NOT NULL,
    start REAL, kw REAL, break_reason TEXT, unallocated_kwh REAL);
CREATE TABLE IF NOT EXISTS ted_readings (
    t REAL PRIMARY KEY, kw REAL NOT NULL, expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS emporia_readings (
    end INTEGER PRIMARY KEY, kw REAL NOT NULL);
CREATE TABLE IF NOT EXISTS packets (
    t REAL PRIMARY KEY, received REAL, end INTEGER, counter INTEGER, ticks INTEGER,
    alignment REAL, UNIQUE(end,counter,ticks));
CREATE TABLE IF NOT EXISTS intervals (
    end INTEGER PRIMARY KEY, state TEXT DEFAULT 'missing', kwh REAL,
    kw REAL GENERATED ALWAYS AS (kwh * 12) STORED,
    source TEXT GENERATED ALWAYS AS (CASE state WHEN 'confirmed' THEN 'IDM'
        WHEN 'provisional' THEN 'SCM+' END) STORED,
    raw INTEGER, gap REAL, counter INTEGER, confirmed_at REAL,
    recovered INTEGER DEFAULT 0, announced INTEGER DEFAULT 0,
    CHECK ((state='missing') = (kwh IS NULL)));
CREATE TABLE IF NOT EXISTS delivery (
    dest TEXT, end INTEGER REFERENCES intervals(end) ON DELETE CASCADE,
    sent_kwh REAL, skipped INTEGER DEFAULT 0, PRIMARY KEY(dest,end));
CREATE TABLE IF NOT EXISTS uploads (
    dest TEXT PRIMARY KEY, attempt REAL, success REAL, failure REAL, error TEXT,
    failures INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS events (t REAL, description TEXT);
"""


def dictrow(row):
    return dict(row) if row else None


def message_text(line):
    """Decode for display and search only. Keep the original bytes in SQLite."""
    return line.decode(json.detect_encoding(line), errors="replace").rstrip("\r\n")


class Monitor:
    def __init__(self, cfg):
        self.cfg = cfg
        self.lock = threading.RLock()
        self.primary = queue.Queue(maxsize=256)
        self.counts = Counter()
        self.messages = {kind: deque(maxlen=cfg["message_history_size"]) for kind in ("IDM", "SCM+")}
        self.spacing = deque(maxlen=20)
        self.power = LivePower(cfg)
        self.ted = dict(t=None, kw=None, attempt=None, error=None)
        self.emporia = dict(t=None, kw=None, attempt=None, error=None)
        self.process = dict(state="starting", pid=None, started=None, restarts=0,
                            reason=None, retry=None, last_exit=None)
        self.observing = self.last_valid = self.last_message = None
        self.first_live = True
        self.rejected_phase = None
        self.closed = self.reset_candidate = None
        self.last_expiry = float("-inf")
        self.timeouts = 0
        self.db = sqlite3.connect(cfg["database"], check_same_thread=False)
        try:
            self.db.row_factory = sqlite3.Row
            self.db.create_function("message_matches", 3, lambda line, reason, query:
                                    query in message_text(line).casefold() or
                                    query in (reason or "").casefold())
            self.sql("PRAGMA foreign_keys=ON")
            self.sql("PRAGMA journal_mode=WAL")
            self.db.executescript(SCHEMA)
            with self.db:
                key = json.dumps([cfg["meter_id"], float(cfg["wh_per_count"]),
                                  float(cfg["idm_wh_per_count"]), cfg["interval_offset"]])
                if self.one("SELECT settings FROM identity WHERE settings<>?", (key,)):
                    raise ValueError("Meter, scale or phase differs from database. Use a separate file.")
                self.sql("INSERT OR IGNORE INTO identity VALUES (?)", (key,))
                self.db.executemany("INSERT OR IGNORE INTO uploads(dest) VALUES (?)",
                                    [(name,) for name in ("mqtt", *TARGETS)])
            self.live = dictrow(self.one("SELECT * FROM readings ORDER BY t DESC LIMIT 1"))
            if self.live:
                t = self.live["t"]
                _, _, self.live["kw"], self.live["held"] = next(self.live_trace(t, t))
            self.idm = dictrow(self.one("SELECT * FROM packets ORDER BY t DESC LIMIT 1"))
            last = self.one("SELECT max(end) FROM intervals")[0]
            if last is not None or self.live:
                self.closed = max(last or 0, self.floor(self.live["t"]) if self.live else 0)
        except Exception:
            self.db.close()
            raise

    def sql(self, query, args=()):
        return self.db.execute(query, args)

    def one(self, query, args=()):
        return self.sql(query, args).fetchone()

    def floor(self, t):
        return boundary(t, self.cfg["interval_offset"])

    def cutoff(self, now):
        return now - self.cfg["retention_days"] * 86400

    @property
    def timeout(self):
        if len(self.spacing) < 5:
            return self.cfg["initial_timeout"]
        return statistics.median(self.spacing) * self.cfg["timeout_multiplier"]

    def event(self, now, text):
        self.sql("INSERT INTO events VALUES (?,?)", (now, text))

    def connected(self, now):
        with self.lock, self.db:
            self._advance(now)
            self.observing = now
            self.first_live = True
            self.last_valid = None
            self.reset_candidate = None
            self.timeouts = 0
            self.process.update(state="running", retry=None)
            self.event(now, "Reader connected")

    def disconnected(self, now, reason, retry=None, code=None):
        with self.lock, self.db:
            self._advance(now)
            self.observing = None
            self.process.update(state="retrying" if retry is not None else "stopped",
                                reason=reason, retry=retry, pid=None, started=None,
                                last_exit=code)
            self.event(now, reason)

    def tick(self, now):
        """Run even if no lines arrive. True requests a reader restart."""
        with self.lock, self.db:
            self._advance(now)
            if self.observing is None:
                return False
            since = self.last_valid if self.last_valid is not None else self.observing
            n = max(0, int((now - since) / self.timeout))
            if n > self.timeouts:
                self.event(now, f"Reader silence · timeout {n}")
            self.timeouts = n
            return n >= self.cfg["silence_limit"]

    def _advance(self, now):
        cutoff = self.cutoff(now)
        if now - self.last_expiry >= 30:
            for table, key in (("readings", "t"), ("ted_readings", "t"), ("emporia_readings", "end"),
                               ("intervals", "end"), ("packets", "t"), ("events", "t"),
                               ("raw_messages", "received")):
                self.sql(f"DELETE FROM {table} WHERE {key} < ?", (cutoff,))
            for recent in self.messages.values():
                while recent and recent[-1]["received"] < cutoff:
                    recent.pop()
            if self.live and self.live["t"] < cutoff:
                self.live = None
            if self.idm and self.idm["t"] < cutoff:
                self.idm = None
            self.last_expiry = now
        if self.closed is None:
            self.closed = self.floor(now)
        self.closed = max(self.closed, self.floor(cutoff) - STEP)
        while self.closed + STEP <= now:
            self.closed += STEP
            if self.closed >= cutoff:
                self._slot(self.closed)

    def _slot(self, end):
        """Persist silence only when the whole window was under observation."""
        gap = None
        if self.observing is not None and self.observing <= end - STEP:
            times = [end - STEP]
            times.extend(r[0] for r in self.sql(
                "SELECT t FROM readings WHERE t>? AND t<? ORDER BY t", (end - STEP, end)))
            times.append(end)
            gap = max(b - a for a, b in zip(times, times[1:]))
        self.sql("""INSERT INTO intervals(end,gap) VALUES (?,?)
                    ON CONFLICT(end) DO UPDATE SET gap=coalesce(excluded.gap,gap)""", (end, gap))

    def record_message(self, packet, line, now, error=None):
        """Keep the original line and its decision, even if validation failed early."""
        kind = packet.get("Type") if isinstance(packet, dict) else None
        if kind not in ("IDM", "SCM+"):
            kind = None
        if isinstance(line, str):
            line = line.encode("utf-8", errors="surrogatepass")
        reason = None
        if isinstance(error, KeyError):
            reason = f"missing {error.args[0]}"
        elif isinstance(error, TypeError):
            reason = "invalid field type"
        elif error is not None:
            reason = str(error)
        self.sql("INSERT INTO raw_messages(received,kind,line,reason) VALUES (?,?,?,?)",
                 (now, kind, line, reason))
        if kind:
            self.messages[kind].appendleft(dict(received=now, line=message_text(line), reason=reason))

    def ingest(self, line, now):
        with self.lock, self.db:
            self.last_message = now
            self.counts["lines"] += 1
            self._advance(now)
            packet = None
            try:
                packet = json.loads(line)
                kind, t, payload = decode(packet, self.cfg, now)
                if kind == "SCM+":
                    self._scm(t, payload, now)
                else:
                    self._idm(t, payload, now)
            except (ValueError, TypeError, KeyError, OverflowError, OSError, RecursionError) as exc:
                self.record_message(packet, line, now, exc)
                self.counts["discarded"] += 1
                if isinstance(exc, Misaligned):
                    self.counts["misaligned"] += 1
                    self.rejected_phase = exc.phase
                return False
            self.record_message(packet, line, now)
            if self.timeouts or (self.last_valid is None and self.process["restarts"]):
                self.event(now, "Meter reception restored")
            self.last_valid = now
            self.timeouts = 0
            self.counts[kind] += 1
            return True

    def _scm(self, t, raw, now):
        prev = self.live
        scale = self.cfg["wh_per_count"] / 1000
        if prev:
            dt = t - prev["t"]
            if dt <= 0 or dt < self.cfg["duplicate_seconds"]:
                raise ValueError("repeat")
            if raw < prev["raw"]:
                # A single low packet could be corrupt. Confirm with the next low count.
                candidate = self.reset_candidate
                if not candidate or raw < candidate[1]:
                    self.reset_candidate = (t, raw, now)
                    raise ValueError("possible reset")
                if t - candidate[0] < self.cfg["duplicate_seconds"] or t <= candidate[0]:
                    raise ValueError("repeat")
                if (raw - candidate[1]) * scale * 3600 / (t - candidate[0]) > self.cfg["max_kw"]:
                    self.reset_candidate = (t, raw, now)
                    raise ValueError("implausible reset")
                self._save_live(*candidate, reason="counter reset")
                self.counts["resets"] += 1
                prev = self.live
            self.reset_candidate = None
            dt = t - prev["t"]
            delta = (raw - prev["raw"]) * scale
            kw = delta * 3600 / dt
            if kw > self.cfg["max_kw"]:
                raise ValueError("implausible change")
            if self.observing is None or self.first_live:
                self._save_live(t, raw, now, reason="reader restart", lost=delta)
            elif dt >= self.timeout or now - prev["received"] >= self.timeout:
                self._save_live(t, raw, now, reason="live timeout", lost=delta)
            else:
                self.spacing.append(dt)
                self._save_live(t, raw, now, start=prev["t"], kw=kw)
                if self.live["kw"] is not None:
                    self._primary("power/kw", self.live["kw"], t)
                end = self.floor(prev["t"]) + STEP
                while end <= min(t, now):
                    self._estimate(end, now)
                    end += STEP
        else:
            self._save_live(t, raw, now, reason="initial baseline")

    def _save_live(self, t, raw, now, start=None, kw=None, reason=None, lost=None):
        self.sql("INSERT INTO readings VALUES (?,?,?,?,?,?,?)",
                 (t, now, raw, start, kw, reason, lost))
        # The stored pair rate is needed for energy, even when live power is held.
        value, held = self.power.add(start, t, raw)
        self.live = dict(t=t, received=now, raw=raw, start=start, kw=value, held=held,
                         break_reason=reason, unallocated_kwh=lost)
        self.first_live = False

    def live_trace(self, begin, end):
        """Recompute live estimates from raw readings, independent of chart zoom."""
        power = LivePower(self.cfg)
        # A held estimate can date back three windows and needs its own window
        # of context, including the pair crossing the left edge.
        before = begin - 4 * power.window
        rows = self.sql("""SELECT start,t,raw FROM readings
                           WHERE t>=coalesce((SELECT max(t) FROM readings WHERE t<=?),?)
                           AND t<=? ORDER BY t""", (before, before, end))
        for start, t, raw in rows:
            kw, held = power.add(start, t, raw)
            if t >= begin:
                yield start, t, kw, held

    def _estimate(self, end, now):
        begin = end - STEP
        self._slot(end)
        rows = self.sql("""SELECT start,t,kw FROM readings
                           WHERE t>? AND t<=? ORDER BY t""", (begin, self.live["t"])).fetchall()
        if not rows or any(r["start"] is None for r in rows) or rows[0]["start"] > begin:
            return  # incomplete coverage, even if the partial sum is zero
        kwh = energy(rows, begin, end)
        raw = self.one("SELECT raw FROM readings WHERE t<=? AND t>=? ORDER BY t DESC LIMIT 1",
                       (end, begin))
        self.sql("""UPDATE intervals SET state='provisional',kwh=?,raw=?
                    WHERE end=? AND state='missing'""", (kwh, raw[0] if raw else None, end))
        # A prompt IDM can precede the live pair straddling the boundary.
        # Keep its energy, but the window no longer needs visual backfill.
        self.sql("""UPDATE intervals SET recovered=0,raw=coalesce(raw,?)
                    WHERE end=? AND state='confirmed'""", (raw[0] if raw else None, end))
        self._enqueue(end, now)

    def _idm(self, t, payload, now):
        end, counter, ticks, changes, raw, mask, error = payload
        if self.idm:
            steps = (end - self.idm["end"]) // STEP
            if t <= self.idm["t"] or steps < 0:
                raise ValueError("old packet")
            if steps < 256 and (self.idm["counter"] + steps) % 256 != counter:
                raise ValueError("counter mismatch")
        if self.one("SELECT 1 FROM packets WHERE end=? AND counter=? AND ticks=?",
                    (end, counter, ticks)):
            raise ValueError("duplicate packet")
        self.sql("INSERT INTO packets VALUES (?,?,?,?,?,?)", (t, now, end, counter, ticks, error))
        self.idm = dict(self.one("SELECT * FROM packets WHERE t=?", (t,)))
        for i, change in enumerate(changes):
            stop = end - i * STEP
            if stop < self.cutoff(now):
                break
            self._slot(stop)
            if mask & (1 << (46 - i)):
                self.counts["outage_flags"] += 1
                continue
            kwh = change * self.cfg["idm_wh_per_count"] / 1000
            if kwh * 12 > self.cfg["max_kw"]:
                self.counts["invalid_intervals"] += 1
                continue
            changed = self.sql("""UPDATE intervals SET state='confirmed',kwh=?,counter=?,
                                 raw=coalesce(?,raw),confirmed_at=?,recovered=(state='missing')
                                 WHERE end=? AND state!='confirmed'""",
                               (kwh, (counter - i) % 256, raw if i == 0 else None, now, stop))
            if changed.rowcount:
                self._enqueue(stop, now)

    def _enqueue(self, end, now):
        for name in TARGETS:
            if self.cfg[name]["enabled"]:
                self.sql("INSERT OR IGNORE INTO delivery(dest,end) VALUES (?,?)", (name, end))
        # Numeric MQTT has no timestamp. Never replay earlier windows or corrections.
        if (self.cfg["mqtt"]["enabled"] and end == self.floor(now)
                and self.observing is not None and end >= self.observing):
            row = self.one("SELECT kwh,announced FROM intervals WHERE end=?", (end,))
            if not row["announced"]:
                self.sql("UPDATE intervals SET announced=1 WHERE end=?", (end,))
                self._primary("power/kwh", row["kwh"], end)

    def _primary(self, topic, value, t):
        if self.cfg["mqtt"]["enabled"]:
            try:
                self.primary.put_nowait((topic, value, t))
            except queue.Full:
                self.counts["mqtt_dropped"] += 1

    def record_ted(self, now, kw, error):
        """A failed poll leaves the previous reading and its timestamp intact."""
        with self.lock, self.db:
            self.ted.update(attempt=now, error=error)
            if kw is not None:
                self.sql("INSERT OR REPLACE INTO ted_readings VALUES (?,?,?)",
                         (now, kw, now + self.ted_timeout))
                self.ted.update(t=now, kw=kw)
                self._primary("power/kw/ted", kw, now)

    def ted_trace(self, begin, end):
        """Show each sample until the next successful poll or its original expiry."""
        # The last sample before the left edge may still be fresh at that edge.
        start = self.one("SELECT max(t) FROM ted_readings WHERE t BETWEEN ? AND ?",
                         (self.cutoff(end), begin))[0]
        rows = self.sql("""SELECT t,kw,min(expires,lead(t,1,?) OVER (ORDER BY t))
                           FROM ted_readings WHERE t BETWEEN ? AND ? ORDER BY t""",
                        (end, begin if start is None else start, end))
        return [[max(begin, t), stop, kw, "ted"] for t, kw, stop in rows if stop > begin]

    @property
    def ted_timeout(self):
        return 2 * self.cfg["ted"]["interval_seconds"]

    def record_emporia(self, now, end, kw, error):
        """Timestamp the average by the minute it covers, independent of poll latency."""
        with self.lock, self.db:
            self.emporia.update(attempt=now, error=error)
            if kw is None or end is None:
                return
            if end > now or now - end >= self.emporia_timeout:
                self.emporia.update(error="Invalid or expired Mains timestamp")
                return
            added = self.sql("""INSERT INTO emporia_readings VALUES (?,?)
                                ON CONFLICT(end) DO UPDATE SET kw=excluded.kw
                                WHERE kw<>excluded.kw""", (end, kw))
            if added.rowcount:
                self._primary("power/kw/emporia", kw, end)
            self.emporia.update(t=end, kw=kw)

    def emporia_trace(self, begin, now):
        rows = self.sql("""SELECT end,kw FROM emporia_readings
                           WHERE end>? AND end<=? ORDER BY end""", (begin, now))
        return [[max(begin, end - 60), end, kw, "emporia"] for end, kw in rows]

    @property
    def emporia_timeout(self):
        # Faster polling cannot produce a second completed minute.
        return 2 * max(60, self.cfg["emporia"]["interval_seconds"])

    def _poll_status(self, name, sample, timeout, now):
        cfg = self.cfg[name]
        age = now - sample["t"] if sample["t"] is not None else None
        if not cfg["enabled"]:
            state = "disabled"
        elif age is None:
            state = "waiting"
        elif age >= timeout:
            state = "stale"
        else:
            state = "current"
        return dict(sample, state=state, age=age, interval_seconds=cfg["interval_seconds"],
                    disabled_reason=cfg.get("disabled_reason"))

    def ted_status(self, now):
        return self._poll_status("ted", self.ted, self.ted_timeout, now)

    def emporia_status(self, now):
        return self._poll_status("emporia", self.emporia, self.emporia_timeout, now)

    def status(self, now):
        """SCM+ status only. Radio timing and energy are independent of optional sources."""
        live = self.live
        age = now - live["t"] if live else None
        if not live:
            state = "waiting"
        elif age >= self.timeout or self.observing is None or self.first_live:
            state = "stale"
        elif live["start"] is None:
            state = "baseline"
        elif live["kw"] is None:
            state = "waiting"
        else:
            state = "current"
        return dict(source="SCM+", state=state, age=age, t=live["t"] if live else None,
                    kw=live["kw"] if live else None, held=bool(live and live["held"]),
                    average_seconds=self.power.window)

    def size(self):
        path = self.cfg["database"]
        if path == ":memory:":
            return self.one("PRAGMA page_count")[0] * self.one("PRAGMA page_size")[0]
        return sum(os.path.getsize(p) for p in (path, path + "-wal", path + "-shm")
                   if os.path.exists(p))

"""Local, same-origin HTTP views. Only diagnostics include raw meter messages."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
from pathlib import Path
import re
import socket
import statistics
from urllib.parse import parse_qs, urlsplit

from .meter import STEP, energy
from .store import message_text
from .publish import batch_size, pending

STATIC = Path(__file__).resolve().parent.parent / "web"
FILES = {"/": "index.html", "/stats.html": "stats.html", "/style.css": "style.css",
         "/messages.html": "messages.html", "/messages.js": "messages.js", "/tables.js": "tables.js",
         "/chart.js": "chart.js", "/legend.js": "legend.js", "/wall.js": "wall.js", "/stats.js": "stats.js",
         "/city.js": "city.js", "/skyline.js": "skyline.js",
         "/marbles.js": "marbles.js", "/machine.js": "machine.js"}
TYPES = {".html": "text/html", ".js": "text/javascript", ".css": "text/css"}


def options(query):
    args = parse_qs(query)
    view = args.get("view", ["live"])[0]
    duration = args.get("duration", ["360"])[0]
    if view not in ("live", "average", "overlay"):
        view = "live"
    minutes = int(duration) if re.fullmatch("[0-9]{1,15}", duration) else 0
    display = args.get("display", [""])[0]
    return view, minutes or 360, display, display == "city" and args.get("energy") == ["5h"]


def complement(begin, end, segments):
    cursor = begin
    for a, b, *_ in segments:
        if a > cursor:
            yield cursor, a
        cursor = max(cursor, b)
    if end > cursor:
        yield cursor, end


def city_energy(m, now, scm):
    """Sum the last five hours without counting any meter time twice."""
    begin = now - 5 * 3600
    history = m.sql("""SELECT end-?,end,kw FROM intervals
                        WHERE end>? AND end<=? AND kw IS NOT NULL ORDER BY end""",
                    (STEP, begin, now)).fetchall()
    segments = [tuple(row) for row in history]
    # Fill uncovered portions, including the open interval, with original
    # counter pairs. A pair can straddle the edge of a confirmed interval.
    for a, b in complement(begin, now, history):
        pairs = m.sql("""SELECT start,t,kw FROM readings
                         WHERE t>? AND t<=? AND start<? AND kw IS NOT NULL""", (a, now, b))
        segments.extend((max(a, start), min(b, stop), kw) for start, stop, kw in pairs)
    # Allow the normal wait for the next radio report without extrapolating.
    through = scm["t"] if scm["state"] == "current" else now
    return dict(kwh=energy(segments, begin, now) if segments else None,
                partial=any(complement(begin, through, sorted(segments))))


def graph(m, now, query):
    view, minutes, display, include_energy = options(query)
    with m.lock:
        earliest = m.one("""SELECT min(t) FROM (SELECT min(t) t FROM readings
                          UNION ALL SELECT min(end)-300 FROM intervals WHERE kwh IS NOT NULL)""")[0]
        begin = max(now - minutes * 60, m.cutoff(now))
        ted_trace = emporia_trace = None
        if view != "average" and display not in ("wall", "city", "marbles"):
            if m.cfg["ted"]["enabled"]:
                ted_trace = m.ted_trace(begin, now)
            if m.cfg["emporia"]["enabled"]:
                emporia_trace = m.emporia_trace(begin, now) or None
            for trace in (ted_trace, emporia_trace):
                if trace:
                    earliest = min(earliest if earliest is not None else now, trace[0][0])
        if earliest is not None:
            begin = max(begin, min(now, earliest))
        live = [[max(begin, a), b, kw, "held" if held else "live"]
                for a, b, kw, held in m.live_trace(begin, now)
                if b > begin and kw is not None] if view != "average" else []
        rows = m.sql("""SELECT end,kwh,kw,state,recovered FROM intervals
                       WHERE end>? AND end<=? ORDER BY end""", (begin, now)).fetchall()
        scm = m.status(now)
        total = city_energy(m, now, scm) if include_energy else None
        ted = m.ted_status(now)
        emporia = m.emporia_status(now)
        # The dashboard shows current readings even when a trace is hidden.
        # Keep poll errors and configuration details on the diagnostics API.
        ted_current = None
        if ted["state"] != "disabled":
            ted_current = dict(source="TED", state=ted["state"], t=ted["t"], age=ted["age"],
                               kw=ted["kw"], held=False)
        emporia_current = None
        if emporia["state"] == "current":
            emporia_current = dict(source="Emporia", state="current", t=emporia["t"],
                                   age=emporia["age"], kw=emporia["kw"], held=False)
        latest = ted_current if ted["state"] == "current" else emporia_current or scm
        # Keep the wall graph aligned even when no averages are available yet.
        interval_end = m.floor(now)
        # The active building still grows with unsmoothed energy in the open interval.
        pairs = m.sql("""SELECT start,t,kw FROM readings WHERE t>? AND t<=?
                         AND kw IS NOT NULL""", (interval_end, now)).fetchall()
        open_kwh = energy(pairs, interval_end, now) if pairs else None
        expected = max(0, (interval_end - m.floor(begin)) // STEP)
    averages = [[max(begin, r["end"] - STEP), r["end"], r["kw"],
                 "idm" if r["recovered"] else r["state"]] for r in rows if r["kw"] is not None]
    if view == "live":
        # Fill only uncovered portions of the live trace. An IDM mean cannot locate a peak.
        gaps = list(complement(begin, now, live))
        backfill = []
        i = 0
        for a, b, kw, kind in averages:
            if kind == "provisional":
                continue
            while i < len(gaps) and gaps[i][1] <= a:
                i += 1
            j = i
            while j < len(gaps) and gaps[j][0] < b:
                backfill.append([max(a, gaps[j][0]), min(b, gaps[j][1]), kw, "idm"])
                j += 1
        averages = backfill
    segments = live + averages + (ted_trace or []) + (emporia_trace or [])
    missing = list(complement(begin, now, sorted(segments)))
    return dict(view=view, minutes=minutes, begin=begin, now=now, latest=latest, scm=scm,
                city_energy=total, emporia_current=emporia_current, emporia=emporia_trace,
                ted_current=ted_current, live=live, ted=ted_trace, averages=averages, missing=missing,
                interval_end=interval_end, open_kwh=open_kwh,
                completed=sum(r["kw"] is not None for r in rows), expected=expected)


def diagnostics(m, now):
    with m.lock:
        def age(t):
            return None if t is None else round(max(0, now - t), 2)

        def reception(record):
            if not record:
                return None
            return dict(t=record["t"], arrival=record["received"], age=age(record["received"]),
                        delay=round(record["received"] - record["t"], 3))

        process = dict(m.process, uptime=age(m.process["started"]), timeouts=m.timeouts,
                       limit=m.cfg["silence_limit"], timeout=m.timeout,
                       typical=statistics.median(m.spacing) if m.spacing else None,
                       last_message=m.last_message, message_age=age(m.last_message),
                       valid_age=age(m.last_valid), observed_since=m.observing)
        counts = dict(m.counts)
        rows = m.sql("""SELECT end,state,recovered,gap FROM intervals
                        ORDER BY end DESC""").fetchall()
        missing = [r["end"] for r in rows if r["state"] == "missing"]
        recovered = [r["end"] for r in rows if r["recovered"]]
        uploads = {}
        for row in m.sql("SELECT * FROM uploads"):
            name = row["dest"]
            size = m.primary.qsize() if name == "mqtt" else pending(m, name)
            limit = 1 if name == "mqtt" else batch_size(m.cfg, name)
            batches = (size + limit - 1) // limit
            if name != "mqtt" and limit == 1:
                batches = min(1, batches)
            uploads[name] = dict(row, enabled=m.cfg[name]["enabled"], pending=size, batches=batches,
                                 disabled_reason=m.cfg[name].get("disabled_reason"))
        storage = dict(m.one("SELECT count(*) readings,min(t) earliest,max(t) latest FROM readings"))
        storage.update(bytes=m.size(), intervals=len(rows), missing=len(missing),
                       confirmed=sum(r["state"] == "confirmed" for r in rows),
                       provisional=sum(r["state"] == "provisional" for r in rows),
                       oldest_interval=rows[-1]["end"] if rows else None,
                       latest_interval=rows[0]["end"] if rows else None)
        gaps = [dict(r) for r in m.sql("""SELECT * FROM (
                     SELECT lag(t) OVER (ORDER BY t) AS begin,t AS end,break_reason AS reason,
                            unallocated_kwh AS kwh FROM readings)
                     WHERE reason IS NOT NULL AND begin IS NOT NULL ORDER BY end DESC""")]
        longest = m.one("""SELECT max(dt) FROM
                      (SELECT t-lag(t) OVER (ORDER BY t) AS dt FROM readings)""")[0]
        if m.live and m.status(now)["state"] == "stale":
            gaps.insert(0, dict(begin=m.live["t"], end=None, kwh=None, reason="waiting for SCM+"))
        for gap in gaps:
            gap["seconds"] = (gap["end"] or now) - gap["begin"]
        history = [dict(r) for r in m.sql("SELECT * FROM events ORDER BY rowid DESC LIMIT 30")]
        return dict(now=now, process=process, counts=counts, live=m.status(now), ted=m.ted_status(now),
                    emporia=m.emporia_status(now),
                    scm=reception(m.live), idm=reception(m.idm),
                    alignment=m.idm["alignment"] if m.idm else None,
                    rejected_phase=m.rejected_phase, storage=storage,
                    uploads=uploads, missing=missing, recovered=recovered,
                    gaps=gaps, longest=max(longest or 0, age(m.live["t"]) if m.live else 0,
                                           max((r["gap"] or 0 for r in rows), default=0)),
                    events=history, messages={kind: list(rows) for kind, rows in m.messages.items()})


def messages(m, now, query):
    args = parse_qs(query)

    def number(name, default):
        value = args.get(name, [""])[0]
        return int(value) if re.fullmatch("[0-9]{1,18}", value) else default

    size = number("size", 25)
    if size not in (10, 25, 50, 100):
        size = 25
    order = "ASC" if args.get("order", [""])[0] == "asc" else "DESC"
    term = args.get("filter", [""])[0]
    with m.lock:
        # Pin the newest ID while paging so incoming messages don't move rows.
        newest = m.one("SELECT coalesce(max(id),0) FROM raw_messages")[0]
        snapshot = min(number("snapshot", newest), newest)
        where = "WHERE received>=? AND id<=?"
        params = (m.cutoff(now), snapshot)
        if term:
            where += " AND message_matches(line,reason,?)"
            params += (term.casefold(),)
        total = m.one(f"SELECT count(*) FROM raw_messages {where}", params)[0]
        pages = max(1, (total + size - 1) // size)
        page = max(1, min(number("page", 1), pages))
        rows = m.sql(f"""SELECT received,line,reason FROM raw_messages {where}
                         ORDER BY received {order}, id {order} LIMIT ? OFFSET ?""",
                     (*params, size, (page - 1) * size)).fetchall()
    return dict(now=now, total=total, page=page, pages=pages, size=size, snapshot=snapshot,
                order=order.lower(), filter=term,
                messages=[dict(received=t, line=message_text(line), reason=reason)
                          for t, line, reason in rows])


def server(m, clock):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass  # URLs may include private query parameters.

        def do_GET(self):
            try:
                url = urlsplit(self.path)
            except ValueError:
                self.send_error(400)
                return
            allowed = m.cfg["networks"]
            if url.path in ("/stats.html", "/api/stats", "/messages.html", "/api/messages") and allowed:
                addr = ipaddress.ip_address(self.client_address[0])
                if not any(addr in net for net in allowed):
                    self.send_error(403)
                    return
            if url.path in FILES:
                asset = STATIC / FILES[url.path]
                body, mime = asset.read_bytes(), TYPES[asset.suffix]
            elif url.path in ("/api/graph", "/api/stats", "/api/messages"):
                if url.path == "/api/graph":
                    data = graph(m, clock(), url.query)
                elif url.path == "/api/messages":
                    data = messages(m, clock(), url.query)
                else:
                    data = diagnostics(m, clock())
                body, mime = json.dumps(data, allow_nan=False).encode(), "application/json"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; frame-ancestors 'none'; object-src 'none'")
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    class Server(ThreadingHTTPServer):
        address_family = socket.AF_INET6 if ":" in m.cfg["listen"] else socket.AF_INET

    return Server((m.cfg["listen"], m.cfg["port"]), Handler)

import {element, table, messageTable} from "./tables.js";
const $ = id => document.getElementById(id);
const time = t => t == null ? "—" : new Date(t*1000).toLocaleString();
const sec = n => n == null ? "—" : +n.toFixed(2) + " s";
const arrival = r => r ? time(r.arrival)+" · "+sec(r.age)+" ago" : "—";
function list(id, entries) {
  $(id).replaceChildren(...Object.entries(entries).flatMap(([key,val]) => [element("dt",key),element("dd",val)]));
}
function show(d) {
  const p = d.process, c = d.counts, s = d.storage, ted = d.ted, emporia = d.emporia;
  $("updated").textContent = "Updated "+time(d.now)+" · Local time · Counts since service start";
  list("process", {
    "State":p.state, "PID":p.pid, "Uptime":sec(p.uptime), "Restarts":p.restarts,
    "Last exit code":p.last_exit, "Last restart reason":p.reason, "Next retry":time(p.retry),
    "Last output":time(p.last_message), "Output age":sec(p.message_age),
    "Last valid message age":sec(p.valid_age), "Learned spacing":sec(p.typical),
    "Active timeout":sec(p.timeout), "Silent periods":p.timeouts+" / "+p.limit
  });
  list("meter", {
    "Live source":ted.state === "current" ? "TED Pro" : emporia.state === "current" ? "Emporia" :
      d.live.state === "current" ? "SCM+" : "—",
    "TED Pro":ted.disabled_reason || ted.state + (ted.kw == null ? "" : " · " + ted.kw + " kW"),
    ...(ted.state === "disabled" ? {} : {
      "TED reading":ted.t == null ? "—" : time(ted.t) + " · " + sec(ted.age) + " ago",
      "TED poll interval":sec(ted.interval_seconds),
      "TED last attempt":time(ted.attempt) + (ted.error ? " · " + ted.error : "")
    }),
    ...(emporia.state === "disabled" ? (emporia.disabled_reason ? {"Emporia":emporia.disabled_reason} : {}) : {
      "Emporia Mains":emporia.state + (emporia.kw == null ? "" : " · " + +emporia.kw.toPrecision(5) + " kW"),
      "Emporia minute end":emporia.t == null ? "—" : time(emporia.t) + " · " + sec(emporia.age) + " ago",
      "Emporia poll interval":sec(emporia.interval_seconds),
      "Emporia last attempt":time(emporia.attempt) + (emporia.error ? " · " + emporia.error : "")
    }),
    "SCM+ power":(d.live.state === "current" && d.live.held ? "held" : d.live.state) +
      (d.live.kw==null?"":" · "+ +d.live.kw.toPrecision(5)+" kW"),
    "SCM+ averaging window":sec(d.live.average_seconds),
    "SCM+ arrival":arrival(d.scm), "IDM arrival":arrival(d.idm),
    "SCM+ / IDM delay":sec(d.scm?.delay)+" / "+sec(d.idm?.delay),
    "Valid SCM+ / IDM":(c["SCM+"]||0)+" / "+(c.IDM||0), "Output lines":c.lines||0,
    "Discarded":c.discarded||0, "Counter resets":c.resets||0,
    "IDM alignment error":sec(d.alignment), "Misaligned packets":c.misaligned||0,
    "Last rejected IDM phase":sec(d.rejected_phase),
    "Flagged / invalid intervals":(c.outage_flags||0)+" / "+(c.invalid_intervals||0),
    "Longest live gap":sec(d.longest), "Dropped primary messages":c.mqtt_dropped||0
  });
  table("uploads",["Destination","State","Pending / batches","Last attempt","Last success","Failures","Last failure"],
    Object.values(d.uploads).map(r=>[r.dest,r.enabled?"On":r.disabled_reason || "Off",r.pending+" / "+r.batches,
      time(r.attempt),time(r.success),r.failures,r.error ? time(r.failure)+" · "+r.error : "—"]));
  list("storage",{
    "Database and journal":(s.bytes/1048576).toFixed(2)+" MiB", "Individual readings":s.readings,
    "First / last SCM+":time(s.earliest)+" – "+time(s.latest),
    "First / last interval end":time(s.oldest_interval)+" – "+time(s.latest_interval),
    "Confirmed / provisional / missing":s.confirmed+" / "+s.provisional+" / "+s.missing
  });
  $("unresolved").textContent = d.missing.length+" missing intervals";
  $("resolved").textContent = d.recovered.length+" intervals recovered from IDM";
  for (const k of ["missing","recovered"]) $(k).textContent = d[k].map(time).join("  ·  ") || "None";
  table("gaps",["Start","End","Duration","Cause","Unallocated change (kWh)"],
    d.gaps.map(g=>[time(g.begin),time(g.end),sec(g.seconds),g.reason,g.kwh==null?null:+g.kwh.toPrecision(6)]));
  table("events",["Time","Event"],d.events.map(e=>[time(e.t),e.description]));
  for (const [id, kind] of [["idm-messages", "IDM"], ["scm-messages", "SCM+"]]) {
    messageTable(id, d.messages[kind], d.now);
  }
}
async function refresh() {
  try {
    const response = await fetch("/api/stats");
    if (!response.ok) throw Error();
    show(await response.json());
  } catch {
    $("updated").textContent = "Diagnostics unavailable · Retrying…";
  }
  setTimeout(refresh,5000);
}
refresh();

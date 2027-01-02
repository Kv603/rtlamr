import {drawWall, summarize, windowName} from "./wall.js";
import {selectedSources, toggleSource, visibleSeries} from "./legend.js";
import {startCity} from "./city.js";
import {startMarbles} from "./marbles.js";
const $ = id => document.getElementById(id);
const canvas = document.querySelector("canvas");
const ctx = canvas.getContext("2d");
const views = [...document.querySelectorAll("[data-view]")];
const legend = document.querySelectorAll(".legend button");
const kw = n => n == null ? "—" : n > 0 && n < .01 ? "<0.01" : n.toFixed(2);
const date = t => new Date(t * 1000);
const stamp = t => date(t).toLocaleString([], {month:"short", day:"numeric", hour:"2-digit", minute:"2-digit", second:"2-digit"});
let data, series, cursor, request, timer, geometry;
let wall = false, kiosk, summary, controlsTimer;
function age(seconds) {
  if (seconds < 60) return Math.floor(seconds) + " s";
  if (seconds < 3600) return Math.floor(seconds / 60) + " min";
  return Math.floor(seconds / 3600) + " h " + Math.floor(seconds % 3600 / 60) + " min";
}
function applyLegend() {
  const selected = selectedSources(new URLSearchParams(location.search));
  for (const button of legend) button.setAttribute("aria-pressed", selected.has(button.value));
  if (!data) return;
  // Filter once per refresh or click, keeping the full response for toggling back on.
  series = visibleSeries(data, selected);
  render();
}
function render() {
  if (kiosk) return kiosk.resize();
  if (!data) return;
  const W = canvas.clientWidth, H = canvas.clientHeight, scale = devicePixelRatio || 1;
  canvas.width = W * scale;
  canvas.height = H * scale;
  ctx.scale(scale, scale);
  if (wall) {
    drawWall(ctx, W, H, data, summary);
    return;
  }
  const {begin, now, view} = data;
  const {live, ted, emporia, averages, missing} = series;
  const left = 48, right = W-12, top = 26, bottom = H-42;
  geometry = {left, right};
  const span = Math.max(now-begin, .001);
  const x = t => left + (right-left) * (t-begin)/span;
  const traces = [live, ted, emporia, averages];
  let peak = 0;
  for (const trace of traces) for (const row of trace) peak = Math.max(peak, row[2]);
  const steps = Math.max(3, Math.min(8, Math.floor((bottom-top)/55)));
  const raw = (peak || 1) * 1.08 / steps;
  const unit = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].find(n => n*unit >= raw) * unit;
  const ceiling = Math.max(2, Math.ceil((peak || 1)*1.06 / step)) * step;
  const y = value => bottom - (bottom-top)*value/ceiling;
  const line = (x1,y1,x2,y2,color) => {
    ctx.strokeStyle = color; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(x1,y1); ctx.lineTo(x2,y2); ctx.stroke();
  };
  ctx.font = "12px system-ui";
  ctx.fillStyle = "#59677a";
  ctx.fillText("kW", 4, 13);
  ctx.fillStyle = "#e9edf3";
  for (const [a,b] of missing) ctx.fillRect(x(a), top, x(b)-x(a), bottom-top);
  for (let i=0; i<=Math.round(ceiling/step); i++) {
    const value = i*step;
    line(left,y(value),right,y(value),i ? "#e0e5ec" : "#b5c0cd");
    ctx.fillStyle = "#58677b"; ctx.textAlign = "right";
    ctx.fillText(String(+value.toPrecision(4)),left-10,y(value)+4,40);
  }
  const spacing = span >= 86400 ? 98 : 84;
  const target = span * spacing / (right-left);
  const tick = [1,2,5,10,15,30,60,120,300,600,900,1800,3600,7200,10800,21600,43200,86400]
    .find(n => n >= target) || Math.ceil(target/86400)*86400;
  for (let t=Math.ceil(begin/tick)*tick; t<=now; t+=tick) {
    const style = {hour:"2-digit", minute:"2-digit"};
    if (span < 600) style.second = "2-digit";
    ctx.textAlign = "center";
    const labelX = Math.min(W-36, x(t));
    line(x(t),bottom+1,x(t),bottom+5,"#b5c0cd");
    ctx.fillText(date(t).toLocaleTimeString([],style),labelX,bottom+21);
    if (span >= 86400) ctx.fillText(date(t).toLocaleDateString([],{month:"short",day:"numeric"}),labelX,bottom+37);
  }
  for (const [a,b] of missing) {
    if (x(b)-x(a) > 86) {
      ctx.textAlign = "center"; ctx.fillStyle = "#536277";
      ctx.fillText("No data", (x(a)+x(b))/2, (top+bottom)/2-6);
    }
  }
  const style = getComputedStyle(document.body);
  const red = style.getPropertyValue("--red");
  const colors = {ted:style.getPropertyValue("--ted"), emporia:style.getPropertyValue("--emporia")};
  const interval = style.getPropertyValue("--interval");
  for (const trace of traces) {
    let prev;
    for (const [a,b,v,kind] of trace) {
      const dashed = kind === "idm";
      const mean = dashed || (view === "overlay" && trace === averages);
      ctx.strokeStyle = colors[kind] ?? (mean ? interval : red);
      ctx.lineWidth = colors[kind] ? 1.8 : kind === "live" ? 2 : 2.6;
      ctx.setLineDash(dashed ? [7,5] : kind === "held" ? [2,4] : []);
      ctx.beginPath();
      if (prev && prev.b === a && prev.kind === kind) ctx.moveTo(x(a),y(prev.v));
      else ctx.moveTo(x(a),y(v));
      ctx.lineTo(x(a),y(v)); ctx.lineTo(x(b),y(v)); ctx.stroke();
      prev = {b,v,kind};
    }
  }
  ctx.setLineDash([]);
  const tip = $("tip");
  tip.hidden = cursor == null;
  if (!tip.hidden) {
    const pos = Math.max(left,Math.min(right,cursor));
    const t = Math.min(now-.000001, begin+(pos-left)*span/(right-left));
    line(pos,top,pos,bottom,"#526078");
    const info = [stamp(t)];
    const labels = {live:"SCM+",held:"SCM+ held",ted:"TED Pro",emporia:"Emporia",
      idm:"IDM recovery",provisional:"Estimated",confirmed:"IDM confirmed"};
    for (const trace of traces) {
      const row = trace.find(([a,b]) => t>=a && t<b);
      if (row) info.push(labels[row[3]] + "   " + kw(row[2]) + " kW");
    }
    if (missing.some(([a,b]) => t>=a && t<b)) info.push("No data");
    tip.textContent = info.join("\n");
    tip.style.left = Math.max(0, pos+tip.offsetWidth+18 > W ? pos-tip.offsetWidth-12 : pos+12) + "px";
    tip.style.top = top+"px";
  }
}
function showCurrent(latest, disconnected = false) {
  const current = !disconnected && latest?.state === "current";
  $("current").textContent = kw(current ? latest.kw : null);
  $("freshness").textContent = disconnected ? "Disconnected · Reconnecting…" :
    latest.state === "waiting" ? "Waiting for readings" :
    latest.state === "baseline" ? "Waiting for next reading" :
    (current ? latest.source + (latest.held ? " held · " : " · ") : "Stale · ") + age(latest.age) + " ago";
}
function showReading(id, reading, multiple) {
  const root = $(id);
  const badge = root.querySelector("[role=status]");
  const detail = root.querySelector(".reading-age");
  const current = reading?.state === "current";
  root.querySelector("strong").textContent = kw(current ? reading.kw : null);
  const state = current && reading.held ? "held" : reading?.state ?? "offline";
  const labels = {waiting:"Waiting", baseline:"Baseline", current:"Current", held:"Held",
    stale:"Stale", offline:multiple ? "Offline" : "Disconnected"};
  badge.textContent = labels[state];
  badge.className = state;
  detail.textContent = !reading ? "Display paused · Reconnecting…" :
    state === "baseline" ? "Waiting for a second reading" :
    state === "waiting" && reading.t != null ? "Waiting for a counter change or confirmed zero" :
    reading.t == null ? "Waiting for live readings" :
    (multiple ? "" : reading.source + " · ") + stamp(reading.t) + " · " + age(reading.age) + " ago";
}
function showReadings(disconnected = false) {
  const sources = [["ted", data?.ted_current], ["emporia", data?.emporia_current], ["scm", data?.scm]];
  const count = sources.filter(([name, reading]) => name === "scm" || reading).length;
  $("readings").classList.toggle("multiple", count > 1);
  $("readings").classList.toggle("triple", count === 3);
  for (const [name, reading] of sources) {
    const id = name + "-reading";
    $(id).hidden = name !== "scm" && !reading;
    if (!$(id).hidden) showReading(id, disconnected ? null : reading, count > 1);
  }
}
function update() {
  if (kiosk) return kiosk.update(data);
  const {latest, minutes, view, begin, now, completed, expected} = data;
  if (wall) {
    summary = summarize(data);
    showCurrent(latest);
    $("average-title").textContent = windowName(minutes) + " average";
    $("average").textContent = kw(summary.average);
    $("peak").textContent = kw(summary.peak);
    $("average-coverage").textContent = summary.averageNote;
    $("peak-coverage").textContent = summary.peakNote;
    $("partial-key").hidden = !summary.gaps.length;
    render();
    return;
  }
  showReadings();
  for (const b of views) b.setAttribute("aria-pressed", String(b.dataset.view === view));
  document.body.classList.toggle("overlay",view === "overlay");
  document.body.classList.toggle("with-ted", data.ted != null);
  $("ted").hidden = data.ted == null;
  $("emporia").hidden = !data.emporia?.length;
  $("detail").hidden = view === "average";
  const seconds = data.scm.average_seconds;
  $("detail").textContent = "SCM+ · " + (seconds % 60 ? seconds + " s" : seconds / 60 + " min") + " rolling";
  $("held").hidden = !data.live.some(row => row[3] === "held");
  $("mean").hidden = view === "live";
  const limited = now-begin < minutes*60-1;
  $("coverage").textContent = (limited ? age(now-begin)+" available · " : "") +
    completed+" / "+expected+" intervals" + (completed<expected ? " · Partial" : "") + " · Local time";
  if ($("custom").hidden) {
    const select = $("duration");
    select.querySelector("[data-added]")?.remove();
    select.value = String(minutes);
    if (!select.value) {
      const extra = new Option(minutes+" min",String(minutes),true,true);
      extra.dataset.added = "true"; select.add(extra,0);
    }
  }
  applyLegend();
}
async function refresh() {
  clearTimeout(timer);
  request?.abort();
  const pending = request = new AbortController();
  const timeout = setTimeout(() => pending.abort(), 12000);
  try {
    // Kiosk views choose their data independently of the saved dashboard range.
    const query = new URLSearchParams(kiosk?.query ?? location.search);
    query.delete("show");
    if (wall) query.set("view", "overlay");
    if (kiosk) query.set("display", new URLSearchParams(location.search).get("display"));
    const result = await fetch("/api/graph?" + query, {signal:pending.signal});
    if (!result.ok) throw Error();
    const response = await result.json();
    if (pending !== request) return;
    data = response;
    update();
  } catch (e) {
    if (pending !== request) return;
    kiosk?.disconnect();
    if (wall) showCurrent(null, true);
    if (!wall && !kiosk) showReadings(true);
  } finally {
    clearTimeout(timeout);
  }
  timer = setTimeout(refresh, 5000);
}
function syncLayout() {
  kiosk?.stop();
  clearTimeout(controlsTimer);
  const root = document.documentElement;
  root.classList.remove("controls-visible");
  const display = new URLSearchParams(location.search).get("display");
  const start = display === "city" ? startCity : display === "marbles" ? startMarbles : null;
  wall = display === "wall";
  root.classList.toggle("wall", wall);
  root.classList.toggle("kiosk", !!start);
  root.classList.toggle("city", display === "city");
  root.classList.toggle("marbles", display === "marbles");
  $("heading").textContent = wall ? "Makerspace power" : "Makerspace Current Power Use";
  $("custom").hidden = $("tip").hidden = true;
  canvas.tabIndex = wall || start ? -1 : 0;
  canvas.setAttribute("aria-label", wall ? "Five-minute averages and observed peaks in kilowatts" :
    "Power in kilowatts over time. Use left and right arrows to inspect readings.");
  if (!wall && !start && document.fullscreenElement) document.exitFullscreen().catch(() => {});
  data = series = summary = geometry = cursor = null;
  if (!wall && !start) applyLegend();
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  kiosk = start ? start(canvas, refresh) : null;
  refresh();
}
function showControls() {
  if (!kiosk) return;
  const root = document.documentElement;
  root.classList.add("controls-visible");
  clearTimeout(controlsTimer);
  controlsTimer = setTimeout(() => root.classList.remove("controls-visible"), 2500);
}
document.addEventListener("pointermove", showControls);
document.addEventListener("pointerdown", showControls);
function expand() {
  // The window-sized layout remains usable if the browser disallows full screen.
  document.documentElement.requestFullscreen?.().catch(() => {});
}
document.addEventListener("keydown", e => {
  if (e.key === "Escape" && (wall || kiosk) && document.fullscreenElement) {
    document.exitFullscreen().catch(() => {});
  }
});
function openDisplay(display) {
  const url = new URL(location.href);
  url.searchParams.set("display", display);
  history.pushState({fromDashboard:true}, "", url);
  syncLayout();
  expand();
}
$("wall").onclick = () => openDisplay("wall");
$("city").onclick = () => openDisplay("city");
$("marbles").onclick = () => openDisplay("marbles");
$("expand").onclick = expand;
$("dashboard").onclick = () => {
  if (history.state?.fromDashboard) {
    history.back();
  } else {
    const url = new URL(location.href);
    url.searchParams.delete("display");
    history.replaceState(null, "", url);
    syncLayout();
  }
};
function navigate(view, minutes) {
  const url = new URL(location.href);
  url.searchParams.set("view", view);
  url.searchParams.set("duration", minutes);
  history.pushState(null, "", url);
  $("custom").hidden = true;
  cursor = null;
  refresh();
}
views.forEach(button => button.onclick = () => navigate(button.dataset.view, data?.minutes || 360));
for (const button of legend) button.onclick = () => {
  const url = new URL(location.href);
  toggleSource(url.searchParams, button.value);
  history.replaceState(history.state, "", url);
  applyLegend();
};
$("duration").onchange = e => {
  if (e.target.value === "custom") {
    $("custom").hidden = false;
    $("minutes").value = data?.minutes || 360;
    $("minutes").select();
  } else navigate(data?.view || "live", e.target.value);
};
$("range").onsubmit = e => {
  e.preventDefault();
  const minutes = Number($("minutes").value);
  if (minutes > 0) navigate(data?.view || "live", minutes);
};
canvas.onpointermove = canvas.onpointerdown = e => { if (!wall && !kiosk) { cursor=e.offsetX; render(); } };
canvas.onpointerleave = canvas.onblur = () => { if (!wall && !kiosk) { cursor=null; render(); } };
canvas.onkeydown = e => {
  if (wall || kiosk) return;
  if (e.key === "Escape") canvas.onblur();
  if (!geometry || !["ArrowLeft","ArrowRight"].includes(e.key)) return;
  e.preventDefault();
  const {left,right} = geometry;
  cursor = Math.max(left, Math.min(right,(cursor ?? right)+(e.key==="ArrowLeft"?-1:1)*(right-left)/200));
  render();
};
window.onpopstate = syncLayout;
new ResizeObserver(render).observe(canvas);
syncLayout();

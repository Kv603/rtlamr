"use strict";
const $ = id => document.getElementById(id);
const canvas = document.querySelector("canvas");
const ctx = canvas.getContext("2d");
const views = [...document.querySelectorAll("[data-view]")];
const kw = n => n == null ? "—" : n > 0 && n < .01 ? "<0.01" : n.toFixed(2);
const date = t => new Date(t * 1000);
const stamp = t => date(t).toLocaleString([], {month:"short", day:"numeric", hour:"2-digit", minute:"2-digit", second:"2-digit"});
let data, cursor, request, timer, geometry;
function age(seconds) {
  if (seconds < 60) return Math.floor(seconds) + " s";
  if (seconds < 3600) return Math.floor(seconds / 60) + " min";
  return Math.floor(seconds / 3600) + " h " + Math.floor(seconds % 3600 / 60) + " min";
}
function render() {
  if (!data) return;
  const {live, averages, missing, begin, now, view} = data;
  const W = canvas.clientWidth, H = canvas.clientHeight, scale = devicePixelRatio || 1;
  canvas.width = W * scale;
  canvas.height = H * scale;
  ctx.scale(scale, scale);
  const left = 48, right = W-12, top = 26, bottom = H-42;
  geometry = {left, right};
  const span = Math.max(now-begin, .001);
  const x = t => left + (right-left) * (t-begin)/span;
  const peak = [...live, ...averages].reduce((v, r) => Math.max(v, r[2]), 0);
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
  // Each step spans the actual measurement period. Never connect across gaps.
  for (const trace of [live,averages]) {
    let prev;
    for (const [a,b,v,kind] of trace) {
      const dashed = kind === "idm";
      const blue = dashed || (view === "overlay" && kind !== "live");
      ctx.strokeStyle = blue ? "#146b96" : "#d7293f";
      ctx.lineWidth = kind === "live" ? 2 : 2.6;
      ctx.setLineDash(dashed ? [7,5] : []);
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
    const labels = {live:"SCM+",idm:"IDM recovery",provisional:"Estimated",confirmed:"IDM confirmed"};
    for (const trace of [live,averages]) {
      const row = trace.find(([a,b]) => t>=a && t<b);
      if (row) info.push(labels[row[3]] + "   " + kw(row[2]) + " kW");
    }
    if (info.length === 1) info.push("No data");
    tip.textContent = info.join("\n");
    tip.style.left = Math.max(0, pos+tip.offsetWidth+18 > W ? pos-tip.offsetWidth-12 : pos+12) + "px";
    tip.style.top = top+"px";
  }
}
function update() {
  const {latest, minutes, view, begin, now, completed, expected} = data;
  const states = {waiting:"Waiting", baseline:"Baseline", current:"Current", stale:"Stale"};
  $("value").textContent = kw(latest.kw);
  $("state").textContent = states[latest.state];
  $("state").className = latest.state;
  $("age").textContent = latest.state === "baseline" ? "Waiting for a second reading" :
    latest.t == null ? "Waiting for live SCM+ readings" : "Last live reading · " + stamp(latest.t) + " · " + age(latest.age) + " ago";
  for (const b of views) b.setAttribute("aria-pressed", String(b.dataset.view === view));
  document.body.classList.toggle("overlay",view === "overlay");
  $("detail").hidden = view === "average";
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
  render();
}
async function refresh() {
  clearTimeout(timer);
  request?.abort();
  request = new AbortController();
  try {
    const result = await fetch("/api/graph"+location.search, {signal:request.signal});
    if (!result.ok) throw Error();
    data = await result.json();
    update();
  } catch (e) {
    if (e.name === "AbortError") return;
    $("state").textContent = "Disconnected";
    $("state").className = "";
    $("age").textContent = "Display paused · Reconnecting…";
  }
  timer = setTimeout(refresh, 5000);
}
function navigate(view, minutes) {
  history.pushState(null, "", "/?" + new URLSearchParams({view, duration:minutes}));
  $("custom").hidden = true;
  cursor = null;
  refresh();
}
views.forEach(button => button.onclick = () => navigate(button.dataset.view, data?.minutes || 360));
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
canvas.onpointermove = canvas.onpointerdown = e => { cursor=e.offsetX; render(); };
canvas.onpointerleave = canvas.onblur = () => { cursor=null; render(); };
canvas.onkeydown = e => {
  if (e.key === "Escape") canvas.onblur();
  if (!geometry || !["ArrowLeft","ArrowRight"].includes(e.key)) return;
  e.preventDefault();
  const {left,right} = geometry;
  cursor = Math.max(left, Math.min(right,(cursor ?? right)+(e.key==="ArrowLeft"?-1:1)*(right-left)/200));
  render();
};
window.onpopstate = () => { $("custom").hidden=true; refresh(); };
new ResizeObserver(render).observe(canvas);
refresh();

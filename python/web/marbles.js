import {createMachine, DROP_SECONDS} from "./machine.js";
import {localTime} from "./skyline.js";

// The first step that fits wins. A smaller denomination needs headroom
// (four drops/s), while the existing or a larger one can run up to five.
function denomination(kw, previous) {
  for (let decade = 1; ; decade *= 10) {
    for (const wh of [decade, 2 * decade, 5 * decade]) {
      if (kw <= wh * (wh < previous ? 14.4 : 18)) return wh;
    }
  }
}

// Position counts scoops past the outlet. Use an absolute time origin for
// each rate so that frame skips and repeated polls don't change the cadence.
export class MarbleFlow {
  kw = null;
  wh = 1;
  rate = 0;
  position = 0;
  rightTurns = 0;
  drops = [];
  start = 0;
  origin = 0;
  rightOrigin = 0;

  read(latest, now) {
    this.advance(now);
    const kw = latest?.state === "current" && Number.isFinite(latest.kw) && latest.kw >= 0
      ? latest.kw : null;
    if (kw === this.kw) return;
    this.kw = kw;
    this.start = now;
    this.origin = this.position;
    this.rightOrigin = this.rightTurns;
    if (kw !== null) this.wh = denomination(kw, this.wh);
    this.rate = kw === null ? 0 : kw * 1000 / (3600 * this.wh);
  }

  advance(now) {
    // A stopped drive still lets the last marbles reach their slots.
    const oldest = now - DROP_SECONDS;
    while (this.drops.length && this.drops[0].born <= oldest) this.drops.shift();
    if (!this.rate) return;
    const previous = this.position;
    const elapsed = now - this.start;
    this.position = this.origin + elapsed * this.rate;
    // One RPM per kW, independent of the energy assigned to each marble.
    this.rightTurns = this.rightOrigin + elapsed * this.kw / 60;
    // A long pause in rendering must never create a backlog of drops.
    const first = Math.floor(Math.max(previous, this.position - DROP_SECONDS * this.rate)) + 1;
    for (let index = first; index <= this.position; index++) {
      const born = this.start + (index - this.origin) / this.rate;
      this.drops.push({index, born, wh:this.wh});
    }
  }
}

const $ = id => document.getElementById(id);
const decimal = n => n > 0 && n < .01 ? "<0.01" : String(+n.toFixed(2));

function readouts(flow, latest, lastUpdate, offline) {
  const {kw, rate, wh} = flow;
  const value = kw === null ? "—" : kw === 0 ? "0.0" : decimal(kw);
  let state = latest?.held ? "SCM+ held" : latest?.source + " power", speed = decimal(rate);
  speed += speed === "1" ? " marble / sec" : " marbles / sec";
  let scale = kw === 0 ? "Meter reporting" : "New drops · " + wh + " Wh each";
  if (kw === null) {
    const stale = !offline && latest?.state === "stale";
    state = offline ? "Offline" : stale ? "Stale" : "Waiting";
    speed = offline ? "Reconnecting…" : "Waiting for meter";
    scale = stale && latest.t != null ? "Last reading · " + localTime(latest.t) :
      offline && lastUpdate != null ? "Last update · " + localTime(lastUpdate) : "";
  }
  $("machine").classList.toggle("idle", kw === null);
  $("marble-kw").classList.toggle("long", value.length === 4);
  $("marble-kw").classList.toggle("wide", value.length > 4);
  for (const [id, text] of [["state",state], ["kw",value], ["rate",speed], ["scale",scale]]) {
    const element = $("marble-" + id);
    if (element.textContent !== text) element.textContent = text;
  }
}

export function startMarbles(canvas) {
  const art = createMachine(canvas), flow = new MarbleFlow();
  const frameMs = 1000 / 30;
  let animation, nextFrame, lastUpdate;
  canvas.setAttribute("aria-label", "A paddlewheel lifts marbles that fall through pins. " +
    "The drop rate and energy per marble represent the latest measured power.");

  function animate() {
    const now = performance.now();
    if (now >= nextFrame - 1) {
      flow.advance(now / 1000);
      art.draw(flow, now / 1000);
      nextFrame = Math.max(nextFrame + frameMs, now + frameMs / 2);
    }
    if (flow.rate || flow.drops.length) animation = requestAnimationFrame(animate);
  }
  function sync(latest, offline = false) {
    cancelAnimationFrame(animation);
    nextFrame = performance.now();
    flow.read(latest, nextFrame / 1000);
    readouts(flow, latest, lastUpdate, offline);
    animate();
  }
  art.resize();
  sync(null);
  return {
    // Even the shortest average query includes the selected live reading.
    query:"view=average&duration=1",
    update(data) {
      lastUpdate = data.now;
      sync(data.latest);
    },
    disconnect() { sync(null, true); },
    resize() {
      if (art.resize()) {
        const now = performance.now() / 1000;
        flow.advance(now);
        art.draw(flow, now);
      }
    },
    stop() { cancelAnimationFrame(animation); }
  };
}

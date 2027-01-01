import {createSkyline, LANDMARKS, localTime} from "./skyline.js";

const STEP = 300;
const LOTS = 12;
const FRAME_MS = 1000 / 30;

// Hourly centres in the 960 × 540 artwork. Keep the early arc low to clear
// the larger power readout, including the variation between launches.
const ARC = [
  [154,266], [202,262], [250,258], [302,254], [354,232], [395,185],
  [430,146], [493,185], [560,218], [625,235], [690,246], [755,252]
];

// The browser clock chooses the artwork. Only server time chooses the lots.
export function launchSky(hour, variation = Math.random()) {
  const lunar = hour < 6 || hour >= 18;
  const position = (hour + 6) % 12;
  const [x, y] = ARC[position];
  return {lunar, position, x:x + 18 * (variation - .5), y};
}

// Rebuild from the complete response. A poll or IDM correction never adds to a
// previous total. A pair that crosses a boundary contributes to both windows.
function measured(live, start, end) {
  let peak = null, kwh = 0;
  for (const [a, b, kw] of live) {
    const seconds = Math.min(b, end) - Math.max(a, start);
    if (seconds <= 0) continue;
    peak = Math.max(peak ?? 0, kw);
    kwh += kw * seconds / 3600;
  }
  return {peak, kwh:peak === null ? null : kwh};
}

export function cityFrame(data, elapsed = 0) {
  const {interval_end, now, live, averages} = data;
  const end = interval_end + STEP * Math.floor((now - interval_end + elapsed) / STEP);
  const lots = Array.from({length:LOTS}, (_, i) => {
    const stop = end - (LOTS - 1 - i) * STEP;
    const row = averages.find(r => r[1] === stop);
    const average = row?.[2] ?? null;
    const {peak} = measured(live, stop - STEP, stop);
    // A corrected average can exceed every observed short reading.
    const lamp = average !== null && peak !== null && peak + 1e-9 >= average ? peak : null;
    return {average, peak:lamp, recovered:row?.[3] === "idm"};
  });
  const current = measured(live, end, now);
  const {peak} = current;
  // Rolling and held values cannot be integrated to recover measured energy.
  const kwh = end !== interval_end ? null :
    data.open_kwh === undefined ? current.kwh : data.open_kwh;
  const height = (kwh ?? 0) * 12;
  // Reserve headroom for growth even on the very first print with no history.
  const maximum = Math.max(1, height, peak ?? 0, ...lots.map(lot => lot.peak ?? lot.average ?? 0));
  return {end, lots, kwh, height, maximum};
}

// The printer and the history refer to the same building by its interval end.
// Keep choices across corrections, including temporary gaps, for the visible hour.
export function createBuildingPicker(random = Math.random) {
  const designs = new Map(), order = Object.keys(LANDMARKS);
  let unseen = order.length, count = 0, slot;
  let printEnd, reference;

  function next() {
    const position = count++ % 3;
    if (position === 0) slot = Math.floor(random()*3);
    if (position !== slot) return "generic";

    // Unseen landmarks come first. Once all have appeared, draw from the
    // two oldest. Moving the winner to the back leaves the other eligible.
    const index = Math.floor(random() * (unseen || 2));
    const [design] = order.splice(index, 1);
    if (unseen) unseen--;
    order.push(design);
    return design;
  }

  function choose(end, height) {
    if (!(height > 0)) return;
    if (!designs.has(end)) designs.set(end, next());
    return designs.get(end);
  }

  return frame => {
    const first = frame.end - (LOTS-1)*STEP;
    for (const end of designs.keys()) if (end < first) designs.delete(end);
    frame.lots.forEach((lot, i) => {
      lot.design = choose(first + i*STEP, lot.average);
    });
    frame.design = choose(frame.end + STEP, frame.height);
    // Freeze the reference at the first measured growth. A late IDM correction
    // or a change in the viewport scale must not move a print to another stage.
    if (frame.height > 0 && printEnd !== frame.end) {
      printEnd = frame.end;
      const means = frame.lots.map(lot => lot.average).filter(kw => kw != null);
      const sum = means.reduce((a, b) => a + b, 0);
      reference = sum > 0 ? sum / means.length : 2.5;
    }
    frame.reference = printEnd === frame.end ? reference : null;
  };
}

const $ = id => document.getElementById(id);
function label(id, value) {
  if ($(id).textContent !== value) $(id).textContent = value;
}

export function cityEnergyLabel(kwh) {
  return (kwh == null ? "—" : kwh.toFixed(1)) + " kWh";
}

function readouts(data, total, offline, power) {
  const latest = data?.latest;
  const state = offline ? "Disconnected" : power !== null ? (latest.held ? "SCM+ held" : latest.source + " power") :
    latest?.state === "stale" ? "Stale reading" : "Waiting for data";
  const kw = power === null ? "—" : power > 0 && power < .01 ? "<0.01" : power.toFixed(2);
  label("city-state", state);
  label("city-kw", kw);
  $("city-kw").classList.toggle("long", kw.length > 4);
  if (offline || (latest?.state === "stale" && total?.kwh == null)) {
    const time = offline ? data?.now : latest.t;
    label("city-label", time == null ? "Reconnecting" : offline ? "Last update" : "Last reading");
    label("city-value", time == null ? "…" : localTime(time));
  } else {
    const value = total?.kwh;
    label("city-label", value != null && total.partial ? "Last 5h · Partial" : "Last 5 hours");
    label("city-value", cityEnergyLabel(value));
  }
}

export function millisecondsToHour(now) {
  return (60 - now.getMinutes()) * 60000 - now.getSeconds() * 1000 - now.getMilliseconds();
}

export function startCity(canvas, refresh) {
  const art = createSkyline(canvas, $("printer"), launchSky(new Date().getHours()));
  const assignBuildings = createBuildingPicker();
  let data, frame, received, boundaryTimer, animation, nextDraw;
  let offline = false, power = null, phase = 0, lastDraw = 0, growth;
  let total, hourTimer;

  // Reuse the normal graph request and its cancellation/retry handling.
  function scheduleHour() {
    hourTimer = setTimeout(() => {
      total = null;
      scheduleHour();
      refresh();
    }, millisecondsToHour(new Date()));
  }

  // Live power controls lap speed. Only new radio energy adds material.
  function draw(now) {
    const seconds = Math.max(0, now - lastDraw) / 1000;
    lastDraw = now;
    if (power > 0) phase = (phase + seconds * Math.min(7, power * .58)) % (2 * Math.PI);
    let height = frame?.height ?? 0;
    if (growth) {
      const t = Math.min(1, Math.max(0, (now - growth.start) / 800));
      height = growth.from + (height - growth.from) * t * t * (3 - 2 * t);
      if (t === 1) growth = null;
    }
    art.print(height, phase, power, growth ? (now - growth.start) / 1000 : null,
      frame?.design, frame?.reference);
  }

  function animate(now) {
    // Keep a steady cadence despite fractional refresh periods. Skip frames
    // missed during a pause.
    if (now >= nextDraw - 1) {
      draw(now);
      nextDraw = Math.max(nextDraw + FRAME_MS, now + FRAME_MS/2);
    }
    animation = requestAnimationFrame(animate);
  }

  function redraw() {
    readouts(data, total, offline, power);
    art.paint(frame, power > 0);
    draw(performance.now());
  }

  function sync() {
    clearTimeout(boundaryTimer);
    cancelAnimationFrame(animation);
    const now = performance.now();
    const elapsed = (now - received) / 1000;
    const next = data && cityFrame(data, elapsed);
    const latest = data?.latest;
    const report = data?.scm?.t;
    power = !offline && latest?.state === "current" ? latest.kw : null;
    const sameLot = frame && frame.end === next.end;
    if (power > 0 && frame && report > frame.report &&
        next.height > (sameLot ? frame.height : 0)) {
      growth = {start:now, from:sameLot ? frame.height : 0};
    } else if (!sameLot || !power || next.height !== frame.height) {
      growth = null;
    }
    frame = next;
    if (frame) {
      assignBuildings(frame);
      frame.report = report;
      // Recalculate after a delayed timer or suspended tab, even without HTTP.
      const remaining = frame.end + STEP - data.now - elapsed;
      boundaryTimer = setTimeout(sync, Math.ceil(remaining * 1000));
    }
    lastDraw = now;
    nextDraw = now + FRAME_MS;
    redraw();
    if (power > 0) animation = requestAnimationFrame(animate);
  }

  function resize() {
    if (art.resize()) redraw();
  }

  resize();
  scheduleHour();
  return {
    get query() {
      return "view=overlay&duration=65" + (total ? "" : "&energy=5h");
    },
    resize,
    update(response) {
      data = response;
      if (data.city_energy) total = data.city_energy;
      received = performance.now();
      offline = false;
      sync();
    },
    disconnect() {
      offline = true;
      sync();
    },
    stop() {
      clearTimeout(hourTimer);
      clearTimeout(boundaryTimer);
      cancelAnimationFrame(animation);
    }
  };
}

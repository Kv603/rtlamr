// Overlay rows are ordered, disjoint [start, end, kW, source] spans in seconds.
const STEP = 300;

export function windowName(minutes) {
  if (minutes % 1440 === 0) return minutes / 1440 + "-day";
  if (minutes % 60 === 0) return minutes / 60 + "-hour";
  return minutes + "-minute";
}

function coverage(seconds, incomplete, empty) {
  if (!seconds) return empty;
  if (!incomplete) return "";
  const minutes = Math.floor(seconds / 60);
  const parts = [minutes >= 60 && Math.floor(minutes / 60) + " h",
    minutes % 60 && minutes % 60 + " min", !minutes && Math.floor(seconds) + " s"];
  return parts.filter(Boolean).join(" ") + " covered";
}

// Form independent runs before selecting peaks or fitting either curve. A
// recovered interval can be continuous in the average and absent in the peaks.
function runs(rows) {
  const result = [];
  let run;
  for (const row of rows) {
    if (!run || row[0] > run.end) {
      run = {start:row[0], rows:[]};
      result.push(run);
    }
    run.rows.push(row);
    run.end = row[1];
  }
  return result;
}

function highs(rows, boundary, maximum) {
  const winners = new Map();
  for (const row of rows) {
    // A pair straddling a meter boundary competes in both windows. Keep a
    // shared winner once, at its original measurement span.
    const first = Math.floor((row[0] - boundary) / STEP);
    for (let i = first; boundary + i * STEP < row[1]; i++) {
      if (!winners.has(i) || row[2] > winners.get(i)[2]) winners.set(i,row);
    }
  }
  const unique = new Set(), shared = new Set();
  for (const row of winners.values()) {
    if (unique.has(row)) shared.add(row);
    unique.add(row);
  }
  const selected = [...unique];
  const points = fit(selected,maximum);
  points.forEach((p,i) => { p.hold = shared.has(selected[i]); });
  return points;
}

// A local weighted fit suppresses small fluctuations. Anchor zeroes, the
// overall maximum and distinct local highs before interpolating between points.
function fit(rows, maximum) {
  return rows.map(([a,b,value], i) => {
    const nearby = rows.slice(Math.max(0, i-2), i+3);
    const prominent = value > 0 && (value === maximum ||
      (nearby.every(r => r[2] <= value) && nearby.some(r => value-r[2] >= maximum * .12)));
    let fitted = value;
    if (!prominent && value && i > 0 && i < rows.length-1) {
      let sum = 0, weights = 0;
      for (let j = Math.max(0,i-2); j <= Math.min(rows.length-1,i+2); j++) {
        const weight = 3 - Math.abs(j-i);
        sum += rows[j][2] * weight;
        weights += weight;
      }
      fitted = sum / weights;
    }
    return {a, b, t:(a+b)/2, value, fitted, prominent};
  });
}

// Walk the two timelines once. The API's combined missing spans alone cannot
// distinguish recovered history from a live peak measurement.
function peakGaps(peakRuns, meanRuns, begin, liveEnd) {
  const gaps = [];
  let cursor = begin, i = 0;
  function gapUntil(end) {
    while (cursor < end) {
      while (i < meanRuns.length && meanRuns[i].end <= cursor) i++;
      const mean = meanRuns[i];
      const covered = mean && mean.start <= cursor;
      const stop = mean ? Math.min(end,covered ? mean.end : mean.start) : end;
      gaps.push({start:cursor, end:stop, label:covered ? "Average only" : "No data"});
      cursor = stop;
    }
  }
  for (const run of peakRuns) {
    gapUntil(run.start);
    cursor = run.end;
  }
  gapUntil(liveEnd);
  return gaps;
}

export function summarize({live, averages, interval_end, begin, now, minutes, latest, scm = latest}) {
  const meanRuns = runs(averages), peakRuns = runs(live);
  const duration = list => list.reduce((s,r) => s + (r.end-r.start), 0);
  const meanSeconds = duration(meanRuns), peakSeconds = duration(peakRuns);
  const energy = averages.reduce((sum,[a,b,kw]) => sum + kw*(b-a), 0);
  const maximum = rows => rows.reduce((v,row) => Math.max(v,row[2]),0);
  const peak = live.length ? maximum(live) : null;
  const meanMax = maximum(averages);
  for (const run of meanRuns) run.points = fit(run.rows,meanMax);
  for (const run of peakRuns) run.points = highs(run.rows,interval_end,peak);

  // The wait for a fresh pair and the still-open interval are not dropouts.
  const start = now - minutes*60;
  const liveEnd = scm.state === "current" ? scm.t : now;
  const closed = interval_end + STEP * Math.floor((liveEnd-interval_end)/STEP);
  const incomplete = (list,end) => list.length > 1 ||
    (list.length && (list[0].start > start || list.at(-1).end < end));
  return {
    average:meanSeconds ? energy/meanSeconds : null, peak,
    averageNote:coverage(meanSeconds,incomplete(meanRuns,closed),"No intervals yet"),
    peakNote:coverage(peakSeconds,incomplete(peakRuns,liveEnd),"No live readings"),
    meanRuns, peakRuns, gaps:peakGaps(peakRuns,meanRuns,begin,liveEnd),
    maximum:Math.max(meanMax,peak ?? 0)
  };
}

// Use the smaller neighbouring slope, or zero at a turn. Each cubic stays
// between its two endpoints, even for irregularly spaced observations.
function trace(ctx, run, x, y, bottom, color, width, fill) {
  const points = run.points.flatMap(p => {
    const yy = y(p.fitted);
    return p.hold ? [{x:x(p.a),y:yy},{x:x(p.b),y:yy}] : [{x:x(p.t),y:yy}];
  });
  const slope = (a,b) => (b.y-a.y)/(b.x-a.x);
  const tangents = points.map((p,i) => {
    if (!i || i === points.length-1) return 0;
    const a = slope(points[i-1],p), b = slope(p,points[i+1]);
    return a*b > 0 ? Math.sign(a)*Math.min(Math.abs(a),Math.abs(b)) : 0;
  });
  const left = x(fill ? run.start : run.points[0].a);
  const right = x(fill ? run.end : run.points.at(-1).b);
  ctx.beginPath();
  ctx.moveTo(left,points[0].y);
  ctx.lineTo(points[0].x,points[0].y);
  for (let i=1; i<points.length; i++) {
    const a = points[i-1], b = points[i], dx = (b.x-a.x)/3;
    ctx.bezierCurveTo(a.x+dx,a.y+dx*tangents[i-1], b.x-dx,b.y-dx*tangents[i], b.x,b.y);
  }
  ctx.lineTo(right,points.at(-1).y);
  ctx.strokeStyle = color;
  ctx.lineWidth = width;
  ctx.stroke();
  if (fill) {
    ctx.lineTo(right,bottom);
    ctx.lineTo(left,bottom);
    ctx.closePath();
    ctx.fillStyle = color;
    ctx.globalAlpha = .28;
    ctx.fill();
    ctx.globalAlpha = 1;
  }
}

function localTime(t, seconds = false) {
  return new Date(t*1000).toTimeString().slice(0,seconds ? 8 : 5);
}

export function drawWall(ctx, W, H, data, summary) {
  if (W < 1 || H < 1) return;
  const {begin,now} = data;
  const {meanRuns,peakRuns,average,maximum,gaps} = summary;
  const style = getComputedStyle(document.documentElement);
  const color = name => style.getPropertyValue("--"+name).trim();
  const ink = color("ink"), blue = color("ocean"), orange = color("peak");
  const span = Math.max(.001,now-begin), days = span >= 86400;
  const size = Math.max(11,Math.min(W/60,H/15,42));
  const width = Math.max(2.5,size*.15);
  const left = Math.max(size*3, W*.05), right = W-size*1.7;
  const top = size*1.5, bottom = H-size*(days ? 3 : 1.85);
  if (right <= left || bottom <= top) return;
  const x = t => left + (right-left)*(t-begin)/span;
  const steps = Math.max(2,Math.min(7,Math.floor((bottom-top)/(size*2.65))));
  const raw = (maximum || 1)/steps;
  const factor = 10 ** Math.floor(Math.log10(raw));
  const step = [1,2,2.5,5,10].find(s => s*factor >= raw)*factor;
  const count = Math.max(2,Math.ceil((maximum || 1)/step));
  const y = v => bottom - (bottom-top)*v/(step*count);
  const text = v => String(+v.toPrecision(4));
  const font = size + 'px "Segoe UI",system-ui,sans-serif';
  ctx.font = "500 "+font;
  ctx.textBaseline = "middle";
  ctx.fillStyle = color("sub");
  ctx.textAlign = "right";
  ctx.fillText("kW", left-size*.55, size*.55);
  for (let i=0; i<=count; i++) {
    const yy = y(i*step);
    ctx.fillStyle = color("grid");
    ctx.fillRect(left,yy,right-left,1);
    ctx.fillStyle = color("sub");
    ctx.fillText(text(i*step),left-size*.55,yy,left-size*.7);
  }
  const tickWidth = size*(days || span < 600 ? 6 : 4.7);
  const interval = span * tickWidth/(right-left);
  const tick = [1,2,5,10,15,30,60,120,300,600,900,1800,3600,7200,10800,21600,43200,86400]
    .find(n => n >= interval) || Math.ceil(interval/86400)*86400;
  ctx.textAlign = "center";
  for (let t=Math.ceil(begin/tick)*tick; t<=now; t+=tick) {
    const pos = Math.min(W-tickWidth*.48,x(t));
    ctx.fillText(localTime(t,span < 600),pos,bottom+size*1.1);
    if (days) ctx.fillText(new Date(t*1000).toLocaleDateString([],{month:"short",day:"numeric"}),
      pos,bottom+size*2.3,tickWidth*.9);
  }

  if (!meanRuns.length && !peakRuns.length) {
    ctx.fillText("Waiting for readings", (left+right)/2, (top+bottom)/2);
    return;
  }
  for (const {start,end,label} of gaps) {
    ctx.fillStyle = label === "No data" ? "rgba(65,89,109,.16)" : "rgba(65,89,109,.09)";
    ctx.fillRect(x(start),top,Math.max(1,x(end)-x(start)),bottom-top);
  }
  for (const run of meanRuns) trace(ctx,run,x,y,bottom,blue,width,true);
  if (average !== null) {
    ctx.beginPath();
    ctx.moveTo(left,y(average)); ctx.lineTo(right,y(average));
    ctx.setLineDash([size*.48,size*.32]);
    ctx.lineWidth = width*.7;
    ctx.strokeStyle = ink;
    ctx.stroke();
    ctx.setLineDash([]);
  }
  for (const run of peakRuns) trace(ctx,run,x,y,bottom,orange,width,false);

  // Reserve space for the highest observation first. Never move a marker
  // away from the measurement just to make its caption fit.
  ctx.font = "650 "+font;
  const peaks = peakRuns.flatMap(r => r.points.filter((p,i,rows) =>
    p.prominent && (!i || p.value !== rows[i-1].value)))
    .sort((a,b) => b.value-a.value);
  const labels = [];
  for (const p of peaks) {
    const px = x(p.t), py = y(p.value);
    const label = labels.length ? text(p.value) : localTime(p.t,span < 600);
    const half = ctx.measureText(label).width/2;
    const pos = Math.min(right-half,Math.max(left+half,px));
    if (labels.some(other => Math.abs(pos-other) < Math.max(size*5,W*.12))) continue;
    labels.push(pos);
    ctx.beginPath();
    ctx.arc(px,py,size*.4,0,Math.PI*2);
    ctx.fillStyle = orange;
    ctx.fill();
    ctx.lineWidth = width;
    ctx.strokeStyle = "#f8fbfe";
    ctx.stroke();
    const captionY = average !== null && Math.abs(py-size-y(average)) < size*.65
      ? y(average)-size : py-size;
    ctx.fillText(label,pos,captionY);
    if (labels.length === 3) break;
  }
  ctx.fillStyle = color("sub");
  let lastRight = left;
  for (const {start,end,label} of gaps) {
    const mid = (x(start)+x(end))/2;
    const half = ctx.measureText(label).width/2;
    if (mid-half < lastRight || mid+half > right || labels.some(px => Math.abs(mid-px)<5*size)) continue;
    ctx.fillText(label,mid,top-size*.85);
    lastRight = mid+half+size;
  }
}

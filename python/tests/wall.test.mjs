// Run with node --test tests/wall.test.mjs. No browser, radio or network required.
import test from "node:test";
import assert from "node:assert/strict";
import {summarize, windowName} from "../web/wall.js";

const sample = {
  live:[], averages:[], begin:0, now:900, minutes:15, interval_end:900,
  latest:{state:"current",t:900}
};
const read = overrides => summarize({...sample,...overrides});

test("TED sample time does not extend or hide SCM+ coverage", () => {
  const latest = {source:"TED", state:"current", t:900, kw:10};
  const live = [[0,840,2]];
  const result = read({live, latest, scm:{state:"current",t:840}});
  assert.deepEqual(result.gaps, []);
  assert.equal(result.peak, 2);
  assert.deepEqual(read({live, latest, scm:{state:"stale",t:840}}).gaps,
    [{start:840, end:900, label:"No data"}]);
});

test("a recovered average fills the interval without inventing a peak", () => {
  const result = read({
    live:[[0,300,1],[600,900,3]],
    averages:[[0,300,1],[300,600,5,"idm"],[600,900,3]]
  });
  assert.equal(result.average,3);
  assert.equal(result.peak,3);
  assert.equal(result.averageNote,"");
  assert.equal(result.peakNote,"10 min covered");
  assert.deepEqual(result.gaps,[{start:300,end:600,label:"Average only"}]);
  assert.equal(result.peakRuns.length,2);
  assert.equal(result.meanRuns.length,1);
  assert.equal(result.maximum,5);
});

test("clip the first average, count measured zero, and exclude holes", () => {
  const r = read({begin:180,minutes:12,live:[[180,300,2],[600,900,0]],
    averages:[[180,300,2],[600,900,0]]});
  assert.equal(r.average,240/420);
  assert.equal(r.averageNote,"7 min covered");
  assert.equal(r.peakNote,"7 min covered");
  assert.equal(r.gaps[0].label,"No data");
  assert.equal(r.meanRuns.length,2);
  assert.equal(r.meanRuns[1].points[0].fitted,0);
});

test("a single gap can contain both recovered and entirely missing spans", () => {
  const r = read({live:[],averages:[[300,600,0,"idm"]],latest:{state:"waiting"}});
  assert.equal(r.peak,null);
  assert.equal(r.average,0);
  assert.deepEqual(r.gaps.map(g=>g.label),["No data","Average only","No data"]);
  assert.equal(read({live:[[0,900,0]]}).peak,0);
  assert.equal(read({}).average,null);
});

test("a healthy open interval and the latest sample delay do not trigger warnings", () => {
  const r = read({
    begin:10,now:910,latest:{state:"current",t:890},
    live:[[10,300,2],[300,600,1],[600,890,2]],averages:[[10,300,2],[300,600,1]]
  });
  assert.equal(r.peakNote,"");
  assert.equal(r.averageNote,"");
  assert.deepEqual(r.gaps,[]);
  const stale = read({live:[[0,600,1]],averages:[[0,300,1],[300,600,1]],
    latest:{state:"stale",t:600}});
  assert.equal(stale.peakNote,"10 min covered");
  assert.equal(stale.averageNote,"10 min covered");
  assert.deepEqual(stale.gaps,[{start:600,end:900,label:"No data"}]);
});

test("peak grouping respects the meter's 243 second phase and shared winners", () => {
  const r = read({begin:183,now:843,minutes:11,interval_end:843,
    live:[[183,230,1],[230,260,8],[260,543,2],[543,600,3],[600,843,1]]});
  const points = r.peakRuns[0].points;
  assert.deepEqual(points.map(p=>p.value),[8,3]);
  assert.equal(points[0].hold,true);
  assert.equal(points[0].a,230);
  assert.equal(points[0].b,260);
  assert.equal(r.peak,8);
});

test("any live break splits the curve even within the same interval", () => {
  const r = read({begin:600,minutes:5,live:[[600,610,1],[890,900,2]],averages:[[600,900,5]]});
  assert.equal(r.peakRuns.length,2);
  assert.equal(r.peakNote,"20 s covered");
  assert.equal(r.peak,2);
  assert.equal(r.average,5);
});

test("smoothing preserves highs and zeroes, and never affects statistics", () => {
  const values = [2,2.1,1.9,2,9,2,2,0,1];
  const rows = values.map((v,i)=>[i*300,(i+1)*300,v]);
  const r = read({now:2700,interval_end:2700,minutes:45,latest:{state:"current",t:2700},
    live:rows,averages:rows});
  assert.equal(r.peak,9);
  assert.equal(r.average,22/9);
  for (const run of [r.meanRuns[0],r.peakRuns[0]]) {
    assert.notEqual(run.points[1].fitted,2.1);
    assert.equal(run.points[4].fitted,9);
    assert.equal(run.points[7].fitted,0);
    assert.ok(run.points.every(p=>p.fitted>=0 && p.fitted<=9));
  }
});

test("short history and custom durations are explicit", () => {
  const r = read({begin:600,live:[[600,900,1]],averages:[[600,900,1]]});
  assert.equal(r.peakNote,"5 min covered");
  assert.equal(r.averageNote,"5 min covered");
  assert.equal(windowName(47),"47-minute");
  assert.equal(windowName(360),"6-hour");
  assert.equal(windowName(4320),"3-day");
});

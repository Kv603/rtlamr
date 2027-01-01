// Run with node --test tests/city.test.mjs. No browser or network required.
import test from "node:test";
import assert from "node:assert/strict";
import {cityEnergyLabel, cityFrame, createBuildingPicker, launchSky, millisecondsToHour} from "../web/city.js";
import {headPosition, LANDMARKS, printSections, ridgeProfile} from "../web/skyline.js";

const sample = {
  now:4143+120, interval_end:4143, live:[], averages:[]
};
const close = (actual, expected) => assert.ok(Math.abs(actual-expected) < 1e-9, String(actual));

test("the five-hour readout uses one decimal without rounding the underlying energy", () => {
  assert.equal(cityEnergyLabel(12.456), "12.5 kWh");
  assert.equal(cityEnergyLabel(6), "6.0 kWh");
  assert.equal(cityEnergyLabel(0), "0.0 kWh");
  assert.equal(cityEnergyLabel(null), "— kWh");
});

test("mountain profiles stay continuous across the canvas and clear the readouts", () => {
  for (let position = 0; position < 12; position++) {
    for (let layer = 0; layer < 3; layer++) {
      const points = ridgeProfile(layer, position);
      assert.deepEqual(points, ridgeProfile(layer, position));
      assert.equal(points[0][0], 0);
      assert.equal(points.at(-1)[0], 960);
      points.forEach(([x,y], i) => {
        assert.ok(y > 160 && y < 400);
        if (i) assert.ok(x > points[i-1][0] && Math.abs(y - points[i-1][1]) < 6);
      });
    }
  }
});

test("the energy refresh follows the local hour regardless of launch time or meter phase", () => {
  const delay = (h, m, s, ms) => millisecondsToHour(new Date(2027, 0, 1, h, m, s, ms));
  assert.equal(delay(14, 37, 15, 250), 1364750);
  assert.equal(delay(15, 0, 0, 0), 3600000);
  assert.equal(delay(23, 59, 59, 999), 1);
  assert.equal(delay(0, 0, 8, 100), 3591900);
});

test("each print freezes the previous hour including true zeroes and recovered intervals", () => {
  const assign = createBuildingPicker(() => .2);
  const paint = (wh, averages, end = 4143) => {
    const frame = cityFrame({...sample, interval_end:end, now:end+120, open_kwh:wh/1000, averages});
    assign(frame);
    return frame;
  };
  assert.equal(paint(0, []).reference, null);
  const first = paint(90, [[243,543,50], [543,843,0], [3843,4143,6,"idm"]]);
  assert.equal(first.reference, 3);
  const corrected = paint(105, [[543,843,12], [3843,4143,8]]);
  assert.equal(corrected.reference, 3);
  assert.notEqual(first.maximum, corrected.maximum);
  assert.equal(paint(40, [[4143,4443,4]],4443).reference, 4);
  assert.equal(paint(10, [[4443,4743,0]],4743).reference, 2.5);
  assert.equal(paint(10, [],5043).reference, 2.5);
});

test("measured energy crosses the clock tower base at 100 Wh for a 2.5 kW reference", () => {
  const print = wh => printSections("clockTower", wh/1000*12, 2.5);
  assert.equal(print(99).length, 1);
  const [base, tower] = print(120);
  close(base.top, 1.2);
  close(tower.bottom, base.top);
  close(tower.top, 1.44);
  assert.deepEqual([base.left,base.width,tower.left,tower.width], [0,51,16,20]);
  assert.ok(print(103)[1].width < 51 && print(103)[1].width > 20);
  assert.equal(print(450)[1].width, 20);
  assert.equal(printSections("clockTower", .8, 1).length, 2);
  close(printSections("bradySullivanTower", 1, 2.5)[1].bottom, .8);
  assert.equal(printSections("cityHallPlaza", 4, 2.5).length, 3);
  assert.deepEqual(printSections("wideOffice", 3, 2.5).map(s => s.width), [43,51]);
  assert.equal(printSections(undefined,0)[0].bottom, 0);
});

test("nozzle traces every perimeter, grows 20% up front and clears the canvas", () => {
  for (const design of ["generic", ...Object.keys(LANDMARKS)]) {
    const sections = printSections(design, 3, 2.5);
    for (const roof of sections) {
      const {left, width, depth} = roof;
      const side = Math.hypot(depth, 8);
      const position = d => headPosition(roof, d*Math.PI/(side+width));
      const points = [
        [0, left, 0, 1.2], [width, left+width, 0, 1.2],
        [width+side/2, left+width+depth/2, -4, 1.1],
        [width+side, left+width+depth, -8, 1],
        [2*width+side, left+depth, -8, 1],
        [2*width+1.5*side, left+depth/2, -4, 1.1],
        [2*(side+width), left, 0, 1.2]
      ];
      for (const [distance,x,y,size] of points) {
        const tip = position(distance);
        close(tip.x,x);
        close(tip.y,y);
        close(tip.size,size);
        assert.ok(864+tip.x-31*tip.size >= 960*.86);
        assert.ok(864+tip.x+31*tip.size <= 960);
      }
    }
  }
});

test("held power never adds energy to the open building", () => {
  const data = {...sample, live:[[4143,4263,3,"held"]], open_kwh:0};
  assert.equal(cityFrame(data).kwh, 0);
  assert.equal(cityFrame({...data, open_kwh:null}).kwh, null);
  close(cityFrame({...data, open_kwh:.07}).height, .84);
  assert.equal(cityFrame({...data, open_kwh:.07}, 181).kwh, null);
});

test("twelve lots end on the meter's phase, excluding earlier history", () => {
  const frame = cityFrame({...sample, now:4442.99,
    averages:[[243,543,50],[543,843,4],[3843,4143,2]],
    live:[[243,543,92],[543,549,6],[4143,4203,6]]});
  assert.equal(frame.end, 4143);
  assert.equal(frame.lots.length, 12);
  assert.equal(frame.lots[0].average, 4);
  assert.equal(frame.lots.at(-1).average, 2);
  assert.equal(frame.lots.at(-1).peak, null);
  assert.equal(frame.maximum, 6);
  close(frame.kwh, .10);
});

test("a short report straddling a 243 s offset contributes to both windows", () => {
  const live = [[4113,4173,6]];
  const first = cityFrame({...sample, now:4142.999, interval_end:3843, live});
  const second = cityFrame({...sample, live, averages:[[3843,4143,.6]]});
  close(first.kwh, 6*29.999/3600);
  close(second.kwh, .05);
  assert.equal(second.lots.at(-1).peak, 6);
  const closed = cityFrame({...sample, now:4443, interval_end:4443, live,
    averages:[[3843,4143,.6],[4143,4443,.6]]});
  assert.deepEqual(closed.lots.slice(-2).map(lot => lot.peak), [6,6]);
});

test("a slower print preserves energy and repeated responses do not add floors", () => {
  const live = [[0,180,7.2],[180,240,3],[240,300,3]];
  const draw = now => cityFrame({...sample, now, interval_end:0, live});
  close(draw(180).kwh, .36);
  close(draw(240).kwh, .41);
  assert.equal(draw(240).maximum, 7.2);
  close(draw(240).height, 4.92);
  assert.deepEqual(draw(240), draw(240));
  close(draw(299.999).kwh, .46-3*.001/3600);
  const closed = cityFrame({...sample, now:300, interval_end:300, live, averages:[[0,300,5.52]]});
  assert.equal(closed.lots.at(-1).average, 5.52);
  close(closed.lots.at(-1).average / 12, .46);
  assert.equal(closed.lots.at(-1).peak, 7.2);
  assert.equal(closed.kwh, null);
});

test("zero, missing, recovery and corrections stay distinct, even with partial peaks", () => {
  const data = {...sample, averages:[[2943,3243,0],[3543,3843,4.8,"idm"],[3843,4143,8,"confirmed"]],
    live:[[2943,3243,0],[3243,3300,10],[3843,4143,6],[4143,4203,0]]};
  const before = cityFrame(data);
  assert.equal(before.kwh, 0);
  assert.deepEqual(before.lots.slice(-4), [
    {average:0, peak:0, recovered:false},
    {average:null, peak:null, recovered:false},
    {average:4.8, peak:null, recovered:true},
    {average:8, peak:null, recovered:false}
  ]);
  const after = cityFrame({...data, averages:[...data.averages, [3243,3543,5,"idm"]]});
  assert.deepEqual(after.lots.at(-3), {average:5, peak:10, recovered:true});
  assert.deepEqual(after.lots.slice(-2), before.lots.slice(-2));
  assert.equal(after.maximum, 10);
});

test("advance from server time across late timers and refresh after an outage", () => {
  const averages = Array.from({length:12}, (_, i) => [543+i*300,843+i*300,i+1]);
  const data = {...sample, averages, live:[[4143,4263,6]]};
  assert.equal(cityFrame(data, 179.99).end, 4143);
  assert.equal(cityFrame(data, 180).end, 4443);
  const offline = cityFrame(data, 900);
  assert.equal(offline.end, 5043);
  assert.equal(offline.kwh, null);
  assert.deepEqual(offline.lots.map(lot => lot.average), [4,5,6,7,8,9,10,11,12,null,null,null]);
  assert.ok(cityFrame(data, 7200).lots.every(lot => lot.average === null));
  const fresh = cityFrame({...data, now:5163, interval_end:5043,
    averages:[...averages,[4143,4443,5],[4443,4743,4],[4743,5043,3]]});
  assert.deepEqual(fresh.lots.slice(-3).map(lot => lot.average), [5,4,3]);
});

test("each group of three has one random landmark, drawn from the two oldest after the first pass", () => {
  for (const random of [0, .49, .5, .99]) {
    const assign = createBuildingPicker(() => random);
    const order = [];
    for (let hour = 0; hour < 4; hour++) {
      const frame = {end:4143+hour*3600, height:0, lots:Array.from({length:12}, () => ({average:1}))};
      assign(frame);
      const designs = frame.lots.map(lot => lot.design);
      for (let i = 0; i < 12; i += 3) {
        const group = designs.slice(i, i+3);
        const [design] = group.splice(Math.floor(3*random), 1);
        assert.deepEqual(group, ["generic", "generic"]);
        assert.ok(design && design !== "generic");
        if (order.length < 6) assert.ok(!order.includes(design));
        else assert.equal(design, order.splice(Math.floor(2*random), 1)[0]);
        order.push(design);
      }
    }
    assert.deepEqual(order.sort(), ["bradySullivanPlaza", "bradySullivanTower", "cityHallPlaza",
      "clockTower", "flagTower", "wideOffice"]);
  }
});

test("as the hour rolls forward, every print keeps its design and the unchosen oldest stays eligible", () => {
  // Each pair chooses a position in the group, then a landmark.
  const draws = [.9,0, 0,0, .5,0, 0,0, .9,0, .5,0, 0,.9, .5,0];
  const assign = createBuildingPicker(() => draws.shift());
  const printed = [];
  const averages = [];
  for (let i = 0; i < 24; i++) {
    const end = sample.interval_end + i*300;
    const frame = cityFrame({interval_end:end, now:end+120, live:[[end,end+120,2]], averages});
    assign(frame);
    const history = frame.lots.filter(lot => lot.average > 0).map(lot => lot.design);
    assert.deepEqual(history, printed.slice(-12));
    printed.push(frame.design);
    averages.push([end,end+300,2]);
  }
  const landmarks = printed.filter(design => design !== "generic");
  assert.deepEqual(landmarks.slice(6), [landmarks[1], landmarks[0]]);
  assert.equal(draws.length, 0);
});

test("only new positive buildings take a turn, even across a missing report and late corrections", () => {
  const draws = [0, 0, .99, 0];
  const assign = createBuildingPicker(() => {
    assert.ok(draws.length, "redraw consumed a new choice");
    return draws.shift();
  });
  function show(data) {
    const frame = cityFrame(data);
    assign(frame);
    return frame;
  }
  const start = {...sample, averages:[[3543,3843,0]], live:[[4143,4263,2]]};
  const first = show(start).design;
  assert.ok(first && first !== "generic");
  assert.equal(show(start).design, first);
  assert.equal(show({...start, live:[[4143,4383,5]], now:4383}).design, first);
  const next = {...start, now:4503, interval_end:4443, live:[[4443,4503,4]]};
  assert.equal(show(next).design, "generic");
  const recovered = {...next, averages:[[3843,4143,1,"idm"], [4143,4443,3,"idm"]]};
  const after = show(recovered);
  assert.deepEqual(after.lots.slice(-2).map(lot => lot.design), ["generic", first]);
  assert.equal(after.design, "generic");
  assert.equal(draws.length, 2);
  // The second group puts its landmark last, even as an older gap fills in.
  const more = {...next, averages:[...recovered.averages, [3543,3843,2], [3243,3543,2], [2943,3243,2]]};
  const filled = show(more).lots.slice(-5).map(lot => lot.design);
  assert.deepEqual(filled.slice(0, 2), ["generic", "generic"]);
  assert.ok(filled[2] && filled[2] !== "generic" && filled[2] !== first);
  assert.deepEqual(filled.slice(-2), ["generic", first]);
  assert.equal(draws.length, 0);
});

test("daylight starts at 06:00 local and the moon starts at 18:00", () => {
  const sky = h => launchSky(h, .5);
  assert.deepEqual([5,6,17,18].map(h => sky(h).lunar), [true,false,false,true]);
  for (const start of [6,18]) {
    const arc = Array.from({length:12}, (_, i) => sky((i+start)%24));
    assert.equal(arc[6].y, Math.min(...arc.map(d => d.y)));
    assert.ok(arc.every((d, i) => !i || d.x > arc[i-1].x));
    assert.notEqual(launchSky(start, 0).x, launchSky(start, 1).x);
  }
});

test("even the outermost launch positions clear the readouts", () => {
  for (let hour = 0; hour < 24; hour++) {
    for (const variation of [0,1]) {
      const {x,y} = launchSky(hour, variation);
      // Distance from the disc centre to the near corner or edge of each label.
      assert.ok(Math.hypot(Math.max(0, x-270), y-140) > 109);
      assert.ok(Math.hypot(Math.max(0, 585-x), y-100) > 109);
    }
  }
});

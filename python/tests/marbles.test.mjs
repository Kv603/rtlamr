// Run with node --test tests/marbles.test.mjs. Time in seconds.
import assert from "node:assert/strict";
import test from "node:test";
import * as motion from "../web/marbles.js";
import * as art from "../web/machine.js";

const reading = kw => ({state:"current", kw});
function running(kw) {
  const flow = new motion.MarbleFlow();
  flow.read(reading(kw), 0);
  return flow;
}

test("a slow wheel carries fractional progress between polls", () => {
  const flow = running(.72);
  flow.advance(4.99);
  assert.equal(flow.drops.length, 0);
  flow.read(reading(.72), 5);
  assert.equal(flow.drops.length, 1);
  assert.equal(flow.drops[0].born, 5);
  flow.advance(10);
  assert.equal(flow.position, 2);
  assert.equal(flow.drops.length, 1);
});

test("the first upshift needs over 18 kW and the return needs at most 14.4", () => {
  const flow = running(17);
  for (const [kw, wh] of [[18,1], [19,2], [17,2], [14.401,2], [14.4,1],
    [36,2], [36.1,5], [29,5], [28.8,2], [90,5], [91,10], [72,5]]) {
    flow.read(reading(kw), 0);
    assert.equal(flow.wh, wh, String(kw));
  }
});

test("large jumps cross whole 1, 2, 5 steps in either direction", () => {
  const flow = running(7.2);
  assert.equal(flow.rate, 2);
  flow.read(reading(1800), 0);
  assert.equal(flow.wh, 100);
  assert.equal(flow.rate, 5);
  flow.read(reading(720), 0);
  assert.equal(flow.wh, 50);
  flow.read(reading(7.2), 0);
  assert.equal(flow.wh, 1);
});

test("shifting scale preserves wheel phase and the marbles already falling", () => {
  const flow = running(7.2);
  flow.read(reading(28.8), .75);
  assert.equal(flow.position, 1.5);
  assert.equal(flow.rate, 4);
  flow.advance(1);
  assert.equal(flow.position, 2.5);
  assert.deepEqual(flow.drops.map(d => [d.index,d.born,d.wh]), [[1,.5,1],[2,.875,2]]);
});

test("the right gear turns once per kW per minute across polls, scale changes and stops", () => {
  const flow = running(2.5);
  flow.read(reading(2.5), 12);
  assert.equal(flow.rightTurns, .5);
  flow.read(reading(30), 60);
  assert.equal(flow.rightTurns, 2.5);
  assert.equal(flow.wh, 2);
  flow.read(reading(0), 61);
  assert.equal(flow.rightTurns, 3);
  flow.read(null, 75);
  flow.read(reading(1.5), 130);
  assert.equal(flow.rightTurns, 3);
  flow.advance(140);
  assert.equal(flow.rightTurns, 3.25);
});

test("zero drains the pins, stops the drive and resets the scale", () => {
  const flow = running(36);
  flow.read(reading(0), 1);
  assert.equal(flow.kw, 0);
  assert.equal(flow.wh, 1);
  assert.equal(flow.rate, 0);
  assert.equal(flow.drops.length, 5);
  flow.advance(3);
  assert.ok(flow.drops.length > 0 && flow.drops.length < 5);
  flow.advance(4);
  assert.equal(flow.position, 5);
  assert.deepEqual(flow.drops, []);
});

test("unknown power parks the loaded wheel, reconnect resumes without a burst", () => {
  for (const latest of [null, {state:"stale",kw:19}, {state:"waiting"}, {state:"baseline",kw:null}]) {
    const flow = running(36);
    flow.read(latest, .5);
    assert.equal(flow.kw, null);
    assert.equal(flow.wh, 2);
    assert.equal(flow.rate, 0);
    flow.read(reading(36), 900);
    assert.equal(flow.position, 2.5);
    assert.deepEqual(flow.drops, []);
    flow.advance(900.11);
    assert.equal(flow.drops.length, 1);
    assert.equal(flow.drops[0].born, 900.1);
  }
});

test("a late animation frame reconstructs only drops still on the board", () => {
  const flow = running(18);
  flow.advance(3600);
  assert.equal(flow.position, 18000);
  assert.equal(flow.drops.at(-1).index, 18000);
  assert.equal(flow.drops.length, 13);
  flow.read(reading(18), 3600);
  assert.equal(flow.drops.length, 13);
});

test("each route hits the first pin, bounces and ends between the slot dividers", () => {
  for (let n = 0; n < 20; n++) {
    assert.deepEqual(art.dropPosition(n,.3), [687,81]);
    assert.ok(art.dropPosition(n,.37)[1] < 81);
    const [x,y] = art.dropPosition(n,2.5);
    assert.ok(y > 395 && y < 446);
    assert.ok(x > 453 && x < 921);
    assert.equal((x - 453) % 78, 39);
  }
});

test("five distinct steel pins per board change only the rebound after contact", () => {
  const first = art.createPins(() => 0), last = art.createPins(() => .999);
  for (const pins of [first, last]) {
    const all = pins.flatMap(row => [...row.values()]);
    assert.equal(all.length, 26);
    assert.equal(all.filter(pin => pin.steel).length, 5);
  }
  assert.equal(first[0].get(687).steel, true);
  assert.equal(last[0].get(687).steel, false);
  const steel = art.dropPosition(0, .36, first), brass = art.dropPosition(0, .36, last);
  assert.equal(steel[0], brass[0]);
  assert.ok(steel[1] < brass[1]);
  assert.deepEqual(brass, art.dropPosition(0, .36));
  for (const age of [.3, .5, .6, 2.5]) {
    assert.deepEqual(art.dropPosition(0, age, first), art.dropPosition(0, age, last));
  }
});

test("successive marbles clear each other at five drops per second", () => {
  for (const pins of [undefined, art.createPins(() => .24), art.createPins(() => .55)]) {
    for (let n = 1; n <= 10; n++) {
      for (let frame = 0; frame < 144; frame++) {
        const age = frame / 60;
        const [x,y] = art.dropPosition(n, age+.2, pins);
        const [a,b] = art.dropPosition(n+1, age, pins);
        assert.ok(Math.hypot(x-a,y-b) >= 24, "overlap on route " + n + " at " + age);
      }
    }
  }
});

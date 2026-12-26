// The torn-clothes brush arithmetic without a browser (web/poyi.js; no DOM or WebGL needed for the mask itself).
import assert from "node:assert/strict";
import { PoYiBrush } from "./web/poyi.js";

function fakeGl() {
  return {
    TEXTURE_2D: 1, TEXTURE_MIN_FILTER: 2, TEXTURE_MAG_FILTER: 3, TEXTURE_WRAP_S: 4, TEXTURE_WRAP_T: 5,
    LINEAR: 6, CLAMP_TO_EDGE: 7, TEXTURE0: 0, RGBA: 8, UNSIGNED_BYTE: 9, createTexture: () => ({}),
    bindTexture() {}, texParameteri() {}, texImage2D() {}, activeTexture() {},
  };
}
const b = new PoYiBrush(fakeGl(), { time: 5 });
b.begin(1000, 720);
assert.equal(b.w, 512);
assert.equal(b.h, 369);                       // 512 x 720/1000
assert.equal(b.armed, false);
assert.equal(b.visible, false);

const cy = (720 / 1000) / 2;                 // screen centre, in screen widths from the bottom
b.press(0.5, cy);
b.update(0.1);
const ix = (dx) => Math.round((0.5 + dx) * b.w), iy = (dy = 0) => Math.round((cy + dy) * b.w);
const at = (dx, dy = 0) => b.data[iy(dy) * b.w + ix(dx)];
// the pixel centres are not exactly at the asked offsets; use the one actually stored
const expect = (dx, dy = 0) => {
  const ax = (ix(dx) + 0.5) / b.w - 0.5, ay = (iy(dy) + 0.5) / b.w - cy, d = ax * ax + ay * ay;
  return d <= 0.08 * 0.08 ? d / (0.08 * 0.08) * 0.1 : 0.1;
};
assert.ok(Math.abs(at(0) - expect(0)) < 1e-6 && at(0) < 0.0002);         // the middle adds almost nothing
assert.ok(Math.abs(at(0.04) - expect(0.04)) < 1e-6);   // dist^2 / radius^2
assert.ok(Math.abs(at(-0.04) - expect(-0.04)) < 1e-6);                    // round, both sides
assert.ok(Math.abs(at(0.07) - expect(0.07)) < 1e-6);
assert.ok(Math.abs(at(0.08) - 0.1) < 1e-4);   // the edge (factor 1)
assert.ok(Math.abs(at(0.30) - 0.1) < 1e-4);   // outside
assert.equal(b.armed, false);
for (let i = 0; i < 6; i++) b.update(0.1);
assert.equal(b.armed, true);
assert.equal(b.visible, true);
for (let i = 0; i < 9; i++) b.update(0.1);
assert.ok(Math.abs(at(0.30) - 1) < 1e-6);     // 0.1 outside, ten times: the rest is normal again
assert.ok(at(0) < 0.0002);                    // the circle around the pointer still shows the other picture

// A hold fills at the game's rate: LimitPoYi adds 0.1 twenty times a second; PoYiTime 5 is 2.5 s.
b.release();
for (let i = 0; i < 40; i++) b.update(0.05);
assert.equal(b.complete, false);
b.press(0.5, cy);
let done = false;
let n = 0;
while (!done && n < 60) { done = b.update(0.05); n++; }
assert.equal(done, true);
assert.ok(n >= 49 && n <= 51, String(n));    // 50 steps of 0.05 s; binary rounding may take one more
assert.equal(b.complete, true);
assert.equal(b.active, false);
assert.equal(b.visible, false);

// Releasing the pointer resets the hold and moves the centre away: the next ticks fill the mask everywhere.
b.begin(1000, 720);
b.press(0.5, cy);
for (let i = 0; i < 10; i++) b.update(0.05);
assert.ok(b.acc > 0.9);
b.release();
assert.equal(b.touched, false);
assert.equal(b.center, null);
assert.equal(b.acc, 0);
b.update(0.1);
assert.ok(b.data.every((v) => v > 0.09));

console.log("POYI JS OK");

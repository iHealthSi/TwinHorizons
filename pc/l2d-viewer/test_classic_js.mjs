// Tests of web/classic-model.js on a made-up clip file: node test_classic_js.mjs
import assert from "node:assert/strict";
import { ClassicModel, readClip } from "./web/classic-model.js";

// one mesh with one point; x = 0, 10, 20 canvas pixels in the three frames, 0.3 s
function clip(loops, xs = [0, 10, 20]) {
  const b = new ArrayBuffer(28 + xs.length * 8), d = new DataView(b);
  [0x32504c43, 1, 1, xs.length, loops].forEach((v, i) => d.setInt32(i * 4, v, true));
  d.setFloat32(20, 0.3, true); d.setFloat32(24, 4, true);
  xs.forEach((x, f) => { const at = 28 + f * 8; d.setUint16(at, 0, true); d.setUint16(at + 2, 65535, true); d.setInt16(at + 4, x * 4, true); d.setInt16(at + 6, 30 * 4, true); });
  return b;
}
function model(files) {
  const m = new ClassicModel();
  Object.assign(m, { height: 100, total: 2, meshes: [{ at: 0, uv: new Float32Array(2) }], files: new Map(), loading: false,
    motionMeta: {}, showing: null, cur: { clip: "a", t: 0, from: null, fade: 0, age: 0 } });
  for (const [n, b] of Object.entries(files)) { m.files.set(n, { data: readClip(b), wait: Promise.resolve() }); m.motionMeta[n] = { duration: 0.3 }; }
  m.pose();
  return m;
}
const near = (a, b) => assert.ok(Math.abs(a - b) < 1e-3, a + " is not " + b);

assert.throws(() => readClip(new ArrayBuffer(4)), /not a clip/);
assert.throws(() => readClip(clip(1).slice(0, -2)), /cut short/);

let m = model({ a: clip(1) });
near(m.showing.points[1], 70);                                   // y goes up on the page
m.stepClip("a", 0.05); near(m.showing.points[0], 5);             // between two frames
m.stepClip("a", 0.25); near(m.showing.points[0], 10);            // the last frame leads back to the first
m.stepClip("a", 0.65); near(m.showing.points[0], 5);             // the clip repeats
assert.equal(m.continueLoop("a"), true);

m = model({ a: clip(0) });                                       // a clip whose end is another pose
assert.equal(m.continueLoop("a"), false);
m.stepClip("a", 0.29); near(m.showing.points[0], 20);
m.update(0.02); near(m.showing.points[0], 20);                   // over the end: it fades from there, no jump
m.update(0.15); near(m.showing.points[0], 18);                    // half way back to the clip (now at 16)

m = model({ a: clip(1), b: clip(1, [50, 50, 50]) });
m.play("b", { fadeIn: 0.2 }); m.update(0.1); near(m.showing.points[0], 25);
m.update(0.1); near(m.showing.points[0], 50);
const kept = m.snapshot(); m.update(0.1); m.restore(kept); near(m.showing.points[0], 50);

// a clip that is still on its way: the pose holds, then it starts
let give; m.motions = { c: { file: "c.bin" } }; m.motionMeta.c = { duration: 0.3 };
globalThis.fetch = () => new Promise((r) => { give = () => r({ ok: true, arrayBuffer: async () => clip(1, [80, 80, 80]) }); });
m.play("c"); assert.equal(m.loading, true); m.update(0.1); near(m.showing.points[0], 50);
give(); await m.ready("c"); await Promise.resolve();
assert.equal(m.loading, false); m.update(0); near(m.showing.points[0], 80);
console.log("CLASSIC JS OK");

// Checks of the page's Spine player (web/spine.js) on small hand-made skeletons, with the values the Spine 3.8 JSON
// format defines. Run: node test_spine_js.mjs   (test_spine.py runs it too). Last line: SPINE JS OK.
import { parseAtlas, SkeletonData, Skeleton, Animation, computeWorldVertices } from "./web/spine.js";
import { Batch, evalCurve, evalGradient, ParticleSystem } from "./web/particles.js";
import { evalRigCurve } from "./web/rig-model.js";
import { fitScene, DEFAULT_ASPECT } from "./web/screen.js";

let failed = 0;
const near = (a, b, eps = 1e-3) => Math.abs(a - b) <= eps;
function check(name, ok, info = "") {
  if (!ok) { failed++; console.log("FAIL " + name + " " + info); } else console.log("ok   " + name);
}

const ATLAS = `
page.png
size: 256,128
format: RGBA8888
filter: Linear,Linear
repeat: none
plain
  rotate: false
  xy: 10, 20
  size: 30, 40
  orig: 30, 40
  offset: 0, 0
  index: -1
turned
  rotate: true
  xy: 100, 0
  size: 20, 10
  orig: 24, 12
  offset: 2, 1
  index: -1
`;
const atlas = parseAtlas(ATLAS);
check("atlas page size", atlas.pages.length === 1 && atlas.pages[0].w === 256 && atlas.pages[0].h === 128);
const pl = atlas.regions.plain, tu = atlas.regions.turned;
check("atlas region uv", near(pl.u, 10 / 256) && near(pl.v2, 60 / 128) && near(pl.u2, 40 / 256));
check("atlas rotated region packs height x width", near(tu.u2, (100 + 10) / 256) && near(tu.v2, 20 / 128) && tu.rotate === 90);

function skeleton(json) { return new Skeleton(new SkeletonData(json, atlas)); }

// bones: world transform of a chain (root rotated 90, child 10 along x, rotated 45)
{
  const s = skeleton({ skeleton: { spine: "3.8.86" }, bones: [
    { name: "root", rotation: 90 },
    { name: "a", parent: "root", x: 10, rotation: 45, scaleX: 2 },
    { name: "b", parent: "a", x: 5, transform: "onlyTranslation" },
    { name: "c", parent: "a", x: 5, transform: "noScale" },
  ], slots: [], skins: [] });
  s.updateWorld();
  const a = s.bones[1], b = s.bones[2], c = s.bones[3];
  check("bone world position through a rotated parent", near(a.worldX, 0) && near(a.worldY, 10), [a.worldX, a.worldY]);
  check("bone world rotation adds up", near(Math.atan2(a.c, a.a) * 180 / Math.PI, 135));
  check("bone scale shows in the world matrix", near(Math.hypot(a.a, a.c), 2));
  check("onlyTranslation keeps its own rotation", near(b.a, 1) && near(b.c, 0));
  check("child position uses the parent's scale", near(b.worldX, -10 * Math.SQRT1_2 * 0 + a.a * 5) && near(b.worldY, 10 + a.c * 5));
  check("noScale drops the parent's scale", near(Math.hypot(c.a, c.c), 1) && near(Math.atan2(c.c, c.a) * 180 / Math.PI, 135));
}

// animation: linear, stepped and bezier keys; rotation takes the short way round
{
  const json = { skeleton: { spine: "3.8.86" }, bones: [{ name: "root" }, { name: "a", parent: "root", rotation: 10 }], slots: [], skins: [],
    animations: { go: { bones: { a: {
      rotate: [{ time: 0, angle: 170 }, { time: 1, angle: -170 }],
      translate: [{ time: 0, x: 0, curve: "stepped" }, { time: 1, x: 10 }],
      scale: [{ time: 0, x: 1, curve: 0.25, c2: 0, c3: 0.75, c4: 1 }, { time: 1, x: 3 }],
    } } } } };
  const d = new SkeletonData(json, atlas), s = new Skeleton(d), an = new Animation("go", json.animations.go, d);
  check("animation length is the last key", near(an.duration, 1));
  s.setupPose(); an.apply(s, 0.5, 1);
  const b = s.bones[1];
  check("rotation crosses 180 the short way", near(((b.rotation - 10 + 540) % 360) - 180, -180) || near(((b.rotation - 10 + 540) % 360) - 180, 180), b.rotation);
  check("stepped key holds its value", near(b.x, 0));
  check("symmetric bezier is 0.5 at the middle", near(b.scaleX, 2, 1e-3), b.scaleX);
  s.setupPose(); an.apply(s, 0.25, 1);
  check("bezier eases in", s.bones[1].scaleX < 1 + 2 * 0.25, s.bones[1].scaleX);
  s.setupPose(); an.apply(s, 1, 0.5);
  check("cross-fade blends half way", near(s.bones[1].x, 5));
}

// IK: one bone points at the target; two bones reach a target in range
{
  const s = skeleton({ skeleton: { spine: "3.8.86" }, bones: [
    { name: "root" }, { name: "arm", parent: "root", length: 10 }, { name: "fore", parent: "arm", x: 10, length: 10 },
    { name: "t1", parent: "root", x: 0, y: 30 }, { name: "t2", parent: "root", x: 12, y: 8 },
    { name: "solo", parent: "root", x: 50, length: 5 },
  ], slots: [], skins: [],
  ik: [{ name: "two", bones: ["arm", "fore"], target: "t2" }, { name: "one", bones: ["solo"], target: "t1", order: 1 }] });
  s.updateWorld();
  const fore = s.bones[2], solo = s.bones[5];
  const tipX = fore.worldX + fore.a * 10, tipY = fore.worldY + fore.c * 10;
  check("two-bone IK reaches the target", near(tipX, 12, 1e-2) && near(tipY, 8, 1e-2), [tipX, tipY]);
  const ang = Math.atan2(solo.c, solo.a), want = Math.atan2(30 - 0, 0 - 50);
  check("one-bone IK points at the target", near(ang, want, 1e-4), [ang, want]);
}

// slots: attachment timeline, draw order offsets, weighted mesh vertices, region UVs of a rotated region
{
  const json = { skeleton: { spine: "3.8.86" },
    bones: [{ name: "root" }, { name: "b1", parent: "root", x: 100 }, { name: "b2", parent: "root", y: 100 }],
    slots: [{ name: "s0", bone: "root", attachment: "plain" }, { name: "s1", bone: "root", attachment: "m" }, { name: "s2", bone: "root" }],
    skins: [{ name: "default", attachments: {
      s0: { plain: { width: 30, height: 40 }, turned: { width: 24, height: 12 } },
      s1: { m: { type: "mesh", path: "plain", uvs: [0, 0, 1, 0, 1, 1], triangles: [0, 1, 2], hull: 3,
        // per vertex: bone count, then (bone index, x, y, weight) per bone
        vertices: [1, 1, 1, 2, 1, 1, 2, 0, 0, 1, 2, 1, 0, 0, 0.5, 2, 0, 0, 0.5] } },
    } }],
    animations: { swap: { slots: { s0: { attachment: [{ time: 0.5, name: "turned" }] } },
      drawOrder: [{ time: 0, offsets: [{ slot: "s0", offset: 2 }] }] } } };
  const d = new SkeletonData(json, atlas), s = new Skeleton(d), an = new Animation("swap", json.animations.swap, d);
  s.setupPose(); an.apply(s, 0.6, 1); s.updateWorld();
  check("attachment key switches the attachment", s.slots[0].attachment && s.slots[0].attachment.name === "turned");
  check("draw order offset moves a slot", s.drawOrder.map((x) => x.data.name).join() === "s1,s2,s0", s.drawOrder.map((x) => x.data.name).join());
  const m = s.slots[1].attachment, out = new Float32Array(6);
  computeWorldVertices(s, s.slots[1], m, 0, 6, out, 0, 2);
  check("weighted mesh vertex follows its bone", near(out[0], 101) && near(out[1], 2));
  check("weighted mesh vertex blends two bones", near(out[4], 50) && near(out[5], 50), [out[4], out[5]]);
  const r = s.slots[0].attachment;
  // the original image's top-left corner of a region packed turned lands at the packed rect's bottom-left (u, v2)
  check("rotated region: image top-left at the page's (u, v2)", near(r.uvs[2], tu.u) && near(r.uvs[3], tu.v2));
}

{ // deform keys on a clipping mask move its polygon (eye masks that close for a blink, girl02/2da5001)
  const json = { skeleton: { spine: "3.8.86" }, bones: [{ name: "root" }],
    slots: [{ name: "clip", bone: "root", attachment: "c" }, { name: "s1", bone: "root" }],
    skins: [{ name: "default", attachments: { clip: { c: { type: "clipping", end: "s1", vertexCount: 3, vertices: [0, 0, 10, 0, 0, 10] } } } }],
    animations: { blink: { deform: { default: { clip: { c: [{ time: 0 }, { time: 1, offset: 5, vertices: [-8] }] } } } } } };
  const d = new SkeletonData(json, atlas), s = new Skeleton(d), an = new Animation("blink", json.animations.blink, d);
  s.setupPose(); an.apply(s, 1, 1); s.updateWorld();
  const out = new Float32Array(6);
  computeWorldVertices(s, s.slots[0], s.slots[0].attachment, 0, 6, out, 0, 2);
  check("deform key moves a clipping mask vertex", near(out[5], 2), out[5]);
}

{ // atlas regions packed turned 180 and 270 degrees: a mesh corner lands where the turn puts it
  const at = parseAtlas(`
p.png
size: 100,100
format: RGBA8888
filter: Linear,Linear
repeat: none
r180
  rotate: 180
  xy: 10, 20
  size: 30, 40
  orig: 30, 40
  offset: 0, 0
  index: -1
r270
  rotate: 270
  xy: 50, 50
  size: 30, 40
  orig: 30, 40
  offset: 0, 0
  index: -1
`);
  const mk = (name) => ({ type: "mesh", path: name, uvs: [0, 0, 1, 0, 1, 1], triangles: [0, 1, 2], hull: 3, vertices: [0, 0, 1, 0, 1, 1], width: 30, height: 40 });
  const d = new SkeletonData({ bones: [{ name: "root" }], slots: [{ name: "a", bone: "root", attachment: "m" }, { name: "b", bone: "root", attachment: "m" }],
    skins: [{ name: "default", attachments: { a: { m: mk("r180") }, b: { m: mk("r270") } } }] }, at);
  const s = new Skeleton(d), u1 = s.slots[0].attachment.uvs, u2 = s.slots[1].attachment.uvs;
  // image top-left (0, 0): at 180 the packed rect's bottom-right (40, 60); at 270 the packed rect's top-right (90, 50)
  check("180: image top-left at the page's bottom-right of the rect", near(u1[0], 0.4) && near(u1[1], 0.6), [u1[0], u1[1]]);
  check("270: image top-left at the page's top-right of the rect", near(u2[0], 0.9) && near(u2[1], 0.5), [u2[0], u2[1]]);
  // image top-right (1, 0): at 270 it is the rect's bottom-right (90, 80)
  check("270: image top-right at the rect's bottom-right", near(u2[2], 0.9) && near(u2[3], 0.8), [u2[2], u2[3]]);
}

{ // particles.js: curves, gradients, emission, limit velocity
  check("curve constant", evalCurve({ m: 0, s: 2, n: 5 }, 0.5, 0.3) === 2);
  check("curve random between constants", near(evalCurve({ m: 3, s: 10, n: 2 }, 0, 0.25), 4));
  const lin = { m: 1, s: 2, n: 0, c: [[0, 0, 1, 1], [1, 1, 1, 1]] };
  check("curve hermite with straight slopes is linear", near(evalCurve(lin, 0.3, 0), 0.6), evalCurve(lin, 0.3, 0));
  const g = { m: 1, a: [1, 1, 1, 1], b: [1, 1, 1, 1], g: { c: [[0, 1, 0, 0], [1, 0, 0, 1]], a: [[0, 0], [0.5, 1], [1, 0]], fixed: false } };
  const c = evalGradient(g, 0.25, 0);
  check("gradient colour and alpha keys", near(c[0], 0.75) && near(c[2], 0.25) && near(c[3], 0.5), c);
  const C = (s) => ({ m: 0, s, n: s });
  const def = { name: "t", group: "front", pos: [0, 0, 0], rot: [0, 0, 0, 1], scale: [1, 1, 1], ownScale: [1, 1, 1], scaling: 0,
    duration: 1, loop: true, prewarm: false, speed: 1, init: { life: C(5), speed: C(10), size: C(1), sizeY: C(1), size3D: false,
      rot: C(0), flip: 0, color: { m: 0, a: [1, 1, 1, 1], b: [1, 1, 1, 1] }, gravity: C(0), max: 1000 },
    shape: { on: true, type: 5, angle: 0, radius: 1, thick: 1, arc: 360, length: 0, pos: [0, 0, 0], rot: [0, 0, 0], scale: [0, 0, 0], randDir: 0, sphDir: 0 },
    rate: C(4), bursts: [{ t: 0, n: C(3), cycles: 1, every: 0.01, p: 1 }], render: { mode: 0, tint: [1, 1, 1, 1], blend: "alpha" },
    mods: { limit: { mag: C(2), dampen: 1, sep: false } } };
  const ps = new ParticleSystem(def, 72, null, 1);
  ps.update(1.95);
  check("rate 4/s for 1.95 s plus a burst of 3 each second", ps.parts.length >= 13 && ps.parts.length <= 14, ps.parts.length);
  const sp = Math.hypot(...ps.parts[0].v);
  check("limit velocity with dampen 1 holds the limit", near(sp, 2), sp);
  const z = ps.parts.map((p) => p.p[2]);
  check("box shape emits along +Z", z.every((v) => v > 0));
  // a burst at the loop's end comes with the next loop's first one (Unity 2018.4.36f1: 150 + 150 sparks at once), not at
  // the very start
  const ends = new ParticleSystem({ ...def, rate: C(0), bursts: [{ t: 0, n: C(3), cycles: 1, every: 0.01, p: 1 }, { t: 1, n: C(2), cycles: 1, every: 0.01, p: 1 }] }, 72, null, 1), seen = [];
  for (const dt of [0.5, 0.4, 0.2, 0.8, 0.2]) { ends.update(dt); seen.push(ends.parts.length); }
  check("a burst at the loop's end", seen.join() === "3,3,8,8,13", seen);
  // the start delay moves the whole timeline once: duration 1, bursts of 3 at 0.5, 1.5 and 2.5 s
  const late = new ParticleSystem({ ...def, rate: C(0), delay: C(0.5) }, 72, null, 1), counts = [];
  for (const dt of [0.45, 0.1, 0.9, 0.1, 0.9, 0.1]) { late.update(dt); counts.push(late.parts.length); }
  check("start delay", counts.join() === "0,3,3,6,6,9", counts);
  late.reset();
  late.update(0.45);
  check("start delay after a reset", late.parts.length === 0, late.parts.length);
  late.update(0.1);
  check("age counts from the delayed start", near(late.parts[0].age, 0.05), late.parts[0].age);
  const warm = new ParticleSystem({ ...def, prewarm: true, delay: C(0.5) }, 72, null, 1);
  check("a prewarmed system has no start delay", warm.parts.length > 0 && warm.wait === 0, warm.wait);
  // a loop video: the delay turns round inside the period
  const per = new ParticleSystem({ ...def, init: { ...def.init, life: C(0.2) }, rate: C(0), bursts: [{ t: 0.75, n: C(3), cycles: 1, every: 0.01, p: 1 }], delay: C(0.5) }, 72, null, 1);
  per.setPeriod(10, 10);
  const born = [];
  for (let i = 0; i < 20; i++) { per.update(0.1); if (per.parts.some((p) => p.age <= 0.1001)) born.push(i); }
  check("start delay in a loop video", born.join() === "2,12", born);
}

{ // particles.js: trails. Expected numbers: ParticleSystemRenderer.BakeTrailsMesh in Unity 2018.4.36f1 for one particle
  // that flies along +X at speed 1 (life 2, size 0.4, trail lifetime 0.2, width 1 -> 0, colour white -> orange -> clear)
  const C = (s) => ({ m: 0, s, n: s }), lin = { m: 1, s: 1, n: 1, c: [[0, 1, -1, -1], [1, 0, -1, -1]] }, W = { m: 0, a: [1, 1, 1, 1], b: [1, 1, 1, 1] };
  const trail = { ratio: 1, life: C(0.2), width: lin, sizeW: true, inherit: false, over: W, tex: "t", tint: [1, 1, 1, 1], gain: 2, blend: "add", st: [1, 1, 0, 0],
    color: { ...W, m: 1, g: { c: [[0, 1, 1, 1], [1, 1, 0.5, 0]], a: [[0, 1], [1, 0]], fixed: false } } };
  const base = { name: "r", group: "front", pos: [0, 0, 0], rot: [0, Math.SQRT1_2, 0, Math.SQRT1_2], scale: [1, 1, 1], ownScale: [1, 1, 1], scaling: 1,
    duration: 10, loop: false, prewarm: false, speed: 1, init: { life: C(2), speed: C(1), size: C(0.4), sizeY: C(0.4), size3D: false, rot: C(0), flip: 0,
      color: { m: 0, a: [0.5, 0.25, 1, 0.5], b: [1, 1, 1, 1] }, gravity: C(0), max: 10 },
    shape: { on: false, rot: [0, 0, 0], pos: [0, 0, 0], randDir: 0, sphDir: 0 }, rate: C(0), bursts: [{ t: 0, n: C(1), cycles: 1, every: 0.01, p: 1 }],
    render: { mode: 0, tint: [1, 1, 1, 1], blend: "alpha" }, mods: {}, trail };
  // the ribbon's points, head first: [x, y, half width, u], the light and the image row on the right of the way
  const bake = (def, t) => {
    const ps = new ParticleSystem(def, 1, {}, 1, "trail"), out = { pts: [], n: 0 };
    for (let i = 0; i < Math.round(t * 50); i++) ps.update(0.02);
    ps.draw({ draw: (tex, v, uv, idx, light, dark, blend) => {
      if (tex !== "trail") { check("the particles are drawn before the trails", !out.n); return; }
      Object.assign(out, { n: out.n + 1, light, blend, top: uv[1], tris: idx.length / 3, first: [v[0], v[1]] });
      for (let i = 0; i < v.length; i += 4) out.pts.push([(v[i] + v[i + 2]) / 2, (v[i + 1] + v[i + 3]) / 2, Math.hypot(v[i] - v[i + 2], v[i + 1] - v[i + 3]) / 2, uv[i]]);
    } });
    return out;
  };
  const lin1 = (v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
  for (const [t, head, tail] of [[0.1, 0.1, 0], [0.3, 0.3, 0], [1, 1, 0.6], [1.9, 1.9, 1.5]]) {
    const b = bake(base, t), p = b.pts, z = p[p.length - 1];
    check("trail ends at " + t, near(p[0][0], head) && near(z[0], tail) && near(p[0][3], 0) && near(z[3], 1), [p[0], z]);
    check("trail width and texture at " + t, p.every((q) => near(q[2], 0.2 * (1 - q[3])) && near(q[0], head - (head - tail) * q[3])), p);
    check("trail triangles", b.tris === 2 * (p.length - 1) && b.n === 1 && b.blend === 1, b);
  }
  const b1 = bake(base, 1);
  // engine vertex colour at 1 s: 255, 193, 130, 130
  check("trail colour follows the particle's age", near(b1.light[0], 2) && near(b1.light[1], 2 * lin1(0.75)) && near(b1.light[2], 2 * lin1(0.5)) && near(b1.light[3], 1), b1.light);
  check("the image's top lies right of the way", b1.top === 0 && b1.first[1] < 0, [b1.top, b1.first]);
  const bi = bake({ ...base, trail: { ...trail, inherit: true } }, 1);      // engine: 128, 48, 130, 65
  check("an inherited colour", near(bi.light[0], 2 * lin1(0.5)) && near(bi.light[1], 2 * lin1(0.1875)) && near(bi.light[3], 0.5), bi.light);
  const bs = bake({ ...base, mods: { size: { x: lin, y: lin, sep: false } } }, 1);      // engine: size 0.2 at 1 s
  check("the trail is as wide as the particle is now", near(bs.pts[0][2], 0.1), bs.pts[0]);
  const bk = bake({ ...base, ownScale: [0.1, 0.1, 0.1], scale: [1.2, 1.2, 1.2] }, 1);   // engine: 0.1 .. 0.06, half width 0.02
  check("local scaling", near(bk.pts[0][0], 0.1) && near(bk.pts[0][2], 0.02) && near(bk.pts[bk.pts.length - 1][0], 0.06), bk.pts[0]);
  // slowed down: u and the width go by the length of the way, not by its time
  const bl = bake({ ...base, mods: { limit: { mag: C(0), dampen: 0.1, sep: false } } }, 1), q = bl.pts, all = q[0][0] - q[q.length - 1][0];
  check("a slowed trail goes by length", all < 0.05 && q.every((x) => near(x[3], (q[0][0] - x[0]) / all)), q);
  // one that has not moved, or has no trail in its file, draws none
  check("no trail without a way", bake({ ...base, init: { ...base.init, speed: C(0) } }, 1).n === 0);
  check("no trail module", bake({ ...base, trail: undefined }, 1).n === 0);
}

{ // particles.js: many pieces in few calls, the order kept
  const calls = [], b = new Batch({ drawLit: (tex, d, idx, blend) => calls.push({ tex, blend, d: [...d], idx: [...idx] }) });
  const V4 = [0, 0, 0, 1, 1, 1, 1, 0], U4 = [0, 1, 0, 0, 1, 0, 1, 1], Q = [0, 1, 2, 2, 3, 0];
  b.draw("a", V4, U4, Q, [1, 2, 3, 4], null, 1);
  b.draw("a", V4, U4, Q, [5, 6, 7, 8], null, 1);
  b.draw("b", V4, U4, Q, [1, 1, 1, 1], null, 1);
  b.draw("b", V4, U4, Q, [1, 1, 1, 1], null, 0);
  b.flush();
  b.flush();
  check("one call for each texture and blend mode", calls.map((c) => c.tex + c.blend + ":" + c.idx.length).join() === "a1:12,b1:6,b0:6", calls.length);
  check("each piece keeps its light and its corners", calls[0].idx.slice(6).join() === "4,5,6,6,7,4" && calls[0].d.slice(32, 40).join() === "0,0,0,1,5,6,7,8", calls[0].d);
  for (let i = 0; i < 20000; i++) b.draw("a", V4, U4, Q, [1, 1, 1, 1], null, 1);
  b.flush();
  check("no call over 65535 corners", calls.slice(3).every((c) => c.d.length / 8 <= 65535) && calls.slice(3).reduce((n, c) => n + c.idx.length, 0) === 120000, calls.length);
}

{ // particles.js: the stretched quad. Expected corners: ParticleSystemRenderer.BakeMesh in Unity 2018.4.36f1 for a
  // particle at 0,0 with velocity 2,0, start size 3 (3D: 3 x 1). Rows: size3D, length scale, velocity scale, far end x.
  const C = (s) => ({ m: 0, s, n: s });
  for (const [size3D, len, vel, far] of [[true, 2, 0, -2], [true, 2, 0.5, -3], [true, -2, 0, 2], [true, -2, 0.5, 1],
    [false, 2, 0, -6], [false, 2, 0.5, -7], [false, -2, 0, 6], [false, -2, 0.5, 5]]) {
    const def = { name: "s", group: "front", pos: [0, 0, 0], rot: [0, 0, 0, 1], scale: [1, 1, 1], ownScale: [1, 1, 1], scaling: 0,
      duration: 1, loop: true, prewarm: false, speed: 1, init: { life: C(100), speed: C(0), size: C(3), sizeY: C(1), size3D,
        rot: C(0), flip: 0, color: { m: 0, a: [1, 1, 1, 1], b: [1, 1, 1, 1] }, gravity: C(0), max: 1 },
      shape: { on: false, rot: [0, 0, 0], pos: [0, 0, 0], randDir: 0, sphDir: 0 }, rate: C(0), bursts: [], render: { mode: 1, len, vel, tint: [0.5, 1, 1, 0.75], gain: 2, blend: "alpha" }, mods: {} };
    const ps = new ParticleSystem(def, 72, {}, 1);
    ps.emit();
    ps.parts[0].vis = [2, 0, 0];
    const at = {};
    ps.draw({ draw: (tex, v, uv, idx, light) => {
      // the colour linear, times the shader's gain; nothing is limited before the shader
      check("particle light", [0.428, 2, 2, 1.5].every((x, i) => near(light[i], x)), light); for (let i = 0; i < 4; i++) at[uv[2 * i] + "," + uv[2 * i + 1]] = [v[2 * i], v[2 * i + 1]]; } });
    // image rows: v 0 is the top; u 0 is at the particle, u 1 at the far end; the top lies left of the way there
    const top = far > 0 ? 1.5 : -1.5;
    const want = { "0,0": [0, top], "1,0": [far, top], "1,1": [far, -top], "0,1": [0, -top] };
    check(`stretched quad: 3D ${size3D}, length ${len}, velocity ${vel}`,
      Object.keys(want).every((k) => at[k] && near(at[k][0], want[k][0]) && near(at[k][1], want[k][1])), JSON.stringify(at));
  }
}

{ // particles.js: a billboard with local alignment (Unity: 2) turns with its object, one with view alignment (0) does not
  const C = (s) => ({ m: 0, s, n: s }), h = Math.PI / 4;       // the object is turned 90 degrees about z
  for (const [align, want] of [[0, [-2, -1]], [2, [1, -2]]]) {
    const def = { name: "b", group: "front", pos: [0, 0, 0], rot: [0, 0, Math.sin(h), Math.cos(h)], scale: [1, 1, 1],
      ownScale: [1, 1, 1], scaling: 0, duration: 1, loop: true, prewarm: false, speed: 1, init: { life: C(9), speed: C(0), size: C(4),
        sizeY: C(2), size3D: true, rot: C(0), flip: 0, color: { m: 0, a: [1, 1, 1, 1], b: [1, 1, 1, 1] }, gravity: C(0), max: 1 },
      shape: { on: false, rot: [0, 0, 0], pos: [0, 0, 0], randDir: 0, sphDir: 0 }, rate: C(0), bursts: [],
      render: { mode: 0, align, tint: [1, 1, 1, 1], blend: "alpha" }, mods: {} };
    const ps = new ParticleSystem(def, 72, {}, 1);
    ps.emit();
    ps.draw({ draw: (tex, v) => check("billboard alignment " + align, near(v[0], want[0]) && near(v[1], want[1]), [...v]) });
  }
}

{ // screen.js: a login picture covers the screen, and grows on a screen wider than 16:9 (UI_Login BackgroundAdapter)
  for (const [aspect, wide, w, h] of [[DEFAULT_ASPECT, true, 1901.25, 1425.9375], [16 / 9, true, 1280, 960], [4 / 3, true, 960, 720],
    [DEFAULT_ASPECT, false, 1560, 1170]]) {
    const im = { x: 0, y: 0, w: 1, h: 1, fit: "cover", src: [1920, 1440], ...(wide ? { wide: 16 / 9 } : {}) };
    fitScene({}, aspect, [im]);
    check(`cover at ${aspect.toFixed(3)}, wide ${wide}`, near(im.w, w, 0.01) && near(im.h, h, 0.01), [im.w, im.h]);
  }
}

{ // rig-model.js: Unity streamed curves (cubic per key in the time since the key), constants
  const c = { k: [[-3.4e38, 0, 0, 0, 1], [0, 0, 0, 2, 1], [1, 0, 0, 0, 3]] };
  check("rig curve: key before the start holds its value", near(evalRigCurve(c, -0.5), 1));
  check("rig curve: cubic from the key time", near(evalRigCurve(c, 0.25), 1.5));
  check("rig curve: last key", near(evalRigCurve(c, 1.5), 3));
  check("rig curve: constant", evalRigCurve({ v: 7 }, 3) === 7);
}

console.log(failed ? "SPINE JS FAIL " + failed : "SPINE JS OK");
process.exit(failed ? 1 : 0);

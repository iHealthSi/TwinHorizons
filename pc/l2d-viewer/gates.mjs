// Objective checks of a rendered loop. Reads frames with ffmpeg (rawvideo RGBA) and prints one JSON object.
//
//   node gates.mjs --frames <dir with f_00000.png ..> [--webm file.webm] [--ffmpeg ffmpeg]
//                                   [--seam-max-diff N]
//
// Gates (each PASS or FAIL with numbers):
//   frames      every frame present, one size
//   seam        the extra frame (one loop period after frame 0) equals frame 0: the end joins the start. Exact by
//               default (every RGBA value equal); --seam-max-diff N allows values to differ by up to N
//   margin      the drawing never touches the frame edge (nothing cut off)
//   background  the background is exactly transparent (alpha 0) over a real share of the frame
//   (--opaque: a Spine card or title scene fills the frame; margin and background are then only reported)
//   tearing     INFO only, not a gate: frames with more large detached pieces than the frame with the fewest
//               (alpha > 32). It cannot tell a torn strand from a design part that leaves the body
//   motion      the loop moves (frames differ), so it is not a still
//   webm        (with --webm) VP9 with alpha, decoded by libvpx: same size and frame count; in EVERY decoded frame
//               the share of solid pixels (alpha >= 128) stays within 0.02 of the same PNG frame (the alpha plane
//               is kept to the end) and at least half of the PNG's exactly transparent pixels stay transparent
import { spawn, spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

function arg(n, d) { const i = process.argv.indexOf("--" + n); return i > 0 ? process.argv[i + 1] : d; }
const dir = arg("frames");
const webm = arg("webm", null);
const FF = arg("ffmpeg", "ffmpeg");
const seamMax = Number(arg("seam-max-diff", "0"));
// VP9 alpha is lossy at the edges, mostly near alpha 0: the share of exactly transparent pixels drifts by about
// 11 px / frame height (girl04-8001 at 1600 px: 0.0067; girl01/l2d01 at 128 px: 0.07), so it is no measure. The
// share of solid pixels (alpha >= 128) barely moves (girl01/l2d01 at 128 px: 0.0015, at 256 px: 0.0004;
// girl04-8001 at 1600 px: below 0.00005); a lost alpha plane makes every pixel solid, a drift of the
// whole transparent share (>= 0.2, see the background gate).
const SOLID = 128, SHARE_DRIFT_MAX = 0.02;

const files = fs.readdirSync(dir).filter((f) => /^f_\d{5}\.png$/.test(f)).sort();
const render = JSON.parse(fs.readFileSync(path.join(dir, "render.json"), "utf8"));
const W = render.width, H = render.height, N = render.frames; // files: N+1 (0..N)
const result = { gates: {}, pass: true };
function gate(name, ok, detail) { result.gates[name] = { pass: !!ok, ...detail }; if (!ok) result.pass = false; }
// a measurement that is reported but does not decide pass (export.py prints it as GATE <name> INFO)
function info(name, detail) { result.gates[name] = { pass: true, info: true, ...detail }; }

gate("frames", files.length === N + 1, { expected: N + 1, found: files.length, width: W, height: H });

function readFrames(input, extraIn, onFrame) {
  return new Promise((resolve, reject) => {
    const p = spawn(FF, ["-v", "error", ...extraIn, "-i", input, "-f", "rawvideo", "-pix_fmt", "rgba", "-"]);
    const size = W * H * 4;
    let buf = Buffer.alloc(0), idx = 0, err = "";
    p.stdout.on("data", (d) => {
      buf = buf.length ? Buffer.concat([buf, d]) : d;
      while (buf.length >= size) { onFrame(idx++, buf.subarray(0, size)); buf = buf.subarray(size); }
    });
    p.stderr.on("data", (d) => { err += d; });
    p.on("close", (code) => (code === 0 ? resolve(idx) : reject(new Error("ffmpeg " + code + " " + err))));
  });
}

// connected components on a downsampled mask (step 2): pieces of the drawing, and holes (transparent regions
// not touching the border). minArea in full-resolution pixels.
// the mask is read at half resolution for large frames; small frames keep every pixel, or thin strands that touch
// break apart in the mask (girl12/l2d07 at 256 px)
const S = H >= 1000 ? 2 : 1, w2 = Math.floor(W / S), h2 = Math.floor(H / S);
const minArea = Math.max(40, Math.round(60 * (H / 1600) ** 2));
const lab = new Int32Array(w2 * h2), stack = new Int32Array(w2 * h2);
function components(mask, want) {
  lab.fill(0);
  let n = 0;
  const out = [];
  for (let s = 0; s < mask.length; s++) {
    if (mask[s] !== want || lab[s]) continue;
    n++;
    let sp = 0, area = 0, border = false, x0 = 1e9, y0 = 1e9, x1 = -1, y1 = -1;
    stack[sp++] = s; lab[s] = n;
    while (sp) {
      const q = stack[--sp], x = q % w2, y = (q / w2) | 0;
      area++;
      if (x === 0 || y === 0 || x === w2 - 1 || y === h2 - 1) border = true;
      if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y;
      const nb = [q - 1, q + 1, q - w2, q + w2];
      for (let k = 0; k < 4; k++) {
        const r = nb[k];
        if (r < 0 || r >= mask.length) continue;
        if ((k === 0 && x === 0) || (k === 1 && x === w2 - 1)) continue;
        if (mask[r] === want && !lab[r]) { lab[r] = n; stack[sp++] = r; }
      }
    }
    if (area * S * S >= minArea) out.push({ area: area * S * S, border, box: [x0 * S, y0 * S, (x1 + 1) * S, (y1 + 1) * S] });
  }
  return out;
}

const mask = new Uint8Array(w2 * h2);
let first = null, last = null, prev = null;
let minX = W, minY = H, maxX = -1, maxY = -1, zeroMin = 1, motion = 0, opaqueMax = 0;
const perFrame = [];
const pngSolid = new Float64Array(N), pngZero = new Float64Array(N);
await readFrames(path.join(dir, "f_%05d.png"), ["-start_number", "0", "-framerate", String(render.fps)], (i, px) => {
  if (i === 0) first = Buffer.from(px);
  if (i === N) { last = Buffer.from(px); return; }   // the seam frame is not part of the loop
  let zero = 0, solid = 0;
  for (let y = 0; y < H; y++) {
    for (let x = 0; x < W; x++) {
      const a = px[(y * W + x) * 4 + 3];
      if (!a) { zero++; continue; }
      if (a >= SOLID) solid++;
      if (x < minX) minX = x; if (x > maxX) maxX = x; if (y < minY) minY = y; if (y > maxY) maxY = y;
    }
  }
  zeroMin = Math.min(zeroMin, zero / (W * H));
  pngSolid[i] = solid / (W * H);
  pngZero[i] = zero / (W * H);
  opaqueMax = Math.max(opaqueMax, W * H - zero);
  if (prev) {
    let d = 0;
    for (let k = 3; k < px.length; k += 4 * 7) d += Math.abs(px[k] - prev[k]) + Math.abs(px[k - 1] - prev[k - 1]);
    motion = Math.max(motion, d);
  }
  prev = Buffer.from(px);
  for (let y = 0; y < h2; y++) for (let x = 0; x < w2; x++) mask[y * w2 + x] = px[((y * S) * W + x * S) * 4 + 3] > 32 ? 1 : 0;
  const pieces = components(mask, 1);
  const holes = components(mask, 0).filter((c) => !c.border);
  pieces.sort((a, b) => b.area - a.area);
  perFrame.push({ i, pieces: pieces.length, holes: holes.length, list: pieces.slice(1, 6), holeList: holes.slice(0, 6),
                  areas: pieces.slice(1).map((p) => p.area) });
});

// seam
let maxd = 0, sum = 0, big = 0, differing = 0;
if (first && last) {
  for (let k = 0; k < first.length; k++) {
    const d = Math.abs(first[k] - last[k]);
    if (d > maxd) maxd = d;
    sum += d;
    if (d) differing++;
    if (d > 8) big++;
  }
}
const mean = first && last ? sum / first.length : 255;
gate("seam", first && last && maxd <= seamMax, { maxDiff: maxd, allowedMaxDiff: seamMax, valuesDiffering: differing,
  meanDiff: +mean.toFixed(4), valuesOver8: big });

const mg = Math.min(minX, minY, W - 1 - maxX, H - 1 - maxY);
const OPAQUE = process.argv.includes("--opaque");
(OPAQUE ? info : gate)("margin", ...(OPAQUE ? [] : [maxX >= 0 && mg >= 2]), { minMarginPx: mg, box: [minX, minY, maxX, maxY] });
(OPAQUE ? info : gate)("background", ...(OPAQUE ? [] : [zeroMin >= 0.2]), { minTransparentShare: +zeroMin.toFixed(3) });

// A torn strand of hair is a big piece floating free (the broken earlier render had a 12,400 px islet at 1712 px
// wide, from the scrambled moc3, which unity_l2d.py now unscrambles). Only detached pieces of at least 0.1 % of
// the drawing count; holes are reported. Not a gate: in a sweep of 12 models at 256 px (2026-11-29) every frame it
// flagged showed a design part that leaves the body in some frames only (girl15/l2d27 tail blades, girl07/l2d9101
// floating squares, girl12/l2d07 heart particles, girl06/l2d08 flowers, girl13/l2d14 crystals, girl10/l2d8001
// fish). Pixel connectivity cannot tell those from a tear, so the numbers only point to frames worth a look.
const tearMin = Math.round(0.001 * opaqueMax);
const bigPieces = (f) => f.areas.filter((a) => a >= tearMin).length;
const baseline = Math.min(...perFrame.map(bigPieces));
const torn = perFrame.filter((f) => bigPieces(f) > baseline);
info("tearing", {
  tearMinPx: tearMin, piecesInEveryFrame: baseline, framesWithTornPiece: torn.length,
  firstTorn: torn[0] ? { frame: torn[0].i, pieces: torn[0].list.filter((p) => p.area >= tearMin) } : null,
  smallPiecesMax: Math.max(...perFrame.map((f) => f.pieces)) - 1, holesMin: Math.min(...perFrame.map((f) => f.holes)),
  holesMax: Math.max(...perFrame.map((f) => f.holes)),
});
gate("motion", motion > 0, { maxFrameDelta: motion });

if (webm) {
  const pr = spawnSync(FF.replace(/ffmpeg(\.exe)?$/i, "ffprobe$1"), ["-v", "error", "-select_streams", "v:0", "-count_frames",
    "-show_entries", "stream=codec_name,width,height,nb_read_frames:stream_tags=alpha_mode", "-of", "json", webm], { encoding: "utf8" });
  let st = {};
  try { st = JSON.parse(pr.stdout).streams[0]; } catch (e) { st = { error: pr.stderr }; }
  // Every decoded frame: its solid share against the same PNG frame (webm frame i = f_i: the encoder takes
  // frames 0..N-1). A lost or broken alpha plane on any frame (not only the first) moves the share far off.
  // The background: the decoded frame keeps at least half of the PNG's exactly transparent pixels (lossy edges
  // move about 11 px / height of them, see SOLID above, so an absolute share would fail small exports).
  let decoded = 0, zMin = 1, zRatio = 1, drift = 0, worst = -1;
  await readFrames(webm, ["-c:v", "libvpx-vp9"], (i, px) => {
    decoded++;
    let zero = 0, solid = 0;
    for (let k = 3; k < px.length; k += 4) { const a = px[k]; if (!a) zero++; else if (a >= SOLID) solid++; }
    zMin = Math.min(zMin, zero / (W * H));
    zRatio = Math.min(zRatio, i < N && pngZero[i] > 0 ? zero / (W * H) / pngZero[i] : 0);
    const d = i < N ? Math.abs(solid / (W * H) - pngSolid[i]) : 1;
    if (d > drift) { drift = d; worst = i; }
  }).catch((e) => { st.decodeError = e.message; });
  if (!decoded) zMin = zRatio = 0;
  const tags = Object.fromEntries(Object.entries(st.tags || {}).map(([k, v]) => [k.toLowerCase(), v]));
  const alpha = String(tags.alpha_mode) === "1";
  gate("webm", st.codec_name === "vp9" && alpha && st.width === W && st.height === H && Number(st.nb_read_frames) === N
    && decoded === N && (OPAQUE || zRatio >= 0.5) && drift <= SHARE_DRIFT_MAX,
    { codec: st.codec_name, alphaMode: alpha, width: st.width, height: st.height, frames: Number(st.nb_read_frames),
      decodedFrames: decoded, decodedMinTransparentShare: +zMin.toFixed(3),
      minTransparentKept: +zRatio.toFixed(3), maxSolidShareDrift: +drift.toFixed(4),
      maxSolidShareDriftFrame: worst, allowedSolidShareDrift: SHARE_DRIFT_MAX, ...(st.decodeError ? { decodeError: st.decodeError } : {}) });
}
process.stdout.write(JSON.stringify(result) + "\n");

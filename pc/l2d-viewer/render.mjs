// Renders a Live2D or Spine idle loop to PNG frames with a fixed time step, in headless Microsoft Edge (Playwright).
// Called by export.py; the viewer server must already serve /web, /fw, /core, /shaders and /models.
//
//   node render.mjs --job job.json
//
// job.json: {kind: "live2d"|"spine", key (spine), scene (spine: {background, logo, effects}), url, base, model3, motion, fps, frames, warmup (minimum, s), warmupMaxLoops, maxSeconds, width, height,
//            hide: [ids], autoHide: bool, margin, out, playwright}
// Writes <out>/f_00000.png .. f_<frames>.png (one extra frame for the seam check), <out>/render.json.
// Every number printed comes from the page; nothing is tuned per model.
import { createRequire } from "node:module";
import fs from "node:fs";
import path from "node:path";

const jobFile = process.argv[process.argv.indexOf("--job") + 1];
const job = JSON.parse(fs.readFileSync(jobFile, "utf8"));
const require = createRequire(path.join(job.playwright || "", "/"));
const { chromium } = require("playwright");

function log(s) { process.stdout.write(s + "\n"); }

async function openPage(browser, w, h) {
  const page = await browser.newPage({ viewport: { width: Math.max(64, Math.min(w, 4096)), height: Math.max(64, Math.min(h, 4096)) } });
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => {
    const t = m.text();
    if (m.type() === "error" && !/favicon/.test(t)) errors.push(t);
    // the framework logs its own errors with console.log ("[CSM][E]...", e.g. masks it had to skip)
    else if (/\[CSM\]\[E\]/.test(t) && !errors.includes(t)) errors.push(t);
  });
  page.on("requestfailed", (r) => errors.push("request failed " + r.url()));
  page.on("response", (r) => { if (r.status() >= 400 && !r.url().endsWith("favicon.ico")) errors.push("HTTP " + r.status() + " " + r.url()); });
  await page.goto(job.url + "/web/render.html");
  await page.waitForFunction(() => window.__ready === true, null, { timeout: 30000 });
  const info = job.kind === "spine"
    ? await page.evaluate(([k, w, h, o]) => window.__r.loadSpine(k, w, h, o), [job.key, w, h, job.scene || {}])
    : await page.evaluate(([b, m, w, h]) => window.__r.load(b, m, w, h), [job.base, job.model3, w, h]);
  return { page, info, errors };
}

// Scenery rule (geometric, not by name): a drawable whose rest box reaches more than 3 model-canvas sizes
// from the canvas centre is a card backdrop (the room behind the girl), not part of her.
function sceneryIds(boxes, canvas) {
  const lim = 3 * Math.max(canvas.w, canvas.h);
  return boxes.filter((b) => Math.max(Math.abs(b.x0), Math.abs(b.x1), Math.abs(b.y0), Math.abs(b.y1)) > lim).map((b) => b.id);
}

async function prepare(page, info) {
  const boxes = await page.evaluate(() => { window.__r.step(0, 1); return window.__r.boxes(); });
  const auto = job.autoHide === false ? [] : sceneryIds(boxes, info.canvas);
  const hide = [...new Set([...(job.hide || []), ...auto])];
  const hidden = await page.evaluate((ids) => window.__r.hide(ids), hide);
  if (hidden !== hide.length) throw new Error("hide: " + hidden + " of " + hide.length + " drawable ids found");
  const ok = await page.evaluate(([m, fps]) => window.__r.setClip(m, fps), [job.motion, job.fps]);
  if (!ok) throw new Error("no motion " + job.motion);
  const dt = 1 / job.fps;
  if (job.kind === "spine") {
    // a Spine clip is an exact loop; particles restart every video length, and warm up for whole video lengths
    // longer than their oldest particle lives, so frame 0 is clip time 0 and the state of frame `frames` again
    const warm = info.particles ? (Math.ceil((info.particleWarmup * job.fps) / job.frames) + 1) * job.frames : 0;
    await page.evaluate(([f, n]) => { window.__r.particlePeriod(f); return window.__r.tick(n); }, [job.frames, warm]);
    return { hide, auto, warm };
  }
  await page.evaluate((n) => window.__r.tick(n), Math.round(job.warmup * job.fps));
  return { hide, auto };
}

const browser = await chromium.launch({ channel: job.browser || "msedge", headless: true });
try {
  // ---- pass 1: measure the content box over the whole loop
  const A = await openPage(browser, 64, 64);
  const prepA = await prepare(A.page, A.info);
  const dt = 1 / job.fps;
  // Physics settles into an exact cycle of p clip loops, but late and not always on p = 1. Measured 2026-11-29
  // (first loop k whose parameters equal those p loops earlier, bit for bit): girl02/l2d17 p 1 at k 15,
  // girl08/l2d21 p 2 at 27, girl13/l2d14 p 2 at 49, girl12/l2d07 p 8 at 51, girl06/l2d08 p 14 at 64. So the
  // warm-up goes on loop by loop until the state repeats (cap job.warmupMaxLoops), pass B warms up as long, and the
  // video holds a whole number of cycles, so its last frame meets its first. 0 = no repeat within the cap.
  const MAX_P = 16;
  const search = job.kind === "spine" ? { loops: 0, period: 1 } : await A.page.evaluate(([maxLoops, maxP]) => {
    const N = window.__r.N, snap = () => Array.from(window.__model.core.parameters.values);
    const hist = [snap()];
    for (let k = 1; k <= maxLoops; k++) {
      window.__r.tick(N);
      const s = snap();
      for (let p = 1; p <= Math.min(maxP, k); p++) {
        const o = hist[k - p];
        if (s.every((v, i) => v === o[i])) return { loops: k, period: p };
      }
      hist.push(s);
    }
    return { loops: maxLoops, period: 0 };
  }, [job.warmupMaxLoops || 256, MAX_P]);
  const physicsPeriod = search.period, settleLoops = search.loops;
  const loopSteps = await A.page.evaluate(() => window.__r.N);
  // whole cycles: round the requested loop count up; when that passes --max-seconds, down. When not even one cycle
  // fits in --max-seconds, the requested length stays and the seam gate fails (the PERIOD line says so)
  let frames = job.frames;
  if (physicsPeriod > 1 && (frames / loopSteps) % physicsPeriod) {
    const cycle = physicsPeriod * loopSteps;
    const up = Math.ceil(frames / cycle) * cycle, down = Math.floor(frames / cycle) * cycle;
    if (!job.maxSeconds || up / job.fps <= job.maxSeconds) frames = up;
    else if (down > 0) frames = down;
  }
  log("PERIOD physics repeats every " + (physicsPeriod || "?") + " clip loop(s) after " + settleLoops +
      " warm-up loop(s); " + frames / loopSteps + " loops, " + frames + " frames" +
      (physicsPeriod > 1 && (frames / loopSteps) % physicsPeriod ? " (a whole cycle is over --max-seconds: the seam will not be exact)" : ""));
  const box = await A.page.evaluate(([dt, n]) => {
    let b = { x0: Infinity, y0: Infinity, x1: -Infinity, y1: -Infinity };
    for (let i = 0; i <= n; i++) {
      window.__r.tick(1);
      const c = window.__r.bounds();
      b = { x0: Math.min(b.x0, c.x0), y0: Math.min(b.y0, c.y0), x1: Math.max(b.x1, c.x1), y1: Math.max(b.y1, c.y1) };
    }
    return b;
  }, [dt, frames]);
  if (A.errors.length) throw new Error("page errors: " + A.errors.join(" | "));
  await A.page.close();

  // view rect: content + margin, refit to the output aspect (centred), so nothing is cut or stretched
  const cw = box.x1 - box.x0, ch = box.y1 - box.y0;
  const m = job.margin * Math.max(cw, ch);
  let H = job.height, W = job.width;
  if (!W) W = Math.round((H * (cw + 2 * m)) / (ch + 2 * m) / 2) * 2;
  let vw = cw + 2 * m, vh = ch + 2 * m;
  if (vw / vh > W / H) vh = (vw * H) / W; else vw = (vh * W) / H;
  const cx = (box.x0 + box.x1) / 2, cy = (box.y0 + box.y1) / 2;
  const view = { x0: cx - vw / 2, x1: cx + vw / 2, y0: cy - vh / 2, y1: cy + vh / 2 };
  log("MEASURE content " + JSON.stringify(box) + " -> " + W + "x" + H + " view " + JSON.stringify(view));
  log("HIDE " + prepA.hide.length + " drawables" + (prepA.auto.length ? " (scenery rule: " + prepA.auto.join(",") + ")" : ""));

  // ---- pass 2: render frames at the final size (same warm-up, same steps: deterministic)
  const B = await openPage(browser, W, H);
  await prepare(B.page, B.info);
  await B.page.evaluate((n) => window.__r.tick(n), settleLoops * loopSteps);   // same warm-up as pass A
  fs.mkdirSync(job.out, { recursive: true });
  // shaders load asynchronously: draw until a frame has pixels (state does not advance while waiting)
  for (let i = 0; i < 100; i++) {
    const n = await B.page.evaluate((v) => { window.__r.draw(v); return window.__r.alphaCount(); }, view);
    if (n > 0) break;
    await new Promise((r) => setTimeout(r, 50));
  }
  const t0 = Date.now();
  for (let f = 0; f <= frames; f++) {
    const png = await B.page.evaluate(([dt, v]) => { window.__r.tick(1); window.__r.draw(v); return window.__r.png(); }, [dt, view]);
    fs.writeFileSync(path.join(job.out, "f_" + String(f).padStart(5, "0") + ".png"), Buffer.from(png.split(",")[1], "base64"));
    if (f % 60 === 0) log("FRAME " + f + "/" + frames);
  }
  if (B.errors.length) throw new Error("page errors: " + B.errors.join(" | "));
  const info = { width: W, height: H, fps: job.fps, frames, physicsPeriod, loopSteps, settleLoops,
                 warmup: job.kind === "spine" ? (prepA.warm || 0) / job.fps : job.warmup + settleLoops * loopSteps / job.fps, motion: job.motion,
                 view, content: box, hidden: prepA.hide, sceneryRule: prepA.auto, params: B.info.params,
                 drawables: B.info.drawables, repairs: B.info.repairs, seconds: (Date.now() - t0) / 1000 };
  fs.writeFileSync(path.join(job.out, "render.json"), JSON.stringify(info, null, 1));
  log("RENDER OK " + (frames + 1) + " frames " + W + "x" + H + " in " + info.seconds.toFixed(1) + " s");
} catch (e) {
  log("RENDER FAIL " + e.message);
  process.exitCode = 1;
} finally {
  await browser.close();
}

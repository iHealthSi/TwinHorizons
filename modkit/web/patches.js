"use strict";
// patches.js — the two viewer texture corrections for base bodies (girlNN_l2d00):
//   * skin tone: move the base's skin-hue texels onto the median skin of her outfits (base_models.py, skin tone)
//   * blush: copy the outfits' pixels of the base's unfinished Multiply (blush/shading) layers (base_models.py, blush)
// patchControls(m, name, again) returns a DOM element (or null for a non-base body) for app.js to wire into the
// tools column; it reuses app.js globals el, call, url, safe, say, mod and the models list. Everything else here is
// pure (no DOM, no fetch) so node can require this file and test the helpers. Ported from base_models.py with
// canvas pixels and plain math; where PIL rounds half to even, Math.round (half away from zero) differs by at most
// one unit on exact halves — no threshold here sits on one. sRGB<->Lab uses the ICC sRGB matrix with D50 adapted
// Lab, quantised to the same 8-bit bands PIL's LAB image stores (L*255/100, a/b + 128).
const patchLib = (() => {

  // ---- constants (base_models.py) ----
  const SKIN_DE = 8.0, SKIN_HUE = [8, 40], SKIN_SAT = [0.08, 0.65], SKIN_VAL = 0.35;
  const SKIN_SD_FLOOR = [12.0, 4.0, 4.0], SKIN_K = [0.85, 1.2];
  const UV_TOL = 1e-3, BLUSH_DIFF = 20.0, BLUSH_AGREE = 10.0, BLUSH_MIN_MODELS = 2, MASK_GROW = 2;
  // band bounds the way Python's int() truncates them
  const HUE_LO = Math.trunc(SKIN_HUE[0] / 360 * 255), HUE_HI = Math.trunc(SKIN_HUE[1] / 360 * 255);
  const SAT_LO = Math.trunc(SKIN_SAT[0] * 255), SAT_HI = Math.trunc(SKIN_SAT[1] * 255);
  const VAL_LO = Math.trunc(SKIN_VAL * 255);

  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  const round2 = v => Math.round(v * 100) / 100, round1 = v => Math.round(v * 10) / 10;
  const median = vals => { const v = [...vals].sort((a, b) => a - b); return v.length % 2 ? v[(v.length - 1) / 2] : (v[v.length / 2 - 1] + v[v.length / 2]) / 2; };
  const cie76 = (a, b) => Math.sqrt(a.reduce((s, v, i) => s + (v - b[i]) ** 2, 0));

  // ---- sRGB <-> Lab (8-bit bands as PIL stores them) ----
  const EPS = 216 / 24389, KAPPA = 24389 / 27;
  const M_SRGB_D50 = [0.4360747, 0.3850649, 0.1430804, 0.2225045, 0.7168786, 0.0606169, 0.0139322, 0.0971045, 0.7141733];
  const D50 = [0.96422, 1.0, 0.82521];
  const mul3 = (m, v) => [0, 1, 2].map(r => m[r * 3] * v[0] + m[r * 3 + 1] * v[1] + m[r * 3 + 2] * v[2]);
  const inv3 = m => {
    const d = m[0] * (m[4] * m[8] - m[5] * m[7]) - m[1] * (m[3] * m[8] - m[5] * m[6]) + m[2] * (m[3] * m[7] - m[4] * m[6]);
    return [
      (m[4] * m[8] - m[5] * m[7]) / d, (m[2] * m[7] - m[1] * m[8]) / d, (m[1] * m[5] - m[2] * m[4]) / d,
      (m[5] * m[6] - m[3] * m[8]) / d, (m[0] * m[8] - m[2] * m[6]) / d, (m[2] * m[3] - m[0] * m[5]) / d,
      (m[3] * m[7] - m[4] * m[6]) / d, (m[1] * m[6] - m[0] * m[7]) / d, (m[0] * m[4] - m[1] * m[3]) / d];
  };
  const M_INV = inv3(M_SRGB_D50);
  const fLab = t => t > EPS ? Math.cbrt(t) : (KAPPA * t + 16) / 116;
  const fInv = t => { const t3 = t * t * t; return t3 > EPS ? t3 : (116 * t - 16) / KAPPA; };
  const encode = c => (c <= 0.0031308 ? c * 12.92 : 1.055 * Math.pow(Math.max(c, 0), 1 / 2.4) - 0.055) * 255;

  function srgbToLabBytes(r, g, b) {
    const lin = v => { v /= 255; return v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
    const xyz = mul3(M_SRGB_D50, [lin(r), lin(g), lin(b)]);
    const fx = fLab(xyz[0] / D50[0]), fy = fLab(xyz[1] / D50[1]), fz = fLab(xyz[2] / D50[2]);
    return [clamp(Math.round((116 * fy - 16) * 255 / 100), 0, 255),
      clamp(Math.round(500 * (fx - fy)) + 128, 0, 255), clamp(Math.round(200 * (fy - fz)) + 128, 0, 255)];
  }

  function labBytesToRgb(L, a, b) {   // a, b are 8-bit bands with 128 = 0 (PIL's _signed)
    const lf = L * 100 / 255, fy = (lf + 16) / 116, af = a - 128, bf = b - 128;
    const xyz = mul3(M_INV, [D50[0] * fInv(fy + af / 500), D50[1] * fInv(fy), D50[2] * fInv(fy - bf / 200)]);
    return xyz.map(v => clamp(Math.round(encode(v)), 0, 255));
  }

  // ---- skin mask (skin_mask): opaque texel with a skin hue, saturation and value ----
  function skinMaskByte(r, g, b, a) {
    const mx = Math.max(r, g, b), mn = Math.min(r, g, b), d = mx - mn;
    let hd = 0;
    if (d) hd = mx === r ? 60 * (((g - b) / d + 6) % 6) : mx === g ? 60 * ((b - r) / d + 2) : 60 * ((r - g) / d + 4);
    const hb = Math.round(hd * 255 / 360), sb = mx === 0 ? 0 : Math.round(d * 255 / mx);
    return hb >= HUE_LO && hb <= HUE_HI && sb >= SAT_LO && sb <= SAT_HI && mx >= VAL_LO && a >= 251 ? 255 : 0;
  }

  // ---- skin stats (skin_stats): mean and spread of the quantised Lab bands of the masked texels ----
  const newSkinAcc = () => ({ sum: [0, 0, 0], sq: [0, 0, 0], n: 0 });
  function accumulateSkin(acc, px) {
    const { width: w, height: h, data } = px;
    for (let i = 0; i < w * h; i++) {
      const o = i * 4;
      if (!skinMaskByte(data[o], data[o + 1], data[o + 2], data[o + 3])) continue;
      const lab = srgbToLabBytes(data[o], data[o + 1], data[o + 2]);
      for (let c = 0; c < 3; c++) {
        const v = c === 0 ? lab[c] * 100 / 255 : lab[c] - 128;
        acc.sum[c] += v; acc.sq[c] += v * v;
      }
      acc.n++;
    }
    return acc;
  }
  function finishSkin(acc) {
    if (!acc.n) return null;
    const mean = [], spread = [];
    for (let c = 0; c < 3; c++) {
      const mu = acc.sum[c] / acc.n;
      mean.push(round2(mu));
      spread.push(round2(Math.max(1e-3, Math.sqrt(Math.max(0, acc.sq[c] / acc.n - mu * mu)))));
    }
    return { mean, spread, texels: acc.n };
  }
  const skinStatsOf = images => finishSkin(images.reduce((a, im) => accumulateSkin(a, im), newSkinAcc()));

  // ---- outfit skin (outfit_skin): per channel the median of the outfits' means and spreads ----
  function outfitSkin(rows) {
    const st = rows.filter(r => r.stats);
    if (!st.length) return null;
    return {
      mean: [0, 1, 2].map(i => round2(median(st.map(r => r.stats.mean[i])))),
      spread: [0, 1, 2].map(i => round2(median(st.map(r => r.stats.spread[i])))),
      outfits: Object.fromEntries(st.map(r => [r.model, r.stats.mean]))
    };
  }

  // ---- recolour (recolour + skin_weight) ----
  function recolourLuts(src, dst) {
    return [0, 1, 2].map(i => {
      const k = clamp((dst.spread[i] || 0) / (src.spread[i] || 1e-9), SKIN_K[0], SKIN_K[1]);  // 0-spread: Python would raise, here k falls to 0.85
      const lut = new Uint8Array(256);
      for (let x = 0; x < 256; x++) {
        const v = i === 0 ? x * 100 / 255 : x - 128;
        const w = (v - src.mean[i]) * k + dst.mean[i];
        lut[x] = i === 0 ? clamp(Math.round(w * 255 / 100), 0, 255) : clamp(Math.round(w) + 128, 0, 255);
      }
      return lut;
    });
  }
  // skin_weight: each Lab term 0..85 = (d/spread)^2 capped at 9 spreads, summed (ImageChops.add saturates at 255)
  function weightTermLuts(src) {
    return [0, 1, 2].map(i => {
      const s = Math.max(src.spread[i], SKIN_SD_FLOOR[i]), mu = src.mean[i];
      const lut = new Uint8Array(256);
      for (let x = 0; x < 256; x++) {
        const v = i === 0 ? x * 100 / 255 : x - 128;
        lut[x] = Math.round(Math.min(((v - mu) / s) ** 2, 9.0) / 9 * 85);
      }
      return lut;
    });
  }
  const WEIGHT_OUT = (() => {
    const lut = new Uint8Array(256);
    for (let x = 0; x < 256; x++) {
      const d2 = x / 85 * 9;
      lut[x] = Math.round(255 * (d2 <= 1 ? 1.0 : Math.max(0.0, 1 - (d2 - 1) / 8)));
    }
    return lut;
  })();

  // pixels: {width, height, data (RGBA)}; returns a new buffer, alpha unchanged, blended by skin_weight(img, src)
  function recolourPixels(pixels, src, dst) {
    const { width: w, height: h, data } = pixels;
    const out = new Uint8ClampedArray(data.length), rl = recolourLuts(src, dst), wl = weightTermLuts(src);
    for (let i = 0; i < w * h; i++) {
      const o = i * 4;
      const lab = [srgbToLabBytes(data[o], data[o + 1], data[o + 2])];
      let total = 0;
      for (let c = 0; c < 3; c++) total = Math.min(255, total + wl[c][lab[0][c]]);
      const wt = WEIGHT_OUT[total];
      if (wt === 0) { out[o] = data[o]; out[o + 1] = data[o + 1]; out[o + 2] = data[o + 2]; out[o + 3] = data[o + 3]; continue; }
      const rgb = labBytesToRgb(rl[0][lab[0][0]], rl[1][lab[0][1]], rl[2][lab[0][2]]);
      for (let c = 0; c < 3; c++) out[o + c] = Math.round((rgb[c] * wt + data[o + c] * (255 - wt)) / 255);
      out[o + 3] = data[o + 3];
    }
    return { width: w, height: h, data: out };
  }
  const samePixels = (a, b) => a.length === b.length && a.every((v, i) => v === b[i]);

  // ---- blush geometry ----
  // moc3 blend mode int for Multiply; the C# side sends (int)DrawableBlendModes, accept the name too
  const isMultiply = mesh => mesh.blend === 2 || /^(multiply|multiplicative)$/i.test(String(mesh.blend));

  function uvBox(mesh) {
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (let i = 0; i + 1 < mesh.uv.length; i += 2) {
      x0 = Math.min(x0, mesh.uv[i]); x1 = Math.max(x1, mesh.uv[i]);
      y0 = Math.min(y0, mesh.uv[i + 1]); y1 = Math.max(y1, mesh.uv[i + 1]);
    }
    return Number.isFinite(x0) ? [x0, y0, x1, y1] : null;
  }
  const boxesClose = (a, b, tol) => a && b && a.every((v, i) => Math.abs(v - b[i]) <= tol);

  // mesh_mask: triangles rasterised at the texture size (uv * size), then MaxFilter(2*grow+1)
  function rasterTriangles(uv, index, w, h) {
    const mask = new Uint8Array(w * h);
    for (let t = 0; t + 2 < index.length; t += 3) {
      const p = [];
      for (let k = 0; k < 3; k++) { const vi = index[t + k]; p.push([uv[2 * vi] * w, uv[2 * vi + 1] * h]); }
      const ys = p.map(q => q[1]);
      for (let y = Math.max(0, Math.floor(Math.min(...ys))); y <= Math.min(h - 1, Math.ceil(Math.max(...ys))); y++) {
        const yc = y + 0.5, xs = [];
        for (let e = 0; e < 3; e++) {
          const [ax, ay] = p[e], [bx, by] = p[(e + 1) % 3];
          if ((ay <= yc && by > yc) || (by <= yc && ay > yc)) xs.push(ax + (yc - ay) * (bx - ax) / (by - ay));
        }
        if (xs.length < 2) continue;
        xs.sort((a, b) => a - b);
        for (let i = 0; i + 1 < xs.length; i += 2) {
          for (let x = Math.max(0, Math.ceil(xs[i] - 0.5)); x <= Math.min(w - 1, Math.floor(xs[i + 1] - 0.5)); x++) mask[y * w + x] = 255;
        }
      }
    }
    return mask;
  }
  function dilateMask(mask, w, h, grow) {
    if (!grow) return mask;
    const r = grow, tmp = new Uint8Array(w * h), out = new Uint8Array(w * h);
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
      let v = 0;
      for (let dx = -r; dx <= r && !v; dx++) { const xx = x + dx; if (xx >= 0 && xx < w && mask[y * w + xx]) v = 255; }
      tmp[y * w + x] = v;
    }
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
      let v = 0;
      for (let dy = -r; dy <= r && !v; dy++) { const yy = y + dy; if (yy >= 0 && yy < h && tmp[yy * w + x]) v = 255; }
      out[y * w + x] = v;
    }
    return out;
  }
  const maskBbox = (mask, w, h) => {  // PIL getbbox: (left, upper, right, lower), right/lower exclusive
    let x0 = w, y0 = h, x1 = -1, y1 = -1;
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) if (mask[y * w + x]) {
      if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y;
    }
    return x1 < 0 ? null : [x0, y0, x1 + 1, y1 + 1];
  };
  const cropPixels = (px, [x0, y0, x1, y1]) => {
    const data = new Uint8ClampedArray((x1 - x0) * (y1 - y0) * 4);
    for (let y = 0; y < y1 - y0; y++) data.set(px.data.subarray(((y0 + y) * px.width + x0) * 4, ((y0 + y) * px.width + x1) * 4), y * (x1 - x0) * 4);
    return { width: x1 - x0, height: y1 - y0, data };
  };
  const cropMask = (mask, [x0, y0, x1, y1], sourceWidth) => {
    const data = new Uint8Array((x1 - x0) * (y1 - y0));
    for (let y = 0; y < y1 - y0; y++) data.set(mask.subarray((y0 + y) * sourceWidth + x0, (y0 + y) * sourceWidth + x1), y * (x1 - x0));
    return data;
  };

  // layer_diff: mean over the mask of the largest premultiplied RGBA channel difference (per-channel means, then max)
  const premul = (c, a) => Math.round(c * a / 255);
  function layerDiff(a, b, mask) {
    const sums = [0, 0, 0, 0];
    let n = 0;
    for (let i = 0; i < mask.length; i++) {
      if (!mask[i]) continue;
      const o = i * 4;
      for (let c = 0; c < 3; c++) sums[c] += Math.abs(premul(a.data[o + c], a.data[o + 3]) - premul(b.data[o + c], b.data[o + 3]));
      sums[3] += Math.abs(a.data[o + 3] - b.data[o + 3]);
      n++;
    }
    if (!n) return 0;
    return Math.max(...sums.map(s => s / n));
  }

  // medoid: the donor closest to the others; ties by name (Python's min over (sum, name))
  function medoidDonor(pair) {
    let best = null, bestSum = Infinity;
    for (const [name, ds] of Object.entries(pair)) {
      const s = ds.reduce((a, b) => a + b, 0);
      if (s < bestSum || (s === bestSum && name < best)) { best = name; bestSum = s; }
    }
    return best;
  }

  // ---- the viewer buttons ----
  let patchSerial = 0;

  function patchControls(m, name, again) {
    const seq = ++patchSerial;  // any newer open or patch run makes this one stale
    if (!name.endsWith("_l2d00")) return null;
    const root = el("div", { className: "row" });
    const current = () => seq === patchSerial && root.isConnected;
    const outfits = () => {
      const me = typeof models !== "undefined" && models.find(x => x.name === name);
      const girl = me ? me.girl : name.slice(0, name.indexOf("_l2d"));
      return (typeof models !== "undefined" ? models : []).filter(x => x.name !== name && x.girl === girl);
    };

    async function texturePixels(file, modelName, modName) {
      const buf = await call(url("models/texture", { name: modelName, mod: modName, file, now: Date.now() }), undefined, "bytes");
      const blob = new Blob([buf], { type: "image/png" });
      const img = await new Promise((ok, no) => {
        const i = new Image(), u = URL.createObjectURL(blob);
        i.onload = () => { URL.revokeObjectURL(u); ok(i); };
        i.onerror = () => { URL.revokeObjectURL(u); no(new Error("The picture " + file + " cannot be decoded.")); };
        i.src = u;
      });
      const c = document.createElement("canvas");
      c.width = img.naturalWidth; c.height = img.naturalHeight;
      const g = c.getContext("2d", { willReadFrequently: true });
      g.drawImage(img, 0, 0);
      const d = g.getImageData(0, 0, c.width, c.height);
      return { width: d.width, height: d.height, data: d.data, canvas: c, ctx: g };
    }
    const pngBlob = px => new Promise((ok, no) => {
      const c = document.createElement("canvas");
      c.width = px.width; c.height = px.height;
      const g = c.getContext("2d");
      g.putImageData(new ImageData(px.data, px.width, px.height), 0, 0);
      c.toBlob(b => b ? ok(b) : no(new Error("The picture cannot be encoded.")), "image/png");
    });
    const setBusy = on => { for (const b of root.querySelectorAll("button")) b.disabled = on || !mod(); };
    const withBusy = f => async () => {
      setBusy(true);
      try { await f(); } finally { if (current()) setBusy(false); }
    };

    // --- skin tone ---
    const runSkin = safe(withBusy(async () => {
      const target = mod();
      say("Measuring the skin of the base body and her outfits ...");
      const notes = [];
      if (!m.textures.length) { say("The model has no pictures.", true); return; }
      const acc = newSkinAcc();
      for (const t of m.textures) {           // stream: measure, then drop each base picture
        if (!current()) return;
        accumulateSkin(acc, await texturePixels(t.file, name, target));
      }
      const src = finishSkin(acc);
      if (!src) { say("The base body has no skin-hue texels to measure.", true); return; }
      const rows = [];
      for (const o of outfits()) {
        if (!current()) return;
        try {
          const om = await call(url("models/open", { name: o.name, mod: "" }));   // original donors
          const a2 = newSkinAcc();
          for (const t of om.textures) {
            if (!current()) return;
            accumulateSkin(a2, await texturePixels(t.file, o.name, ""));
          }
          const st = finishSkin(a2);
          if (st) rows.push({ model: o.name, stats: st });
        } catch (e) { notes.push(o.name + ": " + e.message); }
      }
      const dst = outfitSkin(rows);
      if (!dst) { say("No outfit of hers has skin-hue texels to measure, so there is no outfit skin to copy.", true); return; }
      const de = round1(cie76(src.mean, dst.mean));
      if (de <= SKIN_DE) { say(`Her outfits' skin is already close to the base body's (difference ${de}).`); return; }
      if (!confirm(`The base body's skin differs from her outfits' (CIE76 ${de}). Write recoloured copies of its ${m.textures.length} picture(s) into the mod "${target}"? The game's files stay as they are.`)) { say(""); return; }
      let done = 0;
      const warnings = [];
      for (const t of m.textures) {
        if (!current()) return;
        const before = await texturePixels(t.file, name, target);
        const after = recolourPixels(before, src, dst);
        if (samePixels(before.data, after.data)) continue;
        const blob = await pngBlob(after);
        if (!current()) return;               // no stale writes: re-check right before each POST
        const r = await call(url("models/texture", { name, mod: target, file: t.file }), blob);
        if (r.warning) warnings.push(r.warning);
        done++;
      }
      if (!current()) return;
      await again();
      say(`Skin tone: ${done} picture(s) recoloured into "${target}" (outfit skin ${dst.mean.join("/")} vs base ${src.mean.join("/")}).`
        + (notes.length ? ` Skipped: ${notes.join("; ")}.` : "") + (warnings.length ? ` ${warnings.join(" ")}` : ""), warnings.length > 0);
    }));

    // --- blush ---
    const runBlush = safe(withBusy(async () => {
      const target = mod();
      say("Looking for the base body's unfinished blush layers ...");
      const notes = [];
      if (!m.textures.length) { say("The model has no pictures.", true); return; }
      const basePx = [];
      for (const t of m.textures) {
        if (!current()) return;
        basePx.push(await texturePixels(t.file, name, target));
      }
      const entries = [];
      for (const mesh of m.meshes) {
        if (!isMultiply(mesh) || mesh.texture >= basePx.length) continue;
        const px = basePx[mesh.texture], uvb = uvBox(mesh);
        if (!uvb) continue;
        const mask = dilateMask(rasterTriangles(mesh.uv, mesh.index, px.width, px.height), px.width, px.height, MASK_GROW);
        const bb = maskBbox(mask, px.width, px.height);
        if (!bb) continue;
        entries.push({ mesh, ti: mesh.texture, uvb, box: bb, cw: bb[2] - bb[0], ch: bb[3] - bb[1],
          maskCrop: cropMask(mask, bb, px.width), baseCrop: cropPixels(px, bb), diffs: {}, crops: {} });
      }
      for (const o of outfits()) {
        if (!current()) return;
        const cache = new Map();
        try {
          const om = await call(url("models/open", { name: o.name, mod: "" }));   // original donors
          const byId = new Map(om.meshes.map(x => [x.id, x]));
          for (const en of entries) {
            if (!current()) return;
            const dm = byId.get(en.mesh.id);
            if (!dm || dm.texture !== en.ti || dm.texture >= om.textures.length) continue;
            const file = om.textures[dm.texture].file;
            let dpx = cache.get(file);
            if (!dpx) { dpx = await texturePixels(file, o.name, ""); cache.set(file, dpx); }
            if (dpx.width !== basePx[en.ti].width || dpx.height !== basePx[en.ti].height) continue;
            if (!boxesClose(uvBox(dm), en.uvb, UV_TOL)) continue;
            const crop = cropPixels(dpx, en.box);   // keep the small crop, drop the whole donor picture below
            en.crops[o.name] = crop;
            en.diffs[o.name] = round1(layerDiff(en.baseCrop, crop, en.maskCrop));
          }
        } catch (e) { notes.push(o.name + ": " + e.message); }   // one unreadable outfit does not stop the rest
        cache.clear();
      }
      const fixes = [], fixed = [];
      for (const en of entries) {
        const names = Object.keys(en.diffs);
        if (names.length < BLUSH_MIN_MODELS) continue;
        const nearest = Math.min(...names.map(n => en.diffs[n]));
        if (nearest <= BLUSH_DIFF) continue;      // the base layer is close to some model: leave it
        const pair = {};
        for (const n of names) pair[n] = names.filter(x => x !== n).map(x => layerDiff(en.crops[n], en.crops[x], en.maskCrop)).sort((a, b) => a - b);
        const donor = medoidDonor(pair);
        const agree = pair[donor][Math.floor(pair[donor].length / 2)];
        if (agree > BLUSH_AGREE) { notes.push(`${en.mesh.id}: the models disagree (${round1(agree)})`); continue; }
        fixed.push(en.mesh.id + " from " + donor);
        fixes.push({ en, donor });
      }
      if (!fixes.length) {
        if (current()) say("No unfinished blush layer found: every Multiply layer of the base body is close to her outfits'." + (notes.length ? ` ${notes.join("; ")}.` : ""));
        return;
      }
      const touched = [...new Set(fixes.map(f => f.en.ti))];
      if (!confirm(`Copy the outfits' pixels of ${fixes.length} layer(s) (${fixed.join("; ")}) into the ${touched.length} picture(s) of ${name} in the mod "${target}"? The game's files stay as they are.`)) { say(""); return; }
      for (const { en, donor } of fixes) {        // apply: donor pixels where the grown mask is set
        const px = basePx[en.ti], src = en.crops[donor].data;
        for (let y = 0; y < en.ch; y++) for (let x = 0; x < en.cw; x++) {
          const i = y * en.cw + x;
          if (!en.maskCrop[i]) continue;
          const o = ((en.box[1] + y) * px.width + en.box[0] + x) * 4;
          px.data[o] = src[i * 4]; px.data[o + 1] = src[i * 4 + 1]; px.data[o + 2] = src[i * 4 + 2]; px.data[o + 3] = src[i * 4 + 3];
        }
      }
      for (const en of entries) { en.crops = {}; en.maskCrop = null; en.baseCrop = null; }   // release the donor crops before writing
      const warnings = [];
      let done = 0;
      for (const ti of touched) {
        if (!current()) return;
        const blob = await pngBlob(basePx[ti]);
        if (!current()) return;               // no stale writes: re-check right before each POST
        const r = await call(url("models/texture", { name, mod: target, file: m.textures[ti].file }), blob);
        if (r.warning) warnings.push(r.warning);
        done++;
      }
      if (!current()) return;
      await again();
      say(`Blush: ${done} picture(s) written into "${target}" (${fixed.join("; ")}).` + (notes.length ? ` ${notes.join("; ")}.` : "") + (warnings.length ? ` ${warnings.join(" ")}` : ""), warnings.length > 0);
    }));

    const btnSkin = el("button", { disabled: !mod(), onclick: runSkin }, "Skin tone: her outfits' skin into the base body");
    const btnBlush = el("button", { disabled: !mod(), onclick: runBlush }, "Blush: her outfits' pixels into the base body's layers");
    root.append(btnSkin, btnBlush);
    return root;
  }

  return {
    patchControls,
    SKIN_DE, SKIN_SD_FLOOR, SKIN_K, UV_TOL, BLUSH_DIFF, BLUSH_AGREE, BLUSH_MIN_MODELS, MASK_GROW,
    srgbToLabBytes, labBytesToRgb, skinMaskByte, newSkinAcc, accumulateSkin, finishSkin, skinStatsOf,
    outfitSkin, median, cie76, recolourLuts, weightTermLuts, WEIGHT_OUT, recolourPixels, samePixels,
    isMultiply, uvBox, boxesClose, rasterTriangles, dilateMask, maskBbox, cropPixels, cropMask,
    layerDiff, premul, medoidDonor
  };
})();
if (typeof globalThis !== "undefined") globalThis.patchControls = patchLib.patchControls;
if (typeof module !== "undefined" && module.exports) module.exports = patchLib;

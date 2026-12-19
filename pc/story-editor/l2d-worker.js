// Runs the Live2D Cubism Core for one model and posts back its meshes in the start pose: the prefab's parameter
// values and part opacities (start.json), then the idle clip at time 0. This is the still picture that the page uses
// when the Cubism framework (live characters) is not installed. One worker per model: when the runtime hangs or
// crashes on a model file, the page ends the worker and stays usable.
"use strict";
importScripts("/vendor/live2dcubismcore.min.js");

// motion3 segment evaluation (0 linear, 1 bezier, 2 stepped, 3 inverse stepped)
function evalSegments(s, t) {
  let px = s[0], py = s[1], i = 2;
  if (t <= px) return py;
  while (i < s.length) {
    const typ = s[i];
    if (typ === 1) {
      const c1y = s[i + 2], c2y = s[i + 4], x = s[i + 5], y = s[i + 6];
      if (t <= x) { const k = x > px ? (t - px) / (x - px) : 1, u = 1 - k; return u * u * u * py + 3 * u * u * k * c1y + 3 * u * k * k * c2y + k * k * k * y; }
      px = x; py = y; i += 7;
    } else {
      const x = s[i + 1], y = s[i + 2];
      if (t < x || (typ === 3 && t <= x)) return typ === 0 ? (x > px ? py + ((t - px) / (x - px)) * (y - py) : y) : typ === 2 ? py : y;
      px = x; py = y; i += 3;
    }
  }
  return py;
}

onmessage = e => {
  try {
    const core = self.Live2DCubismCore;
    const moc = core.Moc.fromArrayBuffer(e.data.moc);
    if (!moc) throw new Error("the runtime rejected the moc3 file");
    const model = core.Model.fromMoc(moc);
    if (!model) throw new Error("the runtime could not build the model");
    const par = model.parameters, parts = model.parts, sv = e.data.start || {};
    const pi = {}, qi = {};
    for (let i = 0; i < par.count; i++) pi[par.ids[i]] = i;
    for (let i = 0; i < parts.count; i++) qi[parts.ids[i]] = i;
    for (const id in sv.Parameters || {}) if (id in pi) par.values[pi[id]] = sv.Parameters[id];
    const setParts = () => { for (const id in sv.Parts || {}) if (id in qi) parts.opacities[qi[id]] = sv.Parts[id]; };
    setParts();
    // the idle clip at time 0 on top of the start values
    const clip = e.data.clip;
    if (clip) for (const c of clip.Curves) {
      const v = evalSegments(c.Segments, 0);
      if (c.Target === "Parameter" && c.Id in pi) par.values[pi[c.Id]] = v;
      else if (c.Target === "PartOpacity" && c.Id in qi) parts.opacities[qi[c.Id]] = v;
    }
    model.update();
    const dr = model.drawables, ci = model.canvasinfo;
    const out = {
      ok: true,
      canvas: {w: ci.CanvasWidth, h: ci.CanvasHeight, ox: ci.CanvasOriginX, oy: ci.CanvasOriginY, ppu: ci.PixelsPerUnit},
      count: dr.count,
      constantFlags: Array.from(dr.constantFlags), dynamicFlags: Array.from(dr.dynamicFlags),
      textureIndices: Array.from(dr.textureIndices), renderOrders: Array.from(dr.renderOrders),
      opacities: Array.from(dr.opacities), maskCounts: Array.from(dr.maskCounts),
      masks: dr.masks.map(m => Array.from(m || [])),
      positions: dr.vertexPositions.map(a => new Float32Array(a)),
      uvs: dr.vertexUvs.map(a => new Float32Array(a)),
      indices: dr.indices.map(a => new Uint16Array(a)),
    };
    postMessage(out, [...out.positions, ...out.uvs, ...out.indices].map(a => a.buffer));
  } catch (err) {
    postMessage({ok: false, error: String(err && err.message || err)});
  }
};

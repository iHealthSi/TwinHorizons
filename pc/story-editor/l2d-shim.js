// Lets the Cubism Web Framework 5-r.5 run on Cubism Core 5.1 (the core copy in this project).
// Framework 5-r.5 reads Core 5.3 data: ColorBlendType_* constants (at module load), model.offscreens and
// model.drawables.blendModes. Game models are older moc3 files with neither offscreens nor 5.3 blend modes, so:
//  * the constants get distinct placeholder values (only compared with each other),
//  * blendModes is synthesized from the legacy constant flags (additive / multiplicative / normal), which keeps
//    the framework on its classic blending path,
//  * offscreens is an empty set.
// Load this classic script after live2dcubismcore.min.js and before any framework module.
(function () {
  const C = window.Live2DCubismCore;
  if (!C) throw new Error("Live2DCubismCore is not loaded");
  const names = ["Normal", "AddGlow", "Add", "Darken", "Multiply", "ColorBurn", "LinearBurn", "Lighten", "Screen",
    "ColorDodge", "Overlay", "SoftLight", "HardLight", "LinearLight", "Hue", "Color", "AddCompatible",
    "MultiplyCompatible"];
  names.forEach((n, i) => {
    if (C["ColorBlendType_" + n] === undefined) C["ColorBlendType_" + n] = i;
  });
  // Core 5.1: csmGetMocVersion(moc, mocBytes); framework 5-r.5 calls csmGetMocVersion(mocBytes)
  const getMocVersion = C.Version.csmGetMocVersion;
  C.Version.csmGetMocVersion = function (a, b) {
    // one argument: the version byte of the moc3 header (offset 4) is what the core returns
    return b === undefined ? new Uint8Array(a)[4] : getMocVersion.call(this, a, b);
  };
  const fromMoc = C.Model.fromMoc;
  C.Model.fromMoc = function (moc) {
    const m = fromMoc.call(this, moc);
    if (!m) return m;
    const d = m.drawables;
    if (!d.blendModes) {
      const bm = new Int32Array(d.count);
      for (let i = 0; i < d.count; i++) {
        const f = d.constantFlags[i];
        bm[i] = C.Utils.hasBlendAdditiveBit(f) ? C.ColorBlendType_AddCompatible
          : C.Utils.hasBlendMultiplicativeBit(f) ? C.ColorBlendType_MultiplyCompatible
          : C.ColorBlendType_Normal; // alpha blend "Over" = 0 in the upper byte
      }
      d.blendModes = bm;
    }
    // Core 5.3 render orders cover drawables and offscreens; with no offscreens they are the drawable ones
    if (typeof m.getRenderOrders !== "function") m.getRenderOrders = function () { return this.drawables.renderOrders; };
    if (!m.offscreens) {
      m.offscreens = {
        count: 0, ids: [], constantFlags: new Uint8Array(0), blendModes: new Int32Array(0),
        opacities: new Float32Array(0), ownerIndices: new Int32Array(0), masks: [], maskCounts: new Int32Array(0),
        multiplyColors: new Float32Array(0), screenColors: new Float32Array(0),
      };
    }
    return m;
  };
})();

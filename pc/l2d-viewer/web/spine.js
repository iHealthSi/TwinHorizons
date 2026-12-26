// Skeleton animation player for the Live2D viewer: Spine 3.8 JSON skeletons, libGDX text atlases, WebGL2 drawing.
// Written for this viewer from the public Spine 3.8 JSON format description and the documented editor behaviour.
// It contains no Spine runtime code. The maths is derived from geometry (see NOTES.md for each settled rule).

const RAD = Math.PI / 180;
const DEG = 180 / Math.PI;
const TAU = Math.PI * 2;

// an angle in degrees brought into [-180, 180)
function wrapDeg(a) {
  a %= 360;
  if (a >= 180) a -= 360;
  else if (a < -180) a += 360;
  return a;
}
// an angle in radians brought into [-PI, PI)
function wrapRad(a) {
  a %= TAU;
  if (a >= Math.PI) a -= TAU;
  else if (a < -Math.PI) a += TAU;
  return a;
}
const num = (v, d) => (typeof v === "number" ? v : d);
// the same for values the format may write as strings
const numStr = (v, d) => { const n = typeof v === "string" ? parseFloat(v) : v; return typeof n === "number" && !Number.isNaN(n) ? n : d; };

// "rrggbbaa" or "rrggbb" -> [r, g, b, a] in 0..1
function parseColor(s, withAlpha = true) {
  if (typeof s !== "string") return withAlpha ? [1, 1, 1, 1] : [1, 1, 1];
  const c = (i) => parseInt(s.substr(i, 2), 16) / 255;
  const out = [c(0), c(2), c(4)];
  if (withAlpha) out.push(s.length >= 8 ? c(6) : 1);
  return out;
}

// ---------------------------------------------------------------------------------------------------------------
// Atlas (libGDX text format)
// ---------------------------------------------------------------------------------------------------------------

// where the point (fx, fy) of the unturned image (0..1, y down) lands on the page for a region packed turned
// `rotate` degrees
function regionPoint(r, fx, fy, out) {
  const w = r.u2 - r.u, h = r.v2 - r.v;
  switch (r.rotate) {
    case 90: out[0] = r.u + fy * w; out[1] = r.v2 - fx * h; break;
    case 180: out[0] = r.u2 - fx * w; out[1] = r.v2 - fy * h; break;
    case 270: out[0] = r.u2 - fy * w; out[1] = r.v + fx * h; break;
    default: out[0] = r.u + fx * w; out[1] = r.v + fy * h;
  }
}

export function parseAtlas(text) {
  const pages = [];
  const regions = {};
  let page = null, region = null, wantPage = true;
  const pair = (s) => s.split(",").map((x) => parseFloat(x));
  for (const raw of String(text).split(/\r?\n/)) {
    const line = raw.trim();
    if (!line) { wantPage = true; region = null; continue; }
    if (wantPage) {
      page = { name: line, w: 0, h: 0, format: "", filter: "", repeat: "" };
      pages.push(page);
      wantPage = false;
      region = null;
      continue;
    }
    const colon = line.indexOf(":");
    const indented = /^\s/.test(raw);
    if (colon > 0 && (indented || !region)) {
      const key = line.slice(0, colon).trim(), val = line.slice(colon + 1).trim();
      if (!region) {
        if (key === "size") { const p = pair(val); page.w = p[0]; page.h = p[1]; } else page[key] = val;
      } else if (key === "rotate") {
        region.rotate = val === "true" ? 90 : val === "false" ? 0 : parseFloat(val) || 0;
      } else if (key === "xy") { const p = pair(val); region.x = p[0]; region.y = p[1]; }
      else if (key === "size") { const p = pair(val); region.w = p[0]; region.h = p[1]; }
      else if (key === "orig") { const p = pair(val); region.ow = p[0]; region.oh = p[1]; }
      else if (key === "offset") { const p = pair(val); region.ox = p[0]; region.oy = p[1]; }
      else if (key === "index") region.index = parseInt(val, 10);
    } else {
      region = { name: line, page, rotate: 0, x: 0, y: 0, w: 0, h: 0, ow: 0, oh: 0, ox: 0, oy: 0, index: -1, u: 0, v: 0, u2: 0, v2: 0 };
      if (!(line in regions)) regions[line] = region;
    }
  }
  for (const r of Object.values(regions)) {
    if (!r.ow) r.ow = r.w;
    if (!r.oh) r.oh = r.h;
    const turned = r.rotate === 90 || r.rotate === 270;
    const fw = turned ? r.h : r.w, fh = turned ? r.w : r.h;
    r.u = r.x / r.page.w;
    r.v = r.y / r.page.h;
    r.u2 = (r.x + fw) / r.page.w;
    r.v2 = (r.y + fh) / r.page.h;
  }
  return { pages, regions };
}

// ---------------------------------------------------------------------------------------------------------------
// Skeleton data
// ---------------------------------------------------------------------------------------------------------------

const BLEND = { normal: 0, additive: 1, multiply: 2, screen: 3 };
const INHERIT = { normal: 0, onlyTranslation: 1, noRotationOrReflection: 2, noScale: 3, noScaleOrReflection: 4 };

// vertex lists of mesh, clipping, path and bounding box attachments: plain x,y pairs, or per vertex a bone count
// followed by (bone, x, y, weight) groups
function readVertices(att, list, vertexCount) {
  list = list || [];
  att.vertexCount = vertexCount;
  att.weighted = list.length > vertexCount * 2;
  if (!att.weighted) {
    att.verts = Float32Array.from(list);
    att.deformLength = vertexCount * 2;
    return;
  }
  const bone = [], pos = [], weight = [], start = new Int32Array(vertexCount + 1);
  let i = 0;
  for (let v = 0; v < vertexCount; v++) {
    start[v] = weight.length;
    const n = list[i++];
    for (let k = 0; k < n; k++) {
      bone.push(list[i]);
      pos.push(list[i + 1], list[i + 2]);
      weight.push(list[i + 3]);
      i += 4;
    }
  }
  start[vertexCount] = weight.length;
  att.wStart = start;
  att.wBone = Int32Array.from(bone);
  att.wPos = Float32Array.from(pos);
  att.wWeight = Float32Array.from(weight);
  att.deformLength = weight.length * 2;
}

export class SkeletonData {
  constructor(json, atlas) {
    this.atlas = atlas;
    this.version = (json.skeleton && json.skeleton.spine) || "";
    this.animations = json.animations || {};
    this.boneIndex = {};
    this.slotIndex = {};
    this.bones = (json.bones || []).map((b, i) => {
      this.boneIndex[b.name] = i;
      return {
        index: i, name: b.name, parent: b.parent === undefined ? -1 : this.boneIndex[b.parent],
        length: num(b.length, 0), x: num(b.x, 0), y: num(b.y, 0), rotation: num(b.rotation, 0),
        scaleX: num(b.scaleX, 1), scaleY: num(b.scaleY, 1), shearX: num(b.shearX, 0), shearY: num(b.shearY, 0),
        mode: INHERIT[b.transform] || 0,
      };
    });
    this.slots = (json.slots || []).map((s, i) => {
      this.slotIndex[s.name] = i;
      return {
        index: i, name: s.name, bone: this.boneIndex[s.bone], color: parseColor(s.color),
        dark: s.dark ? parseColor(s.dark, false) : null, attachment: s.attachment || null, blend: BLEND[s.blend] || 0,
      };
    });
    this.ik = (json.ik || []).map((c) => ({
      name: c.name, order: num(c.order, 0), bones: c.bones.map((n) => this.boneIndex[n]), target: this.boneIndex[c.target],
      mix: num(c.mix, 1), softness: num(c.softness, 0), bend: c.bendPositive !== false, compress: !!c.compress,
      stretch: !!c.stretch, uniform: !!c.uniform,
    }));
    this.transform = (json.transform || []).map((c) => ({
      name: c.name, order: num(c.order, 0), bones: (c.bones || [c.bone]).map((n) => this.boneIndex[n]),
      target: this.boneIndex[c.target], rotation: num(c.rotation, 0), x: num(c.x, 0), y: num(c.y, 0),
      scaleX: num(c.scaleX, 0), scaleY: num(c.scaleY, 0), shearY: num(c.shearY, 0),
      rotateMix: num(c.rotateMix, 1), translateMix: num(c.translateMix, 1), scaleMix: num(c.scaleMix, 1),
      shearMix: num(c.shearMix, 1), local: !!c.local, relative: !!c.relative,
    }));
    this.path = (json.path || []).map((c) => ({
      name: c.name, order: num(c.order, 0), bones: c.bones.map((n) => this.boneIndex[n]), target: this.slotIndex[c.target],
      positionMode: c.positionMode || "percent", spacingMode: c.spacingMode || "length", rotateMode: c.rotateMode || "tangent",
      rotation: numStr(c.rotation, 0), position: numStr(c.position, 0), spacing: numStr(c.spacing, 0),
      rotateMix: numStr(c.rotateMix, 1), translateMix: numStr(c.translateMix, 1),
    }));
    // attachments of the one skin the skeleton shows (the skin named "default", else the first)
    this.attachments = this.slots.map(() => ({}));
    let skin = null;
    if (Array.isArray(json.skins)) skin = json.skins.find((s) => s.name === "default") || json.skins[0];
    else if (json.skins) skin = { attachments: json.skins.default || json.skins[Object.keys(json.skins)[0]] };
    for (const [slotName, map] of Object.entries((skin && skin.attachments) || {})) {
      const si = this.slotIndex[slotName];
      if (si === undefined) continue;
      for (const [key, aj] of Object.entries(map)) this.attachments[si][key] = this._attachment(key, aj);
    }
  }

  _attachment(key, j) {
    const type = j.type || "region";
    const att = { type, name: key, color: parseColor(j.color) };
    const path = j.path || j.name || key;
    const region = this.atlas.regions[path] || null;
    if (type === "region") {
      att.region = region;
      att.x = num(j.x, 0); att.y = num(j.y, 0); att.rotation = num(j.rotation, 0);
      att.scaleX = num(j.scaleX, 1); att.scaleY = num(j.scaleY, 1);
      att.width = num(j.width, 0); att.height = num(j.height, 0);
      this._regionQuad(att);
    } else if (type === "mesh") {
      att.region = region;
      const uv = j.uvs || [];
      att.uvs = new Float32Array(uv.length);
      const p = [0, 0];
      for (let i = 0; i < uv.length; i += 2) {
        if (region) {
          // mesh uvs cover the untrimmed image: find the point inside the packed (trimmed) rectangle
          const fx = region.w > 0 ? (uv[i] * region.ow - region.ox) / region.w : uv[i];
          const fy = region.h > 0 ? (uv[i + 1] * region.oh - (region.oh - region.oy - region.h)) / region.h : uv[i + 1];
          regionPoint(region, fx, fy, p);
          att.uvs[i] = p[0]; att.uvs[i + 1] = p[1];
        }
      }
      att.triangles = Uint16Array.from(j.triangles || []);
      att.hull = num(j.hull, 0);
      readVertices(att, j.vertices, uv.length / 2);
      att.worldLength = uv.length;
    } else if (type === "clipping") {
      att.endName = j.end;
      att.end = this.slotIndex[j.end] === undefined ? -1 : this.slotIndex[j.end];
      readVertices(att, j.vertices, num(j.vertexCount, 0));
      att.worldLength = att.vertexCount * 2;
    } else if (type === "path") {
      att.closed = !!j.closed;
      att.constantSpeed = j.constantSpeed !== false;
      att.lengths = j.lengths || [];
      readVertices(att, j.vertices, num(j.vertexCount, 0));
      att.worldLength = att.vertexCount * 2;
    } else if (type === "boundingbox") {
      readVertices(att, j.vertices, num(j.vertexCount, 0));
      att.worldLength = att.vertexCount * 2;
    } else if (type === "point") {
      att.x = num(j.x, 0); att.y = num(j.y, 0); att.rotation = num(j.rotation, 0);
    }
    return att;
  }

  // the four corners of a region attachment, in the bone's space and on the page: bottom-left, top-left, top-right,
  // bottom-right. Trimmed transparent margins are skipped: the quad covers only the kept pixels.
  _regionQuad(att) {
    const r = att.region;
    att.offset = new Float32Array(8);
    att.uvs = new Float32Array(8);
    const w = att.width, h = att.height;
    let l = -w / 2, rt = w / 2, bm = -h / 2, tp = h / 2;
    if (r) {
      const kx = w / r.ow, ky = h / r.oh;
      l = -w / 2 + r.ox * kx; rt = l + r.w * kx;
      bm = -h / 2 + r.oy * ky; tp = bm + r.h * ky;
      const p = [0, 0], fr = [0, 1, 0, 0, 1, 0, 1, 1];
      for (let i = 0; i < 4; i++) {
        regionPoint(r, fr[i * 2], fr[i * 2 + 1], p);
        att.uvs[i * 2] = p[0]; att.uvs[i * 2 + 1] = p[1];
      }
    }
    const cx = [l, l, rt, rt], cy = [bm, tp, tp, bm];
    const cs = Math.cos(att.rotation * RAD), sn = Math.sin(att.rotation * RAD);
    for (let i = 0; i < 4; i++) {
      const x = cx[i] * att.scaleX, y = cy[i] * att.scaleY;
      att.offset[i * 2] = x * cs - y * sn + att.x;
      att.offset[i * 2 + 1] = x * sn + y * cs + att.y;
    }
  }
}

// ---------------------------------------------------------------------------------------------------------------
// Skeleton instance
// ---------------------------------------------------------------------------------------------------------------

class Bone {
  constructor(data, skeleton, parent) {
    this.data = data;
    this.skeleton = skeleton;
    this.parent = parent;
    this.children = [];
    this.index = data.index;
    // current local pose (animation writes here)
    this.x = 0; this.y = 0; this.rotation = 0; this.scaleX = 1; this.scaleY = 1; this.shearX = 0; this.shearY = 0;
    // local values the world transform is computed from (a copy of the pose that constraints may change)
    this.ax = 0; this.ay = 0; this.arot = 0; this.asx = 1; this.asy = 1; this.ashx = 0; this.ashy = 0;
    this.a = 1; this.b = 0; this.c = 0; this.d = 1; this.worldX = 0; this.worldY = 0;
  }
}

// the matrix a bone's local matrix is multiplied with: the parent's matrix, less the parts the inherit mode drops
const FRAME = [1, 0, 0, 1];
function parentFrame(bone) {
  const p = bone.parent;
  let p00, p01, p10, p11;
  if (p) { p00 = p.a; p01 = p.b; p10 = p.c; p11 = p.d; }
  else { const s = bone.skeleton; p00 = s.scaleX; p01 = 0; p10 = 0; p11 = s.scaleY; }
  const mode = p ? bone.data.mode : 0;
  if (mode === 0) { FRAME[0] = p00; FRAME[1] = p01; FRAME[2] = p10; FRAME[3] = p11; return FRAME; }
  // only the translation is inherited; the skeleton's own scale still applies
  if (mode === 1) { const k = bone.skeleton; FRAME[0] = k.scaleX; FRAME[1] = 0; FRAME[2] = 0; FRAME[3] = k.scaleY; return FRAME; }
  const turn = Math.atan2(p10, p00);
  const det = p00 * p11 - p01 * p10;
  if (mode === 2) {
    // the parent's scale acts along the parent's own axes (x length, and the height over that axis), but its turn and
    // its mirroring are dropped: F = Rot(turn) * diag(sx, sy) * Rot(-turn)
    let s1 = Math.hypot(p00, p10), t = turn;
    if (s1 < 1e-9) { t = Math.atan2(p11, p01) - Math.PI / 2; s1 = 0; }
    const s2 = s1 > 0 ? Math.abs(det) / s1 : Math.hypot(p01, p11);
    const c2 = Math.cos(t), n2 = Math.sin(t);
    FRAME[0] = s1 * c2 * c2 + s2 * n2 * n2; FRAME[1] = (s1 - s2) * c2 * n2; FRAME[2] = FRAME[1]; FRAME[3] = s1 * n2 * n2 + s2 * c2 * c2;
    return FRAME;
  }
  // modes 3, 4 are not a plain matrix product (see updateBone); for turning a world direction into a local one the
  // whole parent matrix serves
  FRAME[0] = p00; FRAME[1] = p01; FRAME[2] = p10; FRAME[3] = p11;
  return FRAME;
}

function updateBone(b) {
  const p = b.parent, s = b.skeleton;
  let p00, p01, p10, p11, px, py;
  if (p) { p00 = p.a; p01 = p.b; p10 = p.c; p11 = p.d; px = p.worldX; py = p.worldY; }
  else { p00 = s.scaleX; p01 = 0; p10 = 0; p11 = s.scaleY; px = s.x; py = s.y; }
  b.worldX = p00 * b.ax + p01 * b.ay + px;
  b.worldY = p10 * b.ax + p11 * b.ay + py;
  const rx = (b.arot + b.ashx) * RAD, ry = (b.arot + 90 + b.ashy) * RAD;
  if (p && b.data.mode >= 3) {
    // no inherited scale: the x axis points where the parent matrix sends the local x direction, the bone keeps its own
    // lengths and the angle between its own axes (turned over when the parent mirrors and mirroring is inherited)
    const th = Math.atan2(p10 * Math.cos(rx) + p11 * Math.sin(rx), p00 * Math.cos(rx) + p01 * Math.sin(rx));
    const rel = (ry - rx) * (b.data.mode === 3 && p00 * p11 - p01 * p10 < 0 ? -1 : 1);
    // the skeleton's own scale is not an inherited scale: it stays
    const lx = b.asx * Math.abs(s.scaleX), ly = b.asy * Math.abs(s.scaleY);
    b.a = Math.cos(th) * lx; b.c = Math.sin(th) * lx;
    b.b = Math.cos(th + rel) * ly; b.d = Math.sin(th + rel) * ly;
    return;
  }
  const l00 = Math.cos(rx) * b.asx, l10 = Math.sin(rx) * b.asx, l01 = Math.cos(ry) * b.asy, l11 = Math.sin(ry) * b.asy;
  const f = parentFrame(b);
  b.a = f[0] * l00 + f[1] * l10; b.b = f[0] * l01 + f[1] * l11;
  b.c = f[2] * l00 + f[3] * l10; b.d = f[2] * l01 + f[3] * l11;
}

// the opposite direction: after a constraint changed a world transform, work out the local values that give it
function syncApplied(b) {
  const p = b.parent, s = b.skeleton;
  let p00, p01, p10, p11, px, py;
  if (p) { p00 = p.a; p01 = p.b; p10 = p.c; p11 = p.d; px = p.worldX; py = p.worldY; }
  else { p00 = s.scaleX; p01 = 0; p10 = 0; p11 = s.scaleY; px = s.x; py = s.y; }
  let det = p00 * p11 - p01 * p10;
  if (Math.abs(det) > 1e-12) {
    const dx = b.worldX - px, dy = b.worldY - py;
    b.ax = (p11 * dx - p01 * dy) / det;
    b.ay = (-p10 * dx + p00 * dy) / det;
  }
  if (p && b.data.mode >= 3) {
    if (Math.abs(det) < 1e-12) return;
    const th = Math.atan2(b.c, b.a);
    const ux = (p11 * Math.cos(th) - p01 * Math.sin(th)) / det, uy = (-p10 * Math.cos(th) + p00 * Math.sin(th)) / det;
    b.arot = Math.atan2(uy, ux) * DEG;
    b.ashx = 0;
    b.asx = Math.hypot(b.a, b.c) / (Math.abs(s.scaleX) || 1);
    b.asy = Math.hypot(b.b, b.d) / (Math.abs(s.scaleY) || 1);
    const rel = (Math.atan2(b.d, b.b) - th) * (b.data.mode === 3 && det < 0 ? -1 : 1);
    b.ashy = wrapDeg(rel * DEG - 90);
    return;
  }
  const f = parentFrame(b);
  det = f[0] * f[3] - f[1] * f[2];
  if (Math.abs(det) < 1e-12) return;
  const l00 = (f[3] * b.a - f[1] * b.c) / det, l10 = (-f[2] * b.a + f[0] * b.c) / det;
  const l01 = (f[3] * b.b - f[1] * b.d) / det, l11 = (-f[2] * b.b + f[0] * b.d) / det;
  const ax = Math.atan2(l10, l00) * DEG, ay = Math.atan2(l11, l01) * DEG;
  b.arot = ax;
  b.ashx = 0;
  b.asx = Math.hypot(l00, l10);
  b.asy = Math.hypot(l01, l11);
  b.ashy = wrapDeg(ay - ax - 90);
}

// recompute the descendants of a bone from their local values; bones in `keep` already hold their final matrix
function refreshBelow(b, keep) {
  for (const ch of b.children) {
    if (!keep || !keep.has(ch)) updateBone(ch);
    refreshBelow(ch, keep);
  }
}

class Slot {
  constructor(data, bone) {
    this.data = data;
    this.bone = bone;
    this.attachment = null;
    this.color = [1, 1, 1, 1];
    this.dark = null;
    this.deform = [];
    this.deformFor = null;
  }
}

export class Skeleton {
  constructor(data) {
    this.data = data;
    this.x = 0; this.y = 0; this.scaleX = 1; this.scaleY = 1;
    this.bones = [];
    for (const bd of data.bones) {
      const parent = bd.parent >= 0 ? this.bones[bd.parent] : null;
      const b = new Bone(bd, this, parent);
      if (parent) parent.children.push(b);
      this.bones.push(b);
    }
    this.slots = data.slots.map((sd) => new Slot(sd, this.bones[sd.bone]));
    this.drawOrder = this.slots.slice();
    this.ik = data.ik.map((d) => ({ d, bones: d.bones.map((i) => this.bones[i]), target: this.bones[d.target] }));
    this.transform = data.transform.map((d) => ({ d, bones: d.bones.map((i) => this.bones[i]), target: this.bones[d.target] }));
    this.path = data.path.map((d) => ({ d, bones: d.bones.map((i) => this.bones[i]), target: this.slots[d.target] }));
    // constraints in the order they apply
    const seq = [];
    this.ik.forEach((c) => seq.push({ order: c.d.order, run: () => runIk(this, c) }));
    this.transform.forEach((c) => seq.push({ order: c.d.order, run: () => runTransform(this, c) }));
    this.path.forEach((c) => seq.push({ order: c.d.order, run: () => runPath(this, c) }));
    seq.forEach((e, i) => { e.i = i; });
    this.sequence = seq.sort((p, q) => p.order - q.order || p.i - q.i);
    this.setupPose();
  }

  setupPose() {
    for (const b of this.bones) {
      const d = b.data;
      b.x = d.x; b.y = d.y; b.rotation = d.rotation; b.scaleX = d.scaleX; b.scaleY = d.scaleY;
      b.shearX = d.shearX; b.shearY = d.shearY;
    }
    for (const s of this.slots) {
      const d = s.data;
      s.color = d.color.slice();
      s.dark = d.dark ? d.dark.slice() : null;
      s.attachment = (d.attachment && this.data.attachments[d.index][d.attachment]) || null;
      s.deform = [];
      s.deformFor = null;
    }
    this.drawOrder = this.slots.slice();
    for (const c of this.ik) {
      c.mix = c.d.mix; c.softness = c.d.softness; c.bend = c.d.bend; c.compress = c.d.compress; c.stretch = c.d.stretch;
    }
    for (const c of this.transform) {
      c.rotateMix = c.d.rotateMix; c.translateMix = c.d.translateMix; c.scaleMix = c.d.scaleMix; c.shearMix = c.d.shearMix;
    }
    for (const c of this.path) {
      c.position = c.d.position; c.spacing = c.d.spacing; c.rotateMix = c.d.rotateMix; c.translateMix = c.d.translateMix;
    }
  }

  updateWorld() {
    for (const b of this.bones) {
      b.ax = b.x; b.ay = b.y; b.arot = b.rotation; b.asx = b.scaleX; b.asy = b.scaleY; b.ashx = b.shearX; b.ashy = b.shearY;
      updateBone(b);
    }
    for (const e of this.sequence) e.run();
  }
}

// world positions of the vertices of an attachment that has a vertex list (mesh, clipping, path, bounding box)
export function computeWorldVertices(skeleton, slot, att, start, count, out, offset, stride) {
  const def = slot.deformFor === att && slot.deform && slot.deform.length ? slot.deform : null;
  const first = start >> 1, last = (start + count) >> 1;
  let o = offset;
  if (!att.weighted) {
    const b = slot.bone, v = att.verts;
    for (let k = first; k < last; k++, o += stride) {
      const x = v[k * 2] + (def ? def[k * 2] : 0), y = v[k * 2 + 1] + (def ? def[k * 2 + 1] : 0);
      out[o] = b.a * x + b.b * y + b.worldX;
      out[o + 1] = b.c * x + b.d * y + b.worldY;
    }
    return;
  }
  const bones = skeleton.bones;
  for (let k = first; k < last; k++, o += stride) {
    let sx = 0, sy = 0;
    for (let e = att.wStart[k]; e < att.wStart[k + 1]; e++) {
      const b = bones[att.wBone[e]];
      const x = att.wPos[e * 2] + (def ? def[e * 2] : 0), y = att.wPos[e * 2 + 1] + (def ? def[e * 2 + 1] : 0);
      const w = att.wWeight[e];
      sx += w * (b.a * x + b.b * y + b.worldX);
      sy += w * (b.c * x + b.d * y + b.worldY);
    }
    out[o] = sx;
    out[o + 1] = sy;
  }
}

// ---------------------------------------------------------------------------------------------------------------
// Constraints
// ---------------------------------------------------------------------------------------------------------------

function runIk(sk, c) {
  const mix = c.mix;
  if (!(mix > 0)) return;
  if (c.bones.length === 1) ikOneBone(c, mix);
  else ikTwoBones(c, mix);
}

// one bone: turn it so that its x axis points at the target; optionally squash or stretch it to the target
function ikOneBone(c, mix) {
  const b = c.bones[0], t = c.target;
  const f = parentFrame(b);
  const det = f[0] * f[3] - f[1] * f[2];
  if (Math.abs(det) < 1e-12) return;
  const dx = t.worldX - b.worldX, dy = t.worldY - b.worldY;
  // the direction to the target, seen from the frame the bone's local matrix lives in
  const ux = (f[3] * dx - f[1] * dy) / det, uy = (-f[2] * dx + f[0] * dy) / det;
  const want = Math.atan2(uy, ux) * DEG - b.ashx;
  b.arot += wrapDeg(want - b.arot) * mix;
  updateBone(b);
  if (c.compress || c.stretch) {
    // a bone that does not inherit scale is measured by its own scale only (the skeleton's scale is left out of its length)
    const len = b.data.length * (b.parent && b.data.mode >= 3 ? Math.abs(b.asx) : Math.hypot(b.a, b.c)), dist = Math.hypot(dx, dy);
    if (len > 1e-6 && ((c.compress && dist < len) || (c.stretch && dist > len))) {
      const k = 1 + (dist / len - 1) * mix;
      b.asx *= k;
      if (c.d.uniform) b.asy *= k;
      updateBone(b);
    }
  }
  refreshBelow(b, null);
}

// two bones (parent P, its child C): the tip of C goes to the target. Solved in the frame of P's parent, as a
// triangle: P's origin, C's origin, C's tip.
function ikTwoBones(c, mix) {
  const P = c.bones[0], C = c.bones[1], t = c.target;
  const q = parentFrame(P).slice();
  const qdet = q[0] * q[3] - q[1] * q[2];
  if (Math.abs(qdet) < 1e-12) return;
  const tx = t.worldX - P.worldX, ty = t.worldY - P.worldY;
  const vx = (q[3] * tx - q[1] * ty) / qdet, vy = (-q[2] * tx + q[0] * ty) / qdet;
  // with a non-uniformly scaled parent the child's sideways offset is dropped
  if (Math.abs(Math.abs(P.asx) - Math.abs(P.asy)) > 1e-4) C.ay = 0;
  const lenC = C.data.length;
  // softness is given in the local units of P's parent frame; the child's scale shrinks it (see NOTES.md)
  const soft = c.softness * (1 + Math.abs(C.asx)) / 2;
  let dist = Math.hypot(vx, vy);
  // P's own matrix without its turn: K
  let ka, kb, kc, kd, kdet, r1, delta, l2, rho, kappa;
  const shape = () => {
    ka = P.asx * Math.cos(P.ashx * RAD); kc = P.asx * Math.sin(P.ashx * RAD);
    kb = P.asy * Math.cos((90 + P.ashy) * RAD); kd = P.asy * Math.sin((90 + P.ashy) * RAD);
    kdet = ka * kd - kb * kc;
    const ox = ka * C.ax + kb * C.ay, oy = kc * C.ax + kd * C.ay;
    r1 = Math.hypot(ox, oy);
    delta = Math.atan2(oy, ox);
  };
  shape();
  if (Math.abs(kdet) < 1e-12 || r1 < 1e-9) return;
  const side = (c.bend ? 1 : -1) * (kdet < 0 ? -1 : 1);
  const dirLen = (r) => {
    const wx = ka * Math.cos(r) + kb * Math.sin(r), wy = kc * Math.cos(r) + kd * Math.sin(r);
    return Math.hypot(wx, wy);
  };
  const solve = (d) => {
    rho = (C.arot + C.ashx) * RAD;
    // the child's length along P's axes depends on its own direction: repeat until the direction settles
    for (let it = 0; it < 200; it++) {
      l2 = lenC * Math.abs(C.asx) * dirLen(rho);
      if (l2 < 1e-9) l2 = 1e-9;
      const cosA = Math.max(-1, Math.min(1, (d * d - r1 * r1 - l2 * l2) / (2 * r1 * l2)));
      kappa = delta + side * Math.acos(cosA);
      // the local direction whose image under K points along kappa
      const ix = (kd * Math.cos(kappa) - kb * Math.sin(kappa)) / kdet, iy = (-kc * Math.cos(kappa) + ka * Math.sin(kappa)) / kdet;
      const next = Math.atan2(iy, ix) + (C.asx < 0 ? Math.PI : 0);
      const moved = Math.abs(wrapRad(next - rho));
      rho = next;
      if (moved < 1e-12) break;
    }
  };
  if (c.stretch && soft <= 0 && Math.abs(Math.abs(P.asx) - Math.abs(P.asy)) < 1e-4) {
    l2 = lenC * Math.abs(C.asx) * dirLen((C.arot + C.ashx) * RAD);
    const reach = r1 + l2;
    if (dist > reach && reach > 1e-9) {
      P.asx *= 1 + (dist / reach - 1) * mix;
      shape();
    }
  }
  l2 = lenC * Math.abs(C.asx) * dirLen((C.arot + C.ashx) * RAD);
  if (soft > 0) {
    const reach = r1 + l2, start = reach - soft;
    const x = dist - start;
    // the chain straightens fully only when the target is `soft` past the reach: a parabola joins the slope-1 line
    // to the flat reach
    if (x > 0) dist = x >= 2 * soft ? reach : start + x - x * x / (4 * soft);
  }
  solve(dist);
  const tipx = ka * 0 + r1 * Math.cos(delta) + l2 * Math.cos(kappa), tipy = r1 * Math.sin(delta) + l2 * Math.sin(kappa);
  const rotP = Math.atan2(vy, vx) - Math.atan2(tipy, tipx);
  P.arot += wrapDeg(rotP * DEG - P.arot) * mix;
  C.arot += wrapDeg(rho * DEG - C.ashx - C.arot) * mix;
  updateBone(P);
  updateBone(C);
  refreshBelow(P, null);
}

function runTransform(sk, c) {
  const t = c.target, d = c.d;
  const rm = c.rotateMix, tm = c.translateMix, sm = c.scaleMix, hm = c.shearMix;
  const set = new Set(c.bones);
  const done = [];
  for (const b of c.bones) {
    if (d.local) {
      if (rm) b.arot += (d.relative ? t.arot + d.rotation : wrapDeg(t.arot - b.arot + d.rotation)) * rm;
      if (tm) {
        b.ax += ((d.relative ? t.ax : t.ax - b.ax) + d.x) * tm;
        b.ay += ((d.relative ? t.ay : t.ay - b.ay) + d.y) * tm;
      }
      if (sm) {
        if (d.relative) { b.asx *= (t.asx - 1 + d.scaleX) * sm + 1; b.asy *= (t.asy - 1 + d.scaleY) * sm + 1; }
        else { b.asx += (t.asx - b.asx + d.scaleX) * sm; b.asy += (t.asy - b.asy + d.scaleY) * sm; }
      }
      if (hm) b.ashy += (d.relative ? t.ashy + d.shearY : wrapDeg(t.ashy - b.ashy + d.shearY)) * hm;
      updateBone(b);
      continue;
    }
    if (rm) {
      let r = Math.atan2(t.c, t.a) - Math.atan2(b.c, b.a) + d.rotation * RAD;
      if (d.relative) r = Math.atan2(t.c, t.a) + d.rotation * RAD;
      r = (d.relative ? r : wrapRad(r)) * rm;
      const cs = Math.cos(r), sn = Math.sin(r);
      const a = b.a, bb = b.b, cc = b.c, dd = b.d;
      b.a = cs * a - sn * cc; b.b = cs * bb - sn * dd; b.c = sn * a + cs * cc; b.d = sn * bb + cs * dd;
    }
    if (tm) {
      const px = t.a * d.x + t.b * d.y + t.worldX, py = t.c * d.x + t.d * d.y + t.worldY;
      if (d.relative) { b.worldX += px * tm - t.worldX * tm + 0; b.worldY += py * tm - t.worldY * tm; }
      else { b.worldX += (px - b.worldX) * tm; b.worldY += (py - b.worldY) * tm; }
    }
    if (sm) {
      let s = Math.hypot(b.a, b.c);
      if (s > 1e-5) {
        const ts = Math.hypot(t.a, t.c);
        const k = (d.relative ? s * ((ts - 1 + d.scaleX) * sm + 1) : s + (ts - s + d.scaleX) * sm) / s;
        b.a *= k; b.c *= k;
      }
      s = Math.hypot(b.b, b.d);
      if (s > 1e-5) {
        const ts = Math.hypot(t.b, t.d);
        const k = (d.relative ? s * ((ts - 1 + d.scaleY) * sm + 1) : s + (ts - s + d.scaleY) * sm) / s;
        b.b *= k; b.d *= k;
      }
    }
    if (hm) {
      const by = Math.atan2(b.d, b.b) - Math.atan2(b.c, b.a), ty = Math.atan2(t.d, t.b) - Math.atan2(t.c, t.a);
      let r = d.relative ? ty + d.shearY * RAD : wrapRad(ty - by + d.shearY * RAD);
      r *= hm;
      const s = Math.hypot(b.b, b.d), ang = Math.atan2(b.d, b.b) + r;
      b.b = Math.cos(ang) * s; b.d = Math.sin(ang) * s;
    }
    done.push(b);
  }
  done.sort((p, q) => p.index - q.index);
  for (const b of done) syncApplied(b);
  for (const b of c.bones) refreshBelow(b, set);
}

// ---- path constraint

// point on a cubic curve and its direction; p holds x0,y0..x3,y3
function bezierAt(p, t, out) {
  const u = 1 - t;
  const w0 = u * u * u, w1 = 3 * u * u * t, w2 = 3 * u * t * t, w3 = t * t * t;
  out[0] = w0 * p[0] + w1 * p[2] + w2 * p[4] + w3 * p[6];
  out[1] = w0 * p[1] + w1 * p[3] + w2 * p[5] + w3 * p[7];
  const d0 = 3 * u * u, d1 = 6 * u * t, d2 = 3 * t * t;
  out[2] = d0 * (p[2] - p[0]) + d1 * (p[4] - p[2]) + d2 * (p[6] - p[4]);
  out[3] = d0 * (p[3] - p[1]) + d1 * (p[5] - p[3]) + d2 * (p[7] - p[5]);
}

// the point-by-parameter table of a curve has this many pieces; the length of a curve (what a path position is
// measured in) comes from a coarser polyline of PATH_COARSE chords (NOTES.md: both settled by probing the harness)
const PATH_STEPS = 10;
const PATH_COARSE = 4;

// arc length table of one curve: cumulative chord lengths at PATH_STEPS+1 equally spaced parameters
function curveTable(p) {
  const tab = new Float64Array(PATH_STEPS + 1), o = [0, 0, 0, 0];
  let px = p[0], py = p[1];
  for (let i = 1; i <= PATH_STEPS; i++) {
    bezierAt(p, i / PATH_STEPS, o);
    tab[i] = tab[i - 1] + Math.hypot(o[0] - px, o[1] - py);
    px = o[0]; py = o[1];
  }
  return tab;
}

function coarseLength(p) {
  const o = [0, 0, 0, 0];
  let len = 0, px = p[0], py = p[1];
  for (let i = 1; i <= PATH_COARSE; i++) {
    bezierAt(p, i / PATH_COARSE, o);
    len += Math.hypot(o[0] - px, o[1] - py);
    px = o[0]; py = o[1];
  }
  return len;
}

// a path in world space, ready to answer "where is the point s units along it"
function buildPath(att, W, count) {
  const closed = att.closed;
  const curves = [];
  const n = Math.floor(count / 3);                      // anchors, each stored as in-handle, anchor, out-handle
  const nc = closed ? n : n - 1;
  for (let k = 0; k < nc; k++) {
    const i0 = k * 3 + 1, i3 = (((k + 1) * 3) % (n * 3)) + 1;
    curves.push([W[i0 * 2], W[i0 * 2 + 1], W[(i0 + 1) * 2], W[(i0 + 1) * 2 + 1], W[(i3 - 1) * 2], W[(i3 - 1) * 2 + 1], W[i3 * 2], W[i3 * 2 + 1]]);
  }
  const tabs = curves.map(curveTable);
  const lens = curves.map(coarseLength);
  const cum = [0];
  lens.forEach((l, i) => cum.push(cum[i] + l));
  const total = cum[cum.length - 1];
  return { closed, curves, tabs, lens, cum, total, constant: att.constantSpeed, cursor: { k: 0, i: 1 } };
}

// x, y and direction angle of the point s units along the path (outside an open path: the end tangents continue)
function pathPoint(P, s, out) {
  const nc = P.curves.length;
  const tmp = [0, 0, 0, 0];
  if (nc === 0) { out[0] = out[1] = out[2] = 0; return; }
  if (P.closed) { s %= P.total; if (s < 0) s += P.total; }
  if (!P.closed && (s < 0 || s >= P.total)) {
    const end = s >= P.total;
    const k = end ? nc - 1 : 0;
    bezierAt(P.curves[k], end ? 1 : 0, tmp);
    let tx = tmp[2], ty = tmp[3];
    if (Math.abs(tx) + Math.abs(ty) < 1e-9) { const c = P.curves[k]; tx = c[6] - c[0]; ty = c[7] - c[1]; }
    const len = Math.hypot(tx, ty) || 1, over = end ? s - P.total : s;
    out[0] = tmp[0] + tx / len * over; out[1] = tmp[1] + ty / len * over; out[2] = Math.atan2(ty, tx);
    return;
  }
  // The lookup only moves forward from where the previous bone was (curve and table piece): a bone that lies behind
  // the previous one is placed by extending the piece the cursor is in (NOTES.md).
  const cur = P.cursor;
  let k = cur.k;
  while (k < nc - 1 && s > P.cum[k + 1]) k++;
  if (k !== cur.k) { cur.k = k; cur.i = 1; }
  const tab = P.tabs[k], len = P.lens[k];
  let dist = s - P.cum[k], t;
  if (!P.constant) t = len > 0 ? dist / len : 0;
  else {
    // the share of the curve, looked up in the finer table
    dist = len > 0 ? dist * (tab[PATH_STEPS] / P.lens[k]) : 0;
    let i = cur.i;
    while (i < PATH_STEPS && tab[i] < dist) i++;
    cur.i = i;
    const seg = tab[i] - tab[i - 1];
    t = (i - 1 + (seg > 0 ? (dist - tab[i - 1]) / seg : 0)) / PATH_STEPS;
  }
  bezierAt(P.curves[k], t, tmp);
  let ang = Math.atan2(tmp[3], tmp[2]);
  if (Math.abs(tmp[2]) + Math.abs(tmp[3]) < 1e-9) { const c = P.curves[k]; ang = Math.atan2(c[7] - c[1], c[6] - c[0]); }
  out[0] = tmp[0]; out[1] = tmp[1]; out[2] = ang;
}

function runPath(sk, c) {
  const d = c.d, rm = c.rotateMix, tm = c.translateMix;
  if (!(rm > 0) && !(tm > 0)) return;
  const slot = c.target, att = slot && slot.attachment;
  if (!att || att.type !== "path") return;
  const W = new Float32Array(att.worldLength);
  computeWorldVertices(sk, slot, att, 0, att.worldLength, W, 0, 2);
  const P = buildPath(att, W, att.vertexCount);
  if (!P.curves.length) return;
  const bones = c.bones, n = bones.length;
  const chain = d.rotateMode !== "tangent", scale = d.rotateMode === "chainScale";
  // gaps between neighbouring bones along the path
  const lens = bones.map((b) => b.data.length * Math.hypot(b.a, b.c));
  let sumLen = 0;
  for (const l of lens) sumLen += l;
  // a fixed or added spacing is measured in the bone's own units: it is scaled by the bone's world x scale
  const gap = lens.map((l, i) => {
    const sc = Math.hypot(bones[i].a, bones[i].c);
    if (d.spacingMode === "fixed") return c.spacing * sc;
    if (d.spacingMode === "percent") return c.spacing * P.total;
    if (d.spacingMode === "proportional") return sumLen > 0 ? l / sumLen * P.total * c.spacing / 100 : 0;
    return l + c.spacing * sc;
  });
  let s = d.positionMode === "fixed" ? c.position : c.position * P.total;
  const pts = [];
  for (let i = 0; i <= n; i++) {
    const o = [0, 0, 0];
    pathPoint(P, s, o);
    pts.push(o);
    if (i < n) s += gap[i];
  }
  const done = [];
  for (let i = 0; i < n; i++) {
    const b = bones[i], p = pts[i];
    let gx = p[0], gy = p[1];
    if (chain && !scale && i > 0 && d.rotation === 0) {
      // chain: a bone starts where the one before it ends
      const q = bones[i - 1];
      gx = q.worldX + q.a * q.data.length; gy = q.worldY + q.c * q.data.length;
    }
    if (tm > 0) { b.worldX += (gx - b.worldX) * tm; b.worldY += (gy - b.worldY) * tm; }
    if (rm > 0) {
      let ang;
      if (chain) ang = Math.atan2(pts[i + 1][1] - gy, pts[i + 1][0] - gx);
      else ang = p[2];
      ang += d.rotation * RAD;
      const r = wrapRad(ang - Math.atan2(b.c, b.a)) * rm;
      const cs = Math.cos(r), sn = Math.sin(r);
      const a = b.a, bb = b.b, cc = b.c, dd = b.d;
      b.a = cs * a - sn * cc; b.b = cs * bb - sn * dd; b.c = sn * a + cs * cc; b.d = sn * bb + cs * dd;
      if (scale && b.data.length > 0) {
        const dist = Math.hypot(pts[i + 1][0] - p[0], pts[i + 1][1] - p[1]);
        const k = 1 + (dist / (b.data.length * Math.hypot(b.a, b.c)) - 1) * rm;
        b.a *= k; b.c *= k;
      }
    }
    done.push(b);
  }
  done.sort((p, q) => p.index - q.index);
  for (const b of done) syncApplied(b);
  const set = new Set(bones);
  for (const b of bones) refreshBelow(b, set);
}

// ---------------------------------------------------------------------------------------------------------------
// Animation
// ---------------------------------------------------------------------------------------------------------------

// how a key's value moves to the next key's: null = linear, "step", or a bezier [x1, y1, x2, y2] in the unit square
function keyCurve(k) {
  const c = k.curve;
  if (c === "stepped") return "step";
  if (Array.isArray(c)) return [c[0], c[1], c[2], c[3]];
  if (typeof c === "number") return [c, num(k.c2, 0), num(k.c3, 1), num(k.c4, 1)];
  return null;
}

// the value fraction for a time fraction f
function ease(curve, f) {
  if (curve === null) return f;
  if (curve === "step") return 0;
  const [x1, y1, x2, y2] = curve;
  if (f <= 0) return 0;
  if (f >= 1) return 1;
  let lo = 0, hi = 1, s = f;
  for (let i = 0; i < 50; i++) {
    const u = 1 - s;
    const x = 3 * u * u * s * x1 + 3 * u * s * s * x2 + s * s * s;
    if (Math.abs(x - f) < 1e-10) break;
    if (x < f) lo = s; else hi = s;
    s = (lo + hi) / 2;
  }
  const u = 1 - s;
  return 3 * u * u * s * y1 + 3 * u * s * s * y2 + s * s * s;
}

// index of the last key whose time is <= t, or -1
function keyAt(times, t) {
  if (times.length === 0 || t < times[0]) return -1;
  let lo = 0, hi = times.length - 1;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (times[mid] <= t) lo = mid; else hi = mid - 1;
  }
  return lo;
}

// a timeline of keys holding fixed-size number lists. Reads them into `out`; false when t is before the first key.
class NumberKeys {
  constructor(keys, read, size, angleSlots = []) {
    this.times = keys.map((k) => num(k.time, 0));
    this.values = keys.map((k) => read(k));
    this.curves = keys.map(keyCurve);
    this.size = size;
    this.angles = angleSlots;
  }
  get end() { return this.times.length ? this.times[this.times.length - 1] : 0; }
  sample(t, out) {
    const i = keyAt(this.times, t);
    if (i < 0) return false;
    const v = this.values[i];
    if (i === this.times.length - 1) { for (let j = 0; j < this.size; j++) out[j] = v[j]; return true; }
    const w = this.values[i + 1];
    const f = ease(this.curves[i], (t - this.times[i]) / (this.times[i + 1] - this.times[i]));
    for (let j = 0; j < this.size; j++) out[j] = this.angles.includes(j) ? v[j] + wrapDeg(w[j] - v[j]) * f : v[j] + (w[j] - v[j]) * f;
    return true;
  }
}

const mixTo = (cur, target, alpha) => cur + (target - cur) * alpha;
const TMP = [0, 0, 0, 0, 0, 0, 0, 0];

function boneTimeline(kind, keys, bone) {
  if (kind === "rotate") {
    const tl = new NumberKeys(keys, (k) => [num(k.angle, 0)], 1, [0]);
    return { end: tl.end, apply(sk, t, alpha) {
      if (!tl.sample(t, TMP)) return;
      const b = sk.bones[bone], target = b.data.rotation + TMP[0];
      b.rotation = alpha >= 1 ? target : b.rotation + wrapDeg(target - b.rotation) * alpha;
    } };
  }
  const def = kind === "scale" ? 1 : 0;
  const tl = new NumberKeys(keys, (k) => [num(k.x, def), num(k.y, def)], 2);
  return { end: tl.end, apply(sk, t, alpha) {
    if (!tl.sample(t, TMP)) return;
    const b = sk.bones[bone], d = b.data;
    if (kind === "translate") { b.x = mixTo(b.x, d.x + TMP[0], alpha); b.y = mixTo(b.y, d.y + TMP[1], alpha); }
    else if (kind === "scale") { b.scaleX = mixTo(b.scaleX, d.scaleX * TMP[0], alpha); b.scaleY = mixTo(b.scaleY, d.scaleY * TMP[1], alpha); }
    else { b.shearX = mixTo(b.shearX, d.shearX + TMP[0], alpha); b.shearY = mixTo(b.shearY, d.shearY + TMP[1], alpha); }
  } };
}

function slotTimeline(kind, keys, slot, data) {
  if (kind === "attachment") {
    const times = keys.map((k) => num(k.time, 0)), names = keys.map((k) => (k.name === undefined ? null : k.name));
    return { end: times.length ? times[times.length - 1] : 0, apply(sk, t, alpha) {
      if (alpha < 0.5) return;
      const i = keyAt(times, t);
      if (i < 0) return;
      const s = sk.slots[slot];
      s.attachment = names[i] === null ? null : data.attachments[slot][names[i]] || null;
    } };
  }
  if (kind === "color") {
    const tl = new NumberKeys(keys, (k) => parseColor(k.color), 4);
    return { end: tl.end, apply(sk, t, alpha) {
      if (!tl.sample(t, TMP)) return;
      const c = sk.slots[slot].color;
      for (let j = 0; j < 4; j++) c[j] = alpha >= 1 ? TMP[j] : mixTo(c[j], TMP[j], alpha);
    } };
  }
  if (kind === "twoColor") {
    const tl = new NumberKeys(keys, (k) => [...parseColor(k.light), ...parseColor(k.dark, false)], 7);
    return { end: tl.end, apply(sk, t, alpha) {
      if (!tl.sample(t, TMP)) return;
      const s = sk.slots[slot];
      for (let j = 0; j < 4; j++) s.color[j] = alpha >= 1 ? TMP[j] : mixTo(s.color[j], TMP[j], alpha);
      if (!s.dark) s.dark = [0, 0, 0, 1];
      for (let j = 0; j < 3; j++) s.dark[j] = alpha >= 1 ? TMP[4 + j] : mixTo(s.dark[j], TMP[4 + j], alpha);
    } };
  }
  return null;
}

function constraintTimeline(group, kind, keys, index) {
  if (group === "ik") {
    const tl = new NumberKeys(keys, (k) => [num(k.mix, 1), num(k.softness, 0)], 2);
    const times = keys.map((k) => num(k.time, 0));
    const flags = keys.map((k) => [k.bendPositive !== false, !!k.compress, !!k.stretch]);
    return { end: tl.end, apply(sk, t, alpha) {
      if (!tl.sample(t, TMP)) return;
      const c = sk.ik[index];
      c.mix = mixTo(c.mix, TMP[0], alpha);
      c.softness = mixTo(c.softness, TMP[1], alpha);
      const f = flags[keyAt(times, t)];
      c.bend = f[0]; c.compress = f[1]; c.stretch = f[2];
    } };
  }
  if (group === "transform") {
    const tl = new NumberKeys(keys, (k) => [num(k.rotateMix, 1), num(k.translateMix, 1), num(k.scaleMix, 1), num(k.shearMix, 1)], 4);
    return { end: tl.end, apply(sk, t, alpha) {
      if (!tl.sample(t, TMP)) return;
      const c = sk.transform[index];
      c.rotateMix = mixTo(c.rotateMix, TMP[0], alpha); c.translateMix = mixTo(c.translateMix, TMP[1], alpha);
      c.scaleMix = mixTo(c.scaleMix, TMP[2], alpha); c.shearMix = mixTo(c.shearMix, TMP[3], alpha);
    } };
  }
  const field = kind === "position" ? "position" : kind === "spacing" ? "spacing" : null;
  if (field) {
    const tl = new NumberKeys(keys, (k) => [num(k[field], 0)], 1);
    return { end: tl.end, apply(sk, t, alpha) {
      if (!tl.sample(t, TMP)) return;
      const c = sk.path[index];
      c[field] = mixTo(c[field], TMP[0], alpha);
    } };
  }
  const tl = new NumberKeys(keys, (k) => [num(k.rotateMix, 1), num(k.translateMix, 1)], 2);
  return { end: tl.end, apply(sk, t, alpha) {
    if (!tl.sample(t, TMP)) return;
    const c = sk.path[index];
    c.rotateMix = mixTo(c.rotateMix, TMP[0], alpha); c.translateMix = mixTo(c.translateMix, TMP[1], alpha);
  } };
}

function deformTimeline(keys, slot, att) {
  const len = att.deformLength;
  const full = keys.map((k) => {
    const v = new Float32Array(len), src = k.vertices || [], off = num(k.offset, 0);
    for (let i = 0; i < src.length && off + i < len; i++) v[off + i] = src[i];
    return v;
  });
  const times = keys.map((k) => num(k.time, 0)), curves = keys.map(keyCurve);
  return { end: times.length ? times[times.length - 1] : 0, apply(sk, t, alpha) {
    const i = keyAt(times, t);
    if (i < 0) return;
    const s = sk.slots[slot];
    if (s.attachment !== att) return;
    if (s.deformFor !== att || s.deform.length !== len) { s.deform = new Float32Array(len); s.deformFor = att; }
    const cur = s.deform, a = full[i];
    if (i === times.length - 1) {
      for (let j = 0; j < len; j++) cur[j] = alpha >= 1 ? a[j] : mixTo(cur[j], a[j], alpha);
      return;
    }
    const b = full[i + 1], f = ease(curves[i], (t - times[i]) / (times[i + 1] - times[i]));
    for (let j = 0; j < len; j++) {
      const v = a[j] + (b[j] - a[j]) * f;
      cur[j] = alpha >= 1 ? v : mixTo(cur[j], v, alpha);
    }
  } };
}

function drawOrderTimeline(keys, data) {
  const times = keys.map((k) => num(k.time, 0));
  const orders = keys.map((k) => (k.offsets ? k.offsets.map((o) => [data.slotIndex[o.slot], num(o.offset, 0)]) : null));
  return { end: times.length ? times[times.length - 1] : 0, apply(sk, t, alpha) {
    if (alpha < 0.5) return;
    const i = keyAt(times, t);
    if (i < 0) return;
    const n = sk.slots.length;
    if (!orders[i]) { sk.drawOrder = sk.slots.slice(); return; }
    const out = new Array(n).fill(null), moved = new Array(n).fill(false);
    for (const [si, off] of orders[i]) {
      const to = si + off;
      if (si === undefined || to < 0 || to >= n) continue;
      out[to] = sk.slots[si];
      moved[si] = true;
    }
    let p = 0;
    for (let si = 0; si < n; si++) {
      if (moved[si]) continue;
      while (out[p]) p++;
      out[p] = sk.slots[si];
    }
    sk.drawOrder = out;
  } };
}

export class Animation {
  constructor(name, json, data) {
    this.name = name;
    const tls = [];
    const add = (tl) => { if (tl) tls.push(tl); };
    for (const [bn, group] of Object.entries(json.bones || {})) {
      const bi = data.boneIndex[bn];
      if (bi === undefined) continue;
      for (const [kind, keys] of Object.entries(group)) if (kind === "rotate" || kind === "translate" || kind === "scale" || kind === "shear") add(boneTimeline(kind, keys, bi));
    }
    for (const [sn, group] of Object.entries(json.slots || {})) {
      const si = data.slotIndex[sn];
      if (si === undefined) continue;
      for (const [kind, keys] of Object.entries(group)) add(slotTimeline(kind, keys, si, data));
    }
    const byName = (list) => Object.fromEntries(list.map((c, i) => [c.name, i]));
    const ik = byName(data.ik), tf = byName(data.transform), p00 = byName(data.path);
    for (const [cn, keys] of Object.entries(json.ik || {})) if (cn in ik) add(constraintTimeline("ik", "", keys, ik[cn]));
    for (const [cn, keys] of Object.entries(json.transform || {})) if (cn in tf) add(constraintTimeline("transform", "", keys, tf[cn]));
    for (const [cn, group] of Object.entries(json.path || {})) {
      if (!(cn in p00)) continue;
      for (const [kind, keys] of Object.entries(group)) add(constraintTimeline("path", kind, keys, p00[cn]));
    }
    // deform: skin name, slot, attachment. Applied after the attachment timelines so it sees the current attachment.
    this.late = [];
    for (const skinGroup of Object.values(json.deform || {})) {
      for (const [sn, atts] of Object.entries(skinGroup)) {
        const si = data.slotIndex[sn];
        if (si === undefined) continue;
        for (const [an, keys] of Object.entries(atts)) {
          const att = data.attachments[si][an];
          // every attachment with a vertex list takes deform keys: clipping masks too (eyes that close in a blink)
          if (att && att.deformLength) this.late.push(deformTimeline(keys, si, att));
        }
      }
    }
    const order = json.drawOrder || json.draworder;
    if (order) this.late.push(drawOrderTimeline(order, data));
    this.timelines = tls;
    let dur = 0;
    for (const tl of tls.concat(this.late)) dur = Math.max(dur, tl.end);
    for (const ev of json.events || []) dur = Math.max(dur, num(ev.time, 0));
    this.duration = dur;
  }

  apply(skeleton, time, alpha) {
    for (const tl of this.timelines) tl.apply(skeleton, time, alpha);
    for (const tl of this.late) tl.apply(skeleton, time, alpha);
  }
}

// ---------------------------------------------------------------------------------------------------------------
// WebGL2 drawing
// ---------------------------------------------------------------------------------------------------------------

const VERT = `#version 300 es
in vec2 aPos;
in vec2 aUv;
in vec4 aLight;
uniform vec2 uScale;
uniform vec2 uOff;
out vec2 vUv;
out vec4 vLight;
void main() {
  vUv = aUv;
  vLight = aLight;
  gl_Position = vec4(aPos * uScale + uOff, 0.0, 1.0);
}`;

const FRAG = `#version 300 es
precision highp float;
uniform sampler2D uTex;
uniform sampler2D uTouchMask;
uniform sampler2D uTouchReplace;
uniform vec2 uScreen;
uniform float uTouch;
uniform vec4 uLight;
uniform vec4 uDark;
uniform int uFlags;
in vec2 vUv;
in vec4 vLight;
out vec4 outColor;
void main() {
  vec4 t = texture(uTex, vUv);
  if (uTouch > 0.5) {
    vec4 other = texture(uTouchReplace, vUv);
    float m = texture(uTouchMask, gl_FragCoord.xy / uScreen).r;
    t = mix(other, t, m);
  }
  vec4 light = uLight * vLight;
  bool pma = (uFlags & 1) != 0;
  if ((uFlags & 2) != 0) {
    vec3 c = pma ? (t.a > 0.0 ? t.rgb / t.a : vec3(0.0)) : t.rgb;
    vec3 rgb = (c * light.rgb + (1.0 - c) * uDark.rgb) * t.a * light.a;
    outColor = vec4(rgb, t.a * light.a);
  } else {
    // a particle's alpha can be over 1 (its shader doubles it) and stops there; its colour over 1 keeps its full light
    float a = min(t.a * light.a, 1.0);
    outColor = vec4((pma ? t.rgb * light.a : t.rgb * a) * light.rgb, a);
  }
}`;

// split a simple polygon (x,y pairs, any winding) into triangles by cutting off ears; returns vertex indices
function triangulate(poly) {
  const n = poly.length >> 1;
  const idx = [];
  for (let i = 0; i < n; i++) idx.push(i);
  let area = 0;
  for (let i = 0; i < n; i++) {
    const j = (i + 1) % n;
    area += poly[i * 2] * poly[j * 2 + 1] - poly[j * 2] * poly[i * 2 + 1];
  }
  if (area < 0) idx.reverse();
  const out = [];
  const cross = (a, b, c) => (poly[b * 2] - poly[a * 2]) * (poly[c * 2 + 1] - poly[a * 2 + 1]) - (poly[b * 2 + 1] - poly[a * 2 + 1]) * (poly[c * 2] - poly[a * 2]);
  let guard = n * n + 10;
  while (idx.length > 3 && guard-- > 0) {
    let cut = false;
    for (let i = 0; i < idx.length && !cut; i++) {
      const a = idx[(i + idx.length - 1) % idx.length], b = idx[i], c = idx[(i + 1) % idx.length];
      if (cross(a, b, c) <= 1e-12) continue;
      let inside = false;
      for (const q of idx) {
        if (q === a || q === b || q === c) continue;
        if (cross(a, b, q) >= 0 && cross(b, c, q) >= 0 && cross(c, a, q) >= 0) { inside = true; break; }
      }
      if (inside) continue;
      out.push(a, b, c);
      idx.splice(i, 1);
      cut = true;
    }
    if (!cut) break;
  }
  if (idx.length >= 3 && idx.length === 3) out.push(idx[0], idx[1], idx[2]);
  else for (let i = 1; i + 1 < idx.length; i++) out.push(idx[0], idx[i], idx[i + 1]);   // fallback: a fan
  return out;
}

export class Renderer {
  constructor(gl) {
    this.gl = gl;
    const mk = (type, src) => {
      const s = gl.createShader(type);
      gl.shaderSource(s, src);
      gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error("shader: " + gl.getShaderInfoLog(s));
      return s;
    };
    const prog = gl.createProgram();
    gl.attachShader(prog, mk(gl.VERTEX_SHADER, VERT));
    gl.attachShader(prog, mk(gl.FRAGMENT_SHADER, FRAG));
    gl.bindAttribLocation(prog, 0, "aPos");
    gl.bindAttribLocation(prog, 1, "aUv");
    gl.bindAttribLocation(prog, 2, "aLight");
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) throw new Error("program: " + gl.getProgramInfoLog(prog));
    this.prog = prog;
    this.u = {};
    for (const n of ["uScale", "uOff", "uTex", "uLight", "uDark", "uFlags", "uTouch", "uTouchMask", "uTouchReplace", "uScreen"]) this.u[n] = gl.getUniformLocation(prog, n);
    this.vao = gl.createVertexArray();
    this.vbo = gl.createBuffer();
    this.ibo = gl.createBuffer();
    gl.bindVertexArray(this.vao);
    gl.bindBuffer(gl.ARRAY_BUFFER, this.vbo);
    gl.enableVertexAttribArray(0);
    gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 16, 0);
    gl.enableVertexAttribArray(1);
    gl.vertexAttribPointer(1, 2, gl.FLOAT, false, 16, 8);
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, this.ibo);
    // drawLit: position, texture place and light in each vertex
    this.litVao = gl.createVertexArray();
    this.litVbo = gl.createBuffer();
    this.litIbo = gl.createBuffer();
    gl.bindVertexArray(this.litVao);
    gl.bindBuffer(gl.ARRAY_BUFFER, this.litVbo);
    for (const [at, size, offset] of [[0, 2, 0], [1, 2, 8], [2, 4, 16]]) {
      gl.enableVertexAttribArray(at);
      gl.vertexAttribPointer(at, size, gl.FLOAT, false, 32, offset);
    }
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, this.litIbo);
    gl.bindVertexArray(null);
    this.data = new Float32Array(1024);
    this.clipping = false;
    this.hasStencil = !!(gl.getContextAttributes() || {}).stencil;
  }

  begin(view, w, h) {
    const gl = this.gl;
    gl.useProgram(this.prog);
    gl.bindVertexArray(this.vao);
    gl.vertexAttrib4f(2, 1, 1, 1, 1);          // draw() gives its light as a uniform
    gl.enable(gl.BLEND);
    gl.disable(gl.DEPTH_TEST);
    gl.disable(gl.CULL_FACE);
    gl.disable(gl.SCISSOR_TEST);
    gl.disable(gl.STENCIL_TEST);
    this.clipping = false;
    const sx = 2 / (view.x1 - view.x0), sy = 2 / (view.y1 - view.y0);
    gl.uniform2f(this.u.uScale, sx, sy);
    gl.uniform2f(this.u.uOff, -1 - view.x0 * sx, -1 - view.y0 * sy);
    gl.uniform2f(this.u.uScreen, w, h);
    gl.uniform1f(this.u.uTouch, 0);
    gl.activeTexture(gl.TEXTURE0);
    gl.uniform1i(this.u.uTex, 0);
  }

  // torn-clothes brush: the mask (screen pixels) and the outfit's other picture (vUv), for the slot draws only
  setTouch(maskTex, replaceTex) {
    const gl = this.gl;
    gl.useProgram(this.prog);
    gl.activeTexture(gl.TEXTURE3); gl.bindTexture(gl.TEXTURE_2D, maskTex); gl.uniform1i(this.u.uTouchMask, 3);
    gl.activeTexture(gl.TEXTURE4); gl.bindTexture(gl.TEXTURE_2D, replaceTex); gl.uniform1i(this.u.uTouchReplace, 4);
    gl.uniform1f(this.u.uTouch, 1);
    gl.activeTexture(gl.TEXTURE0);
  }

  clearTouch() { this.gl.uniform1f(this.u.uTouch, 0); }

  _upload(verts, uvs, idx) {
    const gl = this.gl, n = verts.length >> 1;
    if (this.data.length < n * 4) this.data = new Float32Array(n * 8);
    const d = this.data;
    for (let i = 0; i < n; i++) {
      d[i * 4] = verts[i * 2]; d[i * 4 + 1] = verts[i * 2 + 1];
      d[i * 4 + 2] = uvs ? uvs[i * 2] : 0; d[i * 4 + 3] = uvs ? uvs[i * 2 + 1] : 0;
    }
    gl.bindBuffer(gl.ARRAY_BUFFER, this.vbo);
    gl.bufferData(gl.ARRAY_BUFFER, d.subarray(0, n * 4), gl.DYNAMIC_DRAW);
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, this.ibo);
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, idx, gl.DYNAMIC_DRAW);
    gl.drawElements(gl.TRIANGLES, idx.length, gl.UNSIGNED_SHORT, 0);
  }

  draw(tex, verts, uvs, idx, light, dark, blend, pma = false) {
    const gl = this.gl;
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.uniform4f(this.u.uLight, light[0], light[1], light[2], light[3]);
    if (dark) gl.uniform4f(this.u.uDark, dark[0], dark[1], dark[2], dark[3] === undefined ? 1 : dark[3]);
    gl.uniform1i(this.u.uFlags, (pma ? 1 : 0) | (dark ? 2 : 0));
    this._blend(blend);
    this._upload(verts, uvs, idx);
  }

  // many pieces with one texture and one blend mode in one call: data = x, y, u, v, r, g, b, a for each vertex
  drawLit(tex, data, idx, blend) {
    const gl = this.gl;
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.uniform4f(this.u.uLight, 1, 1, 1, 1);
    gl.uniform1i(this.u.uFlags, 0);
    this._blend(blend);
    gl.bindVertexArray(this.litVao);
    gl.bindBuffer(gl.ARRAY_BUFFER, this.litVbo);
    gl.bufferData(gl.ARRAY_BUFFER, data, gl.DYNAMIC_DRAW);
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, idx, gl.DYNAMIC_DRAW);
    gl.drawElements(gl.TRIANGLES, idx.length, gl.UNSIGNED_SHORT, 0);
    gl.bindVertexArray(this.vao);
  }

  _blend(blend) {
    const gl = this.gl;
    switch (blend) {
      case 1: gl.blendFuncSeparate(gl.ONE, gl.ONE, gl.ZERO, gl.ONE); break;
      case 2: gl.blendFuncSeparate(gl.DST_COLOR, gl.ONE_MINUS_SRC_ALPHA, gl.ZERO, gl.ONE); break;
      case 3: gl.blendFuncSeparate(gl.ONE, gl.ONE_MINUS_SRC_COLOR, gl.ZERO, gl.ONE); break;
      default: gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    }
  }

  // later draws land only inside the polygon: it is cut into triangles and written into the stencil buffer
  clipBegin(verts) {
    const gl = this.gl;
    if (!this.hasStencil || verts.length < 6) return;
    const tris = Uint16Array.from(triangulate(verts));
    gl.enable(gl.STENCIL_TEST);
    gl.stencilMask(0xff);
    gl.clearStencil(0);
    gl.clear(gl.STENCIL_BUFFER_BIT);
    gl.colorMask(false, false, false, false);
    gl.stencilFunc(gl.ALWAYS, 1, 0xff);
    gl.stencilOp(gl.KEEP, gl.KEEP, gl.REPLACE);
    gl.uniform1i(this.u.uFlags, 0);
    gl.uniform4f(this.u.uLight, 1, 1, 1, 1);
    this._upload(verts, null, tris);
    gl.colorMask(true, true, true, true);
    gl.stencilMask(0);
    gl.stencilFunc(gl.EQUAL, 1, 0xff);
    gl.stencilOp(gl.KEEP, gl.KEEP, gl.KEEP);
    this.clipping = true;
  }

  clipEnd() {
    if (!this.clipping) return;
    this.gl.disable(this.gl.STENCIL_TEST);
    this.gl.stencilMask(0xff);
    this.clipping = false;
  }
}

// srgb: the texture unit turns the colours linear (particles.js blends in linear colour)
export function loadTexture(gl, url, srgb = false) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => {
      const tex = gl.createTexture();
      gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
      gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false);
      gl.texImage2D(gl.TEXTURE_2D, 0, srgb ? gl.SRGB8_ALPHA8 : gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, img);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      resolve({ tex, w: img.naturalWidth, h: img.naturalHeight });
    };
    img.onerror = () => reject(new Error("texture " + url));
    img.src = url;
  });
}

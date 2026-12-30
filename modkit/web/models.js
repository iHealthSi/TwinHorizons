// Draws a Live2D model from the meshes that the program worked out. Clipping: the meshes of a mask go into a picture of their own first.
class ModelView {
  constructor(canvas) {
    this.canvas = canvas; this.zoom = 1; this.pan = [0, 0]; this.speed = 1; this.time = 0; this.dead = false;
    const g = this.g = canvas.getContext("webgl2", { premultipliedAlpha: true, antialias: true, preserveDrawingBuffer: true });
    if (!g) throw new Error("This browser has no WebGL 2.");
    const vs = `#version 300 es
      in vec2 p; in vec2 t; uniform vec4 view; out vec2 uv; void main() { uv = t; gl_Position = vec4(p * view.xy + view.zw, 0., 1.); }`;
    this.plain = this.program(vs, `#version 300 es
      precision mediump float; in vec2 uv; uniform sampler2D tex; uniform sampler2D mask; uniform vec2 size; uniform float a; uniform int clip; out vec4 o;
      void main() { vec4 c = texture(tex, uv) * a; if (clip > 0) { float m = texture(mask, gl_FragCoord.xy / size).a; c *= clip == 2 ? 1. - m : m; } o = c; }`);
    this.masks = this.program(vs, `#version 300 es
      precision mediump float; in vec2 uv; uniform sampler2D tex; out vec4 o; void main() { o = vec4(texture(tex, uv).a); }`);
    this.fbo = g.createFramebuffer(); this.mask = g.createTexture(); this.points = g.createBuffer(); this.uvs = g.createBuffer(); this.indices = g.createBuffer(); this.textures = [];
    canvas.onwheel = e => { e.preventDefault(); this.zoom = Math.min(12, Math.max(.2, this.zoom * Math.exp(-e.deltaY / 700))); };
    canvas.onpointerdown = e => { canvas.setPointerCapture(e.pointerId); this.drag = [e.clientX, e.clientY]; };
    canvas.onpointermove = e => { if (!this.drag) return; const r = canvas.getBoundingClientRect(); this.pan[0] += 2 * (e.clientX - this.drag[0]) / r.width; this.pan[1] -= 2 * (e.clientY - this.drag[1]) / r.height; this.drag = [e.clientX, e.clientY]; };
    canvas.onpointerup = canvas.onpointercancel = () => this.drag = null;
    canvas.ondblclick = () => { this.zoom = 1; this.pan = [0, 0]; };
    requestAnimationFrame(t => this.tick(t));
  }
  program(v, f) {
    const g = this.g, p = g.createProgram();
    for (const [k, s] of [[g.VERTEX_SHADER, v], [g.FRAGMENT_SHADER, f]]) { const h = g.createShader(k); g.shaderSource(h, s); g.compileShader(h); if (!g.getShaderParameter(h, g.COMPILE_STATUS)) throw new Error(g.getShaderInfoLog(h)); g.attachShader(p, h); }
    g.bindAttribLocation(p, 0, "p"); g.bindAttribLocation(p, 1, "t"); g.linkProgram(p);
    const u = {}; for (const n of ["view", "tex", "mask", "size", "a", "clip"]) u[n] = g.getUniformLocation(p, n);
    return { p, u };
  }
  model(about, images) {
    const g = this.g, m = this.about = about; this.frames = null; this.box = null;
    m.at = []; let n = 0, i = 0; const uv = [], index = [];
    for (const x of m.meshes) { m.at.push({ first: n, index: i }); for (let k = 0; k < x.count; k++) uv.push(x.uv[2 * k], 1 - x.uv[2 * k + 1]); index.push(...x.index.map(v => v + n)); n += x.count; i += x.index.length; }
    m.points = n;
    g.bindVertexArray(null); g.bindBuffer(g.ARRAY_BUFFER, this.uvs); g.bufferData(g.ARRAY_BUFFER, new Float32Array(uv), g.STATIC_DRAW); g.bindBuffer(g.ELEMENT_ARRAY_BUFFER, this.indices); g.bufferData(g.ELEMENT_ARRAY_BUFFER, new Uint32Array(index), g.STATIC_DRAW);
    this.textures.forEach(t => g.deleteTexture(t));
    this.textures = images.map(im => { const t = g.createTexture(); g.bindTexture(g.TEXTURE_2D, t); g.pixelStorei(g.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true); g.pixelStorei(g.UNPACK_FLIP_Y_WEBGL, true); g.texImage2D(g.TEXTURE_2D, 0, g.RGBA, g.RGBA, g.UNSIGNED_BYTE, im); g.generateMipmap(g.TEXTURE_2D); g.texParameteri(g.TEXTURE_2D, g.TEXTURE_MIN_FILTER, g.LINEAR_MIPMAP_LINEAR); g.texParameteri(g.TEXTURE_2D, g.TEXTURE_WRAP_S, g.CLAMP_TO_EDGE); g.texParameteri(g.TEXTURE_2D, g.TEXTURE_WRAP_T, g.CLAMP_TO_EDGE); return t; });
    g.pixelStorei(g.UNPACK_FLIP_Y_WEBGL, false);
  }
  motion(floats, fps) {
    const n = this.about.meshes.length, size = 2 * n + 2 * this.about.points; this.frames = { floats, size, count: floats.length / size, fps }; this.time = 0;
    if (this.box) return;
    let b = [1e9, 1e9, -1e9, -1e9];
    this.about.meshes.forEach((x, i) => { if (floats[i] <= .02) return; const at = 2 * n + 2 * this.about.at[i].first; for (let k = 0; k < x.count; k++) { const px = floats[at + 2 * k], py = floats[at + 2 * k + 1]; b = [Math.min(b[0], px), Math.min(b[1], py), Math.max(b[2], px), Math.max(b[3], py)]; } });
    this.box = b;
  }
  tick(now) {
    if (this.dead) return; const dt = Math.min(.1, (now - (this.last || now)) / 1000); this.last = now;
    if (this.frames && this.canvas.clientWidth && !this.capturing) {
      const duration = this.frames.count / this.frames.fps;
      if (!this.paused) this.time += dt * this.speed;
      const ended = this.time >= duration;
      this.time %= duration;
      const frame = Math.floor(this.time * this.frames.fps);
      this.draw(frame);
      this.onFrame?.(frame, ended);
    }
    requestAnimationFrame(t => this.tick(t));
  }
  draw(f, width, height) {
    const g = this.g, c = this.canvas, w = width || Math.round(c.clientWidth * devicePixelRatio), h = height || Math.round(c.clientHeight * devicePixelRatio), { floats, size } = this.frames, all = this.about.meshes, n = all.length, from = f * size;
    if (c.width !== w || c.height !== h || !this.sized) { this.sized = true; c.width = w; c.height = h; g.bindTexture(g.TEXTURE_2D, this.mask); g.texImage2D(g.TEXTURE_2D, 0, g.RGBA, w, h, 0, g.RGBA, g.UNSIGNED_BYTE, null); g.texParameteri(g.TEXTURE_2D, g.TEXTURE_MIN_FILTER, g.LINEAR); g.texParameteri(g.TEXTURE_2D, g.TEXTURE_WRAP_S, g.CLAMP_TO_EDGE); g.texParameteri(g.TEXTURE_2D, g.TEXTURE_WRAP_T, g.CLAMP_TO_EDGE); g.bindFramebuffer(g.FRAMEBUFFER, this.fbo); g.framebufferTexture2D(g.FRAMEBUFFER, g.COLOR_ATTACHMENT0, g.TEXTURE_2D, this.mask, 0); g.bindFramebuffer(g.FRAMEBUFFER, null); }
    const b = this.box, s = this.zoom * 1.9 / Math.max((b[2] - b[0]) * h / w, b[3] - b[1]), view = [s * h / w, s, -(b[0] + b[2]) / 2 * s * h / w + this.pan[0], -(b[1] + b[3]) / 2 * s + this.pan[1]];
    g.viewport(0, 0, w, h); g.enable(g.BLEND); g.disable(g.CULL_FACE); g.clearColor(0, 0, 0, 0); g.clear(g.COLOR_BUFFER_BIT);
    g.bindBuffer(g.ARRAY_BUFFER, this.points); g.bufferData(g.ARRAY_BUFFER, floats.subarray(from + 2 * n, from + size), g.DYNAMIC_DRAW); g.enableVertexAttribArray(0); g.vertexAttribPointer(0, 2, g.FLOAT, false, 0, 0);
    g.bindBuffer(g.ARRAY_BUFFER, this.uvs); g.enableVertexAttribArray(1); g.vertexAttribPointer(1, 2, g.FLOAT, false, 0, 0); g.bindBuffer(g.ELEMENT_ARRAY_BUFFER, this.indices);
    const mesh = i => { g.activeTexture(g.TEXTURE0); g.bindTexture(g.TEXTURE_2D, this.textures[all[i].texture]); g.drawElements(g.TRIANGLES, all[i].index.length, g.UNSIGNED_INT, 4 * this.about.at[i].index); };
    let made = null;
    for (const i of [...all.keys()].sort((x, y) => floats[from + n + x] - floats[from + n + y])) {
      const a = floats[from + i]; if (a <= 0 || !all[i].index.length) continue;
      const clip = all[i].masks.join();
      if (clip && clip !== made) {
        g.bindFramebuffer(g.FRAMEBUFFER, this.fbo); g.clear(g.COLOR_BUFFER_BIT); g.useProgram(this.masks.p); g.uniform4fv(this.masks.u.view, view); g.uniform1i(this.masks.u.tex, 0); g.blendFunc(g.ONE, g.ONE_MINUS_SRC_ALPHA);
        for (const k of all[i].masks) mesh(k);
        g.bindFramebuffer(g.FRAMEBUFFER, null); made = clip;
      }
      const u = this.plain.u; g.useProgram(this.plain.p); g.uniform4fv(u.view, view); g.uniform1i(u.tex, 0); g.uniform1i(u.mask, 1); g.uniform2f(u.size, w, h); g.uniform1f(u.a, a); g.uniform1i(u.clip, !clip ? 0 : all[i].flags & 8 ? 2 : 1);
      g.activeTexture(g.TEXTURE1); g.bindTexture(g.TEXTURE_2D, clip ? this.mask : null);
      if (all[i].blend === 1) g.blendFuncSeparate(g.ONE, g.ONE, g.ZERO, g.ONE); else if (all[i].blend === 2) g.blendFuncSeparate(g.DST_COLOR, g.ONE_MINUS_SRC_ALPHA, g.ZERO, g.ONE); else g.blendFunc(g.ONE, g.ONE_MINUS_SRC_ALPHA);
      mesh(i);
    }
  }
  stop() { this.dead = true; this.g.getExtension("WEBGL_lose_context")?.loseContext(); }
}

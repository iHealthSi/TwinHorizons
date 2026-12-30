// The torn-clothes brush of the home screen (UI_Main.CheckPoYi / BeginPoYiTouch, 2026-12-26).
//
// The original keeps a screen-sized RenderTexture. Every 0.1 s Graphics.Blit adds 0.1 to it, multiplied by
// dist^2 / radius^2 inside a circle of radius 0.08 * screen width around the pointer (1 outside); the result is
// clamped to 1. The model's touch shader shows the main picture where the mask is 1 and the outfit's other
// (torn) picture where it is 0. The circle therefore is 0.08 of the screen width, measured in screen pixels.
//
// This is the same arithmetic for the viewer's WebGL canvas. The mask is 512 pixels wide at the canvas' aspect;
// it is an RGBA texture used through its red channel. Rows start at the bottom (gl_FragCoord.y), as in WebGL.
export const POYI_TICK = 0.1;
export const POYI_RADIUS = 0.08;
export const POYI_ARM = 0.7;              // BeginTouch is called 0.7 s after BeginPoYiTouch

export class PoYiBrush {
  constructor(gl, info) {
    this.gl = gl;
    this.time = Number(info && info.time) > 0 ? Number(info.time) : 5;
    this.active = false;                   // the checkbox is on (BeginPoYiTouch)
    this.armed = false;                    // 0.7 s done: _Touch_Able is on (BeginTouch)
    this.complete = false;
    this.touched = false;                  // the pointer is held on the girl
    this.center = null;                    // {x, y} in screen widths from the bottom-left; null: nowhere
    this.clock = 0; this.armClock = 0; this.accClock = 0; this.acc = 0;
    this.w = 0; this.h = 0; this.data = null; this.bytes = null; this.steps = 0;
    this.tex = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, this.tex);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array(4));
  }

  get visible() { return this.active && this.armed; }

  size(screenW, screenH) {
    const w = 512, h = Math.max(1, Math.round(w * screenH / Math.max(1, screenW)));
    if (w !== this.w || h !== this.h) {
      this.w = w; this.h = h;
      this.data = new Float32Array(w * h);
      this.bytes = new Uint8Array(w * h * 4);
    }
  }

  begin(screenW, screenH) {
    this.size(screenW, screenH);
    this.data.fill(0);
    this.active = true; this.armed = false; this.complete = false; this.touched = false;
    this.center = null; this.clock = 0; this.armClock = 0; this.accClock = 0; this.acc = 0; this.steps = 0;
    this.upload();
  }

  press(x, y) { if (!this.active) return; this.touched = true; this.center = { x, y }; }
  point(x, y) { if (this.touched) this.center = { x, y }; }

  release() {
    // UI_Main's pointer-up puts PoYiPosition at (-10, -10): the next ticks add 0.1 everywhere again
    this.touched = false; this.center = null; this.accClock = 0; this.acc = 0;
  }

  stop() { this.active = false; this.armed = false; this.touched = false; this.center = null; }

  // Returns true on the update in which the hold reached PoYiTime (LimitPoYi -> EndPoYiTouch + PoYiAnimation).
  update(dt) {
    if (!this.active) return false;
    if (dt > 0.25) dt = 0.25;              // a hidden tab or a debugger pause must not finish a hold in one jump
    if (!this.armed) {
      this.armClock += dt;
      if (this.armClock >= POYI_ARM) this.armed = true;
    }
    this.clock += dt;
    while (this.clock >= POYI_TICK) { this.clock -= POYI_TICK; this.stepMask(); }
    if (this.touched) {
      // LimitPoYi runs 20 times a second and adds 0.1 each time: PoYiTime 5 is about 2.5 s of holding
      this.accClock += dt;
      while (this.accClock >= 0.05) {
        this.accClock -= 0.05;
        this.acc += 0.1;
        if (this.acc >= this.time) { this.complete = true; this.stop(); return true; }
      }
    }
    return false;
  }

  stepMask() {
    const w = this.w, h = this.h, data = this.data, r2 = POYI_RADIUS * POYI_RADIUS;
    const cx = this.center ? this.center.x : -10, cy = this.center ? this.center.y : -10;
    let p = 0;
    for (let y = 0; y < h; y++) {
      const dy = (y + 0.5) / w - cy, dy2 = dy * dy;
      for (let x = 0; x < w; x++, p++) {
        const dx = (x + 0.5) / w - cx, d = dx * dx + dy2;
        const f = d <= r2 ? d / r2 : 1;
        const v = f * (data[p] + 0.1);
        data[p] = v > 1 ? 1 : v;
      }
    }
    this.steps++;
    this.upload();
  }

  upload() {
    const gl = this.gl, data = this.data, out = this.bytes;
    for (let i = 0, j = 0; i < data.length; i++, j += 4) {
      const v = (data[i] * 255 + 0.5) | 0;
      out[j] = v; out[j + 1] = v; out[j + 2] = v; out[j + 3] = 255;
    }
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, this.tex);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, this.w, this.h, 0, gl.RGBA, gl.UNSIGNED_BYTE, out);
  }

  releaseTexture() {
    if (this.tex) this.gl.deleteTexture(this.tex);
    this.tex = null; this.active = false;
  }
}

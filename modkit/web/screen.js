// Screen shapes of a title. UI_Login.prefab's CanvasScaler: reference 1280 x 720, match height
// (m_MatchWidthOrHeight 1), so on every phone the login canvas is 720 units high and 720 x (width / height) wide.
// Centre-anchored parts (the logo, the girls, the particles) keep their offsets; pictures refit:
//   fit "stretch": fill the canvas; fit "cover" (src [w, h]): fill it and keep the picture's shape (cut at the sides
//   or at the top and bottom), and with "wide" larger by aspect / wide on a wider screen; anchor [ax, ay]: x, y are offsets from that point of the frame (-0.5..0.5).
export const CANVAS_H = 720;
export const DEFAULT_ASPECT = 2340 / 1080;          // Galaxy S24+ (the frame every title was measured on)
export const SHAPES = [
  ["21:9 (Xperia 1)", 21 / 9],
  ["20:9", 20 / 9],
  ["19.5:9 (Galaxy S24+)", DEFAULT_ASPECT],
  ["18:9", 18 / 9],
  ["16:9", 16 / 9],
  ["16:10 (tablet)", 16 / 10],
  ["4:3 (iPad)", 4 / 3],
];

// Sets scene.frame for the aspect and places every image (the model's image list: copies of the scene's entries)
export function fitScene(scene, aspect, images) {
  const fh = CANVAS_H, fw = CANVAS_H * aspect;
  scene.frame = [fw, fh];
  for (const im of images) {
    if (!im.base) im.base = { x: im.x, y: im.y, w: im.w, h: im.h };
    const b = im.base;
    let { x, y, w, h } = b;
    if (im.fit === "stretch") { x = 0; y = 0; w = fw; h = fh; }
    else if (im.fit === "cover" && im.src) {
      const k = Math.max(fw / im.src[0], fh / im.src[1]) * (im.wide ? Math.max(1, aspect / im.wide) : 1);
      w = im.src[0] * k; h = im.src[1] * k;
    }
    if (im.anchor) { x = im.anchor[0] * fw + b.x; y = im.anchor[1] * fh + b.y; }
    Object.assign(im, { x, y, w, h });
  }
  return [fw, fh];
}

// The visible part of a classic viewer frame: same numbers as draw() and the pointer lookup.
export function viewportOf(box, w, h, { zoom = 1, panX = 0, panY = 0, pad = 1.04 } = {}) {
  const unit = Math.max((box.x1 - box.x0) / w, (box.y1 - box.y0) / h) * pad / zoom;
  return { w, h, unit, cx: (box.x1 + box.x0) / 2 - panX * w * unit, cy: (box.y1 + box.y0) / 2 + panY * h * unit };
}

export function screenToWorld(x, y, view) {
  return [view.cx + (x - .5) * view.w * view.unit, view.cy - (y - .5) * view.h * view.unit];
}

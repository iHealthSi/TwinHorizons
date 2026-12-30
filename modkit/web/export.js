"use strict";

function downloadMedia(blob, name) {
  const link = URL.createObjectURL(blob);
  el("a", { href: link, download: name }).click();
  setTimeout(() => URL.revokeObjectURL(link), 30000);
}

// Render at a fixed clock, independent of monitor refresh rate and encoding time.
function loopControls(canvas, filename, drawSeconds, seconds = 6) {
  const number = (value, min, max, step = 1) => el("input", { type: "number", value, min, max, step });
  const clock = value => Math.max(.1, Math.min(60, value)).toFixed(2);
  let suggested = clock(seconds);
  const duration = number(suggested, .1, 60, .01);
  let edited = false;
  duration.addEventListener("input", () => { edited = true; });
  const height = number(1600, 256, 4096, 2), fps = number(30, 5, 60);
  const field = (label, input) => el("label", { className: "row" }, label, input);
  const status = el("output", { role: "status" });
  let cancel = false;
  const stop = el("button", { hidden: true, onclick: () => { cancel = true; } }, "Cancel");
  const start = el("button", { onclick: safe(async () => {
    for (const control of [duration, height, fps]) if (!control.reportValidity()) return;
    const h = Number(height.value), rate = Number(fps.value);
    const w = Math.max(2, Math.round(h * canvas.width / canvas.height / 2) * 2);
    if (w > 4096) throw new Error("Choose a lower height. The width must fit within 4096 pixels.");
    const count = Math.max(1, Math.round(Number(duration.value) * rate));
    const buffer = el("canvas", { width: w, height: h });
    const context = buffer.getContext("2d", { willReadFrequently: true });
    let ticket;
    cancel = false; start.disabled = true; stop.hidden = false;
    status.textContent = "Starting FFmpeg…";
    try {
      ({ ticket } = await call(url("loop/start", { width: w, height: h, fps: rate, frames: count }), {}));
      for (let i = 0; i < count; i++) {
        if (cancel || !canvas.isConnected || !start.isConnected) { status.textContent = "Canceled"; return; }
        const src = await drawSeconds(i / rate, count / rate, w, h) || canvas;
        context.clearRect(0, 0, w, h);
        context.drawImage(src, 0, 0, w, h);
        const bytes = context.getImageData(0, 0, w, h).data;
        await call(url("loop/frame", { ticket, remaining: count - i }), new Blob([bytes]));
        status.textContent = "Frame " + (i + 1) + " of " + count;
      }
      stop.hidden = true;
      status.textContent = "Finishing…";
      const body = await call(url("loop/finish", { ticket }), {}, "bytes");
      ticket = null;
      downloadMedia(new Blob([body], {type: "video/webm"}), filename + ".webm");
      status.textContent = w + " × " + h + " · " + count + " frames";
    } catch (e) { status.textContent = ""; throw e; }
    finally {
      start.disabled = false; stop.hidden = true;
      if (ticket) await call(url("loop/cancel", { ticket }), {}).catch(() => {});
      await drawSeconds(null);
    }
  }) }, "Export WebM");
  const details = el("details", {}, el("summary", {}, "Export loop video"),
    el("p", { className: "dim" }, "Transparent WebM with FFmpeg. The preview sets the framing."),
    field("Seconds", duration), field("Height (px)", height), field("Frames per second", fps),
    el("div", { className: "row" }, start, stop), status);
  details.setSuggestedSeconds = value => {
    const next = clock(value);
    if (!edited) duration.value = next;
    suggested = next;
  };
  return details;
}

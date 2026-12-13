// Shows what is missing when the Cubism runtime (Core and Framework) is not installed. Asks /api/runtime.
(async () => {
  let help = "";
  try { help = (await (await fetch("/api/runtime")).json()).help || ""; } catch (e) { return; }
  if (!help) return;
  const box = document.createElement("pre");
  box.setAttribute("role", "alert");
  box.style.cssText = "margin:0;padding:12px 16px;white-space:pre-wrap;background:#4a2a2a;color:#fff;font:13px/1.5 sans-serif";
  box.textContent = "The Live2D runtime is not complete, so models cannot be drawn.\n" + help;
  document.body.prepend(box);
})();

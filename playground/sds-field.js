// The field: a slow cloud of light points behind every page. It drifts on its own, leans
// away from the pointer, and shifts as you scroll. Drawn on one canvas; no libraries.
// Respects reduced motion (one still frame), pauses when the tab is hidden, and never
// takes pointer events from the page. Each site tints it with --field-base and --field-rose.
(() => {
  if (typeof document === "undefined" || document.getElementById("sds-field")) return;
  const canvas = document.createElement("canvas");
  canvas.id = "sds-field";
  canvas.setAttribute("aria-hidden", "true");
  document.body.prepend(canvas);
  const ctx = canvas.getContext("2d", { alpha: true });
  if (!ctx) return;

  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  let w = 0, h = 0, dpr = 1, pts = [], raf = 0, t0 = performance.now();
  const ptr = { x: -9999, y: -9999, tx: -9999, ty: -9999, on: false };

  // Deterministic random, so the composition is the same on every visit.
  let seed = 20270101;
  const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
  const gauss = () => (rnd() + rnd() + rnd() + rnd() - 2) / 2;

  // Each "fan" is a burst of rays from an origin, dense at the root and scattering outward.
  function build() {
    seed = 20270101;
    pts = [];
    const area = w * h;
    const budget = Math.round(Math.min(15000, Math.max(3000, area / 95)));
    const fans = [
      { x: 0.86, y: 0.26, a: 2.65, spread: 1.15, len: 0.62, share: 0.42 },
      { x: 0.2, y: 0.98, a: -1.25, spread: 0.8, len: 0.55, share: 0.3 },
      { x: 0.52, y: 0.5, a: 0.4, spread: 6.28, len: 0.9, share: 0.28 },
    ];
    const unit = Math.max(w, h);
    for (const f of fans) {
      const n = Math.round(budget * f.share);
      const rays = f.spread > 6 ? 46 : 18;
      for (let i = 0; i < n; i += 1) {
        const ray = Math.floor(rnd() * rays);
        const base = f.a + (ray / (rays - 1) - 0.5) * f.spread;
        const r = Math.pow(rnd(), f.spread > 6 ? 0.9 : 1.7) * f.len * unit;
        const scatter = (0.004 + (r / unit) * 0.11) * (f.spread > 6 ? 0.35 : 1);
        const ang = base + gauss() * scatter;
        pts.push({
          hx: f.x * w + Math.cos(ang) * r + gauss() * 3,
          hy: f.y * h + Math.sin(ang) * r + gauss() * 3,
          x: 0, y: 0, vx: 0, vy: 0,
          ph: rnd() * 6.283, sp: 0.15 + rnd() * 0.5, amp: 2 + rnd() * 9,
          size: rnd() < 0.12 ? 1.8 : 1.15,
          alpha: (f.spread > 6 ? 0.3 : 0.9) * (0.35 + rnd() * 0.65) * (1 - (r / (f.len * unit)) * 0.55),
          rose: rnd() < 0.1,
          depth: 0.3 + rnd() * 0.7,
        });
      }
    }
    for (const p of pts) { p.x = p.hx; p.y = p.hy; }
  }

  function resize() {
    dpr = Math.min(2, window.devicePixelRatio || 1);
    w = window.innerWidth; h = window.innerHeight;
    canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    build();
    if (still) frame(performance.now());
  }

  // Colours come from the page: each site sets its own hue with --field-base and --field-rose
  // ("r,g,b"), so the light matches its accent. Read once per theme change, not every frame.
  let palette = null;
  function colours() {
    if (palette) return palette;
    const root = document.documentElement;
    const light = root.dataset.theme === "light";
    const css = getComputedStyle(root);
    const rgb = (name, fallback) => {
      const v = css.getPropertyValue(name).replace(/\s+/g, "");
      return /^\d{1,3},\d{1,3},\d{1,3}$/.test(v) ? v : fallback;
    };
    palette = light
      ? { base: rgb("--field-base", "11,11,36"), rose: rgb("--field-rose", "163,87,63"), gain: 0.55 }
      : { base: rgb("--field-base", "214,218,255"), rose: rgb("--field-rose", "224,165,144"), gain: 1 };
    return palette;
  }

  function frame(now) {
    const t = (now - t0) / 1000;
    const c = colours();
    const scroll = window.scrollY || 0;
    ptr.x += (ptr.tx - ptr.x) * 0.12; ptr.y += (ptr.ty - ptr.y) * 0.12;
    ctx.clearRect(0, 0, w, h);
    const R = 150, R2 = R * R;
    let lastStyle = "";
    for (const p of pts) {
      // Home position breathes slowly and slides with scroll, nearer points further.
      const tx = p.hx + Math.cos(t * p.sp + p.ph) * p.amp;
      const ty = p.hy + Math.sin(t * p.sp * 0.8 + p.ph) * p.amp - scroll * 0.06 * p.depth;
      if (ptr.on) {
        const dx = p.x - ptr.x, dy = p.y - ptr.y, d2 = dx * dx + dy * dy;
        if (d2 < R2 && d2 > 0.01) {
          const d = Math.sqrt(d2), force = (1 - d / R) * 2.6;
          // Push away and swirl a little, like a hand through dust.
          p.vx += (dx / d) * force - (dy / d) * force * 0.45;
          p.vy += (dy / d) * force + (dx / d) * force * 0.45;
        }
      }
      p.vx += (tx - p.x) * 0.018; p.vy += (ty - p.y) * 0.018;
      p.vx *= 0.9; p.vy *= 0.9;
      p.x += p.vx; p.y += p.vy;
      if (p.x < -4 || p.x > w + 4 || p.y < -4 || p.y > h + 4) continue;
      const tw = 0.75 + 0.25 * Math.sin(t * 1.7 + p.ph * 3);
      const a = Math.min(1, p.alpha * tw * c.gain);
      const style = `rgba(${p.rose ? c.rose : c.base},${a.toFixed(2)})`;
      if (style !== lastStyle) { ctx.fillStyle = style; lastStyle = style; }
      ctx.fillRect(p.x, p.y, p.size, p.size);
    }
    if (!still) raf = requestAnimationFrame(frame);
  }

  addEventListener("pointermove", (e) => {
    ptr.tx = e.clientX; ptr.ty = e.clientY;
    if (!ptr.on) { ptr.x = ptr.tx; ptr.y = ptr.ty; ptr.on = true; }
  }, { passive: true });
  addEventListener("pointerleave", () => { ptr.on = false; });
  document.addEventListener("pointerleave", () => { ptr.on = false; });
  let rz = 0;
  addEventListener("resize", () => { clearTimeout(rz); rz = setTimeout(resize, 120); });
  document.addEventListener("visibilitychange", () => {
    cancelAnimationFrame(raf);
    if (!document.hidden && !still) raf = requestAnimationFrame(frame);
  });
  new MutationObserver(() => { palette = null; if (still) frame(performance.now()); }).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });

  resize();
  if (!still) raf = requestAnimationFrame(frame);
})();

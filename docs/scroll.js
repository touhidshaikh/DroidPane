// Everything that moves with scrolling, and the small things to try out. All text is on the page without it.
{
  const $ = (id) => document.getElementById(id), NS = "http://www.w3.org/2000/svg";
  const calm = matchMedia("(prefers-reduced-motion:reduce)").matches;
  const clamp = (v, a = 0, b = 1) => Math.max(a, Math.min(b, v));
  const ease = (t) => t * t * (3 - 2 * t);
  const part = (p, from, to) => ease(clamp((p - from) / (to - from))); // 0..1 while p goes from..to

  // ---- the story: one drawing, five steps, driven by the scroll position
  const steps = [...document.querySelectorAll("#story li")], stage = $("stage");
  const cable = $("cable"), len = cable.getTotalLength(), pen = $("pen"), line = $("penline"), plen = line.getTotalLength();
  cable.style.strokeDasharray = `${len} ${len}`;
  line.style.strokeDasharray = `${plen} ${plen}`;
  // window: [start x, y, end x, y] on the shared desktop; the tablet begins at x = 440
  const glide = { w1: [22, 24, 22, 24], w2: [150, 58, 452, 14], w3: [84, 118, 120, 96], w4: [232, 128, 270, 150] };
  const packets = [...$("packets").children];
  const move = (el, x, y, more = "") => el.setAttribute("transform", `translate(${x.toFixed(1)} ${y.toFixed(1)})${more}`);

  function tell(p) {
    const plug = part(p, .25, .9), lit = part(p, .8, 1.05), over = part(p, 1.25, 1.95), draw = part(p, 2.3, 3.05), safe = part(p, 3.3, 3.8);
    cable.style.strokeDashoffset = len * (1 - plug);
    move($("tablet3"), 40 * (1 - plug), 30 * (1 - plug), ` rotate(${(7 * (1 - plug)).toFixed(2)} 600 380)`);
    $("lit").style.opacity = lit;
    for (const [id, [x0, y0, x1, y1]] of Object.entries(glide)) {
      move($(id), x0 + (x1 - x0) * over, y0 + (y1 - y0) * over - Math.sin(over * Math.PI) * (id === "w2" ? 14 : 0));
    }
    // the drawing window opens on the tablet, the pen draws, then steps aside
    const open = part(p, 2.05, 2.35);
    $("pad").style.opacity = open;
    line.style.strokeDashoffset = plen * (1 - draw);
    const at = line.getPointAtLength(plen * draw), away = part(p, 3.1, 3.4);
    pen.style.opacity = open * (1 - away);
    move(pen, at.x + 40 * (1 - open) + 60 * away, at.y - 40 * (1 - open) - 50 * away);
    $("lock").style.opacity = safe;
    move($("lock"), 0, -14 * (1 - safe));
    $("shackle").setAttribute("transform", `translate(0 ${(-7 * (1 - part(p, 3.6, 3.95))).toFixed(1)})`);
    packets.forEach((c, i) => {
      const t = (p * .9 + i / packets.length) % 1, q = cable.getPointAtLength(len * t);
      c.setAttribute("cx", q.x); c.setAttribute("cy", q.y);
      c.style.opacity = plug > .98 ? Math.sin(t * Math.PI) : 0;
    });
    steps.forEach((s, i) => s.classList.toggle("now", Math.round(p) === i));
  }
  function progress() {
    const narrow = innerWidth <= 860, focus = narrow ? innerHeight * .36 + stage.getBoundingClientRect().bottom * .64 : innerHeight / 2;
    const mid = steps.map((s) => { const r = s.getBoundingClientRect(); return (r.top + r.bottom) / 2; });
    if (mid[0] >= focus) return 0;
    for (let i = 1; i < mid.length; i++) if (mid[i] >= focus) return i - 1 + (focus - mid[i - 1]) / (mid[i] - mid[i - 1]);
    return mid.length - 1;
  }

  const bar = $("bar"), back = [...document.querySelectorAll("[data-drift]")];
  let waiting = false;
  function onScroll() {
    waiting = false;
    const all = document.documentElement.scrollHeight - innerHeight;
    bar.style.transform = `scaleX(${all > 0 ? clamp(scrollY / all) : 0})`;
    const p = progress();
    tell(calm ? Math.round(p) : p);
    if (calm) return;
    for (const e of back) {
      const r = e.parentElement.getBoundingClientRect();
      if (r.bottom > -200 && r.top < innerHeight + 200) {
        const k = e.dataset.drift.split(",").map(Number); // sideways, down: pixels per pixel scrolled
        const s = e.closest(".hero") ? scrollY : innerHeight - r.top;
        e.style.transform = `translate3d(${(s * k[0]).toFixed(1)}px,${(s * k[1]).toFixed(1)}px,0)`;
      }
    }
  }
  const ask = () => { if (!waiting) { waiting = true; requestAnimationFrame(onScroll); } };
  addEventListener("scroll", ask, { passive: true });
  addEventListener("resize", ask);
  onScroll();

  // ---- where the tablet stands: drag screen 2 around screen 1
  {
    const map = $("map"), t = $("two"), out = $("where");
    const M = { x: 130, y: 70, w: 140, h: 88 }, T = { w: 92, h: 58 };
    const sides = {
      right: [M.x + M.w + 4, M.y + M.h - T.h, "Right of your monitor. Windows leave through the right edge."],
      left: [M.x - T.w - 4, M.y + M.h - T.h, "Left of your monitor. Windows leave through the left edge."],
      below: [M.x + (M.w - T.w) / 2, M.y + M.h + 4, "Below your monitor. Good for a tablet lying on the desk."],
      above: [M.x + (M.w - T.w) / 2, M.y - T.h - 4, "Above your monitor. Good for a tablet on a wall or arm."],
    };
    let pos = [0, 0];
    const put = (x, y) => { pos = [x, y]; t.style.transform = `translate(${x}px,${y}px)`; };
    const snap = (side) => { t.classList.add("snap"); put(sides[side][0], sides[side][1]); out.textContent = sides[side][2]; };
    snap("right");
    t.onpointerdown = (e) => {
      e.preventDefault(); t.focus({ preventScroll: true });
      t.setPointerCapture(e.pointerId); t.classList.remove("snap");
      const k = 400 / map.getBoundingClientRect().width, a = [e.clientX, e.clientY, ...pos];
      t.onpointermove = (m) => put(clamp(a[2] + (m.clientX - a[0]) * k, 0, 400 - T.w), clamp(a[3] + (m.clientY - a[1]) * k, 0, 230 - T.h));
      t.onpointerup = t.onpointercancel = () => {
        t.onpointermove = t.onpointerup = t.onpointercancel = null;
        const near = Object.keys(sides).sort((p, q) => Math.hypot(pos[0] - sides[p][0], pos[1] - sides[p][1]) - Math.hypot(pos[0] - sides[q][0], pos[1] - sides[q][1]));
        snap(near[0]);
      };
    };
    t.onkeydown = (e) => {
      const s = { ArrowRight: "right", ArrowLeft: "left", ArrowDown: "below", ArrowUp: "above" }[e.key];
      if (s) { e.preventDefault(); snap(s); }
    };
  }

  // ---- the connection: the picture gets coarser, never late
  {
    const c = $("net"), g = c.getContext("2d"), small = document.createElement("canvas"), s = small.getContext("2d");
    const slider = $("signal"), out = $("rate");
    const levels = [[2, 34, "Very weak"], [3, 50, "Weak"], [5, 80, "Fair"], [7, 130, "Good"], [10, 400, "Strong"]]; // Mbit/s: the Balanced preset; width of the drawn picture
    let seen = false, t = 1.2;
    const scene = () => {
      const [, w] = levels[slider.value], h = Math.round(w * .5);
      small.width = w; small.height = h;
      s.scale(w / 400, h / 200);
      s.fillStyle = "#ffb38a"; s.fillRect(0, 0, 400, 200);
      s.fillStyle = "#fff1c9"; s.beginPath(); s.arc(290, 70, 28, 0, 7); s.fill();
      const hills = (y, a, f, v, col) => {
        s.fillStyle = col; s.beginPath(); s.moveTo(0, 200);
        for (let x = 0; x <= 400; x += 8) s.lineTo(x, y + a * Math.sin((x + t * v) / f) + a * .5 * Math.sin((x + t * v) / f * 2.3));
        s.lineTo(400, 200); s.fill();
      };
      hills(118, 16, 46, 14, "#8a5fc0"); hills(146, 11, 34, 34, "#3b3f97");
      const y = 86 + 10 * Math.sin(t * 1.7), x = 130 + 14 * Math.sin(t * .6); // a balloon
      s.fillStyle = "#e4483f"; s.beginPath(); s.arc(x, y, 25, 0, 7); s.fill();
      s.beginPath(); s.moveTo(x - 20, y + 15); s.lineTo(x, y + 43); s.lineTo(x + 20, y + 15); s.fill();
      s.fillStyle = "#fff1c9"; s.beginPath(); s.ellipse(x, y, 8, 25, 0, 0, 7); s.fill();
      s.fillStyle = "#5a2d1c"; s.fillRect(x - 7, y + 45, 14, 10);
      hills(174, 8, 28, 70, "#1c2460");
      const d = Math.min(2, devicePixelRatio || 1), cw = Math.round(c.clientWidth * d);
      if (c.width !== cw) { c.width = cw; c.height = Math.round(cw / 2); }
      g.imageSmoothingEnabled = w > 300;
      g.drawImage(small, 0, 0, c.width, c.height);
    };
    let last = 0;
    const loop = (now) => {
      if (!seen) return;
      t += Math.min(.05, (now - last) / 1000); last = now;
      scene(); requestAnimationFrame(loop);
    };
    slider.oninput = () => {
      const [m, , name] = levels[slider.value];
      out.textContent = `${name} connection: ${m} Mbit/s, still on time`;
      slider.setAttribute("aria-valuetext", out.textContent);
      scene();
    };
    slider.oninput();
    const watchNet = new IntersectionObserver(([e]) => {
      const was = seen; seen = e.isIntersecting && !calm;
      if (seen && !was) { last = performance.now(); requestAnimationFrame(loop); }
    });
    watchNet.observe(c);
    const sizeNet = new ResizeObserver(scene); sizeNet.observe(c);
  }

  // ---- clipboard
  {
    const a = $("clipA"), b = $("clipB"), go = $("clipGo"), chip = $("chip");
    let toTablet = true;
    go.onclick = () => {
      const from = toTablet ? a : b, to = toTablet ? b : a, text = from.value.trim() || "Hello";
      const done = () => { to.value = text; chip.hidden = true; toTablet = !toTablet; go.textContent = toTablet ? "Copy to the tablet" : "Copy to the computer"; go.disabled = false; };
      if (calm || !chip.animate) return done();
      go.disabled = true;
      chip.textContent = text.slice(0, 18); chip.hidden = false;
      const box = chip.parentElement.getBoundingClientRect(), mid = (e) => { const r = e.getBoundingClientRect(); return [r.left - box.left + r.width / 2, r.top - box.top + r.height / 2]; };
      const [x0, y0] = mid(from), [x1, y1] = mid(to), tr = (x, y, k) => ({ transform: `translate(${x}px,${y}px) translate(-50%,-50%) scale(${k})` });
      chip.animate([tr(x0, y0, .8), tr((x0 + x1) / 2, (y0 + y1) / 2 - 34, 1.1), tr(x1, y1, .8)], { duration: 650, easing: "ease-in-out" }).onfinish = done;
    };
  }

  // ---- Raspberry Pi: your own code in the command, and a terminal that plays it
  {
    const field = $("mycode"), term = $("term"), pi = $("pidesk"), again = $("play2"), hint = $("codehint");
    const code = () => (/^\d{6}$/.test(field.value) ? field.value : "482913");
    const cmd = () => `droidpane serve --code ${code()}`;
    const lines = () => [`pi@raspberrypi:~ $ ${cmd()}`, "", "DroidPane is ready: mirroring this computer's desktop", "",
      "  Address        192.168.1.20", "  Port           7532", `  Pairing code   ${code()}  (your code, stays valid)`];
    let timer = 0;
    const show = () => { clearTimeout(timer); term.textContent = lines().join("\n"); pi.classList.add("up"); };
    const play = () => {
      if (calm) return show();
      clearTimeout(timer); pi.classList.remove("up");
      const [first, ...rest] = lines(), start = first.indexOf("$") + 2;
      let n = start;
      const type = () => {
        term.textContent = `${first.slice(0, n)}\u2588`;
        if (n++ < first.length) { timer = setTimeout(type, 38); return; }
        let k = 0;
        const print = () => {
          term.textContent = [first, ...rest.slice(0, k)].join("\n");
          if (k++ < rest.length) timer = setTimeout(print, 130); else timer = setTimeout(show, 350);
        };
        timer = setTimeout(print, 500);
      };
      type();
    };
    const easy = (v) => /^(\d)\1{5}$/.test(v) || "0123456789012345".includes(v) || "9876543210987654".includes(v);
    field.oninput = () => {
      field.value = field.value.replace(/\D/g, "");
      const v = field.value, full = v.length === 6;
      hint.textContent = !v ? "Six digits. Nothing you type here leaves this page." : !full ? `${6 - v.length} more` :
        easy(v) ? "That one is easy to guess. Better choose another." : "Your commands below use this code now.";
      document.querySelectorAll("[data-code]").forEach((e) => { e.textContent = code(); });
      show();
    };
    again.onclick = play;
    show();
    let played = false;
    const watchPi = new IntersectionObserver(([e]) => { if (e.isIntersecting && !played) { played = true; watchPi.disconnect(); if (document.activeElement !== field) play(); } }, { threshold: .7 });
    watchPi.observe(term);
  }
}

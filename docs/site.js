// Shared by all pages: footer, links from config.js, and the newest release from GitHub.
{
  const $$ = (s) => document.querySelectorAll(s);
  const host = location.hostname.match(/^([\w-]+)\.github\.io$/i);
  const folder = location.pathname.split("/")[1];
  const repo = SITE.repo || (host && folder && !folder.includes(".") ? `${host[1]}/${folder}` : "");

  document.querySelector("footer").innerHTML = `<div class="in">
    <div><p>DroidPane for Linux, Windows and Mac is free software under the GNU GPL, version 3 or later, and comes without any warranty. The Android app has its own licence.</p>
    <p>Android and Google Play are trademarks of Google LLC. Windows is a trademark of Microsoft. Mac and macOS are trademarks of Apple Inc. Linux is a registered trademark of Linus Torvalds. DroidPane is not connected with or endorsed by them.</p>
    <p>Published by <span data-publisher></span></p></div>
    <div><a href="index.html#download">Download</a><a href="index.html#features">Features</a><a href="index.html#pi-live">Raspberry Pi</a><a href="index.html#test" data-test>Become a tester</a></div>
    <div><a href="guide.html">Setup guide</a><a href="support.html">Support</a><a data-repo="">Source code</a><a data-repo="/releases">All versions</a></div>
    <div><a href="privacy.html">Privacy policy</a><a href="terms.html">Terms of use</a><a href="legal.html">Licences and legal</a>${SITE.ga ? '<button type="button" id="choice">Analytics choice</button>' : ""}</div></div>`;

  const store = { get(k) { try { return localStorage.getItem(`dp.${k}`); } catch { return null; } }, set(k, v) { try { localStorage.setItem(`dp.${k}`, v); } catch {} } };
  const test = SITE.tester || {};
  $$("[data-test]").forEach((e) => { e.hidden = !test.enabled; });
  $$("[data-ga]").forEach((e) => { e.hidden = !!SITE.ga !== (e.dataset.ga === "on"); });

  const fill = (sel, value, missing) => $$(sel).forEach((e) => {
    e.textContent = value || missing;
    e.classList.toggle("unset", !value);
  });
  fill("[data-publisher]", SITE.publisher, "add your name in config.js");
  fill("[data-email]", SITE.email, "add your email in config.js");
  $$("[data-ads]").forEach((e) => { e.hidden = SITE.ads !== (e.dataset.ads === "on"); });

  $$("[data-repo]").forEach((a) => {
    if (repo) a.href = `https://github.com/${repo}${a.dataset.repo}`;
    else a.title = "Set the GitHub repository in config.js";
  });
  const play = document.getElementById("play");
  if (play && !SITE.released && test.enabled) play.hidden = true;
  else if (play && SITE.playUrl && SITE.released) {
    play.href = SITE.playUrl;
    play.textContent = "Get it on Google Play";
    play.removeAttribute("aria-disabled");
  }

  const film = document.getElementById("film");
  if (film && SITE.video) { film.hidden = false; document.getElementById("video").src = SITE.video; }

  // a copy button on every command
  const copy = (text, b) => {
    const was = b.textContent, say = (t) => { b.textContent = t; setTimeout(() => { b.textContent = was; }, 1600); };
    (navigator.clipboard ? navigator.clipboard.writeText(text) : Promise.reject()).then(() => say("Copied"), () => say("Select it"));
  };
  $$(".pane pre").forEach((p) => {
    const text = document.createElement("span"), b = document.createElement("button");
    text.append(...p.childNodes); b.type = "button"; b.textContent = "Copy";
    p.classList.add("cp"); p.append(text, b);
    b.onclick = () => copy(text.textContent, b);
  });

  const files = [...$$("[data-file]")];
  if (files.length) {
    const label = (f, text) => { f.querySelector("span").textContent = text; };
    for (const f of files) {
      if (repo) f.href = `https://github.com/${repo}/releases/latest`;
      else { f.setAttribute("aria-disabled", "true"); label(f, "soon"); }
    }
    if (repo) {
      fetch(`https://api.github.com/repos/${repo}/releases/latest`)
        .then((r) => (r.ok ? r.json() : Promise.reject(r.status)))
        .then((rel) => {
          for (const f of files) {
            const a = rel.assets.find((x) => new RegExp(f.dataset.file).test(x.name));
            if (!a) { if (!("optional" in f.dataset)) label(f, "not in this release"); continue; }
            if ("optional" in f.dataset) f.parentElement.hidden = false;
            f.href = a.browser_download_url;
            label(f, `${(a.size / 1e6).toFixed(a.size < 1e7 ? 1 : 0)} MB`);
          }
          const day = new Date(rel.published_at).toLocaleDateString(undefined, { dateStyle: "long" });
          const p = document.getElementById("rel"), link = p.querySelector("a");
          link.href = rel.html_url;
          p.prepend(`Version ${rel.tag_name.replace(/^v/, "")}, ${day}. `);
        })
        .catch(() => {}); // no release yet, or GitHub is unreachable: the buttons open the release page
    }
  }

  // ---- testers
  const $ = (id) => document.getElementById(id);
  if (test.enabled && $("join")) {
    $("join").href = test.join;
    if (test.group) $("group").href = test.group;
    else document.querySelector("[data-group]").hidden = true;
    const hero = $("heroApp");
    if (!SITE.released) { hero.textContent = "Test the tablet app"; hero.href = "#test"; }

    const day = 864e5, midnight = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate());
    const showDays = () => {
      const [y, m, d] = (store.get("joined") || "").split("-").map(Number), from = y ? new Date(y, m - 1, d) : null;
      const gone = from ? Math.max(0, Math.round((midnight(new Date()) - from) / day)) : 0;
      $("days").innerHTML = Array.from({ length: 14 }, (_, i) => `<i${from && i < gone ? ' class="on"' : ""}></i>`).join("");
      if (!from) return;
      const end = new Date(y, m - 1, d + 14);
      $("until").textContent = gone >= 14 ? "14 days done. Thank you! You can stay as long as you like." :
        `Please stay until ${end.toLocaleDateString(undefined, { day: "numeric", month: "long" })}. ${14 - gone} ${gone === 13 ? "day" : "days"} to go.`;
      $("joined").textContent = "Start again from today";
    };
    $("joined").onclick = () => { const n = new Date(); store.set("joined", `${n.getFullYear()}-${n.getMonth() + 1}-${n.getDate()}`); showDays(); };
    showDays();

    const tries = ["Pair by QR code, then connect again without it", "Drag a window over and arrange the tablet in your display settings", "Connect over USB and over Wi-Fi, and compare", "Type, scroll and right-click by touch", "Copy text on one device and paste it on the other", "Use it for real work for at least half an hour", "Lock the tablet, or let the computer sleep, and connect again", "Turn the Wi-Fi off and on while connected"];
    const done = new Set((store.get("tried") || "").split(",").filter(Boolean));
    document.querySelector("#trylist ul").innerHTML = tries.map((t, i) => `<li><label><input type="checkbox" id="try${i}"${done.has(String(i)) ? " checked" : ""}><span>${t}</span></label></li>`).join("");
    document.querySelector("#trylist ul").onchange = (e) => {
      const i = e.target.id.slice(3);
      if (e.target.checked) done.add(i); else done.delete(i);
      store.set("tried", [...done].join(","));
    };
  }

  // ---- small cards in the corner: the analytics question, and the invitation that shows once
  const card = (html, label) => { const a = document.createElement("aside"); a.className = "pop"; a.setAttribute("aria-label", label); a.innerHTML = html; a.hidden = true; document.body.append(a); return a; };
  const ask = SITE.ga && card('<p>May this site count your visit with Google Analytics? It sets cookies. The site works the same either way. <a href="privacy.html#website">What is collected</a></p><div class="acts"><button class="go" type="button" data-a="yes">Allow</button><button class="line" type="button" data-a="no">No thanks</button></div>', "Analytics choice");
  const quiet = /(privacy|terms|legal|404|support)(\.html)?$/.test(location.pathname);
  const invite = test.enabled && test.popup && !quiet && !store.get("invited") &&
    card('<img src="icon.png" alt=""><h2>Help test DroidPane</h2><p>Get the tablet app from Google Play before its public release, and tell us what to improve.</p><div class="acts"><a class="btn go" href="index.html#test" data-ev="tester_invite">Become a tester</a><button class="line" type="button">No thanks</button></div>', "Invitation to test");
  const greet = () => { if (invite) setTimeout(() => { if ((ask && !ask.hidden) || store.get("invited") || location.hash === "#test") return; store.set("invited", 1); invite.hidden = false; }, 9000); };
  if (invite) {
    invite.onclick = (e) => { if (e.target.closest("a,button")) invite.hidden = true; };
    addEventListener("keydown", (e) => { if (e.key === "Escape") invite.hidden = true; });
  }
  // Google Analytics is loaded only after a yes. Browsers that send Global Privacy Control are not asked.
  const track = (n) => { if (window.gtag && store.get("ga") === "yes") gtag("event", n); };
  if (ask) {
    const start = () => {
      window[`ga-disable-${SITE.ga}`] = false;
      if (window.gtag) return;
      window.dataLayer = []; window.gtag = function () { dataLayer.push(arguments); };
      gtag("consent", "default", { ad_storage: "denied", ad_user_data: "denied", ad_personalization: "denied", analytics_storage: "granted" });
      gtag("js", new Date()); gtag("config", SITE.ga, { allow_google_signals: false, allow_ad_personalization_signals: false });
      const s = document.createElement("script"); s.async = true; s.src = `https://www.googletagmanager.com/gtag/js?id=${SITE.ga}`; document.head.append(s);
    };
    const forget = () => {
      window[`ga-disable-${SITE.ga}`] = true;
      for (const c of document.cookie.split(";")) {
        const n = c.split("=")[0].trim(), h = location.hostname.split(".");
        if (/^_ga/.test(n)) for (let i = -1; i < h.length - 1; i++) document.cookie = `${n}=;max-age=0;path=/${i < 0 ? "" : `;domain=${h.slice(i).join(".")}`}`;
      }
    };
    if (store.get("ga") === "yes") start();
    else if (store.get("ga") !== "no" && !navigator.globalPrivacyControl) ask.hidden = false;
    ask.onclick = (e) => { const b = e.target.closest("button"); if (!b) return; store.set("ga", b.dataset.a); ask.hidden = true; if (b.dataset.a === "yes") start(); else forget(); greet(); };
    $("choice").onclick = () => { if (invite) invite.hidden = true; ask.hidden = false; ask.querySelector("button").focus(); };
  }
  greet();
  document.addEventListener("click", (e) => { const b = e.target.closest("[data-ev]"); if (b) track(b.dataset.ev); });

  // ---- support page
  if ($("out")) {
    const boxes = [...$$("#faq details")];
    $("ask").oninput = () => {
      const words = $("ask").value.toLowerCase().split(/\s+/).filter(Boolean);
      let n = 0;
      for (const d of boxes) { const hit = words.every((w) => d.textContent.toLowerCase().includes(w)); d.hidden = !hit; d.open = hit && words.length > 0 && $("ask").value.length > 2; n += hit; }
      $("none").hidden = n > 0;
    };
    const rows = [["Device", "r-dev"], ["Android", "r-android"], ["Computer", "r-pc"], ["Versions", "r-ver"], ["Connection", "r-link"]];
    const write = () => {
      const what = $("r-what").value.trim(), t = `DroidPane report\n${rows.map(([n, i]) => `${n}: ${$(i).value.trim() || "-"}`).join("\n")}\n\n${what || "(what happened)"}`;
      $("out").textContent = t;
      const title = what.split("\n")[0].slice(0, 70) || "DroidPane report";
      $("r-mail").href = `mailto:${SITE.email}?subject=${encodeURIComponent(`DroidPane: ${title}`)}&body=${encodeURIComponent(t)}`;
      if (repo) $("r-git").href = `https://github.com/${repo}/issues/new?title=${encodeURIComponent(title)}&body=${encodeURIComponent(t.slice(0, 5000))}`;
    };
    $$("main input,main textarea,main select").forEach((e) => e.addEventListener("input", write));
    $("r-copy").onclick = () => copy($("out").textContent, $("r-copy"));
    write();
  }

  const tabs = [...$$("[role=tab]")];
  if (tabs.length) {
    const pick = (t, focus) => {
      for (const x of tabs) {
        x.setAttribute("aria-selected", x === t);
        x.tabIndex = x === t ? 0 : -1;
        document.getElementById(x.getAttribute("aria-controls")).hidden = x !== t;
      }
      if (focus) t.focus();
    };
    tabs.forEach((t, i) => {
      t.onclick = () => pick(t);
      t.onkeydown = (e) => {
        const d = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
        if (d) pick(tabs[(i + d + tabs.length) % tabs.length], true);
      };
    });
    const ua = navigator.userAgent, phone = /Android|iPhone|iPad/.test(ua) || (/Mac/.test(ua) && navigator.maxTouchPoints > 1);
    const mine = phone ? "" : /Windows/.test(ua) ? "windows" : /Mac/.test(ua) ? "mac" : /Linux|X11/.test(ua) ? "linux" : "";
    pick(document.getElementById(`t-${mine || "windows"}`));
    $$("[data-pick]").forEach((a) => a.addEventListener("click", () => pick(document.getElementById(`t-${a.dataset.pick}`))));
    if (phone) {
      const b = document.getElementById("share");
      document.getElementById("onphone").hidden = false;
      if (!navigator.share) b.textContent = "Copy the link";
      b.onclick = () => (navigator.share ? navigator.share({ title: "DroidPane", url: location.href.split("#")[0] }).catch(() => {}) : copy(location.href.split("#")[0], b));
    }
    if (mine) document.getElementById("heroGet").textContent = { windows: "Download for Windows", mac: "Download for Mac", linux: "Download for Linux" }[mine];
  }
}

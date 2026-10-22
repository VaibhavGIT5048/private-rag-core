"use strict";
/* Guided tutorial for the sample workspace (demo.html only; the real workspace never loads this file).
   A dimmed overlay highlights one feature at a time with a short card. It walks the library
   (upload, folders, files) and then a document conversation (chat, citations, the original,
   notes, audio overview). It runs on first visit and is replayed from the "See tutorial" button.
   It only clicks things that exist in the sample workspace, and a step whose target is missing
   shows its card without a highlight instead of stopping. */
(() => {
  const SEEN = "citely.tutorial.seen";      // set once the tutorial was finished or skipped
  const STEP = "citely.tutorial.step";      // sessionStorage: step to resume after a page change
  const kv = (area) => ({
    get(k) { try { return area.getItem(k); } catch { return null; } },
    set(k, v) { try { area.setItem(k, v); } catch { /* storage blocked: the tutorial still works for this visit */ } },
    del(k) { try { area.removeItem(k); } catch { /* ignore */ } },
  });
  const local = kv(window.localStorage), session = kv(window.sessionStorage);
  const $ = (selector, root = document) => root.querySelector(selector);
  const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const reduced = window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;
  const currentView = () => (new URLSearchParams(location.search).has("desk") ? "desk" : "library");
  const SAMPLE_DESK = "demo.html?desk=annual&space=org";
  const LIBRARY = "demo.html";

  async function until(find, ms = 5000) {
    const end = Date.now() + ms;
    for (;;) { const found = find(); if (found) return found; if (Date.now() > end) return null; await wait(80); }
  }
  const click = (el) => { if (el) el.click(); return !!el; };
  const closeMenus = () => document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));

  // Each step: where it applies, what it points at, what it says, and what happens when "Next" is pressed.
  const steps = [
    { id: "welcome", centered: true, eyebrow: "WELCOME TO CITELY", title: "Welcome to Citely.",
      body: "This is a sample workspace with prepared files, so you can explore freely. Nothing here is uploaded or saved to an account. Follow a few short steps, or skip and look around." },
    { id: "upload", view: "library", target: "[data-upload]", title: "Add your files",
      body: "Upload PDFs, Word, Excel, PowerPoint, text and more. Citely reads each one and keeps the original. In this sample you choose from prepared files." },
    { id: "folders", view: "library", target: "[data-new-folder]", title: "Group sources into folders",
      body: "Collect related files in a folder, then ask one question across the whole folder. Only the files an answer cites are shown." },
    { id: "files", view: "library", target: () => $(".lx-item[data-file-id]") || $("[data-open]"), title: "Every file, at a glance",
      body: "Type, folder and status for each source. Open one to start a conversation about it.",
      // Opening the sample conversation reloads the page, so remember which step comes next.
      next: async () => { session.set(STEP, "4"); location.assign(SAMPLE_DESK); return "reload"; } },
    { id: "chat", view: "desk", target: () => $(".dx-box"), title: "Ask in plain language",
      body: "Answers come only from your files. We'll ask a suggested question for you so you can see how it works.",
      next: async () => {
        const chip = $("[data-prompt]");
        if (chip) { click(chip); await until(() => $("[data-citation]"), 8000); }
      } },
    { id: "citations", view: "desk", target: () => $("[data-citation]") || $(".conversation-pane"), title: "Every claim has a receipt",
      body: "Each point carries a citation. Click one to open the exact passage it came from.",
      next: async () => { click($("[data-citation]")); await wait(500); } },
    { id: "document", view: "desk", wide: true, target: () => $("#paper-viewport"), title: "Your original, highlighted",
      body: "The passage lights up in your original document, in its real layout. Switch pages, or open the other sample files from the file menu above." },
    { id: "notes", view: "desk", wide: true, target: () => ($("#notes-editor") || {}).closest ? $("#notes-editor").closest(".dx-col") : null, title: "Keep what matters",
      body: "Write working notes, use the highlighter, or keep a citation. Notes are saved with a revision history you can restore.",
      next: async () => { if (applicable(steps[8]) && !$("[data-au-toggle]")) { click($(".dx-tg.tools")); await until(() => $("[data-au-toggle]"), 2000); } } },
    { id: "audio", view: "desk", wide: true, target: () => $("[data-au-toggle]"), title: "Audio overview",
      body: "Turn your sources into a spoken overview you can listen to. In this sample it plays a prepared episode.",
      next: async () => { closeMenus(); await wait(150); } },
    { id: "done", centered: true, eyebrow: "YOU'RE READY", title: "That's the tour.",
      body: "Open the other sample files, try dark mode, and look at the original document beside the chat. You can replay this tour anytime with See tutorial.",
      link: { href: "try-demo/", label: "Ready for your own files? Request access" } },
  ];

  // Some steps point at panels that a phone shows one at a time; they are left out on narrow screens.
  const narrow = () => innerWidth < 720;
  const applicable = (step) => !(step.wide && narrow());
  const numbered = () => steps.map((step, k) => ({ step, k })).filter((x) => !x.step.centered && applicable(x.step));
  const nextApplicable = (i, dir) => { let k = i; while (steps[k] && !applicable(steps[k])) k += dir; return Math.max(0, Math.min(steps.length - 1, k)); };

  let root, spot, card, pill, index = -1, raf = 0, lastKey = "", active = false;

  function build() {
    if (root) return;
    root = document.createElement("div");
    root.className = "ct-root";
    root.innerHTML =
      '<div class="ct-block" aria-hidden="true"></div><div class="ct-spot" aria-hidden="true"></div>' +
      '<div class="ct-card" role="dialog" aria-labelledby="ct-title" aria-describedby="ct-body" tabindex="-1">' +
      '<span class="ct-eyebrow"></span><h2 id="ct-title" class="ct-title"></h2><p id="ct-body" class="ct-body"></p>' +
      '<a class="ct-link" hidden></a>' +
      '<div class="ct-foot"><span class="ct-count" aria-live="polite"></span><span class="ct-actions">' +
      '<button type="button" class="ct-skip">Skip</button><button type="button" class="ct-back">Back</button>' +
      '<button type="button" class="ct-next">Next</button></span></div></div>';
    document.body.appendChild(root);
    spot = $(".ct-spot", root); card = $(".ct-card", root);
    $(".ct-skip", root).onclick = () => finish();
    $(".ct-back", root).onclick = () => go(nextApplicable(index - 1, -1));
    $(".ct-next", root).onclick = () => advance();
    root.addEventListener("keydown", (e) => {
      if (e.key === "Escape") { e.stopPropagation(); finish(); return; }
      if (e.key !== "Tab") return;
      const focusable = [...card.querySelectorAll("button, a[href]")].filter((el) => !el.hidden && !el.disabled && el.offsetParent !== null);
      if (!focusable.length) return;
      const first = focusable[0], last = focusable[focusable.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    });
    window.addEventListener("resize", () => { lastKey = ""; });
  }

  function buildPill() {
    if (pill) return;
    pill = document.createElement("button");
    pill.type = "button";
    pill.className = "ct-pill";
    pill.innerHTML = '<span aria-hidden="true">?</span> See tutorial';
    pill.onclick = () => start();
    document.body.appendChild(pill);
  }

  function targetOf(step) {
    try { return typeof step.target === "function" ? step.target() : step.target ? $(step.target) : null; } catch { return null; }
  }

  // Keeps the highlight and the card in step with the page, which redraws and scrolls on its own.
  function loop() {
    if (!active) return;
    const step = steps[index], el = step && !step.centered ? targetOf(step) : null;
    const rect = el ? el.getBoundingClientRect() : null;
    const key = rect ? [rect.left, rect.top, rect.width, rect.height, innerWidth, innerHeight].map(Math.round).join() : "centered" + innerWidth + innerHeight;
    if (key !== lastKey) { lastKey = key; place(rect); }
    raf = requestAnimationFrame(loop);
  }

  function place(rect) {
    const pad = 8, margin = 14, narrow = innerWidth < 720;
    if (!rect || rect.width === 0 || rect.height === 0 || (rect.width < 90 && rect.height > 200)) {
      spot.style.display = "none";
      card.classList.toggle("ct-dock", narrow);
      card.style.cssText = narrow ? "" : "left:50%;top:50%;transform:translate(-50%,-50%)";
      return;
    }
    spot.style.display = "block";
    spot.style.cssText += `;left:${rect.left - pad}px;top:${rect.top - pad}px;width:${rect.width + pad * 2}px;height:${rect.height + pad * 2}px`;
    card.classList.toggle("ct-dock", narrow);
    if (narrow) { card.style.cssText = ""; return; }
    const w = Math.min(360, innerWidth - margin * 2), h = card.offsetHeight || 220;
    const room = { below: innerHeight - (rect.bottom + pad) - margin, above: rect.top - pad - margin, right: innerWidth - (rect.right + pad) - margin, left: rect.left - pad - margin };
    let left, top;
    if (room.below >= h) { top = rect.bottom + pad + margin; left = rect.left; }
    else if (room.above >= h) { top = rect.top - pad - margin - h; left = rect.left; }
    else if (room.right >= w) { left = rect.right + pad + margin; top = rect.top; }
    else if (room.left >= w) { left = rect.left - pad - margin - w; top = rect.top; }
    else { left = (innerWidth - w) / 2; top = innerHeight - h - margin; }
    left = Math.max(margin, Math.min(left, innerWidth - w - margin));
    top = Math.max(margin, Math.min(top, innerHeight - h - margin));
    card.style.cssText = `left:${left}px;top:${top}px;width:${w}px`;
  }

  async function show(i) {
    const step = steps[i];
    if (!step) return finish();
    // A step that belongs to the other screen takes the visitor there, then resumes.
    if (step.view && step.view !== currentView()) {
      session.set(STEP, String(i));
      location.assign(step.view === "desk" ? SAMPLE_DESK : LIBRARY);
      return;
    }
    build(); buildPill();
    index = i; active = true; lastKey = "";
    root.classList.add("ct-open"); pill.hidden = true;
    root.classList.toggle("ct-centered", !!step.centered);
    const list = numbered(), position = list.findIndex((x) => x.k === i) + 1;
    $(".ct-eyebrow", root).textContent = step.eyebrow || `STEP ${position} OF ${list.length}`;
    $(".ct-title", root).textContent = step.title;
    $(".ct-body", root).textContent = step.body;
    const link = $(".ct-link", root);
    link.hidden = !step.link;
    if (step.link) { link.href = step.link.href; link.textContent = step.link.label + " ↗"; }
    $(".ct-count", root).textContent = step.centered ? "" : `${position} / ${list.length}`;
    $(".ct-back", root).hidden = i === 0 || i === 1;
    $(".ct-skip", root).hidden = i === steps.length - 1;
    $(".ct-next", root).textContent = i === 0 ? "Start tutorial" : i === steps.length - 1 ? "Finish" : "Next";
    if (!step.centered) {
      const el = await until(() => targetOf(step), 3500);
      if (el && el.scrollIntoView) el.scrollIntoView({ block: "center", inline: "nearest", behavior: reduced ? "auto" : "smooth" });
    }
    cancelAnimationFrame(raf); raf = requestAnimationFrame(loop);
    $(".ct-next", root).focus({ preventScroll: true });
  }

  async function advance() {
    const step = steps[index];
    if (!step) return;
    if (index === steps.length - 1) return finish();
    const nextBtn = $(".ct-next", root);
    nextBtn.disabled = true;
    let result;
    try { result = step.next ? await step.next() : undefined; } finally { nextBtn.disabled = false; }
    if (result === "reload") return;   // the page is changing; the next step resumes after it loads
    go(nextApplicable(index + 1, 1));
  }

  const go = (i) => show(Math.max(0, Math.min(steps.length - 1, i)));

  function finish() {
    active = false; cancelAnimationFrame(raf);
    local.set(SEEN, "1"); session.del(STEP);
    if (root) root.classList.remove("ct-open");
    closeMenus();
    buildPill(); pill.hidden = false;
  }

  /** Starts (or restarts) the tutorial; with no number it begins at the screen the visitor is on. */
  function start(from) {
    session.del(STEP);
    go(typeof from === "number" ? from : currentView() === "desk" ? 4 : 1);
  }

  function boot() {
    buildPill();
    const resume = session.get(STEP);
    if (resume !== null) { session.del(STEP); go(Number(resume) || 0); return; }
    if (!local.get(SEEN)) setTimeout(() => go(0), 700);   // first visit: the welcome card
  }

  window.CitelyTutorial = { start, finish, steps };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot); else boot();
})();

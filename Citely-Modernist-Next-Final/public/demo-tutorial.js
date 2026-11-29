"use strict";
/* Guided tutorial for the sample workspace (demo.html only; the real workspace never loads this file).
   A dimmed overlay highlights one feature at a time with a short card. It walks the library
   (upload, folders, files) and then a document conversation: ask a question (clickable sample
   questions, or type one), read the answer and its citations, the original document, notes, the
   Tools menu's Highlighter (turn it on, select text, see your highlights, keep citations) and then
   Audio overview (customize, generate, play). It runs on first visit and is replayed from the
   "See tutorial" button. A step whose target is missing shows its card without a highlight
   instead of stopping, and steps that wait for the visitor always offer a way to carry on. */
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
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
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

  // ---- the workspace's own controls the tour drives (all exist only in the sample workspace) ----
  const toolsMenu = () => $("#dx-pop-tools");
  const toolsOpen = () => { const m = toolsMenu(); return !!m && !m.hidden; };
  const closeMenus = () => document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
  async function openTools() { if (!toolsOpen()) { click($(".dx-tg.tools")); await until(toolsOpen, 2000); } }
  async function closeTools() { if (toolsOpen()) { click($(".dx-tg.tools")); await wait(120); if (toolsOpen()) closeMenus(); } }
  const highlighterOn = () => $("#highlight-tool")?.getAttribute("aria-pressed") === "true";
  const highlightCount = () => Number(($('[data-dx-tab="hls"] sup') || {}).textContent) || 0;
  const answerCount = () => $$("[data-citation]").length;
  const lastAnswer = () => { const c = $$("[data-citation]").at(-1); return c ? c.closest("#messages > *") || c.parentElement : null; };
  const notesColumn = () => { const anchor = $('[data-dx-tab="hls"]') || $("#notes-editor"); return anchor ? anchor.closest(".dx-col") : null; };

  /** Selects the first real sentence of the open document the way a visitor would, then lets the workspace save it. */
  async function highlightOneForThem() {
    if (!highlighterOn()) { click($("[data-dx-hl]")); await wait(250); }
    const para = $$("#paper-viewport p").find((p) => p.textContent.trim().length > 40 && !p.closest(".ct-root"));
    const paper = $("#paper");
    if (!para || !paper) return;
    const range = document.createRange();
    const text = [...para.childNodes].find((n) => n.nodeType === 3 && n.textContent.trim().length > 20) || para.firstChild;
    if (text && text.nodeType === 3) range.selectNodeContents(text); else range.selectNodeContents(para);
    const selection = getSelection();
    selection.removeAllRanges(); selection.addRange(range);
    // from the selected text itself, as a real release would be: the workspace ignores a release that did not happen on the page text
    para.dispatchEvent(new PointerEvent("pointerup", { bubbles: true }));
  }

  // Each step: where it applies, what it points at, what it says, and what happens around it.
  //   wide: left out on narrow screens        open: "tools" keeps the Tools menu open for this step
  //   prepare: runs before the step shows      next: runs when Next is pressed ("reload" = page changing)
  //   waitFor: the step waits for the visitor to do the thing; auto moves on by itself afterwards
  //   chips / assist: clickable sample questions / a "do it for me" button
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
    { id: "ask", view: "desk", target: () => $(".dx-box"), title: "Ask in your own words",
      body: "Type a question about this report, or choose one of these. Answers come only from your file.",
      chips: () => $$("[data-prompt]").slice(0, 3).map((b) => ({ label: b.dataset.prompt, run: () => b.click() })),
      baseline: answerCount, waitFor: (base) => answerCount() > base, waitText: "Waiting for your question…", auto: true,
      assist: { label: "Ask one for me", run: () => click($("[data-prompt]")) } },
    { id: "answer", view: "desk", target: () => lastAnswer() || $("#messages"), title: "An answer from your file",
      body: "The answer is written only from passages Citely found in your document. Each point carries a numbered citation." },
    { id: "citations", view: "desk", target: () => $$("[data-citation]").at(-1) || $("#messages"), title: "Every claim has a receipt",
      body: "Click a citation to open the exact passage it came from.",
      next: async () => { click($$("[data-citation]").at(-1)); await wait(500); } },
    { id: "document", view: "desk", wide: true, target: () => $("#paper-viewport"), title: "Your original, highlighted",
      body: "The passage lights up in your original document, in its real layout. Switch pages, or open the other sample files from the file menu above." },
    { id: "notes", view: "desk", wide: true, target: () => ($("#notes-editor") ? $("#notes-editor").closest(".dx-col") : null), title: "Keep what matters",
      body: "Write working notes here. They are saved with a revision history you can restore." },
    { id: "tools-highlighter", view: "desk", wide: true, open: "tools", target: () => $("#highlight-tool"), title: "Tools: Highlighter",
      body: "Open Tools and choose Highlighter to mark passages in your document. The Highlighter button above your notes does the same. We'll turn it on for you next.",
      next: async () => { await closeTools(); if (!highlighterOn()) click($("[data-dx-hl]")); await wait(250); } },
    { id: "select", view: "desk", wide: true, target: () => $("#paper-viewport"), title: "Select text to highlight",
      body: "The highlighter is on. Select any sentence in your document. It is saved with its exact location, so you can come back to it.",
      baseline: highlightCount, waitFor: (base) => highlightCount() > base, waitText: "Waiting for your selection…", auto: true,
      assist: { label: "Highlight one for me", run: highlightOneForThem } },
    { id: "highlights", view: "desk", wide: true, prepare: async () => { click($('[data-dx-tab="hls"]')); await wait(300); },
      target: notesColumn, title: "Your highlights",
      body: "Every highlight is listed here with its page. Click the page to jump back to it, or remove one you no longer want." },
    { id: "keep", view: "desk", wide: true, target: () => $("#keep-citations"), title: "Keep citations",
      body: "Keep citations saves the sources behind an answer as highlights in one click, so the evidence stays with your notes.",
      next: async () => { if (highlighterOn()) { click($("[data-dx-hl]")); await wait(200); } } },
    { id: "tools-audio", view: "desk", wide: true, open: "tools", target: () => $("[data-au-toggle]"), title: "Tools: Audio overview",
      body: "Choose Audio overview in the Tools menu to turn your file into a spoken overview. We'll open it for you.",
      next: async () => { click($("[data-au-toggle]")); await until(() => $("#modal[open] .dx-au"), 3000); } },
    { id: "audio-customize", view: "desk", wide: true, target: () => $("#modal[open] .dx-au"), title: "Make it yours",
      body: "Choose a format and language, set the length, pick which files to include, and tell the hosts what to focus on. In this sample the episode is prepared and read aloud by your browser's voice.",
      next: async () => { click($("#au-now")); await until(() => $("#dx-player"), 4000); await wait(300); } },
    { id: "audio-player", view: "desk", wide: true, target: () => $("#dx-player"), title: "Listen",
      body: "Your audio overview appears here. Press play to listen, jump back 10 seconds, or customize it again." },
    { id: "done", centered: true, eyebrow: "YOU'RE READY", title: "That's the tour.",
      body: "Open the other sample files, try dark mode, and ask your own questions. You can replay this tour anytime with See tutorial.",
      link: { href: "try-demo/", label: "Ready for your own files? Request access" } },
  ];
  const stepAt = (id) => steps.findIndex((s) => s.id === id);

  // Some steps point at panels that a phone shows one at a time; they are left out on narrow screens.
  const narrow = () => innerWidth < 720;
  const applicable = (step) => !(step.wide && narrow());
  const numbered = () => steps.map((step, k) => ({ step, k })).filter((x) => !x.step.centered && applicable(x.step));
  const nextApplicable = (i, dir) => { let k = i; while (steps[k] && !applicable(steps[k])) k += dir; return Math.max(0, Math.min(steps.length - 1, k)); };

  let root, spot, card, pill, index = -1, raf = 0, lastKey = "", active = false, poll = 0, token = 0, holdMenu = false, menuTry = 0;

  function build() {
    if (root) return;
    root = document.createElement("div");
    root.className = "ct-root";
    root.innerHTML =
      '<div class="ct-block" aria-hidden="true"></div><div class="ct-spot" aria-hidden="true"></div>' +
      '<div class="ct-card" role="dialog" aria-labelledby="ct-title" aria-describedby="ct-body" tabindex="-1">' +
      '<span class="ct-eyebrow"></span><h2 id="ct-title" class="ct-title"></h2><p id="ct-body" class="ct-body"></p>' +
      '<div class="ct-chips" hidden></div><p class="ct-hint" aria-live="polite" hidden></p>' +
      '<a class="ct-link" hidden></a>' +
      '<div class="ct-foot"><span class="ct-count" aria-live="polite"></span><span class="ct-actions">' +
      '<button type="button" class="ct-skip">Skip</button><button type="button" class="ct-back">Back</button>' +
      '<button type="button" class="ct-assist" hidden></button>' +
      '<button type="button" class="ct-next">Next</button></span></div></div>';
    document.body.appendChild(root);
    spot = $(".ct-spot", root); card = $(".ct-card", root);
    $(".ct-skip", root).onclick = () => finish();
    $(".ct-back", root).onclick = () => go(nextApplicable(index - 1, -1));
    $(".ct-next", root).onclick = () => advance();
    root.addEventListener("keydown", (e) => {
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); finish(); return; }
      if (e.key !== "Tab") return;
      const focusable = $$("button, a[href]", card).filter((el) => !el.hidden && !el.disabled && el.offsetParent !== null);
      if (!focusable.length) return;
      const first = focusable[0], last = focusable[focusable.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    });
    window.addEventListener("resize", () => { lastKey = ""; });
  }

  /** The overlay normally lives on the page; while a modal dialog is open (the audio options) it has to live inside it, or the dialog would cover it. */
  function hostFor() { return $("dialog[open]") || document.body; }
  function attach() { const host = hostFor(); if (root.parentNode !== host) { host.appendChild(root); lastKey = ""; } }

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
    attach();
    const step = steps[index];
    // The workspace redraws on its own timers and can close a menu the step points into: open it again.
    if (holdMenu && step && step.open === "tools" && !toolsOpen() && Date.now() - menuTry > 600) { menuTry = Date.now(); click($(".dx-tg.tools")); }
    const el = step && !step.centered ? targetOf(step) : null;
    const rect = el ? el.getBoundingClientRect() : null;
    const key = rect ? [rect.left, rect.top, rect.width, rect.height, innerWidth, innerHeight, card.offsetHeight].map(Math.round).join() : "centered" + innerWidth + innerHeight + card.offsetHeight;
    if (key !== lastKey) { lastKey = key; place(rect); }
    raf = requestAnimationFrame(loop);
  }

  function place(rect) {
    const pad = 8, margin = 14, small = narrow();
    if (!rect || rect.width === 0 || rect.height === 0 || (rect.width < 90 && rect.height > 200)) {
      spot.style.display = "none";
      root.classList.add("ct-nospot");
      card.classList.toggle("ct-dock", small);
      card.style.cssText = small ? "" : "left:50%;top:50%;transform:translate(-50%,-50%)";
      return;
    }
    root.classList.remove("ct-nospot");
    spot.style.cssText = `display:block;left:${rect.left - pad}px;top:${rect.top - pad}px;width:${rect.width + pad * 2}px;height:${rect.height + pad * 2}px`;
    card.classList.toggle("ct-dock", small);
    if (small) { card.style.cssText = ""; return; }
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

  function stopWaiting() { clearInterval(poll); poll = 0; }

  async function show(i) {
    const step = steps[i];
    if (!step) return finish();
    // A step that belongs to the other screen takes the visitor there, then resumes.
    if (step.view && step.view !== currentView()) {
      session.set(STEP, String(i));
      location.assign(step.view === "desk" ? SAMPLE_DESK : LIBRARY);
      return;
    }
    build(); buildPill(); stopWaiting();
    const mine = ++token;
    index = i; active = true; lastKey = "";
    attach();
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
    const nextBtn = $(".ct-next", root);
    nextBtn.textContent = i === 0 ? "Start tutorial" : i === steps.length - 1 ? "Finish" : "Next";
    // Sample questions / "do it for me" for steps where the visitor acts.
    const chips = $(".ct-chips", root), assist = $(".ct-assist", root), hint = $(".ct-hint", root);
    chips.innerHTML = ""; chips.hidden = true; assist.hidden = true; hint.hidden = true; nextBtn.disabled = false;
    // Menus the tour opened for an earlier step must not linger behind a step about something else.
    holdMenu = false;
    if (step.open === "tools") await openTools(); else await closeTools();
    if (mine !== token) return;
    holdMenu = step.open === "tools";
    if (step.prepare) { await step.prepare(); if (mine !== token) return; }
    if (!step.centered) {
      const el = await until(() => targetOf(step), 3500);
      if (mine !== token) return;
      if (el && el.scrollIntoView) el.scrollIntoView({ block: "center", inline: "nearest", behavior: reduced ? "auto" : "smooth" });
    }
    if (step.chips) {
      const items = step.chips();
      items.forEach((item) => { const b = document.createElement("button"); b.type = "button"; b.textContent = item.label; b.onclick = () => item.run(); chips.appendChild(b); });
      chips.hidden = !items.length;
    }
    if (step.assist) { assist.textContent = step.assist.label; assist.hidden = false; assist.onclick = () => step.assist.run(); }
    if (step.waitFor) {
      const base = step.baseline ? step.baseline() : 0;
      hint.textContent = step.waitText || ""; hint.hidden = !step.waitText;
      nextBtn.disabled = true;
      poll = setInterval(() => {
        if (mine !== token) return stopWaiting();
        let done = false;
        try { done = step.waitFor(base); } catch { done = false; }
        if (!done) return;
        stopWaiting();
        hint.hidden = true; nextBtn.disabled = false; assist.hidden = true; chips.hidden = true;
        if (step.auto) setTimeout(() => { if (mine === token && active) go(nextApplicable(index + 1, 1)); }, 1100);
      }, 250);
    }
    cancelAnimationFrame(raf); raf = requestAnimationFrame(loop);
    if (!nextBtn.disabled) nextBtn.focus({ preventScroll: true }); else (chips.hidden ? card : chips.querySelector("button") || card).focus({ preventScroll: true });
  }

  async function advance() {
    const step = steps[index];
    if (!step) return;
    if (index === steps.length - 1) return finish();
    const nextBtn = $(".ct-next", root);
    nextBtn.disabled = true;
    holdMenu = false;   // from here the step may close the menu on purpose
    let result;
    try { result = step.next ? await step.next() : undefined; } finally { nextBtn.disabled = false; }
    if (result === "reload") return;   // the page is changing; the next step resumes after it loads
    go(nextApplicable(index + 1, 1));
  }

  const go = (i) => show(Math.max(0, Math.min(steps.length - 1, i)));

  async function finish() {
    active = false; holdMenu = false; token++; stopWaiting(); cancelAnimationFrame(raf);
    local.set(SEEN, "1"); session.del(STEP);
    if (root) root.classList.remove("ct-open");
    if (highlighterOn()) click($("[data-dx-hl]"));   // never leave the visitor with a highlighter they did not turn on
    await closeTools();
    buildPill(); pill.hidden = false;
  }

  /** Starts (or restarts) the tutorial; with no number it begins at the screen the visitor is on. */
  function start(from) {
    session.del(STEP);
    go(typeof from === "number" ? from : currentView() === "desk" ? stepAt("ask") : 1);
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

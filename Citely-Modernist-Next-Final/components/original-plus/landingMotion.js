// The landing page's motion, loaded on demand (GSAP is already a dependency: ScrollTrigger, SplitText and ScrambleText ship
// with it). The page is complete without this module: every element is in its final place in the markup, and the hidden
// starting states are set here, so a failed import or reduced motion leaves a still, readable page.
// Returns {stop, goTo}: stop reverts every tween, split and ScrollTrigger (React Strict Mode mounts twice in development);
// goTo(step) scrolls the pinned story to a step and returns false when the story is not pinned.
// `entrance`: the page has only just appeared, so what is on screen may enter. Otherwise (the motion arrived late on a slow
// connection, or the visitor came back to the home page) what is already on screen stays as it is, and only what is further
// down the page waits to appear.
export async function startLandingMotion(root, {onStep, introDelay = 0, entrance = true, signal}) {
  const [{gsap}, {ScrollTrigger}, {SplitText}, {ScrambleTextPlugin}] = await Promise.all([
    import('gsap'), import('gsap/ScrollTrigger'), import('gsap/SplitText'), import('gsap/ScrambleTextPlugin')]);
  // Unmounted while GSAP loaded (React mounts twice in development): touch nothing, or the next start reads our styles.
  if (signal?.aborted) return {stop() {}, goTo: () => false};
  gsap.registerPlugin(ScrollTrigger, SplitText, ScrambleTextPlugin);
  const q = s => [...root.querySelectorAll(s)].filter(el => entrance || el.getBoundingClientRect().top >= innerHeight);
  let pinned = null;
  const ctx = gsap.context(() => {
    const mm = gsap.matchMedia();
    // First, so every trigger further down the page is measured with the pinned story's extra length.
    // The story pins on wide screens; scrolling walks the six steps. Narrow screens and reduced motion choose a step by tab.
    mm.add('(prefers-reduced-motion: no-preference) and (min-width: 900px)', () => {
      const story = root.querySelector('.story'), steps = Number(story.dataset.steps);
      let current = -1;
      pinned = ScrollTrigger.create({trigger: story, start: 'top top+=70', end: '+=' + steps * 900, pin: true, anticipatePin: 1,
        onUpdate: self => {
          const step = Math.min(steps - 1, Math.floor(self.progress * steps));
          if (step !== current) { current = step; onStep(step); }
        }});
      // The scroll position is the one owner of the step while pinned: a chosen step is reached by scrolling to it.
      return () => { pinned = null; };
    });
    mm.add('(prefers-reduced-motion: no-preference)', () => {
      // The headline resolves out of citation marks, word by word.
      // Each word keeps its width while it resolves, so the lines never rewrap and nothing below moves.
      if (entrance) q('.original-hero h1 .word > span').forEach((el, i) => {
        el.style.width = el.getBoundingClientRect().width + 'px';
        gsap.to(el, {duration: 1.1, delay: introDelay + .05 + i * .09, ease: 'none',
          scrambleText: {text: el.textContent, chars: '[]¹²³⁴†‡§¶', revealDelay: .35, speed: .55},
          onComplete: () => { el.style.width = ''; }});
      });
      // The product window rises out of a tilt and settles flat as the page scrolls.
      if (entrance) gsap.fromTo('.hero-window', {rotateX: 14, y: 40, scale: .96}, {rotateX: 0, y: 0, scale: 1, ease: 'none',
        scrollTrigger: {trigger: '.hero-stage', start: 'top 92%', end: 'top 25%', scrub: .6}});
      // The window fades in here, not in CSS: one engine moves it, so its entrance and its tilt never fight.
      if (entrance) gsap.from('.hero-window', {opacity: 0, duration: .9, delay: introDelay + .3, ease: 'power2.out'});
      // Headings blur in word by word.
      q('.reveal-words').forEach(el => {
        const split = SplitText.create(el, {type: 'words'});
        gsap.from(split.words, {opacity: 0, y: 14, filter: 'blur(8px)', stagger: .04, duration: .7, ease: 'power3.out',
          scrollTrigger: {trigger: el, start: 'top 85%'}});
      });
      // Cards and blocks rise in.
      q('.reveal').forEach(el => gsap.from(el.children.length > 1 ? el.children : el, {opacity: 0, y: 36, stagger: .08, duration: .8, ease: 'power3.out',
        scrollTrigger: {trigger: el, start: 'top 85%'}}));
      // The statement fills with colour as it scrolls past.
      q('.statement > p').forEach(el => {
        const split = SplitText.create(el, {type: 'words'});
        gsap.fromTo(split.words, {opacity: .15}, {opacity: 1, stagger: .1, ease: 'none',
          scrollTrigger: {trigger: el, start: 'top 80%', end: 'bottom 45%', scrub: true}});
      });
      // Numbers count up once, from 0 to the figure the markup already holds.
      q('.proof-number').forEach(el => {
        el.dataset.value ??= el.textContent;
        const end = Number(el.dataset.value), n = {v: 0};
        gsap.to(n, {v: end, duration: 1.4, ease: 'power2.out', scrollTrigger: {trigger: el, start: 'top 85%'},
          onUpdate: () => { el.textContent = String(Math.round(n.v)); }});
        el.textContent = '0';
      });
      q('.proof-dots').forEach(el => gsap.from(el.children, {scale: 0, opacity: 0, stagger: {each: .012, from: 'start'}, duration: .3,
        scrollTrigger: {trigger: el, start: 'top 85%'}}));
      // The closing call: a warm sunrise climbs as it scrolls in, and the giant wordmark rises.
      gsap.fromTo('.last-word .sunrise', {yPercent: 70}, {yPercent: 0, ease: 'none', scrollTrigger: {trigger: '.last-word', start: 'top bottom', end: 'top 25%', scrub: true}});
      gsap.fromTo('.last-word .giant', {yPercent: 40, opacity: 0}, {yPercent: 0, opacity: 1, ease: 'none', scrollTrigger: {trigger: '.last-word', start: 'top 70%', end: 'bottom bottom', scrub: true}});
      // The page's tone shifts with the section in view: white, then warm while the story is pinned.
      root.querySelectorAll('[data-tone]').forEach(el => ScrollTrigger.create({trigger: el, start: 'top 55%', end: 'bottom 55%',
        onToggle: self => { if (self.isActive) root.dataset.tone = el.dataset.tone; }}));
      // Undone with the context: the counted numbers go back to the figures in the markup.
      return () => root.querySelectorAll('.proof-number[data-value]').forEach(el => { el.textContent = el.dataset.value; });
    });
  }, root);
  const stopDots = dotField(root.querySelector('.dot-field'));
  const goTo = step => {
    if (!pinned) return false;
    const steps = Number(root.querySelector('.story').dataset.steps);
    scrollTo({top: pinned.start + (step + .5) * (pinned.end - pinned.start) / steps, behavior: 'smooth'});
    return true;
  };
  return {stop() { stopDots(); ctx.revert(); }, goTo};
}

// The hero's field of dots: faint orange dots that brighten and grow around the pointer, and breathe slowly.
// Drawn only while the hero is on screen, and not at all with reduced motion.
function dotField(canvas) {
  if (!canvas || matchMedia('(prefers-reduced-motion: reduce)').matches) return () => {};
  const c = canvas.getContext('2d'), gap = 22, pointer = {x: -999, y: -999};
  let w = 0, h = 0, frame = 0, visible = true, raf = 0;
  const size = () => { const r = canvas.getBoundingClientRect(), dpr = Math.min(2, devicePixelRatio || 1);
    w = r.width; h = r.height; canvas.width = w * dpr; canvas.height = h * dpr; c.setTransform(dpr, 0, 0, dpr, 0, 0); };
  const dark = () => document.documentElement.dataset.theme === 'dark';
  const draw = () => {
    raf = 0; if (!visible) return;
    frame++; c.clearRect(0, 0, w, h);
    const tint = dark() ? '255,128,107' : '235,80,61';
    for (let y = gap / 2; y < h; y += gap) for (let x = gap / 2; x < w; x += gap) {
      const d = Math.hypot(x - pointer.x, y - pointer.y), near = Math.max(0, 1 - d / 190);
      const wave = .5 + .5 * Math.sin(frame / 50 + x / 140 + y / 90);
      c.fillStyle = `rgba(${tint},${(.07 + .07 * wave + .55 * near).toFixed(3)})`;
      c.beginPath(); c.arc(x, y, 1.1 + 1.6 * near, 0, 6.283); c.fill();
    }
    raf = requestAnimationFrame(draw);
  };
  const move = e => { const r = canvas.getBoundingClientRect(); pointer.x = e.clientX - r.left; pointer.y = e.clientY - r.top; };
  const io = new IntersectionObserver(([entry]) => { visible = entry.isIntersecting; if (visible && !raf) raf = requestAnimationFrame(draw); });
  size(); io.observe(canvas); addEventListener('resize', size); addEventListener('pointermove', move, {passive: true});
  raf = requestAnimationFrame(draw);
  return () => { cancelAnimationFrame(raf); io.disconnect(); removeEventListener('resize', size); removeEventListener('pointermove', move); };
}

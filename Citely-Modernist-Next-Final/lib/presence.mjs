// Runs a task repeatedly, but only while a person is actually here: the tab
// is visible and there has been input recently. Used to keep the backend warm
// while Citely is in use, and to let it sleep (and stop costing money) when a
// tab is forgotten, hidden, or open on a page nobody is reading.
//
// The backend scales to zero ~5 minutes after its last request; a run every
// 3 minutes keeps it up, and stopping 10 minutes after the last input lets it
// go back to sleep about 15 minutes after someone walks away. (It was 20
// minutes while a wake took ~3 minutes; with the slim image it takes seconds,
// so a shorter window costs little and saves paid idle time.)

const INPUT = ['pointerdown', 'pointermove', 'keydown', 'wheel', 'touchstart', 'scroll'];

/** @param {{ run: () => void, intervalMs?: number, idleMs?: number,
 *   waitForInput?: boolean, doc?: Document, win?: Window, now?: () => number,
 *   setTimer?: typeof setTimeout, clearTimer?: typeof clearTimeout }} o
 *  waitForInput: don't run at all until the first input (no runs for bots). */
export function whilePresent({ run, intervalMs = 180_000, idleMs = 600_000, waitForInput = false,
  doc = document, win = window, now = () => Date.now(), setTimer = setTimeout, clearTimer = clearTimeout }) {
  let lastInput = waitForInput ? -Infinity : now(), lastRun = -Infinity, timer = null, stopped = false;
  const present = () => doc.visibilityState === 'visible' && now() - lastInput < idleMs;
  const fire = () => { lastRun = now(); try { run(); } catch { /* the task reports its own errors */ } };
  const schedule = () => {
    clearTimer(timer);
    timer = null;
    if (stopped || !present()) return;              // paused until input or visibility returns
    timer = setTimer(() => { timer = null; if (present()) fire(); schedule(); }, intervalMs);
  };
  const resume = () => {
    if (stopped) return;
    if (present() && now() - lastRun >= intervalMs) fire();   // back after a pause: run now
    if (!timer) schedule();
  };
  let lastMove = -Infinity;
  const onInput = e => {
    // pointermove fires constantly; one note a second is plenty.
    if (e.type === 'pointermove' && now() - lastMove < 1000) return;
    lastMove = now();
    lastInput = now();
    resume();
  };
  // Switching to the tab is someone arriving — unless we are still waiting
  // for a first input (a bot's page can be "visible" too).
  const onVisibility = () => {
    if (doc.visibilityState !== 'visible') return schedule();
    if (lastInput > -Infinity) lastInput = now();
    resume();
  };
  for (const type of INPUT) win.addEventListener(type, onInput, { passive: true, capture: true });
  doc.addEventListener('visibilitychange', onVisibility);
  if (!waitForInput) resume();
  return {
    stop() {
      stopped = true;
      clearTimer(timer);
      for (const type of INPUT) win.removeEventListener(type, onInput, { capture: true });
      doc.removeEventListener('visibilitychange', onVisibility);
    },
  };
}

// The guided demo's steps (GuidedDemo.jsx): the bundled demo, one real screen per step (scripts/capture/landing.capture.ts).
// One owner: the demo's reducer. Nothing on the server or in storage.
//   upload -> pick -> open -> ask -> cite -> done ; restart: done -> upload
// A move names the step it completes and applies only if that is the current step, so a double click, or a click
// landing as the timer fires, cannot skip a step. Exit from every step but done: the timer (STEP_MS).
export const STEPS = ['upload', 'pick', 'open', 'ask', 'cite', 'done'];
export const STEP_MS = 9000;
export function guide(step, action) {
  if (action.type === 'restart') return step === 'done' ? 'upload' : step;
  if (action.type === 'do' && action.step === step && step !== 'done') return STEPS[STEPS.indexOf(step) + 1];
  return step;
}

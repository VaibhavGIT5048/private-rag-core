// The guided demo's steps (GuidedDemo.jsx). One owner: the demo's reducer. Nothing on the server or in storage.
//   upload -> ask -> open -> highlight -> calculate -> done ; restart: done -> upload
// A move names the step it completes and applies only if that is the current step, so a double click, or a click
// landing as the timer fires, cannot skip a step. Exit from every step but done: the timer (STEP_MS).
export const STEPS = ['upload', 'ask', 'open', 'highlight', 'calculate', 'done'];
export const STEP_MS = 9000;
export function guide(step, action) {
  if (action.type === 'restart') return step === 'done' ? 'upload' : step;
  if (action.type === 'do' && action.step === step && step !== 'done') return STEPS[STEPS.indexOf(step) + 1];
  return step;
}

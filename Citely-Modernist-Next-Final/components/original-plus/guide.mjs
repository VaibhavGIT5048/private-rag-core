// The guided demo's steps (GuidedDemo.jsx): the bundled demo, one real screen per step (scripts/capture/landing.capture.ts).
// One owner: the demo's reducer. Nothing on the server or in storage. State: {step, screen}, screen is the current step's picture:
//   loading -> ready | failed ; failed -> loading (retry)
//   step: upload -> pick -> open -> ask -> cite -> done ; restart: done -> upload. A step moves on only once its screen is ready,
//   and the next one starts loading.
// A move names the step it completes and applies only if that is the current step, so a double click, a click landing as the
// timer fires, or the load of a screen already left behind, cannot change a later step. Exits: a ready step but done ends by its
// timer (STEP_MS); a failed screen offers a retry and the live demo.
export const STEPS = ['upload', 'pick', 'open', 'ask', 'cite', 'done'];
export const STEP_MS = 9000;
export const START = {step: 'upload', screen: 'loading'};
export function guide(state, action) {
  const {step, screen} = state, mine = action.step === step;
  if (action.type === 'restart') return step === 'done' && screen === 'ready' ? START : state;
  if (action.type === 'do' && mine && screen === 'ready' && step !== 'done') return {step: STEPS[STEPS.indexOf(step) + 1], screen: 'loading'};
  if ((action.type === 'loaded' || action.type === 'failed') && mine && screen === 'loading') return {step, screen: action.type === 'loaded' ? 'ready' : 'failed'};
  if (action.type === 'retry' && mine && screen === 'failed') return {step, screen: 'loading'};
  return state;
}

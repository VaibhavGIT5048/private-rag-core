// Cloudflare Pages Function: runs before every file the project serves, on its custom domain and
// its pages.dev address alike. The logic is in lib/dev-gate.mjs so it can be unit tested.
import { gate } from '../lib/dev-gate.mjs';

export const onRequest = ({ request, env, next }) => gate(request, env, next);

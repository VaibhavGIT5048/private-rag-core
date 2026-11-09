// After `next build`: puts the workspace's Content-Security-Policy (lib/csp.mjs) into out/studio.html,
// with this build's own API address. Stops the build if the page is missing or the address is not usable,
// so a workspace is never published without the policy.
import { readFile, writeFile } from 'node:fs/promises';
import nextEnv from '@next/env';
import { workspaceCsp, injectCsp } from '../lib/csp.mjs';

nextEnv.loadEnvConfig(process.cwd());                  // the same .env files scripts/build-studio.mjs reads
const api = (process.env.NEXT_PUBLIC_API_BASE_URL || 'http://localhost:8000').replace(/\/+$/, '');   // as config.ts reads it
const file = new URL('../out/studio.html', import.meta.url);
const html = await readFile(file, 'utf8');
const done = injectCsp(html, workspaceCsp(api));
if (!done.includes('Content-Security-Policy')) throw new Error('out/studio.html has no Content-Security-Policy after injection');
await writeFile(file, done);
console.log(`Content-Security-Policy added to out/studio.html (API: ${new URL(api).origin})`);

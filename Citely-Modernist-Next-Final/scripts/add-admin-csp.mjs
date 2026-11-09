// After `next build`, for the admin console only (NEXT_PUBLIC_ADMIN_SITE=true): gives every page its own
// Content-Security-Policy with the hashes of the inline scripts it contains (lib/csp.mjs, adminCsp), then
// re-reads every page and stops the build if any inline script is not covered. An admin console is never
// published without the policy. Any other build is left alone.
import { readdir, readFile, writeFile } from 'node:fs/promises';
import path from 'node:path';
import nextEnv from '@next/env';
import { adminApiOrigins, protectAdminPage, uncoveredScripts } from '../lib/csp.mjs';

nextEnv.loadEnvConfig(process.cwd());
if (process.env.NEXT_PUBLIC_ADMIN_SITE !== 'true') { console.log('Not the admin site: no admin policy added'); process.exit(0); }

const flag = process.argv.indexOf('--dir');
const root = path.resolve(flag > 0 ? process.argv[flag + 1] : new URL('../out', import.meta.url).pathname);

async function pages(dir) {
  const found = [];
  for (const e of await readdir(dir, { withFileTypes: true })) {
    const full = path.join(dir, e.name);
    if (e.isDirectory()) found.push(...await pages(full));
    else if (e.name.endsWith('.html')) found.push(full);
  }
  return found;
}

try {
  const origins = adminApiOrigins(process.env.NEXT_PUBLIC_ADMIN_ENVS || '');
  const files = await pages(root);
  if (!files.length) throw new Error(`No HTML pages in ${root}: nothing to protect`);
  const problems = [];
  for (const file of files) {
    const before = await readFile(file, 'utf8');
    const after = protectAdminPage(before, origins);
    if (after !== before) await writeFile(file, after);
    const loose = uncoveredScripts(after);
    if (loose.length) problems.push(`${path.relative(root, file)}: ${loose.length} inline script(s) not covered by the page's policy, first: ${loose[0].slice(0, 80)}`);
  }
  if (problems.length) throw new Error(`Inline script not covered:\n  ${problems.join('\n  ')}`);
  console.log(`Admin Content-Security-Policy on ${files.length} pages (API origins: ${origins.join(', ')})`);
} catch (e) {
  console.error(`add-admin-csp: ${e.message}`);
  process.exit(1);
}

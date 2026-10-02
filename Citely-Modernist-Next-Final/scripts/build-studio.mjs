import { build } from 'esbuild';
import nextEnv from '@next/env';
nextEnv.loadEnvConfig(process.cwd(), process.argv.includes('--development'));
const { BASE_PATH, SITE_URL } = await import('../deploy.config.mjs');
// Every process.env name the bundled bridge reads must be listed: esbuild only
// substitutes these, and any other reference survives as `process` — which
// does not exist in the browser and kills the whole workspace at load.
const names = ['NEXT_PUBLIC_API_BASE_URL','NEXT_PUBLIC_SITE_URL','NEXT_PUBLIC_GITHUB_CLIENT_ID','NEXT_PUBLIC_GOOGLE_CLIENT_ID','NEXT_PUBLIC_WAKE_BUDGET_MS'];
const define = Object.fromEntries(names.map(name => [`process.env.${name}`,JSON.stringify(process.env[name] || '')]));
define['process.env.NEXT_PUBLIC_BASE_PATH'] = JSON.stringify(BASE_PATH);
define['process.env.NEXT_PUBLIC_SITE_URL'] = JSON.stringify(SITE_URL);
define['process.env.NODE_ENV'] = JSON.stringify(process.argv.includes('--development') ? 'development' : 'production');
await build({entryPoints:['studio-api.ts'],outfile:'public/studio-api.js',bundle:true,format:'iife',platform:'browser',target:'es2020',define});

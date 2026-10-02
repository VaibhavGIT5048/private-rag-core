import { build } from 'esbuild';
import nextEnv from '@next/env';
nextEnv.loadEnvConfig(process.cwd(), process.argv.includes('--development'));
const { BASE_PATH, SITE_URL } = await import('../deploy.config.mjs');
// Every process.env name the bundled bridge reads must be listed: esbuild only
// substitutes these, and any other reference survives as `process` — which
// does not exist in the browser and kills the whole workspace at load.
const names = ['NEXT_PUBLIC_API_BASE_URL','NEXT_PUBLIC_SITE_URL','NEXT_PUBLIC_GITHUB_CLIENT_ID','NEXT_PUBLIC_GOOGLE_CLIENT_ID','NEXT_PUBLIC_WAKE_BUDGET_MS','NEXT_PUBLIC_VIEWER_DOCX','NEXT_PUBLIC_VIEWER_XLSX','NEXT_PUBLIC_VIEWER_PPTX'];
const define = Object.fromEntries(names.map(name => [`process.env.${name}`,JSON.stringify(process.env[name] || '')]));
define['process.env.NEXT_PUBLIC_BASE_PATH'] = JSON.stringify(BASE_PATH);
define['process.env.NEXT_PUBLIC_SITE_URL'] = JSON.stringify(SITE_URL);
define['process.env.NODE_ENV'] = JSON.stringify(process.argv.includes('--development') ? 'development' : 'production');
await build({entryPoints:['studio-api.ts'],outfile:'public/studio-api.js',bundle:true,format:'iife',platform:'browser',target:'es2020',define});
// Document viewers: separate ES modules loaded on demand by the bridge, so the
// workspace bundle above never carries a renderer it is not using.
await build({entryPoints:['viewers/docx.ts','viewers/xlsx.ts','viewers/pptx.ts'],outdir:'public/viewers',bundle:true,splitting:true,format:'esm',platform:'browser',target:'es2020',minify:true,define});

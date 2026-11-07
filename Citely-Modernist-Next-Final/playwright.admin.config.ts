import {defineConfig} from '@playwright/test';
// The admin console build (NEXT_PUBLIC_ADMIN_SITE=true), served at /dev like the other preview builds. Its pages carry the hash
// policy from scripts/add-admin-csp.mjs, which the default suite's build does not have, so it runs in its own build and run.
const prefix=process.env.PREVIEW_BASE_PATH||'/dev';
const port=process.env.PREVIEW_PORT||'4182';
const consented={cookies:[],origins:[{origin:`http://127.0.0.1:${port}`,localStorage:[{name:'citely.consent',value:JSON.stringify({v:1,analytics:false,at:'2026-01-01T00:00:00.000Z'})}]}]};
export default defineConfig({testDir:'./tests/browser-admin',timeout:30000,workers:1,use:{baseURL:`http://127.0.0.1:${port}${prefix}/`,viewport:{width:1440,height:1000},reducedMotion:'reduce',storageState:consented},webServer:{command:'node scripts/serve-preview.mjs',url:`http://127.0.0.1:${port}${prefix}/`,reuseExistingServer:false,env:{PREVIEW_PORT:port}}});

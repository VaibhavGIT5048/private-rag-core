import {defineConfig} from '@playwright/test';
const prefix=process.env.PREVIEW_BASE_PATH||'/dev';
// PREVIEW_PORT lets several checkouts run their browser tests at once.
const port=process.env.PREVIEW_PORT||'4175';
// A saved cookie choice, so the notice (components/CookieNotice.tsx) never covers what other tests click. tests/browser/consent.spec.ts starts without one.
const consented={cookies:[],origins:[{origin:`http://127.0.0.1:${port}`,localStorage:[{name:'citely.consent',value:JSON.stringify({v:1,analytics:false,at:'2026-01-01T00:00:00.000Z'})}]}]};
export default defineConfig({testDir:'./tests/browser',timeout:30000,workers:process.env.CI?2:1,use:{baseURL:process.env.PREVIEW_URL||`http://127.0.0.1:${port}${prefix}/`,viewport:{width:1440,height:1000},reducedMotion:'reduce',storageState:consented},webServer:process.env.PREVIEW_URL?undefined:{command:'node scripts/serve-preview.mjs',url:`http://127.0.0.1:${port}${prefix}/`,reuseExistingServer:false}});

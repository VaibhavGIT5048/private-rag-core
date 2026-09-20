import {defineConfig} from '@playwright/test';
const prefix=process.env.PREVIEW_BASE_PATH||'/dev';
export default defineConfig({testDir:'./tests/browser',timeout:30000,workers:1,use:{baseURL:process.env.PREVIEW_URL||`http://127.0.0.1:4175${prefix}/`,viewport:{width:1440,height:1000},reducedMotion:'reduce'},webServer:process.env.PREVIEW_URL?undefined:{command:'node scripts/serve-preview.mjs',url:`http://127.0.0.1:4175${prefix}/`,reuseExistingServer:false}});

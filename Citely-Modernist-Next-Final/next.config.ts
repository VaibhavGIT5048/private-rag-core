import type { NextConfig } from "next";
import { BASE_PATH, SITE_URL } from './deploy.config.mjs';
// "page.local.tsx" files are pages only when CITELY_LOCAL_ADMIN=1: that is how /admin exists in the
// CI test build and local runs but not on any deployed site (the admin console is admin.citelyapp.tech).
const pageExtensions = ["tsx", "ts", ...(process.env.CITELY_LOCAL_ADMIN === "1" ? ["local.tsx"] : [])];
const config: NextConfig = { pageExtensions, output: "export", outputFileTracingRoot: process.cwd(), trailingSlash: true, images: {unoptimized:true}, basePath: BASE_PATH, env: {NEXT_PUBLIC_BASE_PATH:BASE_PATH, NEXT_PUBLIC_SITE_URL:SITE_URL} };
export default config;

import type { NextConfig } from "next";
const basePath = process.env.BASE_PATH ?? process.env.NEXT_PUBLIC_BASE_PATH ?? "";
const config: NextConfig = { output: "export", outputFileTracingRoot: process.cwd(), trailingSlash: true, images: {unoptimized:true}, basePath, env: {NEXT_PUBLIC_BASE_PATH:basePath} };
export default config;

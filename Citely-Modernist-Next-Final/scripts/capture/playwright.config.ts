// Captures for the landing page (landing.capture.ts). Not part of the test suite: run on demand against a built preview.
import {defineConfig} from '@playwright/test';
export default defineConfig({testDir: '.', testMatch: /\.capture\.ts$/, workers: 1, timeout: 240_000,
  use: {baseURL: process.env.PREVIEW_URL || 'http://127.0.0.1:4190/dev/', viewport: {width: 1280, height: 800}, reducedMotion: 'reduce'}});

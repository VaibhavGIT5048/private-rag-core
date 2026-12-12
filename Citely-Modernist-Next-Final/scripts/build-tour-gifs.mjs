// Renders the landing page's tour scenes (scripts/tour-scenes.html) to public/tour/<scene>.gif and a still
// <scene>.webp (the last frame, shown with reduced motion or when motion is paused).
// Every CSS animation is paused and seeked frame by frame, so the GIF never depends on timing.
// Usage: node scripts/build-tour-gifs.mjs [scene ...]   Needs ffmpeg and cwebp on PATH.
import { chromium } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const scenes = process.argv.slice(2).length ? process.argv.slice(2) : ['calculations', 'organizations'];
const FPS = 20, SECONDS = 6.5, HOLD = 1.2;   // the last frame is held so the result reads before the loop restarts

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 960, height: 630 }, deviceScaleFactor: 1 });
for (const scene of scenes) {
  const frames = mkdtempSync(join(tmpdir(), 'citely-tour-'));
  try {
    await page.goto(pathToFileURL(join(root, 'scripts/tour-scenes.html')).href + '?scene=' + scene);
    await page.evaluate(() => document.fonts.ready);
    const total = Math.round(FPS * SECONDS);
    for (let i = 0; i < total; i++) {
      await page.evaluate(ms => document.getAnimations().forEach(a => { a.pause(); a.currentTime = ms; }), (i / FPS) * 1000);
      await page.screenshot({ path: join(frames, String(i).padStart(4, '0') + '.png') });
    }
    const out = join(root, 'public/tour', scene);
    const input = ['-y', '-v', 'error', '-framerate', String(FPS), '-i', join(frames, '%04d.png')];
    execFileSync('ffmpeg', [...input, '-vf', `tpad=stop_mode=clone:stop_duration=${HOLD},split[a][b];[a]palettegen=max_colors=96:stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle`, out + '.gif']);
    execFileSync('cwebp', ['-quiet', '-q', '82', join(frames, String(total - 1).padStart(4, '0') + '.png'), '-o', out + '.webp']);
    console.log('wrote', out + '.gif');
  } finally {
    rmSync(frames, { recursive: true, force: true });
  }
}
await browser.close();

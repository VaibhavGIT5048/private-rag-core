import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

// The server accepts only the avatar styles, parts and organization icons the interface offers (APP/accounts/avatars.py reads two generated lists).
// These tests fail when a bundle is updated and the lists are not regenerated, so the picker can never offer something the server refuses.
const here = path.dirname(fileURLToPath(import.meta.url));
const publicDir = path.join(here, '..', 'public');
const accounts = path.join(here, '..', '..', 'APP', 'accounts');
const read = file => fs.readFileSync(file, 'utf8');

const sandbox = () => { const context = {globalThis: null, window: null}; context.globalThis = context; context.window = context; vm.createContext(context); return context; };

test('every avatar style and part the bundle draws is in avatar_options.json, and nothing else', () => {
  const context = sandbox();
  vm.runInContext(read(path.join(publicDir, 'citely-avatune.js')), context);
  const themes = context.AvatuneKit.themes;
  const allowed = JSON.parse(read(path.join(accounts, 'avatar_options.json')));
  assert.deepEqual(Object.keys(allowed).sort(), Object.keys(themes).sort());
  for (const [theme, kinds] of Object.entries(allowed)) {
    for (const kind of ['hair', 'eyes', 'mouth', 'faceHair', 'glasses', 'accessories', 'body']) {
      const offered = themes[theme][kind] ? Object.keys(themes[theme][kind]).sort() : [];
      assert.deepEqual([...(kinds[kind] || [])].sort(), offered, `${theme}.${kind}`);
    }
  }
});

test('every organization icon the picker offers is in org_icon_options.json, and nothing else', () => {
  const context = sandbox();
  vm.runInContext(read(path.join(publicDir, 'citely-org-icons.js')), context);
  const offered = context.RD_ORG_ICONS;
  const allowed = JSON.parse(read(path.join(accounts, 'org_icon_options.json')));
  for (const [set, names] of Object.entries(allowed)) assert.deepEqual([...names].sort(), Array.from(offered[set], item => item[0]).sort(), set);
  for (const set of Object.keys(offered)) if (set !== 'Tools') assert.ok(allowed[set], `${set} is offered but not allowed`);
});

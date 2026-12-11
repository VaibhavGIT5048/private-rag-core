import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

// The buddy beside an answer has no state of its own: its look is a pure reading of what the chat already knows.
const here = path.dirname(fileURLToPath(import.meta.url));
const context = {TextEncoder, matchMedia: () => ({matches: false})}; context.window = context; context.globalThis = context; vm.createContext(context);
vm.runInContext(fs.readFileSync(path.join(here, '..', 'public', 'citely-blobatar.js'), 'utf8'), context);
vm.runInContext(fs.readFileSync(path.join(here, '..', 'public', 'citely-chat-buddy.js'), 'utf8'), context);
const B = context.CitelyChatBuddy;

test('the look is read from the chat facts, failure first', () => {
  assert.equal(B.look({}), 'idle');
  assert.equal(B.look({latest: true}), 'happy');
  assert.equal(B.look({thinking: true, latest: true}), 'thinking');
  assert.equal(B.look({failed: true, thinking: true, latest: true}), 'sad');
});

test('each look is its own drawing, decorative, and the same input always draws the same thing', () => {
  const drawn = ['idle', 'thinking', 'happy', 'sad'].map(l => B.html(l));
  assert.equal(new Set(drawn.map(h => h.replace(/data-look="[a-z]+"/, ''))).size, 4);
  for (const h of drawn) { assert.match(h, /^<span class="av citely sm chat-buddy" data-look="(idle|thinking|happy|sad)" aria-hidden="true"><span class="cb-face"><svg /); assert.match(h, /<\/span><\/span>$/); }
  assert.equal(B.html('happy'), B.html('happy'));
  assert.equal(B.html('thinking').match(/<svg viewBox="0 0 100 100"/g).length, 3);      // searching: three faces take turns
  assert.match(B.quips('thinking'), /^<span class="cb-quips" aria-hidden="true"><span>Searching your pages/);
});

test('an unknown look falls back to idle, and nothing from it reaches the markup', () => {
  assert.equal(B.html('"><img src=x>'), B.html('idle'));
});

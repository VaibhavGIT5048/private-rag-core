import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

// #72 chat reactions: the server sends [{emoji, user_id}]; the page groups them in a fixed order and folds in one change.
const here = path.dirname(fileURLToPath(import.meta.url));
const ctx = {RD: {esc: s => String(s).replace(/[&<>"']/g, c => '&#' + c.charCodeAt(0) + ';')}, CitelyAPI: {asset: p => p}};
ctx.window = ctx; vm.createContext(ctx);
vm.runInContext(fs.readFileSync(path.join(here, '..', 'public', 'citely-org-notes.js'), 'utf8'), ctx);
const {grouped, toggled, html} = ctx.OrgReactions;
const plain = v => JSON.parse(JSON.stringify(v));

test('grouped: fixed order, counts, mine, unknown names dropped', () => {
  const list = [{emoji: 'fire', user_id: 'a'}, {emoji: 'heart', user_id: 'me'}, {emoji: 'fire', user_id: 'me'}, {emoji: 'skull', user_id: 'a'}];
  assert.deepEqual(plain(grouped(list, 'me')), [{emoji: 'heart', count: 1, mine: true}, {emoji: 'fire', count: 2, mine: true}]);
  assert.deepEqual(plain(grouped([], 'me')), []);
  assert.deepEqual(plain(grouped(undefined, 'me')), []);
});

test('toggled: adding twice is one, removing what is not there is a no-op, others are kept', () => {
  const start = [{emoji: 'fire', user_id: 'a'}];
  const once = toggled(toggled(start, 'heart', 'me', true), 'heart', 'me', true);
  assert.equal(once.filter(r => r.emoji === 'heart').length, 1);
  assert.deepEqual(plain(toggled(start, 'heart', 'me', false)), start);
  assert.deepEqual(plain(toggled(once, 'heart', 'me', false)), start);
});

test('html: a message id is escaped and the row of choices shows only when open', () => {
  const m = {id: '"><img src=x onerror=alert(1)>', reactions: [{emoji: 'heart', user_id: 'me'}]};
  const closed = html(m, 'me', false), open = html(m, 'me', true);
  assert.ok(!closed.includes('<img src=x'));
  assert.ok(!closed.includes('rx-palette'));
  assert.equal((open.match(/data-rx-react=/g) || []).length, 6);
  assert.match(open, /data-rx-react="heart"[^>]*aria-pressed="true"/);
});

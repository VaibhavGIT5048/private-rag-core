import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
// Source merges must also promote the feature switches required by the readers.
const frontend = readFileSync(new URL('../../.github/workflows/deploy-frontend.yml', import.meta.url), 'utf8');
const backend = readFileSync(new URL('../../.github/workflows/deploy-backend.yml', import.meta.url), 'utf8');
for (const environment of ['prod', 'dev']) {
  test(`${environment} deployment enables every original Office reader`, () => {
    const block = frontend.split(`- name: Build ${environment} bundle`)[1]?.split('\n      - name:')[0];
    assert.ok(block, 'deployment build step must exist');
    for (const format of ['DOCX', 'XLSX', 'PPTX']) {
      assert.match(block, new RegExp(`NEXT_PUBLIC_VIEWER_${format}: ['"]true['"]`));
    }
  });
}
test('backend deployments persist originals and native cell/slide anchors', () => {
  const block = backend.split('- name: Deploy image to Container App')[1]?.split('\n      - name:')[0];
  assert.ok(block);
  assert.match(block, /--set-env-vars/);
  for (const name of ['ORIGINALS_ENABLED', 'NATIVE_CHUNKS_XLSX', 'NATIVE_CHUNKS_PPTX']) assert.match(block, new RegExp(`${name}=true`));
});

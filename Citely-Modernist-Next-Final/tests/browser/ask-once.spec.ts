import {test, expect, Page} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';

const open = async (page: Page) => {
  await page.goto('studio.html?space=org');
  await page.locator('button.lx-name[data-open="doc1"]').click();
  await expect(page.locator('#message-input')).toBeVisible();
};
const send = async (page: Page, text: string) => {
  await page.locator('#message-input').fill(text);
  await page.locator('#message-input').press('Enter');
};
const asked = (api: any) => api.log.filter((r: any) => r.path === '/query/stream').map((r: any) => r.body);
const userMessages = (page: Page) => page.locator('#messages .message.own');

test('a question that failed goes back to the box once, and asking again reuses its id', async ({page}) => {
  await signedIn(page);
  const api = await mockApi(page, {queryFailures: 1});
  await open(page);
  await send(page, 'What is the price?');
  await expect(page.locator('#message-input')).toHaveValue('What is the price?');
  await expect(userMessages(page)).toHaveCount(0);                    // not left behind to be duplicated
  await page.locator('#message-input').press('Enter');
  await expect(page.locator('#messages')).toContainText('ANSWER FOR doc1');
  await expect(userMessages(page)).toHaveCount(1);
  const [first, second] = asked(api);
  expect(first.client_question_id).toMatch(/^[A-Za-z0-9_-]{8,64}$/);
  expect(second.client_question_id).toBe(first.client_question_id);
});

test('an answer is kept by the server: nothing is saved from the browser, and a reload shows it', async ({page}) => {
  await signedIn(page);
  const api = await mockApi(page, {chatSaveFailures: 5});            // any save of the conversation record would fail
  await open(page);
  await send(page, 'What is the price?');
  await expect(page.locator('#messages')).toContainText('ANSWER FOR doc1');
  await expect(page.locator('#message-input')).toHaveValue('');
  await expect(page.locator('#save-state')).toContainText('All changes saved');
  expect(api.log.filter((r: any) => r.method === 'PUT' && r.path.startsWith('/state/chat:'))).toEqual([]);
  expect(asked(api)[0].conversation_id).toBe('org:doc1');
  await page.reload();
  await expect(page.locator('#messages')).toContainText('What is the price?');
  await expect(page.locator('#messages')).toContainText('ANSWER FOR doc1');
  expect(asked(api)).toHaveLength(1);                                  // nothing asked (or charged) twice
});

test('a question asked in another tab is part of the same conversation here', async ({page}) => {
  await signedIn(page);
  const api = await mockApi(page);
  api.turns.set('org:doc1', [{id: 'turn-other', question: 'Asked in another tab', answer: 'Answered there', sources: [], created_at: '2026-11-15T09:00:00Z'}]);
  await open(page);
  await expect(page.locator('#messages')).toContainText('Asked in another tab');
  await send(page, 'What is the price?');
  await expect(page.locator('#messages')).toContainText('ANSWER FOR doc1');
  await page.reload();
  await expect(page.locator('#messages')).toContainText('Answered there');
  await expect(page.locator('#messages')).toContainText('ANSWER FOR doc1');
});

test('messages a conversation record kept from before are still shown, and never rewritten', async ({page}) => {
  await signedIn(page);
  const api = await mockApi(page);
  const older = [{id: 'old-q', role: 'user', name: 'You', text: 'An older question', time: '', citations: []}];
  api.records.set('chat:org:doc1', {value: {members: [], invites: [], access: 'private', messages: older}, revision: 1});
  await open(page);
  await expect(page.locator('#messages')).toContainText('An older question');
  await send(page, 'What is the price?');
  await expect(page.locator('#messages')).toContainText('ANSWER FOR doc1');
  await page.locator('#notes-editor').fill('A note');
  await page.locator('#save-changes').click();
  await expect(page.locator('#save-state')).toContainText('All changes saved');
  expect(api.records.get('chat:org:doc1')!.value.messages).toEqual(older);
});

test('clearing a conversation clears its messages on the server', async ({page}) => {
  await signedIn(page);
  const api = await mockApi(page);
  page.on('dialog', d => d.accept());
  await open(page);
  await send(page, 'What is the price?');
  await expect(page.locator('#messages')).toContainText('ANSWER FOR doc1');
  await page.locator('[data-dx-pop="tools"]').click();
  await page.locator('[data-dx-clear-chat]').click();
  await expect(page.locator('#toast')).toContainText('Conversation cleared.');
  expect(api.turns.get('org:doc1')).toBeUndefined();
  await page.reload();
  await expect(page.locator('#messages')).not.toContainText('ANSWER FOR doc1');
});

test('a conversation deleted in another tab is never written back from this one', async ({page}) => {
  await signedIn(page);
  const api = await mockApi(page, {chatConflictOnce: 'deleted'});
  await open(page);
  await expect(page.locator('#notes-editor')).toBeEnabled();
  await page.locator('#notes-editor').fill('A note');
  await page.locator('#save-changes').click();
  await expect(page.locator('#toast')).toContainText('This conversation was cleared or deleted in another tab. Reload to continue.');
  expect([...api.records.keys()].some(k => k.startsWith('chat:'))).toBe(false);
});

/** /query/stream answered only when the test says, and abandoned when the page aborts it. */
async function heldStream(page: Page, firstLine?: string) {
  await page.addInitScript(line => {
    const w = window as any, real = window.fetch.bind(window);
    w.__aborted = 0;
    window.fetch = (input: any, init?: any) => {
      const url = typeof input === 'string' ? input : input.url;
      if (!url.endsWith('/query/stream')) return real(input, init);
      if (line) return Promise.resolve(new Response(line + '\n', {status: 200, headers: {'Content-Type': 'application/x-ndjson'}}));
      return new Promise((_, reject) => init?.signal?.addEventListener('abort', () => { w.__aborted++; reject(new DOMException('aborted', 'AbortError')); }));
    };
  }, firstLine);
}

test('a question can be stopped, and comes back to the box to ask again', async ({page}) => {
  await signedIn(page);
  await heldStream(page);
  await mockApi(page);
  await open(page);
  await send(page, 'What is the price?');
  await expect(page.locator('#thinking')).toBeVisible();
  await page.getByRole('button', {name: 'Stop answering'}).click();
  await expect(page.locator('#thinking')).toHaveCount(0);
  await expect(page.locator('#message-input')).toHaveValue('What is the price?');
  expect(await page.evaluate(() => (window as any).__aborted)).toBe(1);
  await expect(page.getByRole('button', {name: 'Send message'})).toBeVisible();
});

test('an answer that arrives garbled is a clear error, not a crash', async ({page}) => {
  const errors: string[] = [];
  page.on('pageerror', e => errors.push(String(e)));
  await signedIn(page);
  await heldStream(page, '{"type": "delta", "te');
  await mockApi(page);
  await open(page);
  await send(page, 'What is the price?');
  await expect(page.getByText('The answer could not be read. Please ask again.')).toBeVisible();
  await expect(page.locator('#message-input')).toHaveValue('What is the price?');
  expect(errors).toEqual([]);
});

test('a question can be asked while the notes are saving', async ({page}) => {
  await signedIn(page);
  const api = await mockApi(page, {delayMs: {'/conversations/': 1500}});
  await open(page);
  await expect(page.locator('#notes-editor')).toBeEnabled();
  await page.locator('#notes-editor').fill('A note');
  await page.locator('#save-changes').click();
  await expect(page.locator('#save-state')).toContainText('Saving');
  await send(page, 'What is the price?');
  await expect(page.locator('#messages')).toContainText('ANSWER FOR doc1');
  expect(asked(api)).toHaveLength(1);
  await expect(page.locator('#save-state')).toContainText('All changes saved');
});

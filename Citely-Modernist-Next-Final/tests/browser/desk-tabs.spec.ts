import {test, expect, Page} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';
import {orgApi, studyGroup} from './org-mock';
import {liveApi, DEFAULT_PAGES} from './live-mock';

// Owner, 2026-12-02: the right-hand panel of a desk has three tabs, and each one shows only its own content.
// Notes: the note editor, saved notes and New note. Highlights: the Select control and the highlights. Citations: Keep citations and the kept citations.
// Nothing from another tab may be visible. Personal desk and organization desk follow the same rule.

const at = '2026-12-01T10:00:00Z';
const HIGHLIGHT = {id: 'h1', kind: 'highlight', document_id: 'doc1', conversation_id: 'org:doc1', workspace_id: 'org', citation_id: null, page_number: 1,
  quote: 'Highlighted passage', page_char_start: 0, page_char_end: 19, extraction_version: 'v1', anchor: null, created_at: at, updated_at: at};
const KEPT = {id: 'k1', kind: 'citation', document_id: 'doc1', conversation_id: 'org:doc1', workspace_id: 'org', citation_id: 'c-k1', page_number: 1,
  quote: 'Kept passage', page_char_start: 0, page_char_end: 13, extraction_version: 'v1', anchor: null, created_at: at, updated_at: at};

// The personal desk: a saved highlight and a kept citation of the same document.
async function openPersonalDesk(page: Page) {
  await signedIn(page);
  await mockApi(page, {annotations: {'org:doc1': [HIGHLIGHT, KEPT]}});
  await page.goto('studio.html?desk=doc1&space=org');
  await expect(page.locator('.dx-shell')).toBeVisible();
  await expect(page.locator('#notes-editor')).toBeEnabled();
}
const personal = (page: Page) => page.locator('.notes-pane');

// The personal panel keeps every tab in the page and hides the two it is not showing.
async function expectPersonalOnly(page: Page, tab: 'notes' | 'hls' | 'cites') {
  const notesOnly = [page.locator('#notes-editor'), page.locator('[data-new-note]')];
  const hlOnly = [page.locator('[data-pick-all="hls"]'), page.locator('#highlight-list .highlight-card')];
  const citesOnly = [page.locator('#keep-citations'), page.locator('[data-pick-all="cites"]'), page.locator('#citation-list .highlight-card')];
  const shown = {notes: notesOnly, hls: hlOnly, cites: citesOnly}[tab];
  const others = [...notesOnly, ...hlOnly, ...citesOnly].filter(l => !shown.includes(l));
  for (const l of shown) await expect(l).toBeVisible();
  for (const l of others) await expect(l).toBeHidden();
}

test.describe('personal desk: the panel shows one tab at a time', () => {
  test('Notes shows only the notes: editor, saved notes and New note', async ({page}) => {
    await openPersonalDesk(page);
    await personal(page).locator('[data-dx-tab="notes"]').click();
    await expectPersonalOnly(page, 'notes');
  });

  test('Highlights shows only the Select control and the highlights', async ({page}) => {
    await openPersonalDesk(page);
    await personal(page).locator('[data-dx-tab="hls"]').click();
    await expect(page.locator('#highlight-list .highlight-card')).toHaveCount(1);
    await expectPersonalOnly(page, 'hls');
  });

  test('Citations shows only Keep citations and the kept citations', async ({page}) => {
    await openPersonalDesk(page);
    await personal(page).locator('[data-dx-tab="cites"]').click();
    await expect(page.locator('#citation-list .highlight-card')).toHaveCount(1);
    await expectPersonalOnly(page, 'cites');
  });
});

// The organization desk renders only the active tab's body, so the other tabs' content is absent.
const ORG_NOTE_BY_OTHER = {id: 'n-asha', author_id: 'u-asha', author_name: 'Asha Rao', content: 'A note from another member', updated_at: at, revision: 1};
const ORG_HIGHLIGHT = {id: 'oh1', document_id: 'od1', author_id: 'u1', author_name: 'Test Person', page_number: 1, quote: 'Org passage', anchor: null, created_at: at};
const ORG_KEPT = {id: 'ok1', document_id: 'od1', kind: 'citation', citation_id: 'cit-a', page_number: 1, quote: 'Org kept passage', page_char_start: 0,
  page_char_end: 17, extraction_version: 'v1', anchor: null, created_at: at};

async function openOrgDesk(page: Page) {
  await signedIn(page);
  await mockApi(page, {me: {name: 'Test Person'} as any});
  await orgApi(page, {orgs: [studyGroup('owner')]});
  await liveApi(page, {role: 'owner', messages: [], notes: [ORG_NOTE_BY_OTHER], highlights: [ORG_HIGHLIGHT], pages: DEFAULT_PAGES()});
  await page.route(/127\.0\.0\.1:8000\/orgs\/org-sg\/(citations|documents\/od1\/citations)$/, r => r.fulfill({json: {citations: [ORG_KEPT]}}));
  await page.goto('studio.html?space=org&org=org-sg');
  await expect(page.locator('.lx-shell')).toBeVisible();
  await page.locator('[data-org-open="od1"]').first().click();
  await expect(page.locator('.rd.desk.org-desk')).toBeVisible();
  await expect(page.locator('.conn')).toHaveAttribute('data-state', 'live');
  await expect(page.locator('#notes [data-tab="cites"] .n')).toHaveText('1');
}
const orgTab = (page: Page, key: string) => page.locator(`#notes [data-tab="${key}"]`).click();

test.describe('organization desk: the panel shows one tab at a time', () => {
  test('My note shows only the note editor', async ({page}) => {
    await openOrgDesk(page);
    await orgTab(page, 'mine');
    await expect(page.locator('#my-note')).toBeVisible();
    await expect(page.locator('#notes [data-note]')).toHaveCount(0);
    await expect(page.locator('#notes [data-hl]')).toHaveCount(0);
    await expect(page.locator('#notes .od-kept')).toHaveCount(0);
  });

  test('Everyone’s notes shows only the other members’ notes', async ({page}) => {
    await openOrgDesk(page);
    await orgTab(page, 'all');
    await expect(page.locator('#notes [data-note="n-asha"]')).toBeVisible();
    await expect(page.locator('#my-note')).toHaveCount(0);
    await expect(page.locator('#notes [data-hl]')).toHaveCount(0);
    await expect(page.locator('#notes .od-kept')).toHaveCount(0);
  });

  test('Highlights shows only the highlights', async ({page}) => {
    await openOrgDesk(page);
    await orgTab(page, 'hls');
    await expect(page.locator('#notes [data-hl="oh1"]')).toBeVisible();
    await expect(page.locator('#my-note')).toHaveCount(0);
    await expect(page.locator('#notes [data-note]')).toHaveCount(0);
    await expect(page.locator('#notes .od-kept')).toHaveCount(0);
  });

  test('Citations shows only the kept citations', async ({page}) => {
    await openOrgDesk(page);
    await orgTab(page, 'cites');
    await expect(page.locator('#notes .od-kept')).toHaveCount(1);
    await expect(page.locator('#my-note')).toHaveCount(0);
    await expect(page.locator('#notes [data-note]')).toHaveCount(0);
    await expect(page.locator('#notes [data-hl]')).toHaveCount(0);
  });
});

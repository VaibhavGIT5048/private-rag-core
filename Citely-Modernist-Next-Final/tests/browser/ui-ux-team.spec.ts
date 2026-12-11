import {test, expect, Page} from '@playwright/test';
import {mockApi, signedIn} from './mock-api';
import {orgApi, studyGroup} from './org-mock';

// Team, phase 1 (#71, #73-#85, #91, #92): the page reads like the Library. No hero; the crumb is the title; one quick-action bar
// (member search, places left, cards or list, Invite members); member cards with their real pictures; live without a refresh.
const AVATAR = {theme: 'micah', skin: 6, hairColor: 0, bg: 0, parts: {mouth: 'smile'}, initials: false};

async function team(page: Page, role: 'owner' | 'reader' = 'owner') {
  await signedIn(page); await mockApi(page, {me: {name: 'Test Person'} as any});
  const group = studyGroup(role); group.members.find(m => m.id === 'u-priya')!.avatar = AVATAR;
  const api = await orgApi(page, {orgs: [group]});
  await page.goto('studio.html?space=org&org=org-sg');
  await page.locator('[data-org-tab="team"]').click();
  await expect(page.locator('.mem-card[data-member="u-priya"]')).toBeVisible();
  return api;
}

test.describe('Team page', () => {
  test('#71 no quick notes: no composer, no note on a card, no quick-notes request', async ({page}) => {
    const api = await team(page);
    await expect(page.locator('[data-qn-text],.qn-note,.qn-slot,.qn-compose')).toHaveCount(0);
    await expect(page.locator('body')).not.toContainText('Your quick note');
    expect(api.calls.filter(c => c.path.includes('quick-notes'))).toEqual([]);
  });

  test('#79-#81 no hero: the crumb "Study Group / Team" is the title, and Back/Forward sit beside the logo', async ({page}) => {
    await team(page);
    await expect(page.locator('.whead')).toHaveCount(0);
    await expect(page.locator('.wtop h1.lx-title')).toHaveText('Study Group / Team');
    await expect(page.locator('.lx-side .lx-brand-row [data-history="-1"]')).toBeVisible();
    await expect(page.locator('.wtop [data-history]')).toHaveCount(0);
  });

  test('#82-#85 one bar: search, places left, cards or list, Invite members opens the invitation', async ({page}) => {
    const api = await team(page);
    const bar = page.locator('.team-bar');
    await expect(bar.locator('#team-search')).toBeVisible();
    await expect(bar.locator('.team-left')).toHaveText('2 of 6 places left');
    await page.locator('#team-search').fill('priya');
    await expect(page.locator('.team-grid .mem-card')).toHaveCount(1);
    await page.locator('#team-search').fill('');
    await bar.locator('[data-team-layout="list"]').click();
    await expect(page.locator('.team-grid')).toHaveClass(/as-list/);
    await expect(bar.locator('[data-team-layout="list"]')).toHaveAttribute('aria-pressed', 'true');
    await bar.getByRole('button', {name: 'Invite members'}).click();
    const dialog = page.locator('#modal[open]');
    await dialog.locator('#org-invite-email').fill('new.person@example.com');
    await dialog.locator('#org-invite-form [type=submit]').click();
    await expect(page.locator('#modal[open]')).toHaveCount(0);
    await expect(page.locator('.mem-card.pending', {hasText: 'new.person@example.com'})).toBeVisible();
    await expect(bar.locator('.team-left')).toHaveText('1 of 6 places left');
    expect(api.calls.filter(c => c.method === 'POST' && c.path.endsWith('/invitations'))).toHaveLength(1);
  });

  test('#77 #78 cards show the saved picture; Details is a profile view with a large picture', async ({page}) => {
    await team(page);
    await expect(page.locator('.mem-card[data-member="u-priya"] .av.pic > .mono-ic > svg')).toBeVisible();
    await expect(page.locator('.mem-card[data-member="u-arjun"] .av.pic')).toHaveCount(0);   // no saved picture: initials
    await page.locator('.mem-card[data-member="u-priya"] [data-person]').click();
    const hero = page.locator('#modal .person-hero');
    await expect(hero.locator('.mono-ic > svg')).toBeVisible();
    expect((await hero.locator('.mono-ic').boundingBox())!.width).toBeGreaterThanOrEqual(96);
    await expect(hero).toContainText('Priya Shah');
  });

  test('#74 #75 Change role is a real button, and the card shows the new role at once', async ({page}) => {
    await team(page);
    await page.locator('select[data-role-of="u-arjun"]').selectOption('editor');
    const confirm = page.locator('#org-role-confirm');
    await expect(confirm).toHaveClass(/\bbtn\b/);
    await expect(confirm).toHaveClass(/\bprimary\b/);
    await confirm.click();
    await expect(page.locator('select[data-role-of="u-arjun"]')).toHaveValue('editor');
  });

  test('#73 #91 #92 a change made elsewhere shows without a refresh', async ({page}) => {
    await page.clock.install();
    const api = await team(page);
    const org = api.orgs[0];
    org.members.push({id: 'u-sam', email: 'sam@example.com', name: 'Sam Lee', role: 'editor', joined_at: new Date().toISOString()});
    org.invitations = [];
    org.members.find(m => m.id === 'u-priya')!.role = 'reader';
    await page.clock.fastForward(11_000);
    await expect(page.locator('.mem-card[data-member="u-sam"]')).toBeVisible();
    await expect(page.locator('.mem-card.pending')).toHaveCount(0);
    await expect(page.locator('select[data-role-of="u-priya"]')).toHaveValue('reader');
  });

  test('#73 a background re-read that fails keeps the list on screen', async ({page}) => {
    await page.clock.install();
    await team(page);
    await page.route(/\/orgs\/org-sg\/members$/, r => r.fulfill({status: 503, json: {detail: 'Try again'}}));
    await page.clock.fastForward(11_000);
    await page.clock.runFor(60_000);                                                     // through the read's own retries
    await expect.poll(() => page.evaluate('ORG.memState')).not.toBe('loading');
    await page.locator('#team-search').fill('pri');                                     // any later redraw
    await expect(page.locator('.mem-card[data-member="u-priya"]')).toBeVisible();
    await expect(page.locator('.org-failed')).toHaveCount(0);
  });

  test('#76 a refresh stays on Team', async ({page}) => {
    await team(page);
    await expect(page).toHaveURL(/[?&]view=team\b/);
    await page.reload();
    await expect(page.locator('.mem-card[data-member="u-priya"]')).toBeVisible();
    await expect(page.locator('.wtop h1.lx-title')).toHaveText('Study Group / Team');
  });
});

import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const publicDir = path.join(here, '..', 'public');
const read = f => fs.readFileSync(path.join(publicDir, f), 'utf8');

function loadAvatarEnv() {
  const context = {
    globalThis: null,
    window: null,
    document: { addEventListener: () => {} },
  };
  context.globalThis = context;
  context.window = context;
  vm.createContext(context);
  vm.runInContext(read('citely-avatune.js'), context);
  vm.runInContext(read('citely-avatar.js'), context);
  return { AvatuneKit: context.AvatuneKit, RDAV: context.RDAV };
}

function innerGroups(svg) {
  return [...svg.matchAll(/<g transform="[^"]*"(?: style="color: ([^"]*)")?>([\s\S]*?)<\/g>/g)]
    .map(m => ({ color: m[1] || '', body: m[2] }))
    .filter(g => g.body.trim().length > 0);
}

test('all 13 HAIRC colors produce distinct SVG body graphics across all 12+1 hair parts and 4 facial/brow parts', () => {
  const { AvatuneKit, RDAV } = loadAvatarEnv();
  const hairTargets = [
    ['ashley', 'hair', 'shortHair'],
    ['pacovqzz', 'hair', 'curly'],
    ['pacovqzz', 'hair', 'long'],
    ['pacovqzz', 'hair', 'medium'],
    ['pacovqzz', 'hair', 'mohawk'],
    ['pacovqzz', 'hair', 'short'],
    ['pawel', 'hair', 'bald'],
    ['pawel', 'hair', 'curly'],
    ['pawel', 'hair', 'elvis'],
    ['pawel', 'hair', 'mediumTopknot'],
    ['pawel', 'hair', 'shortTopknot'],
    ['pawel', 'hair', 'stylish'],
    ['pawel', 'hair', 'messy'],
  ];

  for (const [theme, cat, part] of hairTargets) {
    const renderedBodies = new Set();
    for (let i = 0; i < RDAV.HAIRC.length; i++) {
      const svg = RDAV.draw({ theme, skin: 0, hairColor: i, bg: 0, parts: { [cat]: part } }, 64);
      const bodies = innerGroups(svg).map(g => g.body).join('|');
      renderedBodies.add(bodies);
    }
    assert.equal(renderedBodies.size, RDAV.HAIRC.length, `${theme}.${cat}.${part} should render 13 distinct colors in SVG body`);
  }

  // Clip rects (#fff) preserved in pacovqzz mohawk and short
  for (const part of ['mohawk', 'short']) {
    const raw = AvatuneKit.themes.pacovqzz.hair[part].code({ color: '#3E63DD', uid: 'u1' });
    assert.match(raw, /<clipPath[^>]*><path fill="#fff"/, `pacovqzz.hair.${part} clipPath rect stays #fff`);
  }

  // Facial hair & brow parts
  const scruffBodies = new Set(RDAV.HAIRC.map((_, i) => {
    const svg = RDAV.draw({ theme: 'micah', skin: 0, hairColor: i, bg: 0, parts: { faceHair: 'scruff' } }, 64);
    return innerGroups(svg).map(g => g.body).join('|');
  }));
  assert.equal(scruffBodies.size, RDAV.HAIRC.length, 'micah.faceHair.scruff should render all 13 colors');

  for (const brow of ['thin', 'thinCurly', 'thinWide']) {
    const s1 = AvatuneKit.themes.kyute.eyebrows[brow].code({ color: '#3E63DD', uid: 'u1' });
    const s2 = AvatuneKit.themes.kyute.eyebrows[brow].code({ color: '#D6409F', uid: 'u1' });
    assert.notEqual(s1, s2, `kyute.eyebrows.${brow} must use parameterized color`);
    assert.ok(s1.includes('#3E63DD'));
    assert.ok(s2.includes('#D6409F'));
  }
});

test('yanliu syncs forelockColor and faceHair to hairColor without #323232 leak', () => {
  const { RDAV } = loadAvatarEnv();
  const blueHex = RDAV.HAIRC[9][0]; // #3E63DD
  const svg = RDAV.draw({
    theme: 'yanliu',
    skin: 0,
    hairColor: 9,
    bg: 0,
    parts: { hair: 'braids', faceHair: 'mustache' },
  }, 64);
  assert.ok(svg.includes(blueHex));
  // Hair, forelock, and faceHair groups must use blueHex, never #323232 in forelock
  const hairMatches = svg.match(new RegExp(blueHex, 'gi')) || [];
  assert.ok(hairMatches.length >= 3, `expected hair, forelock, and faceHair to use ${blueHex}`);
  assert.ok(!svg.includes(`style="color: #323232"><svg xmlns="http://www.w3.org/2000/svg" width="191" height="108"`), 'forelock must not leak #323232');
});

test('RDAV.hasHeadwear and RDAV.pickerHTML headwear notice pill + XSS escaping', () => {
  const { RDAV } = loadAvatarEnv();
  assert.equal(typeof RDAV.hasHeadwear, 'function');

  for (const cfg of [
    { theme: 'micah', parts: { hair: 'turban' } },
    { theme: 'ashley', parts: { hair: 'hijab' } },
    { theme: 'yanliu', parts: { hair: 'hijab' } },
    { theme: 'pacovqzz', parts: { hair: 'curlyBandana' } },
    { theme: 'pacovqzz', parts: { hair: 'longBeanie' } },
    { theme: 'pacovqzz', parts: { hair: 'mediumCap' } },
    { theme: 'pawel', parts: { hair: 'beanie' } },
  ]) {
    assert.equal(RDAV.hasHeadwear(cfg), true, `expected headwear=true for ${JSON.stringify(cfg)}`);
  }

  assert.equal(RDAV.hasHeadwear({ theme: 'pawel', parts: { hair: 'curly' } }), false);
  assert.equal(RDAV.hasHeadwear(null), false);

  // Switch picker to custom tab by checking pickerHTML when headwear is selected
  // (pickerHTML draws the custom view only on ui.tab === 'custom'; let's verify via click or check if headwear note appears in custom mode)
  const { RDAV: RDAV2, context } = (() => {
    let clickHandler = null;
    const ctx = {
      globalThis: null,
      window: null,
      document: { addEventListener: (ev, fn) => { if (ev === 'click') clickHandler = fn; } },
    };
    ctx.globalThis = ctx;
    ctx.window = ctx;
    vm.createContext(ctx);
    vm.runInContext(read('citely-avatune.js'), ctx);
    vm.runInContext(read('citely-avatar.js'), ctx);
    // Simulate switching tab to 'custom'
    clickHandler({
      target: {
        closest: sel => sel === '[data-av]' ? {
          dataset: { av: 'tab', v: 'custom' },
          closest: s => s === '.avpick' ? {} : null,
        } : null,
      },
    });
    return { RDAV: ctx.RDAV, context: ctx };
  })();

  const htmlWithHeadwear = RDAV2.pickerHTML({
    theme: 'pawel', skin: 0, hairColor: 3, bg: 0, parts: { hair: 'beanie' }, initials: false,
  }, '<script>alert(1)</script>');
  assert.match(htmlWithHeadwear, /class="tag grey av-headwear-note"/);
  assert.ok(!htmlWithHeadwear.includes('<script>alert(1)</script>'), 'name must be XSS escaped');

  const htmlWithoutHeadwear = RDAV2.pickerHTML({
    theme: 'pawel', skin: 0, hairColor: 3, bg: 0, parts: { hair: 'curly' }, initials: false,
  }, 'Alice');
  assert.ok(!htmlWithoutHeadwear.includes('av-headwear-note'));
});

test('RDAV.draw safely guards out-of-bounds SKIN, HAIRC, BGS, and invalid configs', () => {
  const { RDAV } = loadAvatarEnv();
  assert.equal(RDAV.draw(null, 64), '');
  assert.equal(RDAV.draw({ theme: 'unknown', skin: 0, hairColor: 0, bg: 0 }, 64), '');

  const fallbackSvg = RDAV.draw({ theme: 'micah', skin: 999, hairColor: -5, bg: NaN, parts: {} }, 64);
  assert.ok(fallbackSvg.startsWith('<svg'), 'out-of-bounds indices must fallback safely without throwing');
});

// SheetJS CE exposes fills on cells, but drops the style index needed for fonts,
// alignment and borders. Read those references from the already-unzipped OOXML.
// Only whitelisted CSS properties are produced; workbook text is never HTML.
export type Format = { css: Record<string, string>; size: number; wrap: boolean; vertical: string };
const children = (el: Element | undefined | null, name: string) => Array.from(el?.children || []).filter(e => e.localName === name);
const child = (el: Element | undefined | null, name: string) => children(el, name)[0];
const val = (el: Element | undefined, attr = 'val') => el?.getAttribute(attr) || '';
const on = (el: Element | undefined) => !!el && !['0', 'false', 'none'].includes(val(el));
const indexed = ('000000 FFFFFF FF0000 00FF00 0000FF FFFF00 FF00FF 00FFFF 000000 FFFFFF FF0000 00FF00 0000FF FFFF00 FF00FF 00FFFF 800000 008000 000080 808000 800080 008080 C0C0C0 808080 9999FF 993366 FFFFCC CCFFFF 660066 FF8080 0066CC CCCCFF 000080 FF00FF FFFF00 00FFFF 800080 800000 008080 0000FF 00CCFF CCFFFF CCFFCC FFFF99 99CCFF FF99CC CC99FF FFCC99 3366FF 33CCCC 99CC00 FFCC00 FF9900 FF6600 666699 969696 003366 339966 003300 333300 993300 993366 333399 333333').split(' ');
export function workbookFormatting(wb: any) {
  const xml = (path: string): Document | undefined => {
    const content = wb.files?.[path]?.content;
    if (!content) return;
    const text = typeof content === 'string' ? content : new TextDecoder().decode(content);
    const doc = new DOMParser().parseFromString(text, 'application/xml');
    return doc.getElementsByTagName('parsererror').length ? undefined : doc;
  };
  const resolve = (base: string, target: string) => new URL(target, 'https://workbook.invalid/' + base).pathname.slice(1);
  const workbookPath = (wb.Directory?.workbooks?.[0] || 'xl/workbook.xml').replace(/^\//, '');
  const relPath = workbookPath.replace(/([^/]+)$/, '_rels/$1.rels');
  const rels = Array.from(xml(relPath)?.getElementsByTagNameNS('*', 'Relationship') || []);
  const part = (type: string, fallback: string) => {
    const rel = rels.find(r => val(r, 'Type').endsWith('/' + type) && val(r, 'TargetMode') !== 'External');
    return rel ? resolve(workbookPath, val(rel, 'Target')) : fallback;
  };
  const styles = xml(part('styles', 'xl/styles.xml'))?.documentElement;
  const scheme = xml(part('theme', 'xl/theme/theme1.xml'))?.getElementsByTagNameNS('*', 'clrScheme')[0];
  const themeOrder = ['lt1', 'dk1', 'lt2', 'dk2', 'accent1', 'accent2', 'accent3', 'accent4', 'accent5', 'accent6', 'hlink', 'folHlink'];
  const theme = themeOrder.map(name => {
    const c = child(scheme, name)?.firstElementChild;
    return c?.getAttribute('lastClr') || c?.getAttribute('val') || '';
  });
  const customIndexed = children(child(child(styles, 'colors'), 'indexedColors'), 'rgbColor');
  const color = (el: Element | undefined) => {
    if (!el) return '';
    let rgb = val(el, 'rgb');
    if (el.hasAttribute('theme')) rgb = theme[Number(val(el, 'theme'))];
    if (el.hasAttribute('indexed')) rgb = val(customIndexed[Number(val(el, 'indexed'))], 'rgb') || indexed[Number(val(el, 'indexed'))];
    if (!rgb || !/^(?:[\da-f]{2})?[\da-f]{6}$/i.test(rgb)) return '';
    rgb = rgb.slice(-6);
    const tint = Math.max(-1, Math.min(1, Number(val(el, 'tint')) || 0));
    // Excel tints HSL luminance, preserving hue and saturation.
    if (tint) {
      const channels = [0, 2, 4].map(i => parseInt(rgb.slice(i, i + 2), 16) / 255);
      const max = Math.max(...channels), min = Math.min(...channels), lum = (max + min) / 2;
      const next = tint < 0 ? lum * (1 + tint) : lum * (1 - tint) + tint;
      const scale = (1 - Math.abs(2 * lum - 1)) ? (1 - Math.abs(2 * next - 1)) / (1 - Math.abs(2 * lum - 1)) : 0;
      rgb = channels.map(c => Math.round(Math.max(0, Math.min(1, next + (c - lum) * scale)) * 255).toString(16).padStart(2, '0')).join('');
    }
    return '#' + rgb;
  };
  const fonts = children(child(styles, 'fonts'), 'font'), fills = children(child(styles, 'fills'), 'fill');
  const borders = children(child(styles, 'borders'), 'border');
  const bases = children(child(styles, 'cellStyleXfs'), 'xf');
  const formats: Format[] = children(child(styles, 'cellXfs'), 'xf').map(xf => {
    const base = bases[Number(val(xf, 'xfId'))];
    const id = (name: string) => Number(xf.getAttribute(name) ?? base?.getAttribute(name) ?? 0);
    const font = fonts[id('fontId')], fill = child(fills[id('fillId')], 'patternFill');
    const alignment = child(xf, 'alignment') || child(base, 'alignment');
    const size = Math.max(1, Number(val(child(font, 'sz'))) || 10) * 96 / 72;
    const css: Record<string, string> = {fontSize: size + 'px', lineHeight: '1.15'};
    const name = val(child(font, 'name'));
    if (name) css.fontFamily = JSON.stringify(name) + ', Calibri, Arial, sans-serif';
    if (on(child(font, 'b'))) css.fontWeight = '700';
    if (on(child(font, 'i'))) css.fontStyle = 'italic';
    const decorations = [on(child(font, 'u')) ? 'underline' : '', on(child(font, 'strike')) ? 'line-through' : ''].filter(Boolean);
    if (decorations.length) css.textDecoration = decorations.join(' ');
    const fg = color(child(font, 'color'));
    if (fg) css.color = fg;
    const bg = val(fill, 'patternType') === 'solid' ? color(child(fill, 'fgColor')) : '';
    if (bg) css.backgroundColor = bg;
    const horizontal = val(alignment, 'horizontal');
    if (['left', 'center', 'right', 'justify'].includes(horizontal)) css.textAlign = horizontal;
    const indent = Number(val(alignment, 'indent'));
    if (indent > 0) css.paddingLeft = (6 + Math.min(indent, 250) * size) + 'px';
    for (const side of ['left', 'right', 'top', 'bottom']) {
      const edge = child(borders[id('borderId')], side), kind = val(edge, 'style');
      if (!kind || kind === 'none') continue;
      const width = kind === 'thick' ? 3 : /medium|double/.test(kind) ? 2 : 1;
      const style = kind === 'double' ? 'double' : /dash/i.test(kind) ? 'dashed' : /dotted|hair/.test(kind) ? 'dotted' : 'solid';
      css['border' + side[0].toUpperCase() + side.slice(1)] = `${width}px ${style} ${color(child(edge, 'color')) || '#000000'}`;
    }
    return {css, size, wrap: ['1', 'true'].includes(val(alignment, 'wrapText')), vertical: val(alignment, 'vertical') || 'bottom'};
  });
  const fallback: Format = {css: {}, size: 13, wrap: false, vertical: 'center'};
  const sheetNodes = Array.from(xml(workbookPath)?.getElementsByTagNameNS('*', 'sheet') || []);
  return (name: string) => {
    const node = sheetNodes.find(s => val(s, 'name') === name);
    const relId = Array.from(node?.attributes || []).find(a => a.localName === 'id')?.value;
    const rel = rels.find(r => val(r, 'Id') === relId && val(r, 'TargetMode') !== 'External');
    const doc = rel ? xml(resolve(workbookPath, val(rel, 'Target'))) : undefined;
    const cells = new Map<string, number>();
    for (const c of Array.from(doc?.getElementsByTagNameNS('*', 'c') || [])) if (c.hasAttribute('s')) cells.set(val(c, 'r'), Number(val(c, 's')));
    const rowStyles = new Map<number, number>();
    for (const row of Array.from(doc?.getElementsByTagNameNS('*', 'row') || [])) if (row.hasAttribute('s')) rowStyles.set(Number(val(row, 'r')) - 1, Number(val(row, 's')));
    const cols = Array.from(doc?.getElementsByTagNameNS('*', 'col') || []);
    const format = (r: number, c: number, address: string) => formats[cells.get(address) ?? rowStyles.get(r) ?? Number(val(cols.find(col => c + 1 >= Number(val(col, 'min')) && c + 1 <= Number(val(col, 'max'))), 'style'))] || fallback;
    const defaultHeight = Number(doc?.getElementsByTagNameNS('*', 'sheetFormatPr')[0]?.getAttribute('defaultRowHeight')) * 96 / 72;
    return {format, defaultHeight};
  };
}

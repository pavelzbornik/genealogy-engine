/**
 * Full 360° multi-generation ancestor fan chart SVG generator (11 rings, gen 0–10),
 * ported directly from legacy tools/fan_chart.py and fed live from engine.sqlite.
 * Works identically for Czech and French family repositories via ProjectConfig.
 */
import { displayName } from './database/readerNames.ts';
import { isRestrictedId } from './restricted.ts';
import { withDb, getProjectConfig } from './db.ts';
import { getDictionary, tpl } from '../i18n/index.ts';
import { YEAR_COLUMNS, leftOutNote, personYears, signLegend } from './yearText.ts';
import { recordKindLabel } from './personLabels.ts';

const RINGS: Array<[number, number]> = [
  [0, 240],
  [240, 440],
  [440, 650],
  [650, 880],
  [880, 1100],
  [1100, 1380],
  [1380, 1640],
  [1640, 1870],
  [1870, 2010],
  [2010, 2130],
  [2130, 2240],
  [2240, 2320],
  [2320, 2390],
  [2390, 2450],
];

const DEFAULT_BASE: Record<number, string> = {
  8: '#EFB45F',
  9: '#F09A78',
  10: '#E58AA6',
  11: '#B99AE0',
  12: '#86B8E8',
  13: '#6FCBB9',
  14: '#9CD17A',
  15: '#D3D46A',
};

const LIGHT: Record<number, number> = {
  3: 0.0,
  4: 0.18,
  5: 0.32,
  6: 0.44,
  7: 0.55,
  8: 0.64,
  9: 0.72,
  10: 0.78,
  11: 0.82,
  12: 0.85,
  13: 0.88,
};

const SIDE_COL: Record<number, string> = { 0: '#E9DFCF', 1: '#D6E2EC' };
const EMPTY = '#ECE8E0';
// A parent the records never name: hatched slot, end bar, and a fainter hatch out to the rim.
const UNNAMED_FILL = 'url(#unnamed-hatch)';
const UNNAMED_DEFS =
  '<pattern id="unnamed-hatch" patternUnits="userSpaceOnUse" width="14" height="14" patternTransform="rotate(45)">' +
  '<rect width="14" height="14" fill="#EFE9DF"/><line x1="0" y1="0" x2="0" y2="14" stroke="#A89B86" stroke-width="4"/></pattern>' +
  '<pattern id="unnamed-hatch-faint" patternUnits="userSpaceOnUse" width="14" height="14" patternTransform="rotate(45)">' +
  '<rect width="14" height="14" fill="#F8F5EF"/><line x1="0" y1="0" x2="0" y2="14" stroke="#D3C9B9" stroke-width="2.5"/></pattern>';
// Illegitimacy within the last 100 years is sensitive; older marks, or ones with consent, are shown.
const UNNAMED_PRIVATE_YEARS = 100;
const FONT = 'Helvetica Neue, Helvetica, Arial, sans-serif';
const MINF: Record<number, number> = { 5: 15, 6: 13, 7: 11, 8: 9.5, 9: 8.5, 10: 7.5, 11: 6.5, 12: 5.5, 13: 5 };
const MAXF: Record<number, number> = { 5: 26, 6: 22, 7: 18, 8: 14, 9: 11, 10: 9, 11: 7.5, 12: 6.5, 13: 6 };

function esc(s: string): string {
  return String(s ?? '').replace(/[&<>"']/g, (c) => ({
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    "'": '&#39;',
  }[c] || c));
}

function mix(hex: string, t: number): string {
  const h = hex.startsWith('#') && hex.length === 7 ? hex : '#EFB45F';
  const r = parseInt(h.slice(1, 3), 16);
  const g = parseInt(h.slice(3, 5), 16);
  const b = parseInt(h.slice(5, 7), 16);
  const m = (c: number) => Math.round(c + (255 - c) * t).toString(16).padStart(2, '0').toUpperCase();
  return `#${m(r)}${m(g)}${m(b)}`;
}

function genOf(k: number): number {
  return Math.floor(Math.log2(k));
}

function anglesOf(k: number): [number, number] {
  const g = genOf(k);
  const n = Math.pow(2, g);
  const i = k - n;
  const span = 360 / n;
  return [180 + i * span, 180 + (i + 1) * span];
}

function fitFont(text: string, avail: number, fmax: number, fmin: number): number {
  return Math.max(fmin, Math.min(fmax, avail / (0.56 * Math.max(text.length, 1))));
}

function shortLineDesc(text: string, name: string): string {
  let t = (text || '').split(';')[0].trim();
  const re = /\.(\s+|$)/g;
  let m: RegExpExecArray | null;
  while ((m = re.exec(t)) !== null) {
    const after = t.slice(m.index + m[0].length, m.index + m[0].length + 1);
    const beforeWords = t.slice(0, m.index).split(/\s+/).filter(Boolean);
    const lastWord = beforeWords[beforeWords.length - 1] ?? '';
    if ((!after || after === after.toUpperCase()) && lastWord.length >= 4) {
      t = t.slice(0, m.index);
      break;
    }
  }
  t = t.replace(/[. ]+$/, '');
  const limit = Math.max(30, 84 - name.length);
  if (t.length > limit) {
    const cut = t.slice(0, limit);
    const sp = cut.lastIndexOf(' ');
    t = (sp > 10 ? cut.slice(0, sp) : cut).replace(/[,;:–\- ]+$/, '') + '…';
  }
  return t;
}

type ParentRole = 'father' | 'mother';

interface UnnamedMark {
  line: string;
  other: string;
  public: boolean;
}

interface FanPerson {
  description?: boolean;
  name: string;
  years: string;
  /** The same with signs, for a slot where the words don't fit. */
  shortYears?: string;
  st: string;
  href: string;
  slug: string;
  origK: number;
  birthYear?: number | null;
  living?: boolean;
  unnamed?: Partial<Record<ParentRole, UnnamedMark>>;
  popYears?: string;
}

export function renderFanChartSvg(mode: 'web' | 'poster' = 'web', dbPath?: string, fromSlug?: string) {
  const cfg = getProjectConfig(dbPath);
  const dict = getDictionary(cfg.locale);
  const ancPrefix = cfg.url_policy?.ancestor_prefix || '/osoba/';

  const baseColors: Record<number, string> = { ...DEFAULT_BASE };
  const lineNames: Record<number, [string, string]> = {};
  for (const l of cfg.lineages ?? []) {
    if (l.legacy_k) {
      const lk = Number(l.legacy_k);
      if (l.color) baseColors[lk] = l.color;
      lineNames[lk] = [l.name, l.desc || ''];
    }
  }

  const { byK, names, knownCount, docCount, recCount, maxGen } = withDb((db) => {
    const rows = db.prepare(`
      SELECT p.id, p.slug, p.full_name, p.extra_json,
             pc.primary_kekule, pc.all_kekules_json, pc.derived_status,
             ${YEAR_COLUMNS}, pc.is_living
      FROM persons p
      JOIN person_computed pc ON pc.person_id = p.id
      WHERE pc.is_direct_ancestor = 1
    `).all() as Array<Record<string, any>>;

    const recsRow = db.prepare('SELECT COUNT(*) AS c FROM records').get() as { c: number };
    const parentOf = new Map<string, Partial<Record<ParentRole, string>>>();
    for (const rel of db.prepare(`
      SELECT r.to_person_id AS child, r.role, p.full_name
      FROM relationships r LEFT JOIN persons p ON p.id = r.from_person_id
      WHERE r.kind = 'parent_child' AND r.status = 'accepted' AND r.role IN ('father', 'mother')
    `).all() as Array<Record<string, any>>) {
      const m = parentOf.get(String(rel.child)) ?? {};
      m[rel.role as ParentRole] = String(rel.full_name || '');
      parentOf.set(String(rel.child), m);
    }
    const recordLine = (id: string): string => {
      const rec = db.prepare('SELECT kind, year FROM records WHERE id = ?').get(id) as { kind?: string; year?: number } | undefined;
      if (!rec) return '';
      // Lowercase so the line continues the label ("křest 1871") rather than reading as a heading.
      const kind = rec.kind ? recordKindLabel(rec.kind, dict).toLocaleLowerCase(cfg.locale || 'cs') : '';
      return [kind, rec.year ?? ''].filter(Boolean).join(' ');
    };
    const map = new Map<number, FanPerson>();
    const uniqueNames = new Set<string>();
    let known = 0;
    let doc = 0;
    let mg = 0;

    for (const r of rows) {
      let extra: Record<string, any> = {};
      try {
        extra = r.extra_json ? JSON.parse(String(r.extra_json)) : {};
      } catch {}
      let ks: number[] = [];
      try {
        ks = r.all_kekules_json ? JSON.parse(String(r.all_kekules_json)) : [];
      } catch {}
      if (!ks.length && r.primary_kekule) ks = [Number(r.primary_kekule)];

      const name = displayName(db, cfg.locale, r);
      const st = String(r.derived_status || 'unk');
      const yrs = personYears(r, cfg.locale, extra.years_text);
      const shortYears = personYears(r, cfg.locale, extra.years_text, true);
      const token = r.slug ? String(r.slug) : String(r.id);
      const href = isRestrictedId(r.id) ? '' : `${ancPrefix}${token}/`;

      // A parent mark only counts while no accepted relationship gives that parent (audit flags the clash).
      let unnamed: FanPerson['unnamed'];
      const marks = extra.unnamed_parents && typeof extra.unnamed_parents === 'object' ? extra.unnamed_parents : {};
      const linked = parentOf.get(String(r.id)) ?? {};
      for (const role of ['father', 'mother'] as const) {
        const m = marks[role];
        if (!m || typeof m !== 'object' || role in linked) continue;
        const otherRole: ParentRole = role === 'father' ? 'mother' : 'father';
        unnamed = unnamed ?? {};
        unnamed[role] = {
          line: m.record_id ? recordLine(String(m.record_id)) : '',
          other: linked[otherRole] ?? '',
          public: m.public === true,
        };
      }

      const pk = Number(r.primary_kekule || ks[0] || 0);
      if (pk > 1 && !name.toLowerCase().startsWith('otec neuveden')) {
        known += 1;
        if (st === 'doc') doc += 1;
        if (r.full_name) uniqueNames.add(String(r.full_name));
      }

      for (const k of ks) {
        if (k < 1) continue;
        const g = genOf(k);
        if (g > mg) mg = g;
        if (g < RINGS.length) {
          map.set(k, {
            name, description: name !== r.full_name, years: yrs, shortYears, st, href, slug: token, origK: k,
            birthYear: r.birth_year != null ? Number(r.birth_year) : null, living: Boolean(r.is_living), unnamed,
          });
        }
      }
    }

    const sortedNames = Array.from(uniqueNames).sort((a, b) => a.localeCompare(b, cfg.locale || 'cs'));
    return {
      byK: map,
      names: sortedNames,
      knownCount: known,
      docCount: doc,
      recCount: Number(recsRow?.c ?? 0),
      maxGen: mg,
    };
  }, dbPath);

  let activeByK = byK;
  let activeMaxGen = maxGen;
  let rootLabel = '';
  if (fromSlug) {
    let baseEntry: [number, FanPerson] | null = null;
    for (const entry of byK.entries()) {
      if (entry[1].slug === fromSlug && (!baseEntry || entry[0] < baseEntry[0])) {
        baseEntry = entry;
      }
    }
    if (baseEntry) {
      const [baseK, basePerson] = baseEntry;
      rootLabel = basePerson.years ? `${basePerson.name} (${basePerson.years})` : basePerson.name;
      const rerooted = new Map<number, FanPerson>();
      let rMaxGen = 0;
      const visit = (origK: number, relK: number) => {
        const p = byK.get(origK);
        if (!p) return;
        const g = genOf(relK);
        if (g >= RINGS.length) return;
        if (g > rMaxGen) rMaxGen = g;
        rerooted.set(relK, p);
        visit(origK * 2, relK * 2);
        visit(origK * 2 + 1, relK * 2 + 1);
      };
      visit(baseK, 1);
      activeByK = rerooted;
      activeMaxGen = rMaxGen;
    }
  }

  // Slots of parents the records never name, keyed by slot. They carry the label as their name,
  // link to the child, and close the line.
  const buildYear = new Date().getFullYear();
  const unnamedSlots = new Map<number, FanPerson>();
  for (const [k, child] of activeByK) {
    if (!child.unnamed) continue;
    const old = !child.living && (child.birthYear != null
      ? child.birthYear <= buildYear - UNNAMED_PRIVATE_YEARS
      : genOf(child.origK) >= 4);
    for (const [role, slot] of [['father', 2 * k], ['mother', 2 * k + 1]] as const) {
      const mark = child.unnamed[role];
      if (!mark || activeByK.has(slot) || genOf(slot) >= RINGS.length || !(old || mark.public)) continue;
      const otherTpl = role === 'father' ? dict.fan.unnamedOtherMother : dict.fan.unnamedOtherFather;
      unnamedSlots.set(slot, {
        name: role === 'father' ? dict.fan.unnamedFather : dict.fan.unnamedMother,
        years: mark.line,
        st: 'unnamed',
        href: child.href,
        slug: child.slug,
        origK: slot,
        popYears: [mark.other ? tpl(otherTpl, { name: mark.other }) : '', mark.line].filter(Boolean).join(' · '),
      });
    }
  }

  const isWeb = mode === 'web';
  const maxRingIdx = fromSlug
    ? Math.min(RINGS.length - 1, Math.max(2, activeMaxGen + 1))
    : Math.min(RINGS.length - 1, Math.max(10, activeMaxGen));
  const outerR = RINGS[maxRingIdx][1];
  // The closed wedge ends at the outermost ring that holds slots, not at the canvas edge.
  const wedgeR = RINGS[Math.min(maxRingIdx, activeMaxGen + 1)][1];
  const W = isWeb ? outerR * 2 + 40 : 4600;
  const H = isWeb ? outerR * 2 + 40 : 5650;
  const CX = isWeb ? outerR + 20 : W / 2;
  const CY = isWeb ? outerR + 20 : 2760;

  const pt = (r: number, a: number): [number, number] => {
    const t = (a * Math.PI) / 180;
    return [CX + r * Math.sin(t), CY - r * Math.cos(t)];
  };

  const sector = (r0: number, r1: number, a0: number, a1: number): string => {
    const large = a1 - a0 > 180 ? 1 : 0;
    const [x0, y0] = pt(r1, a0);
    const [x1, y1] = pt(r1, a1);
    const [x2, y2] = pt(r0, a1);
    const [x3, y3] = pt(r0, a0);
    if (r0 === 0) {
      return `M${CX},${CY} L${x0.toFixed(1)},${y0.toFixed(1)} A${r1},${r1} 0 ${large} 1 ${x1.toFixed(1)},${y1.toFixed(1)} Z`;
    }
    return (
      `M${x0.toFixed(1)},${y0.toFixed(1)} A${r1},${r1} 0 ${large} 1 ${x1.toFixed(1)},${y1.toFixed(1)} ` +
      `L${x2.toFixed(1)},${y2.toFixed(1)} A${r0},${r0} 0 ${large} 0 ${x3.toFixed(1)},${y3.toFixed(1)} Z`
    );
  };

  const fillOf = (k: number): string => {
    const g = genOf(k);
    if (unnamedSlots.has(k)) return UNNAMED_FILL;
    const p = activeByK.get(k);
    if (!p || p.st === 'unk') return EMPTY;
    if (g === 0) return '#5B4A3A';
    const colorK = p.origK >= 8 ? p.origK : k;
    const colorG = genOf(colorK);
    if (colorG <= 2) return SIDE_COL[(colorK >> (colorG - 1)) & 1] || EMPTY;
    const anc3 = colorK >> (colorG - 3);
    const c = mix(baseColors[anc3] || '#EFB45F', LIGHT[g] ?? 0.78);
    return p.st === 'prob' || p.st === 'mh' ? mix(c, 0.45) : c;
  };

  const slotSet = new Set<number>();
  for (const k of activeByK.keys()) {
    if (genOf(k) < RINGS.length) slotSet.add(k);
    for (const c of [2 * k, 2 * k + 1]) {
      if (genOf(c) < RINGS.length) slotSet.add(c);
    }
  }
  const slots = Array.from(slotSet).sort((a, b) => a - b);

  const paths: string[] = [];
  const defs: string[] = [UNNAMED_DEFS];
  const texts: string[] = [];
  const links: string[] = [];
  const signed: string[] = [];
  const yearsLeftOut = new Set<string>();
  // Words that would shrink below this share of their size give way to signs.
  const MIN_SHRINK = 0.75;
  const withTitle = (p: FanPerson, shown: string): string => {
    if (shown === p.years) return esc(shown);
    signed.push(shown);
    return `<title>${esc(p.years)}</title>${esc(shown)}`;
  };

  for (const k of slots) {
    const g = genOf(k);
    const [r0, r1] = RINGS[g];
    const [a0, a1] = g === 0 ? [0, 360] : anglesOf(k);
    if (g === 0) {
      paths.push(`<circle cx="${CX}" cy="${CY}" r="${r1}" fill="${fillOf(k)}" stroke="#fff" stroke-width="3"/>`);
    } else {
      paths.push(`<path d="${sector(r0, r1, a0, a1)}" fill="${fillOf(k)}" stroke="#FBF8F2" stroke-width="${g < 6 ? 3 : 1.6}"/>`);
    }
    const unnamed = unnamedSlots.get(k);
    if (unnamed) {
      // Fainter hatch from the slot out to the rim, then a bar on the slot's outer edge.
      if (r1 < wedgeR) {
        paths.push(`<path d="${sector(r1, wedgeR, a0, a1)}" fill="url(#unnamed-hatch-faint)" stroke="#FBF8F2" stroke-width="${g < 6 ? 3 : 1.6}"/>`);
      }
      const pad = (a1 - a0) * 0.06;
      const rb = r1 - 5;
      const [xa, ya] = pt(rb, a0 + pad);
      const [xb, yb] = pt(rb, a1 - pad);
      paths.push(`<path d="M${xa.toFixed(1)},${ya.toFixed(1)} A${rb},${rb} 0 ${a1 - a0 > 180 ? 1 : 0} 1 ${xb.toFixed(1)},${yb.toFixed(1)}" fill="none" stroke="#8A8278" stroke-width="${g < 6 ? 5 : 3}" stroke-linecap="round"/>`);
    }
    const p = activeByK.get(k) ?? unnamed;
    if (!p) continue;

    if (isWeb && p.href) {
      const shape = g === 0 ? `<circle cx="${CX}" cy="${CY}" r="${r1}"/>` : `<path d="${sector(r0, r1, a0, a1)}"/>`;
      const popYears = p.popYears ?? p.years;
      links.push(`<a href="${esc(p.href)}" data-slug="${esc(p.slug)}" data-name="${esc(p.name)}" data-years="${esc(popYears)}"${unnamed ? ' data-unnamed="1"' : ''} aria-label="${esc(p.name)}${popYears ? ' ' + esc(popYears) : ''}">${shape}</a>`);
    }

    const unknown = p.st === 'unk';
    const style = unnamed
      ? 'font-style="italic" fill="#6E6153"'
      : unknown
      ? 'font-style="italic" fill="#8A8278"'
      : p.st === 'prob' || p.st === 'mh'
      ? 'font-style="italic" fill="#2B2620"'
      : 'fill="#1F1A15"';

    if (g === 0) {
      texts.push(`<text x="${CX}" y="${CY - 8}" text-anchor="middle" font-size="44" font-weight="700" fill="#FFF8EE">${esc(p.name)}</text>`);
      if (p.years) {
        texts.push(`<text x="${CX}" y="${CY + 46}" text-anchor="middle" font-size="34" fill="#F1E3CF">${esc(p.years)}</text>`);
      }
      continue;
    }

    const am = (a0 + a1) / 2;
    if (g <= 4) {
      const rm = (r0 + r1) / 2;
      const lines: Array<[string, number, string]> = [];
      if (g === 3 && lineNames[k] && !unnamed) {
        lines.push([lineNames[k][0].toUpperCase(), 21, 'font-weight="700" letter-spacing="4" fill="#5A4632"']);
      }
      const nameSizes: Record<number, number> = { 1: 40, 2: 34, 3: 30, 4: 27 };
      const yrSizes: Record<number, number> = { 1: 30, 2: 27, 3: 24, 4: 22 };
      lines.push([p.name, nameSizes[g], `font-weight="600" ${style}`]);
      if (p.years) {
        // The innermost line of the slot has the least room.
        const room = (((a1 - a0) * 0.92 * Math.PI) / 180) * (r0 + yrSizes[g]);
        const wordsFit = room / (0.56 * p.years.length) >= yrSizes[g] * MIN_SHRINK;
        lines.push([wordsFit ? p.years : p.shortYears ?? p.years, yrSizes[g], style]);
      }

      const gap = lines.map(([, s]) => s * 1.25);
      const total = gap.reduce((a, b) => a + b, 0);
      const bottom = (am % 360) > 90 && (am % 360) < 270;
      let cur = rm + total / 2;
      let order: Array<[string, number, string, number]> = lines.map(([t, s, a], idx) => {
        const h = gap[idx];
        cur -= h;
        return [t, s, a, cur + h * 0.28];
      });
      if (bottom) {
        const radii = order.map((o) => o[3]).reverse();
        order = order.map(([t, s, a], idx) => [t, s, a, radii[idx] + s * 0.55]);
      }
      order.forEach(([t, sRaw, a, r], j) => {
        const pid = `p${k}_${j}`;
        const pad = Math.min(3.0, (a1 - a0) * 0.04);
        const b0 = a0 + pad;
        const b1 = a1 - pad;
        const arcLen = (((b1 - b0) * Math.PI) / 180) * r;
        const s = Math.min(sRaw, arcLen / (0.56 * Math.max(t.length, 1)));
        let d: string;
        if (bottom) {
          const [xa, ya] = pt(r, b1);
          const [xb, yb] = pt(r, b0);
          d = `M${xa.toFixed(1)},${ya.toFixed(1)} A${r.toFixed(1)},${r.toFixed(1)} 0 ${b1 - b0 > 180 ? 1 : 0} 0 ${xb.toFixed(1)},${yb.toFixed(1)}`;
        } else {
          const [xa, ya] = pt(r, b0);
          const [xb, yb] = pt(r, b1);
          d = `M${xa.toFixed(1)},${ya.toFixed(1)} A${r.toFixed(1)},${r.toFixed(1)} 0 ${b1 - b0 > 180 ? 1 : 0} 1 ${xb.toFixed(1)},${yb.toFixed(1)}`;
        }
        defs.push(`<path id="${pid}" d="${d}" fill="none"/>`);
        texts.push(`<text font-size="${s.toFixed(1)}" ${a}><textPath href="#${pid}" startOffset="50%" text-anchor="middle">${t === p.shortYears ? withTitle(p, t) : esc(t)}</textPath></text>`);
      });
    } else {
      const rm = (r0 + r1) / 2;
      const depth = r1 - r0 - 22;
      const arc = (((a1 - a0) * Math.PI) / 180) * rm;
      let f1 = fitFont(p.name, depth, MAXF[g] ?? 9, MINF[g] ?? 7.5);
      const [ymax, ymin] = [(MAXF[g] ?? 9) * 0.85, (MINF[g] ?? 7.5) * 0.9];
      const wordsFit = depth / (0.56 * Math.max(p.years.length, 1)) >= ymin;
      const years = wordsFit ? p.years : p.shortYears ?? p.years;
      let f2 = years ? fitFont(years, depth, ymax, ymin) : 0;
      // Fewer characters allow larger type. It must not push the years out of a narrow slot.
      if (!wordsFit && arc < (f1 + f2) * 1.15) f2 = ymin;
      const two = Boolean(years && arc >= (f1 + f2) * 1.15);
      if (!two) f1 = Math.min(f1, arc / 1.25);
      if (!two && p.years) yearsLeftOut.add(p.slug);
      const rot = (am % 360) < 180 ? am - 90 : am + 90;
      const [x, y] = pt(rm, am);
      const tw = `transform="translate(${x.toFixed(1)},${y.toFixed(1)}) rotate(${rot.toFixed(2)})"`;
      if (two) {
        const h = (f1 + f2) * 1.08;
        texts.push(
          `<g ${tw}><text y="${(-h / 2 + f1 * 0.85).toFixed(1)}" text-anchor="middle" font-size="${f1.toFixed(1)}" font-weight="600" ${style}>${esc(p.name)}</text>` +
          `<text y="${(h / 2 - f2 * 0.15).toFixed(1)}" text-anchor="middle" font-size="${f2.toFixed(1)}" ${style}>${withTitle(p, years)}</text></g>`
        );
      } else {
        texts.push(
          `<g ${tw}><text y="${(f1 * 0.35).toFixed(1)}" text-anchor="middle" font-size="${f1.toFixed(1)}" font-weight="600" ${style}>${esc(p.name)}</text></g>`
        );
      }
    }
  }

  const signs = signLegend(signed, cfg.locale);
  if (isWeb) {
    const legend = signs ? `<text class="fan-signs" x="${W - 60}" y="${H - 50}" text-anchor="end" font-size="48" fill="#5E5245">${esc(signs)}</text>` : '';
    const svg =
      `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${W} ${H}" font-family="${FONT}" class="fan">` +
      `<defs>${defs.join('')}</defs>${paths.join('')}${texts.join('')}${legend}` +
      `<g class="fan-links">${links.join('')}</g></svg>`;
    return { svg, names, count: knownCount, rootLabel };
  }

  // Poster mode (full title, legend, footer). On the website the pop-up shows the years that have no room.
  const posterSigns = [signs, leftOutNote(yearsLeftOut.size, cfg.locale)].filter(Boolean).join(' · ');
  const root = byK.get(1);
  const rootName = root && (!root.href || root.description) ? root.name : (root?.name || 'Root').split(' ')[0]; // a hidden person's label stays whole
  const subText = tpl(dict.fan.posterSubtitle, {
    known: knownCount,
    gens: maxGen + 1,
    doc: docCount,
    recs: recCount,
  });
  const titleSvg =
    `<text x="${W / 2}" y="250" text-anchor="middle" font-family="Georgia, 'Times New Roman', serif" font-size="128" fill="#3B2E22">${esc(cfg.name || 'Genealogy')}</text>` +
    `<text x="${W / 2}" y="370" text-anchor="middle" font-size="50" fill="#6B5A48">${esc(subText)}</text>`;

  const lx = 300;
  const ly = CY + 2240 + 170;
  const legend: string[] = [];
  const lineItems = [8, 9, 10, 11, 12, 13, 14, 15].filter((k) => lineNames[k]).map((k) => [k, lineNames[k][0], lineNames[k][1]] as const);
  lineItems.forEach(([k, nm, d], idx) => {
    const col = Math.floor(idx / 4);
    const row = idx % 4;
    const x = lx + col * 1950;
    const y = ly + row * 78;
    legend.push(
      `<rect x="${x}" y="${y - 40}" width="52" height="52" rx="8" fill="${baseColors[k]}"/>` +
      `<text x="${x + 76}" y="${y}" font-size="40"><tspan font-weight="700" fill="#3B2E22">${esc(nm)}</tspan>` +
      `<tspan fill="#5E5245"> – ${esc(shortLineDesc(d, nm))}</tspan></text>`
    );
  });
  const sy = ly + 4 * 78 + 50;
  legend.push(
    `<rect x="${lx}" y="${sy - 34}" width="44" height="44" rx="6" fill="${mix(baseColors[8], 0.2)}"/>` +
    `<text x="${lx + 64}" y="${sy}" font-size="36" fill="#3B2E22">${esc(dict.fan.posterDoc)}</text>` +
    `<rect x="${lx + 520}" y="${sy - 34}" width="44" height="44" rx="6" fill="${mix(mix(baseColors[8], 0.2), 0.45)}"/>` +
    `<text x="${lx + 584}" y="${sy}" font-size="36" font-style="italic" fill="#3B2E22">${esc(dict.fan.posterProb)}</text>` +
    `<rect x="${lx + 1000}" y="${sy - 34}" width="44" height="44" rx="6" fill="${EMPTY}"/>` +
    `<text x="${lx + 1064}" y="${sy}" font-size="36" fill="#3B2E22">${esc(dict.fan.posterUnk)}</text>` +
    `<rect x="${lx + 1500}" y="${sy - 34}" width="44" height="44" rx="6" fill="${UNNAMED_FILL}"/>` +
    `<text x="${lx + 1564}" y="${sy}" font-size="36" font-style="italic" fill="#3B2E22">${esc(dict.fan.posterUnnamed)}</text>` +
    `<text x="${lx}" y="${sy + 70}" font-size="36" fill="#5E5245">${esc(tpl(dict.fan.posterNote, { root: rootName }))}</text>` +
    (posterSigns ? `<text x="${W - lx}" y="${sy + 70}" text-anchor="end" font-size="36" fill="#5E5245">${esc(posterSigns)}</text>` : '')
  );
  const footer = `<text x="${W / 2}" y="${H - 50}" text-anchor="middle" font-size="36" fill="#7A6B5B">${esc(cfg.site?.footer_note || '')}</text>`;

  const svg =
    `<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" font-family="${FONT}">` +
    `<rect width="${W}" height="${H}" fill="#FBF8F2"/><defs>${defs.join('')}</defs>` +
    `${titleSvg}${paths.join('')}${texts.join('')}${legend.join('')}${footer}</svg>`;
  return { svg, names, count: knownCount };
}

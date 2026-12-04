import { cs } from './cs.ts';
import { fr } from './fr.ts';
import { en } from './en.ts';
import type { Dictionary, Locale } from './types.ts';

const DICTS: Record<Locale, Dictionary> = { cs, fr, en };

export function getDictionary(locale?: string): Dictionary {
  const key = (locale || 'cs').toLowerCase().slice(0, 2) as Locale;
  return DICTS[key] ?? cs;
}

export function localeTag(locale: Locale): string {
  if (locale === 'fr') return 'fr-FR';
  if (locale === 'en') return 'en-US';
  return 'cs-CZ';
}

export function pluralize(n: number, forms: [string, string, string], locale: Locale): string {
  if (locale === 'cs') {
    return n === 1 ? forms[0] : n >= 2 && n <= 4 ? forms[1] : forms[2];
  }
  return n === 1 ? forms[0] : forms[2];
}

export function tpl(template: string, vars: Record<string, string | number>): string {
  return template.replace(/\{(\w+)\}/g, (_, k) => (vars[k] !== undefined ? String(vars[k]) : `{${k}}`));
}

export function formatIsoDate(iso: string | null | undefined, locale: Locale, origDate?: string, origCalendar?: string): string {
  if (!iso) return origDate || '';
  const m = iso.match(/^(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?$/);
  if (!m) return origDate || iso;
  const [, y, mo, d] = m;
  let formatted = y;
  if (mo && d) {
    if (locale === 'cs') formatted = `${Number(d)}. ${Number(mo)}. ${y}`;
    else if (locale === 'fr') formatted = `${Number(d)}/${mo}/${y}`;
    else formatted = `${y}-${mo}-${d}`;
  } else if (mo) {
    formatted = locale === 'cs' ? `${Number(mo)}/${y}` : `${mo}/${y}`;
  }
  if (origCalendar && origCalendar !== 'gregorian' && origDate) {
    return `${formatted} (${origDate})`;
  }
  return formatted;
}

export function generationLabel(g: number, locale: Locale, style: 'short' | 'full' | 'line' = 'full'): string {
  if (locale === 'cs') {
    if (g === 0) return 'Výchozí osoba';
    if (style === 'short') {
      if (g === 2) return '2. gen. (prarodiče)';
      if (g === 3) return '3. gen. (praprarodiče)';
      return `${g}. generace`;
    }
    if (style === 'line') {
      if (g === 1) return 'Rodiče (1. generace)';
      if (g === 2) return 'Prarodiče (2. generace)';
      if (g === 3) return 'Výchozí osoba rodu (3. generace)';
      if (g === 4) return 'Praprarodiče (4. generace)';
      if (g === 5) return 'Prapraprarodiče (5. generace)';
      return `${g}. generace`;
    }
    if (g === 1) return '1. generace (rodiče)';
    if (g === 2) return '2. generace (prarodiče)';
    if (g === 3) return '3. generace (praprarodiče)';
    if (g <= 5) return `${g}. generace (${'pra'.repeat(g - 1)}rodiče)`;
    return `${g}. generace`;
  }
  if (locale === 'fr') {
    if (g === 0) return 'Personne racine';
    if (style === 'line' && g === 3) return 'Ancêtre souche (3e génération)';
    if (g === 1) return '1re génération (parents)';
    if (g === 2) return style === 'short' ? '2e gén. (grands-parents)' : '2e génération (grands-parents)';
    if (g === 3) return style === 'short' ? '3e gén. (arrière-grands-parents)' : '3e génération (arrière-grands-parents)';
    return `${g}e génération`;
  }
  if (g === 0) return 'Root person';
  if (style === 'line' && g === 3) return 'Lineage root (Generation 3)';
  if (g === 1) return 'Generation 1 (parents)';
  if (g === 2) return 'Generation 2 (grandparents)';
  if (g === 3) return 'Generation 3 (great-grandparents)';
  return `Generation ${g}`;
}

export function kekuleRelation(k: number | null | undefined, locale: Locale, sex = 'U'): string {
  if (!k || k < 1) return locale === 'fr' ? 'parent' : locale === 'en' ? 'relative' : 'příbuzný';
  const g = Math.floor(Math.log2(k));
  const male = k === 1 ? sex === 'M' : k % 2 === 0;
  if (locale === 'cs') {
    if (g === 0) return 'výchozí osoba rodokmenu';
    if (g === 1) return male ? 'otec' : 'matka';
    const base = male ? 'dědeček' : 'babička';
    if (g <= 5) return 'pra'.repeat(g - 2) + base;
    return `${male ? 'předek' : 'předkyně'} v ${g}. generaci`;
  }
  if (locale === 'fr') {
    if (g === 0) return 'personne racine';
    if (g === 1) return male ? 'père' : 'mère';
    if (g === 2) return male ? 'grand-père' : 'grand-mère';
    if (g === 3) return male ? 'arrière-grand-père' : 'arrière-grand-mère';
    return `ancêtre (gén. ${g})`;
  }
  if (g === 0) return 'root person';
  if (g === 1) return male ? 'father' : 'mother';
  if (g === 2) return male ? 'grandfather' : 'grandmother';
  if (g === 3) return male ? 'great-grandfather' : 'great-grandmother';
  return `ancestor (gen. ${g})`;
}

export type { Dictionary, Locale };
export { getRoutes, EN_ROUTES, CS_ROUTES, FR_ROUTES, EXACT_ROUTE_REWRITES, PREFIX_ROUTE_REWRITES } from './routes.ts';
export type { SiteRoutes } from './routes.ts';

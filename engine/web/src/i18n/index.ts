import { cs } from './cs.ts';
import { fr } from './fr.ts';
import { en } from './en.ts';
import type { Dictionary, Locale } from './types.ts';

const DICTS: Record<Locale, Dictionary> = { cs, fr, en };

export function getDictionary(locale?: string): Dictionary {
  const key = (locale || 'cs').toLowerCase().slice(0, 2) as Locale;
  return DICTS[key] ?? cs;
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
    return `ancêtre (gén. ${g})`;
  }
  if (g === 0) return 'root person';
  if (g === 1) return male ? 'father' : 'mother';
  if (g === 2) return male ? 'grandfather' : 'grandmother';
  return `ancestor (gen. ${g})`;
}

export type { Dictionary, Locale };

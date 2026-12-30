/** What the large-print sheet of one person says (pages/person/[slug]/sheet.astro).
 *
 *  Living relatives are left out, whatever the site shows. The page says so on every sheet, so it tells nothing about
 *  this family. Restricted people and events are gone already: the data comes through `withDb`. */
import type { Dictionary, Locale } from '../i18n/types.ts';
import { yearText, yearWord } from './yearText.ts';

export interface SheetRow { label: string; lines: string[] }
export interface SheetEvent { date: string; text: string; extra: boolean }
export interface LargeSheet {
  name: string;
  subtitle: string;
  photo: { src: string; caption: string; /** Where the person's face is, to print it large. */ face: number[] | null } | null;
  family: SheetRow[];
  children: string[];
  life: SheetEvent[];
}

// 1910-05-00 and 1910-00-00 are how some sources write a month or a year alone.
const KNOWN_DATE = /^(\d{4})(?:-(?!00)(\d{2})(?:-(?!00)(\d{2})|-00)?|-00(?:-00)?)?$/;
const isFullDate = (iso: string | null | undefined): boolean => Boolean(KNOWN_DATE.exec(iso ?? '')?.[3]);

/** A date in words: "19 March 1897", "19. března 1897", "19 mars 1897". */
export function longDate(iso: string | null | undefined, year: number | null | undefined, locale: Locale): string {
  const m = KNOWN_DATE.exec(iso ?? '');
  if (!m) return year != null ? String(year) : '';
  if (!m[2]) return m[1];
  const at = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3] ?? 1)));
  const name = { en: 'en-GB', cs: 'cs-CZ', fr: 'fr-FR' }[locale] ?? 'en-GB';
  return new Intl.DateTimeFormat(name, { ...(m[3] ? { day: 'numeric' } : {}), month: 'long', year: 'numeric', timeZone: 'UTC' }).format(at)
    .replace(/^1 /, locale === 'fr' ? '1er ' : '1 ');
}

/** The age at death: exact between two full dates, "68 or 69" between two years, nothing for a rough one. */
export function ageAtDeath(birth: SheetSource | undefined, death: SheetSource | undefined): number[] {
  const exact = (ev?: SheetSource) => ev && ['day', 'exact', 'month', 'year', 'unknown'].includes(ev.precision || 'unknown') && ev.year != null;
  if (!exact(birth) || !exact(death)) return [];
  const [b, d] = [birth!.date_iso ?? '', death!.date_iso ?? ''];
  const years = death!.year! - birth!.year!;
  if (years < 0) return [];
  if (isFullDate(b) && isFullDate(d)) return [years - (d.slice(5) < b.slice(5) ? 1 : 0)];
  return years === 0 ? [0] : [years - 1, years];
}

interface SheetSource { id?: string; kind: string; status: string; date_iso: string | null; year: number | null; year_end?: number | null; precision?: string | null; place_name: string | null; detail?: string; occupation?: string | null; organization_name?: string | null }

const VITAL = ['birth', 'baptism', 'marriage', 'death', 'burial'];
const OTHERS = 3;

export function largeSheet(data: any, t: Dictionary, isHidden: (id: string) => boolean): LargeSheet {
  const p = data.person;
  const w = t.sheet;
  const locale = t.locale;
  const fill = (text: string, values: Record<string, unknown>) => text.replace(/\{(\w+)\}/g, (_, k) => String(values[k] ?? ''));
  const shown = (x: any) => !x.is_living && !isHidden(String(x.id));
  const withYears = (x: any) => [x.full_name, x.years].filter(Boolean).join(', ');
  const spouse = (sex: string) => (sex === 'F' ? w.wife : sex === 'M' ? w.husband : w.partner);

  const trade = data.occupations[0] as string | undefined;
  const events: SheetSource[] = data.events.filter((ev: SheetSource) => ev.status === 'accepted');
  const partners = data.partners.filter(shown);
  const marriageOf = (id: string) => events.find((ev) => ev.kind === 'marriage' && data.weddings[String(ev.id)]?.includes(String(id)));

  const family: SheetRow[] = [];
  for (const role of ['father', 'mother'] as const) {
    const parent = data.parents.find((x: any) => x.role === role && shown(x.person));
    if (parent) family.push({ label: role === 'father' ? w.father : w.mother, lines: [withYears(parent.person)] });
  }
  for (const partner of partners) {
    const wed = marriageOf(partner.id);
    const label = spouse(partner.sex);
    family.push({ label: wed?.year ? fill(w.marriedIn, { who: label, year: yearText([wed.year, wed.precision, wed.year_end], locale) }) : label, lines: [withYears(partner)] });
  }

  const date = (ev: SheetSource): string => {
    if (ev.precision === 'range' && ev.year != null) return yearText([ev.year, 'range', ev.year_end], locale);
    const word = yearWord(ev.precision, locale);
    const words = longDate(ev.date_iso, ev.year, locale);
    if (!word || !words) return words;
    // After "před" a Czech month name would need another form, a number does not.
    const plain = locale === 'cs' ? words.replace(/^(?:(\d+)\. )?\p{L}+ (\d{4})$/u, () => {
      const [, y, m, d] = KNOWN_DATE.exec(ev.date_iso!)!;
      return d ? `${Number(d)}. ${Number(m)}. ${y}` : `${Number(m)}/${y}`;
    }) : words;
    return `${word}\u00a0${plain}`;
  };
  const first = (kind: string) => events.find((ev) => ev.kind === kind);
  const place = (ev: SheetSource) => ev.place_name ?? '';
  const say = (ev: SheetSource): string => {
    const partner = ev.kind === 'marriage' ? partners.find((x: any) => data.weddings[String(ev.id)]?.includes(String(x.id))) : null;
    let text = '';
    if (locale === 'en' && VITAL.includes(ev.kind)) {
      // English takes any name and place unchanged. Czech and French would have to decline or choose an article.
      const verb = { birth: 'Born', baptism: 'Baptised', marriage: partner ? `Married ${partner.statusLabel ? partner.full_name : partner.full_name.split(' ')[0]}` : 'Married', death: 'Died', burial: 'Buried' }[ev.kind];
      text = place(ev) ? `${verb} in ${place(ev)}` : verb!;
    } else {
      const what = ev.kind === 'occupation' ? ev.occupation || ev.detail || '' : (t.eventKinds as Record<string, string>)[ev.kind] ?? ev.kind;
      text = [partner ? `${what}${locale === 'fr' ? '\u00a0' : ''}: ${partner.full_name}` : what, ev.organization_name, place(ev)].filter(Boolean).join(', ');
      text = text.charAt(0).toLocaleUpperCase(locale) + text.slice(1);
    }
    if (ev.kind !== 'death') return text;
    const age = ageAtDeath(first('birth'), ev);
    return age.length ? `${text}, ${fill(age.length === 1 ? w.aged : w.agedOr, { a: age[0], b: age[1] })}` : text;
  };
  const vital = [first('birth'), first('baptism'), ...events.filter((ev) => ev.kind === 'marriage'), first('death'), first('burial')].filter((ev): ev is SheetSource => Boolean(ev));
  // The trade under the name is not repeated as an event.
  const others = events.filter((ev) => !VITAL.includes(ev.kind) && (ev.year != null || ev.date_iso)
    && !(ev.kind === 'occupation' && [ev.occupation, ev.detail].includes(trade))).slice(0, OTHERS);
  const order = (ev: SheetSource) => `${ev.date_iso || ev.year || '9999'}`.padEnd(10, ev.kind === 'burial' ? '~' : '0');
  const life = [...vital, ...others].map((ev) => ({ ev, extra: others.includes(ev) }))
    .sort((a, b) => order(a.ev).localeCompare(order(b.ev)))
    .map(({ ev, extra }) => ({ date: date(ev), text: say(ev), extra }));

  const tradePlace = trade && events.find((ev) => ev.kind === 'occupation' && [ev.occupation, ev.detail].includes(trade) && ev.place_name)?.place_name;
  const work = trade ? (tradePlace ? (locale === 'en' ? `${trade} in ${tradePlace}` : `${trade} (${tradePlace})`) : trade) : '';
  const photos = data.documents.filter((d: any) => !d.with_living && d.has_img);
  const photo = photos.find((d: any) => d.face) ?? photos[0];
  return {
    name: p.full_name,
    subtitle: [p.years, work].filter(Boolean).join(', '),
    photo: photo ? { src: photo.img, caption: photo.caption, face: photo.face ?? null } : null,
    family,
    children: data.children.filter(shown).map((c: any) => withYears({ full_name: p.surname && c.full_name.endsWith(` ${p.surname}`) ? c.full_name.slice(0, -p.surname.length - 1) : c.full_name, years: c.years })),
    life,
  };
}

export const sheetHeadings = (t: Dictionary, sex: string) => ({
  family: sex === 'M' ? t.sheet.familyHis : sex === 'F' ? t.sheet.familyHer : t.sheet.family,
  life: sex === 'M' ? t.sheet.lifeHis : sex === 'F' ? t.sheet.lifeHer : t.sheet.life,
});

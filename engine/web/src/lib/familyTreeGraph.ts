/**
 * Builds the interactive Velká rodina graph JSON directly from engine.sqlite
 * (matching the exact schema consumed by legacy web/src/pages/velka-rodina.astro & vrTree.ts).
 */
import { displayName } from './database/readerNames.ts';
import { isRestrictedId } from './restricted.ts';
import { withDb, getProjectConfig } from './db.ts';
import { formatIsoDate, getDictionary, type Locale } from '../i18n/index.ts';
import { MARRIAGE_ROLES, sqlRoleList } from './roles.ts';
import { YEAR_COLUMNS, eventDateText, personYears, withYearWord, yearText } from './yearText.ts';

function bloodLabel(a: number, b: number, male: boolean, locale: Locale): string {
  if (locale === 'fr') {
    if (a === 0 && b === 0) return 'personne racine';
    if (a === 0) {
      if (b === 1) return male ? 'fils' : 'fille';
      if (b === 2) return male ? 'petit-fils' : 'petite-fille';
      if (b === 3) return male ? 'arrière-petit-fils' : 'arrière-petite-fille';
      return male ? `descendant (gén. ${b})` : `descendante (gén. ${b})`;
    }
    if (b === 0) {
      if (a === 1) return male ? 'père' : 'mère';
      if (a === 2) return male ? 'grand-père' : 'grand-mère';
      if (a === 3) return male ? 'arrière-grand-père' : 'arrière-grand-mère';
      return `ancêtre (gén. ${a})`;
    }
    if (a === 1 && b === 1) return male ? 'frère' : 'sœur';
    if (a === 1) {
      if (b === 2) return male ? 'neveu' : 'nièce';
      if (b === 3) return male ? 'petit-neveu' : 'petite-nièce';
      return male ? 'descendant de fratrie' : 'descendante de fratrie';
    }
    if (b === 1) {
      if (a === 2) return male ? 'oncle' : 'tante';
      if (a === 3) return male ? 'grand-oncle' : 'grand-tante';
      return `${male ? 'frère' : 'sœur'} d’un ancêtre (gén. ${a - 1})`;
    }
    const word = male ? 'cousin' : 'cousine';
    const deg = Math.min(a, b) - 1;
    if (a === b) return deg === 1 ? `${word} germain${male ? '' : 'e'}` : `${word} au ${deg}e degré`;
    return `${word} (gén. ${a > b ? '+' : '-'}${Math.abs(a - b)})`;
  }
  if (locale === 'en') {
    if (a === 0 && b === 0) return 'root person';
    if (a === 0) {
      if (b === 1) return male ? 'son' : 'daughter';
      if (b === 2) return male ? 'grandson' : 'granddaughter';
      return `descendant (gen. ${b})`;
    }
    if (b === 0) {
      if (a === 1) return male ? 'father' : 'mother';
      if (a === 2) return male ? 'grandfather' : 'grandmother';
      if (a === 3) return male ? 'great-grandfather' : 'great-grandmother';
      return `ancestor (gen. ${a})`;
    }
    if (a === 1 && b === 1) return male ? 'brother' : 'sister';
    if (a === 1) return b === 2 ? (male ? 'nephew' : 'niece') : 'sibling descendant';
    if (b === 1) return a === 2 ? (male ? 'uncle' : 'aunt') : a === 3 ? (male ? 'great-uncle' : 'great-aunt') : 'ancestor sibling';
    const deg = Math.min(a, b) - 1;
    const rem = Math.abs(a - b);
    return rem === 0 ? `${deg === 1 ? '1st' : `${deg}th`} cousin` : `cousin (${rem}× removed)`;
  }
  const pra = (n: number) => 'pra'.repeat(Math.max(0, n));
  if (a === 0 && b === 0) return 'výchozí osoba rodokmenu';
  if (a === 0) {
    if (b <= 5) {
      const base = b === 1 ? (male ? 'syn' : 'dcera') : male ? 'vnuk' : 'vnučka';
      return pra(b - 2) + base;
    }
    return `${male ? 'potomek' : 'potomkyně'} v ${b}. generaci`;
  }
  if (b === 0) {
    if (a === 1) return male ? 'otec' : 'matka';
    if (a <= 5) return pra(a - 2) + (male ? 'dědeček' : 'babička');
    return `${male ? 'předek' : 'předkyně'} v ${a}. generaci`;
  }
  if (a === 1 && b === 1) return male ? 'bratr' : 'sestra';
  if (a === 1) {
    return b <= 4
      ? pra(b - 2) + (male ? 'synovec' : 'neteř')
      : `${male ? 'potomek' : 'potomkyně'} sourozence`;
  }
  if (b === 1) {
    if (a <= 4) return pra(a - 2) + (male ? 'strýc' : 'teta');
    return `${male ? 'bratr' : 'sestra'} předka v ${a - 1}. generaci`;
  }
  if (a - b >= 3) return `${male ? 'potomek' : 'potomkyně'} sourozence předka v ${a - 1}. generaci`;
  if (b - a >= 3) return `${male ? 'vzdálený příbuzný' : 'vzdálená příbuzná'}, o ${b - a} generace níž`;
  const word = male ? 'bratranec' : 'sestřenice';
  const k = Math.min(a, b) - 1;
  let label = k === 1 ? word : `${word} z ${k}. kolene`;
  if (a !== b) {
    const d = Math.abs(a - b);
    label += `, o ${d} ${d === 1 ? 'generaci' : 'generace'} ${a > b ? 'výš' : 'níž'}`;
  }
  return label;
}

export function buildFullFamilyGraph(dbPath?: string) {
  const cfg = getProjectConfig(dbPath);
  const t = getDictionary(cfg.locale);
  const locale = t.locale;
  const fmtIsoDate = (iso: string | null | undefined, orig: string | null | undefined): string =>
    formatIsoDate(iso, locale, orig || undefined);
  return withDb((db) => {
    const rootId = cfg.root_person_id || 'I1';
    const personRows = db.prepare(`
      SELECT p.id, p.slug, p.full_name, p.sex, p.extra_json,
             pc.is_direct_ancestor, pc.primary_kekule, pc.is_living,
             pc.derived_status, ${YEAR_COLUMNS},
             pc.birth_date, pc.birth_place_id, pc.death_date, pc.death_place_id
      FROM persons p
      JOIN person_computed pc ON pc.person_id = p.id
      WHERE pc.in_main_component = 1
    `).all() as Array<Record<string, any>>;

    const placeNames = new Map<string, string>();
    for (const pl of db.prepare('SELECT id, name FROM places').all() as Array<{ id: string; name: string }>) {
      placeNames.set(String(pl.id), String(pl.name));
    }

    const validIds = new Set(personRows.map((r) => String(r.id)));
    const parentsMap = new Map<string, string[]>();
    const childrenMap = new Map<string, string[]>();
    const spousesMap = new Map<string, Array<{ id: string; marr: string; place: string }>>();
    for (const id of validIds) {
      parentsMap.set(id, []);
      childrenMap.set(id, []);
      spousesMap.set(id, []);
    }

    const relRows = db.prepare(`
      SELECT kind, from_person_id, to_person_id, role
      FROM relationships
      WHERE status = 'accepted' AND kind IN ('parent_child', 'couple')
    `).all() as Array<Record<string, any>>;

    for (const r of relRows) {
      const a = String(r.from_person_id);
      const b = String(r.to_person_id);
      if (!validIds.has(a) || !validIds.has(b)) continue;
      if (r.kind === 'parent_child') {
        const ps = parentsMap.get(b)!;
        if (!ps.includes(a)) ps.push(a);
        const cs = childrenMap.get(a)!;
        if (!cs.includes(b)) cs.push(b);
      } else if (r.kind === 'couple') {
        if (!spousesMap.get(a)!.some((s) => s.id === b)) spousesMap.get(a)!.push({ id: b, marr: '', place: '' });
        if (!spousesMap.get(b)!.some((s) => s.id === a)) spousesMap.get(b)!.push({ id: a, marr: '', place: '' });
      }
    }

    // Also link co-parents as spouses if no explicit couple edge exists
    for (const ps of parentsMap.values()) {
      if (ps.length === 2) {
        const [a, b] = ps;
        if (!spousesMap.get(a)!.some((s) => s.id === b)) spousesMap.get(a)!.push({ id: b, marr: '', place: '' });
        if (!spousesMap.get(b)!.some((s) => s.id === a)) spousesMap.get(b)!.push({ id: a, marr: '', place: '' });
      }
    }

    // Populate marriage date/place onto spouse links from marriage events
    const marrRows = db.prepare(`
      SELECT ep.event_id, ep.person_id, e.date_iso, e.orig_date, e.year, e.year_end, e.precision, e.place_id
      FROM event_participants ep
      JOIN events e ON e.id = ep.event_id
      WHERE e.kind = 'marriage' AND e.status = 'accepted' AND ep.role IN (${sqlRoleList(MARRIAGE_ROLES)})
    `).all() as Array<Record<string, any>>;
    const marrByEv = new Map<string, { pids: string[]; date: string; place: string }>();
    for (const m of marrRows) {
      const eid = String(m.event_id);
      const pid = String(m.person_id);
      if (!validIds.has(pid)) continue;
      let entry = marrByEv.get(eid);
      if (!entry) {
        entry = {
          pids: [],
          date: eventDateText(fmtIsoDate(m.date_iso ? String(m.date_iso) : null, m.orig_date ? String(m.orig_date) : null), m, locale),
          place: m.place_id ? placeNames.get(String(m.place_id)) || '' : '',
        };
        marrByEv.set(eid, entry);
      }
      if (!entry.pids.includes(pid)) entry.pids.push(pid);
    }
    for (const ev of marrByEv.values()) {
      if (ev.pids.length === 2) {
        const [a, b] = ev.pids;
        const sa = spousesMap.get(a)?.find((s) => s.id === b);
        if (sa && !sa.marr) { sa.marr = ev.date; sa.place = ev.place; }
        const sb = spousesMap.get(b)?.find((s) => s.id === a);
        if (sb && !sb.marr) { sb.marr = ev.date; sb.place = ev.place; }
      }
    }

    // BFS blood relationship relative to rootId
    const up = new Map<string, number>();
    if (validIds.has(rootId)) {
      up.set(rootId, 0);
      const q: string[] = [rootId];
      while (q.length > 0) {
        const cur = q.shift()!;
        const d = up.get(cur)!;
        for (const p of parentsMap.get(cur) ?? []) {
          if (!up.has(p)) {
            up.set(p, d + 1);
            q.push(p);
          }
        }
      }
    }

    const blood = new Map<string, [number, number, string]>();
    const upSorted = Array.from(up.entries()).sort((x, y) => x[1] - y[1]);
    for (const [anc, a] of upSorted) {
      const q: Array<[string, number]> = [[anc, 0]];
      const visited = new Set<string>([anc]);
      while (q.length > 0) {
        const [cur, b] = q.shift()!;
        const prev = blood.get(cur);
        if (!prev || a + b < prev[0] + prev[1]) {
          blood.set(cur, [a, b, anc]);
        }
        for (const ch of childrenMap.get(cur) ?? []) {
          if (!visited.has(ch)) {
            visited.add(ch);
            q.push([ch, b + 1]);
          }
        }
      }
    }

    // Check which persons have documented records
    const docPersonIds = new Set<string>();
    for (const r of db.prepare('SELECT DISTINCT person_id FROM person_records').all() as Array<{ person_id: string }>) {
      docPersonIds.add(String(r.person_id));
    }

    const rowMap = new Map<string, Record<string, any>>();
    for (const r of personRows) rowMap.set(String(r.id), r);

    const people: Record<string, any> = {};
    for (const r of personRows) {
      const id = String(r.id);
      let extra: Record<string, any> = {};
      try {
        extra = r.extra_json ? JSON.parse(String(r.extra_json)) : {};
      } catch {}
      const k = r.primary_kekule != null ? Number(r.primary_kekule) : null;
      const isDirect = Boolean(r.is_direct_ancestor);
      const male = k && k > 1 ? k % 2 === 0 : String(r.sex || '') !== 'F';
      const living = Boolean(r.is_living);
      const by = r.birth_year != null ? Number(r.birth_year) : null;
      const dy = r.death_year != null ? Number(r.death_year) : null;

      const years = personYears(r, cfg.locale, extra.years_text);

      const binfo = blood.get(id);
      let rel = '';
      let via: string | null = null;
      if (binfo) {
        const [a, b, anc] = binfo;
        rel = bloodLabel(a, b, male, locale);
        if (a >= 1 && b >= 1) via = anc;
      } else {
        for (const sp of spousesMap.get(id) ?? []) {
          if (blood.has(sp.id)) {
            const spName = String(rowMap.get(sp.id)?.full_name || '');
            const spLbl =
              locale === 'fr'
                ? male ? 'époux' : 'épouse'
                : locale === 'en'
                  ? male ? 'husband' : 'wife'
                  : male ? 'manžel' : 'manželka';
            rel = `${spLbl}: ${spName}`;
            break;
          }
        }
        if (!rel) {
          rel =
            locale === 'fr'
              ? 'parent par alliance'
              : locale === 'en'
                ? 'relative by marriage'
                : male ? 'příbuzný přes sňatek' : 'příbuzná přes sňatek';
        }
      }

      const rawSt = String(r.derived_status || 'strom');
      const st = rawSt === 'mh' && !isDirect ? 'strom' : rawSt;
      const slug = r.slug ? String(r.slug) : null;

      const name = displayName(db, cfg.locale, r);
      people[id] = {
        name,
        ...(name !== r.full_name && { searchName: String(r.full_name || '') }),
        male,
        by,
        k: isDirect ? k : null,
        slug: isDirect && !isRestrictedId(id) ? slug || id : null,
        page: !isDirect && slug ? slug : null,
        st,
        pageDoc: !isDirect && docPersonIds.has(id),
        years,
        rel,
        via,
        living,
        birth: [
          r.birth_precision === 'range' ? yearText([by, 'range', r.birth_year_end], locale)
            : withYearWord(fmtIsoDate(r.birth_date ? String(r.birth_date) : null, by ? String(by) : null), r.birth_precision, locale),
          r.birth_place_id ? placeNames.get(String(r.birth_place_id)) || '' : '',
        ],
        death: [
          r.death_precision === 'range' ? yearText([dy, 'range', r.death_year_end], locale)
            : withYearWord(fmtIsoDate(r.death_date ? String(r.death_date) : null, dy ? String(dy) : null), r.death_precision, locale),
          r.death_place_id ? placeNames.get(String(r.death_place_id)) || '' : '',
        ],
        parents: parentsMap.get(id) ?? [],
        spouses: spousesMap.get(id) ?? [],
        children: childrenMap.get(id) ?? [],
      };
    }

    const rootName = people[rootId]?.name || 'kořen';
    return {
      root: validIds.has(rootId) ? rootId : Object.keys(people)[0] || '',
      rootName,
      count: Object.keys(people).length,
      people,
    };
  }, dbPath);
}

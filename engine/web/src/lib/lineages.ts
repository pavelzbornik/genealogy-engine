/**
 * Rich lineage & branch view builders over engine.sqlite
 * powering BranchSection, BranchGraph, LineTimeline, and LineMap.
 */
import { isRestrictedId } from './restricted.ts';
import { withDb, getProjectConfig, vitalRegisterDocIds } from './db.ts';
import { branchTree, derivedBranches } from './branchTree.ts';
import { getRecordsByIds } from './views.ts';
import { getDictionary, kekuleRelation } from '../i18n/index.ts';
import { isOwnRole, placesPerson } from './roles.ts';
import { mvcrCoverage } from './mvcrCoverage.ts';
import { inseeCoverage } from './inseeCoverage.ts';
import { surnameView, type SurnameGeo } from './surname.ts';
import frGeo from '../data/geo/fr-departements.json' with { type: 'json' };
import czGeo from '../data/geo/cz-orp.json' with { type: 'json' };

function parseJson<T>(raw: unknown, fallback: T): T {
  if (typeof raw !== 'string' || !raw) return fallback;
  try {
    return JSON.parse(raw) as T;
  } catch {
    return fallback;
  }
}

function fmtYears(extra: Record<string, any>, by: number | null, dy: number | null, living: boolean): string {
  if (living) return by ? `* ${by}` : '';
  if (extra.years_text) return String(extra.years_text);
  if (by && dy) return `${by}–${dy}`;
  if (by) return `* ${by}`;
  if (dy) return `† ${dy}`;
  return '';
}

function haversineKm(lat1: number, lon1: number, lat2: number, lon2: number): number {
  const R = 6371;
  const dLat = ((lat2 - lat1) * Math.PI) / 180;
  const dLon = ((lon2 - lon1) * Math.PI) / 180;
  const a =
    Math.sin(dLat / 2) ** 2 +
    Math.cos((lat1 * Math.PI) / 180) * Math.cos((lat2 * Math.PI) / 180) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(a));
}

export function getLineagePageData(lineSlug: string, dbPath?: string) {
  const cfg = getProjectConfig(dbPath);
  const t = getDictionary(cfg.locale);
  const locale = t.locale;
  const lineCfg = (cfg.lineages ?? []).find((l) => l.slug === lineSlug);
  if (!lineCfg) return null;

  const lk = lineCfg.legacy_k ? Number(lineCfg.legacy_k) : null;
  const ancPrefix = cfg.url_policy.ancestor_prefix || '/person/';
  const linePrefix = cfg.url_policy.line_prefix || '/lineage/';
  const nowYear = new Date().getFullYear();

  return withDb((db) => {
    const placeRows = db.prepare('SELECT id, name, lat, lon FROM places').all() as Array<Record<string, any>>;
    const placesById = new Map<string, { name: string; lat: number | null; lon: number | null }>();
    for (const pl of placeRows) {
      placesById.set(String(pl.id), {
        name: String(pl.name),
        lat: pl.lat != null ? Number(pl.lat) : null,
        lon: pl.lon != null ? Number(pl.lon) : null,
      });
    }

    const ancRows = db.prepare(`
      SELECT p.id, p.slug, p.full_name, p.sex, p.extra_json,
             pc.primary_kekule, pc.all_kekules_json, pc.derived_status,
             pc.birth_year, pc.death_year, pc.birth_place_id, pc.is_living
      FROM persons p
      JOIN person_computed pc ON pc.person_id = p.id
      WHERE pc.is_direct_ancestor = 1
      ORDER BY pc.primary_kekule
    `).all() as Array<Record<string, any>>;

    const byK = new Map<number, Record<string, any>>();
    const bySlug = new Map<string, Record<string, any>>();
    const byId = new Map<string, Record<string, any>>();
    for (const r of ancRows) {
      const ks = parseJson<number[]>(r.all_kekules_json, r.primary_kekule ? [Number(r.primary_kekule)] : []);
      for (const k of ks) byK.set(k, r);
      const slug = r.slug ? String(r.slug) : String(r.id);
      bySlug.set(slug, r);
      byId.set(String(r.id), r);
    }

    // Collect concise facts (first 2 non-vital/vital facts) for direct ancestors in this lineage
    let lineAncRows = lk
      ? ancRows.filter((r) => {
          const ks = parseJson<number[]>(r.all_kekules_json, r.primary_kekule ? [Number(r.primary_kekule)] : []);
          return ks.some((k) => {
            let x = k;
            while (x >= 16) x >>= 1;
            return x === lk;
          });
        })
      : [];
    if (lineAncRows.length === 0 && lineCfg.anchor_person_id) {
      const anc = byId.get(String(lineCfg.anchor_person_id));
      if (anc) lineAncRows = [anc];
    }

    const linePids = lineAncRows.map((r) => String(r.id));
    const factsByPid = new Map<string, string[]>();
    const eventsByPid = new Map<string, Array<{ kind: string; year: number | null; place_id: string | null; occupation: string; detail: string; own: boolean; places: boolean }>>();
    if (linePids.length > 0) {
      const ph = linePids.map(() => '?').join(',');
      const evRows = db.prepare(`
        SELECT ep.person_id, ep.role, e.kind, e.year, e.place_id, e.occupation, ep.occupation AS role_occupation, e.detail
        FROM event_participants ep
        JOIN events e ON e.id = ep.event_id
        WHERE ep.person_id IN (${ph}) AND e.status <> 'superseded'
        ORDER BY COALESCE(e.year, 9999), e.id
      `).all(...linePids) as Array<Record<string, any>>;
      for (const ev of evRows) {
        const pid = String(ev.person_id);
        // On someone else's event only the person's own stated trade is theirs; the event's
        // trade and detail describe its principal.
        const own = isOwnRole(ev.role);
        const occStr = String(ev.role_occupation || (own ? ev.occupation : '') || '').trim();
        const detail = own ? String(ev.detail || '') : '';
        const list = eventsByPid.get(pid) ?? [];
        list.push({
          kind: String(ev.kind || ''),
          year: ev.year != null ? Number(ev.year) : null,
          place_id: ev.place_id ? String(ev.place_id) : null,
          occupation: occStr,
          detail,
          own,
          places: placesPerson(ev.role),
        });
        eventsByPid.set(pid, list);
        const factVal = ev.kind === 'occupation'
          ? (occStr || detail)
          : (occStr || (detail && !detail.startsWith('legacy_link:') ? detail : ''));
        if (factVal) {
          const fl = factsByPid.get(pid) ?? [];
          if (fl.length < 3 && !fl.includes(factVal)) fl.push(factVal);
          factsByPid.set(pid, fl);
        }
      }
    }

    // Determine surnameLine (oldest first, down to root)
    let surnameLine: string[] = Array.isArray(lineCfg.surname_line) ? [...lineCfg.surname_line] : [];
    if (surnameLine.length === 0 && lk) {
      // Walk patrilineal chain upward (2k, 4k, ...) and downward (k/2, ..., 1)
      const up: string[] = [];
      let cur = lk;
      while (byK.has(cur)) {
        const r = byK.get(cur)!;
        up.unshift(r.slug ? String(r.slug) : String(r.id));
        cur *= 2;
      }
      let down = Math.floor(lk / 2);
      while (down >= 1 && byK.has(down)) {
        const r = byK.get(down)!;
        up.push(r.slug ? String(r.slug) : String(r.id));
        down = Math.floor(down / 2);
      }
      surnameLine = up;
    }

    // Build peopleMap for BranchSection & intro
    const peopleMap: Record<string, { name: string; years: string; birthPlace: string; href: string; rel: string; sex: string; k: number }> = {};
    for (const r of ancRows) {
      const slug = r.slug ? String(r.slug) : String(r.id);
      const extra = parseJson<Record<string, any>>(r.extra_json, {});
      const k = Number(r.primary_kekule || 0);
      const sex = String(r.sex || (k > 1 && k % 2 === 1 ? 'F' : 'M'));
      peopleMap[slug] = {
        name: String(r.full_name || r.id),
        years: fmtYears(extra, r.birth_year != null ? Number(r.birth_year) : null, r.death_year != null ? Number(r.death_year) : null, Boolean(r.is_living)),
        birthPlace: r.birth_place_id ? placesById.get(String(r.birth_place_id))?.name || '' : '',
        href: isRestrictedId(r.id) ? undefined : `${ancPrefix}${slug}/`,
        rel: kekuleRelation(k, locale, sex),
        sex,
        k,
      };
    }

    const rootRow = (lk ? byK.get(lk) : undefined) ?? (lineCfg.anchor_person_id ? byId.get(String(lineCfg.anchor_person_id)) : undefined);
    const rootSlug = rootRow ? (rootRow.slug ? String(rootRow.slug) : String(rootRow.id)) : null;
    const spouseRow = lk ? byK.get(lk ^ 1) : undefined;
    const spouseSlug = spouseRow ? (spouseRow.slug ? String(spouseRow.slug) : String(spouseRow.id)) : null;
    const childRow = lk ? byK.get(Math.floor(lk / 2)) : undefined;
    const childSlug = childRow ? (childRow.slug ? String(childRow.slug) : String(childRow.id)) : null;
    const partnerLineCfg = lk ? (cfg.lineages ?? []).find((l) => Number(l.legacy_k) === (lk ^ 1)) : null;

    // Branches for BranchSection
    const dbBranches = db.prepare('SELECT * FROM branches WHERE line_slug = ? ORDER BY slug').all(lineSlug) as Array<Record<string, any>>;
    const spineYears = surnameLine
      .map((s) => bySlug.get(s)?.birth_year)
      .filter((y): y is number => y != null)
      .map(Number);
    const earliestSpine = spineYears.length ? Math.min(...spineYears) : null;

    const mainLineName = locale === 'fr' ? 'Lignée directe' : locale === 'en' ? 'Direct line' : 'Tvoje linie';
    const branchesForSection: Array<Record<string, any>> = [
      {
        slug: null,
        name: mainLineName,
        rel: 'linie',
        relText: mainLineName.toLowerCase(),
        desc: lineCfg.desc || '',
        href: `${linePrefix}${lineSlug}/#linie`,
        people: surnameLine.length,
        gens: surnameLine.length,
        from: earliestSpine,
        to: null,
      },
    ];
    const tree = branchTree(db, lineSlug, { name: lineCfg.name, locale, base: `${linePrefix}${lineSlug}/`, focus: cfg.root_person_id });
    if (tree?.line.people) Object.assign(branchesForSection[0], { people: tree.line.people, gens: tree.line.people, from: tree.line.from });
    const entryById = new Map(dbBranches.map((b) => [String(b.id), b]));
    // With derived branches the timeline shows them; an entry only lends its text.
    for (const b of tree?.branches ?? []) {
      if (b.kind === 'part') continue;
      const entry = b.entry ? entryById.get(b.entry) : undefined;
      const rel = b.kind === 'unlinked' ? 'none' : b.probable ? 'prob' : 'bocni';
      branchesForSection.push({
        slug: b.slug,
        name: b.name,
        rel,
        relText: relationLabel(rel, locale),
        desc: String(entry?.description || ''),
        href: `${linePrefix}${lineSlug}/${b.slug}/`,
        misto: parseJson<Record<string, any>>(entry?.extra_json, {}).misto || null,
        from: b.from,
        to: b.to,
        people: b.people,
      });
    }
    for (const b of tree ? [] : dbBranches) {
      const ex = parseJson<Record<string, any>>(b.extra_json, {});
      const rel = relationCode(b.relation_type, ex.rel);
      const relText = String(ex.rel_text || '') || relationLabel(rel, locale);
      branchesForSection.push({
        slug: String(b.slug),
        name: String(b.name || b.slug),
        rel,
        relText,
        desc: String(b.description || ''),
        href: `${linePrefix}${lineSlug}/${b.slug}/`,
        attach: ex.attach || null,
        kraj: ex.kraj || null,
        misto: ex.misto || null,
        from: ex.from_year != null ? Number(ex.from_year) : null,
        to: ex.to_year != null ? Number(ex.to_year) : null,
        people: Number(ex.people_count || (Array.isArray(ex.member_slugs) ? ex.member_slugs.length : 1) || 1),
      });
    }

    // Coverage per generation for this lineage
    const covByGen = new Map<number, { gen: number; possible: number; known: number; doc: number; fam: number; prob: number; mh: number; unk: number }>();
    if (lk) {
      for (const r of lineAncRows) {
        const ks = parseJson<number[]>(r.all_kekules_json, r.primary_kekule ? [Number(r.primary_kekule)] : []);
        const st = String(r.derived_status || 'unk');
        for (const k of ks) {
          let x = k;
          while (x >= 16) x >>= 1;
          if (x !== lk) continue;
          const gen = Math.floor(Math.log2(k));
          let g = covByGen.get(gen);
          if (!g) {
            g = { gen, possible: Math.pow(2, gen - 3), known: 0, doc: 0, fam: 0, prob: 0, mh: 0, unk: 0 };
            covByGen.set(gen, g);
          }
          g.known += 1;
          if (st === 'doc') g.doc += 1;
          else if (st === 'fam') g.fam += 1;
          else if (st === 'prob') g.prob += 1;
          else if (st === 'mh') g.mh += 1;
          else g.unk += 1;
        }
      }
    }
    const coverage = Array.from(covByGen.values()).sort((a, b) => a.gen - b.gen);

    // LineTimeline ("Životy v dějinách") over surnameLine
    const histEvents = (cfg.historical_events ?? []).filter(
      (e) => !Array.isArray(e.rody) || e.rody.length === 0 || e.rody.includes(lineSlug)
    );
    const tlRows: Array<Record<string, any>> = [];
    for (const s of surnameLine) {
      const r = bySlug.get(s);
      if (!r) continue;
      const by = r.birth_year != null ? Number(r.birth_year) : null;
      if (by == null) continue;
      const living = Boolean(r.is_living);
      const dyRaw = r.death_year != null ? Number(r.death_year) : null;
      const dyKnown = living || dyRaw != null;
      const dy = living ? nowYear : dyRaw != null ? dyRaw : Math.min(nowYear, by + 62);
      const extra = parseJson<Record<string, any>>(r.extra_json, {});
      const yTxt = String(extra.years_text || '');
      const byEst = /^(asi|≈)/.test(yTxt);
      const st = String(r.derived_status || 'mh');
      const src = st === 'doc' ? 'doc' : st === 'fam' ? 'fam' : 'mh';
      const bp = r.birth_place_id ? placesById.get(String(r.birth_place_id))?.name || '' : '';
      const pidEvs = eventsByPid.get(String(r.id)) ?? [];
      const occ =
        pidEvs.find((e) => e.kind === 'occupation')?.occupation ||
        pidEvs.find((e) => e.kind === 'occupation')?.detail ||
        pidEvs.find((e) => e.occupation)?.occupation ||
        '';
      const what = [bp, occ ? occ.split(',')[0] : ''].filter(Boolean).join(' · ');
      const hover: string[] = [];
      for (const he of histEvents) {
        if (he.od <= dy && he.do >= by + 6) {
          const age = Math.max(0, he.od - by);
          if (he.veta) hover.push(`${age} let ${he.veta}`);
          else hover.push(`${he.nazev} (${he.od === he.do ? he.od : `${he.od}–${he.do}`})`);
        }
      }
      tlRows.push({
        name: String(r.full_name),
        what,
        by,
        dy,
        dyKnown,
        byEst,
        living,
        src,
        hover: hover.slice(0, 6),
      });
    }
    const tlFrom = tlRows.length ? Math.min(...tlRows.map((r) => r.by)) : 0;
    const tlTo = tlRows.length ? Math.max(...tlRows.map((r) => (r.dyKnown ? r.dy : Math.min(nowYear, r.dy + 15)))) : 0;
    const timeline = { rows: tlRows, events: histEvents, from: tlFrom, to: tlTo };

    // LineMap ("Kde rod žil") over surnameLine events with coordinates
    const mapPoints: Array<{ year: number; name: string; lat: number; lon: number; label: string }> = [];
    const seenPt = new Set<string>();
    for (const s of surnameLine) {
      const r = bySlug.get(s);
      if (!r) continue;
      // Own events first, so a stay never hides an own event in the same year and place
      const evs = [...(eventsByPid.get(String(r.id)) ?? [])].sort((x, y) => Number(y.own) - Number(x.own));
      for (const ev of evs) {
        if (!ev.year || !ev.place_id || !ev.places) continue;
        const pl = placesById.get(ev.place_id);
        if (!pl || pl.lat == null || pl.lon == null) continue;
        const key = `${ev.year}|${pl.name}`;
        if (seenPt.has(key)) continue;
        seenPt.add(key);
        // A witness or godparent appearance is a stay, never the person's own birth or death
        const kindLbl = !ev.own
          ? t.person.stayLabel
          : ev.kind === 'birth' || ev.kind === 'baptism'
            ? (t.eventKinds.birth || 'birth').toLowerCase()
            : ev.kind === 'death' || ev.kind === 'burial'
              ? (t.eventKinds.death || 'death').toLowerCase()
              : ev.kind === 'marriage'
                ? (t.eventKinds.marriage || 'marriage').toLowerCase()
                : t.person.stayLabel;
        mapPoints.push({
          year: ev.year,
          name: pl.name,
          lat: pl.lat,
          lon: pl.lon,
          label: `${r.full_name} (${kindLbl})`,
        });
      }
    }
    mapPoints.sort((a, b) => a.year - b.year);
    let maxKm = 0;
    for (let i = 0; i < mapPoints.length; i++) {
      for (let j = i + 1; j < mapPoints.length; j++) {
        const d = haversineKm(mapPoints[i].lat, mapPoints[i].lon, mapPoints[j].lat, mapPoints[j].lon);
        if (d > maxKm) maxKm = d;
      }
    }
    const uniquePlaces = [...new Set(mapPoints.map((p) => p.name))];
    const placeListStr = `${uniquePlaces.slice(0, 5).join(', ')}${uniquePlaces.length > 5 ? '…' : ''}`;
    const mapSummary =
      uniquePlaces.length > 1
        ? locale === 'fr'
          ? `La lignée a vécu dans ${uniquePlaces.length} communes (${placeListStr}), distance maximale d’environ ${Math.round(maxKm)} km.`
          : locale === 'en'
            ? `The lineage lived in ${uniquePlaces.length} places (${placeListStr}), max span about ${Math.round(maxKm)} km.`
            : `Rod žil v ${uniquePlaces.length} místech (${placeListStr}), největší vzdálenost asi ${Math.round(maxKm)} km.`
        : uniquePlaces.length === 1
          ? locale === 'fr'
            ? `Toutes les mentions connues de cette lignée proviennent de ${uniquePlaces[0]}.`
            : locale === 'en'
              ? `All known records for this lineage are from ${uniquePlaces[0]}.`
              : `Všechny známé záznamy linie pocházejí z obce ${uniquePlaces[0]}.`
          : '';

    // Ancestors grouped by generation
    const vitalDocSet = vitalRegisterDocIds(
      db,
      lineAncRows.filter((r) => String(r.derived_status || 'unk') === 'doc').map((r) => String(r.id)),
    );
    const byGen = new Map<number, Array<Record<string, any>>>();
    for (const r of lineAncRows) {
      const k = Number(r.primary_kekule);
      const g = Math.floor(Math.log2(k));
      const slug = r.slug ? String(r.slug) : String(r.id);
      const extra = parseJson<Record<string, any>>(r.extra_json, {});
      const list = byGen.get(g) ?? [];
      const st = String(r.derived_status || 'unk');
      list.push({
        id: String(r.id),
        slug,
        k,
        name: String(r.full_name),
        years: fmtYears(extra, r.birth_year != null ? Number(r.birth_year) : null, r.death_year != null ? Number(r.death_year) : null, Boolean(r.is_living)),
        facts: factsByPid.get(String(r.id)) ?? [],
        st,
        has_vital_register_doc: st === 'doc' && vitalDocSet.has(String(r.id)),
        href: isRestrictedId(r.id) ? undefined : `${ancPrefix}${slug}/`,
      });
      byGen.set(g, list);
    }
    const gens = Array.from(byGen.entries())
      .sort((a, b) => a[0] - b[0])
      .map(([gen, members]) => ({ gen, members }));

    // Hypotheses & records
    const hypotheses = (cfg.hypotheses ?? []).filter((h) => lk && Number(h.line_k) === lk);
    const hypRecIds = hypotheses.flatMap((h) => h.records ?? []);
    const hypRecords = getRecordsByIds(hypRecIds, dbPath);

    // Surname section: the entry from data/surnames.json (no table in a database built before it).
    let surnameEntry: any = null;
    try {
      const row = db.prepare('SELECT data_json FROM surnames WHERE line_slug = ?').get(lineCfg.slug) as { data_json?: string } | undefined;
      surnameEntry = parseJson<any>(row?.data_json, null);
    } catch {
      surnameEntry = null;
    }
    const surnameGeo = (surnameEntry?.stats?.provider === 'cz-mvcr' ? czGeo : frGeo) as SurnameGeo;
    const variants = [...(surnameEntry?.names ?? []), ...(lineCfg.forms ?? [])];
    const snapshot = mvcrCoverage(db, surnameEntry?.stats, variants, cfg.living_policy?.presumed_dead_after_years, lineCfg.mvcr_exclude);
    const surname = surnameView(surnameEntry, { name: lineCfg.name, forms: lineCfg.forms ?? [] },
      surnameGeo, locale, inseeCoverage(db, surnameEntry?.stats), snapshot);

    return {
      slug: lineCfg.slug,
      name: lineCfg.name,
      desc: lineCfg.desc || '',
      color: lineCfg.color || '#EFB45F',
      story: lineCfg.story || null,
      legacy_k: lk,
      rootSlug,
      spouseSlug,
      childSlug,
      partnerLine: partnerLineCfg
        ? { slug: partnerLineCfg.slug, name: partnerLineCfg.name, href: `${linePrefix}${partnerLineCfg.slug}/` }
        : null,
      surnameLine,
      branches: branchesForSection,
      tree,
      forms: lineCfg.forms ?? [],
      surname,
      surnameGeo: surname?.stats ? surnameGeo : null,
      coverage,
      timeline,
      map: { points: mapPoints, km: Math.round(maxKm), summary: mapSummary },
      gens,
      hypotheses,
      hypRecords,
      peopleMap,
    };
  }, dbPath);
}

export function getBranchPageData(lineSlug: string, branchSlug: string, dbPath?: string) {
  const cfg = getProjectConfig(dbPath);
  const locale = getDictionary(cfg.locale).locale;
  const lineCfg = (cfg.lineages ?? []).find((l) => l.slug === lineSlug);
  const linePrefix = cfg.url_policy.line_prefix || '/lineage/';
  const ancPrefix = cfg.url_policy.ancestor_prefix || '/person/';
  const relPrefix = cfg.url_policy.relative_prefix || '/relative/';

  return withDb((db) => {
    const bRow = db
      .prepare('SELECT * FROM branches WHERE line_slug = ? AND slug = ?')
      .get(lineSlug, branchSlug) as Record<string, any> | undefined;
    const lineBranches = derivedBranches(db, lineSlug);
    // The tree decides who is in the branch and how it is tied to the line. The entry only lends its text.
    const own = lineBranches.find((b) => b.slug === branchSlug);
    if (!bRow && !own) return null;

    const ex = parseJson<Record<string, any>>(bRow?.extra_json, {});
    const founderIds = own ? [own.root] : parseJson<string[]>(bRow?.founder_ids_json, []);
    const around = own?.kind === 'part' ? lineBranches.find((b) => b.slug === own.parent) : own;
    const rel = own ? (around?.kind === 'unlinked' ? 'none' : own.probable ? 'prob' : 'bocni') : relationCode(bRow?.relation_type, ex.rel);
    const relText = (own ? '' : String(ex.rel_text || '')) || relationLabel(rel, locale);

    // Use migrated tree if present; otherwise build dynamically from founder_ids + relationships!
    let roots: any[] = [];
    const recIdSet = new Set<string>(Array.isArray(ex.record_ids) ? ex.record_ids : []);
    if (!own && ex.tree && typeof ex.tree === 'object') {
      roots = ex.tree.virtual ? ex.tree.children ?? [] : [ex.tree];
      const collectRecs = (n: any) => {
        for (const rk of n.records ?? []) recIdSet.add(String(rk));
        for (const ch of n.children ?? []) collectRecs(ch);
      };
      for (const rt of roots) collectRecs(rt);
    } else if (founderIds.length > 0) {
      // Dynamic tree builder for new branches (works for both CZ and FR repos)
      const childrenByParent = new Map<string, string[]>();
      const spousesByPerson = new Map<string, string[]>();
      for (const r of db
        .prepare("SELECT kind, from_person_id, to_person_id FROM relationships WHERE status='accepted' AND kind IN ('parent_child','couple')")
        .all() as Array<Record<string, any>>) {
        const a = String(r.from_person_id);
        const b = String(r.to_person_id);
        if (r.kind === 'parent_child') {
          const l = childrenByParent.get(a) ?? [];
          if (!l.includes(b)) l.push(b);
          childrenByParent.set(a, l);
        } else {
          const la = spousesByPerson.get(a) ?? [];
          if (!la.includes(b)) la.push(b);
          spousesByPerson.set(a, la);
          const lb = spousesByPerson.get(b) ?? [];
          if (!lb.includes(a)) lb.push(a);
          spousesByPerson.set(b, lb);
        }
      }
      if (own) {
        // Everyone has one place in the tree, so the page draws exactly the people the branch counts.
        childrenByParent.clear();
        for (const m of db.prepare('SELECT person_id, parent_id FROM derived_branch_members WHERE line_slug = ? AND parent_id IS NOT NULL')
          .all(lineSlug) as Array<{ person_id: string; parent_id: string }>) {
          childrenByParent.set(m.parent_id, [...(childrenByParent.get(m.parent_id) ?? []), m.person_id]);
        }
      }
      const pRows = db
        .prepare(
          'SELECT p.id, p.slug, p.full_name, p.extra_json, pc.is_direct_ancestor, pc.birth_year, pc.death_year, pc.is_living FROM persons p LEFT JOIN person_computed pc ON pc.person_id = p.id'
        )
        .all() as Array<Record<string, any>>;
      const pMap = new Map<string, Record<string, any>>();
      for (const r of pRows) pMap.set(String(r.id), r);
      const recsByP = new Map<string, string[]>();
      for (const rr of db.prepare('SELECT person_id, record_id FROM person_records').all() as Array<{ person_id: string; record_id: string }>) {
        const l = recsByP.get(String(rr.person_id)) ?? [];
        if (!l.includes(String(rr.record_id))) l.push(String(rr.record_id));
        recsByP.set(String(rr.person_id), l);
      }
      const buildNode = (pid: string, depth: number, seen: Set<string>): any => {
        const r = pMap.get(pid);
        if (!r) return null;
        seen.add(pid);
        const pex = parseJson<Record<string, any>>(r.extra_json, {});
        const href = isRestrictedId(pid) ? null : r.is_direct_ancestor
          ? `${ancPrefix}${r.slug || pid}/`
          : r.slug
          ? `${relPrefix}${r.slug}/`
          : null;
        const recs = recsByP.get(pid) ?? [];
        for (const rk of recs) recIdSet.add(rk);
        const spouses = (spousesByPerson.get(pid) ?? [])
          .map((sid) => pMap.get(sid))
          .filter(Boolean)
          .map((sr: any) => ({
            name: String(sr.full_name),
            href: isRestrictedId(sr.id) ? null : sr.is_direct_ancestor ? `${ancPrefix}${sr.slug || sr.id}/` : sr.slug ? `${relPrefix}${sr.slug}/` : null,
          }));
        const children =
          own || depth < 8
            ? (childrenByParent.get(pid) ?? [])
                .filter((cid) => !seen.has(cid))
                .sort((a, b) => (Number(pMap.get(a)?.birth_year) || 9999) - (Number(pMap.get(b)?.birth_year) || 9999))
                .map((cid) => buildNode(cid, depth + 1, seen))
                .filter(Boolean)
            : [];
        return {
          name: String(r.full_name),
          years: fmtYears(pex, r.birth_year != null ? Number(r.birth_year) : null, r.death_year != null ? Number(r.death_year) : null, Boolean(r.is_living)),
          href,
          records: recs,
          spouses,
          children,
        };
      };
      const seen = new Set<string>();
      roots = founderIds.map((fid) => buildNode(fid, 0, seen)).filter(Boolean);
    }

    const recMap = getRecordsByIds(Array.from(recIdSet), dbPath);
    const recList = Object.values(recMap).sort((a: any, b: any) => {
      const ya = (a.date_text.match(/\d{4}/) ?? ['9999'])[0];
      const yb = (b.date_text.match(/\d{4}/) ?? ['9999'])[0];
      return ya.localeCompare(yb);
    });

    const stories: string[] = Array.isArray(ex.stories) ? ex.stories : [];
    const sub: Array<{ name: string; href: string; people: number; desc?: string }> = Array.isArray(ex.sub) ? [...ex.sub] : [];
    for (const id of own?.marriedIn ?? []) {
      const e = db.prepare('SELECT slug, name, description, extra_json FROM branches WHERE id = ?').get(id) as Record<string, any> | undefined;
      const href = `${linePrefix}${lineSlug}/${e?.slug}/`;
      if (!e || sub.some((s) => s.href === href)) continue;
      sub.push({ name: String(e.name || e.slug), href, people: Number(parseJson<Record<string, any>>(e.extra_json, {}).people_count || 0), desc: String(e.description || '') });
    }
    const depthOf = (nodes: any[]): number => nodes.reduce((max, n) => Math.max(max, 1 + depthOf(n.children)), 0);

    return {
      line: lineSlug,
      lineName: lineCfg?.name || lineSlug,
      lineHref: `${linePrefix}${lineSlug}/`,
      color: lineCfg?.color || '#EFB45F',
      slug: branchSlug,
      name: String(bRow?.name || own?.name || branchSlug),
      rel,
      relText,
      desc: String(bRow?.description || ''),
      souvislost: String(ex.souvislost || ''),
      people: own ? own.people : Number(ex.people_count || 0),
      gens: own ? depthOf(roots) : Number(ex.gens_count || 0),
      from: own ? own.from : ex.from_year != null ? Number(ex.from_year) : null,
      to: own ? own.to : ex.to_year != null ? Number(ex.to_year) : null,
      recordsCount: own ? recList.length : Number(ex.records_count || recList.length),
      stories,
      sub,
      roots,
      map: ex.map && Array.isArray(ex.map.points) ? ex.map : null,
      recList,
      person_map: (ex.person_map ?? {}) as Record<string, string>,
    };
  }, dbPath);
}

/** Where a branch lives now, when `branchSlug` is the address it had before an entry named it. */
export function retiredBranchPath(lineSlug: string, branchSlug: string, dbPath?: string): string | null {
  const prefix = getProjectConfig(dbPath).url_policy.line_prefix || '/lineage/';
  const branch = branchSlug && withDb((db) => derivedBranches(db, lineSlug), dbPath).find((b) => b.autoSlug === branchSlug && b.slug !== branchSlug);
  return branch ? `${prefix}${lineSlug}/${branch.slug}/` : null;
}

function relationCode(value: unknown, fallback: unknown): string {
  const code = String(value || fallback || 'none');
  const aliases: Record<string, string> = { collateral: 'bocni', probable: 'prob', unlinked: 'none' };
  return aliases[code] || code;
}

function relationLabel(rel: string, locale: string) {
  if (rel === 'direct') return locale === 'fr' ? 'lignée directe' : locale === 'en' ? 'direct line' : 'přímá linie';
  if (rel === 'by_marriage') return locale === 'fr' ? 'par alliance' : locale === 'en' ? 'by marriage' : 'sňatkem';
  if (locale === 'fr') {
    return rel === 'bocni' ? 'branche collatérale prouvée' : rel === 'prob' ? 'lien probable' : 'lien non encore prouvé';
  }
  if (locale === 'en') {
    return rel === 'bocni' ? 'proven side branch' : rel === 'prob' ? 'probable link' : 'link not yet proven';
  }
  return rel === 'bocni' ? 'doložená boční větev' : rel === 'prob' ? 'pravděpodobná vazba' : 'vazba zatím nedoložena';
}

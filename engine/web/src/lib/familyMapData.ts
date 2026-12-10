/**
 * Builds lineage-colored place points + wider-family points + year slider range
 * straight from engine.sqlite for FamilyMap.astro (ported from legacy export_web.py).
 */
import { withDb, getProjectConfig } from './db.ts';
import { getDictionary } from '../i18n/index.ts';
import { OWN_ROLES, PRESENT_ROLES, sqlRoleList } from './roles.ts';

function parseJson<T>(raw: unknown, fallback: T): T {
  if (typeof raw !== 'string' || !raw) return fallback;
  try {
    return JSON.parse(raw) as T;
  } catch {
    return fallback;
  }
}

export function getFamilyMapPayload(compact = false, dbPath?: string) {
  const cfg = getProjectConfig(dbPath);
  const t = getDictionary(cfg.locale);
  const ancPrefix = cfg.url_policy.ancestor_prefix || '/osoba/';
  const relPrefix = cfg.url_policy.relative_prefix || '/pribuzny/';
  const ROOT_COLOR = '#8a6d52';

  const lines: Record<string, { name: string; color: string; slug: string | null }> = {
    '0': { name: t.map.parentsAndGrandparents, color: ROOT_COLOR, slug: null },
  };
  for (const l of cfg.lineages ?? []) {
    if (l.legacy_k) {
      lines[String(l.legacy_k)] = { name: l.name, color: l.color || '#EFB45F', slug: l.slug };
    }
  }

  return withDb((db) => {
    const placeRows = db
      .prepare('SELECT id, name, lat, lon, maps_json FROM places WHERE lat IS NOT NULL AND lon IS NOT NULL')
      .all() as Array<Record<string, any>>;
    const placeMap = new Map<string, { name: string; lat: number; lon: number; maps: Array<{ img: string; popis?: string; anchor: string }> }>();
    for (const pl of placeRows) {
      let rawMaps: Array<{ img?: string; popis?: string }> = [];
      try { rawMaps = JSON.parse(String(pl.maps_json || '[]')); } catch { rawMaps = []; }
      const maps = rawMaps
        .filter((m) => m?.img)
        .map((m) => ({
          img: String(m.img),
          popis: m.popis ? String(m.popis) : '',
          anchor: `map-${String(m.img).replace(/[^a-zA-Z0-9_-]/g, '-')}`,
        }));
      placeMap.set(String(pl.id), { name: String(pl.name), lat: Number(pl.lat), lon: Number(pl.lon), maps });
    }

    const pRows = db.prepare(`
      SELECT p.id, p.slug, p.full_name, p.extra_json,
             pc.is_direct_ancestor, pc.primary_kekule, pc.all_kekules_json,
             pc.birth_year, pc.death_year, pc.is_living, pc.in_main_component
      FROM persons p
      JOIN person_computed pc ON pc.person_id = p.id
      WHERE pc.in_main_component = 1
    `).all() as Array<Record<string, any>>;

    const personInfo = new Map<
      string,
      { id: string; slug: string; name: string; years: string; href: string; isDirect: boolean; lineKs: number[] }
    >();
    for (const r of pRows) {
      const id = String(r.id);
      const isDirect = Boolean(r.is_direct_ancestor);
      const slug = r.slug ? String(r.slug) : id;
      const ex = parseJson<Record<string, any>>(r.extra_json, {});
      const by = r.birth_year != null ? Number(r.birth_year) : null;
      const dy = r.death_year != null ? Number(r.death_year) : null;
      const living = Boolean(r.is_living);
      const years = living
        ? by
          ? `* ${by}`
          : ''
        : ex.years_text
        ? String(ex.years_text)
        : by && dy
        ? `${by}–${dy}`
        : by
        ? `* ${by}`
        : dy
        ? `† ${dy}`
        : '';
      const ks = isDirect
        ? parseJson<number[]>(r.all_kekules_json, r.primary_kekule ? [Number(r.primary_kekule)] : [])
        : [];
      const lineKs = new Set<number>();
      for (const k of ks) {
        if (k < 8) lineKs.add(0);
        else {
          let x = k;
          while (x >= 16) x >>= 1;
          lineKs.add(x);
        }
      }
      personInfo.set(id, {
        id,
        slug,
        name: String(r.full_name || id),
        years,
        href: isDirect ? `${ancPrefix}${slug}/` : `${relPrefix}${slug}/`,
        isDirect,
        lineKs: Array.from(lineKs),
      });
    }

    const evRows = db.prepare(`
      SELECT ep.person_id, e.place_id, e.year
      FROM event_participants ep
      JOIN events e ON e.id = ep.event_id
      WHERE e.place_id IS NOT NULL AND e.status <> 'superseded'
        AND ep.role IN (${sqlRoleList(OWN_ROLES)}, ${sqlRoleList(PRESENT_ROLES)})
    `).all() as Array<{ person_id: string; place_id: string; year: number | null }>;

    // Group direct ancestors by (place_id, line_k)
    const ancPlaces = new Map<
      string,
      {
        place: { name: string; lat: number; lon: number };
        minY: number | null;
        maxY: number | null;
        byLine: Map<number, { people: Set<string>; first: number | null }>;
      }
    >();
    // Group wider family (non-direct) by place_id
    const vrPlaces = new Map<
      string,
      {
        place: { name: string; lat: number; lon: number };
        first: number | null;
        people: Map<string, { id: string; name: string; years: string; href: string }>;
      }
    >();

    const names: Record<string, [string, string, string]> = {};

    for (const ev of evRows) {
      const pl = placeMap.get(String(ev.place_id));
      const p = personInfo.get(String(ev.person_id));
      if (!pl || !p) continue;
      const y = ev.year != null ? Number(ev.year) : null;
      if (p.isDirect) {
        let ap = ancPlaces.get(String(ev.place_id));
        if (!ap) {
          ap = { place: pl, minY: null, maxY: null, byLine: new Map() };
          ancPlaces.set(String(ev.place_id), ap);
        }
        if (y != null) {
          ap.minY = ap.minY == null ? y : Math.min(ap.minY, y);
          ap.maxY = ap.maxY == null ? y : Math.max(ap.maxY, y);
        }
        names[p.slug] = [p.name, p.years, p.href];
        for (const lk of p.lineKs.length ? p.lineKs : [0]) {
          let bl = ap.byLine.get(lk);
          if (!bl) {
            bl = { people: new Set(), first: null };
            ap.byLine.set(lk, bl);
          }
          bl.people.add(p.slug);
          if (y != null) bl.first = bl.first == null ? y : Math.min(bl.first, y);
        }
      } else if (!compact) {
        let vp = vrPlaces.get(String(ev.place_id));
        if (!vp) {
          vp = { place: pl, first: null, people: new Map() };
          vrPlaces.set(String(ev.place_id), vp);
        }
        if (y != null) vp.first = vp.first == null ? y : Math.min(vp.first, y);
        vp.people.set(p.id, { id: p.id, name: p.name, years: p.years, href: p.href });
      }
    }

    const places = Array.from(ancPlaces.values()).map((ap) => ({
      name: ap.place.name,
      lat: ap.place.lat,
      lon: ap.place.lon,
      maps: ap.place.maps,
      years: ap.minY != null ? [ap.minY, ap.maxY ?? ap.minY] : null,
      hypothesis: false,
      lines: Array.from(ap.byLine.entries()).map(([k, bl]) => ({
        k,
        people: Array.from(bl.people),
        first: bl.first,
      })),
    }));

    const vr = compact
      ? []
      : Array.from(vrPlaces.values()).map((vp) => ({
          place: vp.place.name,
          lat: vp.place.lat,
          lon: vp.place.lon,
          first: vp.first,
          people: Array.from(vp.people.values()),
        }));

    const firsts = places.flatMap((pl) => pl.lines.map((l) => l.first)).filter((y): y is number => y != null);
    const from = firsts.length ? Math.min(...firsts) : null;
    const to = firsts.length ? Math.max(...firsts) : null;

    return {
      places,
      vr,
      lines,
      names,
      from,
      to,
      ancPlaceCount: places.length,
      vrPlaceCount: vr.length,
    };
  }, dbPath);
}

import type { APIRoute } from 'astro';
import { withDb, getProjectConfig, PUBLIC_LOG_KINDS } from '../lib/db.ts';
import { getDictionary } from '../i18n/index.ts';
import { pagesRead } from '../lib/logCoverage.ts';

const OUTCOMES_BY_LOCALE: Record<string, Record<string, string>> = {
  cs: {
    found: 'nalezeno',
    not_found: 'bez nálezu',
    found_elsewhere: 'nalezeno jinde',
    limited: 'omezené',
    mixed: 'smíšené',
    unspecified: 'neuvedeno',
  },
  fr: {
    found: 'trouvé',
    not_found: 'non trouvé',
    found_elsewhere: 'trouvé ailleurs',
    limited: 'limité',
    mixed: 'mixte',
    unspecified: 'non précisé',
  },
  en: {
    found: 'found',
    not_found: 'not found',
    found_elsewhere: 'found elsewhere',
    limited: 'limited',
    mixed: 'mixed',
    unspecified: 'unspecified',
  },
};

export const GET: APIRoute = () => {
  const cfg = getProjectConfig();
  const locale = getDictionary(cfg.locale).locale;
  const OUTCOME_LABELS = OUTCOMES_BY_LOCALE[locale] ?? OUTCOMES_BY_LOCALE.en;
  const payload = withDb((db) => {
    const lineByK = new Map<number, string>();
    const families = (cfg.lineages ?? []).map((l) => {
      if (l.legacy_k) lineByK.set(Number(l.legacy_k), l.slug);
      return { id: l.slug, name: l.name };
    });

    const volNames = new Map<string, string>();
    for (const v of db.prepare('SELECT id, title FROM volumes').all() as Array<{ id: string; title: string }>) {
      volNames.set(String(v.id), String(v.title || v.id));
    }

    const personMeta = new Map<string, { name: string; lineSlugs: string[] }>();
    for (const p of db.prepare(`
      SELECT p.id, p.full_name, pc.primary_kekule, pc.all_kekules_json
      FROM persons p LEFT JOIN person_computed pc ON pc.person_id = p.id
    `).all() as Array<Record<string, any>>) {
      let ks: number[] = [];
      try {
        ks = p.all_kekules_json ? JSON.parse(String(p.all_kekules_json)) : [];
      } catch {}
      if (!ks.length && p.primary_kekule) ks = [Number(p.primary_kekule)];
      const ls = new Set<string>();
      for (const k of ks) {
        if (k >= 8) {
          let x = k;
          while (x >= 16) x >>= 1;
          const sl = lineByK.get(x);
          if (sl) ls.add(sl);
        }
      }
      personMeta.set(String(p.id), { name: String(p.full_name || p.id), lineSlugs: Array.from(ls) });
    }

    const logPersons = new Map<string, { people: Set<string>; families: Set<string> }>();
    try {
      for (const lp of db.prepare('SELECT log_id, person_id FROM search_log_persons').all() as Array<{ log_id: string; person_id: string }>) {
        const lid = String(lp.log_id);
        let entry = logPersons.get(lid);
        if (!entry) {
          entry = { people: new Set(), families: new Set() };
          logPersons.set(lid, entry);
        }
        const pm = personMeta.get(String(lp.person_id));
        if (pm) {
          entry.people.add(pm.name);
          for (const sl of pm.lineSlugs) entry.families.add(sl);
        }
      }
    } catch {}

    const cols = new Set(
      (db.prepare('PRAGMA table_info(search_log)').all() as Array<{ name: string }>).map((c) => String(c.name)),
    );
    const hasOutcome = cols.has('outcome');
    const hasKind = cols.has('kind');
    const kindCond = hasKind ? PUBLIC_LOG_KINDS : '';
    const hasNonLegacy =
      cols.has('source_file') &&
      Number(
        (db.prepare(
          `SELECT COUNT(*) AS c FROM search_log WHERE source_file <> 'data/log/legacy.jsonl'${kindCond ? ` AND ${kindCond}` : ''}`,
        ).get() as { c: number })?.c ?? 0,
      ) > 0;
    const conds: string[] = [];
    if (hasNonLegacy) conds.push("source_file <> 'data/log/legacy.jsonl'");
    if (kindCond) conds.push(kindCond);
    const whereClause = conds.length ? `WHERE ${conds.join(' AND ')}` : '';
    const rows = db.prepare(`
      SELECT id, log_date, volume_id, scans, result, text${hasOutcome ? ', outcome' : ''}${cols.has('coverage_json') ? ', coverage_json' : ''}
      FROM search_log
      ${whereClause}
      ORDER BY COALESCE(log_date, '') DESC, id DESC
    `).all() as Array<Record<string, any>>;

    const entries = rows.map((r) => {
      const id = String(r.id);
      const rawText = String(r.text || '');
      const firstLine = rawText.split(/\r?\n/)[0]?.replace(/^#+\s*/, '').trim() || id;
      const vid = r.volume_id ? String(r.volume_id) : '';
      const vTitle = vid ? volNames.get(vid) || vid : '';
      const lp = logPersons.get(id);
      const outcome = String(r.outcome || 'unspecified') in OUTCOME_LABELS ? String(r.outcome || 'unspecified') : 'unspecified';
      return {
        id,
        date: String(r.log_date || ''),
        title: firstLine.slice(0, 180),
        source: vTitle,
        books: vid ? [vid, vTitle] : [],
        range: String(r.scans || ''),
        pages: pagesRead(r.coverage_json),
        outcome,
        result: String(r.result || ''),
        people: lp ? Array.from(lp.people) : [],
        families: lp ? Array.from(lp.families) : [],
        note: rawText,
      };
    });

    return { entries, families, outcomes: OUTCOME_LABELS };
  });

  return new Response(JSON.stringify(payload), {
    status: 200,
    headers: {
      'Content-Type': 'application/json; charset=utf-8',
      'Cache-Control': 'no-cache',
    },
  });
};

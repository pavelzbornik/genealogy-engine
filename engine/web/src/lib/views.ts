/**
 * Extended parity query helpers over engine.sqlite:
 * map points, fan chart, lineages & branches, full family graph, stories/news, and research tracker.
 */
import { displayName, distinguishLinks, familyLabel } from './database/readerNames.ts';
import fs from 'node:fs';
import path from 'node:path';
import type { DatabaseSync } from 'node:sqlite';
import { publicResearchFields, resolveDbPath, withDb, getProjectConfig, PUBLIC_LOG_KINDS, foldAscii, mediaFile, resolveMediaRoot, recordMediaFlags, vitalRegisterDocIds, isRecordHiddenBySensitiveOrg, isOrganizationSlugHidden, organizationPrefix, sanitizeRecordUrl, formatRecordTitleAndSummary } from './db.ts';
import { YEAR_COLUMNS, personYears } from './yearText.ts';
import { familyAddress, hasHiddenPeople, isRestrictedId } from './restricted.ts';
import { derivedBranches, hasDerivedBranches } from './branchTree.ts';
import type { ProjectConfig } from './db.ts';
import { parseStoryMarkdown, renderInline } from './markdown.ts';
import { getDictionary } from '../i18n/index.ts';
import { photoRows, storedFaces } from './photoPage.ts';
import { getRoutes } from '../i18n/routes.ts';
import { MARRIAGE_ROLES, sqlRoleList } from './roles.ts';
import {
  isClosedResearchStatus,
  normalizeResearchFilterStatus,
  normalizeResearchStatus,
  readBranchExtra,
  readPublicStepDate,
} from './vocab.js';

function parseJson<T>(raw: unknown, fallback: T): T {
  if (typeof raw !== 'string' || !raw) return fallback;
  try {
    return JSON.parse(raw) as T;
  } catch {
    return fallback;
  }
}

function personUrl(p: { id: string; slug: string | null; is_direct_ancestor?: number | boolean }, cfg: ProjectConfig): string | undefined {
  if (isRestrictedId(p.id)) return undefined;
  const anc = cfg.url_policy?.ancestor_prefix || '/osoba/';
  const rel = cfg.url_policy?.relative_prefix || '/pribuzny/';
  const token = p.slug || p.id;
  return p.is_direct_ancestor ? `${anc}${token}/` : `${rel}${token}/`;
}

function placeSlug(id: string, extra?: Record<string, any> | null): string {
  if (extra?.slug) return String(extra.slug);
  return id.replace(/^pl_/, '');
}

function addressSlug(id: string, extra?: Record<string, any> | null): string {
  if (extra?.slug) return String(extra.slug);
  const tail = id.replace(/^addr_/, '');
  const idx = tail.lastIndexOf('_');
  return idx > 0 ? `${tail.slice(0, idx)}-${tail.slice(idx + 1)}` : tail;
}

export function getMapData(dbPath?: string) {
  const cfg = getProjectConfig(dbPath);
  return withDb((db) => {
    const placeRows = db.prepare(`
      SELECT pl.id, pl.name, pl.country, pl.lat, pl.lon, pl.extra_json,
             COUNT(DISTINCT e.id) AS ev_count,
             MIN(e.year) AS min_year,
             MAX(e.year) AS max_year,
             (SELECT COUNT(*) FROM addresses a WHERE a.place_id = pl.id) AS house_count
      FROM places pl
      LEFT JOIN events e ON e.place_id = pl.id AND e.status <> 'superseded'
      WHERE pl.lat IS NOT NULL AND pl.lon IS NOT NULL
      GROUP BY pl.id
      ORDER BY ev_count DESC, pl.name
    `).all() as Array<Record<string, any>>;

    const houseRows = db.prepare(`
      SELECT a.id, a.label, a.lat, a.lon, a.precision, a.extra_json, pl.name AS place_name,
             COUNT(ae.event_id) AS ev_count
      FROM addresses a
      LEFT JOIN places pl ON pl.id = a.place_id
      LEFT JOIN address_events ae ON ae.address_id = a.id
      WHERE a.lat IS NOT NULL AND a.lon IS NOT NULL
      GROUP BY a.id
      ORDER BY ev_count DESC
    `).all() as Array<Record<string, any>>;

    return {
      places: placeRows.map((r) => {
        const pe = parseJson<Record<string, any>>(r.extra_json, {});
        return {
          id: String(r.id),
          name: String(r.name),
          country: String(r.country || ''),
          lat: Number(r.lat),
          lon: Number(r.lon),
          ev_count: Number(r.ev_count),
          house_count: Number(r.house_count),
          min_year: r.min_year != null ? Number(r.min_year) : null,
          max_year: r.max_year != null ? Number(r.max_year) : null,
          url: `${cfg.url_policy.place_prefix}${placeSlug(String(r.id), pe)}/`,
        };
      }),
      houses: houseRows.map((r) => {
        const ae = parseJson<Record<string, any>>(r.extra_json, {});
        return {
          id: String(r.id),
          label: [r.place_name, r.label].filter(Boolean).join(' '),
          lat: Number(r.lat),
          lon: Number(r.lon),
          precision: String(r.precision || ''),
          ev_count: Number(r.ev_count),
          url: `${cfg.url_policy.house_prefix}${addressSlug(String(r.id), ae)}/`,
        };
      }),
    };
  }, dbPath);
}

export function getFanChartNodes(maxGen = 6, dbPath?: string) {
  const cfg = getProjectConfig(dbPath);
  const maxK = (1 << (maxGen + 1)) - 1;
  return withDb((db) => {
    const rows = db.prepare(`
      SELECT p.id, p.slug, p.full_name, p.sex,
             pc.primary_kekule, pc.all_kekules_json, pc.derived_status,
             ${YEAR_COLUMNS}
      FROM persons p
      JOIN person_computed pc ON pc.person_id = p.id
      WHERE pc.is_direct_ancestor = 1
    `).all() as Array<Record<string, any>>;

    const lineColors = new Map<number, string>();
    for (const l of cfg.lineages ?? []) {
      if (l.legacy_k) lineColors.set(Number(l.legacy_k), l.color || '#8a5a2b');
    }

    const byK: Record<number, {
      k: number; id: string; name: string; years: string; status: string;
      url: string; color: string; is_implex: boolean;
    }> = {};

    for (const r of rows) {
      const ks = parseJson<number[]>(r.all_kekules_json, r.primary_kekule ? [Number(r.primary_kekule)] : []);
      const years = personYears(r, cfg.locale);
      const url = personUrl({ id: String(r.id), slug: r.slug ? String(r.slug) : null, is_direct_ancestor: 1 }, cfg);
      for (const k of ks) {
        if (k < 1 || k > maxK) continue;
        // Find ancestor color at gen 3 (k in 8..15)
        let ancestorK = k;
        while (ancestorK >= 16) ancestorK >>= 1;
        const color = lineColors.get(ancestorK) || '#d6c7b2';
        byK[k] = {
          k,
          id: String(r.id),
          name: displayName(db, cfg.locale, r),
          years,
          status: String(r.derived_status || 'unk'),
          url,
          color,
          is_implex: ks.length > 1,
        };
      }
    }
    return { maxGen, nodes: byK };
  }, dbPath);
}

export function getLineagesAndBranches(dbPath?: string) {
  const cfg = getProjectConfig(dbPath);
  return withDb((db) => {
    const derived = hasDerivedBranches(db) ? derivedBranches(db).filter((b) => b.kind !== 'part') : null;
    const branchRows = db.prepare('SELECT * FROM branches ORDER BY line_slug, slug').all() as Array<Record<string, any>>;
    const byLine = new Map<string, Array<any>>();
    for (const b of branchRows) {
      const ls = String(b.line_slug);
      const list = byLine.get(ls) ?? [];
      list.push({
        id: String(b.id),
        line_slug: ls,
        slug: String(b.slug),
        name: String(b.name),
        founder_ids: parseJson<string[]>(b.founder_ids_json, []),
        relation_type: String(b.relation_type || ''),
        description: String(b.description || ''),
        url: `${cfg.url_policy.line_prefix}${ls}/${b.slug}/`,
      });
      byLine.set(ls, list);
    }

    const ancRows = db.prepare(`
      SELECT p.id, p.slug, p.full_name, pc.primary_kekule, pc.all_kekules_json,
             pc.derived_status, ${YEAR_COLUMNS}
      FROM persons p
      JOIN person_computed pc ON pc.person_id = p.id
      WHERE pc.is_direct_ancestor = 1
      ORDER BY pc.primary_kekule
    `).all() as Array<Record<string, any>>;

    const lineages = (cfg.lineages ?? []).map((l) => {
      const lk = l.legacy_k ? Number(l.legacy_k) : null;
      let lineAncestors = lk
        ? ancRows.filter((r) => {
            const ks = parseJson<number[]>(r.all_kekules_json, r.primary_kekule ? [Number(r.primary_kekule)] : []);
            return ks.some((k) => {
              let x = k;
              while (x >= 16) x >>= 1;
              return x === lk;
            });
          })
        : [];
      if (lineAncestors.length === 0 && l.anchor_person_id) {
        const anc = ancRows.find((r) => String(r.id) === String(l.anchor_person_id));
        if (anc) lineAncestors = [anc];
      }

      const docCount = lineAncestors.filter((r) => r.derived_status === 'doc').length;
      const lineHyps = (cfg.hypotheses ?? []).filter((h) => lk && Number(h.line_k) === lk);
      return {
        slug: l.slug,
        name: l.name,
        desc: l.desc || '',
        story: l.story || null,
        side: l.side || (lk && lk < 12 ? 'paternal' : 'maternal'),
        color: l.color || '#8a5a2b',
        legacy_k: lk,
        url: `${cfg.url_policy.line_prefix}${l.slug}/`,
        ancestor_count: lineAncestors.length,
        documented_count: docCount,
        branches: byLine.get(l.slug) ?? [],
        branch_count: derived ? derived.filter((b) => b.line === l.slug).length : (byLine.get(l.slug) ?? []).length,
        hypotheses: lineHyps,
        ancestors: lineAncestors.map((r) => ({
          id: String(r.id),
          full_name: displayName(db, cfg.locale, r),
          k: Number(r.primary_kekule),
          status: String(r.derived_status || 'unk'),
          birth_year: r.birth_year != null ? Number(r.birth_year) : null,
          death_year: r.death_year != null ? Number(r.death_year) : null,
          years: personYears(r, cfg.locale),
          profile_url: personUrl({ id: String(r.id), slug: r.slug ? String(r.slug) : null, is_direct_ancestor: 1 }, cfg),
        })),
      };
    });

    return lineages;
  }, dbPath);
}

export function getBranchDetail(lineSlug: string, branchSlug: string, dbPath?: string) {
  const cfg = getProjectConfig(dbPath);
  return withDb((db) => {
    const bRow = db.prepare('SELECT * FROM branches WHERE line_slug = ? AND slug = ?').get(lineSlug, branchSlug) as Record<string, any> | undefined;
    if (!bRow) return null;

    const extra = parseJson<Record<string, any>>(bRow.extra_json, {});
    const founderIds = parseJson<string[]>(bRow.founder_ids_json, []);
    const visited = new Set<string>(founderIds);
    const queue: Array<{ id: string; depth: number }> = founderIds.map((id) => ({ id, depth: 0 }));
    const depthMap = new Map<string, number>();
    for (const f of founderIds) depthMap.set(f, 0);

    if (founderIds.length > 0) {
      const childrenByParent = new Map<string, string[]>();
      for (const r of db.prepare("SELECT from_person_id, to_person_id FROM relationships WHERE kind='parent_child' AND status='accepted'").all() as Array<Record<string, any>>) {
        const a = String(r.from_person_id);
        const b = String(r.to_person_id);
        const list = childrenByParent.get(a) ?? [];
        list.push(b);
        childrenByParent.set(a, list);
      }

      while (queue.length > 0) {
        const cur = queue.shift()!;
        if (cur.depth >= 8) continue;
        for (const ch of childrenByParent.get(cur.id) ?? []) {
          if (!visited.has(ch)) {
            visited.add(ch);
            depthMap.set(ch, cur.depth + 1);
            queue.push({ id: ch, depth: cur.depth + 1 });
          }
        }
      }
    }

    const memberSlugs: string[] = Array.isArray(extra.member_slugs) ? extra.member_slugs : [];
    if (visited.size === 0 && memberSlugs.length > 0) {
      const phS = memberSlugs.map(() => '?').join(',');
      for (const r of db.prepare(`SELECT id FROM persons WHERE slug IN (${phS})`).all(...memberSlugs) as Array<{ id: string }>) {
        visited.add(String(r.id));
        depthMap.set(String(r.id), 0);
      }
    }

    const ids = Array.from(visited);
    let members: Array<any> = [];
    if (ids.length > 0) {
      const ph = ids.map(() => '?').join(',');
      const rows = db.prepare(`
        SELECT p.id, p.slug, p.full_name, pc.is_direct_ancestor, pc.derived_status,
               ${YEAR_COLUMNS}, pc.is_living
        FROM persons p
        LEFT JOIN person_computed pc ON pc.person_id = p.id
        WHERE p.id IN (${ph})
        ORDER BY COALESCE(pc.birth_year, 9999), p.full_name
      `).all(...ids) as Array<Record<string, any>>;
      members = rows.map((r) => ({
        id: String(r.id),
        full_name: displayName(db, cfg.locale, r),
        depth: depthMap.get(String(r.id)) ?? 0,
        status: String(r.derived_status || 'unk'),
        birth_year: r.birth_year != null ? Number(r.birth_year) : null,
        death_year: r.death_year != null ? Number(r.death_year) : null,
        years: personYears(r, cfg.locale),
        is_living: Boolean(r.is_living),
        profile_url: personUrl({ id: String(r.id), slug: r.slug ? String(r.slug) : null, is_direct_ancestor: r.is_direct_ancestor }, cfg),
      }));
      members.sort((a, b) => a.depth - b.depth || (a.birth_year ?? 9999) - (b.birth_year ?? 9999));
    }

    // Collect records associated with this branch (explicit extra.record_ids OR linked to branch members)
    const recIdSet = new Set<string>(Array.isArray(extra.record_ids) ? extra.record_ids : []);
    if (recIdSet.size === 0 && ids.length > 0) {
      const ph = ids.map(() => '?').join(',');
      for (const rr of db.prepare(`SELECT DISTINCT record_id FROM person_records WHERE person_id IN (${ph}) LIMIT 100`).all(...ids) as Array<{ record_id: string }>) {
        recIdSet.add(String(rr.record_id));
      }
    }
    const mediaRoot = resolveMediaRoot();
    let records: Array<any> = [];
    if (recIdSet.size > 0) {
      const rids = Array.from(recIdSet);
      const phR = rids.map(() => '?').join(',');
      const rRows = db.prepare(`
        SELECT r.id, r.title, r.kind, r.date_iso, r.date_text, r.summary, r.scan, r.url, r.boxes_json, r.orig_text, r.translation_text, r.private,
               v.title AS volume_title
        FROM records r LEFT JOIN volumes v ON v.id = r.volume_id
        WHERE r.id IN (${phR})
        ORDER BY COALESCE(r.year, 9999), r.id
      `).all(...rids) as Array<Record<string, any>>;
      records = rRows
        .filter((r) => !isRecordHiddenBySensitiveOrg(db, String(r.id), cfg))
        .map((r) => {
          const rid = String(r.id);
          const fmt = formatRecordTitleAndSummary(db, rid, String(r.title || rid), String(r.summary || ''), cfg);
          return {
            id: rid,
            title: fmt.title,
            kind: String(r.kind || 'other'),
            date_iso: r.date_iso ? String(r.date_iso) : null,
            date_text: String(r.date_text || ''),
            summary: fmt.summary,
            volume_title: String(r.volume_title || ''),
            scan: String(r.scan || ''),
            url: sanitizeRecordUrl(r.url),
            boxes: parseJson<number[][]>(r.boxes_json, []),
            orig_text: String(r.orig_text || ''),
            translation_text: String(r.translation_text || ''),
            ...recordMediaFlags(mediaRoot, rid, r.private),
            href: `${cfg.url_policy.record_prefix}${rid}/`,
          };
        });
    }

    const extraInfo = readBranchExtra(extra);
    return {
      branch: {
        id: String(bRow.id),
        line_slug: lineSlug,
        slug: branchSlug,
        name: String(bRow.name),
        relation_type: String(extra.rel_text || bRow.relation_type || ''),
        description: String(bRow.description || ''),
        souvislost: extraInfo.relation,
        person_map: (extra.person_map ?? {}) as Record<string, string>,
      },
      members,
      records,
    };
  }, dbPath);
}

export function getFullFamilyList(q = '', statusFilter = '', limit = 200, dbPath?: string) {
  const cfg = getProjectConfig(dbPath);
  return withDb((db) => {
    const rows = db.prepare(`
      SELECT p.id, p.slug, p.full_name, p.surname, p.sex,
             pc.is_direct_ancestor, pc.primary_kekule, pc.is_blood, pc.is_living,
             pc.derived_status, ${YEAR_COLUMNS}, pc.est_birth_min, pc.est_birth_max
      FROM persons p
      JOIN person_computed pc ON pc.person_id = p.id
      WHERE pc.in_main_component = 1
      ORDER BY CASE WHEN pc.primary_kekule IS NOT NULL THEN 0 ELSE 1 END,
               COALESCE(pc.primary_kekule, 999999),
               COALESCE(pc.birth_year, 9999), p.full_name
    `).all() as Array<Record<string, any>>;

    const qFold = foldAscii(q.trim());
    const filtered = rows.filter((r) => {
      if (statusFilter && String(r.derived_status) !== statusFilter) return false;
      if (qFold && !foldAscii(String(r.full_name || '')).includes(qFold)) return false;
      return true;
    });

    const statusCounts: Record<string, number> = {};
    for (const r of rows) {
      const st = String(r.derived_status || 'unk');
      statusCounts[st] = (statusCounts[st] || 0) + 1;
    }

    return {
      total: rows.length,
      matched: filtered.length,
      statusCounts,
      people: filtered.slice(0, limit).map((r) => ({
        id: String(r.id),
        full_name: displayName(db, cfg.locale, r),
        is_direct_ancestor: Boolean(r.is_direct_ancestor),
        primary_kekule: r.primary_kekule != null ? Number(r.primary_kekule) : null,
        is_blood: Boolean(r.is_blood),
        is_living: Boolean(r.is_living),
        status: String(r.derived_status || 'unk'),
        birth_year: r.birth_year != null ? Number(r.birth_year) : null,
        death_year: r.death_year != null ? Number(r.death_year) : null,
        years: personYears(r, cfg.locale),
        est_birth_min: r.est_birth_min != null ? Number(r.est_birth_min) : null,
        est_birth_max: r.est_birth_max != null ? Number(r.est_birth_max) : null,
        profile_url: personUrl({ id: String(r.id), slug: r.slug ? String(r.slug) : null, is_direct_ancestor: r.is_direct_ancestor }, cfg),
      })),
    };
  }, dbPath);
}

// The main lineage story: data/story.md in every locale, data/pribeh.md in older Czech workspaces.
// When both exist, data/story.md wins and the audit warns with duplicate_main_story.
export const MAIN_STORY_PATHS = ['data/story.md', 'data/pribeh.md'];

export function listStories(dbPath?: string) {
  const cfg = getProjectConfig(dbPath);
  const storiesPrefix = getRoutes(cfg.locale).stories;
  return withDb((db) => {
    let rows = db.prepare("SELECT path, title, body FROM stories WHERE path NOT LIKE '%novinky.md' AND path NOT LIKE '%news.md' AND path NOT LIKE '%zajimavosti.md' AND path NOT LIKE '%curiosities.md' ORDER BY path").all() as Array<Record<string, any>>;
    if (rows.some((r) => r.path === MAIN_STORY_PATHS[0])) {
      rows = rows.filter((r) => !MAIN_STORY_PATHS.slice(1).includes(String(r.path)));
    }
    // The main story comes first (the book opens with it); data/story.md would otherwise sort after data/stories/.
    rows.sort((a, b) => Number(MAIN_STORY_PATHS.includes(String(b.path))) - Number(MAIN_STORY_PATHS.includes(String(a.path))));
    return rows.map((r) => {
      const p = String(r.path);
      const parsed = parseStoryMarkdown(String(r.body), String(r.title));
      const slug = p
        .replace(/^data\/(?:pribehy|stories)\//, '')
        .replace(/^data\//, '')
        .replace(/\.md$/, '');
      return {
        path: p,
        slug,
        title: parsed.title || slug,
        lead: parsed.lead,
        url: `${storiesPrefix}${slug}/`,
      };
    });
  }, dbPath);
}

export type StoryItem = ReturnType<typeof listStories>[number];

// The story a lineages[].story or branch extra.stories URL points to, resolved like getStoryBySlug
// (and the audit's _resolve_story_link): the bare stories route is the main story.
function storyForUrl(url: unknown, route: string, byPath: Map<string, StoryItem>): StoryItem | null {
  const u = String(url ?? '').trim().split('#')[0].split('?')[0];
  const bare = (x: string) => x.replace(/\/+$/, '');
  if ([route, '/stories/', '/pribehy/'].some((r) => bare(r) === bare(u))) {
    for (const p of MAIN_STORY_PATHS) if (byPath.has(p)) return byPath.get(p)!;
    return null;
  }
  if (!u.startsWith(route)) return null;
  const slug = u.slice(route.length).replace(/^\/+|\/+$/g, '');
  if (!slug) return null;
  for (const c of [`data/pribehy/${slug}.md`, `data/stories/${slug}.md`, `data/${slug}.md`]) {
    if (byPath.has(c)) return byPath.get(c)!;
  }
  return null;
}

/**
 * Stories grouped by lineage, derived from the story folders: a lineage's main story (lineages[].story),
 * its thematic stories (data/stories/<lineage>/<topic>.md that no branch claims, or a flat story named after
 * the lineage that it does not link) and its branch stories. Every story lands in one place; the rest is `other`.
 */
export function getLineageStoryGroups(dbPath?: string) {
  const cfg = getProjectConfig(dbPath);
  const route = getRoutes(cfg.locale).stories;
  const linePrefix = cfg.url_policy.line_prefix;
  const stories = listStories(dbPath);
  const byPath = new Map(stories.map((s) => [s.path, s]));
  const lineages = (cfg.lineages ?? []).filter((l) => l && l.slug);
  const lineageSlugs = new Set(lineages.map((l) => String(l.slug)));
  const byTitle = (a: StoryItem, b: StoryItem) => a.title.localeCompare(b.title, cfg.locale || 'en');

  // Branch stories: the branch's own story (<lineage>/<branch>) and the stories a branch lists in extra.stories.
  const branchOf = new Map<string, string>();
  withDb((db) => {
    const rows = db.prepare('SELECT line_slug, slug, name, extra_json FROM branches ORDER BY line_slug, slug').all() as Array<Record<string, any>>;
    for (const b of rows) {
      const bslug = String(b.slug || '');
      const key = bslug.includes('/') ? bslug : `${b.line_slug}/${bslug}`;
      const name = String(b.name || bslug);
      for (const pre of ['data/stories/', 'data/pribehy/']) {
        const p = `${pre}${key}.md`;
        if (byPath.has(p) && !branchOf.has(p)) branchOf.set(p, name);
      }
      const linked = parseJson<Record<string, any>>(b.extra_json, {}).stories;
      for (const url of Array.isArray(linked) ? linked : []) {
        const st = storyForUrl(url, route, byPath);
        if (st && !branchOf.has(st.path)) branchOf.set(st.path, name);
      }
    }
  }, dbPath);

  const placed = new Set<string>();
  const mainPath = MAIN_STORY_PATHS.find((p) => byPath.has(p)) ?? null;
  let mainStoryLineage: string | null = null;
  const groups = lineages.map((l) => {
    const slug = String(l.slug);
    let main = l.story ? storyForUrl(l.story, route, byPath) : null;
    if (main && placed.has(main.path)) main = null;
    if (main) {
      placed.add(main.path);
      if (main.path === mainPath && mainStoryLineage === null) mainStoryLineage = slug;
    }
    return {
      lineage: { slug, name: String(l.name || slug), color: l.color || '#8a5a2b', url: `${linePrefix}${slug}/` },
      main,
      thematic: [] as StoryItem[],
      branch: [] as Array<StoryItem & { branchName: string }>,
    };
  });
  const groupBySlug = new Map(groups.map((g) => [g.lineage.slug, g]));
  const other: StoryItem[] = [];
  for (const s of stories) {
    if (placed.has(s.path) || s.path === mainPath) continue;
    const first = s.slug.split('/')[0];
    const g = lineageSlugs.has(first) ? groupBySlug.get(first) : undefined;
    if (!g) other.push(s);
    else if (branchOf.has(s.path)) g.branch.push({ ...s, branchName: branchOf.get(s.path)! });
    else g.thematic.push(s);
  }
  for (const g of groups) {
    g.thematic.sort(byTitle);
    g.branch.sort(byTitle);
  }
  other.sort(byTitle);
  return { groups, other, mainStoryLineage };
}

export function getMainStory(dbPath?: string) {
  return withDb((db) => {
    for (const p of MAIN_STORY_PATHS) {
      const row = db.prepare('SELECT path, title, body FROM stories WHERE path = ?').get(p) as Record<string, any> | undefined;
      if (row) {
        const parsed = parseStoryMarkdown(String(row.body), String(row.title));
        return { path: p, slug: p.replace(/^data\//, '').replace(/\.md$/, ''), ...parsed };
      }
    }
    return null;
  }, dbPath);
}

export function getStoryBySlug(slug: string, dbPath?: string) {
  const clean = slug.replace(/^\/+|\/+$/g, '');
  return withDb((db) => {
    const candidates = [
      `data/pribehy/${clean}.md`,
      `data/stories/${clean}.md`,
      `data/${clean}.md`,
    ];
    for (const c of candidates) {
      const row = db.prepare('SELECT path, title, body FROM stories WHERE path = ?').get(c) as Record<string, any> | undefined;
      if (row) {
        const parsed = parseStoryMarkdown(String(row.body), String(row.title));
        return { path: String(row.path), slug: clean, ...parsed };
      }
    }
    return null;
  }, dbPath);
}

export function getNews(dbPath?: string) {
  return withDb((db) => {
    const row = db.prepare("SELECT path, title, body FROM stories WHERE path IN ('data/novinky.md', 'data/news.md') LIMIT 1").get() as Record<string, any> | undefined;
    if (!row) return null;
    return parseStoryMarkdown(String(row.body), String(row.title));
  }, dbPath);
}

export type NewsScope = 'close' | 'broad' | 'general';

export interface StructuredNewsItem {
  id: string;
  dateId: string;
  dateLabel: string;
  scope: NewsScope;
  html: string;
  searchText: string;
}

export interface StructuredNewsGroup {
  id: string;
  dateLabel: string;
  items: StructuredNewsItem[];
}

export interface StructuredNewsResult {
  groups: StructuredNewsGroup[];
  counts: { total: number; close: number; broad: number; general: number };
  latestDate: string;
}

function escapeRe(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

export function getStructuredNews(dbPath?: string): StructuredNewsResult | null {
  const cfg = getProjectConfig(dbPath);
  return withDb((db) => {
    const row = db.prepare("SELECT path, title, body FROM stories WHERE path IN ('data/novinky.md', 'data/news.md') LIMIT 1").get() as Record<string, any> | undefined;
    if (!row) return null;

    // Build close-family set: all direct ancestors + immediate kin within BFS distance <= 4 from root_person_id
    const adj = new Map<string, string[]>();
    for (const r of db.prepare("SELECT from_person_id, to_person_id FROM relationships WHERE status = 'accepted'").all() as Array<{ from_person_id: string; to_person_id: string }>) {
      const a = String(r.from_person_id);
      const b = String(r.to_person_id);
      if (!adj.has(a)) adj.set(a, []);
      if (!adj.has(b)) adj.set(b, []);
      adj.get(a)!.push(b);
      adj.get(b)!.push(a);
    }

    const closeIds = new Set<string>();
    const rootId = String(cfg.root_person_id || 'I1');
    const dist = new Map<string, number>([[rootId, 0]]);
    const queue: string[] = [rootId];
    closeIds.add(rootId);
    let qHead = 0;
    while (qHead < queue.length) {
      const u = queue[qHead++];
      const d = dist.get(u)!;
      if (d >= 4) continue;
      for (const v of adj.get(u) ?? []) {
        if (!dist.has(v)) {
          dist.set(v, d + 1);
          closeIds.add(v);
          queue.push(v);
        }
      }
    }

    const slugToId = new Map<string, string>();
    for (const p of db.prepare(`
      SELECT p.id, p.slug, pc.is_direct_ancestor
      FROM persons p LEFT JOIN person_computed pc ON pc.person_id = p.id
    `).all() as Array<{ id: string; slug: string | null; is_direct_ancestor: number | null }>) {
      const pid = String(p.id);
      if (p.is_direct_ancestor) closeIds.add(pid);
      if (p.slug) slugToId.set(String(p.slug), pid);
      slugToId.set(pid, pid);
    }

    const recToClose = new Set<string>();
    const recKnown = new Set<string>();
    for (const pr of db.prepare('SELECT record_id, person_id FROM person_records').all() as Array<{ record_id: string; person_id: string }>) {
      const rid = String(pr.record_id);
      recKnown.add(rid);
      if (closeIds.has(String(pr.person_id))) recToClose.add(rid);
    }

    const ancPref = cfg.url_policy?.ancestor_prefix || '/osoba/';
    const relPref = cfg.url_policy?.relative_prefix || '/pribuzny/';
    const recPref = cfg.url_policy?.record_prefix || '/zdroj/';
    const orgPref = organizationPrefix(cfg);
    const linePref = cfg.url_policy?.line_prefix || '/rod/';
    const housePref = cfg.url_policy?.house_prefix || '/dum/';
    const placePref = cfg.url_policy?.place_prefix || '/obec/';

    const ancRe = new RegExp(`\\(${escapeRe(ancPref)}([^/)]+)/?\\)`, 'g');
    const relRe = new RegExp(`\\(${escapeRe(relPref)}([^/)]+)/?\\)`, 'g');
    const recRe = new RegExp(`\\(${escapeRe(recPref)}([^/)]+)/?\\)`, 'g');
    const anyRecRe = new RegExp(`\\((?:${Array.from(new Set([recPref, '/zdroj/', '/acte/', '/source/', '/record/'])).map(escapeRe).join('|')})([^/)]+)/?\\)`, 'g');
    const anyOrgRe = new RegExp(`\\((?:${Array.from(new Set([orgPref, '/organizace/', '/organisation/', '/organization/'])).map(escapeRe).join('|')})([^/)]+)/?\\)`, 'g');
    const broadLinkRe = new RegExp(`\\((?:${escapeRe(linePref)}|${escapeRe(housePref)}|${escapeRe(placePref)}|${escapeRe(orgPref)}|/pribehy/|/stories/)`, 'i');

    const linksHiddenSensitiveEntity = (md: string): boolean => {
      anyRecRe.lastIndex = 0;
      let m: RegExpExecArray | null;
      while ((m = anyRecRe.exec(md)) !== null) {
        if (isRecordHiddenBySensitiveOrg(db, m[1], cfg)) return true;
      }
      anyOrgRe.lastIndex = 0;
      while ((m = anyOrgRe.exec(md)) !== null) {
        if (isOrganizationSlugHidden(db, m[1], cfg)) return true;
      }
      return false;
    };

    const classify = (rawMd: string): { scope: NewsScope; cleanMd: string } => {
      // Optional explicit override comment: <!-- scope:close|broad|general -->
      const override = rawMd.match(/<!--\s*scope:(close|broad|general)\s*-->/i);
      const cleanMd = rawMd.replace(/<!--[\s\S]*?-->/g, '').trim();
      if (override) {
        return { scope: override[1].toLowerCase() as NewsScope, cleanMd };
      }

      let hasClose = false;
      let hasAnyEntity = false;

      ancRe.lastIndex = 0;
      let m: RegExpExecArray | null;
      while ((m = ancRe.exec(cleanMd)) !== null) {
        hasClose = true;
        hasAnyEntity = true;
      }

      relRe.lastIndex = 0;
      while ((m = relRe.exec(cleanMd)) !== null) {
        hasAnyEntity = true;
        const pid = slugToId.get(m[1]);
        if (pid && closeIds.has(pid)) hasClose = true;
      }

      recRe.lastIndex = 0;
      while ((m = recRe.exec(cleanMd)) !== null) {
        hasAnyEntity = true;
        if (recToClose.has(m[1])) hasClose = true;
      }

      if (hasClose) return { scope: 'close', cleanMd };
      if (hasAnyEntity || broadLinkRe.test(cleanMd)) return { scope: 'broad', cleanMd };
      return { scope: 'general', cleanMd };
    };

    const rawText = String(row.body || '').replace(/^\uFEFF/, '').replace(/\r\n/g, '\n');
    // Preserve optional <!-- scope:... --> markers inside items, strip top-level/other HTML comments
    const stripped = rawText.replace(/<!--(?!\s*scope:)[\s\S]*?-->/g, '');

    const groups: StructuredNewsGroup[] = [];
    const counts = { total: 0, close: 0, broad: 0, general: 0 };
    let curGroup: StructuredNewsGroup | null = null;
    let curBuf: string[] = [];
    let itemSeq = 0;

    const flushItem = () => {
      if (curBuf.length === 0) return;
      const joined = curBuf.join(' ').trim();
      curBuf = [];
      if (!joined) return;
      if (!curGroup) {
        curGroup = { id: 'd-0', dateLabel: '', items: [] };
        groups.push(curGroup);
      }
      const { scope, cleanMd } = classify(joined);
      if (!cleanMd) return;
      if (linksHiddenSensitiveEntity(cleanMd)) return;
      itemSeq += 1;
      const plain = cleanMd
        .replace(/\[([^\]]+)\]\([^)]+\)/g, '$1')
        .replace(/[*_`]/g, '');
      curGroup.items.push({
        id: `n-${itemSeq}`,
        dateId: curGroup.id,
        dateLabel: curGroup.dateLabel,
        scope,
        html: renderInline(cleanMd),
        searchText: foldAscii(`${curGroup.dateLabel} ${plain}`),
      });
      counts.total += 1;
      counts[scope] += 1;
    };

    let dateSeq = 0;
    for (const rawLine of stripped.split('\n')) {
      const trimmed = rawLine.trim();
      if (!trimmed) {
        flushItem();
        continue;
      }
      if (trimmed.startsWith('# ')) {
        flushItem();
        continue;
      }
      if (trimmed.startsWith('## ')) {
        flushItem();
        dateSeq += 1;
        const label = trimmed.slice(3).trim();
        curGroup = { id: `d-${dateSeq}`, dateLabel: label, items: [] };
        groups.push(curGroup);
        continue;
      }
      if (/^[-*]\s+/.test(trimmed)) {
        flushItem();
        curBuf.push(trimmed.replace(/^[-*]\s+/, ''));
        continue;
      }
      if (curBuf.length > 0) {
        curBuf.push(trimmed);
      } else if (curGroup) {
        curBuf.push(trimmed);
      }
    }
    flushItem();

    const nonEmptyGroups = groups.filter((g) => g.items.length > 0);
    return {
      groups: nonEmptyGroups,
      counts,
      latestDate: nonEmptyGroups[0]?.dateLabel || '',
    };
  }, dbPath);
}

export function getResearchPageData(dbPath?: string) {
  const cfg = getProjectConfig(dbPath);
  return withDb((db) => {
    const items = db.prepare('SELECT id, public_flag, public_title, status, source_status_json, extra_json FROM research_items WHERE public_flag = 1 ORDER BY id').all() as Array<Record<string, any>>;
    const allSources = new Map<string, { title: string; kind: string }>();
    for (const s of db.prepare('SELECT id, name, kind FROM research_sources').all() as Array<Record<string, any>>) {
      allSources.set(String(s.id), { title: String(s.name || s.id), kind: String(s.kind || 'ostatni') });
    }

    const itemPersons = new Map<string, Array<{ name: string; href: string }>>();
    for (const r of db.prepare(`
      SELECT rip.item_id, p.id, p.slug, p.full_name, pc.is_direct_ancestor
      FROM research_item_persons rip
      JOIN persons p ON p.id = rip.person_id
      LEFT JOIN person_computed pc ON pc.person_id = p.id
    `).all() as Array<Record<string, any>>) {
      const list = itemPersons.get(String(r.item_id)) ?? [];
      list.push({
        name: displayName(db, cfg.locale, r),
        href: personUrl({ id: String(r.id), slug: r.slug ? String(r.slug) : null, is_direct_ancestor: r.is_direct_ancestor }, cfg),
      });
      itemPersons.set(String(r.item_id), list);
    }

    // Older items have precomputed public steps. Otherwise use only approved event text.
    const itemEvents = new Map<string, Array<{ date: string; text: string }>>();
    for (const ev of db.prepare(`
      SELECT event_date, public_text, item_ids_json FROM research_events
      WHERE public_text IS NOT NULL ORDER BY COALESCE(event_date, ''), id
    `).all()) {
      if (typeof ev.public_text !== 'string' || !ev.public_text.trim()) continue;
      for (const iid of parseJson<string[]>(ev.item_ids_json, [])) {
        const list = itemEvents.get(iid) ?? [];
        list.push({ date: String(ev.event_date || ''), text: ev.public_text });
        itemEvents.set(iid, list);
      }
    }

    const sources: Record<string, { title: string; kind: string }> = {};
    const questions = items.flatMap((it) => {
      const extra = parseJson<Record<string, any>>(it.extra_json, {}) ?? {};
      const fields = publicResearchFields(it, extra);
      if (!fields) return [];
      const id = String(it.id);
      const statuses = new Map(Object.entries(parseJson<Record<string, string>>(it.source_status_json, {})));
      const rawSources: Array<{ id: string; status?: string; stav?: string }> = Array.isArray(extra.sources)
        ? extra.sources
        : [];
      const itemSrcs = rawSources
        .filter((z) => z?.id && allSources.has(String(z.id)))
        .map((z) => {
          const zid = String(z.id);
          sources[zid] = allSources.get(zid)!;
          return { id: zid, status: String(statuses.get(zid) || z.status || z.stav || 'k_provereni') };
        });

      const steps = Array.isArray(extra.public_steps)
        ? extra.public_steps
          .filter((step) => typeof step?.text === 'string' && step.text.trim())
          .map((step) => ({ date: readPublicStepDate(step), text: step.text }))
        : itemEvents.get(id) ?? [];

      return {
        id,
        title: fields.title,
        remaining: fields.next_step,
        status: fields.status,
        people: itemPersons.get(id) ?? [],
        sources: itemSrcs,
        steps,
      };
    });

    return {
      sources,
      items: questions,
      openCount: questions.filter((p) => !isClosedResearchStatus(p.status)).length,
    };
  }, dbPath);
}

export function getResearchTracker(statusFilter = 'open', q = '', dbPath?: string) {
  const cfg = getProjectConfig(dbPath);
  return withDb((db) => {
    const items = db.prepare('SELECT * FROM research_items ORDER BY id').all() as Array<Record<string, any>>;
    const sources = new Map<string, Record<string, any>>();
    for (const s of db.prepare('SELECT * FROM research_sources').all() as Array<Record<string, any>>) {
      sources.set(String(s.id), s);
    }

    const itemPersons = new Map<string, Array<{ id: string; full_name: string; url: string }>>();
    for (const r of db.prepare(`
      SELECT rip.item_id, p.id, p.slug, p.full_name, pc.is_direct_ancestor
      FROM research_item_persons rip
      JOIN persons p ON p.id = rip.person_id
      LEFT JOIN person_computed pc ON pc.person_id = p.id
    `).all() as Array<Record<string, any>>) {
      const list = itemPersons.get(String(r.item_id)) ?? [];
      list.push({
        id: String(r.id),
        full_name: displayName(db, cfg.locale, r),
        url: personUrl({ id: String(r.id), slug: r.slug ? String(r.slug) : null, is_direct_ancestor: r.is_direct_ancestor }, cfg),
      });
      itemPersons.set(String(r.item_id), list);
    }

    const itemEvents = new Map<string, Array<Record<string, any>>>();
    for (const ev of db.prepare('SELECT * FROM research_events ORDER BY COALESCE(event_date, \'\') DESC, id DESC').all() as Array<Record<string, any>>) {
      const iids = parseJson<string[]>(ev.item_ids_json, []);
      for (const iid of iids) {
        const list = itemEvents.get(iid) ?? [];
        list.push({
          id: String(ev.id),
          date: ev.event_date ? String(ev.event_date) : '',
          kind: String(ev.kind || ''),
          source_name: ev.source_id ? String(sources.get(String(ev.source_id))?.name || ev.source_id) : '',
          source_kind: ev.source_id ? String(sources.get(String(ev.source_id))?.kind || '') : '',
          text: String(ev.public_text || ev.text || ''),
        });
        itemEvents.set(iid, list);
      }
    }

    const qFold = foldAscii(q.trim());
    const statusCounts: Record<string, number> = { open: 0, all: items.length };
    const enriched = items.map((it) => {
      const st = String(it.status || 'k_provereni');
      const normSt = normalizeResearchStatus(st);
      statusCounts[normSt] = (statusCounts[normSt] || 0) + 1;
      if (!isClosedResearchStatus(st)) statusCounts.open += 1;
      const people = itemPersons.get(String(it.id)) ?? [];
      const events = itemEvents.get(String(it.id)) ?? [];
      const primarySourceKind = events.find((e) => e.source_kind)?.source_kind || 'neurceno';
      return {
        id: String(it.id),
        title: String(it.public_title || it.title),
        status: st,
        reason: it.reason ? String(it.reason) : null,
        next_step: it.next_step ? String(it.next_step) : null,
        source_kind: primarySourceKind,
        people,
        events,
      };
    });

    const normFilter = statusFilter ? normalizeResearchFilterStatus(statusFilter) : '';
    const filtered = enriched.filter((it) => {
      if (normFilter === 'otevrene' && isClosedResearchStatus(it.status)) return false;
      if (normFilter && normFilter !== 'otevrene' && normFilter !== 'vse' && normalizeResearchStatus(it.status) !== normFilter) return false;
      if (qFold) {
        const hay = foldAscii(`${it.title} ${it.next_step || ''} ${it.people.map((p) => p.full_name).join(' ')}`);
        if (!hay.includes(qFold)) return false;
      }
      return true;
    });

    return { statusCounts, items: filtered };
  }, dbPath);
}

export function getCuriosities(dbPath?: string) {
  return withDb((db) => {
    const row = db.prepare("SELECT path, title, body FROM stories WHERE path IN ('data/zajimavosti.md', 'data/curiosities.md') LIMIT 1").get() as Record<string, any> | undefined;
    if (!row) return null;
    return parseStoryMarkdown(String(row.body), String(row.title));
  }, dbPath);
}

export function getGenerationCoverage(dbPath?: string) {
  return withDb((db) => {
    const rows = db.prepare(`
      SELECT pc.primary_kekule, pc.all_kekules_json, pc.derived_status
      FROM person_computed pc
      WHERE pc.is_direct_ancestor = 1
    `).all() as Array<Record<string, any>>;

    const byGen = new Map<number, { gen: number; possible: number; known: number; doc: number; prob: number; fam: number; mh: number; unk: number }>();
    for (const r of rows) {
      const ks = parseJson<number[]>(r.all_kekules_json, r.primary_kekule ? [Number(r.primary_kekule)] : []);
      const st = String(r.derived_status || 'unk');
      for (const k of ks) {
        if (k < 2) continue;
        const gen = Math.floor(Math.log2(k));
        let g = byGen.get(gen);
        if (!g) {
          g = { gen, possible: Math.pow(2, gen), known: 0, doc: 0, prob: 0, fam: 0, mh: 0, unk: 0 };
          byGen.set(gen, g);
        }
        g.known += 1;
        if (st === 'doc') g.doc += 1;
        else if (st === 'prob') g.prob += 1;
        else if (st === 'fam') g.fam += 1;
        else if (st === 'mh') g.mh += 1;
        else g.unk += 1;
      }
    }
    return Array.from(byGen.values()).sort((a, b) => a.gen - b.gen);
  }, dbPath);
}

export function listAncestorsByGeneration(dbPath?: string) {
  const cfg = getProjectConfig(dbPath);
  return withDb((db) => {
    const rows = db.prepare(`
      SELECT p.id, p.slug, p.full_name, p.sex,
             pc.primary_kekule, pc.derived_status, ${YEAR_COLUMNS}, pc.is_living
      FROM persons p
      JOIN person_computed pc ON pc.person_id = p.id
      WHERE pc.is_direct_ancestor = 1
      ORDER BY pc.primary_kekule
    `).all() as Array<Record<string, any>>;

    const lineByK = new Map<number, { slug: string; name: string; color: string; url: string }>();
    for (const l of cfg.lineages ?? []) {
      if (l.legacy_k) {
        lineByK.set(Number(l.legacy_k), {
          slug: l.slug,
          name: l.name,
          color: l.color || '#8a5a2b',
          url: `${cfg.url_policy.line_prefix}${l.slug}/`,
        });
      }
    }

    const vitalDocSet = vitalRegisterDocIds(
      db,
      rows.filter((r) => String(r.derived_status || 'unk') === 'doc').map((r) => String(r.id)),
    );
    const byGen = new Map<number, Array<any>>();
    for (const r of rows) {
      const k = Number(r.primary_kekule);
      const gen = k >= 1 ? Math.floor(Math.log2(k)) : 0;
      let lk = k;
      while (lk >= 16) lk = Math.floor(lk / 2);
      const line = lineByK.get(lk) ?? null;
      const list = byGen.get(gen) ?? [];
      const st = String(r.derived_status || 'unk');
      list.push({
        id: String(r.id),
        k,
        gen,
        full_name: displayName(db, cfg.locale, r),
        sex: String(r.sex || 'U'),
        status: st,
        has_vital_register_doc: st === 'doc' && vitalDocSet.has(String(r.id)),
        birth_year: r.birth_year != null ? Number(r.birth_year) : null,
        death_year: r.death_year != null ? Number(r.death_year) : null,
        years: personYears(r, cfg.locale),
        is_living: Boolean(r.is_living),
        line,
        profile_url: personUrl({ id: String(r.id), slug: r.slug ? String(r.slug) : null, is_direct_ancestor: 1 }, cfg),
      });
      byGen.set(gen, list);
    }

    return Array.from(byGen.entries())
      .sort((a, b) => a[0] - b[0])
      .map(([gen, people]) => ({ gen, possible: Math.pow(2, gen), people }));
  }, dbPath);
}

export function getRecordsByIds(ids: string[], dbPath?: string) {
  const clean = Array.from(new Set(ids.filter(Boolean)));
  if (clean.length === 0) return {};
  const cfg = getProjectConfig(dbPath);
  const mediaRoot = resolveMediaRoot();
  return withDb((db) => {
    const ph = clean.map(() => '?').join(',');
    const rows = db.prepare(`
      SELECT r.id, r.title, r.kind, r.date_iso, r.date_text, r.summary, r.scan, r.url, r.boxes_json, r.orig_text, r.translation_text, r.private,
             v.title AS volume_title, v.extra_json AS volume_extra_json
      FROM records r LEFT JOIN volumes v ON v.id = r.volume_id
      WHERE r.id IN (${ph})
    `).all(...clean) as Array<Record<string, any>>;
    const out: Record<string, any> = {};
    for (const r of rows) {
      const rid = String(r.id);
      if (isRecordHiddenBySensitiveOrg(db, rid, cfg)) continue;
      const fmt = formatRecordTitleAndSummary(db, rid, String(r.title || rid), String(r.summary || ''), cfg);
      out[rid] = {
        id: rid,
        title: fmt.title,
        kind: String(r.kind || 'other'),
        date_iso: r.date_iso ? String(r.date_iso) : null,
        date_text: String(r.date_text || ''),
        summary: fmt.summary,
        volume_title: String(r.volume_title || ''),
        volume_kind: String(parseJson<Record<string, any>>(r.volume_extra_json, {}).kind || ''),
        scan: String(r.scan || ''),
        url: sanitizeRecordUrl(r.url),
        boxes: parseJson<number[][]>(r.boxes_json, []),
        orig_text: String(r.orig_text || ''),
        translation_text: String(r.translation_text || ''),
        ...recordMediaFlags(mediaRoot, rid, r.private),
        href: `${cfg.url_policy.record_prefix}${rid}/`,
      };
    }
    return out;
  }, dbPath);
}

export function getFamilyPage(familyId: string, dbPath?: string) {
  const cfg = getProjectConfig(dbPath);
  return withDb((db) => {
    const fetchPerson = (slugOrId: string, byId = false) =>
      db.prepare(`
        SELECT p.id, p.slug, p.full_name, p.sex, pc.in_main_component, pc.is_direct_ancestor, pc.primary_kekule,
               pc.derived_status, ${YEAR_COLUMNS}, pc.is_living
        FROM persons p LEFT JOIN person_computed pc ON pc.person_id = p.id
        WHERE p.slug = ? OR p.id = ?
        LIMIT 1
      `).get(byId ? null : slugOrId, slugOrId) as Record<string, any> | undefined;

    let father: Record<string, any> | undefined;
    let mother: Record<string, any> | undefined;

    const opaque = /^family-[0-9a-f]{24}$/.test(familyId);
    if (opaque) {
      if (!hasHiddenPeople(db)) return null;
      const pair = familyRoutes(db, dbPath).get(familyId);
      if (!pair) return null;
      if (pair.f) father = fetchPerson(pair.f, true);
      if (pair.m) mother = fetchPerson(pair.m, true);
    } else if (familyId.endsWith('-rodina')) {
      const single = fetchPerson(familyId.slice(0, -7));
      if (!single) return null;
      if (single.sex === 'F') mother = single;
      else father = single;
    } else if (familyId.includes('-a-')) {
      // Try every '-a-' split point in case a slug itself contains '-a-'
      let idx = familyId.indexOf('-a-');
      while (idx !== -1) {
        const left = familyId.slice(0, idx);
        const right = familyId.slice(idx + 3);
        const f = fetchPerson(left);
        const m = fetchPerson(right);
        if (f && m) {
          father = f;
          mother = m;
          break;
        }
        idx = familyId.indexOf('-a-', idx + 1);
      }
      if (!father && !mother) return null;
    } else {
      return null;
    }

    if (!opaque && (isRestrictedId(father?.id) || isRestrictedId(mother?.id))) return null;
    const parentIds = [father?.id, mother?.id].filter(Boolean).map(String);
    let children: Array<any> = [];
    if (parentIds.length === 2) {
      const rows = db.prepare(`
        SELECT DISTINCT p.id, p.slug, p.full_name, p.sex, pc.in_main_component, pc.is_direct_ancestor, pc.primary_kekule,
               pc.derived_status, ${YEAR_COLUMNS}, pc.is_living
        FROM relationships r1
        JOIN relationships r2 ON r2.to_person_id = r1.to_person_id AND r2.kind = 'parent_child' AND r2.status = 'accepted'
        JOIN persons p ON p.id = r1.to_person_id
        LEFT JOIN person_computed pc ON pc.person_id = p.id
        WHERE r1.from_person_id = ? AND r2.from_person_id = ? AND r1.kind = 'parent_child' AND r1.status = 'accepted'
        ORDER BY COALESCE(pc.birth_year, 9999), p.full_name
      `).all(parentIds[0], parentIds[1]) as Array<Record<string, any>>;
      children = rows;
    } else if (parentIds.length === 1) {
      const rows = db.prepare(`
        SELECT DISTINCT p.id, p.slug, p.full_name, p.sex, pc.in_main_component, pc.is_direct_ancestor, pc.primary_kekule,
               pc.derived_status, ${YEAR_COLUMNS}, pc.is_living
        FROM relationships r
        JOIN persons p ON p.id = r.to_person_id
        LEFT JOIN person_computed pc ON pc.person_id = p.id
        WHERE r.from_person_id = ? AND r.kind = 'parent_child' AND r.status = 'accepted'
        ORDER BY COALESCE(pc.birth_year, 9999), p.full_name
      `).all(parentIds[0]) as Array<Record<string, any>>;
      children = rows;
    }

    // Marriage events for these parents
    const phP = parentIds.map(() => '?').join(',');
    const marriages = db.prepare(`
      SELECT DISTINCT e.id, e.date_iso, e.year, e.year_end, e.precision, e.orig_date, e.detail, pl.name AS place_name
      FROM event_participants ep
      JOIN events e ON e.id = ep.event_id
      LEFT JOIN places pl ON pl.id = e.place_id
      WHERE ep.person_id IN (${phP}) AND e.kind = 'marriage' AND e.status <> 'superseded'
        AND ep.role IN (${sqlRoleList(MARRIAGE_ROLES)})
      ORDER BY COALESCE(e.year, 9999)
    `).all(...parentIds) as Array<Record<string, any>>;

    const famPeople = [father, mother, ...children].filter((x): x is Record<string, any> => Boolean(x));
    const vitalDocSet = vitalRegisterDocIds(
      db,
      famPeople.filter((x) => String(x.derived_status || 'unk') === 'doc').map((x) => String(x.id)),
    );
    const fmtP = (r?: Record<string, any>) =>
      r
        ? {
            id: String(r.id),
            ...familyLabel(db, cfg.locale, r),
            sex: String(r.sex || 'U'),
            status: String(r.derived_status || 'unk'),
            has_vital_register_doc: String(r.derived_status || 'unk') === 'doc' && vitalDocSet.has(String(r.id)),
            birth_year: r.birth_year != null ? Number(r.birth_year) : null,
            death_year: r.death_year != null ? Number(r.death_year) : null,
            is_living: Boolean(r.is_living),
            in_main_component: Boolean(r.in_main_component),
            is_direct_ancestor: Boolean(r.is_direct_ancestor),
            profile_url: personUrl({ id: String(r.id), slug: r.slug ? String(r.slug) : null, is_direct_ancestor: r.is_direct_ancestor }, cfg),
          }
        : null;

    const familyChildren = children.map((c) => fmtP(c)!);
    distinguishLinks(familyChildren, cfg.locale);
    return {
      id: familyId,
      father: fmtP(father),
      mother: fmtP(mother),
      children: familyChildren,
      marriages: marriages.map((m) => ({
        date_iso: m.date_iso ? String(m.date_iso) : null,
        year: m.year != null ? Number(m.year) : null,
        year_end: m.year_end != null ? Number(m.year_end) : null,
        precision: String(m.precision || 'unknown'),
        orig_date: String(m.orig_date || ''),
        place_name: m.place_name ? String(m.place_name) : null,
        detail: String(m.detail || ''),
      })),
    };
  }, dbPath);
}

export function listResearchLog(limit = 300, dbPath?: string) {
  return withDb((db) => {
    const cols = new Set(
      (db.prepare('PRAGMA table_info(search_log)').all() as Array<{ name: string }>).map((c) => String(c.name)),
    );
    const where = cols.has('kind') ? `WHERE ${PUBLIC_LOG_KINDS}` : '';
    const rows = db.prepare(`
      SELECT id, log_date, volume_id, scans, result, text
      FROM search_log
      ${where}
      ORDER BY COALESCE(log_date, '') DESC, id DESC
      LIMIT ?
    `).all(limit) as Array<Record<string, any>>;
    return rows.map((r) => ({
      id: String(r.id),
      date: String(r.log_date || ''),
      volume_id: r.volume_id ? String(r.volume_id) : null,
      scans: String(r.scans || ''),
      result: String(r.result || ''),
      text: String(r.text || ''),
    }));
  }, dbPath);
}

export function listAllDocuments(dbPath?: string) {
  const mediaRoot = resolveMediaRoot();
  return withDb((db) => {
    const rows = photoRows(db);
    const prefix = getRoutes(getProjectConfig(dbPath).locale).photoPrefix;
    return rows.map((d) => ({
      id: String(d.id),
      caption: String(d.caption || ''),
      img: `/img/${d.id}.jpg`,
      full: mediaFile(mediaRoot, 'sources', `${d.id}.jpg`) ? `/sources/${d.id}.jpg` : `/img/${d.id}.jpg`,
      page: storedFaces(d.marks_json).length && mediaFile(mediaRoot, 'crops', `${d.id}.jpg`) ? `${prefix}${d.id}/` : null,
    }));
  }, dbPath);
}

const gedcomVitalTags = { birth: 'BIRT', baptism: 'CHR', death: 'DEAT', burial: 'BURI' } as const;
const gedcomMonths = ['JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP', 'OCT', 'NOV', 'DEC'];

type GedcomVital = {
  person_id: string;
  kind: keyof typeof gedcomVitalTags;
  date_iso: string | null;
  year: number | null;
  year_end: number | null;
  precision: string;
  place: string | null;
};

function gedcomVitalDate(event: GedcomVital): string {
  const iso = event.date_iso || String(event.year ?? '');
  const parts = /^(\d{1,4})(?:-(\d{2})(?:-(\d{2}))?)?$/.exec(iso);
  if (!parts) return '';
  const [, year, month, day] = parts;
  const monthName = gedcomMonths[Number(month) - 1];
  const date = [monthName && day ? String(Number(day)) : '', monthName, String(Number(year))].filter(Boolean).join(' ');
  if (event.precision === 'approx') return `ABT ${date}`;
  if (event.precision === 'before') return `BEF ${date}`;
  if (event.precision === 'after') return `AFT ${date}`;
  if (event.precision === 'range') return event.year_end == null ? '' : `BET ${date} AND ${event.year_end}`;
  return date;
}

export function exportGedcom551(dbPath?: string): string {
  return withDb((db) => {
    const cfg = getProjectConfig(dbPath);
    const lines: string[] = [
      '0 HEAD',
      '1 SOUR genealogy-engine',
      `2 NAME ${cfg.name || 'Rodokmen'}`,
      '1 GEDC',
      '2 VERS 5.5.1',
      '2 FORM LINEAGE-LINKED',
      '1 CHAR UTF-8',
    ];

    const persons = db.prepare(`
      SELECT p.id, p.given_name, p.surname, p.full_name, p.sex, p.familysearch_id, pc.is_living
      FROM persons p
      JOIN person_computed pc ON pc.person_id = p.id
      WHERE pc.in_main_component = 1
      ORDER BY p.id
    `).all() as Array<Record<string, any>>;

    const vitals = new Map<string, GedcomVital[]>();
    const events = db.prepare(`
      SELECT ep.person_id, e.kind, e.date_iso, e.year, e.year_end, e.precision, pl.name AS place
      FROM events e
      JOIN event_participants ep ON ep.event_id = e.id
      JOIN person_computed pc ON pc.person_id = ep.person_id
      LEFT JOIN places pl ON pl.id = e.place_id
      WHERE ep.role = 'principal' AND pc.in_main_component = 1 AND e.status = 'accepted'
        AND e.kind IN ('birth', 'baptism', 'death', 'burial')
      ORDER BY CASE e.kind WHEN 'birth' THEN 0 WHEN 'baptism' THEN 1 WHEN 'death' THEN 2 ELSE 3 END,
               e.year, e.date_iso, e.id
    `).all() as GedcomVital[];
    for (const event of events) {
      const personEvents = vitals.get(event.person_id) ?? [];
      personEvents.push(event);
      vitals.set(event.person_id, personEvents);
    }

    const validIds = new Set(persons.map((p) => String(p.id)));
    const famMap = new Map<string, { husb?: string; wife?: string; children: string[] }>();

    for (const r of db.prepare("SELECT from_person_id, to_person_id, role FROM relationships WHERE kind='parent_child' AND status='accepted'").all() as Array<Record<string, any>>) {
      const parent = String(r.from_person_id);
      const child = String(r.to_person_id);
      if (!validIds.has(parent) || !validIds.has(child)) continue;
      // Group children by parents
      const key = `C_${child}`;
      let entry = famMap.get(key);
      if (!entry) {
        entry = { children: [child] };
        famMap.set(key, entry);
      }
      if (r.role === 'mother') entry.wife = parent;
      else entry.husb = parent;
    }

    // Deduplicate families by (husb, wife)
    const families = new Map<string, { id: string; husb?: string; wife?: string; children: Set<string> }>();
    let famSeq = 0;
    const childToFam = new Map<string, string>();
    const spouseToFams = new Map<string, Set<string>>();
    for (const e of famMap.values()) {
      const pk = `${e.husb || ''}|${e.wife || ''}`;
      let fam = families.get(pk);
      if (!fam) {
        famSeq += 1;
        fam = { id: `F${famSeq}`, husb: e.husb, wife: e.wife, children: new Set() };
        families.set(pk, fam);
        if (e.husb) {
          const s = spouseToFams.get(e.husb) ?? new Set();
          s.add(fam.id);
          spouseToFams.set(e.husb, s);
        }
        if (e.wife) {
          const s = spouseToFams.get(e.wife) ?? new Set();
          s.add(fam.id);
          spouseToFams.set(e.wife, s);
        }
      }
      for (const ch of e.children) {
        fam.children.add(ch);
        childToFam.set(ch, fam.id);
      }
    }

    const redactLiving = cfg.living_policy?.gedcom_redact_living ?? true;
    const livingLabel = getDictionary(cfg.locale).bigFamily.livingPerson;
    const isHidden = (p: Record<string, any>) => redactLiving && Boolean(p.is_living);
    const namedHiddenIds = redactLiving
      ? (db.prepare('SELECT person_id FROM person_computed WHERE is_living = 1').all() as Array<{ person_id: string }>)
          .map((r) => String(r.person_id))
          .filter((id) => id.length >= 5 && !/^I?\d+$/.test(id))
      : [];
    const needsOpaqueXref = (p: Record<string, any>) => {
      if (isHidden(p)) return true;
      const pid = String(p.id);
      return namedHiddenIds.some((hid) => pid.includes(hid));
    };

    // Assign opaque sequential xrefs to hidden persons (and any relative whose ID embeds one)
    // so IDs containing names or years never leak.
    const xrefByPerson = new Map<string, string>();
    const usedXrefs = new Set<string>();
    for (const p of persons) {
      if (needsOpaqueXref(p)) continue;
      const pid = String(p.id);
      xrefByPerson.set(pid, pid);
      usedXrefs.add(pid);
    }
    let hiddenSeq = 1;
    for (const p of persons) {
      if (!needsOpaqueXref(p)) continue;
      while (usedXrefs.has(`I${hiddenSeq}`)) hiddenSeq += 1;
      const xref = `I${hiddenSeq}`;
      hiddenSeq += 1;
      usedXrefs.add(xref);
      xrefByPerson.set(String(p.id), xref);
    }

    for (const p of persons) {
      const pid = String(p.id);
      const xref = xrefByPerson.get(pid) ?? pid;
      const hidden = isHidden(p);
      lines.push(`0 @${xref}@ INDI`);
      if (hidden) {
        lines.push(`1 NAME ${livingLabel}`);
      } else {
        const given = String(p.given_name || '').trim(), surname = String(p.surname || '').trim();
        const name = given || surname ? `${given} /${surname}/`.trim() : String(p.full_name || '').trim();
        if (name) lines.push(`1 NAME ${name.replace(/[\r\n]+/g, ' ')}`);
        if (p.sex === 'M' || p.sex === 'F') lines.push(`1 SEX ${p.sex}`);
        const personEvents = vitals.get(pid) ?? [];
        for (const event of personEvents) {
          lines.push(`1 ${gedcomVitalTags[event.kind]}`);
          const date = gedcomVitalDate(event);
          if (date) lines.push(`2 DATE ${date}`);
          if (event.place) lines.push(`2 PLAC ${event.place.replace(/[\r\n]+/g, ' ')}`);
        }
        if (p.familysearch_id) {
          lines.push(`1 _FSFTID ${p.familysearch_id}`);
        }
      }
      const famc = childToFam.get(pid);
      if (famc) lines.push(`1 FAMC @${famc}@`);
      for (const fams of spouseToFams.get(pid) ?? []) {
        lines.push(`1 FAMS @${fams}@`);
      }
    }

    for (const fam of families.values()) {
      lines.push(`0 @${fam.id}@ FAM`);
      if (fam.husb) lines.push(`1 HUSB @${xrefByPerson.get(fam.husb) ?? fam.husb}@`);
      if (fam.wife) lines.push(`1 WIFE @${xrefByPerson.get(fam.wife) ?? fam.wife}@`);
      for (const ch of fam.children) lines.push(`1 CHIL @${xrefByPerson.get(ch) ?? ch}@`);
    }

    lines.push('0 TRLR');
    return lines.join('\n') + '\n';
  }, dbPath);
}

type Parents = { f?: string; m?: string };
const families = new WeakMap<DatabaseSync, Map<string, Parents>>();

function familyRoutes(db: DatabaseSync, dbPath?: string) {
  const cached = families.get(db);
  if (cached) return cached;
  const slugById = new Map<string, { slug: string; sex: string }>();
  const pRows = db.prepare(`
    SELECT p.id, COALESCE(p.slug, p.id) AS slug, p.sex
    FROM persons p
    JOIN person_computed pc ON pc.person_id = p.id
    WHERE pc.in_main_component = 1
  `).all() as Array<{ id: string; slug: string; sex: string }>;
  for (const p of pRows) slugById.set(String(p.id), { slug: String(p.slug), sex: String(p.sex || 'U') });

  const seen = new Map<string, Parents>();
  let address: ReturnType<typeof familyAddress> | undefined;
  function add(pair: Parents, child?: string) {
    const parents = [pair.f, pair.m].filter((id): id is string => !!id);
    if (parents.some(isRestrictedId)) {
      // With no visible parent, only a visible child gives the family a page.
      if (parents.every(isRestrictedId) && (!child || isRestrictedId(child))) return;
      address ??= familyAddress(db, dbPath || resolveDbPath());
      seen.set(address(parents), pair);
    } else {
      const slugs = parents.map(id => slugById.get(id)!.slug);
      seen.set(slugs.length === 2 ? slugs.join('-a-') : slugs[0] + '-rodina', pair);
    }
  }

  const couples = db.prepare(`
    SELECT from_person_id AS a, to_person_id AS b
    FROM relationships
    WHERE kind = 'couple' AND status = 'accepted'
  `).all() as Array<{ a: string; b: string }>;
  for (const c of couples) {
    const pa = slugById.get(String(c.a));
    const pb = slugById.get(String(c.b));
    if (!pa || !pb) continue;
    // A hidden partner has no sex in this copy. Place the visible partner by their own sex.
    const swap = isRestrictedId(c.a) ? pb.sex === 'M' : pa.sex === 'F' && pb.sex !== 'F';
    add(swap ? { f: c.b, m: c.a } : { f: c.a, m: c.b });
  }

  const parentGroups = new Map<string, Parents>();
  const pcRows = db.prepare(`
    SELECT from_person_id AS parent_id, to_person_id AS child_id, role
    FROM relationships
    WHERE kind = 'parent_child' AND status = 'accepted'
  `).all() as Array<{ parent_id: string; child_id: string; role: string }>;
  for (const r of pcRows) {
    if (!slugById.has(String(r.parent_id)) || !slugById.has(String(r.child_id))) continue;
    const g = parentGroups.get(String(r.child_id)) ?? {};
    if (r.role === 'mother' || r.role === 'adoptive_mother') g.m = String(r.parent_id);
    else g.f = String(r.parent_id);
    parentGroups.set(String(r.child_id), g);
  }
  for (const [child, pair] of parentGroups) add(pair, child);
  // Each filtered connection holds a single immutable snapshot. Keep its aliases only for its lifetime.
  families.set(db, seen);
  return seen;
}

export function listStaticFamilyIds(dbPath?: string): string[] {
  return withDb(db => Array.from(familyRoutes(db, dbPath).keys()).sort(), dbPath);
}

export function listStaticBranchPaths(dbPath?: string): {
  lineages: string[];
  branches: Array<{ slug: string; branch: string }>;
  branchPersons: Array<{ slug: string; branch: string; person: string }>;
} {
  const cfg = getProjectConfig(dbPath);
  const lineages = (cfg.lineages ?? []).map((l) => String(l.slug)).filter(Boolean);
  const branchSet = new Map<string, { slug: string; branch: string }>();
  const personSet = new Map<string, { slug: string; branch: string; person: string }>();

  const rows = withDb(
    (db) => db.prepare('SELECT id, slug, line_slug, extra_json FROM branches').all() as Array<Record<string, any>>,
    dbPath,
  );
  for (const r of rows) {
    const lineSlug = String(r.line_slug || '');
    const branch = String(r.slug || '');
    if (!lineSlug || !branch) continue;
    branchSet.set(`${lineSlug}/${branch}`, { slug: lineSlug, branch });
    const extra = parseJson<Record<string, any>>(r.extra_json, {});
    const pmap = (extra.person_map ?? {}) as Record<string, string>;
    for (const person of Object.keys(pmap)) {
      if (!person) continue;
      personSet.set(`${lineSlug}/${branch}/${person}`, { slug: lineSlug, branch, person });
    }
  }
  // A page for every branch of the tree, and for the address it had before an entry named it.
  for (const b of withDb((db) => derivedBranches(db), dbPath)) {
    for (const branch of [b.slug, b.autoSlug]) {
      const key = `${b.line}/${branch}`;
      if (branch && !branchSet.has(key)) branchSet.set(key, { slug: b.line, branch });
    }
  }
  for (const key of Object.keys(cfg.branch_redirects?.branches ?? {})) {
    const parts = key.split('/').filter(Boolean);
    if (parts.length === 2 && !branchSet.has(key)) {
      branchSet.set(key, { slug: parts[0], branch: parts[1] });
    }
  }
  for (const fullPath of Object.keys(cfg.branch_redirects?.persons ?? {})) {
    const parts = fullPath.replace(/^\/+|\/+$/g, '').split('/');
    if (parts.length === 4 && parts[0] === 'rod') {
      const k = `${parts[1]}/${parts[2]}/${parts[3]}`;
      if (!personSet.has(k)) {
        personSet.set(k, { slug: parts[1], branch: parts[2], person: parts[3] });
      }
    }
  }
  return {
    lineages,
    branches: Array.from(branchSet.values()),
    branchPersons: Array.from(personSet.values()),
  };
}

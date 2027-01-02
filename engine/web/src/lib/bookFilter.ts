export interface BookLineage {
  slug: string;
  name?: string;
  side?: string;
  legacy_k?: number;
  color?: string;
  story?: string;
}

export interface BookProjectConfig {
  lineages?: BookLineage[];
  site?: {
    story?: {
      family?: number;
      rod?: number;
    };
  };
}

function isKekuleAncestorOf(ancestorK: number, descendantK: number): boolean {
  let k = descendantK;
  while (k > ancestorK) k = Math.floor(k / 2);
  return k === ancestorK;
}

/**
 * Return the configured lineage slug(s) that a direct ancestor with Kekule number `k` belongs to.
 * - For k >= 8 (great-grandparents and older), maps to the single lineage whose legacy_k is in 8..15.
 * - For 1 <= k <= 7 (root, parents, grandparents), maps to every configured lineage descending from k,
 *   so selecting a single lineage still includes the connecting root/parent/grandparent line.
 */
export function ancestorLineageSlugs(k: number, lineages: BookLineage[] = []): string[] {
  if (!Number.isInteger(k) || k < 1 || !lineages.length) return [];
  if (k >= 8) {
    let lk = k;
    while (lk >= 16) lk = Math.floor(lk / 2);
    const match = lineages.find((l) => Number(l.legacy_k) === lk);
    return match ? [match.slug] : [];
  }
  return lineages
    .filter((l) => Number.isInteger(Number(l.legacy_k)) && isKekuleAncestorOf(k, Number(l.legacy_k)))
    .map((l) => l.slug);
}

/**
 * Resolve which lineage slug a top-level story belongs to, or null if unrelated to configured lineages.
 */
export function lineageForStory(storySlug: string, cfg: BookProjectConfig): string | null {
  const lineages = cfg.lineages ?? [];
  if (!lineages.length) return null;
  if (storySlug === 'story' || storySlug === 'pribeh') {
    const rod = Number(cfg.site?.story?.family ?? cfg.site?.story?.rod ?? 8);
    const main = lineages.find((l) => Number(l.legacy_k) === rod);
    return main ? main.slug : null;
  }
  const direct = lineages.find((l) => l.slug === storySlug);
  if (direct) return direct.slug;
  const byUrl = lineages.find((l) => typeof l.story === 'string' && l.story.replace(/\/+$/, '').endsWith(`/${storySlug}`));
  return byUrl ? byUrl.slug : null;
}

/**
 * Whether an item tagged with `itemLineages` should be shown for the currently selected lineage slugs.
 */
export function isIncludedByFilter(
  itemLineages: string[],
  selectedSlugs: Set<string>,
  allLineageSlugs: string[],
): boolean {
  if (!allLineageSlugs.length) return true;
  if (selectedSlugs.size === 0) return false;
  if (!itemLineages.length) return selectedSlugs.size === allLineageSlugs.length;
  return itemLineages.some((s) => selectedSlugs.has(s));
}

/**
 * Parse `?lineages=slug1,slug2` (or `?family=...`) from a query string into a set of valid lineage slugs.
 * Defaults to all configured lineages when the query parameter is absent.
 */
export function parseLineageSelection(search: string, allLineageSlugs: string[]): Set<string> {
  const allowed = new Set(allLineageSlugs);
  const params = new URLSearchParams(search.startsWith('?') ? search.slice(1) : search);
  const raw = params.has('lineages') ? params.get('lineages') : params.get('family');
  if (raw === null) return new Set(allLineageSlugs);
  const out = new Set<string>();
  for (const part of raw.split(',')) {
    const slug = part.trim();
    if (slug && allowed.has(slug)) out.add(slug);
  }
  return out;
}

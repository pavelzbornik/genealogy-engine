import { getDictionary } from '../../i18n/index.ts';
import { isRestrictedId } from '../restricted.ts';
import type { ProjectConfig } from './project.ts';

export function foldAscii(text: string): string {
  return (text || '').normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
}

export function placeSlug(id: string, extra?: Record<string, any> | null): string {
  if (extra?.slug) return String(extra.slug);
  return id.replace(/^pl_/, '');
}

export function addressSlug(id: string, extra?: Record<string, any> | null): string {
  if (extra?.slug) return String(extra.slug);
  const tail = id.replace(/^addr_/, '');
  const idx = tail.lastIndexOf('_');
  return idx > 0 ? `${tail.slice(0, idx)}-${tail.slice(idx + 1)}` : tail;
}

export function personUrl(p: { id: string; slug: string | null; is_direct_ancestor?: number | boolean }, cfg: ProjectConfig): string | undefined {
  if (isRestrictedId(p.id)) return undefined; // Astro leaves out an attribute without a value, so no link is made
  const anc = cfg.url_policy?.ancestor_prefix || '/osoba/';
  const rel = cfg.url_policy?.relative_prefix || '/pribuzny/';
  const token = p.slug || p.id;
  return p.is_direct_ancestor ? `${anc}${token}/` : `${rel}${token}/`;
}

export function organizationPrefix(cfg: ProjectConfig): string {
  if (cfg.url_policy?.organization_prefix) return cfg.url_policy.organization_prefix;
  const loc = String(cfg.locale || 'cs').toLowerCase().slice(0, 2);
  if (loc === 'fr') return '/organisation/';
  if (loc === 'en') return '/organization/';
  return '/organizace/';
}

export function organizationSlug(id: string, slug?: string | null): string {
  if (slug && String(slug).trim()) return String(slug).trim();
  return id.replace(/^org_/, '');
}

export function organizationUrl(id: string, slug: string | null | undefined, cfg: ProjectConfig): string {
  return `${organizationPrefix(cfg)}${organizationSlug(id, slug)}/`;
}

export function isBarePortalHomeUrl(rawUrl: unknown): boolean {
  const s = String(rawUrl || '').trim();
  if (!s) return true;
  try {
    const u = new URL(s);
    if (u.protocol !== 'http:' && u.protocol !== 'https:') return true;
    const strippedPath = u.pathname.replace(/\/+$/, '');
    return strippedPath === '' && !u.search && !u.hash;
  } catch {
    return true;
  }
}

export function sanitizeRecordUrl(rawUrl: unknown): string {
  const s = String(rawUrl || '').trim();
  if (!s || isBarePortalHomeUrl(s)) return '';
  return s;
}

export function recordUrlKind(rawUrl: unknown): 'none' | 'direct' | 'national_list' {
  const clean = sanitizeRecordUrl(rawUrl);
  if (!clean) return 'none';
  try {
    const u = new URL(clean);
    const host = u.hostname.toLowerCase();
    const pathLow = u.pathname.toLowerCase();
    if (
      (host === 'www.data.gouv.fr' || host === 'data.gouv.fr' || host === 'static.data.gouv.fr')
      && pathLow.includes('fichier-des-personnes-decedees')
    ) {
      return 'national_list';
    }
  } catch {
    return 'none';
  }
  return 'direct';
}

export function formatYearRange(fromY: number | null, toY: number | null): string {
  if (fromY != null && toY != null) return fromY === toY ? String(fromY) : `${fromY}–${toY}`;
  if (fromY != null) return `${fromY}–`;
  if (toY != null) return `–${toY}`;
  return '';
}

export function formatPersonOrgYears(
  minYear: number | null,
  maxYear: number | null,
  openEnded: boolean,
  locale: string,
): string {
  if (minYear == null) return '';
  if (openEnded) {
    const t = getDictionary(locale);
    return t.organization.sinceYear.replace('{year}', String(minYear));
  }
  return formatYearRange(minYear, maxYear ?? minYear);
}

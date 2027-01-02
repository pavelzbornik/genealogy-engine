import type { DatabaseSync } from 'node:sqlite';
import { normalizeSiteConfig, readHistoricalEvent } from '../vocab.js';

export interface ProjectConfig {
  schema_version: number;
  id: string;
  locale: string;
  name: string;
  root_person_id: string;
  adapters: string[];
  url_policy: {
    ancestor_prefix: string;
    relative_prefix: string;
    house_prefix: string;
    place_prefix: string;
    record_prefix: string;
    line_prefix: string;
    organization_prefix?: string;
  };
  living_policy?: {
    show_on_web?: boolean;
    gedcom_redact_living?: boolean;
    presumed_dead_after_years?: number;
    sensitive_organizations?: Partial<Record<'health' | 'religion' | 'union' | 'party', 'show' | 'hide'>>;
  };
  lineages?: Array<{
    slug: string;
    name: string;
    desc?: string;
    story?: string | null;
    side?: 'paternal' | 'maternal' | string;
    anchor_person_id?: string | null;
    legacy_k?: number;
    color?: string;
    forms?: string[];
    surname_line?: string[];
    mvcr_exclude?: { branches?: string[]; people?: string[] };
  }>;
  hypotheses?: Array<{
    line_k: number;
    title: string;
    text: string;
    items?: Array<[string, string]>;
    records?: string[];
  }>;
  historical_events?: Array<{
    title?: string;
    from?: number;
    to?: number;
    kind?: string;
    sentence?: string;
    families?: string[];
    nazev?: string;
    od?: number;
    do?: number;
    druh?: string;
    veta?: string;
    rody?: string[];
  }>;
  branch_redirects?: {
    branches?: Record<string, string>;
    persons?: Record<string, string>;
  };
  site?: {
    glossary?: Record<string, string>;
    url?: string;
    auth_mode?: string;
    contact?: { who?: string; name?: string; to_whom?: string; dative?: string; email?: string; kdo?: string; jmeno?: string };
    intro?: { heading?: string; paragraphs?: string[]; photo?: string; photo_caption?: string; nadpis?: string; odstavce?: string[]; foto?: string; foto_popis?: string };
    footer_note?: string;
    story?: { menu?: string; family?: number; button?: string; rod?: number; tlacitko?: string };
    curiosities_cards?: Array<{ heading?: string; nadpis?: string; text: string }>;
    features?: { organizations?: boolean; organizations_menu?: boolean };
  };
}

export function parseJson<T>(raw: unknown, fallback: T): T {
  if (typeof raw !== 'string' || !raw) return fallback;
  try {
    return JSON.parse(raw) as T;
  } catch {
    return fallback;
  }
}

export function getProjectConfigFromDb(db: DatabaseSync): ProjectConfig {
  const row = db.prepare("SELECT value FROM _meta WHERE key='project_json'").get() as { value?: string } | undefined;
  const raw = parseJson<Partial<ProjectConfig>>(row?.value, {});
  return {
    schema_version: raw.schema_version ?? 1,
    id: raw.id ?? 'family',
    locale: raw.locale ?? 'cs',
    name: raw.name ?? 'Genealogy',
    root_person_id: raw.root_person_id ?? 'I1',
    adapters: raw.adapters ?? ['cz'],
    url_policy: {
      ancestor_prefix: raw.url_policy?.ancestor_prefix ?? '/osoba/',
      relative_prefix: raw.url_policy?.relative_prefix ?? '/pribuzny/',
      house_prefix: raw.url_policy?.house_prefix ?? '/dum/',
      place_prefix: raw.url_policy?.place_prefix ?? '/obec/',
      record_prefix: raw.url_policy?.record_prefix ?? '/zdroj/',
      line_prefix: raw.url_policy?.line_prefix ?? '/rod/',
      organization_prefix: raw.url_policy?.organization_prefix,
    },
    living_policy: raw.living_policy ?? { show_on_web: false, presumed_dead_after_years: 100 },
    lineages: raw.lineages ?? [],
    hypotheses: raw.hypotheses ?? [],
    historical_events: (raw.historical_events ?? []).map((e) => readHistoricalEvent(e)),
    branch_redirects: raw.branch_redirects ?? { branches: {}, persons: {} },
    site: normalizeSiteConfig(raw.site ?? {}),
  };
}

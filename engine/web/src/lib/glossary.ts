import catalog from '../../../ontology/glossary.json' with { type: 'json' };
import type { ProjectConfig } from './db.ts';

/** Public, plain-text definitions shared with the book reader's guide. */
export function glossaryFor(project: Pick<ProjectConfig, 'locale' | 'site'>): Record<string, string> {
  const language = project.locale.toLowerCase().split('-')[0];
  const locale = language === 'cs' || language === 'fr' ? language : 'en';
  const definitions = Object.values(catalog).map(entry => entry[locale]);
  return { ...Object.fromEntries(definitions), ...project.site?.glossary };
}

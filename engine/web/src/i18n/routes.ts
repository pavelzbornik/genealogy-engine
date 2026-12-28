import type { Locale } from './types.ts';

export interface SiteRoutes {
  home: string;
  news: string;
  stories: string;
  highlights: string;
  overview: string;
  lineages: string;
  map: string;
  houses: string;
  places: string;
  organizations: string;
  organizationPrefix: string;
  fan: string;
  ancestors: string;
  familyTree: string;
  records: string;
  research: string;
  search: string;
  log: string;
  book: string;
  familyPrefix: string;
  familyTreeJson: string;
  logIndexJson: string;
  fanPosterSvg: string;
  fanPosterPng: string;
  gedcom: string;
  photoPrefix: string;
}

export const EN_ROUTES: SiteRoutes = {
  home: '/',
  news: '/news/',
  stories: '/stories/',
  highlights: '/highlights/',
  overview: '/overview/',
  lineages: '/lineages/',
  map: '/map/',
  houses: '/houses/',
  places: '/places/',
  organizations: '/organizations/',
  organizationPrefix: '/organization/',
  fan: '/fan/',
  ancestors: '/ancestors/',
  familyTree: '/family-tree/',
  records: '/records/',
  research: '/research/',
  search: '/search/',
  log: '/log/',
  book: '/book/',
  familyPrefix: '/family/',
  familyTreeJson: '/family-tree.json',
  logIndexJson: '/log-index.json',
  fanPosterSvg: '/fan-poster.svg',
  fanPosterPng: '/fan-poster.png',
  gedcom: '/tree.ged',
  photoPrefix: '/photo/',
};

export const CS_ROUTES: SiteRoutes = {
  home: '/',
  news: '/novinky/',
  stories: '/pribehy/',
  highlights: '/zajimavosti/',
  overview: '/prehled/',
  lineages: '/rody/',
  map: '/mapa/',
  houses: '/domy/',
  places: '/obce/',
  organizations: '/organizace/',
  organizationPrefix: '/organizace/',
  fan: '/vejir/',
  ancestors: '/predci/',
  familyTree: '/velka-rodina/',
  records: '/zapisy/',
  research: '/hledame/',
  search: '/hledat/',
  log: '/denik/',
  book: '/kniha/',
  familyPrefix: '/rodina/',
  familyTreeJson: '/velka-rodina.json',
  logIndexJson: '/denik-index.json',
  fanPosterSvg: '/plakat-vejir.svg',
  fanPosterPng: '/plakat-vejir.png',
  gedcom: '/rodokmen.ged',
  photoPrefix: '/foto/',
};

export const FR_ROUTES: SiteRoutes = {
  home: '/',
  news: '/actualites/',
  stories: '/recits/',
  highlights: '/curiosites/',
  overview: '/apercu/',
  lineages: '/lignees/',
  map: '/carte/',
  houses: '/maisons/',
  places: '/communes/',
  organizations: '/organisations/',
  organizationPrefix: '/organisation/',
  fan: '/eventail/',
  ancestors: '/ancetres/',
  familyTree: '/grande-famille/',
  records: '/actes/',
  research: '/recherches/',
  search: '/rechercher/',
  log: '/journal/',
  book: '/livre/',
  familyPrefix: '/famille/',
  familyTreeJson: '/grande-famille.json',
  logIndexJson: '/journal-index.json',
  fanPosterSvg: '/poster-eventail.svg',
  fanPosterPng: '/poster-eventail.png',
  gedcom: '/arbre.ged',
  photoPrefix: '/photo/',
};

const ROUTES_BY_LOCALE: Record<Locale, SiteRoutes> = {
  cs: CS_ROUTES,
  fr: FR_ROUTES,
  en: EN_ROUTES,
};

export function getRoutes(locale?: string): SiteRoutes {
  const key = (locale || 'cs').toLowerCase().slice(0, 2) as Locale;
  return ROUTES_BY_LOCALE[key] ?? EN_ROUTES;
}

/**
 * Exact-path rewrites (with or without trailing slash) from localized cs/fr routes
 * to canonical English Astro page routes.
 */
export const EXACT_ROUTE_REWRITES: Array<[string, string]> = [
  // Czech section pages & endpoints
  ['/novinky', '/news/'],
  ['/zajimavosti', '/highlights/'],
  ['/prehled', '/overview/'],
  ['/rody', '/lineages/'],
  ['/mapa', '/map/'],
  ['/domy', '/houses/'],
  ['/obce', '/places/'],
  ['/organizace', '/organizations/'],
  ['/vejir', '/fan/'],
  ['/predci', '/ancestors/'],
  ['/velka-rodina', '/family-tree/'],
  ['/zapisy', '/records/'],
  ['/hledame', '/research/'],
  ['/hledat', '/search/'],
  ['/denik', '/log/'],
  ['/kniha', '/book/'],
  ['/velka-rodina.json', '/family-tree.json'],
  ['/denik-index.json', '/log-index.json'],
  ['/plakat-vejir.svg', '/fan-poster.svg'],
  ['/plakat-vejir.png', '/fan-poster.png'],
  ['/rodokmen.ged', '/tree.ged'],
  // French section pages & endpoints
  ['/actualites', '/news/'],
  ['/curiosites', '/highlights/'],
  ['/apercu', '/overview/'],
  ['/lignees', '/lineages/'],
  ['/carte', '/map/'],
  ['/maisons', '/houses/'],
  ['/communes', '/places/'],
  ['/organisations', '/organizations/'],
  ['/eventail', '/fan/'],
  ['/ancetres', '/ancestors/'],
  ['/grande-famille', '/family-tree/'],
  ['/actes', '/records/'],
  ['/recherches', '/research/'],
  ['/rechercher', '/search/'],
  ['/journal', '/log/'],
  ['/livre', '/book/'],
  ['/grande-famille.json', '/family-tree.json'],
  ['/journal-index.json', '/log-index.json'],
  ['/poster-eventail.svg', '/fan-poster.svg'],
  ['/poster-eventail.png', '/fan-poster.png'],
  ['/arbre.ged', '/tree.ged'],
];

/**
 * Prefix rewrites from localized cs/fr entity & story paths to canonical English Astro routes.
 */
export const PREFIX_ROUTE_REWRITES: Array<[string, string]> = [
  // Czech prefixes
  ['/osoba/', '/person/'],
  ['/pribuzny/', '/relative/'],
  ['/dum/', '/house/'],
  ['/obec/', '/place/'],
  ['/organizace/', '/organization/'],
  ['/zdroj/', '/record/'],
  ['/foto/', '/photo/'],
  ['/rod/', '/lineage/'],
  ['/rodina/', '/family/'],
  ['/pribehy/', '/stories/'],
  // French prefixes
  ['/personne/', '/person/'],
  ['/parent/', '/relative/'],
  ['/maison/', '/house/'],
  ['/commune/', '/place/'],
  ['/organisation/', '/organization/'],
  ['/acte/', '/record/'],
  ['/lignee/', '/lineage/'],
  ['/famille/', '/family/'],
  ['/recits/', '/stories/'],
];

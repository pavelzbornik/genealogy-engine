export type Locale = 'cs' | 'fr' | 'en';

export interface Dictionary {
  locale: Locale;
  nav: {
    home: string;
    overview: string;
    lines: string;
    houses: string;
    places: string;
    records: string;
    research: string;
    search: string;
    menu: string;
  };
  footer: {
    privateNote: string;
    downloadGedcom: string;
  };
  status: Record<string, string>;
  eventKinds: Record<string, string>;
  roles: Record<string, string>;
  person: {
    directAncestor: string;
    relative: string;
    living: string;
    pedigreeCollapse: string;
    factsHeading: string;
    timelineHeading: string;
    housesHeading: string;
    familyHeading: string;
    parentsHeading: string;
    father: string;
    mother: string;
    partnersHeading: string;
    childrenHeading: string;
    siblingsHeading: string;
    unknown: string;
    recordsHeading: string;
    researchHeading: string;
    conflictsHeading: string;
    supersededNote: string;
    disputedBadge: string;
    inferredWindow: string;
    unverifiedBanner: string;
    familySearchLink: string;
    proofHeading: string;
    noEvents: string;
  };
  address: {
    headingAll: string;
    timelineHeading: string;
    residentsHeading: string;
    historyHeading: string;
    locationHeading: string;
    otherHousesInPlace: string;
    recordsCount: string;
  };
  place: {
    headingAll: string;
    jurisdictionsHeading: string;
    housesHeading: string;
    eventsHeading: string;
    mapsHeading: string;
  };
  record: {
    headingAll: string;
    volume: string;
    scan: string;
    date: string;
    archiveLink: string;
    summaryHeading: string;
    eventsHeading: string;
    participantsHeading: string;
    transcriptionOrig: string;
    transcriptionTrans: string;
    legacyBackfillBadge: string;
    completeBadge: string;
  };
  search: {
    title: string;
    placeholder: string;
    button: string;
    allTypes: string;
    noResults: string;
    resultsCount: string;
    types: Record<string, string>;
  };
  home: {
    statsPersons: string;
    statsMainFamily: string;
    statsAncestors: string;
    statsRecords: string;
    statsEvents: string;
    statsAddresses: string;
    statsPlaces: string;
    statsInferred: string;
    lineagesHeading: string;
    reasonerHeading: string;
    reasonerHard: string;
    reasonerSoft: string;
    recentRecordsHeading: string;
  };
  news: {
    title: string;
    lead: string;
    filterClose: string;
    filterCloseHint: string;
    filterBroad: string;
    filterBroadHint: string;
    filterGeneral: string;
    filterAll: string;
    searchPlaceholder: string;
    allDates: string;
    showing: string;
    of: string;
    itemsLabel: string;
    showMore: string;
    showAll: string;
    reset: string;
    noMatches: string;
    empty: string;
    badgeClose: string;
    badgeBroad: string;
    badgeGeneral: string;
  };
}

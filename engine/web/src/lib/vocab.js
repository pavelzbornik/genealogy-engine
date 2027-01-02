// Dual-read vocabulary helpers mapping English data-contract keys/values to canonical internal forms.

const RESEARCH_STATUS_TO_CS = {
  open: 'otevreno',
  otevreno: 'otevreno',
  otevrene: 'otevreno',
  to_verify: 'k_provereni',
  k_provereni: 'k_provereni',
  in_progress: 'probiha',
  probiha: 'probiha',
  waiting: 'cekame',
  cekame: 'cekame',
  closed: 'uzavreno',
  uzavreno: 'uzavreno',
  exhausted: 'vycerpano',
  vycerpano: 'vycerpano',
};

const RESEARCH_REASON_TO_CS = {
  resolved: 'vyreseno',
  vyreseno: 'vyreseno',
  ruled_out: 'vyloucena',
  vyloucena: 'vyloucena',
  exhausted: 'vycerpano',
  vycerpano: 'vycerpano',
  deferred: 'odlozeno',
  odlozeno: 'odlozeno',
};

const SOURCE_KIND_TO_CS = {
  archive: 'archiv',
  archiv: 'archiv',
  register: 'matrika',
  matrika: 'matrika',
  foreign: 'zahranicni',
  zahranicni: 'zahranicni',
  researcher: 'badatel',
  badatel: 'badatel',
  other: 'ostatni',
  ostatni: 'ostatni',
};

const ADDRESS_PRECISION_TO_CS = {
  municipality: 'obec',
  obec: 'obec',
  address: 'adresa',
  adresa: 'adresa',
  approximate: 'priblizne',
  priblizne: 'priblizne',
  exact: 'presne',
  presne: 'presne',
  cadastre: 'katastr',
  katastr: 'katastr',
  ruian: 'ruian',
};

export function normalizeResearchStatus(value) {
  const key = String(value ?? '');
  return RESEARCH_STATUS_TO_CS[key] ?? key;
}

export function normalizeResearchFilterStatus(value) {
  const key = String(value ?? '');
  if (key === 'all' || key === 'vse') return 'vse';
  if (key === 'open' || key === 'otevreno' || key === 'otevrene') return 'otevrene';
  return normalizeResearchStatus(key);
}

export function isClosedResearchStatus(value) {
  return normalizeResearchStatus(value) === 'uzavreno';
}

export function normalizeResearchReason(value) {
  if (value == null) return value;
  const key = String(value);
  return RESEARCH_REASON_TO_CS[key] ?? key;
}

export function normalizeSourceKind(value) {
  const key = String(value ?? '');
  if (!key) return 'ostatni';
  return SOURCE_KIND_TO_CS[key] ?? key;
}

export function normalizeAddressPrecision(value) {
  const key = String(value ?? '');
  if (!key) return 'obec';
  return ADDRESS_PRECISION_TO_CS[key] ?? key;
}

export function isVillageOnlyPrecision(value) {
  return normalizeAddressPrecision(value) === 'obec';
}

export function isApproximatePrecision(value) {
  const p = normalizeAddressPrecision(value);
  return p === 'priblizne' || p === 'adresa';
}

export function isVerifiedPrecision(value) {
  const p = normalizeAddressPrecision(value);
  return p === 'katastr' || p === 'ruian' || p === 'presne';
}

export function readHistoricalEvent(raw) {
  const title = raw?.title ?? raw?.nazev ?? '';
  const from = raw?.from ?? raw?.od;
  const to = raw?.to ?? raw?.do;
  const kind = raw?.kind ?? raw?.druh ?? '';
  const sentence = raw?.sentence ?? raw?.veta;
  const families = raw?.families ?? raw?.rody;
  return {
    title,
    from,
    to,
    kind,
    ...(sentence !== undefined ? { sentence } : {}),
    ...(families !== undefined ? { families } : {}),
    nazev: title,
    od: from,
    do: to,
    druh: kind,
    ...(sentence !== undefined ? { veta: sentence } : {}),
    ...(families !== undefined ? { rody: families } : {}),
  };
}

export function isStateHistoricalEvent(ev) {
  const kind = ev?.kind ?? ev?.druh;
  return kind === 'stat' || kind === 'state';
}

function asText(value) {
  if (typeof value === 'string') return value;
  if (typeof value === 'number' && Number.isFinite(value)) return String(value);
  return undefined;
}

function pickText(enVal, csVal) {
  const en = asText(enVal);
  const cs = asText(csVal);
  if (en) return en;
  if (cs) return cs;
  if (en !== undefined) return en;
  if (cs !== undefined) return cs;
  return undefined;
}

export function readMapItem(m) {
  const out = { ...m };
  const caption = pickText(m?.caption, m?.popis);
  const house = pickText(m?.house, m?.dum);
  if (caption !== undefined) {
    out.caption = caption;
    out.popis = caption;
  } else {
    delete out.caption;
    delete out.popis;
  }
  if (house !== undefined) {
    out.house = house;
    out.dum = house;
  } else {
    delete out.house;
    delete out.dum;
  }
  return out;
}

export function readPictureItem(pic) {
  const out = { ...pic };
  const caption = pickText(pic?.caption, pic?.popis);
  if (caption !== undefined) {
    out.caption = caption;
    out.popis = caption;
  } else {
    delete out.caption;
    delete out.popis;
  }
  return out;
}

export function readPublicStepDate(step) {
  if (typeof step?.date === 'string') return step.date;
  if (typeof step?.datum === 'string') return step.datum;
  return '';
}

export function readBranchExtra(ex) {
  const obj = ex && typeof ex === 'object' ? ex : {};
  return {
    place: obj.place || obj.misto || null,
    region: obj.region || obj.kraj || null,
    relation: String(obj.relation || obj.souvislost || ''),
  };
}

export function normalizeSiteConfig(site) {
  if (!site || typeof site !== 'object') return {};
  const out = { ...site };
  if (site.intro && typeof site.intro === 'object') {
    const heading = site.intro.heading ?? site.intro.nadpis;
    const paragraphs = site.intro.paragraphs ?? site.intro.odstavce;
    const photo = site.intro.photo ?? site.intro.foto;
    const photo_caption = site.intro.photo_caption ?? site.intro.foto_popis;
    out.intro = {
      ...site.intro,
      ...(heading !== undefined ? { heading, nadpis: heading } : {}),
      ...(paragraphs !== undefined ? { paragraphs, odstavce: paragraphs } : {}),
      ...(photo !== undefined ? { photo, foto: photo } : {}),
      ...(photo_caption !== undefined ? { photo_caption, foto_popis: photo_caption } : {}),
    };
  }
  if (site.contact && typeof site.contact === 'object') {
    const who = site.contact.who ?? site.contact.kdo;
    const name = site.contact.name ?? site.contact.jmeno;
    out.contact = {
      ...site.contact,
      ...(who !== undefined ? { who, kdo: who } : {}),
      ...(name !== undefined ? { name, jmeno: name } : {}),
    };
  }
  if (site.story && typeof site.story === 'object') {
    const family = site.story.family ?? site.story.rod;
    const button = site.story.button ?? site.story.tlacitko;
    out.story = {
      ...site.story,
      ...(family !== undefined ? { family, rod: family } : {}),
      ...(button !== undefined ? { button, tlacitko: button } : {}),
    };
  }
  if (Array.isArray(site.curiosities_cards)) {
    out.curiosities_cards = site.curiosities_cards.map((card) => {
      if (!card || typeof card !== 'object') return card;
      const heading = card.heading ?? card.nadpis;
      return {
        ...card,
        ...(heading !== undefined ? { heading, nadpis: heading } : {}),
      };
    });
  }
  return out;
}

import type { DatabaseSync } from 'node:sqlite';
import { parseJson } from './project.ts';
import { foldAscii } from './shared.ts';

const REGISTER_RECORD_KINDS = new Set([
  'birth',
  'baptism',
  'banns',
  'marriage',
  'death',
  'burial',
  'legitimation',
  'n',
  'o',
  'z',
]);

const NON_REGISTER_VOLUME_KINDS = new Set([
  'database',
  'census',
  'military',
  'military_register',
  'cadastre',
  'succession',
  'fiscal',
  'family_document',
  'family_tree',
  'interview',
  'gravestone',
  'other',
  'index',
  'notarial',
  'external_tree',
  'newspaper',
  'press',
]);

const NON_REGISTER_PORTALS = new Set([
  'family',
  'gedcom',
  'matriky-index',
]);

// Certified certificates or extracts issued from a parish or civil register and stored among family papers.
const CERTIFIED_REGISTER_CERT_RE = /\b(?:rodn(?:y|eho)\s+(?:a\s+krestni(?:ho)?\s+)?listu?|krestni(?:ho)?\s+(?:a\s+rodn(?:y|eho)\s+)?listu?|oddaci(?:ho)?\s+listu?|umrtni(?:ho)?\s+listu?|matricni(?:ho)?\s+(?:vypis|doklad)\w*|vypis\w*\s+z\s+matriky|copie\s+(?:(?:conforme|integrale)\s+)?(?:de\s+l['’]|d['’])acte\s+de\s+(?:naissance|bapteme|mariage|deces|sepulture)|extrait\s+(?:(?:de\s+l['’]|d['’])acte\s+)?de\s+(?:naissance|bapteme|mariage|deces|sepulture)|certificat\s+de\s+(?:naissance|bapteme|mariage|deces|inhumation|sepulture)|(?:birth|baptism|baptismal|marriage|death|burial)\s+certificate|certified\s+copy\s+of\s+(?:birth|baptism|marriage|death|burial))\b/i;

export function isVitalRegisterRecord(rec: {
  recordKind?: string | null;
  volumeKind?: string | null;
  volumePortal?: string | null;
  recordTitle?: string | null;
}): boolean {
  const rk = String(rec.recordKind || '').trim().toLowerCase();
  const vk = String(rec.volumeKind || '').trim().toLowerCase();
  const vp = String(rec.volumePortal || '').trim().toLowerCase();
  if (REGISTER_RECORD_KINDS.has(rk) && !NON_REGISTER_VOLUME_KINDS.has(vk) && !NON_REGISTER_PORTALS.has(vp)) {
    return true;
  }
  const isFamilyDocSource = vk === 'family_document'
    || (vp === 'family' && vk === '')
    || (rk === 'family_document' && !NON_REGISTER_VOLUME_KINDS.has(vk));
  const isCertifiedFamilyDoc = isFamilyDocSource
    && (rk === 'family_document' || rk === 'other' || REGISTER_RECORD_KINDS.has(rk));
  if (isCertifiedFamilyDoc && CERTIFIED_REGISTER_CERT_RE.test(foldAscii(String(rec.recordTitle || '')))) {
    return true;
  }
  return false;
}

export function vitalRegisterDocIds(db: DatabaseSync, personIds: string[]): Set<string> {
  const clean = Array.from(new Set(personIds.filter(Boolean)));
  if (clean.length === 0) return new Set();
  const out = new Set<string>();
  const hasRelEvidence = Boolean(
    db.prepare("SELECT 1 FROM sqlite_master WHERE type='table' AND name='relationship_evidence'").get(),
  );
  const checkRows = (rows: Array<{
    person_id: string;
    record_kind?: string | null;
    record_title?: string | null;
    volume_portal?: string | null;
    volume_extra_json?: string | null;
  }>) => {
    for (const row of rows) {
      const pid = String(row.person_id);
      if (out.has(pid)) continue;
      const vExtra = parseJson<Record<string, any> | null>(row.volume_extra_json, null);
      const vKind = vExtra && typeof vExtra === 'object' ? String(vExtra.kind || '') : '';
      if (isVitalRegisterRecord({
        recordKind: row.record_kind,
        volumeKind: vKind,
        volumePortal: row.volume_portal,
        recordTitle: row.record_title,
      })) {
        out.add(pid);
      }
    }
  };
  const chunkSize = 400;
  for (let i = 0; i < clean.length; i += chunkSize) {
    const chunk = clean.slice(i, i + chunkSize);
    const ph = chunk.map(() => '?').join(',');
    const evRows = db.prepare(`
      SELECT DISTINCT ep.person_id, r.kind AS record_kind, r.title AS record_title,
                      v.portal AS volume_portal, v.extra_json AS volume_extra_json
      FROM event_participants ep
      JOIN events e ON e.id = ep.event_id
      JOIN event_evidence ee ON ee.event_id = e.id
      JOIN records r ON r.id = ee.record_id
      LEFT JOIN volumes v ON v.id = r.volume_id
      WHERE ep.person_id IN (${ph})
        AND e.status <> 'superseded'
        AND ee.confidence = 'doc'
    `).all(...chunk) as Array<{
      person_id: string;
      record_kind?: string | null;
      record_title?: string | null;
      volume_portal?: string | null;
      volume_extra_json?: string | null;
    }>;
    checkRows(evRows);

    if (hasRelEvidence) {
      const missing = chunk.filter((id) => !out.has(id));
      if (missing.length > 0) {
        const phM = missing.map(() => '?').join(',');
        const relRows = db.prepare(`
          SELECT DISTINCT rel.from_person_id AS person_id, r.kind AS record_kind, r.title AS record_title,
                          v.portal AS volume_portal, v.extra_json AS volume_extra_json
          FROM relationships rel
          JOIN relationship_evidence re ON re.relationship_id = rel.id
          JOIN records r ON r.id = re.record_id
          LEFT JOIN volumes v ON v.id = r.volume_id
          WHERE rel.status = 'accepted' AND re.confidence = 'doc' AND rel.from_person_id IN (${phM})
          UNION
          SELECT DISTINCT rel.to_person_id AS person_id, r.kind AS record_kind, r.title AS record_title,
                          v.portal AS volume_portal, v.extra_json AS volume_extra_json
          FROM relationships rel
          JOIN relationship_evidence re ON re.relationship_id = rel.id
          JOIN records r ON r.id = re.record_id
          LEFT JOIN volumes v ON v.id = r.volume_id
          WHERE rel.status = 'accepted' AND re.confidence = 'doc' AND rel.to_person_id IN (${phM})
        `).all(...missing, ...missing) as Array<{
          person_id: string;
          record_kind?: string | null;
          record_title?: string | null;
          volume_portal?: string | null;
          volume_extra_json?: string | null;
        }>;
        checkRows(relRows);
      }
    }
  }
  return out;
}

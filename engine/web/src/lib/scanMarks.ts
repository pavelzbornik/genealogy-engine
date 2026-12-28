/** The readings placed on a record's scan (`engine mark ...`), as the record page shows them. */
import type { DatabaseSync } from 'node:sqlite';

export interface MarkPerson { name: string; years: string; url: string | null }
export interface ScanMark { id: string; box: [number, number, number, number]; text: string; note: string; uncertain: boolean; person: MarkPerson | null }

/** `personOf` gives what may be shown of someone. A living person has a label and no link; the note goes with them,
 *  because it can say who is meant. */
export function scanMarks(json: unknown, personOf: (id: string) => MarkPerson & { living: boolean }): ScanMark[] {
  let stored: unknown;
  try { stored = JSON.parse(String(json || '[]')); } catch { return []; }
  if (!Array.isArray(stored)) return [];
  return stored.flatMap((m): ScanMark[] => {
    const box = m?.box;
    if (typeof m?.id !== 'string' || typeof m.text !== 'string' || !m.text.trim() || !Array.isArray(box) || box.length !== 4 || !box.every((v: unknown) => typeof v === 'number')) return [];
    const person = typeof m.person_id === 'string' ? personOf(m.person_id) : null;
    return [{ id: m.id, box: box as ScanMark['box'], text: m.text.trim(), note: person?.living ? '' : String(m.note ?? ''), uncertain: m.uncertain === true,
      person: person && { name: person.name, years: person.living ? '' : person.years, url: person.living ? null : person.url } }];
  });
}

// "…" stands for what nobody could read and "(?)" for an uncertain word. Both say something, so they count as words.
const words = (text: string): string[] => text.normalize('NFC').replaceAll('...', '…').toLocaleLowerCase().match(/[\p{L}\p{N}]+|…|\(\?\)/gu) ?? [];

/** Whether the readings hold everything the transcription says, so that printing both would say the same twice. */
export function marksCover(marks: ScanMark[], transcription: string): boolean {
  const left = new Map<string, number>();
  for (const word of marks.flatMap((m) => words(m.uncertain ? `${m.text} (?)` : m.text))) left.set(word, (left.get(word) ?? 0) + 1);
  return words(transcription).every((word) => { const n = left.get(word) ?? 0; left.set(word, n - 1); return n > 0; });
}

export function marksOfRecord(db: DatabaseSync, json: unknown, hiddenLabel: string, describe: (row: Record<string, any>) => MarkPerson & { living: boolean }): ScanMark[] {
  const find = db.prepare(`SELECT p.id, p.slug, p.full_name, pc.is_direct_ancestor, pc.is_living, pc.birth_year, pc.death_year, pc.birth_precision,
    pc.birth_year_end, pc.death_precision, pc.death_year_end FROM persons p LEFT JOIN person_computed pc ON pc.person_id = p.id WHERE p.id = ?`);
  // The site reads through views that leave hidden people out, so someone who isn't found is someone to hide.
  return scanMarks(json, (id) => { const row = find.get(id); return row ? describe(row) : { name: hiddenLabel, years: '', url: null, living: true }; });
}

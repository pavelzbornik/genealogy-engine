import type { DatabaseSync } from 'node:sqlite';

/** The pages a log entry's coverage items say were read: "Baptisms index: images 12-48; Burials: 3-9". */
export function pagesRead(coverageJson: unknown): string {
  let items: unknown;
  try {
    items = JSON.parse(String(coverageJson || '[]'));
  } catch {
    return '';
  }
  if (!Array.isArray(items)) return '';
  return items
    .filter((item) => item && typeof item.pages === 'string' && item.pages.trim())
    .map((item) => [item.collection || item.ref || item.repository, item.pages].filter(Boolean).join(': '))
    .join('; ');
}

/** Which entries the log page shows: none of the internal kinds, and those of the old log only while there is no other. */
export function shownLogEntries(db: DatabaseSync, publicKinds: string): string {
  const columns = new Set(db.prepare('SELECT name FROM pragma_table_info(?)').all('search_log').map((c) => String(c.name)));
  const conditions = columns.has('kind') ? [publicKinds] : [];
  if (columns.has('source_file')) {
    const current = ["source_file <> 'data/log/legacy.jsonl'", ...conditions];
    if (db.prepare(`SELECT 1 FROM search_log WHERE ${current.join(' AND ')} LIMIT 1`).get()) return current.join(' AND ');
  }
  return conditions[0] ?? '1';
}

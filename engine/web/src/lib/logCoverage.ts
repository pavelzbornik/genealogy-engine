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

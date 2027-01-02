function fold(value) {
  return String(value ?? '').normalize('NFD').replace(/\p{Diacritic}/gu, '').trim().toLowerCase();
}

function words(value) {
  return fold(value).match(/[\p{L}\p{N}]+/gu) ?? [];
}

export function prepareEntries(entries) {
  return entries.map((entry) => ({
    ...entry,
    personWords: [...new Set(words([...(entry.people || []), entry.title || '', entry.note || ''].join(' ')))],
    bookText: fold([entry.source || '', ...(entry.books || []), entry.note || ''].join(' ')),
  })).sort((a, b) => (b.date || '').localeCompare(a.date || ''));
}

export function filterEntries(entries, { person: name = '', line, book: title = '', from, to, outcome } = {}) {
  const person = words(name);
  const book = fold(title);
  return entries.filter((entry) =>
    (!line || (entry.families || []).includes(line)) &&
    (!outcome || entry.outcome === outcome) &&
    (!from || (entry.date && entry.date >= from)) &&
    (!to || (entry.date && entry.date <= to)) &&
    (!book || entry.bookText.includes(book)) &&
    person.every((word) => entry.personWords.some((candidate) => candidate.startsWith(word))),
  );
}

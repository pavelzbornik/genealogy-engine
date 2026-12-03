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

export function filterEntries(entries, { osoba = '', rod, kniha = '', od, do: end, vysledek } = {}) {
  const person = words(osoba);
  const book = fold(kniha);
  return entries.filter((entry) =>
    (!rod || (entry.families || []).includes(rod)) &&
    (!vysledek || entry.outcome === vysledek) &&
    (!od || (entry.date && entry.date >= od)) &&
    (!end || (entry.date && entry.date <= end)) &&
    (!book || entry.bookText.includes(book)) &&
    person.every((word) => entry.personWords.some((candidate) => candidate.startsWith(word))),
  );
}

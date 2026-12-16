// Match the SQLite search index in engine/core/db.py. Unicode decomposition
// alone leaves these letters unchanged.
export function foldSearchLetters(text) {
  return text.toLowerCase().replaceAll('ł', 'l').replaceAll('ø', 'o').replaceAll('ß', 'ss');
}

// Key Pagefind spellings by the same accent-free form as server queries.
export function spellingKey(word) {
  return foldSearchLetters(word.normalize('NFD').replace(/\p{Diacritic}/gu, ''));
}

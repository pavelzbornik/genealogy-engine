// Match the SQLite search index in engine/core/db.py. Unicode decomposition
// alone leaves these letters unchanged.
export function foldSearchLetters(text) {
  return text.toLowerCase().replaceAll('ł', 'l').replaceAll('ø', 'o').replaceAll('ß', 'ss');
}

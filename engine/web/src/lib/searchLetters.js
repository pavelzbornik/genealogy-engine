// Match the SQLite search index in engine/database/search.py. Unicode decomposition
// alone leaves these letters unchanged.
export function foldSearchLetters(text) {
  return text.toLowerCase().replaceAll('ł', 'l').replaceAll('ø', 'o').replaceAll('ß', 'ss');
}

// Key Pagefind spellings by the same accent-free form as server queries.
export function spellingKey(word) {
  return foldSearchLetters(word.normalize('NFD').replace(/\p{Diacritic}/gu, ''));
}

// Each Pagefind query variant must match its own spelling. Otherwise "so"
// could supply a higher-scoring excerpt than "Søren" on the same page.
export function searchWords(text, includeParts = false) {
  const tokens = text.normalize('NFD').replace(/\p{Diacritic}/gu, '').toLowerCase().split(/\s+/);
  const words = new Set();
  for (const token of tokens) {
    // Pagefind matches both JeanPierre and Pierre in Jean-Pierre.
    const parts = token.match(/[\p{L}\p{N}_]+/gu);
    if (!parts) continue;
    words.add(parts.join(''));
    if (includeParts && parts.length > 1) {
      for (const part of parts) words.add(part);
    }
  }
  return words;
}

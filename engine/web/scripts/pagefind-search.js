// The UI calls search() on this module. Delegate matching, ranking and excerpt
// generation to Pagefind, so the result always points into the original page.
import * as pagefind from './pagefind.js.native.js';
import { foldSearchLetters, spellingKey } from './searchLetters.js';
import { spellings } from './spellings.js';
export * from './pagefind.js.native.js';

// Limit the number of Pagefind requests for a long ambiguous query.
const limit = 16;

function alternatives(part) {
  const key = spellingKey(part);
  const known = spellings.get(key);
  if (known) return known.slice(0, limit);
  const words = new Set([part.toLowerCase(), foldSearchLetters(part)]);
  // Pagefind matches prefixes as the visitor types. One ß can span two input letters.
  if (/[lo]|s$|ss/.test(key)) {
    for (const [word, names] of spellings) {
      if (!word.startsWith(key)) continue;
      for (const name of names) {
        let prefix = '';
        for (const letter of name) {
          prefix += letter;
          if (spellingKey(prefix).length >= key.length) break;
        }
        words.add(prefix);
        if (words.size >= limit) return [...words];
      }
    }
  }
  return [...words];
}

export async function search(term, options) {
  if (!term) return pagefind.search(term, options);
  let variants = [''];
  for (const part of term.match(/[\p{L}\p{M}]+|[^\p{L}\p{M}]+/gu)) {
    const words = alternatives(part);
    variants = variants.flatMap(prefix => words.map(word => prefix + word)).slice(0, limit);
  }
  const terms = new Set(variants);
  const responses = await Promise.all([...terms].map(q => pagefind.search(q, options)));
  if (responses.length === 1) return responses[0];
  const unique = new Map();
  for (const { results } of responses) {
    for (const hit of results) {
      if (!unique.has(hit.id) || unique.get(hit.id).score < hit.score) unique.set(hit.id, hit);
    }
  }
  const results = [...unique.values()].sort((a, b) => b.score - a.score);
  return { ...responses[0], results, unfilteredResultCount: results.length };
}

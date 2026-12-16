// The UI calls search() on this module. Delegate matching, ranking and excerpt
// generation to Pagefind, so the result always points into the original page.
import * as pagefind from './pagefind.js.native.js';
import { foldSearchLetters, searchWords, spellingKey } from './searchLetters.js';
import { pages, initials } from './pages.js';
import { spellings } from './spellings.js';
export * from './pagefind.js.native.js';

// Limit the number of Pagefind requests for a long ambiguous query.
const limit = 16;

function alternatives(part) {
  const key = spellingKey(part);
  // The typed spelling may be the prefix of a longer ordinary word.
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

// Pagefind can shorten a query to an unrelated word or ignore a missing
// term. Require a real prefix for every word on the same public page.
async function matchingPages(prefix) {
  const initial = prefix.codePointAt(0);
  const matches = new Set();
  if (!initials.has(initial)) return matches;
  const { default: words } = await import(`./words-${initial}.js`);
  for (const [word, indices] of words) {
    if (word.startsWith(prefix)) {
      for (const index of indices) matches.add(pages[index]);
    }
  }
  return matches;
}

export async function search(term, options) {
  if (!term) return pagefind.search(term, options);
  let variants = [''];
  for (const part of term.match(/[\p{L}\p{M}]+|[^\p{L}\p{M}]+/gu)) {
    const words = alternatives(part);
    variants = variants.flatMap(prefix => words.map(word => prefix + word)).slice(0, limit);
  }
  const prefixes = new Map();
  const responses = await Promise.all([...new Set(variants)].map(async query => {
    const checks = [...searchWords(query)].map(prefix => {
      if (!prefixes.has(prefix)) prefixes.set(prefix, matchingPages(prefix));
      return prefixes.get(prefix);
    });
    const [response, matches] = await Promise.all([pagefind.search(query, options), Promise.all(checks)]);
    return { response, matches };
  }));
  const unique = new Map();
  for (const { response, matches } of responses) {
    for (const hit of response.results) {
      if (!matches.every(ids => ids.has(hit.id))) continue;
      if (!unique.has(hit.id) || unique.get(hit.id).score < hit.score) unique.set(hit.id, hit);
    }
  }
  const results = [...unique.values()];
  if (responses.length > 1) results.sort((a, b) => b.score - a.score);
  return { ...responses[0].response, results, unfilteredResultCount: results.length };
}

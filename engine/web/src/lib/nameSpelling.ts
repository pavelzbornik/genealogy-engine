/** Finding a name in a text however it is spelled: capitals, accents, spaces and line breaks don't matter.
 *  `fold_name` and `_Names` in core/restricted.py do the same for the search index. Both are tested on
 *  tests/fixtures/name_spellings.json. */

const LETTERS: Record<string, string> = { ł: 'l', ø: 'o', ß: 'ss', ς: 'σ' }; // no accent to take off, or lost in capitals

/** Small letters without accents, one space for any run of spaces and line breaks. */
export function foldName(text: string): string {
  return text.replaceAll('\u200b', ' ').normalize('NFKD').replace(/[\p{M}\p{Cf}]/gu, '').toLowerCase().replace(/[łøßς]/g, (c) => LETTERS[c])
    .replace(/[\s\x1c-\x1f\x85]+/g, ' ').trim();
}

/** Whether a text has one of the names, both folded, as whole words. A hyphen or underscore joins words, so "Moss-Vale" is
 *  not "Moss". It looks up each word among the first words of the names: one pattern of thousands of names is slow. */
export function nameFinder(names: Iterable<string>): (folded: string) => boolean {
  const byFirst = new Map<string, string[]>();
  const token = /[\p{L}\p{N}_-]+|[^\p{L}\p{N}_-]/gu;
  for (const name of names) {
    const first = name.match(token)?.[0];
    if (first) byFirst.set(first, [...(byFirst.get(first) ?? []), name]);
  }
  const joins = /^[\p{L}\p{N}_-]/u;
  return (folded) => {
    if (!byFirst.size) return false;
    let afterWord = false;
    for (const { 0: word, index } of folded.matchAll(token)) {
      if (!afterWord && byFirst.get(word)?.some((name) => folded.startsWith(name, index) && !joins.test(folded.slice(index + name.length, index + name.length + 2)))) return true;
      afterWord = joins.test(word);
    }
    return false;
  };
}

/** Every decoded text in a JSON value, its keys and numbers too. In the JSON text itself an escaped line break would join
 *  the next word. */
export function* textsIn(value: unknown): Generator<string> {
  if (typeof value === 'string' || typeof value === 'number') yield String(value);
  else if (Array.isArray(value)) for (const part of value) yield* textsIn(part);
  else if (value !== null && typeof value === 'object') for (const [key, part] of Object.entries(value)) { yield key; yield* textsIn(part); }
}

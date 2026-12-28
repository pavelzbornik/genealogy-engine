export function selectVolume<T extends { slug: string | null; edition: string }>(
  volumes: T[], slug: string, edition: string,
): T | undefined {
  const available = volumes.filter(v => v.slug === (slug || null));
  return available.find(v => v.edition === edition) ?? available.find(v => v.edition === 'general');
}

/** Keeps the choice about living people before the size: a poster that names them never stands in for one that does not. */
export function selectPoster<T extends { slug: string; edition: string; size: string }>(
  posters: T[], slug: string, edition: string, size: string,
): T | undefined {
  const line = posters.filter(p => p.slug === slug);
  const wanted = line.filter(p => p.edition === edition);
  const available = wanted.length ? wanted : line.filter(p => p.edition === 'general');
  return available.find(p => p.size === size) ?? available[0];
}

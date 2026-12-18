export function selectVolume<T extends { slug: string | null; edition: string }>(
  volumes: T[], slug: string, edition: string,
): T | undefined {
  const available = volumes.filter(v => v.slug === (slug || null));
  return available.find(v => v.edition === edition) ?? available.find(v => v.edition === 'general');
}

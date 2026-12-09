import type { Dictionary } from '../i18n/types.ts';

export interface ReadingBadge {
  label: string;
  cls: string;
  note: string;
}

export function isUncertainReading(r: {
  reading_confidence?: string | null;
  reading_review?: string | null;
}): boolean {
  const conf = String(r.reading_confidence || '');
  const rev = String(r.reading_review || '');
  return (
    rev === 'council' ||
    rev === 'needs_review' ||
    conf === 'uncertain' ||
    conf === 'illegible'
  );
}

export function readingBadge(
  r: {
    reading_confidence?: string | null;
    reading_review?: string | null;
    reading_note?: string | null;
  },
  t: Dictionary,
): ReadingBadge | null {
  const conf = String(r.reading_confidence || '');
  const rev = String(r.reading_review || '');
  const note = String(r.reading_note || '');
  if (rev === 'council') return { label: t.record.readingCouncilBadge, cls: 'st-hard', note };
  if (rev === 'needs_review') return { label: t.record.readingNeedsReviewBadge, cls: 'st-soft', note };
  if (conf === 'illegible') return { label: t.record.readingIllegibleBadge, cls: 'st-hard', note };
  if (conf === 'uncertain') return { label: t.record.readingUncertainBadge, cls: 'st-soft', note };
  return null;
}

/** The fan poster as an image: a finished file in the workspace, or a drawing that is kept for five minutes. */
import fs from 'node:fs';
import path from 'node:path';
import { withDb } from './db.ts';
import { restrictionState } from './restricted.ts';

let kept: { png: Buffer; at: number; state: string } | null = null;

export function finishedPoster(mediaRoot: string, draw: () => Buffer | null, dbPath?: string): Buffer | null {
  const state = withDb(restrictionState, dbPath);
  // Nobody can tell who is on a finished image, so it is not served while someone is marked.
  const files = state ? [] : ['plakat-vejir.png', path.join('web', 'public', 'plakat-vejir.png')].map((f) => path.join(mediaRoot, f));
  for (const file of files) if (fs.existsSync(file)) return fs.readFileSync(file);
  if (kept && kept.state === state && Date.now() - kept.at < 300_000) return kept.png;
  const png = draw();
  if (png) kept = { png, at: Date.now(), state };
  return png;
}

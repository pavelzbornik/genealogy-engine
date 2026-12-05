import type { APIRoute } from 'astro';
import fs from 'node:fs';
import path from 'node:path';
import { isPrivateRecordMedia, resolveMediaRoot } from '../../lib/db.ts';

export function getStaticPaths() {
  // Static assets are copied directly into dist-static/zdroje by build-static.mjs.
  return [];
}

export const GET: APIRoute = ({ params }) => {
  const rel = String(params.file || '').replace(/^\/+/, '');
  if (!rel || rel.includes('..') || rel.includes('\\')) {
    return new Response('Bad request', { status: 400 });
  }
  const full = path.join(resolveMediaRoot(), 'zdroje', rel);
  // A private family record's scan or photo is answered like a missing file.
  if (!fs.existsSync(full) || !fs.statSync(full).isFile() || isPrivateRecordMedia(rel)) {
    return new Response('Not found', { status: 404 });
  }
  const ext = path.extname(full).toLowerCase();
  const mime = ext === '.png' ? 'image/png' : ext === '.webp' ? 'image/webp' : 'image/jpeg';
  return new Response(fs.readFileSync(full), {
    headers: { 'Content-Type': mime, 'Cache-Control': 'private, max-age=3600' },
  });
};

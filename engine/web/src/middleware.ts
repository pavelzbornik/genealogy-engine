import { defineMiddleware } from 'astro:middleware';
import fs from 'node:fs';
import path from 'node:path';
import { isPrivateRecordMedia, mediaFile, resolveMediaRoot, type MediaKind } from './lib/db.ts';
import { EXACT_ROUTE_REWRITES, PREFIX_ROUTE_REWRITES } from './i18n/routes.ts';

function serveMedia(kind: MediaKind, relPath: string): Response {
  const clean = decodeURIComponent(relPath).replace(/^\/+/, '');
  if (!clean || clean.includes('..') || clean.includes('\\')) {
    return new Response('Bad request', { status: 400 });
  }
  const full = mediaFile(resolveMediaRoot(), kind, clean);
  // A private family record's scan or photo is answered like a missing file.
  if (!full || isPrivateRecordMedia(clean)) {
    return new Response('Not found', { status: 404 });
  }
  const ext = path.extname(full).toLowerCase();
  const mime = ext === '.png' ? 'image/png' : ext === '.webp' ? 'image/webp' : ext === '.svg' ? 'image/svg+xml' : 'image/jpeg';
  return new Response(fs.readFileSync(full), {
    headers: { 'Content-Type': mime, 'Cache-Control': 'private, max-age=3600' },
  });
}

const EXACT_MAP = new Map<string, string>(EXACT_ROUTE_REWRITES);

export const onRequest = defineMiddleware((context, next) => {
  const pathname = context.url.pathname;
  if (pathname.startsWith('/img/')) {
    return serveMedia('crops', pathname.slice('/img/'.length));
  }
  if (pathname.startsWith('/sources/')) {
    return serveMedia('sources', pathname.slice('/sources/'.length));
  }
  if (pathname.startsWith('/zdroje/')) {   // links from before the English folder names
    return serveMedia('sources', pathname.slice('/zdroje/'.length));
  }

  // Exact localized section/endpoint routes (with or without trailing slash)
  const trimmed = pathname.length > 1 && pathname.endsWith('/') ? pathname.slice(0, -1) : pathname;
  const exactTarget = EXACT_MAP.get(trimmed);
  if (exactTarget) {
    return context.rewrite(exactTarget + context.url.search);
  }
  if (trimmed === '/pribehy' || trimmed === '/recits') {
    return context.rewrite('/stories/' + context.url.search);
  }

  // Prefix localized entity/story routes
  for (const [alias, canonical] of PREFIX_ROUTE_REWRITES) {
    if (pathname.startsWith(alias)) {
      const target = canonical + pathname.slice(alias.length) + context.url.search;
      return context.rewrite(target);
    }
  }
  return next();
});

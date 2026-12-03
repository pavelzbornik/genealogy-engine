import { defineMiddleware } from 'astro:middleware';
import fs from 'node:fs';
import path from 'node:path';
import { resolveMediaRoot } from './lib/db.ts';

function serveMedia(dirName: 'vyrezy' | 'zdroje', relPath: string): Response {
  const clean = decodeURIComponent(relPath).replace(/^\/+/, '');
  if (!clean || clean.includes('..') || clean.includes('\\')) {
    return new Response('Bad request', { status: 400 });
  }
  const full = path.join(resolveMediaRoot(), dirName, clean);
  if (!fs.existsSync(full) || !fs.statSync(full).isFile()) {
    return new Response('Not found', { status: 404 });
  }
  const ext = path.extname(full).toLowerCase();
  const mime = ext === '.png' ? 'image/png' : ext === '.webp' ? 'image/webp' : ext === '.svg' ? 'image/svg+xml' : 'image/jpeg';
  return new Response(fs.readFileSync(full), {
    headers: { 'Content-Type': mime, 'Cache-Control': 'public, max-age=3600' },
  });
}

export const onRequest = defineMiddleware((context, next) => {
  const pathname = context.url.pathname;
  if (pathname.startsWith('/img/')) {
    return serveMedia('vyrezy', pathname.slice('/img/'.length));
  }
  if (pathname.startsWith('/zdroje/')) {
    return serveMedia('zdroje', pathname.slice('/zdroje/'.length));
  }
  return next();
});

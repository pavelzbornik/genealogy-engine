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

const ROUTE_ALIASES: Array<[string, string]> = [
  // French url_policy prefixes
  ['/personne/', '/osoba/'],
  ['/parent/', '/pribuzny/'],
  ['/maison/', '/dum/'],
  ['/commune/', '/obec/'],
  ['/acte/', '/zdroj/'],
  ['/lignee/', '/rod/'],
  // English url_policy prefixes
  ['/person/', '/osoba/'],
  ['/relative/', '/pribuzny/'],
  ['/house/', '/dum/'],
  ['/place/', '/obec/'],
  ['/record/', '/zdroj/'],
  ['/lineage/', '/rod/'],
];

export const onRequest = defineMiddleware((context, next) => {
  const pathname = context.url.pathname;
  if (pathname.startsWith('/img/')) {
    return serveMedia('vyrezy', pathname.slice('/img/'.length));
  }
  if (pathname.startsWith('/zdroje/')) {
    return serveMedia('zdroje', pathname.slice('/zdroje/'.length));
  }
  for (const [alias, canonical] of ROUTE_ALIASES) {
    if (pathname.startsWith(alias)) {
      const target = canonical + pathname.slice(alias.length) + context.url.search;
      return context.rewrite(target);
    }
  }
  return next();
});

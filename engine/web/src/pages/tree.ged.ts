import type { APIRoute } from 'astro';
import { getProjectConfig } from '../lib/db.ts';
import { exportGedcom551 } from '../lib/views.ts';
import { getRoutes } from '../i18n/routes.ts';

export const GET: APIRoute = () => {
  const cfg = getProjectConfig();
  const filename = getRoutes(cfg.locale).gedcom.replace(/^\//, '');
  const ged = exportGedcom551();
  return new Response(ged, {
    status: 200,
    headers: {
      'Content-Type': 'text/plain; charset=utf-8',
      'Content-Disposition': `attachment; filename="${filename}"`,
      'Cache-Control': 'no-cache',
    },
  });
};

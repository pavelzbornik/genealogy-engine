import type { APIRoute } from 'astro';
import { exportGedcom551 } from '../lib/views.ts';

export const GET: APIRoute = () => {
  const ged = exportGedcom551();
  return new Response(ged, {
    status: 200,
    headers: {
      'Content-Type': 'text/plain; charset=utf-8',
      'Content-Disposition': 'attachment; filename="rodokmen.ged"',
      'Cache-Control': 'no-cache',
    },
  });
};

import type { APIRoute } from 'astro';
import { getProjectConfig } from '../lib/db.ts';
import { renderFanChartSvg } from '../lib/fanChart.ts';
import { getRoutes } from '../i18n/routes.ts';

export const GET: APIRoute = () => {
  const cfg = getProjectConfig();
  const filename = getRoutes(cfg.locale).fanPosterSvg.replace(/^\//, '');
  const { svg } = renderFanChartSvg('poster');
  return new Response(svg, {
    status: 200,
    headers: {
      'Content-Type': 'image/svg+xml; charset=utf-8',
      'Content-Disposition': `inline; filename="${filename}"`,
      'Cache-Control': 'no-cache',
    },
  });
};

import type { APIRoute } from 'astro';
import { renderFanChartSvg } from '../lib/fanChart.ts';

export const GET: APIRoute = () => {
  const { svg } = renderFanChartSvg('poster');
  return new Response(svg, {
    status: 200,
    headers: {
      'Content-Type': 'image/svg+xml; charset=utf-8',
      'Content-Disposition': 'inline; filename="plakat-vejir.svg"',
      'Cache-Control': 'no-cache',
    },
  });
};

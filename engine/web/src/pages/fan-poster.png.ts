import type { APIRoute } from 'astro';
import { spawnSync } from 'node:child_process';
import { getProjectConfig, resolveMediaRoot } from '../lib/db.ts';
import { finishedPoster } from '../lib/fanPoster.ts';
import { renderFanChartSvg } from '../lib/fanChart.ts';
import { getRoutes } from '../i18n/routes.ts';

function renderPosterPng(): Buffer | null {
  return finishedPoster(resolveMediaRoot(), () => {
    const { svg } = renderFanChartSvg('poster');
    for (const [cmd, args] of [
      ['rsvg-convert', ['-w', '3508', '-f', 'png']],
      ['magick', ['-density', '150', 'svg:-', 'png:-']],
    ] as const) {
      const res = spawnSync(cmd, args, { input: Buffer.from(svg, 'utf-8'), maxBuffer: 50 * 1024 * 1024 });
      if (res.status === 0 && res.stdout && res.stdout.length > 100) return Buffer.from(res.stdout);
    }
    return null;
  });
}

export const GET: APIRoute = () => {
  const cfg = getProjectConfig();
  const filename = getRoutes(cfg.locale).fanPosterPng.replace(/^\//, '');
  const png = renderPosterPng();
  if (!png) {
    return new Response('PNG poster renderer unavailable', { status: 503 });
  }
  return new Response(new Uint8Array(png), {
    status: 200,
    headers: {
      'Content-Type': 'image/png',
      'Content-Disposition': `inline; filename="${filename}"`,
      'Cache-Control': 'public, max-age=300',
    },
  });
};

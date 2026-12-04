import type { APIRoute } from 'astro';
import { buildFullFamilyGraph } from '../lib/familyTreeGraph.ts';

export const GET: APIRoute = () => {
  const data = buildFullFamilyGraph();
  return new Response(JSON.stringify(data), {
    status: 200,
    headers: {
      'Content-Type': 'application/json; charset=utf-8',
      'Cache-Control': 'no-cache',
    },
  });
};

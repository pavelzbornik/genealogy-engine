import type { APIRoute } from 'astro';
import { asset } from '../../../lib/bookLibrary.ts';

// The static site must never copy the SSR library.
export function getStaticPaths() { return []; }

export const GET: APIRoute = ({ params }) => asset(`${params.set}/${params.file}`);

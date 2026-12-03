import type { APIRoute } from 'astro';
import { library } from '@lib/data';
import { claimJson } from '@lib/api';
import { cardView } from '@lib/view';
export const GET: APIRoute = ({ locals }) => {
  const lines: string[] = [];
  for (const card of library().cards) for (const c of cardView(card, locals.on).all) lines.push(JSON.stringify({ as_of: locals.on, ...claimJson(c) }));
  return new Response(lines.join('\n') + '\n', { headers: { 'Content-Type': 'application/x-ndjson; charset=utf-8', 'Access-Control-Allow-Origin': '*', 'Cache-Control': 'public, max-age=300' } });
};

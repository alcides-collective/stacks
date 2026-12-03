import type { APIRoute } from 'astro';
import { library } from '@lib/data';
export const GET: APIRoute = () => new Response(JSON.stringify({ ok: true, cards: library().cards.length, edition: library().generated }) + '\n',
  { headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' } });

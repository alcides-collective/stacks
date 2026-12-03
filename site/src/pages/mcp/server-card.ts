import type { APIRoute } from 'astro';
import { serverCard } from '@lib/mcp';
export const GET: APIRoute = () => new Response(JSON.stringify(serverCard(), null, 1) + '\n', { headers: {
  'Content-Type': 'application/mcp-server-card+json', 'Access-Control-Allow-Origin': '*', 'Cache-Control': 'public, max-age=3600' } });

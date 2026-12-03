// The MCP endpoint. POST only; the SDK handler speaks the protocol, this file guards the door.
import type { APIRoute } from 'astro';
import { mcp } from '@lib/mcp';
import { siteUrl } from '@lib/data';

const MAX_BODY = 64 * 1024;
const rpcError = (status: number, code: number, message: string, extra: Record<string, string> = {}) =>
  new Response(JSON.stringify({ jsonrpc: '2.0', error: { code, message } }) + '\n', { status, headers: { 'Content-Type': 'application/json', ...extra } });

function originAllowed(request: Request): boolean {
  // The specification requires servers to validate Origin. An agent sends none; a browser page must be ours or listed.
  const origin = request.headers.get('origin');
  if (!origin) return true;
  const allowed = (process.env.STACKS_MCP_ORIGINS || '').split(',').map((s) => s.trim()).filter(Boolean);
  if (allowed.includes('*')) return true;
  try {
    const host = new URL(origin).host;
    const own = [new URL(request.url).host, siteUrl() ? new URL(siteUrl()).host : ''];
    return own.includes(host) || allowed.includes(origin) || allowed.includes(host);
  } catch { return false; }
}

export const POST: APIRoute = async ({ request }) => {
  if (!originAllowed(request)) return rpcError(403, -32000, 'Origin not allowed');
  const length = Number(request.headers.get('content-length') || 0);
  if (length > MAX_BODY) return rpcError(413, -32000, 'Request too large');
  const body = await request.arrayBuffer();
  if (body.byteLength > MAX_BODY) return rpcError(413, -32000, 'Request too large');
  return mcp().fetch(new Request(request.url, { method: 'POST', headers: request.headers, body }));
};

const notAllowed: APIRoute = () => rpcError(405, -32000, 'Method not allowed. This endpoint accepts POST.', { Allow: 'POST' });
export const GET = notAllowed;
export const DELETE = notAllowed;
export const PUT = notAllowed;
export const PATCH = notAllowed;

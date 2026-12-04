import { defineMiddleware } from 'astro:middleware';
import { clientAddress, take, tooMany } from './lib/limit';
import { isDay, today } from './lib/state';

const PREVIEW = process.env.STACKS_PREVIEW === '1';
// The MCP Registry proves a domain namespace by a file at this address (its public key line, not a secret).
const REGISTRY_AUTH = (process.env.STACKS_REGISTRY_AUTH || '').trim();
const CSP = "default-src 'none'; style-src 'self'; style-src-attr 'unsafe-inline'; script-src 'self'; img-src 'self' data:; " +
  "font-src 'self'; connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'";

export const onRequest = defineMiddleware(async (ctx, next) => {
  const url = new URL(ctx.request.url);
  let address = 'local';
  try { address = clientAddress(ctx.request, ctx.clientAddress); } catch { /* prerender or no socket */ }
  const bucket = url.pathname === '/mcp' ? 'mcp' : url.pathname === '/search' ? 'search' : 'page';
  if (url.pathname !== '/healthz') {
    const wait = take(bucket, address);
    if (wait) return tooMany(wait);
  }
  if (url.pathname === '/.well-known/mcp-registry-auth' && REGISTRY_AUTH && ctx.request.method === 'GET')
    return new Response(REGISTRY_AUTH + '\n', { headers: { 'Content-Type': 'text/plain; charset=utf-8', 'Cache-Control': 'no-store' } });
  const asof = url.searchParams.get('asof');
  ctx.locals.asof = isDay(asof) ? asof : null;
  ctx.locals.on = ctx.locals.asof ?? today();
  ctx.locals.preview = PREVIEW;
  let res: Response;
  try {
    res = await next();
  } catch (e) {
    // never a stack trace or a path in public; the detail goes to the log
    console.error('error', ctx.request.method, url.pathname, e instanceof Error ? e.message : 'unknown');
    res = new Response('Something went wrong.\n', { status: 500, headers: { 'Content-Type': 'text/plain; charset=utf-8' } });
  }
  const h = res.headers;
  h.set('X-Content-Type-Options', 'nosniff');
  h.set('Referrer-Policy', 'no-referrer');
  if ((h.get('Content-Type') || '').includes('text/html')) {
    h.set('Content-Security-Policy', CSP);
    if (!h.has('Cache-Control')) h.set('Cache-Control', 'public, max-age=300');
  }
  if (PREVIEW) { h.set('X-Robots-Tag', 'noindex, nofollow'); h.set('Cache-Control', 'no-store'); }
  if (url.pathname !== '/healthz')
    console.log(`${ctx.request.method} ${url.pathname} ${res.status}`);  // method, path, status: no bodies, no addresses
  return res;
});

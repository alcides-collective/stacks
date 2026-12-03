// A request limit per client address, kept in memory. One process, so one counter; a second, wider limit can sit
// in the proxy in front. The MCP specification requires servers to rate limit tool calls.
const WINDOW = 60_000;
const buckets = new Map<string, { start: number; n: number }>();
export const LIMITS: Record<string, number> = {
  mcp: Number(process.env.STACKS_LIMIT_MCP || 60),
  search: Number(process.env.STACKS_LIMIT_SEARCH || 30),
  page: Number(process.env.STACKS_LIMIT_PAGE || 300),
};

export function clientAddress(request: Request, fallback: string): string {
  // Behind a proxy that sets X-Forwarded-For itself (STACKS_TRUST_PROXY=1), the last entry is the one it added.
  if (process.env.STACKS_TRUST_PROXY === '1') {
    const real = request.headers.get('x-real-ip');
    if (real) return real.trim();
    const xff = request.headers.get('x-forwarded-for');
    if (xff) return xff.split(',').pop()!.trim();
  }
  return fallback;
}

/** -> seconds to wait, or 0 when the request may pass. */
export function take(bucket: string, address: string, now = Date.now()): number {
  const key = `${bucket}:${address}`;
  const b = buckets.get(key);
  if (!b || now - b.start >= WINDOW) {
    buckets.set(key, { start: now, n: 1 });
    if (buckets.size > 20000) for (const [k, v] of buckets) if (now - v.start >= WINDOW) buckets.delete(k);
    return 0;
  }
  b.n++;
  return b.n > (LIMITS[bucket] ?? 60) ? Math.max(1, Math.ceil((b.start + WINDOW - now) / 1000)) : 0;
}

export const tooMany = (wait: number) => new Response(JSON.stringify({ error: 'rate_limited', retry_after_seconds: wait }) + '\n',
  { status: 429, headers: { 'Content-Type': 'application/json; charset=utf-8', 'Retry-After': String(wait) } });

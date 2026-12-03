import type { APIRoute } from 'astro';
import { library, siteUrl } from '@lib/data';
import { events } from '@lib/view';
export const GET: APIRoute = ({ locals }) => {
  const lib = library(), base = siteUrl();
  const items = events(locals.on, null, 200).map((e) => ({ id: `${base}/changes#${e.id}`, url: base + e.path, title: `${e.title}: ${e.text}`,
    content_text: `${e.text}${e.claims.length ? ` (${e.claims.join(', ')})` : ''}. ${base}/${e.card}`, date_published: `${e.date}T00:00:00Z`,
    _stacks: { card: e.card, kind: e.kind, claims: e.claims } }));
  return new Response(JSON.stringify({ version: 'https://jsonfeed.org/version/1.1', title: `${lib.site.title}: changes`, home_page_url: base,
    feed_url: `${base}/feed.json`, description: 'New cards and claims, renewals, moves to History, and claims past their valid-until date.',
    authors: lib.site.author ? [{ name: lib.site.author, ...(lib.site.author_url ? { url: lib.site.author_url } : {}) }] : undefined, items }, null, 1) + '\n',
    { headers: { 'Content-Type': 'application/feed+json; charset=utf-8', 'Access-Control-Allow-Origin': '*', 'Cache-Control': 'public, max-age=300' } });
};

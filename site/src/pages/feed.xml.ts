import type { APIRoute } from 'astro';
import { library, siteUrl } from '@lib/data';
import { events } from '@lib/view';
import { esc } from '@lib/md';
export const GET: APIRoute = ({ locals }) => {
  const lib = library(), base = siteUrl();
  const ev = events(locals.on, null, 200);
  const updated = `${ev[0]?.date || lib.generated}T00:00:00Z`;
  const entries = ev.map((e) => `  <entry>
    <id>${esc(`${base}/changes#${e.id}`)}</id>
    <title>${esc(`${e.title}: ${e.text}`)}</title>
    <link href="${esc(base + e.path)}"/>
    <updated>${e.date}T00:00:00Z</updated>
    <summary>${esc(`${e.text}${e.claims.length ? ` (${e.claims.join(', ')})` : ''}`)}</summary>
  </entry>`).join('\n');
  const xml = `<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <id>${esc(base)}/</id>
  <title>${esc(lib.site.title)}: changes</title>
  <subtitle>New cards and claims, renewals, moves to History, and claims past their valid-until date.</subtitle>
  <link href="${esc(base)}/feed.xml" rel="self"/>
  <link href="${esc(base)}/changes"/>
  <updated>${updated}</updated>${lib.site.author ? `\n  <author><name>${esc(String(lib.site.author))}</name></author>` : ''}
${entries}
</feed>
`;
  return new Response(xml, { headers: { 'Content-Type': 'application/atom+xml; charset=utf-8', 'Cache-Control': 'public, max-age=300' } });
};

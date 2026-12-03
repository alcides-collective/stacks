import type { APIRoute } from 'astro';
import { library, siteUrl } from '@lib/data';
export const GET: APIRoute = () => {
  const lib = library(), base = siteUrl();
  const urls = ['/', '/about', '/changes'];
  for (const c of lib.cards) { urls.push(`/${c.topic}`); for (const x of [...c.claims, ...c.history]) urls.push(`/${c.topic}/${x.id}`); }
  const xml = `<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n` +
    urls.map((u) => `<url><loc>${base}${u}</loc></url>`).join('\n') + '\n</urlset>\n';
  return new Response(xml, { headers: { 'Content-Type': 'application/xml; charset=utf-8', 'Cache-Control': 'public, max-age=3600' } });
};

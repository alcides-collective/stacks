import type { APIRoute } from 'astro';
import { siteUrl } from '@lib/data';
import { text } from '@lib/api';
export const GET: APIRoute = ({ locals }) =>
  text(locals.preview ? 'User-agent: *\nDisallow: /\n' : `User-agent: *\nAllow: /\nDisallow: /search\n\nSitemap: ${siteUrl()}/sitemap.xml\n`);

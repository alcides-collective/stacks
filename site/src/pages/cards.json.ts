import type { APIRoute } from 'astro';
import { library, siteUrl } from '@lib/data';
import { cardSummary, json, NOTE } from '@lib/api';
import { cardView } from '@lib/view';
export const GET: APIRoute = ({ locals }) => {
  const lib = library();
  return json({ title: lib.site.title, url: siteUrl(), as_of: locals.on, generated: lib.generated, note: NOTE,
    license: lib.site.cards_license || '', author: lib.site.author || '',
    downloads: { card: `${siteUrl()}/{topic}.json`, card_markdown: `${siteUrl()}/{topic}.md`, claim: `${siteUrl()}/{topic}/{id}.json`, all_claims: `${siteUrl()}/claims.ndjson` },
    cards: lib.cards.map((c) => cardSummary(cardView(c, locals.on))) });
};

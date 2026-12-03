import type { APIRoute } from 'astro';
import { library, siteUrl } from '@lib/data';
import { text, NOTE } from '@lib/api';
import { totals } from '@lib/view';
import { human } from '@lib/state';
export const GET: APIRoute = ({ locals }) => {
  const lib = library(), base = siteUrl(), t = totals(locals.on);
  const out = [`# ${lib.site.title}`, '',
    `> Research cards${lib.site.author ? ` by ${lib.site.author}` : ''}. Each card answers one question. Each claim on a card has a source link, a verbatim quote from that source, the date it was checked and a valid-until date.`, '',
    NOTE, '',
    `On ${human(locals.on)}: ${t.cards} cards, ${t.valid} claims valid, ${t.unchecked} not rechecked since their valid-until date, ${t.history} in History (replaced or withdrawn, never deleted).`, '',
    '## How to read', '',
    `- A claim's permanent address is ${base}/{card}/{cN}; in documents it is written [[card#cN]].`,
    `- Status "valid": checked, and the valid-until date has not passed. "unchecked": the date has passed and the source has not been read again. "history": replaced or withdrawn; the address still resolves and names the successor.`,
    `- Quotes are verbatim and in the language of the source. A paraphrase in English, marked as such, follows a quote in another language.`,
    `- Licence of the cards: ${lib.site.cards_license || 'see the about page'}${lib.site.author ? `, ${lib.site.author}` : ''}. The quotes belong to their sources.`, '',
    '## For agents', '',
    `- MCP server (Streamable HTTP, read-only, no key): ${base}/mcp . Tools: search, list_cards, get_card, get_claim, check_references.`,
    `- All cards as JSON: ${base}/cards.json`, `- All claims, one JSON object per line: ${base}/claims.ndjson`,
    `- One card: ${base}/{card}.json or ${base}/{card}.md ; one claim: ${base}/{card}/{cN}.json`,
    `- Changes: ${base}/feed.xml (Atom), ${base}/feed.json`, `- Add ?asof=YYYY-MM-DD to any address to recompute the states of today's edition for another day.`, '',
    '## Cards', '',
    ...lib.cards.map((c) => `- [${c.title}](${base}/${c.topic}.md): ${c.description}`), ''];
  return text(out.join('\n'));
};

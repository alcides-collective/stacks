// The public shape of a card and a claim as data. Downloads and the MCP server return the same objects.
import { library, siteUrl, type Card } from './data';
import { cardView, type CardView, type ClaimView } from './view';
import { plain } from './md';

export const NOTE = 'A claim says what its source said on the day it was checked. "valid_until" is the date by which it should be checked again, not a promise that it is true today.';

export function claimJson(c: ClaimView) {
  const base = siteUrl();
  const out: Record<string, unknown> = { ref: `${c.card}#${c.id}`, url: `${base}/${c.card}/${c.id}`, card: c.card, id: c.id, status: c.state };
  if (c.state === 'pending') return { ...out, note: 'The original of this claim changed; its translation is waiting.', checked: c.checked, valid_until: c.valid_until };
  Object.assign(out, { claim: c.claim, quote: c.quote });
  if (c.paraphrase) Object.assign(out, { quote_language: c.quote_language || '', paraphrase: c.paraphrase });
  if (c.source_url) out.source_url = c.source_url; else out.source = c.source_text || '';
  if (c.tier) out.tier = c.tier;
  if (c.author) out.author = c.author;
  Object.assign(out, { checked: c.checked, valid_until: c.valid_until });
  if (c.state === 'history') {
    const s = c.successor;
    out.history = { kind: c.kind, date: c.date, reason: c.reason || null,
      successor: !s ? null : typeof s === 'string' ? `${c.card}#${s}` : `${s.card}#${s.id}` };
  }
  return out;
}

export function conclusionsMarkdown(card: Card): string {
  return card.conclusions.map((b) => b.kind === 'pending' ? '(This passage waits for translation: the original changed.)'
    : b.kind === 'omitted' ? '(A passage is not public.)'
    : b.kind === 'p' ? b.items[0] : b.items.map((it, i) => (b.kind === 'ol' ? `${i + 1}. ` : '- ') + it).join('\n')).join('\n\n');
}

export function cardSummary(v: CardView) {
  return { topic: v.topic, url: `${siteUrl()}/${v.topic}`, title: v.title, description: v.description, aliases: v.aliases,
    domain: v.domain, created: v.created, last_checked: v.lastChecked,
    claims: { valid: v.counts.valid, unchecked: v.counts.unchecked, history: v.counts.history,
      ...(v.counts.pending ? { waiting_for_translation: v.counts.pending } : {}),
      ...(v.counts.not_yet_checked ? { not_yet_checked: v.counts.not_yet_checked } : {}) } };
}

export function cardJson(card: Card, on: string) {
  const v = cardView(card, on);
  const site = library().site;
  return { ...cardSummary(v), as_of: on, note: NOTE, license: site.cards_license || '', author: site.author || '',
    ...(card.status === 'behind' ? { translation: { status: 'behind', waiting: card.waiting } } : {}),
    conclusions: conclusionsMarkdown(card), claims: v.claims.map(claimJson), history: v.history.map(claimJson) };
}

export const json = (data: unknown, status = 200, extra: Record<string, string> = {}) =>
  new Response(JSON.stringify(data, null, 1) + '\n', { status, headers: {
    'Content-Type': 'application/json; charset=utf-8', 'Access-Control-Allow-Origin': '*', 'Cache-Control': 'public, max-age=300', ...extra } });

export const text = (body: string, type = 'text/plain', status = 200) =>
  new Response(body, { status, headers: { 'Content-Type': `${type}; charset=utf-8`, 'Access-Control-Allow-Origin': '*', 'Cache-Control': 'public, max-age=300' } });

export const notFoundJson = () => json({ error: 'not_found' }, 404);
export { plain };

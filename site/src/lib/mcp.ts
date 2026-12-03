// The MCP server: read-only, no key, stateless. Protocol revision 2026-07-28, and 2025-era clients are served
// from the same endpoint without sessions (the SDK default). Every tool returns structured content plus the same
// JSON as text. A card that is not public and a card that does not exist give the same answer: not_found.
import { createMcpHandler, McpServer } from '@modelcontextprotocol/server';
import * as z from 'zod/v4';
import { library, findClaim, siteUrl } from './data';
import { cardView, claimView, linker } from './view';
import { cardJson, cardSummary, claimJson, NOTE } from './api';
import { search } from './search';
import { today } from './state';

const VERSION = '0.1.0';
const READ_ONLY = { readOnlyHint: true, destructiveHint: false, idempotentHint: true, openWorldHint: false };
const REF = /^\[?\[?([a-z0-9][a-z0-9-]*)#(c\d+)\]?\]?$/;
const link = linker(null);

const claimShape = z.object({
  ref: z.string(), url: z.string(), card: z.string(), id: z.string(),
  status: z.enum(['valid', 'unchecked', 'not_yet_checked', 'history', 'pending']),
  claim: z.string().optional(), quote: z.string().optional(), quote_language: z.string().optional(),
  paraphrase: z.string().optional(), source_url: z.string().optional(), source: z.string().optional(),
  tier: z.string().optional(), author: z.string().optional(), checked: z.string(), valid_until: z.string(),
  note: z.string().optional(),
  history: z.object({ kind: z.string(), date: z.string(), reason: z.string().nullable(), successor: z.string().nullable() }).optional(),
});
const summaryShape = z.object({
  topic: z.string(), url: z.string(), title: z.string(), description: z.string(), aliases: z.array(z.string()),
  domain: z.string(), created: z.string(), last_checked: z.string(), claims: z.record(z.string(), z.number()),
});

function result(data: Record<string, unknown>) {
  return { content: [{ type: 'text' as const, text: JSON.stringify(data, null, 1) }], structuredContent: data };
}

function one(card: string, id: string, on: string) {
  const c = library().byTopic.get(card);
  const f = c && findClaim(c, id);
  return c && f ? claimJson(claimView(c, f.claim, f.history, on, link)) : null;
}

export function buildServer() {
  const lib = library();
  const server = new McpServer({ name: String(lib.site.mcp_name || 'stacks'), title: lib.site.title, version: VERSION }, {
    instructions: `${lib.site.title}: research cards. Each claim has a source link, a verbatim quote, the date it was checked and a valid-until date. ${NOTE} Cite a claim by its url. Status "unchecked" means the valid-until date has passed and nobody has rechecked the source; "history" means the claim was replaced or withdrawn.`,
  });

  server.registerTool('search', {
    title: 'Search claims and cards',
    description: 'Full-text search over the public cards and their claims. Returns claims with quote, source and status, and matching cards.',
    inputSchema: z.object({ query: z.string().min(2).max(200).describe('Words to look for'), limit: z.number().int().min(1).max(50).optional().describe('How many results, default 10') }),
    outputSchema: z.object({ as_of: z.string(), note: z.string(), query: z.string(), total: z.number(), cards: z.array(summaryShape), claims: z.array(claimShape) }),
    annotations: { title: 'Search claims and cards', ...READ_ONLY },
  }, async ({ query, limit }) => {
    const on = today();
    const { hits, total } = search(query, limit ?? 10);
    return result({ as_of: on, note: NOTE, query, total,
      cards: hits.filter((h) => !h.claim).map((h) => cardSummary(cardView(h.card, on))),
      claims: hits.filter((h) => h.claim).map((h) => claimJson(claimView(h.card, h.claim!, !!h.history, on, link))) });
  });

  server.registerTool('list_cards', {
    title: 'List all cards',
    description: 'Every public card with its question, description and how many of its claims are valid, unchecked or in History today.',
    inputSchema: z.object({}),
    outputSchema: z.object({ as_of: z.string(), note: z.string(), cards: z.array(summaryShape) }),
    annotations: { title: 'List all cards', ...READ_ONLY },
  }, async () => {
    const on = today();
    return result({ as_of: on, note: NOTE, cards: lib.cards.map((c) => cardSummary(cardView(c, on))) });
  });

  server.registerTool('get_card', {
    title: 'Read one card',
    description: 'One card in full: the question, the conclusions (Markdown, with [cN] references), every claim and the History. Use the topic from search or list_cards.',
    inputSchema: z.object({ card: z.string().min(1).max(120).describe('The card topic, e.g. "sticky-header"') }),
    outputSchema: z.object({ found: z.boolean(), card: z.string(), as_of: z.string(), data: z.record(z.string(), z.unknown()).optional() }),
    annotations: { title: 'Read one card', ...READ_ONLY },
  }, async ({ card }) => {
    const on = today();
    const c = lib.byTopic.get(card.trim().toLowerCase());
    return result(c ? { found: true, card: c.topic, as_of: on, data: cardJson(c, on) } : { found: false, card, as_of: on });
  });

  server.registerTool('get_claim', {
    title: 'Read one claim',
    description: 'One claim by its permanent address "card#cN": the claim, the verbatim quote, the source link, the dates and the status today.',
    inputSchema: z.object({ ref: z.string().min(3).max(160).describe('The claim address, e.g. "sticky-header#c4" or "[[sticky-header#c4]]"') }),
    outputSchema: z.object({ found: z.boolean(), ref: z.string(), as_of: z.string(), note: z.string(), claim: claimShape.optional() }),
    annotations: { title: 'Read one claim', ...READ_ONLY },
  }, async ({ ref }) => {
    const on = today();
    const m = REF.exec(ref.trim());
    const c = m && one(m[1], m[2], on);
    return result(c ? { found: true, ref: `${m![1]}#${m![2]}`, as_of: on, note: NOTE, claim: c } : { found: false, ref, as_of: on, note: NOTE });
  });

  server.registerTool('check_references', {
    title: 'Check claim references',
    description: 'Check a list of claim addresses ("card#cN" or "[[card#cN]]") found in a document. For each: "live" (with whether its valid-until date has passed), "history" (replaced or withdrawn, with the reason and the successor) or "not_found".',
    inputSchema: z.object({ refs: z.array(z.string().max(160)).min(1).max(200).describe('Claim addresses to check') }),
    outputSchema: z.object({ as_of: z.string(), note: z.string(), summary: z.object({ live: z.number(), history: z.number(), not_found: z.number() }),
      results: z.array(z.object({ ref: z.string(), result: z.enum(['live', 'history', 'not_found']), status: z.string().optional(), url: z.string().optional(),
        valid_until: z.string().optional(), kind: z.string().optional(), date: z.string().optional(), reason: z.string().nullable().optional(), successor: z.string().nullable().optional() })) }),
    annotations: { title: 'Check claim references', ...READ_ONLY },
  }, async ({ refs }) => {
    const on = today();
    const summary = { live: 0, history: 0, not_found: 0 };
    const results = refs.map((raw) => {
      const m = REF.exec(raw.trim());
      const c: any = m && one(m[1], m[2], on);
      if (!c || c.status === 'pending') { summary.not_found++; return { ref: raw, result: 'not_found' as const }; }
      if (c.status === 'history') { summary.history++; return { ref: c.ref, result: 'history' as const, url: c.url, ...c.history }; }
      summary.live++;
      return { ref: c.ref, result: 'live' as const, status: c.status, url: c.url, valid_until: c.valid_until };
    });
    return result({ as_of: on, note: NOTE, summary, results });
  });
  return server;
}

let handler: ReturnType<typeof createMcpHandler> | null = null;
export function mcp() {
  handler ??= createMcpHandler(buildServer, { responseMode: 'json' });
  return handler;
}

/** The server card: what a client can learn before it connects (an optional extension, still in beta). */
export function serverCard() {
  const lib = library();
  return {
    $schema: 'https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json',
    name: String(lib.site.mcp_registry_name || lib.site.mcp_name || 'stacks'),
    title: lib.site.title,
    description: `Read-only research cards: claims with source, verbatim quote, checked and valid-until dates.`,
    version: VERSION,
    websiteUrl: siteUrl(),
    remotes: [{ type: 'streamable-http', url: `${siteUrl()}/mcp` }],
  };
}

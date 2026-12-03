// Everything the reading room and the MCP server know comes from one directory written by `stacks export`.
// It is read once at start; a new edition is a new deployment.
import fs from 'node:fs';
import path from 'node:path';

export interface Claim {
  id: string; claim?: string; source_url?: string; source_host?: string; source_text?: string; tier?: string | null;
  quote?: string; quote_language?: string; paraphrase?: string; author?: string; checked: string; valid_until: string;
  pending?: boolean; kind?: 'replaced' | 'withdrawn' | 'moved'; date?: string; reason?: string;
  successor?: string | { card: string; id: string } | null; successor_private?: boolean;
}
export interface Block { kind: 'p' | 'ul' | 'ol' | 'pending' | 'omitted'; items: string[] }
export interface Card {
  topic: string; title: string; description: string; aliases: string[]; domain: string; created: string;
  status: 'current' | 'behind'; waiting: { claims: number; blocks: number }; omitted: number; excluded: number;
  source_language?: string; head_changed?: boolean; conclusions: Block[]; claims: Claim[]; history: Claim[];
}
export interface Change { id: string; date: string; card: string; kind: string; claims: string[]; title: string }
export interface Site {
  title: string; url: string; author?: string; author_url?: string; contact?: string; cards_license?: string;
  cards_license_url?: string; tool_url?: string; mcp_name?: string; [k: string]: unknown;
}
export interface Library {
  generated: string; site: Site; sourceLanguage: string; domains: Record<string, number>;
  cards: Card[]; byTopic: Map<string, Card>; markdown: Map<string, string>; changes: Change[];
}

let lib: Library | null = null;

export function dataDir(): string {
  return path.resolve(process.env.STACKS_DATA || path.join(process.cwd(), 'data'));
}

export function library(): Library {
  if (lib) return lib;
  const dir = dataDir();
  const read = (rel: string) => fs.readFileSync(path.join(dir, rel), 'utf8');
  const index = JSON.parse(read('index.json'));
  const cards: Card[] = index.cards.map((t: string) => JSON.parse(read(`cards/${t}.json`)));
  cards.sort((a, b) => a.title.localeCompare(b.title, 'en'));
  lib = {
    generated: index.generated,
    site: { title: 'stacks', url: '', ...index.site },
    sourceLanguage: index.source_language || '',
    domains: index.domains || {},
    cards,
    byTopic: new Map(cards.map((c) => [c.topic, c])),
    markdown: new Map(index.cards.map((t: string) => [t, read(`cards/${t}.md`)])),
    changes: JSON.parse(read('changes.json')),
  };
  return lib;
}

export function findClaim(card: Card, id: string): { claim: Claim; history: boolean } | null {
  const live = card.claims.find((c) => c.id === id);
  if (live) return { claim: live, history: false };
  const old = card.history.find((c) => c.id === id);
  return old ? { claim: old, history: true } : null;
}

export const siteUrl = () => (process.env.STACKS_URL || library().site.url || '').replace(/\/$/, '');

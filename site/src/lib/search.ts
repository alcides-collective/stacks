// A small search over what is public: claims (with quote and paraphrase) and cards. No index server, no JavaScript
// in the browser: a GET form and this function.
import { library, type Card, type Claim } from './data';
import { plain } from './md';

export const fold = (s: string) =>
  s.toLowerCase().normalize('NFKD').replace(/[̀-ͯ]/g, '').replace(/ł/g, 'l');

interface Doc { card: Card; claim?: Claim; history?: boolean; head: string; body: string; extra: string; around: string }
let docs: Doc[] | null = null;

function build(): Doc[] {
  const out: Doc[] = [];
  for (const card of library().cards) {
    const head = fold([card.topic, card.title, card.aliases.join(' ')].join(' '));
    out.push({ card, head, body: fold(card.description), around: '',
      extra: fold(card.conclusions.map((b) => b.items.map(plain).join(' ')).join(' ')) });
    for (const [list, history] of [[card.claims, false], [card.history, true]] as const)
      for (const c of list) {
        if (c.pending) continue;
        // a claim is also found by the words of its card ("wind limit" finds the claim about wind on the card
        // whose alias is "wind limit"), as long as one of the words is in the claim itself
        out.push({ card, claim: c, history, head: fold(c.claim || ''), body: fold(c.paraphrase || ''), around: head,
          extra: fold([c.quote, c.source_host, c.source_text, c.author].filter(Boolean).join(' ')) });
      }
  }
  return out;
}

export interface Hit { card: Card; claim?: Claim; history?: boolean; score: number }

export function search(query: string, limit = 20): { hits: Hit[]; total: number; terms: string[] } {
  docs ??= build();
  const terms = [...new Set(fold(query).split(/[^\p{L}\p{N}#.-]+/u).filter((t) => t.length > 1))].slice(0, 12);
  if (!terms.length) return { hits: [], total: 0, terms };
  const score = (d: Doc, all: boolean) => {
    let s = 0, own = 0;
    for (const t of terms) {
      const x = (d.head.includes(t) ? 5 : 0) + (d.body.includes(t) ? 2 : 0) + (d.extra.includes(t) ? 1 : 0);
      const y = x || (d.around.includes(t) ? 0.5 : 0);
      if (!y && all) return 0;
      s += y; own += x;
    }
    if (!own) return 0;
    return d.claim ? s : s * 1.5;  // a card that matches goes above its own claims
  };
  let hits = docs.map((d) => ({ card: d.card, claim: d.claim, history: d.history, score: score(d, true) })).filter((h) => h.score > 0);
  if (!hits.length && terms.length > 1)
    hits = docs.map((d) => ({ card: d.card, claim: d.claim, history: d.history, score: score(d, false) })).filter((h) => h.score > 0);
  hits.sort((a, b) => b.score - a.score || Number(!!a.history) - Number(!!b.history));
  return { hits: hits.slice(0, limit), total: hits.length, terms };
}

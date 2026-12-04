// What a theme receives: cards and claims with their state on the requested day already worked out.
import { library, findClaim, type Card, type Claim, type Change } from './data';
import { claimState, age, human, addDays, type State } from './state';
import { inline, pieces, plain } from './md';

export interface ClaimView extends Claim {
  card: string; state: State; age: number; path: string; label: string; short: string; successorPath?: string; successorLabel?: string;
  findUrl?: string;  // the source address with a text fragment, so a browser can scroll to the quote
}
export interface Rest { checked: string; valid_until: string; history: boolean }
export interface PieceView { html: string; age: number; state: State | 'own'; lead?: boolean; rests: Rest[] }
export interface BlockView { kind: 'p' | 'ul' | 'ol' | 'pending' | 'omitted'; items: PieceView[][] }
export interface Counts { valid: number; unchecked: number; not_yet_checked: number; history: number; pending: number; total: number }
export interface CardView {
  topic: string; title: string; description: string; aliases: string[]; domain: string; created: string; path: string;
  status: string; waiting: { claims: number; blocks: number }; omitted: number; sourceLanguage: string;
  claims: ClaimView[]; history: ClaimView[]; all: ClaimView[]; blocks: BlockView[]; counts: Counts;
  lastChecked: string; nextExpiry: string | null;
}

/** Internal links keep ?asof= so a visitor without JavaScript stays on the day they asked for. */
export const linker = (asof: string | null) => (p: string) => (asof ? `${p}${p.includes('?') ? '&' : '?'}asof=${asof}` : p);

export function claimView(card: Card, c: Claim, history: boolean, on: string, link: (p: string) => string): ClaimView {
  const state: State = c.pending ? 'pending' : claimState(c.checked, c.valid_until, on, history);
  const a = state === 'history' || state === 'pending' ? 1 : age(c.checked, c.valid_until, on);
  let label = '', short = '';
  if (state === 'pending') { label = 'The original changed; the translation of this claim is waiting.'; short = 'waiting'; }
  else if (state === 'valid') { label = `checked on ${human(c.checked)}, valid until ${human(c.valid_until)}`; short = `valid until ${human(c.valid_until)}`; }
  else if (state === 'unchecked') { label = `checked on ${human(c.checked)}, not rechecked since ${human(c.valid_until)}`; short = `not rechecked since ${human(c.valid_until)}`; }
  else if (state === 'not_yet_checked') { label = `not yet checked on ${human(on)} (first checked on ${human(c.checked)})`; short = 'not yet checked'; }
  else { label = `${c.kind} on ${human(c.date || '')}`; short = `${c.kind} ${human(c.date || '')}`; }
  const v: ClaimView = { ...c, card: card.topic, state, age: a, path: link(`/${card.topic}/${c.id}`), label, short };
  if (c.source_url && c.quote && !c.source_url.includes('#')) {
    const words = c.quote.replace(/\s+/g, ' ').trim().split(' ');
    const enc = (w: string[]) => encodeURIComponent(w.join(' ')).replace(/-/g, '%2D');
    v.findUrl = `${c.source_url}#:~:text=${words.length > 10 ? `${enc(words.slice(0, 5))},${enc(words.slice(-4))}` : enc(words)}`;
  }
  if (history && c.successor) {
    if (typeof c.successor === 'string') { v.successorPath = link(`/${card.topic}/${c.successor}`); v.successorLabel = c.successor; }
    else { v.successorPath = link(`/${c.successor.card}/${c.successor.id}`); v.successorLabel = `${c.successor.card} ${c.successor.id}`; }
  }
  return v;
}

function lookup(card: string, id: string): { card: Card; claim: Claim; history: boolean } | null {
  const c = library().byTopic.get(card);
  const f = c && findClaim(c, id);
  return c && f && !f.claim.pending ? { card: c, ...f } : null;
}

export function cardView(card: Card, on: string, asof: string | null = null): CardView {
  const link = linker(asof);
  const claims = card.claims.map((c) => claimView(card, c, false, on, link));
  const history = card.history.map((c) => claimView(card, c, true, on, link));
  const counts: Counts = { valid: 0, unchecked: 0, not_yet_checked: 0, history: 0, pending: 0, total: claims.length + history.length };
  for (const c of [...claims, ...history]) counts[c.state]++;
  // a reference to a claim of the same card jumps within the page; the claim's own page stays its permanent address
  const href = (t: string, id?: string) => (id ? (t === card.topic ? `${link(`/${t}`)}#${id}` : link(`/${t}/${id}`)) : link(`/${t}`));
  const known = (t: string, id: string) => (id ? !!lookup(t, id) : library().byTopic.has(t));
  const blocks: BlockView[] = card.conclusions.map((b) => ({
    kind: b.kind,
    items: b.items.map((item) => pieces(item, card.topic).map((p) => {
      let a = 0; let state: State | 'own' = p.refs.length ? 'valid' : 'own';
      const rests: Rest[] = [];
      for (const r of p.refs) {
        const f = lookup(r.card, r.id);
        if (!f) continue;
        rests.push({ checked: f.claim.checked, valid_until: f.claim.valid_until, history: f.history });
        const s = claimState(f.claim.checked, f.claim.valid_until, on, f.history);
        const x = s === 'history' ? 1 : age(f.claim.checked, f.claim.valid_until, on);
        if (x >= a) a = x;
        if (s === 'history') state = 'history';
        else if (s === 'unchecked' && state !== 'history') state = 'unchecked';
        else if (s === 'not_yet_checked' && state === 'valid') state = 'not_yet_checked';
      }
      return { html: inline(p.md, card.topic, href, known), age: a, state, lead: p.lead, rests };
    })),
  }));
  const live = claims.filter((c) => !c.pending);
  const future = live.filter((c) => c.valid_until >= on).map((c) => c.valid_until).sort();
  return {
    topic: card.topic, title: card.title, description: card.description, aliases: card.aliases, domain: card.domain,
    created: card.created, path: link(`/${card.topic}`), status: card.status, waiting: card.waiting, omitted: card.omitted,
    sourceLanguage: card.source_language || '', claims, history,
    all: [...claims, ...history].sort((x, y) => Number(x.id.slice(1)) - Number(y.id.slice(1))),
    blocks, counts, lastChecked: live.map((c) => c.checked).sort().pop() || '', nextExpiry: future[0] || null,
  };
}

export function totals(on: string) {
  const t = { cards: 0, valid: 0, unchecked: 0, not_yet_checked: 0, history: 0, pending: 0, total: 0 };
  for (const card of library().cards) {
    t.cards++;
    for (const c of card.claims) { t[c.pending ? 'pending' : claimState(c.checked, c.valid_until, on)]++; t.total++; }
    t.history += card.history.length; t.total += card.history.length;
  }
  return t;
}

export interface Event { id: string; date: string; card: string; title: string; kind: string; claims: string[]; text: string; path: string }
const WORDS: Record<string, (n: number) => string> = {
  'card-published': () => 'card published',
  'claims-added': (n) => `${n} new claim${n === 1 ? '' : 's'}`,
  'claims-renewed': (n) => `${n} claim${n === 1 ? '' : 's'} rechecked and renewed`,
  'claims-to-history': (n) => `${n} claim${n === 1 ? '' : 's'} moved to History`,
  'claims-expired': (n) => `${n} claim${n === 1 ? '' : 's'} passed the valid-until date and ${n === 1 ? 'has' : 'have'} not been rechecked`,
};

/** The change feed on a day: what each public edition changed, plus claims whose valid-until date has passed. */
export function events(on: string, asof: string | null = null, limit = 300): Event[] {
  const lib = library();
  const link = linker(asof);
  const out: Event[] = [];
  const mk = (e: Omit<Change, 'title'> & { title: string }): Event => ({
    ...e, text: (WORDS[e.kind] || (() => e.kind))(e.claims.length),
    path: link(e.claims.length === 1 ? `/${e.card}/${e.claims[0]}` : `/${e.card}`),
  });
  for (const e of lib.changes) if (e.date <= on) out.push(mk(e));
  for (const card of lib.cards) {
    const byDay = new Map<string, string[]>();
    for (const c of card.claims) {
      if (c.pending || c.valid_until >= on) continue;
      const day = addDays(c.valid_until, 1);
      byDay.set(day, [...(byDay.get(day) || []), c.id]);
    }
    for (const [day, ids] of byDay) out.push(mk({ id: `${day}-${card.topic}-claims-expired`, date: day, card: card.topic, title: card.title, kind: 'claims-expired', claims: ids }));
  }
  out.sort((a, b) => (a.date < b.date ? 1 : a.date > b.date ? -1 : a.card.localeCompare(b.card) || a.kind.localeCompare(b.kind)));
  return out.slice(0, limit);
}

export { plain };

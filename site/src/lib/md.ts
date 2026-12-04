// Inline Markdown for conclusions, and the cutting of a paragraph into sentences that each rest on claims.
export const esc = (s: string) =>
  s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');

const EXT = /\[\[([a-z0-9][a-z0-9-]*)#(c\d+)\]\]/g;
const GROUP = /\[\[[a-z0-9][a-z0-9-]*#c\d+\]\]|(?<!\[)\[[^\[\]]*\bc\d+\b[^\[\]]*\](?![\](])|\[not public\]/g;

export interface Ref { card: string; id: string }
export interface Piece { md: string; refs: Ref[]; lead?: boolean }

/** Cut one item of the conclusions into pieces; each piece ends with the references it rests on. */
export function pieces(md: string, topic: string): Piece[] {
  const out: Piece[] = [];
  let rest = md;
  const lead = /^\*\*([^*]+)\*\*\s*/.exec(rest);
  if (lead) {
    out.push({ md: lead[1], refs: [], lead: true });
    rest = rest.slice(lead[0].length);
  }
  let pos = 0;
  const groups = [...rest.matchAll(GROUP)];
  for (let i = 0; i < groups.length; i++) {
    let j = i;
    while (j + 1 < groups.length &&
      /^[\s,;]*(?:and|or)?[\s,;]*$/.test(rest.slice(groups[j].index! + groups[j][0].length, groups[j + 1].index!))) j++;
    let end = groups[j].index! + groups[j][0].length;
    const tail = /^[.,;:!?)\]]+/.exec(rest.slice(end));
    if (tail) end += tail[0].length;
    const text = rest.slice(pos, end);
    const refs: Ref[] = [];
    for (let k = i; k <= j; k++) {
      const g = groups[k][0];
      const ext = /^\[\[([a-z0-9][a-z0-9-]*)#(c\d+)\]\]$/.exec(g);
      if (ext) refs.push({ card: ext[1], id: ext[2] });
      else for (const id of g.match(/\bc\d+\b/g) || []) refs.push({ card: topic, id });
    }
    out.push({ md: text, refs });
    pos = end;
    i = j;
  }
  if (rest.slice(pos).trim()) out.push({ md: rest.slice(pos), refs: [] });
  return out;
}

/** Inline Markdown -> HTML. Everything is escaped first; only our own tags are added. */
export function inline(md: string, topic: string, href: (card: string, id?: string) => string, known: (card: string, id: string) => boolean): string {
  const code: string[] = [];
  let s = md.replace(/`([^`\n]+)`/g, (_, c) => { code.push(c); return `\u0000${code.length - 1}\u0000`; });
  s = esc(s);
  s = s.replace(/\[([^\[\]]+)\]\((https?:\/\/[^)\s]+)\)/g, (_, t, u) => `<a href="${u}" rel="noopener">${t}</a>`);
  s = s.replace(EXT, (m, card, id) => known(card, id)
    ? `<a class="ref ext" href="${href(card, id)}">${card} ${id}</a>` : '<span class="np">not public</span>');
  s = s.replace(/\[\[([a-z0-9][a-z0-9-]*)\]\]/g, (_, card) => known(card, '')
    ? `<a class="ref ext" href="${href(card)}">${card}</a>` : 'a card that is not public');
  s = s.replace(/(?<!\[)\[([^\[\]]*\bc\d+\b[^\[\]]*)\](?![\](])/g, (_, inner: string) =>
    '<span class="refs">' + (inner.match(/\bc\d+\b/g) || []).map((id) =>
      known(topic, id) ? `<a class="ref" href="${href(topic, id)}">${id}</a>` : '').filter(Boolean).join(' ') + '</span>');
  s = s.replace(/\[not public\]/g, '<span class="np">not public</span>');
  s = s.replace(/\[omitted\]/g, '<span class="np" title="A passage here is not public">[…]</span>');
  s = s.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
  s = s.replace(/(^|[\s(])\*([^*\s][^*]*)\*(?=[\s).,;:!?]|$)/g, '$1<em>$2</em>');
  s = s.replace(/(^|[\s(])_([^_\s][^_]*)_(?=[\s).,;:!?]|$)/g, '$1<em>$2</em>');
  s = s.replace(/\u0000(\d+)\u0000/g, (_, i) => `<code>${esc(code[Number(i)])}</code>`);
  return s;
}

/** Plain text of a conclusions item, for search and feeds. */
export const plain = (md: string) =>
  md.replace(/\[\[[^\]]+\]\]|\[[^\[\]]*\bc\d+\b[^\[\]]*\]|\[not public\]|\[omitted\]/g, '').replace(/[*_`]/g, '').replace(/\s+([.,;:])/g, '$1').replace(/\s+/g, ' ').trim();

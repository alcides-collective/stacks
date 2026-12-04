// Sweep a running reading room for strings that must not be in it: the names of cards that are blacklisted or held,
// the original names of cards published under another name, private terms.
//
//   STACKS_TEST_URL=https://example.org STACKS_SWEEP_NAMES=names.tsv node scripts/sweep.mjs
//   STACKS_TEST_AUTH="user:password"   basic auth for a closed preview
//   STACKS_SWEEP_CLAIMS=all|<n>        claim pages per card to read (default all)
//
// names.tsv: one `label<TAB>string` per line. Only labels are printed, never the strings.
// It reads every fixed route, every card (page, .md, .json), claim pages, the search page and the MCP tools, and asks
// for each forbidden string by name: the answer must not differ from the answer for a name that never existed.
// It paces itself under the room's limits (pages 300, search 30, MCP 60 a minute). Exit 1 on any hit.
import { readFileSync } from 'node:fs';
import { Client, StreamableHTTPClientTransport } from '@modelcontextprotocol/client';

const BASE = (process.env.STACKS_TEST_URL || 'http://127.0.0.1:4321').replace(/\/$/, '');
const AUTH = process.env.STACKS_TEST_AUTH ? { Authorization: 'Basic ' + Buffer.from(process.env.STACKS_TEST_AUTH).toString('base64') } : {};
const PER_CARD = process.env.STACKS_SWEEP_CLAIMS && process.env.STACKS_SWEEP_CLAIMS !== 'all' ? Number(process.env.STACKS_SWEEP_CLAIMS) : Infinity;
const names = readFileSync(process.env.STACKS_SWEEP_NAMES, 'utf8').split('\n').filter((l) => l.includes('\t')).map((l) => {
  const [label, s] = l.split('\t');
  return { label, s: s.trim() };
}).filter((n) => n.s.length >= 3);
if (!names.length) { console.error('sweep: no names to look for'); process.exit(2); }

const esc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
const rx = names.map((n) => ({ ...n, re: new RegExp(`(?<![A-Za-z0-9-])${esc(n.s)}(?![A-Za-z0-9-])`, 'i') }));
const hits = [];
const seen = { pages: 0, search: 0, mcp: 0 };
const scan = (where, text, except = []) => {
  let t = text;
  for (const e of except) t = t.split(e).join(' ').split(encodeURIComponent(e)).join(' ');
  for (const n of rx) if (n.re.test(t)) hits.push(`${n.label} in ${where}`);
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const pace = { pages: 230, search: 2300, mcp: 1100 };
async function get(path, kind = 'pages') {
  for (let i = 0; ; i++) {
    const r = await fetch(BASE + path, { headers: AUTH, redirect: 'manual' });
    if (r.status === 429 && i < 8) { await sleep(1000 * Number(r.headers.get('retry-after') || 10)); continue; }
    seen[kind]++;
    await sleep(pace[kind]);
    return { status: r.status, text: await r.text(), location: r.headers.get('location') || '' };
  }
}
// the same letters in a case nobody writes: the page may echo the question, the data cannot contain it
const odd = (s) => [...s].map((c, i) => (i % 2 ? c.toUpperCase() : c.toLowerCase())).join('');
const NONCE = 'zq-never-a-card-xv';

// 1. fixed routes and every card
for (const p of ['/', '/about', '/changes', '/search', '/cards.json', '/claims.ndjson', '/feed.xml', '/feed.json', '/llms.txt', '/sitemap.xml',
  '/robots.txt', '/mcp/server-card']) {
  const r = await get(p);
  if (r.status !== 200) hits.push(`status ${r.status} at ${p}`);
  scan(p, r.text);
}
const cards = JSON.parse((await get('/cards.json')).text).cards;
let claimPages = 0;
for (const c of cards) {
  for (const suffix of ['', '.md', '.json']) {
    const r = await get(`/${c.topic}${suffix}`);
    if (r.status !== 200) hits.push(`status ${r.status} at /${c.topic}${suffix}`);
    scan(`/${c.topic}${suffix}`, r.text);
    if (suffix === '.json') {
      const ids = (JSON.parse(r.text).claims || []).map((x) => x.id).slice(0, PER_CARD);
      for (const [i, id] of ids.entries()) {
        const page = await get(`/${c.topic}/${id}`);
        if (page.status !== 200) hits.push(`status ${page.status} at /${c.topic}/${id}`);
        scan(`/${c.topic}/${id}`, page.text);
        claimPages++;
        if (i < 2) scan(`/${c.topic}/${id}.json`, (await get(`/${c.topic}/${id}.json`)).text);
      }
    }
  }
}

// 2. asking for a forbidden card by its address answers like asking for one that never existed
const blank = (text, name) => text.split(name).join('·').split(encodeURIComponent(name)).join('·');
const kebab = names.filter((n) => /^[a-z0-9]+(-[a-z0-9]+)+$/.test(n.s));
const none = {};
for (const suffix of ['', '.md', '.json', '/c1', '/c1.json']) { const r = await get(`/${NONCE}${suffix}`); none[suffix] = `${r.status} ${blank(r.text, NONCE)}`; }
for (const n of kebab) {
  for (const suffix of ['', '.md', '.json', '/c1', '/c1.json']) {
    const r = await get(`/${n.s}${suffix}`);
    if (`${r.status} ${blank(r.text, n.s)}` !== none[suffix]) hits.push(`${n.label}: its address${suffix} answers ${r.status}${r.location ? ' -> elsewhere' : ''}, unlike a name that never existed`);
  }
}

// 3. the search page
for (const n of names) {
  const q = odd(n.s);
  const r = await get('/search?q=' + encodeURIComponent(q), 'search');
  if (r.status !== 200) hits.push(`status ${r.status} at the search page for ${n.label}`);
  scan(`the search page for ${n.label}`, r.text, [q, q.replace(/&/g, '&amp;')]);
}

// 4. MCP
const client = new Client({ name: 'stacks-sweep', version: '0.0.0' });
await client.connect(new StreamableHTTPClientTransport(new URL(BASE + '/mcp'), { requestInit: { headers: AUTH } }));
async function call(name, args) {
  for (let i = 0; ; i++) {
    try {
      const r = await client.callTool({ name, arguments: args });
      seen.mcp++;
      await sleep(pace.mcp);
      return JSON.stringify({ isError: !!r.isError, structured: r.structuredContent ?? null, text: (r.content || []).map((x) => x.text || '').join('\n') });
    } catch (e) {
      if (i < 8 && /429|rate|limit/i.test(String(e.message))) { await sleep(15000); continue; }
      seen.mcp++;
      await sleep(pace.mcp);
      return JSON.stringify({ thrown: String(e.message) });
    }
  }
}
for (let offset = 0; ; offset += 200) {
  const out = await call('list_cards', { detail: 'full', limit: 200, offset });
  scan('MCP list_cards', out);
  const got = JSON.parse(out).structured;
  if (!got || offset + got.returned >= got.total) break;
}
// every public card as the MCP server gives it: the short form, then the claims with quotes page by page
for (const c of cards) {
  scan(`MCP get_card ${c.topic}`, await call('get_card', { card: c.topic }));
  for (let offset = 0; ; ) {
    const out = await call('get_card', { card: c.topic, detail: 'full', limit: 200, offset });
    scan(`MCP get_card ${c.topic} in full`, out);
    const got = JSON.parse(out).structured;
    if (!got || !got.returned || (offset += got.returned) >= got.total) break;
  }
}
const noCard = blank(await call('get_card', { card: NONCE }), NONCE);
const noSearch = blank(await call('search', { query: 'claim', card: NONCE }), NONCE);
const noClaim = blank(await call('get_claim', { ref: `${NONCE}#c1` }), NONCE);
for (const n of names) {
  const q = odd(n.s);
  scan(`MCP search for ${n.label}`, await call('search', { query: q.slice(0, 200), limit: 50 }), [q]);
}
for (const n of kebab) {
  if (blank(await call('get_card', { card: n.s }), n.s) !== noCard) hits.push(`${n.label}: MCP get_card answers unlike for a name that never existed`);
  if (blank(await call('search', { query: 'claim', card: n.s }), n.s) !== noSearch) hits.push(`${n.label}: MCP search inside it answers unlike for a name that never existed`);
  if (blank(await call('get_claim', { ref: `${n.s}#c1` }), n.s) !== noClaim) hits.push(`${n.label}: MCP get_claim answers unlike for a name that never existed`);
}
for (let i = 0; i < kebab.length; i += 150) {
  const part = kebab.slice(i, i + 150);
  const out = JSON.parse(await call('check_references', { refs: [`${NONCE}#c1`, ...part.map((n) => `${n.s}#c1`)] }));
  const res = out.structured?.results || [];
  const shape = (x, name) => blank(JSON.stringify(x), name);
  if (res.length !== part.length + 1) hits.push('MCP check_references returned an unexpected number of results');
  part.forEach((n, k) => { if (!res[k + 1] || shape(res[k + 1], n.s) !== shape(res[0], NONCE)) hits.push(`${n.label}: MCP check_references answers unlike for a name that never existed`); });
}
await client.close();

console.log(`sweep of ${BASE}: ${names.length} forbidden strings; ${cards.length} cards, ${claimPages} claim pages, ${seen.pages} page requests, ${seen.search} searches, ${seen.mcp} MCP calls`);
const unique = [...new Set(hits)];
for (const h of unique) console.log('HIT ' + h);
console.log(unique.length ? `${unique.length} hits` : 'no hits');
process.exit(unique.length ? 1 : 0);

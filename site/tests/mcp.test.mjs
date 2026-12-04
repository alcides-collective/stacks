// Talks to a running reading room the way an agent would, with the official MCP client.
// STACKS_TEST_URL=http://127.0.0.1:4321 STACKS_TEST_LIMIT=300 node --test tests/*.test.mjs
// against a room started on the example library with STACKS_TODAY=2026-12-04 and STACKS_LIMIT_MCP=300: the tests
// make more than the default 60 calls a minute, and the last one uses the limit up on purpose.
// STACKS_TEST_AUTH="user:password" adds basic auth for a closed preview.
import test from 'node:test';
import assert from 'node:assert/strict';
import { Client, StreamableHTTPClientTransport } from '@modelcontextprotocol/client';

const BASE = (process.env.STACKS_TEST_URL || 'http://127.0.0.1:4321').replace(/\/$/, '');
const AUTH = process.env.STACKS_TEST_AUTH ? { Authorization: 'Basic ' + Buffer.from(process.env.STACKS_TEST_AUTH).toString('base64') } : {};
const EXAMPLE = !process.env.STACKS_TEST_LIVE;  // the assertions about Port Wren only hold for the example library

async function connect(mode) {
  const client = new Client({ name: 'stacks-test', version: '0.0.0' }, mode ? { versionNegotiation: { mode } } : undefined);
  await client.connect(new StreamableHTTPClientTransport(new URL(BASE + '/mcp'), { requestInit: { headers: AUTH } }));
  return client;
}
const post = (body, headers = {}) => fetch(BASE + '/mcp', { method: 'POST', body: typeof body === 'string' ? body : JSON.stringify(body),
  headers: { 'Content-Type': 'application/json', Accept: 'application/json, text/event-stream', ...AUTH, ...headers } });

for (const mode of ['legacy', 'auto']) {
  test(`${mode} client: five read-only tools with output schemas`, async () => {
    const client = await connect(mode);
    const { tools } = await client.listTools();
    assert.deepEqual(tools.map((t) => t.name).sort(), ['check_references', 'get_card', 'get_claim', 'list_cards', 'search']);
    for (const t of tools) {
      assert.equal(t.annotations.readOnlyHint, true, t.name);
      assert.equal(t.annotations.openWorldHint, false, t.name);
      assert.ok(t.outputSchema, t.name);
      assert.ok(t.name.length <= 64);
    }
    await client.close();
  });

  test(`${mode} client: list, search, card, claim, references`, async () => {
    const client = await connect(mode);
    const call = async (name, args) => {
      const r = await client.callTool({ name, arguments: args });
      assert.ok(!r.isError, JSON.stringify(r.content));
      assert.deepEqual(JSON.parse(r.content[0].text), r.structuredContent);  // the text block is the same data
      return r.structuredContent;
    };
    const list = await call('list_cards', {});
    assert.match(list.as_of, /^\d{4}-\d{2}-\d{2}$/);
    assert.ok(list.cards.length > 0);
    assert.equal(list.total, list.cards.length);
    assert.equal(list.cards[0].description, undefined);  // the short line; the description comes with detail "full"
    assert.ok((await call('list_cards', { detail: 'full' })).cards[0].description);
    const paged = await call('list_cards', { limit: 1 });
    assert.equal(paged.cards.length, 1);
    if (list.total > 1) assert.match(paged.hint, /Continue with offset: 1/);
    const domain = list.cards[0].domain;
    const some = await call('list_cards', { domain });
    assert.ok(some.cards.length > 0 && some.cards.every((c) => c.domain === domain));
    assert.equal(some.total, list.domains[domain]);

    const first = list.cards[0].topic;
    const card = await call('get_card', { card: first });
    assert.equal(card.found, true);
    assert.equal(card.data.topic, first);
    assert.ok(card.data.conclusions.length > 0);
    assert.equal(card.total, card.data.claims.length);  // the short form lists every claim
    assert.ok(card.data.claims.every((c) => c.ref && c.status && c.valid_until && c.quote === undefined && c.source_url === undefined));
    assert.match(card.hint, /get_claim/);
    const full = await call('get_card', { card: first, detail: 'full', limit: 1 });
    assert.equal(full.data.claims.length, 1);
    assert.ok(full.data.claims[0].quote);
    if (card.total > 1) {
      assert.match(full.hint, /Returned claims 1–1 of \d+\. Continue with offset: 1\./);
      const second = await call('get_card', { card: first, detail: 'full', limit: 1, offset: 1 });
      assert.equal(second.data.claims[0].ref, card.data.claims[1].ref);
      assert.equal(second.data.conclusions, undefined);  // the conclusions come once, with the first page
    }
    const anyClaim = [...full.data.claims, ...full.data.history][0];
    const claim = await call('get_claim', { ref: `[[${anyClaim.ref}]]` });
    assert.equal(claim.found, true);
    assert.equal(claim.claim.quote, anyClaim.quote);
    // an answer that found nothing names the next call
    const noCard = await call('get_card', { card: 'no-such-card' });
    assert.equal(noCard.found, false);
    assert.match(noCard.hint, /search/);
    const noClaim = await call('get_claim', { ref: `${first}#c99999` });
    assert.equal(noClaim.found, false);
    assert.match(noClaim.hint, new RegExp(`get_card with card "${first}"`));
    assert.match((await call('get_claim', { ref: 'not a reference' })).hint, /topic#cN/);
    const word = card.data.title.split(/\s+/).find((w) => /^[a-z]{5,}$/i.test(w)) || first.split('-')[0];
    const inCard = await call('search', { query: word, card: first, limit: 50 });
    assert.ok(inCard.total > 0);
    assert.ok([...inCard.cards.map((c) => c.topic), ...inCard.claims.map((c) => c.card)].every((t) => t === first));
    assert.equal(inCard.returned, inCard.cards.length + inCard.claims.length);
    const cutShort = await call('search', { query: word, limit: 1 });
    if (cutShort.total > 1) assert.match(cutShort.hint, /Returned hits 1–1 of \d+\. Continue with offset: 1/);
    assert.match((await call('search', { query: 'zzqqxxjj' })).hint, /list_cards/);
    assert.match((await call('search', { query: word, card: 'no-such-card' })).hint, /No public card/);
    const refs = await call('check_references', { refs: [anyClaim.ref, `${first}#c99999`, 'no-such-card#c1', 'not a reference'] });
    assert.equal(refs.summary.not_found, 3);
    assert.equal(refs.summary.live + refs.summary.history, 1);

    if (EXAMPLE) {
      assert.deepEqual(list.cards.map((c) => c.topic).sort(), ['ferry-timetable', 'lighthouse-lamp', 'tide-gauge']);
      const s = await call('search', { query: 'wind limit', limit: 5 });
      assert.ok(s.claims.some((c) => c.ref === 'ferry-timetable#c4'));
      const r = await call('check_references', { refs: ['ferry-timetable#c1', '[[ferry-timetable#c2]]', 'ferry-timetable#c7', 'harbour-master-notes#c1'] });
      assert.deepEqual(r.results.map((x) => x.result), ['live', 'history', 'live', 'not_found']);
      assert.equal(r.results[0].status, 'valid');
      assert.equal(r.results[1].successor, 'ferry-timetable#c6');
      assert.equal(r.results[1].kind, 'replaced');
      assert.equal(r.results[2].status, 'unchecked');  // valid until 1 Dec 2026, read on 4 Dec
      // a card that is held back answers exactly like a card that never existed
      const held = await call('get_card', { card: 'harbour-master-notes' });
      const none = await call('get_card', { card: 'harbour-master-nonsense' });
      assert.deepEqual({ ...held, card: '' }, { ...none, card: '' });
      const hs = await call('search', { query: 'harbour-master-notes' });
      assert.equal(hs.total, 0);
      assert.ok(!JSON.stringify(await call('search', { query: 'harbour master notes', limit: 50 })).includes('harbour-master'));
    }
    await client.close();
  });
}

test('invalid arguments are refused, and so is an argument the tool does not have', async () => {
  const client = await connect('auto');
  const refuse = async (name, args) => {
    const r = await client.callTool({ name, arguments: args }).catch((e) => ({ isError: true, content: [{ text: String(e.message) }] }));
    assert.ok(r.isError, `${name} ${JSON.stringify(args).slice(0, 80)}`);
    return (r.content || []).map((x) => x.text || '').join(' ');
  };
  await refuse('check_references', { refs: Array(201).fill('a#c1') });
  // a filter that is silently dropped reads as a filtered answer; the refusal names the argument
  assert.match(await refuse('search', { query: 'lamp', domain: 'law' }), /domain/);
  assert.match(await refuse('list_cards', { query: 'lamp' }), /query/);
  assert.match(await refuse('get_card', { card: 'x', claims: 'all' }), /claims/);
  await refuse('list_cards', { domain: 'no-such-domain' });
  const { tools } = await client.listTools();
  for (const t of tools) assert.equal(t.inputSchema.additionalProperties, false, t.name);
  await client.close();
});

test('the door: GET is 405, a foreign Origin is 403, a large body is 413, a wrong version is 400', async () => {
  assert.equal((await fetch(BASE + '/mcp', { headers: AUTH })).status, 405);
  assert.equal((await fetch(BASE + '/mcp', { method: 'DELETE', headers: AUTH })).status, 405);
  const list = { jsonrpc: '2.0', id: 1, method: 'tools/list', params: {} };
  assert.equal((await post(list, { Origin: 'https://evil.example' })).status, 403);
  assert.equal((await post(JSON.stringify({ ...list, pad: 'x'.repeat(70000) }))).status, 413);
  const bad = await post(list, { 'MCP-Protocol-Version': '1999-01-01', 'Mcp-Method': 'tools/list' });
  assert.equal(bad.status, 400);
  const mismatch = await post({ ...list, params: { _meta: { 'io.modelcontextprotocol/protocolVersion': '2026-07-28' } } },
    { 'MCP-Protocol-Version': '2026-07-28', 'Mcp-Method': 'tools/call' });
  assert.equal(mismatch.status, 400);
});

test('the request limit answers 429 with Retry-After (run last: it uses the minute up)', async () => {
  const max = Number(process.env.STACKS_TEST_LIMIT || 60);
  let res;
  for (let i = 0; i < max + 5; i++) { res = await fetch(BASE + '/mcp', { headers: AUTH }); if (res.status === 429) break; }
  assert.equal(res.status, 429);
  assert.ok(Number(res.headers.get('retry-after')) >= 1);
  assert.equal((await res.json()).error, 'rate_limited');
  assert.equal((await fetch(BASE + '/healthz', { headers: AUTH })).status, 200);  // other paths keep their own counters
});

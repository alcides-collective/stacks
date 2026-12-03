// Talks to a running reading room the way an agent would, with the official MCP client.
// STACKS_TEST_URL=http://127.0.0.1:4321 node --test tests/   (the example library, STACKS_TODAY=2026-12-04)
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
    const first = list.cards[0].topic;
    const card = await call('get_card', { card: first });
    assert.equal(card.found, true);
    assert.equal(card.data.topic, first);
    const anyClaim = [...card.data.claims, ...card.data.history][0];
    const claim = await call('get_claim', { ref: `[[${anyClaim.ref}]]` });
    assert.equal(claim.found, true);
    assert.equal(claim.claim.quote, anyClaim.quote);
    assert.equal((await call('get_card', { card: 'no-such-card' })).found, false);
    assert.equal((await call('get_claim', { ref: `${first}#c99999` })).found, false);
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

test('invalid arguments are refused', async () => {
  const client = await connect('auto');
  const r = await client.callTool({ name: 'check_references', arguments: { refs: Array(201).fill('a#c1') } }).catch((e) => ({ isError: true, e }));
  assert.ok(r.isError);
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

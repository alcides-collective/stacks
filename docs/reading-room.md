# The reading room and the MCP server

One Node process (Astro with the Node adapter) reads the directory written by `stacks export` and answers
everything: pages for people, data for programs, and `/mcp` for agents. It never writes, and it never reads the
library itself.

```bash
stacks serve                              # export, then a development server on http://localhost:4321
stacks build --out build/data             # export, then a production build in site/dist
cd site && STACKS_DATA=../build/data npm start
```

## Addresses

| address | what |
|---|---|
| `/` | the list of cards |
| `/<card>` | a card: question, conclusions, claims, History |
| `/<card>/<cN>` | the permanent address of one claim (`.json` for data) |
| `/<card>.md`, `/<card>.json` | the card to download |
| `/cards.json`, `/claims.ndjson` | every card, every claim |
| `/search?q=` | search over cards and claims |
| `/changes`, `/feed.xml`, `/feed.json` | what changed between released editions |
| `/llms.txt`, `/sitemap.xml`, `/robots.txt` | for crawlers and agents |
| `/about` | what the dates mean, the licence, how to send a correction |
| `/mcp`, `/mcp/server-card` | the MCP server and its card |
| `/healthz` | for the platform |

Add `?asof=YYYY-MM-DD` to any page to see the states of the claims as they would be on that day. It recomputes the
states of the current edition for another date; it does not show older text.

Pages work without JavaScript. Every claim, quote, link and date is plain selectable text.

## The MCP server

Remote, read-only, no key. Streamable HTTP at `/mcp`, protocol revision 2026-07-28 (stateless), and it also serves
older clients that start with `initialize`, without sessions.

| tool | arguments | returns |
|---|---|---|
| `search` | `query`, `limit` (10), `offset`, `card` | the best hits: claims in full (sentence, quote, source, dates, status) and cards (title, description) |
| `list_cards` | `domain`, `detail`, `offset`, `limit` (100) | the catalogue, one short line per card with its claim counts; `detail: "full"` adds description, other names, url |
| `get_card` | `card`, `detail`, `offset`, `limit` | the conclusions and every claim as a short line; `detail: "full"` gives the claims with quote and source, 40 at a time |
| `get_claim` | `ref` (`card#cN`) | one claim: sentence, quote, source, dates, status today |
| `check_references` | `refs` (up to 200) | for each `card#cN`: `live` (with its status), `history` (with the reason and successor) or `not_found` |

The answers are written for a model that pays for every character it reads. The default is the short form: the
largest card of a 35-card library is about 94,000 characters in full and 39,000 as conclusions and claim lines,
the median card 30,000 and 13,000. An answer that was cut says so in `hint` and names the next call ("Returned claims 1–40 of 129. Continue
with offset: 40."); an answer that found nothing says where to look. An argument a tool does not have is refused
with its name, never dropped: a filter that is silently ignored reads as a filtered answer.

Every tool carries `title`, `readOnlyHint: true` and an output schema, and returns structured content together with
the same JSON as text. `check_references` is the remote twin of `stacks refs`: an agent that wrote a document
resting on cards can ask which of its references still hold.

```bash
claude mcp add --transport http my-stacks https://your.site/mcp
```

The door: `GET` and `DELETE` answer 405; a request from a browser page on another origin answers 403 unless the
origin is listed in `STACKS_MCP_ORIGINS`; a body over 64 kB answers 413; a version header that disagrees with the
body answers 400. Requests are limited per client address and answer 429 with `Retry-After`.

## Settings (environment)

| variable | meaning |
|---|---|
| `STACKS_DATA` | the export directory (default `./data`) |
| `STACKS_THEME` | a folder of theme components to use instead of `src/themes/default` |
| `STACKS_URL` | the public address, when it differs from `[site] url` at export |
| `STACKS_TZ` | the time zone in which "today" is decided |
| `STACKS_TODAY` | freeze today's date (tests) |
| `STACKS_PREVIEW=1` | every answer says `noindex` and is not cached |
| `STACKS_TRUST_PROXY=1` | take the client address from the reverse proxy's headers; set it only behind a proxy that writes them itself |
| `STACKS_LIMIT_PAGE`, `STACKS_LIMIT_SEARCH`, `STACKS_LIMIT_MCP` | requests a minute per client: 300, 30, 60 |
| `STACKS_MCP_ORIGINS` | browser origins allowed to call `/mcp`, comma-separated |
| `STACKS_REGISTRY_AUTH` | the MCP Registry proof line (`v=MCPv1; k=ed25519; p=…`, a public key), served at `/.well-known/mcp-registry-auth` |

## Themes

A theme is a folder with the components `Layout`, `Home`, `Card`, `Claim`, `Search`, `Changes`, `About`,
`NotFound` (`.astro`) and whatever styles and fonts they need. The pages hand each component ready data: text,
links, dates and the state of every claim. Copy `site/src/themes/default`, change it, and point `[site] theme` in
`stacks.toml` (or `STACKS_THEME`) at your folder. Keep it outside this repository: licensed fonts must never be
committed here, and `.gitignore` refuses the usual font files.

## Putting it on a server

The process listens on `HOST` and `PORT` (Astro's Node adapter). Build an image from three things only: `site/`,
your theme, and the export. Do not copy the library, the saved pages or `publish/` into the image. Put it behind
any reverse proxy that terminates TLS. For a closed preview, add basic auth at the proxy and set
`STACKS_PREVIEW=1`.

## The MCP Registry

The official registry accepts a remote server without a package once the server is publicly reachable.
A starting point for `server.json` (the registry is in preview: take the current `$schema` line and field rules
from its quickstart when you submit; the description is limited to 100 characters):

```json
{
  "name": "org.example/stacks",
  "description": "Research cards: every claim with a source, a verbatim quote and a valid-until date.",
  "version": "1.0.0",
  "websiteUrl": "https://your.site",
  "remotes": [{ "type": "streamable-http", "url": "https://your.site/mcp" }]
}
```

Every publication needs a new `version`. Put the same number into `stacks.toml` as `mcp_version` under `[site]`,
and the server reports it too; without it the server reports the version of the tool's own MCP code.

A name in your domain's namespace (`com.example.stacks/…` for `stacks.example.com`) is proved by a file at
`/.well-known/mcp-registry-auth`. Generate a key pair as the registry's authentication guide says, put the public
line into `STACKS_REGISTRY_AUTH`, and the room serves it. The private key stays with you:

```bash
mcp-publisher login http --domain stacks.example.com --private-key <hex of the private key>
mcp-publisher publish
```

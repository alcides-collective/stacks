# Publishing

`stacks export --out <empty dir>` writes the public data set: one Markdown and one JSON file per card, an index, the
change list and a manifest. The reading room and the MCP server read only that directory. `stacks scan` is the
same run without output: it prints what would go out and what is held, with the reason.

Everything in `[publish] dir` (default `publish/`) is private working material and stays out of the export:

```
publish/
  blacklist.txt        topics that are never published, one per line
  holds.txt            topic | reason: cards held back until their owner decides
  private-terms.txt    words that must never appear; "soft: word" asks for an acknowledgement
  en/<topic>.md        the public-language text of a card (only with translate = true)
  review/<topic>.md    the reader's notes for that card
  state/               what was accepted and what was last released
```

## What holds a card

A held card is absent from every output: pages, search, feeds, the sitemap, the downloads and the MCP tools. Asking
for it by name answers exactly like asking for a card that never existed. The reasons stay in the private report.

1. **The lists.** `blacklist.txt` belongs to the owner of the library. `holds.txt` is the working list of whoever
   prepares a publication: a card that should not go out before the owner has looked, with the reason.
   If `blacklist.txt` or `private-terms.txt` cannot be read, the export stops.
2. **The card's own gate.** A card that would not pass `stacks save` today is not published.
3. **The privacy scan of the finished text.** Hard hits hold the card: a private term, a path in a home directory,
   the name of a saved page, an e-mail address, a key or token, a bank account or phone number, the name of a
   blacklisted card, a source address that is not http(s) or carries a secret in its query.
   Soft hits need a written acknowledgement in the card's notes (below): a soft term, an amount of money, a very
   long quote, a sentence of ours that repeats twelve words in a row from a saved page.
4. **The translation gate**, when `translate = true`.

A reference to a card that is not public is replaced by the words *not public*; its name is not printed.

## Publishing in another language

```toml
[publish]
translate = true
source_language = "pl"
slugs = true            # every card goes out under the name given in its public-language file
```

The public text of a card lives in `publish/en/<topic>.md`. `stacks translation init <topic>` writes its skeleton:

```markdown
---
topic: sklad-dokumentow
slug: typesetting-documents
title: …
description: …
aliases: […]
---

## Conclusions

… the same paragraphs, in the same order, with the same [c1] and [[card#c2]] references …

## Claims

### c1. The claim sentence in the public language.
- quote language: pl
- paraphrase: what the quote says, without quote marks

## History
```

Only our own words are written there. Sources, quotes, dates and tiers always come from the original card, so they
cannot drift. `stacks translation check <topic>` compares the two files and refuses when:

- a claim id is missing or extra, or sits in Claims on one side and History on the other;
- the conclusions have a different number of blocks, or a block cites different claims;
- a number in the original sentence is not in the translated one;
- a quote that is not in the public language has no paraphrase, or a paraphrase carries quote marks;
- a private term, a path or an address appears in our text;
- a public name (`slug`) is missing, not kebab-case, or taken.

`stacks translation accept <topic>` records what was read. Any later change to the public text, the notes or the
original card's claims puts the card back: an edited translation waits for a new reading, and a claim whose
original changed is published as *pending* until then.

### The reader's notes

`publish/review/<topic>.md`, one statement per line:

```
reviewed: 2026-12-04
names ok: yes                  the reader checked every person and company name against the never-public rules
compared: yes                  the reader compared meaning, negations, units and dates sentence by sentence
omit: block 3 | why            one line for every [omitted] marker in the public text
exclude: c26 | why             a claim that stays out; conclusions that cite it must be omitted too
ack: money:* | why             acknowledgements of soft hits, each with a reason
```

Acknowledgement keys: `money:*`, `long-quote:cN`, `copied:cN`, `path:*`, `path-in-quote:*`, `mail-in-url:cN`,
`term:<word>`, `number:cN:<n>`. A passage that must not be public is replaced by `[omitted]` (a whole block, or
inline), and each marker needs its `omit:` line: nothing disappears silently.

## Releases and the change feed

`stacks export --release` records the exported edition in `publish/state/`. The change feed (`/changes`,
`/feed.xml`, `/feed.json`) is the difference between released editions only: a card that was held, edited and
released later appears as new, and nothing about the private history is told. Without `--release` the export is a
preview: it records no edition, only the private report of the run (`state/last-export.json`).

Export always goes to an empty directory, and the room is switched to a whole new edition at once. To withdraw a
card, add it to `blacklist.txt` and release; do not roll back to an older build, because an old edition brings back
what was withdrawn since.

## Checking what is served

```bash
cd site && STACKS_TEST_URL=https://your.site STACKS_SWEEP_NAMES=names.tsv node scripts/sweep.mjs
```

`names.tsv` holds `label<TAB>string` lines: the names of blacklisted and held cards, original names of cards
published under another name, private terms. The sweep reads every page, asks the search page and the MCP tools for
each string, and compares the answers for forbidden names with the answer for a name that never existed. It prints
labels only.

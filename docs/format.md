# The card format

One Markdown file per question, in `cards/<topic>.md`. The topic is a short kebab-case name; it is the card's
address in `[[topic#c4]]` references and never changes.

```markdown
---
topic: tide-gauge
title: How far can the Port Wren tide gauge be trusted?
description: What kind of gauge it is, how it compared with a survey staff in 2026, and what it does not measure.
aliases: [tide gauge, water level, open data]
projects: [all]
domain: other
created: 2026-11-20
---

## Conclusions

The gauge is good to a few centimetres in calm water [c2]. Anyone who uses the readings for the ferry should
read them with the wind limit in [[ferry-timetable#c4]].

## Claims

### c1. The harbour gauge is a float gauge in a stilling well, read every six minutes.
- source: https://harbourboard.portwren.example/tide-gauge · T1
- file: wren-tide-gauge-2026-11-20-1130.md
- quote: The harbour gauge is a float gauge in a stilling well, installed in 1998 and read every six minutes.
- checked: 2026-11-20
- valid until: 2027-02-18

## History

### c2. The first weekday sailing leaves Port Wren at 06:40.
- source: … · T2
- file: …
- quote: …
- checked: 2026-11-18
- valid until: 2027-02-16
- replaced: 2026-11-27 by c6, because the company corrected the printed time in a notice to passengers
```

## The parts

- **Front matter.** `domain` picks how long a new claim stays valid (`[domains]` in `stacks.toml`, in days).
  `aliases` are search words. `projects` is private: it is never published.
- **Conclusions.** Your own words. Every sentence that rests on a source ends with `[c1]` or `[c1, c3]`. A claim of
  another card is cited as `[[other-card#c4]]`.
- **Claims.** One sentence each. `source` is the address, followed by a tier: T1 documentation, data or the paper
  itself; T2 a vendor or a practitioner with data; T3 press and analysis; T4 a blog or a forum. `file` is the copy
  saved by `stacks fetch`; `quote` is copied from that file and has to be in it character for character.
- **History.** A claim leaves `## Claims` only by moving here, whole, with exactly one line added:
  `- replaced: YYYY-MM-DD by cM, because …`, `- withdrawn: YYYY-MM-DD, because …`, or
  `- moved: YYYY-MM-DD to [[card#cM]], because …`. A claim whose meaning changed gets a new id; the old one goes to
  History. A claim whose wording stays and whose source was read again keeps its id and gets new dates.

## States of a claim on a given day

| state | when |
|---|---|
| `not_yet_checked` | the day is before `checked` (only when looking back with `?asof=`) |
| `valid` | from `checked` to `valid until` |
| `unchecked` | after `valid until`: nobody has read the source again since that date |
| `history` | the claim is in History |
| `pending` | published libraries with a translation: the original changed and the translation has not been read again |

## Polish field names

The same format is read with Polish names: `temat`, `tytul`, `opis`, `aliasy`, `projekty`, `domena`, `utworzona`;
`## Wnioski`, `## Twierdzenia`, `## Historia`; `źródło`, `plik`, `cytat`, `sprawdzone`, `ważne do`,
`zastąpione … przez …, bo …`, `wycofane`, `przeniesione`. `language` in `stacks.toml` decides which names new cards
get; existing cards are never rewritten.

## Commands that touch cards

`stacks take <topic> <run-dir>` copies a card (or a fresh template) to `<run-dir>/card.md`. `stacks save <run-dir>`
gates it and writes it back; it refuses when somebody else changed the card in the meantime. `stacks gate <topic>`
runs the same gate in place. `stacks refs <file…>` reports every `[[card#cN]]` in any text file as live, in history
(with the successor) or missing. `stacks status` lists claims past their date. `stacks sweep` counts saved pages
older than `keep_days` and deletes them with `--apply`.

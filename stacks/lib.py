"""Library commands: take and save a card, gate, status, references, index, search, page cache, fetch, find."""
import datetime as dt, fcntl, hashlib, html, json, os, re, shlex, shutil, subprocess, sys, unicodedata, urllib.parse, urllib.request
from contextlib import contextmanager
from html.parser import HTMLParser
from pathlib import Path

from . import core

TEMPLATES = {
    "en": """---
topic: {topic}
title: <the question or topic, one sentence>
description: <what this card settles, one sentence>
aliases: [<search words>, <tool names>]
projects: [<project names, or all>]
domain: <{domains}>
created: {today}
---

## Conclusions

<In your own words, short, most important first. Every sentence that rests on a source ends with [c1] or [c1, c3].
When sources disagree, say who says what.>

## Claims

### c1. <One claim, one sentence.>
- source: <URL> · T<1-4>
- file: <slug-YYYY-MM-DD-HHMM.md saved by `stacks fetch`>
- quote: <the verbatim passage from that file that supports the claim>
- checked: {today}
- valid until: <YYYY-MM-DD: {days}>

## History

<Move the whole ### cN block here (an id never disappears) and add exactly one of: "- replaced: YYYY-MM-DD by cM,
because …", "- withdrawn: YYYY-MM-DD, because …" (no successor), "- moved: YYYY-MM-DD to [[card#cM]], because …".>
""",
    "pl": """---
temat: {topic}
tytul: <pytanie albo temat, jednym zdaniem>
opis: <co ta karta rozstrzyga, jednym zdaniem>
aliasy: [<słowa PL>, <słowa EN>, <nazwy narzędzi>]
projekty: [<nazwy projektów albo wszystkie>]
domena: <{domains}>
utworzona: {today}
---

## Wnioski

<Własnymi słowami, krótko, najważniejsze najpierw. Każde zdanie oparte na źródle kończy się [c1] albo [c1, c3].
Sprzeczne źródła: napisz wprost, kto mówi co.>

## Twierdzenia

### c1. <Jedno twierdzenie, jednym zdaniem.>
- źródło: <URL> · T<1-4>
- plik: <slug-RRRR-MM-DD-GGMM.md zapisany przez `stacks fetch`>
- cytat: <dosłowny fragment z pliku, który to twierdzenie potwierdza>
- sprawdzone: {today}
- ważne do: <RRRR-MM-DD: {days}>

## Historia

<Przenieś tu cały blok ### cN (id nigdy nie znika) i dopisz jedno z: „- zastąpione: RRRR-MM-DD przez cM, bo …”,
„- wycofane: RRRR-MM-DD, bo …” (bez następcy), „- przeniesione: RRRR-MM-DD do [[karta#cM]], bo …”.>
""",
}
DEFAULT_TOML = """# stacks: one library of research cards. Docs: docs/ in the stacks repository.
[library]
root = "."            # where the library lives, relative to this file
cards = "cards"
pages = "pages"       # saved copies of the pages the cards quote; never published
language = "en"       # field names for new cards: "en" or "pl" (both are always read)
keep_days = 60        # `stacks sweep` deletes saved pages older than this
reuse_days = 14       # `stacks fetch` reuses a page fetched within this many days
git = true            # `stacks save` commits the card

[domains]             # how long a claim stays valid, in days, by the card's domain
ai = 30
design = 180
law = 365
other = 90

[fetch]
adapter = "builtin"   # "builtin" (urllib, plain text) or "command"
# command = "crwl crawl {url} -o markdown > {out}"

[search]
adapter = "none"      # "brave", "exa", "searxng" or "command"; keys come from the environment
# url = "http://localhost:8888"          # searxng
# command = "my-search {query}"

[panel]
adapter = "none"      # "openai" (any OpenAI-compatible endpoint) or "command"; the panel is optional
# base_url = "https://openrouter.ai/api/v1"
# key_env = "OPENROUTER_API_KEY"
# models = ["model-a", "model-b", "model-c"]

[site]
title = "My stacks"
url = "http://localhost:4321"
author = "Your name"
contact = "https://example.org/contact"
cards_license = "CC BY 4.0"
"""


def fold(s):
    return "".join(ch for ch in unicodedata.normalize("NFKD", s.lower()) if not unicodedata.combining(ch)).replace("ł", "l")


_lock_depth = 0


@contextmanager
def lock(lib):
    """Re-entrant: `save` holds the lock and calls cache_put(), which takes it too."""
    global _lock_depth
    if _lock_depth:
        _lock_depth += 1
        try:
            yield
        finally:
            _lock_depth -= 1
        return
    lib.root.mkdir(parents=True, exist_ok=True)
    with open(lib.root / ".lock", "w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        _lock_depth = 1
        try:
            yield
        finally:
            _lock_depth = 0
            fcntl.flock(fh, fcntl.LOCK_UN)


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest() if Path(p).exists() else "new"


def as_list(v):
    return v if isinstance(v, list) else [v] if v else []


def cards(lib, today=None):
    today = today or dt.date.today()
    for p in sorted(lib.cards.glob("*.md")):
        fm, sections, claims, L = core.parse_card(p.read_text())
        live = [c for c in claims if c["where"] == "Claims"]
        stale = []
        for c in live:
            try:
                if dt.date.fromisoformat(c.get("valid until", "")[:10]) < today:
                    stale.append(c["id"])
            except ValueError:
                stale.append(c["id"])
        checked = max((c.get("checked", "")[:10] for c in live), default="")
        yield p, fm, sections, live, stale, checked


# ---------- commands ----------
def init(target):
    root = Path(target)
    if (root / "stacks.toml").exists():
        print(f"{root / 'stacks.toml'} already exists")
        return 1
    for d in ("cards", "pages"):
        (root / d).mkdir(parents=True, exist_ok=True)
    (root / "stacks.toml").write_text(DEFAULT_TOML)
    (root / ".gitignore").write_text("pages/\n.lock\nbuild/\n")
    # the two privacy lists: publishing stops when it cannot read them, so a new library starts with empty ones
    (root / "publish").mkdir(exist_ok=True)
    (root / "publish" / "blacklist.txt").write_text("# Topics that are never published, one per line.\n")
    (root / "publish" / "private-terms.txt").write_text(
        '# Words that must never appear in public text, one per line. "soft: word" asks for an acknowledgement instead.\n')
    if not (root / ".git").exists() and shutil.which("git"):
        subprocess.run(["git", "init", "-q", str(root)], check=False)
    print(f"New library in {root}. Next: cd {root} && stacks take <topic> /tmp/run-1")
    return 0


def take(lib, topic, run_dir):
    topic = topic.removesuffix(".md")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", topic):
        print(f"topic '{topic}': lowercase letters, digits and hyphens only (e.g. sticky-header)")
        return 2
    run = Path(run_dir)
    run.mkdir(parents=True, exist_ok=True)
    src, dst = lib.card_path(topic), run / "card.md"
    # copy and base hash come from the same bytes, read under the lock: a save by another session
    # cannot slip in between and leave an old copy with the new card's hash
    with lock(lib):
        data = src.read_bytes() if src.exists() else None
        if data is not None:
            dst.write_bytes(data)
            base_sha = hashlib.sha256(data).hexdigest()
        else:
            lang = lib.language if lib.language in TEMPLATES else "en"
            days = ", ".join(f"{k} +{v} days" for k, v in lib.domains.items())
            dst.write_text(TEMPLATES[lang].format(topic=topic, today=dt.date.today(), domains=" | ".join(lib.domains), days=days))
            base_sha = "new"
        (run / ".card-base").write_text(f"{topic}\t{base_sha}\n")
    print(f"{dst}  ({'copy of ' + str(src) if data is not None else 'new card from the template'}; edit it, then: stacks save {run})")
    return 0


def save(lib, run_dir, message=None):
    run = Path(run_dir)
    draft, base = run / "card.md", run / ".card-base"
    if not draft.exists() or not base.exists():
        print(f"No {draft} or {base}: run `stacks take <topic> {run}` first")
        return 2
    topic, base_sha = base.read_text().strip().split("\t")
    fm, _, claims, _ = core.parse_card(draft.read_text())
    if fm.get("topic") != topic:
        print(f"topic in the card '{fm.get('topic')}' is not '{topic}' from `take`")
        return 2
    target = lib.card_path(topic)
    with lock(lib):
        if sha(target) != base_sha:
            print(f"REFUSED: {target} changed since `take` (another session saved it). "
                  f"Take it again into another directory, carry your changes over, save.")
            return 3
        idf = core.identity_fails(lib, target.read_text() if target.exists() else None, draft.read_text())
        for f in idf:
            print("FAIL", f)
        rc = core.gate_card(lib, str(draft), [str(run)])
        if rc or idf:
            print("Card NOT saved: fix the card, never the gate.")
            return rc or 1
        # pages the card cites must outlive the run directory: copy them into the page cache
        sources = {r[1]: r[0] for r in core.read_tsv(run / "sources.tsv") if len(r) >= 2}
        for c in claims:
            f = c.get("file", "")
            if f and (run / f).exists() and not (lib.pages / f).exists():
                cache_put(lib, sources.get(f) or core.source_url(c.get("source", ""))[0], run / f, quiet=True)
        old = {c["id"] for c in core.parse_card(target.read_text())[2] if c["where"] == "Claims"} if target.exists() else set()
        new = {c["id"] for c in claims if c["where"] == "Claims"}
        lib.cards.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(draft, target)
        base.write_text(f"{topic}\t{sha(target)}\n")
        index(lib, quiet=True)
        num = lambda s: int(s[1:]) if s[1:].isdigit() else 0
        added, gone = sorted(new - old, key=num), sorted(old - new, key=num)
        msg = message or (f"card {topic}: {len(new)} claims" + (f", new {' '.join(added)}" if added else "")
                          + (f", to history {' '.join(gone)}" if gone else ""))
        note = ""
        if lib.git and (lib.root / ".git").exists():
            subprocess.run(["git", "-C", str(lib.root), "add", str(lib.cards), str(lib.index)], check=False)
            r = subprocess.run(["git", "-C", str(lib.root), "commit", "-q", "-m", msg], capture_output=True, text=True)
            note = "" if r.returncode == 0 else f"\n(git: {r.stdout.strip() or r.stderr.strip()})"
        print(f"Saved: {target}\n{msg}{note}")
    return 0


def gate(lib, topic, extra=()):
    p = Path(topic) if topic.endswith(".md") and Path(topic).exists() else lib.card_path(topic.removesuffix(".md"))
    if not p.exists():
        print(f"No card {p}")
        return 2
    return core.gate_card(lib, str(p), extra)


def refs(lib, paths):
    """Check every [[card#cN]] in the given files: live, history or missing. Exit 1 when a link does not resolve."""
    if not paths:
        print("stacks refs <file…>")
        return 2
    bad = 0
    for path in paths:
        p = Path(path)
        if not p.exists():
            print(f"{p}: no such file")
            bad += 1
            continue
        in_code = False
        for i, line in enumerate(p.read_text(errors="ignore").splitlines(), 1):
            if line.lstrip().startswith("```"):
                in_code = not in_code
            if in_code:
                continue  # syntax examples in code blocks are not citations
            for ref in core.REF_RE.findall(re.sub(r"`[^`]*`", " ", line)):
                status, info = core.resolve_ref(lib, ref)
                if status == "live":
                    print(f"{p}:{i}: [[{ref}]] live")
                elif status == "history":
                    print(f"{p}:{i}: [[{ref}]] history ({info})")
                else:
                    print(f"{p}:{i}: [[{ref}]] missing ({info})")
                    bad += 1
    return 1 if bad else 0


def status(lib, on=None):
    today = dt.date.fromisoformat(on) if on else dt.date.today()
    if on:
        print(f"(as of {today})")
    any_stale = False
    for p, fm, sections, live, stale, checked in cards(lib, today):
        if stale:
            any_stale = True
            print(f"{fm.get('topic', p.stem)}: {len(stale)}/{len(live)} past valid-until ({', '.join(stale)}), last checked {checked}")
    if not any_stale:
        print("No claim is past its valid-until date.")
    return 0


def index(lib, quiet=False):
    rows = []
    for p, fm, sections, live, stale, checked in cards(lib):
        state = f"{len(stale)}/{len(live)} past valid-until" if stale else f"{len(live)} claims"
        rows.append(f"- [{fm.get('topic', p.stem)}]({lib.cards.name}/{p.name}) · {fm.get('domain', '?')} · {state} · checked {checked}\n"
                    f"  {fm.get('title', '')}. {fm.get('description', '')}\n"
                    f"  aliases: {', '.join(as_list(fm.get('aliases')))} · projects: {', '.join(as_list(fm.get('projects')))}")
    text = ("# Index of cards\n\nGenerated by `stacks index` from the cards' front matter. Do not edit by hand.\n\n"
            + ("\n".join(rows) if rows else "(no cards yet)") + "\n")
    lib.index.write_text(text)
    if not quiet:
        print(f"{lib.index.name}: {len(rows)} cards")
    return 0


def search(lib, words):
    if not words:
        print("stacks search <words…>")
        return 2
    terms = [fold(w) for w in words]
    hits = []
    for p, fm, sections, live, stale, checked in cards(lib):
        head = fold(" ".join([fm.get("topic", ""), fm.get("title", ""), fm.get("description", ""), *as_list(fm.get("aliases"))]))
        body = fold(p.read_text())
        score = sum(3 * (t in head) + (t in body) for t in terms)
        if score:
            hits.append((score, p, fm, live, stale, checked))
    for score, p, fm, live, stale, checked in sorted(hits, key=lambda h: -h[0]):
        state = f"{len(stale)}/{len(live)} past valid-until" if stale else "all valid"
        print(f"{p}  [{state}, checked {checked}]\n    {fm.get('title', '')}: {fm.get('description', '')}")
    if not hits:
        print("No card. Research the question and write one.")
    return 0 if hits else 1


def fetched_on(name, path):
    m = core.STAMP_RE.search(name)
    return dt.date.fromisoformat(m.group(1)) if m else dt.date.fromtimestamp(path.stat().st_mtime)


def sweep(lib, apply=False):
    if not lib.pages.exists():
        print(f"No {lib.pages}")
        return 0
    today = dt.date.today()
    old = [p for p in lib.pages.glob("*") if p.is_file() and p.name != "manifest.tsv"
           and (today - fetched_on(p.name, p)).days > lib.keep_days]
    size = sum(p.stat().st_size for p in old)
    if not apply:
        print(f"{len(old)} pages ({size / 1e6:.1f} MB) older than {lib.keep_days} days would be deleted. Run with --apply.")
        return 0
    with lock(lib):
        for p in old:
            p.unlink()
        keep = {p.name for p in lib.pages.glob("*")}
        if lib.manifest.exists():
            lines = lib.manifest.read_text().splitlines()
            lib.manifest.write_text("\n".join(l for l in lines if l.startswith("url\t") or (l.split("\t")[1:2] and l.split("\t")[1] in keep)) + "\n")
    print(f"Deleted {len(old)} pages ({size / 1e6:.1f} MB) older than {lib.keep_days} days.")
    return 0


def cache_get(lib, url, days=None):
    days = lib.reuse_days if days is None else days
    key, best = core.norm_url(url), None
    for r in core.read_tsv(lib.manifest):
        if len(r) >= 3 and r[0] == key and (lib.pages / r[1]).exists():
            when = dt.datetime.strptime(r[2], "%Y-%m-%d-%H%M")
            if best is None or when > best[0]:
                best = (when, r[1])
    if best and (dt.datetime.now() - best[0]).days <= days:
        return lib.pages / best[1]
    return None


def cache_put(lib, url, path, quiet=False):
    path = Path(path)
    m = core.STAMP_RE.search(path.name)
    stamp = m.group(0)[1:-3] if m else dt.datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d-%H%M")
    lib.pages.mkdir(parents=True, exist_ok=True)
    dst = lib.pages / path.name
    with lock(lib):
        if not dst.exists():
            shutil.copyfile(path, dst)
        if not lib.manifest.exists():
            lib.manifest.write_text("url\tfile\tfetched\toriginal_url\n")
        known = {tuple(r[:2]) for r in core.read_tsv(lib.manifest)}
        if (core.norm_url(url), path.name) not in known:
            with open(lib.manifest, "a") as fh:
                fh.write(f"{core.norm_url(url)}\t{path.name}\t{stamp}\t{url}\n")
    if not quiet:
        print(dst)
    return 0


# ---------- fetch: a swappable part ----------
ERROR_PAGE = re.compile(r"server inaccessibility|503 service (temporarily )?unavailable|service temporarily unavailable|"
                        r"502 bad gateway|504 gateway time-?out|^#* *access denied|request rejected|"
                        r"the requested url was rejected|attention required.*cloudflare|just a moment\.\.\.", re.I | re.M)
UA = "stacks/0.1 (research cards; +https://github.com/)"


class _Text(HTMLParser):
    """HTML -> readable text. Good enough to quote from; swap in a real crawler with the command adapter."""
    SKIP = {"script", "style", "noscript", "template", "svg", "head"}
    BLOCK = {"p", "div", "section", "article", "li", "tr", "br", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote",
             "pre", "table", "ul", "ol", "dd", "dt", "header", "footer", "main", "nav", "figure", "figcaption"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.skip, self.title = [], 0, ""
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self._in_title = True
        if tag in self.SKIP:
            self.skip += 1
        elif tag in self.BLOCK:
            self.out.append("\n\n" + ("#" * int(tag[1]) + " " if re.fullmatch(r"h[1-6]", tag) else "- " if tag == "li" else ""))

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if tag in self.SKIP and self.skip:
            self.skip -= 1
        elif tag in self.BLOCK:
            self.out.append("\n\n")

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self.skip:
            self.out.append(data)

    def text(self):
        t = re.sub(r"[ \t\r\f\v]+", " ", "".join(self.out))
        t = re.sub(r" ?\n ?", "\n", t)
        return (f"# {self.title.strip()}\n\n" if self.title.strip() else "") + re.sub(r"\n{3,}", "\n\n", t).strip() + "\n"


def _builtin_fetch(url, out):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,application/pdf;q=0.9,*/*;q=0.8"})
    with urllib.request.urlopen(req, timeout=60) as r:
        ctype = r.headers.get("Content-Type", "")
        data = r.read(30_000_000)
        charset = r.headers.get_content_charset() or "utf-8"
    if "application/pdf" in ctype or re.search(r"\.pdf($|\?)", url):
        if not shutil.which("pdftotext"):
            raise RuntimeError("a PDF needs `pdftotext` (poppler) on the PATH")
        tmp = out.with_suffix(".pdf")
        tmp.write_bytes(data)
        subprocess.run(["pdftotext", "-layout", str(tmp), str(out)], check=True)
        tmp.unlink()
        return
    text = data.decode(charset, errors="replace")
    if "html" in ctype or re.search(r"<html|<body|<div", text[:5000], re.I):
        p = _Text()
        p.feed(text)
        text = p.text()
    out.write_text(text)


def fetch(lib, run_dir, url, slug):
    """Save one source verbatim with the retrieval time in its name and record it in sources.tsv."""
    run = Path(run_dir)
    run.mkdir(parents=True, exist_ok=True)
    src = run / "sources.tsv"
    if not src.exists():
        src.write_text("url\tfile\tfetched\n")
    reuse = int(os.environ.get("STACKS_REUSE_DAYS", lib.reuse_days))
    cached = cache_get(lib, url, reuse) if reuse > 0 else None
    if cached:
        dst = run / cached.name
        if not dst.exists():
            shutil.copyfile(cached, dst)
        ts = core.STAMP_RE.search(cached.name)
        ts = cached.name[ts.start() + 1:-3] if ts else ""
        if f"\t{cached.name}\t" not in src.read_text():
            with open(src, "a") as fh:
                fh.write(f"{url}\t{cached.name}\t{ts}\n")
        print(f"{dst} {dst.stat().st_size} B  REUSED from the page cache, fetched {ts} (STACKS_REUSE_DAYS=0 to fetch fresh)")
        return 0
    ts = dt.datetime.now().strftime("%Y-%m-%d-%H%M")
    out = run / f"{slug}-{ts}.md"
    cfg = lib.cfg.get("fetch", {})
    try:
        if cfg.get("adapter", "builtin") == "command":
            cmd = cfg["command"].format(url=shlex.quote(url), out=shlex.quote(str(out)))
            subprocess.run(cmd, shell=True, check=False, timeout=180)
        else:
            _builtin_fetch(url, out)
    except Exception as e:
        print(f"FAIL: {url}: {type(e).__name__}: {e} (not recorded in sources.tsv)", file=sys.stderr)
        out.unlink(missing_ok=True)
        return 1
    size = out.stat().st_size if out.exists() else 0
    if size == 0:
        out.unlink(missing_ok=True)
        print(f"FAIL: nothing saved for {url} (not recorded in sources.tsv)", file=sys.stderr)
        return 1
    # a server error page is not a source: never record or cache it
    if size < 20000 and ERROR_PAGE.search(out.read_text(errors="ignore")[:6000]):
        bad = out.with_suffix(".error.txt")
        out.rename(bad)
        print(f"FAIL: {url} returned a server error or block page (kept as {bad.name}, not recorded, not cached).", file=sys.stderr)
        return 1
    with open(src, "a") as fh:
        fh.write(f"{url}\t{out.name}\t{ts}\n")
    print(f"{out} {size} B")
    if size < 3000:
        print("WARN: under 3 KB. A JavaScript app, a paywall or a consent wall? Read the file before you rely on it. (Not cached.)", file=sys.stderr)
    else:
        cache_put(lib, url, out, quiet=True)
    return 0


# ---------- find: web search, a swappable part ----------
def _get_json(url, headers=None, data=None):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json", **(headers or {})},
                                 data=json.dumps(data).encode() if data is not None else None)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


def find(lib, query, n=10):
    cfg = lib.cfg.get("search", {})
    adapter = cfg.get("adapter", "none")
    q = urllib.parse.quote(query)
    try:
        if adapter == "brave":
            d = _get_json(f"https://api.search.brave.com/res/v1/web/search?q={q}&count={n}",
                          {"X-Subscription-Token": os.environ[cfg.get("key_env", "BRAVE_API_KEY")]})
            rows = [(r.get("title", ""), r.get("url", ""), r.get("description", "")) for r in d.get("web", {}).get("results", [])]
        elif adapter == "exa":
            d = _get_json("https://api.exa.ai/search", {"x-api-key": os.environ[cfg.get("key_env", "EXA_API_KEY")]},
                          {"query": query, "numResults": n})
            rows = [(r.get("title", ""), r.get("url", ""), (r.get("text") or "")[:200]) for r in d.get("results", [])]
        elif adapter == "searxng":
            d = _get_json(f"{cfg['url'].rstrip('/')}/search?q={q}&format=json")
            rows = [(r.get("title", ""), r.get("url", ""), r.get("content", "")) for r in d.get("results", [])[:n]]
        elif adapter == "command":
            return subprocess.run(cfg["command"].format(query=shlex.quote(query)), shell=True).returncode
        else:
            print("No search adapter is configured ([search] adapter in stacks.toml: brave, exa, searxng or command).")
            return 2
    except KeyError as e:
        print(f"stacks find: environment variable {e} is not set")
        return 2
    for title, url, text in rows:
        print(f"{html.unescape(re.sub(r'<[^>]+>', '', title))}\n  {url}\n  {html.unescape(re.sub(r'<[^>]+>', '', text))[:240]}")
    print("\nA search result is not a source: `stacks fetch` the page and quote from the saved file.")
    return 0

"""From a private library to public data: translation files, the privacy scan, the record of a human reading,
and the export. `export` is the only door: the reading room and the MCP server see nothing but its output.

Layout of the publish directory (default: publish/ next to stacks.toml):
  blacklist.txt       topics that are never published, one per line
  private-terms.txt   words that must never appear in public text ("soft: word" = needs an acknowledgement)
  en/<topic>.md       the public-language text of a card, when the library is written in another language
  review/<topic>.md   the reader's notes: what was compared, acknowledged, omitted, excluded
  state/              what was accepted and what was last published (written by the tool)
"""
import datetime as dt, hashlib, json, re, shutil, sys, urllib.parse
from pathlib import Path

from . import core

OMITTED, NOT_PUBLIC = "[omitted]", "[not public]"
HIST_EN = {"replaced": "replaced", "withdrawn": "withdrawn", "moved": "moved"}


def h(obj):
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:20]


def file_sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


class Pub:
    """The publish directory and its settings. Anything unreadable stops the export: closed on error."""
    def __init__(self, lib):
        self.lib = lib
        cfg = lib.cfg.get("publish", {})
        base = lib.cfg_path.parent if lib.cfg_path else lib.root
        self.dir = (base / cfg.get("dir", "publish")).resolve()
        self.translate = bool(cfg.get("translate", False))
        self.source_language = cfg.get("source_language", "")
        # public names: every English file must name the card for the public (`slug:`), and the source-language
        # name of a card never leaves the library
        self.slugs = bool(cfg.get("slugs", False))
        self.long_quote = int(cfg.get("long_quote", 300))
        self.soft_terms = list(cfg.get("soft_terms", []))
        self.usernames = [Path.home().name, *cfg.get("usernames", [])]
        self.site = dict(lib.cfg.get("site", {}))
        self.en, self.review, self.state = self.dir / "en", self.dir / "review", self.dir / "state"

    def lines(self, name):
        p = self.dir / name
        if not p.exists():
            raise SystemExit(f"stacks: {p} is missing. The export stops when it cannot read its privacy lists "
                             f"(create the file, empty if you have nothing to list).")
        return [l.strip() for l in p.read_text().splitlines() if l.strip() and not l.lstrip().startswith("#")]

    def blacklist(self):
        return set(self.lines("blacklist.txt"))

    def holds(self):
        """holds.txt: `topic | reason`, one card per line. A card the reader holds back until its owner decides.
        Unlike the blacklist it is a working list: the reason is shown in every report."""
        p = self.dir / "holds.txt"
        out = {}
        if p.exists():
            for l in p.read_text().splitlines():
                if l.strip() and not l.lstrip().startswith("#"):
                    t, _, why = l.partition("|")
                    out[t.strip()] = why.strip() or "no reason given"
        return out

    def terms(self):
        hard, soft = [], list(self.soft_terms)
        for l in self.lines("private-terms.txt"):
            (soft if l.lower().startswith("soft:") else hard).append(l.split(":", 1)[1].strip() if l.lower().startswith("soft:") else l)
        return hard, soft


# ---------- conclusions as blocks ----------
def blocks(text):
    """Conclusions -> list of {kind: p | ul | ol, items: [markdown]}. A blank line separates blocks."""
    out = []
    for raw in re.split(r"\n\s*\n", text.strip()):
        lines = [l.rstrip() for l in raw.strip().splitlines() if l.strip()]
        if not lines or (len(lines) == 1 and lines[0].startswith("<") and lines[0].endswith(">")):
            continue
        ul = re.compile(r"^\s*[-*]\s+")
        ol = re.compile(r"^\s*\d+[.)]\s+")
        # a lead-in line with its list right under it, no blank line between: a paragraph, then the list
        first = next((i for i, l in enumerate(lines) if ul.match(l) or ol.match(l)), 0)
        if first:
            out.append({"kind": "p", "items": [" ".join(l.strip() for l in lines[:first])]})
            lines = lines[first:]
        for kind, pat in (("ul", ul), ("ol", ol)):
            if pat.match(lines[0]):
                items = []
                for l in lines:
                    if pat.match(l):
                        items.append(pat.sub("", l, count=1).strip())
                    elif items:
                        items[-1] += " " + l.strip()
                out.append({"kind": kind, "items": items})
                break
        else:
            out.append({"kind": "p", "items": [" ".join(l.strip() for l in lines)]})
    return out


def block_text(b):
    return "\n".join(b["items"])


SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
ANYREF = re.compile(r"\[\[([a-z0-9][a-z0-9-]*)(#c\d+)?\]\]")
REFGROUP = re.compile(r"\[\[[a-z0-9][a-z0-9-]*#c\d+\]\]|(?<!\[)\[[^\[\]]*\bc\d+\b[^\[\]]*\](?!\])|" + re.escape(NOT_PUBLIC))


def ext_refs(text):
    return set(core.REF_RE.findall(text))


# ---------- the language of a quote ----------
EN_STOP = set("the of and to in is that for it as with was on are be by this which or from at an not have has "
              "can will may must should their its if when than more no all any each only also been were these".split())
OTHER_STOP = set("i w z na nie się że do jest to od dla przez lub oraz który której jako po przy bez są być "
                 "der die das und ist nicht mit von den dem ein eine zu auf für sich des im wird "
                 "le la les des et est un une du en que qui dans pour pas sur au ce il ne se "
                 "de het een van en dat op te zijn voor niet met ook als bij worden "
                 "och att det som en är av för på med den har inte till ett om "
                 "el los las y es por con para una del se no su al lo como más pero sus".split())


def looks_english(q):
    words = re.findall(r"[^\W\d_]+", q.lower())
    if not words:
        return True
    marks = len(re.findall(r"[ąćęłńóśźżäöüßàâçéèêëîïôûùœæåøñíáúõãìòčšžřěůőű]", q.lower()))
    en = sum(w in EN_STOP for w in words)
    other = sum(w in OTHER_STOP for w in words)
    if marks >= 2 or marks * 12 > len(words):
        return False
    return en >= other


# ---------- translation files ----------
def read_notes(pub, topic):
    """review/<topic>.md -> {reviewed, names_ok, compared, ack: {key: why}, omit: [...], exclude: {cN: why}}."""
    p = pub.review / f"{topic}.md"
    n = {"exists": p.exists(), "reviewed": "", "names_ok": False, "compared": False, "ack": {}, "omit": [], "exclude": {}}
    if not p.exists():
        return n
    for line in p.read_text().splitlines():
        m = re.match(r"^\s*([a-z ]+):\s*(.*)$", line)
        if not m:
            continue
        k, v = m.group(1).strip(), m.group(2).strip()
        key, _, why = (x.strip() for x in v.partition("|"))
        if k == "reviewed":
            n["reviewed"] = v
        elif k == "names ok":
            n["names_ok"] = v.lower().startswith("yes")
        elif k == "compared":
            n["compared"] = v.lower().startswith("yes")
        elif k == "ack" and why:
            n["ack"][key] = why
        elif k == "omit" and why:
            n["omit"].append((key, why))
        elif k == "exclude" and why and re.fullmatch(r"c\d+", key):
            n["exclude"][key] = why
    return n


def original_prints(fm, sections, claims):
    """Fingerprints of the original, taken when a translation is accepted. A changed print holds that fragment."""
    cl = {}
    for c in claims:
        cl[c["id"]] = {"core": h([c["claim"], c.get("quote", ""), c.get("source", "")]),
                       "where": c["where"],
                       "mark": h([c.get(k, "") for k in core.HISTORY_KINDS])}
    return {"claims": cl, "blocks": [h(block_text(b)) for b in blocks(sections.get("Conclusions", ""))],
            "head": h([fm.get("title", ""), fm.get("description", "")])}


def translation_init(pub, topic, force=False):
    src = pub.lib.card_path(topic)
    if not src.exists():
        print(f"No card {src}")
        return 2
    dst = pub.en / f"{topic}.md"
    if dst.exists() and not force:
        print(f"{dst} exists (use --force to overwrite)")
        return 1
    fm, sections, claims, _ = core.parse_card(src.read_text())
    out = ["---", f"topic: {topic}", *(["slug: TODO"] if pub.slugs else []), "title: TODO", "description: TODO", "aliases: [TODO]", "---", "",
           "## Conclusions", "",
           "TODO: translate block by block, keep every [cN] and [[card#cN]]; a passage that must stay private becomes [omitted].",
           "", "## Claims", ""]
    for where, title in (("Claims", None), ("History", "## History")):
        if title:
            out += [title, ""]
        for c in claims:
            if c["where"] != where:
                continue
            out += [f"### {c['id']}. TODO", f"- original: {c['claim']}"]
            if not looks_english(c.get("quote", "")):
                out += ["- quote language: TODO", "- paraphrase: TODO (English, no quote marks)"]
            if where == "History":
                out += ["- reason: TODO"]
            out.append("")
    pub.en.mkdir(parents=True, exist_ok=True)
    dst.write_text("\n".join(out))
    print(f"{dst}: skeleton for {len(claims)} claims. The quotes, links and dates always come from the original.")
    return 0


def load_pair(pub, topic):
    """-> (original parse, translation parse or None)."""
    orig = core.parse_card(pub.lib.card_path(topic).read_text())
    p = pub.en / f"{topic}.md"
    return orig, (core.parse_card(p.read_text()) if p.exists() else None)


def structure_fails(pub, topic, orig, en, notes):
    """The translation against the original: same claim ids in the same place, same references in every block of
    the conclusions, no leftovers from the skeleton, a paraphrase for every quote that is not in English."""
    fm, sections, claims, _ = orig
    efm, esec, eclaims, _ = en
    fails = []
    if efm.get("topic") != topic:
        fails.append(f"front matter topic '{efm.get('topic')}' is not '{topic}'")
    for k in ("title", "description", "aliases"):
        if not efm.get(k) or "TODO" in str(efm.get(k)):
            fails.append(f"front matter '{k}' is missing")
    slug = efm.get("slug", "")
    if pub.slugs and not slug:
        fails.append("front matter 'slug' is missing: the name of the card in public addresses")
    if slug and not SLUG.fullmatch(slug):
        fails.append(f"slug '{slug}' is not lower-case words joined by hyphens")
    if slug and slug != topic and (slug in pub.lib.topics() or slug in pub.blacklist()):
        fails.append(f"slug '{slug}' is already the name of another card")
    excluded = set(notes["exclude"])
    o = {c["id"]: c for c in claims}
    e = {c["id"]: c for c in eclaims}
    ids = [c["id"] for c in eclaims]
    for dup in sorted({i for i in ids if ids.count(i) > 1}):
        fails.append(f"{dup}: translated twice")
    for cid in sorted(set(e) - set(o), key=lambda s: int(s[1:])):
        fails.append(f"{cid}: not in the original")
    for cid, c in o.items():
        t = e.get(cid)
        if t is None:
            continue  # a claim added after the translation waits; the export reports it
        if t["where"] != c["where"] and not (t["where"] == "Claims" and c["where"] == "History"):
            fails.append(f"{cid}: is under ## {t['where']} here and under ## {c['where']} in the original")
        if not t["claim"] or "TODO" in t["claim"] or t.get("original"):
            fails.append(f"{cid}: not translated yet (TODO or an 'original' line is left)")
        if cid in excluded:
            continue
        english = looks_english(c.get("quote", ""))
        lang = (t.get("quote language") or "").lower()
        if t.get("paraphrase") and not lang:
            fails.append(f"{cid}: a paraphrase needs '- quote language: xx'")
        if not english and not t.get("paraphrase") and lang != "en":
            fails.append(f"{cid}: the quote does not look English and has no paraphrase (add one, or '- quote language: en')")
        if t.get("paraphrase") and re.search(r'[“”„"«»]', t["paraphrase"]):
            fails.append(f"{cid}: a paraphrase carries no quote marks (a translated quote is a paraphrase)")
        if c["where"] == "History" and t["where"] == "History" and not t.get("reason"):
            fails.append(f"{cid}: History entry without '- reason:'")
    ob, eb = blocks(sections.get("Conclusions", "")), blocks(esec.get("Conclusions", ""))
    if len(ob) != len(eb):
        fails.append(f"conclusions: {len(eb)} blocks here, {len(ob)} in the original (an omitted block stays as a line '{OMITTED}')")
    else:
        for i, (a, b) in enumerate(zip(ob, eb), 1):
            ta, tb = block_text(a), block_text(b)
            ra, rb = core.local_refs(ta) | ext_refs(ta), core.local_refs(tb) | ext_refs(tb)
            if rb - ra:
                fails.append(f"conclusions block {i}: cites {', '.join(sorted(rb - ra))}, which the original block does not")
            if ra - rb and OMITTED not in tb:
                fails.append(f"conclusions block {i}: drops {', '.join(sorted(ra - rb))} without an {OMITTED} marker")
            if "TODO" in tb:
                fails.append(f"conclusions block {i}: TODO left")
    n_omit = esec.get("Conclusions", "").count(OMITTED)
    if n_omit != len(notes["omit"]):
        fails.append(f"{n_omit} {OMITTED} markers but {len(notes['omit'])} 'omit: <where> | <why the rest keeps its meaning>' lines in the notes")
    return fails


MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]


def number_hits(orig, en):
    """Every number of an original claim or block should be in its translation. A difference is a soft hit."""
    fm, sections, claims, _ = orig
    _, esec, eclaims, _ = en
    e = {c["id"]: c for c in eclaims}
    hits = []

    def nums(text):
        return {v for _, vals, _ in core.numbers_in(text) for v in vals}, {tok: vals for tok, vals, _ in core.numbers_in(text)}

    def missing(tok, vals, have, text):
        if vals & have:
            return False
        # "10.11" or "10.11.2026" in a language that writes dates day.month: fine when the translation names that day and month
        m = re.fullmatch(r"(\d{1,2})\.(\d{1,2})(?:\.(\d{4}))?", tok)
        if m and 1 <= int(m.group(1)) <= 31 and 1 <= int(m.group(2)) <= 12:
            month = MONTHS[int(m.group(2)) - 1]
            if re.search(rf"\b{month[:3]}", text) and re.search(rf"(?<![\d.,]){int(m.group(1))}(?![\d.,]\d)", text) and (not m.group(3) or m.group(3) in text):
                return False
        return True
    for c in claims:
        t = e.get(c["id"])
        if not t:
            continue
        text = t["claim"] + " " + t.get("reason", "")
        have, _ = nums(text)
        _, toks = nums(c["claim"])
        for tok, vals in toks.items():
            if missing(tok, vals, have, text):
                hits.append((f"number:{c['id']}:{tok}", f"{c['id']}: number {tok} of the original claim is not in the translation"))
    ob, eb = blocks(sections.get("Conclusions", "")), blocks(esec.get("Conclusions", ""))
    if len(ob) == len(eb):
        for i, (a, b) in enumerate(zip(ob, eb), 1):
            if OMITTED in block_text(b):
                continue
            have, _ = nums(block_text(b))
            _, toks = nums(block_text(a))
            for tok, vals in toks.items():
                if missing(tok, vals, have, block_text(b)):
                    hits.append((f"number:b{i}:{tok}", f"conclusions block {i}: number {tok} of the original is not in the translation"))
    return hits


# ---------- the privacy scan ----------
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b")  # not a package@1.2.3
KEYS = re.compile(r"(?<![A-Za-z0-9])sk-[A-Za-z0-9_-]{20,}|(?<![A-Za-z0-9])gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|xox[baprs]-[A-Za-z0-9-]{10,}|"
                  r"AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{30,}|-----BEGIN [A-Z ]*PRIVATE KEY|eyJ[A-Za-z0-9_-]{15,}\.eyJ[A-Za-z0-9_-]{10,}")
RESERVED_MAIL = re.compile(r"@(?:example\.(?:com|org|net)|localhost)$", re.I)  # the placeholder domains of manuals (RFC 2606): nobody's address
PAGE_FILE = re.compile(r"\b[a-z0-9][a-z0-9-]*-\d{4}-\d{2}-\d{2}-\d{4}\.md\b")
IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){3,7}(?: ?[A-Z0-9]{1,4})?\b")
PHONE = re.compile(r"(?<![\w/.-])\+\d{2}[ -]?\d{3}[ -]?\d{3}[ -]?\d{3}\b")
# A path of this machine: a home directory by name, a folder directly under home, or any path that says where a key lives.
HOME_PATH = re.compile(r"/Users/[A-Za-z]|/home/[a-z]|(?<![\w.])~/[A-Za-z0-9_]|(?<![\w.])~/\S*(?:key|secret|token|credential|passw)|\.config/\S*(?:key|secret|token|credential|passw)", re.I)
# A conventional place where a tool keeps its files on anyone's machine (~/.codex/hooks.json): worth a look, not a secret.
TOOL_PATH = re.compile(r"(?<![\w.])~/\.|\.config/|(?<![\w/])\.env\b|\.claude\b")
MONEY = re.compile(r"\d[\d  .,]*\s?(?:zł|PLN|EUR|USD|GBP|CHF)\b|[$€£]\s?\d|\d\s?[$€£]", re.I)
SECRET_PARAM = re.compile(r"(?i)(token|key|secret|sig|signature|password|passwd|auth|session)")


def payload_strings(card):
    """(where, kind, text) for every string that would go public. kind: prose | quote | url | name."""
    yield "topic", "name", card["topic"]
    for k in ("title", "description"):
        yield k, "prose", card.get(k, "")
    for a in card.get("aliases", []):
        yield "aliases", "prose", a
    for i, b in enumerate(card.get("conclusions", []), 1):
        for it in b.get("items", []):
            yield f"b{i}", "prose", it
    for c in card.get("claims", []) + card.get("history", []):
        cid = c["id"]
        for k in ("claim", "paraphrase", "reason", "author"):
            if c.get(k):
                yield cid, "prose", c[k]
        if c.get("quote"):
            yield cid, "quote", c["quote"]
        if c.get("source_url"):
            yield cid, "url", c["source_url"]
        if c.get("source_text"):
            yield cid, "prose", c["source_text"]
        s = c.get("successor")
        if isinstance(s, dict):
            yield cid, "name", s.get("card", "")


def scan_card(pub, card, black, terms, page_shingles=None):
    """-> (hard, soft). hard: ["where: what"]. soft: [(key, "where: what")]. A hard hit holds the card."""
    hard, soft = [], []
    hard_terms, soft_terms = terms
    users = "|".join(re.escape(u) for u in pub.usernames if u)
    quote_len = own_len = 0
    for where, kind, text in payload_strings(card):
        if not text:
            continue
        variants = [text]
        if kind == "url":
            dec = urllib.parse.unquote(text)
            variants.append(dec)
            u = urllib.parse.urlsplit(text)
            if u.scheme not in ("http", "https"):
                hard.append(f"{where}: source is not an http(s) address: {text[:60]}")
            if u.username or u.password:
                hard.append(f"{where}: credentials in the source address")
            for k, v in urllib.parse.parse_qsl(u.query, keep_blank_values=True):
                if SECRET_PARAM.search(k) and len(v) >= 16:
                    hard.append(f"{where}: source address carries a secret-looking parameter '{k}'")
        for t in variants:
            if any(not RESERVED_MAIL.search(m.group(0)) for m in EMAIL.finditer(t)):
                if kind == "url":
                    # the address of a public mailing-list archive carries the list's own address: a person must look
                    soft.append((f"mail-in-url:{where}", f"{where}: an e-mail address inside the source address: {EMAIL.search(t).group(0)}"))
                else:
                    hard.append(f"{where}: e-mail address")
            if KEYS.search(t):
                hard.append(f"{where}: key or token pattern")
            if PAGE_FILE.search(t):
                hard.append(f"{where}: name of a saved page")
            if re.search(r"(?<![\w-])" + re.escape(pub.lib.pages.name) + "/", t):
                hard.append(f"{where}: path into the page cache")
            if users and re.search(r"(?i)(/Users/|/home/)(" + users + r")\b", t):
                hard.append(f"{where}: local home directory")
            if IBAN.search(t):
                hard.append(f"{where}: IBAN-like number")
            if PHONE.search(t):
                hard.append(f"{where}: phone number")
            for name in black:
                if re.search(r"(?<![\w-])" + re.escape(name) + r"(?![\w-])", t):
                    hard.append(f"{where}: names a blacklisted card")
            for term in hard_terms:
                if re.search(r"(?i)(?<![\w-])" + re.escape(term) + r"(?![\w-])", t):
                    hard.append(f"{where}: private term '{term}'")
            if kind != "url" and (HOME_PATH.search(t) or TOOL_PATH.search(t)):
                home = HOME_PATH.search(t)
                if kind == "quote" and not re.search(r"/Users/[A-Za-z]|/home/[a-z]", t):
                    soft.append((f"path-in-quote:{where}", f"{where}: a path inside a verbatim quote: {(home or TOOL_PATH.search(t)).group(0)}"))
                elif home:
                    hard.append(f"{where}: local path in our own text: {home.group(0)}")
                else:
                    soft.append((f"path:{where}", f"{where}: a tool's file location in our own text: {TOOL_PATH.search(t).group(0)}"))
        if kind == "prose":
            own_len += len(text)
            for term in soft_terms:
                if re.search(r"(?i)(?<![\w-])" + re.escape(term) + r"(?![\w-])", text):
                    soft.append((f"term:{term}", f"{where}: mentions '{term}'"))
            if MONEY.search(text) and (where.startswith("b") or where in ("title", "description")):
                soft.append((f"money:{where}", f"{where}: a sum of money in the conclusions: {MONEY.search(text).group(0)}"))
            if page_shingles:
                words = shingle_words(text)
                for i in range(len(words) - 11):
                    if " ".join(words[i:i + 12]) in page_shingles:
                        soft.append((f"copied:{where}", f"{where}: twelve words in a row also stand in a saved page: “{' '.join(words[i:i + 12])}”"))
                        break
        elif kind == "quote":
            quote_len += len(text)
            if len(text) > pub.long_quote:
                soft.append((f"long-quote:{where}", f"{where}: quote of {len(text)} characters (limit {pub.long_quote})"))
    if quote_len > own_len:
        soft.append(("quote-share", f"quotes are longer ({quote_len} characters) than our own text ({own_len})"))
    seen, uniq = set(), []
    for k, m in soft:
        if (k, m) not in seen:
            seen.add((k, m))
            uniq.append((k, m))
    return sorted(set(hard)), uniq


def shingle_words(text):
    """Words for the copy check: normalised, with punctuation at the edges of each word dropped."""
    return [w for w in (x.strip(".,;:!?()[]\"'") for x in core.norm(text).split()) if w]


def shingles_for(pub, claims, quotes):
    """12-word shingles of the saved pages a card cites, minus the card's own quotes (those may be public)."""
    out, allowed = set(), set()
    for q in quotes:
        w = shingle_words(q)
        allowed.update(" ".join(w[i:i + 12]) for i in range(len(w) - 11))
    for f in {c.get("file") for c in claims if c.get("file")}:
        p = pub.lib.pages / f
        if p.exists():
            w = shingle_words(p.read_text(errors="ignore"))
            out.update(" ".join(w[i:i + 12]) for i in range(len(w) - 11))
    return out - allowed


# ---------- assembling one public card ----------
def host_of(url):
    hn = urllib.parse.urlsplit(url).netloc.lower()
    return hn[4:] if hn.startswith("www.") else hn


def claim_payload(c, t, pending=False):
    """Mechanical fields from the original claim `c`, prose from the translation entry `t` (or from c itself)."""
    url, tier = core.source_url(c.get("source", ""))
    out = {"id": c["id"]}
    if pending:
        return {**out, "pending": True, "checked": c.get("checked", "")[:10], "valid_until": c.get("valid until", "")[:10]}
    out["claim"] = (t or c)["claim"]
    if re.match(r"https?://", url):
        out["source_url"], out["source_host"] = url, host_of(url)
    else:
        out["source_text"] = url
    out.update({"tier": tier, "quote": c.get("quote", ""), "checked": c.get("checked", "")[:10],
                "valid_until": c.get("valid until", "")[:10]})
    author = (t or {}).get("author") or c.get("author")
    if author:
        out["author"] = author
    if t and t.get("paraphrase"):
        out["paraphrase"], out["quote_language"] = t["paraphrase"], t.get("quote language", "")
    return out


def assemble(pub, topic, notes, accepted):
    """-> (card payload, problems). Problems hold the card. Nothing is resolved or scanned yet."""
    (fm, sections, claims, L), en = load_pair(pub, topic)
    problems = []
    excluded = set(notes["exclude"])
    domain = core.DOMAINS_PL.get(fm.get("domain", ""), fm.get("domain", ""))
    card = {"topic": topic, "domain": domain, "created": fm.get("created", ""), "status": "current",
            "waiting": {"claims": 0, "blocks": 0}, "omitted": 0, "excluded": len(excluded)}
    if pub.translate:
        efm, esec, eclaims, _ = en
        et = {c["id"]: c for c in eclaims}
        now = original_prints(fm, sections, claims)
        acc = accepted or {"claims": {}, "blocks": [], "head": ""}
        card.update({"title": efm.get("title", ""), "description": efm.get("description", ""),
                     "aliases": efm.get("aliases", []) if isinstance(efm.get("aliases"), list) else [efm.get("aliases", "")],
                     "source_language": pub.source_language})
        if efm.get("slug"):
            card["slug"] = efm["slug"]
        pending = set()
        live, hist = [], []
        for c in claims:
            cid = c["id"]
            if cid in excluded:
                continue
            t, a, n = et.get(cid), acc["claims"].get(cid), now["claims"][cid]
            if t is None or a is None:
                card["waiting"]["claims"] += 1  # added after the translation: not shown at all
                continue
            if a["core"] != n["core"]:
                pending.add(cid)  # the claim or its evidence changed: never the old sentence with the new quote
                (hist if c["where"] == "History" else live).append(claim_payload(c, None, pending=True))
                continue
            p = claim_payload(c, t)
            if c["where"] == "History":
                hm = core.history_mark(c)
                if not hm:
                    problems.append(f"{cid}: malformed History entry in the original")
                    continue
                kind, date, succ, _ = hm
                p.update({"kind": kind, "date": date})
                if kind == "replaced":
                    p["successor"] = succ
                elif kind == "moved":
                    sc, sid = succ.split("#")
                    p["successor"] = {"card": sc, "id": sid}
                # the reason is prose: shown only if the History entry was translated as it stands now
                p["reason"] = t.get("reason", "") if (a["mark"] == n["mark"] and t["where"] == "History") else ""
                hist.append(p)
            else:
                live.append(p)
        card["claims"], card["history"] = live, hist
        ob, eb = blocks(sections.get("Conclusions", "")), blocks(esec.get("Conclusions", ""))
        out_blocks = []
        same_shape = len(ob) == len(eb) == len(acc["blocks"])
        for i, b in enumerate(ob):
            if not same_shape or acc["blocks"][i] != now["blocks"][i]:
                out_blocks.append({"kind": "pending", "items": []})
                continue
            e = eb[i]
            if block_text(e).strip() == OMITTED:
                out_blocks.append({"kind": "omitted", "items": []})
                card["omitted"] += 1
                continue
            if core.local_refs(block_text(e)) & pending:
                out_blocks.append({"kind": "pending", "items": []})
                continue
            card["omitted"] += block_text(e).count(OMITTED)
            out_blocks.append({"kind": e["kind"], "items": list(e["items"])})
        card["conclusions"] = out_blocks
        card["waiting"]["blocks"] = sum(b["kind"] == "pending" for b in out_blocks)
        if acc.get("head") != now["head"]:
            card["head_changed"] = True
        if card["waiting"]["claims"] or card["waiting"]["blocks"] or pending or card.get("head_changed"):
            card["status"] = "behind"
    else:
        card.update({"title": fm.get("title", ""), "description": fm.get("description", ""),
                     "aliases": fm.get("aliases", []) if isinstance(fm.get("aliases"), list) else [fm.get("aliases", "")]})
        live, hist = [], []
        for c in claims:
            if c["id"] in excluded:
                continue
            p = claim_payload(c, None)
            if c["where"] == "History":
                hm = core.history_mark(c)
                if not hm:
                    problems.append(f"{c['id']}: malformed History entry")
                    continue
                kind, date, succ, reason = hm
                p.update({"kind": kind, "date": date, "reason": re.sub(r"^[\s,]*(bo|because)\s+", "", reason).strip()})
                if kind == "replaced":
                    p["successor"] = succ
                elif kind == "moved":
                    sc, sid = succ.split("#")
                    p["successor"] = {"card": sc, "id": sid}
                hist.append(p)
            else:
                live.append(p)
        card["claims"], card["history"] = live, hist
        card["conclusions"] = [{"kind": b["kind"], "items": list(b["items"])} for b in blocks(sections.get("Conclusions", ""))]
        card["omitted"] = sum(block_text(b).count(OMITTED) for b in card["conclusions"])
    return card, problems, (fm, sections, claims)


def resolve_refs(card, public):
    """Rewrite references against the final set of public claims. `public` is {topic: {claim ids}}.
    Returns sentences that would stand on nothing public (those hold the card)."""
    own = public.get(card["topic"], set())
    orphans = []

    def fix(md):
        def ext(m):
            c, cid = m.group(1).split("#")
            return m.group(0) if cid in public.get(c, set()) else NOT_PUBLIC
        md = core.REF_RE.sub(ext, md)
        # a mention of a whole card, [[card]], is not evidence: it stays when that card is public, and is named no further when it is not
        md = re.sub(r"\[\[([a-z0-9][a-z0-9-]*)\]\]", lambda m: m.group(0) if m.group(1) in public else "a card that is not public", md)

        def loc(m):
            ids = re.findall(r"\bc\d+\b", m.group(1))
            keep = [i for i in ids if i in own]
            return f"[{', '.join(keep)}]" if keep else NOT_PUBLIC
        md = re.sub(r"(?<!\[)\[((?:[^\[\]]*\bc\d+\b[^\[\]]*))\](?![\](])", loc, md)
        # a sentence whose every reference is gone has lost its evidence
        pos = 0
        groups = list(REFGROUP.finditer(md))
        i = 0
        while i < len(groups):
            j = i
            while j + 1 < len(groups) and re.fullmatch(r"[\s,;]*(?:and|or|i|oraz)?[\s,;]*", md[groups[j].end():groups[j + 1].start()]):
                j += 1
            run = [g.group(0) for g in groups[i:j + 1]]
            if all(r == NOT_PUBLIC for r in run):
                orphans.append(md[pos:groups[j].end()].strip()[-160:])
            pos = groups[j].end()
            i = j + 1
        return md
    for b in card["conclusions"]:
        b["items"] = [fix(it) for it in b["items"]]
    for c in card["history"]:
        s = c.get("successor")
        if isinstance(s, dict) and s["id"] not in public.get(s["card"], set()):
            c["successor"] = None
            c["successor_private"] = True
        elif isinstance(s, str) and s not in own:
            c["successor"] = None
    return orphans


def rename(card, names):
    """Give the card and every reference in it the public names. `names` is {name in the library: public name}."""
    sub = lambda text: ANYREF.sub(lambda m: f"[[{names.get(m.group(1), m.group(1))}{m.group(2) or ''}]]", text)
    for b in card["conclusions"]:
        b["items"] = [sub(it) for it in b["items"]]
    for c in card["history"]:
        s = c.get("successor")
        if isinstance(s, dict):
            s["card"] = names.get(s["card"], s["card"])
        if c.get("reason"):
            c["reason"] = sub(c["reason"])
    card["topic"] = names.get(card["topic"], card["topic"])
    card.pop("slug", None)


def card_markdown(card, site):
    """The public card as a card file in the English dialect. Parsed back by the export as its last check."""
    out = ["---", f"topic: {card['topic']}", f"title: {card['title']}", f"description: {card['description']}",
           f"aliases: [{', '.join(card['aliases'])}]", f"domain: {card['domain']}", f"created: {card['created']}",
           f"license: {site.get('cards_license', 'CC BY 4.0')}, {site.get('author', '')}".rstrip(", "),
           f"address: {site.get('url', '').rstrip('/')}/{card['topic']}", "---", "", "## Conclusions", ""]
    for b in card["conclusions"]:
        if b["kind"] == "pending":
            out += ["(This passage waits for translation: the original changed.)", ""]
        elif b["kind"] == "omitted":
            out += ["(A passage is not public.)", ""]
        elif b["kind"] == "p":
            out += [b["items"][0], ""]
        else:
            out += [(f"{i}. " if b["kind"] == "ol" else "- ") + it for i, it in enumerate(b["items"], 1)] + [""]

    def block(c):
        if c.get("pending"):
            return [f"### {c['id']}. (waits for translation: the original changed)", f"- checked: {c['checked']}",
                    f"- valid until: {c['valid_until']}", ""]
        src = c.get("source_url") or c.get("source_text", "")
        rows = [f"### {c['id']}. {c['claim']}", f"- source: {src}" + (f" · {c['tier']}" if c.get("tier") else "")]
        if c.get("author"):
            rows.append(f"- author: {c['author']}")
        rows.append(f"- quote: {c['quote']}")
        if c.get("paraphrase"):
            rows += [f"- quote language: {c.get('quote_language', '')}", f"- paraphrase: {c['paraphrase']}"]
        rows += [f"- checked: {c['checked']}", f"- valid until: {c['valid_until']}"]
        if c.get("kind"):
            why = c.get("reason") or "(reason not yet translated)"
            why = why if re.match(r"(?i)because\b", why) else "because " + why
            s = c.get("successor")
            if c["kind"] == "replaced":
                rows.append(f"- replaced: {c['date']} by {s}, {why}" if s else f"- replaced: {c['date']} by a claim that is not public, {why}")
            elif c["kind"] == "withdrawn":
                rows.append(f"- withdrawn: {c['date']}, {why}")
            else:
                rows.append(f"- moved: {c['date']} to [[{s['card']}#{s['id']}]], {why}" if s else f"- moved: {c['date']} to a card that is not public, {why}")
        return rows + [""]
    out += ["## Claims", ""]
    for c in card["claims"]:
        out += block(c)
    out += ["## History", ""]
    for c in card["history"]:
        out += block(c)
    return "\n".join(out).rstrip() + "\n"


def parity_fails(card, md, original, names=None):
    """The mechanical gate before publication: the public card, parsed back from its own Markdown, carries the
    same claim numbers, the same quotes to the character, the same addresses and the same dates as the original."""
    fm, sections, claims = original
    _, _, pub_claims, _ = core.parse_card(md)
    o = {c["id"]: c for c in claims}
    fails = []
    shown = {c["id"] for c in card["claims"] + card["history"]}
    for c in pub_claims:
        src = o.get(c["id"])
        if src is None:
            fails.append(f"{c['id']}: not in the original")
            continue
        if (c["where"] == "History") != (src["where"] == "History"):
            fails.append(f"{c['id']}: live/History differs from the original")
        if "quote" not in c:
            continue  # a pending placeholder carries dates only
        if c["quote"] != src.get("quote", ""):
            fails.append(f"{c['id']}: quote differs from the original")
        if core.source_url(c.get("source", "")) != core.source_url(src.get("source", "")):
            fails.append(f"{c['id']}: source address or tier differs from the original")
        if c.get("checked") != src.get("checked", "")[:10] or c.get("valid until") != src.get("valid until", "")[:10]:
            fails.append(f"{c['id']}: dates differ from the original")
        if src["where"] == "History":
            a, b = core.history_mark(c), core.history_mark(src)
            if b and (not a or a[0] != b[0] or a[1] != b[1]) and not re.search(r"not public", " ".join(c.get(k, "") for k in core.HISTORY_KINDS)):
                fails.append(f"{c['id']}: History entry differs from the original")
            elif a and b and a[2] != (ANYREF.sub(lambda m: f"[[{(names or {}).get(m.group(1), m.group(1))}{m.group(2) or ''}]]", f"[[{b[2]}]]")[2:-2] if b[0] == "moved" else b[2]):
                fails.append(f"{c['id']}: successor differs from the original")
    if {c["id"] for c in pub_claims} != shown:
        fails.append("the rendered card does not parse back to the same set of claims")
    return fails


# ---------- one card through every gate ----------
def gate_one(pub, topic, black, terms, with_pages=True):
    """-> dict(topic, card or None, reason or None, soft, original). Order: blacklist, translation, structure,
    acceptance. The scan and the reference check run later, on the final payload (see export)."""
    if topic in black:
        return {"topic": topic, "card": None, "reason": "blacklist"}
    held = pub.holds()
    if topic in held:
        return {"topic": topic, "card": None, "reason": "held by the reader: " + held[topic]}
    notes = read_notes(pub, topic)
    accepted = None
    # the card's own gate comes first: a quote that is not verbatim in its saved page is not published as a quote
    lines = []
    core.gate_card(pub.lib, str(pub.lib.card_path(topic)), out=lines.append)
    gate_fails = [l[5:] for l in lines if l.startswith("FAIL ")
                  and not (re.match(r"FAIL (c\d+)[: ]", l) and re.match(r"FAIL (c\d+)[: ]", l).group(1) in notes["exclude"])]
    if gate_fails:
        return {"topic": topic, "card": None, "reason": "card gate: " + "; ".join(gate_fails[:6])}
    if pub.translate:
        if not (pub.en / f"{topic}.md").exists():
            return {"topic": topic, "card": None, "reason": "no English file"}
        # The translation was compared with the original when it was accepted (structure_fails). Since then only the
        # original can have moved; the fingerprints taken at acceptance decide, fragment by fragment, what waits.
        ap = pub.state / "accepted" / f"{topic}.json"
        if not ap.exists():
            return {"topic": topic, "card": None, "reason": "translation not accepted yet (stacks translation accept)"}
        accepted = json.loads(ap.read_text())
        if accepted.get("en_sha") != file_sha(pub.en / f"{topic}.md") or accepted.get("notes_sha") != file_sha(pub.review / f"{topic}.md"):
            return {"topic": topic, "card": None, "reason": "translation or notes changed after acceptance: read again, then accept"}
    card, problems, original = assemble(pub, topic, notes, accepted)
    if problems:
        return {"topic": topic, "card": None, "reason": "; ".join(problems[:6])}
    return {"topic": topic, "card": card, "reason": None, "notes": notes, "original": original}


def soft_unacknowledged(soft, notes):
    ack = notes["ack"]
    return [m for k, m in soft if k not in ack and k.split(":")[0] + ":*" not in ack]


def translation_check(pub, topic, quiet=False):
    """Everything `accept` needs, printed. Returns (ok, lines)."""
    lines = []
    black, terms = pub.blacklist(), pub.terms()
    if topic in black:
        return False, [f"{topic}: on the blacklist"]
    if not pub.lib.card_path(topic).exists():
        return False, [f"{topic}: no such card"]
    notes = read_notes(pub, topic)
    orig, en = load_pair(pub, topic)
    if pub.translate:
        if en is None:
            return False, [f"{topic}: no English file in {pub.en}"]
        lines += ["FAIL " + f for f in structure_fails(pub, topic, orig, en, notes)]
    if not notes["exists"]:
        lines.append(f"FAIL no notes file {pub.review / (topic + '.md')}")
    else:
        for k, msg in (("reviewed", "a 'reviewed: YYYY-MM-DD' line"), ("names_ok", "'names ok: yes' (topic, title, description and aliases give nothing private away)"),
                       ("compared", "'compared: yes' (negation, certainty, numbers, units, scope, exceptions and dates read against the original)")):
            if not notes[k]:
                lines.append(f"FAIL the notes need {msg}")
    if any(l.startswith("FAIL") for l in lines):
        return False, lines
    # scan the card as it would go out, with this translation taken as accepted
    fm, sections, claims, _ = orig
    fake = {"en_sha": "", "notes_sha": "", **original_prints(fm, sections, claims)} if pub.translate else None
    card, problems, original = assemble(pub, topic, notes, fake)
    lines += ["FAIL " + p for p in problems]
    quotes = [c.get("quote", "") for c in claims]
    hard, soft = scan_card(pub, card, black, terms, shingles_for(pub, claims, quotes))
    if pub.translate:
        soft += number_hits(orig, en)
    lines += ["FAIL " + x for x in hard]
    left = soft_unacknowledged(soft, notes)
    lines += ["FAIL needs 'ack: " + k + " | <why this is fine>' in the notes -- " + m for k, m in soft if m in left]
    lines += [f"note acknowledged: {m}" for k, m in soft if m not in left]
    md = card_markdown(card, pub.site)
    lines += ["FAIL " + f for f in parity_fails(card, md, original)]
    return not any(l.startswith("FAIL") for l in lines), lines


def translation_accept(pub, topic):
    ok, lines = translation_check(pub, topic)
    for l in lines:
        print(l)
    if not ok:
        print(f"{topic}: NOT accepted")
        return 1
    fm, sections, claims, _ = core.parse_card(pub.lib.card_path(topic).read_text())
    rec = {"topic": topic, "accepted": str(dt.date.today()),
           "en_sha": file_sha(pub.en / f"{topic}.md") if pub.translate else "",
           "notes_sha": file_sha(pub.review / f"{topic}.md"), **original_prints(fm, sections, claims)}
    (pub.state / "accepted").mkdir(parents=True, exist_ok=True)
    (pub.state / "accepted" / f"{topic}.json").write_text(json.dumps(rec, indent=1, ensure_ascii=False) + "\n")
    print(f"{topic}: accepted ({len(claims)} claims)")
    return 0


# ---------- export ----------
def export(pub, out_dir, release=False, today=None, quiet=False):
    """Build the public data set in an empty directory. Returns the report (also written to state/last-export.json)."""
    today = today or dt.date.today()
    out = Path(out_dir)
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"stacks export: {out} is not empty. Export always starts from an empty directory, "
                         f"so nothing from an earlier edition can ride along.")
    black, terms = pub.blacklist(), pub.terms()
    results = {t: gate_one(pub, t, black, terms) for t in pub.lib.topics()}
    held = {t: r["reason"] for t, r in results.items() if r["card"] is None}
    cards = {t: r for t, r in results.items() if r["card"] is not None}
    pristine = {t: json.dumps(r["card"], ensure_ascii=False) for t, r in cards.items()}
    slug_of = {t: r["card"].get("slug") or t for t, r in cards.items()}
    everyone = set(pub.lib.topics())
    taken = {}
    for t in sorted(cards):
        s = slug_of[t]
        if s in taken or s in black or (s != t and s in everyone):
            held[t] = f"its public name '{s}' is already the name of another card"
            del cards[t]
        else:
            taken[s] = t
    # scan what would really go out; a card that falls out changes what the others may link to, so repeat until stable
    while True:
        public = {t: {c["id"] for c in r["card"]["claims"] + r["card"]["history"] if not c.get("pending")} for t, r in cards.items()}
        dropped = False
        for t in sorted(cards):
            r = cards[t]
            r["card"] = json.loads(pristine[t])
            orphans = resolve_refs(r["card"], public)
            names = {x: slug_of[x] for x in cards}
            rename(r["card"], names)
            fm, sections, claims = r["original"]
            hard, soft = scan_card(pub, r["card"], black, terms, shingles_for(pub, claims, [c.get("quote", "") for c in claims]))
            if pub.slugs:
                # a card is known to the public by its slug only: the name it has in the library does not go out
                inside = everyone - set(names.values())
                for where, kind, text in payload_strings(r["card"]):
                    if kind != "url":
                        hard += [f"{where}: names a card by its name in the library" for n in inside
                                 if re.search(r"(?<![\w-])" + re.escape(n) + r"(?![\w-])", text)][:1]
            if pub.translate:
                soft += number_hits((fm, sections, claims, None), core.parse_card((pub.en / f"{t}.md").read_text()))
            left = soft_unacknowledged(soft, r["notes"])
            md = card_markdown(r["card"], pub.site)
            pf = parity_fails(r["card"], md, r["original"], names)
            reason = None
            if hard:
                reason = "privacy scan: " + "; ".join(hard[:6])
            elif left:
                reason = "not acknowledged in the notes: " + "; ".join(left[:6])
            elif orphans:
                reason = "a sentence would stand on nothing public: …" + orphans[0][-110:]
            elif pf:
                reason = "public card differs from the original: " + "; ".join(pf[:6])
            if reason:
                held[t] = reason
                del cards[t]
                dropped = True
                break
            r["markdown"] = md
        if not dropped:
            break
    # write
    out.mkdir(parents=True, exist_ok=True)
    (out / "cards").mkdir()
    files = {}

    def write(rel, text):
        (out / rel).write_text(text)
        files[rel] = hashlib.sha256(text.encode()).hexdigest()
    for t in sorted(cards):
        write(f"cards/{slug_of[t]}.json", json.dumps(cards[t]["card"], ensure_ascii=False, indent=1) + "\n")
        write(f"cards/{slug_of[t]}.md", cards[t]["markdown"])
    snapshot = {slug_of[t]: {c["id"]: [c.get("checked", ""), c.get("valid_until", ""), "history" if c.get("kind") else "live"]
                             for c in r["card"]["claims"] + r["card"]["history"] if not c.get("pending")} for t, r in cards.items()}
    changes = feed(pub, snapshot, {slug_of[t]: r["card"]["title"] for t, r in cards.items()}, today, release)
    write("changes.json", json.dumps(changes, ensure_ascii=False, indent=1) + "\n")
    index = {"generated": str(today), "site": pub.site, "source_language": pub.source_language if pub.translate else "",
             "domains": {core.DOMAINS_PL.get(k, k): v for k, v in pub.lib.domains.items()},
             "cards": sorted(slug_of[t] for t in cards)}
    write("index.json", json.dumps(index, ensure_ascii=False, indent=1) + "\n")
    (out / "manifest.json").write_text(json.dumps({"generated": str(today), "files": files}, indent=1) + "\n")
    report = {"generated": str(today), "public": sorted(cards), "names": {t: slug_of[t] for t in sorted(cards)},
              "held": dict(sorted(held.items())),
              "behind": {t: r["card"]["waiting"] for t, r in sorted(cards.items()) if r["card"]["status"] == "behind"},
              "claims": sum(len(r["card"]["claims"]) for r in cards.values()),
              "history": sum(len(r["card"]["history"]) for r in cards.values())}
    pub.state.mkdir(parents=True, exist_ok=True)
    (pub.state / "last-export.json").write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n")
    if not quiet:
        print(f"export: {len(cards)} cards public ({report['claims']} claims, {report['history']} in History), "
              f"{len(held)} held, {len(report['behind'])} behind -> {out}")
        for t, why in sorted(held.items()):
            print(f"  held  {t}: {why}")
        for t, w in report["behind"].items():
            print(f"  behind {t}: {w}")
    return report


def feed(pub, snapshot, titles, today, release):
    """The change feed, made only from the difference between two public editions. Events about cards that are not
    public today are left out, also old ones. A release export stores the new edition and its events."""
    prev_p, log_p = pub.state / "public.json", pub.state / "changes.jsonl"
    prev = json.loads(prev_p.read_text()) if prev_p.exists() else {}
    log = [json.loads(l) for l in log_p.read_text().splitlines() if l.strip()] if log_p.exists() else []
    new = []
    num = lambda s: int(s[1:])
    for t, claims in sorted(snapshot.items()):
        old = prev.get(t)
        if old is None:
            new.append({"kind": "card-published", "card": t, "claims": []})
            continue
        added = sorted(set(claims) - set(old), key=num)
        renewed = sorted((c for c in claims if c in old and claims[c][2] == "live" and old[c][2] == "live" and claims[c][:2] != old[c][:2]), key=num)
        moved = sorted((c for c in claims if c in old and claims[c][2] == "history" and old[c][2] == "live"), key=num)
        for kind, ids in (("claims-added", added), ("claims-renewed", renewed), ("claims-to-history", moved)):
            if ids:
                new.append({"kind": kind, "card": t, "claims": ids})
    for e in new:
        e["date"] = str(today)
        e["id"] = f"{today}-{e['card']}-{e['kind']}"
    if release:
        pub.state.mkdir(parents=True, exist_ok=True)
        prev_p.write_text(json.dumps(snapshot, ensure_ascii=False, sort_keys=True) + "\n")
        known = {e["id"] for e in log}
        with open(log_p, "a") as fh:
            for e in new:
                if e["id"] not in known:
                    fh.write(json.dumps(e, ensure_ascii=False) + "\n")
    known = {e["id"] for e in log}
    events = log + [e for e in new if e["id"] not in known]
    out = []
    for e in events:
        if e["card"] not in snapshot:
            continue
        ids = [c for c in e.get("claims", []) if c in snapshot[e["card"]]]
        if e["kind"] != "card-published" and not ids:
            continue
        out.append({**e, "claims": ids, "title": titles[e["card"]]})
    return sorted(out, key=lambda e: (e["date"], e["card"], e["kind"]), reverse=True)


def scan(pub):
    """Dry run of every gate, without writing data: what would go out, what is held and why."""
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        export(pub, Path(d) / "data")
    return 0

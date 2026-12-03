"""Card format, quote matching and the mechanical gates. Plain code, no model: it rejects, it never fixes.

A card is one Markdown file. Two dialects of field names are read, Polish and English; inside the tool everything
is canonical English. Messages name fields in the card's own dialect, so the author sees the words in the file.
"""
import datetime as dt, json, os, re, sys, tomllib, unicodedata
from pathlib import Path

QUOTE_MIN_WORDS = 4
HTML_TAGS = ("a|abbr|article|aside|b|blockquote|br|button|caption|cite|code|col|colgroup|dd|del|details|div|dl|dt|em|"
             "figcaption|figure|font|footer|form|h[1-6]|header|hr|i|iframe|img|input|ins|label|li|link|main|mark|meta|nav|"
             "ol|p|path|picture|pre|q|s|script|section|small|source|span|strong|style|sub|summary|sup|svg|table|tbody|td|"
             "tfoot|th|thead|time|tr|u|ul")

# ---------- dialects: Polish name -> canonical English name ----------
FM_PL = {"temat": "topic", "tytul": "title", "opis": "description", "aliasy": "aliases", "projekty": "projects",
         "domena": "domain", "utworzona": "created"}
SECTIONS_PL = {"Wnioski": "Conclusions", "Twierdzenia": "Claims", "Historia": "History"}
FIELDS_PL = {"źródło": "source", "plik": "file", "cytat": "quote", "sprawdzone": "checked", "ważne do": "valid until",
             "zastąpione": "replaced", "wycofane": "withdrawn", "przeniesione": "moved", "autor": "author"}
DOMAINS_PL = {"prawo": "law", "inne": "other"}
DRAFT_NAMES = ("card", "karta")
CARD_FIELDS = ("source", "file", "quote", "checked", "valid until")
FM_REQUIRED = ("topic", "title", "description", "aliases", "domain", "created")
HISTORY_KINDS = ("replaced", "withdrawn", "moved")
DEFAULT_DOMAINS = {"ai": 30, "design": 180, "law": 365, "other": 90}
STAMP_RE = re.compile(r"-(\d{4}-\d{2}-\d{2})-\d{4}\.md$")
REF_RE = re.compile(r"\[\[([a-z0-9][a-z0-9-]*#c\d+)\]\]")
HINTS = {
    "pl": {"to_history": "zastąpione: RRRR-MM-DD przez cM, bo …",
           "one_of": "'- zastąpione: RRRR-MM-DD przez cM, bo …', '- wycofane: RRRR-MM-DD, bo …', "
                     "'- przeniesione: RRRR-MM-DD do [[karta#cM]], bo …'"},
    "en": {"to_history": "replaced: YYYY-MM-DD by cM, because …",
           "one_of": "'- replaced: YYYY-MM-DD by cM, because …', '- withdrawn: YYYY-MM-DD, because …', "
                     "'- moved: YYYY-MM-DD to [[card#cM]], because …'"},
}
HISTORY_MARK_RE = re.compile(
    r"^(replaced):\s*(\d{4}-\d{2}-\d{2})\s+(?:przez|by)\s+(c\d+)\b(.*\S)"
    r"|^(withdrawn):\s*(\d{4}-\d{2}-\d{2})\b(.*\b(?:bo|because)\b.*\S)"
    r"|^(moved):\s*(\d{4}-\d{2}-\d{2})\s+(?:do|to)\s+\[\[([a-z0-9][a-z0-9-]*#c\d+)\]\](.*\S)")


class Labels:
    """Field names as the card spells them. Built from what the parser saw."""
    def __init__(self, dialect):
        self.dialect = dialect
        self.back = {}
        if dialect == "pl":
            for table in (FM_PL, SECTIONS_PL, FIELDS_PL):
                self.back.update({v: k for k, v in table.items()})

    def __call__(self, name):
        return self.back.get(name, name)


def norm(s):
    s = unicodedata.normalize("NFKC", s)
    s = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", s)  # markdown links -> text
    # only real HTML tags and comments: a bare "<Press release ...>" in a header is page text
    s = re.sub(r"<!--.*?-->", " ", s, flags=re.S)
    s = re.sub(r"<(?:https?|ftp|mailto):[^<>\s]*>", " ", s, flags=re.I)  # markdown autolinks
    s = re.sub(r"</?(?:" + HTML_TAGS + r")\b[^<>]{0,400}?/?>", " ", s, flags=re.I)
    for a, b in (("’", "'"), ("‘", "'"), ("“", '"'), ("”", '"'), ("„", '"'), ("«", '"'), ("»", '"'),
                 ("–", "-"), ("—", "-"), ("‑", "-"), (" ", " "), (" ", " "), ("…", "...")):
        s = s.replace(a, b)
    s = re.sub(r"[*_`]+", "", s)
    s = re.sub(r"\\([\\`*_{}\[\]()#+\-.!])", r"\1", s)
    return re.sub(r"\s+", " ", s).strip().lower()


def strip_code(md):
    md = re.sub(r"```.*?```", " ", md, flags=re.S)
    return re.sub(r"`[^`\n]*`", " ", md)


def load_sources(d):
    files = {}
    for p in sorted(Path(d).glob("*.md")):
        if p.name == "answer.md" or p.stem in DRAFT_NAMES or p.name.startswith("."):
            continue
        files[p.name] = norm(p.read_text(errors="ignore"))
    return files


def read_tsv(p):
    if not Path(p).exists():
        return []
    rows = [l.rstrip("\n").split("\t") for l in Path(p).read_text().splitlines() if l.strip()]
    return rows[1:] if rows and rows[0][0] in ("url", "id", "vid") else rows


# ---------- quotes ----------
QUOTE_RE = re.compile(r'“([^”]{8,}?)”|„([^”“"]{8,}?)[”“"]|"([^"\n]{8,}?)"|«([^»]{8,}?)»')


def quotes_in(md):
    body = strip_code(md)
    out = []
    for m in QUOTE_RE.finditer(body):
        q = next(g for g in m.groups() if g)
        if len(q.split()) >= QUOTE_MIN_WORDS:
            out.append(q.strip())
    for line in body.splitlines():
        if line.startswith(">") and not line.lstrip("> ").startswith("!"):
            q = line.lstrip("> ").strip()
            if len(q.split()) >= QUOTE_MIN_WORDS:
                out.append(q)
    return out


def find_quote(q, files):
    """A quote may skip text with ... or [...]; every remaining part must be in the same page, verbatim after norm()."""
    parts = [p.strip(" .,;:") for p in re.split(r"\.\.\.|\[\.\.\.\]|\(\.\.\.\)", norm(q))]
    parts = [p for p in parts if len(p.split()) >= 2] or [norm(q)]
    for name, text in files.items():
        if all(p in text for p in parts):
            return name
    return None


# ---------- links ----------
TRACKING = re.compile(r"^(utm_.*|ref|source|fbclid|gclid|dclid|msclkid|mc_cid|mc_eid|_hsenc|_hsmi|igshid|si)$", re.I)


def norm_url(u):
    """One spelling per page: https, no www, no fragment, no tracking params, no trailing slash, lowercase.
    The same function keys the page cache, so a page fetched under utm_ or a slash is found again."""
    from urllib.parse import urlsplit, parse_qsl, urlencode
    u = u.strip().rstrip(".,;:)>]")
    s = urlsplit(u)
    host = s.netloc.lower()
    host = host[4:] if host.startswith("www.") else host
    q = urlencode([(k, v) for k, v in parse_qsl(s.query, keep_blank_values=True) if not TRACKING.match(k)])
    out = f"https://{host}{s.path}" + (f"?{q}" if q else "")
    return out.rstrip("/").lower()


def links_in(md):
    body = strip_code(md)
    urls = re.findall(r"\]\((https?://[^)\s]+)\)", body)
    bare = re.sub(r"\]\((https?://[^)\s]+)\)", "]", body)
    urls += re.findall(r"(?<![(\w])https?://[^\s)>\]\"']+", bare)
    return list(dict.fromkeys(urls))


# ---------- numbers ----------
NUM_RE = re.compile(r"(?<![\w.,/-])(\d{1,3}(?:[   ]\d{3})+|\d+(?:[.,]\d+)*)(?![\w/])")


def canon(tok):
    """All plausible numeric readings of a token ('30,000' -> 30000 and 30.0; '0,44' -> 0.44)."""
    t = re.sub(r"[   ]", "", tok)
    outs = set()
    if re.fullmatch(r"\d{1,3}(,\d{3})+(\.\d+)?", t):
        outs.add(t.replace(",", ""))
    if re.fullmatch(r"\d{1,3}(\.\d{3})+(,\d+)?", t):
        outs.add(t.replace(".", "").replace(",", "."))
    if t.count(",") == 1 and t.count(".") == 0:
        outs.add(t.replace(",", "."))
    if t.count(",") == 0:
        outs.add(t)
    clean = set()
    for o in outs:
        try:
            clean.add(f"{float(o):.6g}")
        except ValueError:
            pass
    return clean


def numbers_in(md):
    body = strip_code(md)
    body = re.sub(r"\]\([^)]*\)", "]", body)
    body = re.sub(r"https?://\S+", " ", body)
    body = re.sub(r"(?m)^\s*\d+[.)]\s", " ", body)  # list numbering
    body = re.sub(r"\b\d{4}-\d{2}-\d{2}(-\d{4})?\b", " ", body)  # ISO dates / file stamps
    out = []
    for m in NUM_RE.finditer(body):
        tok = m.group(1)
        vals = canon(tok)
        if not vals:
            continue
        if all(float(v) <= 10 and float(v).is_integer() for v in vals):
            continue  # small integers: counts, ordinals, too noisy to gate
        ctx = body[max(0, m.start() - 40): m.end() + 40].replace("\n", " ")
        out.append((tok, vals, ctx))
    return out


def source_numbers(files):
    nums = set()
    for text in files.values():
        for m in NUM_RE.finditer(text):
            nums |= canon(m.group(1))
    return nums


# ---------- library configuration ----------
class Lib:
    """Where a library lives and how it is set up. stacks.toml may sit in the library or point at one elsewhere."""
    def __init__(self, cfg=None, cfg_path=None):
        self.cfg = cfg or {}
        self.cfg_path = Path(cfg_path) if cfg_path else None
        lib = self.cfg.get("library", {})
        base = self.cfg_path.parent if self.cfg_path else Path.cwd()
        self.root = (base / Path(lib.get("root", ".")).expanduser()).resolve()
        self.cards = self.root / lib.get("cards", "cards")
        self.pages = self.root / lib.get("pages", "pages")
        self.index = self.root / lib.get("index", "INDEX.md")
        self.manifest = self.pages / "manifest.tsv"
        self.keep_days = int(lib.get("keep_days", 60))
        self.reuse_days = int(lib.get("reuse_days", 14))
        self.language = lib.get("language", "en")
        self.git = bool(lib.get("git", True))
        self.domains = dict(self.cfg.get("domains") or DEFAULT_DOMAINS)

    @classmethod
    def find(cls, explicit=None):
        p = explicit or os.environ.get("STACKS_CONFIG")
        if p:
            p = Path(p).expanduser()
            if not p.exists():
                sys.exit(f"stacks: no config at {p}")
            return cls(tomllib.loads(p.read_text()), p)
        here = Path.cwd().resolve()
        for d in (here, *here.parents):
            if (d / "stacks.toml").exists():
                return cls(tomllib.loads((d / "stacks.toml").read_text()), d / "stacks.toml")
        sys.exit("stacks: no stacks.toml here or above. Run `stacks init <dir>` or pass --config.")

    def domain_days(self, name):
        return self.domains.get(name, self.domains.get(DOMAINS_PL.get(name, name)))

    def card_path(self, topic):
        return self.cards / f"{topic}.md"

    def topics(self):
        return sorted(p.stem for p in self.cards.glob("*.md"))


# ---------- cards ----------
def parse_card(md):
    """-> (front matter, sections, claims, labels), all with canonical English keys.
    Claims live under '## Claims' as '### c1. claim' followed by '- key: value' lines; '## History' holds
    superseded ones. `labels` gives each name back in the card's dialect."""
    fm, body, polish = {}, md, False
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", md, re.S)
    if m:
        body = m.group(2)
        for line in m.group(1).splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                k, v = k.strip(), v.strip()
                polish = polish or k in FM_PL
                fm[FM_PL.get(k, k)] = ([x.strip().strip("'\"") for x in v[1:-1].split(",") if x.strip()]
                                       if v.startswith("[") and v.endswith("]") else v)
    sections = {}
    for sm in re.finditer(r"(?m)^## ([^\n]+)\n(.*?)(?=^## |\Z)", body, re.S):
        name = sm.group(1).strip()
        polish = polish or name in SECTIONS_PL
        sections[SECTIONS_PL.get(name, name)] = sm.group(2)
    claims = []
    for where in ("Claims", "History"):
        for cm in re.finditer(r"(?m)^### (c\d+)\b[.:]?\s*(.*)\n((?:(?!^#{2,3} ).*\n?)*)", sections.get(where, "")):
            c = {"id": cm.group(1), "claim": cm.group(2).strip(), "where": where}
            for fl in re.finditer(r"(?m)^\s*-\s*([^:\n]+):\s*(.*)$", cm.group(3)):
                k = fl.group(1).strip().lower()
                c[FIELDS_PL.get(k, k)] = fl.group(2).strip()
            claims.append(c)
    return fm, sections, claims, Labels("pl" if polish else "en")


def history_mark(c):
    """-> (kind, date, successor or None, reason text) for a History claim, or None when it has no valid mark."""
    marks = [(k, c[k]) for k in HISTORY_KINDS if c.get(k)]
    if len(marks) != 1:
        return None
    k, v = marks[0]
    m = HISTORY_MARK_RE.match(f"{k}: {v}")
    if not m:
        return None
    if m.group(1):
        return "replaced", m.group(2), m.group(3), m.group(4)
    if m.group(5):
        return "withdrawn", m.group(6), None, m.group(7)
    return "moved", m.group(9), m.group(10), m.group(11)


def resolve_ref(lib, ref, own_card=None, own_claims=None):
    """'card#cN' -> (status, info). status: live | history | missing_card | missing_claim.
    A claim in History still resolves (its address never dies); info names its successor."""
    card, cid = ref.split("#", 1)
    L = Labels("en")
    if own_card and card == own_card and own_claims is not None:
        claims = own_claims
    else:
        p = lib.card_path(card)
        if not p.exists():
            return "missing_card", f"no card '{card}' in {lib.cards}"
        _, _, claims, L = parse_card(p.read_text())
    for c in claims:
        if c["id"] == cid:
            if c["where"] == "Claims":
                return "live", c["claim"]
            mark = next((f"{L(k)}: {c[k]}" for k in HISTORY_KINDS if c.get(k)), "no reason recorded")
            return "history", mark
    return "missing_claim", f"card '{card}' has no {cid}"


def identity_fails(lib, old_md, new_md):
    """Claim ids are addresses other files link to. Compare the saved card with the draft:
    no id may vanish, a live claim keeps its wording (new wording = new id, old one to History),
    a History entry never comes back, and every History entry is a full block with a reason."""
    fails = []
    old = {c["id"]: c for c in parse_card(old_md)[2]} if old_md else {}
    _, _, new_claims, L = parse_card(new_md)
    new = {c["id"]: c for c in new_claims}
    H, hint = L("History"), HINTS[L.dialect]
    ws = lambda s: re.sub(r"\s+", " ", s or "").strip()
    for cid, o in old.items():
        n = new.get(cid)
        if n is None:
            fails.append(f"{cid}: id vanished. Ids are never deleted: move the whole block to ## {H} with a reason")
            continue
        if o["where"] == "History" and n["where"] != "History":
            fails.append(f"{cid}: back from {H}. A superseded claim stays there; a new claim gets a new id")
        if ws(o["claim"]) != ws(n["claim"]):
            fails.append(f"{cid}: wording changed. New wording = new id; move {cid} to ## {H} ({hint['to_history']})")
    live = {c["id"] for c in new_claims if c["where"] == "Claims"}
    for c in new_claims:
        if c["where"] != "History":
            continue
        cid = c["id"]
        missing = [L(f) for f in CARD_FIELDS if not c.get(f)]
        if missing:
            fails.append(f"{cid} ({H}): incomplete block, missing {', '.join(missing)}. Move the whole block, not just the title")
        marks = [f"{L(k)}: {c[k]}" for k in HISTORY_KINDS if c.get(k)]
        if len(marks) != 1:
            fails.append(f"{cid} ({H}): needs exactly one of {hint['one_of']}")
            continue
        hm = history_mark(c)
        if not hm:
            fails.append(f"{cid} ({H}): malformed '{marks[0][:80]}'")
        elif hm[0] == "replaced" and hm[2] not in live:
            fails.append(f"{cid} ({H}): successor {hm[2]} is not a live claim of this card")
        elif hm[0] == "moved":
            st, info = resolve_ref(lib, hm[2])
            if st != "live":
                fails.append(f"{cid} ({H}): moved to [[{hm[2]}]], which does not resolve to a live claim ({info})")
    return fails


def manifest(lib):
    return {r[1]: r[0] for r in read_tsv(lib.manifest) if len(r) >= 3}  # file -> normalized url


def source_url(source):
    """'https://… · T2' -> ('https://…', 'T2' or None)."""
    parts = source.split("·")[0].strip().split()
    m = re.search(r"·\s*(T[1-4])\b", source)
    return (parts[0] if parts else ""), (m.group(1) if m else None)


def gate_card(lib, card_path, extra_dirs=(), today=None, out=print, tool="stacks gate"):
    """The card gate: fields, dates, every quote verbatim in its saved page, the URL the page was fetched from,
    conclusions that cite only existing claims. Returns 1 on a hard failure."""
    today = today or dt.date.today()
    md = Path(card_path).read_text()
    fm, sections, claims, L = parse_card(md)
    fails, warns, trusted = [], [], 0
    KEEP = lib.keep_days

    for k in FM_REQUIRED:
        if not fm.get(k):
            fails.append(f"FRONTMATTER missing '{L(k)}'")
    stem = Path(card_path).stem
    if fm.get("topic") and stem not in DRAFT_NAMES and fm["topic"] != stem:
        fails.append(f"FRONTMATTER {L('topic')} '{fm['topic']}' differs from the file name '{stem}'")
    if fm.get("domain") and lib.domain_days(fm["domain"]) is None:
        fails.append(f"FRONTMATTER {L('domain')} '{fm['domain']}' is not one of {', '.join(lib.domains)}")
    if "Conclusions" not in sections or "Claims" not in sections:
        fails.append(f"SECTIONS: a card needs '## {L('Conclusions')}' and '## {L('Claims')}'")

    dirs = [lib.pages, *map(Path, extra_dirs)]
    pages = {}
    for d in dirs:
        for p in d.glob("*.md"):
            if p.name not in pages and p.name != "answer.md" and p.stem not in DRAFT_NAMES:
                pages[p.name] = p
    man = manifest(lib)
    for d in extra_dirs:
        for r in read_tsv(Path(d) / "sources.tsv"):
            if len(r) >= 2:
                man.setdefault(r[1], norm_url(r[0]))

    ids = [c["id"] for c in claims]
    for dup in sorted({i for i in ids if ids.count(i) > 1}):
        fails.append(f"{dup}: id used twice ({L('History')} keeps its old ids; new claims get new ones)")
    fails += identity_fails(lib, None, md)  # History blocks complete, one reason each, successor resolves

    cache = {}
    for c in claims:
        if c["where"] != "Claims":
            continue
        cid = c["id"]
        missing = [L(f) for f in CARD_FIELDS if not c.get(f)]
        if not c["claim"]:
            missing.insert(0, "claim text after the id")
        if missing:
            fails.append(f"{cid}: missing {', '.join(missing)}")
            continue
        try:
            checked = dt.date.fromisoformat(c["checked"][:10])
            valid = dt.date.fromisoformat(c["valid until"][:10])
        except ValueError:
            fails.append(f"{cid}: dates must be YYYY-MM-DD ({L('checked')}, {L('valid until')})")
            continue
        if checked > today:
            fails.append(f"{cid}: {L('checked')} {checked} is in the future")
        if valid < today:
            warns.append(f"{cid}: STALE since {valid} -> re-check the source and renew, or move it to ## {L('History')}")
        url, tier = source_url(c["source"])
        if not tier:
            warns.append(f"{cid}: no tier after the URL (· T1 docs/data/paper, T2 vendor or practitioner with data, T3 press/analysis, T4 blog/forum)")
        if len(c["quote"].split()) < QUOTE_MIN_WORDS:
            fails.append(f"{cid}: quote shorter than {QUOTE_MIN_WORDS} words")
        f = c["file"]
        page = pages.get(f)
        if page is None:
            sm = STAMP_RE.search(f)
            fetched = dt.date.fromisoformat(sm.group(1)) if sm else None
            if fetched and (today - fetched).days > KEEP:
                trusted += 1  # page purged by the keep-days rule; the claim stands on its checked date
            else:
                fails.append(f"{cid}: page {f} not in {lib.pages.name}/ or the run dir -> fetch it (pages younger than {KEEP} days must exist)")
            continue
        if f not in cache:
            cache[f] = norm(page.read_text(errors="ignore"))
        if not find_quote(c["quote"], {f: cache[f]}):
            fails.append(f"{cid}: quote not verbatim in {f}")
        if f in man and man[f] != norm_url(url):
            fails.append(f"{cid}: {L('source')} {url} is not the URL {f} was fetched from ({man[f]})")
        elif f not in man:
            warns.append(f"{cid}: {f} has no manifest or sources.tsv entry, so its URL cannot be checked")

    live = {c["id"] for c in claims if c["where"] == "Claims"}
    wn = sections.get("Conclusions", "")
    W = L("Conclusions").upper()
    # [[card#cN]] points at another card (or this one by name); resolve it there, then drop it so the
    # local [cN] parser below never mistakes it for a claim of this card
    own = fm.get("topic") or stem
    for ref in REF_RE.findall(wn):
        status, info = resolve_ref(lib, ref, own_card=own, own_claims=claims)
        if status in ("missing_card", "missing_claim"):
            fails.append(f"{W} cite [[{ref}]]: {info}")
        elif status == "history":
            warns.append(f"{W} cite [[{ref}]], which is in {L('History')}: {info}")
    refs = local_refs(wn)
    for r in sorted(refs - live):
        fails.append(f"{W} cite [{r}], which is not under ## {L('Claims')}")
    if live and not refs:
        warns.append(f"{W} cite no claim: end each sourced sentence with [c1] or [c1, c3]")
    for r in sorted(live - refs):
        warns.append(f"{r}: no sentence in {L('Conclusions')} rests on it (fine for a reference claim)")
    cited = {c.get("file") for c in claims}
    quote_pool = {**{k: cache.get(k) or norm(v.read_text(errors="ignore")) for k, v in pages.items() if k in cited},
                  **{f"_c_{c['id']}": norm(c.get("quote", "")) for c in claims}}
    for q in quotes_in(wn):
        if not find_quote(q, quote_pool):
            fails.append(f"{W} quote not verbatim in its sources: “{q[:120]}” -> own words without quote marks, or quote exactly")

    n = len(live)
    out(f"{tool} {Path(card_path).name}: {n} claims, {trusted} trusted after the {KEEP}-day purge, {len(refs & live)} cited in {L('Conclusions')}")
    for f in fails:
        out("FAIL " + f)
    for w in warns:
        out("WARN " + w)
    out("PASS" if not fails else f"{len(fails)} hard failures")
    return 1 if fails else 0


def local_refs(text):
    """Claim ids cited as [c1] or [c1, c3] in a text, without the [[card#cN]] ones."""
    t = REF_RE.sub(" ", text)
    return set(re.findall(r"\bc\d+\b", " ".join(re.findall(r"\[([^\]]*c\d+[^\]]*)\]", t))))


# ---------- run-dir gates ----------
def check_answer(d, answer=None, out=print):
    ap = Path(answer or Path(d) / "answer.md")
    md = ap.read_text()
    files = load_sources(d)
    if not files:
        out(f"FAIL no saved sources in {d}")
        return 1
    read = {norm_url(r[0]): r[1] for r in read_tsv(Path(d) / "sources.tsv") if r}
    fails, warns = [], []
    qs = quotes_in(md)
    for q in qs:
        if not find_quote(q, files):
            fails.append(f"QUOTE not verbatim in any saved source: “{q[:140]}”  -> quote the original wording, or drop the quote marks and paraphrase")
    ls = links_in(md)
    for u in ls:
        if norm_url(u) not in read:
            fails.append(f"LINK never fetched and saved: {u}  -> fetch it and check it says what you cite, or drop the link")
    snums = source_numbers(files)
    ns = numbers_in(md)
    seen = set()
    for tok, vals, ctx in ns:
        if vals & snums or tok in seen:
            continue
        seen.add(tok)
        warns.append(f"NUMBER {tok} appears in no saved source: …{ctx.strip()}…  -> cite it, or say it is computed / local / unconfirmed")
    out(f"stacks check: {len(qs)} quotes, {len(ls)} links, {len(ns)} numbers against {len(files)} saved sources")
    for f in fails:
        out("FAIL " + f)
    for w in warns:
        out("WARN " + w)
    out("PASS" if not fails else f"{len(fails)} hard failures")
    return 1 if fails else 0


def load_claims(d):
    rows = read_tsv(Path(d) / "claims.tsv")
    return [dict(zip(("id", "claim", "file", "quote"), r)) for r in rows if len(r) >= 4]


def check_claims(d, out=print):
    files = load_sources(d)
    claims = load_claims(d)
    bad = 0
    for c in claims:
        text = files.get(c["file"])
        if text is None:
            out(f"FAIL {c['id']}: file {c['file']} not in run dir")
            bad += 1
        elif not find_quote(c["quote"], {c["file"]: text}):
            other = find_quote(c["quote"], files)
            out(f"FAIL {c['id']}: quote not verbatim in {c['file']}" + (f" (found in {other})" if other else ""))
            bad += 1
    out(f"stacks claims: {len(claims)} claims, {bad} failing")
    return 1 if bad else 0


def claim_state(checked, valid_until, on, history=False):
    """The one rule for a claim's state on day `on`. Shared test vectors: tests/states.json (the site uses them too)."""
    if history:
        return "history"
    if on < checked:
        return "not_yet_checked"
    return "valid" if on <= valid_until else "unchecked"

"""stacks: research cards whose every claim carries a source, a verbatim quote and a valid-until date.

Library
  stacks init <dir>                     start a new library
  stacks take <topic> <run-dir>         copy a card (or a fresh template) to <run-dir>/card.md
  stacks save <run-dir> [-m message]    gate the edited card, write it, rebuild the index, commit
  stacks gate <topic | file.md>         run the card gate on a card in place
  stacks status [--on YYYY-MM-DD]       claims past their valid-until date, card by card
  stacks refs <file…>                   every [[card#cN]] in the files: live, history or missing
  stacks index                          rebuild INDEX.md from the cards
  stacks search <words…>                cards that match
  stacks sweep [--apply]                delete saved pages older than keep_days

Research run (a directory of saved pages)
  stacks fetch <run-dir> <url> <slug>   save one page verbatim, with the retrieval time in its name
  stacks find <query…>                  web search through the configured adapter
  stacks claims <run-dir>               every quote in claims.tsv is verbatim in its saved page
  stacks check <run-dir> [answer.md]    quotes, links and numbers of an answer against the saved pages
  stacks panel decoy|verify|score <run-dir>   optional: measure a judge with planted false claims

Publishing
  stacks translation init|check|accept <topic>   the public-language text of a card and its reading record
  stacks scan                           dry run of every publication gate: what goes out, what is held, why
  stacks export --out <dir> [--release] the public data set for the reading room and the MCP server
  stacks build [--out <dir>]            export, then build the reading room (needs Node)
  stacks serve [--data <dir>]           run the reading room and the MCP server locally

Options: --config <stacks.toml> (or STACKS_CONFIG; default: stacks.toml here or above).
"""
import os, subprocess, sys
from pathlib import Path

from . import core, lib as L, panel, publish

SITE = Path(__file__).resolve().parent.parent / "site"


def opt(a, name, default=None):
    if name in a:
        i = a.index(name)
        v = a[i + 1] if i + 1 < len(a) else default
        del a[i:i + 2]
        return v
    return default


def flag(a, name):
    if name in a:
        a.remove(name)
        return True
    return False


def node(args, env=None, cwd=SITE):
    if not (SITE / "node_modules").exists():
        subprocess.run(["npm", "install", "--no-audit", "--no-fund"], cwd=SITE, check=True)
    return subprocess.run(args, cwd=cwd, env={**os.environ, **(env or {})}).returncode


def main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv)
    cfg = opt(a, "--config")
    cmd, rest = (a[0], a[1:]) if a else ("", [])
    if cmd in ("", "-h", "--help", "help"):
        print(__doc__)
        return 0 if cmd else 2
    if cmd == "init" and rest:
        return L.init(rest[0])
    if cmd == "claims" and rest:
        return core.check_claims(rest[0])
    if cmd == "check" and rest:
        return core.check_answer(rest[0], rest[1] if len(rest) > 1 else None)
    if cmd == "panel" and len(rest) >= 2 and rest[0] in ("decoy", "score"):
        return panel.decoy(rest[1], int(opt(rest, "--n", 2))) if rest[0] == "decoy" else panel.score(rest[1])
    lib = core.Lib.find(cfg)
    if cmd == "take" and len(rest) == 2:
        return L.take(lib, *rest)
    if cmd == "save" and rest:
        msg = opt(rest, "-m")
        return L.save(lib, rest[0], msg)
    if cmd == "gate" and rest:
        extra = rest[rest.index("--run") + 1:] if "--run" in rest else []
        return L.gate(lib, rest[0], extra)
    if cmd == "status":
        return L.status(lib, opt(rest, "--on"))
    if cmd == "refs":
        return L.refs(lib, rest)
    if cmd == "index":
        return L.index(lib)
    if cmd == "search":
        return L.search(lib, rest)
    if cmd == "sweep":
        return L.sweep(lib, flag(rest, "--apply"))
    if cmd == "fetch" and len(rest) == 3:
        return L.fetch(lib, *rest)
    if cmd == "find" and rest:
        return L.find(lib, " ".join(rest))
    if cmd == "panel" and len(rest) >= 2 and rest[0] == "verify":
        return panel.verify(lib, rest[1])
    pub = publish.Pub(lib)
    if cmd == "translation" and len(rest) >= 2:
        sub, topic = rest[0], rest[1]
        if sub == "init":
            return publish.translation_init(pub, topic, flag(rest, "--force"))
        if sub == "check":
            ok, lines = publish.translation_check(pub, topic)
            print("\n".join(lines + [f"{topic}: {'ready to accept' if ok else 'NOT ready'}"]))
            return 0 if ok else 1
        if sub == "accept":
            return publish.translation_accept(pub, topic)
    if cmd == "scan":
        return publish.scan(pub)
    if cmd == "export":
        out = opt(rest, "--out")
        if not out:
            print("stacks export --out <empty dir> [--release]")
            return 2
        publish.export(pub, out, release=flag(rest, "--release"))
        return 0
    if cmd in ("build", "serve"):
        base = lib.cfg_path.parent if lib.cfg_path else lib.root
        data = Path(opt(rest, "--data") or opt(rest, "--out") or base / "build" / "data").resolve()
        if data.exists() and any(data.iterdir()):
            if not (data / "manifest.json").exists():
                sys.exit(f"stacks {cmd}: {data} is not empty and is not an earlier export (no manifest.json); refusing to replace it")
            import shutil
            shutil.rmtree(data)
        publish.export(pub, data)
        env = {"STACKS_DATA": str(data)}
        theme = (lib.cfg.get("site") or {}).get("theme")
        if theme:
            env["STACKS_THEME"] = str((base / theme).resolve())
        if cmd == "build":
            return node(["npm", "run", "build"], env)
        return node(["npm", "run", "dev"], env)
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())

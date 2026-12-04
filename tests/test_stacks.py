#!/usr/bin/env python3
"""Tests on throwaway copies of the example library. Run: python3 -I tests/test_stacks.py"""
import contextlib, datetime as dt, io, json, re, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from stacks import core, lib as L, publish  # noqa: E402

TODAY = dt.date(2026, 12, 4)


def quiet(fn, *a, **k):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc = fn(*a, **k)
    return rc, buf.getvalue()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="stacks-test-"))
        shutil.copytree(ROOT / "example", self.tmp / "lib")
        self.cfg = self.tmp / "lib" / "stacks.toml"
        self.lib = core.Lib.find(str(self.cfg))
        self.pub = publish.Pub(self.lib)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def card(self, topic):
        return self.lib.card_path(topic)

    def edit(self, topic, old, new, count=1):
        p = self.card(topic)
        s = p.read_text()
        self.assertIn(old, s)
        p.write_text(s.replace(old, new, count))

    def gate(self, topic):
        lines = []
        rc = core.gate_card(self.lib, str(self.card(topic)), today=TODAY, out=lines.append)
        return rc, "\n".join(lines)

    def export(self, **k):
        out = self.tmp / f"data-{len(list(self.tmp.iterdir()))}"
        rep = publish.export(self.pub, out, today=TODAY, quiet=True, **k)
        return rep, out


class Gate(Base):
    def test_example_passes(self):
        for t in self.lib.topics():
            rc, out = self.gate(t)
            self.assertEqual(rc, 0, out)

    def test_quote_not_verbatim(self):
        self.edit("tide-gauge", "The largest difference was 3 centimetres", "The largest difference was 4 centimetres")
        rc, out = self.gate("tide-gauge")
        self.assertEqual(rc, 1)
        self.assertIn("c2: quote not verbatim", out)

    def test_wrong_url_for_page(self):
        self.edit("tide-gauge", "https://harbourboard.portwren.example/tide-gauge · T1", "https://elsewhere.example/gauge · T1")
        rc, out = self.gate("tide-gauge")
        self.assertIn("is not the URL", out)
        self.assertEqual(rc, 1)

    def test_page_missing(self):
        (self.lib.pages / "wren-tide-gauge-2026-11-20-1130.md").unlink()
        rc, out = self.gate("tide-gauge")
        self.assertIn("not in pages/ or the run dir", out)

    def test_old_page_is_trusted(self):
        (self.lib.pages / "wren-lighthouse-2026-09-02-1015.md").unlink()
        rc, out = self.gate("lighthouse-lamp")
        self.assertEqual(rc, 0, out)
        self.assertIn("3 trusted", out)

    def test_conclusions_cite_missing_claim(self):
        self.edit("tide-gauge", "[c4].", "[c4, c9].")
        rc, out = self.gate("tide-gauge")
        self.assertIn("CONCLUSIONS cite [c9]", out)

    def test_conclusions_cite_missing_card(self):
        self.edit("tide-gauge", "[[ferry-timetable#c4]]", "[[no-such-card#c4]]")
        rc, out = self.gate("tide-gauge")
        self.assertEqual(rc, 1)
        self.assertIn("[[no-such-card#c4]]", out)

    def test_short_quote_and_future_date(self):
        self.edit("lighthouse-lamp", "- quote: two white flashes every fifteen seconds", "- quote: two white flashes")
        self.edit("lighthouse-lamp", "- checked: 2026-09-02", "- checked: 2031-01-01")
        rc, out = self.gate("lighthouse-lamp")
        self.assertIn("quote shorter than 4 words", out)
        self.assertIn("is in the future", out)

    def test_polish_dialect_reads_the_same(self):
        s = self.card("tide-gauge").read_text()
        for a, b in (("topic:", "temat:"), ("title:", "tytul:"), ("description:", "opis:"), ("aliases:", "aliasy:"),
                     ("projects:", "projekty:"), ("domain:", "domena:"), ("created:", "utworzona:"),
                     ("## Conclusions", "## Wnioski"), ("## Claims", "## Twierdzenia"), ("## History", "## Historia"),
                     ("- source:", "- źródło:"), ("- file:", "- plik:"), ("- quote:", "- cytat:"),
                     ("- checked:", "- sprawdzone:"), ("- valid until:", "- ważne do:")):
            s = s.replace(a, b)
        self.card("tide-gauge").write_text(s)
        rc, out = self.gate("tide-gauge")
        self.assertEqual(rc, 0, out)
        self.assertIn("cited in Wnioski", out)
        en = core.parse_card((ROOT / "example/cards/tide-gauge.md").read_text())
        pl = core.parse_card(s)
        self.assertEqual(en[2], pl[2])
        self.assertEqual(en[0], pl[0])

    def test_states_table(self):
        for row in json.loads((ROOT / "tests/states.json").read_text()):
            got = core.claim_state(dt.date.fromisoformat(row["checked"]), dt.date.fromisoformat(row["valid_until"]),
                                   dt.date.fromisoformat(row["on"]), row["history"])
            self.assertEqual(got, row["state"], row)


class Identity(Base):
    def draft(self, topic):
        run = self.tmp / "run"
        quiet(L.take, self.lib, topic, str(run))
        return run, run / "card.md"

    def test_vanished_id_changed_wording_back_from_history(self):
        old = self.card("ferry-timetable").read_text()
        gone = re.sub(r"### c7\..*?(?=\n## History)", "", old, flags=re.S)
        self.assertTrue(any("c7: id vanished" in f for f in core.identity_fails(self.lib, old, gone)))
        reworded = old.replace("### c4. Sailings are cancelled", "### c4. Sailings are always cancelled")
        self.assertTrue(any("c4: wording changed" in f for f in core.identity_fails(self.lib, old, reworded)))
        block = re.search(r"### c2\..*", old, re.S).group(0)
        back = old.replace(block, "").replace("## History", block.replace("- replaced:", "- note:") + "\n## History")
        self.assertTrue(any("c2: back from History" in f for f in core.identity_fails(self.lib, old, back)))

    def test_incomplete_history_block(self):
        old = self.card("ferry-timetable").read_text()
        bad = old.replace("- replaced: 2026-11-27 by c6, because", "- replaced: sometime by c6, because")
        self.assertTrue(any("malformed" in f for f in core.identity_fails(self.lib, None, bad)))
        bad = old.replace("- replaced: 2026-11-27 by c6,", "- replaced: 2026-11-27 by c99,")
        self.assertTrue(any("successor c99 is not a live claim" in f for f in core.identity_fails(self.lib, None, bad)))
        bad = re.sub(r"(### c2\..*?)- quote: [^\n]*\n", r"\1", old, flags=re.S)
        self.assertTrue(any("incomplete block" in f for f in core.identity_fails(self.lib, None, bad)))

    def test_save_roundtrip_and_refusal_after_foreign_change(self):
        run, card = self.draft("tide-gauge")
        rc, out = quiet(L.save, self.lib, str(run))
        self.assertEqual(rc, 0, out)
        run2 = self.tmp / "run2"
        quiet(L.take, self.lib, "tide-gauge", str(run2))
        self.edit("tide-gauge", "How far can", "How far could")  # another session saved the card
        rc, out = quiet(L.save, self.lib, str(run2))
        self.assertEqual(rc, 3)
        self.assertIn("REFUSED", out)

    def test_new_card_from_template_needs_filling(self):
        run = self.tmp / "new"
        quiet(L.take, self.lib, "new-topic", str(run))
        rc, out = quiet(L.save, self.lib, str(run))
        self.assertNotEqual(rc, 0)
        self.assertFalse(self.card("new-topic").exists())


class Tools(Base):
    def test_refs(self):
        f = self.tmp / "doc.md"
        f.write_text("[[tide-gauge#c1]] [[ferry-timetable#c2]] [[tide-gauge#c77]] [[nope#c1]]\n```\n[[code#c1]]\n```\n")
        rc, out = quiet(L.refs, self.lib, [str(f)])
        self.assertEqual(rc, 1)
        self.assertEqual(len(re.findall(r"\]\] live", out)), 1)
        self.assertEqual(len(re.findall(r"\]\] history", out)), 1)
        self.assertEqual(len(re.findall(r"\]\] missing", out)), 2)
        self.assertNotIn("code#c1", out)

    def test_status_on_a_day(self):
        _, out = quiet(L.status, self.lib, "2026-11-30")
        self.assertNotIn("ferry-timetable", out)
        _, out = quiet(L.status, self.lib, "2026-12-04")
        self.assertIn("ferry-timetable: 1/6", out)
        self.assertIn("lighthouse-lamp: 3/3", out)

    def test_run_dir_gates(self):
        run = self.tmp / "run"
        run.mkdir()
        shutil.copy(self.lib.pages / "wren-tide-gauge-2026-11-20-1130.md", run)
        (run / "sources.tsv").write_text("url\tfile\tfetched\nhttps://harbourboard.portwren.example/tide-gauge\twren-tide-gauge-2026-11-20-1130.md\t2026-11-20-1130\n")
        (run / "claims.tsv").write_text("id\tclaim\tfile\tquote\nc1\tok\twren-tide-gauge-2026-11-20-1130.md\tread every six minutes\n"
                                        "c2\tbad\twren-tide-gauge-2026-11-20-1130.md\tread every five minutes\n")
        rc, out = quiet(core.check_claims, str(run))
        self.assertEqual(rc, 1)
        self.assertIn("FAIL c2", out)
        self.assertNotIn("FAIL c1", out)
        (run / "answer.md").write_text('The board says "read every six minutes" at https://harbourboard.portwren.example/tide-gauge '
                                       'and "never wrong at all, they say" at https://unread.example/page\n')
        rc, out = quiet(core.check_answer, str(run))
        self.assertEqual(rc, 1)
        self.assertIn("LINK never fetched", out)
        self.assertIn("QUOTE not verbatim", out)
        self.assertEqual(out.count("FAIL"), 2)

    def test_sweep_and_cache(self):
        rc, out = quiet(L.sweep, self.lib)
        self.assertIn("1 pages", out)  # the September page is older than 60 days on any later run
        self.assertTrue(L.cache_get(self.lib, "https://www.portwren.example/ferry/winter-2026/?utm_source=x", days=100000))

    def test_fetch_with_command_adapter_and_error_page(self):
        self.lib.cfg["fetch"] = {"adapter": "command", "command": "printf '# A page\\n\\n%s\\n' \"$(yes word | head -900 | tr '\\n' ' ')\" > {out}"}
        run = self.tmp / "run"
        rc, out = quiet(L.fetch, self.lib, str(run), "https://fresh.example/a", "fresh")
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(core.read_tsv(run / "sources.tsv")), 1)
        self.lib.cfg["fetch"]["command"] = "printf '503 Service Unavailable' > {out}"
        rc, out = quiet(L.fetch, self.lib, str(run), "https://fresh.example/b", "down")
        self.assertEqual(rc, 1)
        self.assertEqual(len(core.read_tsv(run / "sources.tsv")), 1)


class Export(Base):
    def everything(self, out):
        return "\n".join(p.read_text() for p in sorted(out.rglob("*")) if p.is_file())

    def test_plain_export(self):
        rep, out = self.export()
        self.assertEqual(rep["public"], ["ferry-timetable", "lighthouse-lamp", "tide-gauge"])
        self.assertEqual(rep["held"], {"harbour-master-notes": "blacklist"})
        blob = self.everything(out)
        for leak in ("harbour-master", "wren-tide-gauge-2026", '"file"', "projects"):
            self.assertTrue(leak not in blob, f"{leak} leaked")  # no blacklisted card, saved-page name or private field
        card = json.loads((out / "cards/ferry-timetable.json").read_text())
        self.assertEqual(card["history"][0]["successor"], "c6")
        self.assertIn("[[tide-gauge#c3]]", card["conclusions"][1]["items"][0])
        man = json.loads((out / "manifest.json").read_text())
        self.assertEqual(sorted(man["files"]), sorted(str(p.relative_to(out)) for p in out.rglob("*") if p.is_file() and p.name != "manifest.json"))

    def test_export_refuses_a_used_directory(self):
        rep, out = self.export()
        with self.assertRaises(SystemExit):
            publish.export(self.pub, out, today=TODAY, quiet=True)

    def test_a_new_library_can_publish_at_once(self):
        new = self.tmp / "fresh"
        self.assertEqual(quiet(L.init, str(new))[0], 0)
        self.assertTrue((new / "publish" / "blacklist.txt").exists() and (new / "publish" / "private-terms.txt").exists())
        pub = publish.Pub(core.Lib.find(str(new / "stacks.toml")))
        rep = publish.export(pub, self.tmp / "fresh-out", today=TODAY, quiet=True)
        self.assertEqual(rep["public"], [])

    def test_missing_privacy_list_stops_everything(self):
        (self.pub.dir / "blacklist.txt").unlink()
        with self.assertRaises(SystemExit):
            self.export()

    def plant(self, name, body_line, quote_line=None):
        s = self.card("tide-gauge").read_text().replace("topic: tide-gauge", f"topic: {name}")
        s = s.replace("It is a float gauge in a stilling well, read every six minutes [c1].", body_line + " [c1].")
        self.card(name).write_text(s)

    def test_planted_cards_are_held_and_leave_no_trace(self):
        marks = {
            "plant-path": ("Notes are kept in ~/Lab/secret-project/notes.md", "secret-project"),
            "plant-home": ("Copied from /Users/someone/Documents/draft", "/Users/someone"),
            "plant-mail": ("Ask harbour.master@portwren.example for it", "harbour.master@"),
            "plant-term": ("The duty master lives on Saltmarsh Lane", "Saltmarsh"),
            "plant-black": ("See the card harbour-master-notes for more", "harbour-master-notes"),
            "plant-key": ("The feed key is sk-live_abcdefghijklmnopqrstuvwxyz123456", "sk-live_"),
            "plant-page": ("Taken from wren-tide-gauge-2026-11-20-1130.md directly", "wren-tide-gauge-2026"),
            "plant-iban": ("Pay to GB29 NWBK 6016 1331 9268 19 before Friday", "NWBK"),
            "plant-phone": ("Call +44 123 456 789 at night", "+44 123"),
        }
        for name, (line, _) in marks.items():
            self.plant(name, line)
        rep, out = self.export()
        blob = self.everything(out)
        for name, (line, marker) in marks.items():
            self.assertIn(name, rep["held"], name)
            self.assertIn("privacy scan", rep["held"][name])
            self.assertTrue(name not in blob, f"{name} leaked")
            self.assertTrue(marker not in blob, f"marker of {name} leaked")
        self.assertEqual(rep["public"], ["ferry-timetable", "lighthouse-lamp", "tide-gauge"])
        # the reasons stay in the private report, never in the public data
        self.assertTrue("privacy scan" not in blob)

    def test_secret_in_source_url_and_non_http_source(self):
        self.edit("lighthouse-lamp", "https://wrenpoint.example/light · T2", "https://wrenpoint.example/light?token=abcdefghijklmnopqrstuvwx · T2", 1)
        rep, _ = self.export()
        self.assertIn("lighthouse-lamp", rep["held"])
        self.assertIn("card gate", rep["held"]["lighthouse-lamp"])  # the URL no longer matches the saved page, caught first

    def test_soft_hits_need_an_acknowledgement(self):
        self.edit("lighthouse-lamp", "Since 2019 the light is", "The Reading Circle notes that since 2019 the light is")
        rep, _ = self.export()
        self.assertIn("mentions 'Reading Circle'", rep["held"]["lighthouse-lamp"])
        self.pub.review.mkdir(parents=True, exist_ok=True)
        (self.pub.review / "lighthouse-lamp.md").write_text("reviewed: 2026-12-04\nack: term:Reading Circle | the circle is the public author of this library\n")
        rep, _ = self.export()
        self.assertIn("lighthouse-lamp", rep["public"])

    def test_a_list_address_inside_a_source_address_needs_a_look(self):
        card = {"topic": "x", "title": "t", "description": "d", "aliases": [], "conclusions": [], "history": [],
                "claims": [{"id": "c1", "claim": "a", "quote": "q", "source_url": "https://archive.example/keepers@lists.portwren.example/msg1.html"}]}
        hard, soft = publish.scan_card(self.pub, card, set(), ([], []))
        self.assertEqual(hard, [])
        self.assertEqual([k for k, _ in soft], ["mail-in-url:c1"])
        card["claims"][0]["source_url"] = "https://archive.portwren.example/list"
        card["claims"][0]["claim"] = "write to keepers@lists.portwren.example"
        hard, _ = publish.scan_card(self.pub, card, set(), ([], []))
        self.assertEqual(hard, ["c1: e-mail address"])
        card["claims"][0]["claim"] = "the manual's placeholder is username@example.com"   # a reserved domain is nobody's address
        self.assertEqual(publish.scan_card(self.pub, card, set(), ([], []))[0], [])

    def test_a_word_ending_in_sk_is_not_a_key(self):
        self.edit("lighthouse-lamp", "The character did not change:", "See the note a-harness-for-every-task-dynamic-workflows-in-the-lamp-room. The character did not change:")
        rep, _ = self.export()
        self.assertIn("lighthouse-lamp", rep["public"])
        self.edit("lighthouse-lamp", "a-harness-for-every-task-dynamic", "the key sk-abcdefghij0123456789abcd of the")
        rep, _ = self.export()
        self.assertIn("key or token", rep["held"]["lighthouse-lamp"])

    def test_a_package_version_is_not_an_email(self):
        self.edit("lighthouse-lamp", "The character did not change:", "The keeper runs lamp@3.0.0 now. The character did not change:")
        rep, _ = self.export()
        self.assertIn("lighthouse-lamp", rep["public"])
        self.edit("lighthouse-lamp", "lamp@3.0.0", "keeper@portwren.example")
        rep, _ = self.export()
        self.assertIn("e-mail", rep["held"]["lighthouse-lamp"])

    def test_tool_paths_need_a_look_and_key_paths_never_pass(self):
        self.edit("lighthouse-lamp", "The character did not change:", "The keeper's notes sit in ~/.lamp/notes.json. The character did not change:")
        rep, _ = self.export()
        self.assertIn("a tool's file location", rep["held"]["lighthouse-lamp"])
        self.pub.review.mkdir(parents=True, exist_ok=True)
        (self.pub.review / "lighthouse-lamp.md").write_text("reviewed: 2026-12-04\nack: path:* | the documented default location of the lamp tool\n")
        rep, _ = self.export()
        self.assertIn("lighthouse-lamp", rep["public"])
        self.edit("lighthouse-lamp", "~/.lamp/notes.json", "~/.config/lamp/api-key")
        rep, _ = self.export()
        self.assertIn("privacy scan", rep["held"]["lighthouse-lamp"])

    def test_long_quote_and_copied_prose_are_soft_hits(self):
        self.pub.long_quote = 40
        rep, _ = self.export()
        self.assertIn("quote of", " ".join(rep["held"].values()))
        self.pub.long_quote = 300
        self.edit("tide-gauge", "It says nothing about waves,", "The gauge does not record waves. In a northerly gale the water at the ferry berth can stand high, and it says nothing more,")
        self.edit("tide-gauge", "- quote: In a northerly gale the water at the ferry berth can stand up to", "- quote: the water at the ferry berth can stand up to")
        rep, _ = self.export()
        self.assertIn("twelve words in a row", rep["held"]["tide-gauge"])

    def test_excluded_claim_and_orphan_sentence(self):
        self.pub.review.mkdir(parents=True, exist_ok=True)
        (self.pub.review / "tide-gauge.md").write_text("reviewed: 2026-12-04\nexclude: c4 | test\n")
        rep, out = self.export()
        self.assertIn("stand on nothing public", rep["held"]["tide-gauge"])  # the list item rested only on c4
        # ferry-timetable linked to tide-gauge#c3, which is now gone with its card: it is held too
        self.assertIn("ferry-timetable", rep["held"])
        # one of two references goes: the sentence keeps the other and says that one is not public
        self.edit("tide-gauge", "read every six minutes [c1].", "read every six minutes [c1], [c2].")
        (self.pub.review / "tide-gauge.md").write_text("reviewed: 2026-12-04\nexclude: c1 | test\n")
        rep, out = self.export()
        self.assertEqual(rep["held"], {"harbour-master-notes": "blacklist"})
        card = json.loads((out / "cards/tide-gauge.json").read_text())
        self.assertEqual([c["id"] for c in card["claims"]], ["c2", "c3", "c4"])
        self.assertIn("[not public], [c2]", card["conclusions"][0]["items"][0])
        self.assertTrue("installed in 1998" not in (out / "cards/tide-gauge.md").read_text())

    def test_a_card_held_by_the_reader_stays_in(self):
        (self.pub.dir / "holds.txt").write_text("# held until the owner decides\nlighthouse-lamp | names a living person as wrong, without the evidence\n")
        rep, out = self.export()
        self.assertEqual(rep["held"]["lighthouse-lamp"], "held by the reader: names a living person as wrong, without the evidence")
        self.assertTrue("lighthouse-lamp" not in self.everything(out))

    def test_a_lead_in_with_its_list_right_under_it(self):
        b = publish.blocks("Intro [c1].\n\n**What follows.**\n- one [c2]\n- two\n  goes on\n\nLast.")
        self.assertEqual([x["kind"] for x in b], ["p", "p", "ul", "p"])
        self.assertEqual(b[2]["items"], ["one [c2]", "two goes on"])

    def test_a_mention_of_a_whole_card(self):
        self.edit("lighthouse-lamp", "The character did not change:", "See also [[tide-gauge]] and [[harbour-master-notes]]. The character did not change:")
        rep, out = self.export()
        text = json.loads((out / "cards/lighthouse-lamp.json").read_text())["conclusions"][0]["items"][0]
        self.assertIn("See also [[tide-gauge]] and a card that is not public.", text)
        self.assertTrue("harbour-master" not in self.everything(out))

    def test_card_failing_its_own_gate_is_held(self):
        self.edit("tide-gauge", "- quote: The largest difference was 3 centimetres", "- quote: The largest difference was 9 centimetres")
        rep, _ = self.export()
        self.assertIn("card gate: c2: quote not verbatim", rep["held"]["tide-gauge"])

    def test_feed_comes_from_public_editions_only(self):
        rep, out = self.export(release=True)
        ch = json.loads((out / "changes.json").read_text())
        self.assertEqual({e["kind"] for e in ch}, {"card-published"})
        self.assertEqual(len(ch), 3)
        # a renewal, a move to History and a new card that is held
        self.edit("lighthouse-lamp", "- valid until: 2026-12-01", "- valid until: 2027-03-01", 3)
        self.edit("lighthouse-lamp", "- checked: 2026-09-02", "- checked: 2026-12-04", 3)
        shutil.copy(self.lib.pages / "wren-lighthouse-2026-09-02-1015.md", self.lib.pages / "wren-lighthouse-2026-12-04-0900.md")
        self.plant("plant-mail", "Ask harbour.master@portwren.example")
        rep, out = publish.export(self.pub, self.tmp / "d2", today=dt.date(2026, 12, 5), quiet=True, release=True), self.tmp / "d2"
        ch = json.loads((out / "changes.json").read_text())
        kinds = [(e["card"], e["kind"]) for e in ch]
        self.assertIn(("lighthouse-lamp", "claims-renewed"), kinds)
        self.assertTrue("plant-mail" not in json.dumps(ch))
        # withdrawal: the card goes on the blacklist, and its old events leave the feed with it
        with open(self.pub.dir / "blacklist.txt", "a") as fh:
            fh.write("lighthouse-lamp\n")
        rep, out = publish.export(self.pub, self.tmp / "d3", today=dt.date(2026, 12, 6), quiet=True, release=True), self.tmp / "d3"
        self.assertTrue("lighthouse" not in self.everything(out), "withdrawn card still in the data")


class Translation(Base):
    """A library written in Polish, published in English."""
    def setUp(self):
        super().setUp()
        self.lib.cfg["publish"] = {"dir": "publish", "translate": True, "source_language": "pl"}
        self.pub = publish.Pub(self.lib)
        for p in list(self.lib.cards.glob("*.md")):
            if p.stem != "tide-gauge":
                p.unlink()
        s = self.card("tide-gauge").read_text()
        a, b = s.split("## Claims")
        a = a.replace("How far can the Port Wren tide gauge be trusted?", "Na ile można ufać wodowskazowi w Port Wren?")
        a = re.sub(r"## Conclusions.*", "", a, flags=re.S) + (
            "## Conclusions\n\nWodowskaz jest dokładny do kilku centymetrów: największa różnica w 2026 r. to 3 centymetry [c2]. "
            "To wodowskaz pływakowy, odczyt co sześć minut [c1].\n\nNie mierzy fal, a przy sztormie z północy woda przy nabrzeżu "
            "promu stoi do 20 centymetrów wyżej [c3], o ile wieje z północy.\n\n- Odczyty są otwartymi danymi [c4].\n\n")
        b = b.replace("### c1. The harbour gauge is a float gauge in a stilling well, read every six minutes.", "### c1. Wodowskaz portowy jest pływakowy, w studzience, odczyt co sześć minut.")
        b = b.replace("### c2. In the 2026 check the largest difference between the gauge and a survey staff was 3 centimetres.", "### c2. W kontroli 2026 największa różnica między wodowskazem a łatą wyniosła 3 centymetry.")
        b = b.replace("### c3. In a northerly gale the water at the ferry berth can stand up to 20 centimetres above the gauge reading.", "### c3. Przy sztormie z północy woda przy nabrzeżu promu może stać do 20 centymetrów nad odczytem.")
        b = b.replace("### c4. The gauge readings are published as open data under CC BY 4.0.", "### c4. Odczyty są publikowane jako otwarte dane na licencji CC BY 4.0.")
        self.card("tide-gauge").write_text(a + "## Claims" + b)
        self.pub.en.mkdir(parents=True)
        self.pub.review.mkdir(parents=True)
        self.en = self.pub.en / "tide-gauge.md"
        self.en.write_text("""---
topic: tide-gauge
title: How far can the Port Wren tide gauge be trusted?
description: What the gauge is and what it misses.
aliases: [tide gauge, water level]
---

## Conclusions

The gauge is good to a few centimetres: the largest difference in 2026 was 3 centimetres [c2]. It is a float gauge, read every six minutes [c1].

It does not measure waves, and in a northerly gale the water at the ferry berth stands up to 20 centimetres higher [c3], as long as the wind is from the north.

- The readings are open data [c4].

## Claims

### c1. The harbour gauge is a float gauge in a stilling well, read every six minutes.
### c2. In the 2026 check the largest difference between the gauge and a survey staff was 3 centimetres.
### c3. In a northerly gale the water at the ferry berth can stand up to 20 centimetres above the reading.
### c4. The readings are published as open data under CC BY 4.0.
""")
        self.notes = self.pub.review / "tide-gauge.md"
        self.notes.write_text("reviewed: 2026-12-04\nnames ok: yes\ncompared: yes\n")

    def accept(self):
        return quiet(publish.translation_accept, self.pub, "tide-gauge")

    def test_no_english_file_no_publication(self):
        self.en.unlink()
        rep, _ = self.export()
        self.assertEqual(rep["held"]["tide-gauge"], "no English file")

    def test_not_accepted_then_accepted(self):
        rep, _ = self.export()
        self.assertIn("not accepted", rep["held"]["tide-gauge"])
        rc, out = self.accept()
        self.assertEqual(rc, 0, out)
        rep, out = self.export()
        self.assertEqual(rep["public"], ["tide-gauge"])
        card = json.loads((out / "cards/tide-gauge.json").read_text())
        self.assertEqual(card["claims"][1]["claim"], "In the 2026 check the largest difference between the gauge and a survey staff was 3 centimetres.")
        self.assertEqual(card["claims"][1]["quote"], "The largest difference was 3 centimetres and the mean difference was under 1 centimetre.")
        self.assertTrue("Wodowskaz" not in "\n".join(p.read_text() for p in out.rglob("*") if p.is_file()))

    def test_edit_after_acceptance_needs_a_new_reading(self):
        self.accept()
        self.en.write_text(self.en.read_text().replace("good to a few centimetres", "never wrong"))
        rep, _ = self.export()
        self.assertIn("changed after acceptance", rep["held"]["tide-gauge"])

    def check(self):
        ok, lines = publish.translation_check(self.pub, "tide-gauge")
        return ok, "\n".join(lines)

    def test_structure_gate(self):
        s = self.en.read_text()
        for change, expect in (
            (lambda t: t.replace("### c4. The readings are published as open data under CC BY 4.0.\n", "### c9. Extra.\n"), "c9: not in the original"),
            (lambda t: t.replace("[c2]. It is", "[c2, c4]. It is"), "cites c4, which the original block does not"),
            (lambda t: t.replace(" [c1].", "."), "drops c1 without an [omitted] marker"),
            (lambda t: t.replace("- The readings are open data [c4].\n", ""), "blocks here"),
            (lambda t: t.replace("### c3. In a northerly", "### c3. TODO In a northerly"), "c3: not translated yet"),
        ):
            self.en.write_text(change(s))
            ok, out = self.check()
            self.assertFalse(ok)
            self.assertIn(expect, out)
        self.en.write_text(s)
        ok, out = self.check()
        self.assertTrue(ok, out)

    def test_public_name(self):
        """With `slugs` on, the card goes out under the name its English file gives it, and its name in the library stays in."""
        self.pub.slugs = True
        ok, out = self.check()
        self.assertFalse(ok)
        self.assertIn("front matter 'slug' is missing", out)
        s = self.en.read_text()
        for bad, expect in (("Port Wren", "not lower-case words"), ("harbour-master-notes", "already the name of another card")):
            self.en.write_text(s.replace("topic: tide-gauge\n", f"topic: tide-gauge\nslug: {bad}\n"))
            ok, out = self.check()
            self.assertIn(expect, out)
        self.en.write_text(s.replace("topic: tide-gauge\n", "topic: tide-gauge\nslug: port-wren-gauge\n"))
        rc, out = self.accept()
        self.assertEqual(rc, 0, out)
        rep, out = self.export()
        self.assertEqual(rep["names"], {"tide-gauge": "port-wren-gauge"})
        card = json.loads((out / "cards/port-wren-gauge.json").read_text())
        self.assertEqual(card["topic"], "port-wren-gauge")
        self.assertEqual(json.loads((out / "index.json").read_text())["cards"], ["port-wren-gauge"])
        self.assertIn("/port-wren-gauge", (out / "cards/port-wren-gauge.md").read_text())
        self.assertTrue("tide-gauge" not in re.sub(r"https?://[^\s\"]+", "", "\n".join(p.name + p.read_text() for p in out.rglob("*") if p.is_file())))  # the source addresses happen to hold the word
        self.assertEqual(json.loads((out / "changes.json").read_text())[0]["card"], "port-wren-gauge")
        # the library name written out in the English text holds the card
        self.en.write_text(self.en.read_text().replace("It is a float gauge", "It is (see tide-gauge) a float gauge"))
        self.accept()
        rep, _ = self.export()
        self.assertIn("names a card by its name in the library", rep["held"]["tide-gauge"])

    def test_number_parity_is_a_soft_hit(self):
        self.en.write_text(self.en.read_text().replace("up to 20 centimetres higher", "up to 30 centimetres higher"))
        ok, out = self.check()
        self.assertFalse(ok)
        self.assertIn("number 20 of the original is not in the translation", out)

    def test_day_month_dates_are_not_numbers(self):
        self.edit("tide-gauge", "największa różnica w 2026 r. to 3 centymetry [c2].", "największa różnica w kontroli z 10.11 (raport 12.11.2026, 17,5 strony) to 3 centymetry [c2].")
        self.en.write_text(self.en.read_text().replace("the largest difference in 2026 was 3 centimetres [c2].", "the largest difference in the check of 10 November (report of 12 Nov 2026, 17.5 pages) was 3 centimetres [c2]."))
        ok, out = self.check()
        self.assertTrue(ok, out)
        self.en.write_text(self.en.read_text().replace("check of 10 November", "check of 11 November"))
        ok, out = self.check()
        self.assertIn("number 10.11 of the original is not in the translation", out)

    def test_non_english_quote_needs_a_paraphrase(self):
        page = self.lib.pages / "wren-tide-gauge-2026-11-20-1130.md"
        page.write_text(page.read_text() + "\nOdczyty są publikowane jako otwarte dane, jeden plik na miesiąc.\n")
        self.edit("tide-gauge", "- quote: Readings are published as open data under CC BY 4.0, one file per month.", "- quote: Odczyty są publikowane jako otwarte dane, jeden plik na miesiąc.")
        ok, out = self.check()
        self.assertIn("does not look English and has no paraphrase", out)
        self.en.write_text(self.en.read_text().replace("### c4. The readings are published as open data under CC BY 4.0.\n",
                           "### c4. The readings are published as open data under CC BY 4.0.\n- quote language: pl\n- paraphrase: Readings are published as open data, one file a month.\n"))
        ok, out = self.check()
        self.assertTrue(ok, out)

    def test_omission_needs_a_note(self):
        self.en.write_text(self.en.read_text().replace(" It is a float gauge, read every six minutes [c1].", " [omitted]"))
        ok, out = self.check()
        self.assertIn("1 [omitted] markers but 0", out)
        self.notes.write_text(self.notes.read_text() + "omit: block 1, sentence 2 | names the gauge type only; the first sentence stands alone\n")
        ok, out = self.check()
        self.assertTrue(ok, out)

    def test_original_changes_after_acceptance(self):
        """Never the old sentence with new evidence; a claim in History is never shown as live."""
        self.accept()
        self.notes  # unchanged
        # 1. dates only: goes out with the new dates
        self.edit("tide-gauge", "- valid until: 2027-02-18", "- valid until: 2027-05-01")
        rep, out = self.export()
        card = json.loads((out / "cards/tide-gauge.json").read_text())
        self.assertEqual(card["claims"][0]["valid_until"], "2027-05-01")
        self.assertEqual(card["status"], "current")
        # 2. the evidence under c2 changes: the claim and the block that cites it wait
        self.edit("tide-gauge", "- quote: The largest difference was 3 centimetres and the mean difference was under 1 centimetre.", "- quote: the mean difference was under 1 centimetre")
        rep, out = self.export()
        card = json.loads((out / "cards/tide-gauge.json").read_text())
        c2 = next(c for c in card["claims"] if c["id"] == "c2")
        self.assertTrue(c2.get("pending"))
        self.assertNotIn("claim", c2)
        self.assertNotIn("quote", c2)
        self.assertEqual(card["conclusions"][0]["kind"], "pending")
        self.assertEqual(card["status"], "behind")
        blob = "\n".join(p.read_text() for p in out.rglob("*") if p.is_file())
        self.assertTrue("largest difference between the gauge and a survey staff" not in blob)
        # 3. a condition is removed from a conclusions block while its references stay the same
        self.edit("tide-gauge", " [c3], o ile wieje z północy.", " [c3].")
        rep, out = self.export()
        card = json.loads((out / "cards/tide-gauge.json").read_text())
        self.assertEqual(card["conclusions"][1]["kind"], "pending")
        # 4. c4 moves to History: shown there at once, reason waits
        s = self.card("tide-gauge").read_text()
        block = re.search(r"### c4\..*?(?=\n## History)", s, re.S).group(0)
        s = s.replace(block, "").replace("otwartymi danymi [c4]", "otwartymi danymi (wycofane)") + block.strip() + "\n- withdrawn: 2026-12-05, bo dane zamknięto\n"
        self.card("tide-gauge").write_text(s)
        rep, out = self.export()
        self.assertEqual(rep["public"], ["tide-gauge"], rep["held"])
        card = json.loads((out / "cards/tide-gauge.json").read_text())
        self.assertNotIn("c4", [c["id"] for c in card["claims"]])
        self.assertEqual((card["history"][0]["id"], card["history"][0]["kind"], card["history"][0]["reason"]), ("c4", "withdrawn", ""))
        # 5. a new claim without a translation is not shown; the card says one waits
        s = self.card("tide-gauge").read_text().replace("## History", "### c5. Nowe twierdzenie bez tłumaczenia.\n- source: https://harbourboard.portwren.example/tide-gauge · T1\n- file: wren-tide-gauge-2026-11-20-1130.md\n- quote: The gauge does not record waves.\n- checked: 2026-11-20\n- valid until: 2027-02-18\n\n## History")
        self.card("tide-gauge").write_text(s)
        rep, out = self.export()
        card = json.loads((out / "cards/tide-gauge.json").read_text())
        self.assertTrue('"c5"' not in json.dumps(card))
        self.assertEqual(card["waiting"]["claims"], 1)

    def test_parity_gate_catches_a_tampered_payload(self):
        self.accept()
        (fm, sections, claims, _), en = publish.load_pair(self.pub, "tide-gauge")
        acc = json.loads((self.pub.state / "accepted/tide-gauge.json").read_text())
        card, _, original = publish.assemble(self.pub, "tide-gauge", publish.read_notes(self.pub, "tide-gauge"), acc)
        publish.resolve_refs(card, {"tide-gauge": {"c1", "c2", "c3", "c4"}})
        self.assertEqual(publish.parity_fails(card, publish.card_markdown(card, {}), original), [])
        for field, value, expect in (("quote", card["claims"][0]["quote"].replace("six", "síx"), "quote differs"),
                                     ("valid_until", "2027-02-19", "dates differ"),
                                     ("source_url", "https://harbourboard.portwren.example/tide", "source address or tier differs"),
                                     ("tier", "T2", "source address or tier differs")):
            bad = json.loads(json.dumps(card))
            bad["claims"][0][field] = value
            self.assertTrue(any(expect in f for f in publish.parity_fails(bad, publish.card_markdown(bad, {}), original)), field)
        bad = json.loads(json.dumps(card))
        bad["claims"][0]["id"] = "c8"
        self.assertTrue(any("not in the original" in f for f in publish.parity_fails(bad, publish.card_markdown(bad, {}), original)))


if __name__ == "__main__":
    unittest.main(verbosity=1)

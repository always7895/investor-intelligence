"""V16 Serenity lead signals: relay, clause stance, recency, mirror state and oEmbed verification. Synthetic posts, no network."""
from __future__ import annotations
import json, sys, tempfile, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import serenity_signals as serenity  # noqa: E402

FIXTURES = ROOT / "tests/fixtures/serenity"
MAPPING = json.loads((ROOT / "config/serenity-ticker-map-v1.json").read_text(encoding="utf-8"))
NOW = datetime(2026, 10, 18, tzinfo=timezone.utc)
US = {"RELA", "RELB", "MIXA", "MIXB", "OWNA", "OWNB", "REPL", "ESMT", "SOLD", "ADDD", "LTRM", "NOLO", "THES", "SOUT", "NEGA", "NEGB", "THRD", "FLIP", "TRIM", "XXXX", "YYYY"}
REQUIRED_V1_KEYS = {"symbol", "name", "exchange", "currency", "mentions", "bullish", "bearish", "financing_concerns", "intensity", "latest_at", "latest_url", "top_post", "stance"}
def make_post(post_id, text, days_ago, likes=100, now=NOW, **extra):
    return {"id": str(post_id), "text": text, "createdAtISO": (now - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "isRetweet": False, "metrics": {"likes": likes}, "sourceUrl": f"https://x.com/aleabitoreddit/status/{post_id}", **extra}
def archive(posts): return {"source_url": serenity.ARCHIVE_URL, "repository": serenity.ARCHIVE_REPO, "retrieved_at": "2026-10-17T00:00:00Z", "sha256": "0" * 64, "posts": posts}
def build(posts, now=NOW, **kwargs):
    doc = serenity.build_signals(archive(posts), MAPPING, US, now, **kwargs); return {r["symbol"]: r for r in doc["signals"]}, doc

class ClauseAndStanceTests(unittest.TestCase):
    def test_clauses_fixture_relay_reply_mixed_satire_hypothetical_feed_and_trim(self):
        self.assertEqual(serenity.split_clauses("Own $AB. Then sold my $B!\nok"), ["Own $AB", "Then sold my $B", "ok"])
        self.assertEqual(serenity.split_clauses("Revenue $5.6B up in the U.S. Treasury and BRK.B"), ["Revenue $5.6B up in the U.S. Treasury and BRK.B"])
        self.assertEqual((serenity.split_clauses("Sold my $X, added $Y"), serenity.split_clauses("Added $X, $Y and $Z")), (["Sold my $X", "added $Y"], ["Added $X, $Y and $Z"]))
        posts = [make_post(i["id"], i["text"], i["days_ago"], **({"isReply": True} if i.get("isReply") else {})) for i in json.loads((FIXTURES / "posts.json").read_text(encoding="utf-8"))["posts"]]
        rows, doc = build(posts)
        for absent in ("RELA", "RELB", "MIXA"): self.assertNotIn(absent, rows)
        self.assertEqual((doc["relay"]["posts"], self.rows_chk(rows["MIXB"]), rows["OWNA"]["mentions"], rows["OWNB"]["mentions"]), (1, ("BULLISH", 0), 1, 1))
        self.assertEqual((rows["REPL"]["mentions"], rows["REPL"]["reply_mentions"], rows["REPL"]["stance"], rows["3006.TW"]["stance"]), (1, 1, "BULLISH", "BULLISH"))
        self.assertGreater(rows["REPL"]["intensity"], 0); self.assertNotEqual(rows["005930.KS"]["stance"], "BEARISH")
        self.assertEqual((rows["SOLD"]["last_stance"], rows["SOLD"]["stance"], rows["ADDD"]["stance"], rows["LTRM"]["stance"], rows["LTRM"]["bullish"], rows["NOLO"]["stance"]), ("BEARISH", "BEARISH", "BULLISH", "MENTIONED", 0, "BEARISH"))
        self.assertEqual((rows["THES"]["thesis_mentions"], rows["THES"]["stance"], rows["SOUT"]["stance"], rows["NEGA"]["stance"], rows["NEGB"]["stance"], rows["THRD"]["stance"]), (1, "MENTIONED", "BEARISH", "MENTIONED", "MENTIONED", "MENTIONED"))
        self.assertEqual((doc["schema_version"], doc["provenance"]["source_verification"]), (4, "ARCHIVE_ONLY"))
        for r in rows.values():
            self.assertLessEqual(REQUIRED_V1_KEYS, set(r)); self.assertIn(r["stance"], {"BULLISH", "BEARISH", "MENTIONED"}); self.assertIsInstance(r["mentions"], int); self.assertIsInstance(r["intensity"], float)
        cap_r, _ = build([make_post(1, "$XXXX and peers are sold out of capacity for 2027", 2)])
        self.assertEqual((cap_r["XXXX"]["stance"], cap_r["XXXX"]["thesis_mentions"]), ("MENTIONED", 1))
        lst_r, _ = build([make_post(1, "Added $XXXX, $YYYY and $FLIP today", 1)])
        self.assertEqual((lst_r["XXXX"]["stance"], lst_r["YYYY"]["stance"]), ("BULLISH", "BULLISH"))
        sat_r, _ = build([make_post(1, "@someone This is satire about a fund's long $XXXX short $YYYY trade (don't actually take this post seriously).", 2), make_post(2, "Sold my $FLIP /s", 3)])
        self.assertEqual((sat_r["XXXX"]["stance"], sat_r["YYYY"]["stance"], sat_r["FLIP"]["stance"], sat_r["YYYY"]["bearish"], sat_r["YYYY"]["mentions"]), ("MENTIONED", "MENTIONED", "MENTIONED", 0, 1))
        hyp_r, _ = build([make_post(1, "Today I'm writing a weekend guide on how to do DD when shorting $XXXX", 2), make_post(2, "If you're long $YYYY into earnings, size it small", 2), make_post(3, "I'm shorting $FLIP here", 2)])
        self.assertEqual((hyp_r["XXXX"]["stance"], hyp_r["YYYY"]["stance"], hyp_r["FLIP"]["stance"]), ("MENTIONED", "MENTIONED", "BEARISH"))
        feed_r, _ = build([make_post(1, "Tech people in real life: I have shares in $XXXX.\n\nPeople on my X feed/comments:\n\n- Long $YYYY short $FLIP because inverse indicators\n\n- calls on $TRIM\n\nI'm long $THES here", 2), make_post(2, "Everyone on X is bearish on $NEGA: I sold my $SOLD", 3), make_post(3, "People are underestimating $ADDD: I added more", 3)])
        self.assertEqual(([feed_r[s]["stance"] for s in ("XXXX", "YYYY", "FLIP", "TRIM")], feed_r["YYYY"]["mentions"], feed_r["FLIP"]["bearish"], feed_r["THES"]["stance"], feed_r["SOLD"]["stance"], feed_r["ADDD"]["stance"]),
                         (["MENTIONED"] * 4, 1, 0, "BULLISH", "BEARISH", "BULLISH"))
        tr_r, _ = build([make_post(1, "With $XXXX, $YYYY and $FLIP / $THES\nI trimmed down those positions aside from $THES longs", 2), make_post(2, "$NEGA and $NEGB\nI trimmed today", 2)])
        self.assertEqual((tr_r["XXXX"]["last_stance"], tr_r["YYYY"]["last_stance"], tr_r["XXXX"]["stance"], tr_r["XXXX"]["bearish"], tr_r["THES"]["last_stance"], tr_r["FLIP"]["last_stance"], tr_r["NEGA"]["last_stance"]),
                         ("TRIM", "TRIM", "MENTIONED", 1, None, None, None))
    @staticmethod
    def rows_chk(row): return (row["stance"], row["relay_mentions"])

class VerbRecencyMirrorProvenanceTests(unittest.TestCase):
    CASES = [("I sold $XXXX today", "BEARISH"), ("I just sold $XXXX", "BEARISH"), ("we've finally dumped $XXXX", "BEARISH"), ("I closed my $XXXX", "BEARISH"), ("I closed out $XXXX", "BEARISH"),
             ("I scaled out of $XXXX", "BEARISH"), ("I've rotated out of $XXXX", "BEARISH"), ("I'm out of $XXXX", "BEARISH"), ("I scaled back $XXXX", "TRIM"), ("I also took some off $XXXX", "TRIM"),
             ("I doubled down on $XXXX", "BULLISH"), ("I loaded up on $XXXX", "BULLISH"), ("we increased my position in $XXXX", "BULLISH"), ("I raised my stake in $XXXX", "BULLISH"), ("I opened a position in $XXXX", "BULLISH"),
             ("I should have sold $XXXX", None), ("shoulda sold $XXXX", None), ("wish I sold $XXXX", None), ("if only I had dumped $XXXX", None), ("I could have bought more $XXXX", None),
             ("He sold $XXXX", None), ("The fund dumped $XXXX", None), ("closed my $XXXX", None), ("Closed $XXXX at 12", None), ("I sold out of capacity at $XXXX", None), ("I sold covered calls on $XXXX", None),
             ("I sold puts on $XXXX", None), ("I bought puts on $XXXX", "BEARISH"), ("I sold $XXXX puts", None), ("I sold the $XXXX calls", None), ("sold all my $XXXX calls", None),
             ("I sold my $XXXX 150 calls today", None), ("sold all my $XXXX", "BEARISH"), ("I sold $XXXX for cash", "BEARISH"), ("I sold $XXXX at a premium", "BEARISH"), ("I sold $XXXX shares and then my calls", "BEARISH"),
             ("That would have been bad, so I sold $XXXX", "BEARISH"), ("I could have waited but I sold $XXXX", "BEARISH"), ("I should have just sold $XXXX", None)]
    def test_first_person_verbs_and_recency(self):
        for i, (text, exp) in enumerate(self.CASES, 1): self.assertEqual(build([make_post(i, text, 1)])[0]["XXXX"]["last_stance"], exp, text)
        r1, _ = build([make_post(1, "I sold $XXXX and bought $YYYY", 1)]); r2, _ = build([make_post(2, "I dumped $XXXX and I loaded up on $YYYY", 1)])
        self.assertEqual(((r1["XXXX"]["last_stance"], r1["YYYY"]["last_stance"]), (r2["XXXX"]["last_stance"], r2["YYYY"]["last_stance"])), (("BEARISH", "BULLISH"), ("BEARISH", "BULLISH")))
        rf, _ = build([make_post(i, "Still holding $FLIP, added more", 60 + i * 10) for i in range(6)] + [make_post(100 + i, "I sold my $FLIP after the ATM", 7 - i) for i in range(2)])
        rt, _ = build([make_post(i, "Added more $TRIM", 3 + i) for i in range(8)] + [make_post(99, "Trimmed $TRIM a bit", 1)])
        self.assertEqual(((rf["FLIP"]["stance"], rf["FLIP"]["bullish"], rf["FLIP"]["bearish"]), (rt["TRIM"]["last_stance"], rt["TRIM"]["stance"], rt["TRIM"]["bearish"])), (("BEARISH", 6, 2), ("TRIM", "BULLISH", 1)))
        self.assertLess(rt["TRIM"]["bearish_decayed"], 0.6)
        self.assertEqual(build([make_post(1, "Took profits on $TRIM", 2)])[0]["TRIM"]["stance"], "MENTIONED"); self.assertNotIn("XXXX", build([make_post(1, "Added $XXXX", 130)])[0])
    def test_mirror_clock_and_provenance(self):
        mir = lambda h: build([make_post(1, "Added $XXXX", 0, now=NOW - timedelta(hours=h))])[1]["source"]
        self.assertEqual(([mir(h)["mirror_status"] for h in (72, 73, 14 * 24, 14 * 24 + 1)], mir(5)["mirror_lag_hours"]), (["FRESH", "STALE", "STALE", "DEAD"], 5.0))
        for stamp in ("not-a-date", "2026-10-18", "2026-10-18T00:00:01Z"):
            rows, doc = build([make_post(5001, "I bought $XXXX", 0, createdAtISO=stamp)])
            self.assertEqual((rows, doc["source"]["latest_post_at"]), ({}, None)); self.assertNotEqual(doc["source"]["mirror_status"], "FRESH")
        old, future = make_post(5002, "I bought $XXXX", 20), make_post(5003, "I bought $YYYY", -3)
        self.assertEqual((build([old, future])[1]["source"]["latest_post_at"], build([old, future])[1]["source"]["mirror_status"]), (old["createdAtISO"], "DEAD"))
        for stamp in (None, "not-a-date", "2026-10-19T00:00:00Z"):
            src = archive([make_post(5010, "I bought $XXXX", 0)]); src["retrieved_at"] = stamp; d = serenity.build_signals(src, MAPPING, US, NOW)
            self.assertEqual((d["source"]["retrieval_status"], d["source"]["mirror_status"]), ("UNKNOWN", "UNKNOWN"))
        rk, dk = build([make_post(5101, "I bought $XXXX", 5), make_post(5102, "I added $XXXX", 4, inReplyToStatusId="5101"), make_post(5103, "I added $XXXX", 3, isQuote=True), make_post(5104, "I bought $XXXX", 2, isRepost=True)])
        rx = rk["XXXX"]; self.assertEqual((rx["mentions"], rx["post_kinds"], rx["reply_mentions"], rx["latest_source_kind"], dk["provenance"]["reposts_skipped"], {i["source_kind"] for i in dk["post_types"]}), (3, {"ORIGINAL": 1, "REPLY": 1, "QUOTE": 1, "REPOST": 0}, 1, "QUOTE", 1, {"ORIGINAL", "REPLY", "QUOTE"}))
        self.assertTrue(all(i["mirror_status"] == "MIRROR_ONLY" for i in dk["post_types"]))
        orig = make_post(5201, "I bought $XXXX", 3); mir_p = {**orig, "id": "5202", "sourceUrl": "https://mirror.example/status/5202", "originalPostId": "5201"}; copy_p = {**orig, "id": "5203", "sourceUrl": "https://mirror.example/status/5203"}
        base_r, _ = build([orig]); rm, dm = build([mir_p, orig, copy_p, orig])
        self.assertEqual((rm["XXXX"]["intensity"], rm["XXXX"]["mentions"], rm["XXXX"]["independent_source_count"], dm["source"]["independent_source_count"], len(dm["post_types"]), dm["post_types"][0]["post_type"], dm["provenance"]["duplicate_posts_skipped"], rm["XXXX"]["source_freshness"], rm["XXXX"]["mirror_status"], len(rm["XXXX"]["latest_content_sha256"])),
                         (base_r["XXXX"]["intensity"], 1, 1, 1, 1, "NEW_THESIS", 3, "FRESH", "MIRROR_ONLY", 64))
        orig3 = make_post(5301, "I bought $XXXX", 3); conflict = {**orig3, "text": "I sold $XXXX"}
        for posts in ([orig3, conflict], [conflict, orig3]):
            rc, dc = build(posts); self.assertEqual((rc, dc["post_types"], dc["provenance"]["conflicting_source_posts_skipped"]), ({}, [], 2))
        rd, dd = build([make_post(5401, "I bought $XXXX", 8), make_post(5402, "I bought $XXXX", 3)])
        self.assertEqual((rd["XXXX"]["mentions"], [i["post_type"] for i in dd["post_types"]]), (2, ["NEW_THESIS", "REAFFIRMATION"]))
        o5 = make_post(5501, "I bought $XXXX", 3); r0, d0 = build([o5]); r1, d1 = build([o5], now=NOW + timedelta(hours=1)); _, dmir = build([o5, o5]); rchg, dchg = build([{**o5, "text": "I sold $XXXX"}])
        self.assertNotEqual(r0["XXXX"]["intensity"], r1["XXXX"]["intensity"])
        self.assertEqual((serenity.source_input_sha256(d0), serenity.source_input_sha256(r0["XXXX"]), serenity.source_input_sha256(d0)), (serenity.source_input_sha256(d1), serenity.source_input_sha256(r1["XXXX"]), serenity.source_input_sha256(dmir)))
        self.assertNotEqual(serenity.source_input_sha256(d0), serenity.source_input_sha256(dchg)); self.assertNotEqual(serenity.source_input_sha256(r0["XXXX"]), serenity.source_input_sha256(rchg["XXXX"]))
        leg = {"schema_version": 3, "signals": [{"symbol": "XXXX", "latest_at": o5["createdAtISO"]}], "other_consumed_input": {"mentions": 1}}
        self.assertNotEqual(serenity.source_input_sha256(leg), serenity.source_input_sha256({**leg, "other_consumed_input": {"mentions": 2}}))
        with self.assertRaises(ValueError): serenity.source_input_sha256({**r0["XXXX"], "source_posts": [{"post_id": "5501"}]})

class OembedTests(unittest.TestCase):
    def verify(self, fetch, cache=None, budget=120.0, clock=None, limit=5):
        posts = [make_post(11, "Added $XXXX", 2, likes=500), make_post(12, "Added $XXXX", 3, likes=900), make_post(13, "Added $YYYY", 4, likes=50)]
        return serenity.build_verified(archive(posts), MAPPING, US, NOW, limit=limit, fetch=fetch, cache={} if cache is None else cache, budget_seconds=budget, clock=clock or (lambda: 0.0))
    def test_oembed_statuses_cache_budget_and_roundtrip(self):
        c1 = {}; doc1, chk1 = self.verify(lambda u, t: 200, c1)
        self.assertEqual(({r["symbol"]: r for r in doc1["signals"]}["XXXX"]["verified"], doc1["source"]["oembed"]["not_found"], chk1.dirty, c1["11"]["status"]), ({"latest": "OK", "top": "OK"}, 0, True, "OK"))
        c2 = {}; doc2, _ = self.verify(lambda u, t: 404 if u.endswith("/12") else 200, c2); r2 = {r["symbol"]: r for r in doc2["signals"]}
        self.assertEqual((r2["XXXX"]["mentions"], r2["XXXX"]["latest_url"].rsplit("/", 1)[1], c2["12"]["status"], doc2["source"]["oembed"]["not_found"]), (1, "11", "NOT_FOUND", 1))
        c3 = {}; doc3, _ = self.verify(lambda u, t: (_ for _ in ()).throw(TimeoutError()), c3)
        self.assertEqual((doc3["signals"][0]["verified"], c3, self.verify(lambda u, t: 402)[0]["signals"][0]["verified"]["latest"]), ({"latest": "UNAVAILABLE", "top": "UNAVAILABLE"}, {}, "UNAVAILABLE"))
        calls, ticks = [], iter([0.0] + [500.0] * 50)
        doc4, _ = self.verify(lambda u, t: calls.append(u) or 200, budget=120.0, clock=lambda: next(ticks))
        self.assertEqual((calls, doc4["signals"][0]["verified"]["latest"]), ([], "UNAVAILABLE"))
        calls5, c5 = [], {"11": {"status": "OK", "checked_at": serenity.iso(NOW - timedelta(days=29))}, "12": {"status": "NOT_FOUND", "checked_at": serenity.iso(NOW - timedelta(days=31))}, "13": {"status": "OK", "checked_at": serenity.iso(NOW - timedelta(days=31))}}
        doc5, _ = self.verify(lambda u, t: calls5.append(u) or 200, c5)
        self.assertEqual((calls5, {r["symbol"]: r for r in doc5["signals"]}["XXXX"]["mentions"], c5["13"]["checked_at"]), (["https://x.com/aleabitoreddit/status/13"], 1, serenity.iso(NOW)))
        for stamp in ("2026-10-19T00:00:00Z", "invalid", "2026-10-18"):
            cf = []
            self.assertEqual((serenity.OembedChecker(lambda u, t: cf.append(u) or 200, {"11": {"status": "OK", "checked_at": stamp}}, NOW).status("https://x.com/a/status/11"), len(cf)), ("OK", 1))
        seen = {}
        chk = serenity.OembedChecker(lambda u, t: seen.update(url=u, timeout=t) or 200, {}, NOW)
        self.assertEqual((chk.status("https://x.com/a/status/9"), seen["timeout"], chk.status("https://x.com/a/status/9"), chk.status("https://x.com/a/nope")), ("OK", 10.0, "OK", "UNAVAILABLE"))
        self.assertTrue(serenity.OEMBED_URL.startswith("https://publish.twitter.com/oembed?url=") and "omit_script=1" in serenity.OEMBED_URL)
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "c.json"; self.assertEqual(serenity.load_oembed_cache(p), {}); serenity.save_oembed_cache(p, {"1": {"status": "OK", "checked_at": "2026-10-18T00:00:00Z"}}); self.assertEqual(serenity.load_oembed_cache(p)["1"]["status"], "OK")
        self.assertEqual((serenity.OEMBED_DEFAULT_LIMIT, serenity.OEMBED_BUDGET_SECONDS), (25, 120.0)); self.assertIn("html", json.loads((FIXTURES / "oembed_ok.json").read_text(encoding="utf-8")))

if __name__ == "__main__": unittest.main()

"""v3.4.7 item 0: failing non-SEC identity feed degrades identity_shards; offline-check uses job cache names."""
from __future__ import annotations
import json, sys, tempfile, unittest
from contextlib import redirect_stdout
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[1]; sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "tests")]
import build_identity_shards as shards, v345_collect as offslot  # noqa: E402
from test_build_identity_shards import FEEDS, fetch  # noqa: E402
NOW, DOWN = datetime(2026, 11, 26, 12, 0, 0, tzinfo=timezone.utc), "nasdaq-stockholm-main"
fetch_stockholm_down = lambda url: (_ for _ in ()).throw(HTTPError(url, 403, "Forbidden", None, None)) if url == shards.FEEDS[DOWN] else fetch(url)

class IdentityDegradeTests(unittest.TestCase):
    def test_one_failing_non_sec_feed_degrades_the_build_and_main(self):
        doc = shards.build(fetch_stockholm_down, NOW, zh=({}, None))
        symbols = {r[0] for sh in doc["symbol_shards"].values() for r in sh["rows"]}
        self.assertEqual(doc["degraded_feeds"], [f"{DOWN}:HTTPError"]); self.assertNotIn(DOWN, [f["id"] for f in doc["feeds"]])
        self.assertNotIn("SIVE", symbols); self.assertIn("AAPL", symbols); self.assertNotIn("degraded_feeds", shards.build(fetch, NOW, zh=({}, None)))
        with tempfile.TemporaryDirectory() as tmp:
            out, orig, buf = Path(tmp) / "shards.json", shards.build, StringIO()
            shards.build = lambda: orig(fetch_stockholm_down, NOW, zh=({}, None))
            try:
                with redirect_stdout(buf): code = shards.main(["--output", str(out)])
                summary, written = json.loads(buf.getvalue()), json.loads(out.read_text(encoding="utf-8"))
                self.assertEqual((code, summary["status"], summary["degraded_feeds"], summary["records"]), (2, "DEGRADED_FEEDS", [f"{DOWN}:HTTPError"], written["records"]))
                self.assertIn("degraded_feeds", written)
            finally: shards.build = orig

    def test_collector_job_degrades_and_us_fallback_and_offline_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "rt"; (root / "scripts").mkdir(parents=True)
            mk = lambda doc: lambda cmd, cwd, timeout, env: (Path(cmd[cmd.index("--output") + 1]).write_text(json.dumps(doc), encoding="utf-8"), 2)[1]
            res1 = offslot.collect_identity_shards(root, NOW, runner=mk({"schema": "x", "records": 5, "degraded_feeds": [f"{DOWN}:HTTPError"]}), force=True)
            self.assertEqual((res1["status"], res1["reason"]), ("DEGRADED_FEEDS", f"{DOWN}:HTTPError"))
            r_fb = mk({"schema": "x", "records": 5, "degraded_feeds": [f"{DOWN}:HTTPError"], "feeds": [{"id": "sec", "fallback_for": ["nasdaq-listed"]}]})
            res2 = offslot.collect_identity_shards(root, NOW, runner=r_fb, force=True)
            self.assertEqual((res2["status"], res2["reason"], offslot.load_fresh_cache(root, "identity_shards", NOW)["payload"]["degraded"]), ("DEGRADED_US_FALLBACK+DEGRADED_FEEDS", f"{DOWN}:HTTPError", True))
            calls, later = [], datetime(2026, 11, 27, 13, 0, 0, tzinfo=timezone.utc)
            offslot.collect_identity_shards(root, later, runner=lambda *a: (calls.append(1), r_fb(*a))[1])
            self.assertEqual((len(calls), offslot.collect_identity_shards(root, later.replace(hour=14), runner=r_fb)["status"]), (1, "SKIPPED_FRESH"))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); target = root / "data" / "cache" / "prices" / "latest.json"; self.assertFalse(offslot.offline_fresh(root, "prices_fx", NOW))
            target.parent.mkdir(parents=True); target.write_text(json.dumps({"generated_at": "2026-11-26T08:00:00Z"}), encoding="utf-8"); self.assertTrue(offslot.offline_fresh(root, "prices_fx", NOW))
            target.write_text(json.dumps({"generated_at": "2026-11-20T08:00:00Z"}), encoding="utf-8"); (root / "scripts").mkdir(); (root / "scripts" / "v345_collect.py").write_text("", encoding="utf-8")
            buf = StringIO()
            with redirect_stdout(buf): offslot.main(["--runtime-root", str(root), "--offline-check", "--collectors", "prices_fx"])
            self.assertEqual((json.loads(buf.getvalue())["fresh"], offslot.offline_fresh(root, "prices_fx", NOW)), ({"prices_fx": False}, False))

if __name__ == "__main__": unittest.main()

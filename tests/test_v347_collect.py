"""v3.4.7 item 0: a failing non-SEC identity feed degrades identity_shards (exit 2, named reason); offline-check uses the job's own cache names."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import build_identity_shards as shards  # noqa: E402
import v345_collect as offslot  # noqa: E402
from test_build_identity_shards import FEEDS, fetch  # noqa: E402

NOW = datetime(2026, 11, 26, 12, 0, 0, tzinfo=timezone.utc)
DOWN = "nasdaq-stockholm-main"


def fetch_stockholm_down(url: str) -> bytes:
    if url == shards.FEEDS[DOWN]:
        raise HTTPError(url, 403, "Forbidden", None, None)
    return fetch(url)


class IdentityDegradeTests(unittest.TestCase):
    def test_one_failing_non_sec_feed_degrades_the_build(self):
        document = shards.build(fetch_stockholm_down, NOW, zh=({}, None))
        self.assertEqual(document["degraded_feeds"], [f"{DOWN}:HTTPError"])
        self.assertNotIn(DOWN, [feed["id"] for feed in document["feeds"]])
        symbols = {row[0] for shard in document["symbol_shards"].values() for row in shard["rows"]}
        self.assertNotIn("SIVE", symbols)       # the failed feed's rows stay out entirely, never partial
        self.assertIn("AAPL", symbols)
        self.assertNotIn("degraded_feeds", shards.build(fetch, NOW, zh=({}, None)))   # healthy documents keep their exact shape

    def test_main_exits_2_names_the_reason_and_keeps_the_file_retryable(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "shards.json"
            orig = shards.build
            shards.build = lambda: orig(fetch_stockholm_down, NOW, zh=({}, None))
            try:
                from io import StringIO
                from contextlib import redirect_stdout
                buf = StringIO()
                with redirect_stdout(buf):
                    code = shards.main(["--output", str(out)])
                summary = json.loads(buf.getvalue())
                self.assertEqual((code, summary["status"], summary["degraded_feeds"]), (2, "DEGRADED_FEEDS", [f"{DOWN}:HTTPError"]))
                self.assertEqual(summary["records"], json.loads(out.read_text(encoding="utf-8"))["records"])   # the summary keeps its record count
                self.assertIn("degraded_feeds", json.loads(out.read_text(encoding="utf-8")))
            finally:
                shards.build = orig

    def test_collector_job_degrades_not_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "rt"
            (root / "scripts").mkdir(parents=True)

            def runner(cmd, cwd, timeout, env):
                native = Path(cmd[cmd.index("--output") + 1])
                native.write_text(json.dumps({"schema": "x", "records": 5, "degraded_feeds": [f"{DOWN}:HTTPError"]}), encoding="utf-8")
                return 2

            res = offslot.collect_identity_shards(root, NOW, runner=runner, force=True)
            self.assertEqual((res["status"], res["reason"]), ("DEGRADED_FEEDS", f"{DOWN}:HTTPError"))

    def test_collector_status_names_both_reasons_when_the_us_fallback_is_on_too(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "rt"
            (root / "scripts").mkdir(parents=True)

            def runner(cmd, cwd, timeout, env):
                native = Path(cmd[cmd.index("--output") + 1])
                native.write_text(json.dumps({"schema": "x", "records": 5, "degraded_feeds": [f"{DOWN}:HTTPError"], "feeds": [{"id": "sec", "fallback_for": ["nasdaq-listed"]}]}), encoding="utf-8")
                return 2

            res = offslot.collect_identity_shards(root, NOW, runner=runner, force=True)
            self.assertEqual((res["status"], res["reason"]), ("DEGRADED_US_FALLBACK+DEGRADED_FEEDS", f"{DOWN}:HTTPError"))
            cached = offslot.load_fresh_cache(root, "identity_shards", NOW)
            self.assertTrue(cached["payload"]["degraded"])
            # a degraded cache is retried after 24h, not after the weekly 168h
            later = datetime(2026, 11, 27, 13, 0, 0, tzinfo=timezone.utc)
            calls = []
            def counting(cmd, cwd, timeout, env):
                calls.append(1)
                return runner(cmd, cwd, timeout, env)
            offslot.collect_identity_shards(root, later, runner=counting)
            self.assertEqual(len(calls), 1)
            self.assertEqual(offslot.collect_identity_shards(root, later.replace(hour=14), runner=counting)["status"], "SKIPPED_FRESH")

    def test_offline_check_reads_the_prices_cache_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertFalse(offslot.offline_fresh(root, "prices_fx", NOW))
            target = root / "data" / "cache" / "prices" / "latest.json"
            target.parent.mkdir(parents=True)
            target.write_text(json.dumps({"generated_at": "2026-11-26T08:00:00Z"}), encoding="utf-8")
            self.assertTrue(offslot.offline_fresh(root, "prices_fx", NOW))
            target.write_text(json.dumps({"generated_at": "2026-11-20T08:00:00Z"}), encoding="utf-8")
            (root / "scripts").mkdir()
            (root / "scripts" / "v345_collect.py").write_text("", encoding="utf-8")
            from contextlib import redirect_stdout
            from io import StringIO
            buf = StringIO()
            with redirect_stdout(buf):
                offslot.main(["--runtime-root", str(root), "--offline-check", "--collectors", "prices_fx"])
            self.assertEqual(json.loads(buf.getvalue())["fresh"], {"prices_fx": False})   # the real CLI path uses it too
            self.assertFalse(offslot.offline_fresh(root, "prices_fx", NOW))   # older than the 96 h max age


if __name__ == "__main__":
    unittest.main()

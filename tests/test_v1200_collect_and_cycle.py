import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_price_shards as bps, public_options_provider_gate as pg, revenue_consensus_quarterly as rq


def test_post_close_refetch_and_long_tickers():
    m, day = [{"cik": 1, "lines": ["AA"]}], date(2026, 12, 14)
    names = {"AA": {"u": "2026-12-14", "k": 1000, "re": 5000}}
    assert bps.plan(m, names, day) == [] and bps.plan(m, names, day, now_ts=8000) == []
    assert bps.plan(m, names, day, now_ts=9200) == ["AA"]
    assert bps.bars_file(Path("."), "ADANIGREEN.NS").name == "ADANIGREEN.NS.json"


def test_unit_prefers_history_and_expired_provider_is_isolated():
    row = lambda y, e="12-31": {"form": "20-F", "start": f"{y}-01-01", "end": f"{y}-{e}"}
    f = {"facts": {"ifrs-full": {"Revenue": {"units": {"TWD": [row(y) for y in range(2018, 2026)], "USD": [row(2026, "03-31")]}}}}}
    assert rq.unit_of(f) == "TWD" and {"CAD", "INR", "CHF"} <= set(rq.CURRENCIES)
    assert pg._hard(["a: " + pg._EXPIRED, "b: bad"]) == ["b: bad"]


def test_global_have_keeps_pool_names_and_rotates_oldest_first(tmp_path, monkeypatch):
    import core_primitives as cp, global_universe as gu, v345_collect as vc
    (bars := tmp_path / "data/cache/universe_prices/bars").mkdir(parents=True)
    for s in ("A.L", "B.L", "APOLLOHOSP.NS"):
        (bars / f"{s}.json").write_text("[]")
    monkeypatch.setattr(gu, "nonsec_priority_anchors", lambda r: ["A.L", "B.L"])
    monkeypatch.setattr(gu, "load_global_identity_roster_file", lambda p: ([], {}))
    monkeypatch.setattr(cp, "global_symbols", lambda r: ["APOLLOHOSP.NS"])
    names = {"A.L": {"u": "2026-12-13"}, "B.L": {"u": "2026-12-01"}}
    assert vc._global_price_targets(tmp_path, vc.datetime(2026, 12, 14), names) == ["APOLLOHOSP.NS", "B.L", "A.L"]


def test_real_pool_any_hour_and_blob_ledger_reuse(tmp_path, monkeypatch):
    import json, time, v342_cadence as cad, v342_cycle as cyc, sync_sealed_snapshot_kv as sync
    logs, calls = [], []
    monkeypatch.setattr(cyc, "invoke_step", lambda cmd, cwd, seconds, env=None: calls.append(cmd) or (_ for _ in ()).throw(cyc.CycleDenied("boom")))
    monkeypatch.setattr(cad, "append_run_log", lambda r, a, b, c: logs.append((a, b, c)))
    cyc.real_pool(tmp_path, cyc.datetime(2026, 12, 14, 17, tzinfo=cyc.timezone.utc))
    assert len(calls) == 1 and logs == [("pool", "FAILED", "CycleDenied")]
    (run := tmp_path / "20261214T170000Z-abcdef012345").mkdir()
    body = '{"ok":1}'
    digest = sync.sha(body)
    (run / "objects.json").write_text(json.dumps({f"blob:v1:{digest}": body}))
    puts = []
    monkeypatch.setattr(sync, "LEDGER", tmp_path / "ledger.json")
    monkeypatch.setattr(cyc.put_ledger, "PutGate", lambda r: object())
    monkeypatch.setattr(sync, "load_ledger", lambda: {digest: time.time()})
    monkeypatch.setattr(sync, "save_ledger", lambda d: None)
    monkeypatch.setattr(sync, "client_put", lambda *a: puts.append(a) or True)
    assert cyc.upload_option_blobs(tmp_path, run) is True and puts == []
    monkeypatch.setattr(sync, "load_ledger", lambda: {digest: time.time() + 9999})
    monkeypatch.setattr(sync, "client_get", lambda k: body)
    monkeypatch.setattr(cyc.write_policy.PublicationWriteReservation, "authorize", lambda self, now: True)
    assert cyc.upload_option_blobs(tmp_path, run) is True and len(puts) == 1

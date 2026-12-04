from __future__ import annotations
import json, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_line_public_options as module  # noqa: E402

class BuildLinePublicOptionsTests(unittest.TestCase):
    def write_symbols(self, value: dict) -> tuple[tempfile.TemporaryDirectory[str], Path]:
        temporary = tempfile.TemporaryDirectory(); path = Path(temporary.name) / "symbols.json"
        path.write_text(json.dumps(value), encoding="utf-8"); return temporary, path

    def test_public_symbols_are_owner_independent_and_normalized(self) -> None:
        tmp, path = self.write_symbols({"schema_version": 1, "owner_watchlist_inheritance": False, "symbols": ["test", {"ticker": "brk-b", "market_data_ticker": "brk-b", "currency": "usd"}]})
        try: symbols = module.load_public_symbols(path)
        finally: tmp.cleanup()
        self.assertEqual(symbols, [{"ticker": "TEST", "market_data_ticker": "TEST", "currency": "USD"}, {"ticker": "BRK-B", "market_data_ticker": "BRK-B", "currency": "USD"}])

    def test_symbol_catalog_rejects_owner_inheritance_duplicates_and_unknown_fields(self) -> None:
        docs = ({"schema_version": 1, "owner_watchlist_inheritance": True, "symbols": ["TEST"]},
                {"schema_version": 1, "owner_watchlist_inheritance": False, "symbols": ["TEST", "test"]},
                {"schema_version": 1, "owner_watchlist_inheritance": False, "symbols": [{"ticker": "TEST", "owner_priority": 1}]},
                {"schema_version": 1, "owner_watchlist_inheritance": False, "symbols": ["TEST"], "owner_watchlist": ["PRIVATE"]})
        for doc in docs:
            tmp, path = self.write_symbols(doc)
            try:
                with self.subTest(document=doc), self.assertRaises(ValueError): module.load_public_symbols(path)
            finally: tmp.cleanup()

    def test_public_record_requires_yfinance_and_never_includes_broker_attestations_true(self) -> None:
        raw = {"ticker": "TEST", "provider_symbol": "TEST", "current_price": 100.0, "retrieved_at": "2026-08-24T00:00:00+00:00", "status": "OK", "quote_source": "yfinance", "periods": {}}
        record = module.to_public_record(raw)
        self.assertEqual(record["provider_scope"], "public_only")
        for flag in ("line_public_eligible", "ibkr_connected", "brokerage_data_included", "account_data_included", "position_data_included", "owner_watchlist_inherited"):
            self.assertFalse(record[flag])
        with self.assertRaises(ValueError): module.to_public_record({**raw, "quote_source": "ibkr_client_portal_read_only"})

    def test_builder_source_has_no_ibkr_portfolio_or_owner_watchlist_import(self) -> None:
        text = (ROOT / "scripts" / "build_line_public_options.py").read_text(encoding="utf-8")
        for bad in ("fetch_options_ibkr", "options_service", "load_portfolio", 'portfolio.local.json")', 'config/watchlist.json")'): self.assertNotIn(bad, text)
        for req in ("DEFAULT_SYMBOLS_PATH", "PUBLIC_CANDIDATE_FIELDS", "Unknown option candidate field", "Non-neutral private field"): self.assertIn(req, text)

    def test_actual_builder_never_promotes_development_quotes_to_line(self) -> None:
        symbols = [{"ticker": "TEST", "market_data_ticker": "TEST", "currency": "USD"}]
        raw = {"ticker": "TEST", "provider_symbol": "TEST", "current_price": 100.0, "retrieved_at": "2026-09-09T00:00:00Z", "status": "OK", "quote_source": "yfinance", "periods": {}}
        for price in (100.0, None):
            with self.subTest(price=price), tempfile.TemporaryDirectory() as d:
                output = Path(d) / "public.json"
                with patch.object(module, "load_public_symbols", return_value=symbols), patch.object(module, "load_policy", return_value={}), \
                     patch.object(module, "load_market_prices", return_value={"TEST": price}), patch.object(module, "get_option_suggestion", return_value=raw), \
                     patch.object(module.yf, "Ticker", side_effect=RuntimeError("synthetic unavailable")):
                    records = module.build_public_options(output_path=output, sleep_seconds=0)
                self.assertEqual((len(records), records[0]["line_public_eligible"], json.loads(output.read_text("utf-8"))[0]["line_public_eligible"], records[0]["status"]),
                                 (1, False, False, "OK" if price else "NO_UNDERLYING_PRICE"))

    def test_empty_public_symbol_catalog_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); sym, mkt, pol, out = root / "symbols.json", root / "market.json", root / "policy.json", root / "output.json"
            sym.write_text(json.dumps({"schema_version": 1, "owner_watchlist_inheritance": False, "symbols": []}), encoding="utf-8")
            mkt.write_text("[]", encoding="utf-8"); pol.write_text("{}", encoding="utf-8")
            with self.assertRaises(ValueError): module.build_public_options(symbols_path=sym, market_path=mkt, policy_path=pol, output_path=out, sleep_seconds=0)
            self.assertFalse(out.exists())

if __name__ == "__main__": unittest.main()

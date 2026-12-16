# Public options provider rights review

_Last reviewed: 2026-12-16 (`v14.0.2`)_

Provider-admission decisions for the shared public LINE Bot ([STATUS](../state/STATUS.md)). Public web visibility never grants automated scraping, API redistribution, or republication rights.

## Admission summary

- **Operator-accepted delayed option cards only (`operator_accepted_unlicensed`)**: Yahoo Finance option chains, Nasdaq Nordic (`SE`/`SEK`), and Nasdaq US fallback (`api.nasdaq.com`) run in `01/09/17Z` slots and opt-in delayed Worker edge lookup (`V342_GLOBAL_LIVE_ENABLED`) solely for public option-observation cards (`<= 8h30m` max age, `0` KV writes); no redistribution license is claimed.
- **TAIFEX dataset 11320**: Free daily EOD settlement observations only; non-executable and isolated from live bid/ask limit cards ([TAIFEX underlyings](../config/taifex-stock-option-underlyings-v1.json)).
- **Disabled / rejected for shared automation**: Cboe (`cboe_public_options_market_data`), OCC (`occ_public_market_data`), Market Data Free Forever, Eurex, JPX/OSE, HKEX, KRX, ICE/LSE, TMX/Montreal, NSE, NYSE, CME. No IBKR, brokerage, or private portfolio data ever enters Worker, LINE, or public KV.

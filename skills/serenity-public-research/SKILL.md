---
name: serenity-public-research
description: Evidence-gated public research of listed-company supply bottlenecks through attributed Serenity source views and Leopold's macro scaling context. Use for ticker or sector thesis assessment, Top20 evidence audits, 13-theme Bottleneck Stock Search audits, options quote interpretation and dated falsifier review; never for deployment, broker execution, private portfolio or cleanup.
---

# Serenity public research (on demand, `v14.1.0`)

Serenity is the primary public-method lens; **Leopold Aschenbrenner** is **CONTEXT_ONLY** for company evidence. Neither person's official formula, portfolio, trade nor private process is asserted here.

## Procedure

1. Choose the research lane (**ATTRIBUTED_SOURCE_VIEWS**, **SYSTEM_RESEARCH_CANDIDATES** or **COMPARISON**) and one as-of cutoff. Start from the system change and binding qualified capacity, not a permanently selected sector.
2. Read [RESEARCH_METHOD.md](references/RESEARCH_METHOD.md) **completely before producing conclusions**, then [CROSS_VALIDATION.md](references/CROSS_VALIDATION.md), [SERENITY_LOGIC.md](references/SERENITY_LOGIC.md), and [ASCHENBRENNER_CONTEXT.md](references/ASCHENBRENNER_CONTEXT.md).
3. Trace demand -> effective supply -> substitute qualification lead time -> order/ramp evidence -> equity capture and dilution. Distinguish customers from scarcity, commitments from recognized revenue, and price action from fundamentals.
4. Label independent company facts `SUPPORTED`, model inferences `INFERENCE` and missing/unsupported data `UNSUPPORTED`/withheld. Mirrors of one SEC/issuer release count as one lineage; `@stockgodserenity` is quarantined from `@aleabitoreddit`.
5. State dated falsifiers, risk/reflexivity, factual period, observation time, 6-axis confidence and next review trigger. Unknown is never zero, an approved trade, or a default phase.

## Current screener admission

The bounded 2026-11-09 backtest assessed 14 candidate rules (`RULES_KEPT=0`; receipt retained in `config/serenity-r4-receipt-v1.json`, row fixture archived at `git show v13.0.0:tests/fixtures/serenity-r4-backtest-rows.json.gz`). No author-conditioned score or post mention is promoted as validated alpha without `>= 3y` point-in-time filings (including delistings), `>= 5y` prices, and independent out-of-sample validation; interim conditions display 未驗證 and posts/13F remain leads only.

## Output, Bottleneck Search & options boundaries

- A Serenity post is an attributed source view, never company-fact proof or a ticker recommendation; 13-theme Bottleneck Search (`config/bottleneck-search-catalog-v1.json`, `config/bottleneck-layers-v3.json`) surfaces evidence-grounded value-chain capturers without target prices.
- Present only source-grounded indicative option parameters (strike, expiry/DTE, bid/mid/ask, delta, liquidity, yield, sizing) under [options-products.ts](../../cloud/src/v213/options-products.ts); EOD/delayed quotes are never executable real-time limits.
- Public LINE is public-quote observation only (no owner/broker private data, paid fallback, invented orders, reasoning transcript, trading, or Production permission).
- Seven-field completeness rules live in [macro-products.ts](../../cloud/src/v213/macro-products.ts); missing order/outlook stays `未揭露（無可靠公開訂單數字）` / `無可靠公開預估`. Editing a skill never proves execution or live delivery. See [current status reference](../../docs/CURRENT_STATUS_BILINGUAL.md), `AGENTS.md`, and `state/STATUS.md`.

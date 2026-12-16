# Serenity Reasoning Model & System Operationalization (`v14.0.0`)

Public-logic reconstruction of `@aleabitoreddit` (source views only, never official Serenity rules or company-fact proof), paired with this repository's explicit **System operationalizations** (`v6.2.0 .. v14.0.0`).

## 1. Core Constraint & Equity-Capture Model

- **Binding constraint in time**: demand ramp > effective qualified supply (`nameplate * yield * availability`) for longer than `time_to_substitute` (`CAPACITY_BOTTLENECK`, `QUALIFICATION_CONSTRAINED`, `SEMI_MONOPOLY`, fail-closed).
- **Layer-first screening & phase decay**: map value chains from end demand to substrates/equipment (`scripts/industry_rotation.py`, `config/thesis-phase-policy-v1.json`); signals expire by class (`550d` structural, `135d` current, `45d` macro, `7d` market) across `DISCOVERY -> EARLY_VALIDATION -> COMMERCIAL_VALIDATION -> INSTITUTIONAL_VALIDATION -> CONSENSUS / RELIEVING / BROKEN`.
- **Equity capture overrides operating thesis**: active ATM `>= 50%` of mcap, serial `424B5` dilution, or `>= 20%` split-adjusted share growth blocks entry (`BROKEN`); pending all-stock targets (`LITE/MRVL`) are withheld (`DEAL_PENDING_TARGET`).

## 2. System Operationalizations (`v6.2.0 .. v14.0.0`, Not Verbatim Serenity Rules)

- **$C^0$ forensic & accounting kernel (`T29-37, T46-52`)**: excess finance-lease deduction `max(0, |FL| - 0.05 R)` (`T49`); smooth idle-cash interest stripping feeding stripped `m_ue` into `P_sloan`, `k_roa`, `SBC_MASKED_FCF`, and `FCF_BURN_DAMPER` (`T50`); smooth 2Y trough blend over `[1.25, 1.60]` and continuous M&A ramp (`T51`); missing-COGS synthetic `>= 98.5%` GM rejection (`T52`); relative WC damper `P_wc` with DSO valve (`T33, T35`); one-sided disc-ops / ASC 321 gain stripping (`T37`); GP payback asymmetry (`T40, T42`).
- **Global PIT hygiene, split immunity & deduplication (`T19-20, T36, T38-39, T41, T43-45, T48, T53-57`)**: newcomer-first `sticky_rank` (`T53`); distinct-CIK isolation & superset anti-resurrection (`T54`); window-aligned FX deflation (`T55`); Python/Worker 43-suffix ticker, subunit (`GBp/GBX/GBx/ZAc/ZAC/ILA`), `CFO - |CapEx|`, and smooth interest-stripping parity (`T56`); idempotent `compact_facts` (`T45, T57`); period-windowed `(prior_end, max(now_end, as_of)]` `corporate-actions-v1.json` (`1.5x` included) + ASC 260-10-55-12 restated XBRL share split verification (`T36`).
- **73-capturer stack & Bottleneck Search (`T58-60`)**: 13-layer / 73-capturer `bottleneck-layers-v3.json` and 13-theme `bottleneck-search-catalog-v1.json` sealed into `v213:vm:top20:v1` (`bnk` alongside `gt20` and `rdr`, `0` new KV keys, `PUTS_PER_CYCLE == 102`), archetype-faithful theses, 6-axis `confidence6`, and `rotation.model_version == "14.0.0"`.

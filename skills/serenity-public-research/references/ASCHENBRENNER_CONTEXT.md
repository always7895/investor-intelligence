# Leopold Aschenbrenner — context model (CONTEXT_ONLY)

Auxiliary hypothesis layer. It is CONTEXT_ONLY: never company-fact proof, never company evidence or a second witness for a Serenity view, and never counted toward any phase or constraint family; it never restricts the discovery universe to AI. Separately, the operator decision of 2026-09-26 permits scaling-chain and dated 13F LEAD weights in industry/layer/company discovery and ranking; these separately authorized lead weights may influence ranking, and this documentation correction changes no existing weights. Essay figures are 2024 scenarios; fund filings are delayed, partial disclosures, not endorsements or current holdings. Project-authored interpretation is labelled INFERENCE.

## Contents

- 1. The essay's causal chain (primary, 2024)
- 2. Testable variables and falsifiers (project-authored)
- 3. Two-year scorecard (secondary, verify before citing)
- 4. Revealed preferences in SEC filings (primary, dated snapshot)
- 5. How research may use this layer
- Sources

## 1. The essay's causal chain (primary, 2024)

*Situational Awareness: The Decade Ahead* (June 2024) is a chain of quantitative extrapolations followed by a political argument. Keep the links separate; a failure in one link does not validate or refute the others.

1. **Effective compute** grows from three sources ("counting the OOMs"): physical training compute "~0.5 OOMs/year"; algorithmic efficiency "~0.5 OOMs/year"; and "unhobbling" (RLHF made a small model equivalent to a ">100x larger" one; chain-of-thought is ">10x effective compute" on reasoning; scaffolding lets GPT-3.5 beat un-scaffolded GPT-4 on coding).
2. **2023→2027:** "another ~100,000x effective compute scaleup" — physical ~2–3 OOMs, algorithmic ~1–3 OOMs (best guess ~2) plus unhobbling — i.e. "another GPT-2-to-GPT-4-sized qualitative jump", making models that "do the work of an AI researcher/engineer" plausible. Stated risks: the data wall, unhobbling stalling at "expert chatbots", trendlines breaking; "the error bars are large".
3. **Training clusters** (essay table): ~2022 ~10k H100-eq, ~10 MW; ~2024 ~100k, ~100 MW; ~2026 ~1M, ~1 GW, "$10s of billions"; ~2028 ~10M, ~10 GW, "$100s of billions"; ~2030 ~100M, ~100 GW, "$1T+", ">20% US electricity".
4. **Total AI investment** (essay table): 2024 ~$150B, 1–2% of US power, 5–10% of TSMC leading edge; ~2026 ~$500B, 5%, ~25%; ~2028 ~$2T, 20%, ~100%; ~2030 ~$8T, 100%, 4x capacity. "These are just very rough numbers anyway."
5. **Binding constraints, in order:** power ("Power has become the binding constraint"; US generation "barely grown 5% in the last decade"; Marcellus/Utica gas ~36 bcf/day ≈ "just under 150GW"; permitting, utility/FERC regulation and NEPA as delay); then CoWoS advanced packaging and HBM ("the primary constraint on churning out more GPUs"); then fabs, memory, packaging and networking capex. Capital is expected to follow revenue, with uncertain diffusion lags.
6. **Political layer:** lab security, a US–China race, a government "Project", alliances and export controls. These are coalition-dependent predictions, unlike the physical extrapolations above.

## 2. Testable variables and falsifiers (project-authored)

Each variable needs current primary evidence; the essay value is only the hypothesis. Macro or aggregate data never satisfies company-order evidence.

| Variable | Essay expectation | Primary evidence to check | Weakens the hypothesis |
| --- | --- | --- | --- |
| Frontier campus power | ~1 GW (2026), ~10 GW (2028) | Operator filings, utility interconnection agreements, permits | Announced GW not energized; distributed training removes single-site need |
| AI capex | ~$500B (2026), ~$2T (2028) | Hyperscaler 10-K/10-Q capex and guidance, neocloud financing | Capex cuts, financing stress, utilization falling |
| Power equipment | Lead times bind | Turbine, transformer, switchgear backlog and delivery disclosures | Lead times shorten, backlog cancellations |
| On-site / behind-the-meter gas | Fastest route | Gas-plant orders, pipeline and air permits | Permitting blocks, grid supply catches up |
| Packaging and memory | CoWoS and HBM bind GPU output | TSMC, Micron, SK hynix, Samsung capacity and pricing statements | Capacity additions outpace demand; price declines |
| Algorithmic efficiency | ~0.5 OOM/yr continues | Model cards, benchmark reports (context only) | Plateau; efficiency gains cut hardware demand (demand elasticity unknown) |
| Export controls | Tightening | Federal Register / BIS rules | Loosening or licensing-for-revenue |

## 3. Two-year scorecard (secondary, verify before citing)

A May 2026 review (philippdubach.com) reports that the physical and technical extrapolations largely held — test-time compute, benchmark saturation, power as the binding constraint (heavy-frame turbine lead times ~243 weeks were cited), behind-the-meter gas buildouts — while the political predictions largely failed or reversed: no nationalised project or lab merger, no allied coalition, export controls loosened (case-by-case H200-class licensing from January 2026), Gulf buildouts proceeded, and the security thesis missed algorithm reproduction (DeepSeek) rather than weight theft. Use this as a lead list; each item needs its own primary check. Research lesson: weight the essay's physical-constraint reasoning above its political timing.

## 4. Revealed preferences in SEC filings (primary, dated snapshot)

Situational Awareness LP (SEC CIK 0002045724). Retrieved from EDGAR through 2026-12-14; values are the 13F `value` field (underlying notional for options, not premium).

- **13F for 2026-03-31** (accession 0002045724-26-000008): long power, memory and AI-hosting names (e.g. Bloom Energy 878.7M common, SanDisk 724.4M, CoreWeave 556.1M, IREN 401.0M, Core Scientific 389.1M, Applied Digital 320.0M) alongside large put notional on compute and semiconductor names — VanEck Semiconductor ETF 2,042.7M, NVIDIA 1,568.3M, Oracle 1,072.9M, Broadcom 1,006.2M, AMD 969.2M, Micron 583.7M, TSMC 535.1M, ASML 494.1M.
- **13F for 2026-06-30** (accession 0000935836-26-000418, filed 2026-08-14): 26 rows, total 20,242,292,228 (self-summed). The compute/semiconductor puts are gone except a small Infosys put. SanDisk 5,673.7M and Micron 5,573.8M (together ≈ 56%), Bloom Energy 1,898.8M, TSMC 1,265.1M, Nebius 1,232.9M, CoreWeave 744.5M, Core Scientific 665.6M, STMicroelectronics 584.3M, Applied Digital 469.0M, Riot 468.2M, SharonAI 456.8M, IREN 433.3M, plus smaller power and hosting positions (CleanSpark, Keel Infrastructure, Solaris Energy Infrastructure, WhiteFiber, Bitdeer, T1 Energy, HIVE, Babcock & Wilcox, ProPetro, Vishay, Cerebras).
- **13F for 2026-09-30** (accession 0000935836-26-000610, filed 2026-11-16, `RECON_OK`): post-July-deleveraging quarter-end book with `long_book_usd` $532,680,878 (down >97% from Q2's $20.24B, automatically triggering `SMALL_BOOK` `currency_factor = 0.25`), `call_notional_usd` $1,044,773,150 and `put_notional_usd` $0. Common equity concentrated in SharonAI (`SHAZ`, $440.7M, 82.73% of common book, `ADD +49.57%`), alongside trimmed powered-site miners CleanSpark (`CLSK`, $38.9M, `TRIM -75.41%`), IREN (`IREN`, $21.6M, `TRIM -94.43%`), Bitdeer (`BTDR`, $20.3M, `TRIM -43.75%`) and new position Fermi (`FRMI`, $11.2M, `NEW`); upside exposure reconstructed via call options on Bloom Energy (`BE`), Nebius (`NBIS`), SanDisk (`SNDK`) and Roundhill ETF, with 16 Q2 common positions exited (`MU`, `TSM`, `CRWV`, `CORZ`, `APLD`, `RIOT`, `STM`, etc.).
- **Schedule 13D, SharonAI Holdings** (event 2026-08-27, accession 0000935836-26-000468) and **13D/A No. 1** (event 2026-09-15, filed 2026-09-17, accession 0000935836-26-000500): 8,070,950 Class A shares, 21.1%, after exercising prefunded warrants for 2,674,823 shares on 2026-09-15 (companion Form 4, accession 0000935836-26-000494); about $523.9M of working capital; filers include Leopold Aschenbrenner and Carl Shulman; stated purpose is investment ("undervalued"), not control.
- **Event timeline between the 13Fs** (EDGAR, verified 2026-09-25): 13G on Nebius Group, 5.6% (event 2026-05-19, accession 0000935836-26-000303); Form 3 and 13G on SharonAI (SHAZ), 19.9% (event 2026-06-22), Form 4 exercise (2026-06-30) and 13G/A at 19.9% (event 2026-06-30, filed 2026-08-14); **13D/A on Core Scientific at 14,089,395 shares, 4.4% — below the 5% line (event 2026-07-15, filed 2026-08-04, accession 0000919574-26-004796)**; N-PX for 2026-06-30. No filing after 2026-09-17 as of 2026-09-25.

**July 2026 deleveraging (secondary, verified in the report).** 24/7 Wall St (2026-08-03) reports positions "financed with significant leverage, as much as four times its equity", that "margin requirements forced the liquidation of those positions", that the portfolio was sold to Citadel Advisors, and that the fund still showed about 80% year to date because roughly 25% of net assets sat in Anthropic, reportedly up 620%. Other outlets give conflicting fund sizes (about $20B versus $45B before the event); those figures are CONFLICTED and not used. The Core Scientific 13D/A (below 5% on 2026-07-15) is consistent with the timing; the event's size is not established by a primary source.

INFERENCE (project-authored): the Q1 book paired long exposure to physical constraints (power, memory, powered hosting sites) with large put notional on crowded compute beta; by Q2 the hedges were removed and memory became the dominant exposure, while power, powered-site and neocloud capacity stayed core. The Q2 13F predates the July liquidation, so it no longer proxies current exposure; a later published Q3 Form 13F would describe that quarter-end, not current holdings; filing deadlines are subject to SEC weekend/holiday rules. What failed in July was trade construction — leverage and correlated legs — which neither confirms nor refutes the physical-constraint thesis; the SharonAI stake kept rising afterwards. Limits: a 13F cannot show whether puts hedged longs, omits shorts, foreign listings and private positions, and lags by up to 45 days; positions may already differ.

**Currency of the 13F lead (V16, 2026-10-18).**

- **2026-07-30 book sale (press, one lineage, not primary).** CNBC, WSJ and FT, relayed by The Next Web and SpotGamma, report that the fund sold its public stock book in one block on 2026-07-30; no primary filing confirms it. The Core Scientific 13D/A (4.4%, event 2026-07-15) is consistent with it; the SharonAI 13D/A (21.1%, event 2026-09-15, filed 2026-09-17) conflicts with a full exit for that name. Recorded in `config/leopold-regime-events-v1.json` with a review date of 2026-11-20.
- **Q1 put share.** Put notional in the 2026-03-31 table is 8,459,056,999 of 13,676,657,577 total (61.9%, primary table); `options_book` and the per-position `put_notional_usd` and `call_notional_usd` keep that split visible. The 2026-06-30 table has three option rows: Bloom Energy call 44.1M (145,800 shares), TSMC call 23.9M (50,000) and an Infosys put 5.2M (500,000).
- **Taiyo Yuden (6976).** A Japanese filing dated 2026-08-12 (seen in the Serenity archive) shows 11.62% held by the fund; it is outside SEC 13F and the lead layer, so it is a dated note only.
- **How the ranking discounts Q2.** A position's 13F weight is multiplied by `currency_factor`: 0.25 for every position while a regime event is later than the newest 13F period (the event is applied until a 13F with a period on or after its date supersedes it, and stays applied after its review date, flagged overdue); 0.25 again if the long book fell below 10% of the prior period's; and a Schedule 13D/G filed after the period replaces the regime factor with min(1, event shares / 13F shares) when the event is dated after the regime event (SharonAI), or multiplies it when it is dated before (Core Scientific). The result stays a LEAD weight, never a company fact. Lead precision (V18): principal (PRN) and option rows never count as shares and prior shares sum over all CUSIPs of a name; a CUSIP failing the check digit is never name-matched; a table that misses its own cover totals by over 0.5 % (`RECON_MISMATCH`) multiplies the currency factor by 0.5 (`RECON_UNKNOWN` and `CONFIDENTIAL_OMITTED` only label the filing); Form 3/4 filings by the fund size like a 13D/G event; and `direction_factor` x0.5 (`TRIM`, shares down by half or more) and x0.75 (`HEDGED`, own puts at least half the long value) join `currency_factor`, the product capped at 1.

## 5. How research may use this layer

1. Generate hypotheses about which physical layer binds (power, site, memory, packaging) and when; then test each company with the Serenity lens and admitted evidence.
2. Record the essay expectation and the dated primary observation side by side; never promote a scenario to a forecast.
3. Treat fund positions as dated opinions of one investor. They are not company facts, independent corroboration or a reason to buy.
4. When Serenity and this layer point at the same constraint, record two views of one question, not two evidence families.
5. Refresh section 4 after each new 13F, 13D/A, 13G or Form 4 and move superseded snapshots to history.
6. In the phase engine (`scripts/industry_rotation.py`) signals from this layer carry the `ASCHENBRENNER_CONTEXT` lens: they are listed for context and never counted toward any phase or constraint family. Separately authorized lead weights (operator 2026-09-26) may influence ranking as LEAD inputs; that ranking influence is distinct from, and never counts as, phase or constraint-family evidence.
7. Leverage lesson for sizing guidance: a correct physical-constraint view can still be liquidated by leverage and correlated legs. Funding requirements, economic exposure and position caps are separate constraints. Fully paid options can still provide economically leveraged exposure and lose the entire premium; absence of a margin loan is not absence of leverage. This risk clarification changes no position cap, options-admission policy or no-trade boundary.

## Sources

- Essay (primary): https://situational-awareness.ai/from-gpt-4-to-agi/ ; https://situational-awareness.ai/racing-to-the-trillion-dollar-cluster/ ; https://situational-awareness.ai/lock-down-the-labs/
- SEC EDGAR (primary): https://data.sec.gov/submissions/CIK0002045724.json and the accession folders above under https://www.sec.gov/Archives/edgar/data/2045724/
- Scorecard (secondary): https://philippdubach.com/posts/aschenbrenners-receipts/
- July 2026 deleveraging (secondary): https://247wallst.com/investing/2026/08/03/leopold-aschenbrenners-20-billion-ai-hedge-fund-imploded-heres-how-its-still-up-80-this-year/ (2026-08-03); conflicting size: https://economistwritingeveryday.com/2026/08/11/boy-wonder-leopold-aschenbrenner-blows-up-his-45-billion-situational-awareness-hedge-fund/ (2026-08-11)

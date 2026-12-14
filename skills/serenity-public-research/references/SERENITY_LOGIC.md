# Serenity reasoning model — deep reconstruction

Public-logic reconstruction of how Serenity (@aleabitoreddit) reasons, built from attributable public posts and clearly labelled third-party analyses. It is not Serenity's official framework, private process, portfolio or advice. A Serenity post is a source view, never company evidence. Dated examples below are leads with their verification status; they are not current recommendations.

## Contents

- 1. The unit of analysis: a constraint in time
- 2. The question chain and the evidence that answers it
- 3. Layer-first mapping with a worked stack
- 4. Information gap and phase timing
- 4a. Time-aware phase engine (screening that changes with evidence)
- 5. Equity capture overrides the operating thesis
- 6. Macro overlays are separate from bottleneck theses
- 7. Risk, reflexivity and survivorship
- 8. Falsifier checklist per candidate
- 9. Verification status and sources
- 10. Verified items (2026-10-18 to 2026-12-14) and the signal-reading rules

## 1. The unit of analysis: a constraint in time

The thesis is about a binding constraint, not a company: a component, material, process step or capacity that the demand ramp needs before an effective substitute can be qualified and built. A useful paraphrase from a third-party reconstruction is "irreplaceable when there is no time to replace you". Operationalize it with three dated quantities:

- **Demand ramp** — units required per period, from customer or counterparty disclosures, not from TAM slides.
- **Effective supply** — qualified nameplate × achievable yield × current-ramp availability (see RESEARCH_METHOD step 4).
- **Time to substitute** — qualification + capacity build + customer requalification for the next credible supplier.

A constraint binds while demand exceeds effective supply for longer than the time to substitute. Classify the company's position (interpretive taxonomy, not Serenity's words):

| Position | Meaning | Project label |
| --- | --- | --- |
| Bottleneck | Capacity-limited step the chain cannot scale around within the window | `CAPACITY_BOTTLENECK` |
| Chokepoint | Architectural dependency with no near-term alternative route | `SEMI_MONOPOLY` / `QUALIFICATION_CONSTRAINED` |
| Beneficiary | Grows with volume but can be bypassed or substituted | no bottleneck label |

Labels stay fail-closed until each quantity is evidence-bound.

## 2. The question chain and the evidence that answers it

A June 2026 reconstruction (johnsonlee.io) orders the reasoning as ten questions. The ordering is that author's interpretation; the evidence column is this project's rule.

| # | Question | Evidence that can answer it | Typical failure |
| --- | --- | --- | --- |
| 1 | Which demand wave forces a system change? | Customer capex, product roadmaps, standards | Narrative demand without dated commitments |
| 2 | Where does the old architecture fail? | Technical documents, standards bodies, vendor disclosures | Confusing a preference with a failure |
| 3 | What becomes scarce? | Lead times, allocation, capacity statements | Treating a named customer as scarcity |
| 4 | Bottleneck, chokepoint or beneficiary? | Section 1 quantities | Label without substitute analysis |
| 5 | How many alternatives, how fast can they switch? | Qualification records, competitor expansion dates | Counting nominal instead of effective suppliers |
| 6 | What proves the need exists now? | Orders, prepayments, LTAs, capacity reservations | Management scenarios presented as orders |
| 7 | Can this company capture the economics? | Pricing, margins, share count, financing terms | Operating success with shareholder dilution |
| 8 | Is the market still pricing on old metrics? | Consensus estimates versus disclosed commitments | Using price gains as evidence |
| 9 | What disproves this fastest? | Named falsifier with a date or threshold | Unfalsifiable thesis |
| 10 | Which primary source is next? | Filing, contract, regulator or counterparty page | Mirrors counted as confirmation |

## 3. Layer-first mapping with a worked stack

Rank layers before tickers: map the chain from end demand to materials, then locate the narrowest layer. A public tracker (semiconstocks.com, one lineage, retrieved 2026-09-25) summarizes Serenity's AI-photonics stack as:

1. Raw materials (gallium, indium, arsenic)
2. pBN crucibles
3. Indium-phosphide substrates
4. Continuous-wave lasers for co-packaged optics (CPO)
5. Optical transceivers
6. Test and burn-in
7. Optical fiber and cable

Use it as a template of structure only. For each layer the project must independently establish supplier count, qualification time, capacity additions with start dates, customer concentration and who captures margin. The tracker's company assignments are UNVERIFIED leads.

## 4. Information gap and phase timing

The edge is a gap between what the constraint implies and what consensus prices. Test it by comparing disclosed commitments and capacity with published consensus, not with price action. Reported examples (secondary, UNVERIFIED): a memory call first posted 2025-09-26; an indium-phosphide substrate call on 2025-12-22 at roughly a $500M market capitalization; a February 2026 thesis that agentic edge devices would lift a hardware maker's growth above a 14–17% consensus. The tracker also describes phases — materials first, then institutional rotation into components, then emerging architecture (CPO) — which is a timing hypothesis, not evidence. Timing confidence is separate from thesis validity (RESEARCH_METHOD step 11).

**Entry before confirmation.** A KuCoin report (2026-05-26, secondary, quote verified in that report) relays Serenity on a roughly $2.3B co-packaged-optics laser maker: "Earnings reports typically merely confirm production ramp-up signals that have already emerged, and most of the market's gains are usually made before the official confirmation—not after". Project rule: production-ramp evidence — design wins, supplier qualification, capacity reservations, shipment or utilization data — is company-level capture evidence (`RAMP_EVIDENCE`), so a candidate can reach commercial validation before margins print. The ramp evidence still needs two independent families; a management adjective is not ramp evidence.

## 4a. Time-aware phase engine (screening that changes with evidence)

`scripts/industry_rotation.py` with `config/thesis-phase-policy-v1.json` derives the phase instead of declaring it. Each signal carries a date, an https source and an independence family, and expires after its class window (structural 550 days, current-state 135, macro 45, market 7), so the view decays unless fresh evidence arrives.

| Legacy `phase` (admission gate) | Derived when (all counted signals active on the evaluation date) |
| --- | --- |
| DISCOVERY | Tightening seen by one family (lead time up, price up, sold out, backlog or buyer capex up) |
| EARLY_VALIDATION | Tightening confirmed by ≥2 independent families; no company capture yet |
| COMMERCIAL_VALIDATION | Plus company capture: pricing, margin or ramp evidence rising |
| INSTITUTIONAL_VALIDATION | Plus arrival markers: valuation ≥60th percentile of own history or ≥3 coverage initiations |
| CONSENSUS | Crowded: valuation ≥80th percentile, or coverage plus holder crowding |
| RELIEVING | Relief (capacity additions, lead times or prices falling, inventory build) from ≥2 families, newer than the last tightening |
| BROKEN | Legacy gate: a fundamental falsifier (thesis killer, customer loss) or a numeric financing entry block (dilution ≥20% of shares, or an active ATM ≥50% of market cap) |

Screening order prefers the information gap (commercial, then early validation) and puts consensus, relief and broken last; this is a display and tie-break order, never a score bonus. Every result lists the signals that expired and a `next_review_at` date: the earliest expiry of a supporting signal or an already announced catalyst — never a future-dated signal, which would be look-ahead. The thresholds are project-authored: no public source gives Serenity's own quantitative rule for "crowded" or "over"; the closest secondary phrase is that chokepoints get less attractive once institutional rotation arrives.

Aggregate knowledge-gap carrier (additive). `industry_rotation.py` emits `phase_knowledge_withheld` (`affected_industries`, `signals`; exact industry_id union of `withheld_signal_ids`, excluded rows included) and omits it when the rows are empty, when a verified zero is impossible because any row is unknown, or when a count exceeds 2^53-1. A zero needs every row known; an unknown row makes the count UNKNOWN, never zero, and a positive count is then a lower bound. The phase engine does not emit the list yet, so the key is absent today; no knowledge date is derived from an event date, period end or lag.

**Operating and financing fields (additive, display only).** The legacy `phase` in the table stays the admission gate, including a BROKEN caused only by a numeric financing block. Seven additive fields separate the views. `operating_phase` runs the same chain without the numeric DILUTION/ATM entry blocks (thesis killers and customer loss still make it BROKEN); it is `null`, with the single reason `OPERATING_POLICY_THRESHOLD_UNAVAILABLE`, when a threshold needed only by this new evaluation is missing from a custom policy or invalid (non-numeric, boolean or non-finite); `operating_reasons` and `operating_supporting_signal_ids` accompany it. `financing_status` is closed: `NA` (industry scope only), `UNKNOWN`, `ENTRY_BLOCK_OBSERVED`, `OVERHANG_OBSERVED` or `BELOW_OVERHANG_OBSERVED`, with fixed per-kind `financing_reason_codes` and `financing_supporting_signal_ids`; each kind uses its latest dated group, and invalid, conflicting or threshold-unavailable values stay unknown. `known_financing_entry_blocked` is `true` when an observed value reaches an entry-block threshold, `false` only when both supplied observations are below those thresholds, and otherwise `null` (blocking cannot be established). `false` is never an entry permission, a safety certificate, proof of no financing or complete coverage. None of these fields is a qualitative grade. The company deep report (built by `scripts/revenue_consensus_quarterly.py` into `company_deep_reports_latest.json` and sealed by `scripts/v342_sec_seal.py`) shows the legacy gate, the operating phase and the financing observation apart in its data-phase section with fixed labels; while the engine does not emit `withheld_signal_ids`, that section states that knowledge-time coverage is unconfirmed instead of assuming that nothing is withheld.

## 5. Equity capture overrides the operating thesis

A correct constraint thesis can still fail shareholders. A Singularity Research Fund profile (2026-04-01, secondary; quote verified in that report) relays the rule behind a long-to-bearish reversal on an AI-hosting company: "If the marketcap is $11 Billion and they're selling up to $6,000,000,000 worth of new shares against you in the open market — I would not go long until the ATM is finished", with executive stock compensation flagged as a further dilution channel. Operational rule (project-authored): record remaining ATM or shelf capacity as a share of market capitalization (`ATM_CAPACITY`); about half of market cap blocks a long entry until the program completes (a later reading of zero lifts it), and ≥5% is an overhang. Apply RESEARCH_METHOD step 6: grade financing as `NONE`, `MATERIAL_OVERHANG`, `STRUCTURAL_DISQUALIFIER` or `DESTROYED`, and record the operating thesis and equity capture separately. These grades are a manual research taxonomy, not the machine observation states of section 4a: they are never inferred from missing fields, `UNKNOWN`, `null` or `false`, and no machine state maps to `NONE` or `DESTROYED`.

**Pending corporate actions (equity capture).** A disclosed all-stock merger can redirect the target shareholder's upside to a fixed exchange ratio times the acquiring company's share price. Separate this conversion mechanics from the target's operating thesis: while the deal remains `PENDING`, withhold the target from Top20 rankings and public option candidates (`DEAL_PENDING_TARGET`), leave the acquirer's independent score unchanged, and visibly disclose the ratio and anticipated, *not guaranteed*, completion window on the acquirer. Re-review the official filing by `review_by`; `CLOSED` and `TERMINATED` are not silently treated as still pending. Example only: [LITE/MRVL SEC announcement dated 2026-11-02](https://www.sec.gov/Archives/edgar/data/0001633978/000119312526442758/d163169dex991.htm) states a fixed 4.500 MRVL shares per LITE share and an anticipated first-half 2028 close. A pending deal is not a price guarantee or permission to trade.

## 6. Macro overlays are separate from bottleneck theses

Reported energy positions framed as geopolitical hedges (LNG export, an integrated oil major; UNVERIFIED) show that portfolio overlays and bottleneck theses coexist. Keep macro overlays out of company scoring and never let macro data satisfy company-order evidence.

## 7. Risk, reflexivity and survivorship

Returns are self-reported and unaudited: the tracker lists +3,612% year-to-date (2026-06-11), a −49.4% July 2026 drawdown, +2,411.84% year-to-date (2026-08-15) and roughly 1.4x margin. Consequences for research:

- A drawdown is a timing and leverage fact, not proof that a thesis broke; a rally is not proof that it held. Serenity's own framing after the July drawdown (Bitget, 2026-07-17, secondary; quote verified in that report; leverage reportedly reduced afterwards): "If my prediction is that the inflection point in income will arrive in the second half of 2027, and now it's only 2026, then a decline lasting just a few weeks or months cannot prove that the investment logic has failed." Project rule: price moves are never phase signals; a thesis breaks only on dated fundamental evidence that the stated inflection will not arrive (customer loss, failed qualification, ramp slipping past the window, capture failure).
- A large following moves prices after posts (reflexivity). Posting dates are not entry prices.
- Losing and stopped ideas are less visible (survivorship). Retain failed and revised cases.
- Never copy sizing or leverage.

**Call calibration (G3, research only, no in-repo script).** A calibration pass over the schema-3 Serenity post chronology would, with a supplied adjusted-close price reader or the repository's existing offline captured Yahoo chart reader, produces per-symbol NEW_THESIS dates, +5/+20/+60 *trading-session* returns, hit shares, medians and explicitly counted unknown observations. See the optional `gap-b/CALIBRATION.json` research artifact (when generated); it is not a LINE payload. A separate dated, issuer/evidence-family HTTPS record can establish a descriptive validation-event lag; absent independently verified evidence, the lag is null. Never infer validation or a thesis phase from a price move. Public-post self-selection, missing failed ideas (survivorship), post-induced reflexivity, unverifiable execution price and non-independent adjusted-price methodology are explicit limitations; unknown returns never become misses or hits.

## 8. Falsifier checklist per candidate

- A qualified substitute ships at scale before the demand window closes.
- Competitor capacity starts earlier or larger than modelled.
- The architecture routes around the layer (for example pluggable optics persisting versus CPO).
- Customer loss, failed qualification or ramp delay.
- Demand deterioration, inventory build or price cuts.
- Margin or capture failure; dilutive financing.
- Export, geopolitical or input-material restrictions.
- Valuation already prices the success case.

## 9. Verification status and sources

On 2026-09-25 no Serenity original in this file could be re-verified (quotes above are verified only inside the named secondary reports): direct x.com retrieval returned HTTP403 and publish.x.com oEmbed HTTP 402. Section 10 records the 2026-10-18 checks through the public oEmbed redirect. No paid access or bypass is used. Every other dated Serenity item here stays UNVERIFIED until its original passage is retrieved through a permitted channel; the current stance on any ticker is unknown.

Tracker snapshot (retrieved 2026-09-25, single lineage, UNVERIFIED leads, not a watchlist): latest logged call 2026-09-17 (Intel CEO memory-pricing commentary); active groups photonics (AXTI, SIVE), memory (EWY), neocloud (NBIS), robotics (CCXI, 688017), macro/energy (NEXT, AIRO), AI demand (RPI). Run each through sections 1–5 and the phase engine; a listed ticker is not a candidate until its own evidence qualifies.

Sources (secondary unless noted, retrieved 2026-09-25):

- Tracker: https://semiconstocks.com/ (single lineage; self-reported returns)
- Timing and falsifier quotes: https://www.kucoin.com/news/flash/serenity-the-small-cap-tech-stock-god-calls-sive-the-most-attractive-cpo-stock-for-the-191st-time (2026-05-26); https://www.bitget.com/news/detail/12560605515359 (2026-07-17)
- Dilution rule: https://singularityresearchfund.substack.com/p/inside-the-mind-of-serenity-aleabitoreddit (2026-04-01)
- Reconstruction: https://johnsonlee.io/en/2026/06/06/serenity-methodology-cannot-be-skill/ (interpretation)
- Profiles: https://www.kucoin.com/blog/Who-Is-Serenity_ ; https://www.odaily.news/en/post/5210924 (promotional context only)
- Primary channel attempted: https://publish.x.com/oembed (HTTP 402)

## 10. Verified items (2026-10-18) and the signal-reading rules

Channel: X's public oEmbed (publish.twitter.com 301-redirects to publish.x.com; no login, no cookies; HTTP 200 means the post exists, 404 means it is gone). It confirms existence and the quoted passage only, never a current stance. Re-checked 2026-10-18 for the first item below (HTTP 200); the 2026-07-17 item keeps its 2026-10-18 research check.

| Date | Item | Verification class |
| --- | --- | --- |
| 2026-09-05 | "The memory bottleneck hasn't changed" (also CW lasers, substrates) after the MU/SNDK recovery | oEmbed OK, original, status 2096149203278037407 |
| 2026-07-17 | Drawdown of about 49 percent in the month; portfolio in AI chokepoints on margin; leverage reduced | oEmbed OK, original, status 2078150537074373117 |
| 2026-08 | Rotation "bottleneck to bottleneck" (AXTI to LITE, photonics); memory "done", optics "now", SiPh/CPO "emerging" | search snippet and tracker wording only, not retrieved |
| undated | IREN flipped from long to bearish after a $6B ATM | tracker only; the 120-day archive window (to 2026-10-17) holds no IREN exit post but "1 single share", "made amends" and "a much more favorable view after they finish their $6B ATM" (2026-09-24), so IREN reads MENTIONED |

These do not change any figure. Portfolio-state posts (drawdown, leverage) are context, not signals; they carry no ticker stance.

Reading rules in `scripts/serenity_signals.py` (schema 3, additive to schema 2):

**G2 per-post display-only classes (one class per counted original post × symbol).** Only after the existing exclusion/stance pass (retweets, removed oEmbed IDs, window, relay, satire, negation and third-party headers) do we classify chronological posts by (UTC date, post id, symbol). A post naming three or more recognized listings with no first-person stance is `WATCHLIST_MAP` unless it is a third-party header block; these are not the author's investments. The *first* personally bullish post of that symbol in the 120-day archive window is `NEW_THESIS` and records `first_thesis_at`; any later bullish post is `REAFFIRMATION`. After a previously observed bullish thesis, a first-person gain or clear retrospective "told you"/"called it"/up-percentage boast on that symbol without a bearish/trim stance is `VICTORY_LAP` (counted in `victory_laps_60d` only during its most recent 60 days). All remaining mentions, including satire, third-party trades, negated buys, relays and price action without a previously declared position are `OTHER` (relay-only posts are not counted and yield no event). `latest_post_type` is the chronologically most recent classification, independently of legacy latest stance. Every class is research source-view metadata only: no company facts, score, phase, constraint family, automatic ticker admissions, rankings or production LINE changes.

Original schema-2 interpretation, unmodified in schema 3:

- Relay: a clause naming a fund or its filing (Situational Awareness, Leopold, Aschenbrenner, 13F) with a reporting word (holdings, bought, sold, stake, filed ...) and no first-person word reports someone else's book. A post whose relay clauses exist and which has no first-person clause is a relay post; none of its tickers count (relay_mentions only). Otherwise only tickers that appear solely in relay clauses are relay. His own "my top holdings" is not relay. A symbol with relay mentions only gets no row. Replies keep full weight and are also counted in reply_mentions.
- Clauses: split on newline, ";", "!", "?", ". " before an uppercase letter, and at a comma when both sides hold a stance phrase. Matching order per clause: exit (bearish, weight 1), trim (bearish, weight 0.5), topic words (thesis_mentions, no stance), bullish (weight 1). A negation within three words cancels a bullish phrase; "holding" with a third-person subject is not first person; "long-term" is not "long"; "sold out of $X" is an exit but "sold out of capacity" and "sold out through 2027" are topics; "everything except X" does not apply to X; a phrase framed as a case ("a guide on how to do DD when shorting $X", "if you're long $X") states no stance, and a post he marks as satire or a joke ("this is satire", "don't take this seriously", "/s") gives no stance to any ticker it names (its mentions still count; live 2026-08-08, the NBIS "short" was a satire of another investor's trade). A phrase attaches to the nearest following ticker (and a plain list continuing it), else the nearest preceding one; a first-person trim or exit of "those positions" or "them" with no ticker in its clause applies to the previous clause's tickers, minus the excepted ones and names joined to them by "/" (live 2026-08-27: MU, SNDK, SIMO trimmed, Samsung and SK Hynix kept). A third-party header ("People on my X feed:", "Tech people in real life:") and the list under it give no stance (live 2026-09-13: the "Long $PLTR short $LULU" line lists other people's trades). First-person verbs (I or we within two tokens before the verb) add exits ("I sold", "dumped", "closed my", "scaled out of", "I'm out of"), trims ("scaled back", "took some off") and buys ("doubled down on", "loaded up on", "increased my position", "opened a position"); "should/could/would have", "shoulda", "wish I" and "if only I" before a phrase (about four words, not across a comma or "so"/"but") state no stance; selling puts, calls or options ("sold $X calls") is not an exit (live 2025-09-22: TSM calls closed for profit).
- Recency: bullish_decayed and bearish_decayed carry the 30-day decay. stance is BEARISH when the newest stance phrase is an exit and bearish_decayed >= 0.5 x bullish_decayed (an IREN-like flip, old bullish posts and recent exits); a lone recent trim after many bullish posts stays BULLISH. Otherwise BULLISH when bullish_decayed > 0, else MENTIONED.
- Mirror: source.mirror_lag_hours and mirror_status (FRESH up to 72 h, STALE up to 14 days, DEAD beyond) say how stale the public mirror is; the ranking recomputes it.
- oEmbed: under --refresh the strongest 25 symbols' latest and top posts are checked within 120 s (10 s per request); a post answering 404 is dropped for every ticker it names and the signals are rebuilt (two passes at most). Results are cached in data/cache/serenity_oembed_cache.json (OK 30 days, NOT_FOUND permanent, UNAVAILABLE retried).

## v6.2.0 R2 system operationalization (not a verbatim Serenity rule)

- Working capital is always relative: g = (1 + x) / (1 + revenue YoY) - 1 for the forensic divergence flags, the hardware INVENTORY/RECEIVABLES_ALIGNED gaps, the OUTPACING exit flags and LEAD_BULLWHIP_BLOCKED (g_inventory > 0.20). P_wc = exp(-2.5 (max(0, g - 0.15) + 0.6 max(0, g - 0.25) when MARGIN_ANOMALY)): continuous, no 30 % step. A receivable gap is capped at max(0, (DSO - 35) / 55) when DSO <= 55 days, blended out by 75 days. Hardware with accelerating demand and Sloan <= -0.02 (customer-prepaid backlog) has its inventory gap damped and is exempt from the bullwhip block; a blocked lead only cancels the boost (never below lead 0).
- P_sloan divides NI - CFO by avg assets + w (k NI - avg assets), w = sigmoid((revenue YoY - 0.35) / 0.05) x sigmoid((CFO/NI - 0.60) / 0.05), k = 2.5 + 1.5 sigmoid((FCF margin - 0.25) / 0.03) when FCF TTM > 0 else 2.5 (v6.3.0; was a 2.5 / 4 step at 25 %), NI annualised on a 1Q fallback: smooth and monotone; the raw Sloan of Theorem 29 is unchanged.
- Zero goodwill no longer hides acquired intangibles, >= 8 % dilution, negative CFO or negative FCF behind an asset jump. Unfunded burn (FCF margin <= -50 % without 4 quarters of cash, or <= -35 % with less) is SEVERE_FCF_BURN_UNFUNDED; any FCF margin under -15 % damps fragility continuously. A USD-reporting Xetra quote without a Euro par-value share is UNSPONSORED_SECONDARY_LISTING. A split-adjusted one-day fall of 35 % or more in the last 252 bars that never regained 85 % of the prior close multiplies an eligible score by 0.60 (ACUTE_DRAWDOWN_THESIS_BREAK).
- One seat per issuer: an SEC Tier-1 1:1 ordinary share trading at least 2x its other listings outranks its home quote; issuer roots skip generic leading words; only listings linked directly to the primary are removed (no transitive chain).

## v13.0.0 system operationalization & December 2026 Serenity synthesis (not a verbatim Serenity rule)

- **December 2026 public-thesis synthesis (source-view hypotheses only, never automatic scores or admissions):** (1) multi-year memory LTAs extending server DRAM, HBM and enterprise SSD commitments toward 2031-2035 (`005930.KS`, `000660.KS`, `MU`, `SNDK`) and specialty DRAM spillover (`3006.TW`, `2344.TW`); (2) optical interconnect financing divergence — non-dilutive customer-prepaid LTAs (`COHR`) versus serial `424B5` ATM equity issuance (`AAOI`), `MRVL` all-stock acquisition of `LITE` at a fixed 4.500 exchange ratio (`DEAL_PENDING_TARGET`), pluggable 800G/1.6T + NPO scaling before CPO (~2029) across CW-DFB/SOA (`5802.T`, `SIVE.ST`, `3363.TWO`, `6451.TW`, `3081.TWO`, `3105.TWO`, `3450.TW`) and 1.6T DSPs (`SMTC`, `MXL`), alongside the 3.2T GaAs VECSEL architecture-bypass falsifier against InP substrates (`AXTI`, `5802.T`); (3) advanced-packaging tools and materials (`6146.T`, `BESI.AS`, `042700.KS`, `3110.T`, `2802.T`, `4203.T`, `4063.T`, `4186.T`, `SOI.PA`, `AIXA.DE`, `093370.KS`, `TSEM`, `AEHR`), 800VDC SiC/GaN rack power (`XFAB.PA`, `STM`, `IFX.DE`, `NVTS`, `POWI`, `2059.TW`), humanoid precision reducers/actuators (`6324.T`, `6268.T`, `6481.T`) and NdFeB rare earths (`MP`, `UUUU`, `LYC.AX`, `NEO.TO`), commercial LEO backlog (`RKLB`/`VSAT`), and post-quantum CNSA 2.0 readiness vs cash-pile T-bill interest mirages (`semiconstocks.com/quantum`).
- **Archetype-faithful thesis labels & unclassified honesty:** `BOTTLENECK_THESIS` (`供給瓶頸主軸`) is restricted strictly to `HARDWARE_SUPPLY_BOTTLENECK`; strong unit economics in `SOFTWARE_CLOUD_NETWORK`, `BIOTECH_PHARMA_MEDTECH` and `CONSUMER_BRAND_PLATFORM` emit `PLATFORM_THESIS` (`平台網路主軸`), `COMMERCIAL_RAMP_THESIS` (`商化放量主軸`) and `COMPOUNDER_THESIS` (`品牌複利主軸`) respectively. Rows hitting `DEFAULT` archetype basis carry `archetype: null` on US and global paths alike and are excluded from `discovery_radar`.
- **Forensic cash-flow & financing precision:** non-operating interest windfalls on idle cash piles (`cash + short_term_investments >= revenue_ttm`, operating margin `< 10%`, estimated non-operating interest above `5%` of revenue) strip non-operating interest from `fcf_margin`/`owner_fcf_ttm` inside unit-economics and buyback evaluation (`NON_OPERATING_INTEREST_WINDFALL`) and revoke `FCF_POSITIVE_CONFIRMED`; material finance-lease principal payments (`> 5%` of revenue, `FinanceLeasePrincipalPayments` / IFRS `PaymentsOfLeaseLiabilitiesClassifiedAsFinancingActivities`) are deducted from operating FCF (`FINANCE_LEASE_CAPEX_DEDUCTED`); two or more `424B5` prospectus supplements within 12 months paired with active shelf or `>= 2%` share dilution trigger `SERIAL_ATM_OVERHANG` (`MATERIAL_OVERHANG` + `atm_slope`); US XBRL gross profit without any cost-of-revenue tag at `GP == Revenue` voids synthetic `100%` gross margin without clipping real high-margin pharma.
- **Cross-listing, financial/REIT gate & autonomous rotation:** ALL non-EUR Xetra (`.DE`) secondary quotes without Euro par-value shares exit as `UNSPONSORED_SECONDARY_LISTING`, and `dedupe_listings` deduplicates both Top-20 eligible rows and `discovery_radar` rows against primary listings; SIC `65xx`/`6719`/`6798`/`6799` and multilingual diversified-financial/real-estate sectors (`기타 금융업`, `不動產`, `부동산`, `real estate`) take `NON_OPERATING_FINANCIAL_SIC`, while bare `"broker"` is narrowed to `"stockbroker"`/`"brokerage"` so software message-broker descriptions never misfire; `select_nonsec_batch` caps Taiwan fast-lane priority (`tw_fund_priority_top: 25`) and places dynamic US `20-F`/`40-F` FPIs at priority slot 35 with dynamic facts-resolved currency, freshest-timestamp macro-phase selection, 6-bellwether trading calendar union, PIT-verified M&A delisting+closing auto-release, and PIT-direct `ord_now` contract-liability fallback (`rotation.model_version` `13.0.0`).

## v12.0.0 system operationalization (not a verbatim Serenity rule)

- Automated rotation runs on any publication slot (`01/09/17 UTC`), catching up any unsealed ledger day, re-diversifying `refresh_numbers`, preserving challenger `confirm_days` streaks across vacancy fills, and ordering `sticky_rank` by descending dominance lift (`Theorem 41`) from pre-diversification `sticky` seats so staircase blocks and cap deferrals never lock in.
- Missing COGS or synthetic `>= 98.5%` gross margin clears fake `100%` margin inputs and bounds Theorem 40 gross-profit payback from above via `GP_hat = R_run * max({0 < GM_k < 0.985}, default=1.0)` (`Theorem 42`, `VALUATION_GP_PROXY_UPPER`), while US `20-F` FPIs fall back to audited annual gross profit and ADR-ratio-adjusted shares.
- Retail 52/53-week quarters (`|D_t - D_{t-4}| >= 5` inside the strict `period_days_max_gap == 7` gate) normalize YoY by daily run-rate (`Theorem 43`); currencies losing over `18%` against USD (`-ln(X_t / X_{t-1y}) > 0.20`) deflate nominal local YoY toward real purchasing-power growth (`Theorem 44`, `FX_DEVALUATION_DEFLATED`).
- `compact_facts` preserves both same-filing multi-value dimensional conflicts (`conflicted_ends`) and later `10-Q/A` restatements (`Theorem 45`), upgrading `sec_pit` incrementally via `.v12_compact_stamp`; non-cash asset M&A roll-ups trigger the inorganic growth haircut even when cash or goodwill masks total-asset ratios.
- All 297 live global exchange sectors localize to Traditional Chinese (`sector_zh` plus archetype fallback), non-US Top 40 symbols receive sealed offline deep cards (`sr`, `px`, bilingual `ind`/`ind_en`) with zero new KV keys, and `rotation.model_version` `12.0.0` re-baselines once (`POOL_CUTOVER`).

## v11.0.0 system operationalization (not a verbatim Serenity rule)

- US-listed Foreign Private Issuers (`20-F`/`40-F`, discovered dynamically from SEC filings without any ticker list) receive a PIT-filtered quarterly overlay outside `pit_eval_cache` (`CE-142` preserved), cross-checked against audited `20-F`/`40-F` annual revenue (`<= 5%` USD / `<= 10%` non-USD FX) while AND-ing every SEC Tier-1 veto (`8-K`/`6-K`, `NT 20-F`, delisting, ATM/convert dilution, pending M&A, liquidity).
- Share-count dilution (`Theorem 36`) adjusts prior-year shares by verified stock-split ratios (XBRL comparative WASO restatement, explicit split-ratio tag, or PIT `split_events`) and unclamps `>= +500%` diluters, blocking reverse-split-plus-issuance traps while unblocking clean stock splits and zero-issuance pro-rata stock dividends; incremental price-bar updates re-base pre-split bars in place.
- Sloan accrual (`Theorem 37`) strips positive discontinued-operations gains and positive ASC 321 unrealized equity fair-value gains (`EquitySecuritiesFvNiUnrealizedGainLoss`) one-sidedly (losses are never added back); when ROA-adjusted excess accrual `e_sl <= sloan_tau`, `precision_score_v5` reports `SLOAN_ROA_SPARED` instead of `SLOAN_ACCRUAL_HIGH`.
- Non-US multi-quarter observations are fill-only under the audited residual bridge (`Theorem 38`); Taiwan names with two PIT-visible post-quarter monthly revenues confirm QTD YoY (`TW_MONTHLY_QTD_BRIDGE`); semi-annual reporters with 90-day-lagged `trailing*` series bridge H1 growth conservatively (`Theorem 39`); current and noncurrent contract liabilities sum before YoY and flag `ORDER_PREPAY_LEADING` when outpacing revenue by `>= 10 pp`.
- Valuation asymmetry (`Theorem 40`) computes gross-profit payback years `N = ln(1 + g M) / ln(1 + g)` from `M = EV / GP_run` and 2-period geometrically anchored organic growth `g` (`p_val = 1` for `N <= 6`, smooth decay to `0.60` above 6, strictly `1.0` when inputs are absent, zero price momentum), paired with an owner-FCF-funded net-buyback credit (`<= 1.03`); `rotation.model_version` `11.0.0` re-baselines once (`POOL_CUTOVER`).

## v10.0.0 system operationalization (not a verbatim Serenity rule)

- A non-US quarter missing from the feed is filled only by an exact accounting identity (FY minus three filed quarters, or H2 = FY minus H1) and only atomically: revenue, gross profit, operating income and net income are filled together or not at all; a name that still lacks a quarter exits as `QUARTER_FEED_GAP` (waiting list above the USD 200M floor), never `SEASONALITY_ALIENATION`.
- Year-over-year ratios (incremental operating margin, operating leverage, gross-margin change, receivable / inventory divergence) fall back to the same quarter a year earlier, so a ratio is never computed across mismatched periods.
- An NT late-filing notice whose stated period is on or after its filing date is invalid data; it is cured by the first original periodic filing on or after the notice, and the chronic-filer rule (two or more NTs in the window) is unchanged.
- Prices quoted in a sub-unit (agorot, cents, pence) are converted by the ISO 4217 minor-unit convention, not a ticker list.
- Capex bloat: when operating income is not positive, return on capital uses the lower of incremental ROC and EBIT / invested capital. FCF above revenue (client float in operating cash flow) voids `fcf_margin` / `fcf_ttm`, adds `CASHFLOW_FLOAT_ANOMALY` and withholds `FCF_POSITIVE_CONFIRMED` on US and non-US rows alike; cash burn is still penalised.
- `rotation.model_version` `10.0.0` re-baselines the pool once (`POOL_CUTOVER`, zero weekly turnover), because non-US scores changed meaning; no threshold was lowered and no industry is excluded.

## v9.0.0 system operationalization (not a verbatim Serenity rule)

- The Discovery Radar scores every industry with the same Serenity v5 model and the full forensic gate chain as the Top 20; there is no industry or ticker blacklist, so a pre-revenue clinical name is excluded only by the gates it fails (revenue floor, funding runway, dilution), never by its sector.
- A radar row passes every Serenity v5 gate (`V5_CONTINUOUS`, ready) but sits below the main-pool revenue or liquidity floor, scores at least `min_score` (50) and is tagged SMALL_CAP_DISCOVERY / LIQUIDITY_TIER_B by which floor it misses; the radar is display-only, never a seat and never a score input.
- A US quarter missing from XBRL is derived from a filed YTD total minus its filed quarters (`F1`) only when exactly one 80-119 day gap remains and neighbours stay within 0.5x-2x; amended filings (later `filed`) supersede originals, and a derived row is dated by its latest operand.
- When quarters still cannot sum to a TTM, LTM = FY + current YTD - prior YTD (`F1b`) from filed facts only; a reported TTM of zero stays zero and is never replaced by a fallback.

## v8.0.0 system operationalization (not a verbatim Serenity rule)

- Organic growth is cut only with acquisition evidence (M&A tokens or a positive goodwill + intangibles change, sized against prior assets); without it organic growth equals revenue YoY, so balance-sheet growth alone no longer discounts a fast grower.
- Hardware inventory gaps get relief of at most 0.65 when organic growth is high (logistic around 35%) and accruals are low; the relief uses organic growth, never raw YoY, so rebounds and acquisition spikes get none.
- A DEFAULT archetype basis (no SIC, keyword or sector match) uses the unit-economics prior, reports coverage 0 and a null archetype, and the thesis is capped at HYBRID: an unclassified name is never labelled a hardware bottleneck.
- US rows without RPO use contract-liability (prepayment) YoY from PIT filings, only when the larger side is at least 1% of TTM revenue.
- A Rule 12b-25 NT notice blocks until its PIT cure date (the matching 10-Q/10-K or amendment); two or more NT notices in the window mark a chronic late filer that stays blocked.
- A `rotation.model_version` change re-baselines the pool once (`POOL_CUTOVER`, no weekly quota spent); disqualified members leave the Top 20 at the next refresh.
- LINE cards lead with the same latest-quarter YoY as the list; FY YoY is the labelled secondary note.
- `serenity_archive.json` stays static: its producer `serenity_signals.py` was removed in v6.0.0 (`6c4c202c`). It feeds the research workbench only and has zero Top 20 impact.

## v7.0.0 system operationalization (not a verbatim Serenity rule)

- One gate tail for every row: US, global and Taiwan fallback rows share `finish_row`, so ACUTE_DRAWDOWN_THESIS_BREAK (score x 0.60) applies only to a row that already passed every gate, and `revenue_ttm_usd` and the Serenity audit are written the same way for all three. Taiwan fallback rows get the same forensic checks as other non-US rows.
- China A-shares: an exchange `*ST` or delisting-risk name exits as DELISTING_OR_DEREGISTRATION (EXCHANGE_ST_DELIST_RISK); a plain `ST` name keeps its row with EXCHANGE_ST_WARNING.
- Market identity comes from one registry (`config/markets-v1.json`, 43 suffixes); `.OL` is Norway and `.SW` Switzerland, never an EU default.
- Macro and regulatory context never enters a company score: the US Treasury par curve sits only in the industry rotation output, and TWSE/TPEx attention or disposition tags are labels; a list that cannot be fetched reads as unknown, never clean.

## v6.4.0 system operationalization (not a verbatim Serenity rule)

- China A-shares and Taiwan names take the official exchange sector (CSRC industry from SSE / SZSE, TWSE / TPEx 產業別) as industry text; CSRC 金融业 / 银行 / 保险 / 证券 join the non-operating financial exclusion, and CSRC / Taiwan sector words (软件、信息技术、医药、电力、燃气、采矿; 電腦、光電、資訊服務、燃氣、化學、水泥) join the archetype keywords. Keywords are generic sector words, never a ticker list.
- `Cache/pit_eval_cache.sqlite` changes no rule: a US row reuses only facts outputs fixed by the last filing filed on or before the evaluation day (`filed_wm`), recomputing staleness, freshness, liquidity, filing killers, ATM, pending, phase, lead confidence and the v5 score every day; a non-US row is reused only when every input it reads is unchanged. The cached path equals the uncached path row for row, and a later day's cache never reaches an earlier day.

## v6.3.0 system operationalization (not a verbatim Serenity rule)

- Capital return is shown, never scored: each sealed company card adds 資本回報 (buyback, dividends and SBC TTM in USD from PIT filings, SEC or Yahoo, plus share-count YoY); a missing item is omitted, never shown as 0. Live global cards add buyback and SBC as shares of revenue when Yahoo reports them.
- Non-US names feed the same FCF TTM and DSO (quarter-end receivables over annualised quarterly revenue) into the v5 score as US names, so the high-FCF Sloan damper and the DSO <= 55-day receivable valve apply alike.
- A SIC 7389 issuer (generic business services) whose industry text, name or Item 1 (a BNPL / consumer-lending keyword named at least twice) shows a lender takes NON_OPERATING_FINANCIAL_SIC, as SIC-less non-US issuers already did; keywords are generic, never a ticker list.
- The macro overview carries pool telemetry (verified lead-graph edges, the sign of each capex demand node's latest filed capex signal, Top20 lead / archetype / buyback / net-share-reduction / ATM counts); an industry card adds its Top20 overlap; a deep analysis whose leaders sit downstream of a capex edge verified by the pool day shows those nodes' PIT capex direction instead of "unmeasured".

**Evidence layer (v7.0.0 T4, display/audit only).** `serenity_archetypes.confidence6` emits six separate axes (factual evidence, dependency, company capture, source-view freshness, timing, identity) and never collapses them into one grade. `bottleneck_assessment` keeps `position` UNKNOWN and `substitution_years` null unless demand ramp, effective supply and substitution time are each evidence-bound. `order_claims` grounds the LINE order columns: `ord_now` is SUPPORTED only from a PIT RPO, backlog or contract-liability figure, else `未揭露（無可靠公開訂單數字）`; `ord_est` is INFERENCE only from an analyst consensus, else `無可靠公開預估`. These ride inside the existing sealed company `sr` block (zero new KV keys). `bottleneck_top20_v3` quarantines any `@stockgodserenity` record before parsing (`quarantined_identity_count`) and labels each signal's source-view lifecycle (ACTIVE, AGING, STALE, SUPERSEDED, REVERSED, ARCHIVE_ONLY). None of these fields changes `score_v5` or the rank key.

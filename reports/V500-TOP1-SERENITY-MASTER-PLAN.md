# Investor Intelligence v5.0 完整開發計畫書（TOP1 分析師邏輯 × Serenity 精準架構 × /rules × /teamwork × /goal）

> **科學誠實聲明**：任何量化或基本面模型在金融市場中皆**無法保證** 100 倍股價報酬；存在競爭套利、流動性衝擊與週期反轉風險。本計畫所追求之「100 倍智能化與精準度」，其可驗證定義為：在嚴格 Point-in-Time（PIT，`t_period <= t_observed <= t_dec`）零前視洩漏約束下，消除高成長同分飽和、消除非美 23 後綴排程飢餓、強化股本稀釋／應計品質乘法阻尼、導入負利潤率誠實拒答與自動化紅隊反論證，以極大化經稀釋與尾部風險調整後的「每股非對稱複利期望值」。

---

## 一、兩輪 Gemini Web 對抗辯論收斂矩陣（4 Carbon × 4 Hydrogen，皆以最高推理「高 詳盡」完成）

| 前沿戰場 | 4 Carbon CIO/架構師提案 | 4 Hydrogen 風控長/SRE 質疑與裁決 | v5.0 收斂定案結果（雙邊最嚴安全界） |
| :--- | :--- | :--- | :--- |
| **Frontier A**：連續排名與反操弄 | Log-Asinh Algebraic Sigmoid $\psi(x;\mu,\tau)$；缺值先驗 $\pi_k=0.35<0.50$；$B=0.45G+0.40U_a+0.15\tilde{L}$；阻尼原設下界 `0.58`/`0.75`。 | `[VETO & MODIFY]` 否決 `0.58`/`0.75` 淺地板；要求無硬正數地板指數衰減、有機成長／M&A 截斷、`SupplyChainLeadGraph` 排除 Item 1A 與下游庫存倒置；保留 B33 黃金鎖。 | **定案**：採 `Log-Asinh` + `pi_k=0.35` + 深穿透指數阻尼 `D_dil = exp(-lambda_d * max(0, d - 0.02))`（`lambda_d=3.5`，ATM 加倍 `7.0`）、`P_sloan = exp(-6.0*max(0, s-0.05))`（缺質折 `0.88`）、`P_wc = exp(-2.5*max(0, g_wc-0.15))`（`MARGIN_ANOMALY` 再乘 `0.70`）、`organic_growth_haircut`（M&A／里程碑暴衝乘 `0.65`）、Item 1A 與反長鞭過濾、`rotation.min_delta: 3.0`（經反洗刷實證保留 `3.0` 防 `+-2.0` 雜訊翻轉，連 2 週期 + 每日上限 3 檔）；保留舊 `capture_score` 與 `t11.score`。 |
| **Frontier B**：全球 24 後綴無飢餓漏斗 | `NON_SEC_SUFFIXES` 擴至 23 非美（24 後綴/18 市場）；`refresh_hours=1.0`；H1/H2 半年報正規化；`GBp` 50x 隔離；DRR `sqrt(N_m)+2`。 | `[VETO & MODIFY]` 否決從 `period_end` 45 天均一扣分；要求改用「法定申報逾期天數」、`ecb_fx_reference.py` 流量均匯 vs 存量即期切分、5 日停牌剔除、`DELISTED` 紀錄，且離峰批次必須下調保護 `2400s` 時限。 | **定案**：對齊 23 非美後綴＋補齊 6 交易所鍵；採「法定逾期基準」`F_fresh = exp(-0.015 * Overdue)`（季報寬限 `151d`、SEC `136d`、IFRS 半年報 `272d`、`>90d` 逾期強制淘汰；台股需湊滿完整 3 個月方允許 `0.70/0.30` 橋接）；`fx_daily` 表支援流量均匯與存量即期；`120` 價格探針＋`75` DRR 財報抓取＋`1,650s` 單調時鐘熔斷＋SQLite WAL 模式每 25 筆提交；不觸動 `nonus_lookup_t13.build(UNIVERSE)` 預設黃金鎖。 |
| **Frontier C**：動態新興瓶頸發現 | `n_c >= 5`、`b_c >= 0.60`、`eta_top1 <= 0.55`、`kappa_0 = 6`、僅依 SEC XBRL 鎖定 `DISCOVERY`。 | `[MODIFY]` 要求 `n_c >= 8`、跨法域雙源、`kappa_0 = 10`；`[VETO 2]` 禁止引入 ML/向量資料庫。 | **定案雙軌寡占安全門檻**：個股硬篩單季營收 `>= $25M`（或市值 `>= $300M`、DV `>= $1M`）；一般群聚要求 SEC `n_c >= 8`；硬體寡占條款允許 `6 <= n_sec < 8` 但必須中位季營收 `>= $150M` 且加計 `global_pit.sqlite` 全球同業 `n_global >= 8`；`b_c >= 0.625`、`eta_top1 <= 0.50`、20–80% Winsorization、`kappa_0 = 10`、`Z_c >= 2.2`（連 2 季遲滯）；單源鎖死 `DISCOVERY`，須 `>= 2` 獨立證據家族才升 `EARLY_VALIDATION`。 |
| **Frontier D**：估值 × 紅隊 × 閉環校準 | Regime 2 `EV_UE(g)` 求解隱含成長；第 9 節紅隊驗屍；HAC Sharpe＋交錯袖套 MaxDD＋DSR＋Kelly 上限 `0.15`。 | `[VETO & MODIFY]` 嚴禁對 `EBIT <= 0 AND FCF <= 0` 輸出任何 `target_price` 或情境價區間；`[VETO 4]` 禁止萬次蒙地卡羅；要求 `N_eff < 12` 凱利退化保護。 | **定案三體制互斥契約**：(1) `POSITIVE_CASHFLOW`：允許確定性 `0 < V_Bear < V_Base < V_Bull` 與 `3x3` 敏感度矩陣；(2) `IMPLIED_EXPECTATION_ONLY`（`GP > 0` 但 `EBIT <= 0 且 FCF <= 0`）：強制 `target_price = None, scenarios = None`，僅輸出單調 `EV_UE(g)` 反解之 `g_imp_UE`（標註 `ARCHETYPE_GP_CONVERSION_UNCONFIRMED`）、跑道季數（`< 6` 標 `RUNWAY_CRITICAL`）與 `ev_gp_to_growth`；(3) `PRE_COMMERCIAL_NO_FUNDAMENTAL_ANCHOR`（`GP <= 0`）：`kelly_fraction_ref = 0.0`。第 9 節紅隊強制通過 `verify_citations`；回測嚴守 `exit_day <= as_of`、HAC + Staggered-Sleeve MaxDD、小樣本安全退化。 |
| **Frontier E**：雙軌載荷與資源鎖 | `card.sr.{ue, fq, lc, vg, rt}` 僅對 Active 30 檔輸出；新增 0 KV 鍵、0 PUT；net LOC ~1,980。 | `[VETO 1 & 3]` Worker 零排序／零模型；強制白名單投影、禁止 `A_B` 英文底線觸發 `humanizeStatusText`、全分片 `<= 58,500B` 安全預檢。 | **定案**：純中文無底線短訊進入 `card.sr` 選填鍵；封存端正則斷言 `denylist-v1.json` + `W1` + 無 `A_B` 誤觸發；`58,500B` 自動降級截斷（`<= 60,000B` 硬鎖）；`V352_UX="0"` 位元組零退化；新增 SymPy Theorem 9–13 與 CE-47–CE-58。 |

---

## 二、`/rules` 不可逾越基線與新增 v5.0 十條硬紅線

### 2.1 既有不可變契約（任何波次皆禁止破壞）
1. **分支與發版鎖**：`v3.8.0-opt == 58d968e708a3083304c6cbcb97de1290be51ba6f` 與 `gh/main == 548532560a7b18d3b28822b7ce8435af5f76fe2d` 永不更動；Draft PR #44 維持草稿、絕不合併。
2. **黃金夾具與向下相容鎖**：`nonus_lookup_t13.build(UNIVERSE) == tests/fixtures/v348-lookup-lk.json` 預設路徑位元組一致；`bottleneck_top20_v3.capture_score` 與 `sec_universe_t11a.score` 保持原有契約；`V352_UX="0"` 6 檔 108 項回滾合約測試 100% 通過；`core.test.ts:20`（明確 `每週期權` 不改標）、`tests/test_v358_u4.py:36`、`tests/test_w1_legacy_label_guard.py:38` 全通過。
3. **隱私與資源天花板**：`TOTAL_CODE_LINES <= 58,000`（目前 `53,466` 行，v5.0 目標增量 `<= +2,400` 行，完工控制於 `<= 55,900` 行，預留 `> 2,100` 行安全緩衝）；`DANGLING_PY == 0`；打包成員 `[3450, 3850]`；公開 Worker `model_calls == 0`；每日 KV PUT `<= 549 < 550`；`v213:vm:company:v1*` 分片 `<= 60,000B`（預檢線 `58,500B`）；懶載入 Blob `<= 100,000B`；`state/STATUS.md < 6,000B`、`README.md <= 5,000B`、`AGENTS.md <= 6,000B`；嚴禁任何密鑰、`.workers.dev`、32 位元十六進位 Cloudflare ID 或個人本機路徑進入程式碼、報告或 PR。

### 2.2 新增 v5.0 十條架構紅線（R-V5-01 .. R-V5-10）
- **R-V5-01（連續非飽和與 < 100 鎖定）**：`precision_score_v5` 對有效成長與效率指標嚴格遞增，輸出 6 位小數且嚴格有界於 `(0, 99.999999]`。
- **R-V5-02（缺失特徵嚴格劣於中位數）**：缺漏基本面規則採用貝氏保守先驗 `pi_k = 0.35 < psi(mu_k) = 0.50`。
- **R-V5-03（稀釋與應計深穿透阻尼）**：稀釋 `D_dil`、Sloan `P_sloan` 與營運資金背離 `P_wc` 全採無人工正數地板之指數衰減（`(0, 1]`），結合 `organic_growth_haircut`（M&A／里程碑暴衝乘 `0.65`）。
- **R-V5-04（供應鏈圖譜因果與出度防火牆）**：`SupplyChainLeadGraph` 總權重鎖死 `0.15`，拒收 Item 1A 風險共現、實施出度縮放 `1/max(1, k_out/3)`、下游庫存堆積 `inv_yoy - rev_yoy > 0.15` 或 Tier-1 未過時正向領先加成強制為 `0`。
- **R-V5-05（法定逾期基準新鮮度與雙軌匯率）**：半年報（165–200 天）流量除 2 正規化並享有 `272d` 法定新鮮窗；逾期衰減以 `C_r + G_r` 起算；損益／現金流用期間平均匯率 `flow_avg_fx_usd`，市值／資產負債用期末即期 `spot_fx_usd`；台股須湊滿完整季 3 個月官方月營收方得 `0.70/0.30` 橋接。
- **R-V5-06（便士 50x 隔離與流動性／退市守門）**：偵測 `.L` 50x 跨表異常觸發 `CURRENCY_SCALE_QUARANTINE`；近 5 日有 `>= 2` 日停牌或零成交剔除（`HALTED_OR_ILLIQUID`）；退市標的保留於 `global_pit.sqlite` 且維持嚴格因果序 `t_period <= t_observed <= t_dec`。
- **R-V5-07（動態產業群聚雙軌寡占門檻）**：成分股營收 `>= $25M`、一般群聚 `n_c >= 8` 或寡占硬體條款（`6 <= n_sec < 8` 且中位季營收 `>= $150M` 且全球 `n_global >= 8`）、廣度 `b_c >= 0.625`、單龍頭 `eta_top1 <= 0.50`、`kappa_0 = 10`、雙季 `Z_c >= 2.2`；單源鎖死 `DISCOVERY`。
- **R-V5-08（負利潤率禁設目標價紅線）**：`EBIT <= 0 且 FCF <= 0` 時強制 `target_price = None`、`scenarios = None`，僅允許 `EV_UE(g)` 求解隱含預期與現金跑道；`GP <= 0` 時鎖死 `kelly_fraction_ref = 0.0`。
- **R-V5-09（無前視 HAC 回測與凱利安全退化）**：回測僅納入 `exit_day <= as_of` 已結算窗口，採 Newey-West HAC 與交錯袖套 MaxDD；當 `N_eff < 12` 或 `DSR <= 0.50` 時鎖死保守退化凱利並受上限 `0.15` 約束。
- **R-V5-10（公開白名單投影與 1,650s／58.5KB 護欄）**：封存端強制無 `A_B` 英文底線與 `denylist-v1.json` 零命中、`58,500B` 自動裁剪、離峰 `1,650s` 單調時鐘熔斷與 SQLite WAL。

---

## 三、五大前沿精確模組與數學規格

### 3.1 Frontier A：非飽和精準評分核（`scripts/serenity_archetypes.py`、`sec_universe_t11a.py`、`dynamic_pool.py`）
1. **`log_asinh_sigmoid(x, mu, tau)`**：
   - `w = asinh((x - mu) / tau)`，`psi = 0.5 * (1.0 + w / sqrt(1.0 + w*w))`（`tau > 0`），缺值 `x is None` 取先驗 `0.35`。
2. **`organic_growth_haircut(metrics)`**：
   - 若觸發 `assets_yoy >= max(0.35, 1.35 * rev_yoy)`、`goodwill_delta / prior_rev >= 0.15`、（`rev_yoy > 1.50` 且 `goodwill_delta / max(rev_delta, 1e-9) > 1.5`）、或（`ocf < 0` 且 `rev_yoy > 2.0`），將成長率壓縮為 `min(rev_yoy, (1 + rev_yoy) / (1 + 0.75 * max(0.0, assets_yoy - 0.20, max(0.0, shares_yoy))) - 1)` 並施加 `M_org = 0.65` 與 `MA_INORGANIC_DISCOUNT`。
   - 若屬於生技或前期單季 `rev_yoy > 3.0` 且 `revenue_yoy_prev <= 0`（一次性里程碑），改以兩季幾何複合率 `sqrt((1 + max(-0.9, g_t)) * (1 + max(-0.9, g_{t-1}))) - 1` 進入成長核。
3. **`precision_score_v5(symbol, sic, industry_text, metrics, *, lead_confidence=None, freshness=1.0, tier1_eligible=True, cfg=None)`**：
   - 成長核 `G_org = 0.50*psi_tilde(g_org; 0.25, 0.35) + 0.25*psi_tilde(g_org - g_prev; 0.05, 0.15) + 0.25*psi_tilde(delta_m_lift; 0.04, 0.10)`。
   - 6 大原型單元經濟核 `U_a = sum(w_{a,k} * psi_tilde(x_k; mu_{a,k}, tau_{a,k}))`（參數讀取 `config/serenity-industry-archetypes-v1.json` 之 `precision_v5.kernels`；對不適用欄位跳過並重歸一化適用維度權重）。
   - 供應鏈領先項 `L_tilde`：若 `not tier1_eligible` 或 `LEAD_BULLWHIP_BLOCKED` 則 `0.0`；若 `lead_confidence is None` 則 `0.35`；否則 `psi(lead_confidence; 0.0, 0.35)`。
   - 基底合成：`B = 0.45 * G_org + 0.40 * U_a + 0.15 * L_tilde`。
   - 乘法阻尼：
     - `slope_d = 7.0 if ATM_SALES_OVERHANG else 3.5` -> `D_dil = exp(-slope_d * max(0.0, shares_yoy - 0.02))`（若 `shares_yoy is None` 取未驗證折減 `0.94`）。
     - `P_sloan = exp(-6.0 * max(0.0, sloan - 0.05))`（若 `sloan is None` 取 `0.88`）。
     - `g_wc = max(0.0, (ar_yoy or rev_yoy) - rev_yoy, (inv_yoy or rev_yoy) - rev_yoy)` -> `P_wc = exp(-2.5 * max(0.0, g_wc - 0.15)) * (0.70 if MARGIN_ANOMALY else 1.0)`。
   - 輸出：`score = min(99.999999, round(100.0 * B * freshness * D_dil * P_sloan * P_wc * M_org, 6))` 連同完整分解與觸發原因碼。
4. **`SupplyChainLeadGraph` 增強**：建邊時拒收 `source_section in {"ITEM_1A", "RISK_FACTORS"}` 或文字含 `"depend on" / "reliance on" / "sole source"`；計算出度縮放 `w_eff = w / max(1.0, out_deg / 3.0)`；`propagate` 檢查下游庫存差異常（或傳入下游指標時標記 `LEAD_BULLWHIP_BLOCKED`）。

### 3.2 Frontier B：24 後綴全球漏斗與 PIT SQLite（`yahoo_timeseries.py`、`global_universe.py`、`global_pit_store.py`、`build_t05_prices_fx.py`、`v345_collect.py`）
1. **`yahoo_timeseries.py`**：`NON_SEC_SUFFIXES` 同步 `global_universe.py` 全數 23 個非美後綴（含 US 合計 24 後綴／18 市場）。
2. **`global_universe.py`**：
   - 補齊 `VENUE_TO_SUFFIX`：`"SGX": ".SI", "SINGAPORE EXCHANGE": ".SI", "NASDAQ HELSINKI": ".HE", "NASDAQ COPENHAGEN": ".CO", "OSLO BORS": ".OL", "EURONEXT OSLO": ".OL", "NASDAQ ICELAND": ".IC"`。
   - 新增 `statutory_freshness(period_ends, market, asof, *, basis=None) -> tuple[float, str, int]`：依 `QUARTERLY_SEC (136d)`、`QUARTERLY_NON_SEC (151d)`、`SEMI_ANNUAL (272d)`、`TW_MONTHLY_HYBRID` 計算 `overdue_days` 與 `exp(-0.015 * overdue_days)`；`overdue_days > 90` 附帶 `STALE_FILING_OVERDUE` 硬淘汰原因。
   - 新增 `is_halted_5d(bars, asof_idx)`：近 5 交易日 `volume <= 0` 或零振幅無量鎖死 `>= 2` 日即回傳 `True`（`HALTED_OR_ILLIQUID`）。
   - 台股月營收嚴格橋接：僅當完整季度 3 個月皆取得官方公告且過 `_tw_ym_pit_ok`，計算 `0.70 * g_tw_3m + 0.30 * g_{q-1,audited}`；不足 3 個月絕不覆寫核心 `revenue_yoy`。
   - 半年報正規化（`165..200d`）拆分單季等效並計算 `SEMI_ANNUAL_2H_BASIS` 與 `50x` 跨表幣別倍數隔離（`CURRENCY_SCALE_QUARANTINE`）。
   - DRR 無飢餓排程：以 `w_m = sqrt(N_m) + 2` 維護各市場赤字計數器並優先處理最舊或未抓取之高流動標的；動態池評估全面切換至 `precision_score_v5` 並確保合格非美標的零排擠（維持現有公開／本機分軌邊界，`nonus_lookup_t13` 不改預設輸出）。
3. **`global_pit_store.py` & `build_t05_prices_fx.py` & `v345_collect.py`**：
   - `global_pit.sqlite` 強制啟用 `PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL; PRAGMA busy_timeout=5000;`；新增 `fx_daily(ccy, rate_date, usd_per_unit, source_id)`、`upsert_fx_daily`、`flow_avg_fx_usd`（流量期間均價）、`spot_fx_usd`（存量即期），並在 `filings_cursor`／成員中繼資料支援不可變 `DELISTED` 與 `restatement` 追加不覆寫規則。
   - `v345_collect.py`：`nonsec_fundamentals` `refresh_hours: 1.0`；單次上限調整為 `75` 檔基本面＋`120` 檔價格冷探針；內建 `1,650s` 單調時鐘全局熔斷器＋距下個封存槽 `< 15m` 退避＋連 3 次 `429` 熔斷；每 25 筆提交交易，確保永不撞擊 `2400s` deadline。

### 3.3 Frontier C：動態新興瓶頸發現（`industry_rotation.py`、`build_v213_macro_industry_research.py`）
- 新增 `discover_emerging_clusters(frames, sic_map, global_peers, prior_state, config, today)`：
  - 過濾低品質個股（`q_rev_usd >= $25M` 且非 `BROKEN`）；按 SIC-4 分群。
  - 檢查雙軌門檻（一般 `n_c >= 8`；或寡占硬體 `6 <= n_sec < 8` 且中位 `q_rev >= $150M` 且全球 `n_global >= 8`）、廣度 `b_c >= 0.625`、`eta_top1 <= 0.50`。
  - `[20%, 80%]` Winsorization ＋ James-Stein 收縮 `kappa_0 = 10` ＋ MAD 標準化 `Z_c >= 2.2`（需連 2 季 `q` 與 `q-1` 遲滯確認），最多提名 5 個 `emerging_sic_XXXX`。
  - 證據獨立性封頂：單源鎖定 `DISCOVERY`，須取得 `>= 2` 獨立證據家族（`sec_xbrl_issuers`, `sec_xbrl_backlog >= 3`, `bls_ppi >= 3%`, `taiwan_or_global_peers >= 3 @ >=20%`）且存貨未背離方升 `EARLY_VALIDATION`。僅輸出至執行期快取與巨集 Blob，不更動 Git 內 `config/industry-rotation-v1.json` 靜態結構。

### 3.4 Frontier D：三體制估值、第 9 節紅隊與 HAC/Kelly（`workbench_valuation.py`、`workbench_dossier.py`、`workbench_backtest_pit.py`、`workbench_cli.py`）
- **`workbench_valuation.py`**：新增 `steady_state_ev_ue(cagr_pct, gp_usd, eta, pv_burn_usd, r=0.10, g_t=0.03)` 與 `implied_expectation_only(...)`。嚴格執行三大互斥體制：正現金流／EBIT 輸出確定性 `0 < V_Bear < V_Base < V_Bull` 與 `3x3` 敏感度矩陣；負 EBIT 且負 FCF 但正毛利僅輸出 `IMPLIED_EXPECTATION_ONLY`（`target_price=None, scenarios=None`、`g_imp_UE` 標註 `ARCHETYPE_GP_CONVERSION_UNCONFIRMED`、`runway_quarters`、`ev_gp_to_growth`）；負或零毛利輸出 `PRE_COMMERCIAL_NO_FUNDAMENTAL_ANCHOR` 與 `kelly_fraction_ref=0.0`。
- **`workbench_dossier.py`**：`SECTIONS` 擴為 9 節，新增 `build_red_team_section(ctx, ev)`，自動結合產業反轉／稀釋跑道／隱含預期與 `ev.line(...)` 嚴格引用綁定，100% 通過 `verify_citations`。
- **`workbench_backtest_pit.py` & `workbench_cli.py`**：嚴格剔除 `exit_day > as_of`；實作交錯袖套權益曲線 `staggered_max_drawdown`、Newey-West Bartlett HAC `newey_west_sharpe`、`deflated_sharpe_ratio`、`N_eff` 與 `calibrate_kelly_v5`（當 `N_eff < 12` 標記 `INSUFFICIENT_OOS_HISTORY` 且與 `DSR <= 0.50` 皆強制壓縮至安全保守值，`0.0 <= kelly <= 0.15`；Regime 3 / 緊急跑道 / 否決項目強制 `0.0`）。

### 3.5 Frontier E：公開 LINE 遙測投影與預算硬鎖（`v349_seal_blocks.py`、`v342_sec_seal.py`、`v345_view_models.py`、`cloud/src/v213/*`）
- `v342_sec_seal.py` 之 `serenity_blocks()` 擴充選填純中文欄位 `ue, fq, lc, vg, rt`（僅對 Active 30 檔輸出；僅使用白名單「非目標價」或純事實字眼；內建正則斷言 `denylist-v1.json` 零違規與零 `\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b` 防 `humanizeStatusText` 誤殺）；`lk_rows` 對齊全數 23 個非美後綴。
- `v345_view_models.py` 增設 `COMPANY_SHARD_SAFE_PREFLIGHT_BYTES = 58_500`，依序先剝離選填 `sr.{rt,vg,lc}`、再縮減 lookup（`120->80->50`）確保 3 分片永不逼近 `60,000B`。
- `cloud/src/v213/v345-view-models.ts` 與 `v352-ux.ts` 僅在 `V352_UX="1"` 分支解析並繪製選填 `sr.{ue,fq,lc,vg,rt}`；`V352_UX="0"` 分支 100% 不碰 `sr`。

---

## 四、`/teamwork` 平行波次與零重疊檔案所有權表

### 預估行數帳本（現況 `53,466` -> 完工 `~55,446 <= 58,000`，預留 `> 2,500` 行空間）

| 波次與子代理角色 | 嚴格獨占修改檔案（零重疊） | 核心交付與行數增量預算 |
| :--- | :--- | :--- |
| **Wave 1A**：核心評分與新興產業工程師 | `config/serenity-industry-archetypes-v1.json`, `config/industry-rotation-v1.json`, `scripts/serenity_archetypes.py`, `scripts/sec_universe_t11a.py`, `scripts/dynamic_pool.py`, `scripts/industry_rotation.py`, `scripts/build_v213_macro_industry_research.py` | 實作 `log_asinh_sigmoid`, `organic_growth_haircut`, `precision_score_v5`, 反共現/反長鞭 `SupplyChainLeadGraph`, 雙軌 `discover_emerging_clusters`（預期 `<= +520` 行） |
| **Wave 1B**：全球 24 後綴漏斗與 PIT 工程師 | `config/dynamic-pool-v1.json`, `scripts/yahoo_timeseries.py`, `scripts/global_universe.py`, `scripts/global_pit_store.py`, `scripts/build_t05_prices_fx.py`, `scripts/v345_collect.py` | 對齊 23 非美後綴＋6 交易所鍵、`statutory_freshness`、台股 3 月完整橋接、IFRS 半年報正規化、`is_halted_5d`、`fx_daily` 雙軌匯率、DRR 輪詢、`1,650s` 熔斷＋WAL（預期 `<= +380` 行） |
| **Wave 1C**：全體制估值、紅隊與 HAC 回測工程師 | `scripts/workbench_valuation.py`, `scripts/workbench_dossier.py`, `scripts/workbench_backtest_pit.py`, `scripts/workbench_cli.py` | 實作三體制互斥估值、`steady_state_ev_ue`、第 9 節紅隊驗屍、`staggered_max_drawdown`, `newey_west_sharpe`, `deflated_sharpe_ratio`, `calibrate_kelly_v5`（預期 `<= +450` 行） |
| **Wave 2A**（Wave 1 完成後啟動）：LINE 封存與前端工程師 | `scripts/v349_seal_blocks.py`, `scripts/v342_sec_seal.py`, `scripts/v345_view_models.py`, `cloud/src/v213/v345-view-models.ts`, `cloud/src/v213/v352-ux.ts`, `cloud/test/v360-denylist.test.ts`, `cloud/test/v380-global-top20.test.ts` | 實作 `sr.{ue,fq,lc,vg,rt}` 白名單純中文投影、`58,500B` 自動降級預檢、TS 選填渲染（嚴保 `V352_UX="0"` 不變）與 Worker 測試（預期 `<= +200` 行） |
| **Wave 2B**（Wave 1 完成後啟動）：SymPy 定理與反例測試工程師 | `tests/test_v400_properties_and_invariants.py`, `reports/V400-FORMAL-INVARIANTS-PROOF.md`, `brain_artifact_formal_invariants_proof` | 實作 SymPy 1.14.0 **Theorem 9..13** 符號證明、隨機化性質測試與對抗反例 **CE-47..CE-58** 表驅動驗證（預期 `<= +580` 行） |

> 註：合計淨增預估 `~2,130` 行，完工總行數 `~55,596 <= 58,000`，`DANGLING_PY == 0`。跨波依賴介面（`precision_score_v5`、`statutory_freshness`、`flow_avg_fx_usd`、`discover_emerging_clusters`、`calibrate_kelly_v5` 等函式簽名）已於第三章完全固定，確保 Wave 1 三名代理平行編輯互不衝突；Wave 1 完成後由協調者做介面整合冒煙檢驗，再平行執行 Wave 2。

---

## 五、形式化證明與反例矩陣摘要（Theorem 9–13 × CE-47–CE-58）

| 形式化定理 / 反例 | 數學性質與對抗攻擊驗證核心 |
| :--- | :--- |
| **Theorem 9 & CE-47..CE-51** | SymPy 證明 $\partial \psi / \partial x > 0$ 全實數嚴格單調、$\pi_k = 0.35 < \psi(\mu_k)=0.50$、指數阻尼 $D_{\text{dil}}, P_{\text{sloan}}, P_{\text{wc}} \to 0^+$；反例鎖死：100.0 平手消滅（CE-47）、隱匿 RPO 劣於揭露（CE-48）、+400% 股本稀釋敗於乾淨 +28% 複利股（CE-49）、M&A／里程碑幻覺降權（CE-50）、Item 1A 共現與下游庫存堆積封鎖領先加分（CE-51）。 |
| **Theorem 10, 11 & CE-52..CE-54, CE-56** | SymPy 證明 DRR $\sqrt{N_m}+2 > 0$ 有界等待輪數與分段法定新鮮度 $F_{\text{fresh}}$（IFRS 半年報 `<= 272d` 恆為 `1.0`）；反例鎖死：H1/H2 190d 不誤殺且台股單月營收禁覆寫季報（CE-52）、`.L` `GBp` `100.43x` 跳變觸發 `CURRENCY_SCALE_QUARANTINE`（CE-53）、5 日停牌 `>= 2` 剔除＋退市 `DELISTED` 時光機隔離（CE-54）、429 風暴＋20h 重疊在 `< 2,400s`（1,650s 熔斷）內潔淨落盤（CE-56）。 |
| **CE-55** | 動態產業發現反微盤綁架：5 家微盤股假群聚與單龍頭佔比 68% 群聚雙雙被拒；6 家美股硬體寡占（中位 `$220M`）＋ 3 家全球同業合法進入 `DISCOVERY`。 |
| **Theorem 12, 13 & CE-53(Val)/CE-57..CE-58** | SymPy 展開多項式係數恆正證明 $\partial \text{EV}_{\text{UE}}/\partial g > 0$（唯一實根）與負利潤率 `target_price is None`；證明 `SE_HAC >= SE_iid` 與 `0 <= f_Kelly_v5 <= 0.15`（`N_eff < 12` 強制保護）；反例覆蓋負利潤率SaaS/生技拒答（CE-56）、回測排除未來視窗與小樣本凱利保護（CE-57）、滿載分片 `<= 58,500B` ＋ `denylist-v1` ＋ `W1` ＋ `humanizeStatusText` 零誤殺 ＋ `V352_UX="0"` 位元組一致（CE-58）。 |

---

## 六、`/goal` 端到端驗證、發布與同步清單（Stage 2 – Stage 3）
1. **本地全量驗證零失敗**：`scripts/security_check.py`、6 道儲存庫閘門、`TOTAL_CODE_LINES <= 58,000`、`DANGLING_PY == 0`、`t13` Golden Match (`True`)、`cd cloud && npx tsc --noEmit && npx vitest run`、`V352_UX="0"` 6 檔全過、平行 Python `pytest` 全數通過（包含 `Theorem 1..13` 與 `CE-1..CE-58`）。
2. **雙模型 Gemini Web 最終審查 `VERDICT: GO`**：將 `v4.0-ultra` 壓縮重建至乾淨 `review/v4.0-ultra`（基於 `gh/main`），通過隱私掃描並以 `--force-with-lease` CAS 推送，於 `4 Carbon`（Task）與 `4 Hydrogen`（Chat）雙雙以最高推理「高 詳盡」審查通過且 **0 BLOCKER / 0 MAJOR**。
3. **兩次確定性打包與 43/43 L1 沙盒驗證**：產出全新 `package_v500_final` 並確認 `--twice` SHA256 完全一致、成員數介於 `[3450, 3850]`；於安全時段執行 `tests/golive/run_l1.py` 確認 `43/43` PASS（0 失敗，如實記錄預期排程共存略過項）且 `IIHARNESS_TASKS=0`。
4. **安全窗口上線與本機工作台驗證**：確認零執行中排程／程序且避開 `:20` 與 `01/09/17Z` 槽位 -> 完整備份＋`kv_snapshot.py` -> `v342.ps1 -Mode Install -LogonType Interactive` -> 部署 Cloudflare Worker（遮罩一切敏感 ID/URL）-> 驗證新版本 UUID 100%、`/health`、`v342.ps1 -Mode Verify`、`kv_snapshot.py livecheck`（`all_readable: true, writes: 0`）、`run_v345_offslot_collect.ps1 -OfflineCheck` -> 刷新本機 Owner Workbench（`--tickers AAOI,SIVE.ST --render-dashboard`）驗證 `top20.json`、`spotlight.json`、`AAOI.md` 第 9 節紅隊驗屍與 `verify_citations: PASS`。
5. **結案文件與 Draft PR #44 同步**：更新 `state/STATUS.md`（`< 6,000B`）、最終報告、`walkthrough.md`；復跑安全／文件閘門、推送 `review/v4.0-ultra` 與更新 Draft PR #44（維持 `isDraft: true`），全部驗證無誤後以繁體中文簡潔總結並附 `<!-- GOAL_COMPLETE -->`。

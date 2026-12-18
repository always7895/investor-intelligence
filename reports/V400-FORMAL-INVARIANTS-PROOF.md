# v14.4.0 隱含不變量形式化證明與普遍性質測試報告 / Formal Invariants Proof & Property Suite

結論：SymPy (`1.14.0`) 符號代數證明、窮舉狀態空間檢驗與確定性隨機性質測試涵蓋 **60 個形式化定理（`Theorem 1-60`）**、**182 組反例（`CE-1..149`、`CE-V14-01..33`）** 與 `PROPERTY_FAMILIES` 機械驗證之 **12 大性質測試家族（`PF-1..12`）**。`v14.0.0 .. v14.4.0` 原地保留不可變收據、5 份 `delivery/**`、證明、失敗日誌與 Schema，並經授權移除退役模組與歷史夾具（留存於 `git show v13.0.0:<path>`），全倉由 `6,552,853 B`（`281` 檔）減逾 `50%` 至 `<= 3,276,000 B`（`196` 檔、行數減逾 `72%`、`CE-70 <= 2,700,000 B`、100% 明文、`791` Python + `119` Vitest 測試），`21,928` 家暖評估達 `207-471 ms`（快 `159x-581x` 位元一致）。

## 1. v14.0.0 .. v14.4.0 修復之 33 組反例（`CE-V14-01` 至 `CE-V14-33`）

| 編號 | 模組 | 反例行為 | 修復與定理 |
|---|---|---|---|
| **CE-V14-01** | [serenity_archetypes.py](../scripts/serenity_archetypes.py) | `cash=99.99->100` 跳跌；放過負 FCF；下游誤讀 `m`。 | 平滑 `w_liq*w_eb*iw_ex`，全阻尼讀 `m_ue`（**T50**）。 |
| **CE-V14-02** | [serenity_archetypes.py](../scripts/serenity_archetypes.py) | `assets_yoy=0.54` 與 `r1/r2=1.25` 跳崖。 | `[1.25,1.60]` 線性銜接與連續併購斜坡（**T51**）。 |
| **CE-V14-03** | [dynamic_pool.py](../scripts/dynamic_pool.py), [bottleneck_top20_v3.py](../scripts/bottleneck_top20_v3.py) | 缺成本且 `GP==Rev` 重建 `100%` 假毛利。 | 共用 `is_synthetic_full_gm` 清空假毛利（**T52**）。 |
| **CE-V14-04** | [global_universe.py](../scripts/global_universe.py), [dynamic_pool.py](../scripts/dynamic_pool.py) | 未達 `min_delta` 越級；新進 `#1` 鎖死；`NaN` 污染。 | 濾非有限分、新進先定位、禁未達門檻越級（**T53**）。 |
| **CE-V14-05** | [dynamic_pool.py](../scripts/dynamic_pool.py) | 多地掛牌復活 `ASME.DE`；異 CIK `AMAT`/`AAOI` 誤併。 | 異 CIK 隔離、連通分量主母股去重（**T54**）。 |
| **CE-V14-06** | [dynamic_pool.py](../scripts/dynamic_pool.py) | `fl_ttm` 跨 `5%` 營收門檻瞬間全扣。 | 超額連續扣除 `max(0, \|FL\| - 0.05 R)`（**T49**）。 |
| **CE-V14-07** | [global_universe.py](../scripts/global_universe.py), [dynamic_pool.py](../scripts/dynamic_pool.py) | `yoy_prev` 匯率窗錯位且美股非 USD 漏平減。 | 對齊 `prev_end_ord` 並涵蓋美股非 USD（**T55**）。 |
| **CE-V14-08** | [v342_put_ledger.py](../scripts/v342_put_ledger.py), [v342_sec_seal.py](../scripts/v342_sec_seal.py) | 跨日 `peek!=read`；`_clean_ind` 括號／Surrogate 殘留。 | 跨日統一 `600`（**T59**）；括號與 UTF-8 隔離（**T60**）。 |
| **CE-V14-09** | [v348-lookup.ts](../cloud/src/v213/v348-lookup.ts) | `RR.`、`XYZ.`、`BBD.B` 轉碼不一致。 | 三端剝尾點、內部轉 `-` 與 `WeakMap` 索引（**T56**）。 |
| **CE-V14-10** | [global-live.ts](../cloud/src/v213/global-live.ts) | 漏 `ZAC`/`GBx`、正 CapEx 誤加、利息跳崖與 GDR 假市值。 | 次單位補齊、`o - \|CapEx\|`、平滑利息與幣別隔離（**T56**）。 |
| **CE-V14-11** | [sec_core_b33.py](../scripts/sec_core_b33.py) | `rank_with_original_build` 替身遺失 `as_of`／`captured` 關鍵字致步驟 10 中斷。 | 對齊真實關鍵字簽章並以 `ExitStack` 還原（**T59**, `PF-9`）。 |
| **CE-V14-12** | [global-live.ts](../cloud/src/v213/global-live.ts) | 美股盤外／週末 Yahoo `bid=0, ask=0` 致即時週選／月選全空，且 `.ST` 無即時鏈。 | 自動切換已准入 `api.nasdaq.com` 美股（`AS OF <= 4d`、月選補查）與 Nordic `.ST` 鏈（`PF-8`）。 |
| **CE-V14-13** | [build_market_quotes_options.py](../scripts/build_market_quotes_options.py) | `_i3` 漏判 Yahoo 盤外 `無有效雙邊報價`／`缺少有效` 致 `09:00Z` 未觸發 Nasdaq 備援。 | 補齊零買賣價觸發條件、保留 `CarryForward` `READ` 健康度並提升 `_k1=8`（`PF-8`）。 |
| **CE-V14-14** | [publish_sealed_snapshot.py](../scripts/publish_sealed_snapshot.py), [public_options_provider_gate.py](../scripts/public_options_provider_gate.py) | 封存窗硬編 `5h` 小於 `8h` 排程間隔與 Worker `8h30m`，致 `5h..8.5h` 期權快照被丟棄。 | 統一對齊封存有效上限至 `8h30m`（`30,600s`），逾 `8h30m` 失效封閉（**T59**, `PF-8`/`PF-9`）。 |
| **CE-V14-15** | [options-products.ts](../cloud/src/v213/options-products.ts), [global-live.ts](../cloud/src/v213/global-live.ts) | `全球期權` 誤將 `全球` 當股號；無週選股點 `每週期權` 報不可用；TAIFEX 未分週／月。 | 擴充彈性語序與黑名單，無週選自動回退月選並揭露，TAIFEX 依週期選 `W`／`YYYYMM`（`PF-8`/`PF-11`）。 |
| **CE-V14-16..17** | [build_market_quotes_options.py](../scripts/build_market_quotes_options.py), [build_price_shards.py](../scripts/build_price_shards.py), [v345_collect.py](../scripts/v345_collect.py) | 4 處 LHS 海象先於 RHS 求值拋 `UnboundLocalError`；月選 `NO_TWO_SIDED` 漏觸發 Nasdaq 備援。 | 消除全倉 LHS-before-RHS 海象並加 AST 守衛；`_i3`/`_j8` 涵蓋月選 `NO_TWO_SIDED`（`PF-8`/`PF-12`）。 |
| **CE-V14-18..23** | [v345_collect.py](../scripts/v345_collect.py), [dynamic_pool.py](../scripts/dynamic_pool.py), [global_universe.py](../scripts/global_universe.py), [v342_sec_seal.py](../scripts/v342_sec_seal.py) | Serenity 歸檔停滯；高複利增資、首季轉折、單次 `NT` 已補交、`SIC 6199` 與未入席瓶頸股漏篩。 | 24h 公開貼文同步、每股營收 `>=35%` 豁免硬否決、美／全球首季 `INFLECTION_BRIDGE_CONFIRMED`、單次 `NT` 解除、`SIC 6199` 分流、雷達與 `bnk` `bottleneck_watchlist`（`PF-7`/`PF-11`）。 |
| **CE-V14-24..27** | [v345_collect.py](../scripts/v345_collect.py), [dynamic_pool.py](../scripts/dynamic_pool.py), [v342_cycle.py](../scripts/v342_cycle.py), [v342_sec_seal.py](../scripts/v342_sec_seal.py), [industry_rotation.py](../scripts/industry_rotation.py), [bottleneck_top20_v3.py](../scripts/bottleneck_top20_v3.py), [v352-ux.ts](../cloud/src/v213/v352-ux.ts) | 多日追趕撞 `300s`/`45s` 逾時；`bnk` 漏收非名錄硬體瓶頸或擠壓名錄席次；雷達缺 `sic` 且非美股 X 代號漏判。 | 離峰首步 `refresh_dynamic_pool` 預熱與逐日原子追趕（`600s`/`180s`）；`bnk` 兩階段優先保名錄並嚴篩 `HARDWARE_SUPPLY_BOTTLENECK` + `瓶頸 <代號>` 置頂直達；`RADAR_KEYS` 帶 `sic` 入巨觀新興探索與全球 45k 後綴代號解析（`PF-9`..`PF-12`）。 |
| **CE-V14-28** | [dynamic_pool.py](../scripts/dynamic_pool.py), [v345_collect.py](../scripts/v345_collect.py), [v342_sec_seal.py](../scripts/v342_sec_seal.py), [v352-ux.ts](../cloud/src/v213/v352-ux.ts), [v342-sec-growth.ts](../cloud/src/v213/v342-sec-growth.ts) | `refresh_numbers` 同日跳過重算 `discovery_radar`/`bottleneck_watchlist` 且 `news_radar` 排末飢餓；Top20 小型股與動態瓶頸股分列重複、`ASML` 歸入失聯與英文片語誤判。 | `refresh_numbers` 同日增量更新雷達與瓶頸清單、`news_radar` 前移（維持 `600s` `pool`）、全區塊統一讀 `numbers_asof` 並將 `ASML` 歸入 `ASML.AS`；Top20 合併單一 **小型股與瓶頸股雷達** 並採零誤判英文片語比對（`PF-9`..`PF-12`）。 |
| **CE-V14-29..33** | [global_universe.py](../scripts/global_universe.py), [v345_collect.py](../scripts/v345_collect.py), [global-live.ts](../cloud/src/v213/global-live.ts) | 冷算僅結尾寫入致 `600s` 逾時全失；X `24h` 冷卻飢餓；長 TTL 與尾端飢餓；退池橫幅似舊資料；universe `24h` TTL 撞 8h 槽格。 | 每 `1,000` 檔提交續算、`6h` 補抓、TTL 收緊＋最舊優先、橫幅標示歷史、自癒 `8h`/`12h` 與 universe `12h`（`PF-1`）。 |

另於 [industry_rotation.py](../scripts/industry_rotation.py) 實作期末視窗 `corporate-actions-v1.json`（含 `1.5x`）與 ASC 260-10-55-12 重述股數驗證 `load_split_factors`；並於 [security_check.py](../scripts/security_check.py) 證明位元組預篩為全數正則（含 Unicode `re.I` 與空白填補）之數學超集。

## 2. 形式化定理（`Theorem 49-60` 與 `Theorem 1-48`）

- **T49**：$\text{FCF} = O - |C| - \max(0, |L| - 0.05 R)$ 處處 $C^0$ 連續、一階正齊次且偏導有界。
- **T50**：$F_{\text{op}} = F - w_{\text{liq}} w_{\text{eb}} I_{\text{ex}}$ 於 Python／Worker 同步 $C^0$ 連續、對 EBIT 單調不減並一致驅動全阻尼。
- **T51**：$R_0 < 0.85 R_2$ 時於 $R_1/R_2 \in [1.25, 1.60]$ 線性銜接且 $\partial g/\partial R_1 > 0$；併購乘數連續單調。
- **T52**：無成本標籤且 $\text{GP}/R \ge 0.985$ 時全管線視同未申報毛利，不誤傷具成本高毛利藥廠。
- **T53**：`sticky_rank` 冪等、無未達 `min_delta` 越級，且新進最高分必居第 1 名。
- **T54**：`dedupe_listings` 排列不變、異 CIK 絕不誤併、多地掛牌超集存活數 $\le 1$。
- **T55**：$\ell \ge 0.40$ 且零實質成長時 $D(e^\ell - 1, \ell) \equiv 0$，對齊單季／橋接／美股非 USD 期末。
- **T56**：43 後綴雙射、次單位價格、`CFO - |CapEx|` 與平滑利息剝離跨 Python / TS 同構。
- **T57**：$\text{compact}^2 = \text{compact}$，任意歷史日 `latest_facts` 與原始 XBRL 逐位元相等。
- **T58**：$B \ge M$ 時每輪每非空市場至少 1 席，至多 $\lceil N/B \rceil$ 輪全覆蓋。
- **T59**：`peek == read`（跨日 `cap=600`），任一步失敗 `snapshot:current` 不切換。
- **T60**：`_clean_ind` 與 `build_view_model_lazy` 保證括號平衡、Surrogate 單鍵隔離、零禁詞且分片 `<= 58,500 B`。
- **`Theorem 1-48`**：BS 平價與逐腿 IV（`T1, T21-22, T32`）、逆向 DCF 唯一根（`T2, T12`）、滑價與 HAC/DSR/Kelly（`T3, T13-14, T28, T31`）、Serenity 否決格與連續核（`T5-11, T15-20, T23-27, T29-30, T33-48`）。

## 3. 機械驗證之 12 大性質測試家族（`PF-1` 至 `PF-12`）

由 [test_v1400_properties_and_proofs.py](../tests/test_v1400_properties_and_proofs.py) 之 `PROPERTY_FAMILIES` 機械驗證並串聯 [test_security_and_invariants.py](../tests/test_security_and_invariants.py) 與 [v1400-properties-and-bottleneck.test.ts](../cloud/test/v1400-properties-and-bottleneck.test.ts)：`PF-1` PIT 因果律；`PF-2` 幣別次單位齊次；`PF-3` v5 $C^0$ 單調與 `m_ue` 傳遞；`PF-4` 去重排列不變與異 CIK 隔離；`PF-5` 遲滯排序守恆；`PF-6` YTD 差分與重述拆股免疫；`PF-7` 單調否決格；`PF-8` 期權 4-Way 隔離；`PF-9` 102-PUT 原子發布與封存衛生；`PF-10` 45k 公平排程；`PF-11` 跨層同構與 13 主題瓶頸搜尋；`PF-12` 零信任超集掃描與 Flex 完備性。

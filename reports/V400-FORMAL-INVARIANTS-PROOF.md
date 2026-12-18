# v14.5.0 隱含不變量形式化證明與普遍性質測試報告 / Formal Invariants Proof & Property Suite

結論：SymPy (`1.14.0`) 符號代數證明、窮舉狀態空間檢驗與確定性隨機性質測試涵蓋 **60 個形式化定理（`Theorem 1-60`）**、**182 組反例（`CE-1..149`、`CE-V14-01..33`）** 與 `PROPERTY_FAMILIES` 機械驗證之 **12 大性質測試家族（`PF-1..12`）**。`v14.0.0 .. v14.5.0` 原地保留不可變收據、5 份 `delivery/**`、證明、失敗日誌與 Schema，並經授權移除退役模組與歷史夾具（留存於 `git show v13.0.0:<path>`），全倉由 `6,552,853 B`（`281` 檔）減逾 `50%` 至 `<= 3,276,000 B`（`196` 檔、行數減逾 `72%`、`CE-70 <= 2,700,000 B`、100% 明文、`791` Python + `119` Vitest 測試），`21,928` 家暖評估達 `207-471 ms`（快 `159x-581x` 位元一致）。

## 1. v14.0.0 .. v14.5.0 反例修復（`CE-V14-01..33`、`A15-01..19`）

- **`CE-V14-01..33`**（v14.0.0 .. v14.4.0）：逐列反例、模組與修復定理表保留於 `git show a4803846:reports/V400-FORMAL-INVARIANTS-PROOF.md`；對應回歸測試仍在 `tests/`。
- **`A15-01..19`**（v14.5.0）：時段只封存並單次自動重試（預算證明 `ACCOUNT_WORST == 870` 不變）、雷達排序不含 Serenity 加分、死鏡像不標 `FRESH`、稀釋 `>=20%` 判 `BROKEN`、瓶頸未篩標示；測試 `test_a15_v1450`。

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

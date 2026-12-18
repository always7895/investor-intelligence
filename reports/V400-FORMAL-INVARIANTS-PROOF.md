# v14.5.0 隱含不變量形式化證明與普遍性質測試報告 / Formal Invariants Proof & Property Suite

結論：SymPy (`1.14.0`) 符號代數證明、窮舉狀態空間檢驗與確定性隨機性質測試涵蓋 **60 個形式化定理（`Theorem 1-60`）**、**182 組反例（`CE-1..149`、`CE-V14-01..33`）** 與 `PROPERTY_FAMILIES` 機械驗證之 **12 大性質測試家族（`PF-1..12`）**。`v14.0.0 .. v14.5.0` 原地保留不可變收據、5 份 `delivery/**`、證明、失敗日誌與 Schema，並經授權移除退役模組與歷史夾具（留存於 `git show v13.0.0:<path>`）；全倉 `<= 3,276,000 B`（`CE-70 <= 2,700,000 B`）。

## 1. v14.0.0 .. v14.5.0 反例修復（`CE-V14-01..33`、`A15-01..19`）

- **`CE-V14-01..33`**（v14.0.0 .. v14.4.0）：逐列反例、模組與修復定理表保留於 `git show a4803846:reports/V400-FORMAL-INVARIANTS-PROOF.md`；對應回歸測試仍在 `tests/`。
- **`A15-01..19`**（v14.5.0）：時段只封存並單次自動重試（預算證明 `ACCOUNT_WORST == 870` 不變）、雷達排序不含 Serenity 加分、死鏡像不標 `FRESH`、稀釋 `>=20%` 判 `BROKEN`、瓶頸未篩標示；測試 `test_a15_v1450`。

## 2. 形式化定理（`Theorem 1-60`）

- 逐條陳述（T49 FCF 連續、T50 全阻尼、T51 橋接、T52 合成毛利、T53 `sticky_rank`、T54 去重、T55 美股非 USD、T56 跨語言同構、T57 `compact` 冪等、T58 公平排程、T59 指標原子切換、T60 分片衛生；`T1-48` 期權、DCF、HAC/Kelly 與 Serenity 否決格）保留於 `git show a4803846:reports/V400-FORMAL-INVARIANTS-PROOF.md`，證明仍由測試執行。

## 3. 機械驗證之 12 大性質測試家族（`PF-1` 至 `PF-12`）

由 [test_v1400_properties_and_proofs.py](../tests/test_v1400_properties_and_proofs.py) 之 `PROPERTY_FAMILIES` 機械驗證並串聯 [test_security_and_invariants.py](../tests/test_security_and_invariants.py) 與 [v1400-properties-and-bottleneck.test.ts](../cloud/test/v1400-properties-and-bottleneck.test.ts)：`PF-1..12`（PIT 因果、幣別齊次、v5 連續單調、去重、遲滯、拆股免疫、否決格、期權隔離、102-PUT 原子發布、公平排程、跨層同構、超集掃描）。

# Investor Intelligence 公開市場研究

[English](README.md) · [文件索引](docs/README.md) · [變更紀錄](CHANGELOG.md) · [目前狀態](state/STATUS.md) · [上線手冊](RUNBOOK-V342.md) · [協助](SUPPORT.md)

本專案以 SEC 申報證據整理產業瓶頸公司，並在 LINE 顯示。它**不會**代券商下單、不承諾報酬、不把私人 IBKR／持倉資料傳到 LINE 或公開 KV，也不會在免費來源失效時改用付費服務。

## 版本

**v3.4.2**，不需 AI 的 SEC 核心 Top20，自動重新排名；2026-11-26 起上線。現況只以 [STATUS](state/STATUS.md) 為準；本文件不證明已部署。線上協定 `product_version` 仍為 `2.1.3`。v3.4.3（期權卡片、公司卡片、直接輸入代號）開發中。

## 功能

- 雜湊封存的 Top20 每日三次發布（UTC 01/09/17，每輪 16 次 KV 寫入，每日上限 240，帳號上限 950）。
- LINE（本人與好友）：Top20 與公司文字說明；已移除自由問答；排程推播維持停用；Worker 可回覆最長 14 小時內的報告。
- 缺少的事實維持缺漏，不當零。Serenity 為公開研究視角，Leopold 僅作背景線索，不是訂單的獨立佐證。

## 開發與上線

依 [鎖定依賴](docs/DEPENDENCY_LOCKING.md) 在本機驗證（CPython 3.12.10、Node.js 20 以上）；安裝、驗證與回復只用 [RUNBOOK-V342](RUNBOOK-V342.md) 與 `tools/golive/v342.ps1`。安裝前以 `Get-FileHash -Algorithm SHA256` 比對套件 ZIP 與其旁發布的 `SHA256SUMS` 所列 sha256（ZIP 無法內含自身雜湊）。合併 `main`、標籤與發布須操作者明確要求；任何 Production、排程、憑證與真實 LINE 發送均需本次明示授權。

[貢獻規範](CONTRIBUTING.md) · [安全通報](SECURITY.md) · [支援](SUPPORT.md)

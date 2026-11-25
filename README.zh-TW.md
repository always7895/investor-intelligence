# Investor Intelligence — 公開市場研究

[English](README.md) · [文件索引](docs/README.md) · [變更紀錄](CHANGELOG.md) · [目前來源與驗收](state/STATUS.md) · [協助](SUPPORT.md)

本專案將公開市場公司財報、產業瓶頸、訂單與價格歷史整理成具來源的研究及 LINE 顯示。它**不會**代券商下單、不承諾報酬、不把私人 IBKR／持倉資料傳到 LINE 或公開 KV，也不會在免費來源失效時自行改用付費服務。

## 來源版本

目前為 **v3.4.1 候選來源，尚未正式發布或安裝**，基於已審查的 v3.4.0 整合來源。已安裝根目錄保留歷史 **v2.1.3 套件身分**；線上協定 `product_version` 仍是 `2.1.3`，不得因來源改版而改寫既有安裝或協定版本。

## 功能與證據界線

- `Top20` 優先讀取符合新鮮度條件的已封存 V3 瓶頸榜，必要時依既有路由退回舊七欄榜；`產業爆發榜` 是產業層分析。
- `瓶頸詳情 代號` 僅查詢當輪 Top20 入選公司；例如公司行動使歷史報酬無法比較、缺少符合要求的正值時，候選會被排除，不能將「未知」當零或當安全證明。
- RPO、backlog、預付款、未履行訂單及已認列營收不可混算；半年、一年等情境是明示假設，**非目標價**。
- Serenity 為公開研究方法視角；Leopold 的擴張鏈與 13F 僅作背景與線索，不是個股事實的獨立佐證。

## 下載與驗證

獨立驗收通過且取得當次發布授權後，才從本專案 **Releases** 頁選擇明列接受的版本，同時下載 ZIP、manifest、SBOM 與綁定來源的 release notes。**三個成品的權威 SHA-256 放在 release notes**，不把可變 README 當成雜湊依據；本候選文件不宣稱 v3.4.1 附件已存在。

解壓前，以 `Get-FileHash -Algorithm SHA256 -LiteralPath $Archive, $Manifest, $Sbom` 逐一比對檔名與雜湊，再核對 manifest／SBOM 的來源 commit、tree、版本及解壓後完整檔案清單。任何不一致即停止，不接受少檔、多檔或過期驗證。來源匯出仍須標示 `release_qualified=false`，不能僅靠重新命名當成正式版。詳見[交付界線](docs/FORMAL_PRIVATE_RELEASE.md)與[操作手冊](docs/OPERATOR_RUNBOOK.md)。

## 本機開發與正式交付

依 [鎖定依賴與離線測試](docs/DEPENDENCY_LOCKING.md) 做本機驗證；按 [Release 安裝界線](docs/FINAL_RELEASE.md) 核實不可變 ZIP、SHA256、版本與授權後才進行獨立部署。開發 HEAD 或一次成功測試不代表已部署、已取得最新數據或所有缺陷關閉。

現況與下一步只查 [STATUS](state/STATUS.md)，歷史原始碼變更參閱 [CHANGELOG](CHANGELOG.md)；原始碼和舊版紀錄不等於可下載或已部署的成品。LINE 僅使用公共資料，免費路線遇到權利／來源問題時 fail closed；任何 Production、排程、憑證及真實 LINE 發送均需本次明示授權。

[操作文件](docs/README.md) · [貢獻規範](CONTRIBUTING.md) · [安全通報](SECURITY.md) · [支援](SUPPORT.md)

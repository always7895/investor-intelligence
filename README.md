# Investor Intelligence — R6 source overlay

這個分支提供 **65 個完整來源檔**，不是完整 checkout、安裝包或 LINE Bot 部署。與公開的 `release/v3.4.0` 固定基準合併後，可重建 R6 的完整 1,427 檔來源樹，不需要 R6 的 Git 歷史。48 個檔案取代基準版本、17 個新增，沒有刪除檔案。

## Reconstruct the source tree

Requires Git and Python 3.12. From a **clone of this overlay branch**, obtain the public base once and run:

```sh
git clone --single-branch --branch release/v3.4.0 --no-checkout https://github.com/always7895/investor-intelligence.git ../ii-public-base
python reconstruct.py --base-repo ../ii-public-base --out ../ii-r6-source
```

The base repository must contain commit `ffa65d4eeb51849fb4126247516505ae97b99343`. The output directory must not already exist. Reconstruction uses local Git objects and the files under `overlay/`; it does not execute the reconstructed application. `manifest.json` lists the complete postimage files and their SHA-256 digests.

**Expected Git tree:** `e3aa51c50e2583ed992f5b14c942a419cc6e3d15`. A matching tree identifies the file contents, names and Git modes, not a commit or its history. The reconstructed output is source, not a Git checkout. Do not use partial output after a nonzero exit.

This source-only candidate neither deploys nor certifies a Worker, updates KV or sends LINE messages. Historical status documents in the reconstructed tree describe their original snapshot. `release_qualified=false`; this branch is not a tag, release or production approval.

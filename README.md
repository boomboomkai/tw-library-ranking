# 台灣圖書館熱門借閱書籍排行榜

整合 **Python 資料抓取／彙整工具** 與 **互動式網頁儀表板**，用於統計與比較台灣公共圖書館的熱門借閱書籍排名（依文學類、非文學類、童書／繪本三大主分類）。

## 內建公開資料來源

- 國家圖書館《114年臺灣閱讀風貌及全民閱讀力年度報告》（2025）
- 國家圖書館《113年臺灣閱讀風貌及全民閱讀力年度報告》（2024）
- 臺北市立圖書館、國立公共資訊圖書館、新北市立圖書館等年度閱讀報告公開重點

## 快速啟動

本專案**無須安裝任何第三方 Python 或 Node 套件**（純 Python 3 標準函式庫 + 原生 HTML/CSS/JS）：

```powershell
# 1. 彙整資料並產出網頁 JSON、CSV 報表與 Markdown 報告
python cli.py build

# 2. 啟動互動式網頁排行榜（預設 http://127.0.0.1:8765）
python cli.py serve
```

## Python CLI 工具指令

| 指令 | 說明 |
| :--- | :--- |
| `python cli.py build` | 彙整 `data/raw/` 內所有資料，輸出 `web/data/rankings.json`、`data/output/tw_library_ranking.csv` 與 `data/output/report.md` |
| `python cli.py fetch --url <網址> --library <館別> --year 2025` | 從公開網址抓取 CSV、JSON 或 HTML 排行榜表格（自動偵測 UTF-8 / Big5 編碼）並重新彙整 |
| `python cli.py import <檔案.csv> --library <館別> --year 2025` | 匯入本機 CSV／JSON 排行榜檔案並重新彙整 |
| `python cli.py template` | 產生標準匯入用 CSV 範本（`data/output/import_template.csv`） |
| `python cli.py serve --port 8765` | 啟動本機伺服器，支援在網頁上直接拖曳上傳 CSV 並即時重跑後端彙整 |

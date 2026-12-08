"""台灣圖書館熱門借閱排行榜 CLI 與本機互動伺服器。

使用方式：
  python cli.py build                              # 彙整 data/raw/ 並輸出 JSON、CSV 與報表
  python cli.py fetch --url <URL> --library <館別>  # 抓取公開 CSV/JSON/HTML 排行榜
  python cli.py import <file.csv> --library <館別>  # 匯入本機 CSV/JSON 檔案
  python cli.py template                           # 產生空白匯入用 CSV 範本
  python cli.py serve --port 8765                  # 啟動互動式網頁排行榜伺服器
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from datetime import datetime
from functools import partial
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from scraper.aggregator import build_rankings
from scraper.fetcher import fetch_from_url, load_local_file, parse_csv_text

ROOT_DIR = Path(__file__).resolve().parent
RAW_DIR = ROOT_DIR / "data" / "raw"
OUTPUT_DIR = ROOT_DIR / "data" / "output"
WEB_DIR = ROOT_DIR / "web"
WEB_JSON_PATH = WEB_DIR / "data" / "rankings.json"
OUTPUT_CSV_PATH = OUTPUT_DIR / "tw_library_ranking.csv"
OUTPUT_MD_PATH = OUTPUT_DIR / "report.md"


def _safe_filename(name: str) -> str:
    """將館別名稱轉為安全的檔案名稱片段。"""
    cleaned = re.sub(r"[^\w\u4e00-\u9fff\-]+", "_", name.strip())
    return cleaned.strip("_") or "custom"


def cmd_build() -> None:
    """執行彙整並印出統計摘要。"""
    payload = build_rankings(RAW_DIR, WEB_JSON_PATH, OUTPUT_CSV_PATH, OUTPUT_MD_PATH)
    s = payload["summary"]
    print(f"[完成] 彙整 {s['total_records']} 筆紀錄 -> {s['unique_books']} 本不重複熱門書籍")
    print(f"  - 網頁資料：{WEB_JSON_PATH}")
    print(f"  - CSV 報表：{OUTPUT_CSV_PATH}")
    print(f"  - MD  報告：{OUTPUT_MD_PATH}")


def cmd_fetch(args: argparse.Namespace) -> None:
    """從公開網址抓取資料並存至 data/raw/，隨後自動重新彙整。"""
    print(f"[抓取] 正在連線至 {args.url} ...")
    records = fetch_from_url(
        url=args.url,
        library=args.library,
        year=args.year,
        insecure=args.insecure,
    )
    if not records:
        print("[警告] 未解析到任何書目資料，請確認網址格式或欄位名稱。")
        sys.exit(1)

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_file = RAW_DIR / f"fetched_{_safe_filename(args.library)}_{args.year}_{stamp}.json"
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[成功] 已抓取 {len(records)} 筆紀錄並儲存至 {out_file}")
    cmd_build()


def cmd_import(args: argparse.Namespace) -> None:
    """匯入本機 CSV/JSON 檔案並自動重新彙整。"""
    src = Path(args.file).resolve()
    if not src.exists():
        print(f"[錯誤] 找不到檔案：{src}")
        sys.exit(1)

    records = load_local_file(src, default_library=args.library, default_year=args.year)
    if not records:
        print("[警告] 檔案內無有效書目資料，請檢查是否包含「書名」欄位。")
        sys.exit(1)

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_file = RAW_DIR / f"import_{_safe_filename(args.library)}_{args.year}_{stamp}.json"
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[成功] 已匯入 {len(records)} 筆紀錄 -> {out_file}")
    cmd_build()


def cmd_template(args: argparse.Namespace) -> None:
    """產生標準匯入用 CSV 範本。"""
    out_path = Path(args.out).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["年度", "館別", "名次", "書名", "作者", "分類", "子分類", "借閱次數", "資料來源", "備註"])
        writer.writerow([2025, "高雄市立圖書館", 1, "被討厭的勇氣", "岸見一郎、古賀史健", "非文學類", "心理哲學", 1850, "高市圖年度統計", "範例資料"])
        writer.writerow([2025, "高雄市立圖書館", 2, "不便利的便利店", "金浩然", "文學類", "療癒小說", 1620, "高市圖年度統計", "範例資料"])
        writer.writerow([2025, "高雄市立圖書館", 3, "小雞去露營", "工藤紀子", "童書／繪本", "幼兒繪本", 1410, "高市圖年度統計", "範例資料"])
    print(f"[完成] 已產生 CSV 匯入範本：{out_path}")


class RankingHTTPHandler(SimpleHTTPRequestHandler):
    """支援前端即時上傳 CSV 匯入並重跑 Python 彙整引擎的本機伺服器。"""

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_POST(self) -> None:
        if self.path == "/api/import":
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length).decode("utf-8", errors="replace")
            try:
                req_data = json.loads(body)
                csv_text = req_data.get("csv_text", "")
                library = req_data.get("library", "網頁匯入館別")
                year = int(req_data.get("year", 2025))
                records = parse_csv_text(
                    csv_text,
                    default_library=library,
                    default_year=year,
                    default_source=f"網頁上傳匯入（{datetime.now().strftime('%Y-%m-%d')}）",
                )
                if not records:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "CSV 中找不到有效的書名資料列"})
                    return
                stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                out_file = RAW_DIR / f"web_import_{_safe_filename(library)}_{year}_{stamp}.json"
                out_file.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
                payload = build_rankings(RAW_DIR, WEB_JSON_PATH, OUTPUT_CSV_PATH, OUTPUT_MD_PATH)
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "imported": len(records),
                        "saved_file": out_file.name,
                        "data": payload,
                    },
                )
            except Exception as exc:
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})
            return

        if self.path == "/api/rebuild":
            payload = build_rankings(RAW_DIR, WEB_JSON_PATH, OUTPUT_CSV_PATH, OUTPUT_MD_PATH)
            self._send_json(HTTPStatus.OK, {"ok": True, "data": payload})
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "不支援的 API 路徑"})

    def _send_json(self, status: HTTPStatus, data: dict) -> None:
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


def cmd_serve(args: argparse.Namespace) -> None:
    """啟動本機網頁伺服器。"""
    if not WEB_JSON_PATH.exists():
        cmd_build()
    handler = partial(RankingHTTPHandler, directory=str(WEB_DIR))
    server = ThreadingHTTPServer((args.host, args.port), handler)
    print(f"[啟動] 台灣圖書館借閱排行榜伺服器運行中：http://{args.host}:{args.port}")
    print("       按 Ctrl+C 停止伺服器。")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[停止] 伺服器已關閉。")
        server.server_close()


def main() -> None:
    parser = argparse.ArgumentParser(description="台灣圖書館熱門借閱排行榜抓取與統計工具")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("build", help="彙整 data/raw/ 內所有資料並產出 JSON、CSV 與 Markdown 報表")

    p_fetch = sub.add_parser("fetch", help="從公開網址抓取 CSV、JSON 或 HTML 排行榜")
    p_fetch.add_argument("--url", required=True, help="目標公開資料網址")
    p_fetch.add_argument("--library", default="線上公開圖書館", help="來源館別名稱")
    p_fetch.add_argument("--year", type=int, default=2025, help="資料年度（西元年）")
    p_fetch.add_argument("--insecure", action="store_true", help="略過 SSL 憑證驗證（部分舊網站需開啟）")

    p_imp = sub.add_parser("import", help="匯入本機 CSV 或 JSON 排行榜檔案")
    p_imp.add_argument("file", help="本機 CSV/JSON 檔案路徑")
    p_imp.add_argument("--library", default="自訂圖書館", help="來源館別名稱")
    p_imp.add_argument("--year", type=int, default=2025, help="資料年度（西元年）")

    p_tpl = sub.add_parser("template", help="產生標準匯入用 CSV 範本")
    p_tpl.add_argument("--out", default=str(OUTPUT_DIR / "import_template.csv"), help="範本輸出路徑")

    p_srv = sub.add_parser("serve", help="啟動互動式網頁排行榜伺服器")
    p_srv.add_argument("--host", default="127.0.0.1", help="監聽位址")
    p_srv.add_argument("--port", type=int, default=8765, help="連接埠號")

    args = parser.parse_args()
    if args.command == "build":
        cmd_build()
    elif args.command == "fetch":
        cmd_fetch(args)
    elif args.command == "import":
        cmd_import(args)
    elif args.command == "template":
        cmd_template(args)
    elif args.command == "serve":
        cmd_serve(args)


if __name__ == "__main__":
    main()

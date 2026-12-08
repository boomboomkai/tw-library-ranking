"""台灣圖書館借閱資料抓取與解析工具。

支援從公開網址或本機檔案讀取 CSV、JSON 或 HTML 排行榜表格，
自動處理 UTF-8 / Big5(CP950) 編碼並標準化欄位名稱。
"""

from __future__ import annotations

import csv
import io
import json
import re
import ssl
import urllib.request
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

# 常見台灣圖書館與政府開放資料欄位對映表
FIELD_ALIASES: dict[str, list[str]] = {
    "rank": ["rank", "名次", "排名", "排行", "序號", "no", "no."],
    "title": ["title", "書名", "題名", "圖書名稱", "正題名", "書籍名稱", "book_title"],
    "author": ["author", "作者", "著者", "編著者", "創作者", "作家"],
    "publisher": ["publisher", "出版社", "出版者", "發行商"],
    "category": ["category", "分類", "主分類", "類別", "圖書類別", "書目分類"],
    "subcategory": ["subcategory", "子分類", "細分類", "主題", "標籤"],
    "borrow_count": [
        "borrow_count",
        "借閱次數",
        "借閱冊數",
        "借閱量",
        "外借冊數",
        "次數",
        "冊數",
        "count",
    ],
    "year": ["year", "年度", "年份", "西元年", "民國年"],
    "library": ["library", "館別", "圖書館", "圖書館名稱", "來源館別", "縣市"],
    "source": ["source", "資料來源", "來源說明", "出處"],
    "note": ["note", "備註", "簡介", "特色", "說明"],
    "url": ["url", "book_url", "link", "連結", "網址", "介紹連結", "書籍網址"],
    "isbn": ["isbn", "isbn13", "isbn10", "國際標準書號"],
}


class _HTMLTableParser(HTMLParser):
    """簡易 HTML 表格解析器，不依賴第三方套件即可擷取排行榜表格。"""

    def __init__(self) -> None:
        super().__init__()
        self.tables: list[list[list[str]]] = []
        self._in_table = False
        self._in_row = False
        self._in_cell = False
        self._current_table: list[list[str]] = []
        self._current_row: list[str] = []
        self._current_cell: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag == "table":
            self._in_table = True
            self._current_table = []
        elif tag == "tr" and self._in_table:
            self._in_row = True
            self._current_row = []
        elif tag in ("td", "th") and self._in_row:
            self._in_cell = True
            self._current_cell = []

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in ("td", "th") and self._in_cell:
            text = re.sub(r"\s+", " ", "".join(self._current_cell)).strip()
            self._current_row.append(text)
            self._in_cell = False
        elif tag == "tr" and self._in_row:
            if any(cell for cell in self._current_row):
                self._current_table.append(self._current_row)
            self._in_row = False
        elif tag == "table" and self._in_table:
            if self._current_table:
                self.tables.append(self._current_table)
            self._in_table = False

    def handle_data(self, data: str) -> None:
        if self._in_cell:
            self._current_cell.append(data)


def decode_bytes(raw: bytes) -> str:
    """自動偵測並解碼台灣開放資料常見的編碼（UTF-8 BOM / UTF-8 / CP950 / Big5）。"""
    for encoding in ("utf-8-sig", "utf-8", "cp950", "big5"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _normalize_year(value: Any, default_year: int) -> int:
    """將民國年（如 114、113年）或西元年（2025）統一轉為西元年整數。"""
    if value is None or str(value).strip() == "":
        return default_year
    digits = re.findall(r"\d+", str(value))
    if not digits:
        return default_year
    num = int(digits[0])
    if 90 <= num <= 199:
        return num + 1911
    if 1990 <= num <= 2100:
        return num
    return default_year


def _parse_int(value: Any) -> int | None:
    """從字串解析正整數（自動移除千分位逗號與單位文字）。"""
    if value is None:
        return None
    cleaned = str(value).replace(",", "").strip()
    match = re.search(r"\d+", cleaned)
    return int(match.group(0)) if match else None


def normalize_category(raw_category: str, title: str = "", subcategory: str = "") -> str:
    """將各館不同的分類名稱歸納為標準主分類：文學類、非文學類、童書／繪本。"""
    raw_lower = raw_category.strip().lower()
    text = f"{raw_category} {subcategory} {title}".lower()

    # 若原始分類已明確標示為非文學類，直接歸類避免被「文學」子字串誤判
    if "非文學" in raw_lower or "non-fiction" in raw_lower or "nonfiction" in raw_lower:
        return "非文學類"

    # 優先判斷童書／繪本
    child_keywords = [
        "童書", "繪本", "嬰幼兒", "幼兒", "兒童", "學童", "橋樑書",
        "親子", "少年", "神奇樹屋", "佐羅力", "小雞", "霸王龍", "麵包小偷",
    ]
    if any(kw in text for kw in child_keywords):
        return "童書／繪本"

    # 次優先判斷文學類（含小說、散文、漫畫、輕小說、詩詞、武俠）
    lit_keywords = [
        "文學", "小說", "散文", "推理", "懸疑", "輕小說", "漫畫",
        "武俠", "語言文學", "詩", "繪本小說", "奇幻",
    ]
    if any(kw in text for kw in lit_keywords):
        return "文學類"

    # 其餘歸為非文學類（心理、哲學、社會科學、理財、自然、應用科學、史地、藝術等）
    return "非文學類"


def _map_row_fields(
    row: dict[str, Any],
    default_library: str,
    default_year: int,
    default_source: str,
    fallback_rank: int,
) -> dict[str, Any] | None:
    """將單筆原始字典對映為標準借閱紀錄格式。"""
    lowered = {str(k).strip().lower(): v for k, v in row.items() if k is not None}

    def pick(field: str) -> Any:
        for alias in FIELD_ALIASES[field]:
            if alias.lower() in lowered and str(lowered[alias.lower()]).strip() != "":
                return lowered[alias.lower()]
        return None

    title = pick("title")
    if not title or not str(title).strip():
        return None
    title_str = str(title).strip()

    raw_cat = str(pick("category") or "").strip()
    subcat = str(pick("subcategory") or "").strip()
    category = normalize_category(raw_cat, title_str, subcat)

    rank = _parse_int(pick("rank")) or fallback_rank
    borrow_count = _parse_int(pick("borrow_count"))
    year = _normalize_year(pick("year"), default_year)
    library = str(pick("library") or default_library).strip()
    source = str(pick("source") or default_source).strip()

    return {
        "year": year,
        "roc_year": year - 1911,
        "library": library,
        "category": category,
        "subcategory": subcat or (raw_cat if raw_cat and raw_cat != category else "一般熱門"),
        "rank": rank,
        "title": title_str,
        "author": str(pick("author") or "未標示").strip(),
        "publisher": str(pick("publisher") or "").strip(),
        "borrow_count": borrow_count,
        "source": source,
        "note": str(pick("note") or "").strip(),
        "url": str(pick("url") or "").strip(),
        "isbn": str(pick("isbn") or "").strip(),
    }


def parse_csv_text(
    text: str,
    default_library: str = "使用者匯入",
    default_year: int = 2025,
    default_source: str = "CSV 匯入",
) -> list[dict[str, Any]]:
    """解析 CSV 字串並轉換為標準借閱紀錄陣列。"""
    reader = csv.DictReader(io.StringIO(text))
    records: list[dict[str, Any]] = []
    for idx, row in enumerate(reader, start=1):
        mapped = _map_row_fields(row, default_library, default_year, default_source, idx)
        if mapped:
            records.append(mapped)
    return records


def parse_json_text(
    text: str,
    default_library: str = "使用者匯入",
    default_year: int = 2025,
    default_source: str = "JSON 匯入",
) -> list[dict[str, Any]]:
    """解析 JSON 字串（支援陣列或包含 records/data/items 鍵的物件）。"""
    payload = json.loads(text)
    if isinstance(payload, list):
        items = payload
    elif isinstance(payload, dict):
        items = (
            payload.get("records")
            or payload.get("data")
            or payload.get("items")
            or payload.get("result", {}).get("results")
            or []
        )
    else:
        items = []

    records: list[dict[str, Any]] = []
    for idx, row in enumerate(items, start=1):
        if not isinstance(row, dict):
            continue
        mapped = _map_row_fields(row, default_library, default_year, default_source, idx)
        if mapped:
            records.append(mapped)
    return records


def parse_html_tables(
    html_text: str,
    default_library: str = "網頁抓取",
    default_year: int = 2025,
    default_source: str = "HTML 排行榜網頁",
) -> list[dict[str, Any]]:
    """從 HTML 網頁中自動偵測並解析排行榜表格。"""
    parser = _HTMLTableParser()
    parser.feed(html_text)

    records: list[dict[str, Any]] = []
    title_aliases = set(FIELD_ALIASES["title"])

    for table in parser.tables:
        if len(table) < 2:
            continue
        headers = [h.strip() for h in table[0]]
        # 判斷是否為書目排行表格
        has_title_col = any(
            any(alias in h.lower() for alias in title_aliases) for h in headers
        )
        if not has_title_col:
            continue

        for idx, cells in enumerate(table[1:], start=1):
            if len(cells) < 2:
                continue
            row_dict = {
                headers[i] if i < len(headers) else f"col_{i}": cells[i]
                for i in range(len(cells))
            }
            mapped = _map_row_fields(
                row_dict, default_library, default_year, default_source, idx
            )
            if mapped:
                records.append(mapped)
    return records


def fetch_from_url(
    url: str,
    library: str = "線上公開來源",
    year: int = 2025,
    timeout: int = 15,
    insecure: bool = False,
) -> list[dict[str, Any]]:
    """從公開網址抓取 CSV、JSON 或 HTML 排行榜資料。"""
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "TaiwanLibraryRankingBot/1.0"
        )
    }
    req = urllib.request.Request(url, headers=headers)
    ctx = ssl.create_default_context()
    if insecure:
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE

    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        content_type = (resp.headers.get("Content-Type") or "").lower()
        raw_bytes = resp.read()

    text = decode_bytes(raw_bytes)
    source_label = f"{library}（抓取於 {datetime.now().strftime('%Y-%m-%d')}）"

    if "json" in content_type or url.lower().endswith(".json") or text.lstrip().startswith(("[", "{")):
        return parse_json_text(text, library, year, source_label)
    if "csv" in content_type or url.lower().endswith(".csv"):
        return parse_csv_text(text, library, year, source_label)
    if "<table" in text.lower():
        return parse_html_tables(text, library, year, source_label)

    # 最後嘗試當作 CSV 解析
    return parse_csv_text(text, library, year, source_label)


def load_local_file(
    file_path: Path,
    default_library: str | None = None,
    default_year: int = 2025,
) -> list[dict[str, Any]]:
    """載入本機 CSV 或 JSON 檔案。"""
    raw_bytes = file_path.read_bytes()
    text = decode_bytes(raw_bytes)
    lib = default_library or file_path.stem
    src = f"本機檔案：{file_path.name}"

    if file_path.suffix.lower() == ".json":
        return parse_json_text(text, lib, default_year, src)
    return parse_csv_text(text, lib, default_year, src)

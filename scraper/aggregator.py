"""台灣圖書館熱門借閱排行榜資料彙整與統計引擎。

讀取 data/raw/ 內的所有公開資料與匯入檔案，進行：
1. 書名正規化與跨館／跨年度合併
2. 綜合熱度分數計算（區分實際借閱冊數與官方榜單名次加權）
3. 產出前端網頁 JSON、Excel 友善 CSV 與 Markdown 分析報告
"""

from __future__ import annotations

import csv
import json
import re
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

from scraper.fetcher import load_local_file

# 標準三大主分類排序
MAIN_CATEGORIES = ["文學類", "非文學類", "童書／繪本"]


def normalize_book_key(title: str) -> str:
    """將書名正規化為比對鍵值，用於合併跨館或含副標題的同名書籍。

    例如：「被討厭的勇氣：自我啟發之父...」與「被討厭的勇氣」皆對應至相同主書名。
    """
    cleaned = title.strip()
    # 移除書名號
    cleaned = cleaned.replace("《", "").replace("》", "")
    # 以全形或半形冒號切出主書名（保留長度至少 2 字元）
    primary = re.split(r"[:：]", cleaned, maxsplit=1)[0].strip()
    if len(primary) >= 2:
        cleaned = primary
    # 移除多餘空白與標點
    cleaned = re.sub(r"[\s　・‧\-\(\)（）\[\]【】!！?？,，.。]+", "", cleaned)
    return cleaned.lower()


def compute_rank_score(rank: int, borrow_count: int | None) -> float:
    """計算單筆上榜紀錄的綜合熱度分數（0~100 基準，跨館累加）。

    - 官方排名計分：第 1 名 100 分，每退一名扣 5 分，最低保底 20 分。
    - 若有實際借閱次數，額外依次數給予加權提示（但前端仍清楚區分「官方名次」與「實際借閱冊數」）。
    """
    base = max(20.0, 105.0 - rank * 5.0)
    if borrow_count is not None and borrow_count > 0:
        # 加上微小對數加權以在同排名時區分借閱規模
        import math

        base += min(25.0, math.log10(borrow_count + 1) * 6.0)
    return round(base, 1)


def load_all_raw_records(raw_dir: Path) -> list[dict[str, Any]]:
    """掃描 data/raw/ 目錄下的所有 .json 與 .csv 檔案並載入紀錄。"""
    records: list[dict[str, Any]] = []
    if not raw_dir.exists():
        return records

    for path in sorted(raw_dir.iterdir()):
        if path.suffix.lower() not in (".json", ".csv"):
            continue
        file_records = load_local_file(path)
        for rec in file_records:
            rec["file_source"] = path.name
            records.append(rec)
    return records


def build_rankings(
    raw_dir: Path,
    web_json_path: Path,
    output_csv_path: Path,
    output_md_path: Path,
) -> dict[str, Any]:
    """執行完整資料彙整並輸出 JSON、CSV 與 Markdown 報告。"""
    records = load_all_raw_records(raw_dir)

    # 依書名正規化鍵值進行跨館／跨年度彙整
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rec in records:
        key = normalize_book_key(rec["title"])
        rec["book_key"] = key
        rec["score"] = compute_rank_score(rec["rank"], rec.get("borrow_count"))
        grouped[key].append(rec)

    aggregated_books: list[dict[str, Any]] = []
    for key, items in grouped.items():
        # 選擇最具代表性的完整書名（優先取有副標題或國家圖書館報告的名稱）
        items_sorted = sorted(
            items,
            key=lambda x: (
                0 if "國家圖書館" in x["library"] else 1,
                -x["year"],
                x["rank"],
            ),
        )
        rep = items_sorted[0]

        # 計算實際借閱總冊數（僅針對有實際數字的紀錄）
        exact_counts = [
            x["borrow_count"] for x in items if x.get("borrow_count") is not None
        ]
        total_borrow_count = sum(exact_counts) if exact_counts else None

        # 跨館與跨年度統計
        libraries = sorted({x["library"] for x in items})
        years = sorted({x["year"] for x in items}, reverse=True)
        subcategories = sorted({x["subcategory"] for x in items if x.get("subcategory")})
        best_rank = min(x["rank"] for x in items)

        # 綜合熱度分 = 單筆最高分 + 跨館/跨年上榜加成
        max_single_score = max(x["score"] for x in items)
        cross_bonus = (len(items) - 1) * 14.0
        composite_score = round(max_single_score + cross_bonus, 1)

        # 判斷跨年度排名變化（若有 2025 與 2024 紀錄）
        rank_by_year: dict[int, int] = {}
        for x in items:
            y = x["year"]
            if y not in rank_by_year or x["rank"] < rank_by_year[y]:
                rank_by_year[y] = x["rank"]

        trend = "new"
        rank_delta = 0
        if len(years) >= 2:
            latest_y, prev_y = years[0], years[1]
            rank_delta = rank_by_year[prev_y] - rank_by_year[latest_y]
            if rank_delta > 0:
                trend = "up"
            elif rank_delta < 0:
                trend = "down"
            else:
                trend = "steady"

        # 優先取有明確指定連結或 ISBN 的紀錄
        custom_url = next((x.get("url", "") for x in items_sorted if x.get("url")), "")
        isbn = next((x.get("isbn", "") for x in items_sorted if x.get("isbn")), "")

        aggregated_books.append(
            {
                "book_key": key,
                "title": rep["title"],
                "author": rep["author"],
                "publisher": rep.get("publisher", ""),
                "category": rep["category"],
                "subcategories": subcategories,
                "best_rank": best_rank,
                "composite_score": composite_score,
                "total_borrow_count": total_borrow_count,
                "appearances": len(items),
                "libraries": libraries,
                "years": years,
                "latest_year": years[0],
                "rank_by_year": {str(k): v for k, v in sorted(rank_by_year.items())},
                "trend": trend,
                "rank_delta": rank_delta,
                "note": rep.get("note", ""),
                "url": custom_url,
                "isbn": isbn,
                "sources": sorted({x["source"] for x in items}),
            }
        )

    # 依綜合熱度分、最佳名次排序
    aggregated_books.sort(
        key=lambda b: (-b["composite_score"], b["best_rank"], b["title"])
    )
    for idx, book in enumerate(aggregated_books, start=1):
        book["overall_rank"] = idx

    # 各分類統計
    cat_counter = Counter(b["category"] for b in aggregated_books)
    year_list = sorted({r["year"] for r in records}, reverse=True)
    library_list = sorted({r["library"] for r in records})

    category_leaders: dict[str, dict[str, Any]] = {}
    for cat in MAIN_CATEGORIES:
        cat_books = [b for b in aggregated_books if b["category"] == cat]
        if cat_books:
            category_leaders[cat] = {
                "title": cat_books[0]["title"],
                "author": cat_books[0]["author"],
                "composite_score": cat_books[0]["composite_score"],
                "count": len(cat_books),
            }

    payload: dict[str, Any] = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "summary": {
            "total_records": len(records),
            "unique_books": len(aggregated_books),
            "total_libraries": len(library_list),
            "years": year_list,
            "category_counts": {cat: cat_counter.get(cat, 0) for cat in MAIN_CATEGORIES},
            "category_leaders": category_leaders,
        },
        "years": year_list,
        "libraries": library_list,
        "categories": MAIN_CATEGORIES,
        "aggregated_books": aggregated_books,
        "records": records,
    }

    # 1. 輸出前端網頁 JSON
    web_json_path.parent.mkdir(parents=True, exist_ok=True)
    web_json_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # 2. 輸出 Excel 友善 CSV（含 UTF-8 BOM）
    output_csv_path.parent.mkdir(parents=True, exist_ok=True)
    with output_csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "綜合排名",
                "書名",
                "作者",
                "主分類",
                "子分類",
                "綜合熱度分",
                "官方最佳名次",
                "已統計借閱冊數",
                "入榜次數",
                "入榜年度",
                "入榜館別",
                "資料來源",
            ]
        )
        for b in aggregated_books:
            writer.writerow(
                [
                    b["overall_rank"],
                    b["title"],
                    b["author"],
                    b["category"],
                    "、".join(b["subcategories"]),
                    b["composite_score"],
                    b["best_rank"],
                    b["total_borrow_count"] if b["total_borrow_count"] is not None else "官方未公開冊數",
                    b["appearances"],
                    "、".join(f"{y}年" for y in b["years"]),
                    "、".join(b["libraries"]),
                    "；".join(b["sources"]),
                ]
            )

    # 3. 輸出 Markdown 摘要報告
    output_md_path.parent.mkdir(parents=True, exist_ok=True)
    md_lines = [
        "# 台灣圖書館熱門借閱書籍排行榜彙整報告",
        "",
        f"- **產出時間**：{payload['generated_at']}",
        f"- **收錄原始上榜紀錄**：{len(records)} 筆",
        f"- **彙整不重複書目**：{len(aggregated_books)} 本",
        f"- **涵蓋年度**：{'、'.join(f'{y}年（民國{y-1911}年）' for y in year_list)}",
        f"- **涵蓋圖書館／報告來源**：{'、'.join(library_list)}",
        "",
        "## 綜合熱門借閱總榜 Top 15",
        "",
        "| 排名 | 書名 | 作者 | 主分類 | 綜合熱度 | 入榜次數 | 入榜館別 |",
        "| :---: | :--- | :--- | :---: | :---: | :---: | :--- |",
    ]
    for b in aggregated_books[:15]:
        md_lines.append(
            f"| {b['overall_rank']} | {b['title']} | {b['author']} | {b['category']} | "
            f"{b['composite_score']} | {b['appearances']} | {'、'.join(b['libraries'])} |"
        )

    for cat in MAIN_CATEGORIES:
        md_lines.extend(["", f"## {cat} 熱門前 8 名", ""])
        md_lines.append("| 名次 | 書名 | 作者 | 子分類 | 綜合熱度 |")
        md_lines.append("| :---: | :--- | :--- | :--- | :---: |")
        cat_books = [b for b in aggregated_books if b["category"] == cat][:8]
        for i, b in enumerate(cat_books, start=1):
            md_lines.append(
                f"| {i} | {b['title']} | {b['author']} | {'、'.join(b['subcategories'])} | {b['composite_score']} |"
            )

    output_md_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    return payload

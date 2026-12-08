/**
 * 台灣公共圖書館熱門借閱書籍排行榜 — 前端互動邏輯
 * 負責載入 rankings.json、多維度篩選、繪製 SVG 圖表、展開詳情及 CSV 匯入／匯出。
 */

const CATEGORY_COLORS = {
  "文學類": "#2b5b84",
  "非文學類": "#1e5641",
  "童書／繪本": "#c85a32",
};

const CATEGORY_CLASS = {
  "文學類": "cat-lit",
  "非文學類": "cat-nonlit",
  "童書／繪本": "cat-child",
};

const state = {
  rawData: null,
  category: "ALL",
  subcategory: "ALL",
  year: "ALL",
  library: "ALL",
  sort: "score",
  query: "",
  expandedKey: null,
  pendingCsvText: "",
};

const el = {
  kpiUniqueBooks: document.getElementById("kpiUniqueBooks"),
  kpiTotalRecords: document.getElementById("kpiTotalRecords"),
  kpiLitLeader: document.getElementById("kpiLitLeader"),
  kpiLitMeta: document.getElementById("kpiLitMeta"),
  kpiNonLitLeader: document.getElementById("kpiNonLitLeader"),
  kpiNonLitMeta: document.getElementById("kpiNonLitMeta"),
  kpiChildLeader: document.getElementById("kpiChildLeader"),
  kpiChildMeta: document.getElementById("kpiChildMeta"),
  categoryTabs: document.getElementById("categoryTabs"),
  searchInput: document.getElementById("searchInput"),
  yearSelect: document.getElementById("yearSelect"),
  librarySelect: document.getElementById("librarySelect"),
  sortSelect: document.getElementById("sortSelect"),
  subtagBar: document.getElementById("subtagBar"),
  topBarChart: document.getElementById("topBarChart"),
  barChartHint: document.getElementById("barChartHint"),
  categoryDonut: document.getElementById("categoryDonut"),
  donutLegend: document.getElementById("donutLegend"),
  tableTitle: document.getElementById("tableTitle"),
  resultCount: document.getElementById("resultCount"),
  rankingTbody: document.getElementById("rankingTbody"),
  generatedAtText: document.getElementById("generatedAtText"),
  // Modal 與匯入匯出
  importModal: document.getElementById("importModal"),
  modalBackdrop: document.getElementById("modalBackdrop"),
  btnOpenImport: document.getElementById("btnOpenImport"),
  btnCloseModal: document.getElementById("btnCloseModal"),
  btnExportCsv: document.getElementById("btnExportCsv"),
  btnDownloadTemplate: document.getElementById("btnDownloadTemplate"),
  btnConfirmImport: document.getElementById("btnConfirmImport"),
  csvFileInput: document.getElementById("csvFileInput"),
  dropzone: document.getElementById("dropzone"),
  importLibrary: document.getElementById("importLibrary"),
  importYear: document.getElementById("importYear"),
  importStatus: document.getElementById("importStatus"),
};

/** 取得主書名（去除副標題與書名號，提高各大書店與圖書館檢索命中率） */
function getPrimaryTitle(title) {
  const cleaned = String(title || "").replace(/[《》]/g, "").trim();
  const primary = cleaned.split(/[:：]/)[0].trim();
  return primary.length >= 2 ? primary : cleaned;
}

/** 產生該書籍的外部介紹頁與台灣圖書館借閱查詢連結 */
function buildBookLinks(book) {
  const keyword = getPrimaryTitle(book.title);
  const q = encodeURIComponent(keyword);
  const links = [];

  if (book.url && /^https?:\/\//i.test(book.url)) {
    links.push({ label: "指定書籍介紹頁", url: book.url, primary: true });
  }
  links.push(
    {
      label: "博客來書籍介紹",
      url: `https://search.books.com.tw/search/query/key/${q}/cat/BKA`,
      primary: !book.url,
    },
    {
      label: "誠品線上介紹",
      url: `https://www.eslite.com/Search?keyword=${q}`,
      primary: false,
    },
    {
      label: "國資圖電子書借閱",
      url: `https://ebook.nlpi.edu.tw/search?search_field=TI&search_input=${q}`,
      primary: false,
    },
    {
      label: "北市圖館藏查詢",
      url: `https://book.tpml.edu.tw/search?searchField=FullText&searchInput=${q}`,
      primary: false,
    }
  );
  return links;
}

/** HTML 跳脫防 XSS */
function esc(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

/** 根據目前篩選條件重新計算書籍彙整列表（支援單一年度或單一館別切片） */
function getFilteredBooks() {
  if (!state.rawData) return [];

  const records = state.rawData.records.filter((r) => {
    if (state.year !== "ALL" && String(r.year) !== state.year) return false;
    if (state.library !== "ALL" && r.library !== state.library) return false;
    if (state.category !== "ALL" && r.category !== state.category) return false;
    if (state.subcategory !== "ALL" && r.subcategory !== state.subcategory) return false;
    return true;
  });

  // 依 book_key 聚合
  const map = new Map();
  for (const r of records) {
    if (!map.has(r.book_key)) {
      map.set(r.book_key, []);
    }
    map.get(r.book_key).push(r);
  }

  const allAggMap = new Map(
    state.rawData.aggregated_books.map((b) => [b.book_key, b])
  );

  let books = [];
  for (const [key, items] of map.entries()) {
    const baseInfo = allAggMap.get(key);
    const sortedItems = [...items].sort((a, b) => a.rank - b.rank || b.year - a.year);
    const rep = sortedItems[0];

    const exactCounts = items
      .map((x) => x.borrow_count)
      .filter((n) => typeof n === "number" && n > 0);
    const totalBorrowCount =
      exactCounts.length > 0 ? exactCounts.reduce((a, b) => a + b, 0) : null;

    const maxScore = Math.max(...items.map((x) => x.score || 50));
    const compositeScore = Number((maxScore + (items.length - 1) * 14).toFixed(1));
    const bestRank = Math.min(...items.map((x) => x.rank));

    books.push({
      book_key: key,
      title: baseInfo ? baseInfo.title : rep.title,
      author: baseInfo ? baseInfo.author : rep.author,
      category: rep.category,
      subcategories: [...new Set(items.map((x) => x.subcategory).filter(Boolean))],
      best_rank: bestRank,
      composite_score: compositeScore,
      total_borrow_count: totalBorrowCount,
      appearances: items.length,
      libraries: [...new Set(items.map((x) => x.library))],
      years: [...new Set(items.map((x) => x.year))].sort((a, b) => b - a),
      trend: baseInfo ? baseInfo.trend : "new",
      rank_delta: baseInfo ? baseInfo.rank_delta : 0,
      note: rep.note || (baseInfo ? baseInfo.note : ""),
      url: rep.url || (baseInfo ? baseInfo.url : ""),
      isbn: rep.isbn || (baseInfo ? baseInfo.isbn : ""),
      items: sortedItems,
    });
  }

  // 關鍵字搜尋
  const q = state.query.trim().toLowerCase();
  if (q) {
    books = books.filter((b) => {
      const hay = [
        b.title,
        b.author,
        b.category,
        ...b.subcategories,
        ...b.libraries,
        b.note,
      ]
        .join(" ")
        .toLowerCase();
      return hay.includes(q);
    });
  }

  // 排序
  books.sort((a, b) => {
    if (state.sort === "rank") {
      return a.best_rank - b.best_rank || b.composite_score - a.composite_score;
    }
    if (state.sort === "appearances") {
      return b.appearances - a.appearances || b.composite_score - a.composite_score;
    }
    if (state.sort === "borrow_count") {
      const ca = a.total_borrow_count ?? -1;
      const cb = b.total_borrow_count ?? -1;
      return cb - ca || b.composite_score - a.composite_score;
    }
    return (
      b.composite_score - a.composite_score ||
      a.best_rank - b.best_rank ||
      (a.title < b.title ? -1 : a.title > b.title ? 1 : 0)
    );
  });

  return books;
}

/** 渲染頂部 KPI 卡片 */
function renderKPIs() {
  const s = state.rawData.summary;
  el.kpiUniqueBooks.textContent = `${s.unique_books} 本`;
  el.kpiTotalRecords.textContent = `共 ${s.total_records} 筆紀錄・${s.total_libraries} 個來源`;

  const setLeader = (cat, titleEl, metaEl) => {
    const leader = s.category_leaders[cat];
    if (!leader) {
      titleEl.textContent = "尚無資料";
      metaEl.textContent = "";
      return;
    }
    titleEl.textContent = leader.title;
    titleEl.title = leader.title;
    metaEl.textContent = `${leader.author}・共 ${leader.count} 本入榜`;
  };

  setLeader("文學類", el.kpiLitLeader, el.kpiLitMeta);
  setLeader("非文學類", el.kpiNonLitLeader, el.kpiNonLitMeta);
  setLeader("童書／繪本", el.kpiChildLeader, el.kpiChildMeta);
  el.generatedAtText.textContent = `最後統計時間：${state.rawData.generated_at}`;
}

/** 填充年度、館別下拉選單與子分類標籤 */
function populateFilters() {
  const prevYear = state.year;
  const prevLib = state.library;

  el.yearSelect.innerHTML = `<option value="ALL">全部年度（跨年綜合）</option>`;
  for (const y of state.rawData.years) {
    const opt = document.createElement("option");
    opt.value = String(y);
    opt.textContent = `${y} 年（民國 ${y - 1911} 年）`;
    el.yearSelect.appendChild(opt);
  }
  el.yearSelect.value = state.rawData.years.map(String).includes(prevYear) ? prevYear : "ALL";
  state.year = el.yearSelect.value;

  el.librarySelect.innerHTML = `<option value="ALL">全部館別</option>`;
  for (const lib of state.rawData.libraries) {
    const opt = document.createElement("option");
    opt.value = lib;
    opt.textContent = lib;
    el.librarySelect.appendChild(opt);
  }
  el.librarySelect.value = state.rawData.libraries.includes(prevLib) ? prevLib : "ALL";
  state.library = el.librarySelect.value;
}

/** 渲染子分類快速標籤 */
function renderSubtags() {
  const recs = state.rawData.records.filter(
    (r) => state.category === "ALL" || r.category === state.category
  );
  const counts = new Map();
  for (const r of recs) {
    if (!r.subcategory) continue;
    counts.set(r.subcategory, (counts.get(r.subcategory) || 0) + 1);
  }
  const sorted = [...counts.entries()].sort((a, b) => b[1] - a[1]).slice(0, 12);

  let html = `<button class="subtag ${state.subcategory === "ALL" ? "active" : ""}" data-sub="ALL">全部主題</button>`;
  for (const [sub, cnt] of sorted) {
    html += `<button class="subtag ${state.subcategory === sub ? "active" : ""}" data-sub="${esc(sub)}">${esc(sub)} (${cnt})</button>`;
  }
  el.subtagBar.innerHTML = html;
}

/** 渲染 Top 10 橫向長條圖 */
function renderTopBarChart(books) {
  const top = books.slice(0, 10);
  if (top.length === 0) {
    el.topBarChart.innerHTML = `<p class="panel-desc">目前篩選條件無符合的書籍資料。</p>`;
    return;
  }

  const useCount = state.sort === "borrow_count" && top.some((b) => b.total_borrow_count);
  const maxVal = Math.max(
    ...top.map((b) => (useCount ? b.total_borrow_count || 0 : b.composite_score)),
    1
  );
  el.barChartHint.textContent = useCount ? "數值為已統計借閱冊數" : "數值為跨館綜合熱度分";

  el.topBarChart.innerHTML = top
    .map((b, idx) => {
      const val = useCount ? b.total_borrow_count || 0 : b.composite_score;
      const pct = Math.max(6, Math.round((val / maxVal) * 100));
      const color = CATEGORY_COLORS[b.category] || "#1e5641";
      const displayVal = useCount ? `${val.toLocaleString()} 冊` : val.toFixed(1);
      return `
        <div class="bar-row" title="${esc(b.title)} — ${esc(b.author)}">
          <div class="bar-rank">${idx + 1}</div>
          <div class="bar-label">${esc(b.title)}</div>
          <div class="bar-track">
            <div class="bar-fill" style="width:${pct}%; background:${color};"></div>
          </div>
          <div class="bar-val">${displayVal}</div>
        </div>
      `;
    })
    .join("");
}

/** 渲染三大分類 SVG 甜甜圈圖 */
function renderDonutChart() {
  const recs = state.rawData.records.filter((r) => {
    if (state.year !== "ALL" && String(r.year) !== state.year) return false;
    if (state.library !== "ALL" && r.library !== state.library) return false;
    return true;
  });

  // 統計各主分類不重複書目數
  const sets = {
    "文學類": new Set(),
    "非文學類": new Set(),
    "童書／繪本": new Set(),
  };
  for (const r of recs) {
    if (sets[r.category]) sets[r.category].add(r.book_key);
  }

  const entries = Object.entries(sets).map(([cat, s]) => ({
    cat,
    count: s.size,
    color: CATEGORY_COLORS[cat],
  }));
  const total = entries.reduce((acc, e) => acc + e.count, 0) || 1;

  const radius = 74;
  const cx = 110;
  const cy = 110;
  const circumference = 2 * Math.PI * radius;
  let offset = 0;

  const circles = entries
    .map((e) => {
      const len = (e.count / total) * circumference;
      const circle = `
        <circle
          cx="${cx}" cy="${cy}" r="${radius}"
          fill="transparent"
          stroke="${e.color}"
          stroke-width="28"
          stroke-dasharray="${len} ${circumference - len}"
          stroke-dashoffset="${-offset}"
          transform="rotate(-90 ${cx} ${cy})"
          style="cursor:pointer"
          data-cat="${esc(e.cat)}"
        />
      `;
      offset += len;
      return circle;
    })
    .join("");

  el.categoryDonut.innerHTML = `
    <circle cx="${cx}" cy="${cy}" r="${radius}" fill="transparent" stroke="#ece6da" stroke-width="28" />
    ${circles}
    <text x="${cx}" y="${cy - 4}" text-anchor="middle" font-size="24" font-weight="800" fill="#1f2924">${total}</text>
    <text x="${cx}" y="${cy + 18}" text-anchor="middle" font-size="12" fill="#5f6c65">不重複書目</text>
  `;

  // 使用最大餘數法計算整數百分比，確保總和恆為 100%
  const rawPcts = entries.map((e) => (e.count / total) * 100);
  const floorPcts = rawPcts.map((p) => Math.floor(p));
  let remainder = 100 - floorPcts.reduce((a, b) => a + b, 0);
  const order = rawPcts
    .map((p, idx) => ({ idx, frac: p - floorPcts[idx] }))
    .sort((a, b) => b.frac - a.frac);
  for (let i = 0; i < remainder && i < order.length; i++) {
    floorPcts[order[i].idx] += 1;
  }

  el.donutLegend.innerHTML = entries
    .map((e, idx) => {
      const pct = floorPcts[idx];
      return `
        <div class="legend-item" data-cat="${esc(e.cat)}">
          <div class="legend-left">
            <span class="legend-dot" style="background:${e.color}"></span>
            <span>${esc(e.cat)}</span>
          </div>
          <span><strong>${e.count}</strong> 本 (${pct}%)</span>
        </div>
      `;
    })
    .join("");
}

/** 趨勢徽章文字 */
function renderTrendBadge(book) {
  if (book.trend === "up") {
    return `<span class="trend-pill trend-up">↑ 上升 ${book.rank_delta} 名</span>`;
  }
  if (book.trend === "down") {
    return `<span class="trend-pill trend-down">↓ 退後 ${Math.abs(book.rank_delta)} 名</span>`;
  }
  if (book.trend === "steady") {
    return `<span class="trend-pill trend-steady">● 穩居榜單</span>`;
  }
  return `<span class="trend-pill trend-new">NEW 新上榜</span>`;
}

/** 渲染排行榜主表 */
function renderTable(books) {
  const titleLabel = state.category === "ALL" ? "全部總榜" : `${state.category}排行榜`;
  el.tableTitle.textContent = titleLabel;
  el.resultCount.textContent = `顯示 ${books.length} 本`;

  if (books.length === 0) {
    el.rankingTbody.innerHTML = `
      <tr>
        <td colspan="6" style="text-align:center; padding:32px; color:#5f6c65;">
          找不到符合條件的書籍，請嘗試清除搜尋關鍵字或切換年度／館別。
        </td>
      </tr>
    `;
    return;
  }

  const rowsHtml = [];
  books.forEach((b, index) => {
    const rankNum = index + 1;
    const rankClass = rankNum <= 3 ? `rank-badge rank-${rankNum}` : "rank-badge";
    const catCls = CATEGORY_CLASS[b.category] || "cat-nonlit";
    const metricLine =
      b.total_borrow_count !== null
        ? `<div class="metric-score">${b.total_borrow_count.toLocaleString()} 冊</div>
           <div class="metric-sub">綜合熱度 ${b.composite_score}・最佳第 ${b.best_rank} 名</div>`
        : `<div class="metric-score">${b.composite_score} 分</div>
           <div class="metric-sub">官方最佳第 ${b.best_rank} 名（上榜 ${b.appearances} 次）</div>`;

    const libChips = b.libraries
      .map((l) => `<span class="lib-tag">${esc(l)}</span>`)
      .join("");
    const yearText = b.years.map((y) => `${y}年`).join("、");
    const bookLinks = buildBookLinks(b);
    const primaryLink = bookLinks[0];

    rowsHtml.push(`
      <tr class="ranking-row" data-key="${esc(b.book_key)}">
        <td><span class="${rankClass}">${rankNum}</span></td>
        <td>
          <div class="book-title-line">
            <span class="book-title">${esc(b.title)}</span>
            <a class="book-quick-link" href="${esc(primaryLink.url)}" target="_blank" rel="noopener noreferrer" title="前往${esc(primaryLink.label)}">簡介 ↗</a>
          </div>
          <div class="book-author">${esc(b.author)}</div>
        </td>
        <td>
          <span class="cat-chip ${catCls}">${esc(b.category)}</span>
          <span class="subcat-text">${esc(b.subcategories.join("、"))}</span>
        </td>
        <td>${metricLine}</td>
        <td>
          <div class="lib-tags">${libChips}</div>
          <div class="metric-sub" style="margin-top:4px;">年度：${esc(yearText)}</div>
        </td>
        <td>${renderTrendBadge(b)}</td>
      </tr>
    `);

    if (state.expandedKey === b.book_key) {
      const detailItems = b.items
        .map((it) => {
          const cntText = it.borrow_count
            ? `・借閱 ${it.borrow_count.toLocaleString()} 冊`
            : "";
          return `<li><strong>${it.year}年（民國${it.roc_year}年）</strong>｜${esc(it.library)} — 第 ${it.rank} 名${cntText}<br/><span class="metric-sub">來源：${esc(it.source)}</span></li>`;
        })
        .join("");

      const linkBtns = bookLinks
        .map(
          (lk) =>
            `<a class="detail-link-btn ${lk.primary ? "primary" : ""}" href="${esc(lk.url)}" target="_blank" rel="noopener noreferrer">${esc(lk.label)} ↗</a>`
        )
        .join("");

      rowsHtml.push(`
        <tr class="detail-row">
          <td colspan="6">
            <div class="detail-box">
              <div>
                <h4>書籍亮點與入榜備註</h4>
                <p style="margin:0 0 12px;">${esc(b.note || "公共圖書館年度熱門借閱推薦書目。")}</p>
                <h4>書籍介紹與館藏借閱</h4>
                <div class="detail-links">${linkBtns}</div>
              </div>
              <div>
                <h4>各館與歷年上榜明細（共 ${b.items.length} 筆）</h4>
                <ul class="detail-list">${detailItems}</ul>
              </div>
            </div>
          </td>
        </tr>
      `);
    }
  });

  el.rankingTbody.innerHTML = rowsHtml.join("");
}

/** 重新渲染整個畫面 */
function renderAll() {
  const books = getFilteredBooks();
  renderKPIs();
  renderSubtags();
  renderTopBarChart(books);
  renderDonutChart();
  renderTable(books);
}

/** 匯出目前篩選結果為 CSV（含 UTF-8 BOM） */
function exportCurrentCsv() {
  const books = getFilteredBooks();
  const headers = ["排名", "書名", "作者", "主分類", "子分類", "綜合熱度分", "官方最佳名次", "已統計借閱冊數", "入榜館別", "入榜年度"];
  const lines = [headers.join(",")];

  const csvEsc = (v) => `"${String(v ?? "").replaceAll('"', '""')}"`;
  books.forEach((b, i) => {
    lines.push(
      [
        i + 1,
        b.title,
        b.author,
        b.category,
        b.subcategories.join("、"),
        b.composite_score,
        b.best_rank,
        b.total_borrow_count ?? "官方未公開冊數",
        b.libraries.join("、"),
        b.years.join("、"),
      ]
        .map(csvEsc)
        .join(",")
    );
  });

  const blob = new Blob(["\uFEFF" + lines.join("\n")], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `tw_library_ranking_${state.category}_${new Date().toISOString().slice(0, 10)}.csv`;
  a.click();
  URL.revokeObjectURL(url);
}

/** 下載匯入用 CSV 範本 */
function downloadTemplateCsv() {
  const sample = [
    "年度,館別,名次,書名,作者,分類,子分類,借閱次數,資料來源,備註",
    "2025,高雄市立圖書館,1,被討厭的勇氣,岸見一郎、古賀史健,非文學類,心理哲學,1850,高市圖年度統計,範例資料",
    "2025,高雄市立圖書館,2,不便利的便利店,金浩然,文學類,療癒小說,1620,高市圖年度統計,範例資料",
    "2025,高雄市立圖書館,3,小雞去露營,工藤紀子,童書／繪本,幼兒繪本,1410,高市圖年度統計,範例資料",
  ].join("\n");
  const blob = new Blob(["\uFEFF" + sample], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "tw_library_import_template.csv";
  a.click();
  URL.revokeObjectURL(url);
}

/** 簡易前端 CSV 解析（當未使用 Python 伺服器時的降級預覽模式） */
function fallbackMergeCsvClientSide(csvText, library, year) {
  const lines = csvText.replace(/\r\n/g, "\n").split("\n").filter((l) => l.trim());
  if (lines.length < 2) throw new Error("CSV 至少需要標題列與一筆資料列");
  const headers = lines[0].split(",").map((h) => h.replace(/^"|"$/g, "").trim());
  const idx = (names) => headers.findIndex((h) => names.includes(h.toLowerCase()) || names.includes(h));

  const iTitle = idx(["書名", "題名", "title"]);
  if (iTitle === -1) throw new Error("找不到「書名」或「title」欄位");
  const iAuthor = idx(["作者", "author"]);
  const iCat = idx(["分類", "類別", "category"]);
  const iSub = idx(["子分類", "主題", "subcategory"]);
  const iRank = idx(["名次", "排名", "rank"]);
  const iCount = idx(["借閱次數", "借閱冊數", "borrow_count"]);
  const iLib = idx(["館別", "圖書館", "library"]);
  const iYear = idx(["年度", "year"]);

  let added = 0;
  for (let r = 1; r < lines.length; r++) {
    const cols = lines[r].split(",").map((c) => c.replace(/^"|"$/g, "").trim());
    const title = cols[iTitle];
    if (!title) continue;
    const rawCat = iCat >= 0 ? cols[iCat] : "";
    const cat = rawCat.includes("童") || rawCat.includes("繪")
      ? "童書／繪本"
      : rawCat.includes("文學") && !rawCat.includes("非文學")
      ? "文學類"
      : "非文學類";
    const rank = (iRank >= 0 ? parseInt(cols[iRank], 10) : r) || r;
    const bCount = iCount >= 0 ? parseInt(cols[iCount], 10) : null;
    const recLib = (iLib >= 0 && cols[iLib]) || library;
    const recYear = (iYear >= 0 && parseInt(cols[iYear], 10)) || year;
    const key = title.split(/[:：]/)[0].replace(/[\s《》]/g, "").toLowerCase();

    state.rawData.records.push({
      year: recYear,
      roc_year: recYear - 1911,
      library: recLib,
      category: cat,
      subcategory: (iSub >= 0 && cols[iSub]) || "匯入書目",
      rank,
      title,
      author: (iAuthor >= 0 && cols[iAuthor]) || "未標示",
      borrow_count: Number.isFinite(bCount) ? bCount : null,
      source: "瀏覽器端即時匯入（僅本次預覽）",
      note: "由網頁即時匯入",
      book_key: key,
      score: Math.max(20, 105 - rank * 5),
    });
    if (!state.rawData.libraries.includes(recLib)) state.rawData.libraries.push(recLib);
    if (!state.rawData.years.includes(recYear)) state.rawData.years.unshift(recYear);
    added += 1;
  }
  state.rawData.summary.total_records = state.rawData.records.length;
  return added;
}

/** 處理 CSV 匯入送出 */
async function handleConfirmImport() {
  if (!state.pendingCsvText) return;
  const library = el.importLibrary.value.trim() || "自訂圖書館";
  const year = parseInt(el.importYear.value, 10) || 2025;

  el.btnConfirmImport.disabled = true;
  el.importStatus.className = "import-status";
  el.importStatus.textContent = "正在匯入並重新統計...";

  try {
    const res = await fetch("/api/import", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ csv_text: state.pendingCsvText, library, year }),
    });
    if (res.ok) {
      const json = await res.json();
      state.rawData = json.data;
      populateFilters();
      renderAll();
      el.importStatus.className = "import-status ok";
      el.importStatus.textContent = `匯入成功！已新增 ${json.imported} 筆紀錄並永久儲存至 data/raw/${json.saved_file}。`;
      return;
    }
    throw new Error("後端未回應 /api/import，改用前端即時預覽模式");
  } catch {
    try {
      const count = fallbackMergeCsvClientSide(state.pendingCsvText, library, year);
      populateFilters();
      renderAll();
      el.importStatus.className = "import-status ok";
      el.importStatus.textContent = `已於瀏覽器端即時匯入 ${count} 筆紀錄（若要永久存檔，請以 python cli.py serve 啟動）。`;
    } catch (err) {
      el.importStatus.className = "import-status err";
      el.importStatus.textContent = `匯入失敗：${err.message}`;
    }
  } finally {
    el.btnConfirmImport.disabled = false;
  }
}

/** 切換主分類 */
function setCategory(cat) {
  state.category = cat;
  state.subcategory = "ALL";
  for (const btn of el.categoryTabs.querySelectorAll(".tab")) {
    const isAct = btn.dataset.category === cat;
    btn.classList.toggle("active", isAct);
    btn.setAttribute("aria-selected", String(isAct));
  }
  renderAll();
}

/** 綁定所有事件監聽 */
function bindEvents() {
  el.categoryTabs.addEventListener("click", (e) => {
    const btn = e.target.closest(".tab");
    if (!btn) return;
    setCategory(btn.dataset.category);
  });

  el.searchInput.addEventListener("input", (e) => {
    state.query = e.target.value;
    renderAll();
  });

  el.yearSelect.addEventListener("change", (e) => {
    state.year = e.target.value;
    renderAll();
  });

  el.librarySelect.addEventListener("change", (e) => {
    state.library = e.target.value;
    renderAll();
  });

  el.sortSelect.addEventListener("change", (e) => {
    state.sort = e.target.value;
    renderAll();
  });

  el.subtagBar.addEventListener("click", (e) => {
    const btn = e.target.closest(".subtag");
    if (!btn) return;
    state.subcategory = btn.dataset.sub;
    renderAll();
  });

  // 點擊甜甜圈或圖例切換分類
  const handleDonutClick = (e) => {
    const target = e.target.closest("[data-cat]");
    if (!target) return;
    const cat = target.dataset.cat;
    setCategory(state.category === cat ? "ALL" : cat);
  };
  el.categoryDonut.addEventListener("click", handleDonutClick);
  el.donutLegend.addEventListener("click", handleDonutClick);

  // 點擊排行榜列展開詳情（點擊外部連結按鈕時不觸發收合）
  el.rankingTbody.addEventListener("click", (e) => {
    if (e.target.closest("a")) return;
    const row = e.target.closest(".ranking-row");
    if (!row) return;
    const key = row.dataset.key;
    state.expandedKey = state.expandedKey === key ? null : key;
    renderTable(getFilteredBooks());
  });

  // 匯出與匯入彈窗
  el.btnExportCsv.addEventListener("click", exportCurrentCsv);
  el.btnDownloadTemplate.addEventListener("click", downloadTemplateCsv);

  const toggleModal = (open) => {
    el.importModal.classList.toggle("hidden", !open);
    if (!open) {
      el.importStatus.textContent = "";
    }
  };
  el.btnOpenImport.addEventListener("click", () => toggleModal(true));
  el.btnCloseModal.addEventListener("click", () => toggleModal(false));
  el.modalBackdrop.addEventListener("click", () => toggleModal(false));

  const readFile = (file) => {
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      state.pendingCsvText = String(reader.result || "");
      el.btnConfirmImport.disabled = !state.pendingCsvText.trim();
      el.importStatus.className = "import-status";
      el.importStatus.textContent = `已載入檔案：${file.name}（${file.size.toLocaleString()} bytes），請點擊「匯入並更新排行榜」。`;
    };
    reader.readAsText(file, "utf-8");
  };

  el.csvFileInput.addEventListener("change", (e) => readFile(e.target.files[0]));
  el.dropzone.addEventListener("dragover", (e) => {
    e.preventDefault();
    el.dropzone.classList.add("dragover");
  });
  el.dropzone.addEventListener("dragleave", () => el.dropzone.classList.remove("dragover"));
  el.dropzone.addEventListener("drop", (e) => {
    e.preventDefault();
    el.dropzone.classList.remove("dragover");
    readFile(e.dataTransfer.files[0]);
  });

  el.btnConfirmImport.addEventListener("click", handleConfirmImport);
}

/** 初始化應用程式 */
async function init() {
  bindEvents();
  try {
    const res = await fetch("./data/rankings.json", { cache: "no-store" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    state.rawData = await res.json();
    populateFilters();
    renderAll();
  } catch (err) {
    el.rankingTbody.innerHTML = `
      <tr>
        <td colspan="6" style="text-align:center; padding:32px; color:#b42318;">
          無法載入排行榜資料（${esc(err.message)}）。請先執行 <code>python cli.py serve</code> 啟動本機伺服器。
        </td>
      </tr>
    `;
  }
}

init();

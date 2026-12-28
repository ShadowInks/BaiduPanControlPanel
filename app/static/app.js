const $ = (id) => document.getElementById(id);
const THEMES = [
  { id: "sumo", name: "素墨", bg: "#f6f4f0", side: "#efece6", accent: "#1c1a17" },
  { id: "qingkong", name: "晴空", bg: "#f3f6fa", side: "#e8eef5", accent: "#1d6fd8" },
  { id: "yehang", name: "夜航", bg: "#0b1220", side: "#10192b", accent: "#8cbcff" },
  { id: "shatao", name: "砂陶", bg: "#f4ece3", side: "#eadfd2", accent: "#c45c26" },
  { id: "qingci", name: "青瓷", bg: "#eef4f1", side: "#e2ece7", accent: "#2f6f62" },
  { id: "shimo", name: "石墨橙", bg: "#16181d", side: "#1c1f26", accent: "#ff6a2b" },
  { id: "xinhao", name: "信号柠", bg: "#0d0e10", side: "#111214", accent: "#c8f031" },
  { id: "huining", name: "冷灰柠", bg: "#e9ecef", side: "#f4f5f7", accent: "#c8f031" },
  { id: "maofan", name: "猫饭浅", bg: "#f4f6f9", side: "#ffffff", accent: "#18a3ba" },
  { id: "maoye", name: "猫饭深", bg: "#141619", side: "#1d2025", accent: "#3ccae0" },
  { id: "taotu", name: "陶土", bg: "#F3F1EA", side: "#EFECE3", accent: "#D97757" },
  { id: "taoye", name: "陶土夜", bg: "#1D1C1A", side: "#262522", accent: "#E0886A" },
  { id: "wulan", name: "雾蓝", bg: "#EFF1F5", side: "#E7EAF0", accent: "#4D6FAE" },
  { id: "muzi", name: "暮紫", bg: "#F3F0F2", side: "#ECE7EB", accent: "#9A5F8E" },
  { id: "shibai", name: "石墨白", bg: "#F1F1EF", side: "#E9E9E6", accent: "#2B2B29" },
  { id: "shiye", name: "石墨夜", bg: "#171717", side: "#202020", accent: "#EDEDEB" },
  { id: "qianning", name: "浅柠", bg: "#1e2224", side: "#24282b", accent: "#9aab86" },
  { id: "bowu", name: "薄雾", bg: "#e6e8ea", side: "#eef0f2", accent: "#7d8790" },
  { id: "muhui", name: "暮灰", bg: "#26292d", side: "#2c3035", accent: "#a8b0b6" },
  { id: "qiantai", name: "浅苔", bg: "#eef1ec", side: "#e6ebe4", accent: "#8aa07e" },
  { id: "mulv", name: "暮绿", bg: "#26292d", side: "#2c3035", accent: "#c5ddb8" },
  { id: "mufen", name: "暮粉", bg: "#26292d", side: "#2c3035", accent: "#e8c0c8" },
  { id: "mulan", name: "暮蓝", bg: "#26292d", side: "#2c3035", accent: "#b8cce4" },
  { id: "muxing", name: "暮杏", bg: "#26292d", side: "#2c3035", accent: "#e6cba8" },
  { id: "muou", name: "暮藕", bg: "#26292d", side: "#2c3035", accent: "#d4c4e0" },
  { id: "muqing", name: "暮青", bg: "#26292d", side: "#2c3035", accent: "#b7d8d2" },
  { id: "songyan", name: "松烟", bg: "#1c201e", side: "#232826", accent: "#8ea089" },
  { id: "mucha", name: "暮茶", bg: "#26292d", side: "#2c3035", accent: "#cbb89a" },
  { id: "zhihui", name: "纸灰", bg: "#eceae6", side: "#e4e1db", accent: "#8d877c" },
  { id: "yanlan", name: "烟蓝", bg: "#1d2126", side: "#24292f", accent: "#93a6b8" },
];
const THEME_IDS = THEMES.map((item) => item.id);

function cssVar(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

function applyTheme(theme) {
  const next = THEME_IDS.includes(theme) ? theme : "qianning";
  document.documentElement.setAttribute("data-theme", next);
  try { localStorage.setItem("pan.theme", next); } catch (err) {}
  const picker = $("themePicker");
  if (picker) {
    picker.querySelectorAll(".theme-pick").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.theme === next);
      btn.setAttribute("aria-selected", btn.dataset.theme === next ? "true" : "false");
    });
  }
  return next;
}

function renderThemePicker() {
  const picker = $("themePicker");
  if (!picker || picker.childElementCount) return;
  picker.innerHTML = THEMES.map((item) => `
    <button type="button" class="theme-pick" role="option" data-theme="${item.id}" aria-selected="false">
      <span class="theme-swatch" aria-hidden="true" style="background:${item.bg}">
        <i style="background:${item.side}"></i>
        <b style="background:${item.accent}"></b>
      </span>
      <span>${item.name}</span>
    </button>
  `).join("");
  picker.querySelectorAll(".theme-pick").forEach((btn) => {
    btn.onclick = () => setTheme(btn.dataset.theme);
  });
}

async function setTheme(theme) {
  const next = applyTheme(theme);
  state.settings.theme = next;
  try {
    const data = await api("/api/settings", {
      method: "POST",
      body: JSON.stringify({ theme: next }),
    });
    applySettings(data.settings || {});
  } catch (err) {
    toast(err.message);
  }
}

const state = {
  view: "files",
  path: "/",
  filePath: "/",
  fileOffset: 0,
  fileItems: [],
  fileHasMore: false,
  fileSelected: new Set(),
  searchOffset: 0,
  searchItems: [],
  searchHasMore: false,
  photoGroup: "date",
  photoSize: "small",
  photoOffset: 0,
  photoItems: [],
  photoHasMore: false,
  previewList: [],
  previewIndex: 0,
  previewExtraKey: "",
  previewExtraItems: [],
  previewExtraHasMore: false,
  previewRevealPath: "",
  previewRevealJob: null,
  deferredThumbItems: [],
  recycleSelected: new Set(),
  settings: {
    page_size: 100,
    list_preview_enabled: false,
    click_preview_enabled: true,
    list_mode: "list",
    browse_mode: "tree",
    theme: "qianning",
  },
  pollTimer: null,
  scanTimer: null,
  selected: new Set(),
  treeReady: false,
  locatePath: "",
  fileSort: "name",
  fileOrder: "asc",
  fileLoadToken: 0,
  thumbToken: 0,
  prefetch: {
    files: null,
    search: null,
    photos: null,
  },
};

const titles = {
  files: ["文件", "按目录浏览网盘。可切换分层或树状视图，并选择列表、缩略或大图。"],
  search: ["搜索", "在本地索引里按名称、路径、类型、大小和时间查找。"],
  photos: ["图片墙", "按拍摄时间或目录分组浏览图片。"],
  recycle: ["回收站", "查看并恢复误删文件。"],
  logs: ["操作日志", "回看登录、浏览、搜索和文件操作等用户操作。"],
  sysLogs: ["系统日志", "回看自动增量更新的开始、完成、文件变更和失败原因。"],
  apiLogs: ["接口日志", "单独查看本站接口和百度接口的请求、回包与耗时。"],
  overview: ["总览", "对照网盘配额和已索引文件，先看一级目录谁最占空间。"],
  tree: ["目录占用", "按文件夹下钻，找出真正吃容量的路径。"],
  types: ["类型分布", "按官方分类、扩展名、体积和时间看占用结构。"],
  large: ["大文件", "优先处理单个大文件，通常比清理碎文件更有效。"],
  dups: ["重复文件", "按云端哈希和大小聚合。确证重复可优先清理副本。"],
  clean: ["清理建议", "给出候选清单，删除前请人工确认。"],
  settings: ["设置", "预览、分页、增量更新、公网访问密码和接入授权。"],
};

function toast(msg) {
  const el = $("toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  setTimeout(() => el.classList.add("hidden"), 2600);
}

const clientLogQueue = [];
let clientLogTimer = 0;

function clientLog(event, detail = {}) {
  clientLogQueue.push({
    event,
    ts: Date.now(),
    view: state.view,
    path: state.filePath || state.path || "/",
    ...detail,
  });
  if (clientLogQueue.length >= 20) flushClientLog();
  else if (!clientLogTimer) clientLogTimer = setTimeout(flushClientLog, 800);
}

function flushClientLog() {
  clientLogTimer = 0;
  if (!clientLogQueue.length) return;
  const events = clientLogQueue.splice(0, 50);
  const body = JSON.stringify({ events });
  if (navigator.sendBeacon) {
    const blob = new Blob([body], { type: "application/json" });
    if (navigator.sendBeacon("/api/client-log", blob)) return;
  }
  fetch("/api/client-log", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body,
    keepalive: true,
  }).catch(() => {});
}

window.addEventListener("pagehide", () => {
  flushClientLog();
  saveBrowseSession();
});
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "hidden") saveBrowseSession();
});
window.addEventListener("error", (ev) => {
  clientLog("js_error", { message: ev.message, source: ev.filename, line: ev.lineno, col: ev.colno });
});
window.addEventListener("unhandledrejection", (ev) => {
  clientLog("js_rejection", { message: String(ev.reason || "") });
});
document.addEventListener("click", (ev) => {
  const btn = ev.target.closest("button, a.btn, .nav-btn");
  if (!btn) return;
  clientLog("click", {
    id: btn.id || "",
    text: (btn.textContent || "").trim().slice(0, 40),
    viewTarget: btn.dataset.view || "",
  });
}, true);

async function api(path, options) {
  const started = performance.now();
  const method = (options && options.method) || "GET";
  let status = 0;
  try {
    const res = await fetch(path, {
      headers: { "Content-Type": "application/json" },
      ...options,
    });
    status = res.status;
    const text = await res.text();
    let data = {};
    try { data = text ? JSON.parse(text) : {}; } catch { data = { detail: text }; }
    const duration_ms = Math.round((performance.now() - started) * 100) / 100;
    if (!path.startsWith("/api/client-log") && !path.startsWith("/api/scan/status") && !path.startsWith("/api/status") && !path.startsWith("/api/sync/status")) {
      clientLog("api", {
        path,
        method,
        status,
        duration_ms,
        ok: res.ok,
        request_id: res.headers.get("x-request-id") || "",
        detail: data.detail || data.message || "",
      });
    }
    if (res.status === 401) {
      location.replace("/");
      throw new Error(data.detail || "需要访问密码");
    }
    if (!res.ok) throw new Error(data.detail || data.message || "请求失败");
    return data;
  } catch (err) {
    if (!status) {
      clientLog("api_error", {
        path,
        method,
        duration_ms: Math.round((performance.now() - started) * 100) / 100,
        error: err.message || String(err),
      });
    }
    throw err;
  }
}

function fmtBytes(n) {
  n = Number(n || 0);
  const units = ["B", "KB", "MB", "GB", "TB", "PB"];
  let i = 0;
  while (n >= 1024 && i < units.length - 1) { n /= 1024; i += 1; }
  return `${n.toFixed(n >= 10 || i === 0 ? 0 : 1)} ${units[i]}`;
}

function fmtTime(ts) {
  if (!ts) return "-";
  return new Date(ts * 1000).toLocaleString("zh-CN", { hour12: false });
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (ch) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[ch]));
}

function parentPath(path) {
  if (!path || path === "/") return "/";
  const trimmed = path.replace(/\/$/, "");
  const idx = trimmed.lastIndexOf("/");
  return idx <= 0 ? "/" : trimmed.slice(0, idx);
}

function ancestorPaths(path) {
  if (!path || path === "/") return ["/"];
  const parts = path.split("/").filter(Boolean);
  const out = ["/"];
  let acc = "";
  parts.forEach((part) => {
    acc += `/${part}`;
    out.push(acc);
  });
  return out;
}

function showView(view) {
  if (state.view !== view) clientLog("view", { from: state.view, to: view });
  state.view = view;
  document.querySelectorAll(".view").forEach((el) => el.classList.add("hidden"));
  const section = $(`view-${view}`);
  if (section) section.classList.remove("hidden");
  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.view === view);
  });
  const [title, desc] = titles[view] || titles.files;
  $("pageTitle").textContent = title;
  $("pageDesc").textContent = desc;
}

function renderBars(el, items, labelKey = "name") {
  const max = Math.max(...items.map((x) => Number(x.size || 0)), 1);
  el.innerHTML = items.map((item) => {
    const label = item[labelKey] || item.ext || item.name;
    const pct = Math.max(2, (Number(item.size || 0) / max) * 100);
    return `<div class="bar"><span>${escapeHtml(label)}</span><i style="width:${pct}%"></i><b>${fmtBytes(item.size)}</b></div>`;
  }).join("") || `<p class="muted">暂无数据，请先扫描。</p>`;
}

function squarify(items, x, y, w, h) {
  const total = items.reduce((s, i) => s + Math.max(i.size, 0), 0) || 1;
  const nodes = items.map((i) => ({ ...i, area: (Math.max(i.size, 0) / total) * w * h }));
  const rects = [];
  let cx = x, cy = y, cw = w, ch = h;
  let row = [];
  const worst = (r, len) => {
    const sum = r.reduce((s, n) => s + n.area, 0);
    const max = Math.max(...r.map((n) => n.area));
    const min = Math.min(...r.map((n) => n.area));
    return Math.max((len * len * max) / (sum * sum), (sum * sum) / (len * len * min));
  };
  const layoutRow = () => {
    const vertical = cw >= ch;
    const sum = row.reduce((s, n) => s + n.area, 0);
    if (vertical) {
      const rw = sum / ch;
      let oy = cy;
      row.forEach((n) => {
        const rh = n.area / rw;
        rects.push({ ...n, x: cx, y: oy, w: rw, h: rh });
        oy += rh;
      });
      cx += rw; cw -= rw;
    } else {
      const rh = sum / cw;
      let ox = cx;
      row.forEach((n) => {
        const rw = n.area / rh;
        rects.push({ ...n, x: ox, y: cy, w: rw, h: rh });
        ox += rw;
      });
      cy += rh; ch -= rh;
    }
    row = [];
  };
  nodes.sort((a, b) => b.area - a.area);
  nodes.forEach((n) => {
    const len = Math.min(cw, ch);
    if (!row.length || worst(row.concat(n), len) <= worst(row, len)) row.push(n);
    else { layoutRow(); row.push(n); }
  });
  if (row.length) layoutRow();
  return rects;
}

function drawTreemap(canvas, items, onClick) {
  const ctx = canvas.getContext("2d");
  const dpr = window.devicePixelRatio || 1;
  const cssW = canvas.clientWidth || canvas.width;
  const cssH = canvas.clientHeight || canvas.height;
  canvas.width = cssW * dpr;
  canvas.height = cssH * dpr;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, cssW, cssH);
  const data = (items || []).filter((i) => i.size > 0).slice(0, 30);
  if (!data.length) {
    ctx.fillStyle = cssVar("--muted") || "#9aa3a8";
    ctx.fillText("暂无占用数据", 16, 28);
    canvas.onclick = null;
    return;
  }
  const rects = squarify(data, 0, 0, cssW, cssH);
  const colors = [1, 2, 3, 4, 5, 6].map((n) => cssVar(`--chart-${n}`)).filter(Boolean);
  rects.forEach((r, idx) => {
    ctx.fillStyle = colors[idx % colors.length] || "#4d6b58";
    ctx.fillRect(r.x + 1, r.y + 1, Math.max(0, r.w - 2), Math.max(0, r.h - 2));
    if (r.w > 70 && r.h > 28) {
      ctx.fillStyle = cssVar("--chart-label") || "#f4f1ea";
      ctx.font = "12px sans-serif";
      ctx.fillText(r.name, r.x + 8, r.y + 18);
      ctx.fillStyle = cssVar("--chart-sub") || "#d5cbb6";
      ctx.fillText(fmtBytes(r.size), r.x + 8, r.y + 34);
    }
  });
  canvas.onclick = (ev) => {
    const rect = canvas.getBoundingClientRect();
    const x = ev.clientX - rect.left;
    const y = ev.clientY - rect.top;
    const hit = rects.find((r) => x >= r.x && x <= r.x + r.w && y >= r.y && y <= r.y + r.h);
    if (hit && onClick) onClick(hit);
  };
}

function table(el, columns, rows, selectable = false) {
  const head = `<tr>${selectable ? "<th></th>" : ""}${columns.map((c) => `<th>${c.title}</th>`).join("")}</tr>`;
  const body = rows.map((row) => {
    const check = selectable ? `<td><input type="checkbox" data-path="${escapeHtml(row.path)}" ${state.selected.has(row.path) ? "checked" : ""}></td>` : "";
    return `<tr>${check}${columns.map((c) => `<td>${c.render ? c.render(row) : (row[c.key] ?? "")}</td>`).join("")}</tr>`;
  }).join("");
  el.innerHTML = head + (body || `<tr><td colspan="${columns.length + 1}" class="muted">暂无数据</td></tr>`);
  if (selectable) {
    el.querySelectorAll("input[type=checkbox]").forEach((box) => {
      box.onchange = () => {
        if (box.checked) state.selected.add(box.dataset.path);
        else state.selected.delete(box.dataset.path);
      };
    });
  }
}

async function refreshStatus() {
  const data = await api("/api/status");
  const auth = data.auth || {};
  $("sideUser").textContent = auth.demo ? "演示模式" : (auth.user?.baidu_name || (auth.authorized ? "已授权" : "未授权"));
  const q = data.quota || {};
  $("sideQuota").textContent = q.total ? `${fmtBytes(q.used)} / ${fmtBytes(q.total)}` : "";
  if (auth.app_key && $("appKey")) $("appKey").value = auth.app_key;
  if (auth.redirect_uri && $("redirectUri")) $("redirectUri").value = auth.redirect_uri;
  renderScan(data.scan || {});
  return data;
}

function renderScan(scan) {
  const banner = $("scanBanner");
  const live = $("scanLive");
  const feed = $("scanFeed");
  const rateEl = $("scanRate");
  const recent = scan?.recent || [];
  const showLive = Boolean(scan && (scan.running || scan.state === "running" || scan.state === "paused" || recent.length));
  if (showLive) {
    live.classList.remove("hidden");
    const qps = Number(scan.rate?.last_qps || 0).toFixed(1);
    const hits = scan.rate?.rate_hits || 0;
    rateEl.textContent = `策略 ${scan.strategy || "-"} ｜ 近 5 秒 ${qps} 次/秒 ｜ 频控 ${hits} 次 ｜ 窗口 ${recent.length}/100`;
    const stick = feed.scrollHeight - feed.scrollTop - feed.clientHeight < 36;
    feed.innerHTML = recent.map((item) => `
      <div class="feed-row">
        <span>${item.isdir ? "目录" : "文件"}</span>
        <span title="${escapeHtml(item.path)}">${escapeHtml(item.path)}</span>
        <b>${item.isdir ? "-" : fmtBytes(item.size)}</b>
      </div>
    `).join("") || `<div class="muted">等待扫描结果…</div>`;
    if (stick) feed.scrollTop = feed.scrollHeight;
  } else {
    live.classList.add("hidden");
  }
  if (!scan || (!scan.running && scan.state !== "running" && scan.state !== "paused" && scan.state !== "error")) {
    if (scan?.state === "done") {
      banner.classList.remove("hidden");
      banner.textContent = `扫描完成：已索引 ${scan.indexed_files || 0} 项，合计 ${fmtBytes(scan.indexed_bytes)}。策略 ${scan.strategy || "-"}`;
    } else {
      banner.classList.add("hidden");
    }
    return;
  }
  banner.classList.remove("hidden");
  banner.textContent = `${scan.message || scan.state} ｜ 当前 ${scan.current || "-"} ｜ 已索引 ${scan.indexed_files || 0} 项 / ${fmtBytes(scan.indexed_bytes)}`;
}

async function loadOverview() {
  const data = await api("/api/overview");
  const q = data.quota || {};
  $("statCards").innerHTML = [
    ["网盘已用", fmtBytes(q.used)],
    ["网盘总容量", fmtBytes(q.total)],
    ["已索引文件", `${data.file_count} 个 / ${fmtBytes(data.indexed_bytes)}`],
    ["配额与索引差额", fmtBytes(data.gap_bytes)],
  ].map(([k, v]) => `<div class="stat"><span class="muted">${k}</span><b>${v}</b></div>`).join("");
  const dirs = (data.top_dirs || []).filter((x) => x.isdir);
  drawTreemap($("treemap"), dirs, (hit) => { state.path = hit.path; showView("tree"); loadTree(); });
  $("topDirs").innerHTML = dirs.slice(0, 12).map((d) => (
    `<div class="file-row"><a href="#" data-path="${escapeHtml(d.path)}">${escapeHtml(d.name)}</a><b>${fmtBytes(d.size)}</b></div>`
  )).join("");
  $("topDirs").querySelectorAll("a").forEach((a) => {
    a.onclick = (e) => { e.preventDefault(); state.path = a.dataset.path; showView("tree"); loadTree(); };
  });
}

async function loadTree() {
  const path = state.path || "/";
  const parts = path === "/" ? ["/"] : ["/", ...path.split("/").filter(Boolean)];
  let acc = "";
  $("crumb").innerHTML = parts.map((p, idx) => {
    acc = idx === 0 ? "/" : `${acc === "/" ? "" : acc}/${p}`.replace("//", "/");
    const current = idx === 0 ? "/" : acc;
    return `<button data-path="${escapeHtml(current)}">${idx === 0 ? "根目录" : escapeHtml(p)}</button>`;
  }).join("");
  $("crumb").querySelectorAll("button").forEach((btn) => {
    btn.onclick = () => { state.path = btn.dataset.path; loadTree(); };
  });
  if ($("btnTreeUp")) $("btnTreeUp").disabled = path === "/";
  $("treeHint").textContent = `正在加载 ${path} …`;
  $("treeTable").innerHTML = `<tr><td class="muted">正在加载目录内容…</td></tr>`;
  const data = await api(`/api/tree?path=${encodeURIComponent(path)}&limit=400`);
  const items = data.items || [];
  $("treeHint").textContent = data.truncated
    ? `该目录共 ${data.file_total} 个文件，当前按大小显示前 ${data.file_shown} 个。`
    : `该目录 ${items.filter((x) => x.isdir).length} 个子目录，${data.file_total || 0} 个文件。`;
  drawTreemap($("treemapTree"), items.filter((x) => x.isdir), (hit) => { state.path = hit.path; loadTree(); });
  table($("treeTable"), [
    { title: "名称", render: (r) => r.isdir ? `<a href="#" data-path="${escapeHtml(r.path)}">${escapeHtml(r.name)}</a>` : escapeHtml(r.name) },
    { title: "大小", render: (r) => fmtBytes(r.size) },
    { title: "文件数", render: (r) => r.file_count ?? "-" },
    { title: "修改时间", render: (r) => fmtTime(r.mtime) },
    { title: "路径", render: (r) => escapeHtml(r.path) },
  ], items);
  $("treeTable").querySelectorAll("a").forEach((a) => {
    a.onclick = (e) => { e.preventDefault(); state.path = a.dataset.path; loadTree(); };
  });
}

async function loadTypes() {
  $("catBars").innerHTML = `<p class="muted">正在统计类型分布…</p>`;
  $("extBars").innerHTML = "";
  $("sizeBars").innerHTML = "";
  $("ageBars").innerHTML = "";
  const data = await api("/api/types");
  renderBars($("catBars"), data.categories || []);
  renderBars($("extBars"), (data.extensions || []).map((x) => ({ ...x, name: x.ext })));
  renderBars($("sizeBars"), data.sizes || []);
  renderBars($("ageBars"), data.ages || []);
}

async function loadLarge() {
  const minGb = Number($("minGb").value || 1);
  const data = await api(`/api/large?min_gb=${minGb}`);
  $("largeSummary").textContent = `共 ${data.total} 个文件，合计 ${fmtBytes(data.bytes)}`;
  table($("largeTable"), [
    { title: "文件", key: "name" },
    { title: "大小", render: (r) => fmtBytes(r.size) },
    { title: "类型", key: "ext" },
    { title: "修改时间", render: (r) => fmtTime(r.mtime) },
    { title: "路径", key: "path" },
  ], data.items || [], true);
}

function dirOf(path) {
  if (!path || path === "/") return "/";
  const idx = path.lastIndexOf("/");
  return idx <= 0 ? "/" : path.slice(0, idx);
}

function bindDupChecks(root) {
  root.querySelectorAll("input[type=checkbox]").forEach((box) => {
    box.onchange = () => {
      if (box.checked) state.selected.add(box.dataset.path);
      else state.selected.delete(box.dataset.path);
    };
  });
}

function renderDupGroups(groups, maybeByName = false) {
  return (groups || []).map((g, idx) => {
    const files = g.files || [];
    const keep = files[0] || {};
    const names = [...new Set(files.map((f) => f.name).filter(Boolean))];
    const title = maybeByName ? (g.name || names[0] || "未命名") : (names.length === 1 ? names[0] : `${names[0] || "未命名"} 等 ${names.length} 个文件名`);
    const rows = files.map((f, i) => {
      const role = i === 0 ? "keep" : "copy";
      const relation = i === 0
        ? "建议保留这一份，默认选最新修改的文件"
        : `与保留文件重复：${keep.path}`;
      return `<tr class="${role === "copy" ? "dup-copy" : ""}">
        <td>${i === 0 ? "" : `<input type="checkbox" data-path="${escapeHtml(f.path)}">`}</td>
        <td><span class="badge ${role}">${i === 0 ? "保留" : "副本"}</span></td>
        <td>
          <div class="dup-path"><b>${escapeHtml(f.name || "")}</b></div>
          <div class="dup-dir">目录：${escapeHtml(dirOf(f.path))}</div>
          <div class="dup-path">${escapeHtml(f.path)}</div>
          <div class="dup-dir">${escapeHtml(relation)}</div>
        </td>
        <td>${fmtBytes(f.size)}</td>
        <td>${fmtTime(f.mtime)}</td>
      </tr>`;
    }).join("");
    return `<article class="card dup-card">
      <div class="row">
        <b>第 ${idx + 1} 组 · ${escapeHtml(title)}</b>
        <span class="badge ${g.confirmed ? "keep" : "maybe"}">${maybeByName ? "同名同大小" : (g.confirmed ? "确证重复" : "疑似重复")}</span>
        <span class="muted">${g.count} 份 · 单份 ${fmtBytes(g.size)} · 去掉副本可释放 ${fmtBytes(g.waste)}</span>
        <button data-group="${idx}" class="btnSelectCopies">勾选本组副本</button>
      </div>
      <div class="dup-keep">建议保留：<b>${escapeHtml(keep.name || "")}</b><div class="dup-path">${escapeHtml(keep.path || "")}</div></div>
      <table>
        <tr><th></th><th>角色</th><th>文件对照</th><th>大小</th><th>修改时间</th></tr>
        ${rows}
      </table>
    </article>`;
  }).join("") || `<p class="muted">没有发现重复组。</p>`;
}

async function loadDups() {
  $("dupSummary").textContent = "正在分析重复文件…";
  $("dupList").innerHTML = "";
  $("dupNameList").innerHTML = "";
  const data = await api("/api/duplicates");
  $("dupSummary").textContent = `确证重复可释放 ${fmtBytes(data.confirmed_waste)}，疑似重复 ${fmtBytes(data.suspected_waste)}。当前展示可释放空间最大的 ${(data.groups || []).length} 组。`;
  $("dupList").innerHTML = renderDupGroups(data.groups || []);
  $("dupNameList").innerHTML = renderDupGroups(data.name_size_suspects || [], true);
  bindDupChecks($("dupList"));
  bindDupChecks($("dupNameList"));
  document.querySelectorAll(".btnSelectCopies").forEach((btn) => {
    btn.onclick = () => {
      const card = btn.closest(".dup-card");
      card.querySelectorAll("input[type=checkbox]").forEach((box) => {
        box.checked = true;
        state.selected.add(box.dataset.path);
      });
    };
  });
}

function renderCleanList(el, pack) {
  const items = pack.items || [];
  el.innerHTML = items.slice(0, 20).map((f) => (
    `<div class="file-row"><label><input type="checkbox" data-path="${escapeHtml(f.path)}"> ${escapeHtml(f.path || f.name)}</label><b>${fmtBytes(f.size)}</b></div>`
  )).join("") || `<p class="muted">无</p>`;
  el.querySelectorAll("input[type=checkbox]").forEach((box) => {
    box.onchange = () => {
      if (box.checked) state.selected.add(box.dataset.path);
      else state.selected.delete(box.dataset.path);
    };
  });
}

async function loadClean() {
  const data = await api("/api/suggestions");
  $("cleanStats").innerHTML = [
    ["建议优先释放", fmtBytes(data.reclaim_estimate)],
    ["确证重复", fmtBytes(data.duplicates.confirmed_waste)],
    ["临时文件", fmtBytes(data.temps.bytes)],
    ["超大文件候选", `${data.large_files.total} 个`],
  ].map(([k, v]) => `<div class="stat"><span class="muted">${k}</span><b>${v}</b></div>`).join("");
  $("cleanNotes").innerHTML = (data.notes || []).join("<br>");
  renderCleanList($("cleanTemps"), data.temps);
  renderCleanList($("cleanInstallers"), data.installers);
  renderCleanList($("cleanArchives"), data.archives);
  renderCleanList($("cleanVideos"), data.old_videos);
  renderCleanList($("cleanEmpty"), data.empty_dirs);
}

async function loadCurrent() {
  try {
    if (state.view === "overview") await loadOverview();
    if (state.view === "tree") await loadTree();
    if (state.view === "types") await loadTypes();
    if (state.view === "large") await loadLarge();
    if (state.view === "dups") await loadDups();
    if (state.view === "clean") await loadClean();
    if (state.view === "files") await loadFiles(true);
    if (state.view === "settings") await loadSettings();
    if (state.view === "photos") await loadPhotos(true);
    if (state.view === "recycle") await loadRecycle();
    if (state.view === "logs") await loadLogs();
    if (state.view === "sysLogs") await loadSysLogs();
    if (state.view === "apiLogs") await loadApiLogs();
  } catch (err) {
    toast(err.message);
  }
}

async function deleteSelected() {
  const paths = [...state.selected];
  if (!paths.length) return toast("请先勾选要删除的项目");
  const typed = prompt(`将删除 ${paths.length} 项，文件会进入网盘回收站。请输入 DELETE 确认`);
  if (typed !== "DELETE") return;
  await api("/api/delete", { method: "POST", body: JSON.stringify({ paths, confirm: "DELETE" }) });
  state.selected.clear();
  toast("已提交删除");
  loadCurrent();
  refreshStatus();
}

function startScanPoll() {
  clearInterval(state.scanTimer);
  state.scanTimer = setInterval(async () => {
    const scan = await api("/api/scan/status");
    renderScan(scan);
    if (!scan.running && scan.state === "done") {
      clearInterval(state.scanTimer);
      toast("扫描完成");
      if (state.view === "settings") showView("overview");
      loadCurrent();
      refreshStatus();
    }
    if (!scan.running && scan.state === "error") {
      clearInterval(state.scanTimer);
      toast(scan.message || "扫描失败");
    }
  }, 500);
}

document.querySelectorAll(".nav-btn").forEach((btn) => {
  btn.onclick = () => { showView(btn.dataset.view); saveBrowseSession(); loadCurrent(); };
});
window.addEventListener("scroll", scheduleBrowseSessionSave, { passive: true });
if ($("fileTree")) $("fileTree").addEventListener("scroll", scheduleBrowseSessionSave, { passive: true });

$("btnSaveCfg").onclick = async () => {
  try {
    await api("/api/config", {
      method: "POST",
      body: JSON.stringify({
        app_key: $("appKey").value,
        app_secret: $("appSecret").value,
        redirect_uri: $("redirectUri").value,
      }),
    });
    if ($("setPassword").value) {
      await api("/api/password", { method: "POST", body: JSON.stringify({ password: $("setPassword").value }) });
      $("setPassword").value = "";
    }
    toast("应用配置已保存");
  } catch (err) { toast(err.message); }
};
$("btnClearPassword").onclick = async () => {
  if (!confirm("清除访问密码会同时清除 AppKey、SecretKey 和登录授权，确定继续？")) return;
  try {
    await api("/api/password/clear", { method: "POST", body: "{}" });
    location.replace("/");
  } catch (err) { toast(err.message); }
};

$("btnUseSiteRedirect").onclick = () => {
  $("redirectUri").value = `${window.location.origin}/`;
  toast("已填入当前站点地址，请确认开放平台应用已登记该回调");
};

$("btnDemo").onclick = async () => {
  try {
    await api("/api/demo", { method: "POST", body: "{}" });
    toast("已加载演示数据");
    await refreshStatus();
    showView("overview");
    loadOverview();
  } catch (err) { toast(err.message); }
};

$("btnDevice").onclick = async () => {
  try {
    const data = await api("/api/auth/device/start", { method: "POST", body: "{}" });
    $("deviceBox").classList.remove("hidden");
    $("qrImg").src = data.qrcode_url;
    $("userCode").textContent = data.user_code;
    $("verifyLink").href = data.verification_url;
    $("deviceHint").textContent = "等待扫码确认…";
    clearInterval(state.pollTimer);
    state.pollTimer = setInterval(async () => {
      try {
        const poll = await api("/api/auth/device/poll", { method: "POST", body: "{}" });
        if (poll.ok) {
          clearInterval(state.pollTimer);
          $("deviceHint").textContent = "授权成功";
          toast("授权成功");
          await refreshStatus();
          showView("files");
          loadFiles(true);
        }
      } catch (err) {
        $("deviceHint").textContent = err.message;
      }
    }, Math.max(5, data.interval || 5) * 1000);
  } catch (err) { toast(err.message); }
};

$("btnLinks").onclick = async () => {
  try {
    const links = await api("/api/auth/links");
    $("linkBox").classList.remove("hidden");
    const redirect = ($("redirectUri").value || "oob").trim();
    const autoBack = redirect && redirect !== "oob";
    $("linkBox").innerHTML = `
      <div>简化模式：<a href="${links.implicit_oob}" target="_blank" rel="noreferrer">${links.implicit_oob}</a></div>
      <div>目录授权（请选择全盘授权）：<a href="${links.directory}" target="_blank" rel="noreferrer">${links.directory}</a></div>
      <div>控制台：<a href="${links.console}" target="_blank" rel="noreferrer">${links.console}</a></div>
      <p class="muted">${autoBack ? "当前回调不是 oob。授权完成后如果回到本站，会自动保存登录结果。" : "当前回调是 oob。授权成功后需要把页面上的 token 或授权码粘贴到下方手动区域。设备码扫码不需要这一步。"}</p>
    `;
  } catch (err) { toast(err.message); }
};

$("btnSaveToken").onclick = async () => {
  try {
    await api("/api/auth/token", { method: "POST", body: JSON.stringify({ raw: $("tokenRaw").value }) });
    toast("Token 已保存");
    refreshStatus();
  } catch (err) { toast(err.message); }
};

$("btnSaveCode").onclick = async () => {
  try {
    await api("/api/auth/code", {
      method: "POST",
      body: JSON.stringify({ raw: $("codeRaw").value, redirect_uri: $("redirectUri").value, mode: "directory" }),
    });
    toast("授权成功");
    refreshStatus();
  } catch (err) { toast(err.message); }
};

$("btnLogout").onclick = async () => {
  await api("/api/auth/logout", { method: "POST", body: "{}" });
  toast("已退出");
  refreshStatus();
  showView("settings");
  $("authSection").scrollIntoView({ behavior: "smooth", block: "start" });
};

$("btnScan").onclick = async () => {
  try {
    await api("/api/scan/start", { method: "POST", body: JSON.stringify({ root: "/", resume: false }) });
    toast("开始扫描");
    startScanPoll();
  } catch (err) { toast(err.message); }
};

$("btnPause").onclick = async () => {
  try {
    await api("/api/scan/pause", { method: "POST", body: "{}" });
    toast("已暂停");
  } catch (err) { toast(err.message); }
};

$("btnResume").onclick = async () => {
  try {
    await api("/api/scan/resume", { method: "POST", body: "{}" });
    toast("继续扫描");
    startScanPoll();
  } catch (err) { toast(err.message); }
};

$("btnLarge").onclick = loadLarge;
$("btnDeleteLarge").onclick = deleteSelected;
$("btnDeleteDups").onclick = deleteSelected;
$("searchBox").addEventListener("keydown", async (ev) => {
  if (ev.key !== "Enter") return;
  $("advQ").value = $("searchBox").value.trim();
  showView("search");
  await runSearch(true);
});

async function consumeOAuthCallback() {
  const href = window.location.href;
  const params = new URLSearchParams(window.location.search);
  try {
    if (href.includes("access_token=")) {
      await api("/api/auth/token", { method: "POST", body: JSON.stringify({ raw: href }) });
      history.replaceState({}, "", "/");
      toast("授权成功");
      return true;
    }
    if (params.get("code")) {
      await api("/api/auth/code", {
        method: "POST",
        body: JSON.stringify({
          raw: href,
          redirect_uri: ($("redirectUri") && $("redirectUri").value) || `${window.location.origin}/`,
          mode: "directory",
        }),
      });
      history.replaceState({}, "", "/");
      toast("授权成功");
      return true;
    }
  } catch (err) {
    toast(err.message);
  }
  return false;
}

function restorePhotoSize() {
  const saved = localStorage.getItem("pan.photoSize");
  state.photoSize = ["small", "medium", "large"].includes(saved) ? saved : "small";
}

function restorePhotoGroup() {
  const saved = localStorage.getItem("pan.photoGroup");
  state.photoGroup = saved === "dir" ? "dir" : "date";
}

function restoreBrowsePrefs() {
  try {
    const saved = JSON.parse(localStorage.getItem("pan.browsePrefs") || "null");
    if (!saved || typeof saved !== "object") return;
    if (["list", "thumb", "large"].includes(saved.list_mode)) state.settings.list_mode = saved.list_mode;
    if (["folder", "tree"].includes(saved.browse_mode)) state.settings.browse_mode = saved.browse_mode;
    if (Number(saved.page_size) >= 20) state.settings.page_size = Number(saved.page_size);
  } catch (err) {}
}

function rememberBrowsePrefs() {
  try {
    localStorage.setItem("pan.browsePrefs", JSON.stringify({
      list_mode: state.settings.list_mode,
      browse_mode: state.settings.browse_mode,
      page_size: state.settings.page_size,
    }));
    localStorage.setItem("pan.photoSize", state.photoSize || "small");
    localStorage.setItem("pan.photoGroup", state.photoGroup || "date");
  } catch (err) {}
}

async function persistBrowseSettings() {
  rememberBrowsePrefs();
  try {
    const data = await api("/api/settings", {
      method: "POST",
      body: JSON.stringify({
        list_mode: state.settings.list_mode,
        browse_mode: state.settings.browse_mode,
        page_size: state.settings.page_size,
        photo_group: state.photoGroup,
        photo_size: state.photoSize,
      }),
    });
    applySettings(data.settings || {});
  } catch (err) {
    toast(err.message);
  }
}

function syncPhotoSizeButtons() {
  const map = {
    btnPhotoSizeSmall: "small",
    btnPhotoSizeMedium: "medium",
    btnPhotoSizeLarge: "large",
  };
  Object.entries(map).forEach(([id, size]) => {
    if ($(id)) $(id).classList.toggle("active", state.photoSize === size);
  });
}

function syncPhotoGroupButtons() {
  if ($("btnPhotoDate")) $("btnPhotoDate").classList.toggle("active", state.photoGroup !== "dir");
  if ($("btnPhotoDir")) $("btnPhotoDir").classList.toggle("active", state.photoGroup === "dir");
}

function applyPhotoSize(size) {
  state.photoSize = size;
  localStorage.setItem("pan.photoSize", size);
  syncPhotoSizeButtons();
  persistBrowseSettings();
  $("photoPane").querySelectorAll(".gallery").forEach((el) => {
    el.className = photoGalleryClass();
  });
  if (state.view !== "photos") return;
  resetThumbLoads();
  fillThumbs(state.photoItems);
  const pref = state.prefetch.photos;
  if (pref && pref.data) prefetchThumbs(pref.data.items || []);
}

function restoreFileSort() {
  try {
    const saved = JSON.parse(localStorage.getItem("pan.fileSort") || "null");
    if (saved && ["name", "category", "size", "ctime", "mtime"].includes(saved.key)) {
      state.fileSort = saved.key;
      state.fileOrder = saved.order === "desc" ? "desc" : "asc";
    }
  } catch (err) {
    state.fileSort = "name";
    state.fileOrder = "asc";
  }
}

const BROWSE_SESSION_KEY = "pan.browseSession";
const BROWSE_RESTORE_LIMIT = 2000;
let browseSessionReady = false;
let browseSessionTimer = 0;

function normalizeBrowsePath(path) {
  const text = String(path || "/").trim() || "/";
  if (!text.startsWith("/")) return "/";
  return text.replace(/\/{2,}/g, "/") || "/";
}

function browseSessionPayload() {
  const tree = $("fileTree");
  return {
    view: state.view,
    filePath: normalizeBrowsePath(state.filePath),
    fileLoaded: state.fileItems.length || 0,
    photoLoaded: state.photoItems.length || 0,
    scrollX: window.scrollX || 0,
    scrollY: window.scrollY || 0,
    treeScrollTop: tree ? tree.scrollTop : 0,
  };
}

function saveBrowseSession() {
  if (!browseSessionReady) return;
  if (state.view !== "files" && state.view !== "photos") {
    try {
      sessionStorage.setItem(BROWSE_SESSION_KEY, JSON.stringify({ view: state.view }));
    } catch (err) {}
    return;
  }
  try {
    sessionStorage.setItem(BROWSE_SESSION_KEY, JSON.stringify(browseSessionPayload()));
  } catch (err) {}
}

function readBrowseSession() {
  try {
    const saved = JSON.parse(sessionStorage.getItem(BROWSE_SESSION_KEY) || "null");
    if (!saved || typeof saved !== "object") return null;
    if (saved.view !== "files" && saved.view !== "photos") return null;
    return saved;
  } catch (err) {
    return null;
  }
}

function scheduleBrowseSessionSave() {
  if (!browseSessionReady || browseSessionTimer) return;
  browseSessionTimer = setTimeout(() => {
    browseSessionTimer = 0;
    saveBrowseSession();
  }, 120);
}

function restoreBrowseScroll(saved) {
  if (!saved) return;
  const apply = () => {
    window.scrollTo(Number(saved.scrollX) || 0, Number(saved.scrollY) || 0);
    const tree = $("fileTree");
    if (tree && saved.treeScrollTop != null) tree.scrollTop = Number(saved.treeScrollTop) || 0;
  };
  apply();
  requestAnimationFrame(apply);
  setTimeout(apply, 80);
  setTimeout(apply, 240);
}

async function loadFilesUntil(count) {
  const want = Math.max(0, Math.min(BROWSE_RESTORE_LIMIT, Number(count) || 0));
  await loadFiles(true);
  while (state.fileHasMore && state.fileItems.length < want) {
    await loadFiles(false);
  }
}

async function loadPhotosUntil(count) {
  const want = Math.max(0, Math.min(BROWSE_RESTORE_LIMIT, Number(count) || 0));
  await loadPhotos(true);
  while (state.photoHasMore && state.photoItems.length < want) {
    await loadPhotos(false);
  }
}

async function restoreBrowseSession(saved) {
  if (saved && saved.view === "photos") {
    showView("photos");
    await loadPhotosUntil(saved.photoLoaded);
    restoreBrowseScroll(saved);
    return;
  }
  state.filePath = normalizeBrowsePath(saved && saved.filePath);
  showView("files");
  await loadFilesUntil(saved && saved.fileLoaded);
  if (state.settings.browse_mode === "tree") {
    try { await expandTreeTo(state.filePath); } catch (err) {}
  }
  restoreBrowseScroll(saved);
}

async function boot() {
  restorePhotoSize();
  restorePhotoGroup();
  restoreBrowsePrefs();
  syncPhotoSizeButtons();
  syncPhotoGroupButtons();
  syncModeButtons();
  if ($("pageSizeInput")) $("pageSizeInput").value = state.settings.page_size;
  renderThemePicker();
  applyTheme(document.documentElement.getAttribute("data-theme") || "qianning");
  const session = await api("/api/session");
  if (session.password_required && !session.ok) {
    location.replace("/");
    return;
  }
  restoreFileSort();
  let data = await refreshStatus();
  applySettings(data.auth || {});
  if (await consumeOAuthCallback()) {
    data = await refreshStatus();
    applySettings(data.auth || {});
  }
  if (data.scan?.running) startScanPoll();
  if (!data.auth?.authorized) {
    showView("settings");
    await loadSettings();
    $("authSection").scrollIntoView({ behavior: "smooth", block: "start" });
    return;
  }
  if ("scrollRestoration" in history) history.scrollRestoration = "manual";
  const saved = readBrowseSession();
  try {
    await restoreBrowseSession(saved);
  } catch (err) {
    state.filePath = "/";
    showView("files");
    await loadFiles(true);
    toast(err.message);
  }
  browseSessionReady = true;
  saveBrowseSession();
}

boot().catch((err) => toast(err.message));

function applySettings(auth) {
  state.settings = {
    page_size: auth.page_size || 100,
    list_preview_enabled: !!(auth.list_preview_enabled ?? auth.preview_enabled),
    click_preview_enabled: auth.click_preview_enabled !== false,
    list_mode: auth.list_mode || "list",
    browse_mode: auth.browse_mode || "tree",
    sync_enabled: auth.sync_enabled !== false,
    sync_interval_min: auth.sync_interval_min || 30,
    browse_silent_sync: auth.browse_silent_sync !== false,
    api_log_enabled: auth.api_log_enabled !== false,
    theme: THEME_IDS.includes(auth.theme) ? auth.theme : "qianning",
  };
  if (auth.photo_group === "dir" || auth.photo_group === "date") state.photoGroup = auth.photo_group;
  if (["small", "medium", "large"].includes(auth.photo_size)) state.photoSize = auth.photo_size;
  if ($("pageSizeInput")) $("pageSizeInput").value = state.settings.page_size;
  applyTheme(state.settings.theme);
  rememberBrowsePrefs();
  syncPreviewToggles();
  syncModeButtons();
  syncPhotoSizeButtons();
  syncPhotoGroupButtons();
}

function syncModeButtons() {
  const browse = {
    btnBrowseFolder: "folder",
    btnBrowseTree: "tree",
  };
  const display = {
    btnModeList: "list",
    btnModeThumb: "thumb",
    btnModeLarge: "large",
  };
  Object.entries(browse).forEach(([id, mode]) => {
    if ($(id)) $(id).classList.toggle("active", state.settings.browse_mode === mode);
  });
  Object.entries(display).forEach(([id, mode]) => {
    if ($(id)) $(id).classList.toggle("active", state.settings.list_mode === mode);
  });
}

function syncPreviewToggles() {
  ["listPreviewToggle", "photoListPreviewToggle", "setListPreview"].forEach((id) => {
    if ($(id)) $(id).checked = !!state.settings.list_preview_enabled;
  });
  ["clickPreviewToggle", "photoClickPreviewToggle", "setClickPreview"].forEach((id) => {
    if ($(id)) $(id).checked = !!state.settings.click_preview_enabled;
  });
}

async function persistPreviewSettings() {
  try {
    const data = await api("/api/settings", {
      method: "POST",
      body: JSON.stringify({
        list_preview_enabled: state.settings.list_preview_enabled,
        click_preview_enabled: state.settings.click_preview_enabled,
      }),
    });
    applySettings(data.settings || {});
  } catch (err) {
    toast(err.message);
  }
}

const FILE_GLYPHS = {
  folder: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 7.5A2.5 2.5 0 0 1 5.5 5H9l2 2h7.5A2.5 2.5 0 0 1 21 9.5v7A2.5 2.5 0 0 1 18.5 19h-13A2.5 2.5 0 0 1 3 16.5v-9Z"/></svg>',
  image: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 5h14a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2Zm1.5 11 3.2-4 2.3 2.8 2.2-2.6L18.5 16H6.5ZM9 9.2A1.3 1.3 0 1 0 9 6.6a1.3 1.3 0 0 0 0 2.6Z"/></svg>',
  video: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V7Zm12 2.2 4-2.2v10l-4-2.2V9.2Z"/></svg>',
  audio: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 18.5a2.5 2.5 0 1 1-2-2.45V7.2l10-2v9.85a2.5 2.5 0 1 1-2-2.45V8.1L9 9.3v9.2Z"/></svg>',
  doc: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 3h7l5 5v13a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1Zm7 1.5V9h4.5L14 4.5ZM8.5 12h7v1.5h-7V12Zm0 3.5h7V17h-7v-1.5Z"/></svg>',
  archive: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16v3H4V7Zm1 4h14v8a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1v-8Zm5 2v2h4v-2h-4Z"/></svg>',
  app: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 5h6v6H5V5Zm8 0h6v6h-6V5ZM5 13h6v6H5v-6Zm8 0h6v6h-6v-6Z"/></svg>',
  torrent: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3 4 7v10l8 4 8-4V7l-8-4Zm0 2.2 5.5 2.7L12 10.6 6.5 7.9 12 5.2ZM6 9.4l5 2.5v6.3l-5-2.5V9.4Zm7 8.8v-6.3l5-2.5v6.3l-5 2.5Z"/></svg>',
  file: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 3h7l5 5v13a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1Zm7 1.5V9h4.5L14 4.5Z"/></svg>',
};

const NATIVE_IMAGE_EXTS = ["jpg", "jpeg", "png", "gif", "webp", "bmp", "jfif", "ico"];
const IMAGE_EXTS = NATIVE_IMAGE_EXTS.concat([
  "heic", "heif", "hif", "livp", "avif", "tif", "tiff", "svg",
  "arw", "nef", "cr2", "cr3", "dng", "raf", "orf", "rw2", "raw",
]);

function itemExt(item) {
  const ext = String(item.ext || "").toLowerCase();
  if (ext) return ext;
  const name = String(item.name || item.path || "");
  const idx = name.lastIndexOf(".");
  return idx >= 0 ? name.slice(idx + 1).toLowerCase() : "";
}

function isImageItem(item) {
  if (!item || item.isdir) return false;
  const ext = itemExt(item);
  if (IMAGE_EXTS.includes(ext)) return true;
  return Number(item.category || 0) === 3;
}

function isVideoItem(item) {
  return fileKind(item) === "video";
}

function fileKind(item) {
  if (item.isdir) return "folder";
  const ext = itemExt(item);
  const cat = Number(item.category || 0);
  if (isImageItem(item)) return "image";
  if (cat === 1 || ["mp4", "mkv", "mov", "avi", "wmv", "flv", "f4v", "webm", "ts", "mts", "m2ts", "m4v", "3gp", "insv", "lrv"].includes(ext)) return "video";
  if (cat === 2 || ["mp3", "flac", "wav", "aac", "m4a", "ogg", "wma"].includes(ext)) return "audio";
  if (["zip", "rar", "7z", "tar", "gz", "bz2", "xz", "tgz"].includes(ext)) return "archive";
  if (cat === 4 || ["pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "txt", "md", "csv", "json", "log"].includes(ext)) return "doc";
  if (cat === 5 || ["exe", "apk", "dmg", "msi", "iso"].includes(ext)) return "app";
  if (cat === 7 || ext === "torrent") return "torrent";
  return "file";
}

function fileIcon(item) {
  const kind = fileKind(item);
  const label = item.isdir ? "文件夹" : (item.category_name || item.ext || "文件");
  return `<span class="file-glyph kind-${kind}" title="${escapeHtml(label)}">${FILE_GLYPHS[kind]}</span>`;
}

function downloadHref(item) {
  return item && item.fs_id ? `/api/download?fs_id=${item.fs_id}` : "#";
}

function loadImage(src) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error("图片加载失败"));
    img.src = src;
  });
}

const thumbBlobCache = new Map();
const thumbJobs = new Map();
let thumbAbort = null;
let thumbPrefetchAbort = null;
let visibleThumbFill = Promise.resolve();

const THUMB_SIZE_ORDER = ["url1", "url2", "url3"];

function thumbCacheKey(fsId, size) {
  return `${fsId}:${size}`;
}

function cachedThumbHit(fsId, wanted) {
  const exact = thumbBlobCache.get(thumbCacheKey(String(fsId), wanted));
  if (exact) return { url: exact, exact: true, larger: false };
  const idx = THUMB_SIZE_ORDER.indexOf(wanted);
  for (let i = THUMB_SIZE_ORDER.length - 1; i > idx; i -= 1) {
    const url = thumbBlobCache.get(thumbCacheKey(String(fsId), THUMB_SIZE_ORDER[i]));
    if (url) return { url, exact: false, larger: true };
  }
  for (let i = idx - 1; i >= 0; i -= 1) {
    const url = thumbBlobCache.get(thumbCacheKey(String(fsId), THUMB_SIZE_ORDER[i]));
    if (url) return { url, exact: false, larger: false };
  }
  return null;
}

function thumbSatisfied(fsId, size) {
  const hit = cachedThumbHit(fsId, size);
  return !!(hit && (hit.exact || hit.larger));
}

function thumbSize() {
  if (state.view === "photos") {
    if (state.photoSize === "large") return "url3";
    if (state.photoSize === "medium") return "url2";
    return "url1";
  }
  if (state.settings.list_mode === "large") return "url3";
  if (state.settings.list_mode === "thumb") return "url2";
  return "url1";
}

function photoGalleryClass() {
  return `gallery photo-${state.photoSize || "small"}`;
}

function rememberThumbBlob(key, url) {
  thumbBlobCache.set(key, url);
  if (thumbBlobCache.size <= 2500) return;
  const oldest = thumbBlobCache.keys().next().value;
  const oldUrl = thumbBlobCache.get(oldest);
  thumbBlobCache.delete(oldest);
  if (oldUrl) URL.revokeObjectURL(oldUrl);
}

function resetThumbLoads() {
  state.thumbToken = (state.thumbToken || 0) + 1;
  if (thumbAbort) thumbAbort.abort();
  if (thumbPrefetchAbort) thumbPrefetchAbort.abort();
  thumbAbort = new AbortController();
  thumbPrefetchAbort = new AbortController();
  thumbJobs.clear();
}

function thumbImg(el) {
  if (!el) return null;
  return el.tagName === "IMG" ? el : el.querySelector("img");
}

function thumbImgSrc(img) {
  return img ? (img.getAttribute("src") || img.src || "") : "";
}

function setThumbImg(el, url) {
  if (el.tagName === "IMG") {
    el.src = url;
    return;
  }
  let img = el.querySelector("img");
  if (!img) {
    el.innerHTML = "";
    img = document.createElement("img");
    img.alt = "";
    el.appendChild(img);
  }
  if (thumbImgSrc(img) !== url) img.src = url;
}

function paintThumb(el, url) {
  if (!el || !el.isConnected || !url) return;
  const current = thumbImg(el);
  if (current && thumbImgSrc(current) === url) return;
  const token = String((Number(el.dataset.thumbPaint || "0") + 1));
  el.dataset.thumbPaint = token;
  const apply = () => {
    if (!el.isConnected || el.dataset.thumbPaint !== token) return;
    setThumbImg(el, url);
  };
  loadImage(url).then(apply).catch(() => {});
}

function thumbCellsById() {
  const map = new Map();
  document.querySelectorAll(".thumb-cell[data-fsid], .gallery-fallback[data-fsid]").forEach((el) => {
    const fsId = el.dataset.fsid;
    if (!fsId || fsId === "0") return;
    if (!map.has(fsId)) map.set(fsId, []);
    map.get(fsId).push(el);
  });
  return map;
}

function paintThumbId(fsId, url) {
  document.querySelectorAll(`.thumb-cell[data-fsid="${fsId}"], .gallery-fallback[data-fsid="${fsId}"]`).forEach((el) => {
    paintThumb(el, url);
  });
}

async function readThumbBatch(response, size, alive) {
  const reader = response.body.getReader();
  let buffer = new Uint8Array();
  const append = (chunk) => {
    const next = new Uint8Array(buffer.length + chunk.length);
    next.set(buffer);
    next.set(chunk, buffer.length);
    buffer = next;
  };
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    if (alive && !alive()) {
      reader.cancel();
      return;
    }
    append(value);
    let offset = 0;
    while (buffer.length - offset >= 20) {
      const view = new DataView(buffer.buffer, buffer.byteOffset + offset, buffer.length - offset);
      const fsId = view.getBigUint64(0, true).toString();
      const status = view.getUint32(8, true);
      const typeLen = view.getUint32(12, true);
      if (buffer.length - offset < 20 + typeLen) break;
      const dataLen = new DataView(buffer.buffer, buffer.byteOffset + offset + 16 + typeLen, 4).getUint32(0, true);
      const total = 20 + typeLen + dataLen;
      if (buffer.length - offset < total) break;
      const typeStart = offset + 16;
      const dataStart = typeStart + typeLen + 4;
      if (status === 0 && dataLen > 0) {
        const type = new TextDecoder().decode(buffer.subarray(typeStart, typeStart + typeLen)) || "image/jpeg";
        const blob = new Blob([buffer.slice(dataStart, dataStart + dataLen)], { type });
        const url = URL.createObjectURL(blob);
        rememberThumbBlob(thumbCacheKey(String(fsId), size), url);
        paintThumbId(fsId, url);
      }
      offset += total;
    }
    if (offset) buffer = buffer.subarray(offset);
  }
}

function thumbIds(items) {
  return [...new Set((items || []).filter((x) => !x.isdir && x.fs_id).map((x) => x.fs_id))];
}

function paintCachedThumbs(ids, size) {
  ids.forEach((fsId) => {
    const hit = cachedThumbHit(fsId, size);
    if (hit) paintThumbId(fsId, hit.url);
  });
}

async function fetchThumbBatch(ids, size, signal, alive) {
  const missing = ids.filter((fsId) => {
    const key = thumbCacheKey(String(fsId), size);
    return !thumbSatisfied(fsId, size) && !thumbJobs.has(key);
  });
  if (!missing.length) {
    const pending = ids.map((fsId) => thumbJobs.get(thumbCacheKey(String(fsId), size))).filter(Boolean);
    if (pending.length) await Promise.all(pending);
    return;
  }
  const job = (async () => {
    const response = await fetch("/api/preview/thumb-batch", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ fs_ids: missing, size }),
      signal,
    });
    if (response.status === 401) {
      location.replace("/");
      return;
    }
    if (!response.ok) throw new Error("缩略图加载失败");
    await readThumbBatch(response, size, alive);
  })();
  missing.forEach((fsId) => thumbJobs.set(thumbCacheKey(String(fsId), size), job));
  try {
    await job;
  } finally {
    missing.forEach((fsId) => {
      const key = thumbCacheKey(String(fsId), size);
      if (thumbJobs.get(key) === job) thumbJobs.delete(key);
    });
  }
}

async function prefetchThumbs(items) {
  if (!state.settings.list_preview_enabled) return;
  if (previewIsOpen()) {
    state.deferredThumbItems = (state.deferredThumbItems || []).concat(items || []);
    return;
  }
  const ids = thumbIds(items);
  if (!ids.length) return;
  const token = state.thumbToken;
  await visibleThumbFill;
  if (token !== state.thumbToken) return;
  if (!thumbPrefetchAbort) thumbPrefetchAbort = new AbortController();
  const size = thumbSize();
  try {
    await fetchThumbBatch(ids, size, thumbPrefetchAbort.signal, () => token === state.thumbToken);
  } catch (err) {
    if (err.name === "AbortError") return;
  }
}

async function fillThumbsNow(items) {
  if (!state.settings.list_preview_enabled) return;
  const ids = thumbIds(items);
  if (!ids.length) return;
  if (!thumbAbort) thumbAbort = new AbortController();
  const size = thumbSize();
  const token = state.thumbToken;
  paintCachedThumbs(ids, size);
  const pending = ids.map((fsId) => thumbJobs.get(thumbCacheKey(String(fsId), size))).filter(Boolean);
  if (pending.length) await Promise.all(pending).catch(() => {});
  paintCachedThumbs(ids, size);
  try {
    await fetchThumbBatch(ids, size, thumbAbort.signal, () => token === state.thumbToken);
    paintCachedThumbs(ids, size);
  } catch (err) {
    if (err.name !== "AbortError") toast(err.message);
  }
}

function previewIsOpen() {
  return $("previewMask") && !$("previewMask").classList.contains("hidden");
}

function fillThumbs(items) {
  if (previewIsOpen()) {
    state.deferredThumbItems = (state.deferredThumbItems || []).concat(items || []);
    return Promise.resolve();
  }
  const run = fillThumbsNow(items);
  visibleThumbFill = Promise.resolve(run).catch(() => {});
  return run;
}

function flushDeferredThumbs() {
  const items = state.deferredThumbItems || [];
  state.deferredThumbItems = [];
  if (items.length) fillThumbs(items);
}

function itemActions(item) {
  const path = escapeHtml(item.path);
  const download = item.isdir ? "" : `<a href="${downloadHref(item)}">下载</a>`;
  return `<span class="file-actions"><a href="${item.official_url}" target="_blank" rel="noreferrer">官方</a>${download}<button type="button" data-locate="${path}">定位</button><button type="button" data-copy-path="${path}">复制路径</button><button type="button" data-move="${path}">移动</button><button type="button" data-rename="${path}">重命名</button></span>`;
}

function hasTextSelection() {
  const sel = window.getSelection && window.getSelection();
  return !!(sel && !sel.isCollapsed && String(sel).trim());
}

function sortMark(key) {
  if (state.fileSort !== key) return "";
  return state.fileOrder === "desc" ? " ↓" : " ↑";
}

function sortHeader(key, title) {
  const active = state.fileSort === key ? " active" : "";
  return `<th class="sort-col${active}" data-sort="${key}">${title}${sortMark(key)}</th>`;
}

function gallerySortBar() {
  const cols = [["name", "名称"], ["category", "类型"], ["size", "大小"], ["ctime", "创建时间"], ["mtime", "修改时间"]];
  return `<div class="gallery-sort">${cols.map(([key, title]) => `<button type="button" class="sort-col${state.fileSort === key ? " active" : ""}" data-sort="${key}">${title}${sortMark(key)}</button>`).join("")}</div>`;
}

function bindFileSort(pane, paneId) {
  if (paneId !== "filePane") return;
  pane.querySelectorAll("[data-sort]").forEach((el) => {
    el.onclick = (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      const key = el.dataset.sort;
      if (state.fileSort === key) state.fileOrder = state.fileOrder === "asc" ? "desc" : "asc";
      else {
        state.fileSort = key;
        state.fileOrder = key === "name" ? "asc" : "desc";
      }
      localStorage.setItem("pan.fileSort", JSON.stringify({ key: state.fileSort, order: state.fileOrder }));
      loadFiles(true);
    };
  });
}

function fileCardHtml(item) {
  return `<div class="gallery-card ${state.locatePath === item.path ? "located" : ""}" data-path="${escapeHtml(item.path)}" data-isdir="${item.isdir ? 1 : 0}" data-fsid="${item.fs_id || ""}">
        <div class="thumb-cell gallery-fallback" data-fsid="${item.fs_id || ""}">${fileIcon(item)}</div>
        <div class="dup-path"><b>${escapeHtml(item.name)}</b></div>
        <div class="dup-dir">${escapeHtml(item.category_name || "")} · ${fmtBytes(item.size)}</div>
        <div class="dup-dir">修改 ${fmtTime(item.mtime)}</div>
        <div class="row">
          <label class="inline"><input type="checkbox" data-select="${escapeHtml(item.path)}" ${state.fileSelected.has(item.path) ? "checked" : ""}> 选</label>
          ${itemActions(item)}
        </div>
      </div>`;
}

function fileRowHtml(item) {
  return `<tr class="${state.locatePath === item.path ? "located" : ""}" data-path="${escapeHtml(item.path)}" data-isdir="${item.isdir ? 1 : 0}" data-fsid="${item.fs_id || ""}">
        <td><input type="checkbox" data-select="${escapeHtml(item.path)}" ${state.fileSelected.has(item.path) ? "checked" : ""}></td>
        <td class="thumb-cell" data-fsid="${item.fs_id || ""}">${fileIcon(item)}</td>
        <td class="name-cell"><a href="#" data-open="${escapeHtml(item.path)}">${escapeHtml(item.name)}</a></td>
        <td><span class="type-cell">${fileIcon(item)}<span>${escapeHtml(item.category_name || "")}</span></span></td>
        <td>${fmtBytes(item.size)}${item.isdir ? ` / ${item.file_count || 0} 文件` : ""}</td>
        <td>${fmtTime(item.ctime)}</td>
        <td>${fmtTime(item.mtime)}</td>
        <td class="dup-path">${escapeHtml(item.path)}</td>
        <td>${itemActions(item)}</td>
      </tr>`;
}

function bindFileItems(pane, paneId) {
  pane.querySelectorAll("tr[data-path], .gallery-card").forEach((el) => {
    el.onclick = (ev) => {
      if (ev.target.closest("a[target=_blank], a[href^='/api/download'], input, button")) return;
      if (hasTextSelection()) return;
      ev.preventDefault();
      const card = el.closest("[data-path]") || el;
      openEntry({
        path: card.dataset.path,
        isdir: card.dataset.isdir === "1" || card.dataset.isdir === "true",
        fs_id: Number(card.dataset.fsid || 0),
        name: card.dataset.path.split("/").pop(),
        official_url: "",
      });
    };
  });
  pane.querySelectorAll("[data-select]").forEach((box) => {
    box.onchange = () => {
      if (box.checked) state.fileSelected.add(box.dataset.select);
      else state.fileSelected.delete(box.dataset.select);
    };
  });
  const selectAll = pane.querySelector("[data-select-all]");
  if (selectAll) {
    selectAll.onchange = () => {
      const current = paneId === "searchPane" ? state.searchItems : state.fileItems;
      current.forEach((item) => {
        if (selectAll.checked) state.fileSelected.add(item.path);
        else state.fileSelected.delete(item.path);
      });
      pane.querySelectorAll("[data-select]").forEach((box) => {
        box.checked = selectAll.checked;
      });
    };
  }
  pane.querySelectorAll("[data-locate]").forEach((btn) => {
    btn.onclick = (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      locateInTree(btn.dataset.locate);
    };
  });
  bindItemOps(pane);
  bindFileSort(pane, paneId);
}

function bindItemOps(root) {
  root.querySelectorAll("[data-copy-path]").forEach((btn) => {
    btn.onclick = (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      copyPaths([btn.dataset.copyPath]);
    };
  });
  root.querySelectorAll("[data-move]").forEach((btn) => {
    btn.onclick = (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      movePaths([btn.dataset.move]);
    };
  });
  root.querySelectorAll("[data-rename]").forEach((btn) => {
    btn.onclick = (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      renamePaths([btn.dataset.rename]);
    };
  });
}

function renderFileItems(items, paneId, options = {}) {
  const pane = $(paneId);
  const mode = state.settings.list_mode;
  pane.className = `file-pane mode-${mode}`;
  if (!options.append) resetThumbLoads();
  if (options.append) {
    const added = options.added || [];
    if (mode === "thumb" || mode === "large") {
      const gallery = pane.querySelector(".gallery");
      if (!gallery) return renderFileItems(items, paneId, { keepScroll: options.keepScroll });
      gallery.insertAdjacentHTML("beforeend", added.map(fileCardHtml).join(""));
    } else {
      const table = pane.querySelector("table.file-table");
      if (!table) return renderFileItems(items, paneId, { keepScroll: options.keepScroll });
      table.insertAdjacentHTML("beforeend", added.map(fileRowHtml).join(""));
    }
    bindFileItems(pane, paneId);
    fillThumbs(added);
    return;
  }
  if (mode === "thumb" || mode === "large") {
    const sortBar = paneId === "filePane" ? gallerySortBar() : "";
    pane.innerHTML = `${sortBar}<div class="gallery ${mode === "large" ? "large" : ""}">${items.map(fileCardHtml).join("")}</div>`;
  } else {
    pane.innerHTML = `<table class="file-table">
      <tr><th class="check-col"><input type="checkbox" data-select-all="${paneId}"></th><th class="thumb-col"></th>${paneId === "filePane" ? `${sortHeader("name", "名称")}${sortHeader("category", "类型")}${sortHeader("size", "大小")}${sortHeader("ctime", "创建时间")}${sortHeader("mtime", "修改时间")}` : "<th>名称</th><th>类型</th><th>大小</th><th>创建时间</th><th>修改时间</th>"}<th>路径</th><th></th></tr>
      ${items.map(fileRowHtml).join("")}
    </table>`;
  }
  bindFileItems(pane, paneId);
  fillThumbs(items);
  if (!options.keepScroll) {
    const located = pane.querySelector(".located");
    if (located) located.scrollIntoView({ block: "center" });
  }
}

function findListedItem(path) {
  return [...state.fileItems, ...state.searchItems, ...state.photoItems].find((x) => x.path === path);
}

function openEntry(item) {
  const full = findListedItem(item.path) || item;
  if (full.isdir) {
    navigateDir(full.path);
    return;
  }
  openPreview(full);
}

function previewLoadedPool() {
  return state.view === "search" ? state.searchItems : state.view === "photos" ? state.photoItems : state.fileItems;
}

function previewListKey() {
  if (state.view === "photos") return prefetchKey(["photos", state.photoGroup]);
  if (state.view === "search") return prefetchKey(["search", $("advQ")?.value || "", $("advMode")?.value || "", $("advPath")?.value || "", $("advExt")?.value || "", $("advSort")?.value || ""]);
  return prefetchKey(["files", state.filePath, state.fileSort || "name", state.fileOrder || "asc"]);
}

function previewLoadedHasMore() {
  if (state.view === "photos") return !!state.photoHasMore;
  if (state.view === "search") return !!state.searchHasMore;
  return !!state.fileHasMore;
}

function resetPreviewExtra() {
  state.previewExtraKey = previewListKey();
  state.previewExtraItems = [];
  state.previewExtraHasMore = previewLoadedHasMore();
}

function previewExtraUnique() {
  const loaded = new Set(previewLoadedPool().map((item) => item.path));
  return (state.previewExtraItems || []).filter((item) => item && item.path && !loaded.has(item.path));
}

function previewHasMore() {
  if (state.previewExtraKey !== previewListKey()) return previewLoadedHasMore();
  if (state.previewExtraItems.length) return !!state.previewExtraHasMore;
  return previewLoadedHasMore();
}

function previewSiblings(item) {
  const key = previewListKey();
  if (state.previewExtraKey !== key) resetPreviewExtra();
  const seen = new Set();
  const pool = [];
  [...previewLoadedPool(), ...previewExtraUnique()].forEach((entry) => {
    if (!entry || entry.isdir || seen.has(entry.path)) return;
    seen.add(entry.path);
    pool.push(entry);
  });
  state.previewList = pool.length ? pool : [item];
  state.previewIndex = Math.max(0, state.previewList.findIndex((x) => x.path === item.path));
}

function previewImagesAfterCurrent() {
  let count = 0;
  for (let i = state.previewIndex + 1; i < state.previewList.length; i += 1) {
    if (isImageItem(state.previewList[i])) count += 1;
  }
  return count;
}

function previewRemainAfterCurrent(item) {
  if (isImageItem(item)) return previewImagesAfterCurrent();
  return Math.max(0, state.previewList.length - 1 - state.previewIndex);
}

let previewExtraPageJob = null;

async function previewPageData(bucket, key, loader) {
  const current = state.prefetch[bucket];
  if (current && current.key === key) {
    if (current.data) return current.data;
    try {
      return await current.promise;
    } catch {
      return loader();
    }
  }
  return startPrefetch(bucket, key, loader);
}

async function fetchPreviewExtraPageNow() {
  const limit = pageLimit();
  if (state.view === "photos") {
    const offset = state.photoOffset + previewExtraUnique().length;
    const key = prefetchKey([state.photoGroup, offset, limit]);
    const data = await previewPageData("photos", key, () => api(photoUrl(offset, limit)));
    state.previewExtraItems = previewExtraUnique().concat(data.items || []);
    state.previewExtraHasMore = !!data.has_more;
    return (data.items || []).length;
  }
  if (state.view === "search") {
    const offset = state.searchOffset + previewExtraUnique().length;
    const params = searchParams(offset, limit);
    const key = prefetchKey([params.toString()]);
    const data = await previewPageData("search", key, () => api(`/api/search/advanced?${params.toString()}`));
    state.previewExtraItems = previewExtraUnique().concat(data.items || []);
    state.previewExtraHasMore = !!data.has_more;
    return (data.items || []).length;
  }
  const sort = state.fileSort || "name";
  const order = state.fileOrder || "asc";
  const offset = state.fileOffset + previewExtraUnique().length;
  const key = prefetchKey([state.filePath, offset, limit, sort, order, ""]);
  const data = await previewPageData("files", key, () => api(browseUrl(state.filePath, offset, limit, sort, order, "")));
  state.previewExtraItems = previewExtraUnique().concat(data.items || []);
  state.previewExtraHasMore = !!data.has_more;
  return (data.items || []).length;
}

async function fetchPreviewExtraPage() {
  if (previewExtraPageJob) return previewExtraPageJob;
  previewExtraPageJob = fetchPreviewExtraPageNow().finally(() => {
    previewExtraPageJob = null;
  });
  return previewExtraPageJob;
}

async function ensurePreviewLookahead(item) {
  if (!item) return;
  const path = item.path;
  const token = state.previewToken;
  const key = previewListKey();
  if (state.previewExtraKey !== key) resetPreviewExtra();
  let guard = 0;
  while (guard < 8) {
    guard += 1;
    if (token !== state.previewToken) return;
    previewSiblings(item);
    if (previewRemainAfterCurrent(item) >= PREVIEW_PREFETCH_RADIUS) break;
    if (!previewHasMore()) break;
    const added = await fetchPreviewExtraPage().catch(() => 0);
    if (token !== state.previewToken) return;
    if (!added) break;
  }
  if (token !== state.previewToken) return;
  const current = state.previewList[state.previewIndex];
  if (!current || current.path !== path) return;
  previewSiblings(item);
  if ($("previewTitle") && !$("previewMask").classList.contains("hidden")) {
    $("previewTitle").textContent = `${item.name || item.path}  (${state.previewIndex + 1}/${state.previewList.length})`;
  }
  syncPreviewNav(item);
}

function previewItemLoaded(path) {
  return previewLoadedPool().some((item) => item && item.path === path);
}

function previewListPane() {
  if (state.view === "photos") return $("photoPane");
  if (state.view === "search") return $("searchPane");
  return $("filePane");
}

function scrollListToPreviewPath(path) {
  const pane = previewListPane();
  if (!pane || !path) return;
  const el = [...pane.querySelectorAll("[data-path]")].find((node) => node.dataset.path === path);
  if (el) el.scrollIntoView({ block: "center" });
}

async function loadMoreCurrentView() {
  if (state.view === "photos") {
    if (!state.photoHasMore) return;
    await loadPhotos(false);
    return;
  }
  if (state.view === "search") {
    if (!state.searchHasMore) return;
    await runSearch(false);
    return;
  }
  if (!state.fileHasMore) return;
  await loadFiles(false);
}

async function revealPreviewItemInList(item) {
  if (!item || !item.path) return;
  if (previewItemLoaded(item.path)) return;
  const previous = state.previewRevealJob || Promise.resolve();
  const job = previous.catch(() => {}).then(async () => {
    let guard = 0;
    while (guard < 8 && !previewItemLoaded(item.path) && previewLoadedHasMore()) {
      guard += 1;
      await loadMoreCurrentView();
    }
  });
  state.previewRevealPath = item.path;
  state.previewRevealJob = job;
  try {
    await job;
  } finally {
    if (state.previewRevealJob === job) {
      state.previewRevealJob = null;
      state.previewRevealPath = "";
    }
  }
}

function closePreview() {
  const viewed = state.previewList[state.previewIndex];
  const body = $("previewBody");
  stashPreviewVideos();
  releaseWarmVideos();
  body.innerHTML = "";
  body.classList.remove("preview-image");
  if ($("previewMeta")) $("previewMeta").innerHTML = "";
  resetPreviewView();
  hidePreviewNav();
  stopPreviewPrefetch();
  $("previewMask").classList.add("hidden");
  flushDeferredThumbs();
  if (viewed && viewed.path) {
    revealPreviewItemInList(viewed)
      .then(() => scrollListToPreviewPath(viewed.path))
      .catch(() => {});
  }
}

function previewPlaceholder(text) {
  return `<div class="preview-loading">
    <div class="preview-placeholder" aria-hidden="true"></div>
    <p>${escapeHtml(text || "正在加载预览…")}</p>
  </div>`;
}

const previewView = {
  enabled: false,
  scale: 1,
  x: 0,
  y: 0,
  dragging: false,
  lastX: 0,
  lastY: 0,
};

function previewStage() {
  return $("previewBody").querySelector(".preview-stage");
}

function previewImage() {
  return $("previewBody").querySelector(".preview-stage img.preview-media");
}

function syncZoomControls() {
  const enabled = !!previewView.enabled;
  ["btnZoomOut", "btnZoomIn", "btnZoomReset"].forEach((id) => {
    if ($(id)) $(id).disabled = !enabled;
  });
  if ($("previewZoomLabel")) $("previewZoomLabel").textContent = `${Math.round(previewView.scale * 100)}%`;
}

function clampPreviewPan() {
  const stage = previewStage();
  const img = previewImage();
  if (!stage || !img) return;
  const maxX = Math.max(0, (img.clientWidth * previewView.scale - stage.clientWidth) / 2);
  const maxY = Math.max(0, (img.clientHeight * previewView.scale - stage.clientHeight) / 2);
  previewView.x = Math.min(maxX, Math.max(-maxX, previewView.x));
  previewView.y = Math.min(maxY, Math.max(-maxY, previewView.y));
}

function applyPreviewTransform() {
  const stage = previewStage();
  const img = previewImage();
  if (!stage || !img) return;
  clampPreviewPan();
  img.style.transform = `translate(${previewView.x}px, ${previewView.y}px) scale(${previewView.scale})`;
  stage.classList.toggle("zoom-ready", previewView.enabled);
  stage.classList.toggle("zoomed", previewView.enabled && previewView.scale > 1);
  stage.classList.toggle("dragging", previewView.dragging);
  syncZoomControls();
}

function resetPreviewView() {
  previewView.enabled = false;
  previewView.scale = 1;
  previewView.x = 0;
  previewView.y = 0;
  previewView.dragging = false;
  applyPreviewTransform();
  syncZoomControls();
}

function setPreviewScale(next, clientX, clientY) {
  if (!previewView.enabled) return;
  const stage = previewStage();
  const prev = previewView.scale;
  const scale = Math.min(10, Math.max(1, next));
  if (stage && clientX != null && clientY != null && prev > 0) {
    const rect = stage.getBoundingClientRect();
    const cx = clientX - rect.left - rect.width / 2;
    const cy = clientY - rect.top - rect.height / 2;
    previewView.x = cx - ((cx - previewView.x) * scale) / prev;
    previewView.y = cy - ((cy - previewView.y) * scale) / prev;
  }
  previewView.scale = scale;
  if (scale === 1) {
    previewView.x = 0;
    previewView.y = 0;
  }
  applyPreviewTransform();
}

function enablePreviewZoom() {
  previewView.enabled = true;
  previewView.scale = 1;
  previewView.x = 0;
  previewView.y = 0;
  applyPreviewTransform();
}

function showPreviewImage(img, src) {
  img.src = src;
  img.classList.remove("hidden");
  const loading = $("previewBody").querySelector(".preview-loading");
  if (loading) loading.remove();
}

function previewStillOnly(item) {
  const ext = itemExt(item);
  if (NATIVE_IMAGE_EXTS.includes(ext)) return false;
  return isImageItem(item);
}

function browserCanPlayLivp() {
  const video = document.createElement("video");
  return Boolean(
    video.canPlayType("video/quicktime")
    || video.canPlayType('video/mp4; codecs="hvc1"')
    || video.canPlayType('video/mp4; codecs="hev1"')
  );
}

const PREVIEW_IMAGE_CACHE_LIMIT = 12;
const PREVIEW_PREFETCH_RADIUS = 2;
const VIDEO_HEAD_BYTES = 2 * 1024 * 1024;
const previewImageCache = new Map();
const previewVideoHeadCache = new Set();
const previewVideoHeadJobs = new Map();
const previewFetchControllers = new Map();
const previewWarmVideos = new Map();
let previewPrefetchToken = 0;
let previewCurrentReady = Promise.resolve();

function previewWarmHost() {
  let host = document.getElementById("previewWarmHost");
  if (!host) {
    host = document.createElement("div");
    host.id = "previewWarmHost";
    host.setAttribute("aria-hidden", "true");
    document.body.appendChild(host);
  }
  return host;
}

function stashPreviewVideos() {
  const host = previewWarmHost();
  $("previewBody").querySelectorAll("video").forEach((video) => {
    video.pause();
    video.muted = true;
    host.appendChild(video);
  });
  $("previewBody").querySelectorAll("audio").forEach((el) => {
    el.pause();
    el.removeAttribute("src");
    el.load();
  });
}

function releaseWarmVideos(keep = new Set()) {
  for (const [fsId, entry] of [...previewWarmVideos.entries()]) {
    if (keep.has(fsId)) continue;
    entry.video.pause();
    entry.video.removeAttribute("src");
    entry.video.removeAttribute("poster");
    entry.video.load();
    entry.video.remove();
    previewWarmVideos.delete(fsId);
  }
}

function warmPreviewVideo(item) {
  const fsId = String(item.fs_id);
  const existing = previewWarmVideos.get(fsId);
  if (existing) return existing;
  const video = document.createElement("video");
  video.className = "preview-media";
  video.preload = "auto";
  video.playsInline = true;
  video.setAttribute("playsinline", "");
  video.muted = true;
  video.controls = true;
  video.poster = `/api/preview/thumb?fs_id=${item.fs_id}&size=preview&priority=1`;
  video.src = `/api/preview/file?fs_id=${item.fs_id}`;
  const entry = { video, ready: null };
  entry.ready = new Promise((resolve) => {
    const finish = (ok) => {
      video.pause();
      if (ok && video.parentElement && video.parentElement.id === "previewWarmHost") {
        video.preload = "none";
      }
      resolve(ok);
    };
    video.addEventListener("loadeddata", () => finish(true), { once: true });
    video.addEventListener("error", () => finish(false), { once: true });
  });
  previewWarmVideos.set(fsId, entry);
  previewWarmHost().appendChild(video);
  video.load();
  return entry;
}

function mountPreviewVideo(item, token) {
  const body = $("previewBody");
  const entry = warmPreviewVideo(item);
  const show = () => {
    if (token !== state.previewToken) return;
    body.innerHTML = "";
    entry.video.muted = false;
    entry.video.controls = true;
    entry.video.preload = "auto";
    body.appendChild(entry.video);
  };
  if (entry.video.readyState >= 2) {
    show();
    return;
  }
  body.innerHTML = previewPlaceholder("正在加载视频…");
  if (entry.video.poster) {
    const poster = document.createElement("img");
    poster.className = "preview-media preview-video-poster";
    poster.alt = "";
    poster.src = entry.video.poster;
    const stage = document.createElement("div");
    stage.className = "preview-stage";
    stage.appendChild(poster);
    body.innerHTML = "";
    body.appendChild(stage);
  }
  entry.ready.then((ok) => {
    if (token !== state.previewToken) return;
    if (!ok) {
      body.innerHTML = `<p class="muted">预览加载失败，可下载或打开官方页面。</p>`;
      return;
    }
    show();
  });
}

function previewCacheEntry(fsId) {
  const key = String(fsId);
  let entry = previewImageCache.get(key);
  if (!entry) {
    entry = { stillUrl: "", originalUrl: "", stillJob: null, originalJob: null, touched: Date.now() };
    previewImageCache.set(key, entry);
  }
  entry.touched = Date.now();
  return entry;
}

function previewWalkIndex(delta, steps) {
  const list = state.previewList;
  const n = list.length;
  if (!n) return -1;
  if (!steps) return state.previewIndex;
  const current = list[state.previewIndex];
  const imageOnly = !!(current && isImageItem(current));
  let idx = state.previewIndex;
  let found = 0;
  for (let step = 1; step < n + steps; step += 1) {
    idx += delta;
    if (idx >= n) {
      if (imageOnly && previewHasMore()) return state.previewIndex;
      idx = 0;
    } else if (idx < 0) {
      idx = n - 1;
    }
    if (idx === state.previewIndex) break;
    if (!imageOnly || isImageItem(list[idx])) {
      found += 1;
      if (found >= steps) return idx;
    }
  }
  return state.previewIndex;
}

function previewNeighborIndex(delta) {
  return previewWalkIndex(delta, 1);
}

function previewNeighborItems(radius = PREVIEW_PREFETCH_RADIUS) {
  const items = [];
  const seen = new Set();
  for (let dist = 1; dist <= radius; dist += 1) {
    [1, -1].forEach((delta) => {
      const idx = previewWalkIndex(delta, dist);
      if (idx < 0 || idx === state.previewIndex) return;
      const item = state.previewList[idx];
      if (!item) return;
      const key = item.path || String(item.fs_id || "");
      if (!key || seen.has(key)) return;
      seen.add(key);
      items.push(item);
    });
  }
  return items;
}

function previewKeepIds() {
  const ids = new Set();
  const current = state.previewList[state.previewIndex];
  if (current && current.fs_id) ids.add(String(current.fs_id));
  previewNeighborItems().forEach((item) => {
    if (item && item.fs_id) ids.add(String(item.fs_id));
  });
  return ids;
}

function displayedPreviewSrc() {
  const img = previewImage();
  return img && img.src ? img.src : "";
}

function revokePreviewUrl(url) {
  if (url && url.startsWith("blob:")) URL.revokeObjectURL(url);
}

function evictPreviewImageCache() {
  const keep = previewKeepIds();
  const shown = displayedPreviewSrc();
  const extras = [...previewImageCache.entries()]
    .filter(([fsId]) => !keep.has(fsId))
    .sort((a, b) => a[1].touched - b[1].touched);
  while (previewImageCache.size > PREVIEW_IMAGE_CACHE_LIMIT && extras.length) {
    const [fsId, entry] = extras.shift();
    if (entry.stillUrl === shown || entry.originalUrl === shown) continue;
    revokePreviewUrl(entry.stillUrl);
    revokePreviewUrl(entry.originalUrl);
    previewImageCache.delete(fsId);
  }
}

function abortPreviewFetchesExcept(keep) {
  for (const [fsId, ctrl] of [...previewFetchControllers.entries()]) {
    if (keep.has(fsId)) continue;
    ctrl.abort();
    previewFetchControllers.delete(fsId);
    const entry = previewImageCache.get(fsId);
    if (entry) {
      entry.stillJob = null;
      entry.originalJob = null;
    }
  }
}

function stopPreviewPrefetch() {
  previewPrefetchToken += 1;
  abortPreviewFetchesExcept(new Set());
}

function hidePreviewNav() {
  ["btnPrevPreviewSide", "btnNextPreviewSide"].forEach((id) => {
    if ($(id)) $(id).classList.add("hidden");
  });
}

function previewImageCount() {
  return state.previewList.filter((item) => isImageItem(item)).length;
}

function previewNavCount(item) {
  if (item && isImageItem(item)) return previewImageCount();
  return state.previewList.length;
}

function syncPreviewNav(item) {
  const show = !!(
    item
    && (isImageItem(item) || isVideoItem(item))
    && state.settings.click_preview_enabled
    && previewNavCount(item) > 1
    && !$("previewMask").classList.contains("hidden")
  );
  ["btnPrevPreviewSide", "btnNextPreviewSide"].forEach((id) => {
    if ($(id)) $(id).classList.toggle("hidden", !show);
  });
}

async function stepPreview(delta) {
  if ($("previewMask").classList.contains("hidden") || !state.previewList.length) return;
  const current = state.previewList[state.previewIndex];
  if (delta > 0) {
    const ready = previewNeighborIndex(1);
    if (ready < 0 || ready === state.previewIndex) await ensurePreviewLookahead(current);
    else ensurePreviewLookahead(current).catch(() => {});
  }
  if ($("previewMask").classList.contains("hidden") || !state.previewList.length) return;
  const next = previewNeighborIndex(delta);
  if (next < 0 || next === state.previewIndex) return;
  const item = state.previewList[next];
  clientLog("preview_nav", {
    direction: delta < 0 ? "prev" : "next",
    path: item.path || "",
    fs_id: item.fs_id || 0,
  });
  openPreview(item);
}

async function fetchImageBlobUrl(src, signal) {
  const resp = await fetch(src, { signal, credentials: "same-origin" });
  if (resp.status === 401) {
    location.replace("/");
    throw new Error("需要访问密码");
  }
  if (!resp.ok) throw new Error("图片加载失败");
  const blob = await resp.blob();
  if (!blob.size) throw new Error("图片加载失败");
  const url = URL.createObjectURL(blob);
  try {
    await loadImage(url);
    return url;
  } catch (err) {
    URL.revokeObjectURL(url);
    throw err;
  }
}

function previewFetchSignal(fsId) {
  const key = String(fsId);
  const current = previewFetchControllers.get(key);
  if (current && !current.signal.aborted) return current.signal;
  const ctrl = new AbortController();
  previewFetchControllers.set(key, ctrl);
  return ctrl.signal;
}

function ensurePreviewStill(item, { prefetch = false } = {}) {
  const fsId = String(item.fs_id);
  const entry = previewCacheEntry(fsId);
  if (entry.stillUrl) return Promise.resolve(entry.stillUrl);
  if (entry.stillJob) return entry.stillJob;
  const job = (async () => {
    const sizes = ["preview", "url3", "url2", "url1"];
    let lastError = new Error("图片加载失败");
    const signal = previewFetchSignal(fsId);
    for (const size of sizes) {
      const src = `/api/preview/thumb?fs_id=${item.fs_id}&size=${size}&priority=1`;
      try {
        const url = await fetchImageBlobUrl(src, signal);
        entry.stillUrl = url;
        evictPreviewImageCache();
        return url;
      } catch (err) {
        if (err.name === "AbortError") throw err;
        lastError = err;
      }
    }
    throw lastError;
  })();
  entry.stillJob = job;
  job.finally(() => {
    if (entry.stillJob === job) entry.stillJob = null;
  });
  return job;
}

async function ensurePreviewVideoHead(item) {
  const fsId = String(item.fs_id);
  if (previewVideoHeadCache.has(fsId)) return;
  if (previewVideoHeadJobs.has(fsId)) return previewVideoHeadJobs.get(fsId);
  const job = (async () => {
    const resp = await fetch(`/api/preview/file?fs_id=${item.fs_id}&prefetch=1`, {
      headers: { Range: `bytes=0-${VIDEO_HEAD_BYTES - 1}` },
      credentials: "same-origin",
      signal: previewFetchSignal(fsId),
    });
    if (resp.status === 401) {
      location.replace("/");
      throw new Error("需要访问密码");
    }
    if (!resp.ok && resp.status !== 206) throw new Error("视频预读失败");
    await resp.arrayBuffer();
    const tail = await fetch(`/api/preview/file?fs_id=${item.fs_id}&prefetch=1`, {
      headers: { Range: `bytes=-${VIDEO_HEAD_BYTES}` },
      credentials: "same-origin",
      signal: previewFetchSignal(fsId),
    });
    if (tail.status === 401) {
      location.replace("/");
      throw new Error("需要访问密码");
    }
    if (!tail.ok && tail.status !== 206) throw new Error("视频预读失败");
    await tail.arrayBuffer();
    previewVideoHeadCache.add(fsId);
    if (previewVideoHeadCache.size > PREVIEW_IMAGE_CACHE_LIMIT) {
      const oldest = previewVideoHeadCache.values().next().value;
      previewVideoHeadCache.delete(oldest);
    }
  })();
  previewVideoHeadJobs.set(fsId, job);
  try {
    await job;
  } finally {
    if (previewVideoHeadJobs.get(fsId) === job) previewVideoHeadJobs.delete(fsId);
  }
}

function ensurePreviewOriginal(item, { prefetch = false } = {}) {
  const fsId = String(item.fs_id);
  const entry = previewCacheEntry(fsId);
  if (entry.originalUrl) return Promise.resolve(entry.originalUrl);
  if (entry.originalJob) return entry.originalJob;
  const job = (async () => {
    const src = `/api/preview/file?fs_id=${item.fs_id}${prefetch ? "&prefetch=1" : ""}`;
    const url = await fetchImageBlobUrl(src, previewFetchSignal(fsId));
    entry.originalUrl = url;
    evictPreviewImageCache();
    return url;
  })();
  entry.originalJob = job;
  job.finally(() => {
    if (entry.originalJob === job) entry.originalJob = null;
  });
  return job;
}

async function prefetchPreviewNeighbors(token) {
  const current = state.previewList[state.previewIndex];
  await ensurePreviewLookahead(current);
  if (token !== previewPrefetchToken || $("previewMask").classList.contains("hidden")) return;
  const neighbors = previewNeighborItems().filter((item) => item.fs_id && (isImageItem(item) || isVideoItem(item)));
  if (!neighbors.length) return;
  abortPreviewFetchesExcept(previewKeepIds());
  releaseWarmVideos(previewKeepIds());
  clientLog("preview_prefetch", {
    radius: PREVIEW_PREFETCH_RADIUS,
    items: neighbors.map((item) => ({ fs_id: item.fs_id, path: item.path || "", kind: isVideoItem(item) ? "video" : "image" })),
  });
  await Promise.all(neighbors.map((item) => (
    isVideoItem(item)
      ? ensurePreviewVideoHead(item).catch(() => {})
      : ensurePreviewStill(item, { prefetch: true }).catch(() => {})
  )));
  if (token !== previewPrefetchToken || $("previewMask").classList.contains("hidden")) return;
  for (const item of neighbors) {
    if (token !== previewPrefetchToken || $("previewMask").classList.contains("hidden")) return;
    if (!isVideoItem(item)) continue;
    await warmPreviewVideo(item).ready;
  }
  if (token !== previewPrefetchToken || $("previewMask").classList.contains("hidden")) return;
  await previewCurrentReady.catch(() => {});
  if (token !== previewPrefetchToken || $("previewMask").classList.contains("hidden")) return;
  for (const item of neighbors) {
    if (token !== previewPrefetchToken || $("previewMask").classList.contains("hidden")) return;
    if (!isImageItem(item) || previewStillOnly(item)) continue;
    await ensurePreviewOriginal(item, { prefetch: true }).catch(() => {});
  }
}

function schedulePreviewNeighborPrefetch() {
  const token = previewPrefetchToken + 1;
  previewPrefetchToken = token;
  prefetchPreviewNeighbors(token).catch(() => {});
}

function fillPreviewMeta(item) {
  const box = $("previewMeta");
  if (!box) return;
  box.innerHTML = `
    <div>大小 <b>${fmtBytes(item.size)}</b></div>
    <div>类型 <b>${escapeHtml(item.category_name || item.ext || "-")}</b></div>
    <div>创建时间 <b>${fmtTime(item.ctime)}</b></div>
    <div>修改时间 <b>${fmtTime(item.mtime)}</b></div>
    <div class="preview-path">路径 <b>${escapeHtml(item.path || "-")}</b></div>`;
}

function openImagePreview(item, token) {
  const body = $("previewBody");
  const stillOnly = previewStillOnly(item);
  const liveBtn = itemExt(item) === "livp" && browserCanPlayLivp() ? `<p><button type="button" id="btnPlayLive">播放实况</button></p>` : "";
  const note = stillOnly ? `<p class="muted">当前格式会显示可浏览的静态图，原文件仍可下载。</p>` : "";
  resetPreviewView();
  body.classList.add("preview-image");
  const cached = previewCacheEntry(item.fs_id);
  const instantSrc = (!stillOnly && cached.originalUrl) || cached.stillUrl || "";
  body.innerHTML = instantSrc
    ? `${note}${liveBtn}<div class="preview-stage"><img class="preview-media" alt="${escapeHtml(item.name || "")}" draggable="false" src="${instantSrc}" /></div>`
    : `${note}${liveBtn}<div class="preview-stage">${previewPlaceholder("正在加载图片…")}<img class="preview-media hidden" alt="${escapeHtml(item.name || "")}" draggable="false" /></div>`;
  const img = body.querySelector("img");
  let shownOriginal = false;
  let thumbReady = false;
  let thumbFailed = false;
  let originalFailed = false;

  const failIfNeeded = () => {
    if (token !== state.previewToken || shownOriginal || thumbReady) return;
    if (thumbFailed && (stillOnly || originalFailed)) {
      body.innerHTML = `<p class="muted">预览加载失败，可下载或打开官方页面。</p>`;
    }
  };

  if (!stillOnly && cached.originalUrl) {
    shownOriginal = true;
    showPreviewImage(img, cached.originalUrl);
    enablePreviewZoom();
    previewCurrentReady = Promise.resolve();
    schedulePreviewNeighborPrefetch();
  } else if (cached.stillUrl) {
    thumbReady = true;
    showPreviewImage(img, cached.stillUrl);
    if (stillOnly) enablePreviewZoom();
  }

  if (!( !stillOnly && cached.originalUrl )) {
    ensurePreviewStill(item).then((thumbSrc) => {
      if (token !== state.previewToken || shownOriginal) return;
      thumbReady = true;
      showPreviewImage(img, thumbSrc);
      if (stillOnly) enablePreviewZoom();
    }).catch((err) => {
      if (err && err.name === "AbortError") return;
      if (token !== state.previewToken || shownOriginal) return;
      thumbFailed = true;
      if (stillOnly) {
        ensurePreviewOriginal(item).then((blobSrc) => {
          if (token !== state.previewToken) return;
          shownOriginal = true;
          showPreviewImage(img, blobSrc);
          enablePreviewZoom();
        }).catch(() => {
          originalFailed = true;
          failIfNeeded();
        });
        return;
      }
      failIfNeeded();
    });
  }

  const playBtn = $("btnPlayLive");
  if (playBtn) {
    playBtn.onclick = () => playLivpMotion(item, token);
  }

  if (stillOnly) {
    previewCurrentReady = cached.stillUrl
      ? Promise.resolve()
      : ensurePreviewStill(item).catch(() => {});
    schedulePreviewNeighborPrefetch();
    return;
  }

  if (cached.originalUrl) return;

  previewCurrentReady = ensurePreviewOriginal(item).then((blobSrc) => {
    if (token !== state.previewToken) return blobSrc;
    shownOriginal = true;
    showPreviewImage(img, blobSrc);
    enablePreviewZoom();
    return blobSrc;
  }).catch((err) => {
    if (err && err.name === "AbortError") return;
    if (token !== state.previewToken) return;
    originalFailed = true;
    if (thumbReady) {
      enablePreviewZoom();
      return;
    }
    failIfNeeded();
  });
  schedulePreviewNeighborPrefetch();
}

async function playLivpMotion(item, token) {
  const body = $("previewBody");
  if (token !== state.previewToken) return;
  body.classList.add("preview-image");
  body.innerHTML = `<div class="preview-stage">${previewPlaceholder("正在加载实况视频…")}<video class="preview-media hidden" src="/api/preview/livp-motion?fs_id=${item.fs_id}" controls autoplay></video></div>
    <p><button type="button" id="btnBackStill">返回照片</button></p>`;
  bindPreviewMedia(body.querySelector("video"), token);
  const back = $("btnBackStill");
  if (back) back.onclick = () => openImagePreview(item, token);
}

function bindPreviewMedia(media, token) {
  const body = $("previewBody");
  const finish = (ok) => {
    if (token !== state.previewToken) return;
    const loading = body.querySelector(".preview-loading");
    if (loading) loading.remove();
    if (ok) {
      media.classList.remove("hidden");
    } else {
      media.remove();
      body.insertAdjacentHTML("beforeend", `<p class="muted">预览加载失败，可下载或打开官方页面。</p>`);
    }
  };
  media.addEventListener("load", () => finish(true), { once: true });
  media.addEventListener("loadeddata", () => finish(true), { once: true });
  media.addEventListener("error", () => finish(false), { once: true });
  if (media.tagName === "IMG" && media.complete) finish(media.naturalWidth > 0);
}

async function openPreview(item) {
  clientLog("preview", { path: item.path, fs_id: item.fs_id, name: item.name, ext: item.ext || "" });
  const token = (state.previewToken || 0) + 1;
  state.previewToken = token;
  resetPreviewView();
  previewSiblings(item);
  stashPreviewVideos();
  if (!previewItemLoaded(item.path)) {
    revealPreviewItemInList(item).catch(() => {});
  }
  $("previewMask").classList.remove("hidden");
  $("previewTitle").textContent = `${item.name || item.path}  (${state.previewIndex + 1}/${state.previewList.length})`;
  $("previewOfficial").href = item.official_url || "#";
  $("previewDownload").href = downloadHref(item);
  fillPreviewMeta(item);
  syncPreviewNav(item);
  abortPreviewFetchesExcept(previewKeepIds());
  const body = $("previewBody");
  body.classList.remove("preview-image");
  if (!state.settings.click_preview_enabled) {
    hidePreviewNav();
    body.innerHTML = `<p class="muted">点击预览已关闭。可以直接下载，或打开官方页面。</p>
      <p><a class="btn" href="${downloadHref(item)}">下载文件</a></p>`;
    return;
  }
  const ext = itemExt(item);
  const src = `/api/preview/file?fs_id=${item.fs_id}`;
  if (isImageItem(item)) {
    openImagePreview(item, token);
  } else if (isVideoItem(item) || ["mp4", "webm", "mov", "mkv"].includes(ext) || item.category === 1) {
    mountPreviewVideo(item, token);
    previewCurrentReady = Promise.resolve();
    schedulePreviewNeighborPrefetch();
  } else if (["mp3", "flac", "wav", "aac"].includes(ext) || item.category === 2) {
    hidePreviewNav();
    body.innerHTML = `${previewPlaceholder("正在加载音频…")}<audio class="preview-media hidden" src="${src}" controls></audio>`;
    bindPreviewMedia(body.querySelector("audio"), token);
  } else if (ext === "pdf") {
    hidePreviewNav();
    body.innerHTML = `${previewPlaceholder("正在加载文档…")}<iframe class="preview-media hidden" src="${src}"></iframe>`;
    bindPreviewMedia(body.querySelector("iframe"), token);
  } else if (["txt", "md", "json", "csv", "log"].includes(ext)) {
    hidePreviewNav();
    body.innerHTML = previewPlaceholder("正在加载文本…");
    try {
      const text = await fetch(src).then((r) => r.text());
      if (token !== state.previewToken) return;
      body.innerHTML = `<pre></pre>`;
      body.querySelector("pre").textContent = text.slice(0, 200000);
    } catch (err) {
      if (token !== state.previewToken) return;
      body.innerHTML = `<p class="muted">预览加载失败，可下载或打开官方页面。</p>`;
    }
  } else {
    hidePreviewNav();
    body.innerHTML = `<p>该类型暂不内嵌预览，可下载或打开官方页面。</p><p><a class="btn" href="${downloadHref(item)}">下载文件</a></p>`;
  }
}

function renderCrumb(path) {
  const parts = path === "/" ? ["/"] : ["/", ...path.split("/").filter(Boolean)];
  let acc = "";
  $("fileCrumb").innerHTML = parts.map((p, idx) => {
    acc = idx === 0 ? "/" : `${acc === "/" ? "" : acc}/${p}`.replace("//", "/");
    const current = idx === 0 ? "/" : acc;
    return `<button data-path="${escapeHtml(current)}">${idx === 0 ? "根目录" : escapeHtml(p)}</button>`;
  }).join("");
  $("fileCrumb").querySelectorAll("button").forEach((btn) => {
    btn.onclick = () => navigateDir(btn.dataset.path);
  });
  $("btnFileUp").disabled = path === "/";
}

function findTreeChildren(parent) {
  return [...$("fileTree").querySelectorAll(".tree-children")].find((el) => el.dataset.parent === parent);
}

function findTreeRow(path) {
  return [...$("fileTree").querySelectorAll(".tree-row")].find((el) => el.dataset.path === path);
}

function highlightTree(path) {
  $("fileTree").querySelectorAll(".tree-row").forEach((row) => {
    row.classList.toggle("current", row.dataset.path === path);
  });
}

function treeRowHtml(path, name, hasChildren) {
  return `<div class="tree-row ${hasChildren ? "has-children" : "leaf"}" data-path="${escapeHtml(path)}">
    <button class="tree-twist" type="button" data-path="${escapeHtml(path)}" ${hasChildren ? "" : "disabled"} aria-label="${hasChildren ? "展开或折叠" : "无子目录"}">
      <span class="tree-chevron"></span>
    </button>
    <span class="tree-folder" aria-hidden="true"></span>
    <span class="tree-label">${escapeHtml(name)}</span>
  </div>`;
}

function setTreeExpanded(path, expanded) {
  const row = findTreeRow(path);
  const kids = findTreeChildren(path);
  if (row) row.classList.toggle("expanded", !!expanded);
  if (kids) kids.hidden = !expanded;
}

async function toggleTreeNode(path, forceExpand) {
  const row = findTreeRow(path);
  const kids = findTreeChildren(path);
  if (!row || !kids || row.classList.contains("leaf")) return;
  const expand = forceExpand == null ? kids.hidden : !!forceExpand;
  if (expand && kids.dataset.loaded !== "1") await loadTreeNodes(path, kids);
  setTreeExpanded(path, expand);
}

function bindTreeRows(root) {
  root.querySelectorAll(".tree-twist").forEach((btn) => {
    btn.onclick = async (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      await toggleTreeNode(btn.dataset.path);
    };
  });
  root.querySelectorAll(".tree-row").forEach((row) => {
    row.onclick = (ev) => {
      if (ev.target.closest(".tree-twist")) return;
      navigateDir(row.dataset.path);
    };
  });
}

async function loadTreeNodes(path, container) {
  const data = await api(`/api/browse/dirs?path=${encodeURIComponent(path)}`);
  const items = data.items || [];
  container.dataset.loaded = "1";
  container.dataset.parent = path;
  container.innerHTML = items.map((item) => `
    <div class="tree-node">
      ${treeRowHtml(item.path, item.name, Number(item.dir_count || 0) > 0)}
      <div class="tree-children" data-parent="${escapeHtml(item.path)}" hidden></div>
    </div>`).join("");
  const row = findTreeRow(path);
  if (row && !items.length) {
    row.classList.remove("has-children", "expanded");
    row.classList.add("leaf");
    const twist = row.querySelector(".tree-twist");
    if (twist) twist.disabled = true;
  }
  bindTreeRows(container);
}

async function rebuildTree() {
  $("fileTree").innerHTML = `<div class="tree-node root-node">
    ${treeRowHtml("/", "根目录", true)}
    <div class="tree-children" data-parent="/"></div>
  </div>`;
  bindTreeRows($("fileTree"));
  await loadTreeNodes("/", $("fileTree").querySelector(".tree-children"));
  setTreeExpanded("/", true);
  state.treeReady = true;
}

async function expandTreeTo(path) {
  if (state.settings.browse_mode !== "tree") return;
  $("fileLayout").classList.add("with-tree");
  $("fileTree").classList.remove("hidden");
  if (!state.treeReady) await rebuildTree();
  const chain = ancestorPaths(path);
  for (let i = 0; i < chain.length - 1; i += 1) {
    const parent = chain[i];
    const child = chain[i + 1];
    const container = findTreeChildren(parent);
    if (!container) break;
    setTreeExpanded(parent, true);
    if (container.dataset.loaded !== "1") await loadTreeNodes(parent, container);
    if (!findTreeRow(child) && child !== "/") break;
  }
  const currentKids = findTreeChildren(path);
  if (currentKids) {
    if (currentKids.dataset.loaded !== "1") await loadTreeNodes(path, currentKids);
    if (currentKids.children.length) setTreeExpanded(path, true);
  }
  highlightTree(path);
  const current = findTreeRow(path);
  if (current) current.scrollIntoView({ block: "nearest" });
}

async function navigateDir(path) {
  clientLog("navigate", { path: path || "/" });
  state.filePath = path || "/";
  if (state.locatePath && state.locatePath !== state.filePath && parentPath(state.locatePath) !== state.filePath) {
    state.locatePath = "";
  }
  showView("files");
  await loadFiles(true);
}

function pageLimit() {
  return Number($("pageSizeInput").value || state.settings.page_size || 100);
}

function prefetchKey(parts) {
  return parts.map((part) => String(part ?? "")).join("\0");
}

function clearPrefetch(bucket) {
  state.prefetch[bucket] = null;
}

function startPrefetch(bucket, key, loader) {
  const current = state.prefetch[bucket];
  if (current && current.key === key) return current.promise;
  const entry = { key, data: null, promise: null };
  entry.promise = loader().then((data) => {
    if (state.prefetch[bucket] === entry) {
      entry.data = data;
      prefetchThumbs(data.items || []);
    }
    return data;
  }).catch((err) => {
    if (state.prefetch[bucket] === entry) state.prefetch[bucket] = null;
    throw err;
  });
  state.prefetch[bucket] = entry;
  return entry.promise;
}

async function takePrefetch(bucket, key, loader) {
  const current = state.prefetch[bucket];
  if (current && current.key === key) {
    state.prefetch[bucket] = null;
    if (current.data) return current.data;
    try {
      return await current.promise;
    } catch {
      return loader();
    }
  }
  return loader();
}

function browseUrl(path, offset, limit, sort, order, focus, noSync = false) {
  return `/api/browse?path=${encodeURIComponent(path)}&offset=${offset}&limit=${limit}&sort=${sort}&order=${order}&focus=${encodeURIComponent(focus || "")}${noSync ? "&no_sync=1" : ""}`;
}

async function refreshTreeBranch(path, forceRebuild = false) {
  if (state.settings.browse_mode !== "tree") return;
  try {
    if (forceRebuild || !state.treeReady) {
      state.treeReady = false;
      await expandTreeTo(path);
      return;
    }
    const container = findTreeChildren(path);
    if (container && container.dataset.loaded === "1") {
      await loadTreeNodes(path, container);
      highlightTree(state.filePath);
    }
  } catch {}
}

function clearSilentSyncTimer() {
  if (state.silentSyncTimer) {
    clearTimeout(state.silentSyncTimer);
    state.silentSyncTimer = null;
  }
}

function scheduleSilentDirCheck(targetPath, attempt = 0) {
  clearSilentSyncTimer();
  const delay = attempt === 0 ? 1200 : 1500;
  state.silentSyncTimer = setTimeout(async () => {
    state.silentSyncTimer = null;
    if (state.view !== "files" || state.filePath !== targetPath) return;
    try {
      const res = await api(`/api/sync/dir-status?path=${encodeURIComponent(targetPath)}`);
      if (state.view !== "files" || state.filePath !== targetPath) return;
      if (res.status === "running" && attempt < 2) {
        scheduleSilentDirCheck(targetPath, attempt + 1);
        return;
      }
      if (!res.updated) return;
      if (res.dir_missing && res.redirect_path) {
        state.filePath = res.redirect_path;
        state.fileSelected.clear();
        await refreshTreeBranch(state.filePath, true);
        await loadFiles(true, { noSync: true });
        toast(`当前目录在网盘已变更，已定位到 ${state.filePath}`);
        return;
      }
      if (state.fileSelected.size > 0) {
        toast("检测到当前目录有更新，可点击「刷新当前目录」同步");
        return;
      }
      await refreshTreeBranch(targetPath, false);
      await loadFiles(true, { noSync: true });
      toast("检测到当前目录有更新，已自动刷新");
    } catch {}
  }, delay);
}

function prefetchNextFiles(hasMore) {
  if (!hasMore) {
    clearPrefetch("files");
    return;
  }
  const limit = pageLimit();
  const sort = state.fileSort || "name";
  const order = state.fileOrder || "asc";
  const offset = state.fileOffset;
  const key = prefetchKey([state.filePath, offset, limit, sort, order, ""]);
  startPrefetch("files", key, () => api(browseUrl(state.filePath, offset, limit, sort, order, "")));
}

async function loadFiles(reset, options = {}) {
  const token = (state.fileLoadToken || 0) + 1;
  state.fileLoadToken = token;
  if (reset) {
    state.fileOffset = 0;
    state.fileItems = [];
    state.fileHasMore = false;
    clearPrefetch("files");
    resetPreviewExtra();
    resetThumbLoads();
  }
  const limit = pageLimit();
  const sort = state.fileSort || "name";
  const order = state.fileOrder || "asc";
  renderCrumb(state.filePath);
  $("fileOfficial").href = `https://pan.baidu.com/disk/main#/index?category=all&path=${encodeURIComponent(state.filePath)}`;
  $("fileLayout").classList.toggle("with-tree", state.settings.browse_mode === "tree");
  $("fileTree").classList.toggle("hidden", state.settings.browse_mode !== "tree");
  const treeTask = reset && state.settings.browse_mode === "tree" ? expandTreeTo(state.filePath) : Promise.resolve();
  const focus = options.focus || "";
  const noSync = !!options.noSync;
  const offset = reset && !focus ? 0 : state.fileOffset;
  const key = prefetchKey([state.filePath, offset, limit, sort, order, focus]);
  const cached = !reset && !focus && state.prefetch.files && state.prefetch.files.key === key && state.prefetch.files.data;
  if (!cached) $("fileHint").textContent = `正在加载 ${state.filePath} …`;
  const data = await takePrefetch("files", key, () => api(browseUrl(state.filePath, offset, limit, sort, order, focus, noSync)));
  if (token !== state.fileLoadToken) return;
  const incoming = data.items || [];
  if (focus) {
    state.fileItems = incoming;
    state.fileOffset = Number(data.offset || 0) + state.fileItems.length;
  } else {
    state.fileItems = reset ? incoming : state.fileItems.concat(incoming);
    state.fileOffset = state.fileItems.length;
  }
  const append = !reset && !focus;
  const paint = () => renderFileItems(state.fileItems, "filePane", { keepScroll: !reset, append, added: incoming });
  const scrollSnap = reset ? null : keepScrollDuring(paint);
  if (reset) paint();
  if (scrollSnap) restoreScroll(scrollSnap);
  $("fileHint").textContent = `${state.filePath} ｜ 已显示 ${state.fileItems.length} / ${data.total} ｜ 目录 ${data.dir_total} ｜ 文件 ${data.file_total}`;
  state.fileHasMore = !!data.has_more;
  setMoreButtons(["btnLoadMore", "btnLoadMoreTop"], !!data.has_more);
  prefetchNextFiles(!!data.has_more);
  treeTask.catch(() => {});
  saveBrowseSession();
  if (reset && !noSync && data.silent_check) {
    scheduleSilentDirCheck(state.filePath);
  } else if (reset) {
    clearSilentSyncTimer();
  }
  api("/api/recents", { method: "POST", body: JSON.stringify({ path: state.filePath, name: state.filePath.split("/").pop() || "/", isdir: true }) })
    .then(() => loadQuickLists())
    .catch(() => {});
}

function setMoreButtons(ids, visible) {
  ids.forEach((id) => {
    if ($(id)) $(id).classList.toggle("hidden", !visible);
  });
}

function captureScroll() {
  return {
    x: window.scrollX,
    y: window.scrollY,
    panes: ["filePane", "searchPane", "photoPane", "fileTree"].map((id) => {
      const el = $(id);
      return el ? { id, top: el.scrollTop, left: el.scrollLeft } : null;
    }).filter(Boolean),
  };
}

function restoreScroll(snap) {
  if (!snap) return;
  const apply = () => {
    window.scrollTo(snap.x, snap.y);
    snap.panes.forEach(({ id, top, left }) => {
      const el = $(id);
      if (!el) return;
      el.scrollTop = top;
      el.scrollLeft = left;
    });
  };
  apply();
  requestAnimationFrame(apply);
}

function keepScrollDuring(render) {
  const snap = captureScroll();
  if (document.activeElement && typeof document.activeElement.blur === "function") {
    document.activeElement.blur();
  }
  render();
  restoreScroll(snap);
  return snap;
}

function searchParams(offset, limit) {
  const params = new URLSearchParams({
    q: $("advQ").value.trim(),
    mode: $("advMode").value,
    path: $("advPath").value.trim() || "/",
    ext: $("advExt").value.trim(),
    sort: $("advSort").value,
    order: "desc",
    offset: String(offset),
    limit: String(limit),
  });
  if ($("advCategory").value) params.set("category", $("advCategory").value);
  if ($("advMin").value) params.set("min_size", String(Math.round(Number($("advMin").value) * 1024 * 1024)));
  if ($("advMax").value) params.set("max_size", String(Math.round(Number($("advMax").value) * 1024 * 1024)));
  if ($("advFrom").value) params.set("mtime_from", String(Math.floor(new Date($("advFrom").value).getTime() / 1000)));
  if ($("advTo").value) params.set("mtime_to", String(Math.floor(new Date($("advTo").value).getTime() / 1000) + 86399));
  return params;
}

function prefetchNextSearch(hasMore) {
  if (!hasMore) {
    clearPrefetch("search");
    return;
  }
  const limit = pageLimit();
  const offset = state.searchOffset;
  const params = searchParams(offset, limit);
  const key = prefetchKey([params.toString()]);
  startPrefetch("search", key, () => api(`/api/search/advanced?${params.toString()}`));
}

async function runSearch(reset) {
  if (reset) {
    state.searchOffset = 0;
    state.searchItems = [];
    state.searchHasMore = false;
    clearPrefetch("search");
    resetPreviewExtra();
  }
  const limit = pageLimit();
  const params = searchParams(state.searchOffset, limit);
  const key = prefetchKey([params.toString()]);
  const cached = !reset && state.prefetch.search && state.prefetch.search.key === key && state.prefetch.search.data;
  if (!cached) $("searchHint").textContent = "正在搜索…";
  const data = await takePrefetch("search", key, () => api(`/api/search/advanced?${params.toString()}`));
  const incoming = data.items || [];
  state.searchItems = reset ? incoming : state.searchItems.concat(incoming);
  state.searchOffset = state.searchItems.length;
  const paint = () => renderFileItems(state.searchItems, "searchPane", { keepScroll: !reset, append: !reset, added: incoming });
  const scrollSnap = reset ? null : keepScrollDuring(paint);
  if (reset) paint();
  if (scrollSnap) restoreScroll(scrollSnap);
  $("searchHint").textContent = `共 ${data.total} 条，已显示 ${state.searchItems.length}`;
  state.searchHasMore = !!data.has_more;
  setMoreButtons(["btnSearchMore", "btnSearchMoreTop"], !!data.has_more);
  prefetchNextSearch(!!data.has_more);
}

async function loadSettings() {
  const data = await refreshStatus();
  applySettings(data.auth || {});
  $("setPageSize").value = state.settings.page_size;
  $("setListMode").value = state.settings.list_mode;
  $("setBrowseMode").value = state.settings.browse_mode;
  renderThemePicker();
  applyTheme(state.settings.theme);
  $("setSync").checked = !!state.settings.sync_enabled;
  if ($("setBrowseSilentSync")) $("setBrowseSilentSync").checked = state.settings.browse_silent_sync !== false;
  $("setSyncMin").value = state.settings.sync_interval_min;
  if ($("setApiLog")) $("setApiLog").checked = state.settings.api_log_enabled !== false;
  const sync = await api("/api/sync/status");
  $("syncHint").textContent = sync.message || "尚未执行增量更新";
}

async function setListPreview(enabled) {
  state.settings.list_preview_enabled = !!enabled;
  syncPreviewToggles();
  await persistPreviewSettings();
  if (state.view === "files") rerenderFilePane();
  if (state.view === "search") renderFileItems(state.searchItems, "searchPane");
  if (state.view === "photos") await loadPhotos(true);
}

async function setClickPreview(enabled) {
  state.settings.click_preview_enabled = !!enabled;
  syncPreviewToggles();
  await persistPreviewSettings();
}

$("btnBrowseFolder").onclick = () => { state.settings.browse_mode = "folder"; syncModeButtons(); persistBrowseSettings(); loadFiles(true); };
$("btnBrowseTree").onclick = () => { state.settings.browse_mode = "tree"; state.treeReady = false; syncModeButtons(); persistBrowseSettings(); loadFiles(true); };
function rerenderFilePane() {
  const pane = $("filePane");
  const mode = state.settings.list_mode;
  const gallery = pane && pane.querySelector(".gallery");
  const galleryMode = pane && (pane.classList.contains("mode-thumb") || pane.classList.contains("mode-large"));
  if (gallery && galleryMode && (mode === "thumb" || mode === "large")) {
    pane.className = `file-pane mode-${mode}`;
    gallery.classList.toggle("large", mode === "large");
    fillThumbs(state.fileItems);
  } else {
    renderFileItems(state.fileItems, "filePane");
  }
  const pref = state.prefetch.files;
  if (pref && pref.data) prefetchThumbs(pref.data.items || []);
}
$("btnModeList").onclick = () => { state.settings.list_mode = "list"; syncModeButtons(); persistBrowseSettings(); rerenderFilePane(); };
$("btnModeThumb").onclick = () => { state.settings.list_mode = "thumb"; syncModeButtons(); persistBrowseSettings(); rerenderFilePane(); };
$("btnModeLarge").onclick = () => { state.settings.list_mode = "large"; syncModeButtons(); persistBrowseSettings(); rerenderFilePane(); };
$("listPreviewToggle").onchange = () => setListPreview($("listPreviewToggle").checked);
$("clickPreviewToggle").onchange = () => setClickPreview($("clickPreviewToggle").checked);
$("photoListPreviewToggle").onchange = () => setListPreview($("photoListPreviewToggle").checked);
$("photoClickPreviewToggle").onchange = () => setClickPreview($("photoClickPreviewToggle").checked);
$("pageSizeInput").onchange = () => {
  state.settings.page_size = Math.max(20, Math.min(500, Number($("pageSizeInput").value || 100)));
  $("pageSizeInput").value = state.settings.page_size;
  persistBrowseSettings();
  if (state.view === "photos") loadPhotos(true);
  else loadFiles(true);
};
function backToTop() {
  window.scrollTo({ top: 0, behavior: "smooth" });
  ["filePane", "photoPane", "searchPane", "fileTree"].forEach((id) => {
    const el = $(id);
    if (el) el.scrollTop = 0;
  });
}
$("btnLoadMore").onclick = () => loadFiles(false);
$("btnLoadMoreTop").onclick = () => loadFiles(false);
$("btnFileTop").onclick = backToTop;
$("btnFileUp").onclick = () => { if (state.filePath !== "/") navigateDir(parentPath(state.filePath)); };
$("btnTreeUp").onclick = () => { if (state.path !== "/") { state.path = parentPath(state.path); loadTree(); } };
$("btnAdvSearch").onclick = () => runSearch(true);
$("btnSearchMore").onclick = () => runSearch(false);
$("btnSearchMoreTop").onclick = () => runSearch(false);
$("btnClosePreview").onclick = closePreview;
$("btnZoomIn").onclick = () => setPreviewScale(previewView.scale * 1.25);
$("btnZoomOut").onclick = () => setPreviewScale(previewView.scale / 1.25);
$("btnZoomReset").onclick = () => setPreviewScale(1);
$("previewBody").addEventListener("wheel", (ev) => {
  if (!previewView.enabled || !ev.target.closest(".preview-stage")) return;
  ev.preventDefault();
  const factor = ev.deltaY < 0 ? 1.15 : 1 / 1.15;
  setPreviewScale(previewView.scale * factor, ev.clientX, ev.clientY);
}, { passive: false });
$("previewBody").addEventListener("click", (ev) => {
  if (!previewView.enabled || previewView.scale !== 1) return;
  if (!ev.target.closest(".preview-stage")) return;
  setPreviewScale(2, ev.clientX, ev.clientY);
});
$("previewBody").addEventListener("pointerdown", (ev) => {
  const stage = ev.target.closest(".preview-stage");
  if (!stage || !previewView.enabled || previewView.scale <= 1 || ev.button !== 0) return;
  previewView.dragging = true;
  previewView.lastX = ev.clientX;
  previewView.lastY = ev.clientY;
  stage.setPointerCapture(ev.pointerId);
  applyPreviewTransform();
});
$("previewBody").addEventListener("pointermove", (ev) => {
  if (!previewView.dragging) return;
  previewView.x += ev.clientX - previewView.lastX;
  previewView.y += ev.clientY - previewView.lastY;
  previewView.lastX = ev.clientX;
  previewView.lastY = ev.clientY;
  applyPreviewTransform();
});
$("previewBody").addEventListener("pointerup", () => {
  if (!previewView.dragging) return;
  previewView.dragging = false;
  applyPreviewTransform();
});
$("previewBody").addEventListener("pointercancel", () => {
  previewView.dragging = false;
  applyPreviewTransform();
});
$("previewMask").addEventListener("click", (ev) => {
  if (ev.target === $("previewMask")) closePreview();
});
$("fileOpMask").addEventListener("click", (ev) => {
  if (ev.target === $("fileOpMask")) closeFileOp();
});
document.addEventListener("keydown", (ev) => {
  if (fileOpOpen() && ev.key === "Escape") {
    ev.preventDefault();
    closeFileOp();
    return;
  }
  if ($("previewMask").classList.contains("hidden")) return;
  if (ev.key === "Escape") closePreview();
  if (ev.key === "ArrowLeft") {
    ev.preventDefault();
    stepPreview(-1);
  }
  if (ev.key === "ArrowRight") {
    ev.preventDefault();
    stepPreview(1);
  }
});
$("btnSaveSettings").onclick = async () => {
  try {
    const payload = {
      list_preview_enabled: $("setListPreview").checked,
      click_preview_enabled: $("setClickPreview").checked,
      page_size: Number($("setPageSize").value || 100),
      list_mode: $("setListMode").value,
      browse_mode: $("setBrowseMode").value,
      sync_enabled: $("setSync").checked,
      browse_silent_sync: $("setBrowseSilentSync") ? $("setBrowseSilentSync").checked : true,
      sync_interval_min: Number($("setSyncMin").value || 30),
      api_log_enabled: $("setApiLog") ? $("setApiLog").checked : true,
      theme: state.settings.theme || "qianning",
    };
    const data = await api("/api/settings", { method: "POST", body: JSON.stringify(payload) });
    applySettings(data.settings || {});
    toast("设置已保存");
  } catch (err) { toast(err.message); }
};

function renderRecentList(items) {
  const list = $("recentList");
  const clearBtn = $("btnClearRecents");
  if (clearBtn) clearBtn.classList.toggle("hidden", !items.length);
  if (!items.length) {
    list.innerHTML = `<span class="muted">暂无记录</span>`;
    return;
  }
  list.innerHTML = items.map((x) => `
    <span class="recent-item">
      <button type="button" class="recent-jump" data-jump="${escapeHtml(x.path)}" data-isdir="${x.isdir}" title="${escapeHtml(x.path)}">${escapeHtml(x.name)}</button>
      <button type="button" class="recent-del" data-del-recent="${escapeHtml(x.path)}" title="删除这条记录" aria-label="删除这条记录">×</button>
    </span>
  `).join("");
}

async function loadQuickLists() {
  try {
    const [fav, recent] = await Promise.all([api("/api/favorites"), api("/api/recents")]);
    $("favList").innerHTML = (fav.items || []).map((x) => `<button data-jump="${escapeHtml(x.path)}" data-isdir="${x.isdir}">${escapeHtml(x.name)}</button>`).join("") || `<span class="muted">暂无收藏</span>`;
    renderRecentList(recent.items || []);
    document.querySelectorAll("#favList [data-jump]").forEach((btn) => {
      btn.onclick = () => jumpToPath(btn.dataset.jump, btn.dataset.isdir === "1" || btn.dataset.isdir === "true");
    });
  } catch (err) {
    toast(err.message);
  }
}

function jumpToPath(path, isdir) {
  state.settings.browse_mode = "tree";
  state.treeReady = false;
  state.locatePath = isdir ? "" : path;
  state.filePath = isdir ? path : parentPath(path);
  showView("files");
  loadFiles(true, { focus: isdir ? "" : path }).then(() => {
    if (!isdir) {
      const item = findListedItem(path);
      if (item && state.settings.click_preview_enabled) openPreview(item);
    }
  });
}

function highlightLocatedItem(path) {
  const pane = $("filePane");
  if (!pane) return;
  pane.querySelectorAll(".located").forEach((el) => el.classList.remove("located"));
  const el = [...pane.querySelectorAll("[data-path]")].find((node) => node.dataset.path === path);
  if (!el) return;
  el.classList.add("located");
  el.scrollIntoView({ block: "nearest" });
}

async function locateInTree(path) {
  try {
    const item = await api(`/api/item?path=${encodeURIComponent(path)}`);
    const dir = item.isdir ? item.path : (item.parent || parentPath(item.path));
    const onFiles = state.view === "files";
    state.locatePath = item.path;
    if (state.settings.browse_mode !== "tree") {
      state.settings.browse_mode = "tree";
      syncModeButtons();
    }
    showView("files");
    $("fileLayout").classList.add("with-tree");
    $("fileTree").classList.remove("hidden");
    if (!state.treeReady) await rebuildTree();
    await expandTreeTo(dir);
    if (!onFiles) {
      state.filePath = dir;
      await loadFiles(true, { focus: item.isdir ? "" : item.path });
      return;
    }
    highlightLocatedItem(item.path);
  } catch (err) {
    toast(err.message);
  }
}

async function copyPaths(paths) {
  const list = (paths || []).filter(Boolean);
  const text = (list.length ? list : [state.filePath]).join("\n");
  await navigator.clipboard.writeText(text);
  toast("路径已复制");
}

function fileOpMask() {
  return $("fileOpMask");
}

function closeFileOp() {
  const mask = fileOpMask();
  if (mask) mask.classList.add("hidden");
}

function fileOpOpen() {
  const mask = fileOpMask();
  return !!(mask && !mask.classList.contains("hidden"));
}

function itemBaseName(path) {
  return String(path || "").split("/").pop() || path || "";
}

function defaultMoveDest(paths) {
  if (state.view === "files" && state.filePath) return state.filePath;
  const first = (paths || [])[0];
  return first ? parentPath(first) : "/";
}

function moveDestBlocked(paths, dest) {
  return (paths || []).some((path) => dest === path || dest.startsWith(`${path}/`));
}

function moveDestUnchanged(paths, dest) {
  return (paths || []).every((path) => parentPath(path) === dest);
}

async function refreshAfterFileOp() {
  if (state.view === "photos") await loadPhotos(true);
  else if (state.view === "search") await runSearch(true);
  else await loadFiles(true);
}

async function movePaths(paths) {
  const list = (paths || []).filter(Boolean);
  if (!list.length) return toast("请先勾选文件或目录");
  openMoveDialog(list);
}

async function renamePaths(paths) {
  const list = (paths || []).filter(Boolean);
  if (!list.length) return toast("请先勾选文件或目录");
  openRenameDialog(list);
}

function openMoveDialog(paths) {
  const card = $("fileOpCard");
  const mask = fileOpMask();
  if (!card || !mask) return;
  let dest = defaultMoveDest(paths);
  const names = paths.map((path) => itemBaseName(path));
  card.innerHTML = `
    <h2>移动 ${paths.length} 项</h2>
    <p class="file-op-lead">选择目标文件夹，然后移动到该位置。</p>
    <div class="file-op-list">${names.map((name) => `<div>${escapeHtml(name)}</div>`).join("")}</div>
    <div class="file-op-crumb" id="moveCrumb"></div>
    <div class="row" style="margin:0 0 8px">
      <button type="button" id="btnMoveUp">上级目录</button>
    </div>
    <div class="file-op-dirs" id="moveDirList"><p class="muted">正在读取目录…</p></div>
    <p class="file-op-dest">将移动到 <b id="moveDestLabel">${escapeHtml(dest)}</b></p>
    <p class="file-op-error" id="moveError"></p>
    <div class="file-op-actions">
      <button type="button" id="btnMoveCancel">取消</button>
      <button type="button" class="primary" id="btnMoveConfirm">移动到此处</button>
    </div>`;
  mask.classList.remove("hidden");

  const setError = (text) => {
    if ($("moveError")) $("moveError").textContent = text || "";
  };
  const syncConfirm = () => {
    const blocked = moveDestBlocked(paths, dest);
    const unchanged = moveDestUnchanged(paths, dest);
    $("btnMoveConfirm").disabled = blocked || unchanged;
    if (blocked) setError("不能移动到所选目录自身或其子目录中");
    else if (unchanged) setError("这些项目已经在当前目录中");
    else setError("");
    $("btnMoveUp").disabled = dest === "/";
    $("moveDestLabel").textContent = dest;
  };
  const renderCrumb = () => {
    const parts = dest === "/" ? ["/"] : ["/", ...dest.split("/").filter(Boolean)];
    let acc = "";
    $("moveCrumb").innerHTML = parts.map((part, idx) => {
      acc = idx === 0 ? "/" : `${acc === "/" ? "" : acc}/${part}`.replace("//", "/");
      const current = idx === 0 ? "/" : acc;
      return `<button type="button" data-move-path="${escapeHtml(current)}">${idx === 0 ? "根目录" : escapeHtml(part)}</button>`;
    }).join("<span class='muted'>/</span>");
    $("moveCrumb").querySelectorAll("[data-move-path]").forEach((btn) => {
      btn.onclick = () => loadMoveDir(btn.dataset.movePath);
    });
  };
  const loadMoveDir = async (path) => {
    dest = path || "/";
    renderCrumb();
    syncConfirm();
    $("moveDirList").innerHTML = `<p class="muted">正在读取目录…</p>`;
    try {
      const data = await api(`/api/browse/dirs?path=${encodeURIComponent(dest)}`);
      const items = data.items || [];
      $("moveDirList").innerHTML = items.map((item) => `
        <button type="button" class="file-op-dir" data-move-path="${escapeHtml(item.path)}">
          <span class="file-glyph kind-folder">${FILE_GLYPHS.folder}</span>
          <span>${escapeHtml(item.name)}</span>
        </button>`).join("") || `<p class="muted">这个目录里没有子文件夹</p>`;
      $("moveDirList").querySelectorAll("[data-move-path]").forEach((btn) => {
        btn.onclick = () => loadMoveDir(btn.dataset.movePath);
        btn.ondblclick = () => loadMoveDir(btn.dataset.movePath);
      });
    } catch (err) {
      $("moveDirList").innerHTML = `<p class="muted">${escapeHtml(err.message)}</p>`;
    }
  };

  $("btnMoveCancel").onclick = closeFileOp;
  $("btnMoveUp").onclick = () => { if (dest !== "/") loadMoveDir(parentPath(dest)); };
  $("btnMoveConfirm").onclick = async () => {
    if (moveDestBlocked(paths, dest) || moveDestUnchanged(paths, dest)) return;
    $("btnMoveConfirm").disabled = true;
    try {
      await api("/api/files/move", { method: "POST", body: JSON.stringify({ paths, dest }) });
      paths.forEach((path) => state.fileSelected.delete(path));
      closeFileOp();
      toast("移动完成");
      await refreshAfterFileOp();
    } catch (err) {
      setError(err.message);
      $("btnMoveConfirm").disabled = false;
    }
  };
  loadMoveDir(dest);
}

function openRenameDialog(paths) {
  const card = $("fileOpCard");
  const mask = fileOpMask();
  if (!card || !mask) return;
  const single = paths.length === 1;
  const current = single ? itemBaseName(paths[0]) : "";
  card.innerHTML = single ? `
    <h2>重命名</h2>
    <p class="file-op-lead">${escapeHtml(current)}</p>
    <div class="file-op-fields">
      <label>新名称<input id="renameName" value="${escapeHtml(current)}" /></label>
    </div>
    <p class="file-op-error" id="renameError"></p>
    <div class="file-op-actions">
      <button type="button" id="btnRenameCancel">取消</button>
      <button type="button" class="primary" id="btnRenameConfirm">重命名</button>
    </div>` : `
    <h2>批量重命名 ${paths.length} 项</h2>
    <p class="file-op-lead">给这些名称统一加上前缀或后缀。</p>
    <div class="file-op-fields">
      <label>前缀<input id="renamePrefix" placeholder="可留空" /></label>
      <label>后缀<input id="renameSuffix" placeholder="可留空" /></label>
    </div>
    <div class="file-op-preview" id="renamePreview"></div>
    <p class="file-op-error" id="renameError"></p>
    <div class="file-op-actions">
      <button type="button" id="btnRenameCancel">取消</button>
      <button type="button" class="primary" id="btnRenameConfirm">重命名</button>
    </div>`;
  mask.classList.remove("hidden");

  const setError = (text) => {
    if ($("renameError")) $("renameError").textContent = text || "";
  };
  const previewBatch = () => {
    if (single) return;
    const prefix = $("renamePrefix").value || "";
    const suffix = $("renameSuffix").value || "";
    $("renamePreview").innerHTML = paths.map((path) => {
      const old = itemBaseName(path);
      const next = `${prefix}${old}${suffix}`;
      return `<div><span class="muted">${escapeHtml(old)}</span><span class="muted">→</span><span>${escapeHtml(next)}</span></div>`;
    }).join("");
  };
  const submit = async () => {
    const payload = { paths };
    if (single) {
      const name = ($("renameName").value || "").trim();
      if (!name) return setError("请输入新名称");
      if (name === current) return setError("名称没有变化");
      if (name.includes("/")) return setError("名称里不能包含 /");
      payload.newname = name;
    } else {
      payload.prefix = $("renamePrefix").value || "";
      payload.suffix = $("renameSuffix").value || "";
      if (!payload.prefix && !payload.suffix) return setError("请填写前缀或后缀");
    }
    $("btnRenameConfirm").disabled = true;
    try {
      await api("/api/files/rename", { method: "POST", body: JSON.stringify(payload) });
      paths.forEach((path) => state.fileSelected.delete(path));
      closeFileOp();
      toast("重命名完成");
      await refreshAfterFileOp();
    } catch (err) {
      setError(err.message);
      $("btnRenameConfirm").disabled = false;
    }
  };

  $("btnRenameCancel").onclick = closeFileOp;
  $("btnRenameConfirm").onclick = submit;
  if (single) {
    const input = $("renameName");
    input.focus();
    const dot = current.lastIndexOf(".");
    if (dot > 0) input.setSelectionRange(0, dot);
    else input.select();
    input.onkeydown = (ev) => {
      if (ev.key === "Enter") {
        ev.preventDefault();
        submit();
      }
    };
  } else {
    previewBatch();
    $("renamePrefix").focus();
    $("renamePrefix").oninput = previewBatch;
    $("renameSuffix").oninput = previewBatch;
    $("renamePrefix").onkeydown = $("renameSuffix").onkeydown = (ev) => {
      if (ev.key === "Enter") {
        ev.preventDefault();
        submit();
      }
    };
  }
}

async function downloadItems(items) {
  const files = (items || []).filter((item) => item && !item.isdir && item.fs_id);
  if (!files.length) return toast("请先勾选要下载的文件。目录暂不支持直接下载。");
  clientLog("download", { count: files.length, paths: files.map((item) => item.path).slice(0, 30) });
  if (files.length > 1) toast("开始逐个下载所选文件，如被浏览器拦截请允许本站下载");
  for (const item of files) {
    const link = document.createElement("a");
    link.href = downloadHref(item);
    link.download = item.name || "download";
    document.body.appendChild(link);
    link.click();
    link.remove();
    await new Promise((resolve) => setTimeout(resolve, 350));
  }
}

function selectedListedItems() {
  return [...state.fileSelected].map((path) => findListedItem(path)).filter(Boolean);
}

function photoUrl(offset, limit) {
  return `/api/photos?group=${state.photoGroup}&offset=${offset}&limit=${limit}`;
}

function prefetchNextPhotos(hasMore) {
  if (!hasMore) {
    clearPrefetch("photos");
    return;
  }
  const limit = Number($("pageSizeInput")?.value || 100);
  const offset = state.photoOffset;
  const key = prefetchKey([state.photoGroup, offset, limit]);
  startPrefetch("photos", key, () => api(photoUrl(offset, limit)));
}

function photoCardHtml(item) {
  return `<div class="gallery-card" data-path="${escapeHtml(item.path)}" data-isdir="0" data-fsid="${item.fs_id}">
          <div class="thumb-cell gallery-fallback" data-fsid="${item.fs_id}">图片</div>
          <div class="dup-path">${escapeHtml(item.name)}</div>
          <div class="dup-dir">${escapeHtml(item.parent)}</div>
          <div class="row">
            <label class="inline"><input type="checkbox" data-select="${escapeHtml(item.path)}" ${state.fileSelected.has(item.path) ? "checked" : ""}> 选</label>
            <a href="${downloadHref(item)}">下载</a>
            <button type="button" data-locate="${escapeHtml(item.path)}">定位</button>
            <button type="button" data-copy-path="${escapeHtml(item.path)}">复制路径</button>
            <button type="button" data-move="${escapeHtml(item.path)}">移动</button>
            <button type="button" data-rename="${escapeHtml(item.path)}">重命名</button>
          </div>
        </div>`;
}

function bindPhotoCards(root) {
  root.querySelectorAll(".gallery-card").forEach((card) => {
    card.onclick = (ev) => {
      if (ev.target.closest("a, input, button")) return;
      if (hasTextSelection()) return;
      openPreview(state.photoItems.find((x) => x.path === card.dataset.path));
    };
  });
  root.querySelectorAll("[data-select]").forEach((box) => {
    box.onchange = () => {
      if (box.checked) state.fileSelected.add(box.dataset.select);
      else state.fileSelected.delete(box.dataset.select);
    };
  });
  root.querySelectorAll("[data-locate]").forEach((btn) => {
    btn.onclick = (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      locateInTree(btn.dataset.locate);
    };
  });
  bindItemOps(root);
}

function renderPhotoItems(items) {
  const groups = {};
  items.forEach((item) => {
    const key = item.group_key || "未分组";
    (groups[key] ||= []).push(item);
  });
  $("photoPane").innerHTML = Object.entries(groups).map(([key, groupItems]) => `
    <section class="photo-group" data-group="${escapeHtml(key)}">
      <h3>${escapeHtml(key)} · ${groupItems.length}</h3>
      <div class="${photoGalleryClass()}">${groupItems.map(photoCardHtml).join("")}</div>
    </section>`).join("") || `<p class="muted">没有图片</p>`;
  bindPhotoCards($("photoPane"));
}

function appendPhotoItems(items) {
  const pane = $("photoPane");
  if (!pane.querySelector(".photo-group") && items.length) {
    renderPhotoItems(state.photoItems);
    return;
  }
  items.forEach((item) => {
    const key = item.group_key || "未分组";
    let section = [...pane.querySelectorAll(".photo-group")].find((el) => el.dataset.group === key);
    if (!section) {
      pane.insertAdjacentHTML("beforeend", `<section class="photo-group" data-group="${escapeHtml(key)}"><h3>${escapeHtml(key)} · 0</h3><div class="${photoGalleryClass()}"></div></section>`);
      section = pane.lastElementChild;
    }
    section.querySelector(".gallery").insertAdjacentHTML("beforeend", photoCardHtml(item));
    const count = section.querySelectorAll(".gallery-card").length;
    section.querySelector("h3").textContent = `${key} · ${count}`;
  });
  bindPhotoCards(pane);
}

async function loadPhotos(reset) {
  if (reset) {
    state.photoOffset = 0;
    state.photoItems = [];
    state.photoHasMore = false;
    clearPrefetch("photos");
    resetPreviewExtra();
    resetThumbLoads();
  }
  const limit = Number($("pageSizeInput")?.value || 100);
  const key = prefetchKey([state.photoGroup, state.photoOffset, limit]);
  const cached = !reset && state.prefetch.photos && state.prefetch.photos.key === key && state.prefetch.photos.data;
  if (!cached) $("photoHint").textContent = "正在加载图片墙…";
  const data = await takePrefetch("photos", key, () => api(photoUrl(state.photoOffset, limit)));
  const incoming = data.items || [];
  state.photoItems = reset ? incoming : state.photoItems.concat(incoming);
  state.photoOffset = state.photoItems.length;
  const paint = () => {
    if (reset) renderPhotoItems(state.photoItems);
    else appendPhotoItems(incoming);
  };
  const scrollSnap = reset ? null : keepScrollDuring(paint);
  if (reset) paint();
  $("photoHint").textContent = `共 ${data.total} 张，已显示 ${state.photoItems.length}，按${state.photoGroup === "dir" ? "目录" : "日期"}分组`;
  state.photoHasMore = !!data.has_more;
  setMoreButtons(["btnPhotoMore", "btnPhotoMoreTop"], !!data.has_more);
  fillThumbs(reset ? state.photoItems : incoming);
  if (scrollSnap) restoreScroll(scrollSnap);
  prefetchNextPhotos(!!data.has_more);
  saveBrowseSession();
}

async function loadRecycle() {
  $("recyclePane").innerHTML = `<p class="muted">正在读取回收站…</p>`;
  const data = await api("/api/recycle?limit=200");
  const items = data.items || [];
  $("recyclePane").innerHTML = `<table class="file-table">
    <tr><th></th><th>名称</th><th>大小</th><th>原路径</th></tr>
    ${items.map((item) => `<tr>
      <td><input type="checkbox" data-fsid="${item.fs_id}"></td>
      <td>${escapeHtml(item.name)}</td>
      <td>${fmtBytes(item.size)}</td>
      <td class="dup-path">${escapeHtml(item.path)}</td>
    </tr>`).join("") || `<tr><td colspan="4" class="muted">回收站是空的</td></tr>`}
  </table>`;
  state.recycleSelected = new Set();
  $("recyclePane").querySelectorAll("input[type=checkbox]").forEach((box) => {
    box.onchange = () => {
      if (box.checked) state.recycleSelected.add(Number(box.dataset.fsid));
      else state.recycleSelected.delete(Number(box.dataset.fsid));
    };
  });
}

async function loadLogs() {
  const kind = $("logKind").value;
  const data = await api(`/api/logs?limit=500&kind=${encodeURIComponent(kind)}`);
  table($("logTable"), [
    { title: "时间", render: (r) => fmtTime(r.ts) },
    { title: "类型", key: "kind" },
    { title: "动作", key: "action" },
    { title: "路径", key: "path" },
    { title: "详情", key: "detail" },
    { title: "IP", key: "ip" },
    { title: "请求", key: "request_id" },
  ], data.items || []);
}

async function loadSysLogs() {
  const action = $("sysLogAction").value;
  const data = await api(`/api/sys-logs?limit=500&action=${encodeURIComponent(action)}`);
  table($("sysLogTable"), [
    { title: "时间", render: (r) => fmtTime(r.ts) },
    { title: "类型", key: "kind" },
    { title: "动作", key: "action" },
    { title: "路径", key: "path" },
    { title: "详情", key: "detail" },
    { title: "耗时", render: (r) => (r.duration_ms == null ? "" : `${r.duration_ms} ms`) },
  ], data.items || []);
}

function prettyJson(value) {
  try {
    return JSON.stringify(value ?? null, null, 2);
  } catch (err) {
    return String(value ?? "");
  }
}

function apiLogDurationClass(item) {
  if (!item.ok) return "fail";
  if (Number(item.duration_ms || 0) >= 1000) return "slow";
  return "";
}

async function loadApiLogs() {
  const params = new URLSearchParams({
    limit: "200",
    source: $("apiLogSource").value,
    status: $("apiLogStatus").value,
    q: $("apiLogQuery").value.trim(),
    min_ms: String(Number($("apiLogMinMs").value || 0)),
  });
  const data = await api(`/api/api-logs?${params.toString()}`);
  const summary = data.summary || {};
  $("apiLogSummary").innerHTML = [
    ["记录", summary.count || 0],
    ["失败", summary.fail || 0],
    ["平均耗时", `${summary.avg_ms || 0} ms`],
    ["最慢", summary.max_ms ? `${summary.max_ms} ms` : "-"],
  ].map(([label, value]) => `<div class="stat"><span class="muted">${label}</span><b>${escapeHtml(String(value))}</b></div>`).join("");
  $("apiLogHint").textContent = data.enabled === false
    ? "接口日志当前已关闭。打开设置里的开关后，才会继续记录新的请求。"
    : (summary.slowest ? `当前最慢：${summary.slowest}` : "点一条记录可展开请求和回包。");
  const items = data.items || [];
  const maxMs = Math.max(...items.map((item) => Number(item.duration_ms || 0)), 1);
  $("apiLogList").innerHTML = items.map((item, idx) => {
    const width = Math.max(4, Math.round((Number(item.duration_ms || 0) / maxMs) * 100));
    return `<article class="api-log-item ${apiLogDurationClass(item)}" data-api-log="${idx}">
      <button type="button" class="api-log-head">
        <span>${escapeHtml(item.ts || "")}</span>
        <span>${item.source === "baidu" ? "百度" : "本站"}</span>
        <span>${escapeHtml(item.method || "")}</span>
        <span class="api-log-name" title="${escapeHtml(item.name || "")}">${escapeHtml(item.name || "")}</span>
        <span>${escapeHtml(String(item.status ?? ""))}</span>
        <span>
          <span class="api-log-bar"><i style="width:${width}%"></i></span>
          ${escapeHtml(String(item.duration_ms || 0))} ms
        </span>
      </button>
      <div class="api-log-detail">
        <div>
          <h3>请求 ${escapeHtml(item.request_id || "")}</h3>
          <pre>${escapeHtml(prettyJson(item.request))}</pre>
        </div>
        <div>
          <h3>回包${item.error ? ` · ${escapeHtml(item.error)}` : ""}</h3>
          <pre>${escapeHtml(prettyJson(item.response))}</pre>
        </div>
      </div>
    </article>`;
  }).join("") || `<p class="muted">暂无接口日志</p>`;
  $("apiLogList").querySelectorAll(".api-log-head").forEach((btn) => {
    btn.onclick = () => btn.parentElement.classList.toggle("open");
  });
}

$("recentList").onclick = async (ev) => {
  const del = ev.target.closest("[data-del-recent]");
  if (del) {
    ev.preventDefault();
    ev.stopPropagation();
    try {
      await api("/api/recents/delete", { method: "POST", body: JSON.stringify({ path: del.dataset.delRecent }) });
      await loadQuickLists();
    } catch (err) {
      toast(err.message);
    }
    return;
  }
  const jump = ev.target.closest("[data-jump]");
  if (jump) jumpToPath(jump.dataset.jump, jump.dataset.isdir === "1" || jump.dataset.isdir === "true");
};
$("btnClearRecents").onclick = async () => {
  try {
    await api("/api/recents/clear", { method: "POST", body: JSON.stringify({}) });
    toast("已清空最近访问");
    await loadQuickLists();
  } catch (err) {
    toast(err.message);
  }
};
$("btnRefreshDir").onclick = async () => {
  const btn = $("btnRefreshDir");
  const target = state.filePath || "/";
  const original = btn.textContent;
  btn.disabled = true;
  btn.textContent = "正在刷新…";
  clearSilentSyncTimer();
  try {
    const data = await api("/api/sync/dir", { method: "POST", body: JSON.stringify({ path: target }) });
    if (data.dir_missing && data.redirect_path) {
      state.filePath = data.redirect_path;
      state.fileSelected.clear();
      await refreshTreeBranch(state.filePath, true);
      await loadFiles(true, { noSync: true });
    } else if (data.changed || data.removed || data.moved) {
      await refreshTreeBranch(target, false);
      await loadFiles(true, { noSync: true });
    }
    toast(data.message || "当前目录已是最新");
  } catch (err) {
    toast(err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = original;
  }
};
$("btnFavCurrent").onclick = async () => {
  const data = await api("/api/favorites/toggle", { method: "POST", body: JSON.stringify({ path: state.filePath, name: state.filePath.split("/").pop() || "/", isdir: true }) });
  toast(data.starred ? "已收藏" : "已取消收藏");
  loadQuickLists();
};
$("btnCopyPath").onclick = () => copyPaths([...state.fileSelected]);
$("btnDownloadSel").onclick = () => downloadItems(selectedListedItems());
$("btnDownloadSearch").onclick = () => downloadItems(selectedListedItems());
$("btnDownloadPhotos").onclick = () => downloadItems(selectedListedItems());
$("btnMoveSel").onclick = () => movePaths([...state.fileSelected]);
$("btnRenameSel").onclick = () => renamePaths([...state.fileSelected]);
$("btnPrevPreview").onclick = () => stepPreview(-1);
$("btnNextPreview").onclick = () => stepPreview(1);
$("btnPrevPreviewSide").onclick = (ev) => {
  ev.preventDefault();
  ev.stopPropagation();
  stepPreview(-1);
};
$("btnNextPreviewSide").onclick = (ev) => {
  ev.preventDefault();
  ev.stopPropagation();
  stepPreview(1);
};
$("btnPhotoSizeSmall").onclick = () => applyPhotoSize("small");
$("btnPhotoSizeMedium").onclick = () => applyPhotoSize("medium");
$("btnPhotoSizeLarge").onclick = () => applyPhotoSize("large");
$("btnPhotoDate").onclick = () => { state.photoGroup = "date"; syncPhotoGroupButtons(); persistBrowseSettings(); loadPhotos(true); };
$("btnPhotoDir").onclick = () => { state.photoGroup = "dir"; syncPhotoGroupButtons(); persistBrowseSettings(); loadPhotos(true); };
$("btnPhotoTaken").onclick = async () => {
  $("photoHint").textContent = "正在拉取拍摄时间…";
  const limit = Number($("pageSizeInput")?.value || 100);
  await api(`/api/photos?group=${state.photoGroup}&offset=0&limit=${limit}&taken=1`);
  loadPhotos(true);
};
$("btnPhotoMore").onclick = () => loadPhotos(false);
$("btnPhotoMoreTop").onclick = () => loadPhotos(false);
$("btnPhotoTop").onclick = backToTop;
$("btnRecycleRefresh").onclick = loadRecycle;
$("btnRecycleRestore").onclick = async () => {
  const fs_ids = [...state.recycleSelected];
  if (!fs_ids.length) return toast("请先勾选要恢复的文件");
  await api("/api/recycle/restore", { method: "POST", body: JSON.stringify({ fs_ids }) });
  toast("已提交恢复");
  loadRecycle();
};
$("btnLogRefresh").onclick = loadLogs;
$("logKind").onchange = loadLogs;
$("btnSysLogRefresh").onclick = loadSysLogs;
$("sysLogAction").onchange = loadSysLogs;
$("btnApiLogRefresh").onclick = loadApiLogs;
$("apiLogSource").onchange = loadApiLogs;
$("apiLogStatus").onchange = loadApiLogs;
$("apiLogMinMs").onchange = loadApiLogs;
$("apiLogQuery").onkeydown = (ev) => {
  if (ev.key === "Enter") loadApiLogs();
};

$("btnSyncNow").onclick = async () => {
  try {
    $("syncHint").textContent = "正在增量更新…";
    const data = await api("/api/sync/now", { method: "POST", body: "{}" });
    $("syncHint").textContent = data.message || "增量完成";
    toast(data.message || "增量完成");
  } catch (err) { toast(err.message); }
};

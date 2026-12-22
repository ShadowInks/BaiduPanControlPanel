const $ = (id) => document.getElementById(id);
const state = {
  view: "files",
  path: "/",
  filePath: "/",
  fileOffset: 0,
  fileItems: [],
  fileSelected: new Set(),
  searchOffset: 0,
  searchItems: [],
  photoGroup: "date",
  photoSize: "small",
  photoOffset: 0,
  photoItems: [],
  previewList: [],
  previewIndex: 0,
  recycleSelected: new Set(),
  settings: {
    page_size: 100,
    list_preview_enabled: false,
    click_preview_enabled: true,
    list_mode: "list",
    browse_mode: "tree",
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
  logs: ["操作日志", "回看登录、浏览、搜索、文件操作和增量更新记录。"],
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

window.addEventListener("pagehide", flushClientLog);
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
    ctx.fillStyle = "#93a399";
    ctx.fillText("暂无占用数据", 16, 28);
    canvas.onclick = null;
    return;
  }
  const rects = squarify(data, 0, 0, cssW, cssH);
  const colors = ["#3f6b52", "#8a6a2b", "#3d5c73", "#6b3f4a", "#4d5a38", "#5a4a73"];
  rects.forEach((r, idx) => {
    ctx.fillStyle = colors[idx % colors.length];
    ctx.fillRect(r.x + 1, r.y + 1, Math.max(0, r.w - 2), Math.max(0, r.h - 2));
    if (r.w > 70 && r.h > 28) {
      ctx.fillStyle = "#f4efe4";
      ctx.font = "12px sans-serif";
      ctx.fillText(r.name, r.x + 8, r.y + 18);
      ctx.fillStyle = "#d7c7a1";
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
  btn.onclick = () => { showView(btn.dataset.view); loadCurrent(); };
});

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

function applyPhotoSize(size) {
  state.photoSize = size;
  localStorage.setItem("pan.photoSize", size);
  syncPhotoSizeButtons();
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

async function boot() {
  restorePhotoSize();
  syncPhotoSizeButtons();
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
  if (data.scan?.state === "done") {
    showView("files");
    await loadFiles(true);
  } else {
    showView("files");
    await loadFiles(true);
  }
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
  };
  if ($("pageSizeInput")) $("pageSizeInput").value = state.settings.page_size;
  syncPreviewToggles();
  syncModeButtons();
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

function fileKind(item) {
  if (item.isdir) return "folder";
  const ext = itemExt(item);
  const cat = Number(item.category || 0);
  if (isImageItem(item)) return "image";
  if (cat === 1 || ["mp4", "mkv", "mov", "avi", "wmv", "flv", "webm", "ts", "m4v", "3gp"].includes(ext)) return "video";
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

function thumbCacheKey(fsId, size) {
  return `${fsId}:${size}`;
}

function thumbSize() {
  if (state.view === "photos") {
    if (state.photoSize === "large") return "url3";
    if (state.photoSize === "medium") return "url2";
    return "url1";
  }
  return state.settings.list_mode === "large" ? "url3" : "url1";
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

function paintThumb(el, url) {
  if (!el || !el.isConnected || !url) return;
  if (el.tagName === "IMG") el.src = url;
  else el.innerHTML = `<img src="${url}" alt="" />`;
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
    const cached = thumbBlobCache.get(thumbCacheKey(String(fsId), size));
    if (cached) paintThumbId(fsId, cached);
  });
}

async function fetchThumbBatch(ids, size, signal, alive) {
  const missing = ids.filter((fsId) => {
    const key = thumbCacheKey(String(fsId), size);
    return !thumbBlobCache.has(key) && !thumbJobs.has(key);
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

function fillThumbs(items) {
  const run = fillThumbsNow(items);
  visibleThumbFill = Promise.resolve(run).catch(() => {});
  return run;
}

function itemActions(item) {
  const locate = `<button data-locate="${escapeHtml(item.path)}">定位</button>`;
  const download = item.isdir ? "" : `<a href="${downloadHref(item)}">下载</a>`;
  return `<a href="${item.official_url}" target="_blank" rel="noreferrer">官方</a> ${download} ${locate}`;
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
  bindFileSort(pane, paneId);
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

function previewSiblings(item) {
  const pool = (state.view === "search" ? state.searchItems : state.view === "photos" ? state.photoItems : state.fileItems)
    .filter((x) => !x.isdir);
  state.previewList = pool.length ? pool : [item];
  state.previewIndex = Math.max(0, state.previewList.findIndex((x) => x.path === item.path));
}

function closePreview() {
  const body = $("previewBody");
  body.querySelectorAll("video, audio").forEach((el) => {
    el.pause();
    el.removeAttribute("src");
    el.load();
  });
  body.innerHTML = "";
  if ($("previewMeta")) $("previewMeta").innerHTML = "";
  resetPreviewView();
  $("previewMask").classList.add("hidden");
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

async function loadPreviewStill(fsId) {
  const sizes = ["preview", "url3", "url2", "url1"];
  let lastError = new Error("图片加载失败");
  for (const size of sizes) {
    const src = `/api/preview/thumb?fs_id=${fsId}&size=${size}&priority=1`;
    try {
      await loadImage(src);
      return src;
    } catch (err) {
      lastError = err;
    }
  }
  throw lastError;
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
  const originalSrc = `/api/preview/file?fs_id=${item.fs_id}`;
  const liveBtn = itemExt(item) === "livp" && browserCanPlayLivp() ? `<p><button type="button" id="btnPlayLive">播放实况</button></p>` : "";
  const note = stillOnly ? `<p class="muted">当前格式会显示可浏览的静态图，原文件仍可下载。</p>` : "";
  resetPreviewView();
  body.innerHTML = `${note}${liveBtn}${previewPlaceholder("正在加载图片…")}<div class="preview-stage"><img class="preview-media hidden" alt="${escapeHtml(item.name || "")}" draggable="false" /></div>`;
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

  loadPreviewStill(item.fs_id).then((thumbSrc) => {
    if (token !== state.previewToken || shownOriginal) return;
    thumbReady = true;
    showPreviewImage(img, thumbSrc);
    if (stillOnly) enablePreviewZoom();
  }).catch(() => {
    if (token !== state.previewToken || shownOriginal) return;
    thumbFailed = true;
    if (stillOnly) {
      loadImage(originalSrc).then(() => {
        if (token !== state.previewToken) return;
        shownOriginal = true;
        showPreviewImage(img, originalSrc);
        enablePreviewZoom();
      }).catch(() => {
        originalFailed = true;
        failIfNeeded();
      });
      return;
    }
    failIfNeeded();
  });

  const playBtn = $("btnPlayLive");
  if (playBtn) {
    playBtn.onclick = () => playLivpMotion(item, token);
  }

  if (stillOnly) return;

  loadImage(originalSrc).then(() => {
    if (token !== state.previewToken) return;
    shownOriginal = true;
    showPreviewImage(img, originalSrc);
    enablePreviewZoom();
  }).catch(() => {
    if (token !== state.previewToken) return;
    originalFailed = true;
    if (thumbReady) {
      enablePreviewZoom();
      return;
    }
    failIfNeeded();
  });
}

async function playLivpMotion(item, token) {
  const body = $("previewBody");
  if (token !== state.previewToken) return;
  body.innerHTML = `${previewPlaceholder("正在加载实况视频…")}<video class="preview-media hidden" src="/api/preview/livp-motion?fs_id=${item.fs_id}" controls autoplay></video>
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
  $("previewMask").classList.remove("hidden");
  $("previewTitle").textContent = `${item.name || item.path}  (${state.previewIndex + 1}/${state.previewList.length})`;
  $("previewOfficial").href = item.official_url || "#";
  $("previewDownload").href = downloadHref(item);
  fillPreviewMeta(item);
  const body = $("previewBody");
  if (!state.settings.click_preview_enabled) {
    body.innerHTML = `<p class="muted">点击预览已关闭。可以直接下载，或打开官方页面。</p>
      <p><a class="btn" href="${downloadHref(item)}">下载文件</a></p>`;
    return;
  }
  const ext = itemExt(item);
  const src = `/api/preview/file?fs_id=${item.fs_id}`;
  if (isImageItem(item)) {
    openImagePreview(item, token);
  } else if (["mp4", "webm", "mov", "mkv"].includes(ext) || item.category === 1) {
    body.innerHTML = `${previewPlaceholder("正在加载视频…")}<video class="preview-media hidden" src="${src}" controls></video>`;
    bindPreviewMedia(body.querySelector("video"), token);
  } else if (["mp3", "flac", "wav", "aac"].includes(ext) || item.category === 2) {
    body.innerHTML = `${previewPlaceholder("正在加载音频…")}<audio class="preview-media hidden" src="${src}" controls></audio>`;
    bindPreviewMedia(body.querySelector("audio"), token);
  } else if (ext === "pdf") {
    body.innerHTML = `${previewPlaceholder("正在加载文档…")}<iframe class="preview-media hidden" src="${src}"></iframe>`;
    bindPreviewMedia(body.querySelector("iframe"), token);
  } else if (["txt", "md", "json", "csv", "log"].includes(ext)) {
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

function browseUrl(path, offset, limit, sort, order, focus) {
  return `/api/browse?path=${encodeURIComponent(path)}&offset=${offset}&limit=${limit}&sort=${sort}&order=${order}&focus=${encodeURIComponent(focus || "")}`;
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
    clearPrefetch("files");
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
  const offset = reset && !focus ? 0 : state.fileOffset;
  const key = prefetchKey([state.filePath, offset, limit, sort, order, focus]);
  const cached = !reset && !focus && state.prefetch.files && state.prefetch.files.key === key && state.prefetch.files.data;
  if (!cached) $("fileHint").textContent = `正在加载 ${state.filePath} …`;
  const data = await takePrefetch("files", key, () => api(browseUrl(state.filePath, offset, limit, sort, order, focus)));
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
  setMoreButtons(["btnLoadMore", "btnLoadMoreTop"], !!data.has_more);
  prefetchNextFiles(!!data.has_more);
  treeTask.catch(() => {});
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
    clearPrefetch("search");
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
  setMoreButtons(["btnSearchMore", "btnSearchMoreTop"], !!data.has_more);
  prefetchNextSearch(!!data.has_more);
}

async function loadSettings() {
  const data = await refreshStatus();
  applySettings(data.auth || {});
  $("setPageSize").value = state.settings.page_size;
  $("setListMode").value = state.settings.list_mode;
  $("setBrowseMode").value = state.settings.browse_mode;
  $("setSync").checked = !!state.settings.sync_enabled;
  $("setSyncMin").value = state.settings.sync_interval_min;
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

$("btnBrowseFolder").onclick = () => { state.settings.browse_mode = "folder"; syncModeButtons(); loadFiles(true); };
$("btnBrowseTree").onclick = () => { state.settings.browse_mode = "tree"; state.treeReady = false; syncModeButtons(); loadFiles(true); };
function rerenderFilePane() {
  renderFileItems(state.fileItems, "filePane");
  const pref = state.prefetch.files;
  if (pref && pref.data) prefetchThumbs(pref.data.items || []);
}
$("btnModeList").onclick = () => { state.settings.list_mode = "list"; syncModeButtons(); rerenderFilePane(); };
$("btnModeThumb").onclick = () => { state.settings.list_mode = "thumb"; syncModeButtons(); rerenderFilePane(); };
$("btnModeLarge").onclick = () => { state.settings.list_mode = "large"; syncModeButtons(); rerenderFilePane(); };
$("listPreviewToggle").onchange = () => setListPreview($("listPreviewToggle").checked);
$("clickPreviewToggle").onchange = () => setClickPreview($("clickPreviewToggle").checked);
$("photoListPreviewToggle").onchange = () => setListPreview($("photoListPreviewToggle").checked);
$("photoClickPreviewToggle").onchange = () => setClickPreview($("photoClickPreviewToggle").checked);
$("pageSizeInput").onchange = () => loadFiles(true);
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
document.addEventListener("keydown", (ev) => {
  if (ev.key === "Escape" && !$("previewMask").classList.contains("hidden")) closePreview();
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
      sync_interval_min: Number($("setSyncMin").value || 30),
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

async function locateInTree(path) {
  try {
    const item = await api(`/api/item?path=${encodeURIComponent(path)}`);
    state.settings.browse_mode = "tree";
    state.treeReady = false;
    state.locatePath = item.path;
    state.filePath = item.isdir ? item.path : (item.parent || parentPath(item.path));
    showView("files");
    await loadFiles(true, { focus: item.isdir ? "" : item.path });
  } catch (err) {
    toast(err.message);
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
            <button data-locate="${escapeHtml(item.path)}">定位</button>
          </div>
        </div>`;
}

function bindPhotoCards(root) {
  root.querySelectorAll(".gallery-card").forEach((card) => {
    card.onclick = (ev) => {
      if (ev.target.closest("a, input, button")) return;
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
    clearPrefetch("photos");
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
  setMoreButtons(["btnPhotoMore", "btnPhotoMoreTop"], !!data.has_more);
  fillThumbs(reset ? state.photoItems : incoming);
  if (scrollSnap) restoreScroll(scrollSnap);
  prefetchNextPhotos(!!data.has_more);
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
$("btnFavCurrent").onclick = async () => {
  const data = await api("/api/favorites/toggle", { method: "POST", body: JSON.stringify({ path: state.filePath, name: state.filePath.split("/").pop() || "/", isdir: true }) });
  toast(data.starred ? "已收藏" : "已取消收藏");
  loadQuickLists();
};
$("btnCopyPath").onclick = async () => {
  const paths = [...state.fileSelected];
  const text = (paths.length ? paths : [state.filePath]).join("\n");
  await navigator.clipboard.writeText(text);
  toast("路径已复制");
};
$("btnDownloadSel").onclick = () => downloadItems(selectedListedItems());
$("btnDownloadSearch").onclick = () => downloadItems(selectedListedItems());
$("btnDownloadPhotos").onclick = () => downloadItems(selectedListedItems());
$("btnMoveSel").onclick = async () => {
  const paths = [...state.fileSelected];
  if (!paths.length) return toast("请先勾选文件或目录");
  const dest = prompt("移动到哪个目录？", state.filePath);
  if (!dest) return;
  await api("/api/files/move", { method: "POST", body: JSON.stringify({ paths, dest }) });
  state.fileSelected.clear();
  toast("移动完成");
  loadFiles(true);
};
$("btnRenameSel").onclick = async () => {
  const paths = [...state.fileSelected];
  if (!paths.length) return toast("请先勾选文件或目录");
  const payload = { paths };
  if (paths.length === 1) {
    const name = prompt("新名称", paths[0].split("/").pop());
    if (!name) return;
    payload.newname = name;
  } else {
    payload.prefix = prompt("批量前缀，可留空", "") || "";
    payload.suffix = prompt("批量后缀，可留空", "") || "";
  }
  await api("/api/files/rename", { method: "POST", body: JSON.stringify(payload) });
  state.fileSelected.clear();
  toast("重命名完成");
  loadFiles(true);
};
$("btnPrevPreview").onclick = () => {
  if (!state.previewList.length) return;
  state.previewIndex = (state.previewIndex - 1 + state.previewList.length) % state.previewList.length;
  openPreview(state.previewList[state.previewIndex]);
};
$("btnNextPreview").onclick = () => {
  if (!state.previewList.length) return;
  state.previewIndex = (state.previewIndex + 1) % state.previewList.length;
  openPreview(state.previewList[state.previewIndex]);
};
$("btnPhotoSizeSmall").onclick = () => applyPhotoSize("small");
$("btnPhotoSizeMedium").onclick = () => applyPhotoSize("medium");
$("btnPhotoSizeLarge").onclick = () => applyPhotoSize("large");
$("btnPhotoDate").onclick = () => { state.photoGroup = "date"; loadPhotos(true); };
$("btnPhotoDir").onclick = () => { state.photoGroup = "dir"; loadPhotos(true); };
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

$("btnSyncNow").onclick = async () => {
  try {
    $("syncHint").textContent = "正在增量更新…";
    const data = await api("/api/sync/now", { method: "POST", body: "{}" });
    $("syncHint").textContent = data.message || "增量完成";
    toast(data.message || "增量完成");
  } catch (err) { toast(err.message); }
};

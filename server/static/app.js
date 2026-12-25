"use strict";

// ================= Keadaan =================
const S = {
  pcs: new Map(),
  thumbs: {},
  settings: {},
  events: [],
  requests: [],
  links: [],
  system: {},
  groups: [],
  folder: (() => { try { return localStorage.getItem("pcmm_folder") || "all"; } catch { return "all"; } })(),
  selecting: false,
  selected: new Set(),
  focusPc: null,
  ws: null,
};

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => [...document.querySelectorAll(sel)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
}[c]));

const EVENT_LABELS = {
  online: ["🟢", "Online"],
  offline: ["⚫", "Offline"],
  window: ["🪟", "Buka"],
  blocked_app: ["🚫", "Program disekat"],
  install_request: ["🔐", "Minta install"],
  install_approved: ["✅", "Install diluluskan"],
  install_denied: ["❌", "Install ditolak"],
  install_started: ["📦", "Install bermula"],
  install_failed: ["⚠️", "Install gagal"],
  uac_blocked: ["🛡", "Cubaan guna password admin disekat"],
  full_access: ["🔓", "Full Access"],
  link_sent: ["🔗", "Link dihantar"],
  lock: ["🔒", "Skrin dikunci"],
  unlock: ["🔓", "Kunci dibuka"],
  message: ["💬", "Mesej dihantar"],
  settings_changed: ["⚙️", "Tetapan dikemas kini"],
  agent_log: ["ℹ️", "Agent"],
  control_on: ["🖱", "Cikgu mula mengawal PC"],
  control_off: ["🖱", "Kawalan jauh tamat"],
  power: ["⏻", "Kuasa"],
  app_killed: ["❌", "Aplikasi ditutup"],
  action_result: ["ℹ️", "Keputusan arahan"],
  registered: ["➕", "PC didaftarkan"],
  wake: ["⚡", "Hidupkan PC"],
  blocked_site: ["⛔", "Laman disekat ditutup"],
  agent_update: ["⬆️", "Kemas kini PC pelajar"],
  server_update: ["⬆️", "Kemas kini PC guru"],
  domain_set: ["🔗", "Domain sendiri disimpan"],
};
const ALERT_KINDS = new Set(["blocked_app", "blocked_site", "install_request", "uac_blocked", "install_failed"]);

// ================= Utiliti =================
async function api(path, body) {
  const opts = body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  };
  const res = await fetch(path, { credentials: "same-origin", ...opts });
  const data = await res.json().catch(() => ({}));
  // 401 semasa log masuk = password salah (mesej dari server). 401 di tempat lain = sesi sudah tamat.
  if (res.status === 401 && path !== "/api/login") {
    showLogin("Sesi log masuk sudah tamat. Sila masukkan password sekali lagi.");
    throw new Error("Sesi log masuk sudah tamat");
  }
  if (!res.ok) throw new Error(data.detail || `Ralat ${res.status}`);
  return data;
}

let toastTimer;
function toast(msg) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.add("hidden"), 3000);
}

function timeAgo(ts) {
  if (!ts) return "-";
  const d = new Date(ts * 1000);
  const today = new Date().toDateString() === d.toDateString();
  return today ? d.toLocaleTimeString("ms-MY", { hour: "2-digit", minute: "2-digit" })
               : d.toLocaleString("ms-MY", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

function eventText(ev) {
  const d = ev.detail || {};
  switch (ev.kind) {
    case "window": return d.title;
    case "blocked_app": return d.name;
    case "blocked_site": return d.title || d.name;
    case "install_request": case "install_approved": case "install_denied":
    case "install_started": return d.name + (d.by ? ` (oleh ${d.by})` : "");
    case "install_failed": return `${d.name}: ${d.msg || ""}`;
    case "full_access": return `${d.on ? "HIDUP" : "MATI"} untuk ${d.targets}`;
    case "link_sent": return `${d.url} → ${d.count} PC`;
    case "lock": case "unlock": return `${d.count} PC`;
    case "message": return `"${d.text}" → ${d.count} PC`;
    case "agent_log": return d.msg;
    case "power": return `${d.action} → ${d.targets}`;
    case "app_killed": return d.name;
    case "wake": return `${d.count} PC` + (d.no_mac ? ` (${d.no_mac} belum boleh)` : "");
    case "agent_update": return d.version ? `ke versi ${d.version}` : `${d.count} PC`;
    case "server_update": return `ke versi ${d.version}`;
    case "domain_set": return d.url;
    case "action_result": return `${d.ok ? "✅" : "⚠️"} ${d.msg || d.action}`;
    default: return "";
  }
}

function targets() {
  if (S.selecting && S.selected.size) return [...S.selected];
  return S.folder === "all" ? "*" : visiblePcs().map((p) => p.name);
}
function targetLabel() {
  if (S.selecting && S.selected.size) return `${S.selected.size} PC dipilih`;
  const g = S.groups.find((x) => x.id === S.folder);
  if (g) return `semua PC dalam "${g.name}"`;
  return S.folder === "none" ? "semua PC yang belum dalam folder" : "SEMUA PC";
}

// ================= Log masuk =================
function showLogin(note = "") {
  $("#loginError").textContent = note;
  $("#app").classList.add("hidden");
  $("#setup").classList.add("hidden");
  $("#login").classList.remove("hidden");
  if (S.ws) { S.ws.onclose = null; S.ws.close(); S.ws = null; }
}

$("#loginForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("#loginError").textContent = "";
  try {
    await api("/api/login", { password: $("#password").value });
    $("#password").value = "";
    await start();
  } catch (err) {
    $("#loginError").textContent = err.message;
  }
});

$("#logoutBtn").addEventListener("click", async () => {
  await api("/api/logout", {}).catch(() => {});
  showLogin();
});

// ================= Mula =================
async function start() {
  const st = await api("/api/state");
  $("#login").classList.add("hidden");
  $("#setup").classList.add("hidden");
  $("#app").classList.remove("hidden");
  S.pcs = new Map(st.pcs.map((p) => [p.name, p]));
  S.thumbs = Object.fromEntries(Object.entries(st.thumbs).map(([k, v]) => [k, v.data]));
  S.settings = st.settings;
  S.events = st.events;
  S.requests = st.install_requests;
  S.links = st.links;
  S.system = st.system;
  if (S.loadedVersion && st.system.version && st.system.version !== S.loadedVersion) { location.reload(); return; }
  S.loadedVersion = S.loadedVersion || st.system.version;
  S.groups = st.groups || [];
  renderAll();
  connectWs();
}

function connectWs() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${location.host}/ws/dashboard`);
  ws.binaryType = "arraybuffer";
  S.ws = ws;
  ws.onopen = () => {
    setConn(true);
    if (S.focusPc) { sendFocus(); setControl(false); }
  };
  ws.onmessage = (e) => (typeof e.data === "string" ? onMessage(JSON.parse(e.data)) : onFrame(e.data));
  ws.onclose = (e) => {
    setConn(false);
    if (e.code === 4401) { showLogin("Sesi log masuk sudah tamat. Sila masukkan password sekali lagi."); return; }
    setTimeout(async () => {
      try { await start(); } catch { connectWs(); }
    }, 3000);
  };
}

function setConn(ok) {
  const c = $("#conn");
  c.textContent = ok ? "● live" : "● terputus, menyambung semula…";
  c.className = "conn " + (ok ? "ok" : "bad");
}

function onMessage(m) {
  switch (m.type) {
    case "pc":
      S.pcs.set(m.pc.name, m.pc);
      renderPc(m.pc);
      renderCounts();
      if (S.focusPc === m.pc.name) renderDialogInfo();
      break;
    case "pc_removed":
      S.pcs.delete(m.name);
      renderGrid();
      break;
    case "screenshot": {
      S.thumbs[m.pc] = m.data;
      const img = document.querySelector(`.pc[data-name="${CSS.escape(m.pc)}"] .thumb img`);
      if (img) img.src = "data:image/jpeg;base64," + m.data; else renderPc(S.pcs.get(m.pc));
      if (S.focusPc === m.pc && !LIVE.gotLive) drawThumb(m.data);
      break;
    }
    case "control_state":
      if (m.pc === S.focusPc) {
        setControl(m.on);
        if (!m.on && LIVE.requested) toast("Tidak dapat mengawal PC ini (agent UI tidak bersambung)");
        LIVE.requested = false;
      }
      break;
    case "event":
      S.events.unshift(m.event);
      S.events.length = Math.min(S.events.length, 300);
      if (m.event.kind !== "window" || $("#activityFilter").value === "") renderEvents();
      if (S.focusPc && m.event.pc === S.focusPc) renderDialogEvents();
      if (m.event.kind === "blocked_app") toast(`🚫 ${m.event.pc}: ${m.event.detail.name} ditutup`);
      break;
    case "install_request":
      S.requests.unshift(m.request);
      renderRequests();
      notify("🔐 Permohonan install", `${m.request.pc}: ${m.request.name}`);
      toast(`🔐 ${m.request.pc} minta install ${m.request.name}`);
      break;
    case "install_update": {
      const i = S.requests.findIndex((r) => r.id === m.request.id);
      if (i >= 0) S.requests[i] = m.request; else S.requests.unshift(m.request);
      renderRequests();
      break;
    }
    case "settings":
      S.settings = m.settings;
      renderSettingsState();
      break;
    case "links":
      S.links = m.links;
      renderLinks();
      break;
    case "system":
      setSystem(m.system);
      break;
    case "groups":
      S.groups = m.groups;
      renderFolders();
      renderGrid();
      if (S.focusPc) renderDialogInfo();
      break;
  }
}

function notify(title, body) {
  if (document.visibilityState === "visible") return;
  if ("Notification" in window && Notification.permission === "granted") {
    navigator.serviceWorker?.ready
      .then((reg) => reg.showNotification(title, { body, icon: "/static/logo-tinta-192.png" }))
      .catch(() => new Notification(title, { body }));
  }
}

// ================= Render =================
function renderAll() {
  renderGrid();
  renderCounts();
  renderRequests();
  renderLinks();
  renderEvents();
  renderSettingsForm();
  renderSettingsState();
  renderSystem();
}

function renderCounts() {
  const pcs = [...S.pcs.values()];
  $("#onlineCount").textContent = pcs.filter((p) => p.online).length;
  $("#totalCount").textContent = pcs.length;

  const sel = $("#linkTarget");
  const current = sel.value;
  sel.innerHTML = `<option value="*">Semua PC</option>` +
    pcs.map((p) => `<option value="${esc(p.name)}">${esc(p.name)}</option>`).join("");
  sel.value = [...sel.options].some((o) => o.value === current) ? current : "*";
}

function pcHtml(p) {
  const thumb = S.thumbs[p.name];
  const tags = [];
  if (p.full_access) tags.push(`<span class="tag full">FULL</span>`);
  if (p.locked) tags.push(`<span class="tag">🔒</span>`);
  if (p.controlled) tags.push(`<span class="tag full" title="Sedang dikawal">🖱</span>`);
  if (p.online && !p.service_online) tags.push(`<span class="tag" title="Servis perlindungan tidak berjalan">⚠️</span>`);
  return `
    <div class="thumb">${thumb && p.ui_online
      ? `<img alt="" src="data:image/jpeg;base64,${thumb}">`
      : (p.online ? "Tiada pengguna log masuk" : "Offline")}</div>
    <span class="check-mark">✓</span>
    <div class="tags">${tags.join("")}</div>
    <div class="meta">
      <div class="name"><span class="dot ${p.online ? "on" : ""}"></span>${esc(p.name)}
        <span class="muted small">${esc(p.user || "")}</span></div>
      <div class="window" title="${esc(p.active_window)}">${esc(p.active_window || (p.online ? "-" : "Terakhir: " + timeAgo(p.last_seen)))}</div>
    </div>`;
}

function renderPc(p) {
  if (!p) return;
  let el = document.querySelector(`.pc[data-name="${CSS.escape(p.name)}"]`);
  if (!el) { renderGrid(); return; }
  el.className = "pc" + (p.online ? "" : " offline") + (S.selected.has(p.name) ? " selected" : "");
  el.innerHTML = pcHtml(p);
}

function renderGrid() {
  const grid = $("#grid");
  grid.classList.toggle("selecting", S.selecting);
  grid.innerHTML = "";
  for (const p of visiblePcs()) {
    const el = document.createElement("div");
    el.dataset.name = p.name;
    el.draggable = true;
    el.addEventListener("dragstart", (e) => {
      e.dataTransfer.setData("text/x-pcmm-pc", p.name);
      e.dataTransfer.effectAllowed = "move";
      el.classList.add("dragging");
    });
    el.addEventListener("dragend", () => el.classList.remove("dragging"));
    el.className = "pc" + (p.online ? "" : " offline") + (S.selected.has(p.name) ? " selected" : "");
    el.innerHTML = pcHtml(p);
    el.addEventListener("click", () => {
      if (S.selecting) {
        S.selected.has(p.name) ? S.selected.delete(p.name) : S.selected.add(p.name);
        el.classList.toggle("selected");
        updateSelInfo();
      } else {
        openPc(p.name);
      }
    });
    grid.appendChild(el);
  }
  renderCounts();
  if ($("#folders")) renderFolders();
  $("#emptyLab").textContent = S.pcs.size
    ? "Folder ini kosong. Seret kad PC ke folder ini, atau guna ☑️ Pilih PC → 📁 Pindah ke folder."
    : "Belum ada PC pelajar bersambung. Pasang agent di PC pelajar (lihat panduan).";
  $("#emptyLab").classList.toggle("hidden", visiblePcs().length > 0);
}

function updateSelInfo() {
  const info = $("#selInfo");
  info.classList.toggle("hidden", !S.selecting);
  info.textContent = S.selected.size ? `${S.selected.size} PC dipilih` : "Tekan PC untuk pilih";
  $("#moveBtn").classList.toggle("hidden", !S.selecting);
  if ($("#folders")) updateActionLabels();
}

function renderRequests() {
  const pending = S.requests.filter((r) => r.status === "pending");
  const badge = $("#pendingBadge");
  badge.textContent = pending.length;
  badge.classList.toggle("hidden", pending.length === 0);
  const list = $("#requestList");
  if (!S.requests.length) {
    list.innerHTML = `<p class="empty">Tiada permohonan install.</p>`;
    return;
  }
  const label = { pending: "Menunggu", approved: "Diluluskan", denied: "Ditolak", installed: "Dipasang", failed: "Gagal" };
  list.innerHTML = S.requests.map((r) => `
    <div class="item ${r.status === "pending" ? "pending" : ""}">
      <div class="grow">
        <div class="title">${esc(r.name)}</div>
        <div class="sub">${esc(r.pc)} · ${esc(r.user || "-")} · ${timeAgo(r.ts)}
          ${r.size ? ` · ${(r.size / 1048576).toFixed(1)} MB` : ""}</div>
        <div class="sub small">${esc(r.path)}</div>
        ${r.decided_by ? `<div class="sub small">Oleh: ${esc(r.decided_by)}</div>` : ""}
      </div>
      ${r.status === "pending"
        ? `<button class="btn danger" data-deny="${esc(r.id)}">❌ Tolak</button>
           <button class="btn ok" data-approve="${esc(r.id)}">✅ Proceed</button>`
        : `<span class="status ${esc(r.status)}">${label[r.status] || esc(r.status)}</span>`}
    </div>`).join("");
}

$("#requestList").addEventListener("click", async (e) => {
  const btn = e.target.closest("button[data-approve], button[data-deny]");
  if (!btn) return;
  const approve = !!btn.dataset.approve;
  const id = btn.dataset.approve || btn.dataset.deny;
  if (approve && !confirm("Benarkan pemasangan ini? Pastikan program ini selamat.")) return;
  btn.disabled = true;
  try {
    const r = await api(`/api/install/${encodeURIComponent(id)}/${approve ? "approve" : "deny"}`, {});
    toast(r.message);
  } catch (err) { toast(err.message); btn.disabled = false; }
});

function renderLinks() {
  const list = $("#linkList");
  if (!S.links.length) { list.innerHTML = `<p class="empty">Belum ada link dihantar.</p>`; return; }
  list.innerHTML = S.links.map((l) => `
    <div class="item">
      <div class="grow">
        <div class="title"><a href="${esc(l.url)}" target="_blank" rel="noopener">${esc(l.url)}</a></div>
        <div class="sub">${timeAgo(l.ts)} · ${Array.isArray(l.targets) ? esc(l.targets.join(", ") || "-") : "Semua PC"}</div>
      </div>
      <button class="btn" data-resend="${esc(l.url)}">↻ Hantar semula</button>
    </div>`).join("");
}

$("#linkList").addEventListener("click", async (e) => {
  const btn = e.target.closest("button[data-resend]");
  if (!btn) return;
  await sendLink(btn.dataset.resend, $("#linkTarget").value === "*" ? "*" : [$("#linkTarget").value]);
});

function renderEvents() {
  const filter = $("#activityFilter").value;
  const evs = S.events.filter((e) => filter !== "alerts" || ALERT_KINDS.has(e.kind)).slice(0, 200);
  $("#eventList").innerHTML = evs.length ? evs.map(eventHtml).join("") : `<p class="empty">Tiada aktiviti.</p>`;
}

function eventHtml(ev) {
  const [icon, label] = EVENT_LABELS[ev.kind] || ["•", ev.kind];
  return `<div class="item ${ALERT_KINDS.has(ev.kind) ? "alert" : ""}">
    <span>${icon}</span>
    <div class="grow"><div><b>${esc(ev.pc || "Cikgu")}</b> · ${esc(label)}</div>
      <div class="sub">${esc(eventText(ev))}</div></div>
    <span class="muted small">${timeAgo(ev.ts)}</span>
  </div>`;
}
$("#activityFilter").addEventListener("change", renderEvents);

// ================= Tetapan =================
function renderSettingsForm() {
  const f = $("#settingsForm");
  for (const key of ["blocked_sites", "allowed_sites", "blocked_apps"]) {
    f.elements[key].value = (S.settings[key] || []).join("\n");
  }
  f.elements.student_account.value = S.settings.student_account || "";
  f.elements.student_password.value = S.settings.student_password || "";
  for (const key of ["block_installs", "safe_search", "telegram_alert_blocked_apps", "block_admins", "block_other_browsers",
                     "hide_admin_accounts", "auto_login"]) {
    f.elements[key].checked = !!S.settings[key];
  }
  f.elements.screenshot_interval.value = S.settings.screenshot_interval;
}

function renderSettingsState() {
  const full = !!S.settings.global_full_access;
  $("#globalFull").checked = full;
  $("#fullBanner").classList.toggle("hidden", !full);
}

$("#settingsForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target;
  const lines = (k) => f.elements[k].value.split("\n").map((s) => s.trim()).filter(Boolean);
  try {
    S.settings = await api("/api/settings", {
      blocked_sites: lines("blocked_sites"),
      allowed_sites: lines("allowed_sites"),
      blocked_apps: lines("blocked_apps"),
      block_installs: f.elements.block_installs.checked,
      safe_search: f.elements.safe_search.checked,
      telegram_alert_blocked_apps: f.elements.telegram_alert_blocked_apps.checked,
      block_admins: f.elements.block_admins.checked,
      block_other_browsers: f.elements.block_other_browsers.checked,
      hide_admin_accounts: f.elements.hide_admin_accounts.checked,
      auto_login: f.elements.auto_login.checked,
      student_account: f.elements.student_account.value.trim(),
      student_password: f.elements.student_password.value,
      screenshot_interval: Number(f.elements.screenshot_interval.value) || 5,
    });
    renderSettingsForm();
    $("#settingsSaved").textContent = "✓ Disimpan & dihantar ke semua PC";
    setTimeout(() => ($("#settingsSaved").textContent = ""), 3000);
  } catch (err) { toast(err.message); }
});

$("#globalFull").addEventListener("change", async (e) => {
  const on = e.target.checked;
  if (!confirm(on ? "HIDUPKAN Full Access untuk SEMUA PC? Semua sekatan akan dimatikan."
                  : "Matikan Full Access dan hidupkan semula semua sekatan?")) {
    e.target.checked = !on; return;
  }
  try { await api("/api/full_access", { targets: "*", on }); toast(on ? "🔓 Full Access dihidupkan" : "🔒 Sekatan dihidupkan semula"); }
  catch (err) { toast(err.message); e.target.checked = !on; }
});

// ================= Tetapan sistem =================
function setSystem(sys) {
  if (!sys) return;
  // server sudah dikemas kini: muat semula supaya JavaScript baharu digunakan
  if (sys.version && S.loadedVersion && sys.version !== S.loadedVersion) { location.reload(); return; }
  if (!S.system?.ts || sys.ts >= S.system.ts) S.system = sys;
  renderSystem();
}

const qrImg = (text) => `<div class="qr"><img alt="Kod QR" src="/api/qr.svg?text=${encodeURIComponent(text)}"></div>`;

function renderNet() {
  const sys = S.system || {};
  if (sys.version) $("#appVersion").textContent = `· versi ${sys.version}`;
  const btn = $("#phoneBtn");
  if (!btn || !sys.lan_url) return;
  const online = !!sys.remote_url;
  btn.innerHTML = `<span class="dot ${online ? "on" : ""}" style="display:inline-block"></span>📱 Buka di phone`;
  btn.title = online ? "Dashboard boleh dibuka dari internet" : "Akses internet belum sedia";
  let html;
  if (online) {
    html = `${qrImg(sys.remote_url)}
      <p><b>Imbas QR ini dengan kamera phone.</b><br>Boleh dibuka di <b>mana-mana</b>: WiFi lain atau data 5G/4G.</p>
      <div class="url-box">${esc(sys.remote_url)}</div>
      <div class="row"><button class="btn" data-net="copy">📋 Salin link</button>
        <a class="btn" href="${esc(sys.remote_url)}/pasang" target="_blank" rel="noopener">⬇️ Halaman muat turun app</a></div>
      <p class="muted small">Link ini bertukar bila PC guru dihidupkan semula. App <b>PC Monitor</b> dan mesej yang dipin di
        Telegram sentiasa ikut link terkini, jadi cikgu tidak perlu imbas semula.</p>`;
  } else if (sys.remote_access && sys.remote_available) {
    html = `<p class="warn-text">⏳ Sedang menyambung ke internet…</p>
      <p class="muted small">Pastikan PC guru ada internet. Biasanya siap dalam 10–20 saat.</p>
      <p class="small">Sementara itu, dalam WiFi yang sama: <span class="url-box">${esc(sys.lan_url)}</span></p>`;
  } else if (sys.remote_available) {
    html = `<p>Akses internet dimatikan.</p>
      <button class="btn primary" data-net="enable">🌐 Hidupkan akses internet</button>
      <p class="small">Atau dalam WiFi yang sama: <span class="url-box">${esc(sys.lan_url)}</span></p>`;
  } else {
    html = `<p class="muted">Komponen akses internet tidak dipasang. Guna WiFi yang sama:</p>
      ${qrImg(sys.lan_url)}<div class="url-box">${esc(sys.lan_url)}</div>`;
  }
  if ($("#netBox").dataset.html !== html) { $("#netBox").innerHTML = html; $("#netBox").dataset.html = html; }
}

$("#phoneBtn").addEventListener("click", () => { renderNet(); $("#netDialog").showModal(); });
$("#netClose").addEventListener("click", () => $("#netDialog").close());
$("#netDialog").addEventListener("click", async (e) => {
  const act = e.target.closest("[data-net]")?.dataset.net;
  if (act === "copy") {
    try { await navigator.clipboard.writeText(S.system.remote_url); toast("📋 Link disalin"); }
    catch { toast(S.system.remote_url); }
  } else if (act === "enable") {
    try { setSystem(await api("/api/remote", { on: true })); } catch (err) { toast(err.message); }
  }
});

function renderSystem() {
  const sys = S.system || {};
  renderNet();
  if (!sys.lan_url) return;
  const baseUrl = sys.remote_url || sys.lan_url;
  const pasangUrl = baseUrl + "/pasang";
  // PC pelajar berada dalam WiFi sekolah: alamat IP pendek lebih mudah ditaip
  const shortLan = sys.lan_url.replace(/^https?:\/\//, "") + "/p";

  // --- App phone ---
  $("#phoneBox").innerHTML = (sys.downloads?.android ? `
      <ol class="steps">
        <li>Imbas QR ini dengan <b>kamera phone</b> dan muat turun <b>app Android</b>${sys.remote_url ? " (boleh guna WiFi lain atau data phone)" : " (phone mesti dalam WiFi sama)"}.</li>
      </ol>
      ${qrImg(pasangUrl)}
      <ol class="steps" start="2">
        <li>Buka app <b>PC Monitor</b>, tekan <b>Imbas QR</b>, dan imbas QR di bawah.</li>
      </ol>` : `<p class="muted small">Imbas QR ini di app PC Monitor (Android).</p>`) + `
      <div class="qr"><img alt="QR sambung app" src="/api/phone_qr.svg?ts=${Date.now() >> 16}"></div>
      <p class="muted small">iPhone / phone lain: buka <span class="url-box">${esc(sys.lan_url)}</span> dalam browser,
        kemudian pilih <b>Add to Home Screen</b>.</p>`;

  // --- PC pelajar ---
  $("#pelajarBox").innerHTML = `
      <p class="small">Kod pemasangan:</p>
      <div class="code">${esc(sys.install_code)}</div>
      <ol class="steps">
        <li>Di PC pelajar, log masuk sebagai <b>Administrator</b>.</li>
        <li>Buka Chrome dan taip <span class="url-box" style="font-size:16px"><b>${esc(shortLan)}</b></span></li>
        <li>Muat turun &amp; jalankan <b>Setup PC Pelajar</b>, kemudian masukkan kod di atas.</li>
      </ol>
      ${sys.downloads?.pelajar ? "" : `<p class="warn-text small">Fail setup pelajar tiada dalam pemasangan ini.</p>`}
      <div class="row"><button class="btn" data-sys="newcode">🔄 Tukar kod</button></div>`;

  // --- Telegram ---
  const tg = sys.telegram || {};
  let tgHtml;
  if (tg.linked) {
    tgHtml = `<p class="ok-text">✅ Disambung${tg.username ? ` ke @${esc(tg.username)}` : ""}</p>
      <p class="muted small">Alert, permohonan install (Proceed/Tolak) dan link luar sekolah dihantar ke Telegram cikgu.</p>
      <div class="row"><button class="btn" data-sys="tgtest">🔔 Hantar ujian</button>
        <button class="btn" data-sys="tgrelink">Tukar akaun</button>
        <button class="btn danger" data-sys="tgremove">Buang</button></div>`;
  } else if (tg.configured) {
    const link = tg.username ? `https://t.me/${encodeURIComponent(tg.username)}` : "";
    tgHtml = tg.linking ? `
      <p class="warn-text">⏳ Menunggu anda tekan START di Telegram…</p>
      <ol class="steps"><li>Buka bot anda di Telegram${tg.username ? ` (@${esc(tg.username)})` : ""}.</li>
        <li>Tekan <b>START</b> (atau hantar <code>/start</code>).</li></ol>
      ${link ? `<div class="row"><a class="btn primary" href="${link}" target="_blank" rel="noopener">Buka Telegram</a></div>
      ${qrImg(link)}` : ""}` : `
      <p class="muted">Bot disediakan tetapi belum disambung.</p>
      <div class="row"><button class="btn primary" data-sys="tgrelink">Sambung</button>
        <button class="btn danger" data-sys="tgremove">Buang</button></div>`;
  } else {
    tgHtml = `
      <ol class="steps">
        <li>Di phone, buka Telegram dan cari <b>@BotFather</b>.</li>
        <li>Hantar <code>/newbot</code> dan ikut arahan (beri nama, contoh <i>Makmal Cikgu Bot</i>).</li>
        <li>Salin <b>token</b> yang diberi dan paste di bawah.</li>
      </ol>
      <form id="tgForm" class="row">
        <input name="token" placeholder="Contoh: 7123456789:AAH…" required autocomplete="off">
        <button class="btn primary" type="submit">Sambung</button>
      </form>`;
  }
  $("#tgBox").innerHTML = tgHtml;

  // --- Akses luar ---
  let rHtml;
  if (!sys.remote_available) {
    rHtml = `<p class="muted small">Komponen akses luar tidak dipasang.</p>`;
  } else {
    rHtml = `<label class="switch"><input type="checkbox" data-sys="remote" ${sys.remote_access ? "checked" : ""}>
        <span class="slider"></span><span class="switch-label">Benarkan akses dari luar sekolah</span></label>`;
    if (sys.remote_access && sys.remote_url) {
      rHtml += `<div class="url-box">${esc(sys.remote_url)}</div>
        <div class="row"><button class="btn" data-sys="copyremote">📋 Salin link</button></div>
        <p class="muted small">Link ini bertukar bila PC guru dihidupkan semula. App phone &amp; mesej yang dipin di
        Telegram dikemas kini secara automatik.</p>`;
    } else if (sys.remote_access) {
      rHtml += `<p class="warn-text small">⏳ Sedang menyambung ke internet…</p>`;
    } else {
      rHtml += `<p class="muted small">Bila dihidupkan, dashboard boleh dibuka dari rumah melalui link https yang selamat.</p>`;
    }
  }
  if (sys.remote_available) {
    rHtml += sys.custom_url ? `
      <div class="domain-box"><p class="ok-text">🔗 Domain sendiri: ${esc(sys.custom_url)}</p>
        <p class="muted small">Link ini kekal tetap walaupun PC guru restart.</p>
        <div class="row"><button class="btn danger" data-sys="domain-remove">Buang domain</button></div></div>` : `
      <details class="domain-box"><summary><b>🔗 Guna domain sendiri (link tetap)</b></summary>
        <ol class="steps small">
          <li>Daftar akaun percuma di <b>dash.cloudflare.com</b> dan tambah domain cikgu (pelan <i>Free</i>).</li>
          <li>Di <b>Hostinger → Domains → Nameservers</b>, tukar kepada 2 nameserver yang diberi Cloudflare.</li>
          <li>Di Cloudflare: <b>Zero Trust → Networks → Tunnels → Create tunnel</b> (Cloudflared), beri nama <i>pcmonitor</i>, salin <b>token</b>.</li>
          <li>Tambah <b>Public hostname</b>: subdomain <i>pcmonitor</i>, domain cikgu, Service <b>HTTP</b> → <code>localhost:8000</code>.</li>
          <li>Paste token &amp; alamat di bawah.</li>
        </ol>
        <form id="domainForm" class="domain-form">
          <input name="url" placeholder="https://pcmonitor.domaincikgu.com" required autocomplete="off">
          <input name="token" placeholder="Token tunnel (eyJh…)" required autocomplete="off">
          <button class="btn primary" type="submit">Simpan domain</button>
        </form></details>`;
  }
  $("#remoteBox").innerHTML = rHtml;

  // --- Kemas kini ---
  const up = sys.update || {};
  const outdated = up.agents_outdated || [];
  const stateText = { checking: "⏳ Menyemak…", downloading: "⬇️ Memuat turun…", installing: "📦 Memasang… server akan restart sebentar." };
  $("#updateBox").innerHTML = `
    <p>Versi sekarang: <b>${esc(up.current || sys.version || "-")}</b>
      ${up.latest ? ` · Terkini: <b>${esc(up.latest)}</b>` : ""}</p>
    ${up.dev ? `<p class="muted small">Versi pembangunan: kemas kini automatik tidak aktif.</p>` : ""}
    ${up.available ? `<p class="warn-text">🆕 Versi baharu ${esc(up.latest)} tersedia.</p>` :
      (up.latest && !up.dev ? `<p class="ok-text">✅ Sudah versi terkini.</p>` : "")}
    ${stateText[up.state] ? `<p class="warn-text small">${stateText[up.state]}</p>` : ""}
    ${up.error ? `<p class="error small">${esc(up.error)}</p>` : ""}
    <label class="switch"><input type="checkbox" data-sys="auto-update" ${up.auto ? "checked" : ""}>
      <span class="slider"></span><span class="switch-label">Kemas kini automatik</span></label>
    <p class="muted small">PC guru menyemak versi baharu setiap 3 jam dan memasangnya sendiri bila dashboard tidak dibuka.
      Semua PC pelajar kemudian dikemas kini dari PC guru.</p>
    <p class="small">PC pelajar: ${outdated.length ? `<b class="warn-text">${outdated.length} PC perlu dikemas kini</b>` :
      "✅ semua terkini"} ${up.agent_bundle ? `<span class="muted">(versi ${esc(up.agent_bundle)})</span>` : ""}</p>
    <div class="row">
      <button class="btn" data-sys="upd-check">🔍 Semak sekarang</button>
      ${up.available ? `<button class="btn primary" data-sys="upd-install">⬆️ Kemas kini PC guru</button>` : ""}
      ${outdated.length ? `<button class="btn" data-sys="upd-agents">⬆️ Kemas kini PC pelajar</button>` : ""}
    </div>`;
}

$("#tab-settings").addEventListener("click", async (e) => {
  const el = e.target.closest("[data-sys]");
  if (!el || el.tagName === "INPUT") return;
  const act = el.dataset.sys;
  try {
    if (act === "newcode") {
      if (!confirm("Tukar kod pemasangan? Kod lama tidak boleh digunakan lagi.")) return;
      setSystem(await api("/api/install_code/new", {}));
    } else if (act === "tgtest") {
      await api("/api/telegram/test", {});
      toast("🔔 Mesej ujian dihantar");
    } else if (act === "tgrelink") {
      setSystem(await api("/api/telegram", {}));
    } else if (act === "tgremove") {
      if (!confirm("Buang sambungan Telegram?")) return;
      setSystem(await api("/api/telegram/remove", {}));
    } else if (act === "upd-check") {
      setSystem({ ...S.system, ts: S.system.ts, update: await api("/api/update/check", {}) });
    } else if (act === "upd-install") {
      if (!confirm("Pasang versi baharu sekarang? Dashboard akan terputus seketika (±1 minit).")) return;
      setSystem({ ...S.system, update: await api("/api/update/install", {}) });
      toast("📦 Sedang memasang. Dashboard akan bersambung semula sendiri.");
    } else if (act === "upd-agents") {
      const r = await api("/api/update/agents", {});
      toast(`⬆️ Kemas kini dihantar ke ${r.pcs.length} PC pelajar`);
    } else if (act === "domain-remove") {
      if (!confirm("Buang domain sendiri? Link akan kembali ke trycloudflare (bertukar setiap restart).")) return;
      setSystem(await api("/api/domain/remove", {}));
    } else if (act === "copyremote") {
      await navigator.clipboard.writeText(S.system.remote_url);
      toast("📋 Link disalin");
    }
    renderSystem();
  } catch (err) { toast(err.message); }
});

$("#tab-settings").addEventListener("change", async (e) => {
  if (e.target.dataset.sys === "auto-update") {
    try { setSystem({ ...S.system, update: await api("/api/update/auto", { on: e.target.checked }) }); }
    catch (err) { toast(err.message); }
    return;
  }
  if (e.target.dataset.sys !== "remote") return;
  const on = e.target.checked;
  try { setSystem(await api("/api/remote", { on })); }
  catch (err) { toast(err.message); e.target.checked = !on; }
});

$("#tab-settings").addEventListener("submit", async (e) => {
  if (e.target.id === "domainForm") {
    e.preventDefault();
    const f = e.target;
    try {
      setSystem(await api("/api/domain", { url: f.elements.url.value, token: f.elements.token.value }));
      toast("🔗 Domain disimpan. Menyambung…");
    } catch (err) { toast(err.message); }
    return;
  }
  if (e.target.id !== "tgForm") return;
  e.preventDefault();
  const btn = e.target.querySelector("button");
  btn.disabled = true;
  btn.textContent = "Menyemak…";
  try { setSystem(await api("/api/telegram", { token: e.target.elements.token.value.trim() })); }
  catch (err) { toast(err.message); btn.disabled = false; btn.textContent = "Sambung"; }
});

$("#passForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target;
  try {
    await api("/api/password", { old: f.elements.old.value, new: f.elements.new.value });
    f.reset();
    toast("🔑 Password ditukar. Peranti lain perlu log masuk semula.");
  } catch (err) { toast(err.message); }
});

// ================= Setup pertama =================
function showSetup(local) {
  $("#app").classList.add("hidden");
  $("#login").classList.add("hidden");
  $("#setup").classList.remove("hidden");
  $("#setupForm").classList.toggle("hidden", !local);
  $("#setupRemote").classList.toggle("hidden", local);
}

$("#setupForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("#setupError").textContent = "";
  if ($("#setupPass").value !== $("#setupPass2").value) {
    $("#setupError").textContent = "Password tidak sama";
    return;
  }
  try {
    await api("/api/setup", { password: $("#setupPass").value });
    await start();
    $$(".tabs button").find((b) => b.dataset.tab === "settings").click();
    toast("✅ Siap! Sambungkan Telegram dan app phone di sini.");
  } catch (err) { $("#setupError").textContent = err.message; }
});

// ================= Folder (kumpulan PC) =================
function currentGroup() {
  return S.groups.find((g) => g.id === S.folder) || null;
}

function groupOf(name) {
  return S.groups.find((g) => g.pcs.includes(name)) || null;
}

function visiblePcs() {
  const all = [...S.pcs.values()];
  if (S.folder === "all") return all;
  if (S.folder === "none") return all.filter((p) => !groupOf(p.name));
  const g = currentGroup();
  return g ? all.filter((p) => g.pcs.includes(p.name)) : all;
}

function setFolder(id) {
  S.folder = id;
  try { localStorage.setItem("pcmm_folder", id); } catch {}
  S.selected.clear();
  renderFolders();
  renderGrid();
  updateSelInfo();
}

function renderFolders() {
  if (S.folder !== "all" && S.folder !== "none" && !currentGroup()) S.folder = "all";
  const all = [...S.pcs.values()];
  const onl = (list) => list.filter((p) => p.online).length;
  const chip = (id, label, list) =>
    `<button class="folder ${S.folder === id ? "active" : ""}" data-folder="${esc(id)}">${label}
       <span class="cnt">${onl(list)}/${list.length}</span></button>`;
  let html = chip("all", "🖥 Semua PC", all);
  for (const g of S.groups) {
    html += chip(g.id, `📁 ${esc(g.name)}`, all.filter((p) => g.pcs.includes(p.name)));
  }
  if (S.groups.length) html += chip("none", "📂 Belum dalam folder", all.filter((p) => !groupOf(p.name)));
  html += `<button class="folder add" data-folder-add>＋ Folder baharu</button>`;
  $("#folders").innerHTML = html;

  const g = currentGroup();
  $("#folderTitle").textContent = g ? `📁 ${g.name}` : S.folder === "none" ? "📂 Belum dalam folder" : "🖥 Semua PC";
  const vis = visiblePcs();
  $("#folderCount").textContent = `${onl(vis)} online daripada ${vis.length} PC`;
  $("#folderRename").classList.toggle("hidden", !g);
  $("#folderDelete").classList.toggle("hidden", !g);
  updateActionLabels();
}

function updateActionLabels() {
  const sel = S.selecting && S.selected.size;
  const words = sel
    ? { link: `Hantar link (${sel})`, wake: `Hidupkan (${sel})`, shutdown: `Tutup (${sel})`,
        lock: `Kunci (${sel})`, unlock: `Buka kunci (${sel})` }
    : { link: "Hantar link semua", wake: "Hidupkan semua", shutdown: "Tutup semua",
        lock: "Kunci semua", unlock: "Buka kunci semua" };
  $$("[data-label]").forEach((el) => { el.textContent = words[el.dataset.label]; });
}

async function movePcs(pcs, group) {
  if (!pcs.length) return;
  try {
    const r = await api("/api/groups/move", { pcs, group });
    S.groups = r.groups;
    const g = S.groups.find((x) => x.id === group);
    toast(g ? `📁 ${pcs.length} PC dipindah ke "${g.name}"` : `📂 ${pcs.length} PC dikeluarkan dari folder`);
    renderFolders();
    renderGrid();
  } catch (err) { toast(err.message); }
}

async function createFolder() {
  const name = prompt("Nama folder baharu (contoh: Makmal Komputer 1):");
  if (!name || !name.trim()) return;
  try {
    const g = await api("/api/groups", { name: name.trim() });
    S.groups.push(g);
    const chosen = S.selecting && S.selected.size ? [...S.selected] : [];
    setFolder(g.id);
    if (chosen.length) await movePcs(chosen, g.id);
    else toast(`📁 Folder "${g.name}" dicipta. Seret PC ke dalamnya.`);
  } catch (err) { toast(err.message); }
}

$("#folders").addEventListener("click", (e) => {
  if (e.target.closest("[data-folder-add]")) { createFolder(); return; }
  const b = e.target.closest("[data-folder]");
  if (b) setFolder(b.dataset.folder);
});

// seret & lepas (PC guru / laptop)
$("#folders").addEventListener("dragover", (e) => {
  const b = e.target.closest("[data-folder]");
  if (!b) return;
  e.preventDefault();
  $$(".folder.drop").forEach((x) => x !== b && x.classList.remove("drop"));
  b.classList.add("drop");
});
$("#folders").addEventListener("dragleave", (e) => e.target.closest("[data-folder]")?.classList.remove("drop"));
$("#folders").addEventListener("drop", (e) => {
  const b = e.target.closest("[data-folder]");
  $$(".folder.drop").forEach((x) => x.classList.remove("drop"));
  if (!b) return;
  e.preventDefault();
  const name = e.dataTransfer.getData("text/x-pcmm-pc");
  if (!name) return;
  const pcs = S.selecting && S.selected.has(name) ? [...S.selected] : [name];
  const id = b.dataset.folder;
  movePcs(pcs, id === "all" || id === "none" ? null : id);
});

$("#folderRename").addEventListener("click", async () => {
  const g = currentGroup();
  const name = g && prompt("Nama baharu folder:", g.name);
  if (!name || !name.trim()) return;
  try { await api(`/api/groups/${g.id}`, { name: name.trim() }); g.name = name.trim(); renderFolders(); }
  catch (err) { toast(err.message); }
});
$("#folderDelete").addEventListener("click", async () => {
  const g = currentGroup();
  if (!g || !confirm(`Padam folder "${g.name}"? PC di dalamnya TIDAK dipadam, cuma dikeluarkan dari folder.`)) return;
  try {
    await api(`/api/groups/${g.id}/delete`, {});
    S.groups = S.groups.filter((x) => x.id !== g.id);
    setFolder("all");
  } catch (err) { toast(err.message); }
});

// pindah ke folder (phone / beberapa PC sekali gus)
const moveDlg = $("#moveDialog");
function openMoveDialog(pcs) {
  moveDlg.dataset.pcs = JSON.stringify(pcs);
  $("#moveInfo").textContent = `${pcs.length} PC: ${pcs.slice(0, 6).join(", ")}${pcs.length > 6 ? "…" : ""}`;
  $("#moveList").innerHTML =
    S.groups.map((g) => `<button class="btn" data-move="${esc(g.id)}">📁 ${esc(g.name)}</button>`).join("") +
    `<button class="btn" data-move="__new">＋ Folder baharu…</button>` +
    (S.groups.length ? `<button class="btn" data-move="__none">📂 Keluarkan dari folder</button>` : "");
  moveDlg.showModal();
}
$("#moveList").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-move]");
  if (!b) return;
  const pcs = JSON.parse(moveDlg.dataset.pcs || "[]");
  moveDlg.close();
  if (b.dataset.move === "__new") {
    const name = prompt("Nama folder baharu:");
    if (!name || !name.trim()) return;
    try {
      const g = await api("/api/groups", { name: name.trim() });
      S.groups.push(g);
      await movePcs(pcs, g.id);
    } catch (err) { toast(err.message); }
    return;
  }
  await movePcs(pcs, b.dataset.move === "__none" ? null : b.dataset.move);
});
$("#moveCancel").addEventListener("click", () => moveDlg.close());
$("#moveBtn").addEventListener("click", () => {
  if (!S.selected.size) { toast("Pilih PC dahulu"); return; }
  openMoveDialog([...S.selected]);
});

// ================= Tindakan =================
async function sendLink(url, tg) {
  try {
    const r = await api("/api/open_url", { url, targets: tg });
    toast(`🔗 Link dibuka di ${r.sent.length} PC`);
  } catch (err) { toast(err.message); }
}

async function doAction(action, tg, label) {
  if (action === "link") {
    const url = prompt(`Paste link untuk dibuka di ${label}:`);
    if (url) await sendLink(url, tg);
  } else if (action === "lock" || action === "unlock") {
    let message = "";
    if (action === "lock") message = "Sila pandang ke hadapan 👀"; // satu tekan, terus kunci
    try {
      const r = await api("/api/lock", { targets: tg, on: action === "lock", message });
      toast(`${action === "lock" ? "🔒 Dikunci" : "🔓 Dibuka"}: ${r.pcs.length} PC`);
    } catch (err) { toast(err.message); }
  } else if (action === "wake") {
    try {
      const r = await api("/api/wake", { targets: tg });
      if (!r.pcs.length) toast("Tiada PC yang boleh dihidupkan (PC perlu bersambung sekurang-kurangnya sekali)");
      else toast(`⚡ Isyarat hidupkan dihantar ke ${r.pcs.length} PC` +
        (r.no_mac.length ? ` · ${r.no_mac.length} PC belum boleh` : ""));
    } catch (err) { toast(err.message); }
  } else if (action === "shutdown") {
    await doPower("shutdown", tg, label);
  } else if (action === "power") {
    openPowerDialog(tg, label);
  } else if (action === "message") {
    const text = prompt(`Mesej untuk ${label}:`);
    if (!text) return;
    try { const r = await api("/api/message", { targets: tg, text }); toast(`💬 Dihantar ke ${r.pcs.length} PC`); }
    catch (err) { toast(err.message); }
  }
}

$$("[data-action]").forEach((b) => b.addEventListener("click", () => doAction(b.dataset.action, targets(), targetLabel())));

$("#selectMode").addEventListener("click", (e) => {
  S.selecting = !S.selecting;
  if (!S.selecting) S.selected.clear();
  e.currentTarget.classList.toggle("active", S.selecting);
  renderGrid();
  updateSelInfo();
});

$("#linkForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const tgt = $("#linkTarget").value;
  await sendLink($("#linkUrl").value, tgt === "*" ? "*" : [tgt]);
  $("#linkUrl").value = "";
});

$("#pasteBtn").addEventListener("click", async () => {
  try { $("#linkUrl").value = (await navigator.clipboard.readText()).trim(); }
  catch { toast("Tidak dapat baca clipboard. Tekan lama pada kotak dan pilih Paste."); }
});

// ================= Dialog PC (skrin live & kawalan jauh) =================
const dlg = $("#pcDialog");
const canvas = $("#dlgCanvas");
const ctx2d = canvas.getContext("2d");
const LIVE = { frames: 0, fpsTimer: null, lastFrame: 0, gotLive: false, control: false, nextRight: false };

function getQuality() {
  try { return localStorage.getItem("pcmm_quality") || "med"; } catch { return "med"; }
}
$("#quality").value = getQuality();
$("#quality").addEventListener("change", (e) => {
  try { localStorage.setItem("pcmm_quality", e.target.value); } catch {}
  sendFocus();
});

function wsSend(msg) {
  if (S.ws?.readyState === 1) S.ws.send(JSON.stringify(msg));
}
function sendFocus() {
  wsSend({ type: "focus", pc: S.focusPc, quality: getQuality() });
}

function drawSource(src) {
  const w = src.width, h = src.height;
  if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
  ctx2d.drawImage(src, 0, 0);
  $("#dlgNoScreen").classList.add("hidden");
  canvas.classList.remove("hidden");
}

function drawThumb(b64) {
  const img = new Image();
  img.onload = () => { if (!LIVE.gotLive) drawSource(img); };
  img.src = "data:image/jpeg;base64," + b64;
}

// Bingkai binari: [1][panjang nama][nama PC][JPEG]
const decoder = new TextDecoder();
function onFrame(buf) {
  const u8 = new Uint8Array(buf);
  if (u8[0] !== 1) return;
  const n = u8[1];
  const pc = decoder.decode(u8.subarray(2, 2 + n));
  const ack = () => wsSend({ type: "ack", pc });
  if (pc !== S.focusPc) { ack(); return; }
  createImageBitmap(new Blob([u8.subarray(2 + n)], { type: "image/jpeg" }))
    .then((bmp) => { LIVE.gotLive = true; drawSource(bmp); bmp.close?.(); LIVE.frames++; LIVE.lastFrame = Date.now(); })
    .catch(() => {})
    .finally(ack);
}

function startFpsMeter() {
  clearInterval(LIVE.fpsTimer);
  LIVE.frames = 0;
  LIVE.fpsTimer = setInterval(() => {
    $("#fps").textContent = LIVE.frames;
    $("#liveBadge").classList.toggle("idle", Date.now() - LIVE.lastFrame > 3000);
    LIVE.frames = 0;
  }, 1000);
}

function openPc(name) {
  S.focusPc = name;
  LIVE.gotLive = false;
  LIVE.lastFrame = 0;
  setControl(false, true);
  $("#dlgTitle").textContent = name;
  ctx2d.clearRect(0, 0, canvas.width, canvas.height);
  if (S.thumbs[name]) drawThumb(S.thumbs[name]);
  else { canvas.classList.add("hidden"); $("#dlgNoScreen").classList.remove("hidden"); }
  renderDialogInfo();
  renderDialogEvents();
  dlg.showModal();
  startFpsMeter();
  sendFocus();
}

function policyStatusHtml(p) {
  const st = p.policy_status;
  if (!p.service_online) return `🌐 Sekatan web: <b style="color:var(--danger)">⚠️ servis agent tidak berjalan</b> (sekatan terakhir masih aktif jika pernah dipasang)`;
  if (!st) return "🌐 Sekatan web: <span class='muted'>menunggu laporan…</span>";
  if (st.full_access) return `🌐 Sekatan web: <b style="color:var(--warn)">dimatikan (Full Access)</b>`;
  if (st.error) return `🌐 Sekatan web: <b style="color:var(--danger)">⚠️ gagal: ${esc(st.error)}</b>`;
  const parts = Object.entries(st.browsers || {}).filter(([, b]) => b.installed)
    .map(([n, b]) => `${n} ${b.blocked >= st.expected ? "✅" : "⚠️"} ${b.blocked}/${st.expected}`);
  const ok = parts.length && Object.values(st.browsers || {}).every((b) => !b.installed || b.blocked >= st.expected);
  return `🌐 Sekatan web: <b style="color:var(--${ok ? "ok" : "danger"})">${ok ? "aktif" : "tidak lengkap"}</b>
    · ${parts.join(" · ") || "Chrome/Edge tidak dijumpai"}${st.admin_user ? " · <span class='muted'>pengguna Administrator</span>" : ""}`;
}

function accountsHtml(p) {
  const a = p.policy_status?.accounts;
  if (!a) return "";
  if (a.error) return `👤 Akaun Windows: <b style="color:var(--danger)">⚠️ ${esc(a.error)}</b>`;
  const bits = [];
  bits.push(a.hidden?.length ? `admin disorok (${esc(a.hidden.join(", "))})`
    : (a.admins?.length && S.settings.hide_admin_accounts && !p.full_access
      ? `<b style="color:var(--warn)">admin tidak disorok: tiada akaun pelajar Standard User</b>` : "admin dipaparkan"));
  bits.push(a.autologon ? `log masuk automatik: <b>${esc(a.autologon)}</b>` : "tiada log masuk automatik");
  return `👤 Akaun Windows: ${bits.join(" · ")}${a.warning ? ` · <b style="color:var(--warn)">⚠️ ${esc(a.warning)}</b>` : ""}`;
}

function renderDialogInfo() {
  const p = S.pcs.get(S.focusPc);
  if (!p) return;
  $("#dlgFull").checked = !!p.pc_full_access;
  $("#controlBtn").disabled = !p.ui_online;
  $("#dlgInfo").innerHTML = `
    <div><span class="dot ${p.online ? "on" : ""}" style="display:inline-block"></span>
      ${p.online ? "Online" : "Offline"} · Pengguna: <b>${esc(p.user || "-")}</b> · IP ${esc(p.ip || "-")}
      ${p.full_access ? ` · <b style="color:var(--warn)">FULL ACCESS</b>` : ""}
      ${p.online && !p.service_online ? ` · <b style="color:var(--danger)">⚠️ Servis perlindungan tidak berjalan</b>` : ""}</div>
    <div>Sedang dibuka: <b>${esc(p.active_window || "-")}</b></div>
    <div>${policyStatusHtml(p)}</div>
    <div>${accountsHtml(p)}</div>
    <div class="row" style="align-items:center">Folder:
      <select id="dlgFolder" style="width:auto">
        <option value="">— Tiada folder —</option>
        ${S.groups.map((g) => `<option value="${esc(g.id)}" ${g.pcs.includes(p.name) ? "selected" : ""}>📁 ${esc(g.name)}</option>`).join("")}
      </select></div>
    ${p.apps?.length ? `<div class="apps" title="Tekan ✕ untuk menutup aplikasi">${p.apps.map((a) =>
      `<span>${esc(a)}<button class="app-kill" data-kill="${esc(a)}" aria-label="Tutup ${esc(a)}">✕</button></span>`).join("")}</div>` : ""}`;
}

$("#dlgInfo").addEventListener("change", (e) => {
  if (e.target.id === "dlgFolder") movePcs([S.focusPc], e.target.value || null);
});
$("#dlgWake").addEventListener("click", () => doAction("wake", [S.focusPc], S.focusPc));

$("#dlgInfo").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-kill]");
  if (!b) return;
  const app = b.dataset.kill;
  if (!confirm(`Tutup ${app} di ${S.focusPc}? Kerja yang belum disimpan akan hilang.`)) return;
  try { await api(`/api/pc/${encodeURIComponent(S.focusPc)}/kill`, { process: app }); toast(`❌ ${app} ditutup`); }
  catch (err) { toast(err.message); }
});

function renderDialogEvents() {
  const evs = S.events.filter((e) => e.pc === S.focusPc).slice(0, 30);
  $("#dlgEvents").innerHTML = evs.length ? evs.map(eventHtml).join("") : `<p class="muted">Tiada aktiviti.</p>`;
  api(`/api/events?pc=${encodeURIComponent(S.focusPc)}&limit=40`).then((list) => {
    if (list.length) $("#dlgEvents").innerHTML = list.map(eventHtml).join("");
  }).catch(() => {});
}

function closePc() {
  setControl(false, true);
  clearInterval(LIVE.fpsTimer);
  S.focusPc = null;
  sendFocus();
  if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
}
$("#dlgClose").addEventListener("click", () => dlg.close());
dlg.addEventListener("close", closePc);
dlg.addEventListener("click", (e) => { if (e.target === dlg) dlg.close(); });
dlg.addEventListener("cancel", (e) => { if (LIVE.control) e.preventDefault(); }); // Esc dihantar ke PC semasa kawalan

$$("[data-pc-action]").forEach((b) => b.addEventListener("click", () =>
  doAction(b.dataset.pcAction, [S.focusPc], S.focusPc)));
$$("[data-pc-power]").forEach((b) => b.addEventListener("click", () =>
  doPower(b.dataset.pcPower, [S.focusPc], S.focusPc)));

$("#dlgFull").addEventListener("change", async (e) => {
  const on = e.target.checked;
  try {
    await api("/api/full_access", { targets: [S.focusPc], on });
    toast(`${S.focusPc}: Full Access ${on ? "HIDUP" : "MATI"}`);
  } catch (err) { toast(err.message); e.target.checked = !on; }
});

$("#fullscreenBtn").addEventListener("click", () => {
  const wrap = $("#screenWrap");
  if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
  else if (!wrap.requestFullscreen) toast("Skrin penuh tidak disokong di peranti ini");
  else wrap.requestFullscreen()
    .then(() => screen.orientation?.lock?.("landscape").catch(() => {})) // phone: pusing ke melintang
    .catch(() => toast("Skrin penuh tidak disokong di peranti ini"));
});

// ---------- mod kawalan ----------
function setControl(on, local = false) {
  LIVE.control = on;
  LIVE.nextRight = false;
  $("#rightClickBtn").classList.remove("active");
  $("#controlBtn").classList.toggle("warn-on", on);
  $("#controlBtn").textContent = on ? "⏹ Berhenti kawal" : "🖱 Kawal PC";
  $("#screenWrap").classList.toggle("controlling", on);
  $("#ctrlBar").classList.toggle("hidden", !on);
  $("#ctrlHint").classList.toggle("hidden", !on);
  if (on) canvas.focus();
  if (!local) return;
  if (S.focusPc && S.ws?.readyState === 1 && !on) wsSend({ type: "control", pc: S.focusPc, on: false });
}

$("#controlBtn").addEventListener("click", () => {
  if (LIVE.control) { setControl(false, true); return; }
  LIVE.requested = true;
  wsSend({ type: "control", pc: S.focusPc, on: true });
});

function sendInput(ev) {
  if (LIVE.control && S.focusPc) wsSend({ type: "input", pc: S.focusPc, ev });
}

function pos(e) {
  const r = canvas.getBoundingClientRect();
  return {
    x: Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)),
    y: Math.min(1, Math.max(0, (e.clientY - r.top) / r.height)),
  };
}

let pendingMove = null;
function queueMove(p) {
  if (!pendingMove) requestAnimationFrame(() => { sendInput({ t: "move", ...pendingMove }); pendingMove = null; });
  pendingMove = p;
}

const touch = { id: null, start: null, timer: null, dragging: false, long: false };

function click(p, b) {
  sendInput({ t: "move", ...p });
  sendInput({ t: "down", b, ...p });
  sendInput({ t: "up", b, ...p });
}

canvas.addEventListener("pointerdown", (e) => {
  if (!LIVE.control) return;
  e.preventDefault();
  canvas.focus();
  canvas.setPointerCapture(e.pointerId);
  const p = pos(e);
  if (e.pointerType === "mouse") {
    sendInput({ t: "move", ...p });
    sendInput({ t: "down", b: e.button === 1 ? 1 : e.button === 2 ? 2 : 0, ...p });
    return;
  }
  // sentuhan: tunggu untuk bezakan ketik / tekan lama / seret
  touch.id = e.pointerId; touch.start = { cx: e.clientX, cy: e.clientY, p };
  touch.dragging = false; touch.long = false;
  clearTimeout(touch.timer);
  touch.timer = setTimeout(() => { touch.long = true; click(p, 2); }, 550);
});

canvas.addEventListener("pointermove", (e) => {
  if (!LIVE.control) return;
  const p = pos(e);
  if (e.pointerType === "mouse") { queueMove(p); return; }
  if (touch.id !== e.pointerId || touch.long) return;
  const moved = Math.hypot(e.clientX - touch.start.cx, e.clientY - touch.start.cy) > 10;
  if (!touch.dragging && moved) {
    clearTimeout(touch.timer);
    touch.dragging = true;
    sendInput({ t: "move", ...touch.start.p });
    sendInput({ t: "down", b: 0, ...touch.start.p });
  }
  if (touch.dragging) queueMove(p);
});

canvas.addEventListener("pointerup", (e) => {
  if (!LIVE.control) return;
  const p = pos(e);
  if (e.pointerType === "mouse") {
    sendInput({ t: "up", b: e.button === 1 ? 1 : e.button === 2 ? 2 : 0, ...p });
    return;
  }
  if (touch.id !== e.pointerId) return;
  clearTimeout(touch.timer);
  if (touch.dragging) sendInput({ t: "up", b: 0, ...p });
  else if (!touch.long) {
    click(p, LIVE.nextRight ? 2 : 0);
    LIVE.nextRight = false;
    $("#rightClickBtn").classList.remove("active");
  }
  touch.id = null;
});
canvas.addEventListener("pointercancel", () => { clearTimeout(touch.timer); touch.id = null; });
canvas.addEventListener("contextmenu", (e) => { if (LIVE.control) e.preventDefault(); });

let wheelAcc = 0, wheelPos = null;
canvas.addEventListener("wheel", (e) => {
  if (!LIVE.control) return;
  e.preventDefault();
  const unit = e.deltaMode === 1 ? 40 : e.deltaMode === 2 ? 800 : 1;
  wheelAcc += e.deltaY * unit * 1.2;
  wheelPos = pos(e);
  if (Math.abs(wheelAcc) >= 60) {
    sendInput({ t: "wheel", dy: Math.round(wheelAcc), ...wheelPos });
    wheelAcc = 0;
  }
}, { passive: false });

function isTyping(el) {
  return el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT");
}
for (const type of ["keydown", "keyup"]) {
  document.addEventListener(type, (e) => {
    if (!LIVE.control || !dlg.open || isTyping(e.target) || !e.code) return;
    e.preventDefault();
    sendInput({ t: "key", code: e.code, down: type === "keydown" });
  });
}

$("#typeForm").addEventListener("submit", (e) => {
  e.preventDefault();
  const s = $("#typeText").value;
  if (!s) return;
  sendInput({ t: "text", s });
  $("#typeText").value = "";
});
$$("[data-keys]").forEach((b) => b.addEventListener("click", () =>
  sendInput({ t: "keys", seq: b.dataset.keys.split(",") })));
$$("[data-scroll]").forEach((b) => b.addEventListener("click", () =>
  sendInput({ t: "wheel", dy: Number(b.dataset.scroll) * 360, x: 0.5, y: 0.5 })));
$("#rightClickBtn").addEventListener("click", (e) => {
  LIVE.nextRight = !LIVE.nextRight;
  e.currentTarget.classList.toggle("active", LIVE.nextRight);
  if (LIVE.nextRight) toast("Sentuh skrin sekali untuk klik kanan");
});

// ---------- kuasa ----------
async function doPower(action, tg, label) {
  const words = { shutdown: "TUTUP", restart: "RESTART", logoff: "LOG KELUAR pelajar di" };
  if (!confirm(`${words[action]} ${label}? Kerja pelajar yang belum disimpan akan hilang.`)) return;
  try {
    const r = await api("/api/power", { action, targets: tg });
    toast(`⏻ Arahan dihantar ke ${r.pcs.length} PC`);
  } catch (err) { toast(err.message); }
}

const powerDlg = $("#powerDialog");
function openPowerDialog(tg, label) {
  powerDlg.dataset.targets = JSON.stringify(tg);
  powerDlg.dataset.label = label;
  $("#powerTarget").textContent = `Untuk: ${label}`;
  powerDlg.showModal();
}
$$("#powerDialog [data-power]").forEach((b) => b.addEventListener("click", async () => {
  powerDlg.close();
  await doPower(b.dataset.power, JSON.parse(powerDlg.dataset.targets), powerDlg.dataset.label);
}));
$("#powerCancel").addEventListener("click", () => powerDlg.close());

// ================= Tab =================
$$(".tabs button").forEach((b) => b.addEventListener("click", () => {
  $$(".tabs button").forEach((x) => x.classList.toggle("active", x === b));
  $$(".tab").forEach((t) => t.classList.toggle("active", t.id === "tab-" + b.dataset.tab));
  if ("Notification" in window && Notification.permission === "default") Notification.requestPermission();
}));

// ================= PWA & Share Target =================
if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});

(async function init() {
  // Link yang dikongsi dari app lain (Share -> PC Monitor Master)
  const params = new URLSearchParams(location.search);
  const shared = params.get("url") || (params.get("text") || "").match(/https?:\/\/\S+/)?.[0];
  try {
    const st = await fetch("/api/setup_status").then((r) => r.json());
    if (st.needs_setup) { showSetup(st.local); return; }
    await start();
    if (shared) {
      history.replaceState(null, "", "/");
      $$(".tabs button").find((b) => b.dataset.tab === "links").click();
      $("#linkUrl").value = shared;
      toast("Link diterima. Pilih PC dan tekan Hantar.");
    }
  } catch {
    showLogin();
  }
})();

"use strict";

// ================= Keadaan =================
const S = {
  pcs: new Map(),
  thumbs: {},
  settings: {},
  events: [],
  requests: [],
  links: [],
  telegram: false,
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
};
const ALERT_KINDS = new Set(["blocked_app", "install_request", "uac_blocked", "install_failed"]);

// ================= Utiliti =================
async function api(path, body) {
  const opts = body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  };
  const res = await fetch(path, { credentials: "same-origin", ...opts });
  if (res.status === 401) { showLogin(); throw new Error("Sila log masuk"); }
  const data = await res.json().catch(() => ({}));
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
    case "install_request": case "install_approved": case "install_denied":
    case "install_started": return d.name + (d.by ? ` (oleh ${d.by})` : "");
    case "install_failed": return `${d.name}: ${d.msg || ""}`;
    case "full_access": return `${d.on ? "HIDUP" : "MATI"} untuk ${d.targets}`;
    case "link_sent": return `${d.url} → ${d.count} PC`;
    case "lock": case "unlock": return `${d.count} PC`;
    case "message": return `"${d.text}" → ${d.count} PC`;
    case "agent_log": return d.msg;
    default: return "";
  }
}

function targets() {
  return S.selecting && S.selected.size ? [...S.selected] : "*";
}
function targetLabel() {
  return S.selecting && S.selected.size ? `${S.selected.size} PC dipilih` : "SEMUA PC";
}

// ================= Log masuk =================
function showLogin() {
  $("#app").classList.add("hidden");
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
  $("#app").classList.remove("hidden");
  S.pcs = new Map(st.pcs.map((p) => [p.name, p]));
  S.thumbs = Object.fromEntries(Object.entries(st.thumbs).map(([k, v]) => [k, v.data]));
  S.settings = st.settings;
  S.events = st.events;
  S.requests = st.install_requests;
  S.links = st.links;
  S.telegram = st.telegram;
  renderAll();
  connectWs();
}

function connectWs() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${location.host}/ws/dashboard`);
  S.ws = ws;
  ws.onopen = () => {
    setConn(true);
    if (S.focusPc) ws.send(JSON.stringify({ type: "focus", pc: S.focusPc }));
  };
  ws.onmessage = (e) => onMessage(JSON.parse(e.data));
  ws.onclose = (e) => {
    setConn(false);
    if (e.code === 4401) { showLogin(); return; }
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
    case "screenshot":
      if (m.hi) {
        if (S.focusPc === m.pc) showDialogScreen(m.data);
      } else {
        S.thumbs[m.pc] = m.data;
        const img = document.querySelector(`.pc[data-name="${CSS.escape(m.pc)}"] .thumb img`);
        if (img) img.src = "data:image/jpeg;base64," + m.data; else renderPc(S.pcs.get(m.pc));
        if (S.focusPc === m.pc && !$("#dlgScreen").dataset.hi) showDialogScreen(m.data);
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
  }
}

function notify(title, body) {
  if (document.visibilityState === "visible") return;
  if ("Notification" in window && Notification.permission === "granted") {
    navigator.serviceWorker?.ready
      .then((reg) => reg.showNotification(title, { body, icon: "/static/icon-192.png" }))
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
}

function renderCounts() {
  const pcs = [...S.pcs.values()];
  $("#onlineCount").textContent = pcs.filter((p) => p.online).length;
  $("#totalCount").textContent = pcs.length;
  $("#emptyLab").classList.toggle("hidden", pcs.length > 0);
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
  for (const p of S.pcs.values()) {
    const el = document.createElement("div");
    el.dataset.name = p.name;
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
}

function updateSelInfo() {
  const info = $("#selInfo");
  info.classList.toggle("hidden", !S.selecting);
  info.textContent = S.selected.size ? `${S.selected.size} PC dipilih` : "Tekan PC untuk pilih";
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
  for (const key of ["block_installs", "safe_search", "telegram_alert_blocked_apps"]) {
    f.elements[key].checked = !!S.settings[key];
  }
  f.elements.screenshot_interval.value = S.settings.screenshot_interval;
  $("#tgStatus").textContent = S.telegram
    ? "✅ Bot Telegram aktif. Alert dan butang Proceed/Tolak dihantar ke Telegram cikgu."
    : "⚠️ Telegram belum disetkan. Lihat panduan (server/config.json).";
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
    if (action === "lock") {
      message = prompt(`Kunci skrin ${label}. Mesej di skrin:`, "Sila pandang ke hadapan 👀");
      if (message === null) return;
    }
    try {
      const r = await api("/api/lock", { targets: tg, on: action === "lock", message });
      toast(`${action === "lock" ? "🔒 Dikunci" : "🔓 Dibuka"}: ${r.pcs.length} PC`);
    } catch (err) { toast(err.message); }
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

// ================= Dialog PC =================
const dlg = $("#pcDialog");

function openPc(name) {
  S.focusPc = name;
  $("#dlgTitle").textContent = name;
  $("#dlgScreen").removeAttribute("src");
  delete $("#dlgScreen").dataset.hi;
  if (S.thumbs[name]) showDialogScreen(S.thumbs[name]);
  else { $("#dlgScreen").classList.add("hidden"); $("#dlgNoScreen").classList.remove("hidden"); }
  renderDialogInfo();
  renderDialogEvents();
  dlg.showModal();
  S.ws?.readyState === 1 && S.ws.send(JSON.stringify({ type: "focus", pc: name }));
}

function showDialogScreen(data, hi = true) {
  const img = $("#dlgScreen");
  img.src = "data:image/jpeg;base64," + data;
  if (hi) img.dataset.hi = "1";
  img.classList.remove("hidden");
  $("#dlgNoScreen").classList.add("hidden");
}

function renderDialogInfo() {
  const p = S.pcs.get(S.focusPc);
  if (!p) return;
  $("#dlgFull").checked = !!p.pc_full_access;
  $("#dlgInfo").innerHTML = `
    <div><span class="dot ${p.online ? "on" : ""}" style="display:inline-block"></span>
      ${p.online ? "Online" : "Offline"} · Pengguna: <b>${esc(p.user || "-")}</b> · IP ${esc(p.ip || "-")}
      ${p.full_access ? ` · <b style="color:var(--warn)">FULL ACCESS</b>` : ""}
      ${p.online && !p.service_online ? ` · <b style="color:var(--danger)">⚠️ Servis perlindungan tidak berjalan</b>` : ""}</div>
    <div>Sedang dibuka: <b>${esc(p.active_window || "-")}</b></div>
    ${p.apps?.length ? `<div class="apps">${p.apps.map((a) => `<span>${esc(a)}</span>`).join("")}</div>` : ""}`;
}

function renderDialogEvents() {
  const evs = S.events.filter((e) => e.pc === S.focusPc).slice(0, 30);
  $("#dlgEvents").innerHTML = evs.length ? evs.map(eventHtml).join("") : `<p class="muted">Tiada aktiviti.</p>`;
  api(`/api/events?pc=${encodeURIComponent(S.focusPc)}&limit=40`).then((list) => {
    if (list.length) $("#dlgEvents").innerHTML = list.map(eventHtml).join("");
  }).catch(() => {});
}

function closePc() {
  S.focusPc = null;
  S.ws?.readyState === 1 && S.ws.send(JSON.stringify({ type: "focus", pc: null }));
}
$("#dlgClose").addEventListener("click", () => dlg.close());
dlg.addEventListener("close", closePc);
dlg.addEventListener("click", (e) => { if (e.target === dlg) dlg.close(); });

$$("[data-pc-action]").forEach((b) => b.addEventListener("click", () =>
  doAction(b.dataset.pcAction, [S.focusPc], S.focusPc)));

$("#dlgFull").addEventListener("change", async (e) => {
  const on = e.target.checked;
  try {
    await api("/api/full_access", { targets: [S.focusPc], on });
    toast(`${S.focusPc}: Full Access ${on ? "HIDUP" : "MATI"}`);
  } catch (err) { toast(err.message); e.target.checked = !on; }
});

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

/* Magic Trackpad Gestures — Frontend Controller */

const FINGER_COLORS = ["#4f8cff", "#22c55e", "#f59e0b", "#ec4899", "#a78bfa"];

const state = {
  gestures: [],
  presets: [],
  quickActions: [],
  kindLabels: {},
  recentLog: [],
  paused: false,
  recording: false,
  startupEnabled: false,
  listener: { registered: false, connected: false, report_count: 0, error: null },
};

let editingId = null;
let capturedSig = null;
let activeActionType = "quick";
let capturingHotkey = false;
let gestureMode = "record"; // "record" | "zone"
let selectedHoldZone = "1D";
let selectedTapZone = "1A";
const fingerTrails = new Map(); // id -> [{x, y, t}]

const ZONE_COLS = "1234";
const ZONE_ROWS = "ABCD";
const ALL_ZONES = [];
for (const r of ZONE_ROWS) for (const c of ZONE_COLS) ALL_ZONES.push(c + r);

function zoneOf(xn, yn) {
  const col = Math.min(3, Math.max(0, Math.floor(xn * 4)));
  const row = Math.min(3, Math.max(0, Math.floor(yn * 4)));
  return ZONE_COLS[col] + ZONE_ROWS[row];
}

function zoneRect(z, W, H) {
  const col = ZONE_COLS.indexOf(z[0]);
  const row = ZONE_ROWS.indexOf(z[1]);
  return { x: (col * W) / 4, y: (row * H) / 4, w: W / 4, h: H / 4 };
}

// DOM refs
const canvas = document.getElementById("pad-canvas");
const ctx = canvas.getContext("2d");
const padOverlay = document.getElementById("pad-overlay");
const padRecBanner = document.getElementById("pad-rec-banner");
const liveFingersBadge = document.getElementById("live-fingers-badge");

const statusPill = document.getElementById("status-pill");
const statusText = document.getElementById("status-text");
const btnPause = document.getElementById("btn-pause");
const pauseIcon = document.getElementById("pause-icon");
const pauseLabel = document.getElementById("pause-label");
const chkStartup = document.getElementById("chk-startup");

const mSource = document.getElementById("m-source");
const mButton = document.getElementById("m-button");
const mForce = document.getElementById("m-force");
const mCount = document.getElementById("m-count");
const lastGestureBody = document.getElementById("last-gesture-body");

const modalBackdrop = document.getElementById("modal-backdrop");
const modalTitle = document.getElementById("modal-title");
const recWaiting = document.getElementById("rec-waiting");
const recCaptured = document.getElementById("rec-captured");
const recPreviewSvg = document.getElementById("rec-preview-svg");
const recSummaryTitle = document.getElementById("rec-summary-title");
const recSummaryMeta = document.getElementById("rec-summary-meta");
const inpName = document.getElementById("inp-name");
const inpThreshold = document.getElementById("inp-threshold");
const lblThreshold = document.getElementById("lbl-threshold");
const inpTol = document.getElementById("inp-tol");
const inpClick = document.getElementById("inp-click");
const inpRepeat = document.getElementById("inp-repeat");
const inpInterval = document.getElementById("inp-interval");
const lblInterval = document.getElementById("lbl-interval");
const selHaptic = document.getElementById("sel-haptic");
const btnHapticTest = document.getElementById("btn-haptic-test");
const wrapRepeat = document.getElementById("wrap-repeat");
const wrapRepeatSpeed = document.getElementById("wrap-repeat-speed");
const selQuick = document.getElementById("sel-quick");
const inpHotkey = document.getElementById("inp-hotkey");
const btnKeyRec = document.getElementById("btn-keyrec");
const btnKeyTest = document.getElementById("btn-keytest");
const inpCommand = document.getElementById("inp-command");
const inpUrl = document.getElementById("inp-url");
const modalSave = document.getElementById("modal-save");

let toastTimer = null;
function showToast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add("hidden"), 2800);
}

// ---------------------------------------------------------------------------
// API helpers
// ---------------------------------------------------------------------------
async function api(url, opts = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...opts,
  });
  return res.json();
}

function applyState(data) {
  state.gestures = data.gestures || [];
  state.presets = data.presets || [];
  state.quickActions = data.quick_actions || [];
  state.kindLabels = data.kind_labels || {};
  state.recentLog = data.recent_log || [];
  state.paused = !!data.paused;
  state.recording = !!data.recording;
  state.startupEnabled = !!data.startup_enabled;
  state.listener = data.listener || state.listener;

  populateQuickActions();
  renderHeader();
  renderGestures();
  renderPresets();
  renderLog();
}

function populateQuickActions() {
  if (selQuick.options.length > 0) return;
  const groups = {};
  for (const a of state.quickActions) {
    (groups[a.group] = groups[a.group] || []).push(a);
  }
  for (const [grp, items] of Object.entries(groups)) {
    const og = document.createElement("optgroup");
    og.label = grp;
    for (const item of items) {
      const opt = document.createElement("option");
      opt.value = item.id;
      opt.textContent = `${item.label}`;
      og.appendChild(opt);
    }
    selQuick.appendChild(og);
  }
}

function describeAction(action) {
  if (!action) return "Sem ação";
  if (action.type === "quick") {
    const found = state.quickActions.find((a) => a.id === action.value);
    return found ? found.label : action.value;
  }
  if (action.type === "hotkey") return `Atalho: ${(action.value || "").toUpperCase()}`;
  if (action.type === "command") return `Programa: ${action.value}`;
  if (action.type === "url") return `Site: ${action.value}`;
  return action.value || "—";
}

function renderHeader() {
  if (state.listener.error) {
    statusPill.className = "pill pill-err";
    statusText.textContent = "Erro no Raw Input";
  } else if (state.listener.connected) {
    statusPill.className = "pill pill-ok";
    statusText.textContent = "Trackpad conectado";
  } else if (state.listener.registered) {
    statusPill.className = "pill pill-wait";
    statusText.textContent = "Pronto — toque no pad";
  } else {
    statusPill.className = "pill pill-wait";
    statusText.textContent = "Inicializando…";
  }

  mCount.textContent = String(state.listener.report_count || 0);
  chkStartup.checked = state.startupEnabled;

  if (state.paused) {
    btnPause.classList.add("btn-paused");
    pauseIcon.textContent = "▶";
    pauseLabel.textContent = "Pausado";
  } else {
    btnPause.classList.remove("btn-paused");
    pauseIcon.textContent = "⏸";
    pauseLabel.textContent = "Ativo";
  }

  padRecBanner.classList.toggle("hidden", !state.recording);
}

// ---------------------------------------------------------------------------
// SVG thumbnail generator
// ---------------------------------------------------------------------------
function makeGestureSvg(sig) {
  const kind = (sig && sig.kind) || "custom";
  if (kind === "zone_hold_tap") {
    const hz = (sig.hold_zone || "1D").toUpperCase();
    const tz = (sig.tap_zone || "1A").toUpperCase();
    const hcol = ZONE_COLS.indexOf(hz[0]), hrow = ZONE_ROWS.indexOf(hz[1]);
    const tcol = ZONE_COLS.indexOf(tz[0]), trow = ZONE_ROWS.indexOf(tz[1]);
    let cells = "";
    for (let r = 0; r < 4; r++) {
      for (let c = 0; c < 4; c++) {
        const x = 6 + c * 17, y = 4 + r * 12;
        let fill = "rgba(255,255,255,0.06)";
        if (c === hcol && r === hrow) fill = "#4f8cff";
        if (c === tcol && r === trow) fill = "#22c55e";
        cells += `<rect x="${x}" y="${y}" width="15" height="10" rx="2" fill="${fill}"/>`;
      }
    }
    const hx = 6 + hcol * 17 + 7.5, hy = 4 + hrow * 12 + 5;
    const tx = 6 + tcol * 17 + 7.5, ty = 4 + trow * 12 + 5;
    return `<svg viewBox="0 0 80 56" fill="none">${cells}<line x1="${hx}" y1="${hy}" x2="${tx}" y2="${ty}" stroke="#fff" stroke-width="1.3" stroke-dasharray="2 2" opacity="0.85"/></svg>`;
  }
  if (kind === "pinch_in") {
    return `<svg viewBox="0 0 80 56" fill="none">
      <circle cx="40" cy="28" r="5" fill="#4f8cff" opacity="0.9"/>
      <path d="M16 12L31 22M64 12L49 22M16 44L31 34M64 44L49 34" stroke="#82b0ff" stroke-width="2.5" stroke-linecap="round"/>
      <circle cx="14" cy="10" r="3" fill="#22c55e"/><circle cx="66" cy="10" r="3" fill="#22c55e"/>
      <circle cx="14" cy="46" r="3" fill="#22c55e"/><circle cx="66" cy="46" r="3" fill="#22c55e"/>
    </svg>`;
  }
  if (kind === "pinch_out") {
    return `<svg viewBox="0 0 80 56" fill="none">
      <circle cx="40" cy="28" r="4" fill="#82b0ff" opacity="0.7"/>
      <path d="M31 22L16 12M49 22L64 12M31 34L16 44M49 34L64 44" stroke="#22c55e" stroke-width="2.5" stroke-linecap="round"/>
      <circle cx="13" cy="10" r="3.5" fill="#4f8cff"/><circle cx="67" cy="10" r="3.5" fill="#4f8cff"/>
      <circle cx="13" cy="46" r="3.5" fill="#4f8cff"/><circle cx="67" cy="46" r="3.5" fill="#4f8cff"/>
    </svg>`;
  }
  if (kind === "rotate_cw" || kind === "rotate_ccw") {
    const flip = kind === "rotate_ccw" ? 'transform="scale(-1,1) translate(-80,0)"' : "";
    return `<svg viewBox="0 0 80 56" fill="none">
      <g ${flip}>
        <path d="M23 28a17 17 0 1 1 6 13" stroke="#a78bfa" stroke-width="3" stroke-linecap="round"/>
        <path d="M24 38l5 3-1 6" stroke="#a78bfa" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>
      </g>
    </svg>`;
  }
  if (kind === "tap" || kind === "click") {
    const ring = kind === "click" ? `<circle cx="40" cy="28" r="18" stroke="#f59e0b" stroke-width="2" stroke-dasharray="3 3"/>` : "";
    return `<svg viewBox="0 0 80 56" fill="none">
      ${ring}
      <circle cx="40" cy="28" r="11" stroke="#4f8cff" stroke-width="2.2" opacity="0.65"/>
      <circle cx="40" cy="28" r="5" fill="#4f8cff"/>
    </svg>`;
  }

  // Draw actual recorded preview path
  const pts = (sig && sig.preview_path && sig.preview_path.length >= 2)
    ? sig.preview_path
    : null;
  if (pts) {
    const pad = 9;
    const xs = pts.map((p) => p[0]);
    const ys = pts.map((p) => p[1]);
    const minX = Math.min(...xs), maxX = Math.max(...xs);
    const minY = Math.min(...ys), maxY = Math.max(...ys);
    const span = Math.max(maxX - minX, maxY - minY, 0.08);
    const cx = (minX + maxX) / 2, cy = (minY + maxY) / 2;
    const map = (p) => [
      40 + ((p[0] - cx) / span) * (80 - pad * 2),
      28 + ((p[1] - cy) / span) * (56 - pad * 2),
    ];
    const mapped = pts.map(map);
    const d = mapped.map((p, i) => `${i === 0 ? "M" : "L"}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(" ");
    const start = mapped[0];
    const end = mapped[mapped.length - 1];
    return `<svg viewBox="0 0 80 56" fill="none">
      <path d="${d}" stroke="#4f8cff" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>
      <circle cx="${start[0].toFixed(1)}" cy="${start[1].toFixed(1)}" r="3.2" fill="#22c55e"/>
      <circle cx="${end[0].toFixed(1)}" cy="${end[1].toFixed(1)}" r="4" fill="#f59e0b"/>
    </svg>`;
  }

  return `<svg viewBox="0 0 80 56" fill="none"><circle cx="40" cy="28" r="6" fill="#4f8cff"/></svg>`;
}

// ---------------------------------------------------------------------------
// Rendering lists
// ---------------------------------------------------------------------------
function renderGestures() {
  const list = document.getElementById("gestures-list");
  const empty = document.getElementById("gestures-empty");
  const tabCount = document.getElementById("tab-count");
  tabCount.textContent = String(state.gestures.length);

  if (state.gestures.length === 0) {
    list.innerHTML = "";
    empty.classList.remove("hidden");
    return;
  }
  empty.classList.add("hidden");

  list.innerHTML = state.gestures.map((g) => {
    const sig = g.signature || {};
    const fc = sig.finger_count || 0;
    const isZone = sig.kind === "zone_hold_tap";
    const kindLabel = isZone
      ? `Segurar ${sig.hold_zone} + ${g.require_click ? "clicar" : "tocar"} ${sig.tap_zone}`
      : (state.kindLabels[sig.kind] || sig.kind || "Gesto");
    const actionLabel = describeAction(g.action);
    return `
      <div class="gesture-card ${g.enabled ? "" : "disabled"}">
        <div class="gesture-thumb">${makeGestureSvg(sig)}</div>
        <div>
          <div class="g-title">${escapeHtml(g.name)}</div>
          <div class="g-tags">
            <span class="tag tag-blue">${isZone ? "Âncora + Repetir" : `${fc} ${fc === 1 ? "dedo" : "dedos"}`}</span>
            <span class="tag">${escapeHtml(kindLabel)}</span>
            <span class="tag tag-green">→ ${escapeHtml(actionLabel)}</span>
            ${g.repeat_on_hold ? `<span class="tag">↻ Segurar (${g.repeat_interval_ms || 95}ms)</span>` : ""}
            ${g.haptic && g.haptic !== "off" ? `<span class="tag">〰 ${escapeHtml(g.haptic === "light" ? "Leve" : g.haptic === "firm" ? "Forte" : "Médio")}</span>` : ""}
            ${isZone ? "" : `<span class="tag">${g.threshold || 68}%</span>`}
            ${g.require_click ? '<span class="tag">Clique físico</span>' : ""}
          </div>
        </div>
        <div class="g-controls">
          <label class="switch" title="${g.enabled ? "Desativar" : "Ativar"}">
            <input type="checkbox" ${g.enabled ? "checked" : ""} onchange="toggleGesture('${g.id}', this.checked)" />
            <span class="slider"></span>
          </label>
          <button class="btn btn-sm btn-ghost" onclick="testGesture('${g.id}')" title="Executar ação agora">Testar</button>
          <button class="btn btn-sm btn-ghost" onclick="editGesture('${g.id}')" title="Editar">Editar</button>
          <button class="btn btn-sm btn-danger" onclick="deleteGesture('${g.id}')" title="Excluir">✕</button>
        </div>
      </div>
    `;
  }).join("");
}

function renderPresets() {
  const container = document.getElementById("presets-list");
  container.innerHTML = state.presets.map((p) => {
    const sig = p.signature || {};
    const kindLabel = state.kindLabels[sig.kind] || sig.kind;
    return `
      <div class="preset-card">
        <div style="display:flex;gap:12px;align-items:center;">
          <div class="gesture-thumb">${makeGestureSvg(sig)}</div>
          <div>
            <h3>${escapeHtml(p.name)}</h3>
            <div class="muted">${sig.finger_count} dedos · ${escapeHtml(kindLabel)}</div>
          </div>
        </div>
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
          <span class="tag tag-green">→ ${escapeHtml(describeAction(p.action))}</span>
          <button class="btn btn-sm btn-primary" onclick="addPreset('${p.id}')">+ Adicionar</button>
        </div>
      </div>
    `;
  }).join("");
}

function renderLog() {
  const list = document.getElementById("log-list");
  if (!state.recentLog.length) {
    list.innerHTML = `<div class="empty-state">Faça um gesto com 2 a 5 dedos no trackpad para ver os detalhes aqui.</div>`;
    return;
  }
  list.innerHTML = state.recentLog.map((e) => {
    const badge = e.triggered
      ? `<span class="tag tag-green">DISPAROU: ${escapeHtml(e.best_name || "")} (${e.best_score}%)</span>`
      : (e.best_name
          ? `<span class="tag">Mais próximo: ${escapeHtml(e.best_name)} (${e.best_score}%)</span>`
          : `<span class="tag">Sem correspondência</span>`);
    return `
      <div class="log-item ${e.triggered ? "triggered" : ""}">
        <div>
          <strong>${e.finger_count} dedos · ${escapeHtml(e.kind_label || e.kind)}</strong>
          <div class="log-meta">${e.time} · spread=${e.spread_delta} · rot=${e.rotation_deg}° · dist=${e.path_len} · ${e.duration_ms}ms${e.clicked ? " · CLIQUE" : ""}</div>
        </div>
        ${badge}
      </div>
    `;
  }).join("");
}

function escapeHtml(s) {
  return String(s || "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}

// ---------------------------------------------------------------------------
// Live Trackpad Canvas
// ---------------------------------------------------------------------------
function drawFrame(frame) {
  const W = canvas.width;
  const H = canvas.height;
  ctx.clearRect(0, 0, W, H);

  // 4x4 grid + subtle zone labels + active hold/tap highlights
  const activeZones = new Set();
  for (const c of frame.contacts) {
    if (c.tipswitch) activeZones.add(zoneOf(c.xn, c.yn));
  }
  const zoneGestures = state.gestures.filter((g) => g.enabled && g.signature && g.signature.kind === "zone_hold_tap");
  const holdSet = new Set(zoneGestures.map((g) => (g.signature.hold_zone || "").toUpperCase()));
  const engagedTargets = new Map();
  for (const g of zoneGestures) {
    const hz = (g.signature.hold_zone || "").toUpperCase();
    const tz = (g.signature.tap_zone || "").toUpperCase();
    if (activeZones.has(hz)) {
      engagedTargets.set(tz, g);
    }
  }

  for (const z of ALL_ZONES) {
    const rect = zoneRect(z, W, H);
    if (engagedTargets.has(z)) {
      ctx.fillStyle = "rgba(34, 197, 94, 0.18)";
      ctx.fillRect(rect.x + 2, rect.y + 2, rect.w - 4, rect.h - 4);
      ctx.strokeStyle = "rgba(34, 197, 94, 0.55)";
      ctx.lineWidth = 1.5;
      ctx.strokeRect(rect.x + 2, rect.y + 2, rect.w - 4, rect.h - 4);
    } else if (holdSet.has(z)) {
      ctx.fillStyle = activeZones.has(z) ? "rgba(79, 140, 255, 0.28)" : "rgba(79, 140, 255, 0.08)";
      ctx.fillRect(rect.x + 2, rect.y + 2, rect.w - 4, rect.h - 4);
    }

    ctx.fillStyle = engagedTargets.has(z)
      ? "rgba(134, 239, 172, 0.92)"
      : holdSet.has(z)
        ? "rgba(147, 197, 253, 0.78)"
        : "rgba(255, 255, 255, 0.18)";
    ctx.font = "600 11px Cascadia Mono, Consolas, monospace";
    ctx.textAlign = "left";
    ctx.textBaseline = "top";
    ctx.fillText(z, rect.x + 8, rect.y + 7);

    if (engagedTargets.has(z)) {
      const g = engagedTargets.get(z);
      const shortLbl = describeAction(g.action)
        .replace("Diminuir volume", "Vol -")
        .replace("Aumentar volume", "Vol +")
        .replace("Mudo / Desmutar", "Mudo")
        .replace("Play / Pause mídia", "Play/Pause");
      ctx.fillStyle = "rgba(220, 252, 231, 0.92)";
      ctx.font = "600 12px Segoe UI, sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(shortLbl.slice(0, 14), rect.x + rect.w / 2, rect.y + rect.h / 2 + 4);
    }
  }

  ctx.strokeStyle = "rgba(255,255,255,0.06)";
  ctx.lineWidth = 1;
  for (let i = 1; i < 4; i++) {
    ctx.beginPath();
    ctx.moveTo((W * i) / 4, 0);
    ctx.lineTo((W * i) / 4, H);
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(0, (H * i) / 4);
    ctx.lineTo(W, (H * i) / 4);
    ctx.stroke();
  }

  // Click ring
  if (frame.button) {
    ctx.strokeStyle = "rgba(239,68,68,0.85)";
    ctx.lineWidth = 5;
    ctx.strokeRect(2.5, 2.5, W - 5, H - 5);
  }

  const now = performance.now();
  const activeIds = new Set();

  for (const c of frame.contacts) {
    if (!c.tipswitch) continue;
    activeIds.add(c.id);
    const x = c.xn * W;
    const y = c.yn * H;
    let trail = fingerTrails.get(c.id);
    if (!trail) {
      trail = [];
      fingerTrails.set(c.id, trail);
    }
    trail.push({ x, y, t: now });
    if (trail.length > 26) trail.shift();
  }

  // Fade old trails
  for (const [id, trail] of fingerTrails.entries()) {
    while (trail.length && now - trail[0].t > 550) trail.shift();
    if (!trail.length) {
      fingerTrails.delete(id);
      continue;
    }
    const color = FINGER_COLORS[id % FINGER_COLORS.length];
    if (trail.length >= 2) {
      ctx.beginPath();
      ctx.moveTo(trail[0].x, trail[0].y);
      for (let i = 1; i < trail.length; i++) ctx.lineTo(trail[i].x, trail[i].y);
      ctx.strokeStyle = color + "88";
      ctx.lineWidth = 4;
      ctx.lineCap = "round";
      ctx.lineJoin = "round";
      ctx.stroke();
    }
  }

  // Draw contacts
  let activeCount = 0;
  for (const c of frame.contacts) {
    const x = c.xn * W;
    const y = c.yn * H;
    const frac = Math.min(1, (c.pressure || 40) / 260);
    const r = 10 + frac * 18;
    const color = FINGER_COLORS[c.id % FINGER_COLORS.length];

    if (c.tipswitch) {
      activeCount++;
      ctx.beginPath();
      ctx.arc(x, y, r + 6, 0, Math.PI * 2);
      ctx.fillStyle = color + "26";
      ctx.fill();

      ctx.beginPath();
      ctx.arc(x, y, r, 0, Math.PI * 2);
      ctx.fillStyle = color;
      ctx.fill();
      ctx.lineWidth = 2;
      ctx.strokeStyle = "#ffffffcc";
      ctx.stroke();

      ctx.fillStyle = "#fff";
      ctx.font = "bold 12px Segoe UI, sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(String(c.id), x, y);
    } else {
      ctx.beginPath();
      ctx.arc(x, y, 7, 0, Math.PI * 2);
      ctx.strokeStyle = "rgba(150,180,255,0.45)";
      ctx.lineWidth = 1.5;
      ctx.stroke();
    }
  }

  padOverlay.classList.toggle("fade", activeCount > 0);
  liveFingersBadge.textContent = `${activeCount} ${activeCount === 1 ? "dedo" : "dedos"}`;
  mSource.textContent = frame.source || "—";
  mButton.textContent = frame.button ? "CLIQUE" : "Solto";
  mForce.textContent = String(frame.mech_force || 0);
}

// ---------------------------------------------------------------------------
// Actions
// ---------------------------------------------------------------------------
window.toggleGesture = async (id, enabled) => {
  await api(`/api/gestures/${id}/toggle`, {
    method: "POST",
    body: JSON.stringify({ enabled }),
  });
};

window.testGesture = async (id) => {
  const res = await api(`/api/gestures/${id}/test`, { method: "POST" });
  showToast(res.ok ? `Executado: ${res.message}` : `Erro: ${res.message}`);
};

window.deleteGesture = async (id) => {
  if (!confirm("Remover este gesto?")) return;
  await api(`/api/gestures/${id}`, { method: "DELETE" });
  showToast("Gesto removido.");
};

window.addPreset = async (id) => {
  const res = await api("/api/presets/add", {
    method: "POST",
    body: JSON.stringify({ id }),
  });
  if (res.gesture) {
    showToast(`Preset "${res.gesture.name}" adicionado!`);
  }
};

// ---------------------------------------------------------------------------
// Modal: Record / Edit
// ---------------------------------------------------------------------------
function setActionType(type) {
  activeActionType = type;
  document.querySelectorAll(".atype-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.atype === type);
  });
  ["quick", "hotkey", "command", "url"].forEach((t) => {
    document.getElementById(`atype-${t}`).classList.toggle("hidden", t !== type);
  });
}

function showCapturedSignature(sig, kindLabel) {
  capturedSig = sig;
  recWaiting.classList.add("hidden");
  recCaptured.classList.remove("hidden");
  recPreviewSvg.innerHTML = makeGestureSvg(sig);
  const label = kindLabel || state.kindLabels[sig.kind] || sig.kind;
  recSummaryTitle.textContent = `${sig.finger_count} ${sig.finger_count === 1 ? "dedo" : "dedos"} · ${label}`;
  recSummaryMeta.textContent = `spread: ${sig.spread_delta} · rotação: ${sig.rotation_deg}° · duração: ${sig.duration_ms}ms${sig.clicked ? " · clique" : ""}`;
  if (!inpName.value.trim()) {
    inpName.value = `${sig.finger_count} dedos — ${label}`;
  }
  modalSave.disabled = false;
}

function renderZoneGrids() {
  const holdEl = document.getElementById("grid-hold");
  const tapEl = document.getElementById("grid-tap");
  if (!holdEl || !tapEl) return;

  holdEl.innerHTML = ALL_ZONES.map((z) =>
    `<button type="button" class="zcell ${z === selectedHoldZone ? "selected-hold" : ""}" onclick="pickHoldZone('${z}')">${z}</button>`
  ).join("");
  tapEl.innerHTML = ALL_ZONES.map((z) =>
    `<button type="button" class="zcell ${z === selectedTapZone ? "selected-tap" : ""}" onclick="pickTapZone('${z}')">${z}</button>`
  ).join("");
  document.getElementById("zone-summary").innerHTML =
    `Segure um dedo em <strong>${selectedHoldZone}</strong> e toque/clique quantas vezes quiser em <strong>${selectedTapZone}</strong>.`;
}

window.pickHoldZone = (z) => {
  selectedHoldZone = z;
  syncZoneSignature();
  renderZoneGrids();
};

window.pickTapZone = (z) => {
  selectedTapZone = z;
  syncZoneSignature();
  renderZoneGrids();
};

function syncZoneSignature() {
  capturedSig = {
    finger_count: 2,
    kind: "zone_hold_tap",
    hold_zone: selectedHoldZone,
    tap_zone: selectedTapZone,
    dx: 0, dy: 0, path_len: 0, spread_delta: 0, rotation_deg: 0, duration_ms: 0, clicked: false,
    centroid_path: [], spread_series: [],
  };
  modalSave.disabled = false;
}

async function setGestureMode(mode) {
  gestureMode = mode;
  document.getElementById("mode-record").classList.toggle("active", mode === "record");
  document.getElementById("mode-zone").classList.toggle("active", mode === "zone");
  document.getElementById("rec-box").classList.toggle("hidden", mode !== "record");
  document.getElementById("zone-box").classList.toggle("hidden", mode !== "zone");

  if (mode === "zone") {
    wrapRepeat.classList.remove("hidden");
    wrapRepeatSpeed.classList.toggle("hidden", !inpRepeat.checked);
    if (state.recording) await api("/api/record/cancel", { method: "POST" });
    renderZoneGrids();
    syncZoneSignature();
  } else {
    wrapRepeat.classList.add("hidden");
    wrapRepeatSpeed.classList.add("hidden");
    if (!editingId && !capturedSig) {
      recWaiting.classList.remove("hidden");
      recCaptured.classList.add("hidden");
      modalSave.disabled = true;
      await api("/api/record/start", { method: "POST" });
    } else if (capturedSig && capturedSig.kind === "zone_hold_tap") {
      capturedSig = null;
      recWaiting.classList.remove("hidden");
      recCaptured.classList.add("hidden");
      modalSave.disabled = true;
      await api("/api/record/start", { method: "POST" });
    }
  }
}

document.getElementById("mode-record").addEventListener("click", () => setGestureMode("record"));
document.getElementById("mode-zone").addEventListener("click", () => setGestureMode("zone"));

window.openRecorderModal = async () => {
  editingId = null;
  capturedSig = null;
  modalTitle.textContent = "Gravar novo gesto";
  inpName.value = "";
  inpThreshold.value = 68;
  lblThreshold.textContent = "68%";
  inpTol.checked = false;
  inpClick.checked = false;
  inpRepeat.checked = false;
  inpInterval.value = 95;
  lblInterval.textContent = "95 ms";
  selHaptic.value = "medium";
  setActionType("quick");
  selQuick.value = "task_view";
  inpHotkey.value = "";
  inpCommand.value = "";
  inpUrl.value = "";
  recWaiting.classList.remove("hidden");
  recCaptured.classList.add("hidden");
  modalSave.disabled = true;
  modalBackdrop.classList.remove("hidden");
  await setGestureMode("record");
};

window.editGesture = async (id) => {
  const g = state.gestures.find((x) => x.id === id);
  if (!g) return;
  editingId = g.id;
  modalTitle.textContent = "Editar gesto";
  inpName.value = g.name || "";
  inpThreshold.value = g.threshold || 68;
  lblThreshold.textContent = `${inpThreshold.value}%`;
  inpTol.checked = !!g.allow_finger_tolerance;
  inpClick.checked = !!g.require_click;
  inpRepeat.checked = !!g.repeat_on_hold;
  inpInterval.value = g.repeat_interval_ms || 95;
  lblInterval.textContent = `${inpInterval.value} ms`;
  selHaptic.value = g.haptic || "medium";

  const act = g.action || { type: "quick", value: "task_view" };
  setActionType(act.type || "quick");
  if (act.type === "quick") selQuick.value = act.value || "task_view";
  if (act.type === "hotkey") inpHotkey.value = act.value || "";
  if (act.type === "command") inpCommand.value = act.value || "";
  if (act.type === "url") inpUrl.value = act.value || "";

  if (g.signature && g.signature.kind === "zone_hold_tap") {
    selectedHoldZone = (g.signature.hold_zone || "1D").toUpperCase();
    selectedTapZone = (g.signature.tap_zone || "1A").toUpperCase();
    await setGestureMode("zone");
  } else {
    await setGestureMode("record");
    showCapturedSignature(g.signature || {});
  }
  modalBackdrop.classList.remove("hidden");
};

async function closeModal() {
  capturingHotkey = false;
  btnKeyRec.textContent = "Gravar teclas";
  modalBackdrop.classList.add("hidden");
  if (state.recording) {
    await api("/api/record/cancel", { method: "POST" });
  }
}

document.getElementById("btn-record-open").addEventListener("click", openRecorderModal);
document.getElementById("modal-close").addEventListener("click", closeModal);
document.getElementById("modal-cancel").addEventListener("click", closeModal);
document.getElementById("btn-rerecord").addEventListener("click", async () => {
  capturedSig = null;
  recWaiting.classList.remove("hidden");
  recCaptured.classList.add("hidden");
  modalSave.disabled = true;
  await api("/api/record/start", { method: "POST" });
});

inpThreshold.addEventListener("input", () => {
  lblThreshold.textContent = `${inpThreshold.value}%`;
});

inpRepeat.addEventListener("change", () => {
  wrapRepeatSpeed.classList.toggle("hidden", !inpRepeat.checked);
});

inpInterval.addEventListener("input", () => {
  lblInterval.textContent = `${inpInterval.value} ms`;
});

btnHapticTest.addEventListener("click", async () => {
  const res = await api("/api/haptics/test", {
    method: "POST",
    body: JSON.stringify({ level: selHaptic.value }),
  });
  showToast(res.ok ? `Pulso háptico enviado (${selHaptic.value})!` : `Háptico: ${res.message}`);
});

document.querySelectorAll(".atype-btn").forEach((b) => {
  b.addEventListener("click", () => setActionType(b.dataset.atype));
});

btnKeyRec.addEventListener("click", () => {
  capturingHotkey = !capturingHotkey;
  btnKeyRec.textContent = capturingHotkey ? "Pressione as teclas…" : "Gravar teclas";
  if (capturingHotkey) inpHotkey.focus();
});

window.addEventListener("keydown", (e) => {
  if (!capturingHotkey) return;
  e.preventDefault();
  e.stopPropagation();
  const keys = [];
  if (e.ctrlKey) keys.push("ctrl");
  if (e.altKey) keys.push("alt");
  if (e.shiftKey) keys.push("shift");
  if (e.metaKey) keys.push("win");

  const mapKey = {
    ArrowUp: "up", ArrowDown: "down", ArrowLeft: "left", ArrowRight: "right",
    Escape: "esc", " ": "space", "+": "plus", "-": "minus", "=": "plus",
    Control: null, Shift: null, Alt: null, Meta: null,
  };
  let k = mapKey[e.key] !== undefined ? mapKey[e.key] : e.key.toLowerCase();
  if (k) {
    keys.push(k);
    inpHotkey.value = keys.join("+");
    capturingHotkey = false;
    btnKeyRec.textContent = "Gravar teclas";
  }
});

btnKeyTest.addEventListener("click", async () => {
  const keys = inpHotkey.value.trim();
  if (!keys) return showToast("Digite ou grave um atalho primeiro.");
  const res = await api("/api/hotkey/test", { method: "POST", body: JSON.stringify({ keys }) });
  showToast(res.message);
});

modalSave.addEventListener("click", async () => {
  if (!capturedSig) return;
  let actionValue = "";
  if (activeActionType === "quick") actionValue = selQuick.value;
  if (activeActionType === "hotkey") actionValue = inpHotkey.value.trim().toLowerCase();
  if (activeActionType === "command") actionValue = inpCommand.value.trim();
  if (activeActionType === "url") actionValue = inpUrl.value.trim();

  if (!actionValue) return showToast("Configure uma ação para o gesto.");

  const payload = {
    id: editingId,
    name: inpName.value.trim() || "Novo gesto",
    enabled: true,
    threshold: Number(inpThreshold.value),
    allow_finger_tolerance: inpTol.checked,
    require_click: inpClick.checked,
    repeat_on_hold: gestureMode === "zone" && inpRepeat.checked,
    repeat_delay_ms: 250,
    repeat_interval_ms: Number(inpInterval.value),
    haptic: selHaptic.value,
    action: { type: activeActionType, value: actionValue },
    signature: capturedSig,
  };

  await api("/api/gestures", { method: "POST", body: JSON.stringify(payload) });
  await closeModal();
  showToast(editingId ? "Gesto atualizado!" : "Gesto salvo e ativado!");
});

// Pause toggle
btnPause.addEventListener("click", async () => {
  await api("/api/pause", { method: "POST", body: JSON.stringify({}) });
});

// Startup toggle
chkStartup.addEventListener("change", async () => {
  const res = await api("/api/settings/startup", {
    method: "POST",
    body: JSON.stringify({ enabled: chkStartup.checked }),
  });
  showToast(res.startup_enabled ? "Início automático ativado!" : "Início automático desativado.");
});

// Tabs
document.querySelectorAll(".tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((t) => t.classList.remove("active"));
    document.querySelectorAll(".tab-pane").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById(`tab-${btn.dataset.tab}`).classList.add("active");
  });
});

// ---------------------------------------------------------------------------
// SSE Stream
// ---------------------------------------------------------------------------
function connectEvents() {
  const es = new EventSource("/api/events");
  es.addEventListener("hello", (ev) => applyState(JSON.parse(ev.data)));
  es.addEventListener("state", (ev) => applyState(JSON.parse(ev.data)));
  es.addEventListener("recording", (ev) => {
    const d = JSON.parse(ev.data);
    state.recording = !!d.recording;
    renderHeader();
  });
  es.addEventListener("frame", (ev) => {
    const f = JSON.parse(ev.data);
    if (!state.listener.connected) {
      state.listener.connected = true;
      renderHeader();
    }
    state.listener.report_count++;
    mCount.textContent = String(state.listener.report_count);
    drawFrame(f);
  });
  es.addEventListener("recorded", (ev) => {
    const d = JSON.parse(ev.data);
    state.recording = false;
    renderHeader();
    showCapturedSignature(d.signature, d.kind_label);
    showToast(`Capturado: ${d.signature.finger_count} dedos (${d.kind_label})`);
  });
  es.addEventListener("gesture", (ev) => {
    const g = JSON.parse(ev.data);
    state.recentLog.unshift(g);
    if (state.recentLog.length > 40) state.recentLog.pop();
    renderLog();

    const actText = g.action_result ? ` → <strong>${escapeHtml(g.action_result.label)}</strong>` : "";
    lastGestureBody.innerHTML = g.triggered
      ? `✅ <strong>${escapeHtml(g.best_name)}</strong> (${g.best_score}%)${actText}`
      : `${g.finger_count} dedos · ${escapeHtml(g.kind_label || g.kind)} ${g.best_name ? `(mais próximo: ${escapeHtml(g.best_name)} — ${g.best_score}%)` : "(sem gesto compatível)"}`;
  });
  es.onerror = () => {
    statusPill.className = "pill pill-err";
    statusText.textContent = "Reconectando ao servidor…";
  };
}

// Initial draw + connect
drawFrame({ contacts: [], button: 0, mech_force: 0, source: "—" });
connectEvents();

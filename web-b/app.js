const state = {
  token: localStorage.getItem("eai_b_token"),
  displayName: localStorage.getItem("eai_b_name") || "",
  tab: "queue",
  selectedSessionId: null,
  pollTimer: null,
};

const els = {
  loginView: document.getElementById("login-view"),
  appView: document.getElementById("app-view"),
  loginForm: document.getElementById("login-form"),
  loginError: document.getElementById("login-error"),
  whoami: document.getElementById("whoami"),
  banner: document.getElementById("banner"),
  tabs: document.querySelectorAll(".tab"),
  tabQueue: document.getElementById("tab-queue"),
  tabSessions: document.getElementById("tab-sessions"),
  tabOps: document.getElementById("tab-ops"),
  queueBody: document.getElementById("queue-body"),
  queueFilter: document.getElementById("queue-filter"),
  queueRefresh: document.getElementById("queue-refresh"),
  sessionsRefresh: document.getElementById("sessions-refresh"),
  sessionForm: document.getElementById("session-form"),
  sessionFormError: document.getElementById("session-form-error"),
  sessionCards: document.getElementById("session-cards"),
  attendanceTitle: document.getElementById("attendance-title"),
  attendanceSubtitle: document.getElementById("attendance-subtitle"),
  attendanceBody: document.getElementById("attendance-body"),
  summaryCards: document.getElementById("summary-cards"),
  workerStatus: document.getElementById("worker-status"),
  failedBody: document.getElementById("failed-body"),
  outboxBody: document.getElementById("outbox-body"),
  pauseBtn: document.getElementById("pause-btn"),
  resumeBtn: document.getElementById("resume-btn"),
  opsRefresh: document.getElementById("ops-refresh"),
  detail: document.getElementById("detail"),
  detailBody: document.getElementById("detail-body"),
  logoutBtn: document.getElementById("logout-btn"),
};

const STATUS_LABEL = {
  REGISTERED: "Terdaftar",
  REJECTED: "Ditolak",
  ATTENDED: "Hadir",
};

function esc(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function fmtDate(value) {
  if (!value) return "-";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return esc(value);
  return date.toLocaleString("id-ID", { dateStyle: "medium", timeStyle: "short" });
}

function extractMessage(payload, status) {
  const detail = payload && payload.detail;
  if (typeof detail === "string") return detail;
  if (detail && typeof detail.message === "string") return detail.message;
  return `Permintaan gagal (HTTP ${status})`;
}

async function api(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (state.token) headers.Authorization = `Bearer ${state.token}`;
  if (options.body && !headers["Content-Type"]) headers["Content-Type"] = "application/json";
  const response = await fetch(path, { ...options, headers });
  let payload = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }
  if (!response.ok) {
    const error = new Error(extractMessage(payload, response.status));
    error.status = response.status;
    throw error;
  }
  return payload;
}

function showBanner(message, variant = "info") {
  els.banner.textContent = message;
  els.banner.className = "banner";
  if (variant === "error") els.banner.classList.add("error-banner");
  if (variant === "ok") els.banner.classList.add("ok-banner");
}
function hideBanner() {
  els.banner.className = "banner hidden";
}

function badge(status) {
  return `<span class="status ${esc(status)}">${esc(STATUS_LABEL[status] || status)}</span>`;
}

function showLogin() {
  els.loginView.classList.remove("hidden");
  els.appView.classList.add("hidden");
  if (state.pollTimer) {
    clearInterval(state.pollTimer);
    state.pollTimer = null;
  }
}

function showApp() {
  els.loginView.classList.add("hidden");
  els.appView.classList.remove("hidden");
  els.whoami.textContent = state.displayName || "Operator";
  switchTab(state.tab);
  if (!state.pollTimer) {
    let tick = 0;
    state.pollTimer = setInterval(() => {
      tick += 1;
      if (state.tab === "queue") loadQueue(true);
      if (state.tab === "sessions") {
        loadSessions(true);
        if (state.selectedSessionId) loadAttendance(state.selectedSessionId, true);
      }
      if (state.tab === "ops") {
        loadSummary(true);
        loadWorkerStatus(true);
        if (tick % 2 === 0) {
          loadFailed(true);
          loadOutbox(true);
        }
      }
    }, 4000);
  }
}

function logout() {
  state.token = null;
  state.displayName = "";
  localStorage.removeItem("eai_b_token");
  localStorage.removeItem("eai_b_name");
  closeDetail();
  hideBanner();
  showLogin();
}

function switchTab(tab) {
  state.tab = tab;
  els.tabs.forEach((button) => button.classList.toggle("active", button.dataset.tab === tab));
  els.tabQueue.classList.toggle("hidden", tab !== "queue");
  els.tabSessions.classList.toggle("hidden", tab !== "sessions");
  els.tabOps.classList.toggle("hidden", tab !== "ops");
  if (tab === "queue") loadQueue();
  if (tab === "sessions") loadSessions();
  if (tab === "ops") {
    loadSummary();
    loadWorkerStatus();
    loadFailed();
    loadOutbox();
  }
}

/* ---------------- Antrean ---------------- */

async function loadQueue(silent = false) {
  const status = els.queueFilter.value;
  try {
    const data = await api(`/api/queue${status ? `?status=${encodeURIComponent(status)}` : ""}`);
    renderQueue(data.items || []);
    if (!silent) hideBanner();
  } catch (error) {
    if (error.status === 401) return logout();
    els.queueBody.innerHTML = `<tr><td colspan="6" class="muted">${esc(error.message)}</td></tr>`;
    showBanner(`Gagal memuat antrean: ${error.message}`, "error");
  }
}

function renderQueue(items) {
  if (!items.length) {
    els.queueBody.innerHTML = `<tr><td colspan="6" class="muted">Antrean kosong.</td></tr>`;
    return;
  }
  els.queueBody.innerHTML = items
    .map((item) => {
      const actions = [`<button class="ghost small-btn detail-btn" data-id="${esc(item.id)}">Detail</button>`];
      if (item.status === "REGISTERED") {
        actions.push(
          `<button class="success small-btn attend-btn" data-id="${esc(item.id)}">Hadir</button>`,
          `<button class="danger small-btn reject-btn" data-id="${esc(item.id)}">Tolak</button>`
        );
      }
      return `
        <tr>
          <td>${esc(item.participant_name)}<br /><span class="small muted">${esc(item.participant_email)}</span></td>
          <td>${esc(item.session_title || item.session_id)}<br /><span class="small muted">${fmtDate(item.session_starts_at)}</span></td>
          <td>${item.seats}</td>
          <td>${badge(item.status)}${item.reason ? `<br /><span class="small muted">${esc(item.reason)}</span>` : ""}</td>
          <td>${fmtDate(item.updated_at)}</td>
          <td><div class="action-group">${actions.join("")}</div></td>
        </tr>`;
    })
    .join("");
}

async function doAttend(id) {
  try {
    await api(`/api/registrations/${encodeURIComponent(id)}/attend`, { method: "POST" });
    showBanner("Peserta ditandai hadir. Event status dikirim ke A melalui Kafka.", "ok");
    await loadQueue(true);
    if (state.selectedSessionId) loadAttendance(state.selectedSessionId, true);
    loadSummary(true);
  } catch (error) {
    showBanner(`Gagal menandai hadir: ${error.message}`, "error");
  }
}

async function doReject(id) {
  const reason = window.prompt("Alasan penolakan:", "data peserta tidak valid");
  if (reason === null) return;
  try {
    await api(`/api/registrations/${encodeURIComponent(id)}/reject`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    });
    showBanner("Registrasi ditolak. Event status dikirim ke A.", "ok");
    await loadQueue(true);
    loadSummary(true);
  } catch (error) {
    showBanner(`Gagal menolak: ${error.message}`, "error");
  }
}

/* ---------------- Sesi & daftar hadir ---------------- */

async function loadSessions(silent = false) {
  try {
    const data = await api("/api/sessions");
    renderSessionCards(data.items || []);
    if (!silent) hideBanner();
  } catch (error) {
    if (error.status === 401) return logout();
    els.sessionCards.innerHTML = `<p class="muted">${esc(error.message)}</p>`;
  }
}

function renderSessionCards(items) {
  if (!items.length) {
    els.sessionCards.innerHTML = `<p class="muted">Belum ada sesi.</p>`;
    return;
  }
  els.sessionCards.innerHTML = items
    .map((session) => {
      const capacity = Number(session.capacity) || 0;
      const used = Number(session.used_seats) || 0;
      const percent = capacity > 0 ? Math.min(100, Math.round((used / capacity) * 100)) : 100;
      const barClass = session.remaining_seats <= 0 ? "full" : percent >= 80 ? "warn" : "";
      return `
        <article class="session-card">
          <h3>${esc(session.title)}</h3>
          <div class="session-meta">
            <span>${esc(session.speaker)} · ${esc(session.room)}</span>
            <span>${fmtDate(session.starts_at)}</span>
            <span>${used}/${capacity} kursi · hadir ${session.attended_seats} · sisa ${session.remaining_seats}</span>
          </div>
          <div class="bar ${barClass}"><span style="width:${percent}%"></span></div>
          <div class="session-foot">
            <span class="small muted">${session.status === "OPEN" ? "Dibuka" : "Ditutup"}</span>
            <button class="ghost attendance-btn" data-session="${esc(session.id)}">Daftar hadir</button>
          </div>
        </article>`;
    })
    .join("");
}

async function loadAttendance(sessionId, silent = false) {
  try {
    const data = await api(`/api/sessions/${encodeURIComponent(sessionId)}/attendance`);
    state.selectedSessionId = sessionId;
    els.attendanceTitle.textContent = `Daftar Hadir · ${data.session.title}`;
    els.attendanceSubtitle.textContent =
      `${data.session.used_seats}/${data.session.capacity} kursi terpakai · ` +
      `${data.session.attended_count} peserta hadir (${data.session.attended_seats} kursi)`;
    renderAttendance(data.items || []);
    if (!silent) hideBanner();
  } catch (error) {
    if (error.status === 401) return logout();
    if (!silent) els.attendanceBody.innerHTML = `<tr><td colspan="6" class="muted">${esc(error.message)}</td></tr>`;
  }
}

function renderAttendance(items) {
  if (!items.length) {
    els.attendanceBody.innerHTML = `<tr><td colspan="6" class="muted">Belum ada peserta pada sesi ini.</td></tr>`;
    return;
  }
  els.attendanceBody.innerHTML = items
    .map((item) => `
      <tr>
        <td>${esc(item.participant_name)}</td>
        <td>${esc(item.participant_email)}</td>
        <td>${item.seats}</td>
        <td>${badge(item.status)}${item.reason ? `<br /><span class="small muted">${esc(item.reason)}</span>` : ""}</td>
        <td>${fmtDate(item.attended_at)}</td>
        <td>${
          item.status === "REGISTERED"
            ? `<button class="success small-btn attend-btn" data-id="${esc(item.id)}">Hadir</button>`
            : "-"
        }</td>
      </tr>`)
    .join("");
}

/* ---------------- Ringkasan & operasional ---------------- */

async function loadSummary(silent = false) {
  try {
    const data = await api("/api/summary");
    const cards = [
      { label: "Total registrasi", value: data.registrations.total },
      { label: "Terdaftar", value: data.registrations.registered },
      { label: "Hadir", value: data.registrations.attended },
      { label: "Ditolak", value: data.registrations.rejected },
      { label: "Sesi", value: data.sessions.total, sub: `${data.sessions.open} dibuka` },
      { label: "Kursi terpakai", value: data.seats.used, sub: `dari ${data.seats.capacity}` },
    ];
    els.summaryCards.innerHTML = cards
      .map(
        (card) => `
        <div class="stat">
          <span class="label">${esc(card.label)}</span>
          <span class="value">${esc(card.value)}</span>
          ${card.sub ? `<span class="sub">${esc(card.sub)}</span>` : ""}
        </div>`
      )
      .join("");
    if (!silent) hideBanner();
  } catch (error) {
    if (error.status === 401) return logout();
    els.summaryCards.innerHTML = `<p class="muted">${esc(error.message)}</p>`;
  }
}

async function loadWorkerStatus(silent = false) {
  try {
    const data = await api("/api/worker/status");
    els.workerStatus.innerHTML = `
      <div class="worker-line">
        <span>Status: <strong>${data.paused ? "PAUSE (antrean ditahan)" : "AKTIF"}</strong></span>
        <span>Outbox pending: <strong>${data.pending_events}</strong></span>
        <span>Event gagal: <strong>${data.failed_events}</strong></span>
        <span>Command gagal: <strong>${data.failed_commands}</strong></span>
        <span>Command diproses: <strong>${data.processed_commands}</strong></span>
        <span>Terakhir proses: <strong>${fmtDate(data.last_processed_at)}</strong></span>
      </div>`;
    if (!silent) hideBanner();
  } catch (error) {
    if (error.status === 401) return logout();
    els.workerStatus.textContent = error.message;
  }
}

async function loadFailed(silent = false) {
  try {
    const data = await api("/api/failed");
    const items = data.items || [];
    if (!items.length) {
      els.failedBody.innerHTML = `<tr><td colspan="5" class="muted">Tidak ada pesan gagal.</td></tr>`;
      return;
    }
    els.failedBody.innerHTML = items
      .map(
        (item) => `
        <tr>
          <td>${fmtDate(item.created_at)}</td>
          <td><code>${esc(item.message_id || "-")}</code></td>
          <td>${esc(item.reason)}</td>
          <td>${item.attempts}</td>
          <td>${
            item.replayed_at
              ? `<span class="small muted">replayed ${fmtDate(item.replayed_at)}</span>`
              : `<button class="ghost small-btn replay-btn" data-id="${esc(item.id)}">Replay</button>`
          }</td>
        </tr>`
      )
      .join("");
    if (!silent) hideBanner();
  } catch (error) {
    if (error.status === 401) return logout();
    els.failedBody.innerHTML = `<tr><td colspan="5" class="muted">${esc(error.message)}</td></tr>`;
  }
}

async function loadOutbox(silent = false) {
  try {
    const data = await api("/api/outbox");
    const items = data.items || [];
    if (!items.length) {
      els.outboxBody.innerHTML = `<tr><td colspan="6" class="muted">Tidak ada outbox gagal.</td></tr>`;
      return;
    }
    els.outboxBody.innerHTML = items
      .map(
        (item) => `
        <tr>
          <td>${fmtDate(item.created_at)}</td>
          <td><code>${esc(item.event_id)}</code></td>
          <td>${esc(item.aggregate_id)} · v${item.aggregate_version}</td>
          <td>${item.attempts}</td>
          <td class="small muted">${esc(item.last_error || "-")}</td>
          <td><button class="ghost small-btn outbox-retry-btn" data-id="${esc(item.event_id)}">Retry</button></td>
        </tr>`
      )
      .join("");
    if (!silent) hideBanner();
  } catch (error) {
    if (error.status === 401) return logout();
    els.outboxBody.innerHTML = `<tr><td colspan="6" class="muted">${esc(error.message)}</td></tr>`;
  }
}

async function replayFailed(id) {
  try {
    await api(`/api/failed/${encodeURIComponent(id)}/replay`, { method: "POST" });
    showBanner("Pesan gagal diterbitkan ulang ke RabbitMQ.", "ok");
    loadFailed(true);
    loadWorkerStatus(true);
  } catch (error) {
    showBanner(`Replay gagal: ${error.message}`, "error");
  }
}

async function retryOutbox(eventId) {
  try {
    await api(`/api/outbox/${encodeURIComponent(eventId)}/retry`, { method: "POST" });
    showBanner("Event dikembalikan ke PENDING; dispatcher akan mengirim ulang.", "ok");
    loadOutbox(true);
    loadWorkerStatus(true);
  } catch (error) {
    showBanner(`Retry event gagal: ${error.message}`, "error");
  }
}

/* ---------------- Detail ---------------- */

async function openDetail(id) {
  els.detailBody.innerHTML = `<p class="muted">Memuat detail…</p>`;
  els.detail.classList.remove("hidden");
  try {
    const data = await api(`/api/registrations/${encodeURIComponent(id)}`);
    const reg = data.registration;
    const events = data.events || [];
    const eventsHtml = events.length
      ? `<ul class="event-list">${events
          .map((item) => {
            const payloadData = (item.payload && item.payload.data) || {};
            return `<li>
              <span>${badge(payloadData.status || "-")} <span class="small muted">v${item.aggregate_version} · ${esc(item.status)}</span></span>
              <span>${esc(payloadData.reason || "perubahan status")} · oleh ${esc(payloadData.changed_by || "-")}</span>
              <span class="meta">${fmtDate(item.created_at)} · event ${esc(item.event_id.slice(0, 8))}…</span>
            </li>`;
          })
          .join("")}</ul>`
      : `<p class="muted small">Belum ada event.</p>`;
    els.detailBody.innerHTML = `
      <dl class="kv">
        <dt>Registrasi</dt><dd><code>${esc(reg.id)}</code></dd>
        <dt>Transaksi</dt><dd><code>${esc(reg.transaction_id)}</code></dd>
        <dt>Correlation</dt><dd><code>${esc(reg.correlation_id)}</code></dd>
        <dt>Sesi</dt><dd>${esc(reg.session_title || reg.session_id)}</dd>
        <dt>Peserta</dt><dd>${esc(reg.participant_name)} (${esc(reg.participant_email)})</dd>
        <dt>Kursi</dt><dd>${reg.seats}</dd>
        <dt>Status</dt><dd>${badge(reg.status)}</dd>
        <dt>Alasan</dt><dd>${esc(reg.reason || "-")}</dd>
        <dt>Versi agregat</dt><dd>${reg.aggregate_version}</dd>
        <dt>Hadir pada</dt><dd>${fmtDate(reg.attended_at)}</dd>
        <dt>Dibuat</dt><dd>${fmtDate(reg.created_at)}</dd>
        <dt>Diperbarui</dt><dd>${fmtDate(reg.updated_at)}</dd>
      </dl>
      <h3 style="margin:0 0 0.6rem;">Riwayat Event</h3>
      ${eventsHtml}`;
  } catch (error) {
    if (error.status === 401) return logout();
    els.detailBody.innerHTML = `<p class="error">${esc(error.message)}</p>`;
  }
}

function closeDetail() {
  els.detail.classList.add("hidden");
}

/* ---------------- Events ---------------- */

els.loginForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  els.loginError.classList.add("hidden");
  const username = document.getElementById("login-username").value.trim();
  const password = document.getElementById("login-password").value;
  try {
    const data = await api("/api/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    });
    state.token = data.access_token;
    state.displayName = data.display_name;
    localStorage.setItem("eai_b_token", state.token);
    localStorage.setItem("eai_b_name", state.displayName);
    hideBanner();
    showApp();
  } catch (error) {
    els.loginError.textContent = error.message;
    els.loginError.classList.remove("hidden");
  }
});

els.logoutBtn.addEventListener("click", logout);

els.tabs.forEach((button) =>
  button.addEventListener("click", () => switchTab(button.dataset.tab))
);

els.queueFilter.addEventListener("change", () => loadQueue());
els.queueRefresh.addEventListener("click", () => loadQueue());
els.sessionsRefresh.addEventListener("click", () => loadSessions());

function showSessionFormError(message) {
  els.sessionFormError.textContent = message;
  els.sessionFormError.classList.remove("hidden");
}

els.sessionForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  els.sessionFormError.classList.add("hidden");
  const title = document.getElementById("session-title").value.trim();
  const speaker = document.getElementById("session-speaker").value.trim();
  const room = document.getElementById("session-room").value.trim();
  const startsRaw = document.getElementById("session-starts").value;
  const endsRaw = document.getElementById("session-ends").value;
  const capacity = Number(document.getElementById("session-capacity").value);
  const startsAt = new Date(startsRaw);
  const endsAt = new Date(endsRaw);
  if (!startsRaw || !endsRaw || Number.isNaN(startsAt.getTime()) || Number.isNaN(endsAt.getTime())) {
    return showSessionFormError("Isi waktu mulai dan selesai dengan benar.");
  }
  if (endsAt <= startsAt) {
    return showSessionFormError("Waktu selesai harus setelah waktu mulai.");
  }
  try {
    const created = await api("/api/sessions", {
      method: "POST",
      body: JSON.stringify({
        title,
        speaker,
        room,
        starts_at: startsAt.toISOString(),
        ends_at: endsAt.toISOString(),
        capacity,
      }),
    });
    showBanner(`Workshop "${created.title}" ditambahkan (${created.id}).`, "ok");
    els.sessionForm.reset();
    document.getElementById("session-capacity").value = "20";
    loadSessions(true);
  } catch (error) {
    if (error.status === 401) return logout();
    showSessionFormError(error.message);
  }
});

els.opsRefresh.addEventListener("click", () => {
  loadSummary();
  loadWorkerStatus();
  loadFailed();
  loadOutbox();
});

els.pauseBtn.addEventListener("click", async () => {
  try {
    await api("/api/worker/pause", { method: "POST" });
    showBanner("Worker dijeda. Command baru menunggu di RabbitMQ; API tetap aktif.", "info");
    loadWorkerStatus(true);
  } catch (error) {
    showBanner(error.message, "error");
  }
});

els.resumeBtn.addEventListener("click", async () => {
  try {
    await api("/api/worker/resume", { method: "POST" });
    showBanner("Worker aktif kembali; antrean diproses.", "ok");
    loadWorkerStatus(true);
  } catch (error) {
    showBanner(error.message, "error");
  }
});

els.queueBody.addEventListener("click", (event) => {
  const detailBtn = event.target.closest(".detail-btn");
  if (detailBtn) return openDetail(detailBtn.dataset.id);
  const attendBtn = event.target.closest(".attend-btn");
  if (attendBtn) return doAttend(attendBtn.dataset.id);
  const rejectBtn = event.target.closest(".reject-btn");
  if (rejectBtn) return doReject(rejectBtn.dataset.id);
});

els.attendanceBody.addEventListener("click", (event) => {
  const attendBtn = event.target.closest(".attend-btn");
  if (attendBtn) doAttend(attendBtn.dataset.id);
});

els.sessionCards.addEventListener("click", (event) => {
  const button = event.target.closest(".attendance-btn");
  if (button) loadAttendance(button.dataset.session);
});

els.failedBody.addEventListener("click", (event) => {
  const button = event.target.closest(".replay-btn");
  if (button) replayFailed(button.dataset.id);
});

els.outboxBody.addEventListener("click", (event) => {
  const button = event.target.closest(".outbox-retry-btn");
  if (button) retryOutbox(button.dataset.id);
});

document.addEventListener("click", (event) => {
  if (event.target.closest("[data-close='detail']")) closeDetail();
  if (event.target === els.detail) closeDetail();
});

if (state.token) {
  showApp();
} else {
  showLogin();
}

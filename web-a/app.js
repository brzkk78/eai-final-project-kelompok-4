const state = {
  token: localStorage.getItem("eai_a_token"),
  displayName: localStorage.getItem("eai_a_name") || "",
  sessions: [],
  pollTimer: null,
  openDetailId: null,
};

const els = {
  loginView: document.getElementById("login-view"),
  appView: document.getElementById("app-view"),
  loginForm: document.getElementById("login-form"),
  loginError: document.getElementById("login-error"),
  whoami: document.getElementById("whoami"),
  banner: document.getElementById("banner"),
  sessions: document.getElementById("sessions"),
  registrations: document.getElementById("registrations-body"),
  modal: document.getElementById("modal"),
  modalTitle: document.getElementById("modal-title"),
  modalBody: document.getElementById("modal-body"),
  detail: document.getElementById("detail"),
  detailBody: document.getElementById("detail-body"),
  refreshBtn: document.getElementById("refresh-btn"),
  logoutBtn: document.getElementById("logout-btn"),
};

const STATUS_LABEL = {
  PENDING: "Menunggu diproses",
  REGISTERED: "Terdaftar",
  REJECTED: "Ditolak",
  ATTENDED: "Hadir",
  FAILED: "Gagal dikirim",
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
  if (detail && typeof detail.message === "string") {
    const grpc = detail.grpc_code ? ` [${detail.grpc_code}]` : "";
    return detail.message + grpc;
  }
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
    error.code = payload && payload.detail && payload.detail.code;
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
  els.whoami.textContent = state.displayName || "Peserta";
  loadSessions();
  loadRegistrations();
  if (!state.pollTimer) {
    let tick = 0;
    state.pollTimer = setInterval(() => {
      tick += 1;
      loadRegistrations(true);
      if (state.openDetailId) loadDetail(state.openDetailId, true);
      if (tick % 5 === 0) loadSessions(true);
    }, 3000);
  }
}

function logout() {
  state.token = null;
  state.displayName = "";
  state.openDetailId = null;
  localStorage.removeItem("eai_a_token");
  localStorage.removeItem("eai_a_name");
  closeModal();
  closeDetail();
  hideBanner();
  showLogin();
}

function badge(status) {
  return `<span class="status ${esc(status)}">${esc(STATUS_LABEL[status] || status)}</span>`;
}

async function loadSessions(silent = false) {
  try {
    const data = await api("/api/sessions");
    state.sessions = data.items || [];
    renderSessions();
    if (!silent) hideBanner();
  } catch (error) {
    if (error.status === 401) return logout();
    state.sessions = [];
    renderSessions(error.message);
    showBanner(`Katalog tidak tersedia: ${error.message}`, "error");
  }
}

function renderSessions(errorText) {
  if (!state.sessions.length) {
    els.sessions.innerHTML = errorText
      ? `<p class="muted">${esc(errorText)}</p>`
      : `<p class="muted">Belum ada sesi yang dibuka.</p>`;
    return;
  }
  els.sessions.innerHTML = state.sessions
    .map((session) => {
      const capacity = Number(session.capacity) || 0;
      const used = Number(session.used_seats) || 0;
      const remaining = Number(session.remaining_seats) || 0;
      const percent = capacity > 0 ? Math.min(100, Math.round((used / capacity) * 100)) : 100;
      const barClass = remaining <= 0 ? "full" : percent >= 80 ? "warn" : "";
      const disabled = remaining <= 0 || session.status !== "OPEN";
      return `
        <article class="session-card">
          <h3>${esc(session.title)}</h3>
          <div class="session-meta">
            <span>${esc(session.speaker)} · ${esc(session.room)}</span>
            <span>${fmtDate(session.starts_at)} – ${fmtDate(session.ends_at)}</span>
            <span>${used}/${capacity} kursi terpakai · sisa ${remaining}</span>
          </div>
          <div class="bar ${barClass}"><span style="width:${percent}%"></span></div>
          <div class="session-foot">
            <span class="small muted">${session.status === "OPEN" ? "Pendaftaran dibuka" : "Sesi ditutup"}</span>
            <button class="primary register-btn" data-session="${esc(session.id)}" ${disabled ? "disabled" : ""}>
              ${disabled ? "Kapasitas penuh" : "Daftar"}
            </button>
          </div>
        </article>`;
    })
    .join("");
}

async function loadRegistrations(silent = false) {
  try {
    const data = await api("/api/registrations");
    renderRegistrations(data.items || []);
    if (!silent) hideBanner();
  } catch (error) {
    if (error.status === 401) return logout();
    els.registrations.innerHTML = `<tr><td colspan="6" class="muted">${esc(error.message)}</td></tr>`;
    showBanner(`Gagal memuat pendaftaran: ${error.message}`, "error");
  }
}

function renderRegistrations(items) {
  if (!items.length) {
    els.registrations.innerHTML = `<tr><td colspan="6" class="muted">Belum ada pendaftaran.</td></tr>`;
    return;
  }
  els.registrations.innerHTML = items
    .map(
      (item) => `
      <tr>
        <td>${esc(item.session_title)}<br /><span class="small muted">${fmtDate(item.session_starts_at)}</span></td>
        <td>${esc(item.participant_name)}<br /><span class="small muted">${esc(item.participant_email)}</span></td>
        <td>${item.seats}</td>
        <td>${badge(item.status)}${item.reason ? `<br /><span class="small muted">${esc(item.reason)}</span>` : ""}</td>
        <td>${fmtDate(item.updated_at)}</td>
        <td><button class="ghost detail-btn" data-id="${esc(item.id)}">Detail</button></td>
      </tr>`
    )
    .join("");
}

function openRegisterModal(session) {
  els.modalTitle.textContent = `Daftar: ${session.title}`;
  els.modalBody.innerHTML = `
    <form id="register-form" class="form-grid">
      <div class="session-meta">
        <span>${esc(session.speaker)} · ${esc(session.room)}</span>
        <span>${fmtDate(session.starts_at)}</span>
        <span>Sisa ${session.remaining_seats} dari ${session.capacity} kursi</span>
      </div>
      <label>Nama peserta
        <input name="participant_name" required minlength="2" maxlength="120" value="" />
      </label>
      <label>Email
        <input name="participant_email" type="email" required value="" />
      </label>
      <label>Jumlah kursi
        <input name="seats" type="number" min="1" max="4" value="1" required />
      </label>
      <p id="register-error" class="error"></p>
      <div class="form-actions">
        <button type="button" class="ghost" data-close="modal">Batal</button>
        <button type="submit" class="primary">Kirim pendaftaran</button>
      </div>
    </form>`;
  els.modal.classList.remove("hidden");

  const form = document.getElementById("register-form");
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const formError = document.getElementById("register-error");
    formError.textContent = "";
    const payload = {
      session_id: session.id,
      participant_name: form.participant_name.value.trim(),
      participant_email: form.participant_email.value.trim(),
      seats: Number(form.seats.value),
    };
    if (!payload.participant_name || !payload.participant_email) {
      formError.textContent = "Nama dan email wajib diisi.";
      return;
    }
    const submitBtn = form.querySelector("button[type=submit]");
    submitBtn.disabled = true;
    submitBtn.textContent = "Mengirim…";
    try {
      const result = await api("/api/registrations", {
        method: "POST",
        body: JSON.stringify(payload),
        headers: { "X-Correlation-Id": crypto.randomUUID ? crypto.randomUUID() : String(Date.now()) },
      });
      closeModal();
      showBanner(
        `Command masuk antrean. Status: ${STATUS_LABEL.PENDING} (transaksi ${result.transaction_id.slice(0, 8)}…). ` +
          "Pendaftaran belum diterima sampai pengelola B memprosesnya.",
        "info"
      );
      await loadRegistrations(true);
    } catch (error) {
      formError.textContent = error.message;
    } finally {
      submitBtn.disabled = false;
      submitBtn.textContent = "Kirim pendaftaran";
    }
  });
}

async function loadDetail(id, silent = false) {
  if (!silent) {
    els.detailBody.innerHTML = `<p class="muted">Memuat detail…</p>`;
    els.detail.classList.remove("hidden");
  }
  state.openDetailId = id;
  try {
    const data = await api(`/api/registrations/${encodeURIComponent(id)}`);
    renderDetail(data);
  } catch (error) {
    if (error.status === 401) return logout();
    if (!silent) els.detailBody.innerHTML = `<p class="error">${esc(error.message)}</p>`;
  }
}

function renderDetail(data) {
  const reg = data.registration;
  const timeline = data.timeline || [];
  const timelineHtml = timeline.length
    ? `<ul class="timeline">${timeline
        .map(
          (item) => `
          <li>
            <span>${badge(item.status)}</span>
            <span class="note">${esc(item.note || "-")}</span>
            <span class="time">${fmtDate(item.recorded_at)} · v${item.aggregate_version}</span>
          </li>`
        )
        .join("")}</ul>`
    : `<p class="muted small">Belum ada event status dari B.</p>`;

  els.detailBody.innerHTML = `
    <dl class="kv">
      <dt>Transaksi</dt><dd><code>${esc(reg.id)}</code></dd>
      <dt>Correlation</dt><dd><code>${esc(reg.correlation_id)}</code></dd>
      <dt>Sesi</dt><dd>${esc(reg.session_title)}</dd>
      <dt>Jadwal</dt><dd>${fmtDate(reg.session_starts_at)}</dd>
      <dt>Peserta</dt><dd>${esc(reg.participant_name)} (${esc(reg.participant_email)})</dd>
      <dt>Kursi</dt><dd>${reg.seats}</dd>
      <dt>Status</dt><dd>${badge(reg.status)} ${reg.reason ? `<span class="small muted">${esc(reg.reason)}</span>` : ""}</dd>
      <dt>Versi agregat</dt><dd>${reg.aggregate_version}</dd>
      <dt>Dibuat</dt><dd>${fmtDate(reg.created_at)}</dd>
    </dl>
    <h3 style="margin:0 0 0.6rem;">Timeline</h3>
    ${timelineHtml}`;
}

function closeModal() {
  els.modal.classList.add("hidden");
}

function closeDetail() {
  els.detail.classList.add("hidden");
  state.openDetailId = null;
}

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
    localStorage.setItem("eai_a_token", state.token);
    localStorage.setItem("eai_a_name", state.displayName);
    hideBanner();
    showApp();
  } catch (error) {
    els.loginError.textContent = error.message;
    els.loginError.classList.remove("hidden");
  }
});

els.logoutBtn.addEventListener("click", logout);
els.refreshBtn.addEventListener("click", () => {
  loadSessions();
  loadRegistrations();
});

els.sessions.addEventListener("click", (event) => {
  const button = event.target.closest(".register-btn");
  if (!button) return;
  const session = state.sessions.find((item) => item.id === button.dataset.session);
  if (session) openRegisterModal(session);
});

els.registrations.addEventListener("click", (event) => {
  const button = event.target.closest(".detail-btn");
  if (button) loadDetail(button.dataset.id);
});

document.addEventListener("click", (event) => {
  const closer = event.target.closest("[data-close]");
  if (closer) {
    if (closer.dataset.close === "detail") closeDetail();
    else closeModal();
  }
  if (event.target === els.modal) closeModal();
  if (event.target === els.detail) closeDetail();
});

if (state.token) {
  showApp();
} else {
  showLogin();
}

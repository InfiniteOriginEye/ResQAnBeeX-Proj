/**
 * S2 Human-in-the-Loop Review Queue client (zero build step, safe DOM rendering).
 * Pure helpers are exported for node smoke testing.
 */

export function computeSlaCountdown(deadlineIso, nowMs = Date.now()) {
  const targetMs = Date.parse(deadlineIso);
  if (Number.isNaN(targetMs)) return "—";
  const diffSec = Math.floor((targetMs - nowMs) / 1000);
  if (diffSec < 0) return "expired";
  if (diffSec === 0) return "0:00";
  const mins = Math.floor(diffSec / 60);
  const secs = diffSec % 60;
  return `${mins}:${String(secs).padStart(2, "0")}`;
}

export function formatAge(tsIso, nowMs = Date.now()) {
  const tsMs = Date.parse(tsIso);
  if (Number.isNaN(tsMs)) return "—";
  const diffSec = Math.max(0, Math.floor((nowMs - tsMs) / 1000));
  if (diffSec < 60) return `${diffSec}s ago`;
  const mins = Math.floor(diffSec / 60);
  if (mins < 60) return `${mins}m ago`;
  return `${Math.floor(mins / 60)}h ago`;
}

export function severityColor(severity) {
  const key = String(severity || "").toUpperCase();
  if (key === "CRITICAL") return "#dc2626";
  if (key === "HIGH") return "#ea580c";
  if (key === "MEDIUM") return "#d97706";
  return "#16a34a";
}

export function statusBadge(status) {
  const map = {
    pending: { label: "Pending", color: "#d97706" },
    approved: { label: "Approved", color: "#059669" },
    auto_approved: { label: "Auto-Approved", color: "#0284c7" },
    escalated: { label: "Escalated", color: "#7c3aed" },
    rejected: { label: "Rejected", color: "#dc2626" },
  };
  return map[String(status || "").toLowerCase()] || { label: String(status || "unknown"), color: "#64748b" };
}

export function filterReviews(items, filters = {}) {
  const st = String(filters.status || "").trim().toLowerCase();
  const city = String(filters.city || "").trim().toLowerCase();
  const sev = String(filters.severity || "").trim().toLowerCase();
  return (items || []).filter((item) => {
    if (st && String(item.status || "").toLowerCase() !== st) return false;
    if (city && !String(item.city || "").toLowerCase().includes(city)) return false;
    if (sev && String(item.severity || "").toLowerCase() !== sev) return false;
    return true;
  });
}

export function buildReviewRow(row, nowMs = Date.now()) {
  const badge = statusBadge(row.status);
  return {
    incidentId: String(row.incident_id || ""),
    title: String(row.incident_title || row.incident_type || row.incident_id || ""),
    city: String(row.city || "—"),
    severity: String(row.severity || "low").toUpperCase(),
    severityHex: severityColor(row.severity),
    triageSummary: `${row.triage_level || ""} (${row.triage_method || "rules"}) · ${row.priority_score ?? ""}`,
    statusLabel: badge.label,
    statusColor: badge.color,
    slaLabel: row.status === "pending" ? computeSlaCountdown(row.sla_deadline_at, nowMs) : "done",
    ageLabel: formatAge(row.triaged_at, nowMs),
    isPending: row.status === "pending",
  };
}

function makeEl(tag, text, cls) {
  const el = document.createElement(tag);
  if (cls) el.className = cls;
  if (text !== undefined && text !== null) el.textContent = String(text);
  return el;
}

async function initBrowserApp() {
  const nav = globalThis.ConsoleNav;
  const navCfg = nav ? nav.getConfig() : null;
  const fallbackCfg = globalThis.REVIEW_QUEUE_CONFIG || {
    s2BaseUrl: "http://localhost:18002",
    apiKey: "dev-key-change-me",
    role: "SEOC-MISSN",
    refreshMs: 5000,
    slaWarningThresholdSeconds: 30,
  };
  const cfg = {
    ...fallbackCfg,
    role: (navCfg && navCfg.role !== undefined ? navCfg.role : fallbackCfg.role),
    s2BaseUrl: (navCfg && navCfg.s2BaseUrl) || fallbackCfg.s2BaseUrl,
    apiKey: (navCfg && navCfg.apiKey) || fallbackCfg.apiKey,
  };
  if (nav && typeof nav.init === "function") {
    await nav.init();
  }
  const headers = () =>
    nav && typeof nav.authHeaders === "function"
      ? nav.authHeaders()
      : {
          "Content-Type": "application/json",
          "X-API-Key": cfg.apiKey,
          "X-Role": cfg.role,
        };

  const statusEl = document.getElementById("rq-status");
  const tbody = document.getElementById("rq-tbody");
  const rolePill = document.getElementById("rq-role-pill");
  let caps = {
    role: cfg.role,
    can_view_queue: false,
    can_approve: false,
    can_reject: false,
    can_escalate: false,
    can_escalate_to: [],
  };
  let rowsCache = [];

  async function loadCaps() {
    try {
      const resp = await fetch(`${cfg.s2BaseUrl}/api/v1/review/me`, { headers: headers() });
      if (resp.ok) {
        caps = await resp.json();
      }
      rolePill.textContent = `Role: ${caps.role}`;
    } catch (err) {
      statusEl.textContent = `Failed to load role capabilities: ${err.message}`;
    }
  }

  async function act(incidentId, action, body) {
    const resp = await fetch(`${cfg.s2BaseUrl}/api/v1/review/${incidentId}/${action}`, {
      method: "POST",
      headers: headers(),
      body: JSON.stringify(body),
    });
    if (!resp.ok) {
      const msg = await resp.text();
      statusEl.textContent = `${action} failed (${resp.status}): ${msg}`;
      return;
    }
    statusEl.textContent = `${action} succeeded for ${incidentId}`;
    await loadQueue();
  }

  function render() {
    const filtered = filterReviews(rowsCache, {
      status: document.getElementById("filter-status").value,
      city: document.getElementById("filter-city").value,
      severity: document.getElementById("filter-severity").value,
    });
    tbody.replaceChildren();
    const nowMs = Date.now();
    for (const raw of filtered) {
      const vm = buildReviewRow(raw, nowMs);
      const tr = document.createElement("tr");

      const tdInc = document.createElement("td");
      tdInc.appendChild(makeEl("div", vm.title));
      tdInc.appendChild(makeEl("small", `${vm.incidentId.slice(0, 8)} · ${vm.ageLabel}`));
      tr.appendChild(tdInc);

      tr.appendChild(makeEl("td", vm.city));

      const tdSev = document.createElement("td");
      const sevBadge = makeEl("span", vm.severity, "rq-badge");
      sevBadge.style.background = vm.severityHex;
      tdSev.appendChild(sevBadge);
      tr.appendChild(tdSev);

      tr.appendChild(makeEl("td", vm.triageSummary));

      const tdSt = document.createElement("td");
      const stBadge = makeEl("span", vm.statusLabel, "rq-badge");
      stBadge.style.background = vm.statusColor;
      tdSt.appendChild(stBadge);
      tr.appendChild(tdSt);

      const tdSla = makeEl("td", vm.slaLabel);
      if (vm.slaLabel === "expired") tdSla.className = "rq-sla-warn";
      tr.appendChild(tdSla);

      const tdAct = document.createElement("td");
      const wrap = makeEl("div", null, "rq-actions");

      const btnApp = makeEl("button", "Approve", "rq-btn rq-btn-approve");
      btnApp.disabled = !caps.can_approve || !vm.isPending;
      btnApp.addEventListener("click", () => act(vm.incidentId, "approve", { notes: "Approved via UI" }));

      const btnRej = makeEl("button", "Reject", "rq-btn rq-btn-reject");
      btnRej.disabled = !caps.can_reject || !vm.isPending;
      btnRej.addEventListener("click", () => {
        const reason = globalThis.prompt("Rejection reason (min 5 chars):");
        if (reason && reason.trim().length >= 5) act(vm.incidentId, "reject", { reason: reason.trim() });
      });

      const btnEsc = makeEl("button", "Escalate", "rq-btn rq-btn-escalate");
      btnEsc.disabled = !caps.can_escalate || !vm.isPending || !(caps.can_escalate_to || []).length;
      btnEsc.addEventListener("click", () => {
        const target = caps.can_escalate_to[0];
        if (target) act(vm.incidentId, "escalate", { target_role: target, reason: "Escalated via UI" });
      });

      wrap.append(btnApp, btnRej, btnEsc);
      tdAct.appendChild(wrap);
      tr.appendChild(tdAct);
      tbody.appendChild(tr);
    }
  }

  async function loadQueue() {
    try {
      const resp = await fetch(`${cfg.s2BaseUrl}/api/v1/review/queue?limit=100`, { headers: headers() });
      if (!resp.ok) {
        statusEl.textContent = `Queue load failed (${resp.status})`;
        return;
      }
      const data = await resp.json();
      rowsCache = data.items || [];
      const sum = data.summary || {};
      document.getElementById("cnt-pending").textContent = String(sum.pending || 0);
      document.getElementById("cnt-approved").textContent = String(sum.approved || 0);
      document.getElementById("cnt-auto").textContent = String(sum.auto_approved || 0);
      document.getElementById("cnt-escalated").textContent = String(sum.escalated || 0);
      document.getElementById("cnt-rejected").textContent = String(sum.rejected || 0);
      render();
    } catch (err) {
      statusEl.textContent = `S2 unreachable: ${err.message}`;
    }
  }

  document.getElementById("filter-status").addEventListener("change", render);
  document.getElementById("filter-city").addEventListener("input", render);
  document.getElementById("filter-severity").addEventListener("change", render);
  document.getElementById("btn-refresh").addEventListener("click", loadQueue);

  await loadCaps();
  await loadQueue();
  setInterval(loadQueue, cfg.refreshMs);
}

if (typeof document !== "undefined") {
  initBrowserApp();
}

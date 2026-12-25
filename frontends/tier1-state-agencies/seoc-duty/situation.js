/**
 * SEOC Current Situation panel (read-only SITREP draft, safe DOM rendering).
 */

export function formatMetricsCard(summary, pendingReviews = 0) {
  const w24 = (summary && summary.last_24h) || {};
  return [
    { key: "incidents_24h", label: "Incidents (24h)", value: Number(w24.incidents || 0) },
    { key: "completed_24h", label: "Missions Completed (24h)", value: Number(w24.missions_completed || 0) },
    { key: "aborted_24h", label: "Missions Aborted (24h)", value: Number(w24.missions_aborted || 0) },
    { key: "pending_reviews", label: "Pending M3 Reviews", value: Number(pendingReviews || 0) },
  ];
}

export function computeActiveMissionCounts(missions) {
  const out = { assigned: 0, in_progress: 0, completed: 0, aborted: 0, rejected: 0 };
  for (const m of missions || []) {
    const st = String(m.status || "").toLowerCase();
    if (st in out) out[st] += 1;
  }
  return out;
}

export function buildBaseUtilRow(base) {
  const res = base.reserved || {};
  const cap = base.capacity || {};
  const qRes = Number(res["drone:quadcopter"] || 0);
  const qCap = Number(cap["drone:quadcopter"] || 0);
  const hRes = Number(res["drone:heavy_lift"] || 0);
  const hCap = Number(cap["drone:heavy_lift"] || 0);
  return {
    baseId: String(base.base_id || ""),
    missions24h: Number(base.missions_24h || 0),
    missions7d: Number(base.missions_7d || 0),
    quadcopter: `${qRes}/${qCap}`,
    heavyLift: `${hRes}/${hCap}`,
  };
}

export function formatTimeAgo(tsIso, nowMs = Date.now()) {
  const ms = Date.parse(tsIso);
  if (Number.isNaN(ms)) return "—";
  const diff = Math.max(0, Math.floor((nowMs - ms) / 1000));
  if (diff < 60) return `${diff}s ago`;
  const mins = Math.floor(diff / 60);
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs}h ago`;
  return `${Math.floor(hrs / 24)}d ago`;
}

function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

async function initSituation() {
  const nav = globalThis.ConsoleNav;
  await nav.init();
  const cfg = nav.getConfig();
  const statusEl = document.getElementById("sit-status");

  async function refresh() {
    statusEl.textContent = "Loading situation snapshot…";
    const [sumRes, utilRes, incRes, misRes, revRes] = await Promise.allSettled([
      nav.apiFetch(`${cfg.s10BaseUrl}/api/v1/analytics/summary`),
      nav.apiFetch(`${cfg.s10BaseUrl}/api/v1/analytics/bases/utilization`),
      nav.apiFetch(`${cfg.s1BaseUrl}/api/v1/incidents?limit=50`),
      nav.apiFetch(`${cfg.s3BaseUrl}/api/v1/missions?limit=200`),
      nav.apiFetch(`${cfg.s2BaseUrl}/api/v1/review/queue?status=pending&limit=1`),
    ]);

    const summary = sumRes.status === "fulfilled" ? sumRes.value : {};
    const pendingCount = revRes.status === "fulfilled" ? Number(revRes.value.total || 0) : 0;

    const metricsHost = document.getElementById("sit-metrics");
    metricsHost.replaceChildren();
    for (const card of formatMetricsCard(summary, pendingCount)) {
      const box = el("div", null, "sit-card");
      box.appendChild(el("div", card.label, "lbl"));
      box.appendChild(el("div", String(card.value), "val"));
      metricsHost.appendChild(box);
    }

    const misHost = document.getElementById("sit-missions-status");
    misHost.replaceChildren();
    if (misRes.status === "fulfilled") {
      const counts = computeActiveMissionCounts(misRes.value.items || []);
      for (const [k, v] of Object.entries(counts)) {
        const row = el("div", null, "sit-row");
        row.appendChild(el("span", k));
        row.appendChild(el("strong", String(v)));
        misHost.appendChild(row);
      }
    } else {
      misHost.appendChild(el("div", "Mission status unavailable for current role.", "sit-row"));
    }

    const incHost = document.getElementById("sit-recent-incidents");
    incHost.replaceChildren();
    if (incRes.status === "fulfilled") {
      const sevOrder = { critical: 4, high: 3, medium: 2, low: 1 };
      const top5 = [...(incRes.value.items || [])]
        .sort((a, b) => (sevOrder[b.severity] || 0) - (sevOrder[a.severity] || 0))
        .slice(0, 5);
      for (const inc of top5) {
        const row = el("div", null, "sit-row");
        row.appendChild(el("span", `${inc.title} (${String(inc.severity).toUpperCase()})`));
        row.appendChild(el("small", formatTimeAgo(inc.occurred_at)));
        incHost.appendChild(row);
      }
    } else {
      incHost.appendChild(el("div", "Incidents unavailable for current role.", "sit-row"));
    }

    const basesBody = document.getElementById("sit-bases-tbody");
    basesBody.replaceChildren();
    if (utilRes.status === "fulfilled") {
      for (const base of utilRes.value.bases || []) {
        const r = buildBaseUtilRow(base);
        const tr = document.createElement("tr");
        tr.appendChild(el("td", r.baseId));
        tr.appendChild(el("td", String(r.missions24h)));
        tr.appendChild(el("td", String(r.missions7d)));
        tr.appendChild(el("td", r.quadcopter));
        tr.appendChild(el("td", r.heavyLift));
        basesBody.appendChild(tr);
      }
    }

    statusEl.textContent = `Updated ${new Date().toLocaleTimeString()}`;
  }

  document.getElementById("sit-refresh").addEventListener("click", refresh);
  await refresh();
  setInterval(refresh, cfg.refreshMs || 30000);
}

if (typeof document !== "undefined") {
  initSituation();
}

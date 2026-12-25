/**
 * POL-112 District-Scoped Incident List (safe DOM, live WS).
 */
import { buildIncidentRow, districtFilter } from "./intake-112.js";

function cell(text) {
  const td = document.createElement("td");
  td.textContent = String(text);
  return td;
}

async function initDistrictList() {
  const nav = globalThis.ConsoleNav;
  await nav.init();
  const cfg = nav.getConfig();
  const tbody = document.getElementById("di-tbody");
  const statusEl = document.getElementById("di-status");
  const detailEl = document.getElementById("di-detail");
  const selectEl = document.getElementById("di-district");

  let incidents = [];
  let triageByInc = {};
  let dispatchByInc = {};
  let missionByInc = {};

  function render() {
    const filtered = districtFilter(incidents, selectEl.value);
    tbody.replaceChildren();
    for (const inc of filtered) {
      const row = buildIncidentRow(
        inc,
        triageByInc[inc.id],
        dispatchByInc[inc.id],
        missionByInc[inc.id]
      );
      const tr = document.createElement("tr");
      tr.append(
        cell(row.id.slice(0, 8)),
        cell(row.district),
        cell(row.type),
        cell(row.severity),
        cell(row.title),
        cell(row.occurred),
        cell(row.triageStatus),
        cell(row.dispatchStatus),
        cell(row.missionStatus)
      );
      tr.addEventListener("click", () => {
        detailEl.hidden = false;
        detailEl.textContent = JSON.stringify(inc, null, 2);
      });
      tbody.appendChild(tr);
    }
    statusEl.textContent = `Showing ${filtered.length} incident(s)`;
  }

  async function refresh() {
    const [incRes, triRes, disRes, misRes] = await Promise.allSettled([
      nav.apiFetch(`${cfg.s1BaseUrl}/api/v1/incidents?limit=200`),
      nav.apiFetch(`${cfg.s9BaseUrl}/api/v1/triage?limit=200`),
      nav.apiFetch(`${cfg.s6BaseUrl}/api/v1/dispatch?limit=200`),
      nav.apiFetch(`${cfg.s3BaseUrl}/api/v1/missions?limit=200`),
    ]);
    if (incRes.status === "fulfilled") {
      incidents = incRes.value.items || [];
    } else {
      statusEl.textContent = `Incidents unavailable: ${incRes.reason.message}`;
    }
    triageByInc = {};
    if (triRes.status === "fulfilled") {
      for (const t of triRes.value.items || []) triageByInc[t.incident_id] = t;
    }
    dispatchByInc = {};
    if (disRes.status === "fulfilled") {
      for (const d of disRes.value.items || []) dispatchByInc[d.incident_id] = d;
    }
    missionByInc = {};
    if (misRes.status === "fulfilled") {
      for (const m of misRes.value.items || []) missionByInc[m.incident_id] = m;
    }
    render();
  }

  selectEl.addEventListener("change", render);
  document.getElementById("di-refresh").addEventListener("click", refresh);
  await refresh();

  try {
    const ws = new WebSocket(cfg.s1WsUrl);
    ws.addEventListener("message", (msg) => {
      try {
        const parsed = JSON.parse(msg.data);
        if (parsed.event === "incident.ingested" && parsed.data) {
          incidents.unshift(parsed.data);
          render();
        }
      } catch (_ignore) {
        // ignore malformed WS frame
      }
    });
  } catch (_ignore) {
    // WS optional
  }
}

if (typeof document !== "undefined") {
  initDistrictList();
}

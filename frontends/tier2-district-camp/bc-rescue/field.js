/**
 * BC-RESCUE Field Console (read-only Phase 29, graceful M4 degradation, safe DOM).
 */

export function extractSurvivorEstimate(incident) {
  const meta = (incident && incident.metadata_json) || {};
  const val = Number(meta.affected_people_estimate || 0);
  return Number.isFinite(val) && val > 0 ? Math.round(val) : 0;
}

export function aggregateSurvivorsByCity(incidents) {
  const byCity = {};
  let total = 0;
  for (const inc of incidents || []) {
    const est = extractSurvivorEstimate(inc);
    if (est <= 0) continue;
    const city = String(((inc.metadata_json || {}).city) || "unspecified");
    byCity[city] = (byCity[city] || 0) + est;
    total += est;
  }
  const rows = Object.entries(byCity)
    .map(([city, affected]) => ({ city, affected }))
    .sort((a, b) => b.affected - a.affected);
  return { total, rows };
}

export function formatWaypointSummary(mission) {
  const wps = Array.isArray(mission && mission.waypoints) ? mission.waypoints : [];
  return wps.map((w) => ({
    sequence: Number(w.sequence || 0),
    label: String(w.label || "waypoint"),
    coords: `${Number(w.latitude || 0).toFixed(4)}, ${Number(w.longitude || 0).toFixed(4)}`,
    etaSeconds: Number(w.eta_seconds || 0),
  }));
}

export function buildFieldMissionCard(mission, incident = null) {
  return {
    missionId: String(mission.id || "").slice(0, 8),
    base: String(mission.nearest_base || "—"),
    status: String(mission.status || "unknown"),
    title: incident ? String(incident.title || incident.incident_type || "") : "Incident context unavailable",
    survivors: extractSurvivorEstimate(incident),
  };
}

function el(tag, text, cls) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined && text !== null) n.textContent = String(text);
  return n;
}

async function initField() {
  const nav = globalThis.ConsoleNav;
  await nav.init();
  const cfg = nav.getConfig();
  const banner = document.getElementById("fld-banner");
  const statusEl = document.getElementById("fld-status");

  document.querySelectorAll("[data-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-tab]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      const target = btn.getAttribute("data-tab");
      for (const name of ["missions", "routes", "survivors"]) {
        document.getElementById(`tab-${name}`).hidden = name !== target;
      }
    });
  });

  async function refresh() {
    const [mRes, iRes] = await Promise.allSettled([
      nav.apiFetch(`${cfg.s3BaseUrl}/api/v1/missions?limit=200`),
      nav.apiFetch(`${cfg.s1BaseUrl}/api/v1/incidents?limit=200`),
    ]);

    const missionsHost = document.getElementById("fld-missions-list");
    const wpsHost = document.getElementById("fld-waypoints");
    missionsHost.replaceChildren();
    wpsHost.replaceChildren();

    const incidents = iRes.status === "fulfilled" ? iRes.value.items || [] : [];
    const incMap = {};
    for (const inc of incidents) incMap[inc.id] = inc;

    if (mRes.status === "rejected" && mRes.reason && mRes.reason.status === 403) {
      banner.hidden = false;
      banner.textContent =
        "Your role lacks M4_SWARM_OPS read access — mission view unavailable. Contact SDMA-COM to update role permissions.";
      missionsHost.appendChild(el("div", "Mission view unavailable (403).", "fld-card"));
    } else if (mRes.status === "fulfilled") {
      banner.hidden = true;
      const active = (mRes.value.items || []).filter(
        (m) => m.status === "assigned" || m.status === "in_progress"
      );
      for (const m of active) {
        const vm = buildFieldMissionCard(m, incMap[m.incident_id]);
        missionsHost.appendChild(
          el(
            "div",
            `${vm.missionId} · ${vm.title} · ${vm.base} [${vm.status}] · Est. affected: ${vm.survivors}`,
            "fld-card"
          )
        );
        for (const wp of formatWaypointSummary(m)) {
          wpsHost.appendChild(
            el(
              "div",
              `${vm.missionId} #${wp.sequence} ${wp.label} (${wp.coords}) ETA ${wp.etaSeconds}s`,
              "fld-card"
            )
          );
        }
      }
    }

    const surv = aggregateSurvivorsByCity(incidents);
    document.getElementById("fld-survivor-total").textContent =
      `Total Estimated Affected: ${surv.total}`;
    const survHost = document.getElementById("fld-survivor-list");
    survHost.replaceChildren();
    if (iRes.status === "rejected" && iRes.reason && iRes.reason.status === 403) {
      survHost.appendChild(
        el("div", "Incident survivor estimates unavailable (role lacks M1_INTAKE read).", "fld-card")
      );
    } else {
      for (const row of surv.rows) {
        survHost.appendChild(el("div", `${row.city}: ${row.affected} estimated affected`, "fld-card"));
      }
    }
    statusEl.textContent = `Updated ${new Date().toLocaleTimeString()}`;
  }

  document.getElementById("fld-refresh").addEventListener("click", refresh);
  await refresh();
}

if (typeof document !== "undefined") {
  initField();
}

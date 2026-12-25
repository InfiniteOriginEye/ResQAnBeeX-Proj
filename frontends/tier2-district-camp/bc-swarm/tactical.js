/**
 * BC-SWARM Tactical Console (zero build step, safe DOM rendering).
 * Pure helpers are exported for node smoke testing.
 */

export function missionStatusColor(status) {
  const map = {
    assigned: "#64748b",
    in_progress: "#2563eb",
    completed: "#059669",
    aborted: "#dc2626",
    rejected: "#b91c1c",
  };
  return map[String(status || "").toLowerCase()] || "#475569";
}

export function formatEta(seconds) {
  const sec = Math.max(0, Math.round(Number(seconds || 0)));
  if (sec < 60) return `${sec}s`;
  const mins = Math.floor(sec / 60);
  if (mins < 60) return `${mins}m`;
  return `${Math.floor(mins / 60)}h ${mins % 60}m`;
}

export function extractDroneUnitIds(mission) {
  return (mission && Array.isArray(mission.assignments) ? mission.assignments : [])
    .map((a) => String(a.unit_id || ""))
    .filter(Boolean);
}

export function filterActiveMissions(missions) {
  return (missions || []).filter(
    (m) => m.status === "assigned" || m.status === "in_progress"
  );
}

export function buildMissionRow(mission) {
  return {
    id: String(mission.id || ""),
    shortId: String(mission.id || "").slice(0, 8),
    incidentId: String(mission.incident_id || "").slice(0, 8),
    base: String(mission.nearest_base || "—"),
    status: String(mission.status || "unknown"),
    color: missionStatusColor(mission.status),
    eta: formatEta(mission.estimated_arrival_seconds),
    droneCount: extractDroneUnitIds(mission).length,
  };
}

export function formatFleetState(fleetState) {
  const bases = (fleetState && Array.isArray(fleetState.bases) ? fleetState.bases : []);
  return bases.map((b) => {
    const res = b.reserved_by_subtype || {};
    const totalReserved = Object.values(res).reduce((acc, v) => acc + Number(v || 0), 0);
    return {
      baseId: String(b.base_id || ""),
      totalReserved,
      quadReserved: Number(res["drone:quadcopter"] || 0),
      heavyReserved: Number(res["drone:heavy_lift"] || 0),
    };
  });
}

export function formatTelemetry(t) {
  const bat = t.battery_pct !== undefined && t.battery_pct !== null ? `${t.battery_pct}%` : "n/a";
  return `${t.drone_id} @ (${Number(t.latitude).toFixed(3)}, ${Number(t.longitude).toFixed(3)}) bat=${bat}`;
}

function el(tag, text, cls) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined && text !== null) n.textContent = String(text);
  return n;
}

async function initTactical() {
  const nav = globalThis.ConsoleNav;
  await nav.init();
  const cfg = nav.getConfig();
  const statusEl = document.getElementById("tac-status");
  const deniedEl = document.getElementById("tac-denied");
  const activeHost = document.getElementById("tac-active-missions");
  const pastHost = document.getElementById("tac-past-missions");
  const fleetHost = document.getElementById("tac-fleet-state");
  const detailSec = document.getElementById("tac-detail");
  const detailBody = document.getElementById("tac-detail-body");
  const canWriteM4 = nav.canWrite("M4_SWARM_OPS");

  let map = null;
  let layerGroup = null;
  if (globalThis.L) {
    map = globalThis.L.map("tac-map").setView([20.5937, 78.9629], 5);
    globalThis.L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: "© OpenStreetMap contributors",
    }).addTo(map);
    layerGroup = globalThis.L.layerGroup().addTo(map);
  } else {
    document.getElementById("tac-map-fallback").hidden = false;
  }

  async function runAction(missionId, action, body = null) {
    if (!canWriteM4) {
      statusEl.textContent = `Role ${cfg.role} lacks M4_SWARM_OPS write access.`;
      return;
    }
    try {
      const opts = { method: "POST" };
      if (body !== null) opts.body = JSON.stringify(body);
      await nav.apiFetch(`${cfg.s3BaseUrl}/api/v1/missions/${missionId}/${action}`, opts);
      statusEl.textContent = `Action ${action} succeeded for ${missionId.slice(0, 8)}`;
      await refresh();
    } catch (err) {
      statusEl.textContent = `Action ${action} failed: ${err.message}`;
    }
  }

  async function showTimeline(missionId) {
    detailSec.hidden = false;
    detailBody.replaceChildren(el("div", "Loading events…", "tac-item"));
    try {
      const data = await nav.apiFetch(`${cfg.s3BaseUrl}/api/v1/missions/${missionId}/events`);
      detailBody.replaceChildren();
      for (const ev of data.items || []) {
        detailBody.appendChild(
          el("div", `${ev.event_type} by ${ev.actor} @ ${ev.created_at}`, "tac-item")
        );
      }
    } catch (err) {
      detailBody.replaceChildren(el("div", `Timeline failed: ${err.message}`, "tac-item"));
    }
  }

  async function refresh() {
    const [mRes, fRes, tRes, bRes, hRes] = await Promise.allSettled([
      nav.apiFetch(`${cfg.s3BaseUrl}/api/v1/missions?limit=200`),
      nav.apiFetch(`${cfg.s3BaseUrl}/api/v1/fleet-state`),
      nav.apiFetch(`${cfg.s45BaseUrl}/api/v1/telemetry?limit=100`),
      nav.apiFetch(`${cfg.s6BaseUrl}/api/v1/bases`),
      nav.apiFetch(`${cfg.s6BaseUrl}/api/v1/hazards?active_only=true`),
    ]);

    if (mRes.status === "rejected" && mRes.reason && mRes.reason.status === 403) {
      deniedEl.hidden = false;
      deniedEl.textContent = `Role ${cfg.role} lacks M4_SWARM_OPS read access — tactical mission view unavailable.`;
      return;
    }
    deniedEl.hidden = true;

    const missions = mRes.status === "fulfilled" ? mRes.value.items || [] : [];
    const active = filterActiveMissions(missions);
    const past = missions.filter((m) => m.status === "completed" || m.status === "aborted").slice(0, 10);

    activeHost.replaceChildren();
    for (const m of active) {
      const vm = buildMissionRow(m);
      const card = el("div", null, "tac-item");
      const top = el("div", null, "tac-item-top");
      top.appendChild(el("strong", `${vm.shortId} · ${vm.base} · ETA ${vm.eta} (${vm.droneCount} drones)`));
      const badge = el("span", vm.status, "tac-badge");
      badge.style.background = vm.color;
      top.appendChild(badge);
      card.appendChild(top);

      const acts = el("div", null, "tac-actions");
      const btnIp = el("button", "In Progress", "tac-btn");
      btnIp.disabled = !canWriteM4 || vm.status !== "assigned";
      btnIp.addEventListener("click", () => runAction(vm.id, "in-progress", { note: "tactical start" }));

      const btnTouch = el("button", "Touch", "tac-btn");
      btnTouch.disabled = !canWriteM4;
      btnTouch.addEventListener("click", () => runAction(vm.id, "touch", { note: "heartbeat" }));

      const btnExt = el("button", "Extend", "tac-btn warn");
      btnExt.disabled = !canWriteM4;
      btnExt.addEventListener("click", () => {
        const mins = Number(globalThis.prompt("Extra minutes:", "60"));
        if (mins > 0) runAction(vm.id, "extend", { extra_minutes: mins, reason: "operator_extend" });
      });

      const btnCmp = el("button", "Complete", "tac-btn ok");
      btnCmp.disabled = !canWriteM4;
      btnCmp.addEventListener("click", () => {
        const reason = globalThis.prompt("Completion reason:", "objective_achieved");
        if (reason) runAction(vm.id, "complete", { completion_reason: reason });
      });

      const btnAbt = el("button", "Abort", "tac-btn bad");
      btnAbt.disabled = !canWriteM4;
      btnAbt.addEventListener("click", () => {
        const reason = globalThis.prompt("Abort reason:", "operator_decision");
        if (reason) runAction(vm.id, "abort", { abort_reason: reason });
      });

      const btnEv = el("button", "Timeline", "tac-btn");
      btnEv.addEventListener("click", () => showTimeline(vm.id));

      acts.append(btnIp, btnTouch, btnExt, btnCmp, btnAbt, btnEv);
      card.appendChild(acts);
      activeHost.appendChild(card);
    }

    pastHost.replaceChildren();
    for (const m of past) {
      const vm = buildMissionRow(m);
      const row = el("div", `${vm.shortId} · ${vm.base} · ${vm.status}`, "tac-item");
      pastHost.appendChild(row);
    }

    fleetHost.replaceChildren();
    if (fRes.status === "fulfilled") {
      for (const b of formatFleetState(fRes.value)) {
        const card = el("div", null, "tac-base-card");
        card.appendChild(el("strong", b.baseId));
        card.appendChild(
          el("div", `Reserved: ${b.totalReserved} (quad=${b.quadReserved}, heavy=${b.heavyReserved})`)
        );
        fleetHost.appendChild(card);
      }
    }

    if (layerGroup) {
      layerGroup.clearLayers();
      const bases = bRes.status === "fulfilled" ? bRes.value.items || [] : [];
      for (const b of bases) {
        globalThis.L.circleMarker([b.latitude, b.longitude], { radius: 6, color: "#1d4ed8" })
          .bindTooltip(b.id)
          .addTo(layerGroup);
      }
      const hazards = hRes.status === "fulfilled" ? hRes.value.items || [] : [];
      for (const h of hazards) {
        globalThis.L.circle([h.latitude, h.longitude], {
          radius: Number(h.radius_km || 5) * 1000,
          color: "#dc2626",
          fillOpacity: 0.12,
        }).addTo(layerGroup);
      }
      for (const m of active) {
        const wps = Array.isArray(m.waypoints) ? m.waypoints : [];
        if (wps.length >= 2) {
          globalThis.L.polyline(
            wps.map((w) => [w.latitude, w.longitude]),
            { color: missionStatusColor(m.status), weight: 3 }
          ).addTo(layerGroup);
        }
      }
      const tel = tRes.status === "fulfilled" ? tRes.value.items || [] : [];
      for (const t of tel.slice(0, 50)) {
        globalThis.L.circleMarker([t.latitude, t.longitude], { radius: 4, color: "#0f766e" })
          .bindTooltip(formatTelemetry(t))
          .addTo(layerGroup);
      }
    }

    statusEl.textContent = `Updated ${new Date().toLocaleTimeString()} · ${active.length} active mission(s)`;
  }

  document.getElementById("tac-refresh").addEventListener("click", refresh);
  await refresh();
  setInterval(refresh, cfg.refreshMs || 5000);
}

if (typeof document !== "undefined") {
  initTactical();
}

/**
 * POL-112 channel-prefilled incident intake + shared pure helpers (safe DOM).
 */

export const DISTRICT_CENTERS = {
  delhi: [28.6139, 77.209],
  mumbai: [19.076, 72.8777],
  chennai: [13.0827, 80.2707],
  kolkata: [22.5726, 88.3639],
  bengaluru: [12.9716, 77.5946],
  hyderabad: [17.385, 78.4867],
  pune: [18.5204, 73.8567],
};

export function buildIncidentPayload(formData, nowIso = new Date().toISOString()) {
  const affected = Number(formData.affected_people_estimate || 0);
  let occurredAt = nowIso;
  if (formData.occurred_at) {
    const parsed = new Date(formData.occurred_at);
    if (!Number.isNaN(parsed.getTime())) occurredAt = parsed.toISOString();
  }
  const eventId =
    formData.source_event_id ||
    (globalThis.crypto && globalThis.crypto.randomUUID
      ? globalThis.crypto.randomUUID()
      : `112-${Date.now()}`);
  return {
    source: "112",
    source_event_id: eventId,
    channel: "112",
    incident_type: String(formData.incident_type || "other"),
    severity: String(formData.severity || "medium"),
    title: String(formData.title || "").trim(),
    description: String(formData.description || "").trim(),
    latitude: Number(formData.latitude),
    longitude: Number(formData.longitude),
    occurred_at: occurredAt,
    metadata_json: affected > 0 ? { affected_people_estimate: affected } : {},
  };
}

export function nearestDistrict(lat, lon) {
  let best = "unknown";
  let bestDist = Infinity;
  for (const [city, [clat, clon]] of Object.entries(DISTRICT_CENTERS)) {
    const d = Math.hypot(Number(lat) - clat, Number(lon) - clon);
    if (d < bestDist) {
      bestDist = d;
      best = city;
    }
  }
  return best;
}

export function districtFilter(incidents, district) {
  const key = String(district || "").trim().toLowerCase();
  if (!key || key === "all") return incidents || [];
  return (incidents || []).filter((inc) => nearestDistrict(inc.latitude, inc.longitude) === key);
}

export function formatRelativeTime(tsIso, nowMs = Date.now()) {
  const ms = Date.parse(tsIso);
  if (Number.isNaN(ms)) return "—";
  const sec = Math.max(0, Math.floor((nowMs - ms) / 1000));
  if (sec < 60) return `${sec}s ago`;
  const min = Math.floor(sec / 60);
  if (min < 60) return `${min}m ago`;
  const hrs = Math.floor(min / 60);
  if (hrs < 24) return `${hrs}h ago`;
  return `${Math.floor(hrs / 24)}d ago`;
}

export function buildIncidentRow(incident, triage = null, dispatch = null, mission = null) {
  return {
    id: String(incident.id || ""),
    district: nearestDistrict(incident.latitude, incident.longitude),
    type: String(incident.incident_type || ""),
    severity: String(incident.severity || "low").toUpperCase(),
    title: String(incident.title || ""),
    occurred: formatRelativeTime(incident.occurred_at),
    triageStatus: triage ? String(triage.triage_level || "done") : "pending",
    dispatchStatus: dispatch ? String(dispatch.decision || "decided") : "pending",
    missionStatus: mission ? String(mission.status || "assigned") : "—",
  };
}

const STORAGE_KEY = "pol112_recent_submissions_v1";

function renderRecent() {
  const host = document.getElementById("recent-list");
  if (!host) return;
  host.replaceChildren();
  let items = [];
  try {
    items = JSON.parse(localStorage.getItem(STORAGE_KEY) || "[]");
  } catch (_err) {
    items = [];
  }
  for (const item of items.slice(0, 10)) {
    const li = document.createElement("li");
    li.textContent = `${item.id.slice(0, 8)} · ${item.title} [${item.severity}] (${item.incident_type}) — ${formatRelativeTime(item.occurred_at)}`;
    host.appendChild(li);
  }
}

async function initIntake() {
  const nav = globalThis.ConsoleNav;
  await nav.init();
  const cfg = nav.getConfig();
  const toast = document.getElementById("intake-toast");
  const form = document.getElementById("intake-form");
  renderRecent();

  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    toast.className = "p112-toast";
    const payload = buildIncidentPayload({
      title: document.getElementById("f-title").value,
      description: document.getElementById("f-desc").value,
      incident_type: document.getElementById("f-type").value,
      severity: document.getElementById("f-severity").value,
      latitude: document.getElementById("f-lat").value,
      longitude: document.getElementById("f-lon").value,
      occurred_at: document.getElementById("f-occurred").value,
      affected_people_estimate: document.getElementById("f-affected").value,
    });
    try {
      const created = await nav.apiFetch(`${cfg.s1BaseUrl}/api/v1/incidents`, {
        method: "POST",
        body: JSON.stringify(payload),
      });
      toast.textContent = `Submitted incident ${created.id}`;
      let prev = [];
      try {
        prev = JSON.parse(localStorage.getItem(STORAGE_KEY) || "[]");
      } catch (_err) {
        prev = [];
      }
      prev.unshift(created);
      localStorage.setItem(STORAGE_KEY, JSON.stringify(prev.slice(0, 10)));
      form.reset();
      renderRecent();
    } catch (err) {
      toast.className = "p112-toast err";
      toast.textContent = `Submission failed: ${err.message}`;
    }
  });
}

if (typeof document !== "undefined") {
  initIntake();
}

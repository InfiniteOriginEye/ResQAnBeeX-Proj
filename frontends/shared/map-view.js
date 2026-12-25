/**
 * ResQAnBeeX Operational Map View — Full-Pipeline Visualization (zero build step)
 *
 * Configuration (checked in order):
 *   1. window.MAP_CONFIG (set inline in map.html or via optional ./map-config.js)
 *   2. Hard-coded defaults matching docker-compose.s1.yml host ports
 *
 * Security:
 *   - All popup DOM nodes are constructed strictly with document.createElement and
 *     textContent. Untrusted strings from external channels are never injected as HTML.
 */
(function (root) {
  "use strict";

  const SEVERITY_COLORS = Object.freeze({
    low: "#22c55e",
    medium: "#eab308",
    high: "#f97316",
    critical: "#ef4444",
    unknown: "#6b7280",
  });

  const DEFAULT_MAP_CONFIG = Object.freeze({
    s1ApiBase: "http://localhost:18001",
    s9ApiBase: "http://localhost:18009",
    s6ApiBase: "http://localhost:18006",
    s3ApiBase: "http://localhost:18003",
    s1WsUrl: "ws://localhost:18001/ws/incidents",
    tileUrl: "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png",
    tileAttribution: "© OpenStreetMap contributors",
    refreshMs: 5000,
    mapCenter: [20.5937, 78.9629],
    mapZoom: 5,
    maxIncidents: 500,
    maxMissions: 200,
    fetchTimeoutMs: 30000,
  });

  const LAYER_STORAGE_KEY = "map_layers_v1";
  const DEFAULT_LAYERS = Object.freeze({
    bases: true,
    hazards: true,
    incidents: true,
    missions: true,
    dispatchBlocked: true,
  });

  function resolveConfig(overrideConfig) {
    const winCfg =
      overrideConfig || (typeof window !== "undefined" && window.MAP_CONFIG) || {};
    const merged = Object.assign({}, DEFAULT_MAP_CONFIG, winCfg);
    merged.s1ApiBase = String(merged.s1ApiBase || DEFAULT_MAP_CONFIG.s1ApiBase).replace(
      /\/+$/,
      ""
    );
    merged.s9ApiBase = String(merged.s9ApiBase || DEFAULT_MAP_CONFIG.s9ApiBase).replace(
      /\/+$/,
      ""
    );
    merged.s6ApiBase = String(merged.s6ApiBase || DEFAULT_MAP_CONFIG.s6ApiBase).replace(
      /\/+$/,
      ""
    );
    merged.s3ApiBase = String(merged.s3ApiBase || DEFAULT_MAP_CONFIG.s3ApiBase).replace(
      /\/+$/,
      ""
    );
    if (!winCfg.s1WsUrl) {
      merged.s1WsUrl = merged.s1ApiBase.replace(/^http/, "ws") + "/ws/incidents";
    }
    return merged;
  }

  function severityColor(severity) {
    if (typeof severity !== "string") return SEVERITY_COLORS.unknown;
    const key = severity.trim().toLowerCase();
    return Object.prototype.hasOwnProperty.call(SEVERITY_COLORS, key)
      ? SEVERITY_COLORS[key]
      : SEVERITY_COLORS.unknown;
  }

  function triageColor(triageLevel, fallbackSeverity) {
    if (typeof triageLevel === "string" && triageLevel.trim()) {
      const normalized = triageLevel.trim().toLowerCase();
      if (Object.prototype.hasOwnProperty.call(SEVERITY_COLORS, normalized)) {
        return SEVERITY_COLORS[normalized];
      }
    }
    return severityColor(fallbackSeverity);
  }

  function missionStyle(status, triageLevel, fallbackSeverity) {
    if (typeof status !== "string") return null;
    const normalized = status.trim().toLowerCase();
    if (normalized === "assigned") {
      return {
        dashArray: null,
        color: triageColor(triageLevel, fallbackSeverity),
        weight: 3,
        opacity: 0.9,
      };
    }
    if (normalized === "in_progress") {
      return {
        dashArray: null,
        color: "#3b82f6",
        weight: 3,
        opacity: 0.92,
      };
    }
    if (normalized === "completed") {
      return {
        dashArray: "5,10",
        color: SEVERITY_COLORS.low,
        weight: 2.5,
        opacity: 0.85,
      };
    }
    if (normalized === "aborted") {
      return {
        dashArray: "10,10",
        color: SEVERITY_COLORS.critical,
        weight: 2.5,
        opacity: 0.9,
      };
    }
    return null;
  }

  function backoffSequence(attempt) {
    const idx = Math.max(0, Math.floor(Number(attempt) || 0));
    return Math.min(30, Math.pow(2, idx));
  }

  function formatLabel(value) {
    return String(value || "").replace(/_/g, " ");
  }

  function formatTimestamp(isoString) {
    if (!isoString) return "";
    const dt = new Date(isoString);
    if (Number.isNaN(dt.getTime())) return String(isoString);
    return dt.toISOString().replace("T", " ").slice(0, 19) + " UTC";
  }

  function joinPipelineData(incidents, triages, dispatches, missions) {
    const byIncidentId = new Map();
    (Array.isArray(incidents) ? incidents : []).forEach(function (inc) {
      if (inc && inc.id) {
        byIncidentId.set(inc.id, {
          incident: inc,
          triage: null,
          dispatch: null,
          mission: null,
        });
      }
    });
    (Array.isArray(triages) ? triages : []).forEach(function (t) {
      if (t && t.incident_id && byIncidentId.has(t.incident_id)) {
        byIncidentId.get(t.incident_id).triage = t;
      }
    });
    (Array.isArray(dispatches) ? dispatches : []).forEach(function (d) {
      if (d && d.incident_id && byIncidentId.has(d.incident_id)) {
        byIncidentId.get(d.incident_id).dispatch = d;
      }
    });
    (Array.isArray(missions) ? missions : []).forEach(function (m) {
      if (m && m.incident_id && byIncidentId.has(m.incident_id)) {
        const entry = byIncidentId.get(m.incident_id);
        if (!entry.mission || entry.mission.status === "rejected" || m.status !== "rejected") {
          entry.mission = m;
        }
      }
    });
    return byIncidentId;
  }

  function buildIncidentPopupData(incident, triage, dispatch, mission) {
    const inc = incident || {};
    const tri = triage || null;
    const disp = dispatch || null;
    const mis = mission || null;

    const assignmentSummary =
      mis && Array.isArray(mis.assignments)
        ? mis.assignments.length + " unit(s)"
        : null;

    return {
      id: inc.id || "",
      title: inc.title || "(Untitled incident)",
      type: inc.incident_type || "unknown",
      source: inc.source || "unknown",
      severity: inc.severity || "unknown",
      occurredAt: inc.occurred_at || "",
      geohash: inc.geohash || "",
      triage: tri
        ? {
            level: tri.triage_level || "UNKNOWN",
            priorityScore: tri.priority_score,
            responseTier: tri.response_tier || "",
            method: tri.triage_method || "",
          }
        : null,
      dispatch: disp
        ? {
            decision: disp.decision || "unknown",
            reasons: Array.isArray(disp.reasons) ? disp.reasons.slice() : [],
          }
        : null,
      mission: mis
        ? {
            id: mis.id || "",
            status: mis.status || "unknown",
            nearestBase: mis.nearest_base || "",
            etaSeconds: mis.estimated_arrival_seconds,
            assignmentSummary: assignmentSummary,
          }
        : null,
    };
  }

  function buildBasePopupData(base) {
    const b = base || {};
    const resources = b.resources && typeof b.resources === "object" ? b.resources : {};
    const lines = [];
    Object.keys(resources)
      .sort()
      .forEach(function (rtype) {
        const subtypes = resources[rtype] || {};
        Object.keys(subtypes)
          .sort()
          .forEach(function (subtype) {
            const counts = subtypes[subtype] || {};
            const qty = Number(counts.quantity) || 0;
            const res = Number(counts.reserved_quantity) || 0;
            const avail = Math.max(0, qty - res);
            lines.push(
              formatLabel(rtype) +
                " — " +
                subtype +
                ": " +
                avail +
                "/" +
                qty +
                " available"
            );
          });
      });

    const totalUnits = Number(b.total_units) || 0;
    const totalReserved = Number(b.total_reserved) || 0;
    return {
      id: b.id || "",
      name: b.name || b.id || "Unknown Base",
      latitude: Number(b.latitude),
      longitude: Number(b.longitude),
      totalUnits: totalUnits,
      totalReserved: totalReserved,
      totalAvailable: Math.max(0, totalUnits - totalReserved),
      lines: lines,
    };
  }

  function buildHazardPopupData(hazard) {
    const h = hazard || {};
    return {
      id: h.id || "",
      type: h.type || h.hazard_type || "unknown",
      severity: h.severity || "unknown",
      radiusKm: Number(h.radius_km) || 0,
      description: h.description || "",
      startedAt: h.started_at || "",
      expectedEndAt: h.expected_end_at || "",
    };
  }

  function formatTimeoutCountdown(isoString, nowMs) {
    if (!isoString) return "";
    const target = Date.parse(isoString);
    if (Number.isNaN(target)) return "";
    const ref = typeof nowMs === "number" ? nowMs : Date.now();
    const diffMin = Math.round((target - ref) / 60000);
    if (diffMin < 0) {
      const absMin = Math.abs(diffMin);
      return "expired " + (absMin >= 60 ? Math.floor(absMin / 60) + "h " + (absMin % 60) + "m" : absMin + "m") + " ago";
    }
    if (diffMin >= 60) {
      return "times out in " + Math.floor(diffMin / 60) + "h " + (diffMin % 60) + "m";
    }
    return "times out in " + diffMin + "m";
  }

  function buildMissionPopupData(mission) {
    const m = mission || {};
    const units = Array.isArray(m.assignments) ? m.assignments.length : 0;
    return {
      id: m.id || "",
      status: m.status || "unknown",
      nearestBase: m.nearest_base || "",
      etaSeconds: m.estimated_arrival_seconds,
      unitCount: units,
      outcomeReason: m.outcome_reason || m.completion_reason || m.abort_reason || "",
      inProgressAt: m.in_progress_at || "",
      lastTouchedAt: m.last_touched_at || "",
      timeoutOverrideAt: m.timeout_override_at || "",
      effectiveTimeoutAt: m.effective_timeout_at || "",
    };
  }

  // ---- DOM helpers (strictly createElement + textContent; zero HTML injection) ----

  function makeEl(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function appendRow(container, label, value) {
    if (value === undefined || value === null || value === "") return;
    const row = makeEl("div", "rq-popup-row");
    row.appendChild(makeEl("span", "rq-popup-label", label + ": "));
    row.appendChild(makeEl("span", "rq-popup-value", String(value)));
    container.appendChild(row);
  }

  function appendSectionTitle(container, text) {
    container.appendChild(makeEl("div", "rq-popup-section", text));
  }

  function buildIncidentPopup(entry) {
    const data = buildIncidentPopupData(
      entry.incident,
      entry.triage,
      entry.dispatch,
      entry.mission
    );
    const div = makeEl("div", "rq-map-popup");
    div.appendChild(makeEl("h3", "rq-popup-title", data.title));
    appendRow(div, "ID", data.id);
    appendRow(div, "Type", formatLabel(data.type));
    appendRow(div, "Source", data.source);
    appendRow(div, "Severity", String(data.severity).toUpperCase());
    if (data.occurredAt) appendRow(div, "Occurred", formatTimestamp(data.occurredAt));
    if (data.geohash) appendRow(div, "Geohash", data.geohash);

    if (data.triage) {
      appendSectionTitle(div, "Triage (S9)");
      appendRow(div, "Level", data.triage.level);
      appendRow(div, "Priority Score", data.triage.priorityScore);
      appendRow(div, "Response Tier", data.triage.responseTier);
      appendRow(div, "Method", data.triage.method);
    }

    if (data.dispatch) {
      appendSectionTitle(div, "Dispatch (S6)");
      appendRow(div, "Decision", data.dispatch.decision.toUpperCase());
      if (data.dispatch.decision === "blocked" && data.dispatch.reasons.length > 0) {
        appendRow(div, "Reasons", data.dispatch.reasons.join("; "));
      }
    }

    if (data.mission) {
      appendSectionTitle(div, "Mission (S3)");
      appendRow(div, "Status", data.mission.status.toUpperCase());
      if (data.mission.nearestBase) appendRow(div, "Base", data.mission.nearestBase);
      if (data.mission.etaSeconds !== null && data.mission.etaSeconds !== undefined) {
        appendRow(div, "ETA", data.mission.etaSeconds + "s");
      }
      if (data.mission.assignmentSummary) {
        appendRow(div, "Assignments", data.mission.assignmentSummary);
      }
    }
    return div;
  }

  function buildBasePopup(base) {
    const data = buildBasePopupData(base);
    const div = makeEl("div", "rq-map-popup");
    div.appendChild(makeEl("h3", "rq-popup-title", data.name));
    appendRow(div, "Base ID", data.id);
    if (!Number.isNaN(data.latitude) && !Number.isNaN(data.longitude)) {
      appendRow(
        div,
        "Coords",
        data.latitude.toFixed(4) + ", " + data.longitude.toFixed(4)
      );
    }
    appendRow(
      div,
      "Capacity",
      data.totalAvailable + "/" + data.totalUnits + " available (" + data.totalReserved + " reserved)"
    );
    if (data.lines.length > 0) {
      appendSectionTitle(div, "Resources");
      const list = makeEl("ul", "rq-popup-list");
      data.lines.forEach(function (line) {
        list.appendChild(makeEl("li", "", line));
      });
      div.appendChild(list);
    }
    return div;
  }

  function buildHazardPopup(hazard) {
    const data = buildHazardPopupData(hazard);
    const div = makeEl("div", "rq-map-popup");
    div.appendChild(makeEl("h3", "rq-popup-title", "Hazard: " + data.id));
    appendRow(div, "Type", formatLabel(data.type));
    appendRow(div, "Severity", String(data.severity).toUpperCase());
    appendRow(div, "Radius", data.radiusKm + " km");
    if (data.description) appendRow(div, "Description", data.description);
    if (data.startedAt) appendRow(div, "Started", formatTimestamp(data.startedAt));
    if (data.expectedEndAt) appendRow(div, "Expected End", formatTimestamp(data.expectedEndAt));
    return div;
  }

  function buildMissionPopup(mission) {
    const data = buildMissionPopupData(mission);
    const div = makeEl("div", "rq-map-popup");
    const heading =
      data.status === "in_progress"
        ? "Mission " + data.id + " (IN PROGRESS)"
        : "Mission " + data.id;
    div.appendChild(makeEl("h3", "rq-popup-title", heading));
    appendRow(div, "Status", String(data.status).toUpperCase());
    if (data.nearestBase) appendRow(div, "Base", data.nearestBase);
    if (data.etaSeconds !== null && data.etaSeconds !== undefined) {
      appendRow(div, "ETA", data.etaSeconds + "s");
    }
    appendRow(div, "Units", data.unitCount);
    if (data.inProgressAt) appendRow(div, "In Progress At", formatTimestamp(data.inProgressAt));
    if (data.lastTouchedAt) appendRow(div, "Last Touched", formatTimestamp(data.lastTouchedAt));
    if (data.effectiveTimeoutAt) {
      appendRow(
        div,
        "Timeout",
        formatTimestamp(data.effectiveTimeoutAt) +
          " (" +
          formatTimeoutCountdown(data.effectiveTimeoutAt) +
          ")"
      );
    }
    if (data.timeoutOverrideAt) {
      const extRow = makeEl("div", "rq-popup-row rq-extend-slot");
      extRow.appendChild(makeEl("span", "rq-popup-label", "Extended: "));
      extRow.appendChild(makeEl("span", "rq-popup-value", "Yes"));
      div.appendChild(extRow);
    }
    if (data.outcomeReason) appendRow(div, "Reason", data.outcomeReason);
    if (data.id) {
      const linkWrap = makeEl("div", "rq-popup-row");
      const link = makeEl("a", "", "View full timeline \u2192");
      link.href = "./history.html?mission=" + encodeURIComponent(data.id);
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      linkWrap.appendChild(link);
      div.appendChild(linkWrap);
    }
    return div;
  }

  function buildDispatchBlockedPopup(entry) {
    const div = makeEl("div", "rq-map-popup");
    const title = (entry.incident && entry.incident.title) || "Blocked Dispatch";
    div.appendChild(makeEl("h3", "rq-popup-title", "Blocked: " + title));
    if (entry.incident && entry.incident.id) appendRow(div, "Incident ID", entry.incident.id);
    const reasons =
      entry.dispatch && Array.isArray(entry.dispatch.reasons)
        ? entry.dispatch.reasons
        : [];
    if (reasons.length > 0) {
      appendSectionTitle(div, "Blocking Reasons");
      const list = makeEl("ul", "rq-popup-list");
      reasons.forEach(function (r) {
        list.appendChild(makeEl("li", "", r));
      });
      div.appendChild(list);
    }
    return div;
  }

  function loadLayerPrefs() {
    const prefs = Object.assign({}, DEFAULT_LAYERS);
    try {
      if (typeof localStorage === "undefined") return prefs;
      const raw = localStorage.getItem(LAYER_STORAGE_KEY);
      if (!raw) return prefs;
      const parsed = JSON.parse(raw);
      if (parsed && typeof parsed === "object") {
        Object.keys(DEFAULT_LAYERS).forEach(function (key) {
          if (typeof parsed[key] === "boolean") prefs[key] = parsed[key];
        });
      }
    } catch (_err) {
      // Ignore storage errors
    }
    return prefs;
  }

  function saveLayerPrefs(prefs) {
    try {
      if (typeof localStorage !== "undefined") {
        localStorage.setItem(LAYER_STORAGE_KEY, JSON.stringify(prefs));
      }
    } catch (_err) {
      // Ignore storage errors
    }
  }

  async function fetchJsonWithTimeout(url, timeoutMs) {
    const controller = new AbortController();
    const timer = setTimeout(function () {
      controller.abort();
    }, timeoutMs);
    try {
      const resp = await fetch(url, { signal: controller.signal });
      if (!resp.ok) {
        throw new Error("HTTP " + resp.status + " for " + url);
      }
      return await resp.json();
    } finally {
      clearTimeout(timer);
    }
  }

  // All 4 backend services enforce Query(le=200) on paginated list endpoints.
  async function fetchPagedItems(url, maxItems, timeoutMs, pageSize) {
    const cap = Math.max(1, Number(maxItems) || 200);
    const size = Math.min(200, Math.max(1, Number(pageSize) || 200));
    const collected = [];
    let offset = 0;
    while (collected.length < cap) {
      const limit = Math.min(size, cap - collected.length);
      const sep = url.indexOf("?") >= 0 ? "&" : "?";
      const page = await fetchJsonWithTimeout(
        url + sep + "limit=" + limit + "&offset=" + offset,
        timeoutMs
      );
      const rows = Array.isArray(page.items) ? page.items : [];
      collected.push.apply(collected, rows);
      const total = typeof page.total === "number" ? page.total : collected.length;
      if (rows.length < limit || collected.length >= total) {
        break;
      }
      offset += rows.length;
    }
    return { items: collected, total: collected.length };
  }

  function initMapView() {
    if (typeof document === "undefined") return null;
    const mapEl = document.getElementById("map");
    if (!mapEl) return null;

    if (typeof L === "undefined") {
      mapEl.textContent = "";
      const fallback = makeEl(
        "div",
        "rq-leaflet-fallback",
        "Map library failed to load — check network access to unpkg.com or self-host leaflet. See README for offline setup."
      );
      mapEl.appendChild(fallback);
      return null;
    }

    const cfg = resolveConfig();
    const layerPrefs = loadLayerPrefs();

    const map = L.map("map", {
      center: cfg.mapCenter,
      zoom: cfg.mapZoom,
      zoomControl: true,
    });

    L.tileLayer(cfg.tileUrl, {
      attribution: cfg.tileAttribution,
      maxZoom: 19,
    }).addTo(map);

    const layers = {
      bases: L.layerGroup(),
      hazards: L.layerGroup(),
      incidents: L.layerGroup(),
      missions: L.layerGroup(),
      dispatchBlocked: L.layerGroup(),
    };

    Object.keys(layers).forEach(function (key) {
      if (layerPrefs[key]) layers[key].addTo(map);
    });

    // Live cache synced by polling and WS push
    const liveIncidentsById = new Map();
    const extendCountCache = new Map();
    let focusApplied = false;
    const focusMissionId = (function () {
      try {
        return new URLSearchParams(window.location.search).get("focus") || "";
      } catch (_err) {
        return "";
      }
    })();
    let lastSnapshot = {
      incidents: [],
      triages: [],
      dispatches: [],
      missions: [],
      bases: [],
      hazards: [],
    };
    let ws = null;
    let wsState = "offline";
    let reconnectAttempt = 0;
    let reconnectTimer = null;
    let debounceRefreshTimer = null;
    let pollTimer = null;
    let serviceStatus = {
      s1: "unknown",
      s9: "unknown",
      s6: "unknown",
      s3: "unknown",
    };
    let lastRefreshAt = null;
    let destroyed = false;

    const layerPanel = document.getElementById("layerPanel");
    const healthBanner = document.getElementById("healthBanner");

    function renderLayerControls() {
      if (!layerPanel) return;
      layerPanel.textContent = "";
      layerPanel.appendChild(makeEl("div", "rq-panel-title", "Layers"));
      const defs = [
        { key: "bases", label: "Bases" },
        { key: "hazards", label: "Hazards" },
        { key: "incidents", label: "Incidents" },
        { key: "missions", label: "Missions" },
        { key: "dispatchBlocked", label: "Dispatch Blocked" },
      ];
      defs.forEach(function (def) {
        const label = makeEl("label", "rq-layer-toggle");
        const checkbox = document.createElement("input");
        checkbox.type = "checkbox";
        checkbox.checked = Boolean(layerPrefs[def.key]);
        checkbox.dataset.layer = def.key;
        checkbox.addEventListener("change", function () {
          layerPrefs[def.key] = checkbox.checked;
          if (checkbox.checked) {
            layers[def.key].addTo(map);
          } else {
            map.removeLayer(layers[def.key]);
          }
          saveLayerPrefs(layerPrefs);
        });
        label.appendChild(checkbox);
        label.appendChild(makeEl("span", "", def.label));
        layerPanel.appendChild(label);
      });
    }

    function renderHealthBanner() {
      if (!healthBanner) return;
      healthBanner.textContent = "";

      const unreachable = [];
      ["s1", "s9", "s6", "s3"].forEach(function (svc) {
        if (serviceStatus[svc] === "unreachable") {
          unreachable.push(svc.toUpperCase());
        }
      });

      const isWarn = unreachable.length > 0 || wsState !== "live";
      healthBanner.className = isWarn
        ? "rq-health-banner rq-banner-warn"
        : "rq-health-banner rq-banner-ok";

      const topRow = makeEl("div", "rq-health-top");
      const dot = makeEl(
        "span",
        "rq-ws-dot " +
          (wsState === "live"
            ? "rq-dot-live"
            : wsState === "reconnecting"
              ? "rq-dot-warn"
              : "rq-dot-off")
      );
      topRow.appendChild(dot);
      const wsLabel =
        wsState === "live"
          ? "Live"
          : wsState === "reconnecting"
            ? "Reconnecting\u2026"
            : "Offline";
      topRow.appendChild(makeEl("strong", "", "WS: " + wsLabel));
      healthBanner.appendChild(topRow);

      const svcRow = makeEl("div", "rq-health-services");
      ["s1", "s9", "s6", "s3"].forEach(function (svc) {
        const st = serviceStatus[svc];
        const cls =
          st === "ok"
            ? "rq-svc-pill rq-svc-ok"
            : st === "unreachable"
              ? "rq-svc-pill rq-svc-bad"
              : "rq-svc-pill";
        svcRow.appendChild(makeEl("span", cls, svc.toUpperCase() + ": " + st));
      });
      healthBanner.appendChild(svcRow);

      if (unreachable.length > 0) {
        healthBanner.appendChild(
          makeEl(
            "div",
            "rq-health-warn-msg",
            unreachable.join(", ") + " unreachable — showing available data"
          )
        );
      }

      if (lastRefreshAt) {
        healthBanner.appendChild(
          makeEl("div", "rq-health-time", "Updated: " + formatTimestamp(lastRefreshAt))
        );
      }
    }

    function renderLayers() {
      layers.bases.clearLayers();
      layers.hazards.clearLayers();
      layers.incidents.clearLayers();
      layers.missions.clearLayers();
      layers.dispatchBlocked.clearLayers();

      // Bases
      lastSnapshot.bases.forEach(function (base) {
        const lat = Number(base.latitude);
        const lon = Number(base.longitude);
        if (Number.isNaN(lat) || Number.isNaN(lon)) return;
        const marker = L.circleMarker([lat, lon], {
          radius: 10,
          fillColor: "#3b82f6",
          fillOpacity: 0.9,
          color: "#ffffff",
          weight: 2,
        });
        marker.bindTooltip(String(base.name || base.id || "Base"), {
          direction: "top",
          offset: [0, -8],
        });
        marker.bindPopup(buildBasePopup(base));
        marker.addTo(layers.bases);
      });

      // Hazards
      lastSnapshot.hazards.forEach(function (hz) {
        const lat = Number(hz.latitude);
        const lon = Number(hz.longitude);
        const radiusMeters = (Number(hz.radius_km) || 0) * 1000;
        if (Number.isNaN(lat) || Number.isNaN(lon)) return;
        const color = severityColor(hz.severity);
        const circle = L.circle([lat, lon], {
          radius: radiusMeters,
          color: color,
          weight: 2,
          opacity: 0.8,
          fillColor: color,
          fillOpacity: 0.25,
        });
        circle.bindPopup(buildHazardPopup(hz));
        circle.addTo(layers.hazards);
      });

      // Merge polled incidents with any WS-pushed incidents not yet returned by REST
      const mergedIncidentsMap = new Map();
      lastSnapshot.incidents.forEach(function (inc) {
        if (inc && inc.id) mergedIncidentsMap.set(inc.id, inc);
      });
      liveIncidentsById.forEach(function (inc, id) {
        if (!mergedIncidentsMap.has(id)) mergedIncidentsMap.set(id, inc);
      });
      const mergedIncidents = Array.from(mergedIncidentsMap.values());

      const byIncidentId = joinPipelineData(
        mergedIncidents,
        lastSnapshot.triages,
        lastSnapshot.dispatches,
        lastSnapshot.missions
      );

      // Incidents + Dispatch Blocked markers
      byIncidentId.forEach(function (entry) {
        const inc = entry.incident;
        const lat = Number(inc.latitude);
        const lon = Number(inc.longitude);
        if (Number.isNaN(lat) || Number.isNaN(lon)) return;
        const color = triageColor(
          entry.triage && entry.triage.triage_level,
          inc.severity
        );
        const marker = L.circleMarker([lat, lon], {
          radius: 8,
          fillColor: color,
          fillOpacity: 0.92,
          color: "#ffffff",
          weight: 2,
        });
        marker.bindTooltip(String(inc.title || inc.incident_type || "Incident"), {
          direction: "top",
          offset: [0, -6],
        });
        marker.bindPopup(buildIncidentPopup(entry));
        marker.addTo(layers.incidents);

        if (entry.dispatch && entry.dispatch.decision === "blocked") {
          const icon = L.divIcon({
            className: "rq-blocked-icon",
            html: "\u2715",
            iconSize: [18, 18],
            iconAnchor: [9, 9],
          });
          const blockedMarker = L.marker([lat, lon], { icon: icon, zIndexOffset: 200 });
          blockedMarker.bindPopup(buildDispatchBlockedPopup(entry));
          blockedMarker.addTo(layers.dispatchBlocked);
        }
      });

      // Missions polylines
      const basesById = new Map();
      lastSnapshot.bases.forEach(function (b) {
        if (b && b.id) basesById.set(b.id, b);
      });

      lastSnapshot.missions.forEach(function (mission) {
        if (!mission || mission.status === "rejected") return;
        const entry = byIncidentId.get(mission.incident_id) || {};
        const style = missionStyle(
          mission.status,
          entry.triage && entry.triage.triage_level,
          entry.incident && entry.incident.severity
        );
        if (!style) return;

        let coords = [];
        if (Array.isArray(mission.waypoints) && mission.waypoints.length >= 2) {
          coords = mission.waypoints
            .map(function (wp) {
              const wLat = Number(wp.latitude !== undefined ? wp.latitude : wp.lat);
              const wLon = Number(wp.longitude !== undefined ? wp.longitude : wp.lon);
              if (Number.isNaN(wLat) || Number.isNaN(wLon)) return null;
              return [wLat, wLon];
            })
            .filter(Boolean);
        }
        if (coords.length < 2) {
          const base = basesById.get(mission.nearest_base);
          const inc = entry.incident;
          if (base && inc) {
            coords = [
              [Number(base.latitude), Number(base.longitude)],
              [Number(inc.latitude), Number(inc.longitude)],
            ];
          }
        }
        if (coords.length < 2) return;

        const polyOpts = {
          color: style.color,
          weight: style.weight,
          opacity: style.opacity,
        };
        if (style.dashArray) polyOpts.dashArray = style.dashArray;
        const line = L.polyline(coords, polyOpts);
        const popupEl = buildMissionPopup(mission);
        line.bindPopup(popupEl);
        if (mission.timeout_override_at) {
          line.on("popupopen", function () {
            const slot = popupEl.querySelector(".rq-extend-slot .rq-popup-value");
            if (!slot) return;
            if (extendCountCache.has(mission.id)) {
              slot.textContent = "Yes (" + extendCountCache.get(mission.id) + " extend(s))";
              return;
            }
            fetchJsonWithTimeout(
              cfg.s3ApiBase +
                "/api/v1/missions/" +
                encodeURIComponent(mission.id) +
                "/events?event_type=extended",
              10000
            )
              .then(function (evData) {
                const count = typeof evData.total === "number" ? evData.total : 0;
                extendCountCache.set(mission.id, count);
                slot.textContent = "Yes (" + count + " extend(s))";
              })
              .catch(function () {
                // Non-fatal: keep base "Yes" label
              });
          });
        }
        line.addTo(layers.missions);

        if (focusMissionId && !focusApplied && mission.id === focusMissionId) {
          focusApplied = true;
          map.fitBounds(L.latLngBounds(coords), { padding: [50, 50], maxZoom: 12 });
          line.setStyle({ weight: 7 });
          setTimeout(function () {
            line.setStyle({ weight: style.weight });
          }, 3000);
        }
      });
    }

    async function refreshAll() {
      if (destroyed) return;
      const timeoutMs = Number(cfg.fetchTimeoutMs) || 30000;
      const results = await Promise.allSettled([
        fetchPagedItems(cfg.s1ApiBase + "/api/v1/incidents", cfg.maxIncidents, timeoutMs),
        fetchPagedItems(cfg.s9ApiBase + "/api/v1/triage", 500, timeoutMs),
        fetchPagedItems(cfg.s6ApiBase + "/api/v1/dispatch", 500, timeoutMs),
        fetchPagedItems(cfg.s3ApiBase + "/api/v1/missions", cfg.maxMissions, timeoutMs),
        fetchJsonWithTimeout(cfg.s6ApiBase + "/api/v1/bases", timeoutMs),
        fetchJsonWithTimeout(cfg.s6ApiBase + "/api/v1/hazards?active_only=true", timeoutMs),
      ]);

      const incRes = results[0];
      const triRes = results[1];
      const dispRes = results[2];
      const misRes = results[3];
      const baseRes = results[4];
      const hzRes = results[5];

      if (incRes.status === "fulfilled") {
        lastSnapshot.incidents = Array.isArray(incRes.value.items) ? incRes.value.items : [];
        // Reconcile WS buffer once REST contains those IDs
        lastSnapshot.incidents.forEach(function (i) {
          if (i && i.id) liveIncidentsById.delete(i.id);
        });
        serviceStatus.s1 = "ok";
      } else {
        serviceStatus.s1 = "unreachable";
        console.warn("S1 unreachable:", incRes.reason);
      }

      if (triRes.status === "fulfilled") {
        lastSnapshot.triages = Array.isArray(triRes.value.items) ? triRes.value.items : [];
        serviceStatus.s9 = "ok";
      } else {
        serviceStatus.s9 = "unreachable";
        console.warn("S9 unreachable:", triRes.reason);
      }

      const s6Ok =
        dispRes.status === "fulfilled" &&
        baseRes.status === "fulfilled" &&
        hzRes.status === "fulfilled";
      if (dispRes.status === "fulfilled") {
        lastSnapshot.dispatches = Array.isArray(dispRes.value.items) ? dispRes.value.items : [];
      } else {
        console.warn("S6 dispatch unreachable:", dispRes.reason);
      }
      if (baseRes.status === "fulfilled") {
        lastSnapshot.bases = Array.isArray(baseRes.value.items) ? baseRes.value.items : [];
      } else {
        console.warn("S6 bases unreachable:", baseRes.reason);
      }
      if (hzRes.status === "fulfilled") {
        lastSnapshot.hazards = Array.isArray(hzRes.value.items) ? hzRes.value.items : [];
      } else {
        console.warn("S6 hazards unreachable:", hzRes.reason);
      }
      serviceStatus.s6 = s6Ok ? "ok" : "unreachable";

      if (misRes.status === "fulfilled") {
        lastSnapshot.missions = Array.isArray(misRes.value.items) ? misRes.value.items : [];
        serviceStatus.s3 = "ok";
      } else {
        serviceStatus.s3 = "unreachable";
        console.warn("S3 unreachable:", misRes.reason);
      }

      lastRefreshAt = new Date().toISOString();
      renderLayers();
      renderHealthBanner();
    }

    function scheduleDebouncedRefresh() {
      if (destroyed) return;
      if (debounceRefreshTimer !== null) clearTimeout(debounceRefreshTimer);
      debounceRefreshTimer = setTimeout(function () {
        debounceRefreshTimer = null;
        refreshAll();
      }, 2000);
    }

    function scheduleReconnect() {
      if (destroyed || reconnectTimer !== null) return;
      const delaySec = backoffSequence(reconnectAttempt);
      reconnectAttempt += 1;
      wsState = "reconnecting";
      renderHealthBanner();
      reconnectTimer = setTimeout(function () {
        reconnectTimer = null;
        connectWebSocket();
      }, delaySec * 1000);
    }

    function connectWebSocket() {
      if (destroyed) return;
      try {
        ws = new WebSocket(cfg.s1WsUrl);
      } catch (_err) {
        scheduleReconnect();
        return;
      }

      ws.addEventListener("open", function () {
        wsState = "live";
        reconnectAttempt = 0;
        renderHealthBanner();
      });

      ws.addEventListener("message", function (event) {
        try {
          const msg = JSON.parse(event.data);
          if (msg && msg.event === "incident.ingested" && msg.data && msg.data.id) {
            liveIncidentsById.set(msg.data.id, msg.data);
            renderLayers();
            scheduleDebouncedRefresh();
          }
        } catch (_err) {
          // Ignore malformed frame
        }
      });

      ws.addEventListener("close", function () {
        if (!destroyed) scheduleReconnect();
      });

      ws.addEventListener("error", function () {
        // Let close handler trigger exponential backoff reconnect
      });
    }

    renderLayerControls();
    renderHealthBanner();
    refreshAll();
    connectWebSocket();
    pollTimer = setInterval(refreshAll, Number(cfg.refreshMs) || 5000);

    return {
      map: map,
      refreshAll: refreshAll,
      destroy: function () {
        destroyed = true;
        if (pollTimer !== null) clearInterval(pollTimer);
        if (reconnectTimer !== null) clearTimeout(reconnectTimer);
        if (debounceRefreshTimer !== null) clearTimeout(debounceRefreshTimer);
        if (ws) ws.close();
        map.remove();
      },
    };
  }

  const exported = {
    SEVERITY_COLORS: SEVERITY_COLORS,
    DEFAULT_MAP_CONFIG: DEFAULT_MAP_CONFIG,
    LAYER_STORAGE_KEY: LAYER_STORAGE_KEY,
    resolveConfig: resolveConfig,
    severityColor: severityColor,
    triageColor: triageColor,
    missionStyle: missionStyle,
    backoffSequence: backoffSequence,
    joinPipelineData: joinPipelineData,
    fetchPagedItems: fetchPagedItems,
    buildIncidentPopupData: buildIncidentPopupData,
    buildBasePopupData: buildBasePopupData,
    buildHazardPopupData: buildHazardPopupData,
    buildMissionPopupData: buildMissionPopupData,
    formatTimeoutCountdown: formatTimeoutCountdown,
    buildIncidentPopup: buildIncidentPopup,
    buildBasePopup: buildBasePopup,
    buildHazardPopup: buildHazardPopup,
    buildMissionPopup: buildMissionPopup,
    buildDispatchBlockedPopup: buildDispatchBlockedPopup,
    initMapView: initMapView,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = exported;
  }

  if (typeof root !== "undefined") {
    root.ResQMapView = exported;
    if (typeof document !== "undefined") {
      if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", initMapView);
      } else {
        initMapView();
      }
    }
  }
})(typeof globalThis !== "undefined" ? globalThis : this);

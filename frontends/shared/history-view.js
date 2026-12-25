/**
 * ResQAnBeeX Mission History & Timeline View (vanilla JS, zero build step)
 *
 * Security:
 *   - All untrusted text is rendered strictly via document.createElement and textContent.
 */
(function (root) {
  "use strict";

  const DEFAULT_HISTORY_CONFIG = Object.freeze({
    s3ApiBase: "http://localhost:18003",
    s6ApiBase: "http://localhost:18006",
    s1ApiBase: "http://localhost:18001",
    refreshMs: 30000,
    mapUrl: "/shared/map.html",
    maxMissions: 500,
    fetchTimeoutMs: 15000,
  });

  const FILTERS_STORAGE_KEY = "history_filters_v1";
  const SELECTED_STORAGE_KEY = "history_selected_mission_v1";

  const STATUS_COLORS = Object.freeze({
    assigned: "#64748b",
    in_progress: "#3b82f6",
    completed: "#22c55e",
    aborted: "#ef4444",
    rejected: "#6b7280",
  });

  const ACTOR_COLORS = Object.freeze({
    pipeline: "#64748b",
    operator: "#2563eb",
    sweeper: "#f97316",
  });

  const EVENT_ICONS = Object.freeze({
    assigned: "\uD83D\uDCE6",
    rejected: "\u26D4",
    in_progress: "\u25B6\uFE0F",
    touched: "\uD83D\uDC93",
    extended: "\u23F1\uFE0F",
    completed: "\u2705",
    aborted: "\uD83D\uDED1",
  });

  function resolveConfig(overrideConfig) {
    const winCfg =
      overrideConfig || (typeof window !== "undefined" && window.HISTORY_CONFIG) || {};
    const merged = Object.assign({}, DEFAULT_HISTORY_CONFIG, winCfg);
    merged.s3ApiBase = String(merged.s3ApiBase).replace(/\/+$/, "");
    merged.s6ApiBase = String(merged.s6ApiBase).replace(/\/+$/, "");
    merged.s1ApiBase = String(merged.s1ApiBase).replace(/\/+$/, "");
    return merged;
  }

  function statusColor(status) {
    if (typeof status !== "string") return STATUS_COLORS.rejected;
    const key = status.trim().toLowerCase();
    return Object.prototype.hasOwnProperty.call(STATUS_COLORS, key)
      ? STATUS_COLORS[key]
      : STATUS_COLORS.rejected;
  }

  function actorBadgeColor(actor) {
    if (typeof actor !== "string") return ACTOR_COLORS.pipeline;
    const key = actor.trim().toLowerCase();
    return Object.prototype.hasOwnProperty.call(ACTOR_COLORS, key)
      ? ACTOR_COLORS[key]
      : ACTOR_COLORS.pipeline;
  }

  function formatRelativeTime(isoDate, nowMs) {
    if (!isoDate) return "\u2014";
    const ts = Date.parse(isoDate);
    if (Number.isNaN(ts)) return String(isoDate);
    const ref = typeof nowMs === "number" ? nowMs : Date.now();
    const diffSec = Math.max(0, Math.floor((ref - ts) / 1000));
    if (diffSec < 60) return diffSec < 5 ? "just now" : diffSec + "s ago";
    const diffMin = Math.floor(diffSec / 60);
    if (diffMin < 60) return diffMin + "m ago";
    const diffHr = Math.floor(diffMin / 60);
    if (diffHr < 24) return diffHr + "h ago";
    const diffDays = Math.floor(diffHr / 24);
    return diffDays + "d ago";
  }

  function formatDuration(startIso, endIso) {
    if (!startIso) return "\u2014";
    if (!endIso) return "in progress";
    const startTs = Date.parse(startIso);
    const endTs = Date.parse(endIso);
    if (Number.isNaN(startTs) || Number.isNaN(endTs)) return "\u2014";
    const totalMin = Math.floor(Math.max(0, endTs - startTs) / 60000);
    if (totalMin < 1) return "< 1m";
    const hours = Math.floor(totalMin / 60);
    const mins = totalMin % 60;
    if (hours === 0) return mins + "m";
    return mins > 0 ? hours + "h " + mins + "m" : hours + "h";
  }

  function formatTimestamp(isoDate) {
    if (!isoDate) return "\u2014";
    const dt = new Date(isoDate);
    if (Number.isNaN(dt.getTime())) return String(isoDate);
    return dt.toISOString().replace("T", " ").slice(0, 19) + " UTC";
  }

  function filterMissions(missions, filters) {
    const list = Array.isArray(missions) ? missions : [];
    const f = filters || {};
    const statusFilter = String(f.status || "all").trim().toLowerCase();
    const incidentQuery = String(f.incident_id || "").trim().toLowerCase();
    const baseFilter = String(f.base_id || "all").trim();
    const timeRange = String(f.time_range || "all").trim();
    const nowMs = typeof f.nowMs === "number" ? f.nowMs : Date.now();

    let minTs = null;
    if (timeRange === "15m") minTs = nowMs - 15 * 60 * 1000;
    else if (timeRange === "1h") minTs = nowMs - 60 * 60 * 1000;
    else if (timeRange === "24h") minTs = nowMs - 24 * 60 * 60 * 1000;

    return list.filter(function (m) {
      if (!m) return false;
      if (statusFilter && statusFilter !== "all") {
        if (String(m.status || "").toLowerCase() !== statusFilter) return false;
      }
      if (incidentQuery) {
        if (String(m.incident_id || "").toLowerCase().indexOf(incidentQuery) === -1) {
          return false;
        }
      }
      if (baseFilter && baseFilter !== "all") {
        if (String(m.nearest_base || "") !== baseFilter) return false;
      }
      if (minTs !== null) {
        const ts = Date.parse(m.assigned_at || m.created_at || "");
        if (Number.isNaN(ts) || ts < minTs) return false;
      }
      return true;
    });
  }

  function buildEventRow(event) {
    const ev = event || {};
    const eventType = String(ev.event_type || "unknown");
    const actor = String(ev.actor || "pipeline");
    const data = ev.event_data && typeof ev.event_data === "object" ? ev.event_data : {};
    const pairs = Object.keys(data)
      .sort()
      .map(function (k) {
        const val = data[k];
        return {
          key: k,
          value: val === null || val === undefined ? "null" : String(val),
        };
      });
    return {
      id: ev.id || "",
      eventType: eventType,
      actor: actor,
      actorColor: actorBadgeColor(actor),
      icon: EVENT_ICONS[eventType] || "\u2022",
      createdAt: ev.created_at || "",
      summaryPairs: pairs,
    };
  }

  function makeEl(tag, className, text) {
    const el = document.createElement(tag);
    if (className) el.className = className;
    if (text !== undefined && text !== null) el.textContent = String(text);
    return el;
  }

  function shortId(id) {
    const s = String(id || "");
    return s.length > 8 ? s.slice(0, 8) : s || "\u2014";
  }

  async function fetchJson(url, timeoutMs) {
    const controller = new AbortController();
    const timer = setTimeout(function () {
      controller.abort();
    }, timeoutMs);
    try {
      const resp = await fetch(url, { signal: controller.signal });
      if (!resp.ok) throw new Error("HTTP " + resp.status);
      return await resp.json();
    } finally {
      clearTimeout(timer);
    }
  }

  async function fetchPaged(baseUrl, maxItems, timeoutMs) {
    const cap = Math.max(1, Number(maxItems) || 200);
    const items = [];
    let offset = 0;
    while (items.length < cap) {
      const limit = Math.min(200, cap - items.length);
      const sep = baseUrl.indexOf("?") >= 0 ? "&" : "?";
      const page = await fetchJson(baseUrl + sep + "limit=" + limit + "&offset=" + offset, timeoutMs);
      const rows = Array.isArray(page.items) ? page.items : [];
      items.push.apply(items, rows);
      const total = typeof page.total === "number" ? page.total : items.length;
      if (rows.length < limit || items.length >= total) break;
      offset += rows.length;
    }
    return items;
  }

  function loadFilters() {
    const defaults = { status: "all", incident_id: "", base_id: "all", time_range: "all" };
    try {
      if (typeof localStorage === "undefined") return defaults;
      const raw = localStorage.getItem(FILTERS_STORAGE_KEY);
      if (!raw) return defaults;
      const parsed = JSON.parse(raw);
      return Object.assign({}, defaults, parsed && typeof parsed === "object" ? parsed : {});
    } catch (_err) {
      return defaults;
    }
  }

  function saveFilters(filters) {
    try {
      if (typeof localStorage !== "undefined") {
        localStorage.setItem(FILTERS_STORAGE_KEY, JSON.stringify(filters));
      }
    } catch (_err) {
      // Ignore storage error
    }
  }

  function loadSelectedMission() {
    try {
      const params = new URLSearchParams(window.location.search);
      const fromUrl = params.get("mission");
      if (fromUrl) return fromUrl;
      if (typeof localStorage !== "undefined") {
        return localStorage.getItem(SELECTED_STORAGE_KEY) || "";
      }
    } catch (_err) {
      // Ignore
    }
    return "";
  }

  function saveSelectedMission(missionId) {
    try {
      if (typeof localStorage !== "undefined") {
        if (missionId) localStorage.setItem(SELECTED_STORAGE_KEY, missionId);
        else localStorage.removeItem(SELECTED_STORAGE_KEY);
      }
    } catch (_err) {
      // Ignore
    }
  }

  function initHistoryView() {
    if (typeof document === "undefined") return null;
    const tbody = document.getElementById("historyTableBody");
    if (!tbody) return null;

    const cfg = resolveConfig();
    let missions = [];
    let incidentTypesById = new Map();
    let bases = [];
    let filters = loadFilters();
    let selectedMissionId = loadSelectedMission();
    let refreshTimer = null;

    const statusSelect = document.getElementById("filterStatus");
    const incidentInput = document.getElementById("filterIncident");
    const baseSelect = document.getElementById("filterBase");
    const rangeSelect = document.getElementById("filterRange");
    const clearBtn = document.getElementById("clearFiltersBtn");
    const refreshBtn = document.getElementById("refreshBtn");
    const healthBadge = document.getElementById("serviceHealth");
    const resultCount = document.getElementById("resultCount");
    const detailPanel = document.getElementById("detailPanel");
    const detailBody = document.getElementById("detailBody");
    const closeDetailBtn = document.getElementById("closeDetailBtn");

    function syncFilterInputs() {
      if (statusSelect) statusSelect.value = filters.status;
      if (incidentInput) incidentInput.value = filters.incident_id;
      if (baseSelect) baseSelect.value = filters.base_id;
      if (rangeSelect) rangeSelect.value = filters.time_range;
    }

    function populateBasesDropdown() {
      if (!baseSelect) return;
      const prev = filters.base_id;
      baseSelect.textContent = "";
      const allOpt = document.createElement("option");
      allOpt.value = "all";
      allOpt.textContent = "All bases";
      baseSelect.appendChild(allOpt);
      bases.forEach(function (b) {
        const opt = document.createElement("option");
        opt.value = b.id;
        opt.textContent = b.id + (b.name ? " (" + b.name + ")" : "");
        baseSelect.appendChild(opt);
      });
      baseSelect.value = prev;
    }

    function renderTable() {
      tbody.textContent = "";
      const filtered = filterMissions(missions, filters);
      if (resultCount) resultCount.textContent = filtered.length + " mission(s)";

      if (filtered.length === 0) {
        const tr = document.createElement("tr");
        const td = makeEl("td", "rq-empty-cell", "No missions match the current filters.");
        td.colSpan = 8;
        tr.appendChild(td);
        tbody.appendChild(tr);
        return;
      }

      filtered.forEach(function (m) {
        const tr = document.createElement("tr");
        if (m.id === selectedMissionId) tr.className = "rq-row-selected";

        const idCell = makeEl("td", "rq-mono", shortId(m.id));
        idCell.title = m.id || "";
        tr.appendChild(idCell);

        const statusTd = document.createElement("td");
        const badge = makeEl("span", "rq-status-badge", String(m.status || "").toUpperCase());
        badge.style.backgroundColor = statusColor(m.status);
        statusTd.appendChild(badge);
        tr.appendChild(statusTd);

        const incTd = makeEl("td", "rq-mono", shortId(m.incident_id));
        incTd.title = m.incident_id || "";
        tr.appendChild(incTd);

        const incType = incidentTypesById.get(m.incident_id) || "\u2014";
        tr.appendChild(makeEl("td", "", String(incType).replace(/_/g, " ")));
        tr.appendChild(makeEl("td", "", m.nearest_base || "\u2014"));

        const assignedTd = makeEl("td", "", formatRelativeTime(m.assigned_at || m.created_at));
        assignedTd.title = formatTimestamp(m.assigned_at || m.created_at);
        tr.appendChild(assignedTd);

        const endIso = m.completed_at || m.aborted_at || m.rejected_at || null;
        tr.appendChild(makeEl("td", "", formatDuration(m.assigned_at || m.created_at, endIso)));

        const actionTd = document.createElement("td");
        const btn = makeEl("button", "rq-timeline-btn", "Timeline");
        btn.type = "button";
        btn.addEventListener("click", function () {
          openTimeline(m.id);
        });
        actionTd.appendChild(btn);
        tr.appendChild(actionTd);
        tbody.appendChild(tr);
      });
    }

    async function openTimeline(missionId) {
      selectedMissionId = missionId;
      saveSelectedMission(missionId);
      renderTable();
      if (!detailPanel || !detailBody) return;
      detailPanel.hidden = false;
      detailBody.textContent = "";

      const mission = missions.find(function (m) {
        return m.id === missionId;
      });
      if (!mission) {
        detailBody.appendChild(makeEl("div", "rq-detail-muted", "Loading mission details\u2026"));
        return;
      }

      const mapLink = makeEl("a", "rq-map-link", "View on map \u2192");
      mapLink.href = cfg.mapUrl + "?focus=" + encodeURIComponent(mission.id);
      mapLink.target = "_blank";
      mapLink.rel = "noopener noreferrer";
      detailBody.appendChild(mapLink);

      const meta = makeEl("div", "rq-detail-meta");
      [
        ["Mission ID", mission.id],
        ["Status", String(mission.status || "").toUpperCase()],
        ["Incident ID", mission.incident_id],
        ["Base", mission.nearest_base || "\u2014"],
        ["Assigned", formatTimestamp(mission.assigned_at)],
        ["In Progress", formatTimestamp(mission.in_progress_at)],
        ["Last Touched", formatTimestamp(mission.last_touched_at)],
        ["Timeout Override", formatTimestamp(mission.timeout_override_at)],
        ["Effective Timeout", formatTimestamp(mission.effective_timeout_at)],
        ["Completed", formatTimestamp(mission.completed_at)],
        ["Aborted", formatTimestamp(mission.aborted_at)],
        ["Reason", mission.completion_reason || mission.abort_reason || mission.outcome_reason || "\u2014"],
      ].forEach(function (pair) {
        const row = makeEl("div", "rq-meta-row");
        row.appendChild(makeEl("span", "rq-meta-label", pair[0] + ": "));
        row.appendChild(makeEl("span", "rq-meta-val", pair[1]));
        meta.appendChild(row);
      });
      detailBody.appendChild(meta);

      const timelineHeading = makeEl("h3", "rq-timeline-heading", "Audit Timeline");
      detailBody.appendChild(timelineHeading);
      const listEl = makeEl("div", "rq-timeline-list");
      listEl.appendChild(makeEl("div", "rq-detail-muted", "Loading events\u2026"));
      detailBody.appendChild(listEl);

      try {
        const evResp = await fetchJson(
          cfg.s3ApiBase + "/api/v1/missions/" + encodeURIComponent(mission.id) + "/events?limit=500",
          cfg.fetchTimeoutMs
        );
        listEl.textContent = "";
        const items = Array.isArray(evResp.items) ? evResp.items : [];
        if (items.length === 0) {
          listEl.appendChild(makeEl("div", "rq-detail-muted", "No audit events recorded."));
          return;
        }
        items.forEach(function (ev) {
          const row = buildEventRow(ev);
          const card = makeEl("div", "rq-event-item");
          const top = makeEl("div", "rq-event-top");
          top.appendChild(makeEl("span", "rq-event-icon", row.icon));
          top.appendChild(makeEl("strong", "rq-event-type", row.eventType));
          const actorBadge = makeEl("span", "rq-actor-badge", row.actor);
          actorBadge.style.backgroundColor = row.actorColor;
          top.appendChild(actorBadge);
          card.appendChild(top);
          card.appendChild(makeEl("div", "rq-event-time", formatTimestamp(row.createdAt)));
          if (row.summaryPairs.length > 0) {
            const dataEl = makeEl("div", "rq-event-data");
            row.summaryPairs.forEach(function (p) {
              dataEl.appendChild(makeEl("div", "", p.key + ": " + p.value));
            });
            card.appendChild(dataEl);
          }
          listEl.appendChild(card);
        });
      } catch (_err) {
        listEl.textContent = "";
        listEl.appendChild(makeEl("div", "rq-detail-error", "Failed to load mission events."));
      }
    }

    async function refreshAll() {
      const results = await Promise.allSettled([
        fetchPaged(cfg.s3ApiBase + "/api/v1/missions", cfg.maxMissions, cfg.fetchTimeoutMs),
        fetchJson(cfg.s6ApiBase + "/api/v1/bases", cfg.fetchTimeoutMs),
        fetchPaged(cfg.s1ApiBase + "/api/v1/incidents", 500, cfg.fetchTimeoutMs),
      ]);

      let s3Ok = false;
      if (results[0].status === "fulfilled") {
        missions = results[0].value;
        s3Ok = true;
      }
      if (results[1].status === "fulfilled" && Array.isArray(results[1].value.items)) {
        bases = results[1].value.items;
        populateBasesDropdown();
      }
      if (results[2].status === "fulfilled") {
        incidentTypesById = new Map();
        results[2].value.forEach(function (inc) {
          if (inc && inc.id) incidentTypesById.set(inc.id, inc.incident_type || "");
        });
      }

      if (healthBadge) {
        healthBadge.textContent = s3Ok ? "S3: Live" : "S3: Unreachable";
        healthBadge.className = s3Ok
          ? "rq-health-pill rq-pill-ok"
          : "rq-health-pill rq-pill-bad";
      }

      renderTable();
      if (selectedMissionId) {
        openTimeline(selectedMissionId);
      }
    }

    function onFilterChange() {
      filters = {
        status: statusSelect ? statusSelect.value : "all",
        incident_id: incidentInput ? incidentInput.value : "",
        base_id: baseSelect ? baseSelect.value : "all",
        time_range: rangeSelect ? rangeSelect.value : "all",
      };
      saveFilters(filters);
      renderTable();
    }

    if (statusSelect) statusSelect.addEventListener("change", onFilterChange);
    if (incidentInput) incidentInput.addEventListener("input", onFilterChange);
    if (baseSelect) baseSelect.addEventListener("change", onFilterChange);
    if (rangeSelect) rangeSelect.addEventListener("change", onFilterChange);
    if (clearBtn) {
      clearBtn.addEventListener("click", function () {
        filters = { status: "all", incident_id: "", base_id: "all", time_range: "all" };
        saveFilters(filters);
        syncFilterInputs();
        renderTable();
      });
    }
    if (refreshBtn) refreshBtn.addEventListener("click", refreshAll);
    if (closeDetailBtn) {
      closeDetailBtn.addEventListener("click", function () {
        selectedMissionId = "";
        saveSelectedMission("");
        if (detailPanel) detailPanel.hidden = true;
        renderTable();
      });
    }

    syncFilterInputs();
    refreshAll();
    refreshTimer = setInterval(refreshAll, Number(cfg.refreshMs) || 30000);

    return {
      refreshAll: refreshAll,
      destroy: function () {
        if (refreshTimer !== null) clearInterval(refreshTimer);
      },
    };
  }

  const exported = {
    DEFAULT_HISTORY_CONFIG: DEFAULT_HISTORY_CONFIG,
    FILTERS_STORAGE_KEY: FILTERS_STORAGE_KEY,
    SELECTED_STORAGE_KEY: SELECTED_STORAGE_KEY,
    STATUS_COLORS: STATUS_COLORS,
    ACTOR_COLORS: ACTOR_COLORS,
    resolveConfig: resolveConfig,
    statusColor: statusColor,
    actorBadgeColor: actorBadgeColor,
    formatRelativeTime: formatRelativeTime,
    formatDuration: formatDuration,
    filterMissions: filterMissions,
    buildEventRow: buildEventRow,
    initHistoryView: initHistoryView,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = exported;
  }
  if (typeof root !== "undefined") {
    root.ResQHistoryView = exported;
    if (typeof document !== "undefined") {
      if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", initHistoryView);
      } else {
        initHistoryView();
      }
    }
  }
})(typeof globalThis !== "undefined" ? globalThis : this);

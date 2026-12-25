/**
 * ResQAnBeeX S1 Incident Intake & Live Feed Widget (shared vanilla JS, zero build step)
 *
 * Configuration (checked in order):
 *   1. window.S1_CONFIG = { apiBase, apiKey, wsUrl? }
 *   2. HTML <meta> tags:
 *        <meta name="s1-api-base" content="http://localhost:18001">
 *        <meta name="s1-api-key" content="dev-key-change-me">
 *   3. Local defaults: apiBase="http://localhost:18001", apiKey="dev-key-change-me"
 *      wsUrl defaults to apiBase.replace(/^http/, "ws") + "/ws/incidents".
 *
 * Backend contract (services/s1-incident-intake/app/schemas.py & ws_manager.py):
 *   - POST /api/v1/incidents (header: X-API-Key) accepts flat latitude/longitude and
 *     returns flat IncidentOut JSON (no wrapper). extra="forbid", so optional
 *     affected_people_estimate is placed inside metadata_json.
 *   - WS /ws/incidents emits { event: "incident.ingested", data: <IncidentOut> }.
 *
 * Security:
 *   - All untrusted incident text is rendered strictly via textContent (never innerHTML).
 *   - Incident payloads are never passed to console.log.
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

  // Keys from services/s1-incident-intake/config/enrichment_rules.yaml, sorted A-Z, + "other".
  const INCIDENT_TYPES = Object.freeze([
    "building_collapse",
    "cyclone",
    "dam_breach",
    "earthquake",
    "fire",
    "flash_flood",
    "flood",
    "gas_leak",
    "glof",
    "industrial_gas_leak",
    "landslide",
    "medical_emergency",
    "missing_person",
    "rail_accident",
    "riverine_flood",
    "sos",
    "transport_mass_casualty",
    "tsunami",
    "urban_flood",
    "other",
  ]);

  const MAX_FEED_ITEMS = 200;

  function getSeverityColor(severity) {
    if (typeof severity !== "string") return SEVERITY_COLORS.unknown;
    const key = severity.trim().toLowerCase();
    return Object.prototype.hasOwnProperty.call(SEVERITY_COLORS, key)
      ? SEVERITY_COLORS[key]
      : SEVERITY_COLORS.unknown;
  }

  function getReconnectDelaySeconds(attempt) {
    const idx = Math.max(0, Math.floor(Number(attempt) || 0));
    return Math.min(30, Math.pow(2, idx));
  }

  function generateEventId() {
    if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
      return crypto.randomUUID();
    }
    return "manual-" + Date.now() + "-" + Math.random().toString(36).slice(2, 10);
  }

  function toUtcIsoString(localDateTimeValue) {
    if (!localDateTimeValue || !localDateTimeValue.trim()) {
      return new Date().toISOString();
    }
    const parsed = new Date(localDateTimeValue);
    if (Number.isNaN(parsed.getTime())) {
      return null;
    }
    return parsed.toISOString();
  }

  function getMetaContent(name) {
    if (typeof document === "undefined") return "";
    const el = document.querySelector('meta[name="' + name + '"]');
    return el && el.getAttribute("content") ? el.getAttribute("content").trim() : "";
  }

  function resolveConfig() {
    const winCfg = (typeof window !== "undefined" && window.S1_CONFIG) || {};
    const apiBaseRaw =
      winCfg.apiBase || getMetaContent("s1-api-base") || "http://localhost:18001";
    const apiBase = apiBaseRaw.replace(/\/+$/, "");
    const apiKey = winCfg.apiKey || getMetaContent("s1-api-key") || "dev-key-change-me";
    const wsUrl = winCfg.wsUrl || apiBase.replace(/^http/, "ws") + "/ws/incidents";
    return { apiBase, apiKey, wsUrl };
  }

  function makeEl(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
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

  function mountWidget(containerId) {
    if (typeof document === "undefined") return null;
    const container = document.getElementById(containerId || "s1-widget");
    if (!container) return null;

    const cfg = resolveConfig();
    const seenIds = new Set();
    const items = []; // newest first, capped at MAX_FEED_ITEMS
    let ws = null;
    let wsConnected = false;
    let reconnectAttempt = 0;
    let reconnectTimer = null;
    let destroyed = false;

    container.classList.add("s1-widget");
    container.textContent = "";

    // Header + connection state
    const header = makeEl("div", "s1-widget-header");
    header.appendChild(makeEl("h2", "s1-widget-title", "S1 Incident Intake"));
    const statusBadge = makeEl("span", "s1-status-badge s1-status-offline");
    statusBadge.setAttribute("role", "status");
    statusBadge.setAttribute("aria-live", "polite");
    const statusDot = makeEl("span", "s1-status-dot");
    const statusText = makeEl("span", "", "Offline");
    statusBadge.appendChild(statusDot);
    statusBadge.appendChild(statusText);
    header.appendChild(statusBadge);
    container.appendChild(header);

    // Toasts area
    const toastArea = makeEl("div", "s1-toasts");
    toastArea.setAttribute("aria-live", "polite");
    container.appendChild(toastArea);

    function showToast(message, kind) {
      const toast = makeEl("div", "s1-toast s1-toast-" + (kind || "info"), message);
      toastArea.appendChild(toast);
      setTimeout(function () {
        if (toast.parentNode) toast.parentNode.removeChild(toast);
      }, 5000);
    }

    function setConnectionState(state) {
      statusBadge.classList.remove(
        "s1-status-live",
        "s1-status-reconnecting",
        "s1-status-offline"
      );
      if (state === "live") {
        statusBadge.classList.add("s1-status-live");
        statusText.textContent = "Live";
      } else if (state === "reconnecting") {
        statusBadge.classList.add("s1-status-reconnecting");
        statusText.textContent = "Reconnecting\u2026";
      } else {
        statusBadge.classList.add("s1-status-offline");
        statusText.textContent = "Offline";
      }
    }

    // Manual intake form
    const form = makeEl("form", "s1-form");
    form.setAttribute("novalidate", "novalidate");
    const grid = makeEl("div", "s1-form-grid");

    function addField(id, labelText, inputEl, fullWidth) {
      const wrap = makeEl("div", fullWidth ? "s1-field s1-field-full" : "s1-field");
      const label = makeEl("label", "s1-label", labelText);
      label.setAttribute("for", id);
      inputEl.id = id;
      wrap.appendChild(label);
      wrap.appendChild(inputEl);
      grid.appendChild(wrap);
      return inputEl;
    }

    const uid = containerId || "s1-widget";
    const titleInput = makeEl("input", "s1-input");
    titleInput.type = "text";
    titleInput.maxLength = 256;
    titleInput.required = true;
    titleInput.placeholder = "e.g. Flash flood near Meppadi bridge";
    addField(uid + "-title", "Title *", titleInput, true);

    const typeSelect = makeEl("select", "s1-select");
    typeSelect.required = true;
    INCIDENT_TYPES.forEach(function (t) {
      const opt = document.createElement("option");
      opt.value = t;
      opt.textContent = formatLabel(t);
      if (t === "flood") opt.selected = true;
      typeSelect.appendChild(opt);
    });
    addField(uid + "-type", "Incident Type *", typeSelect, false);

    const severitySelect = makeEl("select", "s1-select");
    severitySelect.required = true;
    ["low", "medium", "high", "critical"].forEach(function (sev) {
      const opt = document.createElement("option");
      opt.value = sev;
      opt.textContent = sev.toUpperCase();
      severitySelect.appendChild(opt);
    });
    addField(uid + "-severity", "Severity *", severitySelect, false);

    const latInput = makeEl("input", "s1-input");
    latInput.type = "number";
    latInput.step = "any";
    latInput.min = "-90";
    latInput.max = "90";
    latInput.required = true;
    latInput.placeholder = "11.5280";
    addField(uid + "-lat", "Latitude (-90 to 90) *", latInput, false);

    const lonInput = makeEl("input", "s1-input");
    lonInput.type = "number";
    lonInput.step = "any";
    lonInput.min = "-180";
    lonInput.max = "180";
    lonInput.required = true;
    lonInput.placeholder = "76.1685";
    addField(uid + "-lon", "Longitude (-180 to 180) *", lonInput, false);

    const occurredInput = makeEl("input", "s1-input");
    occurredInput.type = "datetime-local";
    addField(uid + "-occurred", "Occurred At (local, optional)", occurredInput, false);

    const affectedInput = makeEl("input", "s1-input");
    affectedInput.type = "number";
    affectedInput.min = "0";
    affectedInput.step = "1";
    affectedInput.placeholder = "e.g. 25";
    addField(uid + "-affected", "Affected People Estimate (optional)", affectedInput, false);

    const eventIdInput = makeEl("input", "s1-input");
    eventIdInput.type = "text";
    eventIdInput.maxLength = 128;
    eventIdInput.placeholder = "Auto-generated UUID if left blank";
    addField(uid + "-event-id", "Source Event ID (optional)", eventIdInput, true);

    const descInput = makeEl("textarea", "s1-textarea");
    descInput.maxLength = 4000;
    descInput.placeholder = "Situation summary, access status, landmarks\u2026";
    addField(uid + "-desc", "Description (optional)", descInput, true);

    form.appendChild(grid);

    const errorBox = makeEl("div", "s1-form-errors");
    errorBox.hidden = true;
    errorBox.setAttribute("role", "alert");
    form.appendChild(errorBox);

    const actions = makeEl("div", "s1-form-actions");
    actions.appendChild(makeEl("span", "s1-hint", "Endpoint: " + cfg.apiBase));
    const submitBtn = makeEl("button", "s1-submit-btn", "Submit Incident");
    submitBtn.type = "submit";
    actions.appendChild(submitBtn);
    form.appendChild(actions);
    container.appendChild(form);

    // Feed header + list
    const feedHeader = makeEl("div", "s1-feed-header");
    feedHeader.appendChild(makeEl("h3", "s1-feed-heading", "Live Incident Feed"));
    const feedCount = makeEl("span", "s1-feed-count", "0 shown");
    feedHeader.appendChild(feedCount);
    container.appendChild(feedHeader);

    const feedList = makeEl("div", "s1-feed");
    feedList.setAttribute("aria-label", "Live S1 incident feed");
    const emptyState = makeEl("div", "s1-feed-empty", "No incidents loaded yet.");
    feedList.appendChild(emptyState);
    container.appendChild(feedList);

    function renderIncidentCard(inc, highlight) {
      const sev = typeof inc.severity === "string" ? inc.severity.toLowerCase() : "unknown";
      const color = getSeverityColor(sev);
      const card = makeEl("article", "s1-incident-card");
      if (highlight) card.classList.add("s1-incident-flash");
      card.style.borderLeftColor = color;
      card.dataset.incidentId = inc.id || "";

      const top = makeEl("div", "s1-incident-top");
      top.appendChild(makeEl("div", "s1-incident-title", inc.title || "(Untitled incident)"));
      const badge = makeEl("span", "s1-severity-badge", sev.toUpperCase());
      badge.style.backgroundColor = color;
      // Improve text contrast on amber badge
      if (sev === "medium") badge.style.color = "#1f2937";
      top.appendChild(badge);
      card.appendChild(top);

      const meta = makeEl("div", "s1-incident-meta");
      meta.appendChild(makeEl("span", "", "Type: " + formatLabel(inc.incident_type || "unknown")));
      meta.appendChild(makeEl("span", "", "Source: " + (inc.source || "unknown")));
      if (typeof inc.latitude === "number" && typeof inc.longitude === "number") {
        meta.appendChild(
          makeEl(
            "span",
            "",
            "Coords: " + inc.latitude.toFixed(4) + ", " + inc.longitude.toFixed(4)
          )
        );
      }
      if (inc.geohash) meta.appendChild(makeEl("span", "", "Geohash: " + inc.geohash));
      if (inc.metadata_json && inc.metadata_json.affected_people_estimate !== undefined) {
        meta.appendChild(
          makeEl("span", "", "Est. Affected: " + inc.metadata_json.affected_people_estimate)
        );
      }
      if (inc.ingested_at) meta.appendChild(makeEl("span", "", formatTimestamp(inc.ingested_at)));
      card.appendChild(meta);

      if (inc.description) {
        card.appendChild(makeEl("div", "s1-incident-desc", inc.description));
      }
      return card;
    }

    function updateCount() {
      feedCount.textContent = items.length + " shown";
      if (items.length === 0 && !emptyState.parentNode) {
        feedList.appendChild(emptyState);
      } else if (items.length > 0 && emptyState.parentNode) {
        emptyState.parentNode.removeChild(emptyState);
      }
    }

    function addIncident(inc, options) {
      if (!inc || !inc.id || seenIds.has(inc.id)) return false;
      const opts = options || {};
      seenIds.add(inc.id);
      const card = renderIncidentCard(inc, Boolean(opts.flash));
      if (opts.prepend) {
        items.unshift(inc);
        feedList.insertBefore(card, feedList.firstChild);
        while (items.length > MAX_FEED_ITEMS) {
          const dropped = items.pop();
          if (dropped && dropped.id) seenIds.delete(dropped.id);
          if (feedList.lastElementChild && feedList.lastElementChild !== emptyState) {
            feedList.removeChild(feedList.lastElementChild);
          }
        }
      } else {
        if (items.length >= MAX_FEED_ITEMS) return false;
        items.push(inc);
        feedList.appendChild(card);
      }
      updateCount();
      return true;
    }

    function showFormErrors(messages) {
      if (!messages || messages.length === 0) {
        errorBox.hidden = true;
        errorBox.textContent = "";
        return;
      }
      errorBox.hidden = false;
      errorBox.textContent = messages.join(" | ");
    }

    async function hydrateFeed() {
      try {
        const resp = await fetch(cfg.apiBase + "/api/v1/incidents?limit=100");
        if (!resp.ok) {
          showToast("Failed to load recent incidents (HTTP " + resp.status + ")", "warning");
          return;
        }
        const data = await resp.json();
        const rows = Array.isArray(data.items) ? data.items : [];
        // REST returns newest first; append in order without flashing
        rows.forEach(function (inc) {
          addIncident(inc, { prepend: false, flash: false });
        });
      } catch (_err) {
        showToast("Could not reach S1 to load historical incidents", "warning");
      }
    }

    function scheduleReconnect() {
      if (destroyed || reconnectTimer !== null) return;
      const delaySec = getReconnectDelaySeconds(reconnectAttempt);
      reconnectAttempt += 1;
      setConnectionState("reconnecting");
      reconnectTimer = setTimeout(function () {
        reconnectTimer = null;
        connectWebSocket();
      }, delaySec * 1000);
    }

    function connectWebSocket() {
      if (destroyed) return;
      try {
        ws = new WebSocket(cfg.wsUrl);
      } catch (_err) {
        scheduleReconnect();
        return;
      }

      ws.addEventListener("open", function () {
        wsConnected = true;
        reconnectAttempt = 0;
        setConnectionState("live");
      });

      ws.addEventListener("message", function (event) {
        try {
          const msg = JSON.parse(event.data);
          if (msg && msg.event === "incident.ingested" && msg.data) {
            addIncident(msg.data, { prepend: true, flash: true });
          }
        } catch (_err) {
          // Ignore malformed frame
        }
      });

      ws.addEventListener("close", function () {
        wsConnected = false;
        if (!destroyed) scheduleReconnect();
      });

      ws.addEventListener("error", function () {
        wsConnected = false;
        // Let close handler trigger backoff reconnect
      });
    }

    form.addEventListener("submit", async function (evt) {
      evt.preventDefault();
      showFormErrors([]);

      const title = titleInput.value.trim();
      const incidentType = typeSelect.value.trim();
      const severity = severitySelect.value.trim();
      const lat = Number(latInput.value);
      const lon = Number(lonInput.value);
      const description = descInput.value.trim();
      const affectedRaw = affectedInput.value.trim();
      const eventIdRaw = eventIdInput.value.trim();

      const errs = [];
      if (!title) errs.push("Title is required.");
      if (latInput.value.trim() === "" || Number.isNaN(lat) || lat < -90 || lat > 90) {
        errs.push("Latitude must be between -90 and 90.");
      }
      if (lonInput.value.trim() === "" || Number.isNaN(lon) || lon < -180 || lon > 180) {
        errs.push("Longitude must be between -180 and 180.");
      }

      let affectedPeople = null;
      if (affectedRaw !== "") {
        const parsedAffected = Number(affectedRaw);
        if (!Number.isInteger(parsedAffected) || parsedAffected < 0) {
          errs.push("Affected people estimate must be a non-negative integer.");
        } else {
          affectedPeople = parsedAffected;
        }
      }

      const occurredAtIso = toUtcIsoString(occurredInput.value);
      if (occurredAtIso === null) {
        errs.push("Occurred At is not a valid date/time.");
      }

      if (errs.length > 0) {
        showFormErrors(errs);
        return;
      }

      const metadata = {};
      if (affectedPeople !== null) {
        metadata.affected_people_estimate = affectedPeople;
      }

      const payload = {
        source: "manual",
        source_event_id: eventIdRaw || generateEventId(),
        channel: "manual",
        incident_type: incidentType,
        severity: severity,
        title: title,
        description: description,
        latitude: lat,
        longitude: lon,
        occurred_at: occurredAtIso,
        metadata_json: metadata,
      };

      submitBtn.disabled = true;
      try {
        const resp = await fetch(cfg.apiBase + "/api/v1/incidents", {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-API-Key": cfg.apiKey,
          },
          body: JSON.stringify(payload),
        });

        if (resp.status === 201) {
          const created = await resp.json();
          form.reset();
          typeSelect.value = "flood";
          showToast("Incident submitted (" + created.severity.toUpperCase() + ").", "success");
          // Wait for WS broadcast when connected; fall back to REST body if WS is down.
          if (!wsConnected) {
            addIncident(created, { prepend: true, flash: true });
          }
        } else if (resp.status === 409) {
          showToast("This incident already exists (409 duplicate).", "warning");
        } else if (resp.status === 401) {
          showToast("Check API key configuration (401 unauthorized).", "error");
        } else if (resp.status === 413) {
          showToast("Payload too large (413).", "error");
        } else if (resp.status === 422) {
          let detailText = "Validation failed (422).";
          try {
            const errJson = await resp.json();
            if (Array.isArray(errJson.detail)) {
              detailText = errJson.detail
                .map(function (d) {
                  return (Array.isArray(d.loc) ? d.loc.join(".") + ": " : "") + d.msg;
                })
                .join(" | ");
            } else if (typeof errJson.detail === "string") {
              detailText = errJson.detail;
            }
          } catch (_err) {
            // Keep default message
          }
          showFormErrors([detailText]);
          showToast("Validation error — check highlighted fields.", "error");
        } else {
          showToast("Unexpected error submitting incident (HTTP " + resp.status + ").", "error");
        }
      } catch (_err) {
        showToast("Could not reach S1. Your form entries were kept.", "error");
      } finally {
        submitBtn.disabled = false;
      }
    });

    // Boot REST hydrate + WS independently so WS failure never hides historical data
    hydrateFeed();
    connectWebSocket();

    return {
      destroy: function () {
        destroyed = true;
        if (reconnectTimer !== null) clearTimeout(reconnectTimer);
        if (ws) ws.close();
      },
    };
  }

  const exported = {
    SEVERITY_COLORS: SEVERITY_COLORS,
    INCIDENT_TYPES: INCIDENT_TYPES,
    MAX_FEED_ITEMS: MAX_FEED_ITEMS,
    getSeverityColor: getSeverityColor,
    getReconnectDelaySeconds: getReconnectDelaySeconds,
    toUtcIsoString: toUtcIsoString,
    generateEventId: generateEventId,
    mountWidget: mountWidget,
  };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = exported;
  }

  if (typeof root !== "undefined") {
    root.S1IncidentWidget = exported;
    if (typeof document !== "undefined") {
      if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", function () {
          mountWidget("s1-widget");
        });
      } else {
        mountWidget("s1-widget");
      }
    }
  }
})(typeof globalThis !== "undefined" ? globalThis : this);

/* ResQAnBeeX Unified DLQ Monitor — zero-build, safe textContent-only renderer. */
(function (root, factory) {
  const api = factory();
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
  if (root && typeof root.document !== "undefined") {
    root.ResQDlqView = api;
    api.initBrowserApp(root);
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  const FILTER_STORAGE_KEY = "dlq_filters_v1";

  const DEFAULT_CONFIG = {
    services: {
      s1:  { name: "S1 Incident Intake",       baseUrl: "http://localhost:18001", apiKey: "dev-key-change-me" },
      s9:  { name: "S9 AI Triage",             baseUrl: "http://localhost:18009", apiKey: "dev-key-change-me" },
      s6:  { name: "S6 Emergency Integration", baseUrl: "http://localhost:18006", apiKey: "dev-key-change-me" },
      s3:  { name: "S3 Swarm Command",         baseUrl: "http://localhost:18003", apiKey: "dev-key-change-me" },
      s8:  { name: "S8 Notifications",         baseUrl: "http://localhost:18008", apiKey: "dev-key-change-me" },
      s10: { name: "S10 Analytics",            baseUrl: "http://localhost:18010", apiKey: "dev-key-change-me" },
      s45: { name: "S4/S5 Drone Stack",        baseUrl: "http://localhost:18004", apiKey: "dev-key-change-me" }
    },
    refreshMs: 30000,
    maxEntriesPerService: 100
  };

  function resolveConfig(win) {
    const raw = (win && win.DLQ_CONFIG) || {};
    const services = Object.assign({}, DEFAULT_CONFIG.services, raw.services || {});
    return {
      services,
      refreshMs: typeof raw.refreshMs === "number" ? raw.refreshMs : DEFAULT_CONFIG.refreshMs,
      maxEntriesPerService:
        typeof raw.maxEntriesPerService === "number"
          ? raw.maxEntriesPerService
          : DEFAULT_CONFIG.maxEntriesPerService
    };
  }

  function serviceDisplayName(serviceId, config) {
    const cfg = config || DEFAULT_CONFIG;
    if (cfg.services && cfg.services[serviceId]) {
      return cfg.services[serviceId].name;
    }
    return String(serviceId || "unknown").toUpperCase();
  }

  function formatRelativeTime(iso, nowMs) {
    if (!iso) return "unknown";
    const ts = Date.parse(iso);
    if (Number.isNaN(ts)) return String(iso);
    const ref = typeof nowMs === "number" ? nowMs : Date.now();
    const diffSec = Math.max(0, Math.floor((ref - ts) / 1000));
    if (diffSec < 60) return diffSec + "s ago";
    const diffMin = Math.floor(diffSec / 60);
    if (diffMin < 60) return diffMin + "m ago";
    const diffHr = Math.floor(diffMin / 60);
    if (diffHr < 48) return diffHr + "h ago";
    const diffDays = Math.floor(diffHr / 24);
    return diffDays + "d ago";
  }

  function formatDuration(startIso, endIso) {
    const s = Date.parse(startIso);
    const e = Date.parse(endIso);
    if (Number.isNaN(s) || Number.isNaN(e) || e < s) return "—";
    const totalSec = Math.floor((e - s) / 1000);
    const hrs = Math.floor(totalSec / 3600);
    const mins = Math.floor((totalSec % 3600) / 60);
    const secs = totalSec % 60;
    if (hrs > 0) return hrs + "h " + mins + "m";
    if (mins > 0) return mins + "m " + secs + "s";
    return secs + "s";
  }

  function filterEntries(entries, filters) {
    const f = filters || {};
    const svc = f.service && f.service !== "all" ? String(f.service) : null;
    const dtype = f.dlqType && f.dlqType !== "all" ? String(f.dlqType).toLowerCase() : null;
    const sinceMs = f.since ? Date.parse(f.since) : NaN;
    const errSub = f.errorContains ? String(f.errorContains).trim().toLowerCase() : "";

    return (entries || []).filter(function (entry) {
      if (svc && entry.service_id !== svc) return false;
      if (dtype && String(entry.dlq_type || "").toLowerCase() !== dtype) return false;
      if (!Number.isNaN(sinceMs)) {
        const failedMs = Date.parse(entry.failed_at);
        if (Number.isNaN(failedMs) || failedMs < sinceMs) return false;
      }
      if (errSub) {
        const haystack = String(entry.last_error || "").toLowerCase();
        if (!haystack.includes(errSub)) return false;
      }
      return true;
    });
  }

  function buildDlqRow(entry, nowMs) {
    const fullId = String(entry.id || "");
    const errText = String(entry.last_error || "");
    const dlqType = String(entry.dlq_type || "outbox").toLowerCase();
    return {
      service: entry.service_name || serviceDisplayName(entry.service_id),
      dlq_type: dlqType,
      id_short: fullId.length > 8 ? fullId.slice(0, 8) : fullId,
      failed_at_relative: formatRelativeTime(entry.failed_at, nowMs),
      attempts: typeof entry.attempts === "number" ? entry.attempts : 0,
      error_short: errText.length > 80 ? errText.slice(0, 80) + "…" : errText,
      dlq_type_badge_color: dlqType === "consumer" ? "blue" : "amber"
    };
  }

  function clearChildren(el) {
    while (el.firstChild) {
      el.removeChild(el.firstChild);
    }
  }

  function initBrowserApp(win) {
    const doc = win.document;
    const config = resolveConfig(win);

    const els = {
      refreshBtn: doc.getElementById("refreshBtn"),
      lastRefreshLabel: doc.getElementById("lastRefreshLabel"),
      filterService: doc.getElementById("filterService"),
      filterDlqType: doc.getElementById("filterDlqType"),
      filterSince: doc.getElementById("filterSince"),
      filterError: doc.getElementById("filterError"),
      clearFiltersBtn: doc.getElementById("clearFiltersBtn"),
      resultCount: doc.getElementById("resultCount"),
      truncatedBanner: doc.getElementById("truncatedBanner"),
      serviceStatusList: doc.getElementById("serviceStatusList"),
      dlqTableBody: doc.getElementById("dlqTableBody"),
      emptyState: doc.getElementById("emptyState"),
      toast: doc.getElementById("toast"),
      inspectModal: doc.getElementById("inspectModal"),
      inspectCloseBtn: doc.getElementById("inspectCloseBtn"),
      inspectBody: doc.getElementById("inspectBody"),
      viewFullPayloadBtn: doc.getElementById("viewFullPayloadBtn"),
      confirmModal: doc.getElementById("confirmModal"),
      confirmTitle: doc.getElementById("confirmTitle"),
      confirmBody: doc.getElementById("confirmBody"),
      confirmCancelBtn: doc.getElementById("confirmCancelBtn"),
      confirmCancelX: doc.getElementById("confirmCancelX"),
      confirmProceedBtn: doc.getElementById("confirmProceedBtn")
    };

    if (!els.dlqTableBody) return;

    let allEntries = [];
    let serviceStatuses = [];
    let toastTimer = null;
    let pendingConfirm = null;
    let inspectedEntry = null;

    function showToast(msg, kind) {
      els.toast.textContent = msg;
      els.toast.className = "rq-toast" + (kind === "error" ? " rq-toast-error" : " rq-toast-ok");
      els.toast.hidden = false;
      if (toastTimer) win.clearTimeout(toastTimer);
      toastTimer = win.setTimeout(function () {
        els.toast.hidden = true;
      }, 4000);
    }

    function readFilters() {
      return {
        service: els.filterService.value || "all",
        dlqType: els.filterDlqType.value || "all",
        since: els.filterSince.value || "",
        errorContains: els.filterError.value || ""
      };
    }

    function saveFilters() {
      try {
        win.localStorage.setItem(FILTER_STORAGE_KEY, JSON.stringify(readFilters()));
      } catch (_err) {
        // Ignore storage errors in private browsing modes
      }
    }

    function loadFilters() {
      try {
        const raw = win.localStorage.getItem(FILTER_STORAGE_KEY);
        if (!raw) return;
        const parsed = JSON.parse(raw);
        if (parsed.service) els.filterService.value = parsed.service;
        if (parsed.dlqType) els.filterDlqType.value = parsed.dlqType;
        if (parsed.since) els.filterSince.value = parsed.since;
        if (typeof parsed.errorContains === "string") els.filterError.value = parsed.errorContains;
      } catch (_err) {
        // Ignore malformed localStorage entries
      }
    }

    function closeInspect() {
      els.inspectModal.hidden = true;
      inspectedEntry = null;
    }

    function closeConfirm() {
      els.confirmModal.hidden = true;
      pendingConfirm = null;
    }

    function openInspect(entry, payloadOverride) {
      inspectedEntry = entry;
      clearChildren(els.inspectBody);
      const dl = doc.createElement("dl");
      dl.className = "rq-dl-kv";
      const fields = [
        ["Service", entry.service_name],
        ["Entry ID", entry.id],
        ["DLQ Type", entry.dlq_type],
        ["Failed At", entry.failed_at],
        ["Created At", entry.created_at],
        ["Attempts", String(entry.attempts)],
        ["Topic / Source", entry.topic || entry.source_topic || "—"],
        ["Source Bus", entry.source_bus || "—"],
        ["Incident ID", entry.incident_id || "—"],
        ["Mission ID", entry.mission_id || "—"],
        ["Last Error", entry.last_error || "—"],
        [
          "Payload Size (bytes)",
          entry.payload_full_size_bytes != null ? String(entry.payload_full_size_bytes) : "—"
        ]
      ];
      fields.forEach(function (pair) {
        const dt = doc.createElement("dt");
        dt.textContent = pair[0];
        const dd = doc.createElement("dd");
        dd.textContent = pair[1] == null ? "—" : String(pair[1]);
        dl.appendChild(dt);
        dl.appendChild(dd);
      });
      els.inspectBody.appendChild(dl);

      const previewLabel = doc.createElement("p");
      previewLabel.className = "rq-muted";
      previewLabel.textContent = "Payload Preview:";
      els.inspectBody.appendChild(previewLabel);

      const pre = doc.createElement("pre");
      pre.className = "rq-pre";
      const rawPreview =
        payloadOverride != null
          ? payloadOverride
          : entry.payload_preview || entry.raw_message_preview || "(empty)";
      pre.textContent = String(rawPreview);
      els.inspectBody.appendChild(pre);

      const truncated =
        payloadOverride == null &&
        typeof entry.payload_full_size_bytes === "number" &&
        entry.payload_full_size_bytes > 2000;
      els.viewFullPayloadBtn.hidden = !truncated;
      els.inspectModal.hidden = false;
    }

    function openConfirm(opts) {
      els.confirmTitle.textContent = opts.title;
      els.confirmBody.textContent = opts.message;
      els.confirmProceedBtn.textContent = opts.confirmLabel;
      els.confirmProceedBtn.className =
        "rq-btn " + (opts.danger ? "rq-btn-danger" : "rq-btn-replay");
      pendingConfirm = opts.onConfirm;
      els.confirmModal.hidden = false;
    }

    async function doReplay(entry) {
      const svc = config.services[entry.service_id];
      const url = svc.baseUrl.replace(/\/$/, "") + "/api/v1/admin/dlq/" + entry.id + "/replay";
      try {
        const resp = await win.fetch(url, {
          method: "POST",
          headers: { "X-API-Key": svc.apiKey || "" }
        });
        const body = await resp.json().catch(function () { return {}; });
        if (!resp.ok) {
          showToast("Replay failed (" + resp.status + "): " + (body.detail || "error"), "error");
          return;
        }
        showToast("Replayed — entry removed from DLQ (" + (body.outcome || "ok") + ")", "ok");
        await refreshAll();
      } catch (err) {
        showToast("Replay request failed: " + err.message, "error");
      }
    }

    async function doDelete(entry) {
      const svc = config.services[entry.service_id];
      const url = svc.baseUrl.replace(/\/$/, "") + "/api/v1/admin/dlq/" + entry.id;
      try {
        const resp = await win.fetch(url, {
          method: "DELETE",
          headers: { "X-API-Key": svc.apiKey || "" }
        });
        const body = await resp.json().catch(function () { return {}; });
        if (!resp.ok) {
          showToast("Delete failed (" + resp.status + "): " + (body.detail || "error"), "error");
          return;
        }
        showToast("Entry deleted permanently", "ok");
        await refreshAll();
      } catch (err) {
        showToast("Delete request failed: " + err.message, "error");
      }
    }

    function renderSidebar() {
      clearChildren(els.serviceStatusList);
      const truncatedSvcs = [];
      serviceStatuses.forEach(function (st) {
        const li = doc.createElement("li");
        li.className = "rq-status-item " + (st.ok ? "rq-status-ok" : "rq-status-err");

        const name = doc.createElement("span");
        name.className = "rq-status-name";
        name.textContent = st.name;

        const detail = doc.createElement("span");
        detail.textContent = st.ok ? st.total + " entries" : "unreachable";

        li.appendChild(name);
        li.appendChild(detail);
        els.serviceStatusList.appendChild(li);

        if (st.ok && st.total > config.maxEntriesPerService) {
          truncatedSvcs.push(st.id.toUpperCase());
        }
      });

      if (truncatedSvcs.length > 0) {
        els.truncatedBanner.textContent =
          "More entries available via CLI or filtering for: " + truncatedSvcs.join(", ");
        els.truncatedBanner.hidden = false;
      } else {
        els.truncatedBanner.hidden = true;
      }
    }

    function renderTable() {
      const filters = readFilters();
      const filtered = filterEntries(allEntries, filters);
      clearChildren(els.dlqTableBody);
      els.resultCount.textContent = filtered.length + " entries";
      els.emptyState.hidden = filtered.length > 0;

      const nowMs = Date.now();
      filtered.forEach(function (entry) {
        const view = buildDlqRow(entry, nowMs);
        const tr = doc.createElement("tr");

        const tdSvc = doc.createElement("td");
        tdSvc.textContent = view.service;

        const tdType = doc.createElement("td");
        const badge = doc.createElement("span");
        badge.className =
          "rq-badge " + (view.dlq_type === "consumer" ? "rq-badge-consumer" : "rq-badge-outbox");
        badge.textContent = view.dlq_type;
        tdType.appendChild(badge);

        const tdId = doc.createElement("td");
        tdId.className = "rq-mono";
        tdId.title = entry.id;
        tdId.textContent = view.id_short;

        const tdFailed = doc.createElement("td");
        tdFailed.title = entry.failed_at || "";
        tdFailed.textContent = view.failed_at_relative;

        const tdAttempts = doc.createElement("td");
        tdAttempts.textContent = String(view.attempts);

        const tdErr = doc.createElement("td");
        tdErr.title = entry.last_error || "";
        tdErr.textContent = view.error_short || "—";

        const tdActions = doc.createElement("td");
        const actWrap = doc.createElement("div");
        actWrap.className = "rq-row-actions";

        const btnInspect = doc.createElement("button");
        btnInspect.type = "button";
        btnInspect.className = "rq-btn rq-btn-sm";
        btnInspect.textContent = "Inspect";
        btnInspect.addEventListener("click", function () {
          openInspect(entry);
        });

        const btnReplay = doc.createElement("button");
        btnReplay.type = "button";
        btnReplay.className = "rq-btn rq-btn-sm rq-btn-replay";
        btnReplay.textContent = "Replay";
        btnReplay.addEventListener("click", function () {
          openConfirm({
            title: "Replay DLQ Entry",
            message:
              "Replay this entry from " +
              entry.service_name +
              "? Entry: " +
              entry.id +
              " (failed at " +
              entry.failed_at +
              ", " +
              entry.attempts +
              " attempts, error: " +
              (entry.last_error || "none") +
              ")",
            confirmLabel: "Replay",
            danger: false,
            onConfirm: function () {
              return doReplay(entry);
            }
          });
        });

        const btnDelete = doc.createElement("button");
        btnDelete.type = "button";
        btnDelete.className = "rq-btn rq-btn-sm rq-btn-danger";
        btnDelete.textContent = "Delete";
        btnDelete.addEventListener("click", function () {
          openConfirm({
            title: "Delete DLQ Entry",
            message:
              "Permanently delete entry " +
              entry.id +
              " from " +
              entry.service_name +
              "? This cannot be undone.",
            confirmLabel: "Yes, delete permanently",
            danger: true,
            onConfirm: function () {
              return doDelete(entry);
            }
          });
        });

        actWrap.appendChild(btnInspect);
        actWrap.appendChild(btnReplay);
        actWrap.appendChild(btnDelete);
        tdActions.appendChild(actWrap);

        tr.appendChild(tdSvc);
        tr.appendChild(tdType);
        tr.appendChild(tdId);
        tr.appendChild(tdFailed);
        tr.appendChild(tdAttempts);
        tr.appendChild(tdErr);
        tr.appendChild(tdActions);
        els.dlqTableBody.appendChild(tr);
      });
    }

    async function refreshAll() {
      const scrollY = win.scrollY || 0;
      const entries = Object.entries(config.services);
      const results = await Promise.allSettled(
        entries.map(async function (pair) {
          const id = pair[0];
          const svc = pair[1];
          const url =
            svc.baseUrl.replace(/\/$/, "") +
            "/api/v1/admin/dlq?limit=" +
            encodeURIComponent(String(config.maxEntriesPerService));
          const resp = await win.fetch(url, {
            headers: svc.apiKey ? { "X-API-Key": svc.apiKey } : {}
          });
          if (!resp.ok) {
            throw new Error("HTTP " + resp.status);
          }
          const data = await resp.json();
          const items = (data.items || []).map(function (item) {
            return Object.assign({}, item, { service_id: id, service_name: svc.name });
          });
          return {
            id,
            name: svc.name,
            ok: true,
            total: typeof data.total === "number" ? data.total : items.length,
            items
          };
        })
      );

      const nextEntries = [];
      const nextStatuses = [];
      results.forEach(function (res, idx) {
        const pair = entries[idx];
        if (res.status === "fulfilled") {
          nextStatuses.push({
            id: res.value.id,
            name: res.value.name,
            ok: true,
            total: res.value.total
          });
          res.value.items.forEach(function (item) {
            nextEntries.push(item);
          });
        } else {
          nextStatuses.push({ id: pair[0], name: pair[1].name, ok: false, total: 0 });
        }
      });

      nextEntries.sort(function (a, b) {
        return (Date.parse(b.failed_at) || 0) - (Date.parse(a.failed_at) || 0);
      });

      allEntries = nextEntries;
      serviceStatuses = nextStatuses;
      els.lastRefreshLabel.textContent = "Updated " + new Date().toLocaleTimeString();
      renderSidebar();
      renderTable();
      win.scrollTo(0, scrollY);
    }

    loadFilters();
    [els.filterService, els.filterDlqType, els.filterSince, els.filterError].forEach(function (el) {
      el.addEventListener("input", function () {
        saveFilters();
        renderTable();
      });
      el.addEventListener("change", function () {
        saveFilters();
        renderTable();
      });
    });

    els.clearFiltersBtn.addEventListener("click", function () {
      els.filterService.value = "all";
      els.filterDlqType.value = "all";
      els.filterSince.value = "";
      els.filterError.value = "";
      saveFilters();
      renderTable();
    });
    els.refreshBtn.addEventListener("click", refreshAll);
    els.inspectCloseBtn.addEventListener("click", closeInspect);
    els.inspectModal.addEventListener("click", function (ev) {
      if (ev.target === els.inspectModal) closeInspect();
    });
    els.viewFullPayloadBtn.addEventListener("click", async function () {
      if (!inspectedEntry) return;
      const svc = config.services[inspectedEntry.service_id];
      const url =
        svc.baseUrl.replace(/\/$/, "") +
        "/api/v1/admin/dlq/" +
        inspectedEntry.id +
        "?include_payload=true";
      try {
        const resp = await win.fetch(url, {
          headers: svc.apiKey ? { "X-API-Key": svc.apiKey } : {}
        });
        if (!resp.ok) {
          showToast("Failed to load full payload (" + resp.status + ")", "error");
          return;
        }
        const detail = await resp.json();
        openInspect(inspectedEntry, detail.payload_preview || detail.raw_message_preview || "");
      } catch (err) {
        showToast("Failed to load full payload: " + err.message, "error");
      }
    });

    els.confirmCancelBtn.addEventListener("click", closeConfirm);
    els.confirmCancelX.addEventListener("click", closeConfirm);
    els.confirmModal.addEventListener("click", function (ev) {
      if (ev.target === els.confirmModal) closeConfirm();
    });
    els.confirmProceedBtn.addEventListener("click", async function () {
      const fn = pendingConfirm;
      closeConfirm();
      if (fn) await fn();
    });

    doc.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape") {
        closeInspect();
        closeConfirm();
      }
    });

    refreshAll();
    if (config.refreshMs > 0) {
      win.setInterval(refreshAll, config.refreshMs);
    }
  }

  return {
    DEFAULT_CONFIG,
    resolveConfig,
    serviceDisplayName,
    formatRelativeTime,
    formatDuration,
    filterEntries,
    buildDlqRow,
    initBrowserApp
  };
});

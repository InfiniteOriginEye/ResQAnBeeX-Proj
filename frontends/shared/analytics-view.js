/* ResQAnBeeX Analytics Dashboard — zero-build, safe textContent-only renderer. */
(function (root, factory) {
  const api = factory();
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
  if (root && typeof root.document !== "undefined") {
    root.ResQAnalyticsView = api;
    api.initBrowserApp(root);
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  const RANGE_STORAGE_KEY = "analytics_time_range_v1";

  const DEFAULT_CONFIG = {
    s10BaseUrl: "http://localhost:18010",
    s10ApiKey: "dev-key-change-me",
    s1BaseUrl: "http://localhost:18001",
    s3BaseUrl: "http://localhost:18003",
    refreshMs: 60000,
    defaultTimeRange: "7d"
  };

  function resolveConfig(win) {
    const raw = (win && win.ANALYTICS_CONFIG) || {};
    return Object.assign({}, DEFAULT_CONFIG, raw);
  }

  function computeSince(range, nowMs) {
    const ref = typeof nowMs === "number" ? nowMs : Date.now();
    const map = {
      "1h": 3600 * 1000,
      "24h": 24 * 3600 * 1000,
      "7d": 7 * 24 * 3600 * 1000,
      "30d": 30 * 24 * 3600 * 1000
    };
    const ms = map[range] || map["7d"];
    return new Date(ref - ms).toISOString();
  }

  function formatSlaMetric(name, valueSeconds) {
    const _ = name;
    const val = Number(valueSeconds);
    if (!Number.isFinite(val) || val < 0) return "—";
    if (val < 1) return Math.round(val * 1000) + "ms";
    if (val < 60) return val.toFixed(1) + "s";
    const mins = Math.floor(val / 60);
    if (mins < 60) return mins + "m " + Math.round(val % 60) + "s";
    const hrs = Math.floor(mins / 60);
    return hrs + "h " + (mins % 60) + "m";
  }

  function formatUtilizationPct(pct) {
    const val = Number(pct);
    const safe = Number.isFinite(val) ? Math.max(0, Math.min(100, val)) : 0;
    let color = "green";
    if (safe > 80) color = "red";
    else if (safe >= 50) color = "amber";
    return { text: safe.toFixed(1) + "%", value: safe, color };
  }

  function aggregateIncidentsBySeverity(items) {
    const counts = { LOW: 0, MEDIUM: 0, HIGH: 0, CRITICAL: 0 };
    (items || []).forEach(function (item) {
      const sev = String(item.severity || "").toUpperCase();
      if (Object.prototype.hasOwnProperty.call(counts, sev)) {
        counts[sev] += Number(item.incident_count || 0);
      }
    });
    return counts;
  }

  function aggregateMissionsByStatus(items) {
    const counts = { assigned: 0, in_progress: 0, completed: 0, aborted: 0, rejected: 0 };
    (items || []).forEach(function (item) {
      const st = String(item.status || "").toLowerCase();
      if (Object.prototype.hasOwnProperty.call(counts, st)) {
        counts[st] += Number(item.mission_count || 0);
      }
    });
    return counts;
  }

  function buildChartConfigs(apiResponses) {
    const resp = apiResponses || {};
    const incItems = (resp.incidents && resp.incidents.items) || [];
    const misItems = (resp.missions && resp.missions.items) || [];
    const triItems = (resp.triage && resp.triage.items) || [];

    // Incidents stacked by severity per hour_bucket
    const hourLabels = Array.from(new Set(incItems.map(function (i) { return i.hour_bucket; }))).sort();
    const incByKey = {};
    incItems.forEach(function (i) {
      const key = i.hour_bucket + "|" + String(i.severity || "").toLowerCase();
      incByKey[key] = (incByKey[key] || 0) + Number(i.incident_count || 0);
    });
    const sevDefs = [
      { key: "low", label: "low", color: "#16a34a" },
      { key: "medium", label: "medium", color: "#d97706" },
      { key: "high", label: "high", color: "#ea580c" },
      { key: "critical", label: "critical", color: "#dc2626" }
    ];
    const incidentsConfig = {
      type: "bar",
      data: {
        labels: hourLabels,
        datasets: sevDefs.map(function (s) {
          return {
            label: s.label,
            backgroundColor: s.color,
            data: hourLabels.map(function (h) { return incByKey[h + "|" + s.key] || 0; })
          };
        })
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        scales: { x: { stacked: true }, y: { stacked: true, beginAtZero: true } }
      }
    };

    // Missions stacked by status per day_bucket
    const dayLabels = Array.from(new Set(misItems.map(function (i) { return i.day_bucket; }))).sort();
    const misByKey = {};
    misItems.forEach(function (i) {
      const key = i.day_bucket + "|" + String(i.status || "").toLowerCase();
      misByKey[key] = (misByKey[key] || 0) + Number(i.mission_count || 0);
    });
    const stDefs = [
      { key: "assigned", color: "#2563eb" },
      { key: "in_progress", color: "#0284c7" },
      { key: "completed", color: "#16a34a" },
      { key: "aborted", color: "#dc2626" },
      { key: "rejected", color: "#6b7280" }
    ];
    const missionsConfig = {
      type: "bar",
      data: {
        labels: dayLabels,
        datasets: stDefs.map(function (s) {
          return {
            label: s.key,
            backgroundColor: s.color,
            data: dayLabels.map(function (d) { return misByKey[d + "|" + s.key] || 0; })
          };
        })
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        scales: { x: { stacked: true }, y: { stacked: true, beginAtZero: true } }
      }
    };

    // Triage agreement doughnut
    const triCounts = { rules: 0, hybrid: 0, ml: 0 };
    triItems.forEach(function (t) {
      const m = String(t.triage_method || "").toLowerCase();
      if (Object.prototype.hasOwnProperty.call(triCounts, m)) {
        triCounts[m] += Number(t.count || 0);
      }
    });
    const triageConfig = {
      type: "doughnut",
      data: {
        labels: ["rules", "hybrid", "ml"],
        datasets: [
          {
            data: [triCounts.rules, triCounts.hybrid, triCounts.ml],
            backgroundColor: ["#64748b", "#2563eb", "#16a34a"]
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        cutout: "60%",
        plugins: { legend: { position: "bottom" } }
      }
    };

    return [incidentsConfig, missionsConfig, triageConfig];
  }

  function clearChildren(el) {
    while (el.firstChild) {
      el.removeChild(el.firstChild);
    }
  }

  function renderSimpleTable(doc, container, headers, rows) {
    clearChildren(container);
    const tbl = doc.createElement("table");
    const thead = doc.createElement("thead");
    const htr = doc.createElement("tr");
    headers.forEach(function (h) {
      const th = doc.createElement("th");
      th.textContent = h;
      htr.appendChild(th);
    });
    thead.appendChild(htr);
    tbl.appendChild(thead);

    const tbody = doc.createElement("tbody");
    rows.forEach(function (row) {
      const tr = doc.createElement("tr");
      row.forEach(function (cell) {
        const td = doc.createElement("td");
        td.textContent = cell == null ? "—" : String(cell);
        tr.appendChild(td);
      });
      tbody.appendChild(tr);
    });
    tbl.appendChild(tbody);
    container.appendChild(tbl);
  }

  function initBrowserApp(win) {
    const doc = win.document;
    const config = resolveConfig(win);

    const els = {
      summaryRow: doc.getElementById("summaryRow"),
      incidentsCanvas: doc.getElementById("incidentsCanvas"),
      incidentsChartWrap: doc.getElementById("incidentsChartWrap"),
      incidentsFallback: doc.getElementById("incidentsFallback"),
      missionsCanvas: doc.getElementById("missionsCanvas"),
      missionsChartWrap: doc.getElementById("missionsChartWrap"),
      missionsFallback: doc.getElementById("missionsFallback"),
      triageCanvas: doc.getElementById("triageCanvas"),
      triageChartWrap: doc.getElementById("triageChartWrap"),
      triageFallback: doc.getElementById("triageFallback"),
      triageCenterLabel: doc.getElementById("triageCenterLabel"),
      slaGrid: doc.getElementById("slaGrid"),
      utilizationBody: doc.getElementById("utilizationBody"),
      refreshBtn: doc.getElementById("refreshBtn"),
      refreshRollupsBtn: doc.getElementById("refreshRollupsBtn"),
      lastUpdated: doc.getElementById("lastUpdated"),
      cdnBanner: doc.getElementById("cdnBanner"),
      toast: doc.getElementById("toast"),
      dotS10: doc.getElementById("dotS10"),
      dotS1: doc.getElementById("dotS1"),
      dotS3: doc.getElementById("dotS3")
    };

    if (!els.summaryRow) return;

    let activeRange = config.defaultTimeRange || "7d";
    try {
      const stored = win.localStorage.getItem(RANGE_STORAGE_KEY);
      if (stored && ["1h", "24h", "7d", "30d"].includes(stored)) activeRange = stored;
    } catch (_err) {
      // ignore storage errors
    }

    const charts = {};
    let toastTimer = null;

    function showToast(msg, kind) {
      els.toast.textContent = msg;
      els.toast.className = "rq-toast " + (kind === "error" ? "rq-toast-error" : "rq-toast-ok");
      els.toast.hidden = false;
      if (toastTimer) win.clearTimeout(toastTimer);
      toastTimer = win.setTimeout(function () {
        els.toast.hidden = true;
      }, 4000);
    }

    function syncRangeButtons() {
      Array.from(doc.querySelectorAll(".rq-range-btn")).forEach(function (btn) {
        if (btn.getAttribute("data-range") === activeRange) {
          btn.classList.add("active");
        } else {
          btn.classList.remove("active");
        }
      });
    }

    function renderSummary(res) {
      clearChildren(els.summaryRow);
      if (res.status !== "fulfilled") {
        const err = doc.createElement("div");
        err.className = "rq-card rq-card-err";
        err.textContent = "Summary unavailable (S10 unreachable)";
        els.summaryRow.appendChild(err);
        return;
      }
      const d = res.value;
      const cards = [
        ["Total incidents", d.totals.incidents, "7d: " + d.last_7d.incidents],
        ["Total missions", d.totals.missions, "Bases: " + d.totals.bases],
        ["Missions completed 24h", d.last_24h.missions_completed, "7d: " + d.last_7d.missions_completed],
        ["Missions aborted 24h", d.last_24h.missions_aborted, "7d: " + d.last_7d.missions_aborted]
      ];
      cards.forEach(function (pair) {
        const card = doc.createElement("div");
        card.className = "rq-card";
        const label = doc.createElement("div");
        label.className = "rq-card-label";
        label.textContent = pair[0];
        const value = doc.createElement("div");
        value.className = "rq-card-value";
        value.textContent = String(pair[1]);
        const sub = doc.createElement("div");
        sub.className = "rq-card-sub";
        sub.textContent = pair[2];
        card.appendChild(label);
        card.appendChild(value);
        card.appendChild(sub);
        els.summaryRow.appendChild(card);
      });
    }

    function renderChartOrTable(key, canvas, wrap, fallback, cfg, headers, rows) {
      if (typeof win.Chart === "undefined") {
        els.cdnBanner.hidden = false;
        wrap.hidden = true;
        fallback.hidden = false;
        renderSimpleTable(doc, fallback, headers, rows);
        return;
      }
      els.cdnBanner.hidden = true;
      wrap.hidden = false;
      fallback.hidden = true;
      if (charts[key]) {
        charts[key].destroy();
      }
      charts[key] = new win.Chart(canvas.getContext("2d"), cfg);
    }

    function renderSla(res) {
      clearChildren(els.slaGrid);
      if (res.status !== "fulfilled") {
        const err = doc.createElement("div");
        err.className = "rq-card rq-card-err";
        err.textContent = "SLA metrics unavailable";
        els.slaGrid.appendChild(err);
        return;
      }
      const byName = {};
      (res.value.metrics || []).forEach(function (m) {
        byName[m.metric_name] = m;
      });
      const wanted = [
        ["incident→mission p50", "incident_to_mission_p50_seconds"],
        ["incident→mission p90", "incident_to_mission_p90_seconds"],
        ["incident→mission p99", "incident_to_mission_p99_seconds"],
        ["triage_latency p50", "triage_latency_p50_seconds"]
      ];
      wanted.forEach(function (pair) {
        const m = byName[pair[1]];
        const card = doc.createElement("div");
        card.className = "rq-card";
        const lbl = doc.createElement("div");
        lbl.className = "rq-card-label";
        lbl.textContent = pair[0];
        const val = doc.createElement("div");
        val.className = "rq-card-value";
        val.textContent = m ? formatSlaMetric(pair[1], m.metric_value) : "—";
        const sub = doc.createElement("div");
        sub.className = "rq-card-sub";
        sub.textContent = m ? "n=" + m.sample_size + " · " + m.computed_at : "No sample (>=10 needed)";
        card.appendChild(lbl);
        card.appendChild(val);
        card.appendChild(sub);
        els.slaGrid.appendChild(card);
      });
    }

    function renderUtilization(res) {
      clearChildren(els.utilizationBody);
      if (res.status !== "fulfilled") {
        const tr = doc.createElement("tr");
        const td = doc.createElement("td");
        td.colSpan = 6;
        td.textContent = "Base utilization unavailable (S10 or S3 unreachable)";
        tr.appendChild(td);
        els.utilizationBody.appendChild(tr);
        return;
      }
      const bases = res.value.bases || [];
      if (bases.length === 0) {
        const tr = doc.createElement("tr");
        const td = doc.createElement("td");
        td.colSpan = 6;
        td.textContent = "No bases reported.";
        tr.appendChild(td);
        els.utilizationBody.appendChild(tr);
        return;
      }
      bases.forEach(function (b) {
        const totalCap = Object.values(b.capacity || {}).reduce(function (a, v) { return a + Number(v || 0); }, 0);
        const totalRes = Object.values(b.reserved || {}).reduce(function (a, v) { return a + Number(v || 0); }, 0);
        const pctRaw = totalCap > 0 ? (totalRes / totalCap) * 100 : 0;
        const util = formatUtilizationPct(pctRaw);

        const tr = doc.createElement("tr");
        const tdBase = doc.createElement("td");
        tdBase.textContent = b.base_id;
        const tdCap = doc.createElement("td");
        tdCap.textContent = String(totalCap);
        const tdRes = doc.createElement("td");
        tdRes.textContent = String(totalRes);

        const tdPct = doc.createElement("td");
        const wrap = doc.createElement("div");
        wrap.className = "rq-util-wrap";
        const barBg = doc.createElement("div");
        barBg.className = "rq-util-bar-bg";
        const bar = doc.createElement("div");
        bar.className = "rq-util-bar rq-util-" + util.color;
        bar.style.width = util.value + "%";
        barBg.appendChild(bar);
        const txt = doc.createElement("span");
        txt.textContent = util.text;
        wrap.appendChild(barBg);
        wrap.appendChild(txt);
        tdPct.appendChild(wrap);

        const td24 = doc.createElement("td");
        td24.textContent = String(b.missions_24h || 0);
        const td7 = doc.createElement("td");
        td7.textContent = String(b.missions_7d || 0);

        tr.appendChild(tdBase);
        tr.appendChild(tdCap);
        tr.appendChild(tdRes);
        tr.appendChild(tdPct);
        tr.appendChild(td24);
        tr.appendChild(td7);
        els.utilizationBody.appendChild(tr);
      });
    }

    async function checkHealthDots() {
      const checks = [
        [els.dotS10, "S10", config.s10BaseUrl],
        [els.dotS1, "S1", config.s1BaseUrl],
        [els.dotS3, "S3", config.s3BaseUrl]
      ];
      await Promise.allSettled(
        checks.map(async function (entry) {
          const el = entry[0];
          const label = entry[1];
          const url = entry[2].replace(/\/$/, "") + "/health";
          try {
            const resp = await win.fetch(url);
            el.className = "rq-dot " + (resp.ok ? "rq-dot-ok" : "rq-dot-err");
            el.textContent = label + (resp.ok ? " ok" : " err");
          } catch (_err) {
            el.className = "rq-dot rq-dot-err";
            el.textContent = label + " down";
          }
        })
      );
    }

    async function refreshAll() {
      const scrollY = win.scrollY || 0;
      const s10 = config.s10BaseUrl.replace(/\/$/, "");
      const since = computeSince(activeRange);
      const until = new Date().toISOString();

      async function fetchJson(url) {
        const resp = await win.fetch(url);
        if (!resp.ok) throw new Error("HTTP " + resp.status);
        return resp.json();
      }

      const results = await Promise.allSettled([
        fetchJson(s10 + "/api/v1/analytics/summary"),
        fetchJson(s10 + "/api/v1/analytics/incidents/timeline?since=" + encodeURIComponent(since) + "&until=" + encodeURIComponent(until)),
        fetchJson(s10 + "/api/v1/analytics/missions/by-status?since=" + encodeURIComponent(since) + "&until=" + encodeURIComponent(until)),
        fetchJson(s10 + "/api/v1/analytics/triage/agreement?since=" + encodeURIComponent(since) + "&until=" + encodeURIComponent(until)),
        fetchJson(s10 + "/api/v1/analytics/sla"),
        fetchJson(s10 + "/api/v1/analytics/bases/utilization")
      ]);

      renderSummary(results[0]);
      const cfgs = buildChartConfigs({
        incidents: results[1].status === "fulfilled" ? results[1].value : { items: [] },
        missions: results[2].status === "fulfilled" ? results[2].value : { items: [] },
        triage: results[3].status === "fulfilled" ? results[3].value : { items: [] }
      });

      if (results[1].status === "fulfilled") {
        const rows = (results[1].value.items || []).map(function (i) {
          return [i.hour_bucket, i.source, i.severity, i.incident_count];
        });
        renderChartOrTable(
          "incidents",
          els.incidentsCanvas,
          els.incidentsChartWrap,
          els.incidentsFallback,
          cfgs[0],
          ["Hour", "Source", "Severity", "Count"],
          rows
        );
      } else {
        els.incidentsChartWrap.hidden = true;
        els.incidentsFallback.hidden = false;
        els.incidentsFallback.textContent = "Incidents timeline unavailable.";
      }

      if (results[2].status === "fulfilled") {
        const rows = (results[2].value.items || []).map(function (i) {
          return [i.day_bucket, i.base_id, i.status, i.mission_count];
        });
        renderChartOrTable(
          "missions",
          els.missionsCanvas,
          els.missionsChartWrap,
          els.missionsFallback,
          cfgs[1],
          ["Day", "Base", "Status", "Count"],
          rows
        );
      } else {
        els.missionsChartWrap.hidden = true;
        els.missionsFallback.hidden = false;
        els.missionsFallback.textContent = "Missions breakdown unavailable.";
      }

      if (results[3].status === "fulfilled") {
        const ratePct = (Number(results[3].value.agreement_rate || 0) * 100).toFixed(1) + "%";
        els.triageCenterLabel.textContent = "Hybrid rate: " + ratePct;
        const rows = (results[3].value.items || []).map(function (i) {
          return [i.day_bucket, i.triage_method, i.triage_level, i.count];
        });
        renderChartOrTable(
          "triage",
          els.triageCanvas,
          els.triageChartWrap,
          els.triageFallback,
          cfgs[2],
          ["Day", "Method", "Level", "Count"],
          rows
        );
      } else {
        els.triageCenterLabel.textContent = "";
        els.triageChartWrap.hidden = true;
        els.triageFallback.hidden = false;
        els.triageFallback.textContent = "Triage agreement unavailable.";
      }

      renderSla(results[4]);
      renderUtilization(results[5]);
      els.lastUpdated.textContent = "Updated " + new Date().toLocaleTimeString();
      await checkHealthDots();
      win.scrollTo(0, scrollY);
    }

    Array.from(doc.querySelectorAll(".rq-range-btn")).forEach(function (btn) {
      btn.addEventListener("click", function () {
        activeRange = btn.getAttribute("data-range") || "7d";
        try {
          win.localStorage.setItem(RANGE_STORAGE_KEY, activeRange);
        } catch (_err) {
          // ignore
        }
        syncRangeButtons();
        refreshAll();
      });
    });

    els.refreshBtn.addEventListener("click", refreshAll);
    els.refreshRollupsBtn.addEventListener("click", async function () {
      const url = config.s10BaseUrl.replace(/\/$/, "") + "/api/v1/admin/rollup/refresh";
      try {
        const resp = await win.fetch(url, {
          method: "POST",
          headers: { "X-API-Key": config.s10ApiKey || "" }
        });
        if (resp.status === 401) {
          showToast("Check S10 API key configuration", "error");
          return;
        }
        if (resp.status === 503) {
          showToast("S10 rollup refresh failed — check service health", "error");
          return;
        }
        if (!resp.ok) {
          showToast("Rollup refresh error (" + resp.status + ")", "error");
          return;
        }
        const body = await resp.json();
        showToast("Rollups refreshed (" + body.rows_rebuilt + " rows)", "ok");
        await refreshAll();
      } catch (err) {
        showToast("Rollup refresh request failed: " + err.message, "error");
      }
    });

    syncRangeButtons();
    refreshAll();
    if (config.refreshMs > 0) {
      win.setInterval(refreshAll, config.refreshMs);
    }
  }

  return {
    DEFAULT_CONFIG,
    resolveConfig,
    computeSince,
    formatSlaMetric,
    formatUtilizationPct,
    aggregateIncidentsBySeverity,
    aggregateMissionsByStatus,
    buildChartConfigs,
    initBrowserApp
  };
});

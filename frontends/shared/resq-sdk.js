/**
 * ResQAnBeeX Shared Frontend SDK (window.ResQ)
 * Supports separated role-specific frontends with API auth headers,
 * live Pipeline Stage Context Ribbon, WebSocket COP streaming, and toasts.
 */
(function (global) {
  const params = new URLSearchParams(window.location.search);
  const API_BASE =
    window.RESQ_API_BASE ||
    params.get("api") ||
    (window.location.protocol.startsWith("http") ? window.location.origin : "http://127.0.0.1:8000");

  const ROLE_ROUTE_MAP = {
    "NDMA-APEX":  "/apps/ndma-apex/",
    "NDMA-MON":   "/apps/ndma-mon/",
    "NDMA-AUD":   "/apps/ndma-audit/",
    "CDAC-ADMIN": "/apps/cdac-admin/",
    "NIC-INFRA":  "/apps/nic-infra/",
    "SDMA-COM":   "/apps/sdma-state/",
    "SEOC-DUTY":  "/apps/seoc-duty/",
    "SEOC-MISSN": "/apps/seoc-mission/",
    "IMD-OPS":    "/apps/imd-ops/",
    "DGCA-AUD":   "/apps/dgca-aud/",
    "WPC-AUD":    "/apps/wpc-aud/",
    "DEOC-OPS":   "/apps/deoc-district/",
    "POL-112":    "/apps/pol-112/",
    "BC-IC":      "/apps/bc-ic/",
    "BC-SWARM":   "/apps/bc-swarm/",
    "BC-RESCUE":  "/apps/bc-rescue/",
    "BC-ROUTE":   "/apps/bc-route/",
    "BC-COMMS":   "/apps/bc-comms/",
    "BC-LIAISON": "/apps/bc-liaison/",
    "MED-COORD":  "/apps/med-coord/",
    "FLD-CMDR":   "/apps/fld-cmdr/",
    "FLD-RES":    "/apps/fld-res/",
  };

  function showToast(message, type = "info", duration = 4500) {
    const colors = {
      info: "bg-blue-700 border-blue-500",
      warning: "bg-amber-600 border-amber-500",
      error: "bg-rose-700 border-rose-600",
      success: "bg-emerald-700 border-emerald-500",
    };
    const icons = { info: "ℹ️", warning: "⚠️", error: "🚨", success: "✅" };
    const toast = document.createElement("div");
    toast.className = `fixed top-4 right-4 z-[9999] border ${colors[type] || colors.info} text-white px-4 py-3 rounded-xl shadow-2xl flex items-start space-x-3 max-w-sm transition-all duration-300 opacity-0`;
    toast.innerHTML = `<span class="text-lg leading-none">${icons[type] || icons.info}</span><div class="font-semibold text-xs sm:text-sm leading-snug">${message}</div><button onclick="this.parentElement.remove()" class="ml-2 text-white/80 hover:text-white font-bold">✕</button>`;
    document.body.appendChild(toast);
    requestAnimationFrame(() => (toast.style.opacity = "1"));
    setTimeout(() => {
      toast.style.opacity = "0";
      setTimeout(() => toast.remove(), 300);
    }, duration);
  }

  function guardSession(expectedRole) {
    const token = sessionStorage.getItem("scac_token");
    const role = sessionStorage.getItem("scac_role");
    if (!token || !role) {
      window.location.href = "/";
      return null;
    }
    if (expectedRole && role !== expectedRole) {
      const correctRoute = ROLE_ROUTE_MAP[role] || "/";
      window.location.href = correctRoute;
      return null;
    }
    return { token, role };
  }

  function logout() {
    sessionStorage.clear();
    window.location.href = "/";
  }

  async function apiFetch(path, options = {}) {
    const token = sessionStorage.getItem("scac_token") || "";
    const role = sessionStorage.getItem("scac_role") || window.RESQ_DEFAULT_ROLE || "";
    const headers = {
      ...(options.body ? { "Content-Type": "application/json" } : {}),
      ...(role ? { "X-Role": role } : {}),
      ...(token ? { "X-Token": token } : {}),
      ...(options.headers || {}),
    };
    const res = await fetch(`${API_BASE}${path}`, { ...options, headers });
    if (!res.ok) {
      let msg = `HTTP ${res.status}`;
      try {
        const errBody = await res.json();
        msg = errBody.detail || msg;
      } catch (_) {}
      if (res.status === 403 || res.status === 401) {
        showToast(`Access Guard: ${msg}`, "error", 6000);
      }
      throw new Error(msg);
    }
    return res.json();
  }

  function startClock(elId = "clock") {
    const update = () => {
      const el = document.getElementById(elId);
      if (el) el.innerText = new Date().toUTCString().slice(17, 25) + " UTC";
    };
    update();
    return setInterval(update, 1000);
  }

  async function renderPipelineRibbon(containerId, roleOverride) {
    const container = document.getElementById(containerId);
    if (!container) return null;
    try {
      const role = roleOverride || sessionStorage.getItem("scac_role") || window.RESQ_DEFAULT_ROLE || "NDMA-MON";
      const data = await apiFetch("/api/v1/pipeline/context", { headers: { "X-Role": role } });
      const cmdCount = data.stages.filter((s) => s.access === "COMMAND").length;
      const extCount = data.stages.filter((s) => s.access === "READ_EXTRA").length;
      const maskCount = data.stages.filter((s) => s.access === "MASKED").length;

      const pillsHtml = data.stages
        .map((st, idx) => {
          let cls = "";
          let tag = "";
          if (st.access === "COMMAND") {
            cls = "bg-emerald-700 text-white border-emerald-800 shadow-xs ring-2 ring-emerald-200";
            tag = "⚡ COMMAND";
          } else if (st.access === "READ_EXTRA") {
            cls = "bg-sky-50 text-sky-900 border-sky-300 hover:bg-sky-100";
            tag = "👁️ EXTRA VIEW";
          } else {
            cls = "bg-slate-100 text-slate-400 border-slate-200 opacity-75";
            tag = "🔒 MASKED";
          }
          return `
            <button type="button" onclick="window.ResQ._selectPipelineStage(${idx})"
              class="text-left px-2.5 py-1.5 rounded-lg border text-[11px] transition shrink-0 min-w-[118px] ${cls}"
              title="${st.name}: ${st.summary}">
              <div class="font-bold flex items-center justify-between space-x-1">
                <span>${st.short}</span>
              </div>
              <div class="text-[9px] font-mono font-bold mt-0.5 opacity-90">${tag}</div>
            </button>
          `;
        })
        .join('<span class="text-slate-300 font-bold self-center">→</span>');

      window.ResQ._lastPipelineStages = data.stages;
      container.innerHTML = `
        <div class="bg-white border-b border-slate-200 px-6 py-2.5 shadow-2xs">
          <div class="flex flex-wrap justify-between items-center gap-2 mb-2 text-[11px]">
            <div class="font-bold text-slate-800 flex items-center space-x-2">
              <span>🧭 End-to-End Pipeline Scope for <span class="text-emerald-800 font-mono">${data.role}</span>:</span>
              <span class="bg-emerald-100 text-emerald-900 px-2 py-0.5 rounded font-bold">${cmdCount} Commanded</span>
              <span class="bg-sky-100 text-sky-900 px-2 py-0.5 rounded font-bold">${extCount} Extra Read-Only</span>
              <span class="bg-slate-100 text-slate-600 px-2 py-0.5 rounded font-semibold">${maskCount} DPDP / Segregated</span>
            </div>
            <div id="pipelineStageDetail" class="text-[11px] text-slate-600 font-medium truncate max-w-xl">
              Click any stage pill to inspect live pipeline status &amp; boundary rationale.
            </div>
          </div>
          <div class="flex items-stretch space-x-1.5 overflow-x-auto pb-1">
            ${pillsHtml}
          </div>
        </div>
      `;
      return data;
    } catch (e) {
      container.innerHTML = `<div class="bg-amber-50 border-b border-amber-200 px-6 py-2 text-xs text-amber-800">Pipeline context sync pending (${e.message})</div>`;
      return null;
    }
  }

  function _selectPipelineStage(idx) {
    const stages = window.ResQ._lastPipelineStages || [];
    const st = stages[idx];
    const el = document.getElementById("pipelineStageDetail");
    if (!st || !el) return;
    const badge = st.access === "COMMAND" ? "⚡ AGENCY COMMANDS" : st.access === "READ_EXTRA" ? "👁️ EXTRA READ-ONLY CONTEXT" : "🔒 AIR-GAPPED / MASKED";
    el.innerHTML = `<strong>${st.name} [${badge}]:</strong> ${st.summary}`;
  }

  function connectCOPWebSocket(role, onMessage, statusElId = "wsStatus") {
    const wsProto = API_BASE.startsWith("https") ? "wss" : "ws";
    const host = API_BASE.replace(/^https?:\/\//, "");
    const ws = new WebSocket(`${wsProto}://${host}/ws/v1/cop/${encodeURIComponent(role)}`);
    ws.onopen = () => {
      const el = document.getElementById(statusElId);
      if (el) el.innerText = "WS: LIVE";
    };
    ws.onmessage = (ev) => {
      try {
        const payload = JSON.parse(ev.data);
        onMessage && onMessage(payload);
      } catch (_) {}
    };
    ws.onclose = () => {
      const el = document.getElementById(statusElId);
      if (el) el.innerText = "WS: RECONNECTING";
      setTimeout(() => connectCOPWebSocket(role, onMessage, statusElId), 3000);
    };
    return ws;
  }

  global.ResQ = {
    API_BASE,
    ROLE_ROUTE_MAP,
    showToast,
    guardSession,
    logout,
    apiFetch,
    startClock,
    renderPipelineRibbon,
    _selectPipelineStage,
    _lastPipelineStages: [],
    connectCOPWebSocket,
  };
})(window);

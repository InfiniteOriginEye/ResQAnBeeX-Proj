/**
 * Shared role-aware navigation & authenticated fetch helper for ResQAnBeeX consoles.
 * Zero build step — attaches `window.ConsoleNav`.
 * Supports `?role=<ROLE>` URL override for quick role-switching verification.
 */
window.ConsoleNav = (function () {
  const DEFAULT_CONFIG = {
    apiKey: "dev-key-change-me",
    role: "DEV",
    s1BaseUrl: "http://localhost:18001",
    s2BaseUrl: "http://localhost:18002",
    s3BaseUrl: "http://localhost:18003",
    s45BaseUrl: "http://localhost:18004",
    s6BaseUrl: "http://localhost:18006",
    s8BaseUrl: "http://localhost:18008",
    s9BaseUrl: "http://localhost:18009",
    s10BaseUrl: "http://localhost:18010",
    s1WsUrl: "ws://localhost:18001/ws/incidents",
    refreshMs: 5000,
  };

  let _config = null;
  let _whoami = null;

  function getConfig() {
    if (_config) return _config;
    const user = window.CONSOLE_CONFIG || {};
    const params = new URLSearchParams(window.location.search || "");
    const queryRole = params.has("role") ? params.get("role") : undefined;
    _config = { ...DEFAULT_CONFIG, ...user };
    if (queryRole !== undefined) {
      _config.role = queryRole;
    }
    return _config;
  }

  function authHeaders() {
    const c = getConfig();
    const headers = { "Content-Type": "application/json" };
    if (c.apiKey) headers["X-API-Key"] = c.apiKey;
    if (c.role && c.role.trim()) headers["X-Role"] = c.role.trim();
    return headers;
  }

  async function apiFetch(url, options = {}) {
    const headers = {
      ...authHeaders(),
      ...(options.headers || {}),
    };
    const res = await fetch(url, { ...options, headers });
    if (!res.ok) {
      const text = await res.text();
      let detail = text;
      try {
        const parsed = JSON.parse(text);
        detail = parsed.detail !== undefined ? parsed.detail : text;
      } catch (_ignore) {
        detail = text;
      }
      const err = new Error(`HTTP ${res.status}: ${JSON.stringify(detail)}`);
      err.status = res.status;
      err.detail = detail;
      throw err;
    }
    const ct = res.headers.get("content-type") || "";
    if (ct.includes("application/json")) return res.json();
    return res.text();
  }

  function showWarningBanner(message) {
    if (typeof document === "undefined") return;
    let banner = document.getElementById("console-nav-banner");
    if (!banner) {
      banner = document.createElement("div");
      banner.id = "console-nav-banner";
      banner.className = "cn-banner";
      document.body.insertBefore(banner, document.body.firstChild);
    }
    banner.textContent = String(message);
  }

  async function loadWhoami(force = false) {
    if (_whoami && !force) return _whoami;
    const c = getConfig();
    const res = await fetch(`${c.s1BaseUrl}/api/v1/auth/whoami`, {
      headers: authHeaders(),
    });
    if (!res.ok) throw new Error(`whoami failed: ${res.status}`);
    _whoami = await res.json();
    return _whoami;
  }

  function canAccess(module, level = "R") {
    if (!_whoami) return false;
    const actual = (_whoami.modules && _whoami.modules[module]) || "-";
    const order = { "-": 0, S: 1, R: 2, W: 3, F: 4 };
    return (order[actual] || 0) >= (order[level] || 0);
  }

  function canWrite(module) {
    if (!_whoami) return false;
    const actual = (_whoami.modules && _whoami.modules[module]) || "-";
    return actual === "W" || actual === "F";
  }

  function applyNavFilter() {
    if (typeof document === "undefined") return;
    document.querySelectorAll("[data-module]").forEach((el) => {
      const mod = el.getAttribute("data-module");
      const level = el.getAttribute("data-level") || "R";
      if (!canAccess(mod, level)) {
        el.style.display = "none";
        el.setAttribute("aria-hidden", "true");
      } else {
        el.style.display = "";
        el.removeAttribute("aria-hidden");
      }
    });
  }

  function updateRoleBadges() {
    if (typeof document === "undefined" || !_whoami) return;
    document.querySelectorAll("[data-role-badge]").forEach((el) => {
      el.textContent = `Role: ${_whoami.role}`;
    });
  }

  async function init() {
    try {
      await loadWhoami();
      applyNavFilter();
      updateRoleBadges();
      return _whoami;
    } catch (_err) {
      showWarningBanner(
        "Cannot load role info — S1 unreachable. Showing all nav links (dev mode fallback)."
      );
      _whoami = null;
      return null;
    }
  }

  return {
    getConfig,
    apiFetch,
    authHeaders,
    loadWhoami,
    canAccess,
    canWrite,
    applyNavFilter,
    init,
    getWhoami: () => _whoami,
  };
})();

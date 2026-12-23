const QUICK_ROLES = [
  { role: "NDMA-APEX",  pin: "1001", cls: "bg-purple-50 hover:bg-purple-100 border-purple-200 text-purple-900", label: "NDMA Apex", tier: "Tier 0 — Apex", org: "NDMA National HQ", route: "/apps/ndma-apex/", cmd: "Commands M3 Intervention Ladder, National Assets & Funds" },
  { role: "NDMA-MON",   pin: "1002", cls: "bg-purple-50 hover:bg-purple-100 border-purple-200 text-purple-900", label: "NDMA Monitor", tier: "Tier 0 — Watch", org: "NDMA Watchtower", route: "/apps/ndma-mon/", cmd: "Read-Only National Pipeline & SLA Watchtower (Zero Lock)" },
  { role: "NDMA-AUD",   pin: "1003", cls: "bg-violet-50 hover:bg-violet-100 border-violet-200 text-violet-900", label: "NDMA Audit", tier: "Tier 0 — Audit", org: "WORM Audit Cell", route: "/apps/ndma-audit/", cmd: "Commands M11 SHA-256 Chain, XAI SHAP & DPDP Audit" },
  { role: "CDAC-ADMIN", pin: "8001", cls: "bg-slate-100 hover:bg-slate-200 border-slate-300 text-slate-900", label: "C-DAC Admin", tier: "Tier 0 — Admin", org: "C-DAC Systems", route: "/apps/cdac-admin/", cmd: "Commands M12 Break-Glass & M13 Scenario Drills" },
  { role: "NIC-INFRA",  pin: "8002", cls: "bg-slate-100 hover:bg-slate-200 border-slate-300 text-slate-900", label: "NIC Infra", tier: "Tier 0 — Infra", org: "NIC Cloud", route: "/apps/nic-infra/", cmd: "Commands M12 Cloud/k3s Nodes, Cache & Network Residency" },

  { role: "SDMA-COM",   pin: "2001", cls: "bg-blue-50 hover:bg-blue-100 border-blue-200 text-blue-900", label: "SDMA Comm.", tier: "Tier 1 — State", org: "KSDMA Commissioner", route: "/apps/sdma-state/", cmd: "Commands State Apex Approval, SDRF & M10 SITREP Sign-off" },
  { role: "SEOC-DUTY",  pin: "2002", cls: "bg-blue-50 hover:bg-blue-100 border-blue-200 text-blue-900", label: "SEOC Duty", tier: "Tier 1 — State", org: "Kerala SEOC", route: "/apps/seoc-duty/", cmd: "Commands M1 Cluster Review, M2 AI Triage & SITREP Draft" },
  { role: "SEOC-MISSN", pin: "2003", cls: "bg-blue-50 hover:bg-blue-100 border-blue-200 text-blue-900", label: "SEOC Mission", tier: "Tier 1 — State", org: "SEOC Mission Desk", route: "/apps/seoc-mission/", cmd: "Commands M3 Mission Creation, ROE Binding & SLA Gate" },
  { role: "IMD-OPS",    pin: "7001", cls: "bg-cyan-50 hover:bg-cyan-100 border-cyan-200 text-cyan-900", label: "IMD Ops", tier: "Tier 1 — Agency", org: "India Met Dept.", route: "/apps/imd-ops/", cmd: "Commands M1 CAP 1.2 Alerts, DWR Radar & CWC River Watch" },
  { role: "DGCA-AUD",   pin: "9001", cls: "bg-teal-50 hover:bg-teal-100 border-teal-200 text-teal-900", label: "DGCA Airspace", tier: "Tier 1 — Regulator", org: "DGCA / MoCA", route: "/apps/dgca-aud/", cmd: "Commands Airspace TFR/NOTAM, NPNT & Civil Corridor Buffer" },
  { role: "WPC-AUD",    pin: "9002", cls: "bg-teal-50 hover:bg-teal-100 border-teal-200 text-teal-900", label: "WPC Spectrum", tier: "Tier 1 — Regulator", org: "WPC / DoT", route: "/apps/wpc-aud/", cmd: "Commands 5G SA / Sub-GHz / mmWave Drone Spectrum" },

  { role: "DEOC-OPS",   pin: "3001", cls: "bg-sky-50 hover:bg-sky-100 border-sky-200 text-sky-900", label: "DEOC Ops", tier: "Tier 2 — District", org: "Wayanad DDMA", route: "/apps/deoc-district/", cmd: "Commands M1 District Intake, Infra Breaches & Shelters" },
  { role: "POL-112",    pin: "7002", cls: "bg-indigo-50 hover:bg-indigo-100 border-indigo-200 text-indigo-900", label: "Police 112", tier: "Tier 2 — ERSS", org: "ERSS 112 Police", route: "/apps/pol-112/", cmd: "Commands 112 CAD Dispatch & Emergency Traffic Cordon" },
  { role: "BC-IC",      pin: "4001", cls: "bg-emerald-50 hover:bg-emerald-100 border-emerald-200 text-emerald-900", label: "Base Camp IC", tier: "Tier 2 — Camp", org: "Forward Base Camp", route: "/apps/bc-ic/", cmd: "Commands M3→M4 Mission Execution, Closure & SOS Escalation" },
  { role: "BC-SWARM",   pin: "4002", cls: "bg-emerald-50 hover:bg-emerald-100 border-emerald-200 text-emerald-900", label: "BC Swarm", tier: "Tier 2 — Camp", org: "Base Camp Swarm", route: "/apps/bc-swarm/", cmd: "Commands M4 Central Mother Proposals, Legions & Battery Dock" },
  { role: "BC-RESCUE",  pin: "4003", cls: "bg-emerald-50 hover:bg-emerald-100 border-emerald-200 text-emerald-900", label: "BC Rescue", tier: "Tier 2 — Camp", org: "Base Camp Rescue", route: "/apps/bc-rescue/", cmd: "Commands M6 Survivor Board & Ground Team Tasking" },
  { role: "BC-ROUTE",   pin: "4004", cls: "bg-emerald-50 hover:bg-emerald-100 border-emerald-200 text-emerald-900", label: "BC Route", tier: "Tier 2 — Camp", org: "Base Camp Route", route: "/apps/bc-route/", cmd: "Commands M7 Hazard-Aware Corridors & Stretcher LZ" },
  { role: "BC-COMMS",   pin: "4005", cls: "bg-emerald-50 hover:bg-emerald-100 border-emerald-200 text-emerald-900", label: "BC Comms", tier: "Tier 2 — Camp", org: "Base Camp Comms", route: "/apps/bc-comms/", cmd: "Commands M9 5G Self-Healing Mesh & Relay Deployment" },
  { role: "BC-LIAISON", pin: "4006", cls: "bg-emerald-50 hover:bg-emerald-100 border-emerald-200 text-emerald-900", label: "BC Liaison", tier: "Tier 2 — Camp", org: "Base Camp Liaison", route: "/apps/bc-liaison/", cmd: "Commands Army/PWD/KSEB Inter-Agency Logistics & Sitrep" },
  { role: "MED-COORD",  pin: "6001", cls: "bg-rose-50 hover:bg-rose-100 border-rose-200 text-rose-900", label: "Medical EMS", tier: "Tier 2 — Medical", org: "108 EMS / Health", route: "/apps/med-coord/", cmd: "Commands M8 START Triage, Med-Drones, 108 & Telemed" },

  { role: "FLD-CMDR",   pin: "5001", cls: "bg-amber-50 hover:bg-amber-100 border-amber-200 text-amber-900", label: "Field Cmdr", tier: "Tier 3 — Field", org: "NDRF / SDRF", route: "/apps/fld-cmdr/", cmd: "Commands M7 Field Squads, Pings, LZ & M6 Confirmation" },
  { role: "FLD-RES",    pin: "5002", cls: "bg-amber-50 hover:bg-amber-100 border-amber-200 text-amber-900", label: "Rescuer HUD", tier: "Tier 3 — Field", org: "Field Unit", route: "/apps/fld-res/", cmd: "Commands M6 Extraction Checklist & Confirm Safe + 3s SOS" },
];

const ROLE_MAP = Object.fromEntries(QUICK_ROLES.map((r) => [r.role, r]));

function updateRoleInfo() {
  const role = document.getElementById("roleSelect").value;
  const meta = ROLE_MAP[role];
  if (!meta) return;
  document.getElementById("roleLabelText").innerText = meta.label;
  document.getElementById("roleOrgText").innerText = meta.org;
  const badge = document.getElementById("roleTierBadge");
  badge.className = `tier-badge ${meta.cls}`;
  badge.innerText = meta.tier;
  document.getElementById("roleCommandText").innerText = `⚡ Commands: ${meta.cmd}`;
  document.getElementById("roleRouteText").innerText = `Separated App Route → ${meta.route}`;
}

function quickLogin(role, pin) {
  document.getElementById("roleSelect").value = role;
  document.getElementById("pinInput").value = pin;
  updateRoleInfo();
  setTimeout(() => {
    document.getElementById("loginForm").dispatchEvent(new Event("submit", { cancelable: true }));
  }, 100);
}

async function doLogin(e) {
  e.preventDefault();
  const role = document.getElementById("roleSelect").value;
  const pin = document.getElementById("pinInput").value;
  document.getElementById("errorBox").classList.add("hidden");
  document.getElementById("loginBtnText").innerText = "Authenticating…";
  try {
    const data = await ResQ.apiFetch("/api/v1/auth/login", {
      method: "POST",
      body: JSON.stringify({ role, pin }),
    });
    sessionStorage.setItem("scac_token", data.token);
    sessionStorage.setItem("scac_role", role);
    window.location.href = data.console_route;
  } catch {
    document.getElementById("errorBox").classList.remove("hidden");
    document.getElementById("loginBtnText").innerText = "Authenticate & Launch Separated Frontend";
  }
}

async function loadSysStatus() {
  try {
    const d = await ResQ.apiFetch("/api/v1/system/status");
    document.getElementById("sysStatus").innerText = `NIC Sovereign Grid: ONLINE • Incident ${d.incident_id} • ${d.active_drones} Drones Active`;
  } catch {
    document.getElementById("sysStatus").innerText = "NIC Grid: Connecting…";
  }
}

function renderQuickGrid() {
  const grid = document.getElementById("quickGrid");
  grid.innerHTML = QUICK_ROLES.map(
    (r) => `
    <button type="button" onclick="quickLogin('${r.role}','${r.pin}')"
      class="border ${r.cls} rounded-lg p-2 text-left transition shadow-2xs">
      <div class="font-bold truncate">${r.role}</div>
      <div class="text-[10px] opacity-80 truncate">${r.label}</div>
      <div class="font-mono text-[10px] font-bold mt-0.5">PIN: ${r.pin}</div>
    </button>`
  ).join("");
}

window.onload = () => {
  renderQuickGrid();
  updateRoleInfo();
  loadSysStatus();
};

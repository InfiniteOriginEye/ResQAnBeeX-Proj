/**
 * Node pure-logic & static XSS safety smoke test for frontends/shared/map-view.js
 * Run: node frontends/shared/scripts/map-smoke.mjs
 */
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const mapViewPath = path.resolve(__dirname, "..", "map-view.js");
const require = createRequire(import.meta.url);
const mapView = require(mapViewPath);

const {
  severityColor,
  triageColor,
  missionStyle,
  backoffSequence,
  joinPipelineData,
  buildIncidentPopupData,
  buildBasePopupData,
  buildHazardPopupData,
  buildMissionPopupData,
  buildIncidentPopup,
} = mapView;

// 1. severityColor
assert.equal(severityColor("low"), "#22c55e");
assert.equal(severityColor("LOW"), "#22c55e");
assert.equal(severityColor("medium"), "#eab308");
assert.equal(severityColor("high"), "#f97316");
assert.equal(severityColor("critical"), "#ef4444");
assert.equal(severityColor("unknown"), "#6b7280");
assert.equal(severityColor(undefined), "#6b7280");
assert.equal(severityColor("unrecognized"), "#6b7280");
console.log("PASS: severityColor assertions");

// 2. triageColor (case-insensitive override + fallback)
assert.equal(triageColor("HIGH", "low"), "#f97316");
assert.equal(triageColor("CRITICAL", "low"), "#ef4444");
assert.equal(triageColor("medium", "critical"), "#eab308");
assert.equal(triageColor(null, "low"), "#22c55e");
assert.equal(triageColor(undefined, "high"), "#f97316");
assert.equal(triageColor("", "medium"), "#eab308");
console.log("PASS: triageColor assertions");

// 3. missionStyle
const assigned = missionStyle("assigned", "HIGH", "low");
assert.equal(assigned.dashArray, null);
assert.equal(assigned.color, "#f97316");

const completed = missionStyle("completed", "CRITICAL", "low");
assert.equal(completed.dashArray, "5,10");
assert.equal(completed.color, "#22c55e");

const aborted = missionStyle("aborted", "LOW", "low");
assert.equal(aborted.dashArray, "10,10");
assert.equal(aborted.color, "#ef4444");

const inProgress = missionStyle("in_progress", "LOW", "low");
assert.equal(inProgress.dashArray, null);
assert.equal(inProgress.color, "#3b82f6");

assert.equal(missionStyle("rejected", "HIGH", "high"), null);
console.log("PASS: missionStyle assertions");

// 4. backoffSequence
assert.equal(backoffSequence(0), 1);
assert.equal(backoffSequence(1), 2);
assert.equal(backoffSequence(2), 4);
assert.equal(backoffSequence(3), 8);
assert.equal(backoffSequence(4), 16);
assert.equal(backoffSequence(5), 30);
assert.equal(backoffSequence(10), 30);
console.log("PASS: backoffSequence assertions");

// 5. joinPipelineData & buildIncidentPopupData
const sampleIncident = {
  id: "inc-1",
  title: "<script>alert(1)</script> Flash flood",
  incident_type: "flood",
  source: "manual",
  severity: "low",
  occurred_at: "2026-12-25T01:00:00Z",
  geohash: "ttn21ab",
  latitude: 28.6139,
  longitude: 77.209,
};
const sampleTriage = {
  id: "tri-1",
  incident_id: "inc-1",
  triage_level: "HIGH",
  priority_score: 82,
  response_tier: "state",
  triage_method: "rules",
};
const sampleDispatch = {
  id: "disp-1",
  incident_id: "inc-1",
  decision: "blocked",
  reasons: ["active_hazard:hz-fire-mumbai-01"],
};
const sampleMission = {
  id: "mis-1",
  incident_id: "inc-1",
  status: "assigned",
  nearest_base: "base-delhi-01",
  estimated_arrival_seconds: 600,
  assignments: [{ unit_id: "d-1" }, { unit_id: "p-1" }],
};

const joined = joinPipelineData(
  [sampleIncident],
  [sampleTriage],
  [sampleDispatch],
  [sampleMission]
);
assert.equal(joined.size, 1);
assert.equal(joined.get("inc-1").triage.triage_level, "HIGH");
assert.equal(joined.get("inc-1").dispatch.decision, "blocked");
assert.equal(joined.get("inc-1").mission.status, "assigned");

const popupData = buildIncidentPopupData(
  sampleIncident,
  sampleTriage,
  sampleDispatch,
  sampleMission
);
assert.equal(popupData.id, "inc-1");
assert.equal(popupData.title, "<script>alert(1)</script> Flash flood");
assert.equal(popupData.geohash, "ttn21ab");
assert.equal(popupData.triage.level, "HIGH");
assert.equal(popupData.triage.priorityScore, 82);
assert.equal(popupData.dispatch.decision, "blocked");
assert.deepEqual(popupData.dispatch.reasons, ["active_hazard:hz-fire-mumbai-01"]);
assert.equal(popupData.mission.nearestBase, "base-delhi-01");
assert.equal(popupData.mission.assignmentSummary, "2 unit(s)");
console.log("PASS: joinPipelineData & buildIncidentPopupData assertions");

// 6. buildBasePopupData, buildHazardPopupData, buildMissionPopupData
const basePopupData = buildBasePopupData({
  id: "base-delhi-01",
  name: "Delhi Central Emergency Base",
  latitude: 28.6139,
  longitude: 77.209,
  total_units: 14,
  total_reserved: 3,
  resources: {
    drone: {
      quadcopter: { quantity: 10, reserved_quantity: 3 },
      heavy_lift: { quantity: 4, reserved_quantity: 0 },
    },
  },
});
assert.equal(basePopupData.totalAvailable, 11);
assert.deepEqual(basePopupData.lines, [
  "drone — heavy_lift: 4/4 available",
  "drone — quadcopter: 7/10 available",
]);

const hzData = buildHazardPopupData({
  id: "hz-1",
  type: "fire",
  severity: "high",
  radius_km: 5,
  description: "Industrial fire",
});
assert.equal(hzData.type, "fire");
assert.equal(hzData.radiusKm, 5);

const misData = buildMissionPopupData({
  ...sampleMission,
  in_progress_at: "2026-12-25T01:05:00Z",
  last_touched_at: "2026-12-25T01:30:00Z",
  timeout_override_at: "2026-12-25T04:00:00Z",
  effective_timeout_at: "2026-12-25T04:00:00Z",
});
assert.equal(misData.unitCount, 2);
assert.equal(misData.inProgressAt, "2026-12-25T01:05:00Z");
assert.equal(misData.lastTouchedAt, "2026-12-25T01:30:00Z");
assert.equal(misData.timeoutOverrideAt, "2026-12-25T04:00:00Z");
assert.equal(misData.effectiveTimeoutAt, "2026-12-25T04:00:00Z");
assert.equal(
  mapView.formatTimeoutCountdown("2026-12-25T02:23:00Z", Date.parse("2026-12-25T01:00:00Z")),
  "times out in 1h 23m"
);
assert.equal(
  mapView.formatTimeoutCountdown("2026-12-25T00:55:00Z", Date.parse("2026-12-25T01:00:00Z")),
  "expired 5m ago"
);
console.log("PASS: base/hazard/mission popup data assertions");

// 7. buildIncidentPopup returns a DOM element (not an HTML string) using stub document
const prevDocument = globalThis.document;
globalThis.document = {
  createElement(tag) {
    return {
      tagName: tag.toUpperCase(),
      className: "",
      textContent: "",
      children: [],
      appendChild(child) {
        this.children.push(child);
        return child;
      },
    };
  },
};
try {
  const el = buildIncidentPopup({
    incident: sampleIncident,
    triage: sampleTriage,
    dispatch: sampleDispatch,
    mission: sampleMission,
  });
  assert.equal(typeof el, "object");
  assert.equal(el.tagName, "DIV");
  assert.equal(el.children[0].textContent, "<script>alert(1)</script> Flash flood");
} finally {
  globalThis.document = prevDocument;
}
console.log("PASS: buildIncidentPopup returns DOM element (no HTML string)");

// 8. Static XSS safety check: zero occurrences of innerHTML in map-view.js
const source = fs.readFileSync(mapViewPath, "utf8");
assert.equal(
  source.includes("innerHTML"),
  false,
  "map-view.js MUST NOT contain innerHTML anywhere"
);
console.log("PASS: static check — zero occurrences of innerHTML in map-view.js");

// 9. Pagination cap check (all 4 services enforce Query(le=200))
const requestedUrls = [];
const prevFetch = globalThis.fetch;
globalThis.fetch = async (url) => {
  requestedUrls.push(String(url));
  const u = new URL(String(url));
  const limit = Number(u.searchParams.get("limit"));
  const offset = Number(u.searchParams.get("offset"));
  assert.ok(limit >= 1 && limit <= 200, `limit out of bounds: ${limit}`);
  const total = 450;
  const count = Math.max(0, Math.min(limit, total - offset));
  return {
    ok: true,
    status: 200,
    async json() {
      return {
        items: Array.from({ length: count }, (_, i) => ({ id: `id-${offset + i}` })),
        total,
        limit,
        offset,
      };
    },
  };
};
try {
  const paged = await mapView.fetchPagedItems("http://localhost:18001/api/v1/incidents", 500, 5000);
  assert.equal(paged.items.length, 450);
  assert.equal(requestedUrls.length, 3);
} finally {
  globalThis.fetch = prevFetch;
}
console.log("PASS: fetchPagedItems respects le=200 cap across pages");
console.log("ALL MAP SMOKE TESTS PASSED");

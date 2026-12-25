import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const __dirname = path.dirname(fileURLToPath(import.meta.url));
const viewPath = path.resolve(__dirname, "..", "analytics-view.js");
const analytics = require(viewPath);

// 1. Static XSS safety checks
const src = fs.readFileSync(viewPath, "utf8");
assert.equal(src.includes("innerHTML"), false, "analytics-view.js must never use innerHTML");
assert.equal(src.includes("textContent"), true, "analytics-view.js must use textContent");
assert.equal(src.includes("eval("), false, "analytics-view.js must never use eval(");
console.log("PASS static safety checks (no innerHTML, uses textContent, no eval)");

// 2. computeSince
const now = Date.parse("2026-12-25T12:00:00Z");
assert.equal(analytics.computeSince("1h", now), "2026-12-25T11:00:00.000Z");
assert.equal(analytics.computeSince("24h", now), "2026-12-24T12:00:00.000Z");
assert.equal(analytics.computeSince("7d", now), "2026-12-18T12:00:00.000Z");
assert.equal(analytics.computeSince("30d", now), "2026-11-25T12:00:00.000Z");
console.log("PASS computeSince");

// 3. formatSlaMetric
assert.equal(analytics.formatSlaMetric("x", 0.45), "450ms");
assert.equal(analytics.formatSlaMetric("x", 45.23), "45.2s");
assert.equal(analytics.formatSlaMetric("x", 3900), "1h 5m");
console.log("PASS formatSlaMetric");

// 4. formatUtilizationPct
assert.deepEqual(analytics.formatUtilizationPct(30), { text: "30.0%", value: 30, color: "green" });
assert.deepEqual(analytics.formatUtilizationPct(65), { text: "65.0%", value: 65, color: "amber" });
assert.deepEqual(analytics.formatUtilizationPct(92), { text: "92.0%", value: 92, color: "red" });
console.log("PASS formatUtilizationPct");

// 5. Aggregation helpers
const incAgg = analytics.aggregateIncidentsBySeverity([
  { severity: "high", incident_count: 3 },
  { severity: "HIGH", incident_count: 2 },
  { severity: "low", incident_count: 1 }
]);
assert.deepEqual(incAgg, { LOW: 1, MEDIUM: 0, HIGH: 5, CRITICAL: 0 });

const misAgg = analytics.aggregateMissionsByStatus([
  { status: "assigned", mission_count: 2 },
  { status: "completed", mission_count: 4 },
  { status: "aborted", mission_count: 1 }
]);
assert.deepEqual(misAgg, { assigned: 2, in_progress: 0, completed: 4, aborted: 1, rejected: 0 });
console.log("PASS aggregation helpers");

// 6. buildChartConfigs
const cfgs = analytics.buildChartConfigs({
  incidents: { items: [{ hour_bucket: "2026-12-25T10:00:00Z", severity: "high", incident_count: 3 }] },
  missions: { items: [{ day_bucket: "2026-12-25", status: "completed", mission_count: 2 }] },
  triage: { items: [{ day_bucket: "2026-12-25", triage_method: "hybrid", count: 5 }] }
});
assert.equal(cfgs.length, 3);
assert.equal(cfgs[0].type, "bar");
assert.equal(cfgs[1].type, "bar");
assert.equal(cfgs[2].type, "doughnut");
assert.deepEqual(cfgs[2].data.datasets[0].data, [0, 5, 0]);
console.log("PASS buildChartConfigs");

console.log("ALL ANALYTICS SMOKE CHECKS PASSED");

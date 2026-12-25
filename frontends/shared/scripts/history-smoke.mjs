/**
 * Node pure-logic & static XSS safety smoke test for frontends/shared/history-view.js
 * Run: node frontends/shared/scripts/history-smoke.mjs
 */
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const historyPath = path.resolve(__dirname, "..", "history-view.js");
const require = createRequire(import.meta.url);
const hv = require(historyPath);

const now = Date.parse("2026-12-25T10:00:00Z");

const sampleMissions = [
  {
    id: "m-1",
    status: "completed",
    incident_id: "inc-alpha-111",
    nearest_base: "base-delhi-01",
    assigned_at: "2026-12-25T09:50:00Z",
    completed_at: "2026-12-25T09:58:00Z",
  },
  {
    id: "m-2",
    status: "in_progress",
    incident_id: "inc-beta-222",
    nearest_base: "base-mumbai-01",
    assigned_at: "2026-12-25T09:30:00Z",
  },
  {
    id: "m-3",
    status: "aborted",
    incident_id: "inc-alpha-333",
    nearest_base: "base-delhi-01",
    assigned_at: "2026-12-23T10:00:00Z",
    aborted_at: "2026-12-23T11:05:00Z",
  },
];

// 1. filterMissions
assert.equal(hv.filterMissions(sampleMissions, { status: "completed", nowMs: now }).length, 1);
assert.equal(hv.filterMissions(sampleMissions, { incident_id: "alpha", nowMs: now }).length, 2);
assert.equal(hv.filterMissions(sampleMissions, { base_id: "base-mumbai-01", nowMs: now }).length, 1);
assert.equal(hv.filterMissions(sampleMissions, { time_range: "15m", nowMs: now }).length, 1);
assert.equal(hv.filterMissions(sampleMissions, { time_range: "1h", nowMs: now }).length, 2);
assert.equal(hv.filterMissions(sampleMissions, { time_range: "all", nowMs: now }).length, 3);
console.log("PASS: filterMissions assertions");

// 2. formatRelativeTime
assert.equal(hv.formatRelativeTime("2026-12-25T09:55:00Z", now), "5m ago");
assert.equal(hv.formatRelativeTime("2026-12-25T08:00:00Z", now), "2h ago");
assert.equal(hv.formatRelativeTime("2026-12-22T10:00:00Z", now), "3d ago");
console.log("PASS: formatRelativeTime assertions");

// 3. formatDuration
assert.equal(hv.formatDuration("2026-12-25T08:00:00Z", "2026-12-25T09:05:00Z"), "1h 5m");
assert.equal(hv.formatDuration("2026-12-25T08:00:00Z", null), "in progress");
console.log("PASS: formatDuration assertions");

// 4. statusColor & actorBadgeColor
assert.equal(hv.statusColor("in_progress"), "#3b82f6");
assert.equal(hv.statusColor("completed"), "#22c55e");
assert.equal(hv.statusColor("aborted"), "#ef4444");
assert.equal(hv.statusColor("rejected"), "#6b7280");
assert.equal(typeof hv.statusColor("assigned"), "string");

assert.equal(hv.actorBadgeColor("pipeline"), "#64748b");
assert.equal(hv.actorBadgeColor("operator"), "#2563eb");
assert.equal(hv.actorBadgeColor("sweeper"), "#f97316");
console.log("PASS: statusColor & actorBadgeColor assertions");

// 5. buildEventRow
const evRow = hv.buildEventRow({
  id: "ev-1",
  event_type: "extended",
  actor: "operator",
  event_data: { extra_minutes: 60, reason: "rising water" },
  created_at: "2026-12-25T09:40:00Z",
});
assert.equal(evRow.eventType, "extended");
assert.equal(evRow.actor, "operator");
assert.equal(evRow.actorColor, "#2563eb");
assert.deepEqual(evRow.summaryPairs, [
  { key: "extra_minutes", value: "60" },
  { key: "reason", value: "rising water" },
]);
console.log("PASS: buildEventRow assertions");

// 6. Static XSS safety checks
const source = fs.readFileSync(historyPath, "utf8");
assert.equal(source.includes("innerHTML"), false, "history-view.js MUST NOT contain innerHTML");
assert.equal(source.includes("textContent"), true, "history-view.js MUST use textContent");
console.log("PASS: static check — zero innerHTML, uses textContent");
console.log("ALL HISTORY SMOKE TESTS PASSED");

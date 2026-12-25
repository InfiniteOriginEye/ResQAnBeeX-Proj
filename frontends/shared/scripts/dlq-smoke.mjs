import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const __dirname = path.dirname(fileURLToPath(import.meta.url));
const dlqViewPath = path.resolve(__dirname, "..", "dlq-view.js");
const dlqView = require(dlqViewPath);

// 1. Static XSS / safety analysis
const src = fs.readFileSync(dlqViewPath, "utf8");
assert.equal(src.includes("innerHTML"), false, "dlq-view.js must never use innerHTML");
assert.equal(src.includes("textContent"), true, "dlq-view.js must use textContent");
assert.equal(src.includes("eval("), false, "dlq-view.js must never use eval(");
console.log("PASS static safety checks (no innerHTML, uses textContent, no eval)");

// 2. Config fallback defaults when window.DLQ_CONFIG is missing
const cfg = dlqView.resolveConfig({});
assert.equal(cfg.refreshMs, 30000);
assert.equal(cfg.maxEntriesPerService, 100);
assert.deepEqual(Object.keys(cfg.services).sort(), ["s1", "s10", "s3", "s45", "s6", "s8", "s9"]);
console.log("PASS config fallback defaults");

// 3. Relative time and duration formatting
const now = Date.parse("2026-12-25T12:00:00Z");
assert.equal(dlqView.formatRelativeTime("2026-12-25T11:55:00Z", now), "5m ago");
assert.equal(dlqView.formatRelativeTime("2026-12-25T10:00:00Z", now), "2h ago");
assert.equal(dlqView.formatRelativeTime("2026-12-22T12:00:00Z", now), "3d ago");
assert.equal(
  dlqView.formatDuration("2026-12-25T10:00:00Z", "2026-12-25T11:05:00Z"),
  "1h 5m"
);
console.log("PASS formatRelativeTime and formatDuration");

// 4. Service display names
assert.equal(dlqView.serviceDisplayName("s1"), "S1 Incident Intake");
assert.equal(dlqView.serviceDisplayName("s45"), "S4/S5 Drone Stack");
console.log("PASS serviceDisplayName");

// 5. filterEntries (single, type, since, errorContains, combined)
const sample = [
  {
    id: "11111111-2222-3333-4444-555555555555",
    service_id: "s1",
    service_name: "S1 Incident Intake",
    dlq_type: "outbox",
    failed_at: "2026-12-25T11:50:00Z",
    attempts: 10,
    last_error: "Kafka Broker timeout"
  },
  {
    id: "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
    service_id: "s6",
    service_name: "S6 Emergency Integration",
    dlq_type: "consumer",
    failed_at: "2026-12-25T09:00:00Z",
    attempts: 3,
    last_error: "Invalid JSON payload"
  }
];
assert.equal(dlqView.filterEntries(sample, { service: "all" }).length, 2);
assert.equal(dlqView.filterEntries(sample, { service: "s1" }).length, 1);
assert.equal(dlqView.filterEntries(sample, { dlqType: "consumer" }).length, 1);
assert.equal(dlqView.filterEntries(sample, { since: "2026-12-25T11:00:00Z" }).length, 1);
assert.equal(dlqView.filterEntries(sample, { errorContains: "kafka" }).length, 1);
assert.equal(
  dlqView.filterEntries(sample, {
    service: "s1",
    dlqType: "outbox",
    errorContains: "TIMEOUT"
  }).length,
  1
);
assert.equal(
  dlqView.filterEntries(sample, { service: "s1", dlqType: "consumer" }).length,
  0
);
console.log("PASS filterEntries");

// 6. buildDlqRow
const row = dlqView.buildDlqRow(sample[0], now);
assert.equal(row.service, "S1 Incident Intake");
assert.equal(row.dlq_type, "outbox");
assert.equal(row.id_short, "11111111");
assert.equal(row.failed_at_relative, "10m ago");
assert.equal(row.attempts, 10);
assert.equal(row.dlq_type_badge_color, "amber");
const consumerRow = dlqView.buildDlqRow(sample[1], now);
assert.equal(consumerRow.dlq_type_badge_color, "blue");
console.log("PASS buildDlqRow");

console.log("ALL DLQ SMOKE CHECKS PASSED");

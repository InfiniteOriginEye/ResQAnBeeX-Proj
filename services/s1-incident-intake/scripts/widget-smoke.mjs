import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const widget = require("../../../frontends/shared/s1-incident-widget.js");

// 1. Assert exponential reconnect backoff sequence: [1, 2, 4, 8, 16, 30, 30, 30]
const actualBackoff = [0, 1, 2, 3, 4, 5, 6, 7].map((attempt) =>
  widget.getReconnectDelaySeconds(attempt)
);
assert.deepEqual(actualBackoff, [1, 2, 4, 8, 16, 30, 30, 30]);

// 2. Assert severity color map including unknown fallback
assert.equal(widget.getSeverityColor("low"), "#22c55e");
assert.equal(widget.getSeverityColor("medium"), "#eab308");
assert.equal(widget.getSeverityColor("high"), "#f97316");
assert.equal(widget.getSeverityColor("critical"), "#ef4444");
assert.equal(widget.getSeverityColor("unknown"), "#6b7280");
assert.equal(widget.getSeverityColor("EXTREME"), "#6b7280");
assert.equal(widget.getSeverityColor(null), "#6b7280");
assert.equal(widget.getSeverityColor("CRITICAL"), "#ef4444");

// 3. Assert incident_type list is sorted A-Z with "other" last
const types = widget.INCIDENT_TYPES;
assert.equal(types[types.length - 1], "other");
const sortedPrefix = [...types.slice(0, -1)].sort();
assert.deepEqual(types.slice(0, -1), sortedPrefix);

// 4. Assert UTC conversion helper returns ISO string with trailing Z
const iso = widget.toUtcIsoString("2026-12-24T12:00");
assert.ok(iso && iso.endsWith("Z"), `Expected UTC ISO string, got: ${iso}`);
assert.equal(widget.toUtcIsoString("not-a-date"), null);

console.log("widget-smoke: OK", {
  backoff: actualBackoff,
  colors: widget.SEVERITY_COLORS,
  incidentTypeCount: types.length,
});

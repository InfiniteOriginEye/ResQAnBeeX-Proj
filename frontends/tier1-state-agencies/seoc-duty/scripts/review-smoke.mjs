import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import {
  buildReviewRow,
  computeSlaCountdown,
  filterReviews,
  formatAge,
  severityColor,
  statusBadge,
} from "../review-queue.js";

const now = Date.parse("2026-12-25T12:00:00Z");

// computeSlaCountdown
assert.equal(computeSlaCountdown("2026-12-25T12:01:23Z", now), "1:23");
assert.equal(computeSlaCountdown("2026-12-25T11:59:50Z", now), "expired");
assert.equal(computeSlaCountdown("2026-12-25T12:00:00Z", now), "0:00");

// formatAge
assert.equal(formatAge("2026-12-25T11:58:00Z", now), "2m ago");
assert.equal(formatAge("2026-12-25T11:00:00Z", now), "1h ago");

// severityColor & statusBadge
assert.equal(severityColor("HIGH"), "#ea580c");
assert.equal(statusBadge("pending").label, "Pending");
assert.equal(typeof statusBadge("pending").color, "string");

// filterReviews & buildReviewRow
const items = [
  {
    incident_id: "inc-1",
    incident_title: "Flood",
    city: "delhi",
    severity: "high",
    status: "pending",
    triage_level: "HIGH",
    triage_method: "hybrid",
    priority_score: 85,
    sla_deadline_at: "2026-12-25T12:01:23Z",
    triaged_at: "2026-12-25T11:58:00Z",
  },
  {
    incident_id: "inc-2",
    incident_title: "Traffic",
    city: "mumbai",
    severity: "low",
    status: "approved",
    triage_level: "LOW",
    triage_method: "rules",
    priority_score: 30,
    sla_deadline_at: "2026-12-25T12:01:00Z",
    triaged_at: "2026-12-25T11:00:00Z",
  },
];
const filtered = filterReviews(items, { status: "pending", city: "delhi", severity: "high" });
assert.equal(filtered.length, 1);
const vm = buildReviewRow(filtered[0], now);
assert.equal(vm.slaLabel, "1:23");
assert.equal(vm.ageLabel, "2m ago");
assert.equal(vm.isPending, true);

// Static safety checks: no innerHTML, uses textContent
const here = path.dirname(fileURLToPath(import.meta.url));
const jsSrc = fs.readFileSync(path.join(here, "..", "review-queue.js"), "utf-8");
assert.equal(jsSrc.includes("innerHTML"), false, "review-queue.js must not use innerHTML");
assert.equal(jsSrc.includes("textContent"), true, "review-queue.js must use textContent");

console.log("REVIEW SMOKE PASS: all assertions succeeded (no innerHTML, textContent verified)");

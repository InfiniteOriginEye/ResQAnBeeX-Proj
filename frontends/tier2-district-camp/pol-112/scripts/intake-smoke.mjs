import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import {
  buildIncidentPayload,
  buildIncidentRow,
  districtFilter,
  formatRelativeTime,
} from "../intake-112.js";

const payload = buildIncidentPayload(
  {
    title: "River breach",
    description: "Water rising",
    incident_type: "flood",
    severity: "high",
    latitude: 28.6139,
    longitude: 77.209,
    affected_people_estimate: 12,
    source_event_id: "ev-1",
  },
  "2026-12-25T12:00:00Z"
);
assert.equal(payload.source, "112");
assert.equal(payload.channel, "112");
assert.equal(payload.metadata_json.affected_people_estimate, 12);

const filtered = districtFilter(
  [
    { id: "1", latitude: 28.65, longitude: 77.21 },
    { id: "2", latitude: 19.08, longitude: 72.88 },
  ],
  "delhi"
);
assert.equal(filtered.length, 1);
assert.equal(filtered[0].id, "1");

const row = buildIncidentRow(
  {
    id: "abcd-1234",
    latitude: 28.6139,
    longitude: 77.209,
    incident_type: "flood",
    severity: "high",
    title: "Flood",
    occurred_at: "2026-12-25T11:55:00Z",
  },
  { triage_level: "CRITICAL" },
  { decision: "ready" },
  { status: "in_progress" }
);
assert.equal(row.district, "delhi");
assert.equal(row.triageStatus, "CRITICAL");
assert.equal(row.dispatchStatus, "ready");
assert.equal(row.missionStatus, "in_progress");

assert.equal(formatRelativeTime("2026-12-25T11:58:00Z", Date.parse("2026-12-25T12:00:00Z")), "2m ago");

const here = path.dirname(fileURLToPath(import.meta.url));
for (const file of ["intake-112.js", "district-incidents.js"]) {
  const src = fs.readFileSync(path.join(here, "..", file), "utf-8");
  assert.equal(src.includes("innerHTML"), false, `${file} must not use innerHTML`);
  assert.equal(src.includes("textContent"), true, `${file} must use textContent`);
}

console.log("INTAKE SMOKE PASS: all assertions succeeded");

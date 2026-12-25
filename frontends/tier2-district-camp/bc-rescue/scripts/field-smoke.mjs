import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import {
  aggregateSurvivorsByCity,
  buildFieldMissionCard,
  extractSurvivorEstimate,
  formatWaypointSummary,
} from "../field.js";

assert.equal(extractSurvivorEstimate({ metadata_json: { affected_people_estimate: 25 } }), 25);
assert.equal(extractSurvivorEstimate({ metadata_json: {} }), 0);

const agg = aggregateSurvivorsByCity([
  { metadata_json: { city: "delhi", affected_people_estimate: 40 } },
  { metadata_json: { city: "delhi", affected_people_estimate: 10 } },
  { metadata_json: { city: "kolkata", affected_people_estimate: 15 } },
]);
assert.equal(agg.total, 65);
assert.equal(agg.rows[0].city, "delhi");
assert.equal(agg.rows[0].affected, 50);

const wps = formatWaypointSummary({
  waypoints: [
    { sequence: 1, label: "base", latitude: 28.6139, longitude: 77.209, eta_seconds: 0 },
    { sequence: 2, label: "incident", latitude: 28.65, longitude: 77.22, eta_seconds: 600 },
  ],
});
assert.equal(wps.length, 2);
assert.equal(wps[1].etaSeconds, 600);

const card = buildFieldMissionCard(
  { id: "m-12345678", nearest_base: "base-delhi-01", status: "in_progress" },
  { title: "Collapse", metadata_json: { affected_people_estimate: 12 } }
);
assert.equal(card.survivors, 12);

const here = path.dirname(fileURLToPath(import.meta.url));
const src = fs.readFileSync(path.join(here, "..", "field.js"), "utf-8");
assert.equal(src.includes("innerHTML"), false);
assert.equal(src.includes("textContent"), true);

console.log("FIELD SMOKE PASS: all assertions succeeded");

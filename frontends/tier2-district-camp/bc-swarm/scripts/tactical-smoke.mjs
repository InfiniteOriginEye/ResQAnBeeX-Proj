import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import {
  buildMissionRow,
  extractDroneUnitIds,
  filterActiveMissions,
  formatEta,
  formatFleetState,
  formatTelemetry,
  missionStatusColor,
} from "../tactical.js";

assert.equal(missionStatusColor("in_progress"), "#2563eb");
assert.equal(missionStatusColor("aborted"), "#dc2626");
assert.equal(formatEta(720), "12m");
assert.equal(formatEta(3900), "1h 5m");

const mission = {
  id: "12345678-abcd",
  incident_id: "inc-9999",
  nearest_base: "base-delhi-01",
  status: "in_progress",
  estimated_arrival_seconds: 600,
  assignments: [{ unit_id: "d-1" }, { unit_id: "d-2" }],
};
assert.deepEqual(extractDroneUnitIds(mission), ["d-1", "d-2"]);
assert.equal(filterActiveMissions([mission, { status: "completed" }]).length, 1);

const vm = buildMissionRow(mission);
assert.equal(vm.droneCount, 2);
assert.equal(vm.eta, "10m");

const fsRows = formatFleetState({
  bases: [{ base_id: "base-delhi-01", reserved_by_subtype: { "drone:quadcopter": 2, "drone:heavy_lift": 1 } }],
});
assert.equal(fsRows[0].totalReserved, 3);
assert.match(formatTelemetry({ drone_id: "u1", latitude: 28.6139, longitude: 77.209, battery_pct: 82 }), /bat=82%/);

const here = path.dirname(fileURLToPath(import.meta.url));
const src = fs.readFileSync(path.join(here, "..", "tactical.js"), "utf-8");
assert.equal(src.includes("innerHTML"), false);
assert.equal(src.includes("textContent"), true);

console.log("TACTICAL SMOKE PASS: all assertions succeeded");

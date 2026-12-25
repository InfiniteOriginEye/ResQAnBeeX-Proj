import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import {
  buildBaseUtilRow,
  computeActiveMissionCounts,
  formatMetricsCard,
  formatTimeAgo,
} from "../situation.js";

const cards = formatMetricsCard(
  { last_24h: { incidents: 7, missions_completed: 3, missions_aborted: 1 } },
  4
);
assert.equal(cards.length, 4);
assert.equal(cards[0].value, 7);
assert.equal(cards[3].value, 4);

const counts = computeActiveMissionCounts([
  { status: "assigned" },
  { status: "in_progress" },
  { status: "in_progress" },
  { status: "completed" },
]);
assert.equal(counts.assigned, 1);
assert.equal(counts.in_progress, 2);
assert.equal(counts.completed, 1);

const baseRow = buildBaseUtilRow({
  base_id: "base-delhi-01",
  missions_24h: 2,
  missions_7d: 10,
  reserved: { "drone:quadcopter": 1, "drone:heavy_lift": 0 },
  capacity: { "drone:quadcopter": 10, "drone:heavy_lift": 4 },
});
assert.equal(baseRow.quadcopter, "1/10");
assert.equal(baseRow.heavyLift, "0/4");

const now = Date.parse("2026-12-25T12:00:00Z");
assert.equal(formatTimeAgo("2026-12-25T11:58:00Z", now), "2m ago");
assert.equal(formatTimeAgo("2026-12-25T10:00:00Z", now), "2h ago");

const here = path.dirname(fileURLToPath(import.meta.url));
const src = fs.readFileSync(path.join(here, "..", "situation.js"), "utf-8");
assert.equal(src.includes("innerHTML"), false);
assert.equal(src.includes("textContent"), true);

console.log("SITUATION SMOKE PASS: all assertions succeeded");

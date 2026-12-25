# Monsoon Week 2024 — 7 Days of Multi-Hazard Operations

During an intense monsoon week compounded by Bay of Bengal cyclonic activity, India's seven ResQAnBeeX operational bases (`base-bengaluru-01`, `base-chennai-01`, `base-delhi-01`, `base-hyderabad-01`, `base-kolkata-01`, `base-mumbai-01`, `base-pune-01`) coordinated responses across 20 multi-channel emergency incidents.

This dataset showcases end-to-end pipeline observability across all seven active services (`S1`, `S9`, `S6`, `S3`, `S4/S5`, `S8`, `S10`), demonstrating hybrid ML triage upgrades, hazard-gated dispatch blocking, fleet utilization variance, dead-letter queue triage, and SLA analytics rollups.

## Timeline

### Day −6 (T−6d) — Bengaluru traffic disruption
An evening arterial collision in central Bengaluru triggered a low-severity `traffic_incident` (`MW24-INC-05`). Because the local Bengaluru traffic advisory is low severity, S6 cleared dispatch and a single quadcopter sortie completed cleanly.

### Day −5 (T−5d) — Pune industrial fire & Kolkata flooding
An industrial fire struck Pune's MIDC zone (`MW24-INC-17`), immediately blocked by the active high-severity hazard `hz-industrial-pune-01`. Meanwhile, Kolkata reported monsoon waterlogging via social media (`MW24-INC-11`), dispatched and completed from `base-kolkata-01`.

### Day −4 (T−4d) — Delhi building collapse (CRITICAL)
Multiple 112 calls reported a night-time 3-storey collapse in Karol Bagh (`MW24-INC-01`). S9's ML model upgraded the triage decision from `high` to `CRITICAL` (`hybrid`, confidence `0.87`), launching four completed sorties across heavy-lift and quadcopter units. Hyderabad handled two `medical_emergency` hybrid upgrades (`MW24-INC-07`, `MW24-INC-08`). Transient bus/ML timeouts left one DLQ entry in S1 and one in S9.

### Day −3 (T−3d) — Kolkata escalation & Delhi/Bengaluru follow-ups
Severe urban flooding in Kolkata (`MW24-INC-12`) required two completed missions. Delhi completed a `missing_person` search (`MW24-INC-02`) and Bengaluru completed a `medical_emergency` response (`MW24-INC-06`).

### Day −2 (T−2d) — Chennai cyclone blocks dispatches
Bay of Bengal cyclonic conditions (`hz-cyclone-chennai-01`, high severity, 15 km radius) blocked both Chennai medical and evacuation requests (`MW24-INC-14`, `MW24-INC-15`). An S1 fetch timeout during `MW24-INC-14` left one DLQ entry in S6. Delhi completed a routine `medical_emergency` (`MW24-INC-03`).

### Day −1 (T−1d) — Coastal SOS, Pune flare-up, and Mumbai fire
Chennai (`MW24-INC-16`), Pune (`MW24-INC-18`), and Mumbai (`MW24-INC-19`, blocked by `hz-fire-mumbai-01`) all remained gated behind active high-severity hazards awaiting clearance.

### Day 0 (Today) — Ongoing operations
Current operational state:
- **4 active missions:** `2` `in_progress` (Hyderabad water delivery, Kolkata flood relief) and `2` `assigned` (Delhi structural assessment, Hyderabad medical)
- **7 blocked incidents:** Chennai (3), Pune (2), Mumbai (2)
- **13 completed missions** over the preceding 6 days
- **3 DLQ entries** pending operator review (`S1`, `S9`, `S6`)

## Current Active Missions

| Incident | City | Base | Status | Type |
|---|---|---|---|---|
| `MW24-INC-04` | Delhi | `base-delhi-01` | `assigned` | `structural_assessment` |
| `MW24-INC-09` | Hyderabad | `base-hyderabad-01` | `in_progress` | `water_delivery` |
| `MW24-INC-10` | Hyderabad | `base-hyderabad-01` | `assigned` | `medical_emergency` |
| `MW24-INC-13` | Kolkata | `base-kolkata-01` | `in_progress` | `urban_flood` |

## Blocked Incidents Awaiting Hazard Clearance

| Incident | City | Blocking Hazard | Reason |
|---|---|---|---|
| `MW24-INC-14` | Chennai | `hz-cyclone-chennai-01` | `hazard_in_area:hz-cyclone-chennai-01:cyclone` |
| `MW24-INC-15` | Chennai | `hz-cyclone-chennai-01` | `hazard_in_area:hz-cyclone-chennai-01:cyclone` |
| `MW24-INC-16` | Chennai | `hz-cyclone-chennai-01` | `hazard_in_area:hz-cyclone-chennai-01:cyclone` |
| `MW24-INC-17` | Pune | `hz-industrial-pune-01` | `hazard_in_area:hz-industrial-pune-01:industrial_fire` |
| `MW24-INC-18` | Pune | `hz-industrial-pune-01` | `hazard_in_area:hz-industrial-pune-01:industrial_fire` |
| `MW24-INC-19` | Mumbai | `hz-fire-mumbai-01` | `hazard_in_area:hz-fire-mumbai-01:fire` |
| `MW24-INC-20` | Mumbai | `hz-fire-mumbai-01` | `hazard_in_area:hz-fire-mumbai-01:fire` |

## Verification

Run `python scripts/verify_monsoon_week.py` to validate all S1/S9/S6/S3/S4S5/S10/DLQ counts and cross-service invariants.

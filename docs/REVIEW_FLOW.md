# S2 Human-in-the-Loop Review Flow (`M3_APPROVAL`)

```text
S1 (incidents.created)
  → S9 (triage.completed)
  → S2 (human review gate, 120s SLA)
      ├─ approve (manual)       → incidents.approved → S6 → S3 → S4/S5
      ├─ auto_approve (SLA)     → incidents.approved → S6 → S3 → S4/S5
      ├─ auto_approve (backfill)→ incidents.approved (deduped in S6)
      ├─ escalate (higher tier) → stays in S2 until target/higher tier approves
      └─ reject                 → stops pipeline (no event emitted)
```

## RBAC Enforcement (Strict TS/Python Matrix)

Source of truth: `libs/auth-guard/src/permission-matrix.ts` (unchanged in Phase 28).

| Role | `M2_TRIAGE` | `M3_APPROVAL` | Queue / `/me` | Escalate | Approve / Reject |
|---|---|---|---|---|---|
| `NDMA-APEX` | `R` | `F` | `200` | `200` *(422: no higher tier)* | `200` |
| `SDMA-COM` | `R` | `F` | `200` | `200` (`→ NDMA-APEX`) | `200` |
| `SEOC-MISSN` | `W` | `F` | `200` | `200` (`→ SDMA-COM, NDMA-APEX`) | `200` |
| `SEOC-DUTY` | `F` | `R` | `200` | `200` (`→ SEOC-MISSN, SDMA-COM, NDMA-APEX`) | `403` |
| `BC-SWARM` | `R` | `R` | `200` | `200` (`→ SEOC-MISSN, SDMA-COM, NDMA-APEX`) | `403` |
| `NDMA-MON` | `R` | `-` | `403` | `403` | `403` |
| `POL-112` | `-` | `-` | `403` | `403` | `403` |

*(Reconciliation note: queue view enforces `M3_APPROVAL: READ` so `NDMA-MON` gets `403` per the locked role table and `QUEUE_FORBIDDEN` list.)*

## `incidents.approved` Flat Event Schema

```json
{
  "id": "<review_request.id>",
  "incident_id": "<uuid>",
  "triage_result_id": "<uuid>",
  "approved_by_role": "SEOC-MISSN | SDMA-COM | NDMA-APEX | system_sla | system_backfill",
  "approval_method": "manual | sla | backfill",
  "notes": "string or null",
  "approved_at": "ISO8601 UTC",
  "triage_snapshot": { "...flat TriageResultOut..." }
}
```

- Kafka partition key: `incident_id`.
- NATS subject: `incidents.approved`.
- S6 rollback flag: set `S6_APPROVAL_REQUIRED=false` and `S6_KAFKA_CONSUME_TOPIC=triage.completed` to revert S6 to Phase 27 direct consumption.

## Known Limitations

- No push notification on escalation (bus/UI only).
- No SLA reminders before timeout.
- No bulk approve UI.
- No SLA pause on escalation.

# ResQAnBeeX Prometheus Alert Rules

Production alerting rules covering all seven ResQAnBeeX pipeline services (`S1`, `S9`, `S6`, `S3`, `S8`, `S10`, `S4/S5`).

## Deploying `alerts.yml`

1. Copy `monitoring/alerts.yml` into your Prometheus `rule_files` directory.
2. Ensure your Prometheus scrape config targets each service's `/metrics` endpoint with a `30s` interval and job labels matching:
   - `s1-incident-intake` (`:18001` / `:8001`)
   - `s9-ai-triage` (`:18009` / `:8009`)
   - `s6-emergency-integration` (`:18006` / `:8006`)
   - `s3-swarm-command` (`:18003` / `:8003`)
   - `s8-notifications` (`:18008` / `:8008`)
   - `s10-analytics` (`:18010` / `:8010`)
   - `s4s5-drone-stack` (`:18004` / `:8004`)
3. Reload Prometheus (`POST /-/reload` or restart).

## Alert Groups

### Critical (`resqanbeex_critical`)
- `ResQServiceDown` — target `up == 0` for 2m
- `ResQDlqGrowing` — `s{1,9,6,3,8}_dlq_depth` increases > 5 over 15m
- `ResQConfigDriftStuck` — `s6_config_drift_detected == 1` with drifted items for 15m
- `ResQWebhookDeliveryFailures` — `rate(s8_deliveries_failed_total[10m]) > 0.5` for 10m
- `ResQSweeperStale` — S3 timeout sweeper last run > 300s ago

### Warning (`resqanbeex_warning`)
- `ResQDlqNonZero` — `s{1,9,6,3,8}_dlq_depth > 0` for 15m
- `ResQOutboxBacklog` — `s{1,9,6,3}_outbox_pending > 20` for 10m
- `ResQRollupRefreshStale` — S10 rollup refresh last ran > 900s ago
- `ResQDroneStackActiveMissionBacklog` — `s45_active_missions > 10` for 30m
- `ResQMLFallbackRate` — `rate(s9_ml_fallback_total[30m]) > 1` for 30m
- `ResQSpilloverSaturation` — `rate(s3_reservations_spillover_total[30m]) > 10` for 30m

### Info (`resqanbeex_info`)
- `ResQMissionRejected` — `increase(s3_mission_rejected_reason_total[1h]) > 3`
- `ResQBootstrapCompletedAfterRetries` — `increase(s6_fleet_sync_runs_total{result="ok",phase="bootstrap"}[1h]) > 1`

## Note on Omitted Metrics

`s10_dlq_depth`, `s45_dlq_depth`, and `s8_health_degraded_dlq_window` are not currently exported by those services' `metrics.py`, so rules intentionally omit them rather than referencing nonexistent metrics.

## Validation

With `promtool`:
```bash
promtool check rules monitoring/alerts.yml
promtool test rules monitoring/rule-tests/alerts.test.yml
```

Without `promtool` (fallback static validator):
```bash
python scripts/validate_promql.py monitoring/alerts.yml
```

Alertmanager routing and Grafana dashboards are intentionally out of scope for Phase 22.

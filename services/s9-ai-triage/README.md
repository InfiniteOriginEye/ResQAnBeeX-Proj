# S9 AI/ML Triage (`services/s9-ai-triage`)

Phase 15 hybrid triage microservice (port `8009`): deterministic YAML rules baseline combined with a raise-only scikit-learn `GradientBoostingClassifier` (`app/ml/classifier.py`).

## ML Model

- **Model:** scikit-learn `GradientBoostingClassifier` (`n_estimators=50`, `max_depth=3`, `random_state=42`) over `ColumnTransformer` (`OneHotEncoder` for `incident_type`/`severity`/`source`/`channel`/`region`, `StandardScaler` for `hour_of_day`/`day_of_week`/`affected_people_estimate`, binary `kw_*` indicators for 17 fixed description tokens).
- **Raise-Only Hybrid Merge:** Rules establish the floor. ML raises `triage_level` (`triage_method="hybrid"`) when confident (`>= S9_ML_CONFIDENCE_THRESHOLD`, default `0.6`) and strictly higher than rules. When ML agrees, tries to lower, falls below threshold, fails, or is disabled, S9 stays on `triage_method="rules"`.
- **Health & Metrics:** `GET /health` includes a non-degrading `ml` status block (`enabled`, `model_loaded`, `model_version`, `model_accuracy`, `confidence_threshold`). Prometheus exposes `s9_ml_predictions_total`, `s9_ml_confidence_histogram`, `s9_ml_rules_agreement_total`, `s9_ml_fallback_total`, and `s9_ml_inference_latency_seconds`.
- **Artifacts:** See [ml/README.md](ml/README.md) for retraining and evaluation commands.
- **Known Limitations:** Synthetic training data only (real-world accuracy unverified); no online learning or feedback loop; no model versioning or A/B testing; no per-region/per-type sub-models; no SHAP/LIME explainability; no drift detection; manual retraining only.
- **Runtime Note:** Local venv is Python `3.14.0` (`scikit-learn==1.10.0`, `joblib==1.6.0`, `pandas==3.1.2`, `numpy==2.5.5`); Docker targets `python:3.12-slim` (check `ml/model_meta.json` `sklearn_version` before shipping across minor sklearn versions).

## Pipeline Position

```text
POST /api/v1/incidents
        │
        ▼
  [ S1 Incident Intake ]  (port 8001 / 18001)
        │  flat IncidentOut JSON
        ├──► Kafka: incidents.created
        └──► NATS:  incident.created
                    │
                    ▼
           [ S9 AI/ML Triage ]  (port 8009 / 18009)
             • idempotent dedupe (LRU + UNIQUE incident_id)
             • YAML rule engine (19 types + "other") + ML stub (returns None)
             • atomic TriageResult + TriageOutbox commit
                    │  flat TriageResult JSON (id + incident_id)
                    ├──► Kafka: triage.completed (partition key = incident_id)
                    └──► NATS:  triage.completed
```

## Bus Contract

- **Inbound:** Expects flat S1 `IncidentOut` JSON directly on Kafka `incidents.created` / NATS `incident.created`. Defensively unwraps `{"event": ..., "data": {...}}` if encountered (logging `s9.consume.unwrapped` at debug level).
- **Outbound:** Publishes **flat `TriageResult`** JSON (including both triage `id` UUID and S1 `incident_id` UUID) to `triage.completed` with no outer wrapper.
- **DLQ:** Malformed inbound messages are routed to `incidents.dlq` without blocking offsets. Outbox publish failures retry 3x per sweep with `[1, 2, 4]` backoff and move to `triage_dlq` after 10 attempts.

## Environment Variables (`S9_*`)

See [.env.example](.env.example) for the complete list (`S9_DATABASE_URL`, `S9_EVENT_BUS_MODE`, `S9_KAFKA_*`, `S9_NATS_*`, `S9_OUTBOX_*`, `S9_HEALTH_DEGRADED_*`, `S9_CORS_ORIGINS`, `S9_API_PORT`, `S9_TRIAGE_RULES_PATH`).

## Running Locally & Tests

```powershell
# Run S9 test suite (reuses S1's dev venv, which has all Phase 4 dependencies)
services\s1-incident-intake\.venv\Scripts\python.exe -m pytest services/s9-ai-triage/tests -v

# Run Alembic migrations against PostgreSQL
cd services\s9-ai-triage
..\s1-incident-intake\.venv\Scripts\python.exe -m alembic upgrade head

# Run end-to-end Docker smoke test (requires Docker Desktop running)
docker compose -f docker-compose.s1.yml up -d
services\s1-incident-intake\.venv\Scripts\python.exe services/s9-ai-triage/scripts/smoke_test.py
docker compose -f docker-compose.s1.yml down
```

## DLQ Admin (Phase 16)

Authenticated with `X-API-Key: $S9_API_KEY` (default `dev-key-change-me`). Manages `triage_dlq` (outbox DLQ).

- `GET /api/v1/admin/dlq` — paginated list (`limit`, `offset`, `dlq_type`, `since`, `until`, `error_contains`)
- `GET /api/v1/admin/dlq/{entry_id}?include_payload=true` — inspect entry (preview max 2000 chars; full max 20000 chars)
- `POST /api/v1/admin/dlq/{entry_id}/replay` — requeue to `triage_outbox` with `attempts=0` (`10/minute` per API key)
- `DELETE /api/v1/admin/dlq/{entry_id}` — delete entry
- `POST /api/v1/admin/dlq/bulk-replay` — bulk requeue in `failed_at ASC` order (`3/minute` per API key, capped by `S9_DLQ_BULK_MAX=200`)

Metrics: `s9_dlq_replays_total{result}`, `s9_dlq_deletes_total`, `s9_dlq_bulk_replays_total{result}`, `s9_dlq_replay_entries_reprocessed_total`.


## Model Versioning (Phase 23)

Models live under `ml/versions/vX.Y/` (`model.joblib`, `model_meta.json`, `training_data.csv`) with `ml/current_version.txt` as the active pointer (`v1.0`).

- `S9_ML_MODEL_VERSION` optionally overrides `ml/current_version.txt` at startup.
- `GET /api/v1/admin/ml/versions` (`X-API-Key`) lists available versions sorted descending.
- `POST /api/v1/admin/ml/switch?version=v1.0` (`X-API-Key`) writes the pointer file (restart S9 to apply).
- `GET /health` exposes `ml.model_version` and `ml.versions_available`.

## Drift Detection (Phase 23)

Periodic task (`app/ml/drift.py`, default every `300s` over a `24h` window, min `20` samples) compares recent `triage_results` against the active model's baseline:

- Distribution shift threshold: `> 0.20` (20 percentage points) for any level (`LOW`, `MEDIUM`, `HIGH`, `CRITICAL`).
- Confidence drop threshold: `> 15.0%` below baseline mean (defaults to `0.75` if `avg_confidence` absent from `model_meta.json`).
- Normalizes both top-level integer counts (`label_distribution`) and fractional dicts.
- Persistent drift for `> 2 * S9_ML_DRIFT_INTERVAL_SECONDS` marks `/health` as `degraded`.
- Metrics: `s9_ml_current_version_info`, `s9_ml_prediction_distribution`, `s9_ml_baseline_distribution`, `s9_ml_confidence_mean_24h`, `s9_ml_confidence_mean_baseline`, `s9_ml_drift_detected`.
- Alerts in `monitoring/alerts.yml`: `ResQMLDriftDetected` (critical), `ResQMLConfidenceDrop` (warning).

## Retraining & Rollback (Phase 23)

```powershell
python scripts/ml_retrain.py --version v1.1 --dry-run
python scripts/ml_retrain.py --version v1.1
python scripts/ml_promote.py --version v1.0
```

Promotes only when `new_accuracy >= current_accuracy + 0.01` and `new_accuracy >= 0.85`. Known limitations: no auto-retrain trigger, no A/B testing, `--use-recent` is reserved (would be circular reinforcement).

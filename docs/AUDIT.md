# ResQAnBeeX Repository Audit
Generated: 2026-12-25T10:40:06.699854+00:00
Scope: services/, scripts/, monitoring/, root files
Commit: `f22f277`
Working tree: 85 modified, 129 untracked

## Executive Summary

| Severity | Count |
|----------|-------|
| Critical | 12 |
| High | 58 |
| Medium | 9 |
| Low | 53 |
| Info | 33 |

## Critical Findings

- **[CRITICAL-1]** `services/adapters:0` (missing_file): Missing pyproject.toml and requirements.txt
- **[CRITICAL-2]** `services/adapters/README.md:0` (missing_file): Missing service README.md
- **[CRITICAL-3]** `services/ai-geo-service/README.md:0` (missing_file): Missing service README.md
- **[CRITICAL-4]** `services/audit-lake-service:0` (missing_file): Missing pyproject.toml and requirements.txt
- **[CRITICAL-5]** `services/audit-lake-service/README.md:0` (missing_file): Missing service README.md
- **[CRITICAL-6]** `services/core-api:0` (missing_file): Missing pyproject.toml and requirements.txt
- **[CRITICAL-7]** `services/core-api/README.md:0` (missing_file): Missing service README.md
- **[CRITICAL-8]** `services/detection-pipeline/README.md:0` (missing_file): Missing service README.md
- **[CRITICAL-9]** `services/s1-incident-intake/.env.example:13` (secrets): Non-default secret value for S1_API_KEY
- **[CRITICAL-10]** `services/s1-incident-intake/.env.example:14` (secrets): Non-default secret value for S1_ERSS_WEBHOOK_SECRET
- **[CRITICAL-11]** `services/swarm-telemetry:0` (missing_file): Missing pyproject.toml and requirements.txt
- **[CRITICAL-12]** `services/swarm-telemetry/README.md:0` (missing_file): Missing service README.md

## High Findings

- **[HIGH-1]** `.:0` (git_status): Working tree not clean (85 modified, 129 untracked) (Phases 18-24 changes intentionally uncommitted until Phase 25)
- **[HIGH-2]** `.gitignore:0` (root): Pattern '__pycache__' missing or commented out in .gitignore
- **[HIGH-3]** `.gitignore:0` (root): Pattern '*.pyc' missing or commented out in .gitignore
- **[HIGH-4]** `.gitignore:0` (root): Pattern '.venv' missing or commented out in .gitignore
- **[HIGH-5]** `.gitignore:0` (root): Pattern '.env' missing or commented out in .gitignore
- **[HIGH-6]** `.gitignore:0` (root): Pattern 'node_modules' missing or commented out in .gitignore
- **[HIGH-7]** `.gitignore:0` (root): Pattern '.pytest_cache' missing or commented out in .gitignore
- **[HIGH-8]** `scripts/webhook_receiver.py:69` (stub): log_message (return None)
- **[HIGH-9]** `services/adapters/.env.example:0` (missing_file): Missing .env.example
- **[HIGH-10]** `services/adapters/Dockerfile:0` (missing_file): Missing Dockerfile
- **[HIGH-11]** `services/adapters/tests:0` (missing_file): Only 0 test_*.py file(s)
- **[HIGH-12]** `services/ai-geo-service/.env.example:0` (missing_file): Missing .env.example
- **[HIGH-13]** `services/ai-geo-service/Dockerfile:0` (missing_file): Missing Dockerfile
- **[HIGH-14]** `services/ai-geo-service/tests:0` (missing_file): Only 0 test_*.py file(s)
- **[HIGH-15]** `services/audit-lake-service/.env.example:0` (missing_file): Missing .env.example
- **[HIGH-16]** `services/audit-lake-service/Dockerfile:0` (missing_file): Missing Dockerfile
- **[HIGH-17]** `services/audit-lake-service/tests:0` (missing_file): Only 0 test_*.py file(s)
- **[HIGH-18]** `services/core-api/.env.example:0` (missing_file): Missing .env.example
- **[HIGH-19]** `services/core-api/Dockerfile:0` (missing_file): Missing Dockerfile
- **[HIGH-20]** `services/core-api/tests:0` (missing_file): Only 0 test_*.py file(s)
- **[HIGH-21]** `services/detection-pipeline/.env.example:0` (missing_file): Missing .env.example
- **[HIGH-22]** `services/detection-pipeline/Dockerfile:0` (missing_file): Missing Dockerfile
- **[HIGH-23]** `services/detection-pipeline/tests:0` (missing_file): Only 0 test_*.py file(s)
- **[HIGH-24]** `services/s1-incident-intake/app/publisher.py:13` (stub): publish (return None)
- **[HIGH-25]** `services/s1-incident-intake/app/publishers/null.py:13` (stub): start (return None)
- **[HIGH-26]** `services/s1-incident-intake/app/publishers/null.py:16` (stub): stop (return None)
- **[HIGH-27]** `services/s1-incident-intake/app/publishers/null.py:19` (stub): publish (return None)
- **[HIGH-28]** `services/s10-analytics/app/consumers/null.py:15` (stub): start (return None)
- **[HIGH-29]** `services/s10-analytics/app/consumers/null.py:18` (stub): stop (return None)
- **[HIGH-30]** `services/s10-analytics/app/consumers/null.py:21` (stub): run (return None)
- **[HIGH-31]** `services/s3-swarm-command/app/consumers/null.py:21` (stub): run (return None)
- **[HIGH-32]** `services/s3-swarm-command/app/publishers/null.py:13` (stub): start (return None)
- **[HIGH-33]** `services/s3-swarm-command/app/publishers/null.py:16` (stub): stop (return None)
- **[HIGH-34]** `services/s3-swarm-command/app/publishers/null.py:19` (stub): publish (return None)
- **[HIGH-35]** `services/s4s5-drone-stack/app/consumers/null.py:12` (stub): start (return None)
- **[HIGH-36]** `services/s4s5-drone-stack/app/consumers/null.py:15` (stub): stop (return None)
- **[HIGH-37]** `services/s4s5-drone-stack/app/consumers/null.py:18` (stub): run (return None)
- **[HIGH-38]** `services/s4s5-drone-stack/app/publishers/bus.py:17` (stub): start (return None)
- **[HIGH-39]** `services/s4s5-drone-stack/app/publishers/bus.py:20` (stub): stop (return None)
- **[HIGH-40]** `services/s4s5-drone-stack/app/publishers/bus.py:23` (stub): publish (return None)
- **[HIGH-41]** `services/s6-emergency-integration/app/consumers/fleet_state_consumer.py:285` (stub): start (return None)
- **[HIGH-42]** `services/s6-emergency-integration/app/consumers/fleet_state_consumer.py:288` (stub): stop (return None)
- **[HIGH-43]** `services/s6-emergency-integration/app/consumers/fleet_state_consumer.py:291` (stub): run (return None)
- **[HIGH-44]** `services/s6-emergency-integration/app/consumers/null.py:21` (stub): run (return None)
- **[HIGH-45]** `services/s6-emergency-integration/app/publishers/null.py:13` (stub): start (return None)
- **[HIGH-46]** `services/s6-emergency-integration/app/publishers/null.py:16` (stub): stop (return None)
- **[HIGH-47]** `services/s6-emergency-integration/app/publishers/null.py:19` (stub): publish (return None)
- **[HIGH-48]** `services/s8-notifications/app/consumers/null.py:15` (stub): start (return None)
- **[HIGH-49]** `services/s8-notifications/app/consumers/null.py:18` (stub): stop (return None)
- **[HIGH-50]** `services/s8-notifications/app/consumers/null.py:21` (stub): run (return None)

## Medium Findings

- **[MEDIUM-1]** `LICENSE:0` (root): Missing root LICENSE file
- **[MEDIUM-2]** `services/ai-geo-service/app/briefing:0` (missing_file): Missing __init__.py
- **[MEDIUM-3]** `services/ai-geo-service/app/digital_twin:0` (missing_file): Missing __init__.py
- **[MEDIUM-4]** `services/ai-geo-service/app/static:0` (missing_file): Missing __init__.py
- **[MEDIUM-5]** `services/detection-pipeline/app/audio_engine:0` (missing_file): Missing __init__.py
- **[MEDIUM-6]** `services/detection-pipeline/app/cv_engine:0` (missing_file): Missing __init__.py
- **[MEDIUM-7]** `services/detection-pipeline/app/fusion_service:0` (missing_file): Missing __init__.py
- **[MEDIUM-8]** `services/detection-pipeline/app/survivor_store:0` (missing_file): Missing __init__.py
- **[MEDIUM-9]** `services/detection-pipeline/app/thermal_engine:0` (missing_file): Missing __init__.py

## Low Findings

- **[LOW-1]** `services:0` (unused_import): F401 `.dedup.cluster_reports` imported but unused; consider removing, adding to `__all__`, or using a redundant alias
- **[LOW-2]** `services:0` (unused_import): F401 `.dedup.RawIncidentReport` imported but unused; consider removing, adding to `__all__`, or using a redundant alias
- **[LOW-3]** `services:0` (unused_import): F401 `.dedup.IncidentCluster` imported but unused; consider removing, adding to `__all__`, or using a redundant alias
- **[LOW-4]** `services:0` (unused_import): F401 [*] `datetime.timezone` imported but unused
- **[LOW-5]** `services:0` (unused_import): F401 [*] `typing.Dict` imported but unused
- **[LOW-6]** `services:0` (unused_import): F401 [*] `typing.Any` imported but unused
- **[LOW-7]** `services:0` (unused_import): F401 [*] `pydantic.BaseModel` imported but unused
- **[LOW-8]** `services:0` (unused_import): F401 `.safe_path.calculate_safe_route` imported but unused; consider removing, adding to `__all__`, or using a redundant
- **[LOW-9]** `services:0` (unused_import): F401 `.safe_path.GeoPoint` imported but unused; consider removing, adding to `__all__`, or using a redundant alias
- **[LOW-10]** `services:0` (unused_import): F401 `.safe_path.SafeRouteRequest` imported but unused; consider removing, adding to `__all__`, or using a redundant ali
- **[LOW-11]** `services:0` (unused_import): F401 `.safe_path.SafeRouteResponse` imported but unused; consider removing, adding to `__all__`, or using a redundant al
- **[LOW-12]** `services:0` (unused_import): F401 `.safe_path.HazardZone` imported but unused; consider removing, adding to `__all__`, or using a redundant alias
- **[LOW-13]** `services:0` (unused_import): F401 [*] `typing.Dict` imported but unused
- **[LOW-14]** `services:0` (unused_import): F401 [*] `typing.Any` imported but unused
- **[LOW-15]** `services:0` (unused_import): F401 [*] `pydantic.Field` imported but unused
- **[LOW-16]** `services:0` (unused_import): F401 [*] `pydantic.Field` imported but unused
- **[LOW-17]** `services:0` (unused_import): F401 [*] `app.auth.ROLE_CONSOLE_MAP` imported but unused
- **[LOW-18]** `services:0` (unused_import): F401 [*] `app.data_scoper.scope_audit` imported but unused
- **[LOW-19]** `services:0` (unused_import): F401 [*] `app.triage.TriageResult` imported but unused
- **[LOW-20]** `services:0` (unused_import): F401 [*] `app.intake.IncidentCluster` imported but unused
- **[LOW-21]** `services:0` (unused_import): F401 [*] `app.routing.SafeRouteResponse` imported but unused
- **[LOW-22]** `services:0` (unused_import): F401 [*] `app.routing.GeoPoint` imported but unused
- **[LOW-23]** `services:0` (unused_import): F401 `.scorer.calculate_triage_score` imported but unused; consider removing, adding to `__all__`, or using a redundant 
- **[LOW-24]** `services:0` (unused_import): F401 `.scorer.TriageInput` imported but unused; consider removing, adding to `__all__`, or using a redundant alias
- **[LOW-25]** `services:0` (unused_import): F401 `.scorer.TriageResult` imported but unused; consider removing, adding to `__all__`, or using a redundant alias
- **[LOW-26]** `services:0` (unused_import): F401 [*] `typing.Any` imported but unused
- **[LOW-27]** `services:0` (unused_import): F401 [*] `typing.List` imported but unused
- **[LOW-28]** `services/ai-geo-service/app/auth.py:0` (test_gap): No test_auth.py found
- **[LOW-29]** `services/ai-geo-service/app/data_scoper.py:0` (test_gap): No test_data_scoper.py found
- **[LOW-30]** `services/ai-geo-service/app/server.py:0` (test_gap): No test_server.py found
- **[LOW-31]** `services/s1-incident-intake/app/dlq.py:0` (test_gap): No test_dlq.py found
- **[LOW-32]** `services/s1-incident-intake/app/geohash.py:0` (test_gap): No test_geohash.py found
- **[LOW-33]** `services/s1-incident-intake/app/publisher.py:0` (test_gap): No test_publisher.py found
- **[LOW-34]** `services/s1-incident-intake/app/rate_limit.py:0` (test_gap): No test_rate_limit.py found
- **[LOW-35]** `services/s1-incident-intake/app/service.py:0` (test_gap): No test_service.py found
- **[LOW-36]** `services/s1-incident-intake/app/ws_manager.py:0` (test_gap): No test_ws_manager.py found
- **[LOW-37]** `services/s10-analytics/app/metrics.py:0` (test_gap): No test_metrics.py found
- **[LOW-38]** `services/s10-analytics/app/service.py:0` (test_gap): No test_service.py found
- **[LOW-39]** `services/s3-swarm-command/app/dlq.py:0` (test_gap): No test_dlq.py found
- **[LOW-40]** `services/s3-swarm-command/app/events.py:0` (test_gap): No test_events.py found
- **[LOW-41]** `services/s3-swarm-command/app/metrics.py:0` (test_gap): No test_metrics.py found
- **[LOW-42]** `services/s3-swarm-command/app/sweeper.py:0` (test_gap): No test_sweeper.py found
- **[LOW-43]** `services/s4s5-drone-stack/app/metrics.py:0` (test_gap): No test_metrics.py found
- **[LOW-44]** `services/s4s5-drone-stack/app/service.py:0` (test_gap): No test_service.py found
- **[LOW-45]** `services/s6-emergency-integration/app/config_drift.py:0` (test_gap): No test_config_drift.py found
- **[LOW-46]** `services/s6-emergency-integration/app/dlq.py:0` (test_gap): No test_dlq.py found
- **[LOW-47]** `services/s6-emergency-integration/app/metrics.py:0` (test_gap): No test_metrics.py found
- **[LOW-48]** `services/s6-emergency-integration/app/service.py:0` (test_gap): No test_service.py found
- **[LOW-49]** `services/s6-emergency-integration/app/service_fleet_state.py:0` (test_gap): No test_service_fleet_state.py found
- **[LOW-50]** `services/s8-notifications/app/metrics.py:0` (test_gap): No test_metrics.py found

## Info Findings

- **[INFO-1]** `services/s1-incident-intake/app/publisher.py:7` (stub): publish (ellipsis) (Protocol/typing stub)
- **[INFO-2]** `services/s1-incident-intake/app/publishers/base.py:10` (stub): is_healthy (ellipsis) (Protocol/typing stub)
- **[INFO-3]** `services/s1-incident-intake/app/publishers/base.py:12` (stub): start (ellipsis) (Protocol/typing stub)
- **[INFO-4]** `services/s1-incident-intake/app/publishers/base.py:14` (stub): stop (ellipsis) (Protocol/typing stub)
- **[INFO-5]** `services/s1-incident-intake/app/publishers/base.py:16` (stub): publish (ellipsis) (Protocol/typing stub)
- **[INFO-6]** `services/s3-swarm-command/app/consumers/base.py:37` (stub): status (ellipsis) (Protocol/typing stub)
- **[INFO-7]** `services/s3-swarm-command/app/consumers/base.py:39` (stub): start (ellipsis) (Protocol/typing stub)
- **[INFO-8]** `services/s3-swarm-command/app/consumers/base.py:41` (stub): stop (ellipsis) (Protocol/typing stub)
- **[INFO-9]** `services/s3-swarm-command/app/consumers/base.py:43` (stub): run (ellipsis) (Protocol/typing stub)
- **[INFO-10]** `services/s3-swarm-command/app/publishers/base.py:10` (stub): is_healthy (ellipsis) (Protocol/typing stub)
- **[INFO-11]** `services/s3-swarm-command/app/publishers/base.py:12` (stub): start (ellipsis) (Protocol/typing stub)
- **[INFO-12]** `services/s3-swarm-command/app/publishers/base.py:14` (stub): stop (ellipsis) (Protocol/typing stub)
- **[INFO-13]** `services/s3-swarm-command/app/publishers/base.py:16` (stub): publish (ellipsis) (Protocol/typing stub)
- **[INFO-14]** `services/s6-emergency-integration/app/consumers/base.py:33` (stub): status (ellipsis) (Protocol/typing stub)
- **[INFO-15]** `services/s6-emergency-integration/app/consumers/base.py:35` (stub): start (ellipsis) (Protocol/typing stub)
- **[INFO-16]** `services/s6-emergency-integration/app/consumers/base.py:37` (stub): stop (ellipsis) (Protocol/typing stub)
- **[INFO-17]** `services/s6-emergency-integration/app/consumers/base.py:39` (stub): run (ellipsis) (Protocol/typing stub)
- **[INFO-18]** `services/s6-emergency-integration/app/publishers/base.py:10` (stub): is_healthy (ellipsis) (Protocol/typing stub)
- **[INFO-19]** `services/s6-emergency-integration/app/publishers/base.py:12` (stub): start (ellipsis) (Protocol/typing stub)
- **[INFO-20]** `services/s6-emergency-integration/app/publishers/base.py:14` (stub): stop (ellipsis) (Protocol/typing stub)
- **[INFO-21]** `services/s6-emergency-integration/app/publishers/base.py:16` (stub): publish (ellipsis) (Protocol/typing stub)
- **[INFO-22]** `services/s6-emergency-integration/app/sources/base.py:11` (stub): list_available_resources (ellipsis) (Protocol/typing stub)
- **[INFO-23]** `services/s6-emergency-integration/app/sources/base.py:15` (stub): list_active_hazards (ellipsis) (Protocol/typing stub)
- **[INFO-24]** `services/s6-emergency-integration/app/sources/http.py:11` (stub): list_available_resources (NotImplementedError) (intentional per documented spec)
- **[INFO-25]** `services/s6-emergency-integration/app/sources/http.py:20` (stub): list_active_hazards (NotImplementedError) (intentional per documented spec)
- **[INFO-26]** `services/s9-ai-triage/app/consumers/base.py:23` (stub): status (ellipsis) (Protocol/typing stub)
- **[INFO-27]** `services/s9-ai-triage/app/consumers/base.py:25` (stub): start (ellipsis) (Protocol/typing stub)
- **[INFO-28]** `services/s9-ai-triage/app/consumers/base.py:27` (stub): stop (ellipsis) (Protocol/typing stub)
- **[INFO-29]** `services/s9-ai-triage/app/consumers/base.py:29` (stub): run (ellipsis) (Protocol/typing stub)
- **[INFO-30]** `services/s9-ai-triage/app/publishers/base.py:10` (stub): is_healthy (ellipsis) (Protocol/typing stub)
- **[INFO-31]** `services/s9-ai-triage/app/publishers/base.py:12` (stub): start (ellipsis) (Protocol/typing stub)
- **[INFO-32]** `services/s9-ai-triage/app/publishers/base.py:14` (stub): stop (ellipsis) (Protocol/typing stub)
- **[INFO-33]** `services/s9-ai-triage/app/publishers/base.py:16` (stub): publish (ellipsis) (Protocol/typing stub)

## Section: Empty Files

| File | Note |
|------|------|

## Section: TODO Markers

| File | Line | Text |
|------|------|------|

## Section: Missing Files Per Service

| Service | README | .env.example | Dockerfile | tests/ |
|---------|--------|--------------|------------|--------|
| `adapters` | MISSING | MISSING | MISSING | 0 files |
| `ai-geo-service` | MISSING | MISSING | MISSING | 0 files |
| `audit-lake-service` | MISSING | MISSING | MISSING | 0 files |
| `core-api` | MISSING | MISSING | MISSING | 0 files |
| `detection-pipeline` | MISSING | MISSING | MISSING | 0 files |
| `s1-incident-intake` | OK | OK | OK | 11 files |
| `s10-analytics` | OK | OK | OK | 7 files |
| `s3-swarm-command` | OK | OK | OK | 39 files |
| `s4s5-drone-stack` | OK | OK | OK | 9 files |
| `s6-emergency-integration` | OK | OK | OK | 23 files |
| `s8-notifications` | OK | OK | OK | 11 files |
| `s9-ai-triage` | OK | OK | OK | 19 files |
| `swarm-telemetry` | MISSING | MISSING | MISSING | 0 files |

## Section: Test Coverage Gaps

| Service | Module | Expected Test | Status |
|---------|--------|---------------|--------|
| `ai-geo-service` | `auth.py` | `test_auth.py` | missing |
| `ai-geo-service` | `data_scoper.py` | `test_data_scoper.py` | missing |
| `ai-geo-service` | `server.py` | `test_server.py` | missing |
| `s1-incident-intake` | `dlq.py` | `test_dlq.py` | missing |
| `s1-incident-intake` | `geohash.py` | `test_geohash.py` | missing |
| `s1-incident-intake` | `publisher.py` | `test_publisher.py` | missing |
| `s1-incident-intake` | `rate_limit.py` | `test_rate_limit.py` | missing |
| `s1-incident-intake` | `service.py` | `test_service.py` | missing |
| `s1-incident-intake` | `ws_manager.py` | `test_ws_manager.py` | missing |
| `s10-analytics` | `metrics.py` | `test_metrics.py` | missing |
| `s10-analytics` | `service.py` | `test_service.py` | missing |
| `s3-swarm-command` | `dlq.py` | `test_dlq.py` | missing |
| `s3-swarm-command` | `events.py` | `test_events.py` | missing |
| `s3-swarm-command` | `metrics.py` | `test_metrics.py` | missing |
| `s3-swarm-command` | `sweeper.py` | `test_sweeper.py` | missing |
| `s4s5-drone-stack` | `metrics.py` | `test_metrics.py` | missing |
| `s4s5-drone-stack` | `service.py` | `test_service.py` | missing |
| `s6-emergency-integration` | `config_drift.py` | `test_config_drift.py` | missing |
| `s6-emergency-integration` | `dlq.py` | `test_dlq.py` | missing |
| `s6-emergency-integration` | `metrics.py` | `test_metrics.py` | missing |
| `s6-emergency-integration` | `service.py` | `test_service.py` | missing |
| `s6-emergency-integration` | `service_fleet_state.py` | `test_service_fleet_state.py` | missing |
| `s8-notifications` | `metrics.py` | `test_metrics.py` | missing |
| `s9-ai-triage` | `dlq.py` | `test_dlq.py` | missing |
| `s9-ai-triage` | `metrics.py` | `test_metrics.py` | missing |
| `s9-ai-triage` | `service.py` | `test_service.py` | missing |

## Section: Secrets Scan

- `services/s1-incident-intake/.env.example:13`: Non-default secret value for S1_API_KEY
- `services/s1-incident-intake/.env.example:14`: Non-default secret value for S1_ERSS_WEBHOOK_SECRET

## Recommendations for Phase 25

1. Resolve any CRITICAL findings (secrets / committed `.env` files) before pushing.
2. Restore active `.gitignore` patterns (`__pycache__`, `*.pyc`, `.venv`, `.env`, `node_modules`, `.pytest_cache`) so caches stop showing in `git diff`.
3. Commit all verified Phases 18-24 changes cleanly per service/feature.
4. Address missing service READMEs/Dockerfiles/test gaps flagged as HIGH/MEDIUM where practical.

## Methodology
- Scanned 507 files across repo scopes (excluding .coverage, .git, .idea, .mypy_cache, .pytest_cache, .ruff_cache, .venv, .vscode, __pycache__, build, dist, htmlcov, node_modules).
- Tool: `scripts/audit_repo.py` (Phase 24, report-only).

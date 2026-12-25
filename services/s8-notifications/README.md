# S8 Notification Service (`services/s8-notifications`)

Phase 17 microservice (port `8008` / Docker `18008`) subscribing to S3 `mission.*` events (`mission.assigned`, `mission.started`, `mission.completed`, `mission.aborted`, `mission.rejected`), managing webhook subscriptions, and delivering HMAC-SHA256 signed HTTP POST payloads with retry/backoff and a dedicated DLQ (`notification_dlq`).

## Key Contracts

- **Event Routing:** `event_type` is taken from the Kafka topic / NATS subject (never trusted from payload). Empty `event_types: []` subscribes to all events.
- **Idempotency:** Unique constraint on `(subscription_id, event_id, event_type)` so lifecycle events sharing the same `mission.id` do not collide, while redeliveries are skipped.
- **HMAC Signature:** `X-ResQ-Signature` = lowercase hex `HMAC-SHA256(secret, payload_raw_bytes)`. `X-ResQ-Delivery-ID` = delivery UUID.
- **API Endpoints (`X-API-Key: $S8_API_KEY`, default `dev-key-change-me`):**
  - `POST/GET/PATCH/DELETE /api/v1/subscriptions` (`20/minute` mutating rate limit)
  - `GET /api/v1/deliveries`, `GET /api/v1/deliveries/{id}`, `POST /api/v1/deliveries/{id}/retry` (`60/minute`)
  - `GET/POST/DELETE /api/v1/admin/dlq*` (Phase 16 contract; supported by `scripts/dlq_cli.py --service s8`)
  - `GET /health`, `GET /metrics`
- **Known Limitations (Phase 17):** Webhook only (no email/SMS/push); verbatim payload (no templates); `event_type` filtering only; no per-subscription rate limit or retry config; single HMAC-SHA256 signature scheme; no subscribe-time verification ping; parallel unordered delivery; at-least-once only.

## Running Tests

```powershell
services\s1-incident-intake\.venv\Scripts\python.exe -m pytest services/s8-notifications/tests -v
```

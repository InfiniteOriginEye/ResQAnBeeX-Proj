# Monsoon Week 2024 — Scenario Usage

Post-v1.0.0 demo dataset seeding 7 days of multi-region operations across all 7 ResQAnBeeX bases.

## Seed

Supports both PostgreSQL (via `docker-compose.s1.yml` or `S*_DATABASE_URL` env vars) and local SQLite (`sqlite+aiosqlite:///...`).

```bash
# Preview what will be inserted
python scripts/seed_monsoon_week.py --dry-run

# Reset transactional tables and seed cleanly
python scripts/seed_monsoon_week.py --reset --yes

# Re-run idempotently (inserts 0 duplicates)
python scripts/seed_monsoon_week.py
```

## Verify

```bash
python scripts/verify_monsoon_week.py
```

## Inspect in Operator UIs

- **Map:** `http://localhost:8000/shared/map.html` — 20 incident markers, 17 mission lines, 7 blocked markers
- **History:** `http://localhost:8000/shared/history.html` — 17 missions with timelines (`INC-01` has 5 events)
- **DLQ Monitor:** `http://localhost:8000/shared/dlq.html` — 3 entries (S1, S9, S6)
- **Analytics:** `http://localhost:8000/shared/analytics.html` — rollups across all 6 S10 report endpoints

See [SCENARIO.md](SCENARIO.md) for the day-by-day operational narrative.

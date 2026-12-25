# ResQAnBeeX Operational Demo Scenarios

Pre-built datasets for demonstrating and testing the ResQAnBeeX v1.0.0 pipeline and operator UIs (`map.html`, `history.html`, `dlq.html`, `analytics.html`).

## Available Scenarios

- [`monsoon_week_2024/`](monsoon_week_2024/README.md) — 7 days of multi-hazard operations across all 7 Indian cities (20 incidents, 17 missions, 7 hazard-blocked dispatches, 3 DLQ entries, S10 analytics rollups).

## Quick Usage

```bash
python scripts/seed_monsoon_week.py --dry-run
python scripts/seed_monsoon_week.py --reset --yes
python scripts/verify_monsoon_week.py
```

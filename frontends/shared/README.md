# ResQAnBeeX Shared Frontend Assets (`frontends/shared/`)

Zero-build shared assets loaded by the static operator consoles (`seoc-duty`, `pol-112`, etc.) and standalone operational map view.

## Operational Map View (`map.html`)

Interactive Leaflet 1.9.4 map aggregating all four pipeline microservices in one browser tab:

- **Bases** (`S6 GET /api/v1/bases`) — blue circle markers with per-type capacity (`available/total`)
- **Hazards** (`S6 GET /api/v1/hazards?active_only=true`) — severity-colored radius circles
- **Incidents** (`S1 GET /api/v1/incidents` + live `WS /ws/incidents`) — markers colored by S9 triage level (falling back to S1 severity)
- **Missions** (`S3 GET /api/v1/missions`) — base-to-incident polylines (solid = assigned, dotted green = completed, dashed red = aborted)
- **Dispatch Blocked** (`S6 GET /api/v1/dispatch`) — red `✕` markers showing blocking reasons

Layer visibility toggles persist in `localStorage["map_layers_v1"]`.

### Running the Map

Serve `frontends/` over HTTP (do **not** open `map.html` via `file://`, as CORS blocks `fetch()` from the `null` origin):

```powershell
cd frontends
python -m http.server 8000
```

Then open:

- Standalone map: `http://localhost:8000/shared/map.html`
- Or click **Map View** in the header of `seoc-duty` or `pol-112` (opens in a new tab).

### Default Service URLs & Overrides (`map-config.js`)

Defaults match `docker-compose.s1.yml` host ports:

| Key | Default |
|-----|---------|
| `s1ApiBase` | `http://localhost:18001` |
| `s9ApiBase` | `http://localhost:18009` |
| `s6ApiBase` | `http://localhost:18006` |
| `s3ApiBase` | `http://localhost:18003` |
| `s1WsUrl` | `ws://localhost:18001/ws/incidents` |
| `tileUrl` | `https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png` |
| `tileAttribution` | `© OpenStreetMap contributors` |
| `refreshMs` | `5000` |
| `mapCenter` | `[20.5937, 78.9629]` |
| `mapZoom` | `5` |
| `maxIncidents` | `500` |
| `maxMissions` | `200` |
| `fetchTimeoutMs` | `30000` |

To override defaults without editing `map.html` or `map-view.js`:

1. Copy `map-config.example.js` to `map-config.js` in `frontends/shared/`.
2. Edit the URLs/settings inside `window.MAP_CONFIG`.
3. Do **not** commit `map-config.js`. When absent, its 404 is harmless and built-in defaults apply.

All four services include `http://localhost:8000` in their default CORS origins (`S1_ENV=dev`, `S9_CORS_ORIGINS`, `S6_CORS_ORIGINS`, `S3_CORS_ORIGINS`).

### Offline / Self-Hosted Tiles & Leaflet

By default, `map.html` loads Leaflet 1.9.4 from `unpkg.com` and tiles from OpenStreetMap.

- **Self-hosted tiles:** Set `window.MAP_CONFIG.tileUrl` (and `tileAttribution`) in `map-config.js` to point at an internal XYZ tile server (e.g., `http://tiles.internal:8080/{z}/{x}/{y}.png`).
- **Offline Leaflet library:** Download `leaflet.css` and `leaflet.js` (1.9.4) into `frontends/shared/vendor/leaflet/` and update the `<link>`/`<script>` tags in `map.html`. If `unpkg.com` is unreachable, the page displays an explicit fallback message.

### Known Limitations

- **No marker clustering:** Designed for up to ~500 incidents (`maxIncidents`). List endpoints enforce `limit <= 200` server-side, so `map-view.js` automatically paginates in chunks of `<= 200` rows.
- **5-second polling for S9/S6/S3:** Only S1 incidents push in real time over WebSocket; downstream triage, dispatch, mission, base, and hazard updates poll every `refreshMs` (with a 2-second debounced refresh after each WS incident).
- **No search/filter UI or timeline playback** on the map.
- **Desktop-first layout;** no responsive mobile drawer.
- **No offline SVG fallback** if the Leaflet CDN cannot be reached.
- **Read-only / unauthenticated:** Calls only open GET endpoints.
- **Seeded hazard dates:** `services/s6-emergency-integration/config/hazards.yaml` contains `2024-12-20`/`2024-12-21` `expected_end_at` timestamps, so `GET /api/v1/hazards?active_only=true` returns 0 items on default seed data unless updated or queried with `active_only=false`.

### Pure-Logic & XSS Safety Smoke Test

```powershell
node frontends/shared/scripts/map-smoke.mjs
```

Also verifies statically that `map-view.js` contains zero occurrences of `innerHTML` (all popup DOM nodes use `document.createElement` + `textContent`).

## S1 Incident Widget (`s1-incident-widget.js` / `.css`)

Used by `seoc-duty` and `pol-112` via `<meta name="s1-api-base">` and `<meta name="s1-api-key">` (or `window.S1_CONFIG`). See the header comment in `s1-incident-widget.js` for configuration details.

## Mission History & Timeline (`history.html`)

Standalone zero-build mission history page served at `http://localhost:8000/shared/history.html` (also linked as **Mission History** from `seoc-duty` and `pol-112`, and linked from map mission popups via `?mission=<id>`).

- **Features:** Client-side filtering (status, partial incident ID, base, time range), chronological audit timeline panel from `S3 GET /api/v1/missions/{id}/events`, lazy **Extended** event count badge on map popups, `?focus=<mission_id>` deep-link back to `map.html`, 30s auto-refresh, and `localStorage` persistence (`history_filters_v1`, `history_selected_mission_v1`).
- **Config (`window.HISTORY_CONFIG`):** `s3ApiBase` (`http://localhost:18003`), `s6ApiBase` (`http://localhost:18006`), `s1ApiBase` (`http://localhost:18001`), `refreshMs` (`30000`), `mapUrl` (`/shared/map.html`), `maxMissions` (`500`).
- **Known limitations:** No WebSocket live updates (30s polling/manual refresh), no timeline scrubber/playback, mission events only (no cross-service timeline), no CSV/JSON export, no mission comparison view.
- **Smoke test:** `node frontends/shared/scripts/history-smoke.mjs` (includes static zero-`innerHTML` and positive `textContent` checks).

## DLQ Monitor (`dlq.html`)

Unified dead-letter queue triage dashboard served at `http://localhost:8000/shared/dlq.html` (linked as **DLQ Monitor** from `seoc-duty` and `pol-112`).

- **Features:** Queries all 7 services (`s1`, `s9`, `s6`, `s3`, `s8`, `s10`, `s45`) via `/api/v1/admin/dlq` using `Promise.allSettled`, sidebar health/counts, client-side filtering (service, DLQ type, since, error substring) persisted in `localStorage["dlq_filters_v1"]`, inspect modal with full-payload fetch (`?include_payload=true`), confirmed replay/delete actions (`X-API-Key` from `window.DLQ_CONFIG`), and 30s auto-refresh.
- **Config (`window.DLQ_CONFIG`):** `services` map (`name`, `baseUrl`, `apiKey`), `refreshMs` (`30000`), `maxEntriesPerService` (`100`).
- **Known limitations:** No real-time WebSocket updates (30s polling/manual refresh), no bulk-replay UI (`scripts/dlq_cli.py` remains the bulk-replay path), no Alertmanager/Grafana assets.
- **Smoke test:** `node frontends/shared/scripts/dlq-smoke.mjs` (includes static zero-`innerHTML`, positive `textContent`, and zero-`eval(` checks).

## Analytics Dashboard (`analytics.html`)

Standalone zero-build dashboard served at `http://localhost:8000/shared/analytics.html` (linked as **Analytics** from `seoc-duty` and `pol-112`).

- **Config (`window.ANALYTICS_CONFIG`):** `s10BaseUrl` (`http://localhost:18010`), `s10ApiKey` (`dev-key-change-me`), `s1BaseUrl` (`http://localhost:18001`), `s3BaseUrl` (`http://localhost:18003`), `refreshMs` (`60000`), `defaultTimeRange` (`7d`).
- **6 Panels:** Summary cards, Incidents Timeline (stacked bar by severity), Missions by Status (stacked bar), Triage Agreement (doughnut), SLA Metrics (4 stat cards), Base Utilization table with inline bars (`<50%` green, `50-80%` amber, `>80%` red).
- **Chart.js CDN + Fallback:** Uses `chart.js@4.4.0` from jsDelivr; automatically falls back to plain HTML tables if offline.
- **Controls:** Time range selector (`1h | 24h | 7d | 30d`, persisted in `localStorage["analytics_time_range_v1"]`), manual refresh, **Refresh rollups** button (`POST /api/v1/admin/rollup/refresh` with `X-API-Key`), and 60s auto-refresh.
- **Smoke test:** `node frontends/shared/scripts/analytics-smoke.mjs` (includes static zero-`innerHTML`, positive `textContent`, and zero-`eval(` checks).

## Role-Aware Console Nav (`console-nav.js` / `.css`)

Shared IIFE module (`window.ConsoleNav`) used by the 4 Phase 29 role-scoped consoles (`seoc-duty`, `pol-112`, `bc-swarm`, `bc-rescue`):

- `getConfig()` — merges `window.CONSOLE_CONFIG`, defaults, and optional `?role=<ROLE>` URL override.
- `apiFetch(url, options)` — wraps `fetch()` attaching `X-API-Key` and `X-Role` headers.
- `loadWhoami()` / `init()` — calls `S1 GET /api/v1/auth/whoami`, caches the 13-module map, updates `[data-role-badge]` elements, and hides `[data-module]` nav links where the role lacks access (`data-level`, default `R`).
- `canAccess(module, level)` / `canWrite(module)` — UI capability helpers.
- Degrades gracefully with a warning banner if S1 is unreachable (shows all nav links).

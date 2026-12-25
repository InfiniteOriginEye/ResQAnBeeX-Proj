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

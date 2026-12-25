# Frontends

This directory contains 22 static HTML/Tailwind console UIs plus the login portal and shared assets.

## Maintained (updated in Phases 9–23)

These consoles have nav links to the current operational tooling (Map View, Mission History, DLQ Monitor, Analytics) and are actively maintained:

- `frontends/tier1-state-agencies/seoc-duty/` — SEOC Duty Officer console
- `frontends/tier2-district-camp/pol-112/` — POL-112 dispatcher console

Both reference shared assets from `frontends/shared/`:

- `map.html` — live operational map (Leaflet)
- `history.html` — mission history + timeline
- `dlq.html` — dead-letter queue monitor (all 7 services)
- `analytics.html` — analytics dashboard (S10 reports + Chart.js)
- `s1-incident-widget.js` — embeddable incident intake widget

## Legacy consoles (untouched by Phases 9–23)

The remaining 20 consoles under `frontends/` are pre-Phase-1 demo UIs preserved for reference. They have **not** been updated to reference the current S1 port (`18001` vs legacy `8000`), shared asset nav links, or new APIs:

- `frontends/tier0-national/cdac-admin/`
- `frontends/tier0-national/ndma-apex/`
- `frontends/tier0-national/ndma-audit/`
- `frontends/tier0-national/ndma-mon/`
- `frontends/tier0-national/nic-infra/`
- `frontends/tier1-state-agencies/dgca-aud/`
- `frontends/tier1-state-agencies/imd-ops/`
- `frontends/tier1-state-agencies/sdma-state/`
- `frontends/tier1-state-agencies/seoc-mission/`
- `frontends/tier1-state-agencies/wpc-aud/`
- `frontends/tier2-district-camp/bc-comms/`
- `frontends/tier2-district-camp/bc-ic/`
- `frontends/tier2-district-camp/bc-liaison/`
- `frontends/tier2-district-camp/bc-rescue/`
- `frontends/tier2-district-camp/bc-route/`
- `frontends/tier2-district-camp/bc-swarm/`
- `frontends/tier2-district-camp/deoc-district/`
- `frontends/tier2-district-camp/med-coord/`
- `frontends/tier3-field/fld-cmdr/`
- `frontends/tier3-field/fld-res/`

(Plus `frontends/portal-login/` for the static role login screen.)

Operators running legacy consoles should migrate to `seoc-duty` or `pol-112`, or copy the nav link pattern from those two consoles' `index.html` files.

## Shared assets

All shared frontend tooling lives in `frontends/shared/`. See [shared/README.md](shared/README.md) for configuration patterns and usage.

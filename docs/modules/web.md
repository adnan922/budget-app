# Module: `web`

## Purpose
Mobile-first server-rendered UI (Jinja2 + HTMX + Chart.js) and installable PWA. Thin layer containing zero business logic — calls module services directly in-process.

## Public Interface (`app/web/__init__.py`)
- `web_router`, `STATIC_DIR`, `format_inr`, `parse_inr_to_paise`

## PWA & Cold-Start Behavior
- `manifest.webmanifest` and `sw.js` are served at root (`/manifest.webmanifest`, `/sw.js`) so the service worker controls the entire origin scope.
- `sw.js` caches **only** static assets and `/static/waking.html` — never authenticated HTML pages or financial JSON.
- On navigation timeout/502/503/504/network error, `sw.js` serves `/static/waking.html`, which polls `/readyz` until the app and database are awake and then reloads.

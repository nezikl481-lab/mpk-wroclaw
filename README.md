# Odjazdy MPK Wrocław

[![CI](https://github.com/nezikl481-lab/mpk-wroclaw/actions/workflows/ci.yml/badge.svg)](https://github.com/nezikl481-lab/mpk-wroclaw/actions/workflows/ci.yml)

**Live:** https://mpk-wroclaw.onrender.com

_Free hosting on Render: after a pause the first request can take ~30 seconds while the server wakes up._

A web app that shows the **next tram and bus departures** in Wrocław, built on the city's official **GTFS** timetable.

**Backend:** Python, FastAPI, SQLite (plain SQL with `sqlite3`) · **Frontend:** JavaScript, Leaflet, OpenStreetMap

## Features

- **Stop search** with suggestions (debounce, keyboard: ↑ ↓ Enter Esc, ARIA combobox)
- **Map** with stops around the visible area (Leaflet + OpenStreetMap)
- **"Near me"**: browser geolocation + stops within 800 m, sorted by distance
- **Departures board** for a stop: line, direction, minutes left; filter by stop post; refreshes every 30 s
- Correct handling of the GTFS calendar:
  - weekday flags + date range from `calendar.txt`
  - exceptions from `calendar_dates.txt` (holidays: trips added or removed)
  - **night trips** with times after `24:00:00` belong to the previous day's timetable
- Time zone `Europe/Warsaw` on the server
- **GTFS importer**: zip → SQLite, streamed with `executemany`, indexes created after loading
- 9 automated tests on a small hand-made GTFS feed

## How "next departures" works

```sql
SELECT st.departure, r.short_name, t.headsign
FROM stop_times st
JOIN trips t  ON t.trip_id  = st.trip_id
JOIN routes r ON r.route_id = t.route_id
WHERE st.stop_id IN (...)              -- all posts of the stop
  AND t.service_id IN (...)            -- services running today
  AND st.departure BETWEEN :now AND :now + 2h
ORDER BY st.departure
LIMIT 12;
```

The same query runs a second time for **yesterday's** services, shifted by 24 h, to catch night trips. The index `(stop_id, departure)` keeps it fast on millions of rows.

## Get the timetable

1. Download the GTFS file *"Rozkład jazdy transportu publicznego"* (`OtwartyWroclaw_rozklad_jazdy_GTFS.zip`) from the Wrocław open data portal: https://open-data.cui.wroclaw.pl
2. Save it as `data/gtfs.zip`
3. Import it:

```bash
python -m app.gtfs_import data/gtfs.zip
```

The timetable changes a few times a year; repeat these steps to update it.

## Run locally

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python -m app.gtfs_import data/gtfs.zip
uvicorn app.main:app --reload
```

Open http://localhost:8000. Tests: `pytest`.

## Run with Docker

```bash
docker build -t mpk-wroclaw .
docker run -p 8000:8000 mpk-wroclaw
```

Open http://localhost:8000.

## Code quality

Every push runs **GitHub Actions** (`.github/workflows/ci.yml`):

1. `ruff check .` – linter (unused imports, common bugs, import order)
2. `ruff format --check .` – the code has one consistent style
3. `pytest` – all automated tests
4. `docker build` – the Docker image still builds

Run the same checks locally:

```bash
pip install ruff
ruff check . && ruff format --check . && pytest
```

## API

| Method | Path | Description |
|---|---|---|
| GET | `/api/stops?q=rynek` | search stops (grouped by name) |
| GET | `/api/stops/nearby?lat=&lon=&radius=600` | stops near a point |
| GET | `/api/departures?name=Rynek` | next departures for all posts of a stop |
| GET | `/api/departures?stop_id=...` | departures for selected posts |
| GET | `/api/lines` | all lines |
| GET | `/api/meta` | timetable info |

## Project structure

```
app/
  gtfs_import.py   zip -> SQLite
  timetable.py     calendar logic, departures, search, distance (haversine)
  main.py          FastAPI endpoints, serves the frontend
frontend/          index.html, css/style.css, js/app.js
tests/             tests + small fake GTFS feed
data/              gtfs.zip and the generated mpk.db
```

## Possible next steps

- live vehicle positions (GTFS-Realtime) and delays
- favourite stops in `localStorage`
- PWA, so it works like a phone app

---

Timetable data: Otwarte Dane Wrocław. This is a portfolio project, not an official MPK app.
Author: **Oleksandr Andreichenko** · [GitHub](https://github.com/nezikl481-lab)

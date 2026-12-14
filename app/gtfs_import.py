"""Import a GTFS timetable (zip) into SQLite.

GTFS is the standard format for public transport timetables. The zip has CSV files:
  stops.txt       stops with coordinates
  routes.txt      lines (route_short_name = "33", "D", "145"...)
  trips.txt       one run of a line (which line, which days, final stop)
  stop_times.txt  when each trip is at each stop  (the biggest file)
  calendar.txt / calendar_dates.txt   on which days a trip runs

Usage:
  python -m app.gtfs_import path/to/gtfs.zip [data/mpk.db]
"""

import csv
import io
import sqlite3
import sys
import time
import zipfile
from pathlib import Path

DEFAULT_DB = Path(__file__).resolve().parent.parent / "data" / "mpk.db"

SCHEMA = """
DROP TABLE IF EXISTS stops; DROP TABLE IF EXISTS routes; DROP TABLE IF EXISTS trips;
DROP TABLE IF EXISTS stop_times; DROP TABLE IF EXISTS calendar; DROP TABLE IF EXISTS calendar_dates;
DROP TABLE IF EXISTS meta;

CREATE TABLE stops (stop_id TEXT PRIMARY KEY, code TEXT, name TEXT, lat REAL, lon REAL);
CREATE TABLE routes (route_id TEXT PRIMARY KEY, short_name TEXT, long_name TEXT, type INTEGER);
CREATE TABLE trips (trip_id TEXT PRIMARY KEY, route_id TEXT, service_id TEXT, headsign TEXT);
CREATE TABLE stop_times (trip_id TEXT, stop_id TEXT, departure INTEGER, stop_sequence INTEGER);
CREATE TABLE calendar (service_id TEXT PRIMARY KEY, mon INT, tue INT, wed INT, thu INT, fri INT, sat INT, sun INT,
                       start_date TEXT, end_date TEXT);
CREATE TABLE calendar_dates (service_id TEXT, date TEXT, exception_type INTEGER);
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
"""

# Indexes are created AFTER inserting: inserting into an indexed table is much slower.
INDEXES = """
CREATE INDEX idx_stop_times_stop ON stop_times (stop_id, departure);
CREATE INDEX idx_stops_name ON stops (name);
CREATE INDEX idx_trips_route ON trips (route_id);
CREATE INDEX idx_calendar_dates ON calendar_dates (date);
"""


def to_seconds(hms: str) -> int:
    """'25:10:00' -> 90600. GTFS allows hours over 24 for trips that end after midnight."""
    h, m, s = (int(x) for x in hms.strip().split(":"))
    return h * 3600 + m * 60 + s


def read_csv(zf: zipfile.ZipFile, name: str):
    if name not in zf.namelist():
        return
    with zf.open(name) as raw:
        # utf-8-sig removes the BOM that some exporters put at the start of the file
        yield from csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig"))


def import_gtfs(zip_path: Path, db_path: Path = DEFAULT_DB) -> dict:
    started = time.perf_counter()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = db_path.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)

    con = sqlite3.connect(tmp)
    con.executescript(SCHEMA)
    counts = {}
    with zipfile.ZipFile(zip_path) as zf:

        def load(table, file, row_fn, columns):
            rows = (row_fn(r) for r in read_csv(zf, file))
            sql = f"INSERT INTO {table} VALUES ({','.join('?' * columns)})"
            con.executemany(sql, rows)  # executemany streams rows, memory stays low
            counts[table] = con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

        load(
            "stops",
            "stops.txt",
            lambda r: (
                r["stop_id"],
                r.get("stop_code", ""),
                r["stop_name"].strip(),
                float(r["stop_lat"]),
                float(r["stop_lon"]),
            ),
            5,
        )
        load(
            "routes",
            "routes.txt",
            lambda r: (
                r["route_id"],
                r.get("route_short_name", ""),
                r.get("route_long_name", ""),
                int(r.get("route_type") or 3),
            ),
            4,
        )
        load(
            "trips",
            "trips.txt",
            lambda r: (r["trip_id"], r["route_id"], r["service_id"], r.get("trip_headsign", "")),
            4,
        )
        load(
            "stop_times",
            "stop_times.txt",
            lambda r: (
                r["trip_id"],
                r["stop_id"],
                to_seconds(r["departure_time"] or r["arrival_time"]),
                int(r["stop_sequence"]),
            ),
            4,
        )
        load(
            "calendar",
            "calendar.txt",
            lambda r: (
                r["service_id"],
                *(int(r[d]) for d in ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")),
                r["start_date"],
                r["end_date"],
            ),
            10,
        )
        load(
            "calendar_dates", "calendar_dates.txt", lambda r: (r["service_id"], r["date"], int(r["exception_type"])), 3
        )

    con.executescript(INDEXES)
    con.execute("INSERT INTO meta VALUES ('source', ?)", (Path(zip_path).name,))
    con.execute("INSERT INTO meta VALUES ('imported_at', datetime('now'))")
    con.commit()
    con.close()
    tmp.replace(db_path)  # swap in the new database only when the import succeeded

    counts["seconds"] = round(time.perf_counter() - started, 1)
    return counts


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    db = Path(sys.argv[2]) if len(sys.argv) > 2 else DEFAULT_DB
    print(import_gtfs(Path(sys.argv[1]), db))

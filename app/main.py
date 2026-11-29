import os
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.staticfiles import StaticFiles

from app import timetable

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = Path(os.getenv("MPK_DB", ROOT / "data" / "mpk.db"))

app = FastAPI(
    title="MPK Wrocław – departures API",
    description="Stops, nearby stops and next departures from the official GTFS timetable of Wrocław.",
    version="1.0.0",
)


def get_db() -> Iterator[sqlite3.Connection]:
    if not DB_PATH.exists():
        raise HTTPException(503, "Timetable not imported yet. Run: python -m app.gtfs_import <gtfs.zip>")
    # read-only connection: the API never changes the timetable
    con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, check_same_thread=False)
    try:
        yield con
    finally:
        con.close()


Db = Annotated[sqlite3.Connection, Depends(get_db)]


@app.get("/api/meta")
def meta(con: Db):
    info = dict(con.execute("SELECT key, value FROM meta"))
    info["stops"] = con.execute("SELECT COUNT(*) FROM stops").fetchone()[0]
    info["lines"] = con.execute("SELECT COUNT(DISTINCT short_name) FROM routes").fetchone()[0]
    rng = timetable.validity(con)
    if rng:
        info["valid_from"], info["valid_until"] = rng[0].isoformat(), rng[1].isoformat()
        info["expired"] = timetable.now_local().date() > rng[1]
    return info


@app.get("/api/stops")
def search(con: Db, q: Annotated[str, Query(min_length=2, max_length=50)]):
    return timetable.search_stops(con, q.strip())


@app.get("/api/stops/nearby")
def nearby(
    con: Db,
    lat: Annotated[float, Query(ge=-90, le=90)],
    lon: Annotated[float, Query(ge=-180, le=180)],
    radius: Annotated[int, Query(ge=50, le=2000)] = 600,
):
    return timetable.nearby_stops(con, lat, lon, radius)


@app.get("/api/departures")
def departures(
    con: Db,
    name: str | None = None,
    stop_id: Annotated[list[str] | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=40)] = 12,
):
    """Next departures for a stop NAME (all its posts) or for selected stop_id(s)."""
    if name:
        posts = timetable.stops_by_name(con, name)
        ids = [p["id"] for p in posts]
    elif stop_id:
        ids = stop_id
        posts = []
    else:
        raise HTTPException(422, "Give a stop name or stop_id")
    if not ids:
        raise HTTPException(404, "Stop not found")
    now = timetable.now_local()
    day, stale = timetable.reference_day(con, now.date())
    return {
        "stop": name,
        "posts": posts,
        "departures": timetable.departures(con, ids, now=now, limit=limit, service_day=day),
        "timetable_day": day.isoformat(),
        "stale": stale,   # True = timetable expired, showing the same weekday from the timetable
    }


@app.get("/api/lines")
def all_lines(con: Db):
    return timetable.lines(con)


app.mount("/", StaticFiles(directory=ROOT / "frontend", html=True), name="frontend")

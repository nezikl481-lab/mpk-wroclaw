"""Queries on the imported GTFS database (plain sqlite3 and SQL)."""

import math
import sqlite3
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Warsaw")
WEEKDAY_COLUMNS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
ROUTE_TYPES = {0: "tram", 3: "bus"}


def now_local() -> datetime:
    return datetime.now(TZ).replace(tzinfo=None)


def active_services(con: sqlite3.Connection, day: date) -> set[str]:
    """service_ids that run on a given day.

    1. calendar: the weekday flag is 1 and the day is inside start_date..end_date
    2. calendar_dates: exception_type 1 = extra day (e.g. a holiday timetable), 2 = removed
    """
    ymd = day.strftime("%Y%m%d")
    column = WEEKDAY_COLUMNS[day.weekday()]  # from a fixed list, so safe to put into SQL
    services = {
        row[0]
        for row in con.execute(
            f"SELECT service_id FROM calendar WHERE {column} = 1 AND start_date <= ? AND end_date >= ?", (ymd, ymd)
        )
    }
    for service_id, exception in con.execute(
        "SELECT service_id, exception_type FROM calendar_dates WHERE date = ?", (ymd,)
    ):
        if exception == 1:
            services.add(service_id)
        elif exception == 2:
            services.discard(service_id)
    return services


def search_stops(con: sqlite3.Connection, q: str, limit: int = 15) -> list[dict]:
    """One result per stop NAME. A name usually has several posts (one per direction)."""
    rows = con.execute(
        """SELECT name, COUNT(*) AS posts, AVG(lat), AVG(lon)
           FROM stops WHERE name LIKE ? GROUP BY name
           ORDER BY (name LIKE ?) DESC, name LIMIT ?""",
        (f"%{q}%", f"{q}%", limit),  # names that START with the text come first
    ).fetchall()
    return [{"name": n, "posts": p, "lat": la, "lon": lo} for n, p, la, lo in rows]


def stops_by_name(con: sqlite3.Connection, name: str) -> list[dict]:
    rows = con.execute("SELECT stop_id, code, name, lat, lon FROM stops WHERE name = ? ORDER BY code", (name,))
    return [dict(zip(("id", "code", "name", "lat", "lon"), r, strict=True)) for r in rows]


def distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Haversine formula: distance on the Earth's surface in metres."""
    r = 6_371_000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def nearby_stops(con: sqlite3.Connection, lat: float, lon: float, radius_m: int = 600, limit: int = 12) -> list[dict]:
    # A cheap square filter in SQL first, then the exact distance in Python only for those rows.
    dlat = radius_m / 111_000
    dlon = radius_m / (111_000 * math.cos(math.radians(lat)))
    rows = con.execute(
        "SELECT stop_id, code, name, lat, lon FROM stops WHERE lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?",
        (lat - dlat, lat + dlat, lon - dlon, lon + dlon),
    ).fetchall()
    result = []
    for stop_id, code, name, slat, slon in rows:
        d = distance_m(lat, lon, slat, slon)
        if d <= radius_m:
            result.append({"id": stop_id, "code": code, "name": name, "lat": slat, "lon": slon, "distance_m": round(d)})
    return sorted(result, key=lambda s: s["distance_m"])[:limit]


def _departures_for_day(con, stop_ids, services, start_s, end_s, day_offset_s, limit):
    if not services or not stop_ids:
        return []
    stop_marks = ",".join("?" * len(stop_ids))
    service_marks = ",".join("?" * len(services))
    sql = f"""
        SELECT st.departure, st.stop_id, r.short_name, r.type, t.headsign
        FROM stop_times st
        JOIN trips t  ON t.trip_id = st.trip_id
        JOIN routes r ON r.route_id = t.route_id
        WHERE st.stop_id IN ({stop_marks})
          AND t.service_id IN ({service_marks})
          AND st.departure BETWEEN ? AND ?
        ORDER BY st.departure
        LIMIT ?"""
    params = [*stop_ids, *services, start_s, end_s, limit]
    return [
        (dep - day_offset_s, stop_id, line, rtype, head) for dep, stop_id, line, rtype, head in con.execute(sql, params)
    ]


def validity(con: sqlite3.Connection) -> tuple[date, date] | None:
    """First and last day covered by the timetable (from calendar.txt)."""
    row = con.execute("SELECT MIN(start_date), MAX(end_date) FROM calendar").fetchone()
    if not row or not row[0]:
        return None

    def parse(s: str) -> date:  # GTFS dates look like 20251124
        return date(int(s[:4]), int(s[4:6]), int(s[6:]))

    return parse(row[0]), parse(row[1])


def reference_day(con: sqlite3.Connection, day: date) -> tuple[date, bool]:
    """Which timetable day to use for `day`.

    Normally the day itself. If the imported timetable has already expired
    (or not started yet) there are no trips for today, so we take the closest
    day INSIDE the timetable with the same weekday and mark the answer as stale.
    """
    if active_services(con, day):
        return day, False
    rng = validity(con)
    if not rng:
        return day, False
    first, last = rng
    anchor = last if day > last else first if day < first else day
    step = -1 if day > last else 1
    for k in range(14):
        candidate = anchor + timedelta(days=step * k)
        if candidate.weekday() == day.weekday() and first <= candidate <= last and active_services(con, candidate):
            return candidate, True
    return day, False


def departures(
    con: sqlite3.Connection,
    stop_ids: list[str],
    now: datetime | None = None,
    limit: int = 12,
    window_min: int = 120,
    service_day: date | None = None,
) -> list[dict]:
    """Next departures from the given stop posts.

    Times are seconds since midnight of the service day. A night trip of
    YESTERDAY's timetable can depart at "24:20:00" = today 00:20, so we
    check yesterday's services too (shifted by 24 h).
    `service_day` lets the caller use another timetable day (see reference_day).
    """
    now = now or now_local()
    today = now.date()
    sday = service_day or today
    now_s = now.hour * 3600 + now.minute * 60 + now.second
    end_s = now_s + window_min * 60

    rows = _departures_for_day(con, stop_ids, sorted(active_services(con, sday)), now_s, end_s, 0, limit)
    rows += _departures_for_day(
        con,
        stop_ids,
        sorted(active_services(con, sday - timedelta(days=1))),
        now_s + 86400,
        end_s + 86400,
        86400,
        limit,
    )
    rows.sort(key=lambda r: r[0])

    result = []
    for dep_s, stop_id, line, rtype, headsign in rows[:limit]:
        when = datetime.combine(today, datetime.min.time()) + timedelta(seconds=dep_s)
        result.append(
            {
                "line": line,
                "type": ROUTE_TYPES.get(rtype, "bus"),
                "direction": headsign,
                "stop_id": stop_id,
                "time": when.strftime("%H:%M"),
                "in_min": max(0, math.floor((when - now).total_seconds() / 60)),
            }
        )
    return result


def lines(con: sqlite3.Connection) -> list[dict]:
    rows = con.execute("SELECT DISTINCT short_name, type FROM routes ORDER BY type, LENGTH(short_name), short_name")
    return [{"line": n, "type": ROUTE_TYPES.get(t, "bus")} for n, t in rows]

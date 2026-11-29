import sqlite3
from datetime import date, datetime

from app import timetable
from app.gtfs_import import to_seconds


def con(db):
    return sqlite3.connect(db)


def test_to_seconds():
    assert to_seconds("08:05:30") == 8 * 3600 + 5 * 60 + 30
    assert to_seconds("24:20:00") == 87600  # after midnight, still the previous service day


def test_active_services(db):
    c = con(db)
    assert timetable.active_services(c, date(2026, 12, 1)) == {"WEEKDAY"}           # Tuesday
    assert timetable.active_services(c, date(2026, 12, 5)) == {"WEEKEND"}           # Saturday
    assert timetable.active_services(c, date(2026, 12, 24)) == {"HOLIDAY"}          # exception day
    assert timetable.active_services(c, date(2028, 1, 4)) == set()                  # after end_date


def test_departures_weekday(db):
    now = datetime(2026, 12, 1, 7, 55)
    deps = timetable.departures(con(db), ["1", "2"], now=now)
    assert [(d["line"], d["time"], d["in_min"]) for d in deps] == [("33", "08:00", 5), ("33", "08:20", 25)]
    assert deps[0]["type"] == "tram"


def test_departures_holiday_exception(db):
    deps = timetable.departures(con(db), ["1"], now=datetime(2026, 12, 24, 7, 55))
    assert [d["time"] for d in deps] == ["08:15"]


def test_night_trip_from_previous_day(db):
    # 00:10 on Wednesday: the 24:20 trip belongs to Tuesday's timetable
    deps = timetable.departures(con(db), ["4"], now=datetime(2026, 12, 2, 0, 10))
    assert [(d["line"], d["time"]) for d in deps] == [("240", "00:20")]


def test_search_groups_posts(db):
    found = timetable.search_stops(con(db), "ryn")
    assert found[0]["name"] == "Rynek" and found[0]["posts"] == 2


def test_nearby_sorted_by_distance(db):
    near = timetable.nearby_stops(con(db), 51.1100, 17.0320, radius_m=300)
    assert [s["id"] for s in near] == ["1", "2"]
    assert near[0]["distance_m"] == 0


def test_distance():
    # Rynek -> Dworzec Główny is about 1.2 km
    d = timetable.distance_m(51.1100, 17.0320, 51.0990, 17.0360)
    assert 1100 < d < 1350


def test_api(client):
    assert client.get("/api/meta").json()["stops"] == 4
    assert client.get("/api/stops", params={"q": "Most"}).json()[0]["name"] == "Most Grunwaldzki"
    r = client.get("/api/departures", params={"name": "Rynek"})
    assert r.status_code == 200 and len(r.json()["posts"]) == 2
    assert client.get("/api/departures", params={"name": "Nie ma"}).status_code == 404
    assert client.get("/api/stops", params={"q": "a"}).status_code == 422


def test_reference_day_inside_timetable(db):
    assert timetable.reference_day(con(db), date(2026, 12, 1)) == (date(2026, 12, 1), False)


def test_expired_timetable_uses_same_weekday(db):
    # the test feed ends on 2027-12-31; 2028-01-03 is a Monday
    day, stale = timetable.reference_day(con(db), date(2028, 1, 3))
    assert stale and day.weekday() == 0 and day <= date(2027, 12, 31)
    deps = timetable.departures(con(db), ["1"], now=datetime(2028, 1, 3, 7, 55), service_day=day)
    assert [d["time"] for d in deps] == ["08:00", "08:20"]


def test_meta_has_validity(client):
    m = client.get("/api/meta").json()
    assert m["valid_from"] == "2026-01-01" and m["valid_until"] == "2027-12-31"

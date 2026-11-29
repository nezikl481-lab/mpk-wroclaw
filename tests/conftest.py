"""A tiny hand-made GTFS feed (NOT real MPK data) used only by the tests."""

import io
import os
import tempfile
import zipfile
from pathlib import Path

import pytest

TMP = Path(tempfile.mkdtemp())
DB = TMP / "test.db"
os.environ["MPK_DB"] = str(DB)

FILES = {
    "stops.txt": """stop_id,stop_code,stop_name,stop_lat,stop_lon
1,10001,Rynek,51.1100,17.0320
2,10002,Rynek,51.1102,17.0325
3,20001,Most Grunwaldzki,51.1110,17.0480
4,30001,Dworzec Główny,51.0990,17.0360
""",
    "routes.txt": """route_id,route_short_name,route_long_name,route_type
R33,33,Pilczyce - Sępolno,0
R145,145,Kowale - Sołtysowice,3
RN,240,Nocna,3
""",
    "trips.txt": """route_id,service_id,trip_id,trip_headsign
R33,WEEKDAY,T1,Sępolno
R33,WEEKDAY,T2,Sępolno
R145,WEEKEND,T3,Sołtysowice
R33,HOLIDAY,T4,Sępolno
RN,WEEKDAY,T5,Kowale
""",
    "stop_times.txt": """trip_id,arrival_time,departure_time,stop_id,stop_sequence
T1,08:00:00,08:00:00,1,1
T1,08:05:00,08:05:00,3,2
T2,08:20:00,08:20:00,1,1
T3,08:10:00,08:10:00,2,1
T4,08:15:00,08:15:00,1,1
T5,24:20:00,24:20:00,4,1
""",
    "calendar.txt": """service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date
WEEKDAY,1,1,1,1,1,0,0,20260101,20271231
WEEKEND,0,0,0,0,0,1,1,20260101,20271231
""",
    # 2026-12-24 (Thursday): weekday trips removed, holiday trips added
    "calendar_dates.txt": """service_id,date,exception_type
WEEKDAY,20261224,2
HOLIDAY,20261224,1
""",
}


def make_zip() -> Path:
    path = TMP / "gtfs.zip"
    with zipfile.ZipFile(path, "w") as zf:
        for name, text in FILES.items():
            zf.writestr(name, text)
    return path


@pytest.fixture(scope="session")
def db():
    from app.gtfs_import import import_gtfs

    import_gtfs(make_zip(), DB)
    return DB


@pytest.fixture(scope="session")
def client(db):
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        yield c

import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
import demo
from live import LiveFeed
from race import TORONTO, Race, is_bus
from schedule import build_db, place_stops


class FakeLive:
    def __init__(self, trips):
        self.found = trips

    def trips(self, route_ids):
        return self.found


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    path = tmp_path_factory.mktemp("d") / "x.sqlite"
    build_db(demo.gtfs_zip(), path)
    return path


# 12:01 pm: the next scheduled eastbound car leaves stop 0 at 12:12.
NOW = int(datetime(2026, 12, 25, 12, 1, tzinfo=TORONTO).timestamp())


def east(db):
    return next(d["id"] for d in Race(db, None).directions("599") if "Harbour" in d["headsign"])


def test_schedule_when_feed_is_down(db):
    r = Race(db, FakeLive(None)).run(east(db), 0, 5, 5, NOW)
    assert not r["feed_ok"] and not r["car"]["live"]
    assert (r["car"]["wait"], r["car"]["ride"]) == (11 * 60, 5 * demo.HOP)


def test_live_time_then_schedule_ride(db):
    trip = {"trip_id": f"E-{12*3600+720}", "vehicle": "4400", "stops": {"E0": ("time", NOW + 60)}}
    car = Race(db, FakeLive([trip])).run(east(db), 0, 5, 5, NOW)["car"]
    assert car["live"] and (car["wait"], car["ride"]) == (60, 5 * demo.HOP)


def test_delay_only_feed(db):
    trip = {"trip_id": f"E-{12*3600+720}", "vehicle": "", "stops": {"E0": ("delay", 120)}}
    assert Race(db, FakeLive([trip])).run(east(db), 0, 5, 5, NOW)["car"]["wait"] == 13 * 60


def test_unknown_live_trip(db):
    trip = {"trip_id": "extra", "vehicle": "1",
            "stops": {"E0": ("time", NOW + 30), "E1": ("time", NOW + 90)}}
    assert Race(db, FakeLive([trip])).run(east(db), 0, 1, 5, NOW)["car"]["total"] == 90


def test_skipped_finish_falls_back(db):
    trip = {"trip_id": f"E-{12*3600+720}", "vehicle": "1",
            "stops": {"E0": ("time", NOW + 30), "E5": ("skip", None)}}
    assert not Race(db, FakeLive([trip])).run(east(db), 0, 5, 5, NOW)["car"]["live"]


def test_after_midnight_uses_yesterdays_trips(db):
    # The 23:48 trip reaches stop 8 at 24:02:40.
    now = int(datetime(2026, 12, 26, 0, 1, tzinfo=TORONTO).timestamp())
    assert Race(db, FakeLive(None)).run(east(db), 8, 9, 5, now)["car"]["wait"] == 100


def test_walk_time_and_bad_input(db):
    race = Race(db, FakeLive([]))
    r = race.run(east(db), 0, 9, 6, NOW)
    assert r["walk"] == pytest.approx(r["distance"] / (6 / 3.6), abs=1)
    with pytest.raises(ValueError):
        race.run(east(db), 5, 5, 5, NOW)


def test_protobuf_round_trip(db):
    r = Race(db, LiveFeed(demo.fetch)).run(east(db), 0, 5, 5)
    assert r["feed_ok"]


def test_stops_on_a_loop_stay_in_order():
    shape = [(43.0, -79.0), (43.0, -78.99), (43.001, -78.99), (43.0, -78.99), (43.0, -79.0)]
    along = place_stops(shape, [(43.0, -78.998), (43.001, -78.99), (43.0, -78.998)])
    assert along[0] < along[1] < along[2] and along[0] < 300


def test_next_departure_when_nothing_is_close(db, monkeypatch):
    race = Race(db, FakeLive([]))
    whole = race.scheduled
    monkeypatch.setattr(race, "scheduled", lambda r, o, n, ahead=0: whole(r, o, n, ahead))
    r = race.run(east(db), 0, 5, 5, NOW)
    assert r["car"] is None and r["next_at"] == "12:12 PM"


def test_replacement_buses():
    assert is_bus("8711", "East") and not is_bus("4476", "East")
    assert is_bus(None, "501B Queen Replacement Bus") and not is_bus("D001", "Demo")

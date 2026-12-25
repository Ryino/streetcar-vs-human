import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
import demo
from race import Race
from test_race import NOW, FakeLive, db  # noqa: F401
from trip import Trips, ride_track

PTS = demo.points()
NORTH = demo.cross_points()


def plan(db, live=None):  # noqa: F811
    return Trips(Race(db, FakeLive(live)), demo.DemoPlaces())


def rides(option):
    return [leg for leg in option["legs"] if leg["kind"] == "ride"]


def check(option):
    assert sum(leg["seconds"] for leg in option["legs"]) == option["total"]
    assert all(leg["seconds"] >= 0 for leg in option["legs"])
    times = [p[0] for leg in option["legs"] for p in leg["track"]]
    assert times == sorted(times) and times[-1] == pytest.approx(option["total"], abs=1)


def test_direct_trip_adds_up(db):  # noqa: F811
    r = plan(db).run((PTS[1][0] + 0.002, PTS[1][1]), (PTS[8][0] - 0.002, PTS[8][1]), 5, NOW)
    best = r["options"][0]
    check(best)
    assert [leg["route"] for leg in rides(best)] == ["599"]


def test_goes_the_other_way(db):  # noqa: F811
    ride = rides(plan(db).run(PTS[8], PTS[1], 5, NOW)["options"][0])[0]
    assert ride["track"][0][2] > ride["track"][-1][2]


def test_switches_streetcars(db):  # noqa: F811
    r = plan(db).run(PTS[0], NORTH[-1], 5, NOW)
    two = [o for o in r["options"] if len(rides(o)) == 2]
    assert two and [leg["route"] for leg in rides(two[0])] == ["599", "598"]
    check(two[0])
    first, second = rides(two[0])
    # You can't board the second car before getting off the first.
    assert second["track"][0][0] >= first["track"][-1][0] + 30


def test_missed_connection_takes_the_next_car(db):  # noqa: F811
    live = [
        {"trip_id": "a", "route": "599", "vehicle": "4400",
         "stops": {"E0": ("time", NOW + 60), "E4": ("time", NOW + 600)}},
        {"trip_id": "b", "route": "598", "vehicle": "4401",  # leaves 10 seconds after
         "stops": {"N0": ("time", NOW + 610), "N5": ("time", NOW + 1000)}},
        {"trip_id": "c", "route": "598", "vehicle": "4402",
         "stops": {"N0": ("time", NOW + 700), "N5": ("time", NOW + 1100)}}]
    r = plan(db, live).run(PTS[0], NORTH[-1], 5, NOW)
    two = next(o for o in r["options"] if len(rides(o)) == 2)
    assert [leg["vehicle"] for leg in rides(two)] == ["4400", "4402"]


def test_ghost_trips_are_ignored(db):  # noqa: F811
    # With live cars on the route, a scheduled trip already under way but not in the feed is dropped.
    live = [{"trip_id": "x", "route": "599", "vehicle": "1",
             "stops": {"E0": ("time", NOW + 5), "E9": ("time", NOW + 900)}}]
    cars, _ = Race(db, FakeLive(live)).network(NOW)
    kept = [c for c in cars if c["route"] == "599" and not c["live"]]
    assert kept and min(c["calls"][0][1] for c in kept) > NOW + 600


def test_no_streetcar_nearby(db):  # noqa: F811
    assert plan(db).run((43.77, -79.25), (43.78, -79.24), 5, NOW)["options"] == []


def test_outside_toronto(db):  # noqa: F811
    with pytest.raises(ValueError):
        plan(db).run((45.4, -75.7), PTS[0], 5, NOW)


def test_ride_track_hits_the_stops():
    shape = [[43.0, -79.0], [43.0, -78.99], [43.01, -78.99]]
    t = ride_track(shape, [[100, 200], [200, 1000]])
    assert t[0][0] == 100 and t[-1][0] == 200 and len(t) == 3


def test_walks_further_when_nothing_is_close(db):  # noqa: F811
    r = plan(db).run((PTS[0][0] - 0.016, PTS[0][1]), PTS[9], 5, NOW)
    assert r["options"] and r["options"][0]["legs"][0]["seconds"] > 1200


def test_needless_changes_are_dropped():
    def option(rides, total):
        return {"total": total, "legs": [{"kind": "ride"}] * rides}
    a, b, c = option(1, 1500), option(2, 1800), option(3, 1700)
    assert Trips._worthwhile([a, b, c]) == [a, b]
    assert Trips._worthwhile([a, option(2, 2200), option(3, 1400)]) == [a, option(3, 1400)]

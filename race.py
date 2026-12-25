"""Work out who wins: the streetcar (wait + ride) or a human on foot."""
import json
import sqlite3
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

TORONTO = ZoneInfo("America/Toronto")
LOOK_AHEAD = 2 * 3600


def is_bus(vehicle, headsign):
    """Buses often fill in. TTC streetcars are numbered in the 4400s to 4600s."""
    if vehicle and vehicle.isdigit():
        return not 4400 <= int(vehicle) <= 4699
    return "Replacement Bus" in headsign


class Race:
    def __init__(self, db_path, live):
        self.db_path = db_path
        self.live = live
        self.trip_list = None

    def rows(self, sql, args=()):
        db = sqlite3.connect(self.db_path)
        try:
            return db.execute(sql, args).fetchall()
        finally:
            db.close()

    # ---------- lists for the menus ----------
    def routes(self):
        """Daytime routes first; the 3xx ones only run overnight."""
        return [{"id": i, "short": s, "name": n + (" (overnight)" if s[0] == "3" else "")}
                for i, s, n in self.rows(
                    "SELECT id, short, name FROM routes ORDER BY short LIKE '3%', short")]

    def directions(self, route_id):
        info = {i: (n, la, lo) for i, n, la, lo in self.rows("SELECT id,name,lat,lon FROM stops")}
        return [{
            "id": i, "headsign": sign, "shape": json.loads(shape),
            "stops": [{"id": s, "name": info[s][0], "lat": info[s][1], "lon": info[s][2],
                       "along": along} for s, along in json.loads(stops)],
        } for i, sign, stops, shape in self.rows(
            "SELECT id,headsign,stops,shape FROM directions WHERE route_id=? "
            "ORDER BY headsign LIKE '%Replacement Bus%', headsign",
            (route_id,))]

    def stop_places(self):
        """Stops as searchable places, so "queen and spadina" works."""
        return [[n, "streetcar stop", "", la, lo, 0, ""] for n, la, lo in
                self.rows("SELECT name, avg(lat), avg(lon) FROM stops GROUP BY name")]

    def route_ids(self, route_id):
        """The live feed may use the public number (501) or the internal id."""
        found = self.rows("SELECT short FROM routes WHERE id=?", (route_id,))
        return {route_id, *(r[0] for r in found)}

    # ---------- finding streetcars ----------
    def _services(self, day):
        ymd = day.strftime("%Y%m%d")
        on = {s for s, days, start, end in self.rows("SELECT * FROM calendar")
              if days[day.weekday()] == "1" and start <= ymd <= end}
        for s, kind in self.rows("SELECT service_id,type FROM calendar_dates WHERE date=?", (ymd,)):
            on.add(s) if kind == 1 else on.discard(s)
        return on

    @staticmethod
    def _zero(day):
        """Where a service day's clock starts: noon minus 12 hours, as GTFS defines it."""
        return int(datetime(day.year, day.month, day.day, 12, tzinfo=TORONTO).timestamp()) - 12 * 3600

    def scheduled(self, route_id, origin, now, ahead=LOOK_AHEAD):
        """Upcoming scheduled trips that call at the origin stop."""
        found = []
        today = datetime.fromtimestamp(now, TORONTO).date()
        for day in (today + timedelta(days=d) for d in (-1, 0, 1)):  # trips can run past midnight
            zero = self._zero(day)
            services = self._services(day)
            for trip, service, seq in self.rows(
                    "SELECT s.trip_id,t.service_id,s.seq FROM stop_times s "
                    "JOIN trips t ON t.id=s.trip_id "
                    "WHERE s.stop_id=? AND t.route_id=? AND s.secs BETWEEN ? AND ?",
                    (origin, route_id, now - zero, now - zero + ahead)):
                if service in services:
                    calls = self.rows("SELECT stop_id,secs FROM stop_times WHERE trip_id=? "
                                      "AND seq>=? ORDER BY seq", (trip, seq))
                    found.append({"vehicle": None, "live": False,
                                  "calls": [(s, zero + t) for s, t in calls]})
        return found

    def predicted(self, route_id, origin, now):
        """Live trips heading for the origin stop. None when the feed is down."""
        updates = self.live.trips(self.route_ids(route_id))
        if updates is None:
            return None
        found = []
        midnight = self._zero(datetime.fromtimestamp(now, TORONTO).date())
        for u in updates:
            if origin not in u["stops"]:
                continue
            plan = self.rows("SELECT stop_id,secs FROM stop_times WHERE trip_id=? ORDER BY seq",
                             (u["trip_id"],))
            at = next((i for i, (s, _) in enumerate(plan) if s == origin), None)
            if at is None:  # an extra trip: trust the live stops alone
                calls = sorted(((s, int(v)) for s, (k, v) in u["stops"].items() if k == "time"),
                               key=lambda c: c[1])
                start = next((i for i, c in enumerate(calls) if c[0] == origin), None)
                calls = calls[start:] if start is not None else []
            else:
                calls = self._blend(plan[at:], u["stops"], midnight, now)
            if calls and now <= calls[0][1] <= now + LOOK_AHEAD:
                found.append({"vehicle": u["vehicle"] or None, "live": True, "calls": calls})
        return found

    @staticmethod
    def _blend(plan, stops, midnight, now):
        """Use live times; between them, keep the schedule's ride times."""
        kind, value = stops[plan[0][0]]
        if kind == "skip":
            return []
        if kind == "time":
            shift = value - plan[0][1]
        else:  # only a delay given: pick the service day that puts the trip nearest to now
            shift = min((midnight + d * 86400 + value for d in (-1, 0)),
                        key=lambda s: abs(plan[0][1] + s - now))
        zero = shift - (value if kind == "delay" else 0)
        calls, last = [], 0
        for stop, secs in plan:
            kind, value = stops.get(stop, (None, None))
            if kind == "skip":
                continue
            if kind == "time" and value >= last:
                shift = value - secs
            elif kind == "delay" and stops[plan[0][0]][0] == "delay":
                shift = zero + value
            last = max(last, int(secs + shift))
            calls.append((stop, last))
        return calls

    # ---------- every car at once, for trips with transfers ----------
    def _trip_calls(self, trip_ids):
        out = {}
        ids = list(trip_ids)
        for n in range(0, len(ids), 500):
            part = ids[n:n + 500]
            for trip, stop, secs in self.rows(
                    f"SELECT trip_id,stop_id,secs FROM stop_times WHERE trip_id IN "
                    f"({','.join('?' * len(part))}) ORDER BY trip_id,seq", part):
                out.setdefault(trip, []).append((stop, secs))
        return out

    def _all_trips(self):
        """(trip, route, service, first call, last call), read once."""
        if self.trip_list is None:
            self.trip_list = self.rows(
                "SELECT t.id,t.route_id,t.service_id,min(s.secs),max(s.secs) "
                "FROM trips t JOIN stop_times s ON s.trip_id=t.id GROUP BY t.id")
        return self.trip_list

    def network(self, now):
        """(cars on the road or due soon, whether the live feed is up)."""
        real = {}  # live feed route name -> our route id
        for i, short in self.rows("SELECT id,short FROM routes"):
            real[i] = real[short] = i
        updates = self.live.trips(set(real))
        cars, seen, live_routes = [], set(), set()
        midnight = self._zero(datetime.fromtimestamp(now, TORONTO).date())
        plans = self._trip_calls({u["trip_id"] for u in updates or []})
        for u in updates or []:
            route = real.get(u["route"])
            plan = plans.get(u["trip_id"], [])
            at = next((i for i, (s, _) in enumerate(plan)
                       if u["stops"].get(s, ("skip",))[0] != "skip"), None)
            if at is None:
                calls = sorted(((s, int(v)) for s, (k, v) in u["stops"].items() if k == "time"),
                               key=lambda c: c[1])
            else:
                calls = self._blend(plan[at:], u["stops"], midnight, now)
            calls = [c for c in calls if c[1] >= now]
            if route and len(calls) > 1:
                seen.add(u["trip_id"])
                live_routes.add(route)
                cars.append({"route": route, "vehicle": u["vehicle"] or None,
                             "live": True, "calls": calls})
        # Add the schedule. On a route with live cars, skip trips that should have
        # started already but aren't in the feed: those are ghosts.
        today = datetime.fromtimestamp(now, TORONTO).date()
        due = {}
        for day in (today + timedelta(days=d) for d in (-1, 0, 1)):
            zero, services = self._zero(day), self._services(day)
            for trip, route, service, first, last in self._all_trips():
                if (service in services and trip not in seen and zero + last >= now
                        and zero + first <= now + LOOK_AHEAD
                        and (route not in live_routes or zero + first > now)):
                    due[trip] = (route, zero)
        for trip, calls in self._trip_calls(due).items():
            route, zero = due[trip]
            calls = [(s, zero + t) for s, t in calls if zero + t >= now]
            if len(calls) > 1:
                cars.append({"route": route, "vehicle": None, "live": False, "calls": calls})
        return cars, updates is not None

    # ---------- the race ----------
    def run(self, direction_id, start, end, kmh, now=None):
        now = int(now or time.time())
        row = self.rows("SELECT route_id,stops,headsign FROM directions WHERE id=?", (direction_id,))
        if not row:
            raise ValueError("Unknown direction.")
        route_id, stops = row[0][0], json.loads(row[0][1])
        if not 0 <= start < end < len(stops):
            raise ValueError("The finish has to come after the start.")
        if not 1 <= kmh <= 25:
            raise ValueError("Walking speed must be between 1 and 25 km/h.")
        origin, base = stops[start]

        cars = self.predicted(route_id, origin, now)
        feed_ok = cars is not None
        if not any(stops[end][0] in dict(c["calls"][1:]) for c in cars or []):
            cars = self.scheduled(route_id, origin, now)

        def first_to(stop):
            """The car that reaches a stop first, and when."""
            options = [(t, i) for i, c in enumerate(cars) for s, t in c["calls"][1:] if s == stop]
            return min(options) if options else None

        def on_foot(i):
            return round((stops[i][1] - base) / (kmh / 3.6))

        board = []
        for i in range(start + 1, len(stops)):
            hit = first_to(stops[i][0])
            board.append({"index": i, "walk": on_foot(i), "ride": hit[0] - now if hit else None})

        walk, hit, car, next_at = on_foot(end), first_to(stops[end][0]), None, None
        if not hit:
            later = [c["calls"][0][1] for c in self.scheduled(route_id, origin, now, 86400)
                     if stops[end][0] in dict(c["calls"][1:])]
            if later:
                next_at = datetime.fromtimestamp(min(later), TORONTO).strftime("%I:%M %p").lstrip("0")
        if hit:
            chosen = cars[hit[1]]
            along, timeline, i = dict(), [], start
            for stop, t in chosen["calls"]:  # match the car's stops to track distance
                j = next((n for n in range(i, end + 1) if stops[n][0] == stop), None)
                if j is not None:
                    timeline.append([t - now, stops[j][1] - base])
                    i = j + 1
                if j == end:
                    break
            wait = chosen["calls"][0][1] - now
            car = {"wait": wait, "ride": hit[0] - now - wait, "total": hit[0] - now,
                   "live": chosen["live"], "vehicle": chosen["vehicle"], "timeline": timeline,
                   "bus": is_bus(chosen["vehicle"], row[0][2])}
        winner = "human" if not car or walk < car["total"] else (
            "tie" if walk == car["total"] else "streetcar")
        return {"winner": winner, "margin": abs(walk - car["total"]) if car else None,
                "walk": walk, "distance": round(stops[end][1] - base), "car": car,
                "feed_ok": feed_ok, "board": board, "next_at": next_at}

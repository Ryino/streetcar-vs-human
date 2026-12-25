"""Door to door: walk the whole way, or use up to three streetcars."""
import time

from places import DETOUR, in_toronto
from race import is_bus
from schedule import metres

ACCESS = (1200, 2500)  # walk to a stop: try nearby ones first, then further, in metres
MAX_SWITCH = 250    # how far apart two stops can be to switch between them, in metres
MAX_RIDES = 3
SWITCH_SECONDS = 30  # getting off and finding the other stop
SHOW_WITHIN = 10 * 60  # a transfer is worth showing if it costs no more than this


def cumulative(path):
    out = [0.0]
    for a, b in zip(path, path[1:]):
        out.append(out[-1] + metres(a, b))
    return out


def walk_track(path, start, seconds):
    """[[time, lat, lon], ...] for a steady walk along a path."""
    cum = cumulative(path)
    whole = cum[-1] or 1
    return [[round(start + seconds * d / whole, 1), *p] for d, p in zip(cum, path)]


def ride_track(shape, timeline):
    """[[time, lat, lon], ...] along the rails. timeline is [[time, metres], ...]."""
    cum = cumulative(shape)
    marks = sorted({d for _, d in timeline} |
                   {d for d in cum if timeline[0][1] < d < timeline[-1][1]})
    out, seg, hop = [], 1, 1
    for d in marks:
        while seg < len(cum) - 1 and cum[seg] < d:
            seg += 1
        while hop < len(timeline) - 1 and timeline[hop][1] < d:
            hop += 1
        f = min(1, max(0, (d - cum[seg - 1]) / ((cum[seg] - cum[seg - 1]) or 1)))
        a, b = shape[seg - 1], shape[seg]
        (t0, d0), (t1, d1) = timeline[hop - 1], timeline[hop]
        t = t0 + (t1 - t0) * (d - d0) / ((d1 - d0) or 1)
        out.append([round(t, 1), a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f])
    return out


class Trips:
    def __init__(self, race, places):
        self.race, self.places = race, places
        self.names = {r["id"]: r["short"] for r in race.routes()}
        self.lines = [{**d, "route": r} for r in self.names for d in race.directions(r)]
        self.stops = {i: (n, (la, lo)) for i, n, la, lo in
                      race.rows("SELECT id,name,lat,lon FROM stops")}
        order = sorted((p[0], i, p) for i, (_, p) in self.stops.items())
        self.close = {i: [(i, 0.0)] for i in self.stops}  # stops you can switch between
        for n, (lat, i, p) in enumerate(order):
            for lat2, k, q in order[n + 1:]:
                if (lat2 - lat) * 111000 > MAX_SWITCH:
                    break
                d = metres(p, q)
                if d <= MAX_SWITCH:
                    self.close[i].append((k, d * DETOUR))
                    self.close[k].append((i, d * DETOUR))

    def _around(self, point, reach):
        out = {}
        for i, (_, p) in self.stops.items():
            d = metres(p, point)
            if d <= reach:
                out[i] = d * DETOUR
        return out

    def _plans(self, cars, start, finish, pace, now, reach):
        """The quickest plan for each number of rides: [[(route, on, off), ...], ...]."""
        ends = self._around(finish, reach)
        # ready[stop] = (when you can board there, route you came on, plan so far)
        ready = {s: (now + d / pace, None, ()) for s, d in self._around(start, reach).items()}
        plans = []
        for _ in range(MAX_RIDES):
            reached = {}
            for car in cars:
                came, board = None, None
                for stop, t in car["calls"]:
                    if came and (stop not in reached or t < reached[stop][0]):
                        reached[stop] = (t, car["route"], (*came[2], (car["route"], board, stop)))
                    here = ready.get(stop)
                    # First chance to board; switching to the same route is pointless.
                    if not came and here and here[0] <= t and here[1] != car["route"]:
                        came, board = here, stop
            done = [(t + ends[s] / pace, plan) for s, (t, _, plan) in reached.items() if s in ends]
            if done:
                plans.append(min(done)[1])
            ready = {}
            for stop, (t, route, plan) in reached.items():
                for other, d in self.close[stop]:
                    when = t + d / pace + SWITCH_SECONDS
                    if other not in ready or when < ready[other][0]:
                        ready[other] = (when, route, plan)
        return plans

    @staticmethod
    def _catch(cars, route, on, off, ready):
        """The first car to reach `off` that you can board at `on`: (car, calls between)."""
        best = None
        for car in cars:
            if car["route"] != route:
                continue
            a = next((i for i, (s, t) in enumerate(car["calls"]) if s == on and t >= ready), None)
            if a is None:
                continue
            b = next((i for i in range(a + 1, len(car["calls"])) if car["calls"][i][0] == off), None)
            if b and (best is None or car["calls"][b][1] < best[1][-1][1]):
                best = car, car["calls"][a:b + 1]
        return best

    def _ride(self, route, car, calls, now):
        """One ride, drawn along the rails where the route map covers it."""
        track, sign = None, ""
        for line in self.lines:
            if line["route"] != route:
                continue
            timeline, i = [], 0
            for stop, t in calls:
                j = next((n for n in range(i, len(line["stops"])) if line["stops"][n]["id"] == stop), None)
                if j is not None:
                    timeline.append([t - now, line["stops"][j]["along"]])
                    i = j + 1
                elif stop in (calls[0][0], calls[-1][0]):
                    break
            else:
                track, sign = ride_track(line["shape"], timeline), line["headsign"]
                break
        if not track:
            track = [[t - now, *self.stops[s][1]] for s, t in calls if s in self.stops]
        return {"kind": "ride", "seconds": calls[-1][1] - calls[0][1], "route": self.names[route],
                "route_id": route, "on": self.stops[calls[0][0]][0], "to": self.stops[calls[-1][0]][0],
                "live": car["live"], "vehicle": car["vehicle"],
                "bus": is_bus(car["vehicle"], sign), "track": track}

    def _option(self, plan, walks, cars, pace, now):
        """Time a plan properly, using real walking distances."""
        legs, t = [], now
        for (route, on, off), walk in zip(plan, walks):
            seconds = round(walk["metres"] / pace)
            if seconds or not legs:
                legs.append({"kind": "walk", "seconds": seconds, "to": self.stops[on][0],
                             "track": walk_track(walk["path"], t - now, seconds)})
            t += seconds
            caught = self._catch(cars, route, on, off, t + (SWITCH_SECONDS if t > now + seconds else 0))
            if not caught:
                return None
            car, calls = caught
            place = self.stops[on][1]
            legs.append({"kind": "wait", "seconds": calls[0][1] - t, "route": self.names[route],
                         "track": [[t - now, *place], [calls[0][1] - now, *place]]})
            legs.append(self._ride(route, car, calls, now))
            t = calls[-1][1]
        seconds = round(walks[-1]["metres"] / pace)
        legs.append({"kind": "walk", "seconds": seconds, "to": None,
                     "track": walk_track(walks[-1]["path"], t - now, seconds)})
        return {"total": t + seconds - now, "legs": legs}

    @staticmethod
    def _worthwhile(options):
        """Drop needless changes: a third ride has to actually save time."""
        kept = []
        for o in options:  # fewest rides first
            rides = sum(leg["kind"] == "ride" for leg in o["legs"])
            best = min((k["total"] for k in kept), default=None)
            if best is None or o["total"] < best or (rides == 2 and o["total"] <= best + SHOW_WITHIN):
                kept.append(o)
        return kept

    def run(self, start, finish, kmh, now=None):
        now = int(now or time.time())
        if not (in_toronto(start) and in_toronto(finish)):
            raise ValueError("Both ends have to be in Toronto.")
        if not 1 <= kmh <= 25:
            raise ValueError("Walking speed must be between 1 and 25 km/h.")
        if metres(start, finish) < 50:
            raise ValueError("You're already there.")
        pace = kmh / 3.6
        cars, feed_ok = self.race.network(now)
        plans = next((p for p in (self._plans(cars, start, finish, pace, now, reach)
                                  for reach in ACCESS) if p), [])

        # One request covers every walk. The legs where you'd be riding are ignored.
        points = [start, finish]
        for plan in plans:
            points.append(start)
            for _, on, off in plan:
                points += [self.stops[on][1], self.stops[off][1]]
            points.append(finish)
        walked, real = self.places.walk(points)

        options, n = [], 2
        for plan in plans:
            size = len(plan) * 2 + 1
            option = self._option(plan, walked[n:n + size:2], cars, pace, now)
            n += size + 1
            if option:
                options.append(option)
        if options:
            options = self._worthwhile(options)
            options.sort(key=lambda o: (o["total"], len(o["legs"])))
        walk = round(walked[0]["metres"] / pace)
        return {"walk": walk, "distance": round(walked[0]["metres"]), "real_streets": real,
                "human": walk_track(walked[0]["path"], 0, walk),
                "options": options, "feed_ok": feed_ok}

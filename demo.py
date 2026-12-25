"""Two made-up streetcar lines that cross, so the app can be tried and tested offline."""
import io
import time
import zipfile
from datetime import datetime

from google.transit import gtfs_realtime_pb2 as rt

from finder import Finder
from places import straight
from race import TORONTO

NAMES = ["Maple Loop", "Raccoon St", "Butter Tart Ave", "Construction Rd", "More Construction Rd",
         "Condo Crescent", "Peameal Lane", "Lakeview Ave", "Snowbank St", "Harbour Loop"]
CROSS = ["Main Junction", "Pothole St", "Toque Ave", "Double Double Dr", "Moose Rd", "Northern Loop"]
HEADWAY, HOP, DWELL_LATE = 12 * 60, 110, 25  # HOP: seconds between stops


def points():
    return [(43.6440 + i * 0.00085, -79.4200 + i * 0.0048) for i in range(len(NAMES))]


def cross_points():
    """The second line heads north from the fifth stop of the first."""
    lat, lon = points()[4]
    return [(lat + 0.0004 + i * 0.0036, lon - i * 0.0012) for i in range(len(CROSS))]


def lines():
    """(route, direction letter, headsign, [(stop id, name, point), ...]) both ways."""
    for route, title, a, b, names, pts in (
            ("599", "Demo", "E", "W", NAMES, points()),
            ("598", "Crossing", "N", "S", CROSS, cross_points())):
        there = list(zip(names, pts))
        for letter, stops in ((a, there), (b, there[::-1])):
            ids = [f"{letter}{names.index(n)}" for n, _ in stops]
            yield (route, letter, f"{route} {title} towards {stops[-1][0]}",
                   [(i, n, p) for i, (n, p) in zip(ids, stops)])


def gtfs_zip():
    files = {
        "routes.txt": ["route_id,route_short_name,route_long_name,route_type",
                       "599,599,DEMO LINE,0", "598,598,CROSSING LINE,0"],
        "trips.txt": ["route_id,service_id,trip_id,trip_headsign,shape_id"],
        "stops.txt": ["stop_id,stop_code,stop_name,stop_lat,stop_lon"],
        "stop_times.txt": ["trip_id,arrival_time,departure_time,stop_id,stop_sequence"],
        "shapes.txt": ["shape_id,shape_pt_lat,shape_pt_lon,shape_pt_sequence"],
        "calendar.txt": ["service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,"
                         "start_date,end_date", "all,1,1,1,1,1,1,1,20200101,20991231"],
    }
    for route, d, sign, stops in lines():
        for n, (stop, name, (lat, lon)) in enumerate(stops):
            files["stops.txt"].append(f"{stop},{stop},{name},{lat},{lon}")
            files["shapes.txt"].append(f"{d},{lat},{lon},{n}")
        for start in range(0, 86400, HEADWAY):
            trip = f"{d}-{start}"
            files["trips.txt"].append(f"{route},all,{trip},{sign},{d}")
            for n, (stop, _, _) in enumerate(stops):
                t = start + n * HOP
                clock = f"{t // 3600:02}:{t % 3600 // 60:02}:{t % 60:02}"
                files["stop_times.txt"].append(f"{trip},{clock},{clock},{stop},{n}")
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, rows in files.items():
            z.writestr(name, "\n".join(rows))
    return out.getvalue()


class DemoPlaces:
    """Finds the made-up stops by name, and walks in straight lines."""

    def __init__(self):
        self.finder = Finder([[n, "demo stop", "", la + 0.001, lo, 0, ""] for n, (la, lo) in
                              (*zip(NAMES, points()), *zip(CROSS[1:], cross_points()[1:]))])

    def search(self, text, near=None, typing=False):
        return self.finder.search(text, near or points()[0])

    def walk(self, pts):
        return straight(pts), False


def fetch(name, now=None):
    """Stands in for live.download: cars run a bit slower than scheduled."""
    now = int(now or time.time())
    noon = datetime.fromtimestamp(now, TORONTO).replace(hour=12, minute=0, second=0, microsecond=0)
    zero = int(noon.timestamp()) - 12 * 3600
    feed = rt.FeedMessage()
    feed.header.gtfs_realtime_version = "2.0"
    feed.header.timestamp = now
    for route, d, _, stops in lines():
        last = len(stops) - 1
        for start in range(0, 86400, HEADWAY):
            late = 60 + start // HEADWAY % 4 * 70
            times = [zero + start + late + n * (HOP + DWELL_LATE) for n in range(last + 1)]
            if times[-1] < now or times[0] > now + 3600:
                continue
            e = feed.entity.add(id=f"{d}{start}")
            vehicle = f"D{d}{start // HEADWAY:03}"
            if name == "trips":
                e.trip_update.trip.trip_id = f"{d}-{start}"
                e.trip_update.trip.route_id = route
                e.trip_update.vehicle.id = vehicle
                for (stop, _, _), t in zip(stops, times):
                    if t >= now:
                        s = e.trip_update.stop_time_update.add()
                        s.stop_id = stop
                        s.arrival.time = t
            else:
                f = max(0, min(last, (now - times[0]) / (HOP + DWELL_LATE)))
                n = min(int(f), last - 1)
                a, b = stops[n][2], stops[n + 1][2]
                e.vehicle.trip.route_id = route
                e.vehicle.vehicle.id = vehicle
                e.vehicle.position.latitude = a[0] + (b[0] - a[0]) * (f - n)
                e.vehicle.position.longitude = a[1] + (b[1] - a[1]) * (f - n)
    return feed.SerializeToString()

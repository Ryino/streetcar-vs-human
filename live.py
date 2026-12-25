"""Read the TTC's live GTFS-Realtime feeds. No API key needed."""
import threading
import time

import requests
from google.transit import gtfs_realtime_pb2 as rt

BASE = "https://bustime.ttc.ca/gtfsrt/"
CACHE_SECONDS = 20   # be polite: at most one request per feed every 20 seconds
STALE_SECONDS = 300  # ignore a feed that stopped updating


def download(name):
    reply = requests.get(BASE + name, timeout=10)
    reply.raise_for_status()
    return reply.content


class LiveFeed:
    def __init__(self, fetch=download):
        self.fetch = fetch
        self.cache = {}
        self.lock = threading.Lock()

    def _get(self, name):
        """The parsed feed, or None when it is down or out of date."""
        with self.lock:
            fetched, feed = self.cache.get(name, (0, None))
            if time.time() - fetched >= CACHE_SECONDS:
                try:
                    feed = rt.FeedMessage()
                    feed.ParseFromString(self.fetch(name))
                except Exception as err:  # network trouble or a broken message
                    print(f"Live feed '{name}' unavailable: {err}")
                    feed = None
                self.cache[name] = (time.time(), feed)
        if feed and feed.header.timestamp and time.time() - feed.header.timestamp > STALE_SECONDS:
            return None
        return feed

    def vehicles(self, route_ids):
        feed = self._get("vehicles")
        if feed is None:
            return None
        return [
            {"id": e.vehicle.vehicle.id or e.id,
             "lat": e.vehicle.position.latitude, "lon": e.vehicle.position.longitude}
            for e in feed.entity
            if e.HasField("vehicle") and e.vehicle.trip.route_id in route_ids
        ]

    def trips(self, route_ids):
        """Predictions per trip: {stop_id: ("time" | "delay" | "skip", value)}."""
        feed = self._get("trips")
        if feed is None:
            return None
        out = []
        for e in feed.entity:
            if not e.HasField("trip_update"):
                continue
            u = e.trip_update
            if u.trip.route_id not in route_ids:
                continue
            if u.trip.schedule_relationship == rt.TripDescriptor.CANCELED:
                continue
            stops = {}
            for s in u.stop_time_update:
                if s.schedule_relationship == rt.TripUpdate.StopTimeUpdate.SKIPPED:
                    stops[s.stop_id] = ("skip", None)
                    continue
                for event in (s.departure, s.arrival):
                    if event.time:
                        stops[s.stop_id] = ("time", event.time)
                        break
                    if event.HasField("delay"):
                        stops[s.stop_id] = ("delay", event.delay)
                        break
            out.append({"trip_id": u.trip.trip_id, "route": u.trip.route_id, "vehicle": u.vehicle.id, "stops": stops})
        return out

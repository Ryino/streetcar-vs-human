"""Place search on this computer, plus addresses and walking routes from free servers.

The servers are shared and public, so requests are spaced out and searches are cached.
"""
import json
import threading
import time
from functools import lru_cache
from pathlib import Path

import requests

from finder import Finder, download_places
from schedule import metres

SEARCH_URL = "https://nominatim.openstreetmap.org/search"
WALK_URL = "https://routing.openstreetmap.de/routed-foot/route/v1/foot/"
GAPS = {SEARCH_URL: 1, WALK_URL: 1}  # seconds between requests
HEADERS = {"User-Agent": "streetcar-vs-human/1.0 (hobby project, runs locally)"}
WEST, SOUTH, EAST, NORTH = -79.64, 43.58, -79.11, 43.86  # Toronto
DETOUR = 1.3  # streets are longer than a straight line by about this much


def in_toronto(point):
    return SOUTH <= point[0] <= NORTH and WEST <= point[1] <= EAST


def straight(points):
    """Walking legs as straight lines, for when the routing server is down."""
    return [{"metres": metres(a, b) * DETOUR, "path": [list(a), list(b)]}
            for a, b in zip(points, points[1:])]


class Places:
    def __init__(self):
        self.locks = {url: threading.Lock() for url in GAPS}
        self.last = dict.fromkeys(GAPS, 0)
        self.finder = None
        self.address = lru_cache(maxsize=200)(self._address)

    def _get(self, server, params, path=""):
        with self.locks[server]:
            time.sleep(max(0, self.last[server] + GAPS[server] - time.time()))
            try:
                reply = requests.get(server + path, params=params, headers=HEADERS, timeout=10)
            finally:
                self.last[server] = time.time()
        reply.raise_for_status()
        return reply.json()

    def load(self, path, stops):
        """Read the place list, or fetch it first. Meant for a background thread."""
        path = Path(path)
        if path.exists():
            rows = json.loads(path.read_text(encoding="utf-8"))
        else:
            print("Fetching the list of Toronto places in the background. This happens once "
                  "and takes a few minutes. Address search works meanwhile.", flush=True)
            rows = download_places(path)
        if rows:
            self.finder = Finder(rows + stops)
            print(f"Place search ready: {len(rows)} places.", flush=True)
        else:
            print("Couldn't fetch the place list. It will try again next time you start.")

    def search(self, text, near=None, typing=False):
        """Best matches first. Only pressing Enter may use the address server."""
        local = self.finder.search(text, near or (43.65, -79.39)) if self.finder else []
        if typing or (local and not text[:1].isdigit()):
            return local
        try:
            return self.address(text) or local
        except requests.RequestException:
            if local:
                return local
            raise

    def _address(self, text):
        found = self._get(SEARCH_URL, {
            "q": text, "format": "jsonv2", "limit": 5, "countrycodes": "ca",
            "viewbox": f"{WEST},{NORTH},{EAST},{SOUTH}", "bounded": 1})
        out = []
        for f in found:
            parts = [p.strip() for p in f["display_name"].split(",")]
            # "299, Queen Street West" reads better as "299 Queen Street West"
            if len(parts) > 1 and parts[0][:1].isdigit():
                parts[:2] = [" ".join(parts[:2])]
            out.append({"name": parts[0], "detail": ", ".join(parts[1:4]),
                        "lat": float(f["lat"]), "lon": float(f["lon"]), "sure": True})
        return out

    def walk(self, points):
        """Walking legs through the points, and whether they are real street routes."""
        where = ";".join(f"{lon:.6f},{lat:.6f}" for lat, lon in points)
        try:
            body = self._get(WALK_URL, {
                "overview": "false", "steps": "true", "geometries": "geojson"}, where)
            legs = []
            for i, leg in enumerate(body["routes"][0]["legs"]):
                path = [[la, lo] for step in leg["steps"]
                        for lo, la in step["geometry"]["coordinates"]]
                if len(path) < 2:
                    path = [list(points[i]), list(points[i + 1])]
                legs.append({"metres": leg["distance"], "path": path})
            return legs, True
        except (requests.RequestException, KeyError, IndexError, ValueError) as err:
            print(f"Walking routes unavailable, using straight lines: {err}")
            return straight(points), False

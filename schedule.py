"""Download the TTC surface schedule (GTFS) and keep the streetcar part in SQLite."""
import csv
import io
import json
import math
import os
import re
import sqlite3
import time
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

import requests

# "Surface Routes and Schedules for BusTime" on open.toronto.ca: the schedule
# published to go with the live feed, so trip and stop ids should line up.
GTFS_URL = (
    "https://ckan0.cf.opendata.inter.prod-toronto.ca/dataset/"
    "bd4809dd-e289-4de8-bbde-c5c00dafbf4f/resource/"
    "28514055-d011-4ed7-8bb0-97961dfe2b66/download/surfacegtfs.zip"
)
MAX_AGE_DAYS = 7

SCHEMA = """
CREATE TABLE stops(id TEXT PRIMARY KEY, code TEXT, name TEXT, lat REAL, lon REAL);
CREATE TABLE routes(id TEXT PRIMARY KEY, short TEXT, name TEXT);
CREATE TABLE trips(id TEXT PRIMARY KEY, route_id TEXT, service_id TEXT);
CREATE TABLE stop_times(trip_id TEXT, seq INTEGER, stop_id TEXT, secs INTEGER);
CREATE TABLE calendar(service_id TEXT, days TEXT, start TEXT, end TEXT);
CREATE TABLE calendar_dates(service_id TEXT, date TEXT, type INTEGER);
CREATE TABLE directions(id INTEGER PRIMARY KEY, route_id TEXT, headsign TEXT,
                        stops TEXT, shape TEXT);
"""


def metres(a, b):
    """Distance between two (lat, lon) points. Fine at city scale."""
    x = math.radians(b[1] - a[1]) * math.cos(math.radians((a[0] + b[0]) / 2))
    y = math.radians(b[0] - a[0])
    return math.hypot(x, y) * 6371000


def place_stops(shape, stops):
    """How far along the track each stop sits, in metres, never going backwards."""
    cum = [0.0]
    for a, b in zip(shape, shape[1:]):
        cum.append(cum[-1] + metres(a, b))
    k = math.cos(math.radians(shape[0][0]))
    out, prev = [], 0.0
    for lat, lon in stops:
        hits = []
        for i, (a, b) in enumerate(zip(shape, shape[1:])):
            if cum[i + 1] < prev:
                continue
            dx, dy = (b[1] - a[1]) * k, b[0] - a[0]
            px, py = (lon - a[1]) * k, lat - a[0]
            length = dx * dx + dy * dy
            t = max(0, min(1, (px * dx + py * dy) / length)) if length else 0
            near = (a[0] + t * dy, a[1] + t * (b[1] - a[1]))
            along = max(prev, cum[i] + t * (cum[i + 1] - cum[i]))
            hits.append((metres(near, (lat, lon)), along))
        if hits:
            # Take the first pass near the stop, not a later one on a loop.
            limit = min(h[0] for h in hits) + 25
            i = next(n for n, h in enumerate(hits) if h[0] <= limit)
            while i + 1 < len(hits) and hits[i + 1][0] < hits[i][0]:
                i += 1
            prev = hits[i][1]
        out.append(round(prev, 1))
    return out


def to_seconds(text):
    h, m, s = text.strip().split(":")
    return int(h) * 3600 + int(m) * 60 + int(s)


def build_db(zip_bytes, db_path):
    """Read a GTFS zip and write the streetcar-only database."""
    archive = zipfile.ZipFile(io.BytesIO(zip_bytes))
    names = set(archive.namelist())

    def rows(name):
        if name not in names:
            return
        with archive.open(name) as raw:
            yield from csv.DictReader(io.TextIOWrapper(raw, "utf-8-sig", newline=""))

    # GTFS type 0 is tram/streetcar. The TTC numbers its streetcars 5xx and 3xx.
    routes = {
        r["route_id"]: r for r in rows("routes.txt")
        if r["route_type"] in ("0", "900") and re.match(r"[35]\d\d", r["route_short_name"])
    }
    if not routes:
        raise RuntimeError("No streetcar routes found in the schedule file.")
    trips = {t["trip_id"]: t for t in rows("trips.txt") if t["route_id"] in routes}

    times = defaultdict(list)
    for s in rows("stop_times.txt"):
        if s["trip_id"] in trips:
            when = s.get("departure_time") or s.get("arrival_time")
            if when:
                times[s["trip_id"]].append(
                    (int(s["stop_sequence"]), s["stop_id"], to_seconds(when)))
    for seq in times.values():
        seq.sort()

    used = {stop for seq in times.values() for _, stop, _ in seq}
    stops = {s["stop_id"]: s for s in rows("stops.txt") if s["stop_id"] in used}
    point = {k: (float(s["stop_lat"]), float(s["stop_lon"])) for k, s in stops.items()}

    wanted = {t.get("shape_id") for t in trips.values()}
    shapes = defaultdict(list)
    for p in rows("shapes.txt"):
        if p["shape_id"] in wanted:
            shapes[p["shape_id"]].append(
                (int(p["shape_pt_sequence"]), float(p["shape_pt_lat"]), float(p["shape_pt_lon"])))

    # The most common stop pattern for each destination sign.
    patterns = defaultdict(Counter)
    for tid, seq in times.items():
        t = trips[tid]
        key = (t["route_id"], t.get("trip_headsign", ""))
        patterns[key][(tuple(s for _, s, _ in seq), t.get("shape_id"))] += 1
    best = [(route, sign, *c.most_common(1)[0][0]) for (route, sign), c in patterns.items()]
    best.sort(key=lambda p: -len(p[2]))
    kept = []
    for p in best:  # skip short turns already covered by a longer pattern
        if not any(p[0] == k[0] and set(p[2]) <= set(k[2]) for k in kept):
            kept.append(p)

    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = db_path.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    db = sqlite3.connect(tmp)
    db.executescript(SCHEMA)
    db.executemany("INSERT INTO stops VALUES(?,?,?,?,?)", (
        (k, s.get("stop_code", ""), s["stop_name"], *point[k]) for k, s in stops.items()))
    db.executemany("INSERT INTO routes VALUES(?,?,?)", (
        (k, r["route_short_name"], r.get("route_long_name", "")) for k, r in routes.items()))
    db.executemany("INSERT INTO trips VALUES(?,?,?)", (
        (k, t["route_id"], t["service_id"]) for k, t in trips.items()))
    db.executemany("INSERT INTO stop_times VALUES(?,?,?,?)", (
        (tid, *row) for tid, seq in times.items() for row in seq))
    week = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    db.executemany("INSERT INTO calendar VALUES(?,?,?,?)", (
        (c["service_id"], "".join(c[d] for d in week), c["start_date"], c["end_date"])
        for c in rows("calendar.txt")))
    db.executemany("INSERT INTO calendar_dates VALUES(?,?,?)", (
        (c["service_id"], c["date"], int(c["exception_type"])) for c in rows("calendar_dates.txt")))
    for route, sign, pattern, shape_id in kept:
        line = [(la, lo) for _, la, lo in sorted(shapes.get(shape_id, []))]
        if len(line) < 2:
            line = [point[s] for s in pattern]
        along = place_stops(line, [point[s] for s in pattern])
        db.execute("INSERT INTO directions(route_id,headsign,stops,shape) VALUES(?,?,?,?)",
                   (route, sign, json.dumps(list(zip(pattern, along))), json.dumps(line)))
    db.execute("CREATE INDEX st_trip ON stop_times(trip_id, seq)")
    db.execute("CREATE INDEX st_stop ON stop_times(stop_id, secs)")
    db.commit()
    db.close()
    os.replace(tmp, db_path)


def ensure_db(db_path, refresh=False):
    """Build the database on first run, and again when it is a week old."""
    db_path = Path(db_path)
    if db_path.exists() and not refresh:
        if time.time() - db_path.stat().st_mtime < MAX_AGE_DAYS * 86400:
            return
    print("Downloading the TTC schedule (this takes a minute)...", flush=True)
    try:
        reply = requests.get(GTFS_URL, timeout=180)
        reply.raise_for_status()
        print("Picking out the streetcars...", flush=True)
        build_db(reply.content, db_path)
    except requests.RequestException as err:
        if not db_path.exists():
            raise SystemExit(f"Could not download the TTC schedule: {err}")
        print(f"Could not refresh the schedule, using the old copy: {err}")

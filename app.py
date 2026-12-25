"""Streetcar vs. Human. Run:  python app.py   (or  python app.py --demo)"""
import argparse
import os
import threading
import webbrowser
from pathlib import Path

import requests
from flask import Flask, jsonify, render_template, request

import demo
from live import LiveFeed
from places import Places
from race import Race
from schedule import build_db, ensure_db
from trip import Trips

DATA = Path(os.environ.get("STREETCAR_HOME") or Path(__file__).parent) / "data"


def create_app(race, trips, is_demo=False):
    app = Flask(__name__)

    @app.get("/")
    def home():
        return render_template("index.html", demo=is_demo)

    @app.get("/api/routes")
    def routes():
        return jsonify(race.routes())

    @app.get("/api/directions")
    def directions():
        return jsonify(race.directions(request.args.get("route", "")))

    @app.get("/api/vehicles")
    def vehicles():
        wanted = set().union(*(race.route_ids(r) for r in request.args.getlist("route")))
        found = race.live.vehicles(wanted)
        return jsonify({"ok": found is not None, "vehicles": found or []})

    @app.get("/api/race")
    def run():
        try:
            q = request.args
            return jsonify(race.run(int(q["direction"]), int(q["from"]), int(q["to"]),
                                    float(q.get("speed", 5))))
        except (KeyError, ValueError) as err:
            return jsonify({"error": str(err)}), 400

    @app.get("/api/search")
    def search():
        text = " ".join(request.args.get("q", "").split())[:200]
        near = request.args.get("lat", type=float), request.args.get("lon", type=float)
        try:
            return jsonify(trips.places.search(
                text, None if None in near else near, "typing" in request.args) if text else [])
        except requests.RequestException:
            return jsonify({"error": "Address search isn't responding. Click the map instead."}), 502

    @app.post("/api/trip")
    def trip():
        try:
            q = request.get_json()
            ends = [(float(q[k]["lat"]), float(q[k]["lon"])) for k in ("from", "to")]
            return jsonify(trips.run(*ends, float(q.get("speed", 5))))
        except (KeyError, TypeError, ValueError) as err:
            return jsonify({"error": str(err)}), 400

    return app


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description="Can you beat a Toronto streetcar on foot?")
    cli.add_argument("--demo", action="store_true", help="use a made-up line, no TTC data")
    cli.add_argument("--refresh", action="store_true", help="download the schedule again")
    cli.add_argument("--port", type=int, default=5001)
    cli.add_argument("--no-browser", action="store_true")
    args = cli.parse_args()

    if args.demo:
        path = DATA / "demo.sqlite"
        build_db(demo.gtfs_zip(), path)
        race = Race(path, LiveFeed(demo.fetch))
    else:
        path = DATA / "ttc.sqlite"
        ensure_db(path, args.refresh)
        race = Race(path, LiveFeed())
    places = demo.DemoPlaces() if args.demo else Places()
    trips = Trips(race, places)
    if not args.demo:
        threading.Thread(target=places.load, daemon=True,
                         args=(Path(__file__).parent / "places.json", race.stop_places())).start()
    url = f"http://127.0.0.1:{args.port}"
    print(f"Ready: {url}   (Ctrl+C to stop)")
    if not args.no_browser:
        threading.Timer(1, webbrowser.open, [url]).start()
    create_app(race, trips, args.demo).run(port=args.port)

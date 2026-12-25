# StreetCar vs Human

Going somewhere in Toronto? Find out whether the streetcar would get you there before your own two feet.

![A race from Exhibition Place to St. Lawrence: the 503 replacement bus beats a brisk walk by 17 minutes](docs/race.gif)

- **My trip:** set where you are and where you're going. It races walking the whole way against walking to the stop, waiting, riding, and walking to the door.
- **Pick stops:** choose a route and two stops. It also shows how far down the line walking still wins.

## Run it

You need Python 3.10 or newer. No API key, no account.

**On Windows**, double-click `run.bat` (or `run-demo.bat` for two made-up lines). It sets itself up the first time, keeping its packages and data in `%LOCALAPPDATA%\streetcar-vs-human`.

**Anywhere**, from a terminal:

```
python -m venv .venv
.venv\Scripts\activate          # Windows
source .venv/bin/activate       # Mac or Linux
pip install -r requirements.txt
python app.py
```

It opens http://127.0.0.1:5001. The first run downloads the TTC schedule; it is refreshed weekly after that. If `places.json` is missing, the app also builds that list of about 40,000 Toronto places, once. Keep the file in the repo so that nobody else has to.

| Command | What it does |
|---|---|
| `python app.py --demo` | Uses two made-up lines, no TTC data |
| `python app.py --refresh` | Downloads the schedule again |
| `python -m pytest` | Runs the tests (`pip install pytest` first) |

## How it decides

1. **Wait:** the live TTC arrival prediction at your stop.
2. **Ride:** the live prediction at your finish. Where the feed has none, the scheduled ride time is added to the last live time.
3. **Walk:** a street route for trips, or the distance along the tracks between stops, divided by your pace.

For trips it searches the whole streetcar network for the fastest way with one, two or three rides, walking up to 250 m between stops to switch. You can compare and race each option.

If there is no live prediction for the trip, it uses the schedule and says so.

## Limits

- Streetcars only: no subways or regular buses.
- A transfer assumes both cars keep to their predictions. It warns you when there are under 2 minutes to spare.
- Walking times ignore red lights.
- Predictions are the TTC's, so a streetcar can still let you down.
- Replacement buses race too when the TTC lists them on a streetcar route. They are spotted by vehicle number.

## Files

- `schedule.py`: downloads the schedule and keeps the streetcars in SQLite
- `live.py`: reads the live feeds, at most once every 20 seconds each
- `race.py`: stop-to-stop races, and finding the next car
- `trip.py`: door-to-door races
- `finder.py`: typo-tolerant search over `places.json`
- `places.py`: address search and walking routes
- `app.py`: the web server; the page is in `templates/` and `static/`
- `demo.py`: the made-up lines

## Privacy

The app runs on your computer and doesn't save your location. Place names are searched on your computer. Street addresses, and names it can't find, go to Nominatim when you press Enter, and the ends of your trip go to the FOSSGIS walking route server. Map tiles come from OpenStreetMap.

## License

The code is under the [MIT License](LICENSE). `places.json` is OpenStreetMap data under the [Open Database License](https://opendatacommons.org/licenses/odbl/), and Leaflet in `static/vendor/` has its own license there.

## Data

Contains information licensed under the Open Government Licence – Toronto. Map data, search and walking routes © OpenStreetMap contributors, under the Open Database License, via Overpass, Nominatim and the FOSSGIS OSRM server. Maps drawn with Leaflet. Not affiliated with the TTC.

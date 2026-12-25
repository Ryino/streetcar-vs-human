"""Typo-tolerant search over a local list of Toronto places."""
import json
import os
import re
import unicodedata
from collections import defaultdict
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path

import requests

from schedule import metres

# Asked once per copy of the project, not per search. places.json can be
# committed so that people who clone the repo never need these servers.
SERVERS = ["https://overpass.private.coffee/api/interpreter",
           "https://overpass-api.de/api/interpreter"]
HEADERS = {"User-Agent": "streetcar-vs-human/1.0 (hobby project, one-time place list)"}
QUERY = """[out:json][timeout:180];area(3600324211)->.t;(
nwr["name"]["amenity"]["amenity"!~"^(parking|parking_space|parking_entrance|bench|waste_basket|bicycle_parking|bicycle_rental|atm|vending_machine|post_box|telephone|charging_station|recycling|toilets|drinking_water|loading_dock|clock|fountain|taxi)$"](area.t);
nwr["name"]["shop"]["shop"!~"^(vacant|ticket)$"](area.t);
nwr["name"]["tourism"]["tourism"!~"^(artwork|information|picnic_site|viewpoint)$"](area.t);
nwr["name"]["leisure"]["leisure"!~"^(pitch|picnic_table)$"](area.t);
nwr["name"]["office"](area.t);
nwr["name"]["railway"="station"](area.t);
nwr["name"]["historic"]["historic"!~"^(memorial|plaque|tomb|monument)$"](area.t);
nwr["name"]["place"~"^(neighbourhood|suburb|quarter|square|island)$"](area.t);
nwr["name"]["building"]["building"!="service"](area.t);
);out tags center;"""
KINDS = ["railway", "amenity", "shop", "tourism", "leisure", "office", "historic", "place", "building"]
LANDMARKS = {"station", "mall", "attraction", "museum", "stadium", "cinema", "theatre", "university",
             "hospital", "park", "neighbourhood", "aquarium", "zoo", "gallery", "marketplace", "train_station"}
SAME = {"center": "centre", "centers": "centres", "theater": "theatre", "st": "street", "saint": "street",
        "ave": "avenue", "av": "avenue", "rd": "road", "blvd": "boulevard", "dr": "drive", "uni": "university",
        "w": "west", "e": "east", "n": "north", "s": "south"}
SKIP = {"the", "and", "of", "at", "in"}


def download_places(path):
    """Fetch every named place in Toronto. Slow (a minute or two), but only once."""
    for server in SERVERS:
        try:
            reply = requests.post(server, data={"data": QUERY}, headers=HEADERS, timeout=300)
            reply.raise_for_status()
            found = reply.json()["elements"]
            if len(found) < 1000:
                raise ValueError("incomplete answer")
        except (requests.RequestException, ValueError, KeyError) as err:
            print(f"Place list: {server} didn't work ({err})")
            continue
        rows = []
        for e in found:
            t, spot = e["tags"], e.get("center", e)
            kind = next((t[k] if t[k] != "yes" else "" for k in KINDS if k in t), "")
            street = " ".join(t[k] for k in ("addr:housenumber", "addr:street") if k in t)
            other = " ".join(t[k] for k in ("alt_name", "old_name", "short_name") if k in t)
            rows.append([t["name"], kind, street, round(spot["lat"], 5), round(spot["lon"], 5),
                         int("wikidata" in t), other])
        rows.sort(key=lambda r: (r[0], r[3], r[4]))
        path, tmp = Path(path), Path(f"{path}.tmp")
        tmp.write_text("[\n" + ",\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n]\n",
                       encoding="utf-8")
        os.replace(tmp, path)
        return rows
    return []


@lru_cache(maxsize=100_000)
def tokens(text):
    text = unicodedata.normalize("NFKD", text.lower())
    text = re.sub(r"['’`]|[\u0300-\u036f]", "", text)
    words = [SAME.get(w, w) for w in re.findall(r"[a-z0-9]+", text)]
    return tuple(w for w in words if w not in SKIP) or tuple(words)


def pairs(word):
    word = f"^{word}"
    return {word[i:i + 2] for i in range(len(word) - 1)}


class Finder:
    def __init__(self, rows):
        self.rows = rows
        self.index = defaultdict(dict)   # word -> {row number: weight}
        self.by_pair = defaultdict(set)  # letter pair -> words
        for i, (name, kind, street, _, _, _, other) in enumerate(rows):
            for text, weight in ((kind, 0.6), (street, 0.6), (other, 0.85), (name, 1.0)):
                for w in tokens(text):
                    self.index[w][i] = weight
        for w in self.index:
            for p in pairs(w):
                self.by_pair[p].add(w)
        self.areas = [r for r in rows if r[1] in ("neighbourhood", "suburb")]
        self.like = lru_cache(maxsize=5000)(self._like)

    def _like(self, word):
        """Known words close to this one: {word: how close, 0 to 1}."""
        shared = defaultdict(int)
        mine = pairs(word)
        for p in mine:
            for w in self.by_pair.get(p, ()):
                shared[w] += 1
        out = {}
        for w, n in shared.items():
            if w == word:
                out[w] = 1.0
            elif w.startswith(word):
                out[w] = 0.9
            elif len(word) >= 4 and n >= 0.35 * len(mine) and not word.isdigit():
                # Also compare with the start of longer words, for typos mid-typing.
                close = max(SequenceMatcher(None, word, w).ratio(),
                            SequenceMatcher(None, word, w[:len(word)]).ratio() - 0.05)
                if close >= 0.74:
                    # Typos are rarer in the first two letters.
                    out[w] = close - (0.15 if w[:2] == word[:2] else 0.25)
        return out

    def search(self, text, near, limit=6):
        words = [w for w in tokens(text) if w != "toronto"] or list(tokens(text))
        if not words:
            return []
        corner = re.search(r"\w (and|at) \w|[&/]", text.lower())  # "queen and spadina"
        per_word = []
        for word in words:
            best = {}
            for w, close in self.like(word).items():
                for i, weight in self.index[w].items():
                    best[i] = max(best.get(i, 0), close * weight)
            per_word.append(best)
        need = len(words) - (len(words) >= 3)  # forgive one odd word in a longer search
        hits, total = defaultdict(int), defaultdict(float)
        for best in per_word:
            for i, s in best.items():
                hits[i] += 1
                total[i] += s
        ranked = []
        for i, n in hits.items():
            if n < need:
                continue
            name, kind, _, lat, lon, known, _ = self.rows[i]
            match = total[i] / len(words)
            score = (match + 0.25 * min(1, n / len(tokens(name))) + 0.12 * known
                     + 0.1 * (kind in LANDMARKS) + (0.3 if corner else -0.1) * (kind == "streetcar stop")
                     - 0.03 * min(10, metres((lat, lon), near) / 1000))
            ranked.append((score, match, i))
        ranked.sort(key=lambda r: (-r[0], r[2]))
        out = []
        for _, match, i in ranked[:80]:
            name, kind, street, lat, lon, _, _ = self.rows[i]
            if any(tokens(o["name"]) == tokens(name) and metres((o["lat"], o["lon"]), (lat, lon)) < 250
                   for o in out):
                continue
            where = street
            if not where and self.areas and kind not in ("neighbourhood", "suburb", "streetcar stop"):
                where = "near " + min(self.areas, key=lambda a: metres((a[3], a[4]), (lat, lon)))[0]
            label = kind.replace("_", " ").capitalize()
            out.append({"name": name, "detail": ", ".join(v for v in (label, where) if v),
                        "lat": lat, "lon": lon, "sure": match >= 0.89})
            if len(out) == limit:
                break
        return out

import sys
from pathlib import Path

import pytest
import requests

sys.path.insert(0, str(Path(__file__).parents[1]))
from finder import Finder
from places import Places

# A few real entries from OpenStreetMap (ODbL).
ROWS = [
    ["Cineplex Cinemas Yonge-Dundas and VIP", "cinema", "10 Dundas Street East", 43.6567, -79.3805, 0, "AMC"],
    ["Cineplex Cinemas Queensway and VIP", "cinema", "1025 The Queensway", 43.6209, -79.5154, 1, ""],
    ["Cinelli Hair", "hairdresser", "2376 Bloor Street West", 43.65, -79.4822, 0, ""],
    ["Scotiabank Theatre Toronto", "cinema", "259 Richmond Street West", 43.6486, -79.3914, 1, "Paramount Theatre"],
    ["Scotiabank Arena", "stadium", "40 Bay Street", 43.6434, -79.3791, 1, "Air Canada Centre"],
    ["CF Toronto Eaton Centre", "mall", "220 Yonge Street", 43.6542, -79.3808, 1, ""],
    ["The Eaton Centre Child Care Centre", "childcare", "14 Trinity Square", 43.655, -79.3816, 0, ""],
    ["Eaton Centre Canada Post", "post_office", "220 Yonge Street", 43.6528, -79.3799, 0, ""],
    ["Rogers Centre", "stadium", "1 Blue Jays Way", 43.6416, -79.3892, 1, "SkyDome"],
    ["Rogers", "mobile_phone", "", 43.6512, -79.3815, 0, ""],
    ["Kibo Sushi House - Rogers Centre", "restaurant", "323 Bremner Boulevard", 43.6404, -79.391, 0, ""],
    ["CN Tower", "attraction", "290 Bremner Boulevard", 43.6426, -79.3871, 1, ""],
    ["CN Tower Edge Walk", "attraction", "301 Front Street West", 43.6425, -79.3871, 1, ""],
    ["Ripley's Aquarium of Canada", "aquarium", "288 Bremner Boulevard", 43.6425, -79.3862, 1, ""],
    ["Union Station", "train_station", "140 Bay Street", 43.6447, -79.3804, 1, ""],
    ["Toronto Union Station", "station", "", 43.6445, -79.3804, 1, ""],
    ["Union Station Bus Terminal", "bus_station", "", 43.6439, -79.3777, 0, ""],
    ["St. Lawrence Market South", "marketplace", "93-95 Front Street East", 43.6487, -79.3716, 1, ""],
    ["Trinity Bellwoods Farmers Market", "marketplace", "", 43.6494, -79.4175, 0, ""],
    ["Trinity Bellwoods Park", "park", "", 43.6476, -79.4139, 1, ""],
    ["Yorkdale Shopping Centre", "mall", "3401 Dufferin Street", 43.7256, -79.4522, 1, ""],
    ["High Park", "park", "1873 Bloor Street West", 43.6463, -79.4627, 1, ""],
    ["High Park Nail Bar", "beauty", "3114 Dundas Street West", 43.6657, -79.4737, 0, ""],
    ["Royal Ontario Museum", "museum", "100 Queen's Park", 43.6677, -79.3947, 1, ""],
    ["Queen St West at Spadina Ave", "streetcar stop", "", 43.6487, -79.3962, 0, ""],
    ["Spadina/Queen Self Storage", "storage_rental", "", 43.6492, -79.3976, 0, ""],
    ["Aegis Clinical", "clinic", "436 Dundas Street West", 43.6536, -79.3956, 0, ""],
    ["Queen St West at Bathurst St", "streetcar stop", "", 43.6471, -79.4040, 0, ""],
]
DOWNTOWN = (43.65, -79.39)
finder = Finder(ROWS)


@pytest.mark.parametrize("typed, expected", [
    ("cineplex", "Cineplex Cinemas Yonge-Dundas and VIP"),
    ("ciniplex", "Cineplex Cinemas Yonge-Dundas and VIP"),
    ("cinip", "Cineplex Cinemas Yonge-Dundas and VIP"),
    ("cineplex queensway", "Cineplex Cinemas Queensway and VIP"),
    ("eaton center", "CF Toronto Eaton Centre"),
    ("eton centre", "CF Toronto Eaton Centre"),
    ("rogers center", "Rogers Centre"),
    ("skydome", "Rogers Centre"),
    ("scotia bank arena", "Scotiabank Arena"),
    ("scotiabank theater", "Scotiabank Theatre Toronto"),
    ("cn tower", "CN Tower"),
    ("ripleys aquarum", "Ripley's Aquarium of Canada"),
    ("union station", "Union Station"),
    ("st lawrence market", "St. Lawrence Market South"),
    ("trinity bellwood park", "Trinity Bellwoods Park"),
    ("yorkdale mall", "Yorkdale Shopping Centre"),
    ("high park", "High Park"),
    ("royal ontario musuem", "Royal Ontario Museum"),
    ("queen and spadina", "Queen St West at Spadina Ave"),
    ("queen & bathurst", "Queen St West at Bathurst St"),
])
def test_finds(typed, expected):
    assert finder.search(typed, DOWNTOWN)[0]["name"] == expected


def test_nearest_branch_first():
    assert finder.search("cineplex", (43.62, -79.51))[0]["name"] == "Cineplex Cinemas Queensway and VIP"


def test_nonsense_finds_nothing_and_typos_are_not_sure():
    assert finder.search("xqzzvk", DOWNTOWN) == []
    assert not finder.search("ciniplex", DOWNTOWN)[0]["sure"]


def places(monkeypatch, answer):
    p, asked = Places(), []

    def get(*args):
        asked.append(args)
        if isinstance(answer, Exception):
            raise answer
        return answer
    monkeypatch.setattr(p, "_get", get)
    p.finder = finder
    return p, asked


ADDRESS = [{"display_name": "10, Dundas Street East, Toronto", "lat": "43.65", "lon": "-79.38"}]


def test_names_stay_on_this_computer(monkeypatch):
    p, asked = places(monkeypatch, ADDRESS)
    assert p.search("cineplex") and p.search("10 dundas", typing=True) and asked == []


def test_addresses_ask_the_server_on_enter(monkeypatch):
    p, asked = places(monkeypatch, ADDRESS)
    assert p.search("10 dundas st e")[0]["name"] == "10 Dundas Street East" and len(asked) == 1


def test_server_down(monkeypatch):
    p, _ = places(monkeypatch, requests.ConnectionError("x"))
    assert p.search("10 dundas st e")
    with pytest.raises(requests.RequestException):
        p.search("xqzzvk")

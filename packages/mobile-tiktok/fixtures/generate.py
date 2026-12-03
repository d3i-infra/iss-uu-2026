"""Build synthetic TikTok exports and the desktop extractor's output on them.

Run from packages/python with its poetry environment:
    poetry run python ../mobile-tiktok/fixtures/generate.py

Writes fixtures/generated/<name>.zip and <name>.expected.json. Only synthetic
data (ADR-0014). Every free-text cell carries an email and the username so
redaction parity is exercised; timestamps straddle both DST transitions.
"""
from __future__ import annotations

import io
import json
import sys
import zipfile
from collections import Counter
from pathlib import Path
from unittest.mock import MagicMock

import pandas as pd

# Desktop has no Pyodide `js` module; stand one in before importing `port`, the
# same way scripts/validate_port_config.py does for its own standalone run
# (packages/python/tests/conftest.py does this for pytest, but this script
# runs outside pytest). See ADR-0015.
sys.modules.setdefault("js", MagicMock())

from port.helpers import extraction_helpers as eh
from port.platforms import tiktok

OUT = Path(__file__).resolve().parent / "generated"
USERNAME = "synth_user_42"
TEXT_COLUMNS = ["Title"]

# UTC instants around the 2026 DST changes plus ordinary ones, deliberately
# not in chronological order so export-order handling is visible.
DATES = [
    "2026-03-29 00:59:59", "2026-03-29 01:00:00", "2026-10-25 00:59:59",
    "2026-10-25 01:00:00", "2025-12-31 23:30:00", "2024-06-15 12:00:00",
]

def dates_txt():
    return [d + " UTC" for d in DATES]

def json_export() -> dict:
    return {
        "Profile And Settings": {
            "Profile Info": {"ProfileMap": {"userName": USERNAME, "displayName": "Synth"}},
            "Settings": {"SettingsMap": {
                "Content Preferences": {
                    "Keyword filters for videos in For You feed": ["cats", "dogs"],
                    "Keyword filters for videos in Following feed": [],
                },
                "Interests": ["Sports", "Music"],
                "ScreenTime": {"Daily Screen Time": "60 minutes", "Screen Time Breaks": True},
                "Private Account": "Off",
            }},
            "Block List": {"BlockList": [{"Date": DATES[4], "UserName": "blocked_one"}, {"Date": DATES[0], "UserName": None}]},
            "Follower": {"FansList": [{"Date": DATES[0], "UserName": "fan_one"}, {"Date": DATES[5], "UserName": None}]},
            "Following": {"Following": [{"Date": DATES[1], "UserName": "creator_a"}]},
            "Off TikTok Activity": {"OffTikTokActivityDataList": [{"TimeStamp": DATES[2], "Source": "shop.example", "Event": "purchase"}]},
        },
        "Your Activity": {
            "Activity Summary": {"ActivitySummaryMap": {
                "videosWatchedToTheEndSinceAccountRegistration": 1234,
                "videosCommentedOnSinceAccountRegistration": "7",
                "videosSharedSinceAccountRegistration": 0,
            }},
            "Watch History": {"VideoList": [
                {"Date": d, "Link": f"https://www.tiktokv.com/share/video/{i}/"} for i, d in enumerate(DATES)
            ]},
            "Favorite Videos": {"FavoriteVideoList": [{"Date": DATES[3], "Link": "https://f/1"}]},
            "Hashtag": {"HashtagList": [{"HashtagName": "fyp", "HashtagLink": "https://h/fyp"}]},
            "Like List": {"ItemFavoriteList": [{"Date": DATES[4], "Link": "https://l/1"}, {"Date": "", "Link": "https://l/2"}]},
            "Searches": {"SearchList": [
                {"Date": DATES[0], "SearchTerm": f"{USERNAME} videos"},
                {"Date": DATES[1], "SearchTerm": "contact me@example.com"},
                {"Date": "not a date", "SearchTerm": "plain"},
            ]},
            "Reposts": {"RepostList": [{"Date": DATES[5], "Link": "https://r/1"}]},
            "Login History": {"LoginHistoryList": [
                {"Date": d, "IP": "203.0.113.7", "DeviceModel": "iPhone", "DeviceSystem": "iOS 18",
                 "NetworkType": "Wi-Fi", "Carrier": None if i % 2 else "KPN"}
                for i, d in enumerate(DATES)
            ]},
            "Share History": {"ShareHistoryList": [{"Date": DATES[2], "SharedContent": f"by {USERNAME}", "Link": "https://s/1", "Method": "copy"}]},
            # The dropped sections (ad interests, settings, hashtag, searches,
            # share history, off-TikTok) stay in the synthetic exports so the
            # fixtures prove a dropped section is ignored.
            "Ad Interests": [{"AdInterestCategories": "Cars"}],
        },
        "Post": {
            "Posts": {"VideoList": [
                {"Date": DATES[1], "Link": "https://p/1", "Likes": 5, "Title": f"Hi {USERNAME.upper()}, write a.b@c.de",
                 "WhoCanView": "Everyone", "Location": "Utrecht"},
                {"Date": DATES[2], "Link": "https://p/2", "Title": None},
            ]},
            "Recently Deleted Posts": {"PostList": [{"Date": DATES[3], "Link": "https://p/3", "Title": "gone"}]},
            "Story": {"StoryList": []},
        },
        "Likes and Favorites": {
            "Favorite Hashtags": {"FavoriteHashtagList": [{"Date": DATES[0], "Link": "https://h/fyp"}]},
        },
        "Comment": {"Comments": {"CommentsList": [
            {"Date": DATES[3], "Comment": f"Hi {USERNAME.upper()}, write a.b@c.de", "Photo": "", "Url": "https://c/1"},
            {"Date": DATES[4], "Comment": "plain", "Photo": None, "Url": None},
        ]}},
    }

def records(lines: list[dict]) -> str:
    return "\n\n".join("\n".join(f"{k}: {v}" for k, v in r.items()) for r in lines) + "\n"

def txt_export(lang: str) -> dict[str, str]:
    d = dates_txt()
    if lang == "en":
        base = "TikTok"
        return {
            f"{base}/Profile and Settings/Profile Information.txt": f"Username: {USERNAME}\nNickname: Synth\n",
            f"{base}/Profile and Settings/Settings.txt": "Private Account: Off\n\nContent Preferences\nVideo Languages Preferences: []\nInterests: Sports|Music\nKeyword filters for videos in For You feed: [cats, dogs]\nKeyword filters for videos in Following feed: []\n\nFamily Pairing account type: N/A\n\nDaily screen time: On\nDaily screen time limit: 60\nSleep hours: N/A\nWeekly screen time updates: Off\n",
            # Posts differ in their fields (a location on one only), as real exports do.
            f"{base}/Posts/Posts.txt": records([
                {"Date": d[1], "Link": "https://p/1", "Like(s)": 5, "Who can view": "Everyone", "Location": "Utrecht", "Title": f"Hi {USERNAME.upper()}, write a.b@c.de"},
                {"Date": d[2], "Link": "https://p/2", "Like(s)": "N/A", "Who can view": "Friends", "Title": "N/A"},
            ]),
            f"{base}/Posts/Recently Deleted Posts.txt": "You have no data in this section\n",
            f"{base}/Your Activity/Reposts.txt": records([{"Creation Time": d[5], "Link": "https://r/1"}]),
            f"{base}/Your Activity/Login History.txt": records([
                {"Date": x, "IP": "203.0.113.7", "Device Model": "iPhone14,6", "Device System": "iOS 18", "Network Type": "Wi-Fi", "Carrier": "" if i % 2 else "KPN"}
                for i, x in enumerate(d)
            ]),
            f"{base}/Profile and Settings/Block List.txt": records([{"Date": d[4], "Username": "blocked_one"}]),
            f"{base}/Likes and Favourites/Favourite Hashtags.txt": records([{"Date": d[0], "Link": "https://h/fyp"}]),
            f"{base}/Your Activity/Activity Summary.txt": "(Note: counts since registration\n\nVideos shared since account registration: 0\nVideos watched to the end since account registration: 1234\nVideos commented on since account registration: 7\n",
            f"{base}/Your Activity/Watch History.txt": records([{"Date": x, "Link": f"https://www.tiktokv.com/share/video/{i}/"} for i, x in enumerate(d)]),
            f"{base}/Likes and Favorites/Favorite Videos.txt": records([{"Date": d[3], "Link": "https://f/1"}]),
            f"{base}/Profile and Settings/Follower.txt": records([{"Date": d[0], "Username": "fan_one"}, {"Date": d[5], "Username": "None"}]),
            f"{base}/Profile and Settings/Following.txt": records([{"Date": d[1], "Username": "creator_a"}]),
            f"{base}/Your Activity/Hashtag.txt": records([{"Hashtag Name": "fyp", "Hashtag Link": "https://h/fyp"}]),
            f"{base}/Likes and Favorites/Like List.txt": records([{"Date": d[4], "Link": "https://l/1"}]),
            f"{base}/Your Activity/Searches.txt": records([{"Date": d[0], "Search Term": f"{USERNAME} videos"}, {"Date": d[1], "Search Term": "contact me@example.com"}]),
            f"{base}/Your Activity/Share History.txt": records([{"Date": d[2], "Shared Content": f"by {USERNAME}", "Link": "https://s/1", "Method": "copy"}]),
            f"{base}/Comments/Comments.txt": records([{"Date": d[3], "Comment": f"Hi {USERNAME.upper()}, write a.b@c.de", "Sticker": "N/A", "Original Post Link": "https://c/1"}]),
            f"{base}/Ads and data/Off-TikTok Activities.txt": records([{"Date": d[2], "Source": "shop.example", "Event": "purchase"}]),
            f"{base}/Ads and data/Ad Interests.txt": "You have no data in this section\n",
            f"{base}/Direct Messages/Direct Messages.txt": "must never be read\n",
        }
    base = "TikTok"
    return {
        f"{base}/Profiel en instellingen/Profielinformatie.txt": f"Gebruikersnaam: {USERNAME}\nBijnaam: Synth\n",
        f"{base}/Profiel en instellingen/Instellingen.txt": "Privéaccount: Uit\n\nContentvoorkeuren\nVoorkeuren voor videotalen: []\nInteresses: Sport|Muziek\nTrefwoordfilters voor video's in de 'Voor jou'-feed: [katten, honden]\n\nDagelijkse schermtijd: On\nLimiet dagelijkse schermtijd: 60\nDuur slaapuren: N/A\n",
        f"{base}/Berichten/Berichten.txt": records([
            {"Datum": d[1], "Link": "https://p/1", "Like(s)": 5, "Wie kan dit bekijken": "Everyone", "Titel": f"Hoi {USERNAME}, mail a.b@c.de"},
        ]),
        f"{base}/Berichten/Onlangs verwijderde berichten.txt": records([{"Datum": d[3], "Link": "https://p/3", "Titel": "weg"}]),
        f"{base}/Jouw activiteit/Herplaatsingen.txt": records([{"Aanmaaktijd": d[5], "Link": "https://r/1"}]),
        f"{base}/Jouw activiteit/Inloggeschiedenis.txt": records([
            {"Datum": x, "IP": "203.0.113.7", "Apparaatmodel": "iPhone14,6", "Apparaatsysteem": "iOS 18", "Netwerktype": "5g", "Provider": ""}
            for x in d[:3]
        ]),
        f"{base}/Profiel en instellingen/Blokkeringslijst.txt": "Er staan geen gegevens in dit gedeelte\n",
        f"{base}/Likes en favorieten/Favoriete hashtags.txt": records([{"Datum": d[2], "Link": "https://h/fyp"}]),
        f"{base}/Je activiteit/Samenvatting van activiteit.txt": "Video's gedeeld sinds accountregistratie: 0\nVideo's tot het einde bekeken sinds accountregistratie: 1234\nVideo's waarop is gereageerd sinds accountregistratie: 7\n",
        f"{base}/Je activiteit/Kijkgeschiedenis.txt": records([{"Datum": x, "Link": f"https://www.tiktokv.com/share/video/{i}/"} for i, x in enumerate(d)]),
        f"{base}/Likes en favorieten/Favoriete video's.txt": records([{"Datum": d[3], "Link": "https://f/1"}]),
        f"{base}/Profiel en instellingen/Volger.txt": records([{"Datum": d[0], "Gebruikersnaam": "fan_one"}]),
        f"{base}/Profiel en instellingen/Volgend.txt": records([{"Datum": d[1], "Gebruikersnaam": "creator_a"}]),
        f"{base}/Je activiteit/Hashtag.txt": "Dit gedeelte bevat geen gegevens\n",
        f"{base}/Likes en favorieten/Likelijst.txt": records([{"Datum": d[4], "Link": "https://l/1"}]),
        f"{base}/Je activiteit/Zoekopdrachten.txt": records([{"Datum": d[0], "Zoekterm": f"{USERNAME} videos"}, {"Datum": d[1], "Zoekterm": "contact me@example.com"}]),
        f"{base}/Je activiteit/Geschiedenis delen.txt": records([{"Datum": d[2], "Gedeelde inhoud": f"by {USERNAME}", "Link": "https://s/1", "Methode": "kopiëren"}]),
        f"{base}/Reacties/Reacties.txt": records([{"Datum": d[3], "Reactie": f"Hoi {USERNAME}, mail a.b@c.de", "Sticker": "N.v.t.", "Link naar origineel bericht": "https://c/1"}]),
        f"{base}/Advertenties en gegevens/Activiteit buiten TikTok.txt": records([{"Datum": d[2], "Bron": "shop.example", "Evenement": "aankoop"}]),
        f"{base}/Berichten/Directe berichten.txt": "mag nooit gelezen worden\n",
    }

# A profile without a username, and nothing else: every table comes back empty
# (the username is itself a table now, so it must be absent here).
def sparse_json() -> dict:
    return {"Profile And Settings": {"Profile Info": {"ProfileMap": {"displayName": "Synth"}}}, "Your Activity": {}}

def write_zip(path: Path, members: dict[str, str]) -> None:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, text in members.items():
            zf.writestr(name, text.encode("utf-8"))

def expected(zip_path: Path, username: str | None = USERNAME) -> dict:
    validation = tiktok.validate_tiktok_zip(io.BytesIO(zip_path.read_bytes()))
    result = tiktok.extraction(io.BytesIO(zip_path.read_bytes()), validation)
    tables = []
    for table in result.tables:
        df = table.data_frame
        assert isinstance(df, pd.DataFrame)
        eh.anonymize_dataframe(df, TEXT_COLUMNS, username)
        tables.append({"id": table.id, "data_frame": df.to_json()})
    return {"username": username, "tables": tables, "errors": dict(Counter(result.errors))}

def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    fixtures = {
        "json_en": {"user_data_tiktok.json": json.dumps(json_export(), ensure_ascii=False)},
        "json_sparse": {"user_data.json": json.dumps(sparse_json())},
        "txt_en": txt_export("en"),
        "txt_nl": txt_export("nl"),
    }
    for name, members in fixtures.items():
        zip_path = OUT / f"{name}.zip"
        write_zip(zip_path, members)
        (OUT / f"{name}.expected.json").write_text(json.dumps(expected(zip_path, None if name == "json_sparse" else USERNAME), ensure_ascii=False, indent=1))
        print("wrote", zip_path.name)

if __name__ == "__main__":
    main()

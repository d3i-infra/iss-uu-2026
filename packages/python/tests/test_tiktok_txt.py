"""The TikTok TXT parser treats a sentinel-only file as absent data.

Mirrors packages/mobile-tiktok/src/txt.test.ts (ADR-0041 parity)."""
import io
import zipfile
from collections import Counter

import pytest

from port.helpers.extraction_helpers import ZipArchiveReader
from port.helpers.validate import validate_zip
from port.platforms.tiktok import (
    DDP_CATEGORIES,
    _is_empty_sentinel,
    _item_get,
    _parse_tiktok_txt,
    _parse_txt_records,
    block_list_to_df,
    content_preferences_to_df,
    favorite_hashtags_to_df,
    login_history_to_df,
    posts_to_df,
    screen_time_to_df,
    username_to_df,
)


@pytest.mark.parametrize("line", [
    "You have no data in this section",
    "  YOU HAVE NO DATA IN THIS SECTION ",
    "Er staan geen gegevens in dit gedeelte",
    "Dit gedeelte bevat geen gegevens",
    "Je hebt geen informatie over platforms van derden",
])
def test_sentinels_match_case_insensitively(line):
    assert _is_empty_sentinel(line)


def test_other_text_is_not_a_sentinel():
    assert not _is_empty_sentinel("Date: 2026-01-01 00:00:00")


def test_sentinel_only_file_parses_to_none():
    assert _parse_tiktok_txt(io.BytesIO(b"You have no data in this section\n")) is None


DUTCH_COMMENT = {
    "Datum": "2026-05-02 10:09:50 UTC",
    "Reactie": "hoi",
    "Sticker": "N.v.t.",
    "Link naar origineel bericht": "https://www.tiktok.com/@x/video/1",
}


def test_dutch_comment_post_link_is_read():
    # Real Dutch TXT exports (2026-09) write the post link under this key.
    url = _item_get(DUTCH_COMMENT, "Url", "Link", "originalPostUrl", "Original Post Link",
                    "Link naar origineel bericht")
    assert url == "https://www.tiktok.com/@x/video/1"


def test_dutch_comment_record_parses_with_the_link_key():
    text = "Datum: 2026-05-02 10:09:50 UTC\nReactie: hoi\nSticker: N.v.t.\nLink naar origineel bericht: https://www.tiktok.com/@x/video/1\n"
    parsed = _parse_tiktok_txt(io.BytesIO(text.encode()))
    assert parsed["Link naar origineel bericht"] == "https://www.tiktok.com/@x/video/1"


def _extract(extractor, member: str, text: str):
    return _extract_many(extractor, {member: text})


def _extract_many(extractor, members: dict[str, str]):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for member, text in members.items():
            z.writestr(member, text)
    buf.seek(0)
    validation = validate_zip(DDP_CATEGORIES, buf)
    buf.seek(0)
    errors = Counter()
    return extractor(ZipArchiveReader(buf, validation.archive_members, errors), errors, validation)


def test_username_is_read_from_english_txt():
    df = _extract(username_to_df, "TikTok/Profile and Settings/Profile Information.txt",
                  "Username: synth_user\nNickname: Synth\n")
    assert list(df["Username"]) == ["synth_user"]


def test_username_is_read_from_dutch_txt():
    df = _extract(username_to_df, "TikTok/Profiel en instellingen/Profielinformatie.txt",
                  "Gebruikersnaam: synth_user\nBijnaam: Synth\n")
    assert list(df["Username"]) == ["synth_user"]


def test_content_preferences_are_read_from_english_settings_txt():
    df = _extract(content_preferences_to_df, "TikTok/Profile and Settings/Settings.txt",
                  "Private Account: Off\n\nContent Preferences:\n"
                  "Keyword filters for videos in For You feed: [cats, dogs]\n")
    assert df.values.tolist() == [
        ["Content preferences", "Keyword filters for videos in For You feed", "cats, dogs"],
    ]


def test_screen_time_is_empty_when_the_settings_txt_has_none():
    df = _extract(screen_time_to_df, "TikTok/Profile and Settings/Settings.txt",
                  "Private Account: Off\n")
    assert df.empty


# The layouts below follow the English and Dutch TXT exports of 2026-11 (values synthetic).

EN_SETTINGS = (
    "Private Account: Disabled\n"
    "Who Can Post Comments: Everyone\n\n"
    "Push Notification\nNew Fans: On\nLanguage\nApp Language: English\n\n"
    "Content Preferences\n"
    "Video Languages Preferences: []\n"
    "Interests: Comedy|Music|Food & Drink\n"
    "Keyword filters for videos in For You feed: [Gore]\n"
    "Keyword filters for videos in Following feed: []\n\n"
    "Family Pairing account type: N/A\nLinked account(s): N/A\n\n"
    "Daily screen time: On\nDaily screen time limit: 120\nSleep hours: N/A\n"
    "Sleep hours duration: N/A\nWeekly screen time updates: Off\n"
)

NL_SETTINGS = (
    "Privéaccount: Disabled\n"
    "Wie kan reacties plaatsen: Everyone\n\n"
    "Pushmelding\nNieuwe fans: On\nTaal\nApp-taal: Nederlands\n\n"
    "Contentvoorkeuren\n"
    "Voorkeuren voor videotalen: []\n"
    "Interesses: Comedy|Music|Food & Drink\n"
    "Trefwoordfilters voor video's in de 'Voor jou'-feed: [Gore]\n"
    "Trefwoordfilters voor video's in de 'Volgend'-feed: []\n\n"
    "Accounttype Gezinskoppeling: N/A\nGekoppeld(e) account(s): N/A\n\n"
    "Dagelijkse schermtijd: On\nLimiet dagelijkse schermtijd: 120\nSlaapuren: N/A\n"
    "Duur slaapuren: N/A\nWekelijkse schermtijdupdates: Off\n"
)

EXPECTED_PREFERENCES = [
    ["Content preferences", "Video Languages Preferences", ""],
    ["Content preferences", "Keyword filters for videos in For You feed", "Gore"],
    ["Content preferences", "Keyword filters for videos in Following feed", ""],
    ["Interests", "", "Comedy"],
    ["Interests", "", "Music"],
    ["Interests", "", "Food & Drink"],
]

EXPECTED_SCREEN_TIME = [
    ["Daily screen time", "On"],
    ["Daily screen time limit", "120"],
    ["Sleep hours", ""],
    ["Sleep hours duration", ""],
    ["Weekly screen time updates", "Off"],
]


@pytest.mark.parametrize("member,text", [
    ("TikTok/Profile and Settings/Settings.txt", EN_SETTINGS),
    ("TikTok Dutch/Profiel en instellingen/Instellingen.txt", NL_SETTINGS),
])
def test_preferences_and_interests_read_the_same_in_both_languages(member, text):
    assert _extract(content_preferences_to_df, member, text).values.tolist() == EXPECTED_PREFERENCES


@pytest.mark.parametrize("member,text", [
    ("TikTok/Profile and Settings/Settings.txt", EN_SETTINGS),
    ("TikTok Dutch/Profiel en instellingen/Instellingen.txt", NL_SETTINGS),
])
def test_screen_time_is_read_from_the_unheaded_settings_block(member, text):
    assert _extract(screen_time_to_df, member, text).values.tolist() == EXPECTED_SCREEN_TIME


def test_record_parser_keeps_records_whose_fields_differ():
    text = b"Date: 2026-01-01 10:00:00 UTC\nLink: https://a\nLocation: Utrecht\n\nDate: 2026-01-02 10:00:00 UTC\nLink: https://b\n\n"
    assert _parse_txt_records(io.BytesIO(text)) == [
        {"Date": "2026-01-01 10:00:00 UTC", "Link": "https://a", "Location": "Utrecht"},
        {"Date": "2026-01-02 10:00:00 UTC", "Link": "https://b"},
    ]


def test_record_parser_reads_a_sentinel_file_as_no_records():
    assert _parse_txt_records(io.BytesIO(b"You have no data in this section\n")) == []


EN_POST = (
    "Date: 2026-10-15 08:37:49 UTC\nLink: https://p/1\nCover Image: https://c/1\nLike(s): 1\n"
    "Who can view: Everyone\nAllow comments: No\nSound: a sound\nTitle: N/A\n\n"
)
NL_POST = (
    "Datum: 2026-10-15 08:37:49 UTC\nLink: https://p/1\nOmslagafbeelding: https://c/1\nLike(s): 1\n"
    "Wie kan dit bekijken: Everyone\nReacties toestaan: No\nGeluid: a sound\nTitel: N/A\n\n"
)
EXPECTED_POSTS = [
    ["2026-10-15 10:37:49", "Post", "", "https://p/1", "1", "Everyone"],
    ["2026-11-07 10:42:13", "Repost", "", "https://r/1", "", ""],
]


@pytest.mark.parametrize("members", [
    {
        "TikTok/Posts/Posts.txt": EN_POST,
        "TikTok/Posts/Recently Deleted Posts.txt": "You have no data in this section\n",
        "TikTok/Your Activity/Reposts.txt": "Creation Time: 2026-11-07 09:42:13 UTC\nLink: https://r/1\n\n\n",
    },
    {
        "TikTok Dutch/Berichten/Berichten.txt": NL_POST,
        "TikTok Dutch/Berichten/Onlangs verwijderde berichten.txt": "Er staan geen gegevens in dit gedeelte\n",
        "TikTok Dutch/Jouw activiteit/Herplaatsingen.txt": "Aanmaaktijd: 2026-11-07 09:42:13 UTC\nLink: https://r/1\n\n\n",
    },
])
def test_posts_and_reposts_are_read_from_txt(members):
    df = _extract_many(posts_to_df, members).sort_values("Date")
    assert df.values.tolist() == EXPECTED_POSTS


@pytest.mark.parametrize("member,text", [
    ("TikTok/Your Activity/Login History.txt",
     "Date: 2026-05-24 20:03:05 UTC\nIP: 203.0.113.7\nDevice Model: iPhone14,6\nDevice System: iOS 18.0.1\n"
     "Network Type: 5g\nCarrier: \n\n"),
    ("TikTok Dutch/Jouw activiteit/Inloggeschiedenis.txt",
     "Datum: 2026-05-24 20:03:05 UTC\nIP: 203.0.113.7\nApparaatmodel: iPhone14,6\nApparaatsysteem: iOS 18.0.1\n"
     "Netwerktype: 5g\nProvider: \n\n"),
])
def test_login_history_is_read_from_txt_without_the_ip(member, text):
    df = _extract(login_history_to_df, member, text)
    assert df.values.tolist() == [["2026-05-24 22:03:05", "iPhone14,6", "iOS 18.0.1", "5g", ""]]
    assert "203.0.113.7" not in df.to_string()


@pytest.mark.parametrize("member,text", [
    ("TikTok/Profile and Settings/Block List.txt", "Date: 2026-01-02 10:00:00 UTC\nUsername: blocked_one\n\n"),
    ("TikTok Dutch/Profiel en instellingen/Blokkeringslijst.txt", "Datum: 2026-01-02 10:00:00 UTC\nGebruikersnaam: blocked_one\n\n"),
])
def test_block_list_is_read_from_txt(member, text):
    assert _extract(block_list_to_df, member, text).values.tolist() == [["2026-01-02 11:00:00", "blocked_one"]]


@pytest.mark.parametrize("member,text", [
    ("TikTok/Likes and Favourites/Favourite Hashtags.txt", "Date: 2026-01-02 10:00:00 UTC\nLink: https://h/fyp\n\n"),
    ("TikTok/Likes and Favorites/Favorite Hashtags.txt", "Date: 2026-01-02 10:00:00 UTC\nLink: https://h/fyp\n\n"),
    ("TikTok Dutch/Likes en favorieten/Favoriete hashtags.txt", "Datum: 2026-01-02 10:00:00 UTC\nLink: https://h/fyp\n\n"),
])
def test_favorite_hashtags_are_read_from_txt(member, text):
    assert _extract(favorite_hashtags_to_df, member, text).values.tolist() == [["2026-01-02 11:00:00", "https://h/fyp"]]

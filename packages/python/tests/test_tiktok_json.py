"""The TikTok JSON extractors read the sections additional_data_info.docx names,
from a synthetic export (ADR-0014)."""
import io
import json
import zipfile

from port.helpers.validate import validate_zip
from port.platforms import tiktok

EXPORT = {
    "Profile And Settings": {
        "Profile Info": {"ProfileMap": {"userName": "synth_user", "emailAddress": "a@b.cd"}},
        "Block List": {"BlockList": [{"Date": "2026-01-02 10:00:00", "UserName": "blocked_one"}]},
    },
    "App Settings": {"Settings": {"SettingsMap": {
        "Content Preferences": {
            "Keyword filters for videos in For You feed": ["cats", "dogs"],
            "Keyword filters for videos in Following feed": [],
        },
        "Interests": ["Sports", "Music"],
        "ScreenTime": {"Daily Screen Time": "60 minutes", "Screen Time Breaks": "Off"},
    }}},
    "Your Activity": {
        "Activity Summary": {"ActivitySummaryMap": {
            "videosWatchedToTheEndSinceAccountRegistration": 10,
            "videosSharedSinceAccountRegistration": 2,
            "videosCommentedOnSinceAccountRegistration": 3,
        }},
        "Reposts": {"RepostList": [{"Date": "2026-03-01 09:00:00", "Link": "https://r/1"}]},
        "Login History": {"LoginHistoryList": [{
            "Date": "2026-04-01 08:00:00", "IP": "203.0.113.7", "DeviceModel": "iPhone",
            "DeviceSystem": "iOS 18", "NetworkType": "Wi-Fi", "Carrier": "KPN",
        }]},
    },
    "Post": {
        "Posts": {"VideoList": [{"Date": "2026-02-01 12:00:00", "Link": "https://p/1", "Likes": "5",
                                 "Title": "hello", "WhoCanView": "Everyone", "Location": "Utrecht"}]},
        "Recently Deleted Posts": {"PostList": [{"Date": "2026-02-02 12:00:00", "Link": "https://p/2"}]},
        "Story": {"StoryList": []},
    },
    "Likes and Favorites": {
        "Favorite Hashtags": {"FavoriteHashtagList": [{"Date": "2026-05-01 07:00:00", "Link": "https://h/fyp"}]},
    },
}


def _tables(export: dict) -> dict:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("user_data_tiktok.json", json.dumps(export))
    buf.seek(0)
    validation = validate_zip(tiktok.DDP_CATEGORIES, buf)
    buf.seek(0)
    result = tiktok.extraction(buf, validation)
    assert not result.errors
    return {t.id: t.data_frame for t in result.tables}


def test_every_docx_table_is_extracted():
    assert set(_tables(EXPORT)) == {
        "tiktok_username", "tiktok_activity_summary", "tiktok_posts", "tiktok_content_preferences",
        "tiktok_favorite_hashtags", "tiktok_screen_time", "tiktok_block_list", "tiktok_login_history",
    }


def test_username_only():
    df = _tables(EXPORT)["tiktok_username"]
    assert df.values.tolist() == [["synth_user"]]


def test_posts_cover_posts_deleted_posts_and_reposts_newest_first():
    df = _tables(EXPORT)["tiktok_posts"]
    assert list(df["Type"]) == ["Repost", "Recently deleted post", "Post"]
    assert "Location" not in df.columns


def test_content_preferences_and_interests():
    df = _tables(EXPORT)["tiktok_content_preferences"]
    assert df.values.tolist() == [
        ["Content preferences", "Keyword filters for videos in For You feed", "cats, dogs"],
        ["Content preferences", "Keyword filters for videos in Following feed", ""],
        ["Interests", "", "Sports"],
        ["Interests", "", "Music"],
    ]


def test_screen_time_settings():
    df = _tables(EXPORT)["tiktok_screen_time"]
    assert df.values.tolist() == [["Daily Screen Time", "60 minutes"], ["Screen Time Breaks", "Off"]]


def test_login_history_drops_the_ip_address():
    df = _tables(EXPORT)["tiktok_login_history"]
    assert list(df.columns) == ["Date", "DeviceModel", "DeviceSystem", "NetworkType", "Carrier"]
    assert "203.0.113.7" not in df.to_string()


def test_block_list_and_favorite_hashtags():
    tables = _tables(EXPORT)
    assert list(tables["tiktok_block_list"]["UserName"]) == ["blocked_one"]
    assert list(tables["tiktok_favorite_hashtags"]["Link"]) == ["https://h/fyp"]


def test_settings_under_profile_and_settings_are_found_too():
    export = {"Profile And Settings": {"Settings": {"SettingsMap": {"ScreenTime": {"Daily Screen Time": "Off"}}}}}
    assert _tables(export)["tiktok_screen_time"].values.tolist() == [["Daily Screen Time", "Off"]]


def test_screen_time_record_list_gives_one_row_per_setting():
    export = {"Profile And Settings": {"Settings": {"SettingsMap": {"ScreenTime": [{
        "DailyScreenTimeLimit": "120", "DailyScreenTimeToggleStatus": "On", "SleepHoursDuration": "N/A",
        "SleepHoursToggleStatus": "N/A", "WeeklyScreenTimeUpdatesToggleStatus": "Off",
    }]}}}}
    assert _tables(export)["tiktok_screen_time"].values.tolist() == [
        ["Daily screen time", "On"],
        ["Daily screen time limit", "120"],
        ["Sleep hours", ""],
        ["Sleep hours duration", ""],
        ["Weekly screen time updates", "Off"],
    ]


def test_pipe_separated_interests_give_one_row_each():
    export = {"Profile And Settings": {"Settings": {"SettingsMap": {"Interests": "Comedy|Music"}}}}
    assert _tables(export)["tiktok_content_preferences"].values.tolist() == [
        ["Interests", "", "Comedy"],
        ["Interests", "", "Music"],
    ]


def test_na_title_is_an_empty_cell():
    export = {"Post": {"Posts": {"VideoList": [{"Date": "2026-02-01 12:00:00", "Link": "https://p/1", "Title": "N/A"}]}}}
    assert list(_tables(export)["tiktok_posts"]["Title"]) == [""]


def test_a_renamed_user_data_json_is_read():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("__MACOSX/._user_data_tiktok-Dutch.json", "not json")
        z.writestr("user_data_tiktok-Dutch.json", json.dumps(EXPORT))
    buf.seek(0)
    validation = tiktok.validate_tiktok_zip(buf)
    assert validation.get_status_code_id() == 0
    assert validation.current_ddp_category.id == "json_en"
    buf.seek(0)
    result = tiktok.extraction(buf, validation)
    assert {t.id for t in result.tables} >= {"tiktok_username", "tiktok_posts", "tiktok_login_history"}

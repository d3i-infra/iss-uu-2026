"""This study ships two platforms, TikTok and X. The example and e2etest modules are
test infrastructure (ADR-0004 excludes the e2etest pair from release; example
is the non-normative template that e2etest delegates to)."""
from pathlib import Path

PLATFORMS = Path(__file__).resolve().parents[1] / "port" / "platforms"
CONFIGS = Path(__file__).resolve().parents[1] / "port" / "configs"

EXPECTED_MODULES = {"tiktok.py", "x.py", "example.py", "e2etest.py", "e2etest_multifile.py"}
EXPECTED_CONFIGS = {
    "tiktok_config.json", "x_config.json", "example_config.json",
    "e2etest_config.json", "e2etest_multifile_config.json",
}


def test_only_study_and_test_platforms_remain():
    assert {p.name for p in PLATFORMS.glob("*.py")} == EXPECTED_MODULES


def test_only_study_and_test_configs_remain():
    assert {p.name for p in CONFIGS.glob("*_config.json")} == EXPECTED_CONFIGS


import json

from port.platforms import tiktok, x

KEPT_TABLES = [
    "tiktok_username", "tiktok_activity_summary", "tiktok_posts", "tiktok_content_preferences",
    "tiktok_favorite_hashtags", "tiktok_screen_time", "tiktok_block_list", "tiktok_login_history",
]
KEPT_EXTRACTORS = [
    "username_to_df", "activity_summary_to_df", "posts_to_df", "content_preferences_to_df",
    "favorite_hashtags_to_df", "screen_time_to_df", "block_list_to_df", "login_history_to_df",
]
X_TABLES = [
    "x_account", "x_tweets", "x_followers", "x_following", "x_blocked", "x_muted",
    "x_likes", "x_personalization", "x_tweet_headers",
]
X_EXTRACTORS = [
    "account_to_df", "tweets_to_df", "followers_to_df", "following_to_df", "blocked_to_df",
    "muted_to_df", "likes_to_df", "personalization_to_df", "tweet_headers_to_df",
]


def test_tiktok_config_lists_the_study_tables_in_order():
    cfg = json.loads((CONFIGS / "tiktok_config.json").read_text())
    assert [t["id"] for t in cfg["tables"]] == KEPT_TABLES
    assert [t["extractor"] for t in cfg["tables"]] == KEPT_EXTRACTORS


def test_tiktok_registry_matches_the_config():
    assert list(tiktok.EXTRACTOR_REGISTRY) == KEPT_EXTRACTORS


def test_x_config_lists_the_study_tables_in_order():
    cfg = json.loads((CONFIGS / "x_config.json").read_text())
    assert [t["id"] for t in cfg["tables"]] == X_TABLES
    assert [t["extractor"] for t in cfg["tables"]] == X_EXTRACTORS


def test_x_registry_matches_the_config():
    assert list(x.EXTRACTOR_REGISTRY) == X_EXTRACTORS


def test_login_history_never_carries_an_ip_column():
    cfg = json.loads((CONFIGS / "tiktok_config.json").read_text())
    login = [t for t in cfg["tables"] if t["id"] == "tiktok_login_history"][0]
    assert not any("ip" == h.lower() for h in login["headers"])

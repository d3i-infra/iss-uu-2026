"""This study ships two platforms, TikTok and X. TikTok is not a Python platform:
it runs only as packages/mobile-tiktok (ADR-0042). The example and e2etest modules are
test infrastructure (ADR-0004 excludes the e2etest pair from release; example
is the non-normative template that e2etest delegates to)."""
from pathlib import Path

PLATFORMS = Path(__file__).resolve().parents[1] / "port" / "platforms"
CONFIGS = Path(__file__).resolve().parents[1] / "port" / "configs"

EXPECTED_MODULES = {"x.py", "example.py", "e2etest.py", "e2etest_multifile.py"}
EXPECTED_CONFIGS = {
    "x_config.json", "example_config.json",
    "e2etest_config.json", "e2etest_multifile_config.json",
}


def test_only_study_and_test_platforms_remain():
    assert {p.name for p in PLATFORMS.glob("*.py")} == EXPECTED_MODULES


def test_only_study_and_test_configs_remain():
    assert {p.name for p in CONFIGS.glob("*_config.json")} == EXPECTED_CONFIGS


import json

from port.platforms import x

X_TABLES = [
    "x_account", "x_tweets", "x_followers", "x_following", "x_blocked", "x_muted",
    "x_likes", "x_personalization", "x_tweet_headers",
]
X_EXTRACTORS = [
    "account_to_df", "tweets_to_df", "followers_to_df", "following_to_df", "blocked_to_df",
    "muted_to_df", "likes_to_df", "personalization_to_df", "tweet_headers_to_df",
]


def test_x_config_lists_the_study_tables_in_order():
    cfg = json.loads((CONFIGS / "x_config.json").read_text())
    assert [t["id"] for t in cfg["tables"]] == X_TABLES
    assert [t["extractor"] for t in cfg["tables"]] == X_EXTRACTORS


def test_x_registry_matches_the_config():
    assert list(x.EXTRACTOR_REGISTRY) == X_EXTRACTORS

"""The X extractors read only account.js (username, creation date) and tweets*.js,
from a synthetic export (ADR-0014)."""
import io
import json
import zipfile

import pytest

from port.helpers.validate import validate_zip
from port.platforms import x

STUDY_WINDOW_START = x.WINDOW_START


@pytest.fixture(autouse=True)
def _open_window(monkeypatch):
    # The synthetic posts predate the study window; open it for every test but
    # the ones about the window itself.
    monkeypatch.setattr(x, "WINDOW_START", "1970-01-01 00:00:00")


def _js(name: str, payload: list) -> str:
    return f"window.YTD.{name}.part0 = " + json.dumps(payload, indent=2)


def _tweet(id_: str, created: str, text: str, **extra) -> dict:
    return {"tweet": {"id_str": id_, "created_at": created, "full_text": text,
                      "favorite_count": "2", "retweet_count": "1",
                      "entities": {"hashtags": [], "user_mentions": [], "urls": []}, **extra}}


ACCOUNT = [{"account": {"email": "someone@example.com", "username": "synth_user", "accountId": "1",
                        "createdAt": "2018-11-18T17:09:28.578Z", "accountDisplayName": "Synth"}}]
TWEETS = [
    _tweet("1", "Wed Jan 29 14:47:14 +0000 2020", "@friend thanks", in_reply_to_screen_name="friend",
           in_reply_to_status_id_str="9"),
    _tweet("2", "Sun Jul 28 20:35:10 +0000 2019", "mail me at me@example.com #research",
           entities={"hashtags": [{"text": "research"}]},
           extended_entities={"media": [{"type": "photo", "media_url_https": "https://pbs/1.jpg"}]}),
]
TWEETS_PART1 = [_tweet("3", "Mon Jan 01 00:00:00 +0000 2018", "RT @other: hi")]


def _zip(members: dict[str, str]) -> io.BytesIO:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, text in members.items():
            z.writestr(name, text)
    buf.seek(0)
    return buf


def _tables(members: dict[str, str]):
    buf = _zip(members)
    validation = validate_zip(x.DDP_CATEGORIES, buf)
    assert validation.get_status_code_id() == 0
    buf.seek(0)
    result = x.extraction(buf, validation)
    # Only the tables with rows; the empty ones (kept, with a reason) are
    # tested through _all below.
    return {t.id: t.data_frame for t in result.tables if not t.data_frame.empty}, result.errors


def _all(members: dict[str, str]):
    buf = _zip(members)
    validation = validate_zip(x.DDP_CATEGORIES, buf)
    buf.seek(0)
    return {t.id: t for t in x.extraction(buf, validation).tables}


FULL = {
    "export/data/account.js": _js("account", ACCOUNT),
    "export/data/tweets.js": _js("tweets", TWEETS),
    "export/data/tweets-part1.js": _js("tweets", TWEETS_PART1),
    "export/data/deleted-tweets.js": _js("deleted_tweets", [_tweet("8", "Mon Jan 01 00:00:00 +0000 2018", "gone")]),
    "__MACOSX/export/data/._tweets.js": "\x00\x05binary",
    "export/data/direct-messages.js": "must never be read",
}


def test_account_keeps_only_username_and_creation_date():
    tables, errors = _tables(FULL)
    assert not errors
    df = tables["x_account"]
    assert list(df.columns) == ["Username", "Created"]
    assert df.values.tolist() == [["synth_user", "2018-11-18 18:09:28"]]
    assert "someone@example.com" not in df.to_string()


def test_tweets_read_every_part_but_not_deleted_tweets_newest_first():
    tables, _ = _tables(FULL)
    df = tables["x_tweets"]
    assert list(df["Id"]) == ["1", "2", "3"]
    assert list(df["Type"]) == ["Reply", "Post", "Repost"]
    assert list(df["Date"]) == ["2020-01-29 15:47:14", "2019-07-28 22:35:10", "2018-01-01 01:00:00"]


def test_tweet_text_redacts_email_and_carries_hashtags_and_media():
    tables, _ = _tables(FULL)
    df = tables["x_tweets"]
    row = df[df["Id"] == "2"].to_dict("records")[0]
    assert row["Text"] == "mail me at [email] #research"
    assert row["Hashtags"] == "#research"
    assert row["Media"] == "https://pbs/1.jpg"


def test_only_posts_from_the_window_start_are_kept(monkeypatch):
    monkeypatch.setattr(x, "WINDOW_START", "2019-07-28 22:35:10")
    tables, _ = _tables(FULL)
    assert list(tables["x_tweets"]["Id"]) == ["1", "2"]


def test_no_posts_in_the_window_gives_no_posts_table(monkeypatch):
    monkeypatch.setattr(x, "WINDOW_START", "2026-12-01 00:00:00")
    tables, _ = _tables(FULL)
    assert "x_tweets" not in tables
    assert "x_account" in tables


def test_every_table_is_kept_and_an_empty_one_says_why(monkeypatch):
    monkeypatch.setattr(x, "WINDOW_START", "2026-12-01 00:00:00")
    tables = _all(FULL)
    assert list(tables) == [c.id for c in x.load_port_config(x.EXTRACTOR_REGISTRY, "x")]
    old = tables["x_tweets"]
    assert old.data_frame.empty
    assert old.empty_status == "no eligible data: nothing since 1 December 2026"
    assert old.toDict()["empty_text"]["translations"]["nl"] == "Geen gegevens sinds 1 december 2026"
    missing = tables["x_likes"]
    assert missing.empty_status == "no eligible data: not in the file"
    assert missing.toDict()["empty_text"]["translations"]["nl"] == "Deze gegevens staan niet in je bestand"
    full = tables["x_account"]
    assert full.empty_status is None and "empty_text" not in full.toDict()


def test_window_starts_on_1_december_2026():
    assert STUDY_WINDOW_START == "2026-12-01 00:00:00"


def test_tweets_only_export_is_accepted():
    tables, _ = _tables({"data/tweets.js": _js("tweets", TWEETS)})
    assert set(tables) == {"x_tweets"}


def test_unrelated_zip_is_rejected():
    validation = validate_zip(x.DDP_CATEGORIES, _zip({"user_data_tiktok.json": "{}"}))
    assert validation.get_status_code_id() != 0


def test_broken_tweets_file_is_counted_not_raised():
    tables, errors = _tables({"data/account.js": _js("account", ACCOUNT), "data/tweets.js": "window.YTD.tweets.part0 = [ nope"})
    assert "x_tweets" not in tables
    assert sum(errors.values()) == 1


# The documentation_twitter.txt tables.
DOC = {
    "export/data/account.js": _js("account", ACCOUNT),
    "export/data/follower.js": _js("follower", [
        {"follower": {"accountId": "11", "userLink": "https://twitter.com/intent/user?user_id=11"}},
        {"follower": {"accountId": "12", "userLink": "https://twitter.com/intent/user?user_id=12"}},
    ]),
    "export/data/following.js": _js("following", [
        {"following": {"accountId": "21", "userLink": "https://twitter.com/intent/user?user_id=21"}},
    ]),
    "export/data/following-part1.js": _js("following", [
        {"following": {"accountId": "22", "userLink": "https://twitter.com/intent/user?user_id=22"}},
    ]),
    "export/data/block.js": _js("block", [
        {"blocking": {"accountId": "31", "userLink": "https://twitter.com/intent/user?user_id=31"}},
    ]),
    "export/data/mute.js": "window.YTD.mute.part0 = [ ]",
    "export/data/smartblock.js": _js("smartblock", [{"smartblock": {"userLink": "must not be read"}}]),
    "export/data/like.js": _js("like", [
        {"like": {"tweetId": "41", "fullText": "write to me@example.com", "expandedUrl": "https://twitter.com/i/web/status/41"}},
    ]),
    "export/data/personalization.js": _js("personalization", [{"p13nData": {
        "demographics": {"genderInfo": {"gender": "must not be read"}},
        "interests": {"interests": [{"name": "Music", "isDisabled": False}, {"name": "Cars", "isDisabled": True}]},
        "inferredAgeInfo": {"age": ["13-54"]},
    }}]),
    "export/data/tweet-headers.js": _js("tweet_headers", [
        {"tweet": {"tweet_id": "51", "user_id": "1", "created_at": "Sun Jul 28 20:35:10 +0000 2019"}},
        {"tweet": {"tweet_id": "52", "user_id": "1", "created_at": "Wed Jan 29 14:47:14 +0000 2020"}},
    ]),
    "__MACOSX/export/data/._like.js": "\x00\x05binary",
}


def test_account_lists_keep_only_the_profile_links_and_read_every_part():
    tables, errors = _tables(DOC)
    assert not errors
    assert list(tables["x_followers"]["UserLink"]) == [
        "https://twitter.com/intent/user?user_id=11", "https://twitter.com/intent/user?user_id=12"]
    assert list(tables["x_following"]["UserLink"]) == [
        "https://twitter.com/intent/user?user_id=21", "https://twitter.com/intent/user?user_id=22"]
    assert list(tables["x_blocked"].columns) == ["UserLink"]
    assert list(tables["x_blocked"]["UserLink"]) == ["https://twitter.com/intent/user?user_id=31"]
    assert "x_muted" not in tables


def test_likes_redact_email_addresses():
    tables, _ = _tables(DOC)
    assert tables["x_likes"].values.tolist() == [["write to [email]", "https://twitter.com/i/web/status/41"]]


def test_personalization_keeps_only_the_interests():
    tables, _ = _tables(DOC)
    df = tables["x_personalization"]
    assert df.values.tolist() == [["Music", "False"], ["Cars", "True"]]
    assert "must not be read" not in df.to_string()


def test_tweet_headers_are_not_extracted():
    # Dropped from the study (DDP_extraction_overview): the file is in the
    # export above but must yield no table.
    tables, _ = _tables(DOC)
    assert "x_tweet_headers" not in tables


def test_likes_only_export_is_accepted():
    tables, _ = _tables({"data/like.js": DOC["export/data/like.js"]})
    assert set(tables) == {"x_likes"}


class _Donated:
    __type__ = "PayloadResponse"

    def __init__(self, ok=True):
        self.value = {"success": ok}


def test_no_rows_at_all_explains_and_donates_no_eligible_data():
    flow = x.XFlow("s1")
    steps = flow.handle_no_data()
    page = next(steps).toDict()
    assert "1 december 2026" in json.dumps(page)
    assert "cancel" not in json.dumps(page["page"]["body"]), "only a Continue button"
    donate = steps.send(None).toDict()
    assert donate["key"] == "s1-x"
    assert json.loads(donate["json_string"]) == {"status": "no eligible data"}

"""The X extractors read only account.js (username, creation date) and tweets*.js,
from a synthetic export (ADR-0014)."""
import io
import json
import zipfile

from port.helpers.validate import validate_zip
from port.platforms import x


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
    return {t.id: t.data_frame for t in result.tables}, result.errors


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

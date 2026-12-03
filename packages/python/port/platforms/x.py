"""
X (formerly Twitter)

This module contains the X flow of the ISS Jisu 2026 data donation study.

Extracted (see ``additional_data_info.docx``): the account's username and creation
date from ``data/account.js``, and the participant's posts from ``data/tweets.js``
(the posts whose media sit in ``data/tweets_media``). Also extracted (see
``documentation_twitter.txt``): followers, accounts followed, blocked and muted accounts,
liked posts, personalization interests and tweet headers. "Links you clicked" is not:
current exports no longer carry that file. Every other file of the export — direct
messages, email address, phone number, IP addresses — is never read.

Assumptions:
The export is the zip X delivers ("Download an archive of your data"). Its data files
are JavaScript assignments, ``window.YTD.<name>.part0 = [ ... ]``, whose right-hand side
is JSON; a large account's posts may be split over ``tweets.js``, ``tweets-part1.js``, ...
The key names are not localised, so one category covers every language.

Timestamps
----------
Every date column is written as ``YYYY-MM-DD HH:MM:SS`` in the reference timezone named by
``extraction_helpers.REFERENCE_TIMEZONE``. X writes posts as ``Wed Jan 29 14:47:14 +0000 2020``
and the account's creation as ISO 8601 with a ``Z``; both name their offset.

Configuration
-------------
The ``extraction`` function is driven by ``configs/x_config.json``.  Generate one with::

    pnpm generate-config x

Each extractor function carries its own table config in a ``Table config::``
JSON block inside its docstring.  The generator reads those blocks and
assembles the JSON file.

Platform info::

    {
        "name": "X",
        "filetypes": ["zip"],
        "languages": ["en", "nl"],
        "description": "Handles the X (Twitter) archive zip. Reads only account.js (username and creation date), tweets*.js (the participant's posts), follower.js, following.js, block.js, mute.js, like.js, personalization.js (interests) and tweet-headers.js.",
        "time_last_tested": "03-12-2026"
    }
"""

import io
import json
import logging
import re
from collections import Counter
from datetime import datetime
from typing import Any, Callable

import pandas as pd

import port.helpers.extraction_helpers as eh
import port.helpers.validate as validate
from port.helpers.extraction_helpers import ZipArchiveReader
from port.helpers.flow_builder import FlowBuilder

from port.helpers.validate import (
    DDPCategory,
    DDPFiletype,
    Language,
)
from port.api.d3i_props import ExtractionResult
from port.api.file_utils import SeekableBinaryReader
from port.helpers.table_extractor import (
    load_port_config,
    run_extraction,
)

logger = logging.getLogger(__name__)

DDP_CATEGORIES = [
    DDPCategory(
        id="json",
        ddp_filetype=DDPFiletype.JSON,
        language=Language.EN,
        known_files=[
            "account.js", "tweets.js", "follower.js", "following.js", "block.js", "mute.js",
            "like.js", "personalization.js", "tweet-headers.js",
        ],
    ),
]

# tweets.js, tweets-part1.js, ... under data/; never deleted-tweets.js or the
# macOS resource forks (__MACOSX/.../._tweets.js) a re-zipped export carries.
TWEETS_PATTERN = r"(^|/)tweets(-part\d+)?\.js$"

X_DATE_FORMAT = "%a %b %d %H:%M:%S %z %Y"


def _parts_pattern(name: str) -> str:
    """``<name>.js`` and its further parts (``<name>-part1.js``, ...) under data/."""
    return rf"(^|/){re.escape(name)}(-part\d+)?\.js$"


# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------

def _parse_ytd(data: io.BytesIO) -> list:
    """Parse an X data file (``window.YTD.<name>.part0 = [...]``) into its list.

    Returns an empty list for an empty file. A file whose right-hand side is not
    JSON raises, so the caller counts it as a broken file rather than an absent one.
    """
    text = data.getvalue().decode("utf-8-sig").strip()
    if not text:
        return []
    _, sep, payload = text.partition("=")
    parsed = json.loads(payload if sep else text)
    return parsed if isinstance(parsed, list) else []


def _entries(reader: ZipArchiveReader, name: str, errors: Counter) -> list[dict]:
    """The records of every part of an X data file: each entry wraps its record in a
    single key (``{"follower": {...}}``, ``{"blocking": {...}}``), which is unwrapped.
    A broken part is counted and skipped; the other parts are still read. Parts are
    read in export order: ``raw_all`` sorts by path, which puts ``-part1`` before
    the unnumbered first part."""
    def part_number(part) -> int:
        found = re.search(r"-part(\d+)\.js$", part.member_path or "")
        return int(found.group(1)) if found else 0

    out = []
    for part in sorted(reader.raw_all(_parts_pattern(name)), key=part_number):
        try:
            for entry in _parse_ytd(part.data):
                if isinstance(entry, dict):
                    out += [v for v in entry.values() if isinstance(v, dict)][:1]
        except Exception as e:
            logger.error("Exception caught: %s", e)
            errors[type(e).__name__] += 1
    return out


def _user_links(reader: ZipArchiveReader, name: str, errors: Counter) -> pd.DataFrame:
    """One ``UserLink`` row per account listed in *name* (followers, blocks, ...)."""
    out = pd.DataFrame()
    try:
        rows = [(str(r.get("userLink") or ""),) for r in _entries(reader, name, errors)]
        if rows:
            out = pd.DataFrame(rows, columns=["UserLink"])  # pyright: ignore
    except Exception as e:
        logger.error("Exception caught: %s", e)
        errors[type(e).__name__] += 1
    return out


def _x_date(value: Any, errors: Counter) -> str:
    """Write an X post timestamp (``Wed Jan 29 14:47:14 +0000 2020``) in the shared
    datetime format; an unreadable value is counted and returned as it stands."""
    if not value or not isinstance(value, str):
        return ""
    try:
        moment = datetime.strptime(value.strip(), X_DATE_FORMAT)
    except ValueError:
        errors["TimestampParseError"] += 1
        return value
    return eh.utc_timestamp_to_datetime_string(moment.isoformat(), errors=errors)


def _post_type(tweet: dict) -> str:
    """Repost, Reply or Post."""
    if str(tweet.get("full_text", "")).startswith("RT @"):
        return "Repost"
    if tweet.get("in_reply_to_status_id_str") or tweet.get("in_reply_to_screen_name"):
        return "Reply"
    return "Post"


def _media(tweet: dict) -> str:
    """Comma-joined media URLs of a post (photos, videos, GIFs) — the files the
    export carries in ``data/tweets_media``."""
    entities = tweet.get("extended_entities") or tweet.get("entities") or {}
    media = entities.get("media") if isinstance(entities, dict) else None
    if not isinstance(media, list):
        return ""
    return ", ".join(
        str(m.get("media_url_https") or m.get("media_url") or "")
        for m in media if isinstance(m, dict)
    )


def _hashtags(tweet: dict) -> str:
    entities = tweet.get("entities") or {}
    tags = entities.get("hashtags") if isinstance(entities, dict) else None
    if not isinstance(tags, list):
        return ""
    return ", ".join("#" + str(t.get("text", "")) for t in tags if isinstance(t, dict))


# ---------------------------------------------------------------------------
# Extractor functions
# ---------------------------------------------------------------------------

def account_to_df(reader: ZipArchiveReader, errors: Counter) -> pd.DataFrame:
    """Extract the X account's username and creation date.

    Reads ``data/account.js``; only ``username`` and ``createdAt`` are kept — the
    email address, account id and display name in the same record are not read.

    Parameters
    ----------
    reader:
        Archive reader used to load files from the DDP zip.
    errors:
        Mutable counter that accumulates error type counts encountered during
        extraction.  Updated in-place.

    Returns
    -------
    pd.DataFrame
        Columns: ``Username``, ``Created``.
        Empty DataFrame when the data is absent or parsing fails.

    Table documentation::

        {
          "summary": "The participant's X username and the date the account was created (one row).",
          "source_file": "data/account.js",
          "columns": {
            "Username": "The participant's X username (handle).",
            "Created": "Timestamp of when the account was created."
          }
        }

    Table config::

        {
          "id": "x_account",
          "title": {"en": "Your account", "nl": "Je account"},
          "description": {
            "en": "Your X username and the date you created your account.",
            "nl": "Je X-gebruikersnaam en de datum waarop je je account hebt aangemaakt."
          },
          "headers": {
            "Username": {"en": "Username", "nl": "Gebruikersnaam"},
            "Created": {"en": "Account created", "nl": "Account aangemaakt"}
          }
        }
    """
    out = pd.DataFrame()
    result = reader.raw("account.js")
    if not result.found:
        return out
    try:
        rows = []
        for entry in _parse_ytd(result.data):
            account = entry.get("account") if isinstance(entry, dict) else None
            if not isinstance(account, dict):
                continue
            rows.append((
                str(account.get("username") or ""),
                eh.utc_timestamp_to_datetime_string(account.get("createdAt") or "", errors=errors),
            ))
        out = pd.DataFrame(rows, columns=["Username", "Created"])  # pyright: ignore
    except Exception as e:
        logger.error("Exception caught: %s", e)
        errors[type(e).__name__] += 1
    return out


def tweets_to_df(reader: ZipArchiveReader, errors: Counter) -> pd.DataFrame:
    """Extract the participant's posts on X.

    Reads ``data/tweets.js`` and any further parts (``tweets-part1.js``, ...). Email
    addresses in the post text are replaced with ``[email]``.

    Parameters
    ----------
    reader:
        Archive reader used to load files from the DDP zip.
    errors:
        Mutable counter that accumulates error type counts encountered during
        extraction.  Updated in-place.

    Returns
    -------
    pd.DataFrame
        Columns: ``Date``, ``Type``, ``Text``, ``ReplyTo``, ``Hashtags``, ``Media``,
        ``Likes``, ``Reposts``, ``Id``.
        Empty DataFrame when the data is absent or parsing fails.

    Table documentation::

        {
          "summary": "Each row is one post (tweet), reply or repost by the participant.",
          "source_file": "data/tweets.js (and tweets-partN.js)",
          "columns": {
            "Date": "Timestamp of when the post was made.",
            "Type": "Post, Reply or Repost.",
            "Text": "Full text of the post, with email addresses replaced by [email].",
            "ReplyTo": "Username of the account replied to, if a reply.",
            "Hashtags": "Hashtags used in the post.",
            "Media": "URLs of the photos/videos attached to the post (the files in data/tweets_media).",
            "Likes": "Number of likes the post received.",
            "Reposts": "Number of times the post was reposted.",
            "Id": "X id of the post."
          }
        }

    Table config::

        {
          "id": "x_tweets",
          "title": {"en": "Your posts", "nl": "Je posts"},
          "description": {
            "en": "Posts, replies and reposts you made on X, with the media you attached.",
            "nl": "Posts, antwoorden en reposts die je op X hebt geplaatst, met de media die je hebt toegevoegd."
          },
          "headers": {
            "Date": {"en": "Date", "nl": "Datum en tijd"},
            "Type": {"en": "Type", "nl": "Soort"},
            "Text": {"en": "Text", "nl": "Tekst"},
            "ReplyTo": {"en": "Reply to", "nl": "Antwoord op"},
            "Hashtags": {"en": "Hashtags", "nl": "Hashtags"},
            "Media": {"en": "Media", "nl": "Media"},
            "Likes": {"en": "Likes", "nl": "Likes"},
            "Reposts": {"en": "Reposts", "nl": "Reposts"},
            "Id": {"en": "Post id", "nl": "Post-id"}
          },
          "visualizations": [
            {
              "title": {"en": "Posts over time", "nl": "Posts in de loop van de tijd"},
              "type": "area",
              "group": {
                "column": "Date",
                "dateFormat": "auto",
                "label": {"en": "Date", "nl": "Datum"}
              },
              "values": [
                {"aggregate": "count", "addZeroes": true, "label": {"en": "Number of posts", "nl": "Aantal posts"}}
              ]
            },
            {
              "title": {
                "en": "Most common words in your posts",
                "nl": "Meest voorkomende woorden in je posts"
              },
              "type": "wordcloud",
              "textColumn": "Text",
              "tokenize": true
            }
          ]
        }
    """
    out = pd.DataFrame()
    parts = reader.raw_all(TWEETS_PATTERN)
    if not parts:
        return out
    rows = []
    for part in parts:
        try:
            for entry in _parse_ytd(part.data):
                tweet = entry.get("tweet") if isinstance(entry, dict) else None
                if not isinstance(tweet, dict):
                    continue
                rows.append((
                    _x_date(tweet.get("created_at"), errors),
                    _post_type(tweet),
                    str(tweet.get("full_text") or ""),
                    str(tweet.get("in_reply_to_screen_name") or ""),
                    _hashtags(tweet),
                    _media(tweet),
                    str(tweet.get("favorite_count") or "0"),
                    str(tweet.get("retweet_count") or "0"),
                    str(tweet.get("id_str") or tweet.get("id") or ""),
                ))
        except Exception as e:
            logger.error("Exception caught: %s", e)
            errors[type(e).__name__] += 1
    if not rows:
        return out
    try:
        out = pd.DataFrame(
            rows,
            columns=["Date", "Type", "Text", "ReplyTo", "Hashtags", "Media", "Likes", "Reposts", "Id"],
        )  # pyright: ignore
        out["Text"] = out["Text"].str.replace(eh.EMAIL_PATTERN, "[email]", regex=True)
        out = out.sort_values("Date", ascending=False)
    except Exception as e:
        logger.error("Exception caught: %s", e)
        errors[type(e).__name__] += 1
    return out


def followers_to_df(reader: ZipArchiveReader, errors: Counter) -> pd.DataFrame:
    """Extract the accounts that follow the participant on X.

    Reads ``data/follower.js``; only the link to each account's profile is kept.

    Parameters
    ----------
    reader:
        Archive reader used to load files from the DDP zip.
    errors:
        Mutable counter that accumulates error type counts encountered during
        extraction.  Updated in-place.

    Returns
    -------
    pd.DataFrame
        Columns: ``UserLink``.
        Empty DataFrame when the data is absent or parsing fails.

    Table documentation::

        {
          "summary": "Each row is one account that follows the participant.",
          "source_file": "data/follower.js",
          "columns": {
            "UserLink": "URL link to the follower's X profile."
          }
        }

    Table config::

        {
          "id": "x_followers",
          "title": {"en": "Your followers", "nl": "Je volgers"},
          "description": {
            "en": "Accounts that follow your profile on X.",
            "nl": "Accounts die je profiel op X volgen."
          },
          "headers": {
            "UserLink": {"en": "Link to account", "nl": "Link naar account"}
          }
        }
    """
    return _user_links(reader, "follower", errors)


def following_to_df(reader: ZipArchiveReader, errors: Counter) -> pd.DataFrame:
    """Extract the accounts the participant follows on X.

    Reads ``data/following.js``; only the link to each account's profile is kept.

    Parameters
    ----------
    reader:
        Archive reader used to load files from the DDP zip.
    errors:
        Mutable counter that accumulates error type counts encountered during
        extraction.  Updated in-place.

    Returns
    -------
    pd.DataFrame
        Columns: ``UserLink``.
        Empty DataFrame when the data is absent or parsing fails.

    Table documentation::

        {
          "summary": "Each row is one account the participant follows.",
          "source_file": "data/following.js",
          "columns": {
            "UserLink": "URL link to the followed account's X profile."
          }
        }

    Table config::

        {
          "id": "x_following",
          "title": {"en": "Accounts you follow", "nl": "Accounts die je volgt"},
          "description": {
            "en": "Accounts you are following on X.",
            "nl": "Accounts die je volgt op X."
          },
          "headers": {
            "UserLink": {"en": "Link to account", "nl": "Link naar account"}
          }
        }
    """
    return _user_links(reader, "following", errors)


def blocked_to_df(reader: ZipArchiveReader, errors: Counter) -> pd.DataFrame:
    """Extract the accounts the participant blocked on X.

    Reads ``data/block.js``; only the link to each account's profile is kept.

    Parameters
    ----------
    reader:
        Archive reader used to load files from the DDP zip.
    errors:
        Mutable counter that accumulates error type counts encountered during
        extraction.  Updated in-place.

    Returns
    -------
    pd.DataFrame
        Columns: ``UserLink``.
        Empty DataFrame when the data is absent or parsing fails.

    Table documentation::

        {
          "summary": "Each row is one account the participant blocked.",
          "source_file": "data/block.js",
          "columns": {
            "UserLink": "URL link to the blocked account's X profile."
          }
        }

    Table config::

        {
          "id": "x_blocked",
          "title": {"en": "Accounts you blocked", "nl": "Accounts die je hebt geblokkeerd"},
          "description": {
            "en": "Accounts you have blocked on X.",
            "nl": "Accounts die je op X hebt geblokkeerd."
          },
          "headers": {
            "UserLink": {"en": "Link to account", "nl": "Link naar account"}
          }
        }
    """
    return _user_links(reader, "block", errors)


def muted_to_df(reader: ZipArchiveReader, errors: Counter) -> pd.DataFrame:
    """Extract the accounts the participant muted on X.

    Reads ``data/mute.js``; only the link to each account's profile is kept.

    Parameters
    ----------
    reader:
        Archive reader used to load files from the DDP zip.
    errors:
        Mutable counter that accumulates error type counts encountered during
        extraction.  Updated in-place.

    Returns
    -------
    pd.DataFrame
        Columns: ``UserLink``.
        Empty DataFrame when the data is absent or parsing fails.

    Table documentation::

        {
          "summary": "Each row is one account the participant muted.",
          "source_file": "data/mute.js",
          "columns": {
            "UserLink": "URL link to the muted account's X profile."
          }
        }

    Table config::

        {
          "id": "x_muted",
          "title": {"en": "Accounts you muted", "nl": "Accounts die je hebt gedempt"},
          "description": {
            "en": "Accounts you have muted on X.",
            "nl": "Accounts die je op X hebt gedempt."
          },
          "headers": {
            "UserLink": {"en": "Link to account", "nl": "Link naar account"}
          }
        }
    """
    return _user_links(reader, "mute", errors)


def likes_to_df(reader: ZipArchiveReader, errors: Counter) -> pd.DataFrame:
    """Extract the posts the participant liked on X.

    Reads ``data/like.js`` and any further parts (``like-part1.js``, ...). Email
    addresses in the post text are replaced with ``[email]``.

    Parameters
    ----------
    reader:
        Archive reader used to load files from the DDP zip.
    errors:
        Mutable counter that accumulates error type counts encountered during
        extraction.  Updated in-place.

    Returns
    -------
    pd.DataFrame
        Columns: ``Text``, ``Link``.
        Empty DataFrame when the data is absent or parsing fails.

    Table documentation::

        {
          "summary": "Each row is one post the participant liked.",
          "source_file": "data/like.js (and like-partN.js)",
          "columns": {
            "Text": "Full text of the liked post, with email addresses replaced by [email].",
            "Link": "URL link to the liked post."
          }
        }

    Table config::

        {
          "id": "x_likes",
          "title": {"en": "Posts you liked", "nl": "Posts die je leuk vond"},
          "description": {
            "en": "Posts you have liked on X.",
            "nl": "Posts die je op X leuk hebt gevonden."
          },
          "headers": {
            "Text": {"en": "Text", "nl": "Tekst"},
            "Link": {"en": "Link", "nl": "Link"}
          }
        }
    """
    out = pd.DataFrame()
    try:
        rows = [
            (str(r.get("fullText") or ""), str(r.get("expandedUrl") or ""))
            for r in _entries(reader, "like", errors)
        ]
        if not rows:
            return out
        out = pd.DataFrame(rows, columns=["Text", "Link"])  # pyright: ignore
        out["Text"] = out["Text"].str.replace(eh.EMAIL_PATTERN, "[email]", regex=True)
    except Exception as e:
        logger.error("Exception caught: %s", e)
        errors[type(e).__name__] += 1
    return out


def personalization_to_df(reader: ZipArchiveReader, errors: Counter) -> pd.DataFrame:
    """Extract the interests X assigned to the participant.

    Reads ``p13nData > interests > interests`` from ``data/personalization.js``; the
    inferred gender, age, languages, location history and advertiser lists in the
    same file are not read.

    Parameters
    ----------
    reader:
        Archive reader used to load files from the DDP zip.
    errors:
        Mutable counter that accumulates error type counts encountered during
        extraction.  Updated in-place.

    Returns
    -------
    pd.DataFrame
        Columns: ``Interest``, ``Disabled``.
        Empty DataFrame when the data is absent or parsing fails.

    Table documentation::

        {
          "summary": "Each row is one interest category X uses to personalize the participant's experience.",
          "source_file": "data/personalization.js (p13nData > interests > interests)",
          "columns": {
            "Interest": "Name of the interest category.",
            "Disabled": "Whether the participant disabled this interest for personalization (True/False)."
          }
        }

    Table config::

        {
          "id": "x_personalization",
          "title": {"en": "Your interests", "nl": "Je interesses"},
          "description": {
            "en": "The interests X uses to personalize what you see, and whether you turned each off.",
            "nl": "De interesses die X gebruikt om te bepalen wat je ziet, en of je ze hebt uitgezet."
          },
          "headers": {
            "Interest": {"en": "Interest", "nl": "Interesse"},
            "Disabled": {"en": "Turned off", "nl": "Uitgezet"}
          }
        }
    """
    out = pd.DataFrame()
    try:
        rows = []
        for record in _entries(reader, "personalization", errors):
            interests = record.get("interests")
            items = interests.get("interests") if isinstance(interests, dict) else None
            for item in items if isinstance(items, list) else []:
                if isinstance(item, dict):
                    rows.append((str(item.get("name") or ""), str(bool(item.get("isDisabled")))))
        if rows:
            out = pd.DataFrame(rows, columns=["Interest", "Disabled"])  # pyright: ignore
    except Exception as e:
        logger.error("Exception caught: %s", e)
        errors[type(e).__name__] += 1
    return out


def tweet_headers_to_df(reader: ZipArchiveReader, errors: Counter) -> pd.DataFrame:
    """Extract the metadata of the participant's posts on X.

    Reads ``data/tweet-headers.js`` and any further parts.

    Parameters
    ----------
    reader:
        Archive reader used to load files from the DDP zip.
    errors:
        Mutable counter that accumulates error type counts encountered during
        extraction.  Updated in-place.

    Returns
    -------
    pd.DataFrame
        Columns: ``Created``, ``TweetId``, ``UserId``.
        Empty DataFrame when the data is absent or parsing fails.

    Table documentation::

        {
          "summary": "Each row is the metadata of one post by the participant.",
          "source_file": "data/tweet-headers.js",
          "columns": {
            "Created": "Timestamp of when the post was created.",
            "TweetId": "Unique identifier of the post.",
            "UserId": "Unique identifier of the post's author."
          }
        }

    Table config::

        {
          "id": "x_tweet_headers",
          "title": {"en": "Post metadata", "nl": "Metagegevens van je posts"},
          "description": {
            "en": "When each of your posts was created, with its id and your account id.",
            "nl": "Wanneer elk van je posts is gemaakt, met de id van de post en van je account."
          },
          "headers": {
            "Created": {"en": "Date", "nl": "Datum en tijd"},
            "TweetId": {"en": "Post id", "nl": "Post-id"},
            "UserId": {"en": "Account id", "nl": "Account-id"}
          }
        }
    """
    out = pd.DataFrame()
    try:
        rows = [
            (_x_date(r.get("created_at"), errors), str(r.get("tweet_id") or ""), str(r.get("user_id") or ""))
            for r in _entries(reader, "tweet-headers", errors)
        ]
        if not rows:
            return out
        out = pd.DataFrame(rows, columns=["Created", "TweetId", "UserId"])  # pyright: ignore
        out = out.sort_values("Created", ascending=False)
    except Exception as e:
        logger.error("Exception caught: %s", e)
        errors[type(e).__name__] += 1
    return out


# ---------------------------------------------------------------------------
# Extractor registry & platform info
# ---------------------------------------------------------------------------

#: Mapping from the string names used in x_config.json to actual extractor functions.
EXTRACTOR_REGISTRY: dict[str, Callable[..., pd.DataFrame]] = {
    "account_to_df": account_to_df,
    "tweets_to_df": tweets_to_df,
    "followers_to_df": followers_to_df,
    "following_to_df": following_to_df,
    "blocked_to_df": blocked_to_df,
    "muted_to_df": muted_to_df,
    "likes_to_df": likes_to_df,
    "personalization_to_df": personalization_to_df,
    "tweet_headers_to_df": tweet_headers_to_df,
}


# ---------------------------------------------------------------------------
# Main extraction & flow
# ---------------------------------------------------------------------------

def extraction(x_zip: SeekableBinaryReader, validation) -> ExtractionResult:
    """Extract data from an X DDP zip and return consent-form tables.

    Parameters
    ----------
    x_zip:
        Seekable binary reader over the X DDP zip — the upload adapter itself,
        never a path (ADR-0026).
    validation:
        Validation result object whose ``archive_members`` attribute is passed
        to ``ZipArchiveReader``.
    """
    config = load_port_config(EXTRACTOR_REGISTRY, "x")
    errors: Counter = Counter()
    reader = ZipArchiveReader(x_zip, validation.archive_members, errors)
    return run_extraction(reader, errors, config)


class XFlow(FlowBuilder):
    """Flow implementation for the X data donation study."""

    def __init__(self, session_id: str):
        super().__init__(session_id, "X")

    def validate_file(self, file):
        return validate.validate_zip(DDP_CATEGORIES, file)

    def extract_data(self, file_value, validation):
        return extraction(file_value, validation)


def process(session_id):
    flow = XFlow(session_id)
    return flow.start_flow()

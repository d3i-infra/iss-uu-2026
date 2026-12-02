"""
X (formerly Twitter)

This module contains the X flow of the ISS Jisu 2026 data donation study.

Extracted (see ``additional_data_info.docx``): the account's username and creation
date from ``data/account.js``, and the participant's posts from ``data/tweets.js``
(the posts whose media sit in ``data/tweets_media``). Every other file of the export —
direct messages, email address, phone number, IP addresses — is never read.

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
        "description": "Handles the X (Twitter) archive zip. Reads only data/account.js (username and creation date) and data/tweets*.js (the participant's posts).",
        "time_last_tested": "02-12-2026"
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
        known_files=["account.js", "tweets.js"],
    ),
]

# tweets.js, tweets-part1.js, ... under data/; never deleted-tweets.js or the
# macOS resource forks (__MACOSX/.../._tweets.js) a re-zipped export carries.
TWEETS_PATTERN = r"(^|/)tweets(-part\d+)?\.js$"

X_DATE_FORMAT = "%a %b %d %H:%M:%S %z %Y"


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


# ---------------------------------------------------------------------------
# Extractor registry & platform info
# ---------------------------------------------------------------------------

#: Mapping from the string names used in x_config.json to actual extractor functions.
EXTRACTOR_REGISTRY: dict[str, Callable[..., pd.DataFrame]] = {
    "account_to_df": account_to_df,
    "tweets_to_df": tweets_to_df,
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

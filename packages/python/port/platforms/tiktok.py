"""
TikTok

This module contains the TikTok flow of the ISS Jisu 2026 data donation study.

Extracted (see ``additional_data_info.docx``): the username, the activity summary,
posts (posts, recently deleted posts, stories and reposts), content preferences and
interests, favorite hashtags, screen time settings, blocked accounts, and activity
sessions (login history, IP addresses removed).

Assumptions:
It handles DDPs in the English or Dutch language, either with filetype JSON or a compressed folder with TXT files.
Both formats carry every table. The JSON export is ``user_data_tiktok.json`` (or ``user_data.json``);
any other single ``user_data*.json`` member is accepted too, so a renamed export still opens.
Archive recognition keys off the files the extractors read: any export holding at least one of them is accepted.

Settings are written under the same English names whatever the export's format or language
(``Daily screen time limit``, ``Keyword filters for videos in For You feed``), so tables from
different participants line up.

Timestamps
----------
Every date column is written as ``YYYY-MM-DD HH:MM:SS`` in the reference timezone named by
``extraction_helpers.REFERENCE_TIMEZONE``, so that a date means the same thing here as it
does in every other table of the study.

The two export formats say different amounts about the clock. The txt format names the
zone outright (``Datum: 2026-05-02 10:09:50 UTC``); the json format writes the same moment
bare (``"Date": "2026-05-02 10:09:50"``). Both are read as UTC — stated in the one case,
and in the other resting on TikTok's convention, which the txt export of the same data
corroborates.

Configuration
-------------
The ``extraction`` function is driven by ``port_config.json``.  Generate one with::

    pnpm generate-config tiktok

Each extractor function carries its own table config in a ``Table config::``
JSON block inside its docstring.  The generator reads those blocks and
assembles the JSON file.

Platform info::

    {
        "name": "TikTok",
        "filetypes": ["json", "txt"],
        "languages": ["en", "nl"],
        "description": "Handles DDPs in English and Dutch, in the JSON as well as the TXT format; both carry every table. For the JSON format, user_data_tiktok.json, user_data.json and any other user_data*.json are tried automatically. If you find anything wrong with the data donation flows, please report to datadonation@uu.nl and they will be fixed!",
        "time_last_tested": "2026-12-03, on English and Dutch JSON and TXT exports"
    }
"""

import io
import logging
from collections import Counter
from typing import Any, Callable

import pandas as pd

import port.helpers.extraction_helpers as eh
import port.helpers.port_helpers as ph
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
        id="json_en",
        ddp_filetype=DDPFiletype.JSON,
        language=Language.EN,
        known_files=[
            "user_data.json",
            "user_data_tiktok.json",
        ],
    ),
    DDPCategory(
        id="txt_nl",
        ddp_filetype=DDPFiletype.TXT,
        language=Language.NL,
        known_files=[
            "Samenvatting van activiteit.txt", "Profielinformatie.txt", "Instellingen.txt",
            "Berichten.txt", "Onlangs verwijderde berichten.txt", "Herplaatsingen.txt",
            "Favoriete hashtags.txt", "Blokkeringslijst.txt", "Inloggeschiedenis.txt",
        ],
    ),
    DDPCategory(
        id="txt_en",
        ddp_filetype=DDPFiletype.TXT,
        language=Language.EN,
        known_files=[
            "Activity Summary.txt", "Profile Information.txt", "Settings.txt",
            "Posts.txt", "Recently Deleted Posts.txt", "Reposts.txt",
            "Favourite Hashtags.txt", "Favorite Hashtags.txt", "Block List.txt", "Login History.txt",
        ],
    )
]


# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------

USER_DATA_FILES = ("user_data_tiktok.json", "user_data.json")


def _user_data_member(members: list[str]) -> str | None:
    """The one ``user_data*.json`` member of a renamed JSON export
    (``user_data_tiktok-Dutch.json``), or None when there is none or more than one.
    macOS resource forks (``__MACOSX/``, ``._*``) never count."""
    matches = [
        m for m in members
        if not m.startswith("__MACOSX/")
        and m.rsplit("/", 1)[-1].startswith("user_data")
        and m.endswith(".json")
    ]
    return matches[0] if len(matches) == 1 else None


def _load_user_data(reader: ZipArchiveReader) -> dict:
    """Load the TikTok export root JSON from the DDP zip."""
    fallback = _user_data_member(reader.archive_members)
    for filename in USER_DATA_FILES + ((fallback,) if fallback else ()):
        result = reader.json(filename)
        if result.found and isinstance(result.data, dict) and result.data:
            return result.data
    return {}


def validate_tiktok_zip(archive: SeekableBinaryReader) -> validate.ValidateInput:
    """``validate_zip`` against ``DDP_CATEGORIES``, also accepting a JSON export whose
    ``user_data*.json`` was renamed: its name matches none of the known files."""
    validation = validate.validate_zip(DDP_CATEGORIES, archive)
    if validation.get_status_code_id() != 0 and _user_data_member(validation.archive_members):
        validation.current_ddp_category = DDP_CATEGORIES[0]
        validation.set_current_status_code_by_id(0)
    return validation


def _get(d: dict, *keys: str | list[str]):
    """
    Navigate a nested dict, trying each key in order at each level.
    Accepts multiple variant names per level as a list or single string.
    """
    node = d
    for key in keys:
        if not isinstance(node, dict):
            return None
        if isinstance(key, (list, tuple)):
            for k in key:
                if k in node:
                    node = node[k]
                    break
            else:
                return None
        else:
            node = node.get(key)
    return node


def _get_first(d: dict, *paths: tuple[str | list[str], ...]):
    """Return the first non-None result across multiple candidate paths."""
    for path in paths:
        node = _get(d, *path)
        if node is not None:
            return node
    return None


def _item_get(item: dict, *keys: str):
    """Read the first present key from a record, handling case variants."""
    for key in keys:
        if key in item:
            return item.get(key)
        lower = key.lower()
        if lower in item:
            return item.get(lower)
    return ""


def _item_date(item: dict, errors: Counter, *keys: str) -> str:
    """Read a timestamp from a record and write it in the shared datetime format.

    The two export formats say different amounts about the zone. The txt export names it
    outright — ``Datum: 2026-05-02 10:09:50 UTC`` — while the json export writes the same
    moment bare, as ``"Date": "2026-05-02 10:09:50"``. Both are read as UTC, which the txt
    export confirms and which the json export leaves implicit.

    Defaults to the keys the date is written under, in English and in Dutch; pass *keys*
    where a file uses another name for it."""

    return eh.utc_timestamp_to_datetime_string(
        _item_get(item, *(keys or ("Date", "Datum"))) or "", errors=errors
    )


def _parse_tiktok_txt(data: io.BytesIO) -> dict[str, Any] | list[dict[str, Any]] | None:
    """Read structured TikTok data in txt format and parse it into a 1) flat dictionary, 
    2) list of dictionaries, or 3) nested dictionary, depending on the file structure."""

    lines = data.readlines()
    lines = [line.decode("utf-8") for line in lines]

    # Strip trailing blank lines
    while lines and lines[-1].strip() == "":
        lines.pop()
    
    # Check if file is empty or only contains a line indicating it is empty
    if not lines or (len(lines) == 1 and _is_empty_sentinel(lines[0])):
        return None

    blocks = _split_into_blocks(lines)

    # Need at least one block with key-value pairs to continue
    if not blocks:
        return None

    # 1. Single block case: return a single flat dictionary
    if len(blocks) == 1 and _block_only_kv(blocks[0]):    
        return _parse_kv_block(blocks[0])

    # 2. List of records case: multiple blocks with identical keys should return a list of dictionaries
    if len(blocks) >= 2 and _block_only_kv(blocks[0]) and _block_only_kv(blocks[1]):
        keys_0 = {line.partition(":")[0].strip() for line in blocks[0]}
        keys_1 = {line.partition(":")[0].strip() for line in blocks[1]}
        if keys_0 == keys_1:
            records: list[dict[str, Any]] = [] # Every block with these same keys is a record
            for blk in blocks:
                if _block_only_kv(blk): # Only include blocks with key-value pairs
                    blk_keys = {line.partition(":")[0].strip() for line in blk}
                    if blk_keys == keys_0: # Only include blocks with the same keys as the first two
                        records.append(_parse_kv_block(blk))
                    else: # Keys diverged, fall back to generic parsing
                        break
                else: # Not a key-value block, fall back to generic parsing
                    break
            else:
                return records

    # 3. Other cases: generic (nested) parsing
    # Blocks with a first line without ':' or ending with ':' without a subsequent value 
    # are treated as section headers, opening a nested dictionary that is populated with
    # the key-value pairs in the following lines until the next section header or end 
    # of the block. All other key-value lines are added to the current context, while 
    # other non key-value lines are ignored.
    result: dict[str, Any] = {}
    for block in blocks:
        section_name = None
        start_line = 0
        if (':' not in block[0] or block[0].strip().endswith(":")) and len(block) > 1: # First line is a section header -> make a nested dict for this block
            if ':' in block[1] or _is_empty_sentinel(block[1]): # Only treat as section header if there is content left in this block
                section_name = block[0].strip()
                result[section_name] = {}
                start_line = 1
        for line in block[start_line:]:
            if ':' in line:
                key, _, raw_value = line.partition(":")
                key = key.strip()
                value = _parse_value(raw_value)
                if section_name is not None:
                    result[section_name][key] = value
                else:
                    result[key] = value
            elif len(line.strip()) > 0 and not _is_empty_sentinel(line): # New section header found, starting new nested dict for subsequent key-value pairs
                section_name = line.strip()
                result[section_name] = {}
            else:
                continue #ignore non key-value lines that are not section headers
    return result


def _split_into_blocks(lines: list[str]) -> list[list[str]]:
    """Split a list of lines into *blocks* separated by one or more blank lines.
    Trailing empty blocks are discarded."""
    blocks: list[list[str]] = []
    current: list[str] = []
    for line in lines:
        if line.strip() == "":
            if current:
                blocks.append(current)
                current = []
        else:
            current.append(line)
    if current:
        blocks.append(current)
    return blocks


def _parse_txt_records(data: io.BytesIO) -> list[dict[str, Any]]:
    """Read a TXT file that lists records (posts, logins, ...) as one dict per block.

    Unlike ``_parse_tiktok_txt`` this does not need every block to carry the same keys:
    a record that leaves out a field (a post without a location) must not turn the
    whole list into one merged dict. A sentinel-only file gives no records."""
    lines = [line.decode("utf-8") for line in data.readlines()]
    return [record for record in map(_parse_kv_block, _split_into_blocks(lines)) if record]


def _is_empty_sentinel(line: str) -> bool:
    """Return True if *line* is a known empty-data placeholder."""
    _EMPTY_SENTINELS = {
        "dit gedeelte bevat geen gegevens",
        "er staan geen gegevens in dit gedeelte",
        "je hebt geen informatie over platforms van derden",
        "you have no data in this section",
    }
    return line.strip().lower() in _EMPTY_SENTINELS


def _block_only_kv(block: list[str]) -> bool:
    """Return True when every line looks like 'key: <value>'."""
    return all([':' in line for line in block])


def _parse_kv_block(block: list[str]) -> dict[str, Any]:
    """Parse a block of lines in 'key: value' format into a dictionary, coercing
    values to richer types where possible."""
    result = {}
    for line in block:
        if ":" not in line:
            continue
        key, _, raw_value = line.partition(":") #note that any ':' in the value (e.g. for time) are perserved in raw_value
        key = key.strip()
        value = _parse_value(raw_value)
        result[key] = value
    return result


def _parse_value(raw: str) -> Any:
    """Coerce a raw string value coming from a TXT key-value line into a
    richer Python type where appropriate."""
    s = raw.strip()
    # 1. Empty list literal
    if s == "[]":
        return []
    # 2. Non-empty bracketed list (e.g. "[a, b, c]")
    if s.startswith("[") and s.endswith("]"):
        inner = s[1:-1].strip()
        if inner == "":
            return []
        return [item.strip() for item in inner.split(",")]
    # 3. Null-like sentinels
    if s.lower() in {"n/a", "n.v.t.", "none"}:
        return None
    # 4. Integer
    try:
        return int(s)
    except ValueError:
        pass
    return s


def _find_key(node: Any, key: str) -> Any:
    """Return the value under *key* in the first dict holding it, searching nested
    dicts depth-first. Lists are not descended into: the sections this module looks
    up sit in the export's nested maps, never inside a record list, and skipping the
    lists keeps the search off the (large) watch-history style record arrays."""
    if not isinstance(node, dict):
        return None
    if key in node:
        return node[key]
    for value in node.values():
        found = _find_key(value, key)
        if found is not None:
            return found
    return None


def _first_list(node: Any) -> list | None:
    """Return *node* when it is a list, else the first list value of a dict.
    TikTok wraps each section's records in a single-key map whose key name varies
    between export versions (``VideoList``, ``PostList``, ...)."""
    if isinstance(node, list):
        return node
    if isinstance(node, dict):
        for value in node.values():
            if isinstance(value, list):
                return value
    return None


def _cell(value: Any) -> str:
    """Write a value as one table cell: lists comma-joined, maps as ``key: value``
    pairs, absence as an empty string. ``N/A`` is absence too: the JSON export writes it
    where the TXT parser has already read it as None."""
    if value is None:
        return ""
    if isinstance(value, str) and value.strip().lower() in {"n/a", "n.v.t."}:
        return ""
    if isinstance(value, list):
        return ", ".join(_cell(v) for v in value)
    if isinstance(value, dict):
        return "; ".join(f"{k}: {_cell(v)}" for k, v in value.items())
    return str(value)


def _txt_raw(reader: ZipArchiveReader, validation, nl_names: tuple[str, ...], en_names: tuple[str, ...]) -> io.BytesIO | None:
    """The first TXT file present among the export language's names, or None."""
    if validation.current_ddp_category.language == Language.NL:
        names = nl_names
    elif validation.current_ddp_category.language == Language.EN:
        names = en_names
    else:
        return None
    for name in names:
        data = reader.raw(name)
        if data.found:
            return data.data
    return None


def _txt_parsed(reader: ZipArchiveReader, validation, nl_names: tuple[str, ...], en_names: tuple[str, ...]) -> Any:
    """Parse the TXT file for the export's language, or None when it is absent."""
    data = _txt_raw(reader, validation, nl_names, en_names)
    return None if data is None else _parse_tiktok_txt(data)


def _txt_records(reader: ZipArchiveReader, validation, nl_names: tuple[str, ...], en_names: tuple[str, ...]) -> list[dict[str, Any]]:
    """The records of a TXT record-list file for the export's language, [] when absent."""
    data = _txt_raw(reader, validation, nl_names, en_names)
    return [] if data is None else _parse_txt_records(data)


def _settings_map(reader: ZipArchiveReader, errors: Counter, validation) -> dict:
    """Load ``Settings > SettingsMap`` (JSON) or the parsed ``Settings.txt`` (TXT)."""
    try:
        if validation.current_ddp_category.ddp_filetype == DDPFiletype.JSON:
            settings = _find_key(_load_user_data(reader), "SettingsMap")
        elif validation.current_ddp_category.ddp_filetype == DDPFiletype.TXT:
            settings = _txt_parsed(reader, validation, ("Instellingen.txt",), ("Settings.txt",))
            # The TXT parser keys a section by its header line, colon included
            # ("Content Preferences:"); drop it so both formats share key names.
            if isinstance(settings, dict):
                settings = {str(k).rstrip(":").strip(): v for k, v in settings.items()}
        else:
            return {}
    except Exception as e:
        logger.error("Exception caught: %s", e)
        errors[type(e).__name__] += 1
        return {}
    return settings if isinstance(settings, dict) else {}


# Each setting's name in the tables, with the names it carries in the JSON export and in
# the English and Dutch TXT exports. Listing order is the screen time table's row order.
CONTENT_PREFERENCE_NAMES = [
    ("Video Languages Preferences", ("Video Languages Preferences", "Voorkeuren voor videotalen")),
    ("Keyword filters for videos in For You feed", (
        "Keyword filters for videos in For You feed", "Trefwoordfilters voor video's in de 'Voor jou'-feed")),
    ("Keyword filters for videos in Following feed", (
        "Keyword filters for videos in Following feed", "Trefwoordfilters voor video's in de 'Volgend'-feed")),
]
INTEREST_NAMES = ("Interests", "Interesses")
SCREEN_TIME_NAMES = [
    ("Daily screen time", ("DailyScreenTimeToggleStatus", "Daily screen time", "Dagelijkse schermtijd")),
    ("Daily screen time limit", ("DailyScreenTimeLimit", "Daily screen time limit", "Limiet dagelijkse schermtijd")),
    ("Sleep hours", ("SleepHoursToggleStatus", "Sleep hours", "Slaapuren")),
    ("Sleep hours duration", ("SleepHoursDuration", "Sleep hours duration", "Duur slaapuren")),
    ("Weekly screen time updates", (
        "WeeklyScreenTimeUpdatesToggleStatus", "Weekly screen time updates", "Wekelijkse schermtijdupdates")),
]


def _setting_name(key: Any, names: list[tuple[str, tuple[str, ...]]]) -> str:
    """The table name of a setting key; a key not listed keeps its own name."""
    for name, aliases in names:
        if key in aliases:
            return name
    return str(key)


def _setting_rows(category: str, value: Any) -> list[tuple[str, str, str]]:
    """One row per setting: a map gives one row per key, a list one row per item."""
    if isinstance(value, dict):
        return [
            (category, _setting_name(k, CONTENT_PREFERENCE_NAMES), _cell(v))
            for k, v in value.items() if k not in INTEREST_NAMES
        ]
    if isinstance(value, list):
        return [(category, "", _cell(v)) for v in value]
    if value is None or value == "":
        return []
    return [(category, "", _cell(value))]


def _interests(value: Any) -> list[str]:
    """The selected interests, one per item: the export writes them ``|``-separated
    (``Comedy|Music``), older exports as a list."""
    if isinstance(value, list):
        return [c for c in (_cell(v) for v in value) if c]
    if isinstance(value, str):
        return [part.strip() for part in value.split("|") if part.strip() and _cell(part)]
    return []


# ---------------------------------------------------------------------------
# Extractor functions
# ---------------------------------------------------------------------------

def username_to_df(reader: ZipArchiveReader, errors: Counter, validation) -> pd.DataFrame:
    """Extract the participant's TikTok username.

    Reads ``Profile > Profile Info > ProfileMap > userName`` from the TikTok
    export JSON, or ``Profielinformatie.txt`` / ``Profile Information.txt`` in
    case of a TXT export.

    Parameters
    ----------
    reader:
        Archive reader used to load JSON or TXT files from the DDP zip.
    errors:
        Mutable counter that accumulates error type counts encountered during
        extraction.  Updated in-place.
    validation:
        Validation results for the extracted data used to determine ddp type and language.

    Returns
    -------
    pd.DataFrame
        Columns: ``Username``.
        Empty DataFrame when the data is absent or parsing fails.

    Table documentation::

        {
          "summary": "The participant's TikTok username (one row).",
          "source_file": "user_data_tiktok.json or user_data.json (Profile Info > ProfileMap)",
          "columns": {
            "Username": "The participant's TikTok username."
          }
        }

    Table config::

        {
          "id": "tiktok_username",
          "title": {"en": "Your username", "nl": "Je gebruikersnaam"},
          "description": {
            "en": "Your TikTok username.",
            "nl": "Je TikTok-gebruikersnaam."
          },
          "headers": {
            "Username": {"en": "Username", "nl": "Gebruikersnaam"}
          }
        }
    """
    out = pd.DataFrame()
    try:
        if validation.current_ddp_category.ddp_filetype == DDPFiletype.JSON:
            profile = _get_first(
                _load_user_data(reader),
                (["Profile", "Profile And Settings"], ["Profile Info", "Profile Information"], "ProfileMap"),
            )
            if not isinstance(profile, dict):
                profile = _find_key(_load_user_data(reader), "ProfileMap")
        elif validation.current_ddp_category.ddp_filetype == DDPFiletype.TXT:
            profile = _txt_parsed(reader, validation, ("Profielinformatie.txt",), ("Profile Information.txt",))
        else:
            return out
        if not isinstance(profile, dict):
            return out
        username = _item_get(profile, "userName", "UserName", "Username", "Gebruikersnaam")
        if not isinstance(username, str) or not username.strip():
            return out
        out = pd.DataFrame([(username.strip(),)], columns=["Username"])  # pyright: ignore
    except Exception as e:
        logger.error("Exception caught: %s", e)
        errors[type(e).__name__] += 1
    return out


def activity_summary_to_df(reader: ZipArchiveReader, errors: Counter, validation) -> pd.DataFrame:
    """Extract TikTok activity summary counts.

    Reads ``Activity > Activity Summary > ActivitySummaryMap`` from the TikTok
    export JSON or from ``Samenvatting van activiteit.txt`` or ``Activity Summary.txt``
    in case of a TXT export.

    Parameters
    ----------
    reader:
        Archive reader used to load JSON or TXT files from the DDP zip.
    errors:
        Mutable counter that accumulates error type counts encountered during
        extraction.  Updated in-place.
    validation:
        Validation results for the extracted data used to determine ddp type and language.

    Returns
    -------
    pd.DataFrame
        Columns: ``Metric``, ``Count``.
        Empty DataFrame when the data is absent or parsing fails.

    Table documentation::

        {
          "summary": "Summary counts of TikTok activity measures since account registration, such as the number of videos watched, commented on, and shared.",
          "source_file": "user_data_tiktok.json or user_data.json",
          "columns": {
            "Metric": "Name of the activity metric",
            "Count": "Total count for that metric since account registration."
          }
        }

    Table config::

        {
          "id": "tiktok_activity_summary",
          "title": {
            "en": "Your TikTok activity summary",
            "nl": "Samenvatting van je TikTok-activiteit"
          },
          "description": {
            "en": "Summary counts of videos watched, commented on, and shared since account registration.",
            "nl": "Overzicht van het aantal bekeken, becommentarieerde en gedeelde video's sinds registratie."
          },
          "headers": {
            "Metric": {"en": "Activity", "nl": "Activiteit"},
            "Count": {"en": "Count", "nl": "Aantal"}
          }
        }
    """
    out = pd.DataFrame()
    if validation.current_ddp_category.ddp_filetype == DDPFiletype.JSON:
        data = _load_user_data(reader)
        try:
            summary = _get(
                data,
                ["Activity", "Your Activity"],
                "Activity Summary",
                "ActivitySummaryMap",
            )
            if not isinstance(summary, dict):
                return out
        except Exception as e:
            logger.error("Exception caught: %s", e)
            errors[type(e).__name__] += 1
            return out
    elif validation.current_ddp_category.ddp_filetype == DDPFiletype.TXT:
        if validation.current_ddp_category.language == Language.NL:
            data = reader.raw("Samenvatting van activiteit.txt")
        elif validation.current_ddp_category.language == Language.EN:
            data = reader.raw("Activity Summary.txt")
        else:
            return out
        if not data.found:
            return out
        try:
            summary = _parse_tiktok_txt(data.data)
            # _parse_tiktok_txt() returns None for an empty file; len(None)
            # would raise instead of taking the intended "nothing here" exit.
            if not summary:
                return out
        except Exception as e:
            logger.error("Exception caught: %s", e)
            errors[type(e).__name__] += 1
            return out
    else:
        return out
    try:
        # Guard: the branches above assign `summary` inside a try/except, so an
        # error there can leave it unbound or holding a non-dict. Kept inside
        # this try so an unbound name is still counted, exactly as before.
        if not isinstance(summary, dict):
            return out
        metric_priority = [
            ("Video's die je helemaal hebt bekeken sinds je je account hebt gemaakt", ["videosWatchedToTheEndSinceAccountRegistration", "Videos watched to the end since account registration", "Video's tot het einde bekeken sinds accountregistratie"]),
            ("Video's waarop je hebt gereageerd sinds je je account hebt gemaakt", ["videosCommentedOnSinceAccountRegistration", "commentVideoCount", "Videos commented on since account registration", "Video's waarop is gereageerd sinds accountregistratie"]),
            ("Video's die je hebt gedeeld sinds je je account hebt gemaakt", ["videosSharedSinceAccountRegistration", "sharedVideoCount", "Videos shared since account registration", "Video's gedeeld sinds accountregistratie"]),
        ]
        rows = []
        for label, keys in metric_priority:
            for key in keys:
                if key in summary:
                    rows.append((label, summary[key]))
                    break
        out = pd.DataFrame(rows, columns=["Metric", "Count"])  # pyright: ignore
    except Exception as e:
        logger.error("Exception caught: %s", e)
        errors[type(e).__name__] += 1
    return out


def posts_to_df(reader: ZipArchiveReader, errors: Counter, validation) -> pd.DataFrame:
    """Extract what the participant posted on TikTok.

    Reads ``Post > Posts``, ``Post > Recently Deleted Posts`` and ``Post > Story``
    plus ``Your Activity > Reposts > RepostList`` from the TikTok export JSON, or
    ``Posts.txt``, ``Recently Deleted Posts.txt`` and ``Reposts.txt`` (Dutch:
    ``Berichten.txt``, ``Onlangs verwijderde berichten.txt``, ``Herplaatsingen.txt``)
    from a TXT export, which has no stories.

    Parameters
    ----------
    reader:
        Archive reader used to load JSON files from the DDP zip.
    errors:
        Mutable counter that accumulates error type counts encountered during
        extraction.  Updated in-place.
    validation:
        Validation results for the extracted data used to determine ddp type and language.

    Returns
    -------
    pd.DataFrame
        Columns: ``Date``, ``Type``, ``Title``, ``Link``, ``Likes``, ``WhoCanView``.
        Empty DataFrame when the data is absent or parsing fails.

    Table documentation::

        {
          "summary": "Each row is one post, recently deleted post, story or repost by the participant.",
          "source_file": "user_data_tiktok.json or user_data.json (Post; Your Activity > Reposts), or Posts.txt, Recently Deleted Posts.txt and Reposts.txt",
          "columns": {
            "Date": "Timestamp of when the item was posted or reposted.",
            "Type": "Post, Recently deleted post, Story or Repost.",
            "Title": "Caption of the post, if any.",
            "Link": "URL of the video.",
            "Likes": "Number of likes the post received, if reported.",
            "WhoCanView": "Visibility setting of the post, if reported."
          }
        }

    Table config::

        {
          "id": "tiktok_posts",
          "title": {"en": "Your posts and reposts", "nl": "Je posts en reposts"},
          "description": {
            "en": "Videos and stories you posted, posts you recently deleted, and videos you reposted on TikTok.",
            "nl": "Video's en verhalen die je hebt gepost, posts die je kort geleden hebt verwijderd en video's die je hebt gerepost op TikTok."
          },
          "headers": {
            "Date": {"en": "Date", "nl": "Datum en tijd"},
            "Type": {"en": "Type", "nl": "Soort"},
            "Title": {"en": "Caption", "nl": "Bijschrift"},
            "Link": {"en": "Link", "nl": "URL"},
            "Likes": {"en": "Likes", "nl": "Likes"},
            "WhoCanView": {"en": "Who can view", "nl": "Wie kan het zien"}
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
            }
          ]
        }
    """
    out = pd.DataFrame()
    try:
        sections: list[tuple[str, Any]] = []
        if validation.current_ddp_category.ddp_filetype == DDPFiletype.JSON:
            data = _load_user_data(reader)
            post_root = _get(data, ["Post", "Posts"])
            if isinstance(post_root, dict):
                sections += [
                    ("Post", post_root.get("Posts")),
                    ("Recently deleted post", post_root.get("Recently Deleted Posts")),
                    ("Story", _get_first(post_root, ("Story",), ("Stories",))),
                ]
            reposts = _get_first(data, (["Your Activity", "Activity"], "Reposts", "RepostList"))
            if reposts is None:
                reposts = _find_key(data, "RepostList")
            sections.append(("Repost", reposts))
        elif validation.current_ddp_category.ddp_filetype == DDPFiletype.TXT:
            sections = [
                ("Post", _txt_records(reader, validation, ("Berichten.txt",), ("Posts.txt",))),
                ("Recently deleted post", _txt_records(
                    reader, validation, ("Onlangs verwijderde berichten.txt",), ("Recently Deleted Posts.txt",))),
                ("Repost", _txt_records(reader, validation, ("Herplaatsingen.txt",), ("Reposts.txt",))),
            ]
        else:
            return out

        rows = []
        for kind, node in sections:
            items = _first_list(node)
            if not items:
                continue
            for item in items:
                if not isinstance(item, dict):
                    continue
                rows.append((
                    _item_date(item, errors, "Date", "Datum", "Creation Time", "Aanmaaktijd"),
                    kind,
                    _cell(_item_get(item, "Title", "Description", "Titel")),
                    _item_get(item, "Link", "VideoLink", "Url"),
                    _cell(_item_get(item, "Likes", "LikesCount", "Like(s)")),
                    _cell(_item_get(item, "WhoCanView", "Who can view", "Wie kan dit bekijken")),
                ))
        if not rows:
            return out
        out = pd.DataFrame(rows, columns=["Date", "Type", "Title", "Link", "Likes", "WhoCanView"])  # pyright: ignore
        out = out.sort_values("Date", ascending=False)
    except Exception as e:
        logger.error("Exception caught: %s", e)
        errors[type(e).__name__] += 1
    return out


def content_preferences_to_df(reader: ZipArchiveReader, errors: Counter, validation) -> pd.DataFrame:
    """Extract TikTok content preferences and interests.

    Reads ``Content Preferences`` and ``Interests`` from ``Settings > SettingsMap``
    in the TikTok export JSON, or from ``Instellingen.txt`` / ``Settings.txt``
    in case of a TXT export, where the interests sit inside the content preferences
    section. Setting names are written in English whatever the export's language, and
    each interest is a row of its own.

    Parameters
    ----------
    reader:
        Archive reader used to load JSON or TXT files from the DDP zip.
    errors:
        Mutable counter that accumulates error type counts encountered during
        extraction.  Updated in-place.
    validation:
        Validation results for the extracted data used to determine ddp type and language.

    Returns
    -------
    pd.DataFrame
        Columns: ``Category``, ``Setting``, ``Value``.
        Empty DataFrame when the data is absent or parsing fails.

    Table documentation::

        {
          "summary": "The participant's content preferences (e.g. keyword filters for the For You and Following feeds) and the interests they selected.",
          "source_file": "user_data_tiktok.json or user_data.json (Settings > SettingsMap)",
          "columns": {
            "Category": "Content preferences or Interests.",
            "Setting": "Name of the preference, empty for an interest.",
            "Value": "Value of the preference, or the interest itself."
          }
        }

    Table config::

        {
          "id": "tiktok_content_preferences",
          "title": {"en": "Content preferences and interests", "nl": "Contentvoorkeuren en interesses"},
          "description": {
            "en": "Your content preferences, such as keyword filters for your feeds, and the interests you selected on TikTok.",
            "nl": "Je contentvoorkeuren, zoals trefwoordfilters voor je feeds, en de interesses die je hebt gekozen op TikTok."
          },
          "headers": {
            "Category": {"en": "Category", "nl": "Categorie"},
            "Setting": {"en": "Setting", "nl": "Instelling"},
            "Value": {"en": "Value", "nl": "Waarde"}
          }
        }
    """
    out = pd.DataFrame()
    settings = _settings_map(reader, errors, validation)
    if not settings:
        return out
    try:
        preferences = _item_get(settings, "Content Preferences", "Contentvoorkeuren") or None
        interests = _item_get(settings, *INTEREST_NAMES)
        if not interests and isinstance(preferences, dict):
            interests = _item_get(preferences, *INTEREST_NAMES)
        rows = _setting_rows("Content preferences", preferences)
        rows += [("Interests", "", interest) for interest in _interests(interests)]
        if not rows:
            return out
        out = pd.DataFrame(rows, columns=["Category", "Setting", "Value"])  # pyright: ignore
    except Exception as e:
        logger.error("Exception caught: %s", e)
        errors[type(e).__name__] += 1
    return out


def favorite_hashtags_to_df(reader: ZipArchiveReader, errors: Counter, validation) -> pd.DataFrame:
    """Extract TikTok favorite hashtags.

    Reads ``Likes and Favorites > Favorite Hashtags > FavoriteHashtagList`` from
    the TikTok export JSON, or ``Favourite Hashtags.txt`` / ``Favoriete hashtags.txt``
    from a TXT export (the TXT record keys are unverified: the test exports had none).

    Parameters
    ----------
    reader:
        Archive reader used to load JSON files from the DDP zip.
    errors:
        Mutable counter that accumulates error type counts encountered during
        extraction.  Updated in-place.
    validation:
        Validation results for the extracted data used to determine ddp type and language.

    Returns
    -------
    pd.DataFrame
        Columns: ``Date``, ``Link``.
        Empty DataFrame when the data is absent or parsing fails.

    Table documentation::

        {
          "summary": "Each row is one hashtag the participant saved as a favorite.",
          "source_file": "user_data_tiktok.json or user_data.json (Likes and Favorites > Favorite Hashtags), or Favourite Hashtags.txt",
          "columns": {
            "Date": "Timestamp of when the hashtag was saved.",
            "Link": "Link to the hashtag page."
          }
        }

    Table config::

        {
          "id": "tiktok_favorite_hashtags",
          "title": {"en": "Favorite hashtags", "nl": "Favoriete hashtags"},
          "description": {
            "en": "Hashtags you saved as favorites on TikTok.",
            "nl": "Hashtags die je als favoriet hebt opgeslagen op TikTok."
          },
          "headers": {
            "Date": {"en": "Date", "nl": "Datum en tijd"},
            "Link": {"en": "Hashtag", "nl": "Hashtag"}
          }
        }
    """
    out = pd.DataFrame()
    try:
        if validation.current_ddp_category.ddp_filetype == DDPFiletype.JSON:
            data = _load_user_data(reader)
            items = _get_first(
                data,
                ("Likes and Favorites", "Favorite Hashtags", "FavoriteHashtagList"),
                (["Activity", "Your Activity"], "Favorite Hashtags", "FavoriteHashtagList"),
            )
            if items is None:
                items = _find_key(data, "FavoriteHashtagList")
        elif validation.current_ddp_category.ddp_filetype == DDPFiletype.TXT:
            items = _txt_records(
                reader, validation, ("Favoriete hashtags.txt",), ("Favourite Hashtags.txt", "Favorite Hashtags.txt"))
        else:
            return out
        if not isinstance(items, list) or not items:
            return out
        rows = [
            (_item_date(item, errors), _item_get(item, "Link", "HashtagLink", "Hashtag Link", "Name", "Hashtag Name"))
            for item in items
        ]
        out = pd.DataFrame(rows, columns=["Date", "Link"])  # pyright: ignore
        out = out.sort_values("Date", ascending=False)
    except Exception as e:
        logger.error("Exception caught: %s", e)
        errors[type(e).__name__] += 1
    return out


def screen_time_to_df(reader: ZipArchiveReader, errors: Counter, validation) -> pd.DataFrame:
    """Extract TikTok screen time settings.

    Reads ``ScreenTime`` from ``Settings > SettingsMap`` in the TikTok export
    JSON (a map, or a list holding one), or from ``Instellingen.txt`` /
    ``Settings.txt`` in case of a TXT export, where the screen time settings form an
    unheaded block. Setting names are written in English whatever the export.

    Parameters
    ----------
    reader:
        Archive reader used to load JSON or TXT files from the DDP zip.
    errors:
        Mutable counter that accumulates error type counts encountered during
        extraction.  Updated in-place.
    validation:
        Validation results for the extracted data used to determine ddp type and language.

    Returns
    -------
    pd.DataFrame
        Columns: ``Setting``, ``Value``.
        Empty DataFrame when the data is absent or parsing fails.

    Table documentation::

        {
          "summary": "The participant's screen time settings, such as a daily screen time limit or screen time breaks.",
          "source_file": "user_data_tiktok.json or user_data.json (Settings > SettingsMap > ScreenTime)",
          "columns": {
            "Setting": "Name of the screen time setting.",
            "Value": "Value of the setting."
          }
        }

    Table config::

        {
          "id": "tiktok_screen_time",
          "title": {"en": "Screen time settings", "nl": "Instellingen voor schermtijd"},
          "description": {
            "en": "Your screen time settings on TikTok, such as a daily limit or reminders to take a break.",
            "nl": "Je schermtijdinstellingen op TikTok, zoals een daglimiet of herinneringen om pauze te nemen."
          },
          "headers": {
            "Setting": {"en": "Setting", "nl": "Instelling"},
            "Value": {"en": "Value", "nl": "Waarde"}
          }
        }
    """
    out = pd.DataFrame()
    settings = _settings_map(reader, errors, validation)
    if not settings:
        return out
    try:
        section = _item_get(settings, "ScreenTime", "Screen Time", "Schermtijd")
        values: dict = {}
        for record in section if isinstance(section, list) else [section]:
            if isinstance(record, dict):
                values.update(record)
        # A TXT export writes the screen time settings as an unheaded block, so the
        # parser leaves them at the top level among every other setting: take only
        # the names known to be screen time.
        for _, aliases in SCREEN_TIME_NAMES:
            for alias in aliases:
                if alias in settings and alias not in values:
                    values[alias] = settings[alias]
        rows = []
        for name, aliases in SCREEN_TIME_NAMES:
            present = [alias for alias in aliases if alias in values]
            if present:
                rows.append((name, _cell(values[present[0]])))
        known = {alias for _, aliases in SCREEN_TIME_NAMES for alias in aliases}
        rows += [(str(k), _cell(v)) for k, v in values.items() if k not in known]
        if not rows:
            return out
        out = pd.DataFrame(rows, columns=["Setting", "Value"])  # pyright: ignore
    except Exception as e:
        logger.error("Exception caught: %s", e)
        errors[type(e).__name__] += 1
    return out


def block_list_to_df(reader: ZipArchiveReader, errors: Counter, validation) -> pd.DataFrame:
    """Extract the accounts the participant blocked on TikTok.

    Reads ``Profile And Settings > Block List > BlockList`` from the TikTok
    export JSON, or ``Block List.txt`` / ``Blokkeringslijst.txt`` from a TXT export
    (the TXT record keys are unverified: the test exports had none).

    Parameters
    ----------
    reader:
        Archive reader used to load JSON files from the DDP zip.
    errors:
        Mutable counter that accumulates error type counts encountered during
        extraction.  Updated in-place.
    validation:
        Validation results for the extracted data used to determine ddp type and language.

    Returns
    -------
    pd.DataFrame
        Columns: ``Date``, ``UserName``.
        Empty DataFrame when the data is absent or parsing fails.

    Table documentation::

        {
          "summary": "Each row is one account the participant blocked on TikTok.",
          "source_file": "user_data_tiktok.json or user_data.json (Profile And Settings > Block List), or Block List.txt",
          "columns": {
            "Date": "Timestamp of when the account was blocked.",
            "UserName": "Username of the blocked account."
          }
        }

    Table config::

        {
          "id": "tiktok_block_list",
          "title": {"en": "Accounts you blocked", "nl": "Accounts die je hebt geblokkeerd"},
          "description": {
            "en": "Accounts you have blocked on TikTok.",
            "nl": "Accounts die je hebt geblokkeerd op TikTok."
          },
          "headers": {
            "Date": {"en": "Date", "nl": "Datum en tijd"},
            "UserName": {"en": "Username", "nl": "Gebruikersnaam"}
          }
        }
    """
    out = pd.DataFrame()
    try:
        if validation.current_ddp_category.ddp_filetype == DDPFiletype.JSON:
            data = _load_user_data(reader)
            items = _get_first(
                data,
                (["Profile And Settings", "App Settings", "Profile"], ["Block List", "Blocklist"], "BlockList"),
            )
            if items is None:
                items = _find_key(data, "BlockList")
        elif validation.current_ddp_category.ddp_filetype == DDPFiletype.TXT:
            items = _txt_records(reader, validation, ("Blokkeringslijst.txt",), ("Block List.txt",))
        else:
            return out
        if not isinstance(items, list) or not items:
            return out
        rows = [
            (_item_date(item, errors), _cell(_item_get(item, "UserName", "User Name", "Username", "Gebruikersnaam")))
            for item in items
        ]
        out = pd.DataFrame(rows, columns=["Date", "UserName"])  # pyright: ignore
        out = out.sort_values("Date", ascending=False)
    except Exception as e:
        logger.error("Exception caught: %s", e)
        errors[type(e).__name__] += 1
    return out


def login_history_to_df(reader: ZipArchiveReader, errors: Counter, validation) -> pd.DataFrame:
    """Extract TikTok activity sessions (login history) without IP addresses.

    Reads ``Your Activity > Login History > LoginHistoryList`` from the TikTok
    export JSON, or ``Login History.txt`` / ``Inloggeschiedenis.txt`` from a TXT
    export. The ``IP`` field is never read.

    Parameters
    ----------
    reader:
        Archive reader used to load JSON files from the DDP zip.
    errors:
        Mutable counter that accumulates error type counts encountered during
        extraction.  Updated in-place.
    validation:
        Validation results for the extracted data used to determine ddp type and language.

    Returns
    -------
    pd.DataFrame
        Columns: ``Date``, ``DeviceModel``, ``DeviceSystem``, ``NetworkType``, ``Carrier``.
        Empty DataFrame when the data is absent or parsing fails.

    Table documentation::

        {
          "summary": "Each row is one login (activity session) of the participant. IP addresses are removed.",
          "source_file": "user_data_tiktok.json or user_data.json (Your Activity > Login History), or Login History.txt",
          "columns": {
            "Date": "Timestamp of the login.",
            "DeviceModel": "Device model used.",
            "DeviceSystem": "Operating system of the device.",
            "NetworkType": "Network type (e.g. Wi-Fi, 4G).",
            "Carrier": "Mobile carrier, if any."
          }
        }

    Table config::

        {
          "id": "tiktok_login_history",
          "title": {"en": "Activity sessions", "nl": "Activiteitssessies"},
          "description": {
            "en": "The moments you logged in to TikTok and the device you used. IP addresses are left out.",
            "nl": "De momenten waarop je bent ingelogd op TikTok en het apparaat dat je gebruikte. IP-adressen worden weggelaten."
          },
          "headers": {
            "Date": {"en": "Date", "nl": "Datum en tijd"},
            "DeviceModel": {"en": "Device", "nl": "Apparaat"},
            "DeviceSystem": {"en": "System", "nl": "Systeem"},
            "NetworkType": {"en": "Network", "nl": "Netwerk"},
            "Carrier": {"en": "Carrier", "nl": "Provider"}
          },
          "visualizations": [
            {
              "title": {"en": "Sessions over time", "nl": "Sessies in de loop van de tijd"},
              "type": "area",
              "group": {
                "column": "Date",
                "dateFormat": "auto",
                "label": {"en": "Date", "nl": "Datum"}
              },
              "values": [
                {"aggregate": "count", "addZeroes": true, "label": {"en": "Number of sessions", "nl": "Aantal sessies"}}
              ]
            }
          ]
        }
    """
    out = pd.DataFrame()
    try:
        if validation.current_ddp_category.ddp_filetype == DDPFiletype.JSON:
            data = _load_user_data(reader)
            items = _get_first(data, (["Your Activity", "Activity"], "Login History", "LoginHistoryList"))
            if items is None:
                items = _find_key(data, "LoginHistoryList")
        elif validation.current_ddp_category.ddp_filetype == DDPFiletype.TXT:
            items = _txt_records(reader, validation, ("Inloggeschiedenis.txt",), ("Login History.txt",))
        else:
            return out
        if not isinstance(items, list) or not items:
            return out
        rows = [
            (
                _item_date(item, errors),
                _cell(_item_get(item, "DeviceModel", "Device Model", "Apparaatmodel")),
                _cell(_item_get(item, "DeviceSystem", "Device System", "Apparaatsysteem")),
                _cell(_item_get(item, "NetworkType", "Network Type", "Netwerktype")),
                _cell(_item_get(item, "Carrier", "Provider")),
            )
            for item in items
        ]
        out = pd.DataFrame(rows, columns=["Date", "DeviceModel", "DeviceSystem", "NetworkType", "Carrier"])  # pyright: ignore
        out = out.sort_values("Date", ascending=False)
    except Exception as e:
        logger.error("Exception caught: %s", e)
        errors[type(e).__name__] += 1
    return out


# ---------------------------------------------------------------------------
# Extractor registry & platform info
# ---------------------------------------------------------------------------

#: Mapping from the string names used in port_config.json to actual extractor functions.
EXTRACTOR_REGISTRY: dict[str, Callable[..., pd.DataFrame]] = {
    "username_to_df": username_to_df,
    "activity_summary_to_df": activity_summary_to_df,
    "posts_to_df": posts_to_df,
    "content_preferences_to_df": content_preferences_to_df,
    "favorite_hashtags_to_df": favorite_hashtags_to_df,
    "screen_time_to_df": screen_time_to_df,
    "block_list_to_df": block_list_to_df,
    "login_history_to_df": login_history_to_df,
}


# ---------------------------------------------------------------------------
# Main extraction & flow
# ---------------------------------------------------------------------------

def extraction(tiktok_zip: SeekableBinaryReader, validation) -> ExtractionResult:
    """Extract data from a TikTok DDP zip and return consent-form tables.

    Parameters
    ----------
    tiktok_zip:
        Seekable binary reader over the TikTok DDP zip — the upload
        adapter itself, never a path (ADR-0026).
    validation:
        Validation result object that is passed on to the extractor functions in 
        ``EXTRACTOR_REGISTRY``, and whose ``archive_members`` attribute is passed 
         to ``ZipArchiveReader``.
    """
    config = load_port_config(EXTRACTOR_REGISTRY, "tiktok")
    for table in config: # Pass validation results to determine ddp type and language
        table.extractor_kwargs = {'validation': validation}
    errors: Counter = Counter()
    reader = ZipArchiveReader(tiktok_zip, validation.archive_members, errors)
    return run_extraction(reader, errors, config)


class TikTokFlow(FlowBuilder):
    """Flow implementation for the TikTok data donation study."""

    def __init__(self, session_id: str):
        super().__init__(session_id, "TikTok")

    def generate_file_prompt(self):
        return ph.generate_file_prompt("application/json, application/zip")

    def validate_file(self, file):
        return validate_tiktok_zip(file)

    def extract_data(self, file_value, validation):
        return extraction(file_value, validation)


def process(session_id):
    flow = TikTokFlow(session_id)
    return flow.start_flow()

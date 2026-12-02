"""Integration tests for TikTok extractor functions.

Requires a real TikTok DDP zip at::

    tests/ddp/tiktok_<anything>.zip

Tests skip when no fixture is found — CI runs clean without real data.
"""
import pytest

from extractor_integration_helpers import ExtractorSpec, find_fixture, make_reader
from port.platforms.tiktok import (
    DDP_CATEGORIES, username_to_df, activity_summary_to_df, posts_to_df, content_preferences_to_df,
    favorite_hashtags_to_df, screen_time_to_df, block_list_to_df, login_history_to_df,
)
from port.helpers.validate import ValidateInput, validate_zip
from pathlib import Path

SPECS = [
    ExtractorSpec(name="username_to_df", extractor=username_to_df),
    ExtractorSpec(name="activity_summary_to_df", extractor=activity_summary_to_df),
    ExtractorSpec(name="posts_to_df", extractor=posts_to_df),
    ExtractorSpec(name="content_preferences_to_df", extractor=content_preferences_to_df),
    ExtractorSpec(name="favorite_hashtags_to_df", extractor=favorite_hashtags_to_df),
    ExtractorSpec(name="screen_time_to_df", extractor=screen_time_to_df),
    ExtractorSpec(name="block_list_to_df", extractor=block_list_to_df),
    ExtractorSpec(name="login_history_to_df", extractor=login_history_to_df),
]

@pytest.fixture(scope="module")
def tiktok_reader():
    fixture = find_fixture("tiktok")
    if fixture is None:
        pytest.skip("No tiktok_*.zip fixture found in tests/ddp/")
    validation = validate(fixture, DDP_CATEGORIES)
    for spec in SPECS: #adds the validation object as an argument for the extractor functions
        spec.kwargs = {'validation': validation}
    return make_reader(fixture, DDP_CATEGORIES)

def validate(fixture: Path, ddp_categories: list) -> ValidateInput:
    """Validate *fixture* and return a ``ValidateInput`` to pass on to extractors."""
    validation = validate_zip(ddp_categories, str(fixture))
    return validation

@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.name)
def test_extractor_not_empty(spec, tiktok_reader):
    df = spec.run(tiktok_reader)
    assert not df.empty, (
        f"{spec.name} returned an empty DataFrame — the extractor may have "
        "crashed, found no matching file, or the DDP format changed."
    )

"""Integration tests for X extractor functions.

Requires a real X archive zip at::

    tests/ddp/x_<anything>.zip

Tests skip when no fixture is found — CI runs clean without real data.
"""
import pytest

from extractor_integration_helpers import ExtractorSpec, find_fixture, make_reader
from port.platforms import x
from port.platforms.x import (
    DDP_CATEGORIES,
    account_to_df,
    followers_to_df,
    following_to_df,
    likes_to_df,
    personalization_to_df,
    tweets_to_df,
)

SPECS = [
    ExtractorSpec(name="account_to_df", extractor=account_to_df),
    ExtractorSpec(name="tweets_to_df", extractor=tweets_to_df),
    ExtractorSpec(name="followers_to_df", extractor=followers_to_df),
    ExtractorSpec(name="following_to_df", extractor=following_to_df),
    ExtractorSpec(name="likes_to_df", extractor=likes_to_df),
    ExtractorSpec(name="personalization_to_df", extractor=personalization_to_df),
]
# blocked_to_df and muted_to_df are left out: an account may block or mute no one.


@pytest.fixture(autouse=True)
def _open_window(monkeypatch):
    # The real test export predates the study window (WINDOW_START); this test
    # checks the extractors still read it, not the window.
    monkeypatch.setattr(x, "WINDOW_START", "1970-01-01 00:00:00")


@pytest.fixture(scope="module")
def x_reader():
    fixture = find_fixture("x")
    if fixture is None:
        pytest.skip("No x_*.zip fixture found in tests/ddp/")
    return make_reader(fixture, DDP_CATEGORIES)


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.name)
def test_extractor_not_empty(spec, x_reader):
    df = spec.run(x_reader)
    assert not df.empty, (
        f"{spec.name} returned an empty DataFrame — the extractor may have "
        "crashed, found no matching file, or the DDP format changed."
    )

import pytest

import audio


@pytest.mark.parametrize("message", [
    "ERROR: [Instagram] DfVRSAYoFPf: HTTP Error 429: Too Many Requests",
    "ERROR: [facebook] 1: HTTP Error 403: Forbidden",
    "ERROR: [Instagram] x: Requested content is not available, rate-limit reached or login required",
    "ERROR: Sign in to confirm your age",
    "ERROR: [Instagram] DfVRSAYoFPf: Instagram sent an empty media response",
])
def test_refusals_are_blocked(message):
    assert audio.is_blocked(message)


@pytest.mark.parametrize("message", [
    "ERROR: Unsupported URL: https://example.com/v/14031",
    "ERROR: [facebook] 4031: Unable to extract video data",
])
def test_other_errors_are_not_blocked(message):
    assert not audio.is_blocked(message)

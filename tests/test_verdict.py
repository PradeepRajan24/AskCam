import pytest

from pod.tracks import to_verdict


@pytest.mark.parametrize("reply,verdict", [
    ("Yes", "yes"), ("no.", "no"), ("Yes, probably", "cant_tell"), ("", "cant_tell"), ("unsure", "cant_tell"),
])
def test_unclear_reply_is_cant_tell(reply, verdict):
    assert to_verdict(reply) == verdict

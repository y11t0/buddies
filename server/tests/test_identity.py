import pytest

from buddies.core.identity import hash_token, new_token, normalize_remote


@pytest.mark.parametrize(
    "remote",
    [
        "git@github.com:acme/shop.git",
        "https://github.com/acme/shop.git",
        "https://github.com/acme/shop",
        "https://someone@GitHub.com/acme/shop/",
        "ssh://git@github.com:22/acme/shop.git",
        "github.com/acme/shop",
    ],
)
def test_every_spelling_of_a_remote_is_one_repo(remote: str) -> None:
    assert normalize_remote(remote) == "github.com/acme/shop"


def test_nested_groups_are_kept() -> None:
    assert normalize_remote("git@gitlab.com:acme/platform/shop.git") == "gitlab.com/acme/platform/shop"


@pytest.mark.parametrize("remote", ["", "shop", "github.com/"])
def test_text_that_is_not_a_remote_is_rejected(remote: str) -> None:
    with pytest.raises(ValueError):
        normalize_remote(remote)


def test_tokens_are_unique_and_hash_the_same_way_every_time() -> None:
    first, second = new_token(), new_token()
    assert first != second
    assert hash_token(first) == hash_token(first) != hash_token(second)

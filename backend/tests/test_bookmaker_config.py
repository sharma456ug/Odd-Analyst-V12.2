import pytest

from app.bookmaker_config import secret_prefix, validate_bookmaker_url


def test_provider_secret_prefix_is_namespaced():
    assert secret_prefix("betika_ug") == "BOOKMAKER_BETIKA_UG"


@pytest.mark.parametrize("provider", ["../secret", "A", "bad provider", "x" * 49])
def test_invalid_provider_id_rejected(provider):
    with pytest.raises(ValueError):
        secret_prefix(provider)


@pytest.mark.parametrize("url", [
    "http://bookmaker.example",
    "https://user:pass@bookmaker.example",
    "https://localhost",
    "https://127.0.0.1",
    "https://bookmaker.example:8443",
    "https://bookmaker.example/?x=1",
])
def test_unsafe_bookmaker_url_rejected(url):
    with pytest.raises(ValueError):
        validate_bookmaker_url(url)


def test_https_bookmaker_url_normalized():
    assert validate_bookmaker_url("https://bookmaker.example/") == "https://bookmaker.example"

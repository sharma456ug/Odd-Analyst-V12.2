import pytest

from app.playwright_provider import (
    PlaywrightProviderConfig,
    PlaywrightReadOnlySession,
    ProviderAccessError,
    load_provider_config,
)


def config(**overrides):
    values = {
        "provider_id": "licensed_bookmaker",
        "allowed_hosts": ("odds.example",),
        "access_permitted": True,
    }
    values.update(overrides)
    return PlaywrightProviderConfig(**values)


def test_accepts_only_explicit_https_allowlisted_host():
    session = PlaywrightReadOnlySession(config())
    assert session.validate_target("https://odds.example/markets") == "https://odds.example/markets"
    with pytest.raises(ProviderAccessError):
        session.validate_target("http://odds.example/markets")
    with pytest.raises(ProviderAccessError):
        session.validate_target("https://other.example/markets")


def test_rejects_unapproved_provider_and_betpawa():
    with pytest.raises(ProviderAccessError):
        PlaywrightReadOnlySession(config(access_permitted=False))
    with pytest.raises(ProviderAccessError):
        PlaywrightReadOnlySession(config(provider_id="betpawa_ug"))


def test_rejects_credentials_custom_ports_and_invalid_timeout():
    session = PlaywrightReadOnlySession(config())
    for url in (
        "https://user:pass@odds.example/markets",
        "https://odds.example:8443/markets",
        "https://odds.example:bad/markets",
    ):
        with pytest.raises(ProviderAccessError):
            session.validate_target(url)
    with pytest.raises(ProviderAccessError):
        PlaywrightReadOnlySession(config(timeout_ms=100))


def test_page_budget_is_bounded():
    with pytest.raises(ProviderAccessError):
        PlaywrightReadOnlySession(config(max_pages=11))


def test_load_provider_config_reads_allowlist_and_limits_without_secrets():
    config = load_provider_config("licensed_bookmaker", {
        "BOOKMAKER_LICENSED_BOOKMAKER_ALLOWED_HOSTS": "odds.example, api.odds.example",
        "BOOKMAKER_LICENSED_BOOKMAKER_ACCESS_APPROVED": "true",
        "PLAYWRIGHT_HEADLESS": "false",
        "PLAYWRIGHT_TIMEOUT_MS": "12000",
        "PLAYWRIGHT_MAX_PAGES": "4",
    })
    assert config.allowed_hosts == ("odds.example", "api.odds.example")
    assert config.access_permitted is True
    assert config.headless is False
    assert config.timeout_ms == 12000
    assert config.max_pages == 4


def test_load_provider_config_fails_closed_without_allowlist_or_bad_limits():
    with pytest.raises(ProviderAccessError, match="allowlist"):
        load_provider_config("licensed_bookmaker", {})
    with pytest.raises(ProviderAccessError, match="integers"):
        load_provider_config("licensed_bookmaker", {
            "BOOKMAKER_LICENSED_BOOKMAKER_ALLOWED_HOSTS": "odds.example",
            "PLAYWRIGHT_MAX_PAGES": "many",
        })

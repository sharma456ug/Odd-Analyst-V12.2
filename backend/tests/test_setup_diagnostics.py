from app import setup_diagnostics as diagnostics

class FakeResponse:
    status_code = 200
    def json(self):
        return {"cost": 0, "remaining": 50000}

class FakeClient:
    def __init__(self):
        self.calls = []
    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return FakeResponse()

def test_oddsrelay_preflight_uses_free_quote_and_never_prints_key(monkeypatch):
    monkeypatch.setenv("ODDSRELAY_KEY", "secret-test-key")
    monkeypatch.setenv("ODDSRELAY_REGION", "ug")
    monkeypatch.setenv("ODDSRELAY_PREFLIGHT_APPROVED", "true")
    client = FakeClient()
    result = diagnostics.quote_oddsrelay(client)
    assert result["authenticated"] is True
    assert result["authorized"] is True
    assert result["quoted_cost"] == 0
    assert result["data_board_requested"] is False
    assert client.calls[0][1]["params"]["quote"] == "true"
    assert client.calls[0][1]["headers"]["Authorization"] == "Bearer secret-test-key"

def test_oddsrelay_preflight_skips_when_key_is_missing(monkeypatch):
    monkeypatch.delenv("ODDSRELAY_KEY", raising=False)
    result = diagnostics.quote_oddsrelay(FakeClient())
    assert result == {"configured": False, "authenticated": False, "authorized": False, "quote_checked": False}

def test_football_data_preflight_reports_missing_token(monkeypatch):
    monkeypatch.delenv("FOOTBALL_DATA_TOKEN", raising=False)
    result = diagnostics.check_football_data(FakeClient())
    assert result == {"configured": False, "authenticated": False}


def test_oddsrelay_trial_quote_requires_explicit_opt_in(monkeypatch):
    monkeypatch.setenv("ODDSRELAY_KEY", "secret-test-key")
    monkeypatch.delenv("ODDSRELAY_PREFLIGHT_APPROVED", raising=False)
    client = FakeClient()
    result = diagnostics.quote_oddsrelay(client)
    assert result["configured"] is True
    assert result["quote_checked"] is False
    assert result["reason"] == "explicit_approval_required_trial_starts"
    assert client.calls == []

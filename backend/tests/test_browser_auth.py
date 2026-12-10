from fastapi import FastAPI, Header, HTTPException
from fastapi.testclient import TestClient
import pytest
from app.browser_auth import install_browser_session_auth, hash_password

@pytest.fixture
def browser_client(monkeypatch):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("SNIPER_WEB_ORIGIN", "http://testserver")
    monkeypatch.setenv("SNIPER_SESSION_SECRET", "s" * 48)
    monkeypatch.setenv("SNIPER_WEB_PASSWORD_HASH", hash_password("a-very-long-test-password"))
    app = FastAPI()
    install_browser_session_auth(app, api_token_provider=lambda: "server-api-secret")
    @app.get("/api/v1/private")
    def private(authorization: str | None = Header(default=None)):
        if authorization != "Bearer server-api-secret":
            raise HTTPException(status_code=401, detail="Unauthorized")
        return {"ok": True}
    @app.post("/api/v1/private")
    def mutate(authorization: str | None = Header(default=None)):
        if authorization != "Bearer server-api-secret":
            raise HTTPException(status_code=401, detail="Unauthorized")
        return {"changed": True}
    return TestClient(app)

def test_login_issues_http_only_session_and_csrf(browser_client):
    response = browser_client.post("/auth/login", headers={"Origin": "http://testserver"}, json={"password": "a-very-long-test-password"})
    assert response.status_code == 200
    assert response.json()["authenticated"] is True
    assert response.json()["csrf_token"]
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "sniper_session=" in cookie

def test_session_cookie_is_translated_server_side(browser_client):
    login = browser_client.post("/auth/login", headers={"Origin": "http://testserver"}, json={"password": "a-very-long-test-password"})
    assert login.status_code == 200
    response = browser_client.get("/api/v1/private")
    assert response.status_code == 200 and response.json() == {"ok": True}

def test_mutation_requires_csrf_token(browser_client):
    login = browser_client.post("/auth/login", headers={"Origin": "http://testserver"}, json={"password": "a-very-long-test-password"})
    assert login.status_code == 200
    assert browser_client.post("/api/v1/private").status_code == 403
    response = browser_client.post("/api/v1/private", headers={"Origin": "http://testserver", "X-CSRF-Token": login.json()["csrf_token"]})
    assert response.status_code == 200

def test_login_rejects_cross_origin(browser_client):
    response = browser_client.post("/auth/login", headers={"Origin": "https://attacker.example"}, json={"password": "a-very-long-test-password"})
    assert response.status_code == 403

def test_login_rejects_wrong_password(browser_client):
    response = browser_client.post("/auth/login", headers={"Origin": "http://testserver"}, json={"password": "incorrect-password"})
    assert response.status_code == 401

def test_invalid_or_missing_session_does_not_authorize(browser_client):
    assert browser_client.get("/api/v1/private").status_code == 401

def test_csrf_endpoint_returns_token_without_caching(browser_client):
    browser_client.post("/auth/login", headers={"Origin": "http://testserver"}, json={"password": "a-very-long-test-password"})
    response = browser_client.get("/auth/csrf")
    assert response.status_code == 200 and response.json()["csrf_token"]
    assert response.headers["cache-control"] == "no-store"

def test_logout_expires_cookie(browser_client):
    login = browser_client.post("/auth/login", headers={"Origin": "http://testserver"}, json={"password": "a-very-long-test-password"})
    response = browser_client.post("/auth/logout", headers={"Origin": "http://testserver", "X-CSRF-Token": login.json()["csrf_token"]})
    assert response.status_code == 200 and response.json()["authenticated"] is False


def test_login_rejects_host_mismatch(browser_client):
    response = browser_client.post(
        "/auth/login",
        headers={"Origin": "http://testserver", "Host": "attacker.example"},
        json={"password": "a-very-long-test-password"},
    )
    assert response.status_code == 403

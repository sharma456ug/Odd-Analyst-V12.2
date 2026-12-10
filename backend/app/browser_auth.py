"""Same-origin browser session bridge; API credentials remain server-side."""
from __future__ import annotations
import base64, hashlib, hmac, json, os, secrets, time
from collections import defaultdict, deque
from typing import Callable
from urllib.parse import urlsplit
from fastapi import APIRouter, FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from starlette.responses import JSONResponse

COOKIE_NAME = "sniper_session"
SESSION_TTL_SECONDS = 1800
PBKDF2_ITERATIONS = 310_000
_LOGIN_FAILURES: dict[str, deque[float]] = defaultdict(deque)

def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")

def _unb64(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))

def hash_password(password: str, *, salt: bytes | None = None) -> str:
    if not isinstance(password, str) or len(password) < 14 or len(password) > 1024:
        raise ValueError("Password must contain 14–1024 characters.")
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PBKDF2_ITERATIONS)
    return "pbkdf2_sha256$" + str(PBKDF2_ITERATIONS) + "$" + _b64(salt) + "$" + _b64(digest)

def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, rounds, salt_text, digest_text = encoded.split("$", 3)
        iterations = int(rounds)
        if algorithm != "pbkdf2_sha256" or not 100_000 <= iterations <= 2_000_000:
            return False
        salt, expected = _unb64(salt_text), _unb64(digest_text)
        if len(salt) < 16 or len(expected) != 32:
            return False
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError, UnicodeError):
        return False

def _session_secret() -> bytes:
    secret = os.getenv("SNIPER_SESSION_SECRET", "")
    if len(secret.encode()) < 32:
        raise RuntimeError("SNIPER_SESSION_SECRET must contain at least 32 bytes")
    return secret.encode()

def _configured_origin() -> str:
    origin = os.getenv("SNIPER_WEB_ORIGIN", "").strip()
    parsed = urlsplit(origin)
    local = os.getenv("APP_ENV", "production") != "production" and parsed.hostname in {
        "localhost", "127.0.0.1", "testserver"
    }
    allowed = {"https", "http"} if local else {"https"}
    try:
        parsed.port
    except ValueError as exc:
        raise RuntimeError("SNIPER_WEB_ORIGIN contains an invalid port") from exc
    if not origin or parsed.scheme not in allowed or not parsed.netloc or parsed.username or parsed.password or parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        raise RuntimeError("SNIPER_WEB_ORIGIN must be an exact HTTPS origin")
    return f"{parsed.scheme}://{parsed.netloc}"

def _require_origin(request: Request) -> None:
    try:
        expected = _configured_origin()
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if request.headers.get("origin") != expected or request.headers.get("host") != urlsplit(expected).netloc:
        raise HTTPException(status_code=403, detail="Request origin or host is not allowed")
    fetch_site = request.headers.get("sec-fetch-site")
    if fetch_site and fetch_site not in {"same-origin", "none"}:
        raise HTTPException(status_code=403, detail="Cross-site request is blocked")

def _make_session(secret: bytes) -> str:
    payload = json.dumps(
        {"exp": int(time.time()) + SESSION_TTL_SECONDS, "nonce": _b64(secrets.token_bytes(16))},
        separators=(",", ":"), sort_keys=True
    ).encode()
    encoded = _b64(payload)
    signature = _b64(hmac.new(secret, encoded.encode("ascii"), hashlib.sha256).digest())
    return encoded + "." + signature

def _valid_session(token: str | None, secret: bytes) -> bool:
    if not token or len(token) > 1024 or token.count(".") != 1:
        return False
    encoded, signature = token.split(".", 1)
    expected = _b64(hmac.new(secret, encoded.encode("ascii"), hashlib.sha256).digest())
    if not hmac.compare_digest(signature, expected):
        return False
    try:
        payload = json.loads(_unb64(encoded))
        expiry, nonce = payload.get("exp"), payload.get("nonce")
        return isinstance(expiry, int) and expiry > int(time.time()) and expiry <= int(time.time()) + SESSION_TTL_SECONDS + 60 and isinstance(nonce, str) and len(nonce) >= 16
    except (ValueError, TypeError, UnicodeError):
        return False

def _csrf_for(token: str, secret: bytes) -> str:
    return _b64(hmac.new(secret, b"csrf:" + token.encode("ascii"), hashlib.sha256).digest())

def _valid_csrf(token: str, supplied: str | None, secret: bytes) -> bool:
    return bool(supplied) and len(supplied) <= 256 and hmac.compare_digest(_csrf_for(token, secret), supplied)

class LoginPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: str = Field(min_length=1, max_length=1024)

def install_browser_session_auth(app: FastAPI, *, api_token_provider: Callable[[], str]) -> None:
    router = APIRouter()
    secure_cookie = os.getenv("APP_ENV", "production") == "production"

    def check_rate_limit(request: Request) -> str:
        ip = request.client.host if request.client else "unknown"
        now = time.monotonic()
        attempts = _LOGIN_FAILURES[ip]
        while attempts and now - attempts[0] > 900:
            attempts.popleft()
        if len(attempts) >= 5:
            raise HTTPException(status_code=429, detail="Too many login attempts")
        return ip

    @router.post("/auth/login")
    def login(payload: LoginPayload, request: Request, response: Response):
        _require_origin(request)
        if not api_token_provider():
            raise HTTPException(status_code=503, detail="Backend API token is not configured")
        password_hash = os.getenv("SNIPER_WEB_PASSWORD_HASH", "")
        if not password_hash:
            raise HTTPException(status_code=503, detail="Browser login is not configured")
        try:
            secret = _session_secret()
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        ip = check_rate_limit(request)
        if not verify_password(payload.password, password_hash):
            _LOGIN_FAILURES[ip].append(time.monotonic())
            raise HTTPException(status_code=401, detail="Invalid credentials")
        _LOGIN_FAILURES.pop(ip, None)
        token = _make_session(secret)
        response.set_cookie(COOKIE_NAME, token, max_age=SESSION_TTL_SECONDS, httponly=True,
                            secure=secure_cookie, samesite="lax", path="/")
        response.headers["Cache-Control"] = "no-store"
        response.headers["Pragma"] = "no-cache"
        return {"authenticated": True, "csrf_token": _csrf_for(token, secret), "expires_in": SESSION_TTL_SECONDS}

    @router.get("/auth/csrf")
    def csrf(request: Request):
        token = request.cookies.get(COOKIE_NAME)
        try:
            secret = _session_secret()
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        if not _valid_session(token, secret):
            raise HTTPException(status_code=401, detail="Authentication required")
        return JSONResponse({"csrf_token": _csrf_for(token, secret)}, headers={"Cache-Control": "no-store"})

    @router.post("/auth/logout")
    def logout(request: Request, response: Response):
        _require_origin(request)
        token = request.cookies.get(COOKIE_NAME)
        try:
            secret = _session_secret()
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        if not _valid_session(token, secret) or not _valid_csrf(token or "", request.headers.get("x-csrf-token"), secret):
            raise HTTPException(status_code=403, detail="Valid session and CSRF token required")
        response.delete_cookie(COOKIE_NAME, path="/", httponly=True, secure=secure_cookie, samesite="lax")
        return {"authenticated": False}

    app.include_router(router)

    @app.middleware("http")
    async def browser_session_to_api_auth(request: Request, call_next):
        path = request.url.path
        if (path == "/api/v1" or path.startswith("/api/v1/")) and not request.headers.get("authorization"):
            token = request.cookies.get(COOKIE_NAME)
            if token:
                try:
                    secret = _session_secret()
                except RuntimeError:
                    secret = b""
                valid = bool(secret) and _valid_session(token, secret)
                safe = request.method.upper() in {"GET", "HEAD", "OPTIONS"}
                if valid and not safe:
                    try:
                        _require_origin(request)
                    except HTTPException:
                        return JSONResponse({"detail": "Request origin is not allowed"}, status_code=403)
                    if not _valid_csrf(token, request.headers.get("x-csrf-token"), secret):
                        return JSONResponse({"detail": "Valid CSRF token required"}, status_code=403)
                if valid and safe:
                    fetch_site = request.headers.get("sec-fetch-site")
                    if fetch_site and fetch_site not in {"same-origin", "none"}:
                        return JSONResponse({"detail": "Cross-site request is blocked"}, status_code=403)
                    if request.headers.get("origin"):
                        try:
                            _require_origin(request)
                        except HTTPException:
                            return JSONResponse({"detail": "Request origin is not allowed"}, status_code=403)
                api_token = api_token_provider()
                if valid and api_token:
                    headers = [(k, v) for k, v in request.scope["headers"] if k.lower() != b"authorization"]
                    headers.append((b"authorization", f"Bearer {api_token}".encode("latin-1")))
                    request.scope["headers"] = headers
        return await call_next(request)

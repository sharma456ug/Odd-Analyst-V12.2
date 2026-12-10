"""Bookmaker configuration safety helpers."""
from __future__ import annotations

import re
from urllib.parse import urlparse


def secret_prefix(provider_id: str) -> str:
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{1,47}", provider_id):
        raise ValueError("invalid provider id")
    return "BOOKMAKER_" + re.sub(r"[^A-Z0-9]", "_", provider_id.upper())


def validate_bookmaker_url(value: str) -> str:
    parsed = urlparse(value)
    if (
        parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
        or parsed.query or parsed.fragment or parsed.port not in (None, 443)
        or parsed.hostname.lower() in {"localhost", "127.0.0.1", "::1"}
    ):
        raise ValueError("bookmaker URL must be a public HTTPS origin")
    return value.rstrip("/")

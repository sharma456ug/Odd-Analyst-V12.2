"""Provider-neutral Playwright session for explicitly permitted, read-only sources.

No provider selectors, credentials, login automation, or site-specific scraping live
here. Provider adapters must supply a reviewed host allowlist and extraction logic.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
import os
from typing import Any
from urllib.parse import urlparse


class ProviderAccessError(RuntimeError):
    """Raised when browser collection is not authorized or safely configured."""


@dataclass(frozen=True)
class PlaywrightProviderConfig:
    provider_id: str
    allowed_hosts: tuple[str, ...]
    access_permitted: bool
    headless: bool = True
    timeout_ms: int = 15_000
    max_pages: int = 10


def load_provider_config(
    provider_id: str,
    environ: dict[str, str] | None = None,
) -> PlaywrightProviderConfig:
    """Load non-secret Playwright settings from the worker environment."""
    env = os.environ if environ is None else environ
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{1,47}", provider_id):
        raise ProviderAccessError("invalid provider identifier")
    prefix = "BOOKMAKER_" + re.sub(r"[^A-Z0-9]", "_", provider_id.upper())
    hosts = tuple(
        host.strip().lower()
        for host in env.get(prefix + "_ALLOWED_HOSTS", "").split(",")
        if host.strip()
    )
    if not hosts:
        raise ProviderAccessError("provider host allowlist is not configured")
    try:
        timeout_ms = int(env.get("PLAYWRIGHT_TIMEOUT_MS", "15000"))
        max_pages = int(env.get("PLAYWRIGHT_MAX_PAGES", "10"))
    except ValueError as exc:
        raise ProviderAccessError("Playwright limits must be valid integers") from exc
    headless_value = env.get("PLAYWRIGHT_HEADLESS", "true").lower()
    if headless_value not in {"true", "false"}:
        raise ProviderAccessError("PLAYWRIGHT_HEADLESS must be true or false")
    return PlaywrightProviderConfig(
        provider_id=provider_id,
        allowed_hosts=hosts,
        access_permitted=env.get(prefix + "_ACCESS_APPROVED", "false").lower() == "true",
        headless=headless_value == "true",
        timeout_ms=timeout_ms,
        max_pages=max_pages,
    )


class PlaywrightReadOnlySession:
    """Bounded Playwright browser session restricted to HTTPS GET requests."""

    def __init__(self, config: PlaywrightProviderConfig) -> None:
        self.config = config
        self._playwright: Any = None
        self._browser: Any = None
        self._context: Any = None
        self._page: Any = None
        self._pages_opened = 0
        self._validate_config()

    def _validate_config(self) -> None:
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{1,47}", self.config.provider_id):
            raise ProviderAccessError("invalid provider identifier")
        if self.config.provider_id == "betpawa_ug":
            raise ProviderAccessError(
                "BetPawa automated browser access is disabled pending written authorization"
            )
        if not self.config.access_permitted:
            raise ProviderAccessError("provider access has not been approved")
        if not self.config.allowed_hosts or len(self.config.allowed_hosts) > 20:
            raise ProviderAccessError("a bounded host allowlist is required")
        for host in self.config.allowed_hosts:
            if not isinstance(host, str) or not re.fullmatch(
                r"[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?", host.lower()
            ):
                raise ProviderAccessError("invalid allowed host")
        if not 1_000 <= self.config.timeout_ms <= 60_000:
            raise ProviderAccessError("timeout_ms must be between 1000 and 60000")
        if not 1 <= self.config.max_pages <= 10:
            raise ProviderAccessError("max_pages must be between 1 and 10")

    def validate_target(self, url: str) -> str:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        try:
            valid_port = parsed.port in (None, 443)
        except ValueError:
            valid_port = False
        if (
            parsed.scheme != "https"
            or not host
            or parsed.username
            or parsed.password
            or not valid_port
            or host not in {item.lower() for item in self.config.allowed_hosts}
        ):
            raise ProviderAccessError("target must be HTTPS on an explicitly allowed host")
        return url

    async def __aenter__(self) -> "PlaywrightReadOnlySession":
        try:
            from playwright.async_api import async_playwright
        except ImportError as exc:
            raise ProviderAccessError(
                "Playwright is not installed in this runtime"
            ) from exc

        self._playwright = await async_playwright().start()
        try:
            self._browser = await self._playwright.chromium.launch(
                headless=self.config.headless
            )
            self._context = await self._browser.new_context(
                accept_downloads=False,
                service_workers="block",
            )
            await self._context.route("**/*", self._guard_request)
            self._page = await self._context.new_page()
            self._page.set_default_timeout(self.config.timeout_ms)
            return self
        except Exception:
            await self.close()
            raise

    async def _guard_request(self, route: Any) -> None:
        request = route.request
        try:
            self.validate_target(request.url)
            if request.method.upper() != "GET":
                await route.abort()
                return
        except ProviderAccessError:
            await route.abort()
            return
        await route.continue_()

    async def open(self, url: str) -> Any:
        if self._page is None:
            raise ProviderAccessError("browser session is not open")
        target = self.validate_target(url)
        if self._pages_opened >= self.config.max_pages:
            raise ProviderAccessError("page budget exhausted")
        self._pages_opened += 1
        response = await self._page.goto(
            target,
            wait_until="domcontentloaded",
            timeout=self.config.timeout_ms,
        )
        if response is not None and response.status >= 400:
            raise ProviderAccessError(f"provider returned HTTP {response.status}")
        return self._page

    async def close(self) -> None:
        if self._context is not None:
            await self._context.close()
            self._context = None
        if self._browser is not None:
            await self._browser.close()
            self._browser = None
        if self._playwright is not None:
            await self._playwright.stop()
            self._playwright = None

    async def __aexit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        await self.close()

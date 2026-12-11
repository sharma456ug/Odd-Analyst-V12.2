# Playwright provider adapter contract

Playwright remains the browser automation technology for provider integrations. The shared runtime is provider-neutral and intentionally contains no bookmaker-specific selectors, credentials, login flows, or page scraping.

`backend/app/playwright_provider.py` provides:
- explicit provider approval and exact HTTPS host allowlisting;
- a bounded page budget and timeout;
- browser context with downloads disabled and service workers blocked;
- request guard that allows only GET requests to allowlisted hosts;
- deterministic cleanup of browser resources;
- no CAPTCHA, MFA, bot-detection, geo-control, or access-control bypass logic.

BetPawa's provider ID is explicitly blocked in this shared runtime pending written authorization. The generic Playwright engine remains available for other providers after their automated-access permission is confirmed and a provider adapter is reviewed. Credentials, if a permitted provider requires them, must be injected server-side by a separate secret manager; they are not accepted by this browser session object.

The optional dependency is declared in `backend/requirements-browser.txt`. Install it only in the dedicated worker environment with `pip install -r backend/requirements-browser.txt`, then provision Chromium there with `python -m playwright install chromium`. Do not add it to the API runtime image or launch browsers from API request handlers. The collector must remain disabled by default and use a single bounded worker with conservative polling.

Tests cover allowlisting, HTTPS-only targets, provider approval, BetPawa blocking, custom-port rejection, timeout bounds and page-budget bounds. These tests do not claim a live bookmaker connection.

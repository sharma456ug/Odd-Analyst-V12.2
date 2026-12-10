# Secure Command Centre host bridge

## Why this is a separate integration boundary

The Command Centre modules accept an injected `apiFetch` function. They do not read,
store, or transmit `SNIPER_API_TOKEN`. The static GitHub Pages origin cannot safely
hold a server secret, and the current FastAPI API authenticates with a bearer token.
Embedding that token in `index.html`, local storage, or browser JavaScript is prohibited.

## Browser-side contract

`frontend/same-origin-api-bridge.js` provides a narrow browser adapter:

- accepts only relative `/api/v1/` routes on the configured host origin
- rejects cross-origin URLs, path traversal outside the API prefix, and browser-supplied
  Authorization headers
- uses same-origin credentials so the browser sends only the host's HttpOnly session cookie
- requires a host-provided CSRF token for POST/PATCH/PUT/DELETE requests
- disables caching and redirects for authenticated API calls
- never accepts or stores the backend bearer token

The bridge is not an authentication server and does not make GitHub Pages a valid API host.

## Required server-side BFF

Before mounting the Command Centre in the production interface, the hosting platform must
provide a same-origin backend-for-frontend (BFF) that:

1. authenticates users and issues a `Secure; HttpOnly; SameSite=Lax` session cookie
2. validates CSRF tokens on every state-changing request
3. enforces authorization and rate limits
4. injects `SNIPER_API_TOKEN` server-side when calling the FastAPI service
5. strips Authorization headers supplied by browsers and never returns the backend token
6. returns only the API response data required by the interface
7. logs request IDs and outcomes without credentials or personal account data

The BFF must proxy only the explicit `/api/v1/` allowlist. It must not be an open proxy.

## Current status

- Browser bridge helper: implemented; unit tests added.
- Host session / CSRF issuer: not implemented.
- Server-side BFF: not implemented.
- FastAPI bearer-token verification: existing and unchanged.
- GitHub Pages integration: intentionally not mounted.
- Production deployment: not authorized and not performed.

A local or CI test of the browser helper does not prove that a host session, BFF, database,
or deployed API is operational. The integration remains blocked until those server-side
components are implemented and tested together.

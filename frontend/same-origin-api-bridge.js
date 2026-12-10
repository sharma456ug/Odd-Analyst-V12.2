/**
 * Same-origin session bridge for the Sniper Command Centre.
 *
 * This module deliberately contains no API token. A production host must provide
 * an authenticated same-origin BFF that validates an HttpOnly session cookie,
 * validates CSRF tokens for mutations, and injects SNIPER_API_TOKEN server-side.
 */
const API_PREFIX = "/api/v1/";

export function createSameOriginApiFetch({
  fetchImpl = globalThis.fetch,
  origin = globalThis.location?.origin,
  csrfTokenProvider = () => null,
} = {}) {
  if (typeof fetchImpl !== "function") {
    throw new TypeError("A Fetch-compatible implementation is required.");
  }
  if (typeof origin !== "string" || !origin) {
    throw new TypeError("The host origin is required.");
  }
  const trustedOrigin = new URL(origin).origin;

  return async function apiFetch(path, options = {}) {
    if (typeof path !== "string" || !path.startsWith(API_PREFIX)) {
      throw new TypeError("Only relative /api/v1/ endpoints are permitted.");
    }

    const target = new URL(path, trustedOrigin);
    if (target.origin !== trustedOrigin || !target.pathname.startsWith(API_PREFIX)) {
      throw new TypeError("Cross-origin or out-of-scope API requests are blocked.");
    }

    const method = String(options.method || "GET").toUpperCase();
    const headers = new Headers(options.headers || {});
    if (headers.has("authorization")) {
      throw new TypeError("Browser-supplied bearer credentials are prohibited.");
    }

    if (!["GET", "HEAD", "OPTIONS"].includes(method)) {
      const csrfToken = await csrfTokenProvider();
      if (typeof csrfToken !== "string" || !csrfToken.trim()) {
        throw new Error("The authenticated host did not provide a CSRF token.");
      }
      headers.set("X-CSRF-Token", csrfToken);
    }

    return fetchImpl(target.toString(), {
      ...options,
      method,
      headers,
      mode: "same-origin",
      credentials: "same-origin",
      cache: "no-store",
      redirect: "error",
    });
  };
}


/**
 * Obtain a short-lived CSRF token from the same-origin session endpoint.
 * The token is kept in memory only and is fetched again when needed.
 */
export function createBrowserCsrfTokenProvider({
  fetchImpl = globalThis.fetch,
  origin = globalThis.location?.origin,
} = {}) {
  if (typeof fetchImpl !== "function" || typeof origin !== "string" || !origin) {
    throw new TypeError("A Fetch-compatible implementation and host origin are required.");
  }
  const trustedOrigin = new URL(origin).origin;
  return async function csrfTokenProvider() {
    const response = await fetchImpl(new URL("/auth/csrf", trustedOrigin).toString(), {
      method: "GET",
      mode: "same-origin",
      credentials: "same-origin",
      cache: "no-store",
      redirect: "error",
      headers: { Accept: "application/json" },
    });
    const body = await response.json().catch(() => ({}));
    if (!response.ok || typeof body.csrf_token !== "string" || !body.csrf_token) {
      throw new Error(body.detail || "Authenticated session is required.");
    }
    return body.csrf_token;
  };
}

import test from "node:test";
import assert from "node:assert/strict";
import { createSameOriginApiFetch, createBrowserCsrfTokenProvider } from "../same-origin-api-bridge.js";

test("GET requests stay on the configured origin and use the host session", async () => {
  let captured;
  const apiFetch = createSameOriginApiFetch({
    origin: "https://sniper.example",
    fetchImpl: async (url, options) => {
      captured = { url, options };
      return { ok: true };
    },
  });

  const response = await apiFetch("/api/v1/status");
  assert.equal(response.ok, true);
  assert.equal(captured.url, "https://sniper.example/api/v1/status");
  assert.equal(captured.options.credentials, "same-origin");
  assert.equal(captured.options.mode, "same-origin");
  assert.equal(captured.options.cache, "no-store");
  assert.equal(captured.options.redirect, "error");
  assert.equal(captured.options.headers.has("authorization"), false);
});

test("mutating requests require a CSRF token supplied by the host", async () => {
  let captured;
  const apiFetch = createSameOriginApiFetch({
    origin: "https://sniper.example",
    csrfTokenProvider: () => "csrf-test-token",
    fetchImpl: async (url, options) => {
      captured = { url, options };
      return { ok: true };
    },
  });

  await apiFetch("/api/v1/bookmakers", {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ active_provider_id: "betpawa_ug" }),
  });
  assert.equal(captured.options.headers.get("x-csrf-token"), "csrf-test-token");
  assert.equal(captured.options.method, "PATCH");
});

test("mutating requests fail closed when the host omits a CSRF token", async () => {
  const apiFetch = createSameOriginApiFetch({
    origin: "https://sniper.example",
    fetchImpl: async () => {
      throw new Error("fetch must not run");
    },
  });
  await assert.rejects(
    apiFetch("/api/v1/bookmakers", { method: "POST", body: "{}" }),
    /CSRF token/,
  );
});

test("cross-origin, path-traversal and non-API requests are rejected", async () => {
  const apiFetch = createSameOriginApiFetch({
    origin: "https://sniper.example",
    fetchImpl: async () => {
      throw new Error("fetch must not run");
    },
  });
  await assert.rejects(apiFetch("https://evil.example/api/v1/status"), /relative/);
  await assert.rejects(apiFetch("/api/v1/../../admin"), /out-of-scope/);
  await assert.rejects(apiFetch("/admin"), /relative/);
});

test("browser code cannot inject a bearer token", async () => {
  const apiFetch = createSameOriginApiFetch({
    origin: "https://sniper.example",
    fetchImpl: async () => {
      throw new Error("fetch must not run");
    },
  });
  await assert.rejects(
    apiFetch("/api/v1/status", { headers: { Authorization: "Bearer secret" } }),
    /bearer credentials/,
  );
});


test("CSRF provider fetches the token from the same-origin session endpoint without caching", async () => {
  let captured;
  const csrfTokenProvider = createBrowserCsrfTokenProvider({
    origin: "https://sniper.example",
    fetchImpl: async (url, options) => {
      captured = { url, options };
      return { ok: true, json: async () => ({ csrf_token: "csrf-from-session" }) };
    },
  });
  assert.equal(await csrfTokenProvider(), "csrf-from-session");
  assert.equal(captured.url, "https://sniper.example/auth/csrf");
  assert.equal(captured.options.credentials, "same-origin");
  assert.equal(captured.options.cache, "no-store");
  assert.equal(captured.options.mode, "same-origin");
});

test("CSRF provider rejects missing or expired sessions", async () => {
  const csrfTokenProvider = createBrowserCsrfTokenProvider({
    origin: "https://sniper.example",
    fetchImpl: async () => ({
      ok: false,
      status: 401,
      json: async () => ({ detail: "Authentication required" }),
    }),
  });
  await assert.rejects(csrfTokenProvider(), /Authentication required/);
});

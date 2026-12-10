import { createSameOriginApiFetch, createBrowserCsrfTokenProvider } from "./same-origin-api-bridge.js";
import { mountSniperCommandCentre } from "./sniper-command-centre.js";

/**
 * Mount a password gate and then the authenticated Command Centre.
 * The password is submitted once to the same-origin session endpoint; neither
 * it nor the backend API token is persisted in browser storage.
 */
export function mountSniperBrowserApp({ root, fetchImpl = globalThis.fetch } = {}) {
  if (!root || typeof fetchImpl !== "function") {
    throw new TypeError("A root element and Fetch-compatible implementation are required.");
  }
  let commandCentre = null;
  let disposed = false;

  const renderLogin = (message = "") => {
    if (disposed) return;
    root.innerHTML = `
      <main class="sniper-login-shell">
        <form id="sniper-login-form" autocomplete="on">
          <h1>Sniper Engine</h1>
          <p>Sign in to the private Command Centre.</p>
          <label for="sniper-login-password">Access password</label>
          <input id="sniper-login-password" name="password" type="password"
            autocomplete="current-password" required maxlength="1024" />
          <button type="submit">Sign in</button>
          <p id="sniper-login-error" role="alert">${String(message).replace(/[&<>"]/g, c => ({ "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;" }[c]))}</p>
        </form>
      </main>`;
    const form = root.querySelector("#sniper-login-form");
    form?.addEventListener("submit", async (event) => {
      event.preventDefault();
      const passwordInput = root.querySelector("#sniper-login-password");
      const button = form.querySelector("button");
      const password = passwordInput?.value || "";
      if (!password) return;
      button.disabled = true;
      const error = root.querySelector("#sniper-login-error");
      if (error) error.textContent = "Signing in…";
      try {
        const response = await fetchImpl("/auth/login", {
          method: "POST",
          mode: "same-origin",
          credentials: "same-origin",
          cache: "no-store",
          redirect: "error",
          headers: { "Content-Type": "application/json", Accept: "application/json" },
          body: JSON.stringify({ password }),
        });
        const body = await response.json().catch(() => ({}));
        if (!response.ok || body.authenticated !== true) {
          throw new Error(body.detail || "Sign-in failed.");
        }
        if (passwordInput) passwordInput.value = "";
        const csrfTokenProvider = createBrowserCsrfTokenProvider({ fetchImpl });
        const apiFetch = createSameOriginApiFetch({ fetchImpl, csrfTokenProvider });
        if (!disposed) commandCentre = mountSniperCommandCentre({ root, apiFetch });
      } catch (err) {
        if (!disposed) {
          if (passwordInput) passwordInput.value = "";
          renderLogin(err?.message || "Sign-in failed.");
        }
      }
    });
  };

  renderLogin();
  return {
    unmount() {
      disposed = true;
      commandCentre?.unmount();
      root.replaceChildren();
    },
  };
}

import { createSameOriginApiFetch, createBrowserCsrfTokenProvider } from "./same-origin-api-bridge.js";
import { mountSniperCommandCentre } from "./sniper-command-centre.js";

function escapeText(value) {
  return String(value).replace(/[&<>"]/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;",
  }[char]));
}

/** Mount a password gate and then the authenticated Command Centre. */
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
          <p id="sniper-login-error" role="alert">${escapeText(message)}</p>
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
          method: "POST", mode: "same-origin", credentials: "same-origin",
          cache: "no-store", redirect: "error",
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
        if (disposed) return;
        root.innerHTML = `
          <div class="sniper-session-toolbar">
            <span>Authenticated Command Centre</span>
            <button id="sniper-logout" type="button">Sign out</button>
          </div>
          <div id="sniper-command-centre-app"></div>
          <p id="sniper-session-error" role="alert"></p>`;
        const appRoot = root.querySelector("#sniper-command-centre-app");
        commandCentre = mountSniperCommandCentre({ root: appRoot, apiFetch });
        root.querySelector("#sniper-logout")?.addEventListener("click", async () => {
          const logoutButton = root.querySelector("#sniper-logout");
          const sessionError = root.querySelector("#sniper-session-error");
          if (logoutButton) logoutButton.disabled = true;
          try {
            const csrfToken = await csrfTokenProvider();
            const logoutResponse = await fetchImpl("/auth/logout", {
              method: "POST", mode: "same-origin", credentials: "same-origin",
              cache: "no-store", redirect: "error",
              headers: { Accept: "application/json", "X-CSRF-Token": csrfToken },
            });
            const logoutBody = await logoutResponse.json().catch(() => ({}));
            if (!logoutResponse.ok || logoutBody.authenticated !== false) {
              throw new Error(logoutBody.detail || "Sign out failed.");
            }
            commandCentre?.unmount();
            commandCentre = null;
            renderLogin();
          } catch (err) {
            if (sessionError) sessionError.textContent = err?.message || "Sign out failed.";
            if (logoutButton) logoutButton.disabled = false;
          }
        });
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

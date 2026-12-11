/**
 * Sniper Engine V12.4 — bookmaker settings panel.
 * Host supplies apiFetch so authentication remains outside this component.
 * This panel never accepts, displays, or stores bookmaker credentials.
 */
const escapeHtml = (value) => String(value ?? "").replace(/[&<>"']/g, (c) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
}[c]));

export function mountBookmakerSettings({ root, apiFetch }) {
  if (!root || typeof apiFetch !== "function") {
    throw new Error("A root element and authenticated apiFetch function are required.");
  }

  let state = null;
  let busy = false;
  let disposed = false;

  const request = async (path, options = {}) => {
    const response = await apiFetch(path, {
      ...options,
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(body.detail || `Request failed (${response.status})`);
    return body;
  };

  const render = () => {
    if (disposed) return;
    if (!state) {
      root.innerHTML = '<section class="bookmaker-settings"><p>Loading bookmaker settings…</p></section>';
      return;
    }
    const providers = state.providers.map((p) => `
      <option value="${escapeHtml(p.provider_id)}" ${p.selected ? "selected" : ""}>
        ${escapeHtml(p.display_name)} · ${escapeHtml(p.provider_id)}
      </option>`).join("");
    const cards = state.providers.map((p) => {
      const s = p.secrets || {};
      const secretRows = p.provider_id === "betpawa_ug" ? "" : [
        ["Username", s.username_configured],
        ["Password", s.password_configured],
        ["Base URL", s.base_url_configured],
        ["Headless mode", s.headless_configured],
      ].map(([label, ready]) => `<li><span>${label}</span><b class="${ready ? "is-ready" : "is-missing"}">${ready ? "Configured" : "Not configured"}</b></li>`).join("");
      return `<article class="provider-card">
        <header><strong>${escapeHtml(p.display_name)}</strong><span>${p.selected ? "ACTIVE" : "AVAILABLE"}</span></header>
        <p class="provider-url">${escapeHtml(p.base_url)}</p>
        <p>Adapter: <b>${escapeHtml(p.adapter_status)}</b></p>
        <p>Adapter version: <b>${escapeHtml(p.adapter_version || "not registered")}</b> · Mapping: <b>${escapeHtml(p.mapping_version || "not registered")}</b></p>
        <p>Access review: <b>${escapeHtml(p.access_status || "not_reviewed")}</b> · Registry enabled: <b>${p.adapter_enabled ? "YES" : "NO"}</b></p>
        <p>Server approval: <b>${p.server_access_approved ? "CONFIGURED" : "MISSING"}</b> · Host allowlist: <b>${p.host_allowlist_configured ? "CONFIGURED" : "MISSING"}</b></p>
        <p>${escapeHtml(p.access_note || "")}</p>
        ${secretRows ? `<ul>${secretRows}</ul><small>Credential values are never returned by this API.</small>` : ""}
      </article>`;
    }).join("");

    root.innerHTML = `
      <section class="bookmaker-settings">
        <div class="settings-heading">
          <div><p class="eyebrow">DATA SOURCES</p><h2>Bookmaker control</h2>
          <p>Switch providers without changing the prediction models. Prices remain tagged by bookmaker.</p></div>
          <span class="read-only-tag">READ-ONLY</span>
        </div>
        <div class="settings-grid">
          <label>Active bookmaker
            <select id="bk-active">${providers}</select>
          </label>
          <label>Scan interval
            <select id="bk-interval">
              ${[15,30,60,120,180,360].map(n => `<option value="${n}" ${state.scan_interval_minutes === n ? "selected" : ""}>${n} minutes</option>`).join("")}
            </select>
          </label>
        </div>
        <div class="settings-actions">
          <button id="bk-save" type="button">Save provider settings</button>
          <span id="bk-status" role="status">Collection is disabled until an adapter is verified.</span>
        </div>
        <details class="add-provider">
          <summary>Register another bookmaker</summary>
          <div class="settings-grid">
            <label>Provider key<input id="bk-key" maxlength="48" placeholder="e.g. betika_ug" /></label>
            <label>Display name<input id="bk-name" maxlength="80" placeholder="Bookmaker name" /></label>
            <label class="wide">Public HTTPS base URL<input id="bk-url" type="url" placeholder="https://www.example.com" /></label>
          </div>
          <button id="bk-register" type="button">Register provider profile</button>
          <p>Registration stores only provider metadata. It does not create a browser adapter or start scanning.</p>
        </details>
        <p class="settings-warning">BetPawa automated collection is blocked by its published terms. Do not configure BetPawa login credentials for this system. Use a licensed odds provider that expressly permits automated collection and analytics.</p>
        <h3>Provider access & connection status</h3>
        <div class="provider-list">${cards}</div>
        <p class="settings-warning">Market collection: ${state.markets_enabled ? "requested" : "OFF"} · Scanner active: NO.
        Bet placement, betslips, deposits, withdrawals and cashouts are not supported.</p>
      </section>`;

    root.querySelector("#bk-save").disabled = busy;
    root.querySelector("#bk-register").disabled = busy;
    root.querySelector("#bk-save").addEventListener("click", save);
    root.querySelector("#bk-register").addEventListener("click", register);
  };

  const setStatus = (message, error = false) => {
    const el = root.querySelector("#bk-status");
    if (el && !disposed) {
      el.textContent = message;
      el.dataset.state = error ? "error" : "ok";
    }
  };

  const refresh = async () => {
    const nextState = await request("/api/v1/bookmakers");
    if (disposed) return;
    state = nextState;
    render();
  };

  const save = async () => {
    if (busy || disposed) return;
    const active_provider_id = root.querySelector("#bk-active")?.value;
    const scan_interval_minutes = Number(root.querySelector("#bk-interval")?.value);
    if (!active_provider_id || !Number.isFinite(scan_interval_minutes)) {
      setStatus("Choose a valid bookmaker and scan interval.", true);
      return;
    }
    busy = true;
    render();
    try {
      const nextState = await request("/api/v1/bookmakers", {
        method: "PATCH",
        body: JSON.stringify({ active_provider_id, scan_interval_minutes }),
      });
      if (disposed) return;
      state = nextState;
      render();
      setStatus("Settings saved. Provider selection updated; collection remains governed by server-side safety controls.");
    } catch (error) {
      if (!disposed) {
        render();
        setStatus(error.message, true);
      }
    } finally {
      busy = false;
      if (!disposed) {
        root.querySelector("#bk-save")?.removeAttribute("disabled");
        root.querySelector("#bk-register")?.removeAttribute("disabled");
      }
    }
  };

  const register = async () => {
    if (busy || disposed) return;
    const provider_id = root.querySelector("#bk-key").value.trim().toLowerCase();
    const display_name = root.querySelector("#bk-name").value.trim();
    const base_url = root.querySelector("#bk-url").value.trim();
    busy = true;
    try {
      const nextState = await request("/api/v1/bookmakers", {
        method: "POST",
        body: JSON.stringify({ provider_id, display_name, base_url }),
      });
      if (disposed) return;
      state = nextState;
      render();
      setStatus("Provider profile registered. Adapter is not implemented; no scan started.");
    } catch (error) {
      if (!disposed) setStatus(error.message, true);
    } finally {
      busy = false;
      if (!disposed) {
        root.querySelector("#bk-save")?.removeAttribute("disabled");
        root.querySelector("#bk-register")?.removeAttribute("disabled");
      }
    }
  };

  refresh().catch((error) => {
    if (!disposed) {
      root.innerHTML = `<section class="bookmaker-settings"><p role="alert">${escapeHtml(error.message)}</p></section>`;
    }
  });

  return {
    refresh,
    unmount() {
      disposed = true;
      root.replaceChildren();
    },
  };
}

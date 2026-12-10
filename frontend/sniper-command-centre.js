/**
 * Sniper Engine V12.4 — shared Command Centre composition root.
 * Authentication is injected by the host; no bearer token is stored in this module.
 */
import { mountBookmakerSettings } from "./bookmaker-settings.js";
import { mountMarketIntelligence } from "./market-intelligence.js";

const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
}[c]));

export function mountSniperCommandCentre({ root, apiFetch }) {
  if (!root || typeof apiFetch !== "function") {
    throw new Error("A root element and authenticated apiFetch function are required.");
  }

  let disposed = false;
  let fixtures = [];
  let selectedFixture = null;
  let fixtureRequestVersion = 0;
  let refreshRequestVersion = 0;
  let refreshInFlight = false;
  let settingsPanel = null;
  let marketPanel = null;

  const request = async (path) => {
    const response = await apiFetch(path);
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(body.detail || `Request failed (${response.status})`);
    return body;
  };

  const loadFixtureIntelligence = async (matchId) => {
    const target = root.querySelector("#sniper-fixture-analysis");
    if (!target) return;
    const requestVersion = ++fixtureRequestVersion;
    target.textContent = "Loading model and market alignment…";
    try {
      const data = await request(`/api/v1/fixtures/${encodeURIComponent(matchId)}/intelligence?freshness_minutes=15`);
      if (disposed || requestVersion !== fixtureRequestVersion) return;
      const model = data.probability_analysis?.probabilities || {};
      const estimate = data.estimate || {};
      const providers = data.market_alignment?.providers || [];
      target.innerHTML = `
        <div class="sniper-analysis-heading">
          <h3>${esc(data.fixture?.home_team)} vs ${esc(data.fixture?.away_team)}</h3>
          <span>${esc(data.status)}</span>
        </div>
        <p>Model: ${esc(data.probability_analysis?.model || "Not ready")} · Version ${esc(data.probability_analysis?.model_version || "—")}</p>
        <div class="sniper-probabilities">
          <span>Home ${model.home_win == null ? "—" : (model.home_win * 100).toFixed(1) + "%"}</span>
          <span>Draw ${model.draw == null ? "—" : (model.draw * 100).toFixed(1) + "%"}</span>
          <span>Away ${model.away_win == null ? "—" : (model.away_win * 100).toFixed(1) + "%"}</span>
        </div>
        <p>Expected goals: ${estimate.ready ? Number(estimate.home_xg).toFixed(2) + " – " + Number(estimate.away_xg).toFixed(2) : esc(estimate.reason || "Insufficient history")}</p>
        <h4>Bookmaker alignment</h4>
        <div class="sniper-provider-alignment">
          ${providers.length ? providers.map((provider) => `
            <article>
              <strong>${esc(provider.provider_id)}</strong>
              <span>${esc(provider.status)}</span>
              ${provider.status === "comparable" ? `
                <p>Overround: ${(Number(provider.overround) * 100).toFixed(2)}%</p>
                <p>Model − fair market: H ${(provider.model_minus_market_probability.home * 100).toFixed(1)} pp · D ${(provider.model_minus_market_probability.draw * 100).toFixed(1)} pp · A ${(provider.model_minus_market_probability.away * 100).toFixed(1)} pp</p>
                <small>Analysis only · no automated bet decision</small>
              ` : ""}
            </article>`).join("") : "<p>No provider quotes available for this fixture.</p>"}
        </div>
        <p class="sniper-analysis-note">${esc(data.reason || "Only complete, active and fresh 1X2 markets are compared. Missing or stale quotes are not used.")}</p>`;
    } catch (error) {
      if (!disposed && requestVersion === fixtureRequestVersion) target.textContent = error.message;
    }
  };

  const render = ({ status, summary, performance, readiness, fixtureData }) => {
    fixtureRequestVersion += 1;
    fixtures = fixtureData.items || [];
    const hasPreviousSelection = fixtures.some((f) => String(f.match_id) === String(selectedFixture));
    selectedFixture = hasPreviousSelection ? String(selectedFixture) : (fixtures[0] ? String(fixtures[0].match_id) : null);
    const options = fixtures.map((f) => `
      <option value="${esc(f.match_id)}">
        ${esc(f.home_team)} vs ${esc(f.away_team)} · ${esc(f.utc_date)}
      </option>`).join("");
    root.innerHTML = `
      <main class="sniper-command-centre">
        <header class="sniper-cc-header">
          <div><p class="eyebrow">SNIPER ENGINE V12.4</p><h1>Command Centre</h1>
          <p>Shared fixture, model, market and performance control plane.</p></div>
          <button type="button" id="sniper-refresh">Refresh system</button>
        </header>
        <section class="sniper-health-grid">
          <article><span>API</span><strong>${esc(status.version || "Unknown")}</strong><small>${esc(status.database?.status || "Unknown")}</small></article>
          <article><span>Database</span><strong>${esc(status.database?.engine || "Unknown")}</strong><small>${status.database?.bytes == null ? "Remote storage" : (status.database.bytes / 1048576).toFixed(1) + " MB used"}</small></article>
          <article><span>Fixtures</span><strong>${Number(summary.fixtures_total || 0)}</strong><small>${Number(summary.upcoming || 0)} upcoming · ${Number(summary.completed || 0)} completed</small></article>
          <article><span>Predictions</span><strong>${Number(performance.total_predictions || 0)}</strong><small>${Number(performance.graded_predictions || 0)} graded</small></article>
          <article><span>Mean Brier</span><strong>${performance.mean_brier == null ? "—" : Number(performance.mean_brier).toFixed(4)}</strong><small>Lower is better · sample dependent</small></article>
          <article><span>Autopilot</span><strong>${status.autopilot?.active ? "ACTIVE" : "OFF"}</strong><small>Real-money execution disabled</small></article>
        </section>
        <section class="sniper-readiness">
          <strong>System readiness</strong>
          <span>${esc(readiness.frontend_integration)} · ${esc(readiness.bookmaker_browser)}</span>
          <span>Production ready: ${readiness.production_ready ? "YES" : "NO"}</span>
        </section>
        <section class="sniper-module" id="sniper-fixtures-module">
          <h2>Fixture intelligence</h2>
          <label for="sniper-fixture-select">Select fixture</label>
          <select id="sniper-fixture-select">${options || '<option value="">No upcoming fixtures stored</option>'}</select>
          <div id="sniper-fixture-analysis" aria-live="polite">Select a fixture to inspect its model and market alignment.</div>
        </section>
        <section class="sniper-module"><div id="sniper-bookmaker-settings"></div></section>
        <section class="sniper-module"><div id="sniper-market-intelligence"></div></section>
      </main>`;

    root.querySelector("#sniper-refresh")?.addEventListener("click", refresh);
    const selector = root.querySelector("#sniper-fixture-select");
    if (selector && fixtures.length) {
      selector.value = selectedFixture;
      selector.addEventListener("change", () => {
        selectedFixture = selector.value;
        loadFixtureIntelligence(selectedFixture);
      });
      loadFixtureIntelligence(selectedFixture);
    }
    settingsPanel?.unmount();
    marketPanel?.unmount();
    settingsPanel = mountBookmakerSettings({
      root: root.querySelector("#sniper-bookmaker-settings"), apiFetch
    });
    marketPanel = mountMarketIntelligence({
      root: root.querySelector("#sniper-market-intelligence"), apiFetch
    });
  };

  const refresh = async () => {
    if (disposed || refreshInFlight) return;
    refreshInFlight = true;
    const requestVersion = ++refreshRequestVersion;
    const refreshButton = root.querySelector("#sniper-refresh");
    if (refreshButton) refreshButton.disabled = true;
    try {
      const [status, summary, performance, readiness, fixtureData] = await Promise.all([
        request("/api/v1/status"),
        request("/api/v1/summary"),
        request("/api/v1/performance"),
        request("/api/v1/readiness"),
        Promise.all([
          request("/api/v1/fixtures?match_status=SCHEDULED&limit=125"),
          request("/api/v1/fixtures?match_status=TIMED&limit=125"),
        ]).then(([scheduled, timed]) => ({
          items: [...(scheduled.items || []), ...(timed.items || [])]
            .filter((item, index, all) => all.findIndex((x) => x.match_id === item.match_id) === index)
            .sort((a, b) => String(a.utc_date).localeCompare(String(b.utc_date)))
            .slice(0, 200),
        })),
      ]);
      if (!disposed && requestVersion === refreshRequestVersion) {
        render({ status, summary, performance, readiness, fixtureData });
      }
    } catch (error) {
      if (!disposed && requestVersion === refreshRequestVersion) {
        root.innerHTML = `<section role="alert"><h2>Command Centre unavailable</h2><p>${esc(error.message)}</p><p>Check the authenticated host connection and API health.</p></section>`;
      }
    } finally {
      if (requestVersion === refreshRequestVersion) refreshInFlight = false;
      if (!disposed) {
        const button = root.querySelector("#sniper-refresh");
        if (button) button.disabled = false;
      }
    }
  };

  refresh();
  return {
    refresh,
    unmount() {
      disposed = true;
      refreshRequestVersion += 1;
      fixtureRequestVersion += 1;
      settingsPanel?.unmount();
      marketPanel?.unmount();
      root.replaceChildren();
    },
  };
}

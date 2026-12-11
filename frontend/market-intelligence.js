/**
 * Sniper Engine V12.4 — live market comparison and price-history panel.
 * The host must supply authenticated apiFetch. No bookmaker credentials are handled here.
 */
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
}[c]));

function historyChart(items) {
  const values = items.map((x) => Number(x.decimal_odds)).filter(Number.isFinite);
  if (values.length < 2) return "<p>Not enough observations to draw a movement chart.</p>";
  const min = Math.min(...values), max = Math.max(...values);
  const range = Math.max(0.01, max - min);
  const points = values.map((v, i) => {
    const x = 28 + (i / (values.length - 1)) * 544;
    const y = 150 - ((v - min) / range) * 112;
    return [x, y];
  });
  const path = points.map(([x, y], i) => `${i ? "L" : "M"} ${x.toFixed(1)} ${y.toFixed(1)}`).join(" ");
  return `
    <svg viewBox="0 0 600 180" role="img" aria-label="Decimal odds movement chart">
      <line x1="28" y1="150" x2="572" y2="150" stroke="currentColor" opacity=".25"/>
      <line x1="28" y1="38" x2="572" y2="38" stroke="currentColor" opacity=".12"/>
      <path d="${path}" fill="none" stroke="#38bdf8" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>
      ${points.map(([x,y]) => `<circle cx="${x}" cy="${y}" r="3.5" fill="#38bdf8"/>`).join("")}
      <text x="28" y="170" fill="currentColor" font-size="11">${esc(items[0].observed_at_utc)}</text>
      <text x="572" y="170" text-anchor="end" fill="currentColor" font-size="11">${esc(items[items.length-1].observed_at_utc)}</text>
      <text x="28" y="25" fill="currentColor" font-size="12">Best observed range: ${min.toFixed(2)}–${max.toFixed(2)}</text>
    </svg>`;
}

export function mountMarketIntelligence({ root, apiFetch }) {
  if (!root || typeof apiFetch !== "function") {
    throw new Error("A root element and authenticated apiFetch function are required.");
  }
  let currentItems = [];
  let busy = false;
  let disposed = false;
  let refreshVersion = 0;
  const historyVersions = new Map();

  const request = async (path) => {
    const response = await apiFetch(path);
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(body.detail || `Request failed (${response.status})`);
    return body;
  };

  const render = (data) => {
    if (disposed) return;
    historyVersions.clear();
    currentItems = data.items || [];
    const cards = currentItems.map((group, index) => {
      const prices = Object.entries(group.prices || {});
      const rows = prices.map(([provider, quote]) => `
        <tr>
          <td>${esc(provider)}</td>
          <td class="price-value">${Number(quote.decimal_odds).toFixed(2)}</td>
          <td>${esc(quote.selection_status)}</td>
          <td>${esc(quote.observed_at_utc)}</td>
          <td><button type="button" data-history="${index}" data-provider="${esc(provider)}">Price history</button></td>
        </tr>`).join("");
      const comparison = group.comparison || {};
      return `
        <article class="market-card">
          <header>
            <div><strong>${esc(group.event.home_team)} vs ${esc(group.event.away_team)}</strong>
              <small>${esc(group.event.competition)} · ${esc(group.event.kickoff_utc)}</small></div>
            <span class="market-best">${comparison.best_price == null ? "No active price" : "Best " + Number(comparison.best_price).toFixed(2)}</span>
          </header>
          <p>${esc(group.market.name)} / ${esc(group.selection.name)}</p>
          <div class="market-metrics">
            <span>${comparison.bookmaker_count || 0} bookmakers</span>
            <span>${comparison.price_spread == null ? "Spread n/a" : "Spread " + Number(comparison.price_spread).toFixed(3)}</span>
            <span>Best: ${esc((comparison.best_price_providers || []).join(", ") || "None")}</span>
          </div>
          <div class="market-table-wrap"><table><thead><tr><th>Bookmaker</th><th>Decimal odds</th><th>Status</th><th>Observed UTC</th><th></th></tr></thead>
            <tbody>${rows || "<tr><td colspan='5'>No bookmaker quotes stored.</td></tr>"}</tbody></table></div>
          <div class="market-history" id="market-history-${index}" hidden></div>
        </article>`;
    }).join("");

    root.innerHTML = `
      <section class="market-intelligence">
        <header class="market-heading">
          <div><p class="eyebrow">MARKET INTELLIGENCE</p><h2>Bookmaker price comparison</h2>
          <p>Compares the latest active price per bookmaker for the same canonical event, market and selection.</p></div>
          <button type="button" id="market-refresh" ${busy ? "disabled" : ""}>Refresh</button>
        </header>
        <div class="market-summary">
          <span>${data.storage?.retained_snapshots ?? 0} stored snapshots</span>
          <span>${data.storage?.providers_with_data ?? 0} providers with data</span>
          <span>Latest: ${esc(data.storage?.latest_observation_utc || "No observations")}</span>
        </div>
        <p class="market-note">${esc(data.note || "")} Matching: ${esc(data.matching_rule || "")}</p>
        <div class="market-cards">${cards || "<p>No market snapshots have been ingested yet.</p>"}</div>
      </section>`;

    root.querySelector("#market-refresh")?.addEventListener("click", refresh);
    root.querySelectorAll("[data-history]").forEach((button) => {
      button.addEventListener("click", () => showHistory(
        Number(button.dataset.history), button.dataset.provider
      ));
    });
  };

  const refresh = async () => {
    if (busy || disposed) return;
    busy = true;
    const requestVersion = ++refreshVersion;
    root.innerHTML = "<p>Loading market comparisons…</p>";
    try {
      const data = await request("/api/v1/markets/compare?limit=100");
      if (disposed || requestVersion !== refreshVersion) return;
      render(data);
    } catch (error) {
      if (!disposed && requestVersion === refreshVersion) {
        root.innerHTML = `<p role="alert">${esc(error.message)}</p>`;
      }
    } finally {
      if (requestVersion === refreshVersion) busy = false;
      if (!disposed) {
        const button = root.querySelector("#market-refresh");
        if (button) button.disabled = false;
      }
    }
  };

  const showHistory = async (index, provider) => {
    if (disposed) return;
    const group = currentItems[index];
    if (!group) return;
    const eventId = group.prices?.[provider]?.event_id || group.event.event_id;
    // event_id is provider-specific and included in the quote payload by the API.
    const query = new URLSearchParams({
      provider_id: provider,
      event_id: eventId || "",
      market_key: group.market.key,
      selection_key: group.selection.key,
      limit: "100",
    });
    const target = root.querySelector(`#market-history-${index}`);
    if (!target) return;
    const historyKey = `${index}:${provider}`;
    const historyVersion = (historyVersions.get(historyKey) || 0) + 1;
    historyVersions.set(historyKey, historyVersion);
    target.hidden = false;
    target.innerHTML = "<p>Loading price history…</p>";
    try {
      const data = await request("/api/v1/markets/history?" + query.toString());
      if (!disposed && historyVersions.get(historyKey) === historyVersion) {
        target.innerHTML = `<h4>${esc(provider)} price movement</h4>${historyChart(data.items || [])}`;
      }
    } catch (error) {
      if (!disposed && historyVersions.get(historyKey) === historyVersion) {
        target.innerHTML = `<p role="alert">${esc(error.message)}</p>`;
      }
    }
  };

  refresh();
  return {
    refresh,
    unmount() {
      disposed = true;
      refreshVersion += 1;
      historyVersions.clear();
      root.replaceChildren();
    },
  };
}

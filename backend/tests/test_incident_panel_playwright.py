from __future__ import annotations

from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[2]


class _Handler(SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/__incident_panel_test__":
            body = b"<!doctype html><html><head><meta charset='utf-8'></head><body><div id='test-root'></div></body></html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def log_message(self, *_args):
        pass


def test_command_centre_incident_panel_renders_and_filters_in_browser():
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0),
        partial(_Handler, directory=str(ROOT)),
    )
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_port}"
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page_errors = []
            page.on("pageerror", lambda error: page_errors.append(str(error)))
            page.goto(base_url + "/__incident_panel_test__")
            page.evaluate(
                """async () => {
                  const { mountSniperCommandCentre } = await import('/frontend/sniper-command-centre.js');
                  const incidents = [
                    {id: 3, job_id: 12, attempt_no: 3, reason: 'retry_exhausted',
                     severity: 'critical', status: 'open', summary: 'Worker retries exhausted',
                     detail: 'Third attempt failed', occurrence_count: 1,
                     created_at: '2030-01-02 12:00:00', last_seen_at: '2030-01-02 12:00:00'},
                    {id: 2, job_id: 12, attempt_no: 2, reason: 'worker_execution_failed',
                     severity: 'error', status: 'open', summary: 'Worker execution failed',
                     detail: 'Provider timeout', occurrence_count: 2,
                     created_at: '2030-01-02 11:00:00', last_seen_at: '2030-01-02 11:05:00'},
                    {id: 1, job_id: 12, attempt_no: 1, reason: 'stale_lease_recovered',
                     severity: 'warning', status: 'resolved', summary: 'Stale lease recovered',
                     detail: 'Expired lease reclaimed', occurrence_count: 1,
                     created_at: '2030-01-02 10:00:00', last_seen_at: '2030-01-02 10:00:00',
                     resolved_at: '2030-01-02 10:30:00', resolution_detail: 'Retry succeeded'}
                  ];
                  const apiFetch = async (path) => {
                    const url = new URL(path, location.origin);
                    let body = {};
                    if (url.pathname === '/api/v1/status') body = {
                      version: '12.4.0', database: {engine: 'sqlite', status: 'ok'},
                      autopilot: {active: false}, execution: {real_money_betting: 'disabled'}
                    };
                    else if (url.pathname === '/api/v1/summary') body = {
                      fixtures_total: 0, upcoming: 0, completed: 0
                    };
                    else if (url.pathname === '/api/v1/performance') body = {
                      total_predictions: 0, graded_predictions: 0, mean_brier: null
                    };
                    else if (url.pathname === '/api/v1/readiness') body = {
                      frontend_integration: 'test', bookmaker_browser: 'disabled', production_ready: false
                    };
                    else if (url.pathname === '/api/v1/jobs') body = {items: []};
                    else if (url.pathname === '/api/v1/fixtures') body = {items: []};
                    else if (url.pathname === '/api/v1/incidents') {
                      let items = incidents.slice();
                      if (url.searchParams.has('severity')) items = items.filter(x => x.severity === url.searchParams.get('severity'));
                      if (url.searchParams.has('status')) items = items.filter(x => x.status === url.searchParams.get('status'));
                      body = {count: items.length, items};
                    } else if (url.pathname === '/api/v1/bookmakers') body = {
                      providers: [], scan_interval_minutes: 30, markets_enabled: false
                    };
                    else if (url.pathname === '/api/v1/markets/compare') body = {
                      items: [], storage: {}, note: '', matching_rule: ''
                    };
                    return {ok: true, status: 200, json: async () => body};
                  };
                  window.__sniperApp = mountSniperCommandCentre({
                    root: document.querySelector('#test-root'), apiFetch
                  });
                }"""
            )
            page.locator("#sniper-incidents-module").wait_for()
            assert page.locator(".sniper-incident").count() == 3
            assert page.get_by_text("Worker retries exhausted").count() == 1
            assert page.get_by_text("Stale lease recovered").count() == 1

            page.locator("#sniper-incident-severity").select_option("critical")
            page.wait_for_function("""() => {
              const root = document.querySelector('#sniper-incidents-list');
              return root.querySelectorAll('.sniper-incident').length === 1
                && root.textContent.includes('Worker retries exhausted');
            }""")
            assert page.locator(".sniper-incident").count() == 1
            assert page.get_by_text("Worker retries exhausted").count() == 1
            assert page.get_by_text("Worker execution failed").count() == 0

            page.locator("#sniper-incident-severity").select_option("")
            page.locator("#sniper-incident-status").select_option("resolved")
            page.wait_for_function("""() => {
              const root = document.querySelector('#sniper-incidents-list');
              return root.querySelectorAll('.sniper-incident').length === 1
                && root.textContent.includes('Stale lease recovered');
            }""")
            assert page.locator(".sniper-incident").count() == 1
            assert page.get_by_text("Stale lease recovered").count() == 1
            assert page.get_by_text("Retry succeeded").count() == 1
            assert page_errors == []
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

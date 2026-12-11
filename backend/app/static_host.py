"""Serve the preserved legacy UI and V12.4 modules from one same-origin host."""
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_ROOT = REPOSITORY_ROOT / "frontend"
INDEX_FILE = REPOSITORY_ROOT / "index.html"

INJECTION = """
<link rel="stylesheet" href="/frontend/sniper-command-centre.css">
<link rel="stylesheet" href="/frontend/market-intelligence.css">
<link rel="stylesheet" href="/frontend/sniper-browser-app.css">
<section id="sniper-command-centre-root" aria-label="Private Sniper Command Centre"></section>
<script type="module">
  import { mountSniperBrowserApp } from "/frontend/sniper-browser-app.js";
  mountSniperBrowserApp({ root: document.querySelector("#sniper-command-centre-root") });
</script>
"""

def inject_command_centre(html: str) -> str:
    """Append the V12.4 login and Command Centre without rewriting legacy markup."""
    if 'id="sniper-command-centre-root"' in html:
        return html
    closing = html.lower().rfind("</body>")
    if closing >= 0:
        return html[:closing] + INJECTION + "\n" + html[closing:]
    return html + "\n" + INJECTION

def install_static_host(app: FastAPI) -> None:
    if FRONTEND_ROOT.is_dir():
        app.mount("/frontend", StaticFiles(directory=str(FRONTEND_ROOT)), name="frontend")

    @app.get("/", include_in_schema=False)
    def serve_legacy_ui():
        if not INDEX_FILE.is_file():
            raise HTTPException(status_code=404, detail="Legacy UI file is missing")
        html = inject_command_centre(INDEX_FILE.read_text(encoding="utf-8"))
        return HTMLResponse(
            html,
            headers={
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "strict-origin-when-cross-origin",
            },
        )

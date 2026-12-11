from app.static_host import inject_command_centre

def test_injects_command_centre_before_body_without_rewriting_legacy_markup():
    original = "<html><body><main id='legacy'>Legacy engine</main></body></html>"
    result = inject_command_centre(original)
    assert "<main id='legacy'>Legacy engine</main>" in result
    assert result.index('id="sniper-command-centre-root"') < result.lower().index("</body>")
    assert "/frontend/sniper-browser-app.js" in result

def test_injection_is_idempotent():
    original = "<html><body>Legacy</body></html>"
    once = inject_command_centre(original)
    twice = inject_command_centre(once)
    assert twice == once

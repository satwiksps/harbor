"""Who an AI client is, and where it may send people back."""

import pytest

from reeve.oauth import check_redirect, client_from, same_except_port

CALLBACK = "http://127.0.0.1:43110/callback"


def test_redirects_may_open_apps_but_never_run_code():
    for fine in (
        "https://claude.ai/callback",
        "http://localhost:3000/callback",
        "http://[::1]:3000/callback",
        "cursor://anysphere.cursor/oauth/callback",
        "com.example.app:/callback",
    ):
        assert check_redirect(fine) == fine
    for bad in (
        "http://example.com/callback",
        "javascript:alert(1)",
        "javascript://%0aalert(1)",
        "JavaScript:/alert(1)",
        "data:text/html,x",
        "file:///etc/passwd",
        "https://user@example.com/",
        "https://example.com/#x",
        "https:///nohost",
        "mailto:x@example.com",
        "",
    ):
        with pytest.raises(ValueError):
            check_redirect(bad)


def test_only_the_port_may_differ_on_this_computer():
    assert same_except_port("http://localhost/callback", "http://localhost:5000/callback")
    for registered, asked in (
        ("http://localhost/callback", "http://127.0.0.1:5000/callback"),
        ("http://localhost/callback", "http://localhost:5000/other"),
        ("http://localhost/callback", "http://localhost:5000/callback?next=x"),
        ("https://claude.ai/callback", "https://claude.ai:8443/callback"),
        ("http://localhost/callback", "https://localhost:5000/callback"),
    ):
        assert not same_except_port(registered, asked)


def test_names_cannot_mislead_or_fill_the_screen():
    def shown(name):
        details = {"client_name": name, "redirect_uris": [CALLBACK]}
        return client_from(details, client_id="1").client_name

    assert shown("Claude\n\n" + "x" * 500) == "Claude " + "x" * 93
    assert shown("Cl\u200baude\u202e gnp.exe") == "Claude gnp.exe"
    assert shown("\u202e") == shown(None) == "Unnamed app"
    assert shown("\u7d05\u8336 Caf\u00e9") == "\u7d05\u8336 Caf\u00e9"

import pytest

from browser_profiles import links
from browser_profiles.model import Profile

BRAVE = Profile(
    browser_id="brave",
    browser_name="Brave",
    browser_icon="brave-browser",
    profile_id="Default",
    name="Personal",
    account=None,
    avatar_path=None,
    color=None,
    argv=("/snap/bin/brave", "--profile-directory=Default"),
)


@pytest.mark.parametrize(
    "text, url",
    [
        ("https://www.example.org/", "https://www.example.org/"),
        ("  http://example.org/a?b=1#c\n", "http://example.org/a?b=1#c"),
        ("HTTPS://Example.org", "HTTPS://Example.org"),
        ("https://[::1]:8080/x", "https://[::1]:8080/x"),
    ],
)
def test_extract_url_accepts_http_links(text, url):
    assert links.extract_url(text) == url


@pytest.mark.parametrize(
    "text",
    [
        None,
        "",
        "   ",
        "Hallo Welt",
        "www.example.org",
        "https://",
        "https:///pfad",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "ftp://example.org/",
        "https://example.org/zwei wörter",
        "https://a.de\nhttps://b.de",
        "--headless",
        "https://example.org/" + "x" * 5000,
    ],
)
def test_extract_url_rejects_everything_else(text):
    assert links.extract_url(text) is None


def test_label_is_short_and_without_scheme():
    assert links.label("https://www.example.org/") == "www.example.org"
    assert links.label("https://example.org/a/b?q=1") == "example.org/a/b?q=1"
    long = links.label("https://example.org/" + "x" * 100, limit=20)
    assert len(long) == 20 and long.endswith("…")


def test_argv_with_url_appends_link():
    assert links.argv_with_url(BRAVE, "https://www.example.org/") == (
        "/snap/bin/brave", "--profile-directory=Default", "https://www.example.org/",
    )


def test_argv_with_url_refuses_non_links():
    with pytest.raises(ValueError):
        links.argv_with_url(BRAVE, "--headless")

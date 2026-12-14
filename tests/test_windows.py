import pytest

from browser_profiles.windows import browser_for_classes, close_question, count_by_browser


@pytest.mark.parametrize(
    "classes, browser",
    [
        (["google-chrome"], "chrome"),  # Wayland (26.04)
        (["Google-chrome", "google-chrome"], "chrome"),  # X11 WM_CLASS
        (["brave"], "brave"),  # Wayland, Snap (26.04)
        (["Brave-browser"], "brave"),  # X11
        (["com.brave.Browser"], "brave"),  # Flatpak
        (["firefox_firefox"], "firefox"),  # Snap unter Wayland
        (["Firefox"], "firefox"),
        (["org.mozilla.firefox"], "firefox"),
        ([None, "", "tilix", "brave"], "brave"),
    ],
)
def test_browser_for_classes(classes, browser):
    assert browser_for_classes(classes) == browser


@pytest.mark.parametrize("classes", [[], [None], ["tilix"], ["chromium"], ["google-chrome-beta"]])
def test_unknown_windows(classes):
    assert browser_for_classes(classes) is None


def test_count_by_browser():
    windows = [["google-chrome"], ["brave"], ["Google-chrome"], ["tilix"], ["brave"], ["brave"]]
    assert count_by_browser(windows) == {"chrome": 2, "brave": 3}


def test_close_question():
    assert close_question("Brave", 1) == "Das Fenster von Brave schließen?"
    assert close_question("Google Chrome", 3) == "Alle 3 Fenster von Google Chrome schließen?"

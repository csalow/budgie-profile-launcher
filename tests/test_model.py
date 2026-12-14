import pytest

from browser_profiles.model import brightness, is_dark


def test_brightness():
    assert brightness("#000000") == 0
    assert brightness("#ffffff") == pytest.approx(1)
    assert brightness("#0096C8") == brightness("#0096c8")
    assert brightness("blau") is None
    assert brightness("") is None


def test_dark_profile_colors_get_rim():
    # Echte Werte (Ubuntu Budgie 26.04): Brave "Personal", Chrome "Your Chrome", Chrome mit Bild.
    assert is_dark("#1f1f23")
    assert is_dark("#1f2020")
    assert is_dark("#182123")


def test_normal_colors_without_rim():
    assert not is_dark("#0096c8")  # Rückfallfarbe des Applets
    assert not is_dark("#a7abb7")
    assert not is_dark("unbekannt")

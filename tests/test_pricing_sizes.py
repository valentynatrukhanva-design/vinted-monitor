from vinted_monitor.pricing import usd_price
from vinted_monitor.sizes import us_size


def test_usd_price_formula():
    assert usd_price(30) == 27
    assert usd_price(37.5) == 34
    assert usd_price(0) == 0


def test_letter_sizes_unchanged():
    assert us_size("S", "clothing", None) == "S"
    assert us_size("M / 38 / 10", "clothing", "women") == "M"


def test_shoe_sizes_converted():
    assert us_size("38", "shoes", "women") == "US 7.5"
    assert us_size("43", "shoes", "men") == "US 9.5"


def test_clothing_numeric_converted():
    assert us_size("40", "clothing", "women") == "US 8"


def test_unknown_size_unchanged():
    assert us_size("One size", "other", None) == "One size"
    assert us_size("99", "shoes", "women") == "99"

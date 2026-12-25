import pytest

from vinted_monitor.app import _passes_category, run_once
from vinted_monitor.categories import PRESETS, keywords_for
from vinted_monitor.config import Config
from vinted_monitor.listing import Listing
from test_app import L, NOW, make


def lst(title, category=None):
    return Listing(id=1, domain="www.vinted.dk", url="u", title=title, brand="Nike", size="M", price_eur=10,
                   category=category)


@pytest.mark.parametrize("label,title", [
    ("Худи", "Nike hættetrøje sort"),                       # Danish
    ("Худи", "Bluza z kapturem Nike"),                      # Polish
    ("Худи", "Kapuzenpullover grau"),                       # German
    ("Худи", "Huvtröja grå"),                               # Swedish
    ("Худи", "Mikina s kapucí"),                            # Czech
    ("Худи", "Huppari musta"),                              # Finnish
    ("Худи", "Φούτερ με κουκούλα"),                         # Greek
    ("Худи", "Sudadera con capucha"),                       # Spanish
    ("Свитшоты и свитеры", "Strik sweater fra COS"),
    ("Свитшоты и свитеры", "Pull en laine"),
    ("Футболки и топы", "Koszulka Nike"),
    ("Рубашки", "Skjorte i hør"),
    ("Куртки и пальто", "Vinterjakke Fjällräven"),
    ("Куртки и пальто", "Kurtka puchowa"),
    ("Джинсы и брюки", "Levi's bukser"),
    ("Джинсы и брюки", "Spodnie jeansowe"),
    ("Платья", "Kjole med blomster"),
    ("Платья", "Robe longue"),
    ("Юбки", "Nederdel i læder"),
    ("Кроссовки", "Nike tenisky"),
    ("Обувь", "Støvler i ruskind"),
    ("Сумки", "Taske i læder"),
    ("Аксессуары", "Halstørklæde i uld"),
])
def test_titles_in_site_languages_match(label, title):
    assert _passes_category(Config(domains=["x"]), lst(title), keywords_for([label])), (label, title)


def test_danish_breadcrumb_also_counts():
    words = keywords_for(["Худи"])
    assert _passes_category(Config(domains=["x"]), lst("Nike sort", "Herre > Tøj > Hættetrøjer"), words)


def test_every_preset_has_many_languages():
    assert all(len(words) >= 15 for words in PRESETS.values())


def test_wrong_category_still_rejected():
    assert not _passes_category(Config(domains=["x"]), lst("Nike kjole"), keywords_for(["Худи"]))


def test_site_with_everything_filtered_is_reported(tmp_path):
    items = [L(1, title="Qwerty item one", category="Qwerty"), L(2, title="Qwerty item two", price_eur=11.0, category="Qwerty")]
    cfg, deps, vinted, tg = make(tmp_path, items, include_catalogs=["hoodie"])
    assert run_once(cfg, deps, NOW) == 0
    assert any("www.vinted.it" in w and "категори" in w for w in tg.warnings)

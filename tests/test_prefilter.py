import json
from pathlib import Path

from twn.filter.prefilter import ALIASES, generic_reason, mentions, prefilter

FIXTURE = Path(__file__).parent / "fixtures" / "finnhub_nvda_2026-12-06.json"


def test_fixture_real_headlines():
    """Titulares reales del dry-run del 2026-12-06 (feed de NVDA) con el veredicto esperado."""
    for n in json.loads(FIXTURE.read_text(encoding="utf-8")):
        v = prefilter(n["headline"], n["summary"], "NVDA")
        assert v.keep == n["_esperado_pasa_prefiltro"], (n["headline"], v)


def test_generic_patterns():
    assert generic_reason("5 Stocks to Buy Now") is not None
    assert generic_reason("Should You Avoid Nike's Stock, Even Down 80%?") == "consejo de compra"
    assert generic_reason("Prediction: The AI Trade Will Do This by the End of 2027") == "predicción"
    assert generic_reason("Could Ethereum Be Among the Best Bets?") == "cripto"
    assert generic_reason("Is It a Buy at $140? Here’s What I’m Doing") is not None  # apóstrofo tipográfico
    assert generic_reason("US Commerce Department adds export curbs on Nvidia H20 chips") is None
    assert generic_reason("Microsoft signs $10 billion cloud contract with OpenAI") is None


def test_mentions_ticker_and_alias():
    assert mentions("NVDA falls after hours", "NVDA")
    assert mentions("Jensen Huang testifies in Senate", "NVDA")
    assert mentions("Intel names new CFO", "INTC")
    assert not mentions("Artificial intelligence spending rises", "INTC")   # 'intel' no casa con intelligence
    assert mentions("Meta Platforms settles FTC case", "META")
    assert not mentions("Amazon expands drone delivery", "NVDA")


def test_must_mention_company():
    v = prefilter("Ford's Latest Move in Europe", "", "NVDA")
    assert not v.keep and v.reason == "no habla de la empresa"
    v = prefilter("Chipmaker faces probe", "Nvidia is under investigation by the DOJ.", "NVDA")
    assert v.keep and "resumen" in v.reason


def test_every_watchlist_ticker_has_aliases():
    from twn.config import load_settings
    assert set(load_settings()["watchlist"]) <= set(ALIASES)

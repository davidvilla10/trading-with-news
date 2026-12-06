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


def test_buy_advice_variants_from_real_run():
    # Se colaron en el dry-run real del 2026-12-06
    for t in ["Is Nvidia Stock a Buy Below $140?",
              "Nvidia Is Down 30%. Time to Load Up?",
              "This AI Chip Stock Is a No-Brainer Buy",
              "Micron: Buy, Sell, or Hold?",
              "Is Tesla Stock Cheap Right Now?",
              "Steve Jobs Once Said Apple Should Never Do This",
              "Top AI Stocks for December"]:
        assert generic_reason(t) is not None, t


def test_real_news_still_passes():
    for t, tk in [("Goldman Sachs upgrades Micron to Buy on memory pricing", "MU"),
                  ("Nvidia delays 10-Q filing, cites material weaknesses", "NVDA"),
                  ("Palantir says it was target of Chinese espionage", "PLTR"),
                  ("Musk proposes SpaceX-Tesla merger", "TSLA")]:
        assert prefilter(t, "", tk).keep, t


def test_article_about_other_company_is_dropped_in_every_other_feed():
    title = "ASML warns of slower EUV orders in 2027"
    summary = "ASML, which supplies TSMC and Intel, said orders would slow."
    assert prefilter(title, summary, "ASML").keep
    for tk in ("TSM", "INTC", "TSLA"):
        v = prefilter(title, summary, tk)
        assert not v.keep, tk
    # titular sin empresa: decide quién aparece primero en el resumen
    t2 = "Chip stocks slide on export fears"
    s2 = "Nvidia fell 4%, while AMD and Broadcom also dropped."
    assert prefilter(t2, s2, "NVDA").keep
    assert prefilter(t2, s2, "AMD").reason == "trata de otra empresa"
    # titular con dos empresas: pasa en ambas
    t3 = "Nvidia and AMD both hit by new China export rules"
    assert prefilter(t3, "", "NVDA").keep and prefilter(t3, "", "AMD").keep


def test_first_mentioned():
    from twn.filter.prefilter import first_mentioned
    assert first_mentioned("Microsoft and Nvidia sign deal") == "MSFT"
    assert first_mentioned("Nothing here") is None


def test_near_duplicate_only_catches_near_copies():
    from twn.filter.prefilter import near_duplicate, title_tokens
    seen = [title_tokens("Nvidia Delays 10-Q Filing, Cites Material Weakness")]
    assert near_duplicate("Nvidia delays its 10-Q filing, cites material weakness", seen)
    assert not near_duplicate("Nvidia's Q-10 Report Is Late. Here's What You Need to Know.", seen)
    assert not near_duplicate("", seen)


def test_screen_counts_near_duplicates():
    from twn.filter.pipeline import screen
    items = [{"title": "Nvidia delays 10-Q filing", "summary": ""},
             {"title": "Nvidia Delays 10-Q Filing", "summary": ""},
             {"title": "Nvidia wins Pentagon contract", "summary": ""}]
    kept, dropped = screen(items, "NVDA")
    assert [k["title"] for k in kept] == ["Nvidia delays 10-Q filing", "Nvidia wins Pentagon contract"]
    assert dropped["casi duplicado"] == 1


def test_analyst_opinion_dropped_but_rating_changes_pass():
    for t in ["Why One Wall Street Analyst Sees 60% Upside in Broadcom",   # modo sombra 2026-12-06
              "Analyst sees 25% upside for Nvidia",
              "Broadcom stock has 40% upside, says analyst",
              "Morgan Stanley raises Nvidia price target to $200"]:
        assert generic_reason(t) == "opinión de analista", t
    for t in ["Goldman Sachs upgrades Micron to Buy",
              "Goldman upgrades Micron to Buy, raises price target to $150",
              "Bank of America downgrades Tesla to Underperform",
              "Nvidia shares jump 5% after earnings beat"]:
        assert generic_reason(t) is None, t

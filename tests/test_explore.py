"""Exploración del NASDAQ-100, calibración en los avisos en tiempo real y texto de las 8-K: sin red."""
from twn.filter.pipeline import screen
from twn.ingest.edgar_text import document_url, filing_excerpt, html_to_text
from twn.learning import Calibration
from twn.live import LiveNotifier
from twn.universe import EXPLORE, WATCHLIST_INFO, explore_aliases, explore_batch, sector_of
from tests.test_learning import row
from tests.test_live import CFG, RANGE, rec

EXPLORE_CFG = dict(CFG, explore={"enabled": True, "min_confidence": 0.8, "max_per_day": 2,
                                 "skip_event_types": ["analista", "otro"]})


def notifier(tmp_path, sent, cfg=EXPLORE_CFG, calibration=None):
    def fake(token, chat, text, *, silent, parse_mode):
        sent.append((chat, text, silent))
    return LiveNotifier(cfg, token="T", chat_id="42", send_fn=fake, state_path=tmp_path / "live.jsonl",
                        out=lambda s: None, calibration=calibration)


def xrec(key, ticker="AMAT", conf=0.9, **kw):
    r = rec(key, "2026-12-14T15:00:00+00:00", ticker=ticker, **kw)
    r.update(explore=True, confidence=conf)
    return r


def test_universo_sin_solapes_y_rotacion():
    assert not set(EXPLORE) & set(WATCHLIST_INFO)
    assert len(EXPLORE) >= 70 and sector_of("AMAT") == "semiconductores" and sector_of("ZZZ") == "otro"
    t = ["A", "B", "C", "D", "E"]
    assert explore_batch(t, 0, 2) == (["A", "B"], 2)
    assert explore_batch(t, 4, 2) == (["E", "A"], 1)
    assert explore_batch(t, 7, 10) == (["C", "D", "E", "A", "B"], 2)
    assert explore_batch([], 3, 2) == ([], 0)


def test_prefiltro_con_alias_de_exploracion():
    items = [{"title": "Applied Materials wins record order from TSMC", "summary": ""},
             {"title": "Stocks rally on Fed hopes", "summary": ""}]
    kept, dropped = screen(items, "AMAT", explore_aliases())
    assert [k["title"] for k in kept] == [items[0]["title"]] and sum(dropped.values()) == 1


def test_exploracion_solo_oportunidades_claras_en_silencio(tmp_path):
    sent = []
    n = notifier(tmp_path, sent)
    assert not n.handle(xrec("b", conf=0.7))                       # poca confianza
    assert not n.handle(xrec("c", event_type="analista"))          # opinión
    assert not n.handle(xrec("d", direction="negative"))           # nunca cortos
    neg = xrec("e"); neg["range"] = dict(RANGE, action="ya_descontado")
    assert not n.handle(neg)                                       # ya se movió
    assert n.handle(xrec("a"))
    assert sent[-1][2] is True and "Fuera de tu lista" in sent[-1][1]
    assert not n.handle(xrec("a2"))                                # la misma empresa, una vez al día
    assert n.handle(xrec("f", ticker="LRCX"))
    assert not n.handle(xrec("g", ticker="KLAC"))                  # tope de exploración (2)
    off = notifier(tmp_path / "off", [], cfg=CFG)
    assert not off.handle(xrec("h", ticker="ADI"))                 # sin sección explore: nada


def test_tipo_que_falla_deja_de_sonar_y_badge(tmp_path):
    cal = Calibration([row(f"x{i}", i < 4) for i in range(20)], min_n=20)   # acuerdo 20%
    assert cal.failing("acuerdo")
    sent = []
    n = notifier(tmp_path, sent, calibration=cal)
    assert n.handle(rec("a", "2026-12-14T15:00:00+00:00"))   # sería urgente
    assert sent[-1][2] is True and "URGENTE" not in sent[-1][1]
    assert "🎯 En noticias así acierta 20% (N=20) · ⚠️ viene fallando" in sent[-1][1]
    # en cartera sigue siendo urgente (regla de David)
    assert n.handle(rec("b", "2026-12-14T15:05:00+00:00", ticker="AVGO"))
    assert sent[-1][2] is False and "URGENTE" in sent[-1][1]
    assert not n.handle(xrec("c"))   # exploración de un tipo que falla: no se envía


INDEX = """<table class="tableFile">
<tr><th>Seq</th><th>Description</th><th>Document</th><th>Type</th></tr>
<tr><td>1</td><td>8-K</td><td><a href="/ix?doc=/Archives/edgar/data/1045810/000104581026000099/nvda-20261119.htm">nvda-20261119.htm</a></td><td>8-K</td></tr>
<tr><td>2</td><td>PRESS RELEASE</td><td><a href="/Archives/edgar/data/1045810/000104581026000099/q3fy27pr.htm">q3fy27pr.htm</a></td><td>EX-99.1</td></tr>
<tr><td>3</td><td>CFO COMMENTARY</td><td><a href="/Archives/edgar/data/1045810/000104581026000099/q3cfo.htm">q3cfo.htm</a></td><td>EX-99.2</td></tr>
</table>"""
URL = "https://www.sec.gov/Archives/edgar/data/1045810/000104581026000099/0001045810-26-000099-index.htm"


def test_8k_busca_el_comunicado():
    assert document_url(INDEX, URL) == \
        "https://www.sec.gov/Archives/edgar/data/1045810/000104581026000099/q3fy27pr.htm"
    solo_8k = INDEX.split("<tr><td>2</td>")[0] + "</table>"
    assert document_url(solo_8k, URL).endswith("/nvda-20261119.htm")
    assert document_url("<html>nada</html>", URL) is None


def test_8k_extracto_y_fallos():
    assert html_to_text("<style>x{}</style><p>Revenue&nbsp;up <b>62%</b></p>") == "Revenue up 62%"
    pages = {URL: INDEX, "https://www.sec.gov/Archives/edgar/data/1045810/000104581026000099/q3fy27pr.htm":
             "<p>" + "Record revenue. " * 200 + "</p>"}
    ex = filing_excerpt(URL, pages.__getitem__, max_chars=100)
    assert ex.startswith("Record revenue.") and len(ex) == 100

    def falla(u):
        raise OSError("sin red")
    assert filing_excerpt(URL, falla) == "" and filing_excerpt(None, falla) == ""

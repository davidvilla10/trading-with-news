"""Precio reciente (Yahoo simulado) y rangos orientativos: sin red."""
import io
import json
import urllib.error
from datetime import date, datetime, timedelta, timezone

import pytest

from twn.backtest.reaction import Bar
from twn.market_hours import NY_TZ
from twn.prices import Snapshot, build_snapshot, daily_vol, fetch_snapshot
from twn.ranges import (RatioStats, news_factor, ReactionStats, compute_range, format_range, group_for,
                        load_events, ratio_stats, reaction_stats)

UTC = timezone.utc


def ny(d: date, hh: int, mm: int = 0) -> datetime:
    return datetime(d.year, d.month, d.day, hh, mm, tzinfo=NY_TZ).astimezone(UTC)


def trading_days(start: date, n: int) -> list[date]:
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def yahoo_payload(days, closes, price=None, price_time=None) -> str:
    meta = {}
    if price is not None:
        meta = {"regularMarketPrice": price, "regularMarketTime": int(price_time.timestamp())}
    ts = [int(ny(d, 9, 30).timestamp()) for d in days]
    return json.dumps({"chart": {"result": [{
        "meta": meta, "timestamp": ts,
        "indicators": {"quote": [{"open": closes, "close": closes}]}}], "error": None}})


# 30 sesiones desde el lunes 2026-10-19 (sin festivos de NYSE en medio); alterna +2% / -2%.
DAYS = trading_days(date(2026, 10, 19), 30)
CLOSES = [100.0]
for i in range(29):
    CLOSES.append(CLOSES[-1] * (1.02 if i % 2 == 0 else 0.98))
LAST = DAYS[-1]


def test_daily_vol_mediana_de_movimientos():
    bars = [Bar(d, c, c) for d, c in zip(DAYS, CLOSES)]
    vol, n = daily_vol(bars, 20)
    assert n == 20 and vol == pytest.approx(0.02)


def test_snapshot_mercado_abierto_excluye_barra_parcial():
    # A las 11:00 del último día la sesión no ha cerrado: referencia = cierre del día anterior.
    now = ny(LAST, 11, 0)
    closes = CLOSES[:-1] + [999.0]   # barra parcial absurda: no debe entrar en la volatilidad
    snap = build_snapshot("NVDA", yahoo_payload(DAYS, closes, 110.0, now - timedelta(minutes=2)), now)
    assert snap.ref_day == DAYS[-2].isoformat()
    assert snap.ref_close == pytest.approx(CLOSES[-2])
    assert snap.vol_daily == pytest.approx(0.02)
    assert snap.price == 110.0 and not snap.stale


def test_snapshot_tras_el_cierre_usa_el_dia():
    now = ny(LAST, 17, 0)
    snap = build_snapshot("NVDA", yahoo_payload(DAYS, CLOSES, CLOSES[-1], ny(LAST, 16, 0)), now)
    assert snap.ref_day == LAST.isoformat()
    assert snap.move_since_ref == pytest.approx(0.0)


def test_snapshot_precio_desfasado_con_mercado_abierto():
    now = ny(LAST, 12, 0)
    snap = build_snapshot("NVDA", yahoo_payload(DAYS, CLOSES, 100.0, now - timedelta(hours=1)), now)
    assert snap.stale


def test_snapshot_sin_precio_en_vivo_usa_ultimo_cierre():
    now = ny(LAST, 18, 0)
    snap = build_snapshot("NVDA", yahoo_payload(DAYS, CLOSES), now)
    assert snap.price == pytest.approx(CLOSES[-1])


def test_snapshot_precio_del_futuro_se_recorta():
    now = ny(LAST, 18, 0)
    snap = build_snapshot("NVDA", yahoo_payload(DAYS, CLOSES, 101.0, now + timedelta(hours=1)), now)
    assert snap.price_time_utc == now


def test_snapshot_exige_zona_horaria():
    with pytest.raises(ValueError):
        build_snapshot("NVDA", yahoo_payload(DAYS, CLOSES), datetime(2026, 12, 1, 12))


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_fetch_snapshot_reintenta_y_no_usa_red():
    payload = yahoo_payload(DAYS, CLOSES, 105.0, ny(LAST, 16, 0)).encode()
    llamadas = []

    def opener(req, timeout):
        llamadas.append(req.full_url)
        if len(llamadas) == 1:
            raise urllib.error.URLError("timed out")
        return FakeResp(payload)

    snap = fetch_snapshot("AMD", ny(LAST, 17, 0), sleep=lambda s: None, opener=opener)
    assert len(llamadas) == 2 and "AMD" in llamadas[0]
    assert snap.price == 105.0


# ---- reacción histórica ---------------------------------------------------------------

def ev(t, abn, timing="post", form="8-K", items=("2.02", "9.01")):
    from twn.backtest.reaction import event_groups
    return {"t_utc": t, "ticker": "X", "timing": timing, "abn_d0": abn,
            "groups": event_groups(form, list(items))}


T0 = datetime(2026, 1, 1, tzinfo=UTC)


def test_reaction_stats_sin_look_ahead():
    evs = [ev(T0 + timedelta(days=i), 0.05) for i in range(10)]
    evs.append(ev(T0 + timedelta(days=100), 0.50))   # posterior a la alerta: no cuenta
    s = reaction_stats(evs, "2.02 resultados", before=T0 + timedelta(days=50), min_n=5)
    assert s.n == 10 and s.median_abs == pytest.approx(0.05) and s.reliable


def test_reaction_stats_momento_si_hay_bastante_n():
    evs = [ev(T0 + timedelta(days=i), 0.10, "post") for i in range(6)]
    evs += [ev(T0 + timedelta(days=10 + i), -0.02, "pre") for i in range(6)]
    fin = T0 + timedelta(days=60)
    assert reaction_stats(evs, "2.02 resultados", fin, 5, timing="post").median_abs == pytest.approx(0.10)
    # Con min_n mayor que los "post", se usan todos los momentos y el timing queda en None
    s = reaction_stats(evs, "2.02 resultados", fin, 8, timing="post")
    assert s.timing is None and s.n == 12


def test_reaction_stats_poco_fiable_y_vacio():
    evs = [ev(T0, 0.03)]
    s = reaction_stats(evs, "2.02 resultados", T0 + timedelta(days=1), 20)
    assert s.n == 1 and not s.reliable
    assert reaction_stats(evs, "1.01 acuerdo material", T0 + timedelta(days=1), 20) is None


def test_group_for():
    assert group_for(form="8-K", items=["2.02", "9.01"]) == "2.02 resultados"
    assert group_for(form="6-K") == "6-K (sin items)"
    assert group_for(event_type="resultados", title="Nvidia Q3 earnings beat") == "2.02 resultados"
    assert group_for(event_type="acuerdo") == "1.01 acuerdo material"
    assert group_for(event_type="directivos") == "5.02 cambios en directivos"
    # Sin grupo comparable: None (se usa la volatilidad del valor), nunca el 8.01 de cajón
    for tipo in ("gobierno", "regulacion", "demanda", "otro", "desconocido", None):
        assert group_for(event_type=tipo, title="x") is None


def test_group_for_resultados_que_no_son_resultados():
    # Casos de la prueba real: matriculaciones de TSLA no son un 8-K de resultados
    assert group_for(event_type="resultados",
                     title="Tesla Europe registrations jump 63% in November") is None
    assert group_for(event_type="resultados", title="Microsoft raises full-year guidance") == "2.02 resultados"


def test_load_events(tmp_path):
    p = tmp_path / "events.csv"
    p.write_text("t_utc,ticker,form,items,timing,abn_d0\n"
                 "2026-03-01T21:00:00+00:00,NVDA,8-K,\"2.02,9.01\",post,0.07\n"
                 "2026-03-02T21:00:00+00:00,NVDA,8-K,8.01,post,\n", encoding="utf-8")
    evs = load_events(p)
    assert len(evs) == 1 and evs[0]["groups"] == ["2.02 resultados"]


# ---- rangos ---------------------------------------------------------------------------

def snap(price=102.0, ref=100.0, vol=0.02, stale=False):
    return Snapshot("NVDA", price, T0, ref, "2026-01-01", vol, 20, stale)


STATS = ReactionStats("2.02 resultados", "post", 168, 0.07, 0.15, True)


def test_positivo_zona_de_compra():
    r = compute_range(snap(), "positive", STATS, stop_pct=0.05)
    assert r["action"] == "zona_compra"
    assert r["entry_low"] == pytest.approx(round(102 * (1 - 0.07 / 2), 2))
    assert r["entry_high"] == pytest.approx(round(102 * (1 + 0.07 / 4), 2))
    assert r["stop_capped"]   # el suelo del rango (93) está más lejos que el 5%: manda settings
    assert r["no_chase_above"] == pytest.approx(107.0)
    assert r["stop"] == pytest.approx(96.9)
    assert r["entry_low"] < r["entry_high"] <= r["no_chase_above"]
    # Stop del 5% con una reacción típica de ±7%: 96,9 cae dentro del rango 93-107
    assert r["reliable"] and r["stop_in_noise"]


def test_stop_fuera_del_rango_tipico_no_avisa():
    pequeño = ReactionStats("5.02 cambios en directivos", None, 50, 0.02, 0.04, True)
    r = compute_range(snap(price=100.5, vol=0.01), "positive", pequeño, stop_pct=0.05)
    assert r["stop"] < r["typical_low"] and not r["stop_in_noise"]


def test_zona_depende_del_tipo_de_evento():
    grande = compute_range(snap(price=101.0), "positive", STATS, stop_pct=0.05)
    pequeño = compute_range(snap(price=101.0), "positive",
                            ReactionStats("5.02 cambios en directivos", None, 50, 0.03, 0.06, True),
                            stop_pct=0.05)
    assert grande["entry_low"] < pequeño["entry_low"]
    assert grande["no_chase_above"] > pequeño["no_chase_above"]


def test_positivo_ya_descontado():
    r = compute_range(snap(price=108.0), "positive", STATS, stop_pct=0.05)
    assert r["action"] == "ya_descontado" and r["entry_low"] is None and r["stop"] is None


def test_zona_de_compra_no_supera_el_techo():
    r = compute_range(snap(price=106.5, vol=0.02), "positive", STATS, stop_pct=0.05)
    assert r["entry_high"] == pytest.approx(107.0)


def test_negativo_sin_posicion_no_hay_cortos():
    r = compute_range(snap(), "negative", STATS, stop_pct=0.05, held=False)
    assert r["action"] == "sin_accion"
    assert all(r[k] is None for k in ("entry_low", "entry_high", "stop", "reduce_low", "reduce_high"))


def test_negativo_con_posicion_zona_para_reducir():
    r = compute_range(snap(), "negative", STATS, stop_pct=0.05, held=True)
    assert r["action"] == "zona_reducir" and r["reduce_low"] < 102 < r["reduce_high"]


def test_sin_historico_usa_volatilidad_y_marca_poco_fiable():
    r = compute_range(snap(), "positive", None, stop_pct=0.05)
    assert r["typical_from"] == "volatilidad" and r["n"] == 0 and not r["reliable"]
    # Sin ratio histórico: 2% diario × 2 (día con noticia) = ±4%
    assert r["typical"] == pytest.approx(0.04) and r["no_chase_above"] == pytest.approx(104.0)
    assert r["action"] == "zona_compra"
    assert any("poco fiable" in line for line in format_range(r, 20))


def test_sin_grupo_usa_volatilidad_del_valor_por_ratio():
    ratio = RatioStats("NVDA", 30, 3.0, 6.0, True)
    r = compute_range(snap(vol=0.02), "positive", None, stop_pct=0.05, ratio=ratio)
    assert r["typical"] == pytest.approx(0.06) and r["p90"] == pytest.approx(0.12)
    assert r["n"] == 30 and r["reliable"]
    txt = "\n".join(format_range(r, 20))
    assert "× 3,0" in txt and "de NVDA" in txt and "N=30" in txt and "poco fiable" not in txt


def test_ratio_stats_propio_o_de_todas_sin_look_ahead():
    def e(t, ticker, ratio):
        return {"t_utc": t, "ticker": ticker, "ratio": ratio, "abn_d0": 0.0, "timing": "post",
                "groups": []}
    evs = [e(T0 + timedelta(days=i), "NVDA", 3.0) for i in range(5)]
    evs += [e(T0 + timedelta(days=i), "AMD", 1.0) for i in range(5)]
    evs.append(e(T0 + timedelta(days=99), "NVDA", 50.0))   # posterior: no cuenta
    fin = T0 + timedelta(days=30)
    propio = ratio_stats(evs, fin, 5, ticker="NVDA")
    assert propio.scope == "NVDA" and propio.n == 5 and propio.median == pytest.approx(3.0)
    todas = ratio_stats(evs, fin, 11, ticker="NVDA")
    assert todas.scope == "todas" and todas.n == 10 and not todas.reliable
    assert ratio_stats([], fin, 5, ticker="NVDA") is None


def test_stop_dentro_del_ruido():
    r = compute_range(snap(vol=0.04), "positive", STATS, stop_pct=0.05)
    assert r["stop_in_noise"]


def test_precio_desfasado_no_es_fiable():
    r = compute_range(snap(stale=True), "positive", STATS, stop_pct=0.05)
    assert not r["reliable"]
    assert any("desfasado" in line for line in format_range(r, 20))


def test_formato_muestra_n_y_no_recomienda():
    lines = format_range(compute_range(snap(), "positive", STATS, stop_pct=0.05), 20)
    txt = "\n".join(lines)
    assert "N=168" in txt and "poco fiable" not in txt
    assert "Zona orientativa de compra" in txt and "La decisión es tuya" in txt
    pocos = ReactionStats("2.02 resultados", None, 5, 0.07, 0.15, False)
    assert "poco fiable" in "\n".join(format_range(compute_range(snap(), "positive", pocos,
                                                                 stop_pct=0.05), 20))


def test_formato_nunca_habla_de_cortos_ni_apalancamiento():
    for d in ("positive", "negative", "neutral"):
        for held in (False, True):
            txt = "\n".join(format_range(compute_range(snap(), d, STATS, stop_pct=0.05, held=held), 20)).lower()
            assert "apalanc" not in txt
            assert "vende en corto" not in txt and "ponte corto" not in txt


def test_direccion_invalida():
    with pytest.raises(ValueError):
        compute_range(snap(), "up", STATS, stop_pct=0.05)


def test_news_factor_tipo_y_confianza():
    assert news_factor(3.0, None, None) == pytest.approx(3.0)
    assert news_factor(3.0, "gobierno", 1.0) == pytest.approx(4.5)
    assert news_factor(3.0, "otro", 1.0) == pytest.approx(2.25)
    assert news_factor(3.0, "acuerdo", 0.5) == pytest.approx(2.0)     # mitad del extra
    assert news_factor(3.0, "otro", 0.0) == pytest.approx(1.0)        # nunca menos que un día normal
    assert news_factor(0.5, "otro", 1.0) == pytest.approx(1.0)


def test_sin_grupo_la_zona_depende_del_tipo_y_la_confianza():
    """Caso real de TSLA: varias noticias sin grupo comparable daban la misma zona."""
    ratio = RatioStats("TSLA", 30, 2.0, 4.0, True)
    s = snap(price=100.0, vol=0.02)

    def zona(tipo, conf):
        r = compute_range(s, "positive", None, stop_pct=0.05, ratio=ratio,
                          event_type=tipo, confidence=conf)
        return (r["entry_low"], r["entry_high"], r["no_chase_above"])

    zonas = {zona("gobierno", 0.9), zona("resultados", 0.9), zona("otro", 0.9),
             zona("resultados", 0.6)}
    assert len(zonas) == 4
    # Más confianza o un tipo que mueve más → rango más ancho
    assert zona("gobierno", 0.9)[2] > zona("resultados", 0.9)[2] > zona("resultados", 0.6)[2]


def test_formato_fallback_explica_ajustes():
    ratio = RatioStats("TSLA", 30, 2.0, 4.0, True)
    r = compute_range(snap(price=100.0), "positive", None, stop_pct=0.05, ratio=ratio,
                      event_type="gobierno", confidence=0.8)
    txt = "\n".join(format_range(r, 20))
    assert "por ser «gobierno», supuesto" in txt and "confianza 0,80" in txt and "N=30" in txt


def test_zona_y_stop_salen_del_rango_de_la_noticia():
    """Caso real: TSLA/NVDA daban la misma zona y el mismo stop para cualquier noticia."""
    ratio = RatioStats("TSLA", 30, 2.0, 4.0, True)
    s = snap(price=100.0, vol=0.015)

    def niveles(tipo, conf):
        r = compute_range(s, "positive", None, stop_pct=0.05, ratio=ratio,
                          event_type=tipo, confidence=conf)
        return r["entry_low"], r["entry_high"], r["stop"]

    a, b, c = niveles("otro", 0.6), niveles("acuerdo", 0.8), niveles("gobierno", 0.9)
    assert len({a, b, c}) == 3
    assert a[0] > b[0] > c[0] and a[2] > b[2] >= c[2]     # más reacción → zona y stop más abajo
    for low, _, stop in (a, b, c):
        assert 95.0 <= stop < low                         # nunca más lejos que el 5% de settings


def test_grupo_estrecho_no_encoge_el_rango():
    """Caso real: el retraso del 10-Q de NVDA etiquetado como «directivos» (5.02, ±2%)."""
    estrecho = ReactionStats("5.02 cambios en directivos", None, 60, 0.02, 0.05, True)
    ratio = RatioStats("NVDA", 30, 2.5, 5.0, True)
    r = compute_range(snap(price=100.0, vol=0.02), "positive", estrecho, stop_pct=0.05,
                      ratio=ratio, event_type="directivos", confidence=0.9)
    assert r["typical_from"] == "volatilidad" and r["typical"] == pytest.approx(0.02 * 2.35)
    txt = "\n".join(format_range(r, 20))
    assert "«5.02 cambios en directivos» daría ±2,0% (N=60)" in txt
    assert "Sin histórico comparable" not in txt and "Reacción del propio valor" in txt


def test_grupo_poco_fiable_no_se_usa():
    pocos = ReactionStats("1.01 acuerdo material", None, 5, 0.20, 0.30, False)
    r = compute_range(snap(price=100.0), "positive", pocos, stop_pct=0.05,
                      ratio=RatioStats("NVDA", 30, 2.0, 4.0, True))
    assert r["typical_from"] == "volatilidad"

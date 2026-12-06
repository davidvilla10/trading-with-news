"""Precio reciente (Yahoo simulado) y rangos orientativos: sin red."""
import io
import json
import urllib.error
from datetime import date, datetime, timedelta, timezone

import pytest

from twn.backtest.reaction import Bar
from twn.market_hours import NY_TZ
from twn.prices import Snapshot, build_snapshot, daily_vol, fetch_snapshot
from twn.ranges import (ReactionStats, compute_range, format_range, group_for, load_events,
                        reaction_stats)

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
    assert group_for(event_type="resultados") == "2.02 resultados"
    assert group_for(event_type="desconocido") == "8.01 otros eventos"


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
    assert r["entry_low"] == pytest.approx(102 * 0.99)
    assert r["entry_high"] == pytest.approx(102 * 1.005)
    assert r["no_chase_above"] == pytest.approx(107.0)
    assert r["stop"] == pytest.approx(96.9)
    assert r["entry_low"] < r["entry_high"] <= r["no_chase_above"]
    assert r["reliable"] and not r["stop_in_noise"]


def test_positivo_ya_descontado():
    r = compute_range(snap(price=108.0), "positive", STATS, stop_pct=0.05)
    assert r["action"] == "ya_descontado" and r["entry_low"] is None and r["stop"] is None


def test_zona_de_compra_no_supera_el_techo():
    r = compute_range(snap(price=106.9, vol=0.05), "positive", STATS, stop_pct=0.05)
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
    assert r["no_chase_above"] == pytest.approx(102.0)   # 100 * (1 + 2%): ya descontado
    assert r["action"] == "ya_descontado"
    assert any("poco fiable" in line for line in format_range(r, 20))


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

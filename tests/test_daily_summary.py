"""Resumen diario del cierre: sin red, con precios simulados."""
import json
from datetime import date, datetime, timedelta, timezone

from twn.backtest.reaction import Bar
from twn.daily_summary import (TELEGRAM_LIMIT, Candle, DayPrices, bench_move, build_summary,
                               day_prices, in_period, outcome, parse_intraday, session_alerts)
from twn.scheduler import summary_command
from twn.telegram_format import TEST_HEADER

DAY = date(2026, 12, 7)   # lunes: sesión 14:30-21:00 UTC (15:30-22:00 Madrid)

BUY = {"action": "zona_compra", "price": 100.0, "ref_close": 99.0, "moved": 0.01,
       "entry_low": 97.0, "entry_high": 98.0, "no_chase_above": 101.0, "stop": 95.0,
       "typical": 0.03, "typical_low": 97.0, "typical_high": 103.0, "n": 30}
INFO = {"action": "sin_accion", "price": 50.0, "ref_close": 52.0, "moved": -0.04,
        "typical": 0.03, "typical_low": 48.0, "typical_high": 52.0, "n": 5}


def rec(key, created, ticker="NVDA", direction="positive", rng=BUY, title="titular"):
    return {"key": key, "created_utc": created, "ticker": ticker, "source": "Finnhub",
            "title": title, "direction": direction, "range": rng}


def utc(h, m=0, d=7):
    return datetime(2026, 12, d, h, m, tzinfo=timezone.utc)


def test_solo_avisos_de_la_sesion_ordenados():
    recs = [rec("b", "2026-12-07T20:59:00+00:00"), rec("a", "2026-12-07T14:30:00+00:00"),
            rec("pre", "2026-12-07T14:10:00+00:00"), rec("post", "2026-12-07T21:00:00+00:00"),
            rec("otro", "2026-12-08T15:00:00+00:00")]
    assert [r["key"] for r in session_alerts(recs, DAY)] == ["a", "b"]
    assert session_alerts(recs, date(2026, 12, 25)) == []   # Navidad: sin sesión


def test_sesion_corta_nochebuena():
    recs = [rec("a", "2026-12-24T17:59:00+00:00"), rec("b", "2026-12-24T18:30:00+00:00")]
    assert [r["key"] for r in session_alerts(recs, date(2026, 12, 24))] == ["a"]


def test_resultado_compra_y_zona_sin_look_ahead():
    r = rec("a", utc(15).isoformat())
    # la vela de antes del aviso toca la zona, pero no cuenta; después no baja de 98,5
    velas = (Candle(utc(14, 55), 97.5, 99.0), Candle(utc(15), 98.5, 99.0), Candle(utc(20, 55), 99.0, 102.0))
    o = outcome(r, DayPrices(close=102.0, candles=velas), 1000)
    assert abs(o["ret"] - 0.02) < 1e-9 and abs(o["pnl"] - 20.0) < 1e-9
    assert o["acierta"] is True and o["zone_touched"] is False and o["zone_pnl"] is None

    velas2 = velas + (Candle(utc(16), 97.9, 98.0),)
    o2 = outcome(r, DayPrices(close=102.0, candles=velas2), 1000)
    assert o2["zone_touched"] is True and abs(o2["zone_ret"] - (102 / 98 - 1)) < 1e-9


def test_negativa_sin_compra_ni_cortos():
    o = outcome(rec("n", utc(16).isoformat(), direction="negative", rng=INFO),
                DayPrices(close=48.0), 1000)
    assert o["pnl"] is None and o["acierta"] is True and abs(o["ret"] + 0.04) < 1e-9


def test_sin_precio_no_rompe():
    o = outcome(rec("a", utc(15).isoformat()), None, 1000)
    assert o["ret"] is None and o["pnl"] is None


def test_mensaje_marcado_prueba_con_hora_madrid_y_balance():
    alerts = [rec("a", utc(15, 5).isoformat(), title="Nvidia <firma> acuerdo"),
              rec("n", utc(16).isoformat(), ticker="INTC", direction="negative", rng=INFO)]
    prices = {"NVDA": DayPrices(close=102.0), "INTC": DayPrices(close=51.0)}
    msgs = build_summary(DAY, alerts, prices, notional=1000, min_n=20, bench=(100.0, 101.0))
    assert len(msgs) == 1
    m = msgs[0]
    assert m.startswith(TEST_HEADER) and "07/12/2026" in m
    assert "16:05" in m and "17:00" in m                 # hora de Madrid
    assert "&lt;firma&gt;" in m                          # texto de terceros escapado
    assert "+20,00 $" in m and "dirección fallida" in m
    assert "N=2 avisos (poco fiable" in m and "QQQ" in m and "+1,0%" in m
    assert "corto" not in m.replace("sin cortos", "")    # nunca sugiere cortos


def test_dia_sin_avisos_avisa_igual():
    msgs = build_summary(DAY, [], {}, notional=1000, min_n=20)
    assert len(msgs) == 1 and "no hubo avisos" in msgs[0]


def test_parte_mensajes_largos():
    alerts = [rec(str(i), (utc(15) + timedelta(minutes=i)).isoformat(), title="x" * 140)
              for i in range(60)]
    msgs = build_summary(DAY, alerts, {"NVDA": DayPrices(close=101.0)}, notional=1000, min_n=20)
    assert len(msgs) > 1 and all(len(m) <= TELEGRAM_LIMIT for m in msgs)
    assert "Balance del día" in msgs[-1]


def test_parse_intraday_solo_sesion():
    ts = [int(utc(14, 25).timestamp()), int(utc(14, 30).timestamp()), int(utc(20, 55).timestamp()),
          int(utc(21, 0).timestamp())]
    payload = json.dumps({"chart": {"result": [{"timestamp": ts, "indicators": {"quote": [
        {"low": [1.0, 2.0, 3.0, 4.0], "close": [1.5, 2.5, 3.5, None]}]}}]}})
    dp = parse_intraday(payload, DAY)
    assert dp.close == 3.5 and [c.low for c in dp.candles] == [2.0, 3.0]


def test_day_prices_prefiere_cierre_diario_y_tolera_fallos():
    velas = DayPrices(close=10.0, candles=(Candle(utc(15), 9.0, 10.0),))
    dp = day_prices("X", DAY, intraday_fn=lambda t, d: velas,
                    daily_fn=lambda t, d: [Bar(DAY, 9.5, 10.2)], out=lambda s: None)
    assert dp.close == 10.2 and dp.candles == velas.candles

    def roto(t, d):
        raise OSError("sin red")
    assert day_prices("X", DAY, intraday_fn=roto, daily_fn=roto, out=lambda s: None) is None
    assert day_prices("X", DAY, intraday_fn=roto, daily_fn=lambda t, d: [Bar(DAY, 1, 2)],
                      out=lambda s: None).close == 2


def test_bench_move():
    bars = [Bar(date(2026, 12, 4), 1, 100.0), Bar(DAY, 1, 102.0)]
    assert bench_move(DAY, daily_fn=lambda t, d: bars) == (100.0, 102.0)
    assert bench_move(date(2026, 12, 8), daily_fn=lambda t, d: bars) is None


def test_periodo_configurable():
    cfg = {"daily_summary": {"enabled": True, "until": "2026-12-22"}}
    assert in_period(date(2026, 12, 22), cfg) and not in_period(date(2026, 12, 23), cfg)
    assert not in_period(DAY, {"daily_summary": {"enabled": False}})
    assert not in_period(DAY, {})


def test_comando_programado():
    assert summary_command("py")[1] == "run_daily_summary.py"
    assert "--dry-run" not in summary_command("py")


def test_cartera_marcada_y_zona_para_reducir():
    red = {**INFO, "action": "zona_reducir", "reduce_low": 49.0, "reduce_high": 51.0}
    alerts = [rec("n", utc(16).isoformat(), ticker="AVGO", direction="negative", rng=red)]
    m = build_summary(DAY, alerts, {"AVGO": DayPrices(close=48.0)}, notional=1000, min_n=20,
                      held={"AVGO"})[0]
    assert "📌 en cartera" in m and "zona para reducir 49,00 $ – 51,00 $" in m
    assert "dirección acertada" in m

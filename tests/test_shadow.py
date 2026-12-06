"""Modo sombra: avisos de prueba con rango, registro y evaluación. Sin red ni Telegram."""
import json
from datetime import date, datetime, timedelta, timezone

import pytest

from twn.backtest.reaction import Bar
from twn.market_hours import NY_TZ
from twn.prices import Snapshot
from twn.shadow import (HEADER, ShadowLog, ShadowRunner, evaluate_record, record_key,
                        summarize_evaluations, timing_at)
from tests.test_llm_classifier import TICKERS, _r, fake_client

UTC = timezone.utc
CFG = {"alerts": {"min_n_reliable": 3}, "risk": {"suggested_stop_pct": 0.05}}
NOW = datetime(2026, 12, 7, 18, 0, tzinfo=UTC)   # lunes, 13:00 en Nueva York: mercado abierto


def snap(ticker="NVDA", now=NOW):
    return Snapshot(ticker, 102.0, now, 100.0, "2026-12-04", 0.02, 20, False)


def ev(days_before, abn, timing="intra"):
    from twn.backtest.reaction import event_groups
    return {"t_utc": NOW - timedelta(days=days_before), "ticker": "X", "timing": timing,
            "abn_d0": abn, "groups": event_groups("8-K", ["2.02"])}


EVENTS = [ev(30 + i, 0.07) for i in range(5)] + [ev(-10, 0.90)]   # el último es del futuro


def runner(tmp_path, snapshot_fn=None, out=None):
    return ShadowRunner(CFG, ShadowLog(tmp_path / "alerts.jsonl"), EVENTS,
                        snapshot_fn=snapshot_fn or (lambda t, now: snap(t, now)),
                        clock=lambda: NOW, out=out if out is not None else (lambda s: None))


def handle(r, **kw):
    base = dict(ticker="NVDA", source="Finnhub X", title="Nvidia beats estimates",
                published_at=(NOW - timedelta(minutes=5)).isoformat(), direction="positive",
                group="2.02 resultados", confidence=0.9, event_type="resultados",
                reason="resultados mejores de lo esperado")
    base.update(kw)
    return r.handle(**base)


def test_aviso_sombra_marcado_y_guardado(tmp_path):
    impreso = []
    r = runner(tmp_path, out=impreso.append)
    rec = handle(r)
    assert rec is not None and rec["range"]["action"] == "zona_compra"
    # Sin look-ahead: el evento "del futuro" (0.90) no entra en la reacción típica
    assert rec["range"]["n"] == 5 and rec["range"]["typical"] == pytest.approx(0.07)
    assert impreso[0].startswith(HEADER) and "N=5" in impreso[0]
    guardado = json.loads((tmp_path / "alerts.jsonl").read_text(encoding="utf-8").strip())
    assert guardado["key"] == rec["key"] and guardado["created_utc"] == NOW.isoformat()


def test_mismo_titular_no_se_repite(tmp_path):
    r = runner(tmp_path)
    assert handle(r) is not None
    assert handle(r, title="  NVIDIA beats   estimates ") is None
    # Otra ejecución, mismo fichero: tampoco
    assert handle(runner(tmp_path)) is None
    assert len(ShadowLog(tmp_path / "alerts.jsonl").read()) == 1


def test_noticia_vieja_no_genera_aviso(tmp_path):
    r = runner(tmp_path)
    assert handle(r, published_at=(NOW - timedelta(days=3)).isoformat()) is None


def test_fallo_de_precio_no_para_y_se_cachea(tmp_path):
    llamadas, impreso = [], []

    def roto(t, now):
        llamadas.append(t)
        raise TimeoutError("yahoo")

    r = runner(tmp_path, snapshot_fn=roto, out=impreso.append)
    assert handle(r) is None
    assert handle(r, title="otra noticia") is None
    assert llamadas == ["NVDA"] and "sin precio" in impreso[0]


def test_negativa_sin_posicion_no_propone_nada(tmp_path):
    rec = handle(runner(tmp_path), direction="negative")
    assert rec["range"]["action"] == "sin_accion"


def test_log_ignora_lineas_rotas(tmp_path):
    p = tmp_path / "alerts.jsonl"
    p.write_text('{"key": "a"}\nno es json\n\n', encoding="utf-8")
    log = ShadowLog(p)
    assert log.seen("a") and len(log.read()) == 1


def test_timing_at():
    def ny(d, h, m=0):
        return datetime(d.year, d.month, d.day, h, m, tzinfo=NY_TZ).astimezone(UTC)
    lunes = date(2026, 12, 7)
    assert timing_at(ny(lunes, 8)) == "pre"
    assert timing_at(ny(lunes, 10)) == "intra"
    assert timing_at(ny(lunes, 16, 30)) == "post"
    assert timing_at(ny(date(2026, 12, 5), 10)) == "post"     # sábado
    assert timing_at(ny(date(2026, 12, 24), 14)) == "post"    # cierre anticipado a las 13:00


# ---- evaluación ------------------------------------------------------------------------

def rec_con(direction="positive", stop=96.9, action="zona_compra", created=NOW, ref_day="2026-12-04"):
    return {"key": "k", "ticker": "NVDA", "direction": direction, "created_utc": created.isoformat(),
            "ref_day": ref_day,
            "range": {"price": 102.0, "ref_close": 100.0, "action": action, "typical_low": 93.0,
                      "typical_high": 107.0, "stop": stop}}


def bars(closes, start=date(2026, 12, 4)):
    out, d = [], start
    for c in closes:
        while d.weekday() >= 5:
            d += timedelta(days=1)
        out.append(Bar(d, c, c))
        d += timedelta(days=1)
    return out


def bench(closes, start=date(2026, 12, 4)):
    return {b.day: b for b in bars(closes, start)}


FLAT = bench([400.0] * 10)


def test_evaluacion_sin_look_ahead_y_acierto():
    # 4-dic (viernes) cierra antes del aviso: no cuenta. d0 = 7-dic, d1 = 8-dic.
    ev_ = evaluate_record(rec_con(), bars([100.0, 104.0, 105.0]), FLAT)
    assert ev_["d0_day"] == "2026-12-07"
    assert ev_["ret_d1"] == pytest.approx(105 / 102 - 1)
    # Aviso con mercado abierto: la acción se mide desde el cierre de referencia (100)
    assert ev_["abn_d1"] == pytest.approx(0.05)
    assert ev_["acierta"] is True and ev_["en_rango"] is True and ev_["stop_tocado"] is False


def test_rally_de_mercado_no_cuenta_como_acierto():
    """La acción sube un 3%, pero el índice sube un 5% (rally de diciembre): es un fallo."""
    rally = bench([400.0, 410.0, 420.0])
    ev_ = evaluate_record(rec_con(), bars([100.0, 102.0, 103.0]), rally)
    assert ev_["ret_d1"] > 0 and ev_["bench_d1"] == pytest.approx(0.05)
    assert ev_["abn_d1"] == pytest.approx(0.03 - 0.05)
    assert ev_["acierta"] is False


def test_aviso_fuera_de_mercado_se_mide_desde_su_precio():
    sabado = datetime(2026, 12, 5, 15, 0, tzinfo=UTC)
    ev_ = evaluate_record(rec_con(created=sabado), bars([100.0, 102.0, 107.1]), FLAT)
    assert ev_["abn_d1"] == pytest.approx(107.1 / 102 - 1)


def test_sin_indice_no_hay_acierto():
    ev_ = evaluate_record(rec_con(), bars([100.0, 104.0, 105.0]))
    assert ev_["abn_d1"] is None and ev_["acierta"] is None
    assert any("Sin datos de QQQ" in l for l in summarize_evaluations([ev_], 0, 20))


def test_evaluacion_pendiente_y_stop():
    assert evaluate_record(rec_con(), bars([90.0, 104.0]), FLAT) is None
    ev_ = evaluate_record(rec_con(), bars([100.0, 99.0, 95.0, 101.0]), FLAT)
    assert ev_["acierta"] is False and ev_["stop_tocado"] is True


def test_evaluacion_neutral_y_sin_stop():
    ev_ = evaluate_record(rec_con("neutral", stop=None, action="info"), bars([100.0, 101.0, 108.0]), FLAT)
    assert ev_["acierta"] is None and ev_["stop_tocado"] is None and ev_["en_rango"] is False


def test_resumen_muestra_n_poco_fiable_y_diciembre_aparte():
    dic = evaluate_record(rec_con(), bars([100.0, 104.0, 105.0]), FLAT)
    nov_t = datetime(2026, 11, 16, 18, 0, tzinfo=UTC)
    nov = evaluate_record(rec_con(created=nov_t, ref_day="2026-11-13"),
                          bars([100.0, 99.0, 98.0], start=date(2026, 11, 13)),
                          bench([400.0] * 3, start=date(2026, 11, 13)))
    lines = summarize_evaluations([dic, nov], pending=2, min_n=20)
    txt = "\n".join(lines)
    assert "N=2 (poco fiable)" in lines[0] and "pendientes de cierre: 2" in lines[0]
    assert "Diciembre (rally de fin de año" in txt and "Resto del año: N=1 (poco fiable)" in txt
    assert "frente a QQQ" in txt


def test_record_key_normaliza():
    assert record_key("NVDA", "s", "A  b") == record_key("NVDA", "s", "a b")
    assert record_key("NVDA", "s", "a") != record_key("AMD", "s", "a")


# ---- integración con el filtro LLM (respuestas simuladas) -------------------------------

def test_dry_report_llama_on_event_solo_con_relevantes():
    from twn.filter.pipeline import dry_report
    items = [{"title": t, "summary": "", "publisher": "X", "published_at": "2026-12-07T17:55:00+00:00"}
             for t in ("Nvidia signs supply deal with Microsoft", "Nvidia: Cerebras IPO filing")]
    clasif = json.dumps({"results": [_r("0", conf=0.9, direction="positive"),
                                     _r("1", relevant=False, event="otro", direction="neutral")]})
    client, _ = fake_client(("end_turn", clasif))
    vistos = []
    dry_report(items, "NVDA", TICKERS, client=client, min_confidence=0.6,
               on_event=lambda c, it: vistos.append((c.direction, it["title"], it["published_at"])))
    assert vistos == [("positive", "Nvidia signs supply deal with Microsoft", "2026-12-07T17:55:00+00:00")]


def test_sin_grupo_comparable_usa_volatilidad_del_valor(tmp_path):
    rec = handle(runner(tmp_path), group=None, event_type="gobierno",
                 title="US weighs new chip export rules")
    assert rec["range"]["typical_from"] == "volatilidad" and rec["range"]["group"] is None
    # EVENTS no trae ratio: 2× por defecto, ×1,5 por gobierno, confianza 0,9 → 1 + (3-1)·0,9 = 2,8
    assert rec["range"]["typical"] == pytest.approx(0.02 * 2.8) and not rec["range"]["reliable"]

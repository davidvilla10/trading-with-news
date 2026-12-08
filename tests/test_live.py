"""Avisos en tiempo real: envío simulado, sin red."""
from datetime import date, datetime, timezone

import pytest

from twn.live import LiveNotifier, live_active, live_text, session_label
from twn.scheduler import ingest_command, ingest_plan

CFG = {"alerts": {"late_after_seconds": 300, "max_urgent_per_day": 10, "min_move_pct": 1.0,
                  "min_n_reliable": 20, "urgent_event_types": ["acuerdo", "gobierno", "regulacion"]},
       "watchlist": {"NVDA": {}, "AMD": {}},
       "live_alerts": {"enabled": True, "since": "2026-12-14", "max_per_day": 3, "cooldown_min": 60,
                       "pre_open_min": 330, "post_close_min": 240}}
RANGE = {"action": "zona_compra", "price": 100.0, "ref_close": 98.0, "moved": 0.02,
         "entry_low": 97.0, "entry_high": 99.0, "no_chase_above": 102.0, "stop": 95.0,
         "typical": 0.03, "typical_low": 95.0, "typical_high": 101.0, "n": 30,
         "typical_from": "historico", "group": "1.01 acuerdo"}


def rec(key, created, ticker="NVDA", direction="positive", published=None, event_type="acuerdo"):
    return {"key": key, "created_utc": created, "ticker": ticker, "source": "Finnhub",
            "title": "Nvidia firma un acuerdo", "direction": direction, "event_type": event_type,
            "published_at": published or created, "range": dict(RANGE)}


def notifier(tmp_path, sent):
    def fake(token, chat, text, *, silent, parse_mode):
        sent.append((chat, text, silent))
    return LiveNotifier(CFG, token="T", chat_id="42", send_fn=fake,
                        state_path=tmp_path / "live.jsonl", out=lambda s: None)


def test_activo_desde_el_14():
    assert not live_active(date(2026, 12, 11), CFG) and live_active(date(2026, 12, 14), CFG)
    assert not live_active(date(2026, 12, 14), {"live_alerts": {"enabled": False}})
    assert not live_active(date(2026, 12, 14), {})


def test_urgente_suena_y_premercado_en_silencio(tmp_path):
    sent = []
    n = notifier(tmp_path, sent)
    # lunes 14: 15:00 UTC = mercado abierto; noticia fresca, acuerdo y +2%: urgente
    assert n.handle(rec("a", "2026-12-14T15:00:00+00:00"))
    assert sent[-1][2] is False and "URGENTE" in sent[-1][1] and "mercado abierto" in sent[-1][1]
    # 12:00 UTC = 7:00 NY, premercado: nunca urgente, llega en silencio
    assert n.handle(rec("b", "2026-12-14T12:00:00+00:00", ticker="AMD"))
    assert sent[-1][2] is True and "premercado" in sent[-1][1] and "URGENTE" not in sent[-1][1]
    assert all(c == "42" for c, _, _ in sent)
    assert "PRUEBA" not in sent[0][1] and "Zona de compra" in sent[0][1]


def test_neutral_no_se_envia(tmp_path):
    sent = []
    assert not notifier(tmp_path, sent).handle(rec("a", "2026-12-14T15:00:00+00:00", direction="neutral"))
    assert sent == []


def test_no_repite_misma_empresa_y_direccion(tmp_path):
    sent = []
    n = notifier(tmp_path, sent)
    assert n.handle(rec("a", "2026-12-14T15:00:00+00:00"))
    assert not n.handle(rec("b", "2026-12-14T15:30:00+00:00"))               # 30 min después
    assert n.handle(rec("c", "2026-12-14T15:30:00+00:00", direction="negative"))  # otra dirección
    assert n.handle(rec("d", "2026-12-14T16:01:00+00:00"))                   # pasada la hora


def test_tope_diario(tmp_path):
    sent = []
    n = notifier(tmp_path, sent)
    for i, t in enumerate(["NVDA", "AMD", "NVDA"]):
        assert n.handle(rec(str(i), f"2026-12-14T1{5 + i}:00:00+00:00", ticker=t,
                            direction="positive" if i != 2 else "negative"))
    assert not n.handle(rec("x", "2026-12-14T19:00:00+00:00", ticker="AMD", direction="negative"))
    assert len(sent) == 3


def test_fallo_de_envio_no_rompe_ni_muestra_token(tmp_path):
    impreso = []

    def roto(token, chat, text, *, silent, parse_mode):
        raise RuntimeError(f"error en bot{token}/send")
    n = LiveNotifier(CFG, token="SECRETO", chat_id="42", send_fn=roto,
                     state_path=tmp_path / "l.jsonl", out=impreso.append)
    assert not n.handle(rec("a", "2026-12-14T15:00:00+00:00"))
    assert all("SECRETO" not in s for s in impreso)
    assert not (tmp_path / "l.jsonl").exists()      # no cuenta como enviado


def test_sin_token_no_arranca(tmp_path):
    with pytest.raises(ValueError):
        LiveNotifier(CFG, token="", chat_id="42", send_fn=None, state_path=tmp_path / "x")


def test_negativo_sin_cortos():
    r = rec("a", "2026-12-14T15:00:00+00:00", direction="negative")
    r["range"] = {**RANGE, "action": "sin_accion"}
    texto = live_text(r, "relevant", 20)
    assert "cortos están bloqueados" in texto and "vender en corto" not in texto


def test_etiquetas_de_sesion():
    assert session_label(datetime(2026, 12, 14, 22, 0, tzinfo=timezone.utc)) == "tras el cierre"
    assert session_label(datetime(2026, 12, 12, 15, 0, tzinfo=timezone.utc)) == "mercado cerrado"


def test_ventana_ampliada_solo_con_tiempo_real():
    u = lambda d, h, m=0: datetime(2026, 12, d, h, m, tzinfo=timezone.utc)
    # viernes 11: ventana normal (14:00-21:30 UTC), sin --live
    assert ingest_plan(u(11, 12), CFG) == (False, False)
    assert ingest_plan(u(11, 15), CFG) == (True, False)
    # lunes 14: de 9:00 UTC (4:00 NY) a 01:00 UTC (20:00 NY), con --live
    assert ingest_plan(u(14, 9), CFG) == (True, True)
    assert ingest_plan(u(14, 8, 59), CFG) == (False, True)
    assert ingest_plan(u(15, 1, 1), CFG) == (False, True)   # 20:01 NY del 14 (día NY 14)
    assert ingest_plan(u(15, 0, 59), CFG) == (True, True)
    assert "--live" in ingest_command("py", live=True) and "--dry-run" in ingest_command("py", live=True)
    assert "--live" not in ingest_command("py")


def test_muestra_antiguedad_de_la_noticia():
    r = rec("a", "2026-12-14T09:00:00+00:00", published="2026-12-14T02:00:00+00:00")
    assert "noticia de hace 7 h" in live_text(r, "relevant", 20)
    assert "noticia de hace" not in live_text(rec("b", "2026-12-14T15:00:00+00:00"), "urgent", 20)

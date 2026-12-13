"""Miniensayo de envío a Telegram: cliente simulado, sin red."""
from datetime import date

import pytest

from twn.shadow_send import MAX_SEND, FOOTER, pick_recent, plain, send_sample, trial_text
from twn.telegram_format import TEST_HEADER

RANGE = {"action": "info", "typical_from": "historico", "group": "2.02 resultados", "timing": None,
         "typical": 0.07, "p90": 0.15, "n": 30, "price": 100.0, "ref_close": 100.0, "moved": 0.0,
         "typical_low": 93.0, "typical_high": 107.0, "stale": False, "vol_daily": 0.02}


def rec(i, created):
    return {"key": f"k{i}", "created_utc": created, "ticker": "NVDA", "source": "Finnhub X",
            "title": f"titular {i}", "direction": "neutral", "confidence": 0.8,
            "event_type": "resultados", "reason": "", "range": RANGE}


# 20:30 UTC del 6-dic = 21:30 en Madrid (6-dic); 23:30 UTC = 00:30 del 7-dic en Madrid
RECS = [rec(i, f"2026-12-06T{10 + i:02d}:00:00+00:00") for i in range(8)] + \
       [rec(99, "2026-12-06T23:30:00+00:00"), rec(98, "2026-12-05T12:00:00+00:00")]


def test_pick_recent_orden_dia_y_tope():
    hoy = pick_recent(RECS, 3, date(2026, 12, 6))
    assert [r["key"] for r in hoy] == ["k7", "k6", "k5"]          # 23:30 UTC ya es día 7 en Madrid
    assert len(pick_recent(RECS, 50, None)) == MAX_SEND
    assert pick_recent(RECS, 0, None) == []


def test_envia_marcado_como_prueba_y_en_silencio():
    enviados = []

    def fake_send(token, chat, text, *, silent, parse_mode):
        assert parse_mode == "HTML"
        enviados.append((chat, text, silent))

    n = send_sample(RECS, n=2, token="T", chat_id="42", min_n=20, send_fn=fake_send,
                    day=date(2026, 12, 6), out=lambda s: None)
    assert n == 2 and len(enviados) == 2
    for chat, text, silent in enviados:
        assert chat == "42" and silent
        assert text.startswith(TEST_HEADER) and text.endswith(FOOTER) and "N=30" in text


def test_fallo_no_para_y_no_muestra_el_token():
    impreso, llamadas = [], []

    def roto(token, chat, text, *, silent, parse_mode):
        llamadas.append(text)
        if len(llamadas) == 1:
            raise RuntimeError(f"HTTP 400 en https://api.telegram.org/bot{token}/sendMessage")

    n = send_sample(RECS, n=3, token="SECRETO123", chat_id="42", min_n=20, send_fn=roto,
                    day=None, out=impreso.append)
    assert n == 2 and len(llamadas) == 3
    assert all("SECRETO123" not in s for s in impreso) and "***" in impreso[0]


def test_sin_credenciales_no_envia():
    with pytest.raises(ValueError):
        send_sample(RECS, n=1, token="", chat_id="42", min_n=20, send_fn=lambda *a, **k: None)


def test_print_sin_etiquetas():
    txt = plain(trial_text(RECS[0], 20))
    assert "<b>" not in txt and "PRUEBA" in txt and "NOTICIA:" in txt

"""Formato visual de avisos para Telegram (HTML)."""
from twn.telegram_format import TEST_HEADER, format_alert_html
from twn.telegram_bot import send_message


def rng(**kw):
    base = {"action": "zona_compra", "typical_from": "historico", "group": "1.01 acuerdo material",
            "typical": 0.035, "n": 42, "reliable": True, "price": 138.81, "ref_close": 138.81,
            "moved": 0.0, "typical_low": 133.95, "typical_high": 143.67, "stale": False,
            "entry_low": 136.38, "entry_high": 140.02, "no_chase_above": 143.67,
            "stop": 131.87, "stop_in_noise": True}
    base.update(kw)
    return base


def rec(**kw):
    base = {"ticker": "NVDA", "direction": "positive", "title": "Nvidia signs <big> deal & more",
            "reason": "Contrato plurianual con Microsoft", "event_type": "acuerdo",
            "confidence": 0.82, "url": "https://example.com/a?b=1&c=2", "range": rng()}
    base.update(kw)
    return base


def test_formato_con_etiquetas_en_negrita():
    t = format_alert_html(rec(), 20)
    assert t.startswith(TEST_HEADER)
    for etiqueta in ("📰 Noticia:", "💡 Por qué importa:", "💵 Precio:", "🛒 Zona de compra:",
                     "🚫 No perseguir por encima de:", "🛑 Stop:"):
        assert f"<b>{etiqueta}</b>" in t
    assert "🟢 <b>Nvidia (NVDA)</b> · noticia positiva" in t
    assert "136,38 $ – 140,02 $" in t and "confianza 82%" in t
    assert "131,87 $ (-5,0%)" in t and "⚠️" in t
    assert "<i>N=42 · histórico «1.01 acuerdo material» · orientativo, la decisión es tuya</i>" in t


def test_escapa_texto_de_terceros():
    t = format_alert_html(rec(), 20)
    assert "&lt;big&gt; deal &amp; more" in t and "<big>" not in t
    assert 'href="https://example.com/a?b=1&amp;c=2"' in t


def test_poco_fiable_y_sin_prueba():
    t = format_alert_html(rec(range=rng(n=5, typical_from="volatilidad")), 20, test=False)
    assert "PRUEBA" not in t and "poco fiable" in t and "movimiento propio del valor" in t


def test_negativa_sin_posicion_y_ya_descontado():
    t = format_alert_html(rec(direction="negative", range=rng(action="sin_accion")), 20)
    assert "🔴" in t and "cortos están bloqueados" in t and "Zona de compra" not in t
    t = format_alert_html(rec(range=rng(action="ya_descontado")), 20)
    assert "no perseguir por encima de 143,67 $" in t


def test_miles_con_punto():
    t = format_alert_html(rec(range=rng(price=1234.5, ref_close=1234.5)), 20)
    assert "1.234,50 $" in t


def test_send_message_parse_mode(monkeypatch):
    import io
    import urllib.parse
    capturado = {}

    class R(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout):
        capturado.update(urllib.parse.parse_qs(req.data.decode()))
        return R(b'{"ok": true}')

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    send_message("T", "42", "<b>x</b>", parse_mode="HTML")
    assert capturado["parse_mode"] == ["HTML"] and capturado["disable_web_page_preview"] == ["true"]

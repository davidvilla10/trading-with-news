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


def test_formato_a_semaforo_con_alertas_de_broker():
    t = format_alert_html(rec(range=rng(price=140.0, moved=0.018)), 20, badge="🎯 En noticias así acierta 64% (N=25)")
    assert t.startswith(TEST_HEADER)
    assert "🟢 <b>COMPRA POSIBLE · Nvidia (NVDA)</b>" in t
    assert "📰 <b>NOTICIA:</b> Nvidia signs" in t and "💡 <b>Por qué importa:</b> Contrato" in t
    assert "💵 140,00 $ (ya se ha movido +1,8% hoy) · lo normal tras algo así: ±3,5%" in t
    assert "👉 <b>Se puede entrar ya, hasta 140,02 $</b> · mejor si baja a 136,38 $" in t
    assert "🛑 Stop 131,87 $ (-5,8%)" in t and "⚠️" in t
    assert "🚨 <b>Alertas para tu bróker</b>" in t
    assert " · Compra: si baja a 136,38" in t
    assert " · Venta (stop): si cae a 131,87" in t
    assert " · Venta (objetivo): si sube a 143,67 (ahí la noticia ya suele estar descontada)" in t
    assert "🎯 En noticias así acierta 64% (N=25) · confianza media" in t
    assert "<i>acuerdo · N=42 · histórico «1.01 acuerdo material» · orientativo, la decisión es tuya</i>" in t


def test_reducir_con_posicion_y_exploracion():
    r = rng(action="zona_reducir", reduce_low=130.0, reduce_high=141.0, stop=None)
    t = format_alert_html(rec(direction="negative", range=r), 20, test=False)
    assert "NOTICIA NEGATIVA" in t and "tienes posición" in t
    assert " · Venta (reducir): si sube a 141,00" in t and " · Venta (stop): si cae a 130,00" in t
    t = format_alert_html(rec(ticker="AMAT", explore=True), 20, test=False)
    assert t.startswith("🔭 <b>Fuera de tu lista</b> · NASDAQ-100 · semiconductores")
    assert "Applied Materials (AMAT)" in t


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
    assert "Alertas para tu bróker" not in t   # nada que vigilar sin posición
    t = format_alert_html(rec(range=rng(action="ya_descontado")), 20)
    assert "Ya ha subido demasiado: no perseguir" in t and "143,67 $" in t
    assert " · Compra: si vuelve a bajar a 143,67" in t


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

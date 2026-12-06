"""Conexión con Finnhub (cabeceras, clave fuera de la URL), corte por fallos seguidos y
límite de antigüedad de la SEC. Sin red real."""
import io
import urllib.request
from datetime import datetime, timezone

from twn.ingest import finnhub
from twn.ingest.edgar import is_recent
from twn.ingest.net import RateLimiter, SourceBreaker

TOKEN = "CLAVESECRETA123"


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def test_request_lleva_clave_en_cabecera_y_no_en_url():
    req = finnhub.build_request(finnhub.news_url("NVDA", TOKEN))
    assert TOKEN not in req.full_url and "token=" not in req.full_url
    assert "symbol=NVDA" in req.full_url and "from=" in req.full_url
    assert req.get_header("X-finnhub-token") == TOKEN
    assert req.get_header("User-agent") == finnhub.USER_AGENT
    assert "Python-urllib" not in finnhub.USER_AGENT
    assert req.get_header("Accept") == "application/json"


def test_fetch_envia_la_request_con_cabeceras(monkeypatch):
    vistos = []

    def _urlopen(req, timeout=None):
        vistos.append(req)
        return FakeResp(b"[]")

    monkeypatch.setattr(urllib.request, "urlopen", _urlopen)
    out = finnhub.fetch(finnhub.news_url("NVDA", TOKEN), sleep=lambda s: None,
                        limiter=RateLimiter(0, clock=lambda: 0.0, sleep=lambda s: None))
    assert out == "[]"
    req = vistos[0]
    assert isinstance(req, urllib.request.Request)
    assert TOKEN not in req.full_url and req.get_header("X-finnhub-token") == TOKEN


def test_breaker_corta_tras_fallos_seguidos_y_un_acierto_lo_reinicia():
    b = SourceBreaker(3)
    b.fail(); b.fail()
    assert not b.open
    b.ok()                       # un acierto pone el contador a cero
    b.fail(); b.fail()
    assert not b.open
    b.fail()
    assert b.open and b.fallos == 3


def test_breaker_desactivado_con_cero():
    b = SourceBreaker(0)
    for _ in range(10):
        b.fail()
    assert not b.open


NOW = datetime(2026, 12, 6, 16, 0, tzinfo=timezone.utc)


def test_is_recent_limita_antiguedad():
    assert is_recent("2026-12-04T22:05:07+00:00", 7, NOW)
    assert is_recent("2026-11-29T16:00:00+00:00", 7, NOW)          # justo 7 días: entra
    assert not is_recent("2026-11-29T15:59:59+00:00", 7, NOW)
    assert not is_recent("2023-02-15T11:11:22+00:00", 7, NOW)      # el 6-K viejo de ASML


def test_is_recent_sin_limite_o_sin_fecha_conserva():
    assert is_recent("2023-02-15T11:11:22+00:00", None, NOW)
    assert is_recent("2023-02-15T11:11:22+00:00", 0, NOW)
    assert is_recent(None, 7, NOW)
    assert is_recent("fecha rara", 7, NOW)
    assert is_recent("2026-12-05T10:00:00", 7, NOW)                # sin zona: se asume UTC

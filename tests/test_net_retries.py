"""Reintentos de red con fallos simulados: no se usa red real ni se espera de verdad."""
import io
import socket
import traceback
import urllib.error
import urllib.request

import pytest

from twn.ingest import edgar, finnhub
from twn.ingest.net import RateLimiter, is_transient, with_retries

TOKEN = "CLAVESECRETA123"
FH_URL = finnhub.news_url("NVDA", TOKEN)


class FakeClock:
    def __init__(self):
        self.t = 0.0
        self.sleeps = []

    def clock(self):
        return self.t

    def sleep(self, s):
        self.sleeps.append(s)
        self.t += s


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def fake_urlopen(monkeypatch, outcomes):
    """Sustituye urlopen: cada llamada consume un resultado (excepción o texto)."""
    calls = []

    def _urlopen(req, timeout=None):
        calls.append(req)
        o = outcomes.pop(0)
        if isinstance(o, BaseException):
            raise o
        return FakeResp(o.encode())

    monkeypatch.setattr(urllib.request, "urlopen", _urlopen)
    return calls


def http_error(code, url=FH_URL, headers=None):
    return urllib.error.HTTPError(url, code, "error", headers or {}, None)


def no_limit():
    fc = FakeClock()
    return RateLimiter(0, clock=fc.clock, sleep=fc.sleep)


# --- Lógica genérica ---------------------------------------------------------

def test_is_transient():
    assert is_transient(urllib.error.URLError(socket.gaierror(-3, "Temporary failure in name resolution")))
    assert is_transient(TimeoutError("timed out")) and is_transient(socket.timeout())
    assert is_transient(http_error(429)) and is_transient(http_error(503))
    assert not is_transient(http_error(401)) and not is_transient(http_error(404))
    assert not is_transient(ValueError("xml roto"))


def test_backoff_crece_y_acaba_bien():
    fc, n = FakeClock(), {"i": 0}

    def fn():
        n["i"] += 1
        if n["i"] < 3:
            raise TimeoutError("timed out")
        return "ok"

    assert with_retries(fn, attempts=3, base_delay_s=1.0, sleep=fc.sleep) == "ok"
    assert fc.sleeps == [1.0, 2.0]                    # espera creciente


def test_agota_intentos_y_relanza():
    fc, n = FakeClock(), {"i": 0}

    def fn():
        n["i"] += 1
        raise urllib.error.URLError("dns")

    with pytest.raises(urllib.error.URLError):
        with_retries(fn, attempts=3, sleep=fc.sleep)
    assert n["i"] == 3 and fc.sleeps == [1.0, 2.0]


def test_error_no_transitorio_no_reintenta():
    fc, n = FakeClock(), {"i": 0}

    def fn():
        n["i"] += 1
        raise http_error(401)

    with pytest.raises(urllib.error.HTTPError):
        with_retries(fn, attempts=3, sleep=fc.sleep)
    assert n["i"] == 1 and fc.sleeps == []


def test_retry_after_se_respeta_con_tope():
    fc, n = FakeClock(), {"i": 0}

    def fn():
        n["i"] += 1
        if n["i"] == 1:
            raise http_error(429, headers={"Retry-After": "7"})
        if n["i"] == 2:
            raise http_error(429, headers={"Retry-After": "9999"})
        return "ok"

    assert with_retries(fn, attempts=3, sleep=fc.sleep) == "ok"
    assert fc.sleeps == [7.0, 60.0]


def test_rate_limiter_intervalo_minimo():
    fc = FakeClock()
    lim = RateLimiter(1.0, clock=fc.clock, sleep=fc.sleep)
    for _ in range(5):
        lim.wait()
    assert fc.sleeps == [1.0] * 4                     # 5 peticiones en 4 s: ≤ 60/min
    fc.t += 3
    lim.wait()
    assert len(fc.sleeps) == 4                         # ya pasó el intervalo: no espera


def test_reintentos_pasan_por_el_limitador():
    """Con un fallo cada vez, los 3 intentos respetan el intervalo de Finnhub (1 s)."""
    fc = FakeClock()
    lim = RateLimiter(1.0, clock=fc.clock, sleep=fc.sleep)
    starts = []

    def fn():
        starts.append(fc.t)
        raise TimeoutError()

    with pytest.raises(TimeoutError):
        with_retries(fn, attempts=3, base_delay_s=0.1, limiter=lim, sleep=fc.sleep)
    assert all(b - a >= 1.0 for a, b in zip(starts, starts[1:]))


# --- SEC ---------------------------------------------------------------------

def test_sec_fetch_reintenta_dns_y_timeout(monkeypatch):
    calls = fake_urlopen(monkeypatch, [urllib.error.URLError(socket.gaierror(-3, "dns")),
                                       socket.timeout("timed out"), "<feed/>"])
    fc = FakeClock()
    out = edgar.fetch(edgar.feed_url(1045810), "test agent", sleep=fc.sleep, limiter=no_limit())
    assert out == "<feed/>" and len(calls) == 3 and fc.sleeps == [1.0, 2.0]
    assert calls[0].get_header("User-agent") == "test agent"


def test_sec_fetch_error_final(monkeypatch):
    fake_urlopen(monkeypatch, [TimeoutError("t")] * 3)
    with pytest.raises(TimeoutError):
        edgar.fetch("https://www.sec.gov/x", "ua", sleep=lambda s: None, limiter=no_limit())


def test_sec_limitador_por_defecto_respeta_10_por_segundo():
    assert edgar.SEC_LIMITER.min_interval_s >= 0.1


# --- Finnhub -----------------------------------------------------------------

def test_finnhub_fetch_reintenta_y_acaba_bien(monkeypatch):
    calls = fake_urlopen(monkeypatch, [http_error(503), "[]"])
    out = finnhub.fetch(FH_URL, sleep=lambda s: None, limiter=no_limit())
    assert out == "[]" and len(calls) == 2


def test_finnhub_limitador_por_defecto_respeta_60_por_minuto():
    assert finnhub.FINNHUB_LIMITER.min_interval_s >= 1.0


def test_finnhub_error_final_no_muestra_la_clave(monkeypatch, capsys):
    # Errores cuyo texto contiene la URL con el token, para comprobar la redacción.
    fake_urlopen(monkeypatch, [urllib.error.URLError(f"fallo DNS en {FH_URL}")] * 3)
    with pytest.raises(finnhub.FinnhubError) as ei:
        finnhub.fetch(FH_URL, sleep=lambda s: None, limiter=no_limit())
    err = ei.value
    assert TOKEN not in str(err) and "***" in str(err)
    assert err.__cause__ is None and err.__suppress_context__
    tb = "".join(traceback.format_exception(err))
    assert TOKEN not in tb
    assert TOKEN not in capsys.readouterr().out       # avisos de reintento redactados


def test_finnhub_401_no_reintenta_ni_muestra_clave(monkeypatch):
    calls = fake_urlopen(monkeypatch, [http_error(401)])
    with pytest.raises(finnhub.FinnhubError) as ei:
        finnhub.fetch(FH_URL, sleep=lambda s: None, limiter=no_limit())
    assert len(calls) == 1 and TOKEN not in str(ei.value)

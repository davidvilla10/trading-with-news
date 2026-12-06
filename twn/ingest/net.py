"""Utilidades de red comunes a las fuentes: reintentos con espera creciente y límite de ritmo.

- Se reintentan solo los fallos puntuales: DNS/conexión (URLError), timeout y HTTP 429/5xx.
  Un 4xx distinto de 429 (clave mala, petición mal formada) no mejora reintentando.
- Cada intento, también los reintentos, pasa por el RateLimiter de su fuente, así que los
  reintentos nunca superan el límite (SEC ~10 req/s, Finnhub 60/min).
- `sleep` y `clock` se pueden inyectar para probar sin esperar ni usar red.
"""
from __future__ import annotations
import socket
import time
import urllib.error
from typing import Callable, TypeVar

T = TypeVar("T")

RETRY_HTTP_CODES = {429, 500, 502, 503, 504}
MAX_RETRY_AFTER_S = 60.0  # nunca esperar más que esto aunque el servidor lo pida


class RateLimiter:
    """Garantiza un intervalo mínimo entre peticiones (p. ej. 1.0 s → máx. 60/min)."""

    def __init__(self, min_interval_s: float, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep):
        self.min_interval_s = min_interval_s
        self._clock, self._sleep = clock, sleep
        self._last: float | None = None

    def wait(self) -> None:
        if self._last is not None:
            falta = self.min_interval_s - (self._clock() - self._last)
            if falta > 0:
                self._sleep(falta)
        self._last = self._clock()


def is_transient(exc: BaseException) -> bool:
    """True si merece la pena reintentar."""
    if isinstance(exc, urllib.error.HTTPError):  # va antes: HTTPError es subclase de URLError
        return exc.code in RETRY_HTTP_CODES
    return isinstance(exc, (urllib.error.URLError, TimeoutError, socket.timeout, ConnectionError))


def _retry_after(exc: BaseException) -> float | None:
    """Segundos de la cabecera Retry-After de un 429/503, si es numérica."""
    if isinstance(exc, urllib.error.HTTPError) and exc.headers is not None:
        try:
            return min(float(exc.headers.get("Retry-After", "")), MAX_RETRY_AFTER_S)
        except ValueError:
            return None
    return None


def with_retries(fn: Callable[[], T], *, attempts: int = 3, base_delay_s: float = 1.0,
                 limiter: RateLimiter | None = None, label: str = "",
                 describe: Callable[[BaseException], str] = str,
                 sleep: Callable[[float], None] = time.sleep) -> T:
    """Ejecuta fn() hasta `attempts` veces con espera creciente (1 s, 2 s, 4 s...).

    `describe` convierte el error en texto para el aviso de reintento (sirve para redactar
    secretos). Si se agotan los intentos o el error no es transitorio, relanza el último error.
    """
    for intento in range(1, attempts + 1):
        if limiter is not None:
            limiter.wait()
        try:
            return fn()
        except Exception as e:
            if intento >= attempts or not is_transient(e):
                raise
            espera = max(base_delay_s * 2 ** (intento - 1), _retry_after(e) or 0.0)
            print(f"[{label}] fallo puntual ({describe(e)}); reintento {intento + 1}/{attempts} "
                  f"en {espera:.0f} s")
            sleep(espera)
    raise AssertionError("inalcanzable")


class SourceBreaker:
    """Corta una fuente para el resto del ciclo si falla `max_consecutive` veces seguidas.

    Si Finnhub no responde para ninguna empresa, reintentar las 15 cuesta ~11 min por ciclo
    sin ganar nada. Con el corte, el ciclo sigue con las demás fuentes y se vuelve a
    intentar en el siguiente. Un acierto pone el contador a cero.
    """

    def __init__(self, max_consecutive: int = 3):
        self.max_consecutive = max_consecutive
        self.fallos = 0

    def ok(self) -> None:
        self.fallos = 0

    def fail(self) -> None:
        self.fallos += 1

    @property
    def open(self) -> bool:
        return self.max_consecutive > 0 and self.fallos >= self.max_consecutive

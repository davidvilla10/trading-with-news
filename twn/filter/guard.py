"""Freno del gasto en la API de Claude.

GuardedClient envuelve al cliente del LLM y corta las llamadas cuando:
- la API responde que no hay crédito, que la clave no vale o que no hay permiso
  (error de facturación o de autenticación): se pausa el LLM `pause_hours` horas;
- el gasto estimado de hoy (UTC) llega al tope `max_usd_per_day`.

Cortado, lanza LLMUnavailable sin tocar la red: el ciclo sigue solo con el prefiltro
y el aviso se imprime una vez por ejecución. El estado se guarda en un JSON pequeño
(fuera de Git) porque cada ciclo del servidor es un proceso nuevo.
Los modelos locales ("ollama:...") cuestan 0 y nunca llegan al tope.
"""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from twn.filter.llm import LLMError, Usage

DEFAULT_PAUSE_HOURS = 1.0
_BILLING_WORDS = ("credit balance", "billing", "insufficient", "quota")


class LLMUnavailable(LLMError):
    """El LLM no se usa en este ciclo (sin crédito, clave inválida o tope diario)."""


def is_fatal(exc: Exception) -> bool:
    """True si reintentar no sirve: falta de crédito, clave inválida o sin permiso."""
    status = getattr(exc, "status_code", None)
    msg = str(exc).lower()
    if status in (401, 402, 403):
        return True
    if type(exc).__name__ in ("AuthenticationError", "PermissionDeniedError"):
        return True
    return status == 400 and any(w in msg for w in _BILLING_WORDS)


def call_cost(usage, model: str) -> float:
    """Coste estimado de una llamada; 0 si el modelo no tiene precio conocido."""
    u = Usage()
    u.add(usage, model)
    return u.cost_usd() or 0.0


class SpendState:
    """{"date": "AAAA-MM-DD", "usd": gasto de hoy, "paused_until": ISO UTC, "reason": str}"""

    def __init__(self, path: str | Path | None):
        self.path = Path(path) if path else None
        self.data = {}
        if self.path and self.path.exists():
            try:
                self.data = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self.data = {}   # un estado corrupto no debe parar el ciclo

    def save(self) -> None:
        if not self.path:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.data), encoding="utf-8")
        except OSError as e:
            print(f"LLM: no se pudo guardar el gasto ({type(e).__name__})")

    def spent_today(self, now: datetime) -> float:
        return float(self.data.get("usd", 0.0)) if self.data.get("date") == now.date().isoformat() else 0.0

    def add(self, usd: float, now: datetime) -> None:
        self.data["usd"] = self.spent_today(now) + usd
        self.data["date"] = now.date().isoformat()
        self.save()

    def paused(self, now: datetime) -> str | None:
        until = self.data.get("paused_until")
        try:
            if until and datetime.fromisoformat(until) > now:
                return f"{self.data.get('reason', 'pausado')} (hasta {until[:16]} UTC)"
        except ValueError:
            pass
        return None

    def pause(self, reason: str, hours: float, now: datetime) -> None:
        self.data["paused_until"] = (now + timedelta(hours=hours)).isoformat(timespec="seconds")
        self.data["reason"] = reason
        self.save()


class GuardedClient:
    """Mismo uso que el cliente normal: client.beta.messages.create(...)."""

    def __init__(self, inner, *, max_usd_per_day: float | None = None, state_path=None,
                 pause_hours: float = DEFAULT_PAUSE_HOURS, now=None, log=print):
        self.inner = inner
        self.max_usd = max_usd_per_day if max_usd_per_day and max_usd_per_day > 0 else None
        self.state = SpendState(state_path)
        self.pause_hours = pause_hours
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._log = log
        self.blocked: str | None = None   # motivo del corte en esta ejecución
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _block(self, reason: str) -> LLMUnavailable:
        if self.blocked is None:   # un solo aviso por ejecución
            self.blocked = reason
            self._log(f"AVISO LLM: {reason}. Este ciclo sigue solo con el prefiltro.")
        return LLMUnavailable(self.blocked)

    def _create(self, **kw):
        if self.blocked:
            raise LLMUnavailable(self.blocked)
        now = self._now()
        model = kw.get("model") or ""
        local = model.startswith("ollama:")
        if not local:
            pausa = self.state.paused(now)
            if pausa:
                raise self._block(f"LLM en pausa: {pausa}")
            if self.max_usd is not None and self.state.spent_today(now) >= self.max_usd:
                raise self._block(f"tope diario de gasto alcanzado "
                                  f"({self.state.spent_today(now):.3f} $ de {self.max_usd:.2f} $)")
        try:
            resp = self.inner.beta.messages.create(**kw)
        except Exception as e:
            if not local and is_fatal(e):
                motivo = "la API de Claude rechaza la clave o no queda crédito"
                self.state.pause(motivo, self.pause_hours, now)
                raise self._block(f"{motivo} ({type(e).__name__}); se reintenta en "
                                  f"{self.pause_hours:g} h") from None
            raise
        if not local and getattr(resp, "usage", None) is not None:
            self.state.add(call_cost(resp.usage, model), now)
        return resp

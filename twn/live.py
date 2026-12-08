"""Avisos en tiempo real a Telegram a partir del modo sombra (pedido por David el 2026-12-08).

Desde `live_alerts.since` (2026-12-14), cada aviso nuevo del modo sombra con dirección
(positiva o negativa) se envía en cuanto se genera, también en premercado y tras el cierre.
Lo que se envía es el mismo aviso que ya se guardaba: noticia, precio y rango calculados en
código. El LLM solo ha clasificado el texto.

Reglas, todas en código:
- Prioridad con `twn.priority.classify_priority` (reglas de `alerts` en settings.yaml, solo
  lectura): solo un aviso "urgente" suena; el resto llega en silencio. Fuera del horario
  regular nunca es urgente.
- Tope diario de avisos (`live_alerts.max_per_day`) y tope de urgentes (`alerts.max_urgent_per_day`).
- Una misma empresa con la misma dirección no se repite antes de `cooldown_min` minutos.
- Nunca cortos: un aviso negativo sin posición dice "no comprar", no "vender en corto".
- Solo al chat autorizado (TELEGRAM_CHAT_ID). El token nunca se imprime.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path

from twn.market_hours import MADRID_TZ, NY_TZ, is_market_open, regular_session
from twn.priority import NewsContext, classify_priority
from twn.telegram_format import format_alert_html

HEADERS = {"urgent": "🚨 <b>URGENTE</b>", "relevant": "🔔 <b>Aviso</b>", "digest": "🔔 <b>Aviso</b>"}


def live_active(day: date, cfg: dict) -> bool:
    """True si los avisos en tiempo real están activos ese día (sección live_alerts)."""
    lc = cfg.get("live_alerts") or {}
    if not lc.get("enabled", False):
        return False
    since = lc.get("since")
    return not (since and day < date.fromisoformat(str(since)))


def session_label(t_utc: datetime) -> str:
    """Momento del aviso respecto a la sesión de Nueva York, para el encabezado."""
    t_ny = t_utc.astimezone(NY_TZ)
    session = regular_session(t_ny.date())
    if session is None:
        return "mercado cerrado"
    if t_ny < session[0]:
        return "premercado"
    if t_ny >= session[1]:
        return "tras el cierre"
    return "mercado abierto"


def live_text(rec: dict, priority: str, min_n: int) -> str:
    t = datetime.fromisoformat(rec["created_utc"])
    head = (f"{HEADERS.get(priority, HEADERS['relevant'])} · {session_label(t)} · "
            f"{t.astimezone(MADRID_TZ):%H:%M} Madrid")
    if rec.get("published_at"):
        try:
            min_ = (t - datetime.fromisoformat(rec["published_at"])).total_seconds() / 60
            if min_ >= 60:
                head += f" · noticia de hace {min_ / 60:.0f} h".replace(".", ",")
            elif min_ >= 5:
                head += f" · noticia de hace {min_:.0f} min"
        except (ValueError, TypeError):
            pass
    return f"{head}\n\n{format_alert_html(rec, min_n, test=False)}"


class LiveNotifier:
    """Decide y envía los avisos en tiempo real. Guarda lo enviado en un JSONL (fuera de Git)."""

    def __init__(self, cfg: dict, *, token: str, chat_id: str, send_fn, state_path: str | Path,
                 out=print):
        if not token or not chat_id:
            raise ValueError("Falta TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID")
        lc = cfg.get("live_alerts") or {}
        self.cfg, self.token, self.chat_id = cfg, token, chat_id
        self.send_fn, self.out = send_fn, out
        self.path = Path(state_path)
        self.max_per_day = int(lc.get("max_per_day", 15))
        self.cooldown = timedelta(minutes=float(lc.get("cooldown_min", 60)))
        self.min_n = cfg["alerts"]["min_n_reliable"]

    def _sent(self) -> list[dict]:
        if not self.path.exists():
            return []
        out = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return out

    def decide(self, rec: dict) -> str | None:
        """Prioridad con la que se enviaría, o None si no se envía (y por qué, en el log)."""
        if rec.get("direction") not in ("positive", "negative"):
            return None
        now = datetime.fromisoformat(rec["created_utc"])
        hoy = now.astimezone(MADRID_TZ).date()
        sent = self._sent()
        de_hoy = [s for s in sent
                  if datetime.fromisoformat(s["sent_utc"]).astimezone(MADRID_TZ).date() == hoy]
        if len(de_hoy) >= self.max_per_day:
            self.out(f"[{rec['ticker']}] tiempo real: tope de {self.max_per_day} avisos hoy")
            return None
        for s in sent:
            if (s["ticker"] == rec["ticker"] and s["direction"] == rec["direction"]
                    and now - datetime.fromisoformat(s["sent_utc"]) < self.cooldown):
                self.out(f"[{rec['ticker']}] tiempo real: ya se avisó hace poco en esa dirección")
                return None
        edad = 0.0
        if rec.get("published_at"):
            try:
                edad = max(0.0, (now - datetime.fromisoformat(rec["published_at"])).total_seconds())
            except (ValueError, TypeError):
                pass
        ctx = NewsContext(ticker_in_watchlist=rec["ticker"] in self.cfg.get("watchlist", {}),
                          event_type=rec.get("event_type") or "otro", sentiment=rec["direction"],
                          is_new=True, age_seconds=edad, market_open=is_market_open(now),
                          price_move_pct=rec["range"].get("moved", 0.0) * 100)
        urgentes = sum(s["priority"] == "urgent" for s in de_hoy)
        prio = classify_priority(ctx, self.cfg, urgent_today=urgentes)
        return None if prio == "suppressed" else prio

    def handle(self, rec: dict) -> bool:
        """Envía el aviso si toca. Un fallo de envío se registra y no para el ciclo."""
        prio = self.decide(rec)
        if prio is None:
            return False
        try:
            self.send_fn(self.token, self.chat_id, live_text(rec, prio, self.min_n),
                         silent=prio != "urgent", parse_mode="HTML")
        except Exception as e:
            self.out(f"[{rec['ticker']}] tiempo real: no se pudo enviar: {type(e).__name__}: "
                     f"{str(e).replace(self.token, '***')}")
            return False
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"key": rec["key"], "ticker": rec["ticker"],
                                "direction": rec["direction"], "priority": prio,
                                "sent_utc": rec["created_utc"]}) + "\n")
        self.out(f"[{rec['ticker']}] tiempo real: enviado ({prio})")
        return True

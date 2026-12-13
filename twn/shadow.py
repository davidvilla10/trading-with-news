"""Modo sombra: avisos completos (noticia + rango orientativo) marcados como PRUEBA.

No se envía nada a Telegram. Cada aviso se imprime y se guarda como una línea JSON en
data/shadow/alerts.jsonl (fuera de Git) con todo lo que se sabía en ese momento: precio,
cierre de referencia, volatilidad, reacción histórica con su N y niveles. Más tarde,
`evaluate_record` mide con precios diarios qué pasó después para ver si acertaban.

Sin look-ahead: el registro solo contiene datos anteriores a `created_utc`, y la evaluación
solo usa sesiones que cierran después de esa hora.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from twn.backtest.reaction import Bar
from twn.market_hours import NY_TZ, regular_session
from twn.prices import Snapshot, fetch_snapshot
from twn.ranges import compute_range, format_range, ratio_stats, reaction_stats

HEADER = "🧪 PRUEBA · modo sombra · no operar"
ARROW = {"positive": "▲", "negative": "▼", "neutral": "•"}
EVAL_HORIZON = 5   # sesiones para comprobar si se habría tocado el stop
MAX_AGE_H = 24     # noticias más viejas no generan aviso: su precio ya no es el del momento


def record_key(ticker: str, source: str, title: str) -> str:
    base = f"{ticker}|{source}|{' '.join(title.lower().split())}"
    return hashlib.sha1(base.encode("utf-8")).hexdigest()[:16]


def make_record(*, ticker: str, source: str, title: str, published_at: str | None,
                direction: str, confidence: float | None, event_type: str | None,
                reason: str, snap: Snapshot, rng: dict, created_utc: datetime,
                url: str | None = None, explore: bool = False,
                lessons: str | None = None) -> dict:
    return {
        "key": record_key(ticker, source, title), "created_utc": created_utc.isoformat(),
        "ticker": ticker, "source": source, "title": title, "published_at": published_at,
        "direction": direction, "confidence": confidence, "event_type": event_type,
        "reason": reason, "price_time_utc": snap.price_time_utc.isoformat(),
        "ref_day": snap.ref_day, "range": rng, "url": url,
        # explore: empresa del NASDAQ-100 fuera de la lista; lessons: id de las lecciones que
        # tenía el clasificador (twn.learning), para medir si aprender mejora el acierto.
        "explore": explore, "lessons": lessons,
    }


def shadow_text(rec: dict, min_n: int) -> str:
    conf = f" · conf {rec['confidence']:.2f}" if rec.get("confidence") is not None else ""
    tipo = f" {rec['event_type']}" if rec.get("event_type") else ""
    lines = [HEADER,
             f"{ARROW.get(rec['direction'], '')} {rec['ticker']} · {rec['source']}{tipo}{conf}",
             rec["title"][:200]]
    if rec.get("reason"):
        lines.append(f"Motivo: {rec['reason']}")
    lines += format_range(rec["range"], min_n)
    return "\n".join(lines)


class ShadowLog:
    """Registro JSONL de avisos sombra. Un mismo titular de la misma empresa se guarda una vez."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._keys = {r["key"] for r in self.read()}

    def read(self) -> list[dict]:
        if not self.path.exists():
            return []
        out = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue   # una línea rota no invalida el resto
        return out

    def seen(self, key: str) -> bool:
        return key in self._keys

    def append(self, rec: dict) -> bool:
        """Guarda el registro. False si ya estaba."""
        if rec["key"] in self._keys:
            return False
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        self._keys.add(rec["key"])
        return True


BENCH = "QQQ"   # índice de referencia, el mismo que el backtest


def evaluate_record(rec: dict, bars: list[Bar], bench: dict | None = None) -> dict | None:
    """Qué pasó tras el aviso, con cierres diarios. None si aún no ha cerrado d1.

    d0 = primera sesión que cierra después del aviso; d1 la siguiente (sin look-ahead: nada
    anterior al aviso cuenta como resultado).
    - ret_d0/ret_d1: rentabilidad bruta frente al precio del aviso.
    - abn_d0/abn_d1: rentabilidad **anormal** = acción − índice (QQQ) en la misma ventana. Así
      una subida general del mercado (p. ej. el rally de diciembre) no cuenta como acierto.
      La ventana empieza en el cierre de referencia (`ref_day`) para el índice; para la acción,
      en el precio del aviso si llegó con el mercado cerrado, o en el cierre de referencia si
      llegó con el mercado abierto (con datos diarios no se sabe dónde estaba el índice a esa
      hora, así que se mide igual para los dos).
    - acierta: signo de abn_d1 frente a la dirección (None si neutral o sin datos del índice).
    - en_rango: el cierre de d1 queda dentro del rango típico.
    - stop_tocado: algún cierre hasta d5 por debajo del stop (con cierres, no mínimos intradía).
    `bench`: barras del índice por fecha (date -> Bar).
    """
    t = datetime.fromisoformat(rec["created_utc"])
    after = [b for b in bars if b.close_utc > t]
    if len(after) < 2:
        return None
    rng = rec["range"]
    p = rng["price"]
    d0, d1 = after[0], after[1]
    r0, r1 = d0.close / p - 1, d1.close / p - 1

    abn0 = abn1 = bench_d1 = None
    ref_day = rec.get("ref_day")
    if bench and ref_day:
        from datetime import date as _date
        b_ref = bench.get(_date.fromisoformat(ref_day))
        b0, b1 = bench.get(d0.day), bench.get(d1.day)
        if b_ref and b0 and b1:
            start = rng["ref_close"] if timing_at(t) == "intra" else p
            bench_d1 = b1.close / b_ref.close - 1
            abn0 = (d0.close / start - 1) - (b0.close / b_ref.close - 1)
            abn1 = (d1.close / start - 1) - bench_d1

    acierta = None
    if abn1 is not None:
        if rec["direction"] == "positive":
            acierta = abn1 > 0
        elif rec["direction"] == "negative":
            acierta = abn1 < 0
    en_rango = rng["typical_low"] <= d1.close <= rng["typical_high"]
    stop_tocado = None
    if rng.get("stop") is not None:
        stop_tocado = any(b.close <= rng["stop"] for b in after[:EVAL_HORIZON + 1])
    return {"key": rec["key"], "ticker": rec["ticker"], "direction": rec["direction"],
            "action": rng["action"], "created_utc": rec["created_utc"],
            "d0_day": d0.day.isoformat(), "known_utc": d1.close_utc.isoformat(),
            "ret_d0": r0, "ret_d1": r1,
            "abn_d0": abn0, "abn_d1": abn1, "bench_d1": bench_d1,
            "acierta": acierta, "en_rango": en_rango, "stop_tocado": stop_tocado}


def _share(xs: list[bool]) -> str:
    return f"{sum(xs) / len(xs) * 100:.0f}%" if xs else "—"


def _mean_pct(xs: list[float]) -> str:
    return f"{sum(xs) / len(xs) * 100:+.2f}%".replace(".", ",") if xs else "—"


def _block(nombre: str, results: list[dict], min_n: int) -> list[str]:
    n = len(results)
    marca = "" if n >= min_n else " (poco fiable)"
    dirigidos = [r["acierta"] for r in results if r["acierta"] is not None]
    abn = [r["abn_d1"] for r in results if r["abn_d1"] is not None
           and r["direction"] in ("positive", "negative")]
    # anormal "a favor": positivo si se movió en la dirección del aviso
    favor = [r["abn_d1"] if r["direction"] == "positive" else -r["abn_d1"]
             for r in results if r["abn_d1"] is not None and r["direction"] in ("positive", "negative")]
    mercado = [r["bench_d1"] for r in results if r.get("bench_d1") is not None]
    stops = [r["stop_tocado"] for r in results if r["stop_tocado"] is not None]
    return [f"{nombre}: N={n}{marca}",
            f"  Dirección acertada a d1 frente a {BENCH}: {_share(dirigidos)} (N={len(dirigidos)})",
            f"  Anormal d1 a favor del aviso, media: {_mean_pct(favor)} (N={len(abn)})",
            f"  {BENCH} en la misma ventana, media: {_mean_pct(mercado)} (lo que se habría ganado sin la noticia)",
            f"  Cierre de d1 dentro del rango típico: {_share([r['en_rango'] for r in results])}",
            f"  Stop tocado en 5 sesiones (con cierres): {_share(stops)} (N={len(stops)})"]


def is_december(r: dict) -> bool:
    return datetime.fromisoformat(r["created_utc"]).astimezone(NY_TZ).month == 12


def summarize_evaluations(results: list[dict], pending: int, min_n: int) -> list[str]:
    """Resumen legible. Aciertos medidos frente al índice; diciembre aparte (rally de fin de año).

    Siempre con N; con N < min_n, 'poco fiable'.
    """
    dic = [r for r in results if is_december(r)]
    resto = [r for r in results if not is_december(r)]
    lines = [f"Avisos sombra evaluados: N={len(results)}"
             f"{'' if len(results) >= min_n else ' (poco fiable)'} · pendientes de cierre: {pending}"]
    lines += _block("Todos", results, min_n)
    if dic:
        lines += _block("Diciembre (rally de fin de año: el mercado suele subir)", dic, min_n)
    if resto:
        lines += _block("Resto del año", resto, min_n)
    sin_indice = sum(r["abn_d1"] is None for r in results)
    if sin_indice:
        lines.append(f"Sin datos de {BENCH} para {sin_indice} avisos: no cuentan como acierto ni fallo.")
    for r in results:
        ok = {True: "✓", False: "✗", None: "·"}[r["acierta"]]
        anormal = (f", anormal d1 {r['abn_d1'] * 100:+.1f}%" if r["abn_d1"] is not None else "")
        lines.append(f"  {ok} {r['ticker']} {r['d0_day']} {ARROW.get(r['direction'], '')} "
                     f"{r['action']}: d0 {r['ret_d0'] * 100:+.1f}%, d1 {r['ret_d1'] * 100:+.1f}%{anormal}")
    return lines


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def timing_at(t_utc: datetime) -> str:
    """Momento del aviso como en el backtest: pre (antes de abrir), intra o post."""
    t_ny = t_utc.astimezone(NY_TZ)
    session = regular_session(t_ny.date())
    if session is None or t_ny >= session[1]:
        return "post"
    return "pre" if t_ny < session[0] else "intra"


class ShadowRunner:
    """Construye, imprime y guarda avisos sombra. Un fallo de precio no para el ciclo.

    `events`: reacciones históricas del backtest (twn.ranges.load_events); vacío = sin histórico.
    `held`: tickers con posición abierta (por ahora no hay cartera en el sistema: vacío).
    """

    def __init__(self, cfg: dict, log: ShadowLog, events: list[dict], *,
                 snapshot_fn=fetch_snapshot, clock=now_utc, out=print,
                 held: set[str] | None = None, on_record=None):
        self.cfg, self.log, self.events = cfg, log, events
        self.snapshot_fn, self.clock, self.out = snapshot_fn, clock, out
        self.held = held or set()
        self.on_record = on_record   # p. ej. twn.live.LiveNotifier.handle (avisos en tiempo real)
        self.lessons_id: str | None = None   # id de las lecciones del clasificador (twn.learning)
        self.min_n = cfg["alerts"]["min_n_reliable"]
        self.stop_pct = cfg["risk"]["suggested_stop_pct"]   # solo se lee
        self._snaps: dict[str, Snapshot | None] = {}

    def _snapshot(self, ticker: str, now: datetime) -> Snapshot | None:
        if ticker not in self._snaps:
            try:
                self._snaps[ticker] = self.snapshot_fn(ticker, now)
            except Exception as e:
                self.out(f"[{ticker}] sombra: sin precio ({type(e).__name__}: {e})")
                self._snaps[ticker] = None
        return self._snaps[ticker]

    def handle(self, *, ticker: str, source: str, title: str, published_at: str | None,
               direction: str, group: str | None, confidence: float | None = None,
               event_type: str | None = None, reason: str = "",
               url: str | None = None, explore: bool = False) -> dict | None:
        """Aviso sombra para una noticia ya clasificada. None si ya estaba, es vieja o no hay precio."""
        if self.log.seen(record_key(ticker, source, title)):
            return None
        now = self.clock()
        if published_at:
            try:
                edad_h = (now - datetime.fromisoformat(published_at)).total_seconds() / 3600
            except (ValueError, TypeError):
                edad_h = 0.0
            if edad_h > MAX_AGE_H:
                return None
        snap = self._snapshot(ticker, now)
        if snap is None:
            return None
        # group None = no hay un tipo de presentación comparable: volatilidad del propio valor
        stats = (reaction_stats(self.events, group, before=now, min_n=self.min_n,
                                timing=timing_at(now)) if group else None)
        ratio = ratio_stats(self.events, before=now, min_n=self.min_n, ticker=ticker)
        rng = compute_range(snap, direction, stats, stop_pct=self.stop_pct,
                            held=ticker in self.held, ratio=ratio,
                            event_type=event_type, confidence=confidence)
        rec = make_record(ticker=ticker, source=source, title=title, published_at=published_at,
                          direction=direction, confidence=confidence, event_type=event_type,
                          reason=reason, snap=snap, rng=rng, created_utc=now, url=url,
                          explore=explore, lessons=self.lessons_id)
        self.log.append(rec)
        self.out(shadow_text(rec, self.min_n))
        if self.on_record is not None:
            try:
                self.on_record(rec)
            except Exception as e:   # un fallo del envío no para el ciclo
                self.out(f"[{ticker}] tiempo real: error {type(e).__name__}: {e}")
        return rec

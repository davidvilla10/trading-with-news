"""Ciclo de ingesta (Fase 1, sin LLM): SEC EDGAR + noticias de Finnhub.

Uso:  python run_ingest.py               un ciclo (guarda y avisa por Telegram)
      python run_ingest.py --dry-run     solo imprime; no guarda ni envía
      python run_ingest.py --loop        repite cada ingest.poll_seconds (Ctrl+C para parar)
      python run_ingest.py --dry-run --llm             además clasifica con el LLM (gasta API)
      python run_ingest.py --dry-run --llm --no-cache  vuelve a clasificar aunque ya estén en caché
      python run_ingest.py --dry-run --save-fixture data/eval/hoy.json   guarda los titulares
          de Finnhub para compararlos luego con run_eval.py
      python run_ingest.py --dry-run --fixture F.json  usa noticias de Finnhub guardadas (sin red)
      python run_ingest.py --dry-run --llm --shadow    modo sombra: avisos de PRUEBA con rango de
                                                       precio, solo impresos y guardados en
                                                       data/shadow/alerts.jsonl (no se envían)
      python run_ingest.py --dry-run --llm --shadow --live   además envía a Telegram los avisos
                                                       nuevos con dirección, si live_alerts está
                                                       activo hoy (twn/live.py). Sigue sin tocar la BD

- EDGAR: solo los formularios de ingest.forms (8-K, 6-K...). Con --llm, cada presentación se
  clasifica leyendo su comunicado adjunto (EX-99.1): ya no sale siempre neutral.
- Exploración (sección explore): con --llm --shadow, cada ciclo mira también las noticias de una
  tanda de empresas del NASDAQ-100 fuera de la lista (rotando) y avisa solo de oportunidades claras.
- Aprendizaje: el clasificador recibe las lecciones de data/learning/lessons.json (run_learn.py).
- Finnhub: se guarda todo; a Telegram solo van titulares que pasan el prefiltro (no genéricos y
  que nombran la empresa), tienen palabras clave y no superan el tope diario.
- En --dry-run se muestra solo lo que pasa el prefiltro; con --llm, la clasificación del modelo.
- La primera pasada de cada fuente con su tabla vacía guarda sin avisar (seed_silently).
- Los avisos son provisionales (silenciosos): la prioridad real llega con el clasificador (Fase 2).
"""
import sys
import time
from datetime import datetime, timezone

from twn.config import ROOT, load_env, load_settings
from twn.filter.cache import LLMCache
from twn.filter.llm import ESCALATE_BELOW, Usage
from twn.filter.pipeline import classify_filing, dry_report
from twn.filter.prefilter import prefilter
from twn.db import (connect, insert_news, is_duplicate_title, mark_notified, notified_today)
from twn.ingest import finnhub as fh
from twn.ingest.edgar import feed_url, fetch, is_recent, is_relevant, label_items, parse_feed
from twn.ingest.net import SourceBreaker
from twn.shadow import record_key
from twn.telegram_bot import send_message


def _arg_value(flag: str) -> str | None:
    return sys.argv[sys.argv.index(flag) + 1] if flag in sys.argv[:-1] else None


fixture = _arg_value("--fixture")
save_fixture = _arg_value("--save-fixture")   # solo en --dry-run
saved: dict[str, list[dict]] = {}
dry = "--dry-run" in sys.argv or fixture is not None   # con fixture nunca se guarda ni envía
loop = "--loop" in sys.argv
use_llm = "--llm" in sys.argv and dry                   # de momento el LLM solo en modo prueba
use_shadow = "--shadow" in sys.argv and dry             # el modo sombra nunca toca la BD
use_live = "--live" in sys.argv and use_shadow          # tiempo real: envía los avisos sombra nuevos
cfg, env = load_settings(), load_env()
lcfg = cfg.get("llm", {})
usage = Usage()   # tokens del LLM en esta ejecución (para estimar el coste)
# Caché de clasificaciones en un SQLite aparte (no la base de noticias): un titular ya
# clasificado no se vuelve a pagar en la siguiente ejecución.
llm_cache = (LLMCache(ROOT / lcfg.get("cache_path", "data/llm_cache.db"))
             if use_llm and "--no-cache" not in sys.argv else None)
ing = cfg["ingest"]
fcfg = cfg.get("finnhub", {})
ua = env.get("SEC_USER_AGENT")
if not ua and fixture is None:
    raise SystemExit("Falta SEC_USER_AGENT en .env (la SEC exige identificarte)")
fkey = env.get("FINNHUB_API_KEY")
token, chat = env.get("TELEGRAM_BOT_TOKEN"), env.get("TELEGRAM_CHAT_ID")
conn = None if dry else connect()
LEARN_DIR = ROOT / "data" / "learning"
learn_cfg = cfg.get("learning") or {}
explore_cfg = cfg.get("explore") or {}


def _lessons() -> tuple[str | None, str]:
    """Lecciones del historial para el clasificador (twn.learning). Sin ellas, prompt de siempre."""
    if not use_llm or not learn_cfg.get("enabled", True):
        return None, ""
    from twn.learning import load_lessons
    return load_lessons(LEARN_DIR / "lessons.json")


lessons_id, lessons = _lessons()
if lessons:
    print(f"Aprendizaje: el clasificador usa las lecciones del {lessons_id}")


def _shadow_runner():
    if not use_shadow:
        return None
    from twn.ranges import load_events
    from twn.shadow import ShadowLog, ShadowRunner
    path = ROOT / "data" / "backtest" / "events.csv"
    events = load_events(path) if path.exists() else []
    if not events:
        print("Modo sombra sin backtest (data/backtest/events.csv): los rangos usan solo la "
              "volatilidad y salen como poco fiables. Ejecuta python run_backtest.py")
    from twn.live import held_tickers
    # held: con posición, un aviso negativo da zona para reducir (nunca cortos)
    runner = ShadowRunner(cfg, ShadowLog(ROOT / "data" / "shadow" / "alerts.jsonl"), events,
                          on_record=_live_handler(), held=held_tickers(cfg))
    runner.lessons_id = lessons_id
    return runner


def _live_handler():
    """Envío en tiempo real (pedido por David): solo con --live y live_alerts activo hoy."""
    if not use_live:
        return None
    from twn.live import LiveNotifier, live_active
    from twn.market_hours import NY_TZ
    if not live_active(datetime.now(timezone.utc).astimezone(NY_TZ).date(), cfg):
        print("Tiempo real desactivado hoy (live_alerts en settings.yaml): solo modo sombra")
        return None
    if not (token and chat):
        print("Tiempo real: falta TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID; solo modo sombra")
        return None
    from twn.learning import DEFAULT_FAIL_BELOW, load_calibration
    calibration = None
    if learn_cfg.get("enabled", True):
        calibration = load_calibration(LEARN_DIR / "evaluations.jsonl", datetime.now(timezone.utc),
                                       cfg["alerts"]["min_n_reliable"],
                                       float(learn_cfg.get("fail_below", DEFAULT_FAIL_BELOW)))
    return LiveNotifier(cfg, token=token, chat_id=chat, send_fn=send_message,
                        state_path=ROOT / "data" / "shadow" / "live_sent.jsonl",
                        calibration=calibration).handle


shadow = _shadow_runner()


def _shadow(**kw) -> None:
    """Pasa una noticia al modo sombra. Un fallo aquí no para el ciclo."""
    if shadow is None:
        return
    try:
        shadow.handle(**kw)
    except Exception as e:
        print(f"[{kw.get('ticker')}] sombra: error {type(e).__name__}: {e}")


def _on_llm_event(ticker: str, explore: bool = False):
    from twn.ranges import group_for

    def cb(c, it) -> None:
        if c.ticker != ticker:   # el titular habla sobre todo de otra empresa: no se mezcla
            return
        _shadow(ticker=ticker, source=f"Finnhub {it.get('publisher') or ''}".strip(),
                title=it["title"], published_at=it.get("published_at"), direction=c.direction,
                group=group_for(event_type=c.event_type, title=it["title"]), confidence=c.confidence,
                event_type=c.event_type, reason=c.reason, url=it.get("url"), explore=explore)
    return cb


def _llm_client():
    if not use_llm:
        return None
    from twn.filter.llm import make_client
    from twn.filter.ollama_backend import is_ollama
    models = [lcfg.get("model") or "", lcfg.get("first_pass_model") or ""]
    needs_claude = any(m and not is_ollama(m) for m in models)
    if needs_claude and not env.get("ANTHROPIC_API_KEY"):
        print("Sin ANTHROPIC_API_KEY en .env: se muestra solo el prefiltro")
        return None
    from twn.filter.guard import GuardedClient
    # Freno: sin crédito o con el tope diario gastado, el ciclo sigue solo con el prefiltro.
    return GuardedClient(make_client(env.get("ANTHROPIC_API_KEY"), ollama_host=lcfg.get("ollama_host")),
                         max_usd_per_day=lcfg.get("max_usd_per_day"),
                         state_path=ROOT / lcfg.get("spend_path", "data/llm_spend.json"),
                         pause_hours=lcfg.get("pause_hours_on_billing_error", 1.0))


def _print_dry(ticker: str, items: list[dict], client, explore: bool = False) -> None:
    aliases = None
    if explore:   # fuera de la lista: el LLM solo puede elegir esa empresa (o NINGUNO)
        from twn.universe import explore_aliases
        aliases = explore_aliases()
    tickers = [ticker] if explore else list(cfg["watchlist"])
    for line in dry_report(items, ticker, tickers, client=client, lessons=lessons, aliases=aliases,
                           model=lcfg.get("model"), effort=lcfg.get("effort"),
                           min_confidence=lcfg.get("min_confidence", 0.0), usage=usage,
                           first_pass_model=lcfg.get("first_pass_model") or None, cache=llm_cache,
                           escalate_below=lcfg.get("escalate_below", ESCALATE_BELOW),
                           on_event=_on_llm_event(ticker, explore) if shadow else None):
        print(line)


def run_fixture(path: str) -> int:
    """Dry-run sin red: JSON de Finnhub guardado (lista o {ticker: lista})."""
    import json
    data = json.loads(open(path, encoding="utf-8").read())
    por_ticker = data if isinstance(data, dict) else {"NVDA": data}
    client = _llm_client()
    for ticker, raw in por_ticker.items():
        _print_dry(ticker, fh.parse_news(json.dumps(raw)), client)
    _print_usage()
    return 0


def _print_usage() -> None:
    if usage.calls:
        print(usage.summary())


def _delay_min(published_iso, received_iso):
    if not published_iso:
        return None
    pub = datetime.fromisoformat(published_iso)
    rec = datetime.fromisoformat(received_iso)
    return max(0.0, (rec - pub).total_seconds() / 60)


def _is_seed(source: str) -> bool:
    if conn is None or not ing.get("seed_silently"):
        return False
    return conn.execute("SELECT COUNT(*) FROM news WHERE source=?", (source,)).fetchone()[0] == 0


def _notify(text: str, ticker: str) -> bool:
    if not (token and chat):
        return False
    try:
        send_message(token, chat, text, silent=True)
        return True
    except Exception as e:
        print(f"[{ticker}] no se pudo enviar a Telegram: {e}")
        return False


def _classify_sec(client, ticker: str, it: dict, labels: str):
    """Clasifica una 8-K/6-K con el LLM leyendo su comunicado. None si no se puede."""
    if client is None:
        return None
    from twn.ingest.edgar_text import filing_excerpt
    from twn.universe import name_of
    excerpt = filing_excerpt(it.get("url"), lambda u: fetch(u, ua))
    title = (f"{name_of(ticker)} ({ticker}) presenta un {it['form']} a la SEC · items "
             f"{', '.join(it['items']) or '—'}{' (' + labels + ')' if labels else ''}")
    c = classify_filing(ticker, title, excerpt, list(cfg["watchlist"]), client=client,
                        model=lcfg.get("model"), effort=lcfg.get("effort"), cache=llm_cache,
                        usage=usage, lessons=lessons)
    if c is None or not c.relevant or c.ticker != ticker \
            or c.confidence < lcfg.get("min_confidence", 0.0):
        return None
    print(f"    LLM: {c.direction} {c.event_type} conf {c.confidence:.2f} · {c.reason}")
    return c


def run_edgar(seed: bool) -> int:
    new_total = 0
    client = _llm_client() if dry and shadow else None
    for ticker, info in cfg["watchlist"].items():
        try:
            items = parse_feed(fetch(feed_url(info["cik"], count=ing["count"]), ua))
        except Exception as e:  # una empresa que falla no debe parar el ciclo
            print(f"[{ticker}] error SEC: {e}")
            continue
        relevantes = [i for i in items if is_relevant(i["form"], ing["forms"])
                      and is_recent(i["published_at"], ing.get("max_age_days"))]
        for it in relevantes:
            now = datetime.now(timezone.utc).isoformat()
            labels = label_items(it["items"])
            if dry:
                print(f"[{ticker}] SEC {it['published_at']} {it['form']} {','.join(it['items'])} {labels}".rstrip())
                if shadow:   # con LLM, dirección leyendo el comunicado; sin él, neutral (información)
                    from twn.ranges import group_for
                    titulo = f"{it['form']} {','.join(it['items'])} {labels} {it['published_at']}".strip()
                    rk = record_key(ticker, f"SEC {it['form']}", titulo)
                    c = None if shadow.log.seen(rk) else _classify_sec(client, ticker, it, labels)
                    _shadow(ticker=ticker, source=f"SEC {it['form']}", title=titulo,
                            published_at=it["published_at"],
                            direction=c.direction if c else "neutral",
                            group=group_for(form=it["form"], items=it["items"]),
                            confidence=c.confidence if c else None,
                            event_type=(c.event_type if c else labels or None),
                            reason=c.reason if c else "", url=it.get("url"))
                continue
            nid = insert_news(conn, source="edgar", external_id=it["external_id"], ticker=ticker,
                              title=it["title"], url=it["url"], published_at=it["published_at"],
                              received_at=now, form=it["form"], items=",".join(it["items"]))
            if not nid:
                continue
            new_total += 1
            if seed:
                continue
            d = _delay_min(it["published_at"], now)
            retraso = f" · llegó con {d:.0f} min de retraso" if d is not None else ""
            if _notify(f"⚪ {ticker} · SEC {it['form']}" + (f" ({labels})" if labels else "")
                       + retraso + f"\n{it['url']}", ticker):
                mark_notified(conn, nid)
        time.sleep(0.2)  # cortesía con la SEC
    return new_total


def run_finnhub(seed: bool) -> int:
    if not (fcfg.get("enabled") and fkey):
        return 0
    new_total = 0
    breaker = SourceBreaker(fcfg.get("max_consecutive_failures", 3))
    client = _llm_client() if dry else None
    for ticker in cfg["watchlist"]:
        if breaker.open:
            print(f"[Finnhub] {breaker.fallos} empresas seguidas sin respuesta: se salta el resto "
                  "de este ciclo. Si se repite, ejecuta python diag_finnhub.py")
            break
        try:
            url = fh.news_url(ticker, fkey, lookback_days=fcfg.get("lookback_days", 1))
            items = fh.parse_news(fh.fetch(url))
        except Exception as e:
            breaker.fail()
            print(f"[{ticker}] error Finnhub: {fh.redact(str(e), fkey)}")
            continue
        breaker.ok()
        if dry:
            if save_fixture:
                saved[ticker] = [fh.to_raw(it) for it in items]
            _print_dry(ticker, items, client)
            time.sleep(0.2)
            continue
        for it in items:
            hits = fh.keyword_hits(f"{it['title']} {it['summary']}", fcfg.get("keywords", []))
            if is_duplicate_title(conn, ticker, it["title"], fcfg.get("dedupe_hours", 24)):
                continue
            now = datetime.now(timezone.utc).isoformat()
            nid = insert_news(conn, source="finnhub", external_id=it["external_id"], ticker=ticker,
                              title=it["title"], url=it["url"], published_at=it["published_at"],
                              received_at=now, summary=it["summary"], publisher=it["publisher"])
            if not nid:
                continue
            new_total += 1
            if seed or not hits or not prefilter(it["title"], it["summary"], ticker).keep:
                continue
            if notified_today(conn, "finnhub") >= fcfg.get("max_telegram_per_day", 15):
                continue
            d = _delay_min(it["published_at"], now)
            retraso = f" · hace {d:.0f} min" if d is not None else ""
            if _notify(f"🟡 {ticker} · {it['publisher']}{retraso}\n{it['title']}\n"
                       f"Palabras clave: {', '.join(hits)}\n{it['url']}", ticker):
                mark_notified(conn, nid)
        time.sleep(0.2)
    if dry and client is not None and shadow is not None and explore_cfg.get("enabled", False):
        run_explore(client, breaker)
    return new_total


def run_explore(client, breaker) -> int:
    """Noticias de una tanda de empresas del NASDAQ-100 fuera de la lista (rotando en cada ciclo).

    Pasan por el mismo prefiltro, LLM y rango que las de la lista; el envío decide en twn.live
    (solo oportunidades de compra claras). Devuelve cuántas empresas se consultaron.
    """
    import json
    from twn.universe import EXPLORE, explore_batch
    estado = ROOT / "data" / "explore_state.json"
    try:
        offset = int(json.loads(estado.read_text(encoding="utf-8")).get("offset", 0))
    except (OSError, ValueError, AttributeError):
        offset = 0
    tickers = [t for t in EXPLORE if t not in cfg["watchlist"]]
    tanda, offset = explore_batch(tickers, offset, int(explore_cfg.get("per_cycle", 15)))
    estado.parent.mkdir(parents=True, exist_ok=True)
    estado.write_text(json.dumps({"offset": offset}), encoding="utf-8")
    hechas = 0
    for ticker in tanda:
        if breaker.open:
            break
        try:
            items = fh.parse_news(fh.fetch(fh.news_url(ticker, fkey,
                                                       lookback_days=fcfg.get("lookback_days", 1))))
        except Exception as e:
            breaker.fail()
            print(f"[{ticker}] exploración: error Finnhub: {fh.redact(str(e), fkey)}")
            continue
        breaker.ok()
        hechas += 1
        _print_dry(ticker, items, client, explore=True)
        time.sleep(0.2)
    print(f"Exploración NASDAQ-100: {hechas} empresas consultadas ({', '.join(tanda)})")
    return hechas


def main():
    seed_e, seed_f = _is_seed("edgar"), _is_seed("finnhub")
    if seed_e or seed_f:
        print("Primera pasada silenciosa en: " + ", ".join(
            n for n, s in (("EDGAR", seed_e), ("Finnhub", seed_f)) if s))
    ne = run_edgar(seed_e)
    nf = run_finnhub(seed_f)
    _print_usage()
    if dry and save_fixture and saved:
        import json
        from pathlib import Path
        Path(save_fixture).parent.mkdir(parents=True, exist_ok=True)
        Path(save_fixture).write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")
        print(f"Titulares guardados en {save_fixture} ({sum(map(len, saved.values()))})")
    if not dry:
        print(f"{datetime.now():%H:%M:%S} · nuevas: SEC {ne}, Finnhub {nf}")
    return ne + nf


if __name__ == "__main__":
    if fixture:
        run_fixture(fixture)
    elif loop and not dry:
        while True:
            try:
                main()
            except Exception as e:
                print(f"error en el ciclo: {fh.redact(str(e), fkey)}")
            time.sleep(ing["poll_seconds"])
    else:
        main()

"""Resumen del cierre: avisos sombra de la sesión y su resultado, a tu Telegram (🧪 PRUEBA).

Uso:  python run_daily_summary.py                     hoy (día de Nueva York)
      python run_daily_summary.py --date 2026-12-07   otro día (p. ej. para recuperar uno)
      python run_daily_summary.py --print             solo lo imprime, sin enviar
      python run_daily_summary.py --force             reenvía aunque ya se enviara ese día

Lee data/shadow/alerts.jsonl y precios de Yahoo (sin clave). Envía solo a TELEGRAM_CHAT_ID
(el único chat autorizado) y en silencio. Guarda el texto en data/shadow/summaries/AAAA-MM-DD.txt
y una marca .sent para no enviarlo dos veces. No escribe en la base de datos.
El periodo activo (hasta cuándo) va en la sección daily_summary de config/settings.yaml.
"""
import argparse
import re
from datetime import date, datetime, timezone
from html import unescape

from twn.config import ROOT, load_env, load_settings
from twn.daily_summary import (bench_move, build_summary, daily_bars, day_prices, in_period,
                               ny_today, session_alerts)
from twn.live import held_tickers
from twn.market_hours import regular_session
from twn.shadow import ShadowLog
from twn.telegram_bot import send_message

p = argparse.ArgumentParser()
p.add_argument("--date", type=date.fromisoformat, help="día de Nueva York, AAAA-MM-DD")
p.add_argument("--print", dest="solo_imprimir", action="store_true")
p.add_argument("--force", action="store_true", help="ignora el periodo y la marca de enviado")
args = p.parse_args()

cfg = load_settings()
ds = cfg.get("daily_summary") or {}
day = args.date or ny_today(datetime.now(timezone.utc))
if regular_session(day) is None:
    raise SystemExit(f"{day}: no hubo sesión en NYSE, no hay resumen")
if datetime.now(timezone.utc) < regular_session(day)[1] and not args.solo_imprimir:
    raise SystemExit(f"{day}: la sesión aún no ha cerrado (usa --print para ver cómo va)")
if not args.force and not args.solo_imprimir and not in_period(day, cfg):
    raise SystemExit(f"{day}: resumen diario desactivado o fuera de periodo (daily_summary en settings.yaml)")

out_dir = ROOT / "data" / "shadow" / "summaries"
marca = out_dir / f"{day.isoformat()}.sent"
if marca.exists() and not args.force and not args.solo_imprimir:
    raise SystemExit(f"{day}: el resumen ya se envió (usa --force para reenviar)")

records = ShadowLog(ROOT / "data" / "shadow" / "alerts.jsonl").read()
alerts = session_alerts(records, day)
print(f"{day}: {len(alerts)} avisos sombra en la sesión (de {len(records)} guardados en total)")
prices = {t: day_prices(t, day, daily_fn=daily_bars) for t in sorted({a["ticker"] for a in alerts})}
msgs = build_summary(day, alerts, prices, notional=float(ds.get("notional_usd", 1000)),
                     min_n=cfg["alerts"]["min_n_reliable"], bench=bench_move(day),
                     held=held_tickers(cfg))

texto = "\n\n".join(unescape(re.sub(r"<[^>]+>", "", m)) for m in msgs)
print(texto)
if args.solo_imprimir:
    raise SystemExit(0)

out_dir.mkdir(parents=True, exist_ok=True)
(out_dir / f"{day.isoformat()}.txt").write_text(texto, encoding="utf-8")
env = load_env()
token, chat = env.get("TELEGRAM_BOT_TOKEN"), env.get("TELEGRAM_CHAT_ID")
if not token or not chat:
    raise SystemExit("Falta TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID: no se envía (el texto queda guardado)")
enviados = 0
for m in msgs:
    try:
        send_message(token, chat, m, silent=True, parse_mode="HTML")
        enviados += 1
    except Exception as e:   # nunca mostrar el token
        print(f"No se pudo enviar: {type(e).__name__}: {str(e).replace(token, '***')}")
if enviados:
    marca.write_text(datetime.now(timezone.utc).isoformat(), encoding="utf-8")
print(f"Enviados {enviados} de {len(msgs)} mensajes.")
raise SystemExit(0 if enviados == len(msgs) else 1)

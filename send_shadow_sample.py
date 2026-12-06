"""Miniensayo: manda a tu Telegram los últimos avisos sombra, marcados como 🧪 PRUEBA.

Uso:  python send_shadow_sample.py              los 3 más recientes de hoy (hora de Madrid)
      python send_shadow_sample.py --last 5     hasta 5 (tope del ensayo)
      python send_shadow_sample.py --all-days   no limita a hoy
      python send_shadow_sample.py --print      solo los imprime, sin enviar

Antes: python run_ingest.py --dry-run --llm --shadow (genera data/shadow/alerts.jsonl).
Solo envía a TELEGRAM_CHAT_ID de .env. No escribe en la base de datos ni cambia el ciclo en vivo.
"""
import argparse
from datetime import datetime

from twn.config import ROOT, load_env, load_settings
from twn.market_hours import MADRID_TZ
from twn.shadow import ShadowLog
from twn.shadow_send import MAX_SEND, pick_recent, plain, send_sample, trial_text
from twn.telegram_bot import send_message

p = argparse.ArgumentParser()
p.add_argument("--last", type=int, default=3)
p.add_argument("--all-days", action="store_true")
p.add_argument("--print", dest="solo_imprimir", action="store_true")
args = p.parse_args()

cfg = load_settings()
min_n = cfg["alerts"]["min_n_reliable"]
records = ShadowLog(ROOT / "data" / "shadow" / "alerts.jsonl").read()
day = None if args.all_days else datetime.now(MADRID_TZ).date()
if args.last > MAX_SEND:
    print(f"Tope del ensayo: {MAX_SEND} avisos")
if not pick_recent(records, args.last, day):
    raise SystemExit("No hay avisos sombra de hoy: ejecuta python run_ingest.py --dry-run --llm --shadow "
                     "o usa --all-days")
if args.solo_imprimir:
    for r in pick_recent(records, args.last, day):
        print(plain(trial_text(r, min_n)), end="\n\n")
else:
    env = load_env()
    n = send_sample(records, n=args.last, token=env.get("TELEGRAM_BOT_TOKEN"),
                    chat_id=env.get("TELEGRAM_CHAT_ID"), min_n=min_n, send_fn=send_message, day=day)
    print(f"Enviados {n} avisos de prueba.")

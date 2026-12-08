"""Punto de entrada del servidor: lo lanzan los temporizadores de systemd (deploy/).

Uso:  python run_scheduled.py ingest      ciclo sombra si estamos en horario de mercado
      python run_scheduled.py evaluate    evaluación diaria de los avisos sombra (días con sesión)
      python run_scheduled.py summary     resumen del cierre a Telegram (🧪 PRUEBA, días con sesión)
      python run_scheduled.py ingest --force   ignora el horario (para probar a mano)

El ciclo va siempre con --dry-run --llm --shadow y no envía nada. Solo `summary` envía, a
TELEGRAM_CHAT_ID y marcado como PRUEBA, mientras daily_summary esté activo en settings.yaml.
La evaluación se guarda en data/shadow/reports/AAAA-MM-DD.txt (fuera de Git).
"""
import argparse
import subprocess
import sys
from datetime import datetime, timezone

from twn.config import ROOT
from twn.scheduler import (evaluate_command, had_session, in_window, ingest_command,
                           summary_command)

p = argparse.ArgumentParser()
p.add_argument("job", choices=["ingest", "evaluate", "summary"])
p.add_argument("--force", action="store_true", help="ignora el horario de mercado")
args = p.parse_args()

now = datetime.now(timezone.utc)
if args.job == "ingest":
    if not args.force and not in_window(now):
        print(f"{now.isoformat(timespec='seconds')} fuera de horario de mercado: nada que hacer")
        sys.exit(0)
    sys.exit(subprocess.run(ingest_command(), cwd=ROOT).returncode)

if not args.force and not had_session(now):
    print(f"{now.isoformat(timespec='seconds')} hoy no hubo sesión: nada que hacer")
    sys.exit(0)
if args.job == "summary":
    sys.exit(subprocess.run(summary_command(), cwd=ROOT).returncode)
res = subprocess.run(evaluate_command(), cwd=ROOT, capture_output=True, text=True)
out = res.stdout + (res.stderr if res.returncode else "")
print(out)
reports = ROOT / "data" / "shadow" / "reports"
reports.mkdir(parents=True, exist_ok=True)
(reports / f"{now.date().isoformat()}.txt").write_text(out, encoding="utf-8")
sys.exit(res.returncode)

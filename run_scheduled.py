"""Punto de entrada del servidor: lo lanzan los temporizadores de systemd (deploy/).

Uso:  python run_scheduled.py ingest      ciclo sombra si estamos en horario de mercado
      python run_scheduled.py evaluate    evaluación diaria de los avisos sombra (días con sesión)
      python run_scheduled.py summary     resumen del cierre a Telegram (🧪 PRUEBA, días con sesión)
      python run_scheduled.py ingest --force   ignora el horario (para probar a mano)

El ciclo va siempre con --dry-run --llm --shadow (no toca la base de noticias). Envía a
TELEGRAM_CHAT_ID solo: `summary` (marcado PRUEBA, mientras daily_summary esté activo) y, desde
live_alerts.since, el ciclo con --live (avisos en tiempo real, ventana ampliada a premercado).
La evaluación se guarda en data/shadow/reports/AAAA-MM-DD.txt (fuera de Git). Después,
`evaluate` lanza el aprendizaje (run_learn.py): actualiza las lecciones del LLM y, los viernes,
envía el informe semanal de aciertos al chat autorizado.
"""
import argparse
import subprocess
import sys
from datetime import datetime, timezone

from twn.config import ROOT, load_settings
from twn.scheduler import (evaluate_command, had_session, ingest_command, ingest_plan,
                           learn_command, summary_command)

p = argparse.ArgumentParser()
p.add_argument("job", choices=["ingest", "evaluate", "summary"])
p.add_argument("--force", action="store_true", help="ignora el horario de mercado")
args = p.parse_args()

now = datetime.now(timezone.utc)
if args.job == "ingest":
    toca, live = ingest_plan(now, load_settings())
    if not args.force and not toca:
        print(f"{now.isoformat(timespec='seconds')} fuera de horario de mercado: nada que hacer")
        sys.exit(0)
    sys.exit(subprocess.run(ingest_command(live=live), cwd=ROOT).returncode)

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
# Aprendizaje: aunque la evaluación falle, se intenta (lee sus propios precios).
learn = subprocess.run(learn_command(now, load_settings()), cwd=ROOT)
sys.exit(res.returncode or learn.returncode)

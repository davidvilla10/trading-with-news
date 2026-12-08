# Servidor para el modo sombra

El servidor ejecuta, sin depender del portátil ni de WARP:
- `run_scheduled.py ingest` cada 5 min; solo trabaja de 30 min antes de la apertura a 30 min
  después del cierre de NYSE (festivos, cierres anticipados y cambios de hora incluidos, con
  `twn/market_hours.py`). Lanza `run_ingest.py --dry-run --llm --shadow`: **nunca envía a
  Telegram** ni escribe en la base de noticias.
- `run_scheduled.py evaluate` cada día con sesión a las 17:30 de Nueva York: guarda la
  evaluación de `run_shadow.py` en `data/shadow/reports/AAAA-MM-DD.txt`.
- `run_scheduled.py summary` cada día con sesión a las 16:10 de Nueva York: manda a tu Telegram,
  marcado 🧪 PRUEBA, el resumen del cierre con los avisos sombra de la sesión y su resultado
  (`run_daily_summary.py`), solo mientras `daily_summary` esté activo en
  `settings.yaml` (hasta `until`). Necesita `TELEGRAM_BOT_TOKEN` y `TELEGRAM_CHAT_ID` en `/etc/twn/twn.env`.
- Desde `live_alerts.since` (2026-12-14), el ciclo de ingesta trabaja de 4:00 a 20:00 de Nueva York y
  va con `--live`: envía los avisos nuevos en tiempo real al mismo chat (`twn/live.py`). Sin cambiar
  nada en el servidor: lo decide el código cada 5 min. Para apagarlo, `live_alerts.enabled: false`.
- `run_backtest.py` los domingos, para tener los rangos de precio al día.

Todo queda en el disco del servidor (`/opt/twn/app/data/`: cachés SQLite, `data/shadow/`).

## Dónde
Servidor fuera de España (las operadoras españolas bloquean rangos de Cloudflare en días de
LaLiga, que es lo que cortaba Finnhub). Al crear la cuenta, **no elijas la región de Madrid**.

| Opción | Coste | Pegas |
|---|---|---|
| Oracle Cloud Always Free, VM.Standard.E2.1.Micro (1 GB) o A1.Flex (Arm) en Fráncfort | 0 € | Pide tarjeta; a veces no hay capacidad para A1; Oracle puede recuperar instancias "ociosas" (CPU p95 < 20% durante 7 días; según usuarios, pasar la cuenta a Pay As You Go lo evita y sigue a 0 € dentro de los límites) |
| Google Cloud e2-micro (us-central1/us-east1/us-west1) | ~3,6 $/mes por la IPv4 pública | 1 GB de RAM compartida; 1 GB de salida al mes |
| Hetzner CX23 (2 vCPU, 4 GB, Helsinki o Núremberg) | 5,99 €/mes + IVA | Ninguna seria; CAX11 (Arm, 6,49 €) si no hay stock |
| GitHub Actions programado | 0 € en teoría | Repo privado: minutos limitados; el cron se retrasa o se salta; los datos no persisten entre ejecuciones. Descartado |

## Instalación (Ubuntu 24.04)
1. Crea el servidor con Ubuntu 24.04 y tu clave SSH. Entra: `ssh root@IP` (o `ubuntu@IP` y `sudo -i`).
2. Copia el instalador desde tu PC (en la carpeta del repo) y ejecútalo en el servidor:

       scp deploy/setup.sh root@IP:/root/
       bash /root/setup.sh git@github.com:davidvilla10/trading-with-news.git development

3. La primera vez imprime una clave pública: pégala en GitHub → repo → Settings → Deploy keys
   (sin "Allow write access") y repite el paso 2.
4. Rellena las claves (solo las de este fichero; `ANTHROPIC_API_KEY` es opcional; el token de Telegram solo hace falta para el resumen del cierre) y repite el paso 2:

       nano /etc/twn/twn.env

## Modelo local gratis (opcional, Ollama)
Sin clave de Anthropic, el clasificador puede correr en el propio servidor:

    sudo TWN_OLLAMA_MODEL=qwen3:8b bash setup.sh git@github.com:davidvilla10/trading-with-news.git development

Instala Ollama (solo escucha en localhost), descarga el modelo y pone
`TWN_LLM_MODEL=ollama:qwen3:8b` en `/etc/twn/twn.env`, que manda sobre `settings.yaml` solo en este
servidor. Para volver a Claude, borra esa línea. Antes de usarlo, compara su calidad con
`run_eval.py`. Un modelo de 8B necesita unos 6 GB de RAM: en Oracle usa A1.Flex con 2 OCPU y
12 GB, y cuenta con que tarde varios segundos por titular (solo CPU).

## Día a día
    systemctl list-timers 'twn-*'                 # próximas ejecuciones
    journalctl -u twn-ingest -f                   # ciclo en directo
    cat /opt/twn/app/data/shadow/reports/*.txt    # evaluaciones diarias
    wc -l /opt/twn/app/data/shadow/alerts.jsonl   # cuántos avisos sombra lleva guardados
    systemd-run --wait -p User=twn -p WorkingDirectory=/opt/twn/app -p EnvironmentFile=/etc/twn/twn.env \
        /opt/twn/venv/bin/python run_daily_summary.py --date 2026-12-07   # enviar el resumen de un día pasado
    systemd-run --wait -p User=twn -p WorkingDirectory=/opt/twn/app -p EnvironmentFile=/etc/twn/twn.env \
        /opt/twn/venv/bin/python run_scheduled.py ingest --force    # probar ya, fuera de horario
    bash /opt/twn/app/deploy/setup.sh git@github.com:davidvilla10/trading-with-news.git development   # actualizar

Para parar: `systemctl disable --now twn-ingest.timer twn-evaluate.timer twn-backtest.timer twn-summary.timer`.

Coste del LLM: cada ciclo solo clasifica titulares nuevos (el resto sale de `data/llm_cache.db`).
Vigila la consola de Anthropic la primera semana.
